# Summon

A Windows tray app. Press Alt+Space in any window, say or type what you want, and a small card says what happened: open an app, find a file, add an event from the screen to Google Calendar, set a reminder, look something up.

- [docs/setup.md](docs/setup.md): quick start, what works out of the box, and every optional integration
- [docs/bar.md](docs/bar.md): every feature, key and setting
- [docs/demo.html](docs/demo.html): what you can say
- [docs/architecture.html](docs/architecture.html): how it works inside
- [Architecture](ARCHITECTURE.md) explains the design decisions.
- [Ask Muse](docs/muse.md) covers Arlo, the Brave extension and reply cards.
- [The media card](docs/media.md) controls what is playing.
- [Making answers feel instant](docs/responsiveness.md): why cards open without a wait, and how to keep it that way
- [Backlog](BACKLOG.md) collects parked ideas.

## Setup (Windows only)

Summon works out of the box with no API keys or extra apps. Optional integrations (Haiku routing, Everything Search, Google Calendar, Dash, Discord, Muse, AI usage, VS Code/Git, small fixes, Bambu printer, and Vosk/Wispr Flow voice) auto-enable when set up and stay hidden otherwise.

1. `py -3.12 -m venv .venv`
2. `.venv\Scripts\pip install -r requirements.txt`
3. `.venv\Scripts\pythonw.exe tray.py`

Run `.venv\Scripts\python.exe connectors.py` to see what is active and the one-line step for each optional connector. See [docs/setup.md](docs/setup.md) for the full guide.

## Run

`.venv\Scripts\pythonw.exe tray.py`. To start it at login, right-click the tray icon and choose **Start with Windows**.
