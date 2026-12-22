# NOCA Console

A voice-first Mac assistant for [NVIDIA NOCA](https://github.com/NVIDIA/NOCA), the open computer-use agent. You talk; it answers in about a second in a natural voice, and when you ask for real work it hands the job to a NOCA agent that operates its own Linux desktop: browser, apps and terminal. Before anything sensitive, it asks you first.

![The orb-only interface](docs/images/orb-arc.jpg)

Not affiliated with NVIDIA. This project is a front end and voice layer for their agent.

## What it does

- **Talk hands-free.** The app listens continuously and works out whether you're talking to it: you said its name, you're replying to it, or the model judges the sentence was meant for it. It waits when you trail off mid-sentence, and it never answers its own voice.
- **Hears you properly.** Apple's on-device recognizer gives instant feedback; sentences meant for the assistant are then re-heard by OpenAI's transcription model in about 0.7 s, which fixes names, accents and half-heard words.
- **Answers like a person.** Questions are answered directly in about 1.3 s, with a live web search for anything current (about 3 s). The model knows the date, time and your city. Requests that need the computer become NOCA agent tasks, and the console streams the plan, each tool call and the result.
- **Human in the loop.** When the agent wants to click, type or run something sensitive, the console shows exactly what it will do and waits for "yes" or "no", spoken or clicked.
- **Natural voice.** OpenAI text-to-speech, streamed so speech starts in under a second, with a disk cache so repeated phrases play instantly. The voice direction (accent, age, tone) is a setting. It falls back to the Mac's offline voice when no key is set.
- **Customizable.** Name, personality, voice, wake words, reply timing, theme and layout, all from the in-app settings panel (`,`) or one JSON file.

| Full console (Ember theme), approving an action | Settings |
| --- | --- |
| ![Full console](docs/images/console-ember.jpg) | ![Settings](docs/images/settings.jpg) |

## Quick start

Requirements: macOS 13 or later (I run it on macOS 27; the microphone code for older versions is type-checked but not tried on an older Mac), the Xcode command-line tools (`xcode-select --install`), and a working NOCA install (see [NOCA-SETUP.md](NOCA-SETUP.md)).

```bash
make demo
```

That opens the interface with canned data on http://127.0.0.1:8766. It needs no agent and changes no settings.

```bash
make install
```

That runs the tests, installs the background service and login item, builds `NOCA.app` into `~/Applications`, and restarts the service once. It's safe to run again to update.

API keys go in `~/.config/noca/keys.env` (mode 600) as `OPENAI_API_KEY=…` and `ANTHROPIC_API_KEY=…`. They're read on the Mac and never sent to the page.

## Using it

| Action | How |
| --- | --- |
| Talk | Just speak (hands-free), click the orb, or press **Option-Space** from any app |
| Type instead | `/` |
| Settings | `,` |
| Mute voice / sounds | `V` / `S` |
| Hands-free on/off | `W` |
| Full screen | `F` |

## Architecture

```mermaid
flowchart LR
  subgraph Mac["Your Mac"]
    App["NOCA.app<br/>Swift · WebKit<br/>on-device speech"] -- "JS bridge" --> Page["Web UI<br/>web/app.js"]
    Page -- "HTTP + token<br/>127.0.0.1:8765" --> Server["noca_console<br/>Python, stdlib only"]
    Server --> Config[("~/.config/noca<br/>config.json · keys.env")]
    Server -- "argv, no shell" --> CLI["noca CLI"]
    Server -- "chat" --> Router["NOCA model router<br/>127.0.0.1:8090"]
  end
  Router --> LLM["OpenAI / Anthropic"]
  Server -- "speech" --> TTS["OpenAI TTS"]
  CLI --> Sandbox["OpenShell sandbox<br/>(Docker via Colima)"] --> VM["Agent's Linux desktop<br/>(Multipass VM)"]
```

| Part | Responsibility |
| --- | --- |
| [`noca-app/`](noca-app) | Native window, always-on on-device listening, the Option-Space hotkey. It never speaks for itself: everything goes through the page. |
| [`noca-console/web/`](noca-console/web) | Orb, captions, settings and the conversation logic: who was addressed, when to hand off a task, approvals. |
| [`noca-console/noca_console/`](noca-console/noca_console) | The local server, split by concern: `web` (HTTP and security), `brain` (answers, search and tools), `hearing` (cloud transcription), `voice` (TTS and cache), `backend` (the `noca` CLI), `config` (settings and schema), `demo` (canned agent). |

More detail is in [docs/architecture.md](docs/architecture.md).

### Design decisions

- **Standard library only.** The service runs on the Python that ships with macOS, so there are no packages to install, patch or audit.
- **Answer, look up, or act.** Questions are answered in place, with a web search only when the answer could have changed; only genuine computer work pays the cost of an agent task, which takes 15 to 20 seconds. An eval suite keeps that routing honest.
- **Two-pass hearing.** On-device recognition decides quickly whether a sentence is for the assistant and drives the live captions; only those sentences are re-transcribed in the cloud, which keeps it accurate without uploading the room's audio.
- **Rationed sandbox reads.** Each status read starts a process inside the agent's sandbox. Reads are capped at two at a time, shared between windows, cached briefly, and finished tasks are cached for good. That took a refresh from 14 s to under 2 s.
- **Fail safe.** A bad setting falls back to its default with a warning in the log; it never stops the app starting. An unreachable model hands the request to the agent instead of erroring.

## Security

It's a single-user app with access to an agent that can act on a computer, so the local server is locked down. It binds to localhost only, checks the Host header (against DNS rebinding), requires a per-run token, sends a strict CSP with no inline script, limits request sizes, validates every input, and never passes anything through a shell. Details are in [SECURITY.md](SECURITY.md).

## Development

```bash
make check     # Python, JavaScript and Swift syntax checks, then the test suite
make test      # tests only (108, about 13 s)
make replay    # check the eval scorer itself offline, on made-up replies
make eval      # 43 live conversations scored against the real model (needs your key)
make app       # build NOCA.app into noca-app/build without installing
```

The tests start a real server on a random port, with a fake `noca` command and stub model and TTS servers. They cover the security rules (host, token, CSP, body limits, escaping), settings validation and storage, the chat and transcription contracts, the voice cache, and the task lifecycle. The page's echo filter and command matcher run in JavaScriptCore against sample sentences. `make eval` scores the live model on 43 conversations: simple facts, live lookups, misheard words, follow-ups, computer jobs and overheard chatter it should ignore. `make replay` tests that scorer offline. CI runs `make check` and builds the app on every push ([.github/workflows/ci.yml](.github/workflows/ci.yml)).

`python3 scripts/doctor.py` checks an install without changing anything.

Settings reference: [docs/configuration.md](docs/configuration.md). Changes: [CHANGELOG.md](CHANGELOG.md).

## Project layout

```
noca-console/
  server.py              entry point (the login item runs this)
  noca_console/          the service, one module per concern
  web/                   index.html, app.css, app.js, favicon
  tests/                 unittest suite, stubs and a fake noca CLI
noca-app/                NOCA.swift, icon.swift, build.sh
scripts/install.sh       install or update on this Mac
scripts/doctor.py        read-only check of an install
tools/jscheck.swift      JavaScript syntax check using JavaScriptCore
start-noca.sh            first-time NOCA setup (Docker, VM, gateway, router, agent)
```

## Limits

- Apple-silicon Macs only so far, and one agent task at a time.
- Whether overheard speech was meant for the assistant is a judgement by a language model, so it is sometimes wrong. Sensitive actions still need an explicit yes.
- Transcription, web answers and the natural voice need an OpenAI key and send data to OpenAI. [SECURITY.md](SECURITY.md) lists what leaves the Mac.

## Credits

[NVIDIA NOCA](https://github.com/NVIDIA/NOCA) (Apache 2.0) is the agent; it is not included here. NOCA is NVIDIA's name, and this project is unofficial. The console was built with AI coding assistance (Claude Code). [MIT](LICENSE) licensed.
