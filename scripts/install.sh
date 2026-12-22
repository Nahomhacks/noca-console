#!/bin/zsh
# Install or update NOCA on this Mac: the background service, its login item and NOCA.app.
# Safe to run again; settings (~/.config/noca) and keys are never touched.
#
#   scripts/install.sh            # install or update, restart the service once
#   scripts/install.sh --no-app   # skip building the Mac app
set -euo pipefail
ROOT="${0:A:h:h}"
DEST="$HOME/.local/share/noca-console"
STATE="${NOCA_DATA_DIR:-$HOME/.local/state/noca}"
PLIST="$HOME/Library/LaunchAgents/com.noca.console.plist"
LABEL="gui/$(id -u)/com.noca.console"
BUILD_APP=1
[[ "${1:-}" == "--no-app" ]] && BUILD_APP=0

say() { print -P "%F{cyan}›%f $*"; }

say "Checking the code before installing"
/usr/bin/python3 -m compileall -q "$ROOT/noca-console/noca_console"
(cd "$ROOT/noca-console" && /usr/bin/python3 -m unittest discover -s tests -t . >/dev/null 2>&1) \
  || { print "Tests failed; nothing was installed. Run 'make test' to see why."; exit 1; }

say "Copying the service to $DEST"
mkdir -p "$DEST" "$STATE/logs" "$HOME/.config/noca"
ditto "$ROOT/noca-console/server.py" "$DEST/server.py"
ditto "$ROOT/noca-console/noca_console" "$DEST/noca_console"
ditto "$ROOT/noca-console/web" "$DEST/web"
ditto "$ROOT/start-noca.sh" "$DEST/start-noca.sh"
chmod 700 "$HOME/.config/noca"
[[ -f "$HOME/.config/noca/keys.env" ]] && chmod 600 "$HOME/.config/noca/keys.env"

say "Writing the login item"
cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.noca.console</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/python3</string>
    <string>$DEST/server.py</string>
    <string>--open</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>ProcessType</key><string>Interactive</string>
  <key>StandardOutPath</key><string>$STATE/logs/launchd.log</string>
  <key>StandardErrorPath</key><string>$STATE/logs/launchd.log</string>
</dict>
</plist>
PLIST
plutil -lint -s "$PLIST"

if (( BUILD_APP )); then
  say "Building NOCA.app"
  "$ROOT/noca-app/build.sh"
fi

# One restart picks up the new code. It is silent: the window isn't reopened and nothing is said.
say "Restarting the service"
sysctl -n kern.boottime > "$STATE/.opened-boot"   # counts as "already opened this boot"
launchctl bootout "$LABEL" 2>/dev/null || true    # reloads the login item, so its changes apply
for _ in {1..25}; do launchctl print "$LABEL" >/dev/null 2>&1 || break; sleep 0.2; done
launchctl bootstrap "gui/$(id -u)" "$PLIST"

for _ in {1..20}; do
  curl -fs "http://127.0.0.1:8765/healthz" >/dev/null 2>&1 && break
  sleep 0.5
done
if curl -fs "http://127.0.0.1:8765/healthz" >/dev/null 2>&1; then
  say "NOCA is running. Settings: ~/.config/noca/config.json   Logs: $STATE/logs/console.log"
else
  print "The service didn't come up. See $STATE/logs/launchd.log"; exit 1
fi
