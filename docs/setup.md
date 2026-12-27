# Setup guide

Summon works on Windows 10/11 with no API keys, accounts, or extra apps. Everything beyond the Windows core is an optional connector that auto-detects when it is set up and stays hidden when it is not.

## Quick start (Windows core)

1. Install Python 3.12 and create the virtual environment:

   ```powershell
   py -3.12 -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   ```

2. Run the tray app:

   ```powershell
   .venv\Scripts\pythonw.exe tray.py
   ```

3. Press **Alt+Space** (or F15, or the forward side mouse button) from any window. Right-click the tray icon and choose **Start with Windows** to launch it at login.

## What works out of the box

With zero keys or optional apps configured, the bar handles:

- **Apps, windows, and tabs:** launch or switch to Start menu apps, close/minimize/maximize/snap windows across monitors, pin a window on top, switch or move windows across virtual desktops, go back to the last window, and close browser or editor tabs.
- **Sound, display, and PC controls:** volume, mute, per-app volume mixer, switch output/mic devices, mic mute and level, monitor brightness, Windows Night light, play/pause/skip/seek media controls, lock/sleep/hibernate, and CPU/GPU/RAM/battery/storage/specs cards.
- **Web and links:** Google search, site searches (`yt`, `s`), bookmarks, Google Maps routes and places (`gm`), and opening bare domains or `localhost <port>`.
- **Local utilities:** math and unit conversions, Win+V clipboard history, local Windows OCR snip (`copy text`), countdown timers and local popup reminders, user-folder file search (`f`), undo/again, **What can you do?**, and local Windows speech dismissal on result cards.

## Checking and toggling connectors

Run the status check from the repository root (reads `.env` and never prints secrets):

```powershell
.venv\Scripts\python.exe connectors.py
```

Add `--json` for machine-readable output. Each optional connector reports `ON`, `OFF`, `FALLBACK`, or forced states, plus the exact command or file needed to turn it on.

To override auto-detection or add settings, right-click the tray icon and choose **Edit › Connectors** (opens `connectors.json`), then choose **Restart** from the tray menu:

```json
{
  "printer": false,
  "everything": {
    "roots": ["C:\\Users\\you\\Projects", "D:\\Archive"]
  },
  "calendar": {
    "tz": "America/New_York"
  },
  "dash": {
    "url": "https://your-dash-instance.example.com"
  },
  "fixes": {
    "agent": "claude"
  }
}
```

Use `true` or `false` to force any connector on or off. Leaving a connector out keeps auto-detection.

## Optional integrations

| Connector | What it adds | Auto-enables when |
| --- | --- | --- |
| `anthropic` | Natural-language Haiku routing, screen Q&A, **Where to click**, screen/clipboard calendar extraction | `ANTHROPIC_API_KEY` is in `.env` |
| `everything` | Instant whole-PC file search (recommended) | `es.exe` is installed and Everything is running |
| `calendar` | Google Calendar event creation and cross-day reminders | `credentials.json` or `token.json` is in the repo root |
| `vscode` | Open projects, pre-type terminal commands, ask Claude/Codex/Antigravity in VS Code | VS Code is installed or has `globalStorage` |
| `git` | Safe `pull`, `push`, `fetch`, `status`, and `log` in projects | Git is installed |
| `ai_usage` | 5-hour/7-day quota rings and corner agent done/needs-input alerts | Claude Code, Codex, or Antigravity is installed |
| `fixes` | Small code fixes in isolated git worktrees with review popup | Git and at least one coding CLI are installed |
| `discord` | Send and check Discord messages via BetterDiscord (`d` shortcut) | `SummonLink.plugin.js` is installed in BetterDiscord |
| `muse` | Send questions to Muse/Arlo in Brave (`m` shortcut) browser video speed, and pausing one tab of several | Muse Native Messaging host and `pipe.key` exist |
| `dash` | Read/add/tick off Dash notes and view schedule (`t`/`b` shortcuts, **Today**/**Todo** chips) | `DASH_API_KEY` is in `.env` |
| `printer` | Read-only Bambu Lab 3D printer status and finish notifications | Paired in Bambu Studio or configured in `connectors.json` / env |

Two voice extras are also optional and checked by `connectors.py`:

- **Vosk local short commands** (40 MB offline model for instant phrases beside dictation)
- **Wispr Flow** (auto-detected whenever the Wispr Flow window is running)

### 1. `anthropic` — Natural-language routing and screen answers

Create a `.env` file in the repo root and add:

```env
ANTHROPIC_API_KEY=sk-ant-...
```

Restart Summon. Without this key, direct phrases and shortcuts still work; anything that needs Haiku returns a setup card instead of throwing an error.

### 2. `everything` — Fast whole-PC file search

Recommended for instant whole-PC search. Install [Everything](https://www.voidtools.com/) and its CLI:

```powershell
winget install voidtools.Everything.Cli
```

Start Everything and leave it running in the tray. If Everything isn't installed or isn't running, Summon falls back automatically to a cached pure-Python scan of `Desktop`, `Documents`, `Downloads`, `Pictures`, `Videos`, `Music`, OneDrive, project folders, and top-level home entries. Override the scanned folders with `everything.roots` in `connectors.json`.

### 3. `calendar` — Google Calendar

1. Put your Google OAuth desktop client file at `credentials.json` in the repo root.
2. Sign in once:

   ```powershell
   .venv\Scripts\python.exe calendar_events.py --auth
   ```

   This saves `token.json` locally.

Summon detects your Windows timezone automatically. Override it with `SUMMON_TZ` (or `TZ`) in `.env`, or `calendar.tz` in `connectors.json`. Without Google Calendar, reminders for future days are saved locally in `reminders.json`.

### 4. Voice extras (Vosk and Wispr Flow)

- **Vosk short commands:** download the 40 MB model into `models/` and restart Summon:

  ```powershell
  .venv\Scripts\python.exe voice_commands.py --install
  ```

- **Wispr Flow:** just keep Wispr Flow running. Opening the bar triggers `DICTATE` (`Win+\`` by default in `bar.py`). Set `DICTATE = None` or `LOCAL_COMMANDS = False` in `bar.py` to turn either off.

### 5. `vscode` and `git`

Both auto-enable when VS Code and Git are installed. They power project switching (`open my <project> project`), safe git commands (`git status`, `git pull`, `git push`, `git fetch`, `git log`), pre-typed PowerShell commands in Windows Terminal (falls back to PowerShell if `wt` isn't installed), and filling prompts into VS Code agent chats (`ask Claude ...`, `ask Codex ...`, `ask Gemini ...`).

### 6. `ai_usage`

Auto-enables when Claude Code (`~/.claude`), Codex (`~/.codex`), or Antigravity (`agy`) is installed. Shows the **AI** chip in the bar and polls `~/.claude/claude-status/` for done/needs-input alerts (yielding when AI Usage Tracker is open).

### 7. `fixes`

Auto-enables when Git and at least one of the `claude`, `codex`, or `agy` CLIs are installed. Runs small fixes in detached git worktrees under `%LOCALAPPDATA%\Summon\Fixes`. Set `"fixes": {"agent": "codex"}` (or `"claude"` / `"antigravity"`) in `connectors.json` to pick the default agent.

### 8. `discord`

1. Install [BetterDiscord](https://betterdiscord.app/).
2. Install the plugin:

   ```powershell
   .venv\Scripts\python.exe discord_link.py --install
   ```

3. Enable **SummonLink** in Discord under **Settings › BetterDiscord › Plugins**.
4. Restart Summon. Use **Edit › Discord names** in the tray menu to add short names or server channel links.

### 9. `muse`

See [docs/muse.md](muse.md#enable-muse-in-brave) for the full walkthrough:

1. Load `scripts/muse-probe/` as an unpacked extension in `brave://extensions` and copy its 32-letter ID.
2. Register the Native Messaging host:

   ```powershell
   .venv\Scripts\python.exe muse.py --install EXTENSION_ID
   ```

3. Reload the extension, open a signed-in tab at `muse.ai`, and restart Summon.

This bridge also powers browser video speed controls on the media card. Without it, media playback controls and tab jumping still work, and the speed row stays hidden.

### 10. `dash`

Add your Dash API key (and optional URL) to `.env`:

```env
DASH_API_KEY=...
DASH_URL=https://your-dash-instance.example.com
```

You can also set `dash.url` in `connectors.json`. When `dash` is off, the **Today**/**Todo** chips, `t`/`b` shortcuts, and default `Dash` bookmark stay hidden.

### 11. `printer` (Bambu Lab, read-only)

Auto-enables when a printer is paired in Bambu Studio (reads Bambu Studio's local config and uses `data/bambu.cert` for TLS verification). Without Bambu Studio, configure `serial`, `access_code`, and optional `ip`/`name` under `"printer"` in `connectors.json`, or set `BAMBU_SERIAL`, `BAMBU_ACCESS_CODE`, and `BAMBU_PRINTER_IP` in `.env`. Only Bambu's read-only `pushall` status request is ever published, and your access code is never logged, cached, or shown.

## Moving to another PC or customizing

These personal files are gitignored and stay local to each machine:

- `.env` — API keys and optional `DASH_URL` / `SUMMON_TZ`
- `connectors.json` — explicit on/off overrides and connector settings
- `credentials.json`, `token.json` — Google Calendar OAuth
- `bookmarks.json`, `shortcuts.json` — custom bookmarks and shortcuts (edit from the tray menu)
- `nicknames.json`, `project_names.json`, `corrections.json`, `words.txt` — learned app/project names, corrections, and dictation vocabulary
- `discord_names.json` — Discord short names
- `reminders.json`, `bar.jsonl`, `cards.jsonl` — local reminders and logs

On a second PC: clone the repo, run the 3-step Quick Start, run `.venv\Scripts\python.exe connectors.py`, copy over `.env` (or only the keys you want) and any JSON configs you care about, then run the `--install` / `--auth` commands for the optional integrations you actually use there.
