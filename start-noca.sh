#!/bin/zsh
# One-shot NOCA setup + launch for this Mac. Safe to re-run: steps that are
# already done are skipped. Your API key is read silently and only kept in
# this shell's memory; it is never written to disk by this script.
set -e
NOCA="$HOME/.local/bin/noca"
TAG="v0.0.1"
SANDBOX="my-agent"
step() { print -P "\n%F{green}==>%f $1"; }

# 1. Tools that need your admin password (Homebrew asks for it).
if ! command -v brew >/dev/null; then
  step "Installing Homebrew (it will ask for your Mac password)"
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
  eval "$(/opt/homebrew/bin/brew shellenv)"
  grep -q 'brew shellenv' ~/.zprofile 2>/dev/null || echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> ~/.zprofile
fi
for f in docker colima cosign; do command -v $f >/dev/null || { step "brew install $f"; brew install $f; }; done
command -v multipass >/dev/null || { step "brew install --cask multipass"; brew install --cask multipass; }

# 2. Docker runtime.
colima status >/dev/null 2>&1 || { step "Starting Colima (Docker)"; colima start --cpu 6 --memory 6; }
export DOCKER_HOST="unix://$HOME/.colima/default/docker.sock"
grep -q colima/default/docker.sock ~/.zshrc 2>/dev/null || echo 'export DOCKER_HOST="unix://$HOME/.colima/default/docker.sock"' >> ~/.zshrc

# 3. API keys: loaded from ~/.config/noca/keys.env if it exists (never printed),
#    otherwise asked for once and kept in memory only.
KEYS="$HOME/.config/noca/keys.env"
if [[ -f "$KEYS" ]]; then set -a; source "$KEYS"; set +a; step "Loaded API keys from $KEYS"; fi
if [[ -z "$ANTHROPIC_API_KEY" ]]; then
  read -rs "ANTHROPIC_API_KEY?Paste your Anthropic API key (input hidden): "; echo
  export ANTHROPIC_API_KEY
fi

# 4. NOCA gateway + model router using Claude.
step "Starting NOCA gateway"; "$NOCA" gateway start || true
"$NOCA" gateway status
step "Routing NOCA's models to Claude"
"$NOCA" router provider create --name claude --type anthropic --api-key-env ANTHROPIC_API_KEY --from-existing 2>/dev/null || echo "(provider 'claude' already exists)"
if [[ -n "$OPENAI_API_KEY" ]]; then
  "$NOCA" router provider create --name openai --type openai --api-key-env OPENAI_API_KEY --from-existing 2>/dev/null || echo "(provider 'openai' already exists)"
fi
# NOCA v0.0.1's router forces tool use, which the newest Claude models reject, so the agent
# runs on OpenAI when that key is present: a strong model plans, a fast one does the steps.
if [[ -n "${OPENAI_API_KEY:-}" ]]; then P=openai; PLAN=gpt-5.5; GEN=gpt-5.4-mini; else P=claude; PLAN=claude-opus-5-5; GEN=claude-sonnet-5-5; fi
for pair in "noca/planning $PLAN" "noca/general $GEN"; do
  a=${pair% *}; m=${pair#* }
  "$NOCA" router route add --alias "$a" --provider "$P" --model "$m" --timeout 180 2>/dev/null \
    || "$NOCA" router route update "$a" --provider "$P" --model "$m" --timeout 180
done
"$NOCA" router stop >/dev/null 2>&1 || true
"$NOCA" router start   # restarted so it picks up the key from this shell

# 5. Target VM (the computer the agent operates) + agent sandbox.
vm_name() { "$NOCA" -o json vm list 2>/dev/null | /usr/bin/python3 -c '
import json,sys
d=json.load(sys.stdin); d=d.get("vms",d.get("items",d)) if isinstance(d,dict) else d
print(next((v.get("id") or v.get("name") or v.get("display_name") or "" for v in d if isinstance(v,dict)),""))' 2>/dev/null; }
VM="$(vm_name)"
if [[ -z "$VM" ]]; then
  step "Creating the target VM (first time takes a while)"
  "$NOCA" vm create --service-tag "$TAG"
  VM="$(vm_name)"
fi
[[ -n "$VM" ]] || { "$NOCA" vm list; echo "Could not read the VM name above; run: noca sandbox link $SANDBOX <vm>"; exit 1; }
"$NOCA" vm test "$VM"
if ! "$NOCA" sandbox list | grep -q "^$SANDBOX\b"; then
  step "Creating agent sandbox '$SANDBOX'"
  "$NOCA" sandbox create --name "$SANDBOX" --base-tag "$TAG"
  "$NOCA" sandbox link "$SANDBOX" "$VM"
fi

# 6. Talk to it.
step "Ready. Opening the NOCA console - give the agent a task from there."
echo "   (or: noca task start $SANDBOX --task-id hello --query \"Open the browser and take a screenshot\")"
exec "$NOCA" tui
