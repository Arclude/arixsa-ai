# ARIXSA

**English** · [Türkçe](README.tr.md)

A Turkish-speaking voice assistant and terminal workspace for the Linux desktop. Say
"Hey Arixsa", talk, and it answers out loud or acts on your computer.

**Arixsa understands and speaks Turkish only. The interface is in Turkish too.**

```
 Microphone ─▶ Wake word ─▶ VAD ─▶ Whisper ─┬─▶ FAST PATH ───────┬─▶ Enpe TTS ─▶ Speaker
              openWakeWord  Silero   local  │   ~15 ms, no LLM   │     local
                                            └─▶ LANGUAGE MODEL ──┘
                                                the one you choose
```

- **Local voice:** the wake word, speech recognition and the voice run on your machine. Audio
  never leaves it with the default settings. The text of requests that need a language model is
  sent to the provider you choose.
- **Fast path:** common commands are matched locally and never reach a language model.
- **Desktop control:** apps, windows, volume, brightness, media, files, notes, reminders and web
  search. Risky actions ask for confirmation first.
- **Terminal workspace:** a native Rust window with tabs, split panes and Git changes. Run
  `claude` in a terminal and the session appears in the agents panel.

The project was first called Jarvis, so the voice engine's command and folders are still named
`jarvis`. Code comments and the documents in `docs/` are in Turkish.

---

## Installation

### Download and install (Linux x86_64)

You need:

- glibc 2.35 or newer, systemd and PipeWire
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- PortAudio: `portaudio` on Arch and Fedora, `libportaudio2` on Debian and Ubuntu
- [Claude Code](https://code.claude.com) signed in, or an API key (see [API keys](#4-api-keys))
- Recommended: an NVIDIA GPU. Without one, speech recognition runs on the CPU and is noticeably
  slower.

```bash
curl -LO https://github.com/Arclude/arixsa-ai/releases/latest/download/arixsa-linux-x86_64.tar.gz
tar xzf arixsa-linux-x86_64.tar.gz
./arixsa-linux-x86_64/kur.sh
```

No sudo needed. The installer downloads the Python packages and the voice; the first start
downloads the speech recognition model (about 1.5 GB). Then open **Arixsa** from your application
menu.

To uninstall, run `./arixsa-linux-x86_64/kur.sh --kaldir`. Your settings and notes are kept.

Arixsa is developed on CachyOS with KDE Plasma on Wayland. Some window and keyboard commands may
not work on other desktops.

> **Interrupting Arixsa while it speaks** needs echo cancellation, so that it doesn't hear its own
> voice. Arixsa loads it by itself when it starts. This needs the `pactl` command: `libpulse` on
> Arch, `pulseaudio-utils` on Debian, Ubuntu and Fedora. Without it, Arixsa doesn't listen until
> the answer ends. `jarvis --check` shows whether it works.

The steps below are for installing from source.

### 1. Install the app

```bash
./scripts/install.sh
```

This installs the voice engine (`jarvis`), the window (`arixsa`, compiled with Rust), the
`arixsa.service` user service and the **Arixsa** menu entry. It needs `uv`, `cargo` and
PortAudio, but not sudo.

The default install is **editable**: Python changes in the repository take effect when the engine
restarts. If you plan to move or delete the repository, use `./scripts/install.sh --sabit`, which
copies the files instead. To uninstall, run `./scripts/install.sh --kaldir`.

### 2. System dependencies (Arch-based systems)

```bash
./scripts/setup-system.sh
```

This installs `ydotool`, `playerctl` and `brightnessctl` with pacman, sets up the `ydotoold`
service and `/dev/uinput` access, and creates a `~/.config/jarvis/secrets.env` template. It asks
for sudo when it needs it. On other distributions, install `playerctl` and `brightnessctl`
yourself for media and brightness control.

### 3. Development environment (only if you will change the code)

```bash
uv sync --all-extras    # without an NVIDIA GPU: --extra router --extra yerel --extra mcp
```

| Extra | What it adds |
|---|---|
| `router` | the fast path's embedding model (fastembed) |
| `yerel` | local speech (faster-whisper, piper-tts) |
| `gpu` | NVIDIA libraries that run Whisper on the GPU |
| `mcp` | external tool servers (Model Context Protocol) |
| `google` | Google API libraries for the postponed mail and calendar phase |

> **List every extra you need in one command.** `uv sync --extra X` **removes** the extras you
> don't mention. For example, `uv sync --extra router` uninstalls `yerel`, and the engine then
> fails with `No module named 'faster_whisper'`.

Python is pinned to 3.11. `uv` downloads its own copy and leaves your system Python alone.

### 4. API keys

With the default settings, a signed-in Claude Code is enough and no API key is needed. Keys go in
`~/.config/jarvis/secrets.env`; start from
[`config/secrets.env.example`](config/secrets.env.example). The file must have mode 600, or the
engine refuses to start.

| Key | Where to get it | When you need it |
|---|---|---|
| `GEMINI_API_KEY` or `OPENAI_API_KEY` | aistudio.google.com/apikey, or your provider | `[brain] provider = "openai"`; optional as a fallback for Claude Code |
| `ANTHROPIC_API_KEY` | console.anthropic.com | `[brain] provider = "anthropic"` |
| `TAVILY_API_KEY` | app.tavily.com | web search with the `"openai"` provider |
| `DEEPGRAM_API_KEY` | console.deepgram.com | `[stt] provider = "deepgram"` |
| `ELEVENLABS_API_KEY` | elevenlabs.io | `[tts] provider = "elevenlabs"`; also set `[tts] voice_id` |

Deepgram and ElevenLabs are cloud services: if you choose them, your audio or the text of the
answers is sent to them.

**Choosing the language model.** `[brain] provider` in `config/jarvis.toml` takes one of three
values:

| Provider | Model | Notes |
|---|---|---|
| `"claude_code"` *(default)* | `claude-haiku-5-5`, hard tasks go to `claude-opus-5-5` | Uses the Claude Code login on your computer and counts against your subscription limits. If Claude fails and a fallback key is set, `base_url` + `model` take over. |
| `"openai"` | `base_url` + `model`; Gemini is preconfigured | Any service that speaks `/v1/chat/completions`: Gemini, OpenRouter, DeepSeek, Groq or a local Ollama. |
| `"anthropic"` | the Claude model you set in `model` | Uses the Anthropic API directly. |

**Voices.** The installer downloads the default voice. The others are optional:

```bash
uv run python -m jarvis.tts.enpe      # Enpe, female (default)
uv run python -m jarvis.tts.canora    # Canora, female
uv run python -m piper.download_voices tr_TR-dfki-medium \
    --data-dir ~/.local/share/jarvis/piper
```

### 5. Check the setup

```bash
jarvis --check
```

It lists what is missing, with a suggested fix for each item.

---

## Usage

### The window

Open **Arixsa** from the application menu, or run `arixsa`. Agents, terminals and source control
are on the left, the terminal is in the middle and Arixsa is on the right. The keyboard icon in
the bottom bar lists the shortcuts.

The orb in the right panel shows what the engine is doing, and moves with your microphone level
while it listens. Click it, or press `Ctrl+Space` outside a terminal, to talk without the wake
word. The microphone button pauses listening for "Hey Arixsa"; the power button stops the engine.

Drag the edge of a side panel to resize it, and double-click the edge to reset it. The buttons at both
ends of the bottom bar (`Ctrl+Shift+B`, `Ctrl+Shift+I`) hide and show the panels. The button in the
corner of the orb hides only the orb. While hidden, it isn't drawn, which saves CPU and battery.

The **info pill** in the top bar shows what Arixsa is connected to (browser, ClickUp, Gmail, Google Calendar, MCP servers)
and how many tools it has. Click it for the full list, including which tools ask for confirmation.

Open the **settings** with the gear icon or `Ctrl+,`. Your choices are saved in
`~/.config/jarvis/ayarlar.json` and override `config/jarvis.toml`.

The voice engine is a separate service. The window starts it, and it **keeps running when you
close the window**, so "Hey Arixsa" still works.

### Command line

```bash
jarvis                    # voice mode without the window
jarvis --text "saat kaç"  # run one command without a microphone
jarvis --check            # check the setup
jarvis --log-level DEBUG  # detailed log
```

The voice engine service:

```bash
systemctl --user enable arixsa      # start at login
systemctl --user stop arixsa        # stop
journalctl --user -u arixsa -f      # follow the log
```

### Example commands

For 8 seconds after an answer you can keep talking without the wake word.

| Say | Meaning |
|---|---|
| "Hey Arixsa, saat kaç" | What time is it? |
| "Hey Arixsa, Firefox aç" | Open Firefox |
| "Hey Arixsa, sesi yüzde otuz beş yap" | Set the volume to 35 percent |
| "Hey Arixsa, müziği durdur" | Stop the music |
| "Hey Arixsa, on dakika sonra çayı hatırlat" | Remind me about the tea in ten minutes |
| "Hey Arixsa, bugün hava nasıl" | How is the weather today? |
| "Hey Arixsa, kargo şifresini not al" | Make a note of the parcel code |

These all use the fast path, so you can try them without a language model:

```bash
jarvis --text "sesi yüzde otuz beş yap"
# [hızlı yol: ses_yuzde · regex · 1.00]
# ARIXSA: Ses seviyesi yüzde 35.
```

---

## The fast path

If a command matches the catalogue in `config/intents.toml`, its tool is called directly, in about
15 ms and at no token cost. Matching has two stages: **regular expressions** first, for commands
with parameters (including Turkish number words), then **multilingual embedding similarity** for
other phrasings.

The guiding rule is that **a miss is cheap and a wrong match is expensive**. A command that doesn't
match goes to the language model. The similarity threshold is therefore high (0.78), the best match
must also beat the runner-up by a margin, and **risky tools never use the fast path**, so
confirmation can't be skipped.

In a 27-command test set, 67% of the commands never reached a language model, and no wrong tool was
called.

## Notes, reminders and web search

**Notes** are saved as daily Markdown files in `~/Belgeler/jarvis-notlar/`, so you can open them in
any editor. Notes are only ever **appended**, never overwritten.

**Reminders** understand Turkish time expressions such as "yarım saat sonra" (in half an hour) or
"yarın sabah dokuzda" (tomorrow at nine). They are spoken and shown as a desktop notification, and
they survive restarts. Reminders missed while the computer was off are announced at the next start,
unless they are more than 12 hours old.

**Web search** uses Claude's own search with the `"claude_code"` and `"anthropic"` providers, and
Tavily with `"openai"`. To turn off Claude's search, set `[web] arama_etkin = false`.

**ClickUp, Gmail and Google Calendar** can be read, but not changed, through the connectors of your Claude account.
Say "günaydın" for a summary of the day: weather, calendar, mail, tasks and reminders.

**Memory** holds only what you ask it to remember ("bunu hatırla"). It is kept in
`~/.local/share/jarvis/hafiza.json` and sent to the selected model with your requests. Say
"hakkımda ne biliyorsun" to hear it and "unut" to delete an entry.

**Screen:** ask "ekranımdaki hatada ne yazıyor" and Arixsa takes one screenshot, sends it to Claude to be
read, and deletes it. Needs Spectacle (KDE) and a Claude Code login.

**Terminals:** say "Claude'a testleri çalıştırmasını söyle" and Arixsa types the request into Claude Code
in its own window and sends it. Your own words go without confirmation; anything the model adds, slash
commands and plain shells ask first. It never types while Claude is waiting for a permission.

**Reminders** can repeat daily or on chosen weekdays: "her sabah dokuzda ilacımı hatırlat".

---

## Browser

Arixsa can open web pages, read them, click and type in Chrome, Chromium, Brave, Edge or Vivaldi.
Opening pages works right away. For the rest, load the extension once by hand:

1. Open your browser's extensions page (for example `chrome://extensions`) and turn on
   **Developer mode**.
2. Click **Load unpacked** and choose `~/.local/share/jarvis/tarayici/eklenti`. In the file dialog,
   `Ctrl+H` shows hidden folders.

If you installed the browser later, run the Arixsa installer again. Snap and Flatpak browsers aren't
supported, and neither is Firefox.

- Arixsa sees only the tabs it opened, grouped under **Arixsa**. It can't list or read your own tabs,
  but its tabs use your browser profile, so you are signed in to the same sites.
- Pressing buttons, typing, links such as "buy" or "delete", and addresses made up by the model ask for
  confirmation first. Site home pages, searches on well-known sites and ordinary links don't.
- It never types into password or card fields.

---

## Security model

Every tool has a risk level, and confirmation is enforced **in code**, not in the system prompt.
Mail and web pages end up in the model's context, and any rule written in a prompt can be
overridden by prompt injection. A check in code can't be talked out of.

| Risk | Tools | Confirmation | Fast path |
|---|---|---|---|
| low | time, open an app, volume, media, brightness, list windows, read/search/list files, notes, reminders, weather, web search, read ClickUp, Gmail and Google Calendar | none | allowed |
| medium | close an app or window, click and type in the browser | on screen or by voice ("evet") | never |
| high | install a program, write or delete a file, run a shell command | on screen with the full parameters, or by voice ("onaylıyorum") | never |
| medium | MCP tools | on screen only | never |

- Only commands on the allowlist run (`config/allowlist.toml`). `rm`, `dd`, `sudo`, `mkfs` and
  similar commands **never** run, even if you add them to the list.
- Commands never go through a shell. Arguments containing characters such as `;`, `|`, `$` or a
  backtick are rejected.
- A confirmation that isn't answered within 30 seconds is **rejected**.
- Spoken confirmation is read by code, not by the model, and doesn't count if you say anything
  else in the same sentence. Arixsa doesn't recognise **whose** voice it is.
- Programs are installed only from the official Arch repositories, with the administrator password
  asked on screen, or from Flathub.
- File tools work only inside `[security] allowed_file_roots`. Paths are resolved first, so `../`
  and symlinks can't escape.
- File contents and command output are wrapped and marked as untrusted data before the model sees
  them.

> ⚠️ Results from Claude's own web search can't be wrapped this way, because they don't pass
> through Arixsa. A malicious page could make Arixsa *say* something wrong, but tools that need
> confirmation still ask you first.

---

## Development

```bash
uv run pytest                    # voice engine
uv run ruff check src tests
cd masaustu && cargo test        # window
```

The reasons behind the design decisions are in [docs/kararlar.md](docs/kararlar.md) (Turkish).
Check it before "fixing" something that looks odd; most oddities have a measured reason.

```
config/       jarvis.toml (settings), allowlist.toml, intents.toml (fast path catalogue)
src/jarvis/   voice engine (Python)
  audio/      capture, wake word, voice activity detection, playback
  stt/        speech recognition: faster-whisper, Deepgram
  tts/        voices: Enpe, Canora, Piper, ElevenLabs
  brain/      language model providers, fast path, Turkish numbers and times
  tools/      desktop, files, shell, notes, web, browser, packages, ClickUp, Gmail and Google Calendar
  tarayici/   browser extension and its connection
  security/   risk policy, confirmation, wrapping of untrusted content
masaustu/     window (Rust, iced)
scripts/      install, packaging, system setup
docs/         design decisions, echo cancellation
```

## License

[GPL-3.0](LICENSE). Licenses for the downloaded voice models and adapted code are in `LICENSES/`.
