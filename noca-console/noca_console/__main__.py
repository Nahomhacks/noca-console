"""Start the NOCA Console server.

    python3 server.py            # serve on http://127.0.0.1:8765
    python3 server.py --open     # also open the NOCA window (once per boot)
    python3 server.py --demo     # canned data, for trying the interface
"""
import argparse
import logging
import logging.handlers
import os
import secrets
import signal
import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from . import __version__
from .backend import Backend, warm_up
from .config import CONFIG_FILE, DATA_DIR, Config
from .demo import DemoBackend
from .voice import Voice
from .web import Handler

log = logging.getLogger("noca")


def setup_logging(log_dir, verbose=False):
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger("noca")
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    root.handlers.clear()
    file = logging.handlers.RotatingFileHandler(log_dir / "console.log", maxBytes=1_000_000, backupCount=3)
    file.setFormatter(fmt)
    root.addHandler(file)
    err = logging.StreamHandler(sys.stderr)
    err.setFormatter(fmt)
    root.addHandler(err)


def is_restart(marker):
    """True when NOCA was already opened since this Mac booted, so this start is a silent restart
    (an update or a crash), not a login. Records the boot on first start."""
    try:
        boot = subprocess.run(["sysctl", "-n", "kern.boottime"], capture_output=True, text=True,
                              timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        boot = ""
    if boot and marker.exists() and marker.read_text().strip() == boot:  # shell writes add a newline
        return True
    if boot:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(boot)
    return subprocess.run(["pgrep", "-x", "NOCA"], capture_output=True).returncode == 0


def open_window(url):
    app = Path.home() / "Applications/NOCA.app"
    if app.exists():
        subprocess.Popen(["open", "-a", str(app)])
        return
    chrome = Path("/Applications/Google Chrome.app")
    if chrome.exists():
        subprocess.Popen(["open", "-na", str(chrome), "--args", "--app=" + url,
                          "--autoplay-policy=no-user-gesture-required"])
    else:
        subprocess.Popen(["open", url])


def build_server(port, demo=False, config=None, voice=None, token=None):
    """Wire the app together. Separate from main() so tests can run a real server."""
    config = config or Config()
    Handler.config = config
    Handler.voice = voice or Voice()
    Handler.backend = DemoBackend(config) if demo else Backend(config)
    Handler.token = token or secrets.token_urlsafe(24)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.daemon_threads = True
    Handler.port = httpd.server_address[1]  # port 0 picks a free port (tests)
    return httpd


def main(argv=None):
    ap = argparse.ArgumentParser(prog="noca-console", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=int(os.environ.get("NOCA_CONSOLE_PORT", 8765)))
    ap.add_argument("--open", action="store_true", help="open the NOCA window once the server is up")
    ap.add_argument("--demo", action="store_true", help="serve canned data instead of calling noca")
    ap.add_argument("--verbose", action="store_true", help="log debug detail")
    ap.add_argument("--version", action="version", version="%(prog)s " + __version__)
    a = ap.parse_args(argv)

    setup_logging(DATA_DIR / "logs", a.verbose)
    try:
        httpd = build_server(a.port, demo=a.demo)
    except OSError as e:
        log.error("can't listen on 127.0.0.1:%d (%s). Is NOCA already running?", a.port, e)
        return 1
    url = "http://127.0.0.1:%d/" % a.port
    log.info("NOCA Console %s on %s%s; settings in %s", __version__, url, " (demo)" if a.demo else "", CONFIG_FILE)

    if not a.demo:
        threading.Thread(target=warm_up, name="warm-up", daemon=True).start()
    if a.open:
        # At login, open the window. After a restart, stay out of sight and tell the page that
        # reloads to reconnect quietly: no startup sequence, no greeting.
        if is_restart(DATA_DIR / ".opened-boot"):
            Handler.quiet_start = True
        else:
            threading.Timer(0.5, open_window, [url]).start()

    # launchd stops the service with SIGTERM: finish in-flight requests and exit cleanly.
    def stop(signum, _frame):
        log.info("stopping (signal %d)", signum)
        threading.Thread(target=httpd.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
