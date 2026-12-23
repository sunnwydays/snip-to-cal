"""The rows under the bar: a few to start with, then matches as you type."""
import os
import re
import subprocess
from collections import Counter
from dataclasses import dataclass

import actions
import agents
import corrections
import router

APP, ASK, WEB, FILE, FOLDER, RECENT, SCHEDULE, LIST = "app", "ask", "web", "file", "folder", "recent", "schedule", "list"
MAX_APPS = 3
MAX_TYPED_FILES = 3
MAX_RECENT = 2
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


# Shown before anything is typed. Change these freely.
START = [
    Row(SCHEDULE, "Today's schedule", call=("read_schedule", {"date": "today", "days": 1})),
    Row(LIST, "Buy list", call=("read_notes", {"category": "Buy", "search": None, "open_only": False})),
]


def start_rows():
    rows, seen = list(START), {r.title.lower() for r in START}
    for past in reversed(router.history):
        text = past["fix"]["said"] if "fix" in past else past.get("text", "")
        if past.get("ok") and text and text.lower() not in seen:
            seen.add(text.lower())
            rows.append(Row(RECENT, text, ask=text, past=past))
        if len(rows) >= len(START) + MAX_RECENT:
            break
    return rows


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


def correction_rows(wrong, text):
    """What was said and done, then the correction being typed."""
    fix = corrections.chain(wrong)
    did = corrections.describe(wrong.get("calls", []))
    rows = [Row(RECENT, f"You said “{fix['said']}”", sub=f"It did: {wrong.get('title', '')} ({did})", note=True)]
    return rows + ([Row(ASK, text, "Correct", ask=text)] if text else [])


def typed_rows(text):
    """What to show for the text so far. The first row is what Enter does."""
    meant = corrections.is_correction(text)
    asked = agents.parse(corrections.without_meant(text))
    if asked:
        where = f" in {asked['project']}" if asked["project"] else ""
        return [Row(ASK, asked["question"] or "…", f"Ask {asked['agent']}{where}", ask=text)]
    if meant:
        return [Row(ASK, text, "Correct", ask=text)]
    query = actions.web_query(text)
    web = Row(WEB, f"Search the web for “{query or text}”", call=("search_web", {"query": query or text}))
    # Enter must run what was meant or commanded, not an app or search row
    if corrections.replay(text) or actions.system_phrase(text) or actions.clipboard_phrase(text) \
            or actions.snip_phrase(text):
        return [Row(ASK, text, "Ask", ask=text), web]
    if query:
        return [web]
    return app_rows(text) + [Row(ASK, text, "Ask", ask=text), web]


def file_row(path):
    folder = os.path.dirname(path).replace(str(actions.HOME), "~").replace("\\", "  ›  ")
    return Row(FOLDER if os.path.isdir(path) else FILE, os.path.basename(path), folder, path=path)


class TypedFiles:
    """Quick file-name search while typing. A new search stops the one before it."""
    def __init__(self):
        self.running = None

    def stop(self):
        if self.running and self.running.poll() is None:
            self.running.kill()

    def words(self, text):
        words = [w for w in re.findall(r"[\w.-]+", text.lower()) if w not in FILLER]
        return words if 1 <= len(words) <= 5 and len("".join(words)) >= 3 else []

    def search(self, text):
        """Rows for files with every word in their name. Slow (~1 s): call it off the main thread."""
        words = self.words(text)
        if not words:
            return []
        self.running = proc = subprocess.Popen(
            [actions.es_path(), "-n", "400", "-sort", "dm-descending", "-cp", "65001", *words],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        out = proc.communicate()[0]
        if proc.returncode:
            return []
        best = {}
        paths = [p for p in out.decode("utf-8", "replace").splitlines()
                 if not actions.is_junk(p) and all(actions.has_word(w, os.path.basename(p)) for w in words)]
        for p in sorted(paths, key=lambda p: actions.in_repo(os.path.dirname(p))):  # stable: newest first
            best.setdefault(os.path.basename(p).lower(), p)
        return [file_row(p) for p in list(best.values())[:MAX_TYPED_FILES]]
