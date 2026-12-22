"""Parts of the page's speech handling, run in macOS's own JavaScript engine (osascript -l JavaScript).

The echo filter decides whether the microphone heard the user or the assistant's own voice through
the speakers; the command matcher decides which sentences are built-in commands and which go to
the model. Mistakes in either are what make a voice assistant feel like it misunderstands you.
"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

APP_JS = Path(__file__).resolve().parent.parent / "web" / "app.js"


def run_js(body, start_marker="// What NOCA said lately", end_marker="function setSpeaking(on) {"):
    src = APP_JS.read_text()
    start, end = src.index(start_marker), src.index(end_marker)
    script = "var performance = { now: () => Date.now() };\n" + src[start:end] + body
    out = subprocess.run(["osascript", "-l", "JavaScript", "-e", script], capture_output=True, text=True, timeout=20)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


@unittest.skipUnless(shutil.which("osascript"), "needs macOS")
class EchoFilterTest(unittest.TestCase):
    def test_own_words_are_echoes_and_answers_are_not(self):
        result = run_js("""
            said.push({ words: wordsOf("Welcome back, sir. Systems nominal. Awaiting your instructions."), at: Date.now() });
            said.push({ words: wordsOf("Before I go ahead, sir: I'd like to click the Firefox icon. Shall I proceed?"), at: Date.now() });
            JSON.stringify(Object.fromEntries([
              "Welcome back, sir", "systems nominal", "click the Firefox icon",
              "yes, go ahead, sir", "no thanks", "Okay, proceed", "Open Safari and check the news", ""
            ].map((t) => [t, isEcho(t)])));
        """)
        self.assertEqual(result, {
            "Welcome back, sir": True, "systems nominal": True, "click the Firefox icon": True,
            "yes, go ahead, sir": False, "no thanks": False, "Okay, proceed": False,
            "Open Safari and check the news": False, "": False,
        })

    def test_old_lines_expire(self):
        result = run_js("""
            said.push({ words: wordsOf("Welcome back, sir."), at: Date.now() - 25000 });
            JSON.stringify(isEcho("Welcome back"));
        """)
        self.assertIs(result, False)


@unittest.skipUnless(shutil.which("osascript"), "needs macOS")
class CommandTest(unittest.TestCase):
    def commands(self, sentences, has_task=False):
        body = "JSON.stringify(%s.map((t) => localCommand(t, %s)));" % (json.dumps(sentences), "true" if has_task else "false")
        return dict(zip(sentences, run_js(body, "const COMMANDS = [", "async function handleSpoken(")))

    def test_whole_sentence_commands(self):
        self.assertEqual(self.commands(["What time is it?", "Hello.", "Thank you very much!", "Help",
                                        "Mute.", "Go full screen", "What\u2019s the date?", "Okay, new task please"]),
                         {"What time is it?": "time", "Hello.": "hello", "Thank you very much!": "thanks", "Help": "help",
                          "Mute.": "mute", "Go full screen": "fullscreen", "What\u2019s the date?": "date",
                          "Okay, new task please": "new"})

    def test_longer_requests_go_to_the_model(self):
        sentences = ["Hey, what's two plus two?", "Help me find a flight to Boston.", "Clear the browser cache.",
                     "What are you doing?", "Quiet down the music on your computer.", "Status of my Amazon order",
                     "What time is it in Tokyo?", "Thanks, and can you also open Safari?", "Hi, how are you?"]
        self.assertEqual(set(self.commands(sentences).values()), {None})

    def test_task_commands_only_while_a_task_runs(self):
        self.assertEqual(self.commands(["Stop the task", "Status report"]), {"Stop the task": None, "Status report": None})
        self.assertEqual(self.commands(["Stop the task", "Status report", "Stop it"], has_task=True),
                         {"Stop the task": "stop", "Status report": "status", "Stop it": "stop"})


if __name__ == "__main__":
    unittest.main()
