"""Replay made-up replies through the scoring rules in conversation.py. No network, no key.

    python3 noca-console/evals/offline_replay.py

`make eval` asks the real model. This checks the scorer itself: each case in
offline_replies.json is a hand-written reply plus the problems the scorer should report for it.
The model call is replaced, so nothing is sent anywhere and no settings or keys are read.
It says nothing about how well the real model answers. Exits non-zero if the scorer disagrees.
"""
import contextlib
import io
import json
import re
import sys
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import conversation  # noqa: E402


def canned(reply):
    out = dict(reply)
    repeat = out.pop("repeat", None)
    if repeat:
        out["say"] = out["say"] * repeat
    return out


def score(case):
    """The problems conversation.run_case reports for one made-up reply."""
    with mock.patch.object(conversation.brain, "chat", return_value=canned(case["reply"])):
        row = (case["utterance"], case["want"], case.get("pattern"), case.get("opt", {}))
        return conversation.run_case(row, cfg=None, title="sir")["problems"]


def matches(problems, expected):
    return len(problems) == len(expected) and all(p.startswith(e) for p, e in zip(problems, expected))


def exit_code(right, wrong, bar):
    """What conversation.main() returns for a run with this many passing and failing cases."""
    rows = [("made-up pass %d" % i, "reply", None, {}) for i in range(right)]
    rows += [("made-up fail %d" % i, "task", None, {}) for i in range(wrong)]
    with mock.patch.object(conversation.brain, "chat", return_value={"action": "reply", "say": "Yes."}), \
            mock.patch.object(conversation, "Config"), \
            mock.patch.object(conversation, "address", return_value="sir"), \
            mock.patch.object(conversation, "CASES", rows), \
            mock.patch.object(sys, "argv", ["conversation.py", "--bar", str(bar)]), \
            contextlib.redirect_stdout(io.StringIO()):
        return conversation.main()


def live_case_errors():
    """Typos in the live cases would only show up in a paid run, so look for them here."""
    errors = []
    for text, want, pattern, opt in conversation.CASES:
        if not set(want.split("|")) <= {"reply", "task", "ignore"}:
            errors.append("%r: unknown action %r" % (text, want))
        if set(opt) - {"search", "ambient", "history", "now"}:
            errors.append("%r: unknown option" % text)
        try:
            re.compile(pattern or "")
        except re.error as e:
            errors.append("%r: bad pattern (%s)" % (text, e))
    return errors


def main():
    data = json.loads((HERE / "offline_replies.json").read_text())
    print(data["label"] + "\n")
    checks = []
    for case in data["cases"]:
        got = score(case)
        checks.append((case["name"], matches(got, case["expect"]), "got %s" % got))
    for right, wrong, bar, want in ((9, 1, 0.9, 0), (8, 2, 0.9, 1), (1, 1, 0.5, 0)):
        got = exit_code(right, wrong, bar)
        checks.append(("%d of %d with bar %s exits %d" % (right, right + wrong, bar, want),
                       got == want, "got exit %s" % got))
    errors = live_case_errors()
    checks.append(("%d live cases are well formed" % len(conversation.CASES), not errors, "; ".join(errors)))
    for name, ok, detail in checks:
        print("%s  %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else "  (%s)" % detail))
    passed = sum(ok for _, ok, _ in checks)
    print("\n%d/%d scorer checks passed (offline, made-up data)" % (passed, len(checks)))
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
