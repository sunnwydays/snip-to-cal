# Snip to Cal: project instructions

## What this is
A Windows tray app Sunny builds and uses every day. Alt+Space opens a small bar, Sunny says or types a request, it gets done, and a card says what happened. It began as a tool that turned screenshots into calendar events, which the bar now does. Clicking the tray icon opens the bar.

- [docs/setup.md](docs/setup.md): quick start and every optional connector setup step.
- [docs/bar.md](docs/bar.md): every feature, key and setting, and what each file does. Update it when behaviour changes.
- [docs/architecture.html](docs/architecture.html): how a request is routed. [docs/demo.html](docs/demo.html): what you can say.
- [ARCHITECTURE.md](ARCHITECTURE.md) explains the current design. [docs/muse.md](docs/muse.md) covers the Brave extension, host and reply cards.
- [BACKLOG.md](BACKLOG.md) collects parked ideas.
- [docs/voice-and-learning.md](docs/voice-and-learning.md): corrections. [docs/ask-agents.md](docs/ask-agents.md): filling in questions for agents in VS Code. [docs/ui-challenges.md](docs/ui-challenges.md): how the glass is drawn. [docs/media.md](docs/media.md): the media card. [docs/responsiveness.md](docs/responsiveness.md): how cards open at once. Read it before changing how a card is fetched or shown. [docs/where-to-click.md](docs/where-to-click.md): circling what to click. [docs/waiting.md](docs/waiting.md): parked Watch for Done implementation and recovery notes.

## Who Sunny is
- 3rd-year Computer Engineering student at UofT, most at home in Python. The only user of this app.
- Dictates, so odd words are transcription errors. Read for meaning.
- Wants to learn while building: explain a new piece in a line or two, in plain words.
- Favourite part: the app learning Sunny's words. Protect it when changing the router.

## Scope guard
- The goal is to say it and get back to work. Prefer fewer steps, less to read and no setup.
- A simple version that gets used beats better technology. Requests it couldn't do are in `bar.jsonl`; the frequent ones are what to build next.
- Ideas in BACKLOG.md wait until Sunny asks.

## Running it
- Start: `.venv\Scripts\pythonw.exe tray.py`. Python 3.12, keys in `.env`.
- The running app keeps its old code. After a change, choose Quit in the tray menu and start it again. A second copy exits silently while the first is running.

## How it fits together
- Explicit Muse or Arlo requests go through `muse.py` before tool routing. Keep them out of history and replay.
- Discord requests go through `discord_chats.py`, which talks to the BetterDiscord plugin in `scripts/discord/` through `discord_link.py`. Keep names and message text out of the log, history, corrections and replay, never send twice, and never give a received message to Haiku.
- Git goes through `repos.py`. Only pull, push, fetch, status and log run by themselves; any other command is typed into a terminal for Sunny to send. The one exception is the Commit button of a finished small fix. Never force push, never start a merge that would conflict, and strip line breaks from typed commands, since each one would be an Enter.
- `_direct` in `router.py` handles exact phrases without Haiku; the first match wins. Anything else goes to Haiku, which only picks a tool. A function does the work.
- `voice_commands.py` hears a fixed list of commands with a local Vosk model, beside Wispr Flow. Keep it to ones that do no harm if misheard and that `_direct` handles. A phrase that often starts a longer request belongs in `CARDS` or `APPS`, which wait longer.
- To add a tool: an entry in `TOOLS` and an example in `SYSTEM` (both in `router.py`), and a function of the same name in `actions.py` that returns a `Result`. Tools that need the user's words or the screenshot also need a line in `run_tool`.
- Corrections pick up new tools by themselves. Text inputs make a saved correction an example only; list an input in `NAMES` in `corrections.py` if it only ever names something fixed.
- Set `Result.changed` when a tool leaves something behind, so a correction can say what to clean up.
- "Where should I click" goes through `pointing.py`: one full-size picture of the window in front, never saved, and what it shows stays out of the log (`Result.logged`). Jarvis circles; it never clicks.
- `watch.py` and `watch_cards.py` support printer and small-fix notifications. General screen and page watching is parked.
- Optional connectors go through `connectors.py` (`connectors.json` overrides auto-detect; run `.venv\Scripts\python connectors.py` to check status and setup steps). Covers `anthropic`, `everything`, `dash`, `calendar`, `discord`, `muse`, `ai_usage`, `vscode`, `git`, `fixes` and `printer`. When a connector is off, hide its chips, shortcuts, phrases, Haiku tool/examples, voice commands, `phrases.py` entries and background loops. File search falls back automatically to pure-Python `os.scandir` over user folders when Everything isn't installed or running.
- `printer.py` is strictly read-only telemetry (only publishes `pushall` to read a full snapshot); never log, cache, show, copy or raise the printer's `access_code`, and keep TLS verification enabled via `data/bambu.cert`.
- `pen.py` lets Sunny circle what a small fix is about, on the picture taken when the bar opened. Only when the words point at the screen, and nothing is sent before the pen lifts or a click. Keep the pictures out of the worktree (they would end up in the fix) and the log, and delete them when the agent is done.
- `fixes.py` is an optional connector that runs small fixes in detached git worktrees under `%LOCALAPPDATA%\Jarvis\Fixes`. It verifies with `git apply --check` before touching the real repo. Agents never commit or push: only a click on a popup button does, and a commit holds only the fix's files (never Sunny's edits, staged or not). Pin full model names, as the installed CLI's "sonnet" and "opus" mean older ones.
- Cards never take keyboard focus. tkinter stays on the main thread, and requests run on their own.
- The clipboard is read only when the words point at it, and the screenshot is sent only if the request needs it. Keep it that way.

## Testing
There is no test suite. Write a small temporary script outside the repo for what you changed, and use stand-ins for Dash, Calendar, the clipboard and agents.
- Never test against real Dash, Calendar or Discord data, and never lock, sleep or mute the PC.
- Keep tests away from the real `bar.jsonl`, `cards.jsonl`, `nicknames.json`, `project_names.json`, `corrections.json`, `reminders.json`, `bookmarks.json` and `shortcuts.json`.
- Send Haiku only made-up content, never Sunny's real screen, and keep the number of calls small.
- Sunny may be using the PC. Avoid real key presses and taking focus unless the test needs them.
- After changing `SYSTEM` or `TOOLS`, `scripts/replay_corrections.py` shows which saved corrections now come out differently. It sends the saved phrases to Haiku and runs nothing.

## Process
- Plans are in `plans/` (gitignored). Finished ones go in `plans/done/`.
- Never commit or quote what's in the logs, saved files or `captures/`. Use made-up examples in docs.
