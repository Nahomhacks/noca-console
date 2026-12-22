# Setting up NOCA

NOCA Console is a front end. The agent it drives is [NVIDIA NOCA](https://github.com/NVIDIA/NOCA), which you
install separately. To look at the interface without any of this, run `make demo`.

These steps were worked out against NOCA `v0.0.1` on an Apple-silicon Mac.

## Step 1: tools

Install the `noca` command from NVIDIA's release to `~/.local/bin/noca`, then:

```bash
brew install docker colima cosign
brew install --cask multipass
```

## Step 2: keys

Put your keys in `~/.config/noca/keys.env`, readable only by you (`chmod 600`):

```
OPENAI_API_KEY=...
ANTHROPIC_API_KEY=...
```

The OpenAI key is used for spoken answers, transcription and the natural voice, and for the agent when it is
present. NOCA v0.0.1's router forces a tool-use setting that some newer Claude models reject with HTTP 400, so
the script prefers OpenAI models for the agent and falls back to Claude.

## Step 3: start everything

```bash
./start-noca.sh
```

It starts Docker (Colima, 6 CPUs and 6 GB), the NOCA gateway and model router, creates the agent's virtual
machine and sandbox, and links them. Steps already done are skipped, so it is safe to run again. Read it first:
it installs Homebrew if you don't have it and adds a line to `~/.zshrc` and possibly `~/.zprofile`.

## Step 4: install the console

```bash
make install
```

## Check it

```bash
python3 scripts/doctor.py
```

The doctor is read-only. It looks for each piece above and says which step to go back to.

The agent runs one task at a time: stop or finish the current one before starting another.
