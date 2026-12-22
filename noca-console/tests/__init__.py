"""Test suite. Runs with the standard library only:

    python3 -m unittest discover -s tests -t .

Settings, keys and data go to a throwaway folder, so tests never touch a real install.
"""
import logging
import os
import tempfile

logging.getLogger("noca").setLevel(logging.CRITICAL)  # expected failures are tested, not printed

_sandbox = tempfile.mkdtemp(prefix="noca-tests-")
os.environ["NOCA_CONFIG_DIR"] = os.path.join(_sandbox, "config")
os.environ["NOCA_DATA_DIR"] = os.path.join(_sandbox, "data")
os.environ.pop("OPENAI_API_KEY", None)

# A stand-in for the `noca` CLI: prints canned JSON for each command, so the real backend
# can be tested without Docker, a VM or an agent.
FAKE_NOCA = os.path.join(_sandbox, "noca")
with open(FAKE_NOCA, "w") as f:
    f.write("""#!/bin/sh
echo "$@" >> "$0.calls"
case "$*" in
  *"task status"*) echo '{"id":"t-1","status":"completed","final":{"conclusion":"Done."}}' ;;
  *"task events"*) echo '[{"seq":1,"kind":"plan"}]' ;;
  *"task list"*) echo '[{"id":"t-1","status":"completed"}]' ;;
  *"gateway status"*) echo '{"status":"running"}' ;;
  *"router status"*) echo '{"healthy":true,"routes":2}' ;;
  *"task stop"*) echo stopped ;;
  *fail*) echo "it broke" >&2; exit 3 ;;
  *) echo '{}' ;;
esac
""")
os.chmod(FAKE_NOCA, 0o755)
os.environ["NOCA_BIN"] = FAKE_NOCA
