"""HTTP layer: a small local server for the NOCA page and its API.

Security model (single user, this Mac only):
  * binds 127.0.0.1 and rejects any Host header that isn't this machine, which
    blocks DNS-rebinding attacks from websites;
  * every /api call carries a per-run token that only the served page knows;
    an <audio> element can't send headers, so /api/tts takes it as ?k=;
  * a strict Content-Security-Policy: scripts and styles only from this server;
  * request bodies are size-limited and every input is validated.
"""
import json
import logging
import mimetypes
import re
import secrets
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import base64
import binascii

from . import __version__, brain, hearing
from .config import address
from .voice import MAX_TEXT

log = logging.getLogger("noca.http")

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
STATIC = {"/app.js": "app.js", "/app.css": "app.css", "/favicon.svg": "favicon.svg", "/favicon.ico": "favicon.svg"}
TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MAX_BODY = 32 * 1024
MAX_AUDIO_BODY = 2200 * 1024  # /api/stt: up to 30 s of speech, base64-encoded
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "media-src 'self' blob:; connect-src 'self'; font-src 'self'; base-uri 'none'; "
       "form-action 'self'; frame-ancestors 'none'")


class HTTPError(Exception):
    def __init__(self, code, message, **extra):
        super().__init__(message)
        self.code, self.body = code, {"error": message, **extra}


class Handler(BaseHTTPRequestHandler):
    # Set by the app before serving.
    backend = None
    config = None
    voice = None
    token = ""
    port = 8765
    quiet_start = False  # this run is a restart: pages that reload shouldn't replay the startup
    server_version = "NOCAConsole/" + __version__

    # ------------------------------------------------------------ plumbing
    def log_message(self, fmt, *args):  # replaced by one structured line per request
        pass

    def _send(self, code, body, ctype="application/json", cache="no-store"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if ctype.startswith("text/html"):
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)
        self._status = code

    def _host_ok(self):
        return self.headers.get("Host", "") in ("127.0.0.1:%d" % self.port, "localhost:%d" % self.port)

    def _require_token(self, given=None):
        given = self.headers.get("X-Noca-Token", "") if given is None else given
        if not secrets.compare_digest(given.encode(), self.token.encode()):
            raise HTTPError(403, "forbidden")

    def _json_body(self, limit=MAX_BODY):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise HTTPError(400, "bad Content-Length")
        if n < 0 or n > limit:
            raise HTTPError(413, "request too large")
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            raise HTTPError(400, "body must be JSON")
        if not isinstance(body, dict):
            raise HTTPError(400, "body must be a JSON object")
        return body

    def _dispatch(self, method):
        t0, self._status = time.monotonic(), 0
        path = urlsplit(self.path).path
        try:
            if not self._host_ok():
                raise HTTPError(403, "forbidden host")
            getattr(self, "_" + method.lower())(path)
        except HTTPError as e:
            self._send(e.code, e.body)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:  # never leak a traceback to the page
            log.exception("%s %s failed", method, path)
            try:
                self._send(500, {"error": "Something went wrong inside NOCA. Details are in the log."})
            except OSError:
                pass
        finally:
            # Polling reads are routine: they go to the debug log; changes and failures always show.
            level = logging.INFO if method != "GET" or self._status >= 400 else logging.DEBUG
            if path.startswith("/api/") or self._status >= 400:
                log.log(level, "%s %s %s %.0fms", method, path, self._status, (time.monotonic() - t0) * 1000)

    def do_GET(self):
        self._dispatch("GET")

    def do_HEAD(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    # ------------------------------------------------------------ routes
    def _get(self, path):
        if path in ("/", "/index.html"):
            # Settings go in as inert JSON (never executed); "<" is escaped so it can't close the tag.
            conf = json.dumps(self._config_view()).replace("<", "\\u003c")
            html = (WEB_DIR / "index.html").read_text().replace("__NOCA_TOKEN__", self.token).replace("__NOCA_CONFIG__", conf)
            return self._send(200, html.encode(), "text/html; charset=utf-8")
        if path in STATIC:
            f = WEB_DIR / STATIC[path]
            if not f.exists():
                raise HTTPError(404, "not found")
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            return self._send(200, f.read_bytes(), ctype, cache="no-cache")
        if path == "/healthz":  # for monitoring: says nothing about the user
            return self._send(200, {"ok": True, "version": __version__})
        if path == "/api/tts":
            return self._stream_tts()
        if not path.startswith("/api/"):
            raise HTTPError(404, "not found")
        self._require_token()
        if path == "/api/state":
            return self._send(200, self.backend.state())
        if path == "/api/config":
            return self._send(200, self._config_view())
        if path == "/api/tasks":
            return self._send(200, self.backend.tasks())
        m = re.match(r"^/api/tasks/([^/]+)$", path)
        if m and TASK_ID_RE.match(m.group(1)):
            return self._send(200, self.backend.task(m.group(1)))
        raise HTTPError(404, "not found")

    def _post(self, path):
        self._require_token()
        body = self._json_body(MAX_AUDIO_BODY if path == "/api/stt" else MAX_BODY)
        if path == "/api/tasks":
            q = str(body.get("query", "")).strip()
            if not q or len(q) > 4000:
                raise HTTPError(400, "Write what the agent should do (up to 4000 characters).")
            return self._send(200, self.backend.start(q))
        if path == "/api/setup":
            return self._send(200, self.backend.setup())
        if path == "/api/config":
            if body.get("reset") is True:
                self.config.reset()
                return self._send(200, self._config_view())
            _, errors = self.config.update(body.get("settings", {}))
            if errors:
                raise HTTPError(400, "Some settings weren't valid.", fields=errors)
            return self._send(200, self._config_view())
        if path == "/api/chat":
            return self._chat(body)
        if path == "/api/stt":
            return self._stt(body)
        if path == "/api/tts":
            text = str(body.get("text", "")).strip()[:MAX_TEXT]
            v = self.config.section("voice")
            audio = self.voice.synthesize(text, body.get("voice") or v["voice"], body.get("speed", v["speed"]),
                                          v["style"]) if text else None
            if not audio:
                raise HTTPError(503, "natural voice unavailable")
            return self._send(200, audio, "audio/mpeg")
        m = re.match(r"^/api/tasks/([^/]+)/(respond|stop)$", path)
        if not m or not TASK_ID_RE.match(m.group(1)):
            raise HTTPError(404, "not found")
        tid, action = m.groups()
        if action == "stop":
            return self._send(200, self.backend.stop(tid))
        rid, decision, message = str(body.get("request_id", "")), body.get("decision"), body.get("message")
        if not TASK_ID_RE.match(rid) or (decision not in ("approve", "deny") and not message):
            raise HTTPError(400, "Choose approve or deny, or write a reply.")
        self._send(200, self.backend.respond(tid, rid, decision, None if decision else str(message)[:4000]))

    # ------------------------------------------------------------ handlers
    def _config_view(self):
        cfg = self.config.get()
        return {"settings": cfg, "address": address(cfg), "voice_ready": bool(self.voice.key()),
                "quiet_start": self.quiet_start, "version": __version__}

    def _stt(self, body):
        if not self.config.section("listening")["cloud_transcription"]:
            raise HTTPError(409, "cloud transcription is off")
        try:
            wav = base64.b64decode(str(body.get("audio", "")), validate=True)
        except (binascii.Error, ValueError):
            raise HTTPError(400, "audio must be base64")
        if not hearing.is_wav(wav) or len(wav) > hearing.MAX_AUDIO:
            raise HTTPError(400, "audio must be a WAV clip of up to 30 seconds")
        a = self.config.section("assistant")
        prompt = hearing.vocabulary_prompt(a["name"], a["wake_words"], str(body.get("last_said", ""))[:300])
        text = self.voice_stt(wav, prompt=prompt)
        if text is None:
            raise HTTPError(503, "transcription unavailable")
        return self._send(200, {"text": text})

    def voice_stt(self, wav, prompt):
        return hearing.transcribe(wav, prompt=prompt)

    def _chat(self, body):
        text = str(body.get("text", "")).strip()[:2000]
        if not text:
            raise HTTPError(400, "Say something first.")
        hist = body.get("history") if isinstance(body.get("history"), list) else []
        cfg = self.config.get()
        reply = brain.chat(text, hist, cfg=cfg, title=address(cfg), context=str(body.get("context", ""))[:600],
                           ambient=bool(body.get("ambient")))
        return self._send(200, reply)

    def _stream_tts(self):
        q = parse_qs(urlsplit(self.path).query)
        self._require_token(q.get("k", [""])[0])
        v = self.config.section("voice")
        text = q.get("t", [""])[0]
        path, live = self.voice.open(text, q.get("v", [v["voice"]])[0], q.get("s", [v["speed"]])[0], v["style"])
        if path:
            return self._send(200, path.read_bytes(), "audio/mpeg")
        if not live:
            raise HTTPError(503, "natural voice unavailable")
        # Pass audio through as it arrives, so playback starts before synthesis finishes.
        self.send_response(200)
        self.send_header("Content-Type", "audio/mpeg")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self._status = 200
        chunks = []
        with live:
            while True:
                chunk = live.read1(8192) if hasattr(live, "read1") else live.read(8192)
                if not chunk:
                    break
                chunks.append(chunk)
                self.wfile.write(chunk)
                self.wfile.flush()
        self.voice.save(live.cache_path, b"".join(chunks))
