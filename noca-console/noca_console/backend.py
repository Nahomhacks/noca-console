"""The real backend: drives a NOCA agent through the `noca` command-line tool.

Commands are always run as argument lists, never through a shell. Every read
starts a program inside the agent's sandbox, so reads are rationed, shared
between windows and cached; finished tasks never change and are kept.
"""
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from .config import DATA_DIR, read_keys

log = logging.getLogger("noca.backend")

NOCA = os.environ.get("NOCA_BIN") or shutil.which("noca") or str(Path.home() / ".local/bin/noca")
ENV = dict(os.environ)
ENV.setdefault("DOCKER_HOST", "unix://%s/.colima/default/docker.sock" % Path.home())
ENV["PATH"] = "%s/.local/bin:/opt/homebrew/bin:/usr/local/bin:%s" % (Path.home(), ENV.get("PATH", ""))
TASK_LOGS = DATA_DIR / "logs" / "tasks"
KEEP_TASK_LOGS = 200
FINISHED = ("completed", "succeeded", "failed", "stopped", "satisfied")
DOWN = ("", "not_configured", "stopped", "unhealthy", "error", "failed", "unknown")

# Every read starts a program inside the sandbox; too many at once starve the agent itself.
SANDBOX_READS = threading.BoundedSemaphore(2)


def run(args, timeout=20, env=None):
    """Run a command; return (ok, stdout, stderr)."""
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=env or ENV)
        return p.returncode == 0, p.stdout.strip(), p.stderr.strip()
    except FileNotFoundError:
        return False, "", "%s not found" % args[0]
    except subprocess.TimeoutExpired:
        return False, "", "timed out after %ss" % timeout


def noca_json(*args, timeout=20):
    with SANDBOX_READS:
        ok, out, err = run([NOCA, "-o", "json", *args], timeout)
    if not ok:
        return {"error": err or out or "noca exited with an error"}
    try:
        return {"data": json.loads(out) if out else None}
    except ValueError:
        return {"data": out}


def key_env():
    """ENV plus the API keys, for starting the model router."""
    env = dict(ENV)
    env.update(read_keys())
    return env


def has(tool):
    return bool(shutil.which(tool, path=ENV["PATH"]))


def warm_up():
    """Bring up Docker, the VM, the gateway and the router at login so the first request
    doesn't wait on a cold start. Each step is skipped if it's already up."""
    if has("colima") and not run(["colima", "status"], 15)[0]:
        run(["colima", "start"], 300)
    if has("multipass"):
        run(["multipass", "start", "--all"], 300)
    gw = noca_json("gateway", "status").get("data")
    if str(gw.get("status", "") if isinstance(gw, dict) else "").lower() in DOWN:
        run([NOCA, "gateway", "start"], 300)
    rt = noca_json("router", "status").get("data")
    if not (isinstance(rt, dict) and rt.get("healthy")):
        run([NOCA, "router", "start"], 60, key_env())
    Backend.forget_state()
    log.info("warm-up finished")


class TTLCache:
    """A small thread-safe cache with expiry and a size bound."""

    def __init__(self, ttl, size=256):
        self.ttl, self.size = ttl, size
        self._items = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            hit = self._items.get(key)
            if hit and (self.ttl is None or time.monotonic() - hit[0] < self.ttl):
                self._items.move_to_end(key)
                return hit[1]
            return None

    def put(self, key, value):
        with self._lock:
            self._items[key] = (time.monotonic(), value)
            self._items.move_to_end(key)
            while len(self._items) > self.size:
                self._items.popitem(last=False)

    def clear(self):
        with self._lock:
            self._items.clear()


class Backend:
    _state = TTLCache(ttl=5, size=1)

    def __init__(self, config):
        self.config = config
        self._list = TTLCache(ttl=6, size=4)
        self._snap = TTLCache(ttl=1.5, size=64)
        self._done = TTLCache(ttl=None, size=200)  # finished tasks never change
        self._read_locks = {}
        self._locks_lock = threading.Lock()
        root = Path(__file__).resolve().parent.parent
        self.setup_script = next((p for p in (root / "start-noca.sh", root.parent / "start-noca.sh") if p.exists()),
                                 root / "start-noca.sh")

    @property
    def sandbox(self):
        return self.config.section("agent")["sandbox"]

    @classmethod
    def forget_state(cls):
        cls._state.clear()

    def state(self):
        cached = self._state.get("state")
        if cached:
            return cached
        sb = self.sandbox
        checks = []
        noca_ok = Path(NOCA).exists()
        checks.append({"id": "noca", "label": "NOCA tool installed", "ok": noca_ok})
        docker_ok = run(["colima", "status"], 8)[0] if has("colima") else False
        checks.append({"id": "docker", "label": "Docker running (Colima)", "ok": docker_ok})
        checks.append({"id": "multipass", "label": "Multipass installed", "ok": has("multipass")})
        gw = noca_json("gateway", "status", timeout=10).get("data") if noca_ok and docker_ok else None
        gw_ok = str(gw.get("status", "") if isinstance(gw, dict) else "").lower() not in DOWN
        checks.append({"id": "gateway", "label": "NOCA gateway started", "ok": gw_ok})
        rt = noca_json("router", "status", timeout=10).get("data") if noca_ok else None
        rt_ok = isinstance(rt, dict) and bool(rt.get("healthy")) and int(rt.get("routes") or 0) > 0
        checks.append({"id": "router", "label": "AI models connected through the router", "ok": rt_ok})
        sb_ok, sb_out, _ = run([NOCA, "sandbox", "list"], 15) if gw_ok else (False, "", "")
        linked = sb_ok and re.search(r"(^|\s)%s(\s|$)" % re.escape(sb), sb_out, re.M) is not None
        checks.append({"id": "sandbox", "label": "Agent '%s' linked to its computer" % sb, "ok": bool(linked)})
        result = {"ready": all(c["ok"] for c in checks), "checks": checks, "sandbox": sb, "demo": False}
        self._state.put("state", result)
        return result

    def tasks(self):
        cached = self._list.get(self.sandbox)
        if cached is not None:
            return cached
        result = noca_json("task", "list", self.sandbox)
        if "error" not in result:
            self._list.put(self.sandbox, result)
        return result

    def start(self, query):
        task_id = "t-" + datetime.now().strftime("%Y%m%d-%H%M%S")
        TASK_LOGS.mkdir(parents=True, exist_ok=True)
        with open(TASK_LOGS / ("%s.log" % task_id), "w") as out:
            subprocess.Popen([NOCA, "task", "start", self.sandbox, "--task-id", task_id, "--query", query],
                             stdout=out, stderr=subprocess.STDOUT, env=ENV, start_new_session=True)
        self._list.clear()
        self._prune_logs()
        log.info("task %s started", task_id)
        return {"task_id": task_id}

    def _prune_logs(self):
        logs = sorted(TASK_LOGS.glob("t-*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
        for p in logs[KEEP_TASK_LOGS:]:
            try:
                p.unlink()
            except OSError:
                pass

    def task(self, task_id):
        done = self._done.get(task_id)
        if done:
            return done
        with self._locks_lock:
            lock = self._read_locks.setdefault(task_id, threading.Lock())
            if len(self._read_locks) > 256:
                self._read_locks = {task_id: lock}
        # Several windows polling the same task share one read.
        with lock:
            snap = self._snap.get(task_id)
            if snap is not None:
                return snap
            snap = self._read_task(task_id)
            self._snap.put(task_id, snap)
            return snap

    def _read_task(self, task_id):
        sb = self.sandbox
        # Each read is a round trip into the sandbox, so make as few as possible and run
        # them side by side: status already carries the result and the plan.
        with ThreadPoolExecutor(max_workers=2) as pool:
            status = pool.submit(noca_json, "task", "status", sb, "--task-id", task_id)
            events = pool.submit(noca_json, "task", "events", sb, "--task-id", task_id, "--limit", "200")
            out = {"status": status.result(), "events": events.result()}
        st = out["status"].get("data") if isinstance(out["status"].get("data"), dict) else {}
        state = str(st.get("status") or st.get("state") or "")
        out["result"] = out["status"]
        if state == "awaiting_input":
            out["requests"] = noca_json("task", "feedback", "list", sb, "--task-id", task_id)
        else:
            out["requests"] = {"data": {"requests": []}}
        launch_log = TASK_LOGS / ("%s.log" % task_id)
        if launch_log.exists():
            out["launch_log"] = launch_log.read_text(errors="replace")[-4000:]
        if state in FINISHED and "error" not in out["events"]:
            self._done.put(task_id, out)
        return out

    def respond(self, task_id, request_id, decision=None, message=None):
        args = [NOCA, "task", "respond", self.sandbox, "--task-id", task_id, "--request-id", request_id]
        args += ["--decision", decision] if decision else ["--message", message]
        ok, out, err = run(args, 30)
        self._snap.clear()
        return {"ok": ok, "detail": out or err}

    def stop(self, task_id):
        ok, out, err = run([NOCA, "task", "stop", self.sandbox, "--task-id", task_id], 30)
        self._snap.clear()
        self._list.clear()
        return {"ok": ok, "detail": out or err}

    def setup(self):
        if not self.setup_script.exists():
            return {"ok": False, "detail": "%s is missing" % self.setup_script}
        ok, out, err = run(["open", "-a", "Terminal", str(self.setup_script)], 10)
        self.forget_state()
        return {"ok": ok, "detail": out or err or "Setup opened in Terminal"}
