# Configuration

All settings live in `~/.config/noca/config.json`. The file is optional and holds only what differs from the defaults, so new defaults reach existing installs. Edit it by hand or with the settings panel (`,`); the panel saves through the same validation.

A value that fails validation is ignored, with a warning in `~/.local/state/noca/logs/console.log`, and its default is used. A typo never stops NOCA from starting.

```json
{
  "assistant": { "name": "Atlas", "address_as": "name", "user_name": "Sam" },
  "voice": { "voice": "fable", "speed": 1.0 },
  "appearance": { "theme": "ember", "layout": "full" }
}
```

## `assistant`

| Key | Default | Allowed |
| --- | --- | --- |
| `name` | `"NOCA"` | 1–24 letters, digits, spaces, `.'-`. Shown in the UI, used in the prompt, and always a wake word. |
| `address_as` | `"sir"` | `sir`, `ma'am`, `boss`, `name`, `none` |
| `user_name` | `""` | Up to 40 characters; used when `address_as` is `name` |
| `personality` | old-school butler | Up to 1500 characters of plain description |
| `wake_words` | `["noca", "jarvis"]` | 1–6 words or short phrases. Common mishearings of "noca" are matched automatically. |
| `home_city` | `""` | Up to 60 characters. Used for weather and local questions; when empty, the city of the Mac's time zone is assumed. |

## `voice`

| Key | Default | Allowed |
| --- | --- | --- |
| `engine` | `"natural"` | `natural` (OpenAI TTS; needs `OPENAI_API_KEY`) or `system` (Mac voice, offline) |
| `voice` | `"cedar"` | `cedar`, `marin`, `fable`, `ash`, `onyx`, `echo`, `sage`, `ballad`, `verse`, `alloy`, `coral`, `nova`, `shimmer` |
| `speed` | `0.95` | 0.8–1.25 |
| `style` | mellow British butler | Up to 1200 characters of voice direction: accent, age, tone, pace |
| `system_voice` | `""` | Name of a Mac voice; empty picks the best British English voice installed |
| `pitch` | `1.0` | 0.7–1.2 (Mac voice only) |

## `listening`

| Key | Default | Allowed |
| --- | --- | --- |
| `hands_free` | `true` | Always listening in the Mac app; otherwise click or press Option-Space |
| `end_of_speech_ms` | `1000` | 500–2500: the pause that ends a sentence. About 1.8 times longer when the sentence trails off on a word like "the" or "and". |
| `conversation_window_s` | `9` | 0–30: how long after a reply anything you say counts as an answer |
| `cloud_transcription` | `true` | Re-hear sentences meant for the assistant with OpenAI's transcription model for accuracy. Off: on-device text only. |

## `appearance`

| Key | Default | Allowed |
| --- | --- | --- |
| `theme` | `"arc"` | `arc` (ice blue), `ember` (amber), `ion` (violet), `mono` (silver) |
| `layout` | `"orb"` | `orb` (just the orb and captions) or `full` (systems, plan, activity and missions panels) |
| `captions` | `true` | Show what was said |
| `sounds` | `true` | Interface sounds |
| `startup_animation` | `true` | Play the startup sequence at login |

## `agent`

| Key | Default | Allowed |
| --- | --- | --- |
| `sandbox` | `"my-agent"` (or `$NOCA_SANDBOX`) | The NOCA sandbox to drive |
| `chat_model` | `"noca/general"` | A route on the NOCA model router, for the fallback |
| `router_url` | `http://127.0.0.1:8090/v1/chat/completions` | Must be on `127.0.0.1` or `localhost`. Used when there's no OpenAI key or the answer model is unreachable. |
| `answer_model` | `"gpt-5.4-mini"` | The OpenAI model that answers (Responses API) |
| `web_search` | `true` | Let the answer model search the web for anything current |

## Environment variables

| Variable | Purpose |
| --- | --- |
| `NOCA_CONFIG_DIR` | Settings and keys folder (default `~/.config/noca`) |
| `NOCA_DATA_DIR` | Logs, voice cache and state (default `~/.local/state/noca`) |
| `NOCA_BIN` | Path to the `noca` CLI |
| `NOCA_CONSOLE_PORT` | Server port (default 8765) |
| `OPENAI_API_KEY` | Overrides the key in `keys.env` for the console's answers, transcription and speech. The `noca` command still gets the one in `keys.env`. |
