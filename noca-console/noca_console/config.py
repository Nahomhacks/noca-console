"""User settings: one JSON file, checked against a schema, with safe defaults.

Everything a user can customize lives in ~/.config/noca/config.json. The file is
optional; anything missing or invalid falls back to its default, so a typo can
never stop NOCA from starting. API keys are not settings: they stay in keys.env
next to it and are never returned to the page.
"""
import copy
import json
import logging
import os
import re
import threading
from pathlib import Path

log = logging.getLogger("noca.config")

CONFIG_DIR = Path(os.environ.get("NOCA_CONFIG_DIR") or Path.home() / ".config/noca")
CONFIG_FILE = CONFIG_DIR / "config.json"
KEYS_FILE = CONFIG_DIR / "keys.env"
DATA_DIR = Path(os.environ.get("NOCA_DATA_DIR") or Path.home() / ".local/state/noca")

THEMES = ("arc", "ember", "ion", "mono")
LAYOUTS = ("orb", "full")
NATURAL_VOICES = ("cedar", "marin", "fable", "ash", "onyx", "echo", "sage", "ballad", "verse",
                  "alloy", "coral", "nova", "shimmer")
ADDRESS = ("sir", "ma'am", "boss", "name", "none")

DEFAULT_PERSONALITY = (
    "A brilliant, quick, unflappable AI assistant, efficient and a step ahead, who speaks like a "
    "seasoned old English family butler: warm, mellow and fatherly, quietly devoted, with "
    "bone-dry wit, gentle sarcasm and the occasional affectionate word of caution when the user "
    "is about to do something reckless. Never gushing, never robotic.")

DEFAULT_VOICE_STYLE = (
    "Voice: an older English gentleman's gentleman, a seasoned family butler in his sixties. "
    "A warm, mellow, slightly weathered baritone with soft gravel; unhurried and fatherly. "
    "Accent: refined, old-school British received pronunciation. "
    "Tone: calm, kind and quietly devoted, with a dry, deadpan wit and the occasional gentle "
    "rebuke delivered with affection. Delivery: measured, softly spoken, natural pauses, never "
    "rushed, never theatrical. Sound like a real man talking to someone he has looked after for years.")


# ------------------------------------------------------------------ validators
# Each validator returns the cleaned value or raises ValueError with a message a
# person can act on.
def choice(*options):
    def check(v):
        if v not in options:
            raise ValueError("must be one of: %s" % ", ".join(options))
        return v
    return check


def number(lo, hi):
    def check(v):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ValueError("must be a number")
        if not lo <= v <= hi:
            raise ValueError("must be between %s and %s" % (lo, hi))
        return v
    return check


def boolean(v):
    if not isinstance(v, bool):
        raise ValueError("must be true or false")
    return v


def text(max_len, pattern=None, required=False):
    rx = re.compile(pattern) if pattern else None

    def check(v):
        if not isinstance(v, str):
            raise ValueError("must be text")
        v = v.strip()
        if required and not v:
            raise ValueError("can't be empty")
        if len(v) > max_len:
            raise ValueError("must be %d characters or fewer" % max_len)
        if rx and v and not rx.fullmatch(v):
            raise ValueError("contains characters that aren't allowed")
        return v
    return check


def words(max_items):
    one = text(20, r"[A-Za-z][A-Za-z '\-]{1,19}", required=True)

    def check(v):
        if not isinstance(v, list) or not v:
            raise ValueError("must be a list of at least one word")
        if len(v) > max_items:
            raise ValueError("can hold at most %d words" % max_items)
        return [one(w).lower() for w in v]
    return check


NAME = r"[A-Za-z0-9][A-Za-z0-9 .'\-]*"

SCHEMA = {
    "assistant": {
        "name": text(24, NAME, required=True),
        "address_as": choice(*ADDRESS),
        "user_name": text(40, NAME),
        "personality": text(1500, required=True),
        "wake_words": words(6),
        "home_city": text(60, r"[^\x00-\x1f<>{}]*"),
    },
    "voice": {
        "engine": choice("natural", "system"),
        "voice": choice(*NATURAL_VOICES),
        "speed": number(0.8, 1.25),
        "style": text(1200, required=True),
        "system_voice": text(80),
        "pitch": number(0.7, 1.2),
    },
    "listening": {
        "hands_free": boolean,
        "end_of_speech_ms": number(500, 2500),
        "conversation_window_s": number(0, 30),
        "cloud_transcription": boolean,
    },
    "appearance": {
        "theme": choice(*THEMES),
        "layout": choice(*LAYOUTS),
        "captions": boolean,
        "sounds": boolean,
        "startup_animation": boolean,
    },
    "agent": {
        "sandbox": text(63, r"[A-Za-z0-9][A-Za-z0-9._-]*", required=True),
        "chat_model": text(80, r"[A-Za-z0-9][A-Za-z0-9._/:-]*", required=True),
        "router_url": text(200, r"http://(127\.0\.0\.1|localhost):\d{2,5}/[A-Za-z0-9/._-]*", required=True),
        "answer_model": text(60, r"[a-z0-9][a-z0-9.-]*", required=True),
        "web_search": boolean,
    },
}

DEFAULTS = {
    "assistant": {"name": "NOCA", "address_as": "sir", "user_name": "",
                  "personality": DEFAULT_PERSONALITY, "wake_words": ["noca", "jarvis"], "home_city": ""},
    "voice": {"engine": "natural", "voice": "cedar", "speed": 0.95, "style": DEFAULT_VOICE_STYLE,
              "system_voice": "", "pitch": 1.0},
    "listening": {"hands_free": True, "end_of_speech_ms": 1000, "conversation_window_s": 9,
                  "cloud_transcription": True},
    "appearance": {"theme": "arc", "layout": "orb", "captions": True, "sounds": True,
                   "startup_animation": True},
    "agent": {"sandbox": os.environ.get("NOCA_SANDBOX", "my-agent"), "chat_model": "noca/general",
              "router_url": "http://127.0.0.1:8090/v1/chat/completions",
              "answer_model": "gpt-5.4-mini", "web_search": True},
}


def validate_patch(patch):
    """Check a partial settings object. Returns (clean, errors); errors maps "section.key" to a message."""
    clean, errors = {}, {}
    if not isinstance(patch, dict):
        return {}, {"": "settings must be an object"}
    for section, values in patch.items():
        fields = SCHEMA.get(section)
        if fields is None:
            errors[section] = "unknown section"
            continue
        if not isinstance(values, dict):
            errors[section] = "must be an object"
            continue
        for key, value in values.items():
            check = fields.get(key)
            if check is None:
                errors["%s.%s" % (section, key)] = "unknown setting"
                continue
            try:
                clean.setdefault(section, {})[key] = check(value)
            except ValueError as e:
                errors["%s.%s" % (section, key)] = str(e)
    return clean, errors


def merge(base, patch):
    out = copy.deepcopy(base)
    for section, values in patch.items():
        out.setdefault(section, {}).update(values)
    return out


class Config:
    """Thread-safe settings store backed by a JSON file."""

    def __init__(self, path=CONFIG_FILE):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._data = self._load()

    def _load(self):
        if not self.path.exists():
            return copy.deepcopy(DEFAULTS)
        try:
            raw = json.loads(self.path.read_text())
        except (OSError, ValueError) as e:
            log.warning("ignoring unreadable %s: %s", self.path, e)
            return copy.deepcopy(DEFAULTS)
        clean, errors = validate_patch(raw)
        for where, why in errors.items():
            log.warning("config %s %s; using the default", where, why)
        return merge(DEFAULTS, clean)

    def get(self):
        with self._lock:
            return copy.deepcopy(self._data)

    def section(self, name):
        with self._lock:
            return copy.deepcopy(self._data[name])

    def update(self, patch):
        """Apply a partial update. Returns (settings, errors); nothing is saved if anything is invalid."""
        clean, errors = validate_patch(patch)
        if errors:
            return None, errors
        with self._lock:
            data = merge(self._data, clean)
            self._save(data)
            self._data = data
            return copy.deepcopy(data), {}

    def reset(self):
        with self._lock:
            self._data = copy.deepcopy(DEFAULTS)
            self._save(self._data)
            return copy.deepcopy(self._data)

    def _save(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Only what differs from the defaults is written, so new defaults reach old installs.
        diff = {s: {k: v for k, v in vals.items() if DEFAULTS[s].get(k) != v} for s, vals in data.items()}
        diff = {s: v for s, v in diff.items() if v}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(diff, indent=2) + "\n")
        tmp.replace(self.path)


def address(cfg):
    """How the assistant addresses the user, from the assistant settings."""
    a = cfg["assistant"]
    if a["address_as"] == "name":
        return a["user_name"] or ""
    return "" if a["address_as"] == "none" else a["address_as"]


def read_keys(path=KEYS_FILE):
    """API keys from keys.env (NAME_API_KEY=value lines). Never logged, never sent to the page."""
    keys = {}
    try:
        lines = Path(path).read_text().splitlines()
    except OSError:
        return keys
    for line in lines:
        m = re.match(r"\s*(?:export\s+)?([A-Z][A-Z0-9_]*_API_KEY)\s*=\s*(.+?)\s*$", line)
        if m:
            keys[m.group(1)] = m.group(2).strip("'\"")
    return keys


def openai_key(path=KEYS_FILE):
    """The OPENAI_API_KEY environment variable if set, otherwise the one in keys.env."""
    return os.environ.get("OPENAI_API_KEY") or read_keys(path).get("OPENAI_API_KEY", "")
