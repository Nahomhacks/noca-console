import json
import struct
import unittest

from noca_console import brain, hearing

from .stub import Stub


def wav(seconds=0.5, rate=16000):
    pcm = b"\x10\x00" * int(seconds * rate)
    return (b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
            + b"data" + struct.pack("<I", len(pcm)) + pcm)


class HearingTest(unittest.TestCase):
    def test_only_real_wav_clips_are_sent(self):
        self.assertTrue(hearing.is_wav(wav()))
        self.assertFalse(hearing.is_wav(b"RIFF\x00\x00\x00\x00WAVE"))  # no audio in it
        self.assertFalse(hearing.is_wav(b"ID3" + b"\x00" * 9000))
        self.assertIsNone(hearing.transcribe(b"junk", key="sk-test"))
        self.assertIsNone(hearing.transcribe(wav(31), key="sk-test"))  # longer than 30 s
        self.assertIsNone(hearing.transcribe(wav(), key=""))           # no key: stay on-device

    def test_prompt_primes_names_and_context(self):
        p = hearing.vocabulary_prompt("NOCA", ["noca", "jarvis"], "Shall I proceed?")
        self.assertIn("NOCA, jarvis", p)
        self.assertIn("pronounced Noka", p)
        self.assertIn("Shall I proceed?", p)
        self.assertNotIn("pronounced", hearing.vocabulary_prompt("Atlas", ["atlas"]))

    def test_round_trip(self):
        stub = Stub(lambda path, body: (200, "application/json", json.dumps({"text": " Open Safari. "}).encode()))
        try:
            clip = wav()
            out = hearing.transcribe(clip, prompt="Names: NOCA", key="sk-test", url=stub.url + "/v1/audio/transcriptions")
        finally:
            stub.close()
        self.assertEqual(out, "Open Safari.")
        path, headers, body = stub.requests[0]
        self.assertEqual(headers.get("Authorization"), "Bearer sk-test")
        self.assertIn(b'name="model"\r\n\r\ngpt-4o-mini-transcribe', body)
        self.assertIn(b"Names: NOCA", body)
        self.assertIn(clip, body)

    def test_failure_is_none(self):
        stub = Stub(lambda path, body: (500, "text/plain", b"boom"))
        try:
            self.assertIsNone(hearing.transcribe(wav(), key="sk-test", url=stub.url))
        finally:
            stub.close()


class FragmentTest(unittest.TestCase):
    def test_overheard_fragments_never_reach_the_model(self):
        for t in ("Okay so", "Hmm.", "yeah", "So I was thinking that we could maybe", "and then the", ""):
            self.assertTrue(brain.overheard_fragment(t), t)
        for t in ("What time is it in Tokyo?", "Open Safari and check the news.", "Is it going to rain?",
                  "What's the weather like?", "Set a timer for ten minutes."):
            self.assertFalse(brain.overheard_fragment(t), t)


if __name__ == "__main__":
    unittest.main()
