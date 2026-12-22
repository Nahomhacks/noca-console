import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from noca_console.voice import Voice, clamp_speed

from .stub import Stub

STYLE = "calm"


class VoiceTest(unittest.TestCase):
    def setUp(self):
        self.cache = Path(tempfile.mkdtemp())

    def test_no_key_and_nothing_cached_means_unavailable(self):
        v = Voice(self.cache, key=lambda: "")
        self.assertEqual(v.open("Hello", "cedar", 1.0, STYLE), (None, None))
        self.assertIsNone(v.synthesize("Hello", "cedar", 1.0, STYLE))

    def test_empty_text(self):
        self.assertEqual(Voice(self.cache, key=lambda: "k").open("  ", "cedar", 1.0, STYLE), (None, None))

    def test_synthesizes_once_then_serves_from_cache(self):
        stub = Stub(lambda p, b: (200, "audio/mpeg", b"ID3-fake-mp3"))
        try:
            v = Voice(self.cache, key=lambda: "sk-test", url=stub.url + "/v1/audio/speech")
            self.assertEqual(v.synthesize("Hello", "cedar", 1.0, STYLE), b"ID3-fake-mp3")
            path, live = v.open("Hello", "cedar", 1.0, STYLE)
        finally:
            stub.close()
        self.assertIsNotNone(path)
        self.assertIsNone(live)
        self.assertEqual(len(stub.requests), 1)
        _, headers, body = stub.requests[0]
        self.assertEqual(headers["Authorization"], "Bearer sk-test")
        sent = json.loads(body)
        self.assertEqual((sent["voice"], sent["instructions"], sent["input"]), ("cedar", STYLE, "Hello"))

    def test_unknown_voice_and_wild_speed_are_clamped(self):
        stub = Stub(lambda p, b: (200, "audio/mpeg", b"x"))
        try:
            Voice(self.cache, key=lambda: "k", url=stub.url).synthesize("Hi", "darth", 9, STYLE)
        finally:
            stub.close()
        sent = json.loads(stub.requests[0][2])
        self.assertEqual((sent["voice"], sent["speed"]), ("cedar", 1.25))
        self.assertEqual(clamp_speed("fast"), 1.0)

    def test_cache_key_depends_on_every_input(self):
        v = Voice(self.cache, key=lambda: "")
        base = v.cache_path("Hi", "cedar", 1.0, STYLE)
        for other in (("Hey", "cedar", 1.0, STYLE), ("Hi", "fable", 1.0, STYLE),
                      ("Hi", "cedar", 1.1, STYLE), ("Hi", "cedar", 1.0, "brisk")):
            self.assertNotEqual(base, v.cache_path(*other))

    def test_trim_removes_least_recently_used_first(self):
        v = Voice(self.cache, limit=25, key=lambda: "")
        now = time.time()
        for i, name in enumerate(("old", "mid", "new")):
            p = self.cache / (name + ".mp3")
            p.write_bytes(b"x" * 10)
            os.utime(p, (now - 100 + i * 10, now - 100 + i * 10))
        v.trim()
        self.assertEqual(sorted(p.stem for p in self.cache.glob("*.mp3")), ["mid", "new"])

    def test_upstream_failure_is_unavailable(self):
        stub = Stub(lambda p, b: (401, "application/json", b"{}"))
        try:
            out = Voice(self.cache, key=lambda: "bad", url=stub.url).open("Hi", "cedar", 1.0, STYLE)
        finally:
            stub.close()
        self.assertEqual(out, (None, None))


if __name__ == "__main__":
    unittest.main()
