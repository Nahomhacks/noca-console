"""End-to-end tests against a real server (demo backend, throwaway settings)."""
import http.client
import json
import re
import tempfile
import threading
import time
import unittest
from pathlib import Path

from noca_console.__main__ import build_server
from noca_console.config import Config
from noca_console.voice import Voice

TOKEN = "test-token-123"


class WebTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = Path(tempfile.mkdtemp())
        cls.config = Config(tmp / "config.json")
        cls.httpd = build_server(0, demo=True, config=cls.config,
                                 voice=Voice(tmp / "tts", key=lambda: ""), token=TOKEN)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def request(self, method, path, body=None, token=TOKEN, host=None, raw=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Host": host or "127.0.0.1:%d" % self.port}
        if token:
            h["X-Noca-Token"] = token
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        if data is not None:
            h["Content-Type"] = "application/json"
        h.update(headers or {})
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        payload = r.read()
        c.close()
        try:
            parsed = json.loads(payload)
        except ValueError:
            parsed = payload
        return r.status, dict(r.getheaders()), parsed

    # ---------------------------------------------------------------- security
    def test_foreign_host_is_refused_everywhere(self):
        for path in ("/", "/app.js", "/api/state", "/healthz"):
            self.assertEqual(self.request("GET", path, host="evil.example:%d" % self.port)[0], 403, path)

    def test_api_needs_the_token(self):
        for method, path in (("GET", "/api/state"), ("GET", "/api/config"), ("POST", "/api/tasks"),
                             ("POST", "/api/config"), ("POST", "/api/chat")):
            self.assertEqual(self.request(method, path, body={}, token="wrong")[0], 403, path)
            self.assertEqual(self.request(method, path, body={}, token=None)[0], 403, path)

    def test_tts_takes_the_token_in_the_query(self):
        self.assertEqual(self.request("GET", "/api/tts?t=hi&k=wrong", token=None)[0], 403)
        self.assertEqual(self.request("GET", "/api/tts?t=hi&k=" + TOKEN, token=None)[0], 503)  # no key in tests

    def test_page_is_locked_down(self):
        status, headers, body = self.request("GET", "/", token=None)
        self.assertEqual(status, 200)
        csp = headers["Content-Security-Policy"]
        self.assertIn("script-src 'self';", csp)
        self.assertNotIn("unsafe-inline", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        html = body.decode()
        self.assertIn('content="%s"' % TOKEN, html)
        self.assertNotIn("<script>", html)  # no inline code
        self.assertNotIn(" style=", html)  # no inline styles

    def test_settings_in_page_cannot_break_out_of_their_tag(self):
        self.config.update({"assistant": {"personality": "</script><script>alert(1)</script>"}})
        try:
            html = self.request("GET", "/", token=None)[2].decode()
            blob = re.search(r'id="nocaConfig">(.*?)</script>', html, re.S).group(1)
            self.assertNotIn("<", blob)
            self.assertIn("alert(1)", json.loads(blob)["settings"]["assistant"]["personality"])
        finally:
            self.config.reset()

    def test_static_files_and_unknown_paths(self):
        status, headers, _ = self.request("GET", "/app.js", token=None)
        self.assertEqual(status, 200)
        self.assertIn("javascript", headers["Content-Type"])
        for path in ("/server.py", "/../server.py", "/web/app.js", "/api/nope", "/nope"):
            self.assertEqual(self.request("GET", path)[0], 404, path)

    def test_bodies_are_checked(self):
        self.assertEqual(self.request("POST", "/api/tasks", raw=b"{not json")[0], 400)
        self.assertEqual(self.request("POST", "/api/tasks", raw=b"[1,2]")[0], 400)
        self.assertEqual(self.request("POST", "/api/tasks", raw=b"x" * 40000)[0], 413)
        self.assertEqual(self.request("POST", "/api/tasks", body={"query": ""})[0], 400)
        self.assertEqual(self.request("POST", "/api/tasks", body={"query": "x" * 5000})[0], 400)

    def test_task_ids_are_validated(self):
        self.assertEqual(self.request("GET", "/api/tasks/..%2F..%2Fetc")[0], 404)
        self.assertEqual(self.request("POST", "/api/tasks/-rf/stop", body={})[0], 404)

    # ---------------------------------------------------------------- features
    def test_health(self):
        status, _, body = self.request("GET", "/healthz", token=None)
        self.assertEqual((status, body["ok"]), (200, True))

    def test_settings_round_trip(self):
        status, _, body = self.request("POST", "/api/config", body={"settings": {"appearance": {"theme": "ion"}}})
        self.assertEqual(status, 200)
        self.assertEqual(body["settings"]["appearance"]["theme"], "ion")
        self.assertEqual(self.request("GET", "/api/config")[2]["settings"]["appearance"]["theme"], "ion")
        status, _, body = self.request("POST", "/api/config", body={"settings": {"appearance": {"theme": "pink"}}})
        self.assertEqual(status, 400)
        self.assertIn("appearance.theme", body["fields"])
        status, _, body = self.request("POST", "/api/config", body={"reset": True})
        self.assertEqual(body["settings"]["appearance"]["theme"], "arc")

    def test_restart_flag_reaches_the_page(self):
        handler = self.httpd.RequestHandlerClass
        self.assertIs(self.request("GET", "/api/config")[2]["quiet_start"], False)
        handler.quiet_start = True
        try:
            html = self.request("GET", "/", token=None)[2].decode()
            self.assertIn('"quiet_start": true', html)
        finally:
            handler.quiet_start = False

    def test_settings_never_expose_keys(self):
        body = self.request("GET", "/api/config")[2]
        self.assertNotIn("API_KEY", json.dumps(body))
        self.assertIs(body["voice_ready"], False)

    def test_demo_task_lifecycle(self):
        tid = self.request("POST", "/api/tasks", body={"query": "Open Firefox"})[2]["task_id"]
        listed = self.request("GET", "/api/tasks")[2]["data"]
        self.assertIn(tid, [t["id"] for t in listed])
        snap = self.request("GET", "/api/tasks/" + tid)[2]
        self.assertEqual(snap["status"]["data"]["query"], "Open Firefox")
        bad = self.request("POST", "/api/tasks/%s/respond" % tid, body={"request_id": "r1", "decision": "maybe"})
        self.assertEqual(bad[0], 400)
        ok = self.request("POST", "/api/tasks/%s/respond" % tid, body={"request_id": "r1", "decision": "approve"})
        self.assertTrue(ok[2]["ok"])
        self.assertTrue(self.request("POST", "/api/tasks/%s/stop" % tid, body={})[2]["ok"])

    def test_handler_errors_become_clean_500s(self):
        backend = self.httpd.RequestHandlerClass.backend
        original = backend.stop
        backend.stop = lambda tid: 1 / 0
        try:
            status, _, body = self.request("POST", "/api/tasks/t-1/stop", body={})
        finally:
            backend.stop = original
        self.assertEqual(status, 500)
        self.assertNotIn("ZeroDivision", json.dumps(body))

    def test_unknown_demo_task(self):
        self.assertFalse(self.request("POST", "/api/tasks/t-missing/stop", body={})[2]["ok"])

    def test_transcription_route(self):
        import base64
        import struct
        from unittest import mock
        pcm = b"\x00\x01" * 16000
        wav = (b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16)
               + b"data" + struct.pack("<I", len(pcm)) + pcm)
        seen = {}

        def fake(handler, clip, prompt):
            seen.update(clip=clip, prompt=prompt)
            return "What's the weather in Leeds?"
        handler = self.httpd.RequestHandlerClass
        with mock.patch.object(handler, "voice_stt", fake):
            code, _, out = self.request("POST", "/api/stt", {"audio": base64.b64encode(wav).decode(), "last_said": "Good morning."})
            self.assertEqual((code, out), (200, {"text": "What's the weather in Leeds?"}))
            self.assertEqual(seen["clip"], wav)
            self.assertIn("NOCA", seen["prompt"])
            self.assertIn("Good morning.", seen["prompt"])
            self.assertEqual(self.request("POST", "/api/stt", {"audio": "not base64!"})[0], 400)
            self.assertEqual(self.request("POST", "/api/stt", {"audio": base64.b64encode(b"RIFFnope").decode()})[0], 400)
            # Over the audio limit: refused from the declared length, before reading the body.
            self.assertEqual(self.request("POST", "/api/stt", raw=b"{}", headers={"Content-Length": str(3 * 1024 * 1024)})[0], 413)
            self.config.update({"listening": {"cloud_transcription": False}})
            try:
                self.assertEqual(self.request("POST", "/api/stt", {"audio": base64.b64encode(wav).decode()})[0], 409)
            finally:
                self.config.update({"listening": {"cloud_transcription": True}})
        # Audio-sized bodies are only accepted on the audio route.
        self.assertEqual(self.request("POST", "/api/chat", {"text": "x" * (40 * 1024)})[0], 413)

    def test_chat_reports_an_unreachable_model(self):
        _, errors = self.config.update({"agent": {"router_url": "http://127.0.0.1:19/v1/chat/completions"}})
        self.assertEqual(errors, {})
        try:
            t0 = time.monotonic()
            status, _, body = self.request("POST", "/api/chat", body={"text": "hello"})
            self.assertEqual(status, 200)
            self.assertIn("error", body)
            self.assertLess(time.monotonic() - t0, 10)
        finally:
            self.config.reset()


if __name__ == "__main__":
    unittest.main()
