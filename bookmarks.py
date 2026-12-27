"""Websites opened by name: "Google Drive", "open my circuits notes", "new Google Doc". Checked before apps and searches.

They live in bookmarks.json, which the tray menu opens. Until that file exists, DEFAULTS are used.
Each line is "a name, other names for it": "its address".
"""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import actions

FILE = Path(__file__).resolve().parent / "bookmarks.json"
DEFAULTS = {
    "Google": "https://www.google.com",
    "Google Drive, Drive, GDrive": "https://drive.google.com",
    "Google Docs, Docs, Google Doc": "https://docs.google.com/document/",
    "Google Sheets, Sheets, Google Sheet": "https://docs.google.com/spreadsheets/",
    "Google Slides, Slides": "https://docs.google.com/presentation/",
    "Gmail, Google Mail": "https://mail.google.com",
    "Google Calendar, Calendar, GCal": "https://calendar.google.com",
    "Google Photos": "https://photos.google.com",
    "Google Maps, Maps": "https://www.google.com/maps",
    "Google Meet": "https://meet.google.com",
    "Google Keep": "https://keep.google.com",
    "New Google Doc, New doc, New document": "https://docs.new",
    "New Google Sheet, New sheet, New Google Sheets, New spreadsheet": "https://sheets.new",
    "New Google Slides, New slides, New slideshow, New presentation": "https://slides.new",
    "ChatGPT": "https://chatgpt.com",
    "Gemini, Google Gemini": "https://gemini.google.com",
    "Claude website, Claude chat website": "https://claude.ai",     # "Claude" is the app
    "YouTube": "https://www.youtube.com",
    "GitHub": "https://github.com",
    "Quercus": "https://q.utoronto.ca",
    "Acorn": "https://acorn.utoronto.ca",
    "Outlook": "https://outlook.office.com/mail/",
    "Dash": actions.DASH_URL,
    "Weather, Weather app": "https://sunnwydays.github.io/",
    "Amazon": "https://www.amazon.ca",
    "ECE Pathmaker, Pathmaker": "https://ecepathmaker.com",
    "localhost, localhost 3000": "http://localhost:3000",
    "localhost 5127": "http://localhost:5127",
}

OPEN = re.compile(r"(?:please\s+|can you\s+)?(?:(?:open|launch|start|show|pull|bring)(?:\s+me)?(?:\s+up)?|visit|go\s+to|"
                  r"take\s+me\s+to)\s+", re.I)
MAKE = re.compile(r"(?:please\s+|can you\s+)?(?:create|make)\s+(?:me\s+)?(?:an?\s+)?(?:new\s+)?", re.I)
ARTICLE = re.compile(r"(?:the|my|an?)\s+", re.I)
SITE = re.compile(r"\s+(?:web\s?)?(?:site|page)$", re.I)
IN_BROWSER = re.compile(r"(?:\s+(?:on the web|in brave|in (?:(?:the|my|a) )?(?:web )?browser|in a new tab))+$", re.I)
PORT = re.compile(r"localhost(?:port)?(\d{2,5})")


def _plain(name):
    """"Chat GPT" and "ChatGPT" are the same, and so are "localhost:3000" and "local host 3000"."""
    return re.sub(r"[\W_]+", "", name.casefold())


def _parse(data):
    """([(names, address)], what is wrong or None). A bad line is left out; the others still work."""
    if not isinstance(data, dict):
        return [], "It should be a list of bookmarks in { }"
    found, problem = [], None
    for key, url in data.items():
        names = [n.strip() for n in key.split(",") if _plain(n)]
        if not names:
            problem = f"“{key}” needs a name"
        elif not isinstance(url, str) or not actions.web_link(url):
            problem = f"“{names[0]}” needs a web address in quotes"
        else:
            found.append((names, actions.web_link(url)))
    return found, problem


_loaded = {"stamp": None, "list": _parse(DEFAULTS)[0], "problem": None}


def _read():
    """What is in the file, or DEFAULTS without one. ValueError or OSError if it can't be read."""
    try:
        return json.loads(FILE.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        defaults = dict(DEFAULTS)
        if actions.dash_available():
            defaults["Dash"] = actions.dash_url()
        else:
            defaults.pop("Dash", None)
        return defaults


def as_text(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def load():
    """[(names, address)], read again when the file changes. A file that can't be read keeps the ones before it."""
    try:
        mtime = FILE.stat().st_mtime_ns
    except OSError:
        mtime = None
    stamp = (mtime, None, None) if mtime is not None else (None, actions.dash_available(), actions.dash_url())
    if stamp != _loaded["stamp"]:
        found, problem = None, None
        try:
            found, problem = _parse(_read())
        except ValueError as e:
            problem = f"Check line {e.lineno}" if isinstance(e, json.JSONDecodeError) else "It isn't plain text"
        except OSError:     # being saved right now: try again next time
            return _loaded["list"]
        _loaded.update(stamp=stamp, problem=problem)
        if found is not None:
            _loaded["list"] = found
    return _loaded["list"]


def take_problem():
    """What is wrong with the file, once per save, else None."""
    load()
    problem, _loaded["problem"] = _loaded["problem"], None
    return problem


def names():
    """The first name of each, for Haiku."""
    return [n[0] for n, _ in load()]


def _wordings(text):
    """The names the words could stand for, the most exact first."""
    text = re.sub(r"[.!?\s]+$", "", text.strip())
    yield text
    if MAKE.match(text):
        yield "new " + MAKE.sub("", text, count=1)
        return
    text = OPEN.sub("", text, count=1)
    yield text
    short = ARTICLE.sub("", text, count=1)
    yield short
    bare = IN_BROWSER.sub("", short)
    if bare != short:       # the site, where an app has the name: "Claude in my browser"
        yield bare + " website"
        yield bare
    yield SITE.sub("", bare)


def find(text):
    """(name, address) if the request is just a bookmark's name, e.g. "Open Google Drive.", else None."""
    known = {}
    for all_names, url in load():
        for name in all_names:
            known.setdefault(_plain(name), (all_names[0], url))
            known.setdefault(_plain(ARTICLE.sub("", name, count=1)), (all_names[0], url))
    for words in _wordings(text):
        plain = _plain(words)
        if plain in known:
            return known[plain]
        port = PORT.fullmatch(plain)
        if port and int(port[1]) < 65536:   # any other port works without a bookmark
            return f"localhost {port[1]}", f"http://localhost:{port[1]}"
    return None


def starting(text, limit=2):
    """[(name, address)] with a name that starts with what is typed so far."""
    typed = _plain(OPEN.sub("", text, count=1))
    if len(typed) < 2:
        return []
    return [(n[0], url) for n, url in load() if any(_plain(x).startswith(typed) for x in n)][:limit]


def call(text):
    """The (tool, input) that opens the bookmark the request names, or None."""
    found = find(text)
    return ("open_bookmark", {"name": found[0]}) if found else None


def open_bookmark(name):
    found = find(name)
    if not found:
        return actions.Result(f"No bookmark called “{name}”", ok=False)
    return actions.open_url(found[1])

# ---------------------------------------------------------------- saving one

COPIED = r"(?:this|that|the|my)(?: copied)?(?: (?:link|url|website|site|page|address|tab))?|it|what i copied|(?:the |my )?clipboard"
WHAT = rf"(?P<what>{COPIED}|{actions.ADDRESS.pattern})"
NAME = r"(?:\s+(?:as|called|named)\s+(?P<name>.+))?"
SAVE = [re.compile(p, re.I) for p in (
    rf"(?:please\s+)?bookmark\s+{WHAT}{NAME}",
    rf"(?:please\s+)?(?:save|add)\s+{WHAT}\s+(?:as|to|in)\s+(?:a\s+|my\s+)?bookmarks?{NAME}",
    r"(?:please\s+)?save\s+(?P<what>(?:this|that|the)(?: copied)? (?:link|url|website|address))\s+as\s+(?P<name>.+)")]


def save_phrase(text):
    """(tool, input) for "bookmark this as circuits notes", "save this link as ..." and the like, else None."""
    text = re.sub(r"[.!?\s]+$", "", text.strip())
    for pattern in SAVE:
        m = pattern.fullmatch(text)
        if m:
            url = m["what"] if actions.ADDRESS.fullmatch(m["what"]) else actions.CLIPBOARD
            return "save_bookmark", {"name": m["name"] or "", "url": url}
    return None


def _without(data, name):
    """The bookmarks with this name taken off whichever has it. One with no other name goes."""
    out = {}
    for key, url in data.items():
        left = [n.strip() for n in key.split(",") if _plain(n) != _plain(name)]
        if left:
            out[", ".join(left)] = url
    return out


def save_bookmark(name, url):
    """Save a website under a name, which replaces what that name opened before."""
    name = " ".join((name or "").replace(",", " ").split()).strip(" \"'“”‘’")
    if not _plain(name):
        return actions.Result("What should I call it?", ["Copy the link, then say “bookmark this as” and a name"], ok=False)
    link = actions.web_link(url)
    if not link:
        return actions.Result("That isn't a web link", [url[:200]], ok=False)
    try:
        before = _read()
    except ValueError:
        before = None
    if not isinstance(before, dict):    # never written over
        return actions.Result("Couldn't save it", ["bookmarks.json has a mistake"], ok=False)
    after = {**_without(before, name), name: link}
    FILE.write_text(as_text(after), encoding="utf-8")
    changed = f"“{name}” was added to your bookmarks"

    def undo():
        now = _read()
        FILE.write_text(as_text(before if now == after else _without(now, name)), encoding="utf-8")
        return actions.Result("Removed the bookmark", [name], undid=changed)
    return actions.Result(f"Bookmarked “{name}”", [urlsplit(link).netloc, f"Say “open {name}”"], changed=changed, undo=undo,
                          info=True)
