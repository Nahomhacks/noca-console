import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from noca_console import config
from noca_console.config import DEFAULTS, Config, address, openai_key, read_keys, validate_patch


class ValidateTest(unittest.TestCase):
    def test_defaults_pass_their_own_schema(self):
        clean, errors = validate_patch(DEFAULTS)
        self.assertEqual(errors, {})
        self.assertEqual(clean, DEFAULTS)

    def test_rejects_unknown_sections_and_keys(self):
        _, errors = validate_patch({"nope": {}, "voice": {"loudness": 11}})
        self.assertIn("nope", errors)
        self.assertIn("voice.loudness", errors)

    def test_reports_each_bad_value(self):
        _, errors = validate_patch({
            "voice": {"speed": 3, "voice": "darth", "engine": True},
            "appearance": {"theme": "pink", "captions": "yes"},
            "assistant": {"name": "", "wake_words": []},
        })
        for key in ("voice.speed", "voice.voice", "voice.engine", "appearance.theme",
                    "appearance.captions", "assistant.name", "assistant.wake_words"):
            self.assertIn(key, errors)

    def test_booleans_are_not_numbers(self):
        _, errors = validate_patch({"voice": {"speed": True}})
        self.assertIn("voice.speed", errors)

    def test_cleans_text_and_wake_words(self):
        clean, errors = validate_patch({"assistant": {"name": "  Atlas ", "wake_words": ["Atlas", " Hey Atlas "]}})
        self.assertEqual(errors, {})
        self.assertEqual(clean["assistant"], {"name": "Atlas", "wake_words": ["atlas", "hey atlas"]})

    def test_router_must_stay_on_this_machine(self):
        _, errors = validate_patch({"agent": {"router_url": "http://evil.example.com:8090/v1/chat"}})
        self.assertIn("agent.router_url", errors)
        clean, errors = validate_patch({"agent": {"router_url": "http://127.0.0.1:9000/v1/chat/completions"}})
        self.assertEqual(errors, {})

    def test_sandbox_names_cannot_smuggle_arguments(self):
        _, errors = validate_patch({"agent": {"sandbox": "--rm"}})
        self.assertIn("agent.sandbox", errors)


class ConfigStoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / "config.json"

    def test_missing_file_means_defaults(self):
        self.assertEqual(Config(self.path).get(), DEFAULTS)

    def test_update_saves_only_what_differs(self):
        cfg = Config(self.path)
        data, errors = cfg.update({"appearance": {"theme": "ember"}, "voice": {"speed": DEFAULTS["voice"]["speed"]}})
        self.assertEqual(errors, {})
        self.assertEqual(data["appearance"]["theme"], "ember")
        self.assertEqual(json.loads(self.path.read_text()), {"appearance": {"theme": "ember"}})
        self.assertEqual(Config(self.path).get()["appearance"]["theme"], "ember")

    def test_invalid_update_changes_nothing(self):
        cfg = Config(self.path)
        data, errors = cfg.update({"appearance": {"theme": "ember", "layout": "sideways"}})
        self.assertIsNone(data)
        self.assertIn("appearance.layout", errors)
        self.assertEqual(cfg.get()["appearance"]["theme"], "arc")
        self.assertFalse(self.path.exists())

    def test_bad_values_in_file_fall_back_to_defaults(self):
        self.path.write_text(json.dumps({"appearance": {"theme": "pink", "layout": "full"}}))
        data = Config(self.path).get()
        self.assertEqual(data["appearance"]["theme"], "arc")
        self.assertEqual(data["appearance"]["layout"], "full")

    def test_unreadable_file_falls_back_to_defaults(self):
        self.path.write_text("{ not json")
        self.assertEqual(Config(self.path).get(), DEFAULTS)

    def test_reset(self):
        cfg = Config(self.path)
        cfg.update({"assistant": {"name": "Atlas"}})
        self.assertEqual(cfg.reset(), DEFAULTS)
        self.assertEqual(json.loads(self.path.read_text()), {})

    def test_get_returns_a_copy(self):
        cfg = Config(self.path)
        cfg.get()["assistant"]["name"] = "Mutated"
        self.assertEqual(cfg.get()["assistant"]["name"], "NOCA")


class HelpersTest(unittest.TestCase):
    def test_address(self):
        cfg = config.merge(DEFAULTS, {"assistant": {"address_as": "name", "user_name": "Sam"}})
        self.assertEqual(address(cfg), "Sam")
        cfg = config.merge(DEFAULTS, {"assistant": {"address_as": "none"}})
        self.assertEqual(address(cfg), "")
        self.assertEqual(address(DEFAULTS), "sir")

    def test_read_keys(self):
        f = Path(tempfile.mkdtemp()) / "keys.env"
        f.write_text("# comment\nexport OPENAI_API_KEY='sk-test'\nANTHROPIC_API_KEY=abc\nOTHER=1\n")
        self.assertEqual(read_keys(f), {"OPENAI_API_KEY": "sk-test", "ANTHROPIC_API_KEY": "abc"})
        self.assertEqual(read_keys(f.parent / "missing.env"), {})

    def test_environment_key_overrides_the_file(self):
        f = Path(tempfile.mkdtemp()) / "keys.env"
        f.write_text("OPENAI_API_KEY=sk-test\n")
        self.assertEqual(openai_key(f), "sk-test")
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "abc"}):
            self.assertEqual(openai_key(f), "abc")


if __name__ == "__main__":
    unittest.main()
