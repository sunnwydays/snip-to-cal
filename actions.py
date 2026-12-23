"""What the bar can do: open apps, find files (Everything), search the web, and read/write Dash.

Each action returns a Result, which bar.py shows as a card (or as a pick list for files).
"""
import ctypes
import datetime as dt
import glob
import json
import os
import re
import shutil
import subprocess
import threading
import time
import webbrowser
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus, urlsplit

import win32api
import win32clipboard
import win32con

import reminders
import screen

HOME = Path.home()
NICKNAMES = Path(__file__).resolve().parent / "nicknames.json"
SEARCH_URL = "https://www.google.com/search?q="
DASH_URL = "https://dash-notes.vercel.app"
DASH_TIMEOUT_S = 10
MAX_FILES = 5               # rows in the pick list
MAX_LINES = 10              # notes or schedule blocks on one card
ANSWER_S = 60               # how long an answer card stays
ASK_S = 30              # a calendar card that asks which one
WALK_LIMIT = 20000          # most files looked at inside matching folders


@dataclass
class Result:
    title: str
    lines: list = field(default_factory=list)
    ok: bool = True
    files: list = field(default_factory=list)     # paths to pick from
    buttons: list = field(default_factory=list)   # (label, function returning a Result)
    seconds: int = 5                              # how long the card stays
    took_focus: bool = False                      # an app opened, so leave focus there
    guess: str = None                             # what the user called the app, when its name was guessed
    items: list = field(default_factory=list)     # bulleted items: str or (text, tag)
    footer: str = ""                              # subtle footer text (e.g. "+ 3 more")
    icon: str = None                              # optional card icon override ("list", "schedule", etc.)
    subtitle: str = ""                            # optional right-aligned header subtitle (e.g. "7 items")
    changed: str = ""           # what it left behind, told to the user if the request turns out to be wrong
    notes: list = field(default_factory=list)     # lines under any card, about corrections
    saved: str = None           # the words a correction was just saved for
    request: dict = None        # the log row, so the card can offer "Wrong"
    entries: list = field(default_factory=list)   # dated things: (title, detail, warning or None, buttons)
    row: bool = False           # buttons side by side
    body: str = ""              # long text, scrolled if it doesn't fit
    copy: str = ""              # what the card's Copy button copies
    quiet: bool = False         # nothing to show, e.g. a cancelled snip
    shows_itself: bool = False  # you see or hear that it worked, so no card
    events: list = field(default_factory=list)    # calendar events it added: {id, link, ev, minutes}
    undid: str = ""             # the `changed` text this took back

# ---------------------------------------------------------------- apps

_apps = {"at": 0.0, "list": []}
_apps_lock = threading.Lock()


def _load_apps():
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    folder = win32com.client.Dispatch("Shell.Application").NameSpace("shell:AppsFolder")
    _apps["list"] = [(i.Name, i.Path) for i in folder.Items()]


def apps(wait=True):
    """[(name, id)] of everything in the Start menu. Slow (~3 s), so an old list is refreshed in the background."""
    if not _apps["list"] and wait:
        with _apps_lock:
            if not _apps["list"]:
                _load_apps()
                _apps["at"] = time.time()
    elif _apps["list"] and time.time() - _apps["at"] > 3600:
        _apps["at"] = time.time()
        threading.Thread(target=_load_apps, daemon=True).start()
    return _apps["list"]


def _app_id(name):
    name = name.casefold().strip()
    return next((i for n, i in apps() if n.casefold() == name), None)


def app_phrase(text):
    """What the user called the app: "Open up Chrome." -> "chrome"."""
    words = re.sub(r"[.!?\s]+$", "", text.strip())
    return re.sub(r"^(open|launch|start)( up)?\s+", "", words, flags=re.I).casefold()


def exact_app(text):
    """The app's name if the request is just that, e.g. "Open Notepad." (no Haiku needed)."""
    phrase = app_phrase(text)
    return next((n for n, _ in apps() if n.casefold() == phrase), None)


def _nicknames():
    try:
        return json.loads(NICKNAMES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def nickname(phrase):
    """The app learned for this phrase, or None."""
    return _nicknames().get(phrase)


def learn(phrase, app, replace=False):
    """Remember what a phrase opens. app=None means the guess was wrong: don't learn this phrase by itself again."""
    names = _nicknames()
    if not phrase or len(phrase.split()) > 4 or (phrase in names and not replace):
        return False
    names[phrase] = app
    NICKNAMES.write_text(json.dumps(names, ensure_ascii=False, indent=2), encoding="utf-8")
    return True


def open_app(name, new_window=False, window=None):
    """Switch to the app if it has a window, else start it. window picks one by its title."""
    import windows
    app = _app_id(name)
    if not app:
        return Result(f"{name} isn't installed", ok=False)
    if not new_window:
        hwnd = windows.find_window(app, window)
        if hwnd:
            if windows.bring_up(hwnd):
                return Result(f"Switched to {name}", seconds=2, took_focus=True)
            return Result(f"{name} is already open", ["Windows didn't let me switch to it"], ok=False)
        if window:
            return Result(f"No {name} window called “{window}”", ok=False)
    os.startfile("shell:AppsFolder\\" + app)
    return Result(f"Opened {name}", seconds=2, took_focus=True)


def close_app(name, all_windows=False, window=None):
    """Close the app's last used window, or all of them. window picks by title. The app may ask to save first."""
    import windows
    app = _app_id(name)
    if not app:
        return Result(f"{name} isn't installed", ok=False)
    found, _ = windows.app_windows(app, window)
    if not found:
        return Result(f"No {name} window called “{window}”" if window else f"{name} isn't open", ok=False)
    if not all_windows:
        found = found[:1]
    left = windows.close(found)
    if not left:
        return Result(f"Closed {len(found)} {name} windows" if len(found) > 1 else f"Closed {name}", seconds=2)
    windows.bring_up(left[0])
    title = f"{len(left)} of {len(found)} {name} windows are still open" if len(found) > 1 else f"{name} is still open"
    return Result(title, ["It may be asking you to save"], ok=False)

# ---------------------------------------------------------------- system

# action: (media key, presses, card title). Each volume press is 2%.
KEYS = {"volume_up": (0xAF, 5, "Volume up"), "volume_down": (0xAE, 5, "Volume down"),
        "mute": (0xAD, 1, "Mute toggled"), "play_pause": (0xB3, 1, "Play / pause"),
        "next": (0xB0, 1, "Next track"), "previous": (0xB1, 1, "Previous track")}
SYSTEM_ACTIONS = [*KEYS, "lock", "sleep"]
# No card for these: Windows shows the volume, and the rest are plain to see. Playback keeps its card.
SILENT_ACTIONS = {"volume_up", "volume_down", "mute", "lock", "sleep"}
# Said exactly like this, no Haiku is needed
SYSTEM_PHRASES = {phrase: action for action, phrases in {
    "volume_up": "volume up|turn up the volume|turn the volume up|louder",
    "volume_down": "volume down|turn down the volume|turn the volume down|quieter",
    "mute": "mute|unmute", "play_pause": "play|pause|play pause|resume",
    "next": "next|next song|next track|skip|skip song",
    "previous": "previous|previous song|previous track|last song",
    "lock": "lock|lock my pc|lock the pc|lock my computer|lock the computer|lock the screen",
    "sleep": "sleep|go to sleep|sleep my pc|put my pc to sleep|put the computer to sleep",
}.items() for phrase in phrases.split("|")}
SLEEP_DELAY_S = 1.5         # so letting go of Enter doesn't wake it again


def system_phrase(text):
    """The system action if the request is just its name, e.g. "Mute." """
    return SYSTEM_PHRASES.get(" ".join(re.findall(r"[a-z]+", text.lower())))


def _sleep():
    powrprof = ctypes.windll.powrprof
    if powrprof.IsPwrSuspendAllowed():
        powrprof.SetSuspendState(False, False, False)
    else:   # "Modern Standby" PCs have no sleep call: they sleep when the screen is turned off
        win32api.PostMessage(win32con.HWND_BROADCAST, win32con.WM_SYSCOMMAND, win32con.SC_MONITORPOWER, 2)


def control_pc(action):
    if action == "lock":
        if not ctypes.windll.user32.LockWorkStation():
            return Result("Windows didn't lock", ok=False)
        return Result("Locked", shows_itself=True)
    if action == "sleep":
        threading.Timer(SLEEP_DELAY_S, _sleep).start()
        return Result("Going to sleep", shows_itself=True)
    key, presses, title = KEYS[action]
    for _ in range(presses):
        for flag in (win32con.KEYEVENTF_EXTENDEDKEY, win32con.KEYEVENTF_EXTENDEDKEY | win32con.KEYEVENTF_KEYUP):
            win32api.keybd_event(key, 0, flag, 0)
    return Result(title, seconds=2, changed=f"“{title}” was already done",
                  shows_itself=action in SILENT_ACTIONS)

# ---------------------------------------------------------------- clipboard

# Haiku writes this where the copied text belongs, and it is filled in here, so the clipboard isn't sent to it
CLIPBOARD = "{clipboard}"
# Words that point at the clipboard. Without one, it isn't read.
ON_SCREEN = re.compile(r"\bon (?:the |my |this )?screen\b|\bscreenshot\b", re.I)
POINTS = re.compile(r"\b(this|that|these|those|it|them|link|url|clipboard|copy|copied)\b", re.I)
# What may be taken from the clipboard into each input, in characters
CLIPBOARD_MAX = {"text": 2000, "query": 500, "url": 2000}


def clipboard_phrase(text):
    """(tool, input) if the request plainly means what is copied, e.g. "Google this." """
    words = " ".join(re.findall(r"[a-z]+", text.lower()))
    if re.fullmatch(r"(google|search( the web)?( for)?|look up) "
                    r"((this|that)( (error|message|word|phrase|name|term|text))?|it|what i copied|(the |my )?clipboard)",
                    words):
        return "search_web", {"query": CLIPBOARD}
    if re.fullmatch(r"(open|go to) (this|that|what i copied|(the |my )?clipboard|"
                    r"((this|that|the|my) )?(copied )?(link|url|website|address))", words):
        return "open_url", {"url": CLIPBOARD}
    return None


def clipboard_text():
    """(text, None), or (None, what is wrong with the clipboard)."""
    for attempt in range(20):
        try:
            win32clipboard.OpenClipboard()
            break
        except win32clipboard.error:    # another app is holding it
            if attempt == 19:
                return None, "The clipboard is busy. Ask again"
            time.sleep(0.05)
    try:
        if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
            text = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT).strip()
            return (text, None) if text else (None, "The clipboard is empty")
        if not win32clipboard.CountClipboardFormats():
            return None, "The clipboard is empty"
        if win32clipboard.IsClipboardFormatAvailable(win32con.CF_HDROP):
            return None, "The clipboard has files, not text"
        if win32clipboard.IsClipboardFormatAvailable(win32con.CF_DIB):
            return None, "The clipboard has a picture, not text"
        return None, "The clipboard has no text"
    finally:
        win32clipboard.CloseClipboard()


def fill_clipboard(args, said):
    """(args with the copied text filled in, None), or (None, a Result saying why not)."""
    def uses(v):
        return any(map(uses, v)) if isinstance(v, list) else isinstance(v, str) and CLIPBOARD in v

    wanting = [k for k, v in args.items() if uses(v)]
    if not wanting:
        return args, None
    if ON_SCREEN.search(said):
        return None, Result("Can't read that from the screen yet", ["Copy it and say “this”"], ok=False)
    if not POINTS.search(said):
        return None, Result("Say “this” or “clipboard” to use what you copied", ok=False)
    text, problem = clipboard_text()
    if problem:
        return None, Result(problem, ok=False)
    filled = dict(args)
    for key in wanting:
        value = text if key == "text" else " ".join(text.split())   # notes keep one item per line
        if len(value) > CLIPBOARD_MAX.get(key, 100):
            return None, Result("What you copied is too long for that", [f"{len(value)} characters"], ok=False)
        if key == "url" and args[key] == CLIPBOARD and not web_link(value):
            return None, Result("The clipboard isn't a link", [value[:100]], ok=False)
        if key == "url" and args[key] != CLIPBOARD:     # part of an address, such as a site's search
            value = quote_plus(value)
        fill = lambda v: v.replace(CLIPBOARD, value)
        filled[key] = [fill(v) for v in args[key]] if isinstance(args[key], list) else fill(args[key])
    return filled, None

def set_clipboard(text):
    """Put the text on the clipboard. False if another app is holding it."""
    for _ in range(20):
        try:
            win32clipboard.OpenClipboard()
            break
        except win32clipboard.error:
            time.sleep(0.05)
    else:
        return False
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, "\r\n".join(text.splitlines()))
        return True
    finally:
        win32clipboard.CloseClipboard()

# ---------------------------------------------------------------- screen

# Haiku writes this where something on screen belongs, and it is read from the screenshot here
SCREEN = "{screen}"
SNIP_PHRASES = {"copy text", "copy the text"}       # said exactly like this, no Haiku is needed
PREVIEW = 240               # characters of copied text shown on the card
before_snip = lambda: None  # bar.py takes its windows off the screen with this
_snips = 0                  # only the latest "copy text" takes the next snip


def snip_phrase(text):
    """True if the request is just "Copy text."."""
    return " ".join(re.findall(r"[a-z]+", text.lower())) in SNIP_PHRASES


def copy_text():
    """Snip a region and put the text in it on the clipboard."""
    global _snips
    _snips = mine = _snips + 1
    before_snip()
    img = screen.snip_image(lambda: mine != _snips)
    if img is None:     # cancelled or timed out
        return Result("Nothing snipped", ok=False, quiet=True)
    text = screen.read_text(img)
    if not text:
        return Result("No text found there", ok=False)
    if not set_clipboard(text):
        return Result("The clipboard is busy. Ask again", ok=False)
    start = text if len(text) <= PREVIEW else text[:PREVIEW].rstrip() + "…"
    return Result("Copied text", start.splitlines(), changed="The copied text is on your clipboard", seconds=8)


def ask_screen(said, shot):
    """Answer a question about what was on screen. The card stays for ANSWER_S."""
    if shot is None:
        return Result("Couldn't capture the screen", ok=False)
    text = screen.answer(shot, said)
    return Result("Answer", body=text, copy=text, seconds=ANSWER_S)


def tell_joke(joke):
    return Result("Joke", body=joke, copy=joke, seconds=ANSWER_S)


def fill_screen(tool, args, said, shot):
    """(args with what is on screen filled in, None), or (None, a Result saying why not). Only for new notes."""
    text = str(args.get("text", ""))
    on_screen = bool(ON_SCREEN.search(said))
    wants = any(SCREEN in str(v) for v in args.values()) or (tool == "add_note" and on_screen and CLIPBOARD in text)
    if not wants:
        return args, None
    if tool != "add_note":
        return None, Result("Can't read that from the screen yet", ["Copy it and say “this”"], ok=False)
    if not on_screen:
        return None, Result("Say “on screen” to take it from the screen", ok=False)
    if shot is None:
        return None, Result("Couldn't capture the screen", ok=False)
    found = "\n".join(screen.items(shot, said))
    if not found:
        return None, Result("Couldn't find that on screen", ok=False)
    place = SCREEN if SCREEN in text else CLIPBOARD
    return {**args, "text": text.replace(place, found)}, None

# ---------------------------------------------------------------- web

def web_query(text):
    """The query if the request plainly asks for a web search, e.g. "google best ramen"."""
    text = re.sub(r"[.!\s]+$", "", text.strip())
    if re.search(r"\b(this|that|what i copied) (on|in) \w+$", text, re.I):
        return None     # "search this on youtube": the copied text, on a site
    m = re.match(r"(?:google|look up|search (?:the )?(?:web|internet|online|google)(?: for)?)\s+(.+)", text, re.I)
    if m:
        return m[1]
    m = re.match(r"search(?: for)?\s+(.+)", text, re.I)
    if m and not re.search(r"\b(my|notes?|files?|folders?|pdfs?|dash|downloads|documents)\b", m[1], re.I):
        return m[1]
    return None


def search_web(query):
    webbrowser.open(SEARCH_URL + quote_plus(query))
    return Result("Searching the web", [query], took_focus=True, shows_itself=True)

# Endings that make a bare "name.ending" a website. Others, such as .md or .py, are file names.
ENDINGS = "com|org|net|ca|edu|gov|io|dev|app|ai|co|uk|us|me|tv|gg|info|xyz"
ADDRESS = re.compile(rf"(?:https?://\S+|www\.[^\s/]+\.\S+|(?:[a-z0-9-]+\.)+(?:{ENDINGS})(?:[:/?#]\S*)?)", re.I)


def url_phrase(text):
    """The address if the request is just one, e.g. "Open github.com." (no Haiku needed)."""
    words = re.sub(r"[.!?\s]+$", "", text.strip())
    words = re.sub(r"^(?:(?:open|visit)(?: up)?|go to)\s+", "", words, flags=re.I)
    return words if ADDRESS.fullmatch(words) else None


def web_link(url):
    """The address to open, or None. Only http and https: other links can start programs."""
    url = url.strip().strip("<>")
    if not re.match(r"[a-z][a-z0-9+.-]*:(?!\d)", url, re.I):      # no scheme; "localhost:3000" has a port, not one
        url = "https://" + url
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        ok = parts.scheme in ("http", "https") and ("." in host or host == "localhost") \
            and not re.search(r"[\s\\]", url)
    except ValueError:
        ok = False
    return url if ok else None


def open_url(url):
    link = web_link(url)
    if not link:
        return Result("That isn't a web link", [url[:200]], ok=False)
    webbrowser.open(link)
    return Result("Opening website", [link[:200]], took_focus=True, shows_itself=True)

# ---------------------------------------------------------------- files

SKIP_DIRS = {"appdata", "node_modules", "site-packages", "__pycache__", "windows", "programdata",
             "program files", "program files (x86)", "$recycle.bin", "$windows.~bt"}


def es_path():
    found = shutil.which("es") or next(iter(glob.glob(os.path.expandvars(
        r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\voidtools.Everything.Cli*\es.exe"))), None)
    if not found:
        raise RuntimeError("Everything's es.exe is missing: winget install voidtools.Everything.Cli")
    return found


def is_junk(path):
    return any(p.lower() in SKIP_DIRS or p.startswith(".") for p in Path(path).parts[1:])


def has_word(word, text):
    """Word starts in text at a boundary: "lab" is in "Lab2" and "MyLab", not in "syllabus"."""
    w = re.escape(word)
    return bool(re.search(rf"(?<![a-z]){w}", text, re.I) or
                re.search(rf"(?<=[a-z]){re.escape(word.capitalize())}", text))


@lru_cache(maxsize=5000)
def in_repo(folder):
    """True inside a git repo, where files are more often copies and test data than the original."""
    parent = os.path.dirname(folder)
    return os.path.exists(os.path.join(folder, ".git")) or (parent != folder and in_repo(parent))


def find_files(any_of, also, extensions, folders_only):
    """One name search for any_of, plus everything inside folders that match; ranked by also."""
    clean = lambda w: re.sub(r'[<>|"!*?:;\\/]', " ", w).strip()
    any_of = [w for w in map(clean, any_of) if w]
    if not any_of:
        return Result("Couldn't tell what to look for", ok=False)
    exts = {e.lower().lstrip(".") for e in extensions}
    # Everything needs quotes around phrases, and es.exe wants them unescaped: pass a raw command line.
    query = "|".join(f'"{w}"' if " " in w else w for w in any_of)
    out = subprocess.run(f'"{es_path()}" -n 3000 -sort dm-descending -cp 65001 {query}', capture_output=True,
                         timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
    if out.returncode:
        raise RuntimeError("Everything search failed: " + out.stderr.decode("utf-8", "replace").strip()[:200])

    hits, budget = {}, WALK_LIMIT
    for path in out.stdout.decode("utf-8", "replace").splitlines():
        if is_junk(path) or not any(has_word(w, os.path.basename(path)) for w in any_of):
            continue
        hits.setdefault(path, os.path.isdir(path))
    for folder in [p for p, is_dir in hits.items() if is_dir]:
        for root, dirs, names in os.walk(folder):
            dirs[:] = [d for d in dirs if not is_junk("x:\\" + d)]
            hits.update({os.path.join(root, d): True for d in dirs})
            hits.update({os.path.join(root, n): False for n in names})
            budget -= len(names) + 1
            if budget < 0:
                break
        if budget < 0:
            break

    scored = []
    for path, is_dir in hits.items():
        name, ext = os.path.basename(path), os.path.splitext(path)[1].lower().lstrip(".")
        if (folders_only and not is_dir) or (exts and not is_dir and ext not in exts):
            continue
        if exts and is_dir and not folders_only:
            continue
        named = any(has_word(w, name) for w in any_of)
        if folders_only and not named:
            continue
        try:
            age = (time.time() - os.path.getmtime(path)) / 86400
        except OSError:
            continue  # deleted since it was indexed
        score = sum(3 if has_word(w, name) else 1 if has_word(w, path) else 0 for w in also)
        score += 2 * named + 1 / (1 + age / 90)
        score += 2 * (os.path.splitext(name)[0].lower() in {w.lower() for w in any_of})
        score -= 2 * in_repo(os.path.dirname(path))
        scored.append((score, path))
    best = {}
    for score, path in sorted(scored, key=lambda s: (-s[0], len(s[1]))):
        best.setdefault(os.path.basename(path).lower(), path)  # copies of a file count once
    if not best:
        return Result("No files found", [f"Looked for: {', '.join(any_of)}"], ok=False)
    return Result("Files", files=list(best.values())[:MAX_FILES], seconds=20)


def open_path(path):
    os.startfile(path)

# ---------------------------------------------------------------- calendar

def _coming(date, start, said):
    """"Tuesday at 3", said on a Tuesday evening, is next week's: Haiku tends to pick today."""
    day, now = dt.date.fromisoformat(date), dt.datetime.now()
    if start and day == now.date() and f"{day:%A}".lower() in said.lower() \
            and dt.datetime.combine(day, dt.time.fromisoformat(start)) < now:
        day += dt.timedelta(days=7)
    return day.isoformat()


def _remind_minutes(text):
    """How long before the event to remind, or None for the usual. Google allows up to 4 weeks."""
    try:
        return min(max(round(float(text)), 0), 40320)
    except (ValueError, TypeError, OverflowError):
        return None


def _length(minutes):
    """90 -> "90 min", 120 -> "2 hour", 1440 -> "1 day"."""
    for size, name in ((1440, "day"), (60, "hour")):
        if minutes % size == 0:
            return f"{minutes // size} {name}"
    return f"{minutes} min"


def add_event(source, title, date, start, end, location, unsure, choices=(), remind_minutes="", said="", shot=None):
    """Add what was said, or what is on screen (shot) or copied, to Google Calendar. What was said also picks
    which events, and wins over what they show."""
    import calendar_events
    minutes = _remind_minutes(remind_minutes)
    if source == "words" and not date and shot is not None:
        source = "screen"       # no day said: the event is on screen
    if source == "words":
        ev = {"title": title.strip(), "date": date, "start": start or None, "end": end or None,
              "location": location or None, "notes": None, "unsure": unsure or None, "choices": list(choices)}
        try:
            ev["date"] = _coming(date, ev["start"], said)
            calendar_events.to_body(ev), calendar_events.when_text(ev)     # are the date and times usable?
        except ValueError:
            ev["title"] = ""
        if not ev["title"]:
            return Result("Couldn't tell what to add, or when", ["Say it with a day"], ok=False)
        return create_events([ev], minutes)
    if source == "screen":
        if shot is None:
            return Result("Couldn't capture the screen", ok=False)
        out = calendar_events.extract_events(screen.png_for_haiku(shot), request=said)
    else:
        if not POINTS.search(said):
            return Result("Say “this” or “clipboard” to use what you copied", ok=False)
        text, problem = clipboard_text()
        if problem:
            return Result(problem, ok=False)
        out = calendar_events.extract_events(text=text[:20000], request=said)
    if not out.get("events"):
        return Result("No events found", [out.get("none_reason") or ""], ok=False, seconds=8)
    if len(out["events"]) == 1:     # a day, time or place they said wins, even if Haiku kept the one shown
        said_values = {"date": date, "start": start, "end": end, "location": location}
        said_values = {k: v for k, v in said_values.items() if v}
        ev = out["events"][0]
        ev.update(said_values)
        asking = len(_choices(ev)) > 1
        ev["choices"] = [{**c, **said_values} for c in ev.get("choices") or []]
        if asking and len(_choices(ev)) < 2:    # what they said already answers it
            ev["unsure"] = None
    return create_events(out["events"], minutes)


def _choices(ev):
    """[(button text, event)] for what an unsure event could be. The text is only what tells them apart."""
    import calendar_events
    found = []
    for c in ev.get("choices") or []:
        new = {**ev, "date": c.get("date"), "start": c.get("start") or None,
               "location": c.get("location") or ev.get("location"), "unsure": None, "choices": []}
        try:
            if not new["start"]:
                new["end"] = None
            elif ev.get("start") and ev.get("end"):     # as long as before
                at = lambda t: dt.datetime.combine(dt.date.fromisoformat(new["date"]), dt.time.fromisoformat(t))
                new["end"] = f"{at(new['start']) + (at(ev['end']) - at(ev['start'])):%H:%M}"
            calendar_events.to_body(new), calendar_events.when_text(new)
        except (ValueError, TypeError):
            continue
        if all(any(new[k] != f[k] for k in ("date", "start", "location")) for f in found):
            found.append(new)
    found = found[:3]
    differ = [k for k in ("date", "start", "location") if len({f[k] for f in found}) > 1]

    def text(f):
        day, _, clock = calendar_events.when_text({**f, "end": None}).partition(", ")
        parts = {"date": day, "start": clock or "All day", "location": (f["location"] or "No place")[:24]}
        return ", ".join(parts[k] for k in differ)
    return [(text(f), f) for f in found]


def create_events(events, minutes=None):
    """Put the events on the calendar, with a popup this many minutes before."""
    import calendar_events
    minutes = calendar_events.REMINDER_MIN if minutes is None else minutes
    svc = calendar_events.calendar_service()
    created, failed = [], []
    for ev in events:
        try:    # one bad event must not hide the ones already added, which need their Undo
            body = calendar_events.to_body(ev)
            body["reminders"]["overrides"][0]["minutes"] = minutes
            res = svc.events().insert(calendarId="primary", body=body).execute()
            created.append({"id": res["id"], "link": res.get("htmlLink"), "ev": ev, "minutes": minutes})
        except Exception as e:
            failed.append(f"Not added: {ev.get('title')} ({str(e)[:150]})")
    if not created:
        return Result("Couldn't add it to your calendar", failed, ok=False, seconds=12)
    return events_result(created, failed)


def events_result(created, failed=()):
    """The card for added events, with Undo and Open."""
    import calendar_events
    n, minutes = len(created), created[0]["minutes"]
    reminder = f"{_length(minutes)} reminder" if minutes else "reminder at that time"
    entries, asks = [], False

    def pick(c, new):
        """The answer to "which one?": change the event that was added."""
        body = calendar_events.to_body(new)
        body["reminders"]["overrides"][0]["minutes"] = c["minutes"]
        calendar_events.calendar_service().events().update(calendarId="primary", eventId=c["id"], body=body).execute()
        c["ev"] = new
        return replace(events_result(created, failed), changed="")      # it was already noted as added
    for c in created:
        ev = c["ev"]
        detail = calendar_events.when_text(ev) + (f" · {ev['location']}" if ev.get("location") else "")
        picks = _choices(ev) if ev.get("unsure") else []
        if len(picks) > 1:
            asks = True
            entries.append((ev["title"], detail, ev["unsure"], [(text, lambda c=c, new=new: pick(c, new))
                                                                for text, new in picks]))
        else:
            entries.append((ev["title"], detail, ev.get("unsure"), []))
    changed = f"“{', '.join(c['ev']['title'] for c in created)}” was added to your calendar"

    def undo():
        svc, left = calendar_events.calendar_service(), []
        for c in created:
            try:
                svc.events().delete(calendarId="primary", eventId=c["id"]).execute()
            except Exception:
                left.append(c["ev"]["title"])
        if left:
            return Result("Couldn't remove everything", [f"Still there: {t}" for t in left], ok=False, seconds=12)
        return Result("Removed from your calendar", [c["ev"]["title"] for c in created], undid=changed)

    buttons = [("Undo", undo)]
    link = created[0]["link"]
    if link:
        buttons.append(("Open", lambda: webbrowser.open(link) and None))
    return Result(f"Added {n} event{'s' if n > 1 else ''} · {reminder}", list(failed), ok=not failed,
                  entries=entries, buttons=buttons, row=True, events=created, changed=changed, seconds=ASK_S if asks else 10)

# ---------------------------------------------------------------- reminders

def remind(text, in_minutes, date, time, said=""):
    """Later today: a popup from this app. Another day: a calendar event, so it reaches the phone."""
    text = text.strip() or "Reminder"
    now = dt.datetime.now()
    try:
        if in_minutes:
            minutes = float(in_minutes)
            if not 0 < minutes < 60 * 24 * 366:
                raise ValueError
            due = now + dt.timedelta(minutes=minutes)
            today = minutes <= 12 * 60 or due.date() == now.date()
        else:
            day = _coming(date or now.date().isoformat(), time, said)
            due = dt.datetime.combine(dt.date.fromisoformat(day), dt.time.fromisoformat(time))
            if due <= now:      # "at 5" after 5 in the morning means 17:00; after that, the next day's
                morning = re.search(r"\b(a\.?m\b|morning)|\dam\b", said, re.I)
                later = due + dt.timedelta(hours=12)
                if due.hour < 12 and later > now and not morning:
                    due = later
                else:
                    due += dt.timedelta(days=(now.date() - due.date()).days + 1)
            today = due.date() == now.date()
    except (ValueError, TypeError, OverflowError):
        return Result("Couldn't tell when to remind you", ["Say a time, or “in 20 minutes”"], ok=False)
    if not today:
        end = due + dt.timedelta(minutes=15)
        return create_events([{"title": text[0].upper() + text[1:], "date": due.date().isoformat(),
                               "start": f"{due:%H:%M}", "end": f"{end:%H:%M}", "location": None,
                               "notes": None, "unsure": None}], minutes=0)
    reminder = reminders.add(text, due)
    changed = f"A reminder “{text}” was set for {reminders.time_text(due)}"

    def undo():
        reminders.cancel(reminder["id"])
        return Result("Reminder cancelled", [text], undid=changed)
    return Result(f"Reminder at {reminders.time_text(due)}", [text], buttons=[("Undo", undo)], changed=changed,
                  seconds=6)


def list_reminders(cancelled=None):
    """The popups still to come, each with a cancel button."""
    rows = reminders.pending()

    def cancel(r):
        reminders.cancel(r["id"])
        return list_reminders(cancelled=r["text"])
    title = f"{len(rows)} reminder{'s' if len(rows) != 1 else ''}" if rows else "No reminders waiting"
    if cancelled:
        title = f"Cancelled “{cancelled[:40]}” · {title.lower()}"
    return Result(title, [] if rows else ["Ones for another day are in your calendar"], seconds=20,
                  entries=[(r["text"], reminders.time_text(r["due"]), None, [("Cancel", lambda r=r: cancel(r))])
                           for r in rows])

# ---------------------------------------------------------------- Dash

# Used in the prompt until the real list has been read from Dash.
CATEGORIES = ["Todo", "Buy", "Bring", "Working on", "Back burner", "Journal"]
_categories = {"at": 0.0, "list": []}


def _dash(method, path, **kw):
    import requests
    key = os.environ.get("DASH_API_KEY")
    if not key:
        raise RuntimeError("Dash isn't connected: add DASH_API_KEY to .env")
    r = requests.request(method, DASH_URL + path, timeout=DASH_TIMEOUT_S, allow_redirects=False,
                         headers={"Authorization": f"Bearer {key}"}, **kw)
    if not r.ok:
        try:
            why = r.json()["error"]
        except (ValueError, KeyError, TypeError):
            why = r.reason
        raise RuntimeError(f"Dash: {why} ({r.status_code})")
    return r.json()


def categories():
    """Dash categories with what each allows; [] if Dash can't be reached."""
    if time.time() - _categories["at"] > 3600 and os.environ.get("DASH_API_KEY"):
        try:
            _categories["list"] = _dash("GET", "/api/categories")["categories"]
        except Exception:
            pass  # the action itself will report the problem
        _categories["at"] = time.time()
    return _categories["list"]


def _text(note):
    return re.sub(r"^\s*-\s+", "", note["text"])


def add_note(text, category, force=False):
    body = {"text": text, "force": force}
    if category:
        body["category"] = category
    out = _dash("POST", "/api/notes", json=body)
    added, skipped, similar = (out.get(k) or [] for k in ("added", "skipped", "similar"))
    lines = [_text(n) for n in added]
    lines += [f"Already there: {s['input']}" for s in skipped]
    for s in similar:
        lines.append(f"Not added: {s['input']}. Looks like: {', '.join(_text(m) for m in s['matches'][:2])}")
    where = (added or skipped or similar or [{}])[0].get("category") or category or "Dash"
    res = Result(f"Added to {where}" if added else f"Nothing new in {where}", lines, ok=bool(added or skipped))
    if skipped:
        res.seconds = 6     # long enough to read what was already there
    if added:
        res.changed = f"“{', '.join(_text(n) for n in added)}” was added to {where} in Dash"
    if similar:
        again = "\n".join(s["input"] for s in similar)
        res.buttons = [("Add anyway", lambda: add_note(again, where, True))]
        res.seconds = 12
    return res


def read_notes(category, search, open_only):
    params = {"limit": MAX_LINES}
    if category:
        params["category"] = category
    if search:
        params["search"] = search
    if open_only and (category or "").lower() == "todo":
        params["openOnly"] = "true"
    out = _dash("GET", "/api/notes", params=params)
    items = [(_text(n), n["scheduled"]) if n.get("scheduled") else _text(n) for n in out["notes"]]
    lines = [f"{it[0]} · {it[1]}" if isinstance(it, tuple) else it for it in items]
    footer = f"+ {out['total'] - len(items)} more" if out["total"] > len(items) else ""
    if footer:
        lines.append(footer)
    title = category or "Notes"
    total = out["total"]
    subtitle = f"{total} item{'s' if total != 1 else ''}" if items else ""
    return Result(title if items else f"{title}: nothing found", lines, seconds=15,
                  items=items, footer=footer, icon="list", subtitle=subtitle)


def complete_note(search, category):
    params = {"search": search, "limit": 200}
    if category:
        params["category"] = category
    allowed = {c["name"] for c in categories() if c.get("checkable")}
    notes = [n for n in _dash("GET", "/api/notes", params=params)["notes"]
             if not allowed or n["category"] in allowed]
    if not notes:
        return Result(f'No open note matches "{search}"', ok=False)

    def tick(note):
        out = _dash("POST", "/api/notes/complete", json={"ids": [note["id"]]})
        if out.get("errors"):
            return Result("Couldn't tick it off", [out["errors"][0]["error"]], ok=False)
        return Result("Done", [_text(note)], changed=f"“{_text(note)}” is ticked off in Dash")
    if len(notes) == 1:
        return tick(notes[0])
    return Result("Which one?", buttons=[(f"{_text(n)[:60]} · {n['category']}", lambda n=n: tick(n))
                                         for n in notes[:MAX_FILES]], seconds=20)


def read_schedule(date, days):
    out = _dash("GET", "/api/schedule", params={"date": date, "days": max(1, min(7, days))})
    now = dt.datetime.now()
    lines = []
    items = []
    for day in out["days"]:
        today = day["date"] == f"{now:%Y-%m-%d}"
        if len(out["days"]) > 1:
            lines.append(day["heading"])
            items.append((day["heading"], ""))
        # today: only what's left
        blocks = [b for b in day["blocks"] if not today or b["end"] > now.hour * 60 + now.minute]
        for b in blocks:
            span = f"{b['startTime']}–{b['endTime']}"
            lines.append(f"{span}  {b['title']}")
            items.append((b["title"], span))
        if day["shelf"]:
            shelf_text = ", ".join(day["shelf"])
            lines.append("Any time: " + shelf_text)
            items.append((shelf_text, "Any time"))
        if not blocks and not day["shelf"]:
            empty = "Nothing left today" if today else "Nothing planned"
            lines.append(empty)
            items.append(empty)
    title = out["days"][0]["heading"] if len(out["days"]) == 1 else "Schedule"
    return Result(title, lines, seconds=15, items=items, icon="schedule")
