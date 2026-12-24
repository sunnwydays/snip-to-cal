# Architecture

What this app is for, and the choices behind it. Decided and mostly built on December 22, 2026. For how it works inside, with diagrams, open [docs/architecture.html](docs/architecture.html). For every feature and setting, see [docs/bar.md](docs/bar.md).

## Goal

Say what you want from any window and go back to work. A hotkey opens a small floating bar, you speak or type a request, and a card tells you what happened. It should feel like having Jarvis.

Keep it minimal and judge it by results: a simple version that gets used beats better technology.

## How a request flows

```text
hotkey → bar → router ─┬─ "ask Claude…"                       → that agent's box, word for word, no Haiku
                       ├─ saved corrections, app names,
                       │  exact phrases, addresses, searches  → run it, no Haiku
                       └─ anything else: Haiku picks a tool   → apps, files, web, PC, screen,
                                                                calendar, reminders or Dash
result → card + short tone
```

- One request goes to one place, so two services never add the same thing twice.
- Haiku only picks a tool and fills in its details. A function does the work.
- Dash is called directly because that is faster than going through Muse. Calendar events have their own tool.
- When Haiku picks wrong, you say what you meant. The pair is saved, and shown to Haiku as an example.
- Requests nothing can handle are logged. The ones that keep coming up are the next tools to build.

## Tech

| Part | Choice | Why |
| --- | --- | --- |
| App | Python, in this repo | Screen capture, the result card and the tray icon already existed |
| Process | One always-running tray app | It has to listen for the hotkey, and it avoids startup time on each request |
| Voice | Wispr Flow typing into the bar | Accurate, already in use, nothing to build |
| Router | Claude Haiku with tools | A new action is one more tool. Cost is negligible at personal use |
| Notes and to-dos | Dash REST API | Already live; it catches duplicates and knows what each category allows |
| File search | Everything | Keeps an index of all file names, so it is nearly instant. Tools like ripgrep scan files as they go, which suits one project and is slow across a whole PC. Haiku supplies the keywords |
| Copying text from the screen | Windows' own text recognition | The picture never leaves the PC |
| Agents in VS Code | Windows UI Automation | Finds boxes by name, so layout and screen size don't matter. See [ask-agents.md](docs/ask-agents.md) |

## Muse

"Ask Muse", "Muse" and "m" go directly to [the Muse bridge](scripts/muse-probe/README.md). Brave starts the Python host through Native Messaging. The tray talks to it over an authenticated local Windows pipe, which keeps the browser connection independent of tray restarts. The extension only accesses muse.ai. The extension targets one loaded tab regardless of window focus or Windows desktop. It changes focus only on an explicit Open Muse click. Brave may suspend inactive tabs.

## Later

- **Local speech:** hold a key and talk, no bar. The laptop has an i7-1260P, 16 GB RAM and no NVIDIA GPU, so compare a small Whisper model with Parakeet on the CPU.
- **"Hey Jarvis":** openWakeWord, running locally. Needs local speech first. Battery cost is a guess of 5-10% until measured; it could run only while plugged in.
- **Learning tasks:** a browser agent (Playwright + Claude) that saves its steps so a repeated task can be replayed or turned into a direct tool. GO train times are the first test. Muse can't do this part because it returns an answer, not its steps.
- **Mouse and keyboard control:** try OpenAI Skydive before building any.
- **Spoken replies:** one short sentence, result first.
- **Mail** — Check unread mail on request or ask "When did my professor say the report is due?" Start with read-only access and link answers to the original messages. Decide what email content can go to a model before adding summaries.
