# Architecture

## A spoken request, end to end

1. **Hearing.** `NOCA.app` keeps one `AVAudioEngine` tap open and runs Apple's on-device recognizer. A sentence ends after `end_of_speech_ms` of silence, or about 1.8 times that when the words so far trail off ("what's the…", "and…"), so a pause mid-thought doesn't cut you off. The tap also keeps a 0.5 s pre-roll and records each sentence as 16 kHz mono WAV. Recognition pauses while the assistant speaks, and anything matching what it said in the last 20 s is dropped as an echo. Each finished sentence goes to the page with `nocaNative.heard(text, explicit, wav)`.
2. **Hearing it properly.** If the sentence looks meant for the assistant (a click or hotkey, its name, or the conversation window), the page sends the recording to `POST /api/stt`, and `hearing.transcribe()` re-hears it with `gpt-4o-mini-transcribe` in about 0.7 s, primed with the assistant's name and its last line. That fixes the names, accents and half-heard words the on-device recognizer gets wrong. Overheard chatter isn't uploaded.
3. **Was that for me?** The page treats a sentence as addressed when you clicked or used the hotkey, said a wake word, are inside the conversation window after a reply, or the agent is waiting on your answer. Built-in commands ("mute", "what time is it") must match the whole sentence, so a longer request always reaches the model. Anything not addressed is sent as `ambient`: fillers and trailing fragments are dropped on the server, and the model can call `not_for_me` for the rest.
4. **Thinking.** `POST /api/chat` → `brain.chat()` calls OpenAI's Responses API (`gpt-5.4-mini`, no reasoning for direct speech, brief reasoning for overheard speech) with three tools: `web_search` (located by the Mac's time zone or your home city), `run_on_computer` and, when overheard, `not_for_me`. The prompt carries the current date, time and place. Plain answers take about 1.3 s, looked-up ones about 3 s. Without a key, or if that call fails, it falls back to the local router with a JSON reply format.
5. **Speaking.** The page plays `GET /api/tts?…` as a stream. The server passes OpenAI's audio through chunk by chunk, so playback starts in under a second, and caches the finished file.
6. **Doing.** A task becomes `noca task start <sandbox> --task-id … --query …`. The page polls `GET /api/tasks/<id>`, which merges status and events from two parallel sandbox reads, and narrates the plan, the tool calls and the result.
7. **Approving.** When the agent pauses for consent, the server adds the pending request. The page shows the exact tool and arguments, asks out loud, and accepts a spoken or clicked yes or no (`POST /api/tasks/<id>/respond`).

## Server modules

| Module | Owns | Notes |
| --- | --- | --- |
| `config.py` | Settings schema, defaults, validation, storage, key file | Validators return clean values or raise readable errors; saves are atomic and store only differences from the defaults |
| `web.py` | Routing, security headers, token and host checks, body limits, error handling, request log | One `_dispatch` wraps every request: errors become JSON, never tracebacks |
| `brain.py` | Prompt, tools, reply parsing, router fallback | Pure functions plus one HTTP call; strips links and markdown so answers can be spoken; malformed output degrades to a reply, or to ignore when overheard |
| `hearing.py` | Cloud transcription of recorded sentences | Validates the WAV, caps it at 30 s, returns `None` on any failure so the on-device text is used |
| `voice.py` | TTS requests, streaming, LRU disk cache | Cache key covers text, voice, speed and style; trimmed oldest-first under a size cap |
| `backend.py` | `noca` CLI calls, caching, task logs, warm-up | Semaphore of 2 on sandbox reads; per-task locks so windows share reads; bounded caches |
| `demo.py` | A scripted agent | Same interface as `Backend`; drives `make demo` and the end-to-end tests |
| `__main__.py` | Logging, wiring, signals, open-once-per-boot | `build_server()` is shared by `main()` and the tests |

## Performance budget

| Step | Typical |
| --- | --- |
| End of speech → sentence delivered | 1 s (configurable), longer when the sentence trails off |
| Cloud transcript | about 0.7 s |
| Chat reply | about 1.3 s, about 3 s with a web search |
| First audio byte (uncached) | about 0.8 s |
| First audio byte (cached) | under 1 ms |
| Task status refresh | about 1.3 s (one sandbox round trip), 0 s once finished |
| Agent task, start to finish | 15–20 s for simple jobs |

## Evaluation

`make eval` runs [`noca-console/evals/conversation.py`](../noca-console/evals/conversation.py): 43 sample utterances through the real model, each scored on what it should do (answer, look up, hand to the computer, or stay silent when overheard), what the answer must contain, and whether it's speakable (no links, markdown or "as an AI"). It covers simple facts, date arithmetic, live information, misheard words ("whats the whether in London"), follow-ups that need the previous turn, computer jobs and overheard conversation.

## Scaling

This is a personal desktop app, so "scale" means staying fast and bounded over months of use and being easy to extend, not serving many users.

- **Bounded resources.** Every cache has a size limit (task snapshots 64, finished tasks 200, the voice cache 150 MB). Task logs keep the newest 200, and server logs rotate at 1 MB × 3.
- **Back-pressure.** Sandbox reads are capped at two concurrent processes, so a busy UI can't starve the agent.
- **Extension points.** A new agent backend implements the same six methods as `Backend` (`state`, `tasks`, `start`, `task`, `respond`, `stop`). A new voice provider implements `open` and `synthesize`. A new setting is one line in `SCHEMA` and one in `DEFAULTS`; the API, validation and storage come with it.
- **Multiple machines.** Settings and state live in XDG-style folders, overridable with `NOCA_CONFIG_DIR` and `NOCA_DATA_DIR`. The sandbox name and model route are settings, so one install can point at a different agent.
