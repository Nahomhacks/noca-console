#!/usr/bin/env python3
"""Check the setup steps in NOCA-SETUP.md. Read-only.

    python3 scripts/doctor.py

It only looks at whether files and tools exist, and at the permissions of the key file, which it
never opens. It runs no commands, uses no network and starts, installs or changes nothing.
Exits 0 when every required check passes, 1 otherwise.
"""
import os
import shutil
import stat
import sys
from pathlib import Path

OK, WARN, MISSING, SKIPPED = "ok", "warn", "MISSING", "not checked"
BREW_DIRS = ("/opt/homebrew/bin", "/usr/local/bin")


def _find_tool(name, path):
    return shutil.which(name, path=path)


def check_key_file(path):
    """(status, detail) from the file's metadata alone. The contents are never read."""
    try:
        info = os.stat(path)
    except OSError:
        return MISSING, "%s not found" % path
    if not stat.S_ISREG(info.st_mode):
        return MISSING, "%s is not a regular file" % path
    mode = stat.S_IMODE(info.st_mode)
    if mode & 0o077:
        return MISSING, "%s is mode %o, so others can use it; it should be 600" % (path, mode)
    if not mode & stat.S_IRUSR:
        return MISSING, "%s is mode %o, so you can't read it; it should be 600" % (path, mode)
    return OK, "%s exists, mode %o (contents not opened)" % (path, mode)


def run_checks(home, repo, path):
    """[(status, name, detail)] for a home folder, a repository folder and a PATH string."""
    home, repo = Path(home), Path(repo)
    results = []

    def look(name, target, found, fix, required=True):
        if found:
            results.append((OK, name, str(target)))
        else:
            results.append((MISSING if required else WARN, name, "%s not found; %s" % (target, fix)))

    noca = home / ".local/bin/noca"
    look("noca CLI", noca, noca.is_file() and os.access(noca, os.X_OK), "step 1 of NOCA-SETUP.md")
    source = repo / "NOCA"
    look("NOCA source", source, source.is_dir(), "check out tag v0.0.1", required=False)
    agent = source / "agent/.venv/bin/noca-agent"
    look("Python agent", agent, agent.is_file(), "install it in NOCA/agent/.venv", required=False)
    for tool, folder in (("Claude Code", ".claude/skills"), ("Antigravity", ".gemini/config/skills")):
        skill = home / folder / "noca-cli"
        look("noca-cli skill (%s)" % tool, skill, skill.is_dir(), "only needed to drive NOCA from %s" % tool,
             required=False)

    for tool in ("brew", "docker", "colima", "cosign", "multipass"):
        found = _find_tool(tool, path)
        look(tool, found or tool, bool(found), "step 1 of NOCA-SETUP.md")
    sock = home / ".colima/default/docker.sock"
    look("Colima socket", sock, sock.exists(), "run: colima start", required=False)

    status, detail = check_key_file(home / ".config/noca/keys.env")
    results.append((status, "API key file", detail))

    look("console service", home / ".local/share/noca-console/server.py",
         (home / ".local/share/noca-console/server.py").is_file(), "run: make install")
    look("login item", home / "Library/LaunchAgents/com.noca.console.plist",
         (home / "Library/LaunchAgents/com.noca.console.plist").is_file(), "run: make install")
    look("NOCA.app", home / "Applications/NOCA.app", (home / "Applications/NOCA.app").is_dir(), "run: make install")

    results.append((SKIPPED, "gateway, router, VM, sandbox",
                    "needs noca commands; try: noca gateway status"))
    return results


def main():
    path = os.pathsep.join([os.environ.get("PATH", "")] + list(BREW_DIRS))
    results = run_checks(Path.home(), Path(__file__).resolve().parent.parent, path)
    for status, name, detail in results:
        print("%-11s %-30s %s" % (status, name, detail))
    missing = sum(r[0] == MISSING for r in results)
    print("\n%d required check(s) missing, %d warning(s). Nothing was changed."
          % (missing, sum(r[0] == WARN for r in results)))
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
