"""Demo backend: canned data so the interface can be tried without a NOCA agent.

    python3 server.py --demo
"""
import threading
import time
from datetime import datetime


class DemoBackend:
    """Canned data so the interface can be tried before NOCA is set up."""

    def __init__(self, config=None):
        self.config = config
        self.tasks_ = {}
        self.lock = threading.Lock()

    def state(self):
        return {"ready": True, "demo": True, "sandbox": "demo-agent", "checks": [
            {"id": k, "label": l, "ok": True} for k, l in [
                ("noca", "NOCA tool installed"), ("docker", "Docker running (Colima)"),
                ("multipass", "Multipass installed"), ("gateway", "NOCA gateway started"),
                ("router", "AI models connected through the router"),
                ("sandbox", "Agent 'demo-agent' linked to its computer")]]}

    def tasks(self):
        with self.lock:
            return {"data": [{"id": t, "query": v["query"], "status": self._status(v)} for t, v in self.tasks_.items()]}

    def start(self, query):
        tid = "t-" + datetime.now().strftime("%Y%m%d-%H%M%S")
        with self.lock:
            self.tasks_[tid] = {"query": query, "t0": time.time(), "approved": None}
        return {"task_id": tid}

    def _status(self, v):
        age = time.time() - v["t0"]
        if age < 3:
            return "planning"
        if v["approved"] is None and age > 7:
            return "awaiting_input"
        if v["approved"] is False:
            return "stopped"
        if v["approved"] and age > v.get("ta", 0) + 6:
            return "completed"
        return "running"

    def task(self, tid):
        with self.lock:
            v = self.tasks_.get(tid)
            if not v:
                return {"status": {"error": "task_not_found"}}
            st, age = self._status(v), time.time() - v["t0"]
            ev = [{"seq": 1, "kind": "planning", "payload": {"message": "Planning how to: " + v["query"]}}]
            plan = [{"id": "s1", "title": "Open the browser on the target computer"},
                    {"id": "s2", "title": "Do what was asked"},
                    {"id": "s3", "title": "Take a screenshot to confirm"}]
            if age > 3:
                ev.append({"seq": 2, "kind": "plan", "payload": {"steps": plan}})
                ev.append({"seq": 3, "kind": "tool_started", "payload": {"tool": "computer.screenshot", "step_id": "s1"}})
            if age > 5:
                ev.append({"seq": 4, "kind": "tool_finished", "payload": {"tool": "computer.screenshot", "step_id": "s1", "message": "Desktop is visible; Firefox icon in dock."}})
            reqs = []
            if age > 7:
                reqs.append({"id": "r1", "kind": "input", "status": "pending" if v["approved"] is None else "answered",
                             "payload": {"approvals": [{"tool": "computer.click", "args": {"x": 412, "y": 1040}}],
                                         "message": "Click the Firefox icon in the dock?"}})
            if v["approved"]:
                ev.append({"seq": 5, "kind": "tool_finished", "payload": {"tool": "computer.click", "step_id": "s2", "message": "Firefox opened."}})
            res = {"data": {"final": "Done. Firefox is open on the target computer and a screenshot was saved."}} if st == "completed" else {"data": None}
            return {"status": {"data": {"id": tid, "query": v["query"], "status": st, "plan": plan}},
                    "events": {"data": ev}, "requests": {"data": reqs}, "result": res}

    def respond(self, tid, rid, decision=None, message=None):
        with self.lock:
            v = self.tasks_.get(tid)
            if not v:
                return {"ok": False, "detail": "No such task"}
            v["approved"] = decision != "deny"
            v["ta"] = time.time() - v["t0"]
        return {"ok": True, "detail": "Recorded: %s" % (decision or message)}

    def stop(self, tid):
        with self.lock:
            if tid not in self.tasks_:
                return {"ok": False, "detail": "No such task"}
            self.tasks_[tid]["approved"] = False
        return {"ok": True, "detail": "Stopped"}

    def setup(self):
        return {"ok": True, "detail": "Demo mode: nothing to set up"}
