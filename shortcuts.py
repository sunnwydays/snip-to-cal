"""Typed shortcuts for the bar, such as "yt" or "youtube" then Space to search YouTube. Also
"search YouTube for ..." when said.

They live in shortcuts.json, which the tray menu opens. Until that file exists, DEFAULTS are used.
"""
import itertools
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote_plus, urlsplit

import actions
import connectors
import maps

FILE = Path(__file__).resolve().parent / "shortcuts.json"
DEFAULTS = {
    "t": {"name": "Todo", "add_to": "Todo", "words": ["to do", "to-do"]},
    "b": {"name": "Buy", "add_to": "Buy"},
    "s": {"name": "Google", "url": actions.SEARCH_URL + "%s", "words": ["search"]},
    "yt": {"name": "YouTube", "url": "https://www.youtube.com/results?search_query=%s"},
    "gm": {"name": "Maps", "maps": True, "words": ["google maps"]},
    "f": {"name": "Files", "find": True},
    "m": {"name": "Muse", "muse": True, "words": ["ask muse", "arlo", "ask arlo"]},
    "d": {"name": "Discord", "discord": True, "words": ["dm"]},
    "fx": {"name": "Fix", "fix": True},
}
GOOGLE = DEFAULTS["s"]["url"]
FILLER = {"find", "open", "the", "a", "my", "file", "files", "folder", "for"}


@dataclass(frozen=True)
class Shortcut:
    key: str
    name: str
    kind: str       # "add_to", "url", "maps", "find", "muse", "discord" or "fix"
    target: str     # the Dash category, or the address with %s where the words go
    words: tuple = ()   # whole words that turn it on too, besides its name
    chat: dict = None   # for Discord, the person or group you picked

    @property
    def label(self):
        if self.chat:
            return self.chat["title"]
        return {"add_to": f"Add to {self.name}", "url": f"Search {self.name}", "maps": "Google Maps", "find": "Files and folders",
                "muse": "Ask Muse", "discord": "Discord", "fix": "Fix"}[self.kind]

    @property
    def listed(self):
        """Its name on the line at the bottom of the bar, picked so the key's letters are in it."""
        if self.kind == "add_to":       # the Todo button above opens the list
            return f"Add {self.name.lower()}"
        return "Search" if self.target == GOOGLE else "Google Maps" if self.kind == "maps" else self.name

    def key_parts(self):
        """That name as [(text, whether it is part of the key)], or None if the key's letters aren't in it, in order.
        Letters that start a word are tried first: the Y and T of YouTube, the G and M of Google Maps."""
        name = self.listed
        starts = [i for i, c in enumerate(name) if i == 0 or c.isupper() or not name[i - 1].isalnum()]
        for places in (starts, range(len(name))):
            left = iter(places)
            lit = [next((i for i in left if name[i].lower() == letter), None) for letter in self.key]
            if None not in lit:
                return [("".join(c for _, c in part), on)
                        for on, part in itertools.groupby(enumerate(name), lambda at: at[0] in lit)]
        return None

    @property
    def hint(self):
        if self.chat:
            return "Your message, or Enter to see what’s new"
        return {"add_to": "Type or say what to add", "url": "Type or say what to search for",
                "maps": "A place, or “to” and where you’re going",
                "find": "Type or say part of the name", "muse": "Type or say your question",
                "discord": "A name, then your message", "fix": "What to change, and in which project"}[self.kind]

    @property
    def icon(self):
        return {"add_to": "list", "url": "search" if self.target == GOOGLE else "web", "maps": "place", "find": "file",
                "muse": "ask", "discord": "person", "fix": "edit"}[self.kind]

    def title(self, text):
        """The row that says what Enter does."""
        if self.kind == "muse":
            return text
        if self.kind == "maps":
            words, call = maps.after_shortcut(text)
            return maps.title(call[1]) if call else words
        if self.kind == "url" and copied(text):
            return f"Search {self.name} for what you copied"
        if self.kind == "add_to" and text.lower() == "list":
            return f"Show the {self.name} list"
        return {"add_to": f"Add “{text}” to {self.name}", "url": f"Search {self.name} for “{text}”",
                "find": f"Find files and folders named “{text}”", "fix": f"Fix: {text}"}[self.kind]

    def said(self, text):
        """The same request in words, for the log. Choosing it again under Recent sends these."""
        if self.kind == "muse":
            return f"Ask Muse {text}"
        if self.kind == "fix":
            return _fixes().after_shortcut(text)[0]
        if self.kind == "maps":
            return maps.after_shortcut(text)[0]
        if self.target == GOOGLE:
            return f"google {text}"
        if self.kind == "add_to" and text.lower() == "list":
            return f"show my {self.name} list"
        return {"add_to": f"add {text} to {self.name}", "url": f"search {self.name} for {text}",
                "find": f"find {text}"}[self.kind]

    def call(self, text):
        """(tool, input), or None to send what said() gives through the router instead."""
        if self.kind == "muse":
            return None
        if self.kind == "fix":
            return _fixes().after_shortcut(text)[1]
        if self.kind == "maps":
            return maps.after_shortcut(text)[1]
        if self.kind == "add_to" and text.lower() == "list":    # "buy list" is asking for it
            return "read_notes", {"category": self.target, "search": None, "open_only": False}
        if self.kind == "add_to":
            return "add_note", {"text": text, "category": self.target}
        if self.kind == "find":
            words = [w for w in text.split() if w.lower() not in FILLER] or text.split()
            # one word has to match: a course code says the most, then the longest word
            main = max(words, key=lambda w: (len(w) > 2 and any(c.isdigit() for c in w), len(w)))
            return "find_files", {"any_of": [main], "also": [w for w in words if w != main],
                                  "extensions": [], "folders_only": False}
        this = copied(text)     # filled in with what is copied, when it runs
        if self.target == GOOGLE:
            return "search_web", {"query": actions.CLIPBOARD if this else text}
        return "open_url", {"url": self.target.replace("%s", actions.CLIPBOARD if this else quote_plus(text))}


def _fixes():
    import fixes        # it imports modules that import this one
    return fixes


_fix_on = {"key": None, "on": False}


def _can_fix():
    """Whether small fixes are on. Kept for a minute (or until connectors.json changes)."""
    key = (connectors.stamp(), int(time.monotonic() // 60))
    if _fix_on["key"] != key:
        _fix_on.update(key=key, on=_fixes().available())
    return _fix_on["on"]


def _muse():
    import muse
    return muse


def _discord():
    import discord_chats
    return discord_chats


def _kind_enabled(kind: str) -> bool:
    if kind == "add_to":
        return actions.dash_available()
    if kind == "muse":
        return _muse().available()
    if kind == "discord":
        return _discord().available()
    if kind == "fix":
        return _can_fix()
    return True


def copied(text):
    """Whether the words to search for mean the copied text, as in "google this"."""
    return bool(actions.clipboard_phrase("google " + text))


def _parse(data):
    """([Shortcut], what is wrong or None). A bad entry is left out; the others still work."""
    if not isinstance(data, dict):
        return [], "It should be a list of shortcuts in { }"
    found, problem = [], None
    for key, item in data.items():
        kinds = [k for k in ("add_to", "url", "maps", "find", "muse", "discord", "fix") if isinstance(item, dict) and item.get(k)]
        name = item.get("name") if isinstance(item, dict) else None
        words = item.get("words", []) if isinstance(item, dict) else []
        if not key or key.split() != [key]:
            problem = f"“{key}” can't have spaces"
        elif not isinstance(name, str) or not name.strip():
            problem = f"“{key}” needs a name"
        elif not isinstance(words, list) or not all(isinstance(w, str) and w.strip() for w in words):
            problem = f"“{key}”: words should look like [\"search\", \"look up\"]"
        elif len(kinds) != 1:
            problem = f"“{key}” needs one of add_to, url, maps, find, muse, discord or fix"
        elif kinds[0] in ("add_to", "url") and not isinstance(item[kinds[0]], str):
            problem = f"“{key}”: {kinds[0]} should be text in quotes"
        elif kinds[0] == "url" and ("%s" not in item["url"] or not actions.web_link(item["url"])):
            problem = f"“{key}” needs a web address with %s where the words go"
        else:
            found.append(Shortcut(key.lower(), name.strip(), kinds[0], str(item[kinds[0]]),
                                  tuple(" ".join(w.lower().split()) for w in [name, *words])))
    return found, problem


_loaded = {"stamp": None, "list": _parse(DEFAULTS)[0], "problem": None}


def load():
    """The shortcuts, read again when the file changes. A file that can't be read keeps the ones before it."""
    try:
        stamp = FILE.stat().st_mtime_ns
    except OSError:
        stamp = None
    if stamp != _loaded["stamp"]:
        found, problem = None, None
        try:
            data = json.loads(FILE.read_text(encoding="utf-8-sig")) if stamp else DEFAULTS
            found, problem = _parse(data)
        except ValueError as e:
            problem = f"Check line {e.lineno}" if isinstance(e, json.JSONDecodeError) else "It isn't plain text"
        except OSError:     # being saved right now: try again next time
            return _loaded["list"]
        _loaded.update(stamp=stamp, problem=problem)
        if found is not None:
            _loaded["list"] = found
    return [s for s in _loaded["list"] if _kind_enabled(s.kind)]


def take_problem():
    """What is wrong with the file, once per save, else None."""
    load()
    problem, _loaded["problem"] = _loaded["problem"], None
    return problem


def find(key):
    """The shortcut with these letters, or None."""
    return next((s for s in load() if s.key == key.strip().lower()), None)


def find_word(text):
    """The shortcut whose name, or another of its words, is the whole text, or None."""
    return next((s for s in load() if text.lower() in s.words), None)


def resolve(shortcut, typed, text):
    """(shortcut, query) when typed, a word such as "search ", turned it on. The two are read together, so
    "search for ramen" drops the "for" and "search ramen on YouTube" goes to YouTube."""
    if shortcut.kind != "url":
        return shortcut, text
    found = site_search(typed + text)
    if found and found[1]:
        return found
    return shortcut, shortcut.target == GOOGLE and actions.web_query(typed + text) or text

# ---------------------------------------------------------------- said in words

LEFTOVER = re.compile(r"(?:for|about|of|on|videos?)?", re.I)      # nothing to search for yet


def _name(s):
    """A pattern for the site's name. Dictation may write "You Tube"."""
    return r"\s?".join(map(re.escape, re.split(r"(?<=[a-z])(?=[A-Z])", s.name)))


def in_their_words(text, url):
    """The address for Haiku's search of a site, but with what was said: from "just one board game YouTube" it drops
    "just one", which is the game's name. url as it is when text doesn't end with the site, or means the copied text."""
    if actions.CLIPBOARD in url:
        return url
    text = re.sub(r"[.!?\s]+$", "", text.strip())
    for s in load():
        if s.kind != "url" or s.target == GOOGLE or not url.startswith(s.target.split("%s")[0]):
            continue
        m = re.fullmatch(rf"(?:please\s+|can you\s+)?(?:(?:play|watch|open|put on|find|show|search|look up)\s+"
                         rf"(?:me\s+|up\s+|for\s+)?)?(.+?)[,:.;]?\s+(?:on\s+)?{_name(s)}", text, re.I)
        if m and not copied(m[1]):
            return s.target.replace("%s", quote_plus(m[1]))
    return url


def site_search(text):
    """(shortcut, query) for "search YouTube for ramen", "search ramen on YouTube", "YouTube ramen" and the like, else None.
    The query is "" for just "search YouTube"."""
    text = re.sub(r"[.!?\s]+$", "", text.strip())
    for s in load():
        if s.kind != "url" or s.target == GOOGLE:       # Google has its own phrases, in actions.web_query
            continue
        name = _name(s)
        prep = r"[,:.;]?(?:\s+(?:for|about|of|on))?"      # dictation writes a pause as "YouTube, ramen"
        for pattern in (
                rf"(?:search(?: up)?|look up)(?: for)?\s+(.+?)\s+on\s+{name}",
                rf"(?:(?:search(?: up)?(?: for)?|look up|find(?: me)?|show me)\s+)?(?:an?\s+|some\s+)?"
                rf"{name}\s+videos?{prep}\s+(.+)",
                rf"(?:search(?: up)?(?: on)?\s+)?{name}{prep}\s+(.+)",
                rf"search(?: up)?(?: on)?\s+{name}()"):
            m = re.fullmatch(pattern, text, re.I)
            if m:
                return s, "" if LEFTOVER.fullmatch(m[1]) else m[1]
    return None


def site_call(text):
    """The (tool, input) for site_search, or None."""
    found = site_search(text)
    if not found:
        return None
    s, query = found
    if not query:
        parts = urlsplit(s.target)
        return "open_url", {"url": f"{parts.scheme}://{parts.netloc}"}
    return s.call(query)
