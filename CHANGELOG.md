# Changelog

## Unreleased

### Fixed
- Hands-free mode ignored finished requests such as "Open Safari please" and "Tell me what time it is", because it took their last word for a sentence trailing off.
- "C#" was read aloud as "C".
- The eval scorer missed robotic phrases that start with a capital, such as "As an AI".
- The app needed macOS 27 although it claimed macOS 13. It now falls back to the older microphone call, and `make lint` checks against macOS 13.
- `OPENAI_API_KEY` in the environment now overrides `keys.env` for answers and transcription too, not only for speech.
- The microphone and speech permission prompts now mention hands-free listening and OpenAI.
- Date questions in the eval use a fixed clock, so they no longer fail on other days.

### Added
- `scripts/doctor.py`, a read-only check of an install, and `make replay`, which tests the eval scorer offline.
- Tests for the overheard-speech filter, spoken-text cleanup and the router fallback.

## 1.1.0 — 2026-12-21

### Added
- Cloud transcription: sentences meant for the assistant are re-heard by `gpt-4o-mini-transcribe` from the app's recording (16 kHz WAV with 0.5 s pre-roll), fixing misheard names and words. `listening.cloud_transcription` turns it off.
- Answers through OpenAI's Responses API with live web search, so weather, news, prices and scores are answered in place in about 3 s instead of becoming a computer task. The local router remains the fallback.
- The model now knows the current date, time, time zone and (new setting) `assistant.home_city`.
- `make eval`: 43 live conversations scored for routing, content, speakability and latency.
- Tests for the transcription route, the fragment filter and the page's command matching.

### Changed
- Built-in voice commands match whole sentences only. Previously "hey, what's two plus two" got a greeting, "help me find…" got the help text and "clear the browser cache" reset the task.
- A spoken yes or no only answers an approval when it's short; "no wait, what will it click?" is now a question.
- End of speech waits about 1.8 times longer when a sentence trails off on a word like "the" or "and"; the default pause is now 1 s.
- Hands-free mode is stricter about overheard speech: fillers and unfinished sentences are dropped, and the model calls `not_for_me` for conversation with other people.
- Spoken answers have citations, links and markdown removed.
- The app uses the non-deprecated `installAudioTap` API and reports a microphone error instead of crashing.

## 1.0.0 — 2026-12-21

First production release.

### Added
- One settings file (`~/.config/noca/config.json`) with a validated schema, and a redesigned settings panel: name, personality, voice and voice direction, wake words, reply timing, hands-free, theme, layout, captions, sounds and the startup sequence.
- Four themes (Arc, Ember, Ion, Mono) and two layouts (orb only, full console).
- Hands-free listening in the Mac app: always on, on-device, ignores speech not meant for the assistant, and pauses while the assistant speaks.
- `/healthz`, a request log with rotation, and clean JSON errors for every failure.
- Test suite (63 tests, including the page's echo filter run in JavaScriptCore) with a fake `noca` CLI and stub model and TTS servers; `make check`; CI on macOS.
- `scripts/install.sh` for one-command install or update, plus README, architecture, security and configuration docs.

### Changed
- The server is split into modules (`config`, `web`, `brain`, `voice`, `backend`, `demo`) instead of one 590-line file.
- The page is split into `index.html`, `app.css` and `app.js`, and the Content-Security-Policy no longer allows inline script or styles.
- Data moved out of the install folder to `~/.local/state/noca` (logs, voice cache, state).
- Caches are bounded; the voice cache is capped at 150 MB; task logs are pruned.
- The service opens the window once per boot, and restarts are silent.

### Fixed
- The assistant could hear its own greeting through the speakers and answer it. The microphone now pauses as soon as it decides to speak, and anything matching what it said in the last 20 seconds is ignored.
- A boot marker written by the installer (with a trailing newline) made a restart look like a login and reopen the window.
- Pressing `,` to open settings typed a comma into the first field.
- Themes didn't reach the orb, because its colour variable resolved at `:root`.
- Reopening the app from the Dock after closing its window crashed it.
