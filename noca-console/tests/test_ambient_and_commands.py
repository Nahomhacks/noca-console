"""Overheard-speech filters, spoken-text cleanup and the local router fallback.

"Commands" here are the things said to the assistant; everything runs against local stubs.
"""
import json
import unittest
from unittest import mock

from noca_console import brain
from noca_console.config import DEFAULTS, merge

from .stub import Stub, chat_reply


class HangingAndFillerTest(unittest.TestCase):
    def assert_dropped(self, *sentences):
        for s in sentences:
            with self.subTest(s):
                self.assertTrue(brain.overheard_fragment(s))

    def assert_kept(self, *sentences):
        for s in sentences:
            with self.subTest(s):
                self.assertFalse(brain.overheard_fragment(s))

    def test_nothing_and_fillers_are_dropped(self):
        self.assert_dropped("", "   ", "...", "123", "Hmm.", "Okay so", "yeah, yeah", "Oh wow!", "What?")

    def test_sentences_that_trail_off_are_dropped(self):
        self.assert_dropped("So I was thinking that we could maybe", "Can you open the",
                            "I went to the shop and", "remind me to, um", "It's sort of...")

    def test_case_and_punctuation_do_not_matter(self):
        self.assert_dropped("OKAY.", "Put it IN THE")

    def test_complete_requests_are_kept(self):
        self.assert_kept("What time is it in Tokyo", "Open Safari", "Yes please, go ahead.",
                         "okay open the browser")

    def test_a_question_mark_keeps_a_trailing_preposition(self):
        self.assert_kept("Where are you from?", "What is this for?  ")

    def test_polite_and_indirect_requests_are_kept(self):
        # Speech recognition often leaves the question mark off, and these are finished sentences.
        self.assert_kept("Open Safari please", "Tell me what time it is")

    def test_a_dropped_fragment_never_reaches_a_model(self):
        with mock.patch.object(brain, "_post", side_effect=AssertionError("called a model")) as post:
            out = brain.chat("So I was thinking that", [], cfg=DEFAULTS, title="sir", ambient=True, key="sk-test")
        self.assertEqual(out, {"action": "ignore"})
        post.assert_not_called()


class SpokenCleanupTest(unittest.TestCase):
    def check(self, raw, spoken):
        self.assertEqual(brain.speakable(raw), spoken)

    def test_markdown_emphasis_code_and_headings(self):
        self.check("## Today\n**Bold**, _soft_ and `code`.", "Today Bold, soft and code.")

    def test_bullets_become_one_line(self):
        self.check("- One.\n- Two.\n\n• Three.", "One. Two. Three.")

    def test_hyphens_inside_a_sentence_survive(self):
        self.check("A well-known sixty-two - roughly.", "A well-known sixty-two - roughly.")

    def test_parenthesised_citations_disappear(self):
        self.check("Rain is likely ([BBC](https://bbc.co.uk/weather)).", "Rain is likely.")

    def test_numbered_citations_disappear(self):
        self.check("It opened in 1889 [1] [12].", "It opened in 1889.")

    def test_inline_links_keep_their_words(self):
        self.check("Read [the guide](https://example.com/g) first.", "Read the guide first.")

    def test_urls_in_parentheses_are_dropped(self):
        self.check("The docs (https://example.com/a) are clear.", "The docs are clear.")

    def test_empty_input(self):
        self.check(None, "")
        self.check("", "")

    def test_programming_language_names_keep_their_sharp(self):
        self.check("I'd write it in C# rather than C.", "I'd write it in C# rather than C.")


class RouterFallbackTest(unittest.TestCase):
    def cfg(self, router):
        return merge(DEFAULTS, {"agent": {"router_url": router + "/v1/chat/completions"}})

    def chat(self, router_respond, *, openai_respond=None, text="open firefox", key="sk-test", **kw):
        """One turn against local stubs. Returns (result, router stub)."""
        openai = Stub(openai_respond or (lambda p, b: (500, "application/json", b"{}")))
        router = Stub(router_respond)
        try:
            out = brain.chat(text, kw.pop("history", []), cfg=self.cfg(router.url), title="sir", key=key,
                             url=openai.url + "/v1/responses", timeout=5, **kw)
        finally:
            openai.close()
            router.close()
        return out, router

    def test_unusable_openai_answers_fall_back(self):
        bad = {"not json": b"<html>nope</html>", "error field": b'{"error":{"message":"quota"}}'}
        for label, payload in bad.items():
            with self.subTest(label):
                out, router = self.chat(chat_reply({"action": "reply", "say": "Hello."}),
                                        openai_respond=lambda p, b, data=payload: (200, "application/json", data))
                self.assertEqual(out, {"action": "reply", "say": "Hello."})
                self.assertEqual(len(router.requests), 1)

    def test_unreachable_openai_falls_back(self):
        router = Stub(chat_reply({"action": "reply", "say": "Hello."}))
        try:
            out = brain.chat("hello", [], cfg=self.cfg(router.url), title="sir", key="sk-test",
                             url="http://127.0.0.1:19/v1/responses", timeout=5)
        finally:
            router.close()
        self.assertEqual(out["say"], "Hello.")

    def test_computer_jobs_work_through_the_router(self):
        out, _ = self.chat(chat_reply({"action": "task", "say": "**On it.**", "task": "Open Firefox"}))
        self.assertEqual(out, {"action": "task", "say": "On it.", "task": "Open Firefox"})

    def test_router_gets_history_but_never_the_openai_key(self):
        history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "Evening."}]
        _, router = self.chat(chat_reply({"action": "reply", "say": "ok"}), history=history)
        path, headers, raw = router.requests[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertNotIn("Authorization", headers)
        self.assertNotIn(b"sk-test", raw)
        self.assertEqual(json.loads(raw)["messages"][1:3], history)

    def test_overheard_chatter_stays_silent_through_the_router(self):
        for content in ({"action": "ignore"}, "I am not JSON"):
            with self.subTest(content=content):
                out, router = self.chat(chat_reply(content), text="put it on the left side", ambient=True)
                self.assertEqual(out, {"action": "ignore"})
                self.assertIn("HANDS-FREE", json.loads(router.requests[0][2])["messages"][0]["content"])

    def test_a_malformed_router_answer_is_an_error_not_a_crash(self):
        for payload in (b"{}", b'{"choices":[]}', b"oops"):
            with self.subTest(payload):
                out, _ = self.chat(lambda p, b, data=payload: (200, "application/json", data))
                self.assertIn("error", out)


if __name__ == "__main__":
    unittest.main()
