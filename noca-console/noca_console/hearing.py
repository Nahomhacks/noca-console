"""Accurate transcripts: the Mac's on-device recognizer is fast but mishears names, accents and
half-finished sentences, so each sentence meant for the assistant is also sent to OpenAI's
transcription model (about 0.7 s). The app captures the sentence as 16 kHz mono WAV.
"""
import json
import logging
import urllib.error
import urllib.request
import uuid

from .config import openai_key

log = logging.getLogger("noca.hearing")

STT_URL = "https://api.openai.com/v1/audio/transcriptions"
MODEL = "gpt-4o-mini-transcribe"  # as accurate on the clips as gpt-4o-transcribe, about twice as fast
MAX_AUDIO = 1536 * 1024  # 30 s of 16 kHz 16-bit mono is 960 KB; leave room for other rates
MIN_AUDIO = 44 + 3200    # header plus 0.1 s


def is_wav(data):
    return len(data) >= MIN_AUDIO and data[:4] == b"RIFF" and data[8:12] == b"WAVE"


def multipart(fields, file_field, filename, data, content_type):
    boundary = uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (boundary, k, v)).encode())
    parts.append(('--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\nContent-Type: %s\r\n\r\n'
                  % (boundary, file_field, filename, content_type)).encode() + data + b"\r\n")
    parts.append(("--%s--\r\n" % boundary).encode())
    return b"".join(parts), "multipart/form-data; boundary=" + boundary


def vocabulary_prompt(name, wake_words, last_said=""):
    """Prime the transcriber with the names it must get right and what was just said."""
    words = [name] + [w for w in wake_words if w.lower() != name.lower()]
    prompt = "A person talking to their voice assistant, %s." % ", ".join(words)
    if "noca" in {w.lower() for w in words}:
        prompt += " NOCA is pronounced Noka."
    if last_said:
        prompt += " The assistant just said: " + last_said[:300]
    return prompt


def transcribe(wav, *, prompt="", key=None, url=STT_URL, model=MODEL, timeout=8):
    """Text of a WAV clip, or None when it can't be transcribed (no key, offline, bad audio)."""
    if not is_wav(wav) or len(wav) > MAX_AUDIO:
        return None
    key = openai_key() if key is None else key
    if not key:
        return None
    body, ctype = multipart({"model": model, "response_format": "json", "language": "en", "prompt": prompt},
                            "file", "speech.wav", wav, "audio/wav")
    req = urllib.request.Request(url, data=body, headers={"Authorization": "Bearer " + key, "Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            text = json.loads(r.read()).get("text")
    except (urllib.error.URLError, OSError, ValueError) as e:
        log.warning("transcription unavailable: %s", type(e).__name__)
        return None
    return text.strip() if isinstance(text, str) else None
