"""Conversation: answer the user directly, look things up, or hand a job to the agent's computer.

The fast path calls OpenAI's Responses API with three tools: web search (for anything current),
run_on_computer (real work on the agent's desktop) and, in hands-free mode, not_for_me (speech the
microphone overheard that wasn't addressed to the assistant). Plain questions come back in about
1.5 s, looked-up ones in about 3 s. Without an OpenAI key, or if that call fails, chat goes through
NOCA's local model router instead, with the same prompt and a JSON reply.
"""
import datetime
import json
import logging
import os
import re
import urllib.error
import urllib.request

from .config import openai_key

log = logging.getLogger("noca.brain")

RESPONSES_URL = "https://api.openai.com/v1/responses"

PROMPT = """You are {name}, a personal AI assistant talking out loud with your user, who calls you
by voice. Personality: {personality}
{address}

Talk like a real person in a real conversation, not like a chatbot:
- Answer the actual question first, directly, then stop. One or two sentences is normal; go longer
  only when asked to explain or when the answer genuinely needs it.
- Use contractions and ordinary spoken words. Never use lists, markdown, links, emoji or headings,
  and never mention sources or URLs: everything you write is read aloud.
- Say numbers, times and units the way people say them ("about forty-seven degrees", "half past
  three").
- Don't repeat the question back, don't announce what you're about to do, don't offer more help at
  the end, and never say you're an AI or that you can't access real-time information.
- Remember what was said earlier in the conversation and resolve "it", "that", "there" from it.

The words come from speech recognition, which sometimes mishears. If a word doesn't fit, read it as
the sound-alike that makes sense ("whether" for "weather", "Noka" or "Nokia" for your name). Only if
the meaning is still genuinely unclear, ask one short question instead of guessing.

Use web search for anything current or that you'd otherwise guess at: weather, news, scores,
prices, opening hours, recent events, facts about people or companies that may have changed. Don't
search for timeless knowledge, arithmetic or conversation.

Questions are always yours to answer, right now, in this reply: from what you know, from the date
and time below, or with web search. Never hand a question to the computer and never say you're
"checking" something; search, then say the answer.

Use run_on_computer only when the user asks you to do something on a computer: open or use an app
or website, make or change files, fill in forms, or put together a long piece of research.

Now: {now}.{place} What you're doing: {context}."""

AMBIENT = """

HANDS-FREE: the microphone is always on, and this sentence was overheard without your name. Most
overheard speech is not for you. Call not_for_me unless it is one of these:
- a complete question or request that only makes sense put to an assistant ("what time is it in
  Tokyo", "can you open Safari", "remind me what the capital of Peru is");
- an obvious answer to something you just asked or offered in the last turn.
Everything else gets not_for_me: talking to another person (directions, "put it on the left",
"yeah mum"), complaining or thinking aloud ("why won't this compile", "where are my keys"),
stories and gossip, reactions, fillers and fragments ("okay so", "hmm", "right"), TV or music.
When unsure, call not_for_me: a wrongly ignored sentence costs the user one repeat; a wrong
interruption costs much more."""

JSON_FORMAT = """

Reply only with JSON: {"action":"reply","say":"..."} to talk, {"action":"task","say":"<short
acknowledgement>","task":"<the job as a clear, self-contained instruction>"} for work on the
computer, or {"action":"ignore"} for overheard speech that isn't for you."""

RUN_ON_COMPUTER = {
    "type": "function", "name": "run_on_computer",
    "description": "Do a job on the assistant's own computer (a Linux desktop with a browser, apps and a "
                   "terminal): opening apps or websites, files, forms, long research. Never for questions: "
                   "answer those yourself, using web_search for anything current.",
    "parameters": {"type": "object", "additionalProperties": False, "required": ["task", "say"], "properties": {
        "task": {"type": "string", "description": "The job as a clear, self-contained instruction."},
        "say": {"type": "string", "description": "A short spoken acknowledgement, a few words."}}},
    "strict": True,
}
NOT_FOR_ME = {
    "type": "function", "name": "not_for_me",
    "description": "The overheard speech was not addressed to you. Stay silent.",
    "parameters": {"type": "object", "additionalProperties": False, "properties": {}, "required": []},
    "strict": True,
}

# An overheard sentence that ends on one of these was cut off mid-thought, so it isn't a request.
HANGING = frozenset("""a an the and or but so to of for with in on at about from like um uh er erm hmm
because if that than then my your his her their our its is are was were be can could would should
will please just also really maybe probably actually basically kind sort""".split())
FILLER = frozenset("""okay ok so right yeah yes yep no nope hmm hm um uh well oh ah huh alright sure
mhm cool nice wow wait what""".split())
QUESTION_WORDS = frozenset("what where when who which how why".split())

HISTORY_TURNS = 10
MAX_REPLY = 1200
MAX_TASK = 4000


def system_timezone():
    """The Mac's IANA time zone (e.g. America/New_York), or "" if it can't be read."""
    tz = os.environ.get("TZ", "")
    if "/" in tz:
        return tz.lstrip(":")
    try:
        target = os.readlink("/etc/localtime")
    except OSError:
        return ""
    m = re.search(r"zoneinfo/(.+)$", target)
    return m.group(1) if m else ""


def describe_now(now=None):
    now = now or datetime.datetime.now().astimezone()
    hour = now.strftime("%I:%M %p").lstrip("0")
    return "%s, %s %d %d, %s (%s)" % (now.strftime("%A"), now.strftime("%B"), now.day, now.year,
                                      hour, system_timezone() or now.tzname())


def system_prompt(cfg, title, context, ambient, now=None):
    a = cfg["assistant"]
    who = a.get("user_name") or ""
    address = ('Address the user as "%s" now and then, not in every sentence.' % title) if title else ""
    if who:
        address += " The user's name is %s." % who
    city = a.get("home_city") or ""
    if city:
        place = " The user is in %s; use it for weather and anything local unless they name a place." % city
    else:
        place = (" The user's city isn't set: for weather and anything local, assume the main city of"
                 " their time zone and say which place you mean, rather than asking where they are.")
    return PROMPT.format(name=a["name"], personality=a["personality"], address=address.strip(),
                         now=describe_now(now), place=place,
                         context=context or "nothing") + (AMBIENT if ambient else "")


def clean_history(history):
    out = []
    for h in (history or [])[-HISTORY_TURNS:]:
        if isinstance(h, dict) and h.get("role") in ("user", "assistant") and isinstance(h.get("content"), str):
            out.append({"role": h["role"], "content": h["content"][:1500]})
    return out


def build_messages(text, history, *, cfg, title, context, ambient, now=None):
    """Messages for the router fallback: system prompt with the JSON reply format, history, user."""
    system = system_prompt(cfg, title, context, ambient, now) + JSON_FORMAT
    return [{"role": "system", "content": system}] + clean_history(history) + [{"role": "user", "content": text}]


_LINK = re.compile(r"\s*\(\s*\[[^\]]*\]\([^)]*\)\s*\)|\s*\[\d+\]")
_MDLINK = re.compile(r"\[([^\]]+)\]\((?:https?:)?[^)]*\)")
_URL = re.compile(r"\s*\(?https?://\S+\)?")


def speakable(text):
    """Strip what can't be said aloud: citations, links, URLs, markdown emphasis and bullets."""
    t = _LINK.sub("", text or "")
    t = _MDLINK.sub(r"\1", t)
    t = _URL.sub("", t)
    t = re.sub(r"[*_`]+|(?<![A-Za-z])#+|#{2,}", "", t)  # keeps the sharp in "C#"
    t = re.sub(r"^\s*[-•]\s+", "", t, flags=re.M)
    t = re.sub(r"\s*\n+\s*", " ", t)
    t = re.sub(r"\s+([.,;:!?])", r"\1", t)
    return re.sub(r"\s{2,}", " ", t).strip()[:MAX_REPLY]


def parse_reply(content, text, ambient):
    """Router fallback: turn the model's JSON into {action, say[, task]}; malformed becomes a reply."""
    try:
        out = json.loads(content)
    except (TypeError, ValueError):
        out = None
    if not isinstance(out, dict):
        return {"action": "ignore"} if ambient else {"action": "reply", "say": speakable(str(content or ""))}
    action = out.get("action")
    if action not in ("reply", "task"):
        if ambient or action == "ignore":
            return {"action": "ignore"}
        action = "reply"
    result = {"action": action, "say": speakable(str(out.get("say") or ""))}
    if action == "task":
        result["task"] = str(out.get("task") or text).strip()[:MAX_TASK]
    return result


def parse_response(body, text):
    """Responses API output → {action, say[, task][, searched]}."""
    said, searched = [], False
    for item in body.get("output") or []:
        kind = item.get("type")
        if kind == "web_search_call":
            searched = True
        elif kind == "function_call":
            name = item.get("name")
            if name == "not_for_me":
                return {"action": "ignore"}
            if name == "run_on_computer":
                try:
                    args = json.loads(item.get("arguments") or "{}")
                except ValueError:
                    args = {}
                return {"action": "task", "say": speakable(str(args.get("say") or "")),
                        "task": str(args.get("task") or text).strip()[:MAX_TASK]}
        elif kind == "message":
            for c in item.get("content") or []:
                if c.get("type") == "output_text":
                    said.append(c.get("text") or "")
    reply = {"action": "reply", "say": speakable(" ".join(said))}
    if searched:
        reply["searched"] = True
    return reply


def _post(url, payload, timeout, headers=None):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers=dict({"Content-Type": "application/json"}, **(headers or {})))
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def ask_openai(text, history, *, cfg, title, context, ambient, key, timeout, now=None, url=RESPONSES_URL):
    tools = [RUN_ON_COMPUTER]
    if ambient:
        tools.append(NOT_FOR_ME)
    if cfg["agent"].get("web_search", True):
        search = {"type": "web_search"}
        tz = system_timezone()
        city = cfg["assistant"].get("home_city") or ""
        if tz or city:
            search["user_location"] = dict({"type": "approximate"}, **({"timezone": tz} if tz else {}),
                                           **({"city": city} if city else {}))
        tools.insert(0, search)
    body = _post(url, {
        "model": cfg["agent"]["answer_model"],
        "instructions": system_prompt(cfg, title, context, ambient, now),
        "input": clean_history(history) + [{"role": "user", "content": text}],
        "tools": tools, "tool_choice": "auto", "parallel_tool_calls": False,
        # Deciding whether overheard speech was meant for us is worth a moment's thought.
        "reasoning": {"effort": "low" if ambient else "none"}, "max_output_tokens": 900, "store": False,
    }, timeout, {"Authorization": "Bearer " + key})
    if body.get("error"):
        raise ValueError("model error")
    return parse_response(body, text)


def ask_router(text, history, *, cfg, title, context, ambient, timeout, now=None):
    body = _post(cfg["agent"]["router_url"], {
        "model": cfg["agent"]["chat_model"],
        "messages": build_messages(text, history, cfg=cfg, title=title, context=context, ambient=ambient, now=now),
        "reasoning_effort": "none", "response_format": {"type": "json_object"}, "max_completion_tokens": 500,
    }, timeout)
    return parse_reply(body["choices"][0]["message"]["content"], text, ambient)


def overheard_fragment(text):
    """True for overheard speech that can't be a request: fillers, or a sentence that trails off."""
    words = re.findall(r"[a-z']+", text.lower())
    if not words or all(w in FILLER for w in words):
        return True
    if text.rstrip().endswith("?"):
        return False
    last, before = words[-1], words[-2] if len(words) > 1 else ""
    if last == "please":  # "open Safari please" is finished; "can you please" and "open the please" aren't
        return before in ("", "you") or before in HANGING
    if last in ("is", "are", "was", "were") and QUESTION_WORDS.intersection(words[:-2]):
        return False  # an indirect question: "tell me what time it is"
    return last in HANGING


def chat(text, history, *, cfg, title, context="", ambient=False, timeout=25, key=None, now=None,
         url=RESPONSES_URL):
    """One conversational turn. Returns {action: reply|task|ignore, say, task?} or {error}."""
    if ambient and overheard_fragment(text):
        return {"action": "ignore"}
    key = openai_key() if key is None else key
    kw = dict(cfg=cfg, title=title, context=context, ambient=ambient, timeout=timeout, now=now)
    if key:
        try:
            return ask_openai(text, history, key=key, url=url, **kw)
        except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError) as e:
            log.warning("answer model unavailable (%s); using the router", type(e).__name__)
    try:
        return ask_router(text, history, **kw)
    except (urllib.error.URLError, OSError, ValueError, KeyError, IndexError, TypeError) as e:
        log.warning("chat model unavailable: %s", type(e).__name__)
        return {"error": "The conversation model isn't reachable right now."}
