"""Natural voice: OpenAI text-to-speech with a bounded on-disk cache.

The API key is read on this Mac and never sent to the page. Finished audio is
cached, so a phrase NOCA has said before plays instantly; the cache is trimmed
to a fixed size, oldest first.
"""
import hashlib
import json
import logging
import os
import threading
import urllib.error
import urllib.request
from pathlib import Path

from .config import DATA_DIR, NATURAL_VOICES, openai_key

log = logging.getLogger("noca.voice")

TTS_URL = "https://api.openai.com/v1/audio/speech"
TTS_MODEL = "gpt-4o-mini-tts"
CACHE_DIR = DATA_DIR / "tts-cache"
CACHE_LIMIT = 150 * 1024 * 1024  # bytes
MAX_TEXT = 1500


def clamp_speed(speed):
    try:
        speed = float(speed)
    except (TypeError, ValueError):
        return 1.0
    return min(1.25, max(0.8, speed))


class Voice:
    def __init__(self, cache_dir=CACHE_DIR, limit=CACHE_LIMIT, key=openai_key, url=TTS_URL):
        self.cache_dir = Path(cache_dir)
        self.limit = limit
        self.key = key
        self.url = url
        self._prune_lock = threading.Lock()

    def cache_path(self, text, voice, speed, style):
        digest = hashlib.sha256(("v4|%s|%.2f|%s|%s" % (voice, speed, style, text)).encode()).hexdigest()
        return self.cache_dir / (digest + ".mp3")

    def open(self, text, voice, speed, style):
        """(cached_path, None) when cached, (None, live_response) to stream, or (None, None) if unavailable."""
        text = (text or "").strip()[:MAX_TEXT]
        key = self.key()
        if not text:
            return None, None
        voice = voice if voice in NATURAL_VOICES else "cedar"
        speed = clamp_speed(speed)
        path = self.cache_path(text, voice, speed, style)
        if path.exists():
            try:
                os.utime(path)  # mark as recently used for the trim
            except OSError:
                pass
            return path, None
        if not key:
            return None, None
        req = urllib.request.Request(self.url, data=json.dumps({
            "model": TTS_MODEL, "voice": voice, "input": text, "instructions": style,
            "speed": speed, "response_format": "mp3"}).encode(),
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        try:
            live = urllib.request.urlopen(req, timeout=30)
        except (urllib.error.URLError, OSError) as e:
            log.warning("speech synthesis failed: %s", getattr(e, "code", type(e).__name__))
            return None, None
        live.cache_path = path
        return None, live

    def synthesize(self, text, voice, speed, style):
        """The whole mp3, or None. Used to warm the cache."""
        path, live = self.open(text, voice, speed, style)
        if path:
            return path.read_bytes()
        if not live:
            return None
        with live:
            audio = live.read()
        self.save(live.cache_path, audio)
        return audio

    def save(self, path, audio):
        if not audio:
            return
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".%d.tmp" % threading.get_ident())
        tmp.write_bytes(audio)
        tmp.replace(path)
        self.trim()

    def trim(self):
        """Keep the cache under its limit by removing the least recently used files."""
        if not self._prune_lock.acquire(blocking=False):
            return
        try:
            files = [(p.stat().st_mtime, p.stat().st_size, p) for p in self.cache_dir.glob("*.mp3")]
            total = sum(size for _, size, _ in files)
            for _, size, p in sorted(files):
                if total <= self.limit:
                    break
                try:
                    p.unlink()
                    total -= size
                except OSError:
                    pass
        finally:
            self._prune_lock.release()
