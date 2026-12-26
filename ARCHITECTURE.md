# Architecture

See the [routing diagrams](docs/architecture.html) for examples, the [bar guide](docs/bar.md) for features and settings, and the [backlog](BACKLOG.md) for parked ideas.

## Goal

Say what you want from any window and go back to work. A hotkey opens a small floating bar, you speak or type a request, and a card tells you what happened. It should feel like having Jarvis.

Keep interactions short enough to use every day.

## How a request flows

```text
hotkey → bar → router ─┬─ "ask Arlo…"                        → Muse in Brave → reply card
                       ├─ "ask Claude…"                       → that agent's box, word for word, no Haiku
                       ├─ saved corrections, app names,
                       │  exact phrases, addresses, searches  → run it, no Haiku
                       └─ anything else: Haiku picks a tool   → apps, files, web, PC, screen,
                                                                calendar, reminders or Dash
result → card + short tone
```

- Each action has one destination. Jarvis never sends an explicit Muse request to a second tool.
- Haiku only picks a tool and fills in its details. A function does the work.
- Dash is called directly because that is faster than going through Muse. Calendar events have their own tool.
- When Haiku picks wrong, you say what you meant. The pair is saved, and shown to Haiku as an example.
- The router logs ordinary requests, including failures. Explicit Muse requests and Discord messages skip the request log and replay history.

## Tech

| Part | Choice | Why |
| --- | --- | --- |
| App | Python, in this repo | Screen capture, the result card and the tray icon already existed |
| Process | One always-running tray app plus an optional Muse host | It has to listen for the hotkey, and it avoids startup time on each request |
| Voice | Wispr Flow typing into the bar | Accurate, already in use, nothing to build |
| Short commands | A small Vosk model with a fixed list, beside Wispr Flow | Already loaded, so it hears a word said before Wispr Flow has started. Windows' own recognizer missed too many with a list this long, and took half a second to decide |
| Router | Claude Haiku with tools | A new action is one more tool. Cost is negligible at personal use |
| Notes and to-dos | Dash REST API | Already live; it catches duplicates and knows what each category allows |
| File search | Everything | Keeps an index of all file names, so it is nearly instant. Tools like ripgrep scan files as they go, which suits one project and is slow across a whole PC. Haiku supplies the keywords |
| Copying text from the screen | Windows' own text recognition | The picture never leaves the PC |
| Agents in VS Code | Windows UI Automation | Finds boxes by name, so layout and screen size don't matter. See [ask-agents.md](docs/ask-agents.md) |

## Muse

[Ask Muse](docs/muse.md) sends text to the conversation already open in Brave. An explicit name or the `m` shortcut picks this route before Haiku or correction replay. This keeps “again” from repeating a request that might already have changed something in another service.

Brave starts a Python host through Native Messaging. An authenticated Windows named pipe connects the tray to that host so either can restart independently. The extension sends questions only to muse.ai. It has access to other sites to set the speed of what is playing. It works with the page directly and leaves focus alone unless you ask to open Muse.

The [request walkthrough](docs/muse.md#follow-one-request) covers reply markers, timeouts and how the card recovers a late answer.
