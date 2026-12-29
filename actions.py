"""What the bar can do: apps, windows, tabs, files, the web, PC controls, answers, calendar, timers and Dash.

Each action returns a Result, which bar.py shows as a card (or as a pick list for files).
"""
import ast
import asyncio
import ctypes
import difflib
import datetime as dt
import glob
import io
import json
import math
import operator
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

import psutil
import win32api
import win32clipboard
import win32con
import win32gui

import ai_usage as ai_quota
import brightness
import connectors
import media
import nightlight
import pcstats
import phrases
import reminders
import screen

HOME = Path.home()
NICKNAMES = Path(__file__).resolve().parent / "nicknames.json"
SEARCH_URL = "https://www.google.com/search?q="
DASH_URL = "https://dash-notes.vercel.app"
DASH_TIMEOUT_S = 10


def dash_url() -> str:
    """Base URL for Dash: connectors.json dash.url, DASH_URL env var, or default."""
    return str(connectors.config("dash").get("url") or os.environ.get("DASH_URL") or DASH_URL).rstrip("/")


def dash_configured() -> bool:
    """Whether DASH_API_KEY is present in the environment."""
    return bool(os.environ.get("DASH_API_KEY", "").strip())


def dash_available() -> bool:
    """Whether the optional Dash connector is turned on."""
    return connectors.enabled("dash", auto=dash_configured)
MAX_FILES = 5               # rows in the pick list
MAX_LINES = 10              # notes or schedule blocks on one card
ANSWER_S = 5, 30            # shortest and longest a written answer stays, by its length
ASK_S = 20              # a card that waits for you to choose
LOOK_S = 10             # a card to look over, like the schedule. Hovering or pinning keeps it
WALK_LIMIT = 20000          # most files looked at inside matching folders


class Link(str):
    """Text on a card that is a button too: fn() is what a click on it does."""

    def __new__(cls, text, fn):
        link = super().__new__(cls, text)
        link.fn = fn
        return link


class Head(str):
    """An item that is a heading for the ones under it."""


class Done(str):
    """An item that was just done, shown with a check in place of its bullet."""


class Note(str):
    """A Dash note on a card: a click ticks it off, and another brings it back."""

    def __new__(cls, text, id):
        note = super().__new__(cls, text)
        note.id, note.done, note.busy = id, False, False
        return note


def reading_time(text):
    """How long a card with this much to read stays: a moment to look over, then 4 words a second."""
    return min(ANSWER_S[1], max(ANSWER_S[0], math.ceil(3 + len(text.split()) / 4)))


@dataclass
class Result:
    title: str
    lines: list = field(default_factory=list)
    ok: bool = True
    files: list = field(default_factory=list)     # paths to pick from
    buttons: list = field(default_factory=list)   # (label or picture, function returning a Result)
    seconds: int = None                           # how long the card stays: 5, or 8 for a problem, unless given
    took_focus: bool = False                      # an app opened, so leave focus there
    guess: str = None                             # what the user called the app, when its name was guessed
    items: list = field(default_factory=list)     # bulleted items: str or (text, tag)
    hero: dict = None       # Card.hero's arguments, for a card with one main thing
    under: list = field(default_factory=list)     # with hero: the items still listed under it
    rings: list = field(default_factory=list)     # concentric AI usage rings per provider
    footer: str = ""                              # subtle footer text (e.g. "+ 3 more")
    icon: str = None                              # optional card icon override ("list", "schedule", etc.)
    subtitle: str = ""                            # optional right-aligned header subtitle (e.g. "7 items")
    changed: str = ""           # what it left behind, told to the user if the request turns out to be wrong
    notes: list = field(default_factory=list)     # lines under any card, about corrections
    saved: str = None           # the words a correction was just saved for
    request: dict = None        # the log row, so the card can offer "Wrong"
    entries: list = field(default_factory=list)   # dated things: (title, detail, warning or None, buttons)
    row: bool = False           # buttons side by side
    more: list = field(default_factory=list)      # with row: the ones you need less, behind "•••"
    intro: list = field(default_factory=list)     # lines above the body, the first one brighter
    body: str = ""              # long text, scrolled if it doesn't fit
    copy: str = ""              # what the card's Copy button copies
    quiet: bool = False         # nothing to show, e.g. a cancelled snip
    shows_itself: bool = False  # you see or hear that it worked, so no card
    events: list = field(default_factory=list)    # calendar events it added: {id, link, ev, minutes}
    undid: str = ""             # the `changed` text this took back
    undo: object = None         # a function that takes it back, for "undo"
    many: tuple = None          # (verb, function of the ticked buttons' numbers): the last button is "All N"
    reminder: str = None        # id of the timer or reminder just set
    phrases: list = field(default_factory=list)   # examples to click into the bar
    shuffle: object = None      # a function that returns other examples
    link: str = ""              # the web page with the same list, for the card's button
    chat: object = None         # a function that shows the Muse chat, for the card's button
    live: object = None         # a function that reads this card afresh. Its buttons then change it in place
    refresh: object = None      # a function returning a fresh Result, shown as a header icon left of Pin
    stale_refresh: object = None  # optional one-shot silent background refresh when cached data is stale
    signature: object = None    # what it shows, compared to see if that refresh changed anything
    touched: bool = False       # you ticked something on it, so that refresh leaves it alone
    private: bool = False       # its buttons show your own text, so what they say isn't logged
    unlogged: bool = False      # nothing about it is logged, not even its title
    player: object = None       # a Player, for a card with media controls
    outgoing: object = None     # a message that sends itself unless cancelled: discord_chats.Outgoing
    discord: object = None      # a function that brings Discord up, for the card's "Show in Discord" arrow
    info: bool = False          # it tells you something you asked, however short, so it isn't gone in a second
    circle: dict = None         # what to circle on the screen, from pointing.py
    logged: str = ""            # its title in the log, when the real one says what is on the screen
    audible: bool = False       # its sound tells you something, such as the new volume, so it plays however quick it was
    watched: bool = False       # you were looking when it came, so it needs no extra time in the corner

    def __post_init__(self):
        if self.seconds is None:
            self.seconds = 5 if self.ok else 8

# ---------------------------------------------------------------- apps

_apps = {"at": 0.0, "list": []}
_apps_lock = threading.Lock()


def _load_apps():
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    folder = win32com.client.Dispatch("Shell.Application").NameSpace("shell:AppsFolder")
    _apps["list"] = _prefer_programs([(i.Name, i.Path) for i in folder.Items()])


def _prefer_programs(found):
    """A pinned folder doesn't hide a program of the same name, and "Blender" means the newest "Blender N.N"."""
    programs = {n.casefold() for n, i in found if not os.path.isdir(i)}
    found = [(n, i) for n, i in found if n.casefold() not in programs or not os.path.isdir(i)]
    newest = {}
    for n, i in found:
        m = re.fullmatch(r"(.+?) (\d+(?:\.\d+)+)", n)
        if m:
            version = tuple(map(int, m[2].split(".")))
            key = m[1].casefold()
            if key not in newest or version > newest[key][0]:
                newest[key] = version, i
    return [(n, newest[n.casefold()][1] if n.casefold() in newest else i) for n, i in found]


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


def unquoted(text):
    """The words without the `backticks` Wispr Flow puts around a command. Ones inside a sentence stay."""
    m = re.fullmatch(r"\s*`+([^`]+)`+[.,!?]*\s*", text)
    return m[1].strip() if m else text


def app_phrase(text):
    """What the user called the app: "Open up Chrome." -> "chrome"."""
    words = re.sub(r"[.!?\s]+$", "", text.strip())
    return re.sub(r"^(open|launch|start)( up)?\s+", "", words, flags=re.I).casefold()


def exact_app(text):
    """The app's name if the request is just that, e.g. "Open Notepad." (no Haiku needed)."""
    phrase = app_phrase(text)
    names = {n.casefold(): n for n, _ in reversed(apps())}
    return names.get(phrase) or names.get(re.sub(r"^(?:my|the) | app$", "", phrase))


def open_list(text):
    """The calls if the request is just a list of apps and bookmarks, e.g. "Notepad, Spotify and Gmail", else None."""
    import bookmarks
    parts = re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+", app_phrase(text))
    calls = []
    for part in parts if len(parts) > 1 else []:
        app = exact_app(part) or nickname(part)
        call = bookmarks.call(part) or (app and ("open_app", {"name": app}))
        if not call:
            return None
        if call not in calls:
            calls.append(call)
    return calls or None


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
    code = bool(window) and "visualstudiocode" in windows._plain(f"{name} {app}")
    if code and new_window:     # "a window in X" means that project, not an empty one
        return open_project(window)
    if not new_window:
        hwnd = windows.find_window(app, window)
        if hwnd:
            if windows.bring_up(hwnd):
                return Result(f"Switched to {name}", seconds=2, took_focus=True)
            return Result(f"{name} is already open", ["Windows didn't let me switch to it"], ok=False)
        if code:
            return open_project(window)
        if window:
            return Result(f"No {name} window called “{window}”", ok=False)
    try:
        os.startfile("shell:AppsFolder\\" + app)
    except FileNotFoundError:   # uninstalled or updated since the apps were listed
        with _apps_lock:
            _load_apps()
            _apps["at"] = time.time()
        now = _app_id(name)
        if not now or now == app:
            return Result(f"{name} isn't installed any more", ok=False)
        os.startfile("shell:AppsFolder\\" + now)
    return Result(f"Opened {name}", seconds=2, took_focus=True)


def _named(name, window=None):
    """(the windows the words mean, whether they are one app's). An app by its name or nickname, else any window
    with the words in its title."""
    import windows
    app = _app_id(name) or _app_id(nickname(app_phrase(name)) or "") if name else None
    if app:
        return windows.app_windows(app, window)[0], True
    return (windows.mentioning(window or name) if window or name else []), False


def _choose(title, choices, act, verb, everything=None):
    """A list you can take one, several or all of. choices is [(label, item)] and act takes a list of items.
    "All" means the ones listed, unless everything says otherwise."""
    items = [item for _, item in choices]
    whole = items if everything is None else everything
    buttons = [(label, lambda x=item: act([x])) for label, item in choices]
    buttons.append((f"All {len(whole)}", lambda: act(whole)))
    return Result(title, buttons=buttons, many=(verb, lambda picked: act([items[i] for i in picked])), seconds=ASK_S)


def close_app(name=None, all_windows=False, window=None, front=None):
    """Close the app's last used window, or all of them. window picks by title. With neither name nor window, the
    one you were in. The app may ask to save first."""
    import windows
    if name or window:
        found, one_app = _named(name, window)
        if not found:
            if name and not _app_id(name):
                return Result(f"No window called “{window or name}”", ok=False)
            return Result(f"No {name} window called “{window}”" if window else f"{name} isn't open", ok=False)
    else:
        found, one_app = [h for h in [windows.current(front)] if h], True
        if not found:
            return Result("There is no window to close", ok=False)

    def shut(hwnds):
        what = name or (windows.title(hwnds[0], 40) if len(hwnds) == 1 else "")
        left = windows.close(hwnds)
        if not left:
            many = f"Closed {len(hwnds)} {what + ' ' if what else ''}windows"
            return Result(many if len(hwnds) > 1 else f"Closed {what}", seconds=2)
        windows.bring_up(left[0])
        stuck = [h for h in left if windows.is_folder(h)]
        if len(stuck) == len(left):     # a folder has nothing to save, so it is File Explorer that broke
            return Result("File Explorer won't close it", ["It goes for good when you sign out or restart"], ok=False,
                          seconds=ASK_S, buttons=[("Hide it" if len(left) == 1 else "Hide them",
                                                   lambda: windows.hide(stuck) or Result("Hidden", seconds=2))])
        title = f"{len(left)} of {len(hwnds)} windows are still open" if len(hwnds) > 1 else f"{what} is still open"
        return Result(title, ["It may be asking you to save"], ok=False)
    if not all_windows and not one_app and len(found) > 1:
        return _choose("Which one should I close?", [(windows.title(h), h) for h in found[:MAX_FILES]], shut, "Close")
    return shut(found if all_windows else found[:1])


_pinned = set()     # windows kept on top from here


def move_windows(moves, front=None):
    """Move, size, minimize or maximize windows. moves is [{name, window, place, screen, desktop}]; with no name or
    window it is the one you were in. Without a screen each stays on its own, except that two or more being tiled
    together go to the screen you are on. desktop sends it to another virtual desktop, or "here" brings it."""
    import win32gui
    import windows
    here = windows.current(front)
    named = {m.get("screen") for m in moves if m.get("screen")}
    shared = named.pop() if len(named) == 1 else None    # said once, it covers the others
    together = here and not shared and sum(m.get("place") in windows.PLACES for m in moves) > 1
    done, problems, asking = [], [], []

    def apply(hwnd, place, screen, desktop):
        origin, snap = windows.desktop_of(hwnd), windows.snapshot(hwnd)
        minimized = win32gui.IsIconic(hwnd)
        placed = bool(place or screen)
        if placed:
            if screen:
                target = windows.screen_named(screen, hwnd)
            else:
                target = windows.screen_of(here) if together else None
            windows.move(hwnd, place, target)
        if desktop:
            if windows.desktop_of(hwnd) != desktop:
                windows.move_to_desktop(hwnd, desktop)
            if minimized and not placed and desktop == windows.current_desktop():
                windows.move(hwnd, "restore")
        return hwnd, place, snap, origin, placed, minimized

    def step_aside():
        """If the window you were in has gone to another desktop, give the focus to one that's still here."""
        if not (here and windows.on_other_desktop(here)):
            return False
        other = next((h for h in windows.real_windows()
                      if not windows.on_other_desktop(h) and not win32gui.IsIconic(h)), None)
        if other:
            windows.bring_up(other)
        return True

    def finish(moved):
        """Bring the moved windows to the front and say how to take it back."""
        away = [hwnd for hwnd, *_ in moved if windows.on_other_desktop(hwnd)]
        raised = [hwnd for hwnd, place, *_ in moved if place != "minimize" and hwnd not in away]
        for hwnd in reversed(raised):
            windows.bring_up(hwnd)
        left = step_aside()

        def undo():
            stuck = 0
            for hwnd, _, snap, origin, placed, minimized in reversed(moved):
                if not win32gui.IsWindow(hwnd):
                    continue
                try:
                    if placed:
                        if windows.on_other_desktop(hwnd):     # put it back from here, or Windows goes to it
                            windows.move_to_desktop(hwnd, windows.current_desktop())
                        windows.put_back(hwnd, snap)
                    elif minimized and not win32gui.IsIconic(hwnd):
                        win32gui.ShowWindow(hwnd, win32con.SW_SHOWMINNOACTIVE)
                    if origin and windows.desktop_of(hwnd) != origin:
                        windows.move_to_desktop(hwnd, origin)
                except (win32gui.error, ValueError):
                    stuck += 1
            step_aside()
            if stuck:
                return Result("Couldn't put it all back", ok=False)
            return Result("Put back", shows_itself=True, took_focus=True)
        result = Result("Moved", shows_itself=True, took_focus=bool(raised) or left, undo=undo,
                        changed="A window was moved")
        if away:    # you can't see where it went, so say so
            result.title = f"Moved to desktop {windows.desktop_of(away[0])}"
            result.lines = [windows.title(hwnd) for hwnd in away]
            result.shows_itself, result.seconds = False, 3
        return result

    for m in moves:
        name, window, place = m.get("name"), m.get("window"), m.get("place")
        screen = m.get("screen") or shared
        if screen not in windows.SCREENS:
            screen = None
        desktop = m.get("desktop")
        if desktop in (None, "", "null"):
            desktop = None
        else:
            try:
                desktop = windows.desktop_named(str(desktop))
            except ValueError as e:
                problems.append(str(e))
                continue
        if not (place is None and (screen or desktop)) and place not in windows.MOVES:
            problems.append(f"Can't move a window to “{place}”" if place else
                            f"Didn't catch where to put {window or name or 'the window'}")
            continue
        if name or window:
            found, one_app = _named(name, window)
            if desktop:     # of an app's windows, one that isn't there yet
                found = sorted(found, key=lambda h: windows.desktop_of(h) == desktop)
        else:
            found, one_app = [h for h in [here] if h], True
        if not found:
            problems.append(f"No window for “{window or name}”" if window or name else "There is no window to move")
        elif len(found) > 1 and not one_app:
            where = (place or (f"{screen} screen" if screen else f"desktop {desktop}")).replace("_", " ").capitalize()
            asking += [(f"{where}: {windows.title(h, 45)}", (h, place, screen, desktop)) for h in found[:MAX_FILES]]
        else:
            try:
                done.append(apply(found[0], place, screen, desktop))
            except (win32gui.error, ValueError) as e:
                problems.append(f"Couldn't move {windows.title(found[0], 40)}: "
                                + (str(e) if isinstance(e, ValueError) else "Windows didn't allow it"))
    result = finish(done) if done else Result("Couldn't move it", ok=False)
    if asking or problems:
        result.shows_itself, result.ok = False, bool(done) or bool(asking)
        result.title = "Which one?" if asking else ("Moved some of them" if done else "Couldn't move it")
        result.lines, result.seconds = problems, 20
        if asking:
            choice = _choose("", asking, lambda chosen: finish([apply(*c) for c in chosen]), "Move")
            result.buttons, result.many = choice.buttons, choice.many
    return result


def pin_window(on=True, name=None, front=None):
    """Keep a window on top of the others, or stop. With no name it is the one you were in. Unpinning from some
    other window lets go of the ones pinned from here, since a pinned video is rarely the one you are in."""
    import win32gui
    import windows
    if name:
        hwnds = _named(name)[0][:1]
    else:
        here = windows.current(front)
        hwnds = [here] if here else []
        if not on and not (here and windows.on_top(here)):
            hwnds = [h for h in _pinned if win32gui.IsWindow(h) and windows.on_top(h)]
    if not hwnds:
        return Result(f"No window called “{name}”" if name else "No window is pinned" if not on else
                      "There is no window to pin", ok=False)

    def put(state):
        for hwnd, top in state:
            if win32gui.IsWindow(hwnd):
                windows.set_on_top(hwnd, top)
                (_pinned.add if top else _pinned.discard)(hwnd)

    before = [(h, windows.on_top(h)) for h in hwnds]
    try:
        put([(h, on) for h in hwnds])
    except win32gui.error:
        return Result("Windows wouldn't let me", ["It may be running as administrator."], ok=False)

    def undo():
        put(before)
        return Result("Put back")
    title = "Pinned on top" if on else "Unpinned"
    lines = [windows.title(h) for h in hwnds]
    return Result(title, lines, seconds=3, undo=undo, changed=f"“{lines[0]}” was {'pinned' if on else 'unpinned'}")


def go_back(front=None):
    """Switch to the window used before this one."""
    import windows
    here = windows.current(front)
    other = next((h for h in windows.real_windows() if h != here and not win32gui.IsIconic(h)), None)
    if not other or not windows.bring_up(other):
        return Result("There is no window to go back to", ok=False)
    return Result("Switched back", shows_itself=True, took_focus=True)


def switch_desktop(to):
    """Go to another virtual desktop: a number, "next" or "previous"."""
    import windows
    before = windows.current_desktop()

    def undo():
        try:
            windows.go_to_desktop(before)
        except ValueError as e:
            return Result(str(e), ok=False)
        return Result(f"Desktop {before}", shows_itself=True, took_focus=True)
    try:
        number = windows.desktop_named(str(to))
        if number == before:
            return Result(f"You're already on desktop {number}", seconds=2)
        windows.go_to_desktop(number)
    except ValueError as e:
        return Result(str(e), ok=False)
    return Result(f"Desktop {number}", shows_itself=True, took_focus=True, undo=undo,
                  changed="The desktop was switched")


def list_windows(app=None, desktop=None):
    """The open windows, of one app or all of them, each a button that switches to it. desktop keeps those on one
    virtual desktop, or with "other" those on any but yours."""
    import windows
    if app:
        found, _ = _named(app)
    else:
        found = windows.real_windows()
    here = windows.current_desktop()
    numbers = {h: windows.desktop_of(h) for h in found}
    where = ""
    if desktop not in (None, "", "null"):
        try:
            if desktop == "other":
                windows.desktop_named("here")      # says so if desktops can't be read
                wanted, where = None, " on your other desktops"
            else:
                wanted = windows.desktop_named(str(desktop))
                where = f" on desktop {wanted}"
        except ValueError as e:
            return Result(str(e), ok=False)
        found = sorted((h for h in found if numbers[h] and (numbers[h] == wanted if wanted else numbers[h] != here)),
                       key=numbers.get)
    if not found:
        if where:
            return Result(f"No {app + ' ' if app else ''}windows{where}", info=True)
        return Result(f"No {app} windows open" if app else "No windows open", ok=False)

    def switch(hwnd):
        if not windows.bring_up(hwnd):
            return Result("Windows didn't let me switch to it", ok=False)

    def label(hwnd):
        text = win32gui.GetWindowText(hwnd)
        if app:
            text = re.sub(rf"\s+[-–—]\s+{re.escape(app)}$", "", text, flags=re.I)
        other = f"  (desktop {numbers[hwnd]})" if numbers[hwnd] not in (None, here) else ""
        return (text if len(text) <= 55 else text[:54] + "…") + other
    title = f"{len(found)} {app + ' ' if app else ''}window{'s' if len(found) != 1 else ''}{where}"
    more = [f"+ {len(found) - MAX_LINES} more"] if len(found) > MAX_LINES else []
    return Result(title, more, buttons=[(label(h), lambda h=h: switch(h)) for h in found[:MAX_LINES]], seconds=LOOK_S)

# ---------------------------------------------------------------- tabs

TAB_APPS = {"code.exe", "notepad.exe", "explorer.exe", "windowsterminal.exe"}    # besides browsers
CTRL, SHIFT = 0x11, 0x10


def close_tabs(which="current", match=None, every=False, front=None):
    """current: the tab you're on. all: every tab of the window you were in. matching: browser tabs whose title
    mentions match, one or every one."""
    import tabs
    import windows
    if which == "matching" and match:
        import uiautomation as auto
        with auto.UIAutomationInitializerInThread():
            return _close_matching(match, every)
    hwnd = windows.current(front)
    program = windows.program(hwnd) if hwnd else ""
    browser = program in tabs.BROWSERS
    if not browser and not (program in TAB_APPS and (which == "current" or program == "code.exe")):
        return Result("Can't close tabs there", [windows.title(hwnd)] if hwnd else [], ok=False)
    name = windows.title(hwnd, 50)
    if which == "current":
        chords = [(CTRL, ord("W"))]
    else:
        chords = [(CTRL, SHIFT, ord("W"))] if browser else [(CTRL, ord("K")), (CTRL, ord("W"))]
    if not windows.send_keys(hwnd, *chords):
        return Result("Couldn't switch to that window", ["Nothing was closed"], ok=False)
    result = Result("Closed the tab" if which == "current" else "Closed all the tabs", [name], seconds=3,
                    took_focus=True, changed=f"Tabs were closed in {name}")
    if browser or (program == "code.exe" and which == "current"):
        def undo():
            others = [hwnd] if win32gui.IsWindow(hwnd) else \
                [h for h in windows.real_windows() if windows.program(h) == program]
            if not others or not windows.send_keys(others[0], (CTRL, SHIFT, ord("T"))):
                return Result("Couldn't reopen it", ["Press Ctrl+Shift+T in the app"], ok=False)
            return Result("Reopened", shows_itself=True, took_focus=True)
        result.undo, result.buttons = undo, [("Reopen", undo)]
        result.seconds = 6
    return result


def _close_matching(match, every):
    """Runs with UI Automation set up on this thread."""
    import tabs
    import windows
    found = [(h, tab) for h in tabs.browser_windows() for tab in tabs.of(h)]
    wanted = tabs.matching([tab for _, tab in found], match)
    found = [(h, tab) for h, tab in found if any(tab is w for w in wanted)]
    if not found:
        return Result(f"No “{match}” tab open", ok=False)

    def shut(chosen):
        import uiautomation as auto
        with auto.UIAutomationInitializerInThread():
            closed = [(h, tab[0]) for h, tab in reversed(chosen) if tabs.close(h, tab)][::-1]
        if not closed:
            return Result("Couldn't close the tab" + ("s" if len(chosen) > 1 else ""), ok=False)

        def undo():
            left = 0
            for hwnd, _ in closed:
                others = [hwnd] if win32gui.IsWindow(hwnd) else tabs.browser_windows()
                if not others or not windows.send_keys(others[0], (CTRL, SHIFT, ord("T"))):
                    left += 1
                time.sleep(0.2)
            if left:
                return Result(f"Couldn't reopen {left}", ["Press Ctrl+Shift+T in the browser"], ok=False)
            return Result("Reopened", shows_itself=True, took_focus=True)
        names = [t for _, t in closed]
        closed_rows = [Done(t if len(t) <= 50 else t[:49] + "…") for t in names[:6]]
        more = f"+ {len(names) - 6} more" if len(names) > 6 else ""
        missed = len(chosen) - len(closed)
        title = f"Closed {len(closed)} tabs" if len(closed) > 1 else "Closed the tab"
        return Result(title + (f", {missed} left open" if missed else ""), items=closed_rows, footer=more, ok=not missed,
                      seconds=8,
                      buttons=[("Reopen", undo)], undo=undo, changed=f"Tabs matching “{match}” were closed")

    if len(found) > 1 and not every:
        return _choose("Which tab?", [(tab[0][:55], (h, tab)) for h, tab in found[:MAX_FILES]], shut, "Close",
                       everything=found)
    return shut(found)

# ---------------------------------------------------------------- system

# action: (media key, presses, card title). Each volume press is 2%.
KEYS = {"volume_up": (0xAF, 5, "Volume up"), "volume_down": (0xAE, 5, "Volume down"),
        "mute": (0xAD, 1, "Mute toggled"), "play_pause": (0xB3, 1, "Play / pause"),
        "next": (0xB0, 1, "Next track"), "previous": (0xB1, 1, "Previous track")}
SYSTEM_ACTIONS = [*KEYS, "lock", "sleep", "hibernate"]
# No card for these: Windows shows the volume, and the rest are plain to see. Playback keeps its card.
SILENT_ACTIONS = {"volume_up", "volume_down", "mute", "lock", "sleep", "hibernate"}
# Said exactly like this, no Haiku is needed
SYSTEM_PHRASES = {phrase: action for action, phrases in {
    "volume_up": "volume up|turn up the volume|turn the volume up|louder",
    "volume_down": "volume down|turn down the volume|turn the volume down|quieter",
    "mute": "mute|unmute", "play_pause": "play|pause|play pause|resume|unpause",
    "next": "next|next song|next track|skip|skip song",
    "previous": "previous|previous song|previous track|last song",
    "lock": "lock|lock my pc|lock the pc|lock my computer|lock the computer|lock the screen",
    "sleep": "sleep|go to sleep|sleep my pc|put my pc to sleep|put the computer to sleep",
    "hibernate": "hibernate|hibernate my pc|hibernate the pc|hibernate my computer|hibernate the computer",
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


def _hibernate():
    # shutdown.exe turns on the permission to do this itself
    subprocess.run(["shutdown", "/h"], creationflags=subprocess.CREATE_NO_WINDOW)


def control_pc(action):
    if action == "lock":
        if not ctypes.windll.user32.LockWorkStation():
            return Result("Windows didn't lock", ok=False)
        return Result("Locked", shows_itself=True)
    if action == "sleep":
        threading.Timer(SLEEP_DELAY_S, _sleep).start()
        return Result("Going to sleep", shows_itself=True)
    if action == "hibernate":
        if not ctypes.windll.powrprof.IsPwrHibernateAllowed():
            return Result("Hibernate is turned off in Windows", ok=False)
        threading.Timer(SLEEP_DELAY_S, _hibernate).start()
        return Result("Hibernating", shows_itself=True)
    key, presses, title = KEYS[action]
    for _ in range(presses):
        for flag in (win32con.KEYEVENTF_EXTENDEDKEY, win32con.KEYEVENTF_EXTENDEDKEY | win32con.KEYEVENTF_KEYUP):
            win32api.keybd_event(key, 0, flag, 0)
    opposite = {"volume_up": "volume_down", "volume_down": "volume_up", "mute": "mute",
                "play_pause": "play_pause", "next": "previous", "previous": "next"}[action]
    return Result(title, seconds=2, changed=f"“{title}” was already done",
                  shows_itself=action in SILENT_ACTIONS, audible=action in ("volume_up", "volume_down", "mute"),
                  undo=lambda: control_pc(opposite))


def _speakers():
    import comtypes
    from pycaw.pycaw import AudioUtilities
    comtypes.CoInitialize()
    return AudioUtilities.GetSpeakers().EndpointVolume


def set_volume(level):
    level = max(0, min(100, round(float(level))))
    volume = _speakers()
    before, muted = volume.GetMasterVolumeLevelScalar(), volume.GetMute()

    def undo():
        volume = _speakers()
        volume.SetMasterVolumeLevelScalar(before, None)
        volume.SetMute(muted, None)
        return Result(f"Volume {round(before * 100)}%", shows_itself=True, audible=True)
    volume.SetMasterVolumeLevelScalar(level / 100, None)
    if level:
        volume.SetMute(0, None)
    return Result(f"Volume {level}%", seconds=2, shows_itself=True, audible=True, undo=undo,
                  changed=f"The volume was set to {level}%")

# ---------------------------------------------------------------- audio devices

FLOWS = {"output": 0, "mic": 1}             # EDataFlow: render, capture
ROLES = (0, 1, 2)                           # ERole: console, multimedia, communications (calls)
# Words you might use for a device, and words its Windows name might have instead
ALIASES = {word: names.split() for words, names in (
    ("headphones headphone headset earbuds earphones airpods buds", "headphone headset earphone earbud airpods buds"),
    ("webcam camera", "webcam camera cam"),
    ("monitor tv hdmi", "monitor display hdmi tv"),
    ("laptop builtin", "realtek array internal"),
) for word in words.split()}
DEVICE_WORDS = {*ALIASES, "speaker", "speakers", "mic", "microphone"}


def _audio():
    import comtypes
    from pycaw.pycaw import AudioUtilities
    comtypes.CoInitialize()
    return AudioUtilities


def _devices(device):
    """The connected devices of one kind."""
    return _audio().GetAllDevices(data_flow=FLOWS[device], device_state=1)


def _default(device, role=1):
    """The default device for this role, or None if there is none."""
    import comtypes
    audio = _audio()
    try:
        found = audio.GetDeviceEnumerator().GetDefaultAudioEndpoint(FLOWS[device], role)
    except comtypes.COMError:
        return None
    return audio.CreateDevice(found)


def _make_default(device_id, role):
    from pycaw.constants import ERole
    _audio().SetDefaultDevice(device_id, roles=[ERole(role)])


def _device_name(dev):
    return re.sub(r"\(R\)|\(TM\)", "", dev.FriendlyName or "Unnamed device")


def _level(dev):
    return round(dev.EndpointVolume.GetMasterVolumeLevelScalar() * 100)


def match_devices(device, name):
    """The connected devices that "name" could mean. Their own words beat ALIASES."""
    words = re.findall(r"[a-z0-9]+", name.lower().replace("built-in", "builtin").replace("built in", "builtin"))
    skip = {"my", "the", "a", "audio", "sound", "device", "output", "input", "one"}
    skip |= {"mic", "microphone"} if device == "mic" else set()
    words = [w for w in words if w not in skip]
    if len(words) > 1:      # "monitor speakers"
        words = [w for w in words if w not in ("speaker", "speakers")] or words
    if not words:
        return []
    found = [(d, re.findall(r"[a-z0-9]+", _device_name(d).lower())) for d in _devices(device)]
    for names_for in (lambda w: (w,), lambda w: ALIASES.get(w, (w,))):
        hits = [d for d, parts in found
                if all(any(p.startswith(n) for n in names_for(w) for p in parts) for w in words)]
        if hits:
            return hits
    return []


def _use(device, dev):
    """Make dev the default for everything, calls included."""
    kind, name = "Output" if device == "output" else "Mic", _device_name(dev)
    before = {role: old.id for role in ROLES if (old := _default(device, role))}
    if all(before.get(role) == dev.id for role in ROLES):
        return Result(f"{kind} already in use", [name], seconds=3)

    def undo():
        for role, old in before.items():
            _make_default(old, role)
        return Result(f"{kind} switched back", [_device_name(_default(device))], seconds=3)
    for role in ROLES:
        _make_default(dev.id, role)
    return Result(f"{kind} switched", [name], seconds=3, undo=undo,
                  changed=f"The {kind.lower()} was switched to {name}")


def _device_buttons(device, found):
    """A button per device, which switches to it."""
    current, calls = _default(device), _default(device, 2)
    buttons = []
    for d in found:
        name = _device_name(d)
        name = name if len(name) <= 45 else name[:44] + "…"
        if current and d.id == current.id:
            name += "  (current)"
        elif calls and d.id == calls.id:
            name += "  (calls)"
        buttons.append((name, lambda d=d: _use(device, d)))
    return buttons


def audio_info(device="output", show="device"):
    """show: "device" the one in use, "volume" its level and mute, "list" every connected one."""
    device = device if device in FLOWS else "output"
    kind, plural = ("Output", "outputs") if device == "output" else ("Mic", "mics")
    if show == "list":
        found = _devices(device)
        if not found:
            return Result(f"No {plural} found", ok=False)
        title = f"{len(found)} {plural if len(found) > 1 else plural[:-1]}"
        return Result(title, buttons=_device_buttons(device, found), seconds=LOOK_S)
    current, calls = _default(device), _default(device, 2)
    if not current:
        return Result(f"No {kind.lower()} found", ok=False)
    other = calls if calls and calls.id != current.id else None
    if show != "volume":
        lines = [_device_name(current)] + ([f"Calls use {_device_name(other)}"] if other else [])
        return Result("Output device" if device == "output" else "Microphone", lines, seconds=3, info=True)

    def state(dev):
        muted, level = dev.EndpointVolume.GetMute(), _level(dev)
        if device == "output":
            return f"Muted (volume {level}%)" if muted else f"Volume {level}%"
        return f"Mic muted (volume {level}%)" if muted else f"Mic on, volume {level}%"
    lines = [_device_name(current)] + ([f"Calls use {_device_name(other)}, {state(other).lower()}"] if other else [])
    return Result(state(current), lines, seconds=3, info=True)


def set_audio_device(device="output", name=""):
    device = device if device in FLOWS else "output"
    kind = "output" if device == "output" else "mic"
    found = match_devices(device, name)
    if len(found) == 1:
        return _use(device, found[0])
    if found:
        return Result(f"Which {kind}?", buttons=_device_buttons(device, found), seconds=20)
    return Result(f"No {kind} called “{name}”", ok=False, buttons=_device_buttons(device, _devices(device)),
                  seconds=20)


def set_mic(level=None, muted=None):
    """Mic volume and mute. Muting covers the mic calls use too."""
    current = _default("mic")
    if not current:
        return Result("No mic found", ok=False)
    if level is None and muted is None:
        return Result("Say a mic volume, mute or unmute", ok=False)
    mics = {current.id: current}
    if level is None:
        mics.update({d.id: d for role in ROLES if (d := _default("mic", role))})
    else:
        level = max(0, min(100, round(float(level))))
    before = {i: (d.EndpointVolume.GetMasterVolumeLevelScalar(), d.EndpointVolume.GetMute()) for i, d in mics.items()}

    def undo():
        audio = _audio()
        for i, (scalar, was_muted) in before.items():
            volume = audio.CreateDevice(audio.GetDeviceEnumerator().GetDevice(i)).EndpointVolume
            volume.SetMasterVolumeLevelScalar(scalar, None)
            volume.SetMute(was_muted, None)
        return Result("Mic put back", seconds=2)
    mute = muted if muted is not None else False if level else None     # a level above 0 unmutes
    for d in mics.values():
        if level is not None:
            d.EndpointVolume.SetMasterVolumeLevelScalar(level / 100, None)
        if mute is not None:
            d.EndpointVolume.SetMute(int(mute), None)
    title = f"Mic volume {level}%" if level is not None else "Mic muted" if muted else "Mic unmuted"
    return Result(title, [_device_name(current)], seconds=3, undo=undo, changed=f"“{title}” was already done")


def audio_phrase(words):
    """(tool, input) for set phrases about audio devices and the mic. words is lower case without punctuation."""
    words = words.replace("’", "'")
    match = lambda pattern: re.fullmatch(pattern, words)
    mic = r"(?:mic|microphone)"
    ask = r"(?:what(?:'s| is|s)|check|show(?: me)?|tell me)(?: my| the)?(?: current)?"
    kinds = r"(output|input|mic|microphone|speaker)"
    info = lambda word, show: ("audio_info", {"device": "mic" if word in ("input", "mic", "microphone") else "output",
                                              "show": show})
    if match(rf"(?:{ask} )?{mic} (?:volume|level)"):
        return info("mic", "volume")
    if match(rf"{ask} volume(?: level)?|how loud is (?:it|the volume|my (?:pc|computer))"):
        return info("output", "volume")
    if match(rf"am i (?:muted|on mute)|is (?:my |the )?{mic} (?:muted|on|off)"):
        return info("mic", "volume")
    if match(r"is (?:my |the )?(?:sound|volume|speakers?|pc|computer) muted"):
        return info("output", "volume")
    m = match(rf"(?:what|which) (?:audio |sound )?{kinds}s?(?: devices?)? (?:are there|are available|do i have|"
              rf"can i use)") or \
        match(rf"(?:list|show(?: me)?)(?: all)?(?: of)?(?: my| the)?(?: available)? (?:audio |sound )?{kinds}"
              rf"(?:s| devices)") or \
        match(rf"list (?:my |the )?{kinds}s?(?: devices?)?")
    if m:
        return info(m[1], "list")
    if match(r"(?:what|which) (?:audio|sound) devices (?:are there|do i have)|list (?:my |the )?audio devices"):
        return info("output", "list")
    m = match(rf"(?:{ask}|current) (?:audio |sound )?{kinds}s?(?: device)?") or \
        match(rf"(?:what|which) (?:audio |sound )?{kinds}s?(?: device)? (?:am i (?:using|on)|is (?:this|being used))")
    if m:
        return info(m[1], "device")
    if match(rf"{ask} audio device|what am i (?:listening|playing) (?:on|through)"):
        return info("output", "device")
    m = match(rf"(?:set |change )?(?:my |the )?{mic}(?: volume| level)? (?:to |at )?(\d{{1,3}})(?: ?%| percent)?")
    if m:
        return "set_mic", {"level": int(m[1]), "muted": None}
    m = match(rf"(mute|unmute) (?:(?:my |the )?{mic}|me|myself)") or match(rf"{mic} (mute|unmute|on|off)") or \
        match(rf"turn (on|off) (?:my |the )?{mic}") or match(rf"turn (?:my |the )?{mic} (on|off)")
    if m:
        return "set_mic", {"level": None, "muted": m[1] in ("mute", "off")}

    # Switching: only when a connected device fits, so "switch to chrome" and the like go on to Haiku
    def switch(name, *devices):
        for device in devices:
            if match_devices(device, name):
                return "set_audio_device", {"device": device, "name": name}
        return None
    which = lambda word: "mic" if word in ("input", "mic", "microphone") else "output"
    m = match(r"(?:switch|change|set) (?:my |the )?(mic|microphone|input|output|speakers?|audio|sound)"
              r"(?: device)? to (?:my |the )?(.+)")
    if m:
        return switch(m[2], which(m[1]))
    m = match(rf"use (?:my |the )?(.+?) (?:as|for)(?: my| the)? {kinds}s?")
    if m:
        return switch(m[1], which(m[2]))
    m = match(r"(?:use|switch to|change to) (?:my |the )?(.+)")
    if m and DEVICE_WORDS & set(m[1].split()):
        return switch(m[1], *(["mic"] if {"mic", "microphone"} & set(m[1].split()) else ["output", "mic"]))
    return None

# ---------------------------------------------------------------- the volume of each app

STEP = 20       # "turn Discord down", "dim the screen"


def _app_sessions():
    """{app: [its sound sessions]} on every connected output, the ones making sound first. Not this app's own."""
    from pycaw.api.audiopolicy import IAudioSessionControl2
    from pycaw.utils import AudioSession
    found = {}
    for dev in _devices("output"):
        sessions = dev.AudioSessionManager.GetSessionEnumerator()
        for i in range(sessions.GetCount()):
            session = AudioSession(sessions.GetSession(i).QueryInterface(IAudioSessionControl2))
            if session.State == 2 or session.ProcessId == os.getpid():      # 2: the app has gone
                continue
            name = "System sounds"
            if session.ProcessId:
                try:
                    path = psutil.Process(session.ProcessId).exe()
                except (psutil.Error, OSError):
                    continue
                name = pcstats.described(path)
            found.setdefault(name, []).append(session)
    return dict(sorted(found.items(), key=lambda kv: (not _sounding(kv[1]), kv[0].casefold())))


def _sounding(sessions):
    return any(s.State == 1 for s in sessions)


def _app_level(sessions):
    """(volume, muted) of an app. The loudest counts, and it is muted only if all of it is."""
    volumes = [s.SimpleAudioVolume for s in sessions]
    return round(100 * max(v.GetMasterVolume() for v in volumes)), all(v.GetMute() for v in volumes)


def _match_app(found, name):
    """The names in found that "name" means."""
    said = media.plain(name)
    for test in (lambda n: n == said, lambda n: said in n or n in said,
                 lambda n: said in media.SITES and any(b in n for b in media.BROWSERS)):
        hits = [app for app in found if said and test(media.plain(app))]
        if hits:
            return hits
    # Half heard: "S code" is the only one with "code" in its name
    words = {w for w in re.findall(r"[a-z0-9]+", name.casefold()) if len(w) >= 4}
    hits = [app for app in found if app != "System sounds" and words & set(re.findall(r"[a-z0-9]+", app.casefold()))]
    return hits if len(hits) == 1 else []


def _mixer(title=None, lines=(), ok=True, order=()):
    """Every app with sound, each a button that mutes or unmutes it. Those in order stay where they were."""
    def label(app, sessions):
        level, muted = _app_level(sessions)
        return f"{app}  " + ("muted" if muted else f"{level}%" + ("  (playing)" if _sounding(sessions) else ""))

    def toggle(app):
        now = _app_sessions().get(app)
        if not now:
            return Result(f"{app} has no sound right now", ok=False)
        return app_volume(app, muted=not _app_level(now)[1])
    found = _app_sessions()
    found = {app: found[app] for app in [*(a for a in order if a in found), *(a for a in found if a not in order)]}
    if not found:
        return Result(title or "No apps are using sound", list(lines), ok=ok, info=True)
    return Result(title or "App volumes", [*lines, "Click an app to mute or unmute it"], ok=ok, seconds=LOOK_S,
                  live=lambda: _mixer(order=list(found)),
                  buttons=[(label(a, s), lambda a=a: toggle(a)) for a, s in list(found.items())[:MAX_LINES]])


def app_volume(app=None, level=None, change=None, muted=None):
    """Set, move or mute one app's volume. With nothing to change, or no app, show them all."""
    if not app:
        return _mixer()
    found = _app_sessions()
    hits = _match_app(found, app)
    if not hits:
        return _mixer(f"{app} has no sound right now", ok=False)
    sessions, name = [s for hit in hits for s in found[hit]], " and ".join(hits)
    was, was_muted = _app_level(sessions)
    if level is None and change is None and muted is None:
        return Result(f"{name} {'muted' if was_muted else f'{was}%'}", seconds=3, info=True)
    if level is None and change is not None:
        level = was + float(change)
    if level is not None:
        level = max(0, min(100, round(float(level))))
    if muted is None and level:     # a level above 0 unmutes
        muted = False
    before = [(s.SimpleAudioVolume, s.SimpleAudioVolume.GetMasterVolume(), s.SimpleAudioVolume.GetMute())
              for s in sessions]

    def undo():
        import comtypes
        comtypes.CoInitialize()
        for volume, scalar, mute in before:
            volume.SetMasterVolume(scalar, None)
            volume.SetMute(mute, None)
        return Result(f"{name} {'muted' if was_muted else f'{was}%'}", seconds=2)
    for volume, _, _ in before:
        if level is not None:
            volume.SetMasterVolume(level / 100, None)
        if muted is not None:
            volume.SetMute(int(muted), None)
    title = f"{name} muted" if muted else f"{name} {level}%" if level is not None else f"{name} unmuted"
    return Result(title, seconds=2, undo=undo, changed=f"“{title}” was already done")


def _known_app(words):
    """The app these words name exactly, by its own name, a nickname or a site that plays in the browser."""
    words = re.sub(r"^(?:my|the) ", "", words)
    if media.plain(words) in media.SITES:
        return words
    return nickname(words) or next((n for n, _ in apps() if n.casefold() == words), None)


def app_volume_phrase(words):
    """(tool, input) for set phrases about the volume of one app, or of each."""
    match = lambda pattern: re.fullmatch(pattern, words.replace("’", "'"))
    call = lambda app=None, level=None, change=None, muted=None: (
        "app_volume", {"app": app, "level": level, "change": change, "muted": muted})
    if match(r"(?:(?:show|open)(?: me)? )?(?:the |my )?(?:volume mixer|app volumes)|"
             r"(?:show(?: me)?|what's) (?:the )?volume of (?:each|every) app|"
             r"what(?:'s| is) making (?:that |the |all that )?(?:noise|sound)|"
             r"(?:what|which) apps are (?:playing|making|using) (?:sound|audio|noise)"):
        return call()
    m = match(r"(mute|unmute) (.+)")
    if m and (app := _known_app(m[2])):
        return call(app, muted=m[1] == "mute")
    m = match(r"(?:set )?(.+?)(?:'s)? volume (?:to |at )?(\d{1,3})(?: ?%| percent)?") or \
        match(r"turn (.+?) (?:up|down) to (\d{1,3})(?: ?%| percent)?")
    if m and (app := _known_app(m[1])):
        return call(app, level=int(m[2]))
    m = match(r"turn (up|down) (.+)")
    app, way = (m[2], m[1]) if m else (None, None)
    m = match(r"turn (.+) (up|down)")
    app, way = (m[1], m[2]) if m else (app, way)
    if app and (app := _known_app(app)):
        return call(app, change=STEP if way == "up" else -STEP)
    return None

# ---------------------------------------------------------------- brightness

SCREENS = ["left", "right", "main", "second", "other", "laptop"]


def _screens(which, front):
    """The monitors meant, left to right. None is all of them."""
    import windows
    if which == "laptop":
        own = brightness.built_in()
        if own is None:
            raise ValueError("The laptop's own screen isn't on")
        return [own]
    if which in SCREENS:
        return [windows.screen_named(which, front or 0)]
    return sorted((int(m[0]) for m in win32api.EnumDisplayMonitors()),
                  key=lambda s: win32api.GetMonitorInfo(s)["Monitor"][:2])


def set_brightness(level=None, change=None, screen=None, front=None):
    """Set or move the brightness of one screen, or all of them. With neither, show it."""
    try:
        screens = _screens(screen, front)
    except ValueError as e:
        return Result(str(e), ok=False)
    own = brightness.built_in()
    others = [s for s in _screens(None, front) if s != own]
    names = {s: "Laptop screen" if s == own else f"Monitor {others.index(s) + 1}" if len(others) > 1 else "Monitor"
             for s in screens}
    before = {s: brightness.get(s) for s in screens}
    stuck = [f"{names[s]} can't be controlled from Windows" for s in screens if before[s] is None]
    before = {s: now for s, now in before.items() if now is not None}
    if not before:
        return Result("Couldn't reach the brightness", stuck, ok=False)
    if level is None and change is None:
        return Result("Brightness", stuck, items=[(names[s], f"{now}%") for s, now in before.items()], seconds=3)
    wanted = {s: max(0, min(100, round(float(level) if level is not None else now + float(change))))
              for s, now in before.items()}
    stuck += [f"{names[s]} didn't change" for s, to in wanted.items() if not brightness.set(s, to)]

    def undo():
        for s, was in before.items():
            brightness.set(s, was)
        return Result("Brightness put back", shows_itself=True)
    title = "Brightness " + ", ".join(f"{to}%" for to in dict.fromkeys(wanted.values()))
    # A monitor that never answers would fail every "brightness 40", so only say so if it was the one asked for
    return Result(title, stuck, ok=not (stuck and screen), seconds=3, shows_itself=not stuck, undo=undo,
                  changed=f"“{title}” was already done")


def brightness_phrase(words):
    """(tool, input) for set phrases about brightness."""
    match = lambda pattern: re.fullmatch(pattern, words.replace("’", "'"))
    which = rf"(?:(?:the |my )?(?P<screen>{'|'.join(SCREENS)})(?: (?:screen|monitor))?(?:'s)?)"
    number = r"(?P<level>\d{1,3})(?: ?%| percent)?"

    def call(m, change=None):
        parts = m.groupdict()
        level = parts.get("level")
        return "set_brightness", {"level": int(level) if level else None, "change": None if level else change,
                                  "screen": parts.get("screen")}
    m = match(rf"(?:(?:what's|what is|check|show(?: me)?) )?(?:my |the )?(?:current )?(?:screen )?brightness"
              rf"(?: (?:of|on) {which})?")
    if m:
        return call(m)
    m = match(rf"(?:set |turn |change )?(?:the |my )?(?:screen )?brightness (?:to |at |up to |down to )?{number}"
              rf"(?: on {which})?") or \
        match(rf"(?:set |turn |change )?(?:the |my )?(?:screen )?brightness (?:of|on) {which} (?:to |at )?{number}") or \
        match(rf"(?:set |turn )?{which} brightness (?:to |at )?{number}") or \
        match(rf"(?:dim|brighten) (?:{which}|(?:the |my )?screens?) to {number}") or \
        match(rf"set {which} to {number} brightness")
    if m:
        return call(m)
    screens = rf"(?:{which}|(?:the |my |both )?(?:screens?|monitors?)|it)"
    for change, verb, more, way in ((STEP, "brighten", "brighter", "up"), (-STEP, "dim", "dimmer", "down")):
        m = match(rf"{verb} {screens}") or match(rf"{more}|make {screens} {more}") or \
            match(rf"(?:turn )?(?:the |my )?(?:screen )?brightness {way}(?: on {which})?") or \
            match(rf"turn {way} (?:the |my )?(?:screen )?brightness(?: on {which})?")
        if m:
            return call(m, change)
    return None

# ---------------------------------------------------------------- how the PC is doing

PC_INFO = ["usage", "memory", "cpu", "gpu", "battery", "storage", "specs"]


def pc_info(show="usage", fresh=False):
    """How busy the PC is, which apps take the memory, CPU or GPU, or what is in the PC. fresh: measure CPU and GPU
    from now, not since the bar opened."""
    gb = lambda n: f"{n / pcstats.GB:.1f} GB"
    if show == "specs":
        return Result("This PC", items=pcstats.specs(), seconds=LOOK_S, icon="list")
    if show == "battery":
        level = pcstats.battery()
        return Result(f"Battery {level}" if level else "This PC has no battery", seconds=3, info=True)
    if show == "storage":
        free, total = pcstats.disk()
        return Result("Storage", seconds=3, info=True, icon="pc",
                      hero={"value": gb(free), "unit": "free", "side": gb(total),
                            "percent": round(100 * (total - free) / total)})
    refresh, live = lambda label, what: (label, lambda: pc_info(what, fresh=True)), lambda: pc_info(show, fresh=True)
    if show == "memory":
        used, total, percent = pcstats.memory()
        top, compressed = pcstats.memory_by_app()
        squeezed = [f"{gb(compressed)} more is idle memory from all apps, compressed by Windows to save room"]
        apps = [(app, gb(n) if n >= pcstats.GB else f"{n / 2 ** 20:.0f} MB") for app, n in top]
        return Result("Memory", icon="list", items=apps, under=apps,
                      hero={"value": f"{percent:.0f}%", "unit": "used", "percent": round(percent),
                            "side": f"{used / pcstats.GB:.1f} of {gb(total)}"},
                      lines=squeezed if compressed >= pcstats.GB / 10 else [], live=live, refresh=live, seconds=LOOK_S, row=True,
                      buttons=[refresh("CPU", "cpu"), refresh("GPU", "gpu")])
    shares = lambda top: [(app, f"{n:.1f}%") for app, n in top if n >= 0.05]
    if show == "gpu":
        reading = pcstats.gpu(fresh=fresh)
        if not reading:
            return Result("Windows can't tell how busy the GPU is", ok=False)
        percent, top, used = reading
        apps = shares(top)
        return Result("GPU", icon="list", items=apps, under=apps,
                      hero={"value": f"{percent:.0f}%", "unit": "used", "percent": round(percent),
                            "side": f"{gb(used)} video memory"},
                      lines=[", ".join(pcstats.graphics())], live=live, refresh=live, seconds=LOOK_S, row=True,
                      buttons=[refresh("CPU", "cpu"), refresh("RAM", "memory")])
    if show == "cpu":
        percent, top = pcstats.cpu(fresh=fresh)
        apps = shares(top)
        return Result("CPU", icon="list", items=apps, under=apps, live=live, refresh=live, seconds=LOOK_S, row=True,
                      hero={"value": f"{percent:.0f}%", "unit": "used", "percent": round(percent)},
                      buttons=[refresh("GPU", "gpu"), refresh("RAM", "memory")])
    percent, graphics = pcstats.cpu_and_gpu(fresh=fresh)
    used, total, ram = pcstats.memory()
    free, size = pcstats.disk()
    items = [("CPU", f"{percent:.0f}%"), ("RAM", f"{ram:.0f}%, {used / pcstats.GB:.1f} of {gb(total)}"),
             ("Storage", f"{gb(free)} free")]
    if graphics is not None:
        items.insert(1, ("GPU", f"{graphics:.0f}%"))
    level = pcstats.battery()
    if level:
        items.append(("Battery", level))
    return Result("PC usage", items=items, icon="list", live=live, refresh=live, seconds=LOOK_S, row=True,
                  buttons=[refresh("CPU", "cpu"), refresh("GPU", "gpu"), refresh("RAM", "memory")])


def pc_info_phrase(words):
    """(tool, input) for set phrases about how the PC is doing."""
    match = lambda pattern: re.fullmatch(pattern, words.replace("’", "'"))
    pc, ask = r"(?:pc|computer|laptop)", r"(?:(?:what's|what is|what are|check|show(?: me)?) )?(?:my |the )?"
    call = lambda show: ("pc_info", {"show": show})
    for show, thing in (("memory", "(?:ram|memory)"), ("cpu", "(?:cpu|processor)"),
                        ("gpu", "(?:gpu|graphics card)")):
        if match(rf"{ask}(?:{pc} )?{thing}(?: usage| use)?") or \
                match(rf"how much {thing} (?:am i using|is (?:being )?used|is in use|do i have left|is left)") or \
                match(rf"what(?:'s| is) (?:using|eating|hogging|taking)(?: up)?(?: all)?(?: of)?(?: my| the)? {thing}"):
            return call(show)
    if match(rf"{ask}(?:{pc}|system) (?:usage|stats|performance|resources|info)|{ask}{pc}|how(?:'s| is) my {pc}(?: doing)?|"
             rf"{ask}(?:ram and cpu|cpu and ram)(?: usage)?"):
        return call("usage")
    if match(rf"{ask}(?:{pc}(?:'s)? |system )?specs|what are the specs of (?:my|this) {pc}"):
        return call("specs")
    if match(rf"{ask}battery(?: level| percentage| life)?|how much battery (?:do i have(?: left)?|is left)"):
        return call("battery")
    if match(rf"{ask}(?:storage|disk space|disk usage|free space)|"
             r"how much (?:storage|disk space|space) (?:do i have(?: left)?|is left)"):
        return call("storage")
    return None

# ---------------------------------------------------------------- AI usage

_AI_ALIASES = {
    "claude": "claude", "claud": "claude", "cloud": "claude",
    "codex": "codex", "codecs": "codex",
    "antigravity": "antigravity", "anti gravity": "antigravity", "gemini": "antigravity",
}
AI_TOOLS = {"claude": "Claude", "codex": "Codex", "antigravity": "Antigravity"}


def ai_usage(provider=None, *, fresh=False):
    """Remaining 5-hour and 7-day quota for the installed ones of Claude, Codex and Antigravity.
    provider is the one that was asked about, named if it isn't installed."""
    do_refresh = lambda: ai_usage(provider, fresh=True)
    pools, age = (None, 0) if fresh else ai_quota.get_cached_usage()
    if pools is None:
        pools, age = ai_quota.refresh_cache(), 0
    shared = dict(live=do_refresh, refresh=do_refresh, seconds=LOOK_S, icon="pc",
                  stale_refresh=do_refresh if age >= ai_quota.STALE_S else None)
    shared["signature"] = ai_quota.pools_signature(pools)
    if not pools:
        return Result("No AI tools found", ["I looked for Claude Code, Codex and Antigravity."], **shared)
    missing = provider in AI_TOOLS and provider not in {p["key"] for p in pools}
    return Result("AI usage", [f"{AI_TOOLS[provider]} isn’t installed"] if missing else [], rings=pools, **shared)


def ai_usage_phrase(words):
    """(tool, input) for set phrases about AI quota usage."""
    match = lambda pattern: re.fullmatch(pattern, words.replace("’", "'"))
    ask = r"(?:(?:what's|what is|check|show(?: me)?) )?(?:my |the )?"
    if match(rf"{ask}(?:usage|(?:ai|a i) (?:usage|quota|limits?))") or \
            match(r"how(?:'s| is) my (?:ai|a i) (?:usage|quota)") or \
            match(r"how much (?:ai|a i) (?:usage|quota) do i have(?: left)?"):
        return "ai_usage", {}
    prov = f"({'|'.join(_AI_ALIASES)})"
    named = (match(rf"{ask}{prov}(?: code)? (?:usage|quota|limits?)")
             or match(rf"{ask}(?:usage|quota) (?:for|on|of) {prov}(?: code)?")
             or match(rf"how much {prov}(?: code)?(?: usage| quota)? (?:do i have(?: left)?|is left|left)")
             or match(rf"how(?:'s| is) my {prov}(?: code)? (?:usage|quota)"))
    if named:
        return "ai_usage", {"provider": _AI_ALIASES[named[1]]}
    return None

# ---------------------------------------------------------------- what is playing

def _clock(seconds):
    seconds = int(seconds)
    hours = f"{seconds // 3600}:" if seconds >= 3600 else ""
    return hours + (f"{seconds % 3600 // 60:02d}" if hours else f"{seconds // 60}") + f":{seconds % 60:02d}"


def _player(app_id):
    """The app's name from the id Windows has for it: "Spotify.exe", or a Start menu id."""
    known = next((n for n, i in apps(wait=False) if i.casefold() == app_id.casefold()), None)
    return known or re.sub(r"\.exe$", "", app_id.split("!")[-1].split("\\")[-1], flags=re.I).split(".")[0]


SPEEDS = 0.25, 3        # slowest and fastest
_speed = {}             # the last video's title and speed, so a fresh card has it at once


class Player:
    """What the media card shows and does. A press shows at once, and the next read says if it is so."""

    def __init__(self, now):
        self.now, self.app = now, _player(now.app_id)
        self.pressed = 0        # when, as the app needs a moment before it reports the change
        self.owed = 0           # seconds scrolled but not sent yet
        self.scrolled = 0       # seconds scrolled in this go, to show
        self.browser = any(b in media.plain(now.app_id) for b in media.BROWSERS)
        import muse
        self.can_speed = self.browser and muse.available()
        # Windows can't set a browser's speed, so our extension does. None while it can't be changed
        self.speed = _speed.get(now.title) if self.can_speed else None
        self.trouble = ""       # what went wrong with the last press, shown for a moment
        self._tries = 0
        self._reported = None   # the speed Windows last gave

    def read(self):
        """(what is playing, its speed), or (None, None) once it is gone. Takes a moment."""
        now, speed = media.now(self.now.app_id), self.speed
        if not now:
            return None, None
        if now.title != self.now.title:
            speed, self._tries = None, 0
        if self.can_speed and speed is None:
            self._tries += 1
            if self._tries < 4 or self._tries % 10 == 0:     # a page can still be loading
                speed = self._ask(now.title)
        elif speed and now.playing and self._reported and now.rate != self._reported:
            # changed on the page. The first report proves nothing: some apps always say 1
            speed = _speed[now.title] = now.rate
        if now.playing:
            self._reported = now.rate
        return now, speed

    def _ask(self, title, rate=None):
        import muse
        got = muse.video_speed(title, rate).get("rate")
        _speed.clear()
        if got:
            _speed[title] = got
        return got

    def do(self, action, amount=None):
        if action == "speed":
            return self._set_speed(self.now.title, amount)
        if action == "show":
            return self._show()
        return control_media(action, self.now.app_id, amount)

    def _set_speed(self, title, rate):
        was = _speed.get(title)
        got = self._ask(title, rate)
        if got != rate:
            return Result("This site keeps its own speed" if got else "Couldn't change the speed", ok=False)
        name = f"Speed {rate:g}×"
        return Result(name, seconds=2, changed=f"“{name}” was already done",
                      undo=(lambda: self._set_speed(title, was)) if was else None)

    def _show(self):
        """Go to the window it plays in, and in a browser to its tab, on any desktop."""
        import tabs
        import windows
        title = self.now.title
        if self.browser:
            every = tabs.browser_windows()
            own = [h for h in every if windows.program(h).removesuffix(".exe") in media.plain(self.now.app_id)] or every
            found = windows._matching(own, title)       # it is the tab in front in one of them
            for hwnd in [] if found else own:
                match = tabs.matching(tabs.of(hwnd), title)
                if match and tabs.select(match[0]):
                    found = [hwnd]
                    break
            if not found:
                return Result("Couldn't find its tab", [title] if title else [], ok=False)
        else:
            found = windows.app_windows(_app_id(self.app) or self.now.app_id)[0]
            if not found:       # closed to the tray, so starting it again brings it back
                return open_app(self.app)
        if not windows.bring_up(found[0]):
            return Result("Windows didn't let me switch to it", ok=False)
        return Result(f"Switched to {self.app}", seconds=2, took_focus=True, shows_itself=True)

    def say_speed(self, rate):
        """Set a speed asked for in words, or go a step "faster" or "slower"."""
        if not self.browser:
            return Result(f"{self.app} has no speed to change", ["That works for what plays in the browser"], ok=False)
        if not self.can_speed:
            return Result("Browser speed needs the Summon extension", ["Other media controls work without it."], ok=False)
        self.speed = self._ask(self.now.title)
        if not self.speed:
            return Result("Couldn't change the speed", ["The Summon extension in Brave didn't find what is playing"],
                          ok=False)
        if rate in ("faster", "slower"):
            rate = self.step(1 if rate == "faster" else -1)
        elif not SPEEDS[0] <= rate <= SPEEDS[1]:
            return Result(f"The speed goes from {SPEEDS[0]}× to {SPEEDS[1]}×", ok=False)
        return self._set_speed(self.now.title, rate)

    def step(self, by):
        """The next quarter up or down from the speed it is at."""
        quarters = self.speed / 0.25
        to = (math.floor(quarters) + 1 if by > 0 else math.ceil(quarters) - 1) * 0.25
        return max(SPEEDS[0], min(SPEEDS[1], to))

    def press(self, action, amount=None):
        to = self.now.where()
        if action in ("skip", "go_to"):
            to = max(0, min(to + amount if action == "skip" else amount, self.now.length))
        self.trouble = ""
        if action == "speed":
            self.speed = amount
        playing = {"play": True, "pause": False}.get(action, self.now.playing)
        self.now = replace(self.now, position=to, playing=playing, at=time.perf_counter(),
                           rate=self.speed or self.now.rate)
        self.pressed = time.perf_counter()

    def clock(self, seconds):
        return _clock(seconds)


def _nothing_playing(app):
    return Result(f"Nothing playing in {app}" if app else "Nothing is playing",
                  ["Or the app doesn't tell Windows about it"], ok=False)


def _tab_name(app):
    """What to look for in the browser's tabs: "my YouTube video" is "YouTube", "the lofi one" is "lofi"."""
    name = re.sub(r"^(?:(?:the|my|that|this) )+", "", app.strip(), flags=re.I)
    return re.sub(r"(?<=\w) (?:video|tab|one|song)$", "", name, flags=re.I)


def _play_pause_tab(action, name, tab=None):
    """Play or pause one browser tab, whatever else is playing. Windows only knows the browser as a whole, so our
    extension does it. None when Windows' own control should."""
    import muse
    if not muse.available():
        return None
    got = muse.play_pause(name, action, tab)
    if got is None:
        if media.plain(name) in media.SITES - {"youtubemusic"} or media.plain(name) == "music":
            return None
        return Result("Couldn't reach Brave", ["Open Brave, or reload the Summon extension"], ok=False)
    if got.get("alone"):
        return None
    word, about = "Paused" if action == "pause" else "Playing", [got["title"]] if got.get("title") else []
    if got.get("already"):
        return Result(f"Already {word.lower()}", about, seconds=2)
    if not got.get("done"):
        return Result(f"Couldn't {action} {name}", [got.get("error", "")], ok=False)
    back = "play" if action == "pause" else "pause"
    return Result(word, about, seconds=2, changed=f"“{word}” was already done",
                  undo=lambda: _play_pause_tab(back, name, got["tab"]) or _nothing_playing(name))


def playing_now():
    """The card for whatever is playing in any app, or None. Something paused doesn't count."""
    now = media.now()
    result = control_media("info", now.app_id) if now and now.playing else None
    return result if result and result.player else None      # it can stop in between


def control_media(action="info", app=None, seconds=None):
    """action: "info" shows what is playing. "skip" moves by seconds, back if below 0, and "go_to" goes to a time.
    "show" goes to its window. "speed" takes the speed as seconds, and "faster" and "slower" go a step."""
    if action in ("play", "pause") and app:
        name = _tab_name(app)
        if media.plain(name) == "music":
            spotify = media.now("spotify")      # the app, which isn't in a tab
            if spotify and spotify.playing == (action == "pause"):
                app = name = "Spotify"
        if media.plain(name) != "browser" and not media.in_windows(name):
            done = _play_pause_tab(action, name)
            if done:
                return done
            app = "browser" if media.plain(name) in media.SITES | {"music", "spotify"} else name
    if action in media.ACTIONS:
        took = media.do(action, app)
        if took is None:
            return _nothing_playing(app)
        title = {"play": "Playing", "pause": "Paused", "next": "Next track", "previous": "Previous track"}[action]
        if not took:
            return Result(f"{app or 'The player'} didn't take that", ok=False)
        back = {"play": "pause", "pause": "play", "next": "previous", "previous": "next"}[action]
        return Result(title, seconds=2, changed=f"“{title}” was already done",
                      undo=lambda: control_media(back, app))
    if action in ("skip", "go_to"):
        if seconds is None:
            return Result("Say how far, like “go back 30 seconds”", ok=False)
        was, to = media.seek(float(seconds), app, by=action == "skip")
        if not was:
            return _nothing_playing(app)
        if to is None:
            return Result(f"{_player(was.app_id)} doesn't allow skipping in this", [was.title] if was.title else [],
                          ok=False)
        return Result(f"At {_clock(to)}", [f"of {_clock(was.length)}"], seconds=2,
                      changed=f"It skipped to {_clock(to)}", undo=lambda: control_media("go_to", app, was.position))
    now = media.now(app)
    if not now:
        return _nothing_playing(app)
    if action == "show":
        return Player(now).do("show")
    if action == "speed" and not seconds:
        return Result("Say how fast, like “1.5x speed”", ok=False)
    if action in ("speed", "faster", "slower"):
        return Player(now).say_speed(seconds if action == "speed" else action)

    def live():
        time.sleep(0.4)     # the player needs a moment to say what it is on now
        return control_media("info", now.app_id)
    where = f"{_clock(now.position)} of {_clock(now.length)}" if now.length else ""
    state = " · ".join(filter(None, (_player(now.app_id), "" if now.playing else "paused", where)))
    return Result(now.title or "Something without a title", [x for x in (now.artist, state) if x], seconds=LOOK_S,
                  icon="media", live=live, player=Player(now))


SPEED_NAMES = {"normal": 1, "regular": 1, "default": 1, "original": 1, "reset": 1, "half": 0.5, "double": 2, "one": 1,
               "two": 2, "three": 3}
# What can be around a speed without making it about something else
SPEED_FILLER = set("""speed video videos song track music podcast lecture audio youtube playback playing play watch set put
    change make turn switch go get bring it this that the my a to at in on of back up down x × times now again""".split())


def _speed_in(words):
    """The speed asked for, in any word order: "1.5x speed", "video normal speed". None if it's about anything else."""
    said = re.findall(r"\d+(?:\.\d+)?|\.\d+|×|[^\W\d_]+|\S", re.sub(r"(?<=\w)-(?=\w)", " ", words))
    rates = [w for w in said if w in SPEED_NAMES or w[-1].isdigit()]
    if len(rates) != 1 or any(w not in SPEED_FILLER for w in said if w != rates[0]):
        return None
    rate = float(SPEED_NAMES.get(rates[0], rates[0]))
    # "play it at 1.5" is a speed too, but "play it at 5" isn't
    plays_at = "at" in said and ("play" in said or "watch" in said) and rate <= SPEEDS[1]
    return rate if "speed" in said or "x" in said or "×" in said or plays_at else None


def media_phrase(words):
    """(tool, input) for set phrases about what is playing."""
    match = lambda pattern: re.fullmatch(pattern, words.replace("’", "'"))
    call = lambda action, app=None, seconds=None: ("control_media", {"action": action, "app": app, "seconds": seconds})
    if match(r"(?:what's|what is|show(?: me)? what's) (?:currently )?playing(?: right now)?|now playing|media|"
             r"what (?:song|track|video) is (?:this|playing)|what(?:'s| is) this (?:song|track)|"
             r"what am i listening to"):
        return call("info")
    thing = r"(?:(?:the|my|this) )?(?:video|song|track|music|podcast|lecture)"
    if match(rf"(?:go|switch|jump|take me|bring me)(?: back)? to {thing}|show(?: me)? {thing}|"
             r"(?:go|switch|jump|take me)(?: back)? to what(?:'s| is) playing"):
        return call("show")
    if match(rf"(?:play |make )?(?:it |{thing} )?(?:a (?:bit|little) )?faster|speed (?:it |{thing} )?up(?: {thing})?"):
        return call("faster")
    if match(rf"(?:play |make )?(?:it |{thing} )?(?:a (?:bit|little) )?slower|slow (?:it |{thing} )?down(?: {thing})?"):
        return call("slower")
    rate = _speed_in(words)
    if rate:
        return call("speed", seconds=rate)
    length = r"(\d+|a|an) ?(s|secs?|seconds?|m|mins?|minutes?)"
    back = match(rf"(?:go|skip|jump) back(?: by)? {length}|rewind(?: by)? {length}")
    m = back or match(rf"(?:skip|jump|go)(?: ahead| forward)(?: by)? {length}|fast forward(?: by)? {length}|"
                      rf"skip {length}")
    if m:
        amount, unit = [g for g in m.groups() if g]
        size = (int(amount) if amount.isdigit() else 1) * (60 if unit.startswith("m") else 1)
        return call("skip", seconds=-size if back else size)
    m = match(r"(?:go|skip|jump) to (?:(\d+):)?(\d{1,2}):(\d\d)(?: in the (?:video|song))?")
    if m:
        return call("go_to", seconds=int(m[1] or 0) * 3600 + int(m[2]) * 60 + int(m[3]))
    if match(r"(?:restart|replay) (?:the|this) (?:song|track|video)|start (?:the|this) (?:song|track|video) over"):
        return call("go_to", seconds=0)
    m = match(r"(pause|resume|unpause) (.+)")
    if m:
        what = re.sub(r"^(?:my|the) |(?<=youtube) video$", "", m[2])
        app = what if what == "music" else _known_app(what)
        if app:
            return call("pause" if m[1] == "pause" else "play", app)
    return None


def set_night_light(on=None, strength=None):
    """A strength turns it on too, unless they said off. With neither, it flips."""
    if strength is not None:
        strength = max(0, min(100, round(float(strength))))
    was_on, was = nightlight.get()
    if on is None:
        on = strength is not None or not was_on

    def undo():
        nightlight.set(was_on, was if strength is not None else None)
        state = "off" if not was_on else "on" if strength is None else f"{was}%"
        return Result(f"Night light {state}", shows_itself=True)
    nightlight.set(on, strength)
    title = "Night light off" if not on else "Night light on" if strength is None else f"Night light {strength}%"
    return Result(title, seconds=2, shows_itself=True, undo=undo, changed=f"“{title}” was already done")

# ---------------------------------------------------------------- answers

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv, ast.Pow: operator.pow,
        ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNCTIONS = {name: getattr(math, name) for name in ("sqrt", "log", "log10", "log2", "sin", "cos", "tan", "radians",
                                                     "degrees", "exp", "floor", "ceil", "factorial")}
_FUNCTIONS.update(abs=abs, round=round)


def calculate(expression):
    """The value of a sum such as "0.18*64". Only numbers, operators and a few maths functions."""
    def value(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.Name) and node.id in ("pi", "e"):
            return getattr(math, node.id)
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            a, b = value(node.left), value(node.right)
            if isinstance(node.op, ast.Pow) and (abs(b) > 1000 or abs(a) > 1e100):
                raise ValueError("too big")
            return _OPS[type(node.op)](a, b)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](value(node.operand))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCTIONS:
            args = [value(a) for a in node.args]
            if node.func.id == "factorial" and args and args[0] > 1000:
                raise ValueError("too big")
            return _FUNCTIONS[node.func.id](*args)
        raise ValueError("not a sum")
    return value(ast.parse(expression.replace("^", "**"), mode="eval").body)


def _number(x):
    if isinstance(x, int) or (abs(x) < 1e15 and x == int(x)):
        return f"{int(x):,}"
    return f"{x:,.6g}" if abs(x) < 1e6 else f"{x:,.2f}"


# unit: (kind, size in the kind's base unit)
UNIT_SIZES = {name: (kind, size) for kind, units in {
    "length": {"mm": .001, "cm": .01, "m": 1, "km": 1000, "in": .0254, "ft": .3048, "yd": .9144, "miles": 1609.344},
    "weight": {"mg": .001, "g": 1, "kg": 1000, "oz": 28.349523125, "lb": 453.59237},
    "volume": {"ml": 1, "L": 1000, "tsp": 4.92892, "tbsp": 14.78676, "fl oz": 29.57353, "cups": 236.58824,
               "gallons": 3785.41178},
    "speed": {"km/h": 1, "mph": 1.609344},
    "time": {"seconds": 1, "minutes": 60, "hours": 3600, "days": 86400, "weeks": 604800},
    "data": {"KB": 1, "MB": 1024, "GB": 1024 ** 2, "TB": 1024 ** 3},
    "temperature": {"°C": 0, "°F": 0},
}.items() for name, size in units.items()}
UNIT_WORDS = {words: unit for unit, words in {
    "mm": "mm|millimetres?|millimeters?", "cm": "cm|centimetres?|centimeters?", "m": "m|metres?|meters?",
    "km": "km|kms|kilometres?|kilometers?", "in": "in|inch|inches", "ft": "ft|foot|feet", "yd": "yd|yards?",
    "miles": "mi|miles?", "mg": "mg|milligrams?", "g": "g|grams?", "kg": "kg|kgs|kilos?|kilograms?",
    "oz": "oz|ounces?", "lb": "lb|lbs|pounds?", "ml": "ml|millilitres?|milliliters?", "L": "l|litres?|liters?",
    "tsp": "tsp|teaspoons?", "tbsp": "tbsp|tablespoons?", "fl oz": "fl oz|fluid ounces?", "cups": "cups?",
    "gallons": "gal|gallons?", "km/h": "km/h|kph|kmh|kilometres? (?:per|an) hour|kilometers? (?:per|an) hour",
    "mph": "mph|miles (?:per|an) hour", "seconds": "s|sec|secs|seconds?", "minutes": "min|mins|minutes?",
    "hours": "h|hr|hrs|hours?", "days": "days?", "weeks": "weeks?", "KB": "kb|kilobytes?", "MB": "mb|megabytes?",
    "GB": "gb|gigs?|gigabytes?", "TB": "tb|terabytes?", "°C": "°?c|(?:degrees )?celsius|degrees c",
    "°F": "°?f|(?:degrees )?fahrenheit|degrees f",
}.items()}


def _unit(word):
    return next((unit for words, unit in UNIT_WORDS.items() if re.fullmatch(words, word)), None)


def _convert(value, source, target):
    a, b = _unit(source), _unit(target)
    if not a or not b or UNIT_SIZES[a][0] != UNIT_SIZES[b][0]:
        return None
    if UNIT_SIZES[a][0] == "temperature":
        expression = value if a == b else f"({value})*9/5+32" if a == "°C" else f"(({value})-32)*5/9"
    else:
        expression = f"({value})*{UNIT_SIZES[a][1]}/{UNIT_SIZES[b][1]}"
    return expression, b


def sum_phrase(text):
    """("answer", input) for plain arithmetic and unit conversions, e.g. "What's 320 x 3?", else None."""
    words = re.sub(r"(?<=\d),(?=\d{3}\b)", "", " ".join(text.lower().split()))
    words = re.sub(r"[?!.=\s]+$", "", words)
    words = re.sub(r"^(?:hey |please )?(?:what(?:'s|’s| is)|calculate|compute|work out|convert|how much is) ", "", words)
    number = r"-?\d+(?:\.\d+)?"
    m = re.fullmatch(rf"({number}) ?([^\d]+?) (?:to|in|into|as) ([^\d]+)", words)
    found = m and _convert(m[1], m[2].strip(), m[3].strip())
    if not found:
        m = re.fullmatch(rf"how many ([^\d]+?) (?:are |is )?(?:in|are in) (?:an? |({number}) ?)([^\d]+)", words)
        found = m and _convert(m[2] or "1", m[3].strip(), m[1].strip())
    if found:
        return "answer", {"expression": found[0], "unit": found[1]}
    sums = words
    for pattern, sign in ((r"square root of (\d+(?:\.\d+)?)", r"sqrt(\1)"), (r" squared\b", "**2"), (r" cubed\b", "**3"),
                          (r"(?:percent|%) of\b", "/100*"), (r"\bto the power of\b", "**"),
                          (r"\b(?:times|multiplied by)\b|×|(?<=[\d) ])x(?=[ (]*\d)", "*"),
                          (r"\b(?:divided by|over)\b|÷", "/"), (r"\bplus\b", "+"), (r"\bminus\b", "-"),
                          (r"\^", "**")):
        sums = re.sub(pattern, sign, sums)
    # only numbers and signs may be left, with something to work out
    if not re.fullmatch(r"(?:sqrt|\d|[ .+\-*/()])+", sums) or not re.search(r"sqrt|[\d)] *[+\-*/]", sums):
        return None
    try:
        calculate(sums.strip())
    except (ValueError, SyntaxError, TypeError, ZeroDivisionError, OverflowError):
        return None
    return "answer", {"expression": sums.strip(), "unit": ""}


def answer(answer="", expression="", unit="", said=""):
    """Show a sum, a conversion or a fact on a card. Sums are worked out here, not by the model."""
    if expression:
        try:
            text = _number(calculate(expression)) + (f" {unit}" if unit else "")
        except (ValueError, SyntaxError, TypeError, ZeroDivisionError, OverflowError):
            return Result("Couldn't work that out", [expression[:100]], ok=False)
    else:
        text = answer.strip()
    if not text:
        return Result("I don't know that one", ok=False)
    return Result("Answer", body=text, copy=text, seconds=reading_time(text),
                  buttons=[("Search", lambda: search_web(said) and None)] if said and not expression else [])

# ---------------------------------------------------------------- projects


def projects_called(name):
    """Folders VS Code has had open with this name, or with the words in it."""
    import agents
    import windows
    wanted = windows._plain(name)
    folders = agents.project_folders()
    return [p for p in folders if windows._plain(p.name) == wanted] or \
        [p for p in folders if wanted and wanted in windows._plain(p.name)]


def folders_named(name):
    """Folders anywhere on this PC with this name. If some are git repos, only those: notes about a project can be in
    a folder of the same name."""
    found = _all_named(name)
    return [p for p in found if (p / ".git").exists()] or found


def _all_named(name):
    """Folders anywhere on this PC with this name, however it is spaced or dashed, last changed first."""
    import windows
    plain = windows._plain(name)
    if not plain:
        return []
    paths = None
    if everything_available():
        try:
            paths = _everything(f'folder: regex:"^[\\W_]*{SEPARATORS.join(plain)}[\\W_]*$"', 200)
        except (EverythingOff, FileNotFoundError, RuntimeError):
            paths = None
    if paths is None:
        paths = _fallback_folders_named(plain)
    return [Path(p) for p in paths if not is_junk(p) and os.path.isdir(p)]


SLASH = re.compile(r"(?:(?:please|can you|could you) )?(?:(?P<verb>open(?: up)?|go to|show me|pull up|find|look for) )?"
                   r"(?:(?:this|that) (?:folder |project )?)?(?:my |the )?(?:(?:folder|project) )?"
                   r"(?P<code>(?:in )?(?:vs ?code|visual studio code) )?(?P<path>[^/\\]+?(?:[/\\][^/\\]+?)+)[/\\]?"
                   r"(?: (?:folder|project))?(?P<code2>,? (?:in )?(?:vs ?code|visual studio code))?(?: please)?", re.I)


def slash_path(text):
    """(the parts, the verb, whether it is for VS Code) if the request is just a path like "3D designs/vibe"."""
    words = re.sub(r"[.!?\s]+$", "", " ".join(re.sub(r"[`\"]", " ", text).split()))
    if "://" in words:
        return None
    m = SLASH.fullmatch(words)
    parts = [p.strip() for p in re.split(r"[/\\]", m["path"])] if m else []
    if not all(parts) or not any(re.search(r"[^\W\d]", p) for p in parts):    # "12/25" is a date or a sum
        return None
    return parts, (m["verb"] or "").lower(), bool(m["code"] or m["code2"])


def folders_at(text):
    """The folders a path in the request could mean. "3D designs/vibe" is a vibe folder somewhere in a 3D Designs one,
    and best right in it. Nothing if the slash was not about a folder, as in "and/or"."""
    import windows
    full = folder_in(text)
    if full:
        return [full]
    asked = slash_path(text)
    if not asked:
        return []
    *above, last = [windows._plain(p) for p in asked[0]]
    if not last or not all(above):
        return []
    right_in, inside = [], []
    for folder in _all_named(last):
        names = [windows._plain(p) for p in folder.parent.parts]
        if names[-len(above):] == above:
            right_in.append(folder)
        else:
            left = iter(names)
            if all(a in left for a in above):   # in that order, with others between
                inside.append(folder)
    return right_in or inside


def path_phrase(text, search=True):
    """(tool, input) for a request that is just the path of a folder there is, else None.
    Without search, only a full path counts: finding any other folder can take seconds."""
    if not re.search(r"[/\\]", text):
        return None
    asked = slash_path(text)
    if not asked or not (folders_at(text) if search else folder_in(text)):
        return None
    parts, _, code = asked
    if code:
        import agents
        return ("open_project", {"name": parts[-1]}) if agents.available() else None
    return "find_files", {"any_of": [parts[-1]], "also": parts[:-1], "extensions": [], "folders_only": True}


def folder_in(text):
    """The folder whose full path is in the text, or None. Words may follow it, as in "C:\\my notes in VS Code"."""
    m = re.search(r'\b[a-z]:[\\/][^"<>|?*\r\n]*', text, re.I)
    path = m[0] if m else ""
    while path:
        path = path.rstrip(" .,!'")
        if os.path.isdir(path):
            return Path(path)
        path = path.rpartition(" ")[0]
    return None


def open_project(name, said=""):
    """Open a folder in VS Code, or switch to its window. One VS Code hasn't had open is looked for on the PC.
    A full path, in the name or in what was said, is that folder and no other of the same name."""
    import agents
    import windows
    wanted = windows._plain(name)
    exact = folder_in(name)
    several = []
    if not exact:   # Haiku shortens a path to its last folder
        several = [p for p in folders_at(said) if windows._plain(p.name) == wanted]
        exact = several[0] if len(several) == 1 else None
    open_windows = {windows._plain(agents._project_of(h)): h for h in agents.vscode_windows()}
    matches = projects_called(name)

    def go(folder):
        hwnd = open_windows.get(windows._plain(folder.name))
        # A title has only the folder's name. If that could be another folder, VS Code finds the right window itself.
        same = [p for p in agents.project_folders() if windows._plain(p.name) == windows._plain(folder.name)]
        if hwnd and all(os.path.samefile(p, folder) for p in same) and (same or not exact):
            if not windows.bring_up(hwnd):
                return Result("Windows didn't let me switch to it", ok=False)
            return Result(f"Switched to {folder.name}", seconds=2, took_focus=True)
        try:
            agents._run_code("--new-window", str(folder))
        except agents.Problem as e:
            return Result(e.args[0], [e.args[1]], ok=False)
        return Result(f"Opening {folder.name}", seconds=3, took_focus=True)

    if exact:
        return go(exact)
    matches = several or matches
    if wanted in open_windows and not matches:
        windows.bring_up(open_windows[wanted])
        return Result(f"Switched to {name}", seconds=2, took_focus=True)
    if not matches:
        found = folders_named(name)
        if len(found) > 1:
            return Result("Which folder?", seconds=ASK_S, buttons=[
                (f"{p.parent.name}\\{p.name}", lambda p=p: go(p)) for p in found[:MAX_FILES]])
        matches = found
    if not matches:     # misheard: offer the closest
        known = {windows._plain(p.name): p for p in reversed(agents.project_folders())}
        close = [known[n] for n in difflib.get_close_matches(wanted, known, 3, 0.6)]
        if close:
            return Result(f"No project called “{name}”. One of these?", ok=False, seconds=20,
                          buttons=[(p.name, lambda p=p: go(p)) for p in close])
        return Result(f"No project called “{name}”", ["No folder on this PC has that name"], ok=False)
    if len({windows._plain(p.name) for p in matches}) > 1:
        return Result("Which project?", buttons=[(p.name, lambda p=p: go(p)) for p in matches[:MAX_FILES]], seconds=20)
    if len(matches) > 1:
        return Result("Which folder?", seconds=ASK_S, buttons=[
            (f"{p.parent.name}\\{p.name}", lambda p=p: go(p)) for p in matches[:MAX_FILES]])
    return go(matches[0])


# ---------------------------------------------------------------- clipboard

# Haiku writes this where the copied text belongs, and it is filled in here, so the clipboard isn't sent to it
CLIPBOARD = "{clipboard}"
# Words that point at the clipboard. Without one, it isn't read.
ON_SCREEN = re.compile(r"\bon (?:the |my |this )?screen\b|\bscreenshot\b", re.I)
POINTS = re.compile(r"\b(this|that|these|those|it|them|link|url|clipboard|copy|copied)\b", re.I)
# What may be taken from the clipboard into each input, in characters
CLIPBOARD_MAX = {"place": 300, "origin": 300, "text": 2000, "query": 500, "url": 2000, "command": 1000,
                 "message": 2000, "task": 2000}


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
    if "command" in wanting and "\n" in text:
        return None, Result("What you copied is more than one line", ["I can only type one command at a time."], ok=False)
    filled = dict(args)
    for key in wanting:
        # notes keep one item per line, and messages and tasks their lines
        value = text if key in ("text", "message", "task") else " ".join(text.split())
        if len(value) > CLIPBOARD_MAX.get(key, 100):
            return None, Result("What you copied is too long for that", [f"{len(value)} characters"], ok=False)
        if key == "url" and args[key] == CLIPBOARD and not web_link(value):
            return None, Result("The clipboard isn't a link", [value[:100]], ok=False)
        if key == "url" and args[key] != CLIPBOARD:     # part of an address, such as a site's search
            value = quote_plus(value)
        fill = lambda v: v.replace(CLIPBOARD, value)
        filled[key] = [fill(v) for v in args[key]] if isinstance(args[key], list) else fill(args[key])
    return filled, None

async def _clipboard_picture(content):
    """(a small copy of the picture, what tells it from others), or (None, None) if it can't be read."""
    from PIL import Image
    from winrt.windows.storage.streams import Buffer, InputStreamOptions
    try:
        stream = await (await content.get_bitmap_async()).open_read_async()
        data = Buffer(stream.size)
        await stream.read_async(data, stream.size, InputStreamOptions.NONE)
        data = bytes(data)
        img = Image.open(io.BytesIO(data)).convert("RGB")
    except (OSError, ValueError):
        return None, None
    img.thumbnail((640, 640))
    return img, hash(data)


def _clipboard_items():
    """What you copied, newest first, each once: [(text or picture, function that copies it)], or None if Windows doesn't keep a history. Password managers can leave
    theirs out of it."""
    from winrt.windows.applicationmodel.datatransfer import Clipboard, ClipboardHistoryItemsResultStatus as Status
    from winrt.windows.applicationmodel.datatransfer import SetHistoryItemAsContentStatus as Copied
    from winrt.windows.applicationmodel.datatransfer import StandardDataFormats as Formats

    async def read():
        got = await Clipboard.get_history_items_async()
        if got.status != Status.SUCCESS:
            return None
        items, seen = [], set()

        def add(shown, same, copy):
            if same not in seen:
                seen.add(same)
                items.append((shown, copy))
        for item in list(got.items):
            if len(items) == MAX_LINES:
                break
            if item.content.contains(Formats.text):
                text = await item.content.get_text_async()
                if text.strip():
                    add(" ".join(text[:500].split()), text, lambda text=text: set_clipboard(text))
            elif item.content.contains(Formats.bitmap):
                img, same = await _clipboard_picture(item.content)
                add(img or f"Picture, copied at {item.timestamp.astimezone():%H:%M}", same or item.id, lambda item=item:
                    Clipboard.set_history_item_as_content(item) == Copied.SUCCESS)
        return items
    return asyncio.run(read())


def show_clipboard():
    """The last things you copied, each a button that copies it again. What they say isn't logged or sent."""
    items = _clipboard_items()
    if items is None:
        text, problem = clipboard_text()
        return Result("What you copied" if text else problem,
                      ([text[:PREVIEW]] if text else []) + ["Press Win+V once to have Windows keep older ones"],
                      ok=bool(text), seconds=LOOK_S)
    if not items:
        return Result("Nothing copied yet", ok=False)

    def again(copy):
        if not copy():
            return Result("The clipboard is busy. Ask again", ok=False)
        return Result("Copied again", ["Paste it with Ctrl+V"], seconds=3)
    label = lambda shown: shown if not isinstance(shown, str) or len(shown) <= 55 else shown[:54] + "…"
    return Result("What you copied", ["Click one to copy it again"], private=True, seconds=LOOK_S,
                  buttons=[(label(shown), lambda copy=copy: again(copy)) for shown, copy in items])


def clipboard_history_phrase(words):
    """(tool, input) for set phrases about what you copied before."""
    if re.fullmatch(r"(?:(?:show|open)(?: me)? )?(?:my |the )?clipboard history|(?:show(?: me)? )?(?:my |the )?clipboard|"
                    r"what(?:['’]s| is) (?:on|in) (?:my |the )?clipboard|"
                    r"(?:show(?: me)? )?what (?:did i copy|(?:have )?i(?:['’]ve)? copied)"
                    r"(?: before(?: this| that)?| earlier| last| recently)?", words):
        return "show_clipboard", {}
    return None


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
    return Result("Copied text", start.splitlines(), changed="The copied text is on your clipboard", seconds=3,
                  info=True, watched=True)


def ask_screen(said, shot):
    """Answer a question about what was on screen. A longer answer stays longer."""
    if not connectors.anthropic_available():
        return Result("Screen answers need ANTHROPIC_API_KEY",
                      ["Add ANTHROPIC_API_KEY to .env to ask about what’s on screen."], ok=False, seconds=10)
    if shot is None:
        return Result("Couldn't capture the screen", ok=False)
    text = screen.answer(shot, said)
    return Result("Answer", body=text, copy=text, seconds=reading_time(text))


def tell_joke(joke):
    return Result("Joke", body=joke, copy=joke, seconds=reading_time(joke))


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
    if not connectors.anthropic_available():
        return None, Result("Reading items from the screen needs ANTHROPIC_API_KEY",
                            ["Add ANTHROPIC_API_KEY to .env."], ok=False, seconds=10)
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
        url = ("http://" if re.match(r"localhost\b", url, re.I) else "https://") + url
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
FALLBACK_SKIP_DIRS = SKIP_DIRS | {"venv", ".venv", "$windows.~ws", "system volume information"}
FALLBACK_LIMIT = 120000
FALLBACK_TTL_S = 120
FALLBACK_FRESH_S = 30
_es_cache = {"at": -60.0, "which": None, "path": None}
_fallback_lock = threading.Lock()
_fallback_cache = {"at": 0.0, "roots": (), "entries": []}


def _es_binary():
    """Path to Everything's es.exe, or None if not installed."""
    which = shutil.which("es")
    now = time.monotonic()
    if _es_cache["which"] == which and now - _es_cache["at"] < 60:
        return _es_cache["path"]
    found = which or next(iter(glob.glob(os.path.expandvars(
        r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\voidtools.Everything.Cli*\es.exe"))), None)
    _es_cache.update(at=now, which=which, path=found)
    return found


def es_path():
    found = _es_binary()
    if not found:
        raise RuntimeError("Everything's es.exe is missing: winget install voidtools.Everything.Cli")
    return found


def everything_configured() -> bool:
    """Whether Everything's CLI (es.exe) is installed."""
    return _es_binary() is not None


def everything_available() -> bool:
    """Whether the Everything search connector is turned on."""
    return connectors.enabled("everything", auto=everything_configured)


def everything_running() -> bool:
    """Whether Everything is currently running and answering es.exe (for status CLI only)."""
    exe = _es_binary()
    if not exe:
        return False
    try:
        out = subprocess.run([exe, "-n", "1"], capture_output=True, timeout=2,
                             creationflags=subprocess.CREATE_NO_WINDOW)
        return out.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _fallback_roots():
    """Directories scanned when Everything isn't installed or running."""
    custom = connectors.config("everything").get("roots")
    candidates = []
    if isinstance(custom, list) and custom:
        for raw in custom:
            try:
                p = Path(str(raw)).expanduser()
                if p.is_dir():
                    candidates.append(p)
            except (OSError, ValueError):
                continue
    else:
        for name in ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music"):
            p = HOME / name
            if p.is_dir():
                candidates.append(p)
        for env_key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
            raw = os.environ.get(env_key, "").strip()
            if raw:
                p = Path(raw)
                if p.is_dir():
                    candidates.append(p)
        od = HOME / "OneDrive"
        if od.is_dir():
            candidates.append(od)
        try:
            import agents
            for p in agents.project_folders():
                if p.is_dir():
                    candidates.append(p)
        except Exception:
            pass

    resolved = []
    seen = set()
    for p in candidates:
        try:
            rp = os.path.normcase(os.path.realpath(p))
        except OSError:
            continue
        if rp not in seen:
            seen.add(rp)
            resolved.append((rp, p))
    resolved.sort(key=lambda pair: len(pair[0]))
    kept = []
    kept_keys = []
    for rp, p in resolved:
        if any(rp == k or rp.startswith(k.rstrip("\\/") + os.sep) for k in kept_keys):
            continue
        kept_keys.append(rp)
        kept.append(p)
    return kept


def _scan_fallback(roots, stop=None, timeout_s=5.0):
    """Iterative os.scandir walk across roots (+ top-level HOME entries). Returns None if stopped early."""
    deadline = time.monotonic() + timeout_s
    entries = []
    root_set = {os.path.normcase(str(r)) for r in roots}
    # Include top-level non-recursive entries directly under HOME so files saved there are found too.
    try:
        with os.scandir(HOME) as it:
            for entry in it:
                if stop and stop.is_set():
                    return None
                name = entry.name
                if name.startswith(".") or name.lower() in FALLBACK_SKIP_DIRS:
                    continue
                if os.path.normcase(entry.path) in root_set:
                    continue
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                    mtime = entry.stat(follow_symlinks=False).st_mtime
                except OSError:
                    continue
                entries.append((entry.path, name, is_dir, mtime))
    except OSError:
        pass

    stack = [str(r) for r in roots]
    while stack and len(entries) < FALLBACK_LIMIT and time.monotonic() < deadline:
        if stop and stop.is_set():
            return None
        folder = stack.pop()
        try:
            with os.scandir(folder) as it:
                for entry in it:
                    if stop and stop.is_set():
                        return None
                    name = entry.name
                    if name.startswith(".") or name.lower() in FALLBACK_SKIP_DIRS:
                        continue
                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                        mtime = entry.stat(follow_symlinks=False).st_mtime
                    except OSError:
                        continue
                    entries.append((entry.path, name, is_dir, mtime))
                    if len(entries) >= FALLBACK_LIMIT:
                        break
                    if is_dir:
                        stack.append(entry.path)
        except OSError:
            continue

    entries.sort(key=lambda e: e[3], reverse=True)
    return entries


def _fallback_entries(max_age_s=FALLBACK_TTL_S, stop=None, timeout_s=5.0):
    """Cached fallback file index as (entries, from_cache). Returns (None, False) if stopped early."""
    roots = _fallback_roots()
    root_key = tuple(os.path.normcase(str(r)) for r in roots)
    now = time.monotonic()
    with _fallback_lock:
        if (_fallback_cache["roots"] == root_key and _fallback_cache["entries"]
                and now - _fallback_cache["at"] < max_age_s):
            return _fallback_cache["entries"], now - _fallback_cache["at"] > 5.0
    entries = _scan_fallback(roots, stop=stop, timeout_s=timeout_s)
    if entries is None:
        return None, False
    with _fallback_lock:
        _fallback_cache.update(at=time.monotonic(), roots=root_key, entries=entries)
    return entries, False


def _fallback_find_paths(any_of, folders_only=False, limit=10000):
    entries, stale_hit = _fallback_entries(max_age_s=FALLBACK_FRESH_S, timeout_s=6.0)
    if entries is None:
        return []
    hits = [path for path, name, is_dir, _ in entries
            if (not folders_only or is_dir) and not is_junk(path)
            and any(has_word(w, name) for w in any_of)]
    if not hits and stale_hit:
        entries, _ = _fallback_entries(max_age_s=0, timeout_s=6.0)
        if entries:
            hits = [path for path, name, is_dir, _ in entries
                    if (not folders_only or is_dir) and not is_junk(path)
                    and any(has_word(w, name) for w in any_of)]
    return hits[:limit]


def _fallback_folders_named(plain):
    import windows
    entries, stale_hit = _fallback_entries(max_age_s=FALLBACK_FRESH_S, timeout_s=5.0)
    if entries is None:
        return []
    hits = [path for path, name, is_dir, _ in entries if is_dir and windows._plain(name) == plain]
    if not hits and stale_hit:
        entries, _ = _fallback_entries(max_age_s=0, timeout_s=5.0)
        if entries:
            hits = [path for path, name, is_dir, _ in entries if is_dir and windows._plain(name) == plain]
    return hits


def fallback_typed_files(words, limit, stop=None):
    """Pure-Python equivalent of TypedFiles.search() over user folders."""
    entries, _ = _fallback_entries(max_age_s=FALLBACK_TTL_S, stop=stop, timeout_s=2.0)
    if entries is None:
        return []
    paths = [path for path, name, _, _ in entries
             if not is_junk(path) and all(has_word(w, name) for w in words)]
    best = {}
    for p in sorted(paths, key=lambda p: in_repo(os.path.dirname(p))):
        best.setdefault(os.path.basename(p).lower(), p)
        if len(best) >= limit:
            break
    return list(best.values())[:limit]


class EverythingOff(Exception):
    """The Everything app, which keeps the index of file names, isn't running."""


def everything_off():
    return Result("Everything isn't running", ["File search needs it. Start Everything, then ask again."], ok=False,
                  seconds=12)


def _everything(query, limit):
    """Paths Everything finds, last changed first. It wants quotes unescaped, so this passes a raw command line."""
    out = subprocess.run(f'"{es_path()}" -n {limit} -sort dm-descending -cp 65001 {query}', capture_output=True,
                         timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
    if out.returncode == 8:     # es.exe found no Everything to ask
        raise EverythingOff
    if out.returncode:
        raise RuntimeError("Everything search failed: " + out.stderr.decode("utf-8", "replace").strip()[:200])
    return out.stdout.decode("utf-8", "replace").splitlines()


def is_junk(path):
    return any(p.lower() in SKIP_DIRS or p.startswith(".") for p in Path(path).parts[1:])


SEPARATORS = r"[\s_.-]*"     # what may stand between the words of a name, or nothing


def _parts(word):
    """The words in a name: "ai-usage-tracker" and "AI usage tracker" both have three."""
    parts = re.split(r"[\s_.-]+", word)
    return parts if all(parts) else [word]      # ".env" keeps its dot


def has_word(word, text):
    """Word starts in text at a boundary: "lab" is in "Lab2" and "MyLab", not in "syllabus". Spaces, dashes,
    underscores and dots are the same: "usage tracker" is in "ai-usage-tracker"."""
    first, *rest = _parts(word)
    rest = "".join(SEPARATORS + re.escape(p) for p in rest)
    return bool(re.search(rf"(?<![a-z]){re.escape(first)}{rest}", text, re.I) or
                re.search(rf"(?<=[a-z]){re.escape(first.capitalize())}(?i:{rest})", text))


@lru_cache(maxsize=5000)
def in_repo(folder):
    """True inside a git repo, where files are more often copies and test data than the original."""
    parent = os.path.dirname(folder)
    return os.path.exists(os.path.join(folder, ".git")) or (parent != folder and in_repo(parent))


OPEN_NAMED = re.compile(r"(?:please |can you |could you )?open(?: up)? (?:my |the )?(.+?)(?: (?:folder|file))?"
                        r"(?: please)?[.!?\s]*", re.I)
# Kinds that do something when opened, so they are listed for you to pick instead
RUNS = {".exe", ".msi", ".bat", ".cmd", ".com", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta", ".scr",
        ".reg", ".lnk", ".url", ".py", ".pyw", ".jar"}


def _called(paths, said):
    """Of the paths, those with exactly the name in "open my <name>", with or without its ending. Folders that are
    git repos win over other folders."""
    import windows
    m = OPEN_NAMED.fullmatch(said.strip())
    wanted = windows._plain(m[1]) if m else ""
    found = [p for p in paths if wanted and wanted in (windows._plain(os.path.basename(p)), windows._plain(Path(p).stem))]
    if all(os.path.isdir(p) for p in found):
        found = [p for p in found if os.path.exists(os.path.join(p, ".git"))] or found
    return found


def _opens(path):
    """False for programs and scripts, which are only listed."""
    return os.path.isdir(path) or os.path.splitext(path)[1].lower() not in RUNS


def _opened(path):
    open_path(path)
    return Result(f"Opened {os.path.basename(path)}", seconds=2, took_focus=True)


def find_files(any_of, also, extensions, folders_only, said=""):
    """One name search for any_of, plus everything inside folders that match; ranked by also. Opens the only one found,
    or for "open my <name>" the only one with that name. Otherwise lists them."""
    at = folders_at(said)
    if at:      # they gave its path
        if len(at) == 1:
            return _opened(str(at[0]))
        return Result("Which one?", files=[str(p) for p in at[:MAX_FILES]], seconds=20)
    clean = lambda w: re.sub(r'[<>|"!*?:;\\/]', " ", w).strip()
    any_of = [w for w in map(clean, any_of) if w]
    if not any_of:
        return Result("Couldn't tell what to look for", ok=False)
    exts = {e.lower().lstrip(".") for e in extensions}
    # Names with all the words of a term, in any order and however they are joined. has_word then checks the order.
    query = "|".join(f"<{' '.join(_parts(w))}>" for w in any_of)
    used_fallback = False
    everything_stopped = False
    paths = None
    if everything_available():
        try:
            paths = _everything(f"folder: <{query}>" if folders_only else query, 10000)
        except EverythingOff:
            everything_stopped = True
        except (FileNotFoundError, RuntimeError):
            pass
    if paths is None:
        used_fallback = True
        paths = _fallback_find_paths(any_of, folders_only=folders_only)

    hits, budget = {}, WALK_LIMIT
    for path in paths:
        if is_junk(path) or not any(has_word(w, os.path.basename(path)) for w in any_of):
            continue
        hits.setdefault(path, os.path.isdir(path))
    called = _called([p for p, is_dir in hits.items() if (is_dir if folders_only else not exts or (
        not is_dir and os.path.splitext(p)[1].lower().lstrip(".") in exts))], said)
    if len(called) == 1 and _opens(called[0]):
        return _opened(called[0])
    if len(called) > 1 and all(hits[p] for p in called):     # below, folders of the same name count once
        return Result("Which one?", files=called[:MAX_FILES], seconds=20)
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
        lines = [f"Looked for: {', '.join(any_of)}"]
        if used_fallback:
            lines.append("Start Everything for whole-PC search" if everything_stopped
                         else "Searched user folders — install Everything for whole-PC search")
        return Result("No files found", lines, ok=False)
    found = list(best.values())
    if len(found) == 1 and _opens(found[0]):
        return _opened(found[0])
    return Result("Files", files=found[:MAX_FILES], seconds=20)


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
        if not connectors.anthropic_available():
            return Result("Reading events from the screen needs ANTHROPIC_API_KEY",
                          ["Add ANTHROPIC_API_KEY to .env."], ok=False, seconds=10)
        if shot is None:
            return Result("Couldn't capture the screen", ok=False)
        out = calendar_events.extract_events(screen.png_for_haiku(shot), request=said)
    else:
        if not POINTS.search(said):
            return Result("Say “this” or “clipboard” to use what you copied", ok=False)
        if not connectors.anthropic_available():
            return Result("Reading events from what you copied needs ANTHROPIC_API_KEY",
                          ["Add ANTHROPIC_API_KEY to .env."], ok=False, seconds=10)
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
        return Result("Removed from your calendar", items=[Done(c["ev"]["title"]) for c in created], undid=changed)

    buttons = [("Undo", undo)]
    link = created[0]["link"]
    if link:
        buttons.append(("Open", lambda: webbrowser.open(link) and None))
    return Result(f"Added {n} event{'s' if n > 1 else ''} · {reminder}", list(failed), ok=not failed,
                  entries=entries, buttons=buttons, undo=undo, row=True, events=created, changed=changed, seconds=ASK_S if asks else 10)

# ---------------------------------------------------------------- help

def show_help():
    """Things to say, from phrases.py, and a way to the whole list."""
    last = []

    def draw():
        shown, last[:] = phrases.pick(last)
        return shown
    demo = Path(__file__).resolve().parent / "docs" / "demo.html"
    return Result("Try saying", phrases=draw(), shuffle=draw, seconds=30, icon="list",
                  buttons=[("See everything", lambda: os.startfile(demo))])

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
    import calendar_events
    if not today and calendar_events.available():
        end = due + dt.timedelta(minutes=15)
        return create_events([{"title": text[0].upper() + text[1:], "date": due.date().isoformat(),
                               "start": f"{due:%H:%M}", "end": f"{end:%H:%M}", "location": None,
                               "notes": None, "unsure": None}], minutes=0)
    reminder = reminders.add(text, due)
    changed = f"A reminder “{text}” was set for {reminders.time_text(due)}"

    def undo():
        reminders.cancel(reminder["id"])
        return Result("Reminder cancelled", [text], undid=changed)
    # like a timer, its card is the one in the corner when due within 12h
    return Result(f"Reminder at {reminders.time_text(due)}", [text], changed=changed, undo=undo,
                  shows_itself=reminders.soon(reminder), reminder=reminder["id"])


def start_timer(minutes, label=""):
    """A countdown in the corner, then a popup."""
    try:
        minutes = float(minutes)
        if not 0 < minutes <= 24 * 60:
            raise ValueError
    except (ValueError, TypeError):
        return Result("Couldn't tell how long", ["Say “timer for 10 minutes”"], ok=False)
    seconds = round(minutes * 60)
    length = f"{seconds} second" if seconds < 60 else f"{seconds / 60:g} minute"
    label = (label or "").strip()
    text = label[0].upper() + label[1:] if label else f"{length} timer"
    timer = reminders.add(text, dt.datetime.now() + dt.timedelta(seconds=seconds), timer=True)

    def undo():
        reminders.cancel(timer["id"])
        return Result("Timer cancelled", [text], undid=changed)
    changed = f"A timer “{text}” was started"
    # no card of its own: the countdown in the corner is the answer
    return Result(f"Started a {length} timer", seconds=3, changed=changed, undo=undo, shows_itself=True,
                  reminder=timer["id"])


def list_reminders(cancelled=None):
    """The popups still to come, each with a cancel button."""
    rows = reminders.pending()

    def cancel(r):
        reminders.cancel(r["id"])
        return list_reminders(cancelled=r["text"])
    title = f"{len(rows)} reminder{'s' if len(rows) != 1 else ''}" if rows else "No reminders waiting"
    if cancelled:
        title = f"Cancelled “{cancelled[:40]}” · {title.lower()}"
    import calendar_events
    empty = ["Ones for another day are in your calendar"] if calendar_events.available() else []
    return Result(title, [] if rows else empty, seconds=LOOK_S,
                  entries=[(r["text"], reminders.time_text(r["due"]), None, [("Cancel", lambda r=r: cancel(r))])
                           for r in rows])

# ---------------------------------------------------------------- Dash

# Used in the prompt until the real list has been read from Dash.
CATEGORIES = ["Todo", "Buy", "Bring", "Working on", "Back burner", "Journal"]
_categories = {"at": 0.0, "list": []}


# What Dash last said about a list, so its card opens at once: {(path, inputs, today): (when, answer)}. Only in memory.
_lists = {}
_list_locks = {}        # one fetch at a time for each, and whoever waits gets its answer
_lists_lock = threading.Lock()
_lists_changed = 0      # goes up when a note changes, so an answer from before that isn't kept
_warming = threading.Lock()
WARM_S = 300            # opening the bar fetches lists older than this
WARM = [("read_notes", {"category": "Todo", "search": None, "open_only": False}),
        ("read_notes", {"category": "Buy", "search": None, "open_only": False}),
        ("read_schedule", {"date": "today", "days": 1})]


def _list_request(name, args):
    """(path, inputs) for Dash, for a read_notes or read_schedule call."""
    if name == "read_schedule":
        date = nearest_year(args["date"], args.get("said", ""))
        return "/api/schedule", {"date": date, "days": max(1, min(7, args["days"]))}
    params = {"limit": MAX_LINES}
    if args.get("category"):
        params["category"] = args["category"]
    if args.get("search"):
        params["search"] = args["search"]
    if args.get("open_only") and (args.get("category") or "").lower() == "todo":
        params["openOnly"] = "true"
    return "/api/notes", params


def _list_key(path, params):
    # today: "today" means another day after midnight
    return path, tuple(sorted((k, str(v).lower()) for k, v in params.items())), dt.date.today()


def _fetch_list(path, params):
    """(when, what Dash says now). A search isn't kept."""
    if "search" in params:
        return time.time(), _dash("GET", path, params=params)
    key, asked = _list_key(path, params), time.time()
    with _lists_lock:
        lock = _list_locks.setdefault(key, threading.Lock())
    with lock:
        with _lists_lock:
            saved, version = _lists.get(key), _lists_changed
        if saved and saved[0] >= asked:     # it came while this waited
            return saved
        got = _dash("GET", path, params=params)
        got = time.time(), got
        with _lists_lock:
            if version == _lists_changed:
                for old in [k for k in _lists if k[2] != key[2]]:
                    del _lists[old]
                _lists[key] = got
        return got


def _saved_list(name, args):
    with _lists_lock:
        return _lists.get(_list_key(*_list_request(name, args)))


def has_list(name, args):
    """Whether the card for this read_notes or read_schedule call can open without asking Dash first."""
    try:
        return _saved_list(name, args) is not None
    except (KeyError, TypeError, ValueError):      # an input is missing; running it reports that
        return False


def _read_list(name, args, fresh):
    """(what Dash said, a line saying it is old if Dash can't be reached now, whether it was already here)."""
    saved = _saved_list(name, args)
    if saved and not fresh:
        return saved[1], "", True
    try:
        return _fetch_list(*_list_request(name, args))[1], "", False
    except Exception:
        if not saved:
            raise
        return saved[1], f"Couldn’t reach Dash. This is from {dt.datetime.fromtimestamp(saved[0]):%H:%M}", False


def _forget_lists():
    global _lists_changed
    with _lists_lock:
        _lists_changed += 1
        _lists.clear()


def warm_lists():
    """Fetch the everyday lists that are missing or old, so asking for one is instant. Takes a second or two."""
    if not dash_available() or not _warming.acquire(blocking=False):
        return
    try:
        def fetch(name, args):
            try:
                _fetch_list(*_list_request(name, args))
            except Exception:
                pass    # asking for it will report the problem
        due = [(name, args) for name, args in WARM
               if time.time() - (_saved_list(name, args) or (0,))[0] > WARM_S]
        threads = [threading.Thread(target=fetch, args=x, daemon=True) for x in due]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        _warming.release()


def _dash(method, path, **kw):
    if method == "GET":
        return _ask_dash(method, path, **kw)
    try:
        return _ask_dash(method, path, **kw)
    finally:        # also after an error: it may have gone through
        _forget_lists()


def _ask_dash(method, path, **kw):
    import requests
    key = os.environ.get("DASH_API_KEY")
    if not key:
        raise RuntimeError("Dash isn't connected: add DASH_API_KEY to .env")
    r = requests.request(method, dash_url() + path, timeout=DASH_TIMEOUT_S, allow_redirects=False,
                         headers={"Authorization": f"Bearer {key}"}, **kw)
    if not r.ok:
        try:
            why = r.json()["error"]
        except (ValueError, KeyError, TypeError):
            why = r.reason
        raise RuntimeError(f"Dash: {why} ({r.status_code})")
    return r.json()


def _load_categories():
    try:
        _categories["list"] = _dash("GET", "/api/categories")["categories"]
    except Exception:
        pass  # the action itself will report the problem


def categories(wait=True):
    """Dash categories with what each allows; [] if Dash can't be reached. An old list is refreshed in the
    background. wait=False never asks Dash first, for the thread that draws."""
    if time.time() - _categories["at"] > 3600 and dash_available():
        if wait and not _categories["list"]:
            _load_categories()
            _categories["at"] = time.time()
        else:
            _categories["at"] = time.time()
            threading.Thread(target=_load_categories, daemon=True).start()
    return _categories["list"]


def _text(note):
    return re.sub(r"^\s*-\s+", "", note["text"])


def _taking_back(action, notes, title, changed):
    """An undo for notes just ticked off ("restore") or added ("remove")."""
    def undo():
        errors = []
        for i in range(0, len(notes), 5):       # the most Dash takes at once
            out = _dash("POST", f"/api/notes/{action}", json={"ids": [n["id"] for n in notes[i:i + 5]]})
            errors += out.get("errors") or []
        if errors:
            return Result("Couldn't undo it all", [errors[0]["error"]], ok=False)
        return Result(title, items=[Done(_text(n)) for n in notes], undid=changed)
    return undo


def add_note(text, category, force=False):
    body = {"text": text, "force": force}
    if category:
        body["category"] = category
    out = _dash("POST", "/api/notes", json=body)
    added, skipped, similar = (out.get(k) or [] for k in ("added", "skipped", "similar"))
    lines = [f"Already there: {s['input']}" for s in skipped]
    for s in similar:
        lines.append(f"Not added: {s['input']}. Looks like: {', '.join(_text(m) for m in s['matches'][:2])}")
    where = (added or skipped or similar or [{}])[0].get("category") or category or "Dash"
    res = Result(f"Added to {where}" if added else f"Nothing new in {where}", lines, ok=bool(added or skipped),
                 items=[Done(_text(n)) for n in added])
    if skipped:
        res.seconds = 6     # long enough to read what was already there
    if added:
        res.changed = f"“{', '.join(_text(n) for n in added)}” was added to {where} in Dash"
        res.undo = _taking_back("remove", added, f"Removed from {where}", res.changed)
    if similar:
        again = "\n".join(s["input"] for s in similar)
        res.buttons = [("Add anyway", lambda: add_note(again, where, True))]
        res.seconds = 12
    return res


_shown_list = None      # the page of the last list on a card, for "open it in Dash"


def dash_link(category=None):
    from urllib.parse import quote
    base = dash_url()
    if (category or "").lower() == "schedule":
        return base + "/plan.html"
    return base + (f"/#list/{quote(category)}" if category else "")


def open_page(link):
    """Open a Dash page and go to it: the browser may put the tab in a window on another desktop."""
    import windows
    title = r"\b(Dash|Week planner)\b.*- (?:Brave|Google Chrome|Chrome|Microsoft Edge|Edge|Mozilla Firefox|Firefox|Vivaldi|Opera)$"
    before = windows.titled(title)
    webbrowser.open(link)
    windows.bring_up_titled(title, before)


def open_dash(category=None):
    link = dash_link(category) if category else (_shown_list or dash_url())
    open_page(link)
    return Result(f"Opened {category or 'Dash'}", shows_itself=True)


def dash_phrase(text):
    """("open_dash", args) for "show me my buy list in the browser" or "open it in dash", else None. "In the
    browser" counts only with one of Dash's lists, or none, so "open youtube in the browser" is left alone."""
    if not dash_available():
        return None
    said = re.fullmatch(r"(?:open|show|pull up)(?: me)?(?: up)?(?: (.*?))??"
                        r"(?:(?: (?:in|on))? dash| (?:in|on) (?:(?:the|my) )?(?:web )?browser)",
                        text.lower().strip(" .!?"))
    if not said:
        return None
    name = re.sub(r"^(?:the|my) | list$", "", said[1] or "")
    name = {"to do": "todo", "to-do": "todo"}.get(name, name)
    if name in ("", "it", "this", "that", "list", "the list", "this list", "that list"):
        return "open_dash", {"category": None}
    for known in [*(c["name"] for c in categories(wait=False)), *CATEGORIES, "Schedule"]:
        if known.lower() in (name, f"{name} on"):     # "Working on" can lose its "on" above
            return "open_dash", {"category": known}
    return None


def open_muse():
    import muse
    return muse.open_chat() or Result("Opened Muse", shows_itself=True)


def tick_note(note):
    """Tick a note on a card off, or bring it back if it is ticked."""
    action, done = ("restore", "restored") if note.done else ("complete", "completed")
    out = _dash("POST", f"/api/notes/{action}", json={"ids": [note.id]})
    if out.get("errors"):
        raise RuntimeError(out["errors"][0]["error"])
    if note.done:       # it comes back as a copy
        note.id = out[done][0]["id"]
    note.done = not note.done


def read_notes(category, search, open_only, fresh=False):
    """fresh: ask Dash even if the list is already here, for a card that is up."""
    global _shown_list
    asked = {"category": category, "search": search, "open_only": open_only}
    out, trouble, saved = _read_list("read_notes", asked, fresh)
    items = [Note(_text(n), n["id"]) for n in out["notes"]]
    items = [(note, n["scheduled"]) if n.get("scheduled") else note for note, n in zip(items, out["notes"])]
    footer = f"+ {out['total'] - len(items)} more" if out["total"] > len(items) else ""
    title = category or "Notes"
    total = out["total"]
    subtitle = f"{total} item{'s' if total != 1 else ''}" if items else ""
    link = dash_link(category)
    if not fresh:
        _shown_list = link
    return Result(title if items else f"{title}: nothing found", [trouble] if trouble else [], seconds=LOOK_S,
                  items=items, footer=footer, icon="list", subtitle=subtitle, link=link, signature=(out, trouble),
                  stale_refresh=(lambda: read_notes(**asked, fresh=True)) if saved else None)


def complete_note(search, category):
    params = {"search": search, "limit": 200}
    if category:
        params["category"] = category
    allowed = {c["name"] for c in categories() if c.get("checkable")}
    notes = [n for n in _dash("GET", "/api/notes", params=params)["notes"]
             if not allowed or n["category"] in allowed]
    if not notes:
        return Result(f'No open note matches "{search}"', ok=False)

    def tick(chosen):
        out = _dash("POST", "/api/notes/complete", json={"ids": [n["id"] for n in chosen]})
        errors = out.get("errors") or []
        names = ", ".join(f"“{_text(n)}”" for n in chosen)
        changed = f"{names} {'is' if len(chosen) == 1 else 'are'} ticked off in Dash"
        failed = {e.get("id") for e in errors}
        ticked = [n for n in chosen if n["id"] not in failed]
        undo = _taking_back("restore", ticked, "Back on the list", changed) if ticked else None
        if errors:
            return Result("Couldn't tick it off" if len(chosen) == 1 else f"Couldn't tick off {len(errors)}",
                          [errors[0]["error"]], ok=False, changed=changed if ticked else "", undo=undo)
        return Result("Ticked off", items=[Done(_text(n)) for n in chosen], changed=changed, undo=undo)
    if len(notes) == 1:
        return tick(notes)
    return _choose("Which one?", [(f"{_text(n)[:60]} · {n['category']}", n) for n in notes[:MAX_FILES]],
                   tick, "Tick off")


def nearest_year(date, said):
    """date in the year that puts it closest to today, unless they said a year: Haiku once took "two days ago" for a
    day last year."""
    if re.search(r"\b(?:19|20)\d\d\b|\byears?\b", said, re.I):
        return date
    try:
        day, today = dt.date.fromisoformat(date), dt.date.today()
    except ValueError:      # "today" or "tomorrow"
        return date
    near = []
    for year in (today.year - 1, today.year, today.year + 1):
        try:
            near.append(day.replace(year=year))
        except ValueError:      # February 29
            pass
    return min(near, key=lambda d: abs(d - today), default=day).isoformat()


def _now_and_next(blocks, items, minute):
    """(Card.hero's arguments, the items to list under it) for what is left of today. blocks are Dash's, with start
    and end in minutes since midnight, and the first items are theirs, in order."""
    blocks = sorted(zip(blocks, items), key=lambda x: x[0]["start"])
    for block, item in blocks:
        if block["start"] <= minute < block["end"]:
            hero = {"value": _span(block["end"] - minute), "unit": f"left in {block['title']}",
                    "percent": round(100 * (minute - block["start"]) / (block["end"] - block["start"]))}
            return hero, [x for x in items if x is not item]
    if blocks:
        block = blocks[0][0]
        return {"value": _span(block["start"] - minute), "unit": f"until {block['title']}"}, items
    return None, []


def _span(minutes):
    hours, rest = divmod(minutes, 60)
    return f"{rest} min" if not hours else f"{hours}h {rest}m" if rest else f"{hours}h"


def read_schedule(date, days, said="", fresh=False):
    """fresh: ask Dash even if it is already here, for a card that is up."""
    global _shown_list
    asked = {"date": date, "days": days, "said": said}
    out, trouble, saved = _read_list("read_schedule", asked, fresh)
    now = dt.datetime.now()
    items, hero, under = [], None, []
    for day in out["days"]:
        today = day["date"] == f"{now:%Y-%m-%d}"
        if len(out["days"]) > 1:
            items.append(Head(day["heading"]))
        # today: only what's left
        blocks = [b for b in day["blocks"] if not today or b["end"] > now.hour * 60 + now.minute]
        for b in blocks:
            span = f"{b['startTime']}–{b['endTime']}"
            items.append((b["title"], span))
        if day["shelf"]:
            shelf_text = ", ".join(day["shelf"])
            items.append((shelf_text, "Any time"))
        if not blocks and not day["shelf"]:
            empty = "Nothing left today" if today else "Nothing planned"
            items.append(empty)
        if today and len(out["days"]) == 1:
            hero, under = _now_and_next(blocks, items, now.hour * 60 + now.minute)
    title = out["days"][0]["heading"] if len(out["days"]) == 1 else "Schedule"
    link = dash_link("Schedule")
    if not fresh:
        _shown_list = link
    return Result(title, [trouble] if trouble else [], seconds=LOOK_S, items=items, hero=hero, under=under,
                  icon="schedule", link=link,
                  signature=(out, trouble), stale_refresh=(lambda: read_schedule(**asked, fresh=True)) if saved else None)
