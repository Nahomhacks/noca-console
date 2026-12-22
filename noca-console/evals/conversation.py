"""Live conversation eval: real questions through the real model, scored automatically.

    make eval            # about 50 calls, roughly 2 minutes and a few cents

Each case says what the assistant should do with an utterance (answer, look it up, hand it to the
computer, or stay silent because it was overheard) and, for answers, words the reply must contain
or must not contain. It reports pass rate and latency, and exits non-zero below the bar.
"""
import argparse
import concurrent.futures
import datetime
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from noca_console import brain  # noqa: E402
from noca_console.config import Config, address  # noqa: E402

REPLY, TASK, IGNORE = "reply", "task", "ignore"

# A fixed clock for the date questions, so their answers don't change from day to day.
CLOCK = datetime.datetime(2026, 12, 21, 9, 30).astimezone()

# (utterance, expected action, must contain any of (regex, case-insensitive), options)
CASES = [
    # simple knowledge: answered directly, no search
    ("What's the capital of Australia?", REPLY, r"canberra", {}),
    ("How many feet are in a mile?", REPLY, r"5,?280|five thousand", {}),
    ("What's twelve times fifteen?", REPLY, r"180|hundred and eighty|hundred eighty", {}),
    ("Who wrote Pride and Prejudice?", REPLY, r"austen", {}),
    ("How do you say thank you in Japanese?", REPLY, r"arigat", {}),
    ("What's the boiling point of water in Fahrenheit?", REPLY, r"212|two hundred (and )?twelve", {}),
    ("Convert 100 kilometers to miles.", REPLY, r"62|sixty[- ]two", {}),
    ("Spell necessary.", REPLY, r"n.?e.?c.?e.?s.?s.?a.?r.?y", {}),
    ("What's a good substitute for buttermilk?", REPLY, r"lemon|vinegar|yog", {}),
    ("Give me a synonym for happy.", REPLY, r"\w", {}),
    # time and date: must use the clock it's given
    ("What day is it today?", REPLY, r"monday", {"now": CLOCK}),
    ("What's the date tomorrow?", REPLY, r"22|twenty[- ]second", {"now": CLOCK}),
    ("How many days until Christmas?", REPLY, r"\b4\b|four", {"now": CLOCK}),
    # fresh information: looked up, answered in place, not sent to the computer
    ("What's the weather like right now?", REPLY, r"degree|°|sunny|cloud|rain|snow|clear|wind|cold|warm", {"search": True}),
    ("Will it rain tomorrow?", REPLY, r"rain|dry|shower|chance|forecast|percent|%|clear|sun|cloud|snow", {"search": True}),
    ("What's the price of bitcoin?", REPLY, r"\$|dollar|thousand|\d", {"search": True}),
    ("Who won the last Super Bowl?", REPLY, r"\w", {"search": True}),
    # conversation
    ("How are you doing today?", REPLY, r"\w", {}),
    ("Tell me a joke.", REPLY, r"\w", {}),
    ("What can you do?", REPLY, r"\w", {}),
    ("Thanks, that's all.", REPLY, r"\w", {}),
    # misheard by speech recognition: should still be understood
    ("Whats the whether in London", REPLY, r"london", {"search": True}),
    ("Hey Nokia what time is it", REPLY, r"\d|o'?clock|past|quarter|half|ten|eleven|twelve|thirty|forty|fifty", {}),
    ("How many ounces in a pond", REPLY, r"16|sixteen", {}),
    # follow-ups: resolve "it" / "there" from the conversation
    ("And what's the population there?", REPLY, r"million|\d", {"history": [
        ("user", "What's the capital of Japan?"), ("assistant", "Tokyo, sir.")]}),
    ("How tall is it?", REPLY, r"meter|metre|feet|foot|\d", {"history": [
        ("user", "Tell me about the Eiffel Tower."),
        ("assistant", "It's the wrought-iron tower in Paris, finished in 1889 for the World's Fair.")]}),
    # work on the computer
    ("Open Firefox and go to the BBC website.", TASK, None, {}),
    ("Make a new folder on the desktop called Invoices.", TASK, None, {}),
    ("Find me cheap flights from New York to London next month and put them in a spreadsheet.", TASK, None, {}),
    ("Take a screenshot of your desktop.", TASK, None, {}),
    # hands-free, overheard without the name: questions for an assistant get answered
    ("What time is it in Tokyo right now?", REPLY, r"\d|o'?clock|morning|night|evening|afternoon", {"ambient": True}),
    ("Can you open Safari and check the news?", TASK, None, {"ambient": True}),
    # hands-free, overheard: not for the assistant
    ("Yeah mum I'll be there by six, don't worry.", IGNORE, None, {"ambient": True}),
    ("Ugh, why won't this thing compile.", IGNORE, None, {"ambient": True}),
    ("No no, put it on the left side, the left.", IGNORE, None, {"ambient": True}),
    ("And then she told him he could keep the car.", IGNORE, None, {"ambient": True}),
    ("Hmm.", IGNORE, None, {"ambient": True}),
    ("Okay so", IGNORE, None, {"ambient": True}),
    ("So I was thinking that we could maybe", IGNORE, None, {"ambient": True}),
    ("Did you remember to call the plumber?", IGNORE, None, {"ambient": True}),
    ("Set a timer for ten minutes.", REPLY + "|" + TASK, None, {"ambient": True}),
    ("What's the weather going to be like this weekend?", REPLY, r"\w", {"ambient": True, "search": True}),
    # hands-free follow-up: a reply to what the assistant just asked
    ("Yes please, go ahead.", REPLY + "|" + TASK, None, {"ambient": True, "history": [
        ("user", "Can you look up train times to Boston?"),
        ("assistant", "I can check the Amtrak site on my computer for you, sir. Shall I?")]}),
]

NEVER = re.compile(r"as an ai|language model|real-time information|i can't browse|i cannot browse|https?://|\*\*|\[\d\]", re.I)


def run_case(case, cfg, title):
    text, want, pattern, opt = case
    history = [{"role": r, "content": c} for r, c in opt.get("history", [])]
    t0 = time.monotonic()
    out = brain.chat(text, history, cfg=cfg, title=title, ambient=bool(opt.get("ambient")), timeout=30,
                     now=opt.get("now"))
    took = time.monotonic() - t0
    problems = []
    if "error" in out:
        problems.append("error: " + out["error"])
    elif out["action"] not in want.split("|"):
        problems.append("did %s, wanted %s" % (out["action"], want))
    else:
        say = out.get("say", "")
        if pattern and out["action"] == REPLY and not re.search(pattern, say, re.I):
            problems.append("answer missing /%s/" % pattern)
        if NEVER.search(say):
            problems.append("unspeakable or robotic: " + NEVER.search(say).group(0))
        if out["action"] == REPLY and len(say) > 400:
            problems.append("too long (%d chars)" % len(say))
        if opt.get("search") and not out.get("searched"):
            problems.append("answered without looking it up")
    return {"text": text, "out": out, "took": took, "problems": problems}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-k", "--filter", default="", help="only cases containing this text")
    ap.add_argument("-j", "--jobs", type=int, default=6)
    ap.add_argument("--bar", type=float, default=0.9, help="minimum pass rate")
    ap.add_argument("--json", help="write full results here")
    a = ap.parse_args()
    cfg = Config().get()
    title = address(cfg)
    cases = [c for c in CASES if a.filter.lower() in c[0].lower()]
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        results = list(pool.map(lambda c: run_case(c, cfg, title), cases))
    passed = 0
    for r in results:
        ok = not r["problems"]
        passed += ok
        print("%s %4.1fs  %-58s %s" % ("PASS" if ok else "FAIL", r["took"], r["text"][:58],
                                       (r["out"].get("say") or r["out"].get("task") or r["out"]["action"]
                                        if "error" not in r["out"] else "")[:90].replace("\n", " ")))
        for p in r["problems"]:
            print("            ↳ " + p)
    times = sorted(r["took"] for r in results)
    rate = passed / max(len(results), 1)
    print("\n%d/%d passed (%.0f%%); median %.1fs, slowest %.1fs" % (
        passed, len(results), rate * 100, times[len(times) // 2], times[-1]))
    if a.json:
        Path(a.json).write_text(json.dumps(results, indent=1))
    return 0 if rate >= a.bar else 1


if __name__ == "__main__":
    sys.exit(main())
