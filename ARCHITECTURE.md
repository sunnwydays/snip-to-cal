# Architecture

What this app is becoming, and the choices behind it. Decided December 22, 2026. Only the calendar snip exists today; everything marked *planned* is not built.

## Goal

Say what you want from any window and go back to work. A hotkey opens a small floating bar, you speak or type a request, and a card tells you what happened. It should feel like having Jarvis.

Keep it minimal and judge it by results: a simple version that gets used beats better technology.

## How a request flows (planned)

```text
hotkey → bar → router ─┬─ "ask Claude…", "ask Muse…"  → that app, word for word, no Haiku
                       ├─ exact app name              → open it, no Haiku
                       └─ Haiku picks a tool ─┬─ Dash
                                              ├─ open an app
                                              ├─ find a file or folder
                                              └─ Muse (email, web tasks, anything else)
result → card + short tone
```

- One request goes to one place, so two services never add the same thing twice.
- Muse is the default for anything without its own tool. For those requests this app is a thin layer that saves opening the Muse window. Calendar events get their own tool ([plan 5](plans/5-more-actions.md)).
- Dash is called directly because that is faster than going through Muse.
- When Haiku picks wrong, add the request as an example in its prompt.
- Log which requests have no direct tool. The ones that keep coming up are the next tools to build.

## Tech

| Part | Choice | Why |
| --- | --- | --- |
| App | Python, in this repo | Screen capture, the result card and the tray icon already exist |
| Process | One always-running tray app | It has to listen for the hotkey, and it avoids startup time on each request |
| Voice | Wispr Flow typing into the bar | Accurate, already in use, nothing to build |
| Router | Claude Haiku with tools | Already used here; a new action is one more tool. Cost is negligible at personal use |
| Notes and to-dos | Dash REST API | Already live; it catches duplicates and knows what each category allows |
| File search | Everything | Keeps an index of all file names, so it is nearly instant. Tools like ripgrep scan files as they go, which suits one project and is slow across a whole PC. Haiku supplies the keywords |
| Email, web tasks | Muse | Already has those integrations |
| Muse connection | Browser extension on a background tab | No known way to send to Muse from Windows. Unproven, so test it first |

## What exists today

- `tray.py`: tray icon. Starts a new process for each snip.
- `snip_to_cal.py`: takes a screenshot, has Haiku extract events, adds them to Google Calendar, and shows a card with Undo.

This stays working on its own, separate from the bar.

## Later

- **Local speech:** hold a key and talk, no bar. The laptop has an i7-1260P, 16 GB RAM and no NVIDIA GPU, so compare a small Whisper model with Parakeet on the CPU.
- **"Hey Jarvis":** openWakeWord, running locally. Needs local speech first. Battery cost is a guess of 5-10% until measured; it could run only while plugged in.
- **Learning tasks:** a browser agent (Playwright + Claude) that saves its steps so a repeated task can be replayed or turned into a direct tool. GO train times are the first test. Muse can't do this part because it returns an answer, not its steps.
- **Mouse and keyboard control:** try OpenAI Skydive before building any.
- **Spoken replies:** one short sentence, result first.
