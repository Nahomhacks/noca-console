# Security

NOCA Console controls an agent that can click, type and run commands on a computer. The design assumes any website you visit might try to reach the local server, and any setting might be malformed.

## Threat model

| Threat | Defence |
| --- | --- |
| A website calls `http://127.0.0.1:8765` from your browser | Every `/api` call needs a random per-run token that only the served page knows. Without the token the server returns 403. |
| DNS rebinding (a hostile domain that resolves to 127.0.0.1) | The `Host` header must be `127.0.0.1:<port>` or `localhost:<port>`; anything else gets 403, including the page itself. |
| Another device on the network | The server binds `127.0.0.1` only. |
| Script injection through settings or agent output | A strict CSP (`script-src 'self'`, no `unsafe-inline`), and no inline script or styles in the page. Settings are embedded as inert JSON with `<` escaped. The UI builds DOM with `textContent`, never `innerHTML`, for agent text. |
| Clickjacking | `frame-ancestors 'none'` and `X-Frame-Options: DENY`. |
| Command injection through task text or IDs | The `noca` CLI is always run with an argument list, never a shell. Task and request IDs must match `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`. Sandbox names can't start with `-`. |
| A settings change that points chat somewhere else | `router_url` must be `http://127.0.0.1` or `localhost`. Settings are validated against a schema, and unknown keys are rejected. |
| Oversized or malformed requests | Bodies over 32 KB (2.2 MB for a voice clip) get 413; non-JSON gets 400; all text fields are length-capped. |
| Leaking errors | Unexpected exceptions are logged on the Mac and answered with a generic 500, never a traceback. |
| API key exposure | Keys live in `~/.config/noca/keys.env` (mode 600, folder 700). They're read only by the server and never logged or returned; `/api/config` reports `voice_ready`, not the key. |
| The agent acting without consent | Sensitive actions arrive as approval requests, and the console shows the exact tool and arguments and waits for an explicit yes. |

## Privacy

- In NOCA.app, speech is recognized on the Mac. If a Mac has no on-device recognition, hands-free mode is unavailable and click-to-talk uses Apple's speech service.
- In a browser, the page uses the browser's own speech recognition instead, which may send audio to the browser's maker (Chrome sends it to Google). The optional wake-word mode there listens continuously. Use NOCA.app if that matters to you.
- In hands-free mode, finished sentences are sent as text to the answer model to judge whether they were meant for the assistant; fillers and trailing fragments are dropped before that.
- NOCA.app sends audio to OpenAI's transcription API only while `listening.cloud_transcription` is on, and only for sentences that look meant for the assistant: you clicked, pressed the hotkey, said its name, spoke while it was talking or within the conversation window after it, or spoke while an approval or question is waiting for you. That last case has no time limit, so something said nearby can be uploaded then. Each clip is at most 30 s and isn't saved on the Mac.
- Answer requests are sent with `store: false`. They include the date and time, the Mac's time zone, recent conversation, and your name and home city if you set them. Web searches also carry the time zone and home city as an approximate location.
- Spoken replies are sent to OpenAI's speech API when the natural voice is on, and cached locally in `~/.local/state/noca/tts-cache` (capped at 150 MB).
- Logs (`~/.local/state/noca/logs`) record request method, path, status and timing; never bodies, speech or keys. `console.log` rotates at 1 MB; `launchd.log`, a copy kept by the login item, doesn't. The `noca` command's own output for each agent task is kept beside them in `tasks/` (the last 200) and may include the request.

## The `/api/tts` exception

An `<audio>` element can't send headers, so the speech stream takes the token as `?k=`. The URL never leaves the machine, isn't logged (logs record the path without the query), and the response is `Cache-Control: no-store`.

## Reporting

Please don't put details in a public issue. Use "Report a vulnerability" on the repository's Security tab if it's there; otherwise open an issue that says only that you have a security report.
