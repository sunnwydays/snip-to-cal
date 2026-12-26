# Jarvis

A Windows tray app. Press Alt+Space in any window, say or type what you want, and a small card says what happened: open an app, find a file, add an event from the screen to Google Calendar, set a reminder, look something up.

- [docs/bar.md](docs/bar.md): every feature, key and setting
- [docs/demo.html](docs/demo.html): what you can say
- [docs/architecture.html](docs/architecture.html): how it works inside
- [Architecture](ARCHITECTURE.md) explains the design decisions.
- [Ask Muse](docs/muse.md) covers Arlo, the Brave extension and reply cards.
- [The media card](docs/media.md) controls what is playing.
- [Making answers feel instant](docs/responsiveness.md): why cards open without a wait, and how to keep it that way
- [Backlog](BACKLOG.md) collects parked ideas.

## Setup (Windows only)

1. `py -3.12 -m venv .venv`
2. `.venv\Scripts\pip install -r requirements.txt`
3. Follow [Setup in docs/bar.md](docs/bar.md#setup) for the keys in `.env`, file search and Dash.
4. For Google Calendar, put your Google OAuth desktop `credentials.json` in this folder and run `.venv\Scripts\python calendar_events.py --auth` once.
5. Optional — [connect Muse in Brave](docs/muse.md#enable-muse-in-brave).

## Run

`.venv\Scripts\pythonw.exe tray.py`. To start it at login, right-click the tray icon and choose **Start with Windows**.
