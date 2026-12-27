"""The rows under the bar: a few to start with, then matches as you type."""
import os
import re
import subprocess
import threading
from collections import Counter
from dataclasses import dataclass, replace

import actions
import agents
import ai_usage
import bookmarks
import corrections
import discord_chats
import fixes
import maps
import muse
import reminders
import router
import shortcuts

APP, ASK, WEB, FILE, FOLDER, RECENT, SCHEDULE, LIST = "app", "ask", "web", "file", "folder", "recent", "schedule", "list"
TIMER = "timer"
MEDIA, PC, COPY = "media", "pc", "copy"
PLACE = "place"
PERSON = "person"
MAX_PEOPLE = 5
MAX_APPS = 3
MAX_TYPED_FILES = 3
RECENT_PREVIEW = 3
MAX_RECENT = 6
RECENT_TOGGLE = "recent_toggle"
MAX_COMING = 4      # timers and reminders still to come
NOISE = re.compile(r"uninstall|help|documentation|readme|release notes|website|manual|faq|eula|sample|license", re.I)
FILLER = {"find", "open", "show", "me", "my", "the", "a", "for", "where", "is", "search", "look", "locate", "file",
          "files", "folder", "folders"}


@dataclass
class Row:
    icon: str
    title: str
    detail: str = ""
    path: str = None        # a file or folder to open
    ask: str = None         # text to send to the router
    call: tuple = None      # (tool, input) to run directly, without Haiku
    app: str = None
    past: dict = None       # the log row of a recent request, for its "Fix"
    sub: str = None         # a second line
    note: bool = False      # only to read
    timer: str = None       # the id of a timer or reminder still to come
    shortcut: shortcuts.Shortcut = None     # to turn on
    chat: dict = None       # the Discord chat it is about, which Tab picks
    rest: str = ""          # the message typed after that name
    unsure: bool = False    # that name could be someone else, so dictated words aren't sent by themselves
    edit: bool = False      # Enter opens edit_prompt instead of running immediately


# Shown before anything is typed. Change these freely.
START = [
    Row(SCHEDULE, "Today", call=("read_schedule", {"date": "today", "days": 1})),
    Row(LIST, "Todo", call=("read_notes", {"category": "Todo", "search": None, "open_only": False})),
    Row(MEDIA, "Media", call=("control_media", {"action": "info", "app": None, "seconds": None})),
    Row(ASK, "AI", ask="AI usage", call=("ai_usage", {})),
    Row(PC, "PC", call=("pc_info", {"show": "usage"})),
    Row(COPY, "Copy text", ask="copy text", call=("copy_text", {})),
]


def start_chips():
    """Quick-action chips filtered to the connectors that are currently enabled."""
    dash = actions.dash_available()
    ai = ai_usage.available()
    return [r for r in START
            if not (r.title in ("Today", "Todo") and not dash)
            and not (r.title == "AI" and not ai)]


def hint_rows():
    """The line of shortcuts at the bottom. Buy works when typed but isn't listed."""
    return [Row(s.icon, s.listed, shortcut=s)
            for s in shortcuts.load() if (s.kind, s.target) != ("add_to", "Buy")]


def start_rows(expanded=False):
    try:
        timers = [Row(TIMER, r["text"], f"{when} left" if r.get("timer") else when, timer=r["id"])
                  for r, when in reminders.upcoming()[:MAX_COMING]]
    except RuntimeError:    # the file can't be read: asking about reminders says so
        timers = []
    chips = start_chips()
    rows, seen = list(chips) + timers, {r.title.lower() for r in chips}
    limit = MAX_RECENT if expanded else RECENT_PREVIEW
    recent = []
    latest = next((p for p in reversed(router.history) if p.get("text")), None)
    if latest and not latest.get("ok"):
        failed_text = latest["fix"]["said"] if "fix" in latest else latest.get("text", "")
        if failed_text and failed_text.lower() not in seen:
            seen.add(failed_text.lower())
            recent.append(Row(RECENT, failed_text, detail="Failed", ask=failed_text, past=latest, edit=True))
    for past in reversed(router.history):
        text = past["fix"]["said"] if "fix" in past else past.get("text", "")
        if past.get("ok") and text and text.lower() not in seen:
            seen.add(text.lower())
            recent.append(Row(RECENT, text, ask=text, past=past))
            if len(recent) > limit or len(recent) == MAX_RECENT:
                break
    rows.extend(recent[:limit])
    if len(recent) > RECENT_PREVIEW:
        rows.append(Row(RECENT_TOGGLE, "Show less" if expanded else "Show more"))
    return rows + hint_rows()


def app_row(name, detail=""):
    return Row(APP, name, detail, call=("open_app", {"name": name}), app=name)


def app_rows(text, limit=MAX_APPS):
    """Apps whose name, or a word in it, starts with the text. Learned nicknames first, then the most used."""
    phrase = actions.app_phrase(text)
    if len(phrase) < 2:
        return []
    used = Counter(c[1]["name"].casefold() for h in router.history if h.get("ok")
                   for c in h.get("calls", []) if c[0] == "open_app")
    learned = actions.nickname(phrase)
    found = []
    for name in dict.fromkeys(n for n, _ in actions.apps(wait=False)):
        low = name.casefold()
        start = low.startswith(phrase)
        if name != learned and (start or re.search(r"\b" + re.escape(phrase), low)) and \
                (low == phrase or not NOISE.search(name)):
            found.append((low != phrase, -used[low], not start, len(name), name))
    rows = [app_row(learned, f"“{phrase}”")] if learned else []
    return (rows + [app_row(f[-1]) for f in sorted(found)])[:limit]


def bookmark_row(name, url):
    where = re.sub(r"^https?://(?:www\.)?|/$", "", url)
    return Row(WEB, name, where, call=("open_bookmark", {"name": name}))


def bookmark_rows(text):
    """(the bookmark that is all of the text, others that start with it), as rows."""
    found = bookmarks.find(text)
    return ([bookmark_row(*found)] if found else [],
            [bookmark_row(*b) for b in bookmarks.starting(text) if not found or b[0] != found[0]])


def map_rows(text):
    """The row for a request that is plainly for Google Maps, if it is one."""
    call = maps.phrase(text)
    return [Row(PLACE, maps.title(call[1]), call[1]["mode"] or "", ask=text, call=call)] if call else []


def correction_rows(wrong, text):
    """What was said and done, then the correction being typed."""
    fix = corrections.chain(wrong)
    did = corrections.describe(wrong.get("calls", []))
    rows = [Row(RECENT, f"You said “{fix['said']}”", sub=f"It did: {wrong.get('title', '')} ({did})", note=True)]
    return rows + ([Row(ASK, text, "Correct", ask=text)] if text else [])


def shortcut_rows(shortcut, text, typed=""):
    """What Enter does while a shortcut is on. typed is what turned it on: after a whole word such as "google ",
    something else may have been meant, like "google chrome", so that is offered too."""
    if not text:
        return []
    if shortcut.kind == "fix":
        said, call = fixes.after_shortcut(text, typed)
        return [Row(shortcut.icon, shortcut.title(text), ask=said, call=call)]
    word = shortcuts.find_word(typed.strip())
    s, query = shortcuts.resolve(shortcut, typed, text) if word else (shortcut, text)
    call = s.call(query)
    row = Row(s.icon, s.title(query), call and call[1].get("mode") or "", ask=s.said(query), call=call)
    if not word or s.kind == "muse":
        return [row]
    full = typed + text
    ask = Row(ASK, full, "Ask", ask=full)
    if corrections.replay(full):
        return [ask, row]
    phrase = actions.app_phrase(full)
    apps = app_rows(full)
    exact = [a for a in apps if a.app.casefold() == phrase or a.app == actions.nickname(phrase)]
    if s.kind == "url":     # "google drive"
        exact = (bookmark_rows(full)[0] or map_rows(full)) + exact
    return exact + [row] + [a for a in apps if a not in exact] + [ask]


def discord_rows(shortcut, text, typed, people):
    """The rows while the Discord shortcut is on. people is every chat, None while they load, or why they can't.
    Enter does what the selected row says: sends to them, shows what is new, or picks them."""
    def check(chat):
        return Row(ASK, f"What’s new from {chat['title']}", chat["handle"], call=("check_discord", {"chat": chat}), chat=chat)

    def message(chat, words):
        return Row(ASK, f"To {chat['title']}: {words}", chat["handle"], call=("send_discord", {"chat": chat, "message": words}),
                   chat=chat, rest=words)

    def person(chat, words=""):
        return Row(PERSON, chat["title"], chat["handle"], shortcut=replace(shortcut, chat=chat), chat=chat, rest=words)
    if shortcut.chat:
        return [message(shortcut.chat, text) if text else check(shortcut.chat)]
    full = typed + text
    if text and shortcuts.find_word(typed.strip()) and router.phrase_call(full):     # "discord volume 30"
        return [Row(ASK, full, "Ask", ask=full)]
    if isinstance(people, discord_chats.Failed):
        return [Row(ASK, str(people), note=True)]
    if isinstance(people, Exception):
        return [Row(APP, "Open Discord", "Can’t reach it", call=("open_app", {"name": "Discord"}))]
    everyone = [] if text else [Row(ASK, "Show anything new", call=("check_discord", {"who": None}))]
    if people is None:
        return everyone + [Row(PERSON, "Looking up your chats…", note=True)]
    if not text:
        return everyone + [person(c) for c in people if not c.get("bot")][:MAX_PEOPLE]
    named = discord_chats.starting(text, people)[:MAX_PEOPLE]
    found, exact, _ = discord_chats.split(text, people)
    clear = exact and len(found) == 1
    if clear and not found[0][1]:
        return [check(found[0][0])] + [person(c) for c in named]
    sends = [replace(message(c, words), unsure=not clear) if words else person(c) for c, words in found[:MAX_PEOPLE]]
    sends.sort(key=lambda row: bool(row.rest))      # the longer name, if all of it was a name
    # "eric ros" is more likely the start of a name than a message, but "eric hi" isn't
    if named and not (found and 0 < len(found[0][1]) < 3):
        return [person(c) for c in named] + (sends if clear else [])
    return sends + [person(c) for c in named] or [Row(PERSON, "No chat with that name", note=True)]


def typed_rows(text):
    """What to show for the text so far. The first row is what Enter does."""
    if (question := muse.parse(text)) is not None:
        if not question:
            shortcut = shortcuts.find(text) or shortcuts.find_word(text)
            if shortcut and shortcut.kind == "muse":
                return [Row(ASK, shortcut.label, "Space", shortcut=shortcut)]
        return [Row(ASK, question or "…", "Ask Muse", ask=text)]
    if discord_chats.parse(text):
        return [Row(ASK, text, "Discord", ask=text)]
    meant = corrections.is_correction(text)
    asked = agents.parse(corrections.without_meant(text))
    if asked:
        where = f" in {asked['project']}" if asked["project"] else ""
        return [Row(ASK, asked["question"] or "…", f"Ask {asked['agent']}{where}", ask=text)]
    if meant:
        return [Row(ASK, text, "Correct", ask=text)]
    query = actions.web_query(text)
    web = Row(WEB, f"Search the web for “{query or text}”", call=("search_web", {"query": query or text}))
    word = shortcuts.find_word(text)
    shortcut = shortcuts.find(text) or word
    hint = [Row(shortcut.icon, shortcut.label, "Space", shortcut=shortcut)] if shortcut else []
    # Enter must run what was meant or commanded, not an app or search row
    if corrections.replay(text) or actions.system_phrase(text) or actions.clipboard_phrase(text) \
            or actions.snip_phrase(text) or router.phrase_call(text) or bookmarks.save_phrase(text):
        return [Row(ASK, text, "Ask", ask=text)] + hint + [web]
    named, close = bookmark_rows(text)
    if named:
        return named + hint + app_rows(text) + close + [Row(ASK, text, "Ask", ask=text), web]
    route = map_rows(text)
    if route:
        return route + [Row(ASK, text, "Ask", ask=text), web]
    site = shortcuts.site_search(text)
    if site:    # an app can still be meant: "youtube music"
        s, words = site
        title = s.title(words) if words else f"Open {s.name}"
        return app_rows(text) + [Row(WEB, title, ask=text, call=shortcuts.site_call(text)),
                                 Row(ASK, text, "Ask", ask=text), web]
    if query:
        return [web]
    ask = [Row(ASK, text, "Ask", ask=text)]
    # Enter on a whole word, such as "youtube", still asks
    return app_rows(text) + (ask + hint + close if word else hint + close + ask) + [web]


def file_row(path):
    folder = os.path.dirname(path).replace(str(actions.HOME), "~").replace("\\", "  ›  ")
    return Row(FOLDER if os.path.isdir(path) else FILE, os.path.basename(path), folder, path=path)


class TypedFiles:
    """Quick file-name search while typing. A new search stops the one before it."""
    def __init__(self):
        self.running = None
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()
        if self.running and self.running.poll() is None:
            self.running.kill()

    def words(self, text):
        words = [w for w in re.findall(r"[\w.-]+", text.lower()) if w not in FILLER]
        return words if 1 <= len(words) <= 5 and len("".join(words)) >= 3 else []

    def search(self, text, limit=MAX_TYPED_FILES):
        """Rows for files with every word in their name. Slow (~1 s): call it off the main thread."""
        words = self.words(text)
        if not words:
            return []
        self._stop.set()
        stop = threading.Event()
        self._stop = stop
        if actions.everything_available():
            try:
                self.running = proc = subprocess.Popen(
                    [actions.es_path(), "-n", "400", "-sort", "dm-descending", "-cp", "65001", *words],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
                out = proc.communicate()[0]
                if proc.returncode == 0:
                    best = {}
                    paths = [p for p in out.decode("utf-8", "replace").splitlines()
                             if not actions.is_junk(p) and all(actions.has_word(w, os.path.basename(p)) for w in words)]
                    for p in sorted(paths, key=lambda p: actions.in_repo(os.path.dirname(p))):  # stable: newest first
                        best.setdefault(os.path.basename(p).lower(), p)
                    return [file_row(p) for p in list(best.values())[:limit]]
                if proc.returncode != 8:    # 8 = Everything not running -> fall back below
                    return []
            except (FileNotFoundError, RuntimeError, OSError):
                pass
        if stop.is_set():
            return []
        return [file_row(p) for p in actions.fallback_typed_files(words, limit, stop=stop)]
