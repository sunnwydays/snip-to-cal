"""Waits for something on the screen to finish, then tells you: "tell me when this is done".

The extension in Brave reads web pages, so a chat can be in a tab you aren't looking at. A download is watched in its
folder (downloads.py), a terminal by its text, and anything else as a picture of its window (watch_window.py), where
watch_signs.py decides when it's over. All of it stays on this PC.
Each watch is a thread that only sets plain values. watch_cards.py draws them.
"""
import contextlib
import ctypes
import random
import re
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass

import win32gui
import win32process

import actions
import downloads
import muse
import pcstats
import printer
import tabs
import watch_window
import windows
from actions import Result
from watch_signs import Eye, Judge

LOOK_S = 2
READ_S = 4              # the text in a picture is read at most this often
IDLE_LOOKS = 3          # a chat's Stop button must be gone this many looks in a row, as it comes and goes between steps
GROWS_S = 15            # with nothing else to go by, a reply is over when its text hasn't grown for this long
THINKS_S = 300          # and for this long if the page marks it as unfinished, as it can think in silence
LOST_S = 60             # Brave not answering for this long gets a mention
GIVE_UP_S = 1800        # and for this long ends it
FROZE_S = 10            # a window that didn't answer for this long was busy, so it's news when it does again
CHATS = {"claude.ai": "Claude", "chatgpt.com": "ChatGPT", "gemini.google.com": "Gemini", "aistudio.google.com": "AI Studio",
         "www.perplexity.ai": "Perplexity", "grok.com": "Grok", "copilot.microsoft.com": "Copilot",
         "chat.deepseek.com": "DeepSeek", "chat.mistral.ai": "Le Chat", "notebooklm.google.com": "NotebookLM"}
NEW_CHAT = re.compile(r"/(?:new|app|chat|c|prompts/new_chat)?/?")       # the address before a chat has one of its own
# how dictation and people write them
HEARD = {"claud": "Claude", "chat gpt": "ChatGPT", "gpt": "ChatGPT", "deep seek": "DeepSeek", "notebook lm": "NotebookLM",
         "cloud(?! (?:upload|build|deploy|sync|save|backup|render|storage|function|run))": "Claude"}
SPLIT = re.compile(r"\s+[-–—|·]\s+")
OLD_EXTENSION = "The original Muse tab closed."         # one from before this only sees openTab, and says this
NOT_NOW = "Still waiting for Muse."

# what can still be done about some news
KEEP, PICK, OVER, GONE = "keep watching", "pick another spot", "only open it", "nothing"

running = []            # every Watch you haven't stopped, oldest first
pick = lambda: None     # bar.py's: lets you drag a box, and gives it in real pixels, or None if you changed your mind


@dataclass
class News:
    """What to tell you."""
    title: str
    line: str = ""
    good: bool = True
    final: bool = True      # it's over, unless you say to keep watching
    then: str = KEEP        # KEEP, PICK if it can't go on without a new box, OVER, or GONE if there is nothing left to see
    picture: object = None
    buttons: list = None    # optional [(label, fn)] replacing the default popup buttons


def ask(wait=6, patience=1, **how):
    """What the extension says about a page, or {"error": ...}."""
    return muse.exchange(wait=wait, patience=patience, watch=how, openTab=-1)


def _long(seconds):
    return f"{round(seconds)} seconds" if seconds < 90 else f"{round(seconds / 60)} minutes"


# ---------------------------------------------------------------- the kinds of watch


class Watch:
    until = "done"
    same = None         # two with the same one of these watch the same thing
    opens = "Open"      # the button that goes to it
    also = ""           # what else you may call it
    pickable = True     # whether the waiting card offers "Pick a spot"

    def __init__(self, name):
        self.id, self.name, self.began = uuid.uuid4().hex, name, time.time()
        self.progress = ""      # "45%"
        self.trouble = ""       # why it can't see it right now
        self.news = None
        self.picture = None     # what it looks at
        self.fresh, self.hidden = True, False       # for its card: open it once, and "Hide"
        self.clock = 0          # seconds it could see it. Sleep or a minimized window must not look like the end
        self._seen, self._at, self._resume, self._failed = False, 0, False, 0
        self._stopped, self._poked = threading.Event(), threading.Event()

    def start(self):
        running.append(self)
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def stop(self):
        with contextlib.suppress(ValueError):
            running.remove(self)
        self._stopped.set()
        self._poked.set()

    def carry_on(self):
        """You said to keep watching, though it looked finished."""
        self.news, self._resume = None, True
        self._poked.set()

    def heard(self):
        """You closed what it told you. That's the end, unless there is more to come."""
        if self.news and self.news.final:
            self.stop()
        self.news = None

    @property
    def goal(self):
        return "until it changes" if self.until == "changes" else "until it finishes"

    def show(self):
        """Go to it. False if it can't be found."""
        return False

    def in_front(self):
        """You are looking at it."""
        return False

    def _look(self):
        """News, or None."""

    def _keep_on(self):
        """What it shows now isn't news any more."""

    def _over(self):
        """It won't be looked at any more."""

    def _thread(self):
        return contextlib.nullcontext()

    def _run(self):
        with self._thread():
            while not self._stopped.is_set():
                self._poked.wait(LOOK_S + random.uniform(-0.3, 0.3))        # never in step with something that blinks
                self._poked.clear()
                if not self._stopped.is_set():
                    self._step()
            with contextlib.suppress(Exception):
                self._over()

    def _step(self):
        if self.news and self.news.final:
            return
        if self._resume:
            self._resume = False
            self._keep_on()
        try:
            news, self._failed = self._look(), 0
        except Exception as error:      # one bad look isn't the end
            news, self._failed = None, self._failed + 1
            self._saw(False)
            if self._failed >= 30:
                news = News(f"Lost track of {self.name}", type(error).__name__, good=False)
        if news:
            self.news = news

    def _saw(self, seen):
        """Keep the clock."""
        now = time.monotonic()
        if seen and self._seen:
            self.clock += min(now - self._at, 3 * LOOK_S)
        since, self._seen, self._at = min(now - self._at, 5 * LOOK_S) if self._at else 0, seen, now
        return since

    def _start_of(self, words):
        """The name and more words, as a sentence."""
        return f"{self.name[0].upper()}{self.name[1:]} {words}"


class Judged(Watch):
    """What it says and shows decides when it's over."""

    def __init__(self, name, until="done", **kind):
        super().__init__(name)
        self.judge = Judge(until, **kind)

    @property
    def until(self):
        return self.judge.until

    @property
    def goal(self):
        return "until your next command is done" if self.judge.prompt and self.until == "done" else super().goal

    def _keep_on(self):
        self.judge.carry_on(self.clock)

    def _judged(self, moved=False, text=None, away=False, picture=None):
        sign = self.judge.look(self.clock, moved, text, away)
        self.progress = self.judge.progress
        if not sign:
            return None
        says, quiet = f"It says “{sign.words}”" if sign.words else "", _long(self.clock - self.judge.changed_at)
        words, line = {
            "done": ("is done", "It got to 100%" if sign.words == "100%" else says or "It looks finished"),
            "failed": ("may have failed", says),
            "asks": ("needs an answer", sign.words),
            "changed": ("changed", says),
            "stopped": ("stopped changing", f"Nothing has moved for {quiet}"),
            "stuck": ("may be stuck", f"Still “{sign.words}” after {quiet}")}[sign.kind]
        return News(self._start_of(words), line, good=sign.kind not in ("failed", "stuck"), picture=picture)

    @property
    def _was_going(self):
        return self.judge.lines is not None and (self.judge.moved or self.judge.was_busy)

    def _closed(self):
        going = self._was_going
        return News(self._start_of("closed"), "So it’s probably done" if going else "So I stopped watching it", good=going,
                    then=GONE, picture=self.picture)


class Page(Watch):
    """A chat that is replying, or another page with a Stop button."""

    def __init__(self, page, name=None, by_text=False):
        self.site = page.get("site") or ""
        super().__init__(name or CHATS.get(self.site) or self.site.removeprefix("www.") or "the page")
        self.tab, self.title, self.path, self.size = page["tab"], page["title"], page["path"], page["size"]
        self.by_text = by_text
        self.hidden, self.ended = page["hidden"], 0     # when a long request of the page last ended
        self.grew_at = self.woken_at = time.time()
        self.wakes, self.silent, self.asleep = 0, 0, False
        self.idle, self.worked = 0, True
        self.asks = -1 if page["asks"] else 0       # looks in a row that it asked for permission. -1: it did all along
        self.same = "page", self.tab

    @property
    def goal(self):
        return "until it finishes replying" if self.site in CHATS else "until its Stop button is gone"

    def _keep_on(self):
        self.idle, self.worked, self.silent = 0, False, 0       # it has to be busy again first

    def _is_stuck(self):
        """Some pages only draw while you can see them, so their Stop button never goes. The end of a long request is a
        good reason to let such a page draw. Without one, try now and then."""
        if not (self.hidden or self.asleep):
            return False
        since = max(self.grew_at, self.woken_at)
        wait = 60 * 2 ** (self.wakes - 1) if self.wakes else 5 if self.ended > since or self.asleep else 120
        return time.time() - since > min(wait, 900)

    def _page(self, **how):
        """What the page says now, or None if there is no word from it. News if there never will be."""
        wake = self._is_stuck()
        if wake:
            self.woken_at, self.wakes = time.time(), self.wakes + 1
        page = ask(tab=self.tab, wake=wake, **how)
        if page.get("closed"):
            return News(self._start_of("was closed"), "The tab is gone, so I stopped watching", good=False, then=GONE)
        if page.get("error") == NOT_NOW:
            return None
        self.asleep = bool(page.get("asleep"))
        if self.asleep or "error" in page:
            self.silent += self._saw(False)
            if self.silent > GIVE_UP_S:
                return News(f"Lost touch with {self.name}", "Brave stopped answering", good=False)
            if self.silent > LOST_S:
                self.trouble = "Brave put its tab to sleep" if self.asleep else "Brave isn’t answering"
            return None
        self._saw(True)
        self.silent, self.trouble = 0, ""
        self.title, self.hidden = page["title"], page["hidden"]
        self.ended = max(self.ended, page["ended"] / 1000)
        if page["size"] != self.size:
            self.size, self.grew_at, self.wakes = page["size"], time.time(), 0
        return page

    def _look(self):
        page = self._page()
        if not isinstance(page, dict):
            return page
        quiet = time.time() - self.grew_at
        working = page["stop"] or (page["streaming"] and quiet < THINKS_S) or (self.by_text and quiet < GROWS_S)
        if self.site in CHATS and page["path"] != self.path:
            if not NEW_CHAT.fullmatch(self.path) and not (working and time.time() - self.began < 30):
                self.trouble = "Another chat is open in that tab"
                return None
            self.path = page["path"]
        self.worked = self.worked or working
        self.asks = 0 if not page["asks"] else -1 if self.asks < 0 else self.asks + 1
        self.idle = 0 if working or self.asks > 0 or not self.worked else self.idle + 1
        if self.asks == 2:
            return News(self._start_of("needs you"), "It’s asking for permission", final=False)
        if self.idle >= IDLE_LOOKS:
            return News(self._start_of("finished replying" if self.site in CHATS else "is done"), _topic(self.title, self.name))

    def show(self):
        page = ask(tab=self.tab, show=True, patience=5)
        return "title" in page and windows.bring_up_titled("^" + re.escape(page["title"]), wait=1.5)

    def in_front(self):
        return bool(self.title) and windows.title(win32gui.GetForegroundWindow(), 999).startswith(self.title)

    def _over(self):
        if not any(getattr(w, "tab", None) == self.tab for w in running):
            ask(tab=self.tab, over=True)


class PageSpot(Judged, Page):
    """Part of a web page."""

    def __init__(self, page, until="done"):
        Page.__init__(self, page, name=_site_name(page["title"], page.get("site") or ""))
        self.judge = Judge(until)
        self.gone, self.same = 0, None

    goal = Watch.goal

    def _keep_on(self):
        Page._keep_on(self)
        Judged._keep_on(self)

    def _look(self):
        page = self._page(spot=True)
        if not isinstance(page, dict):
            return page
        if page.get("lost"):
            return News(f"Lost the spot in {self.name}", "The page was loaded again", good=False, then=PICK)
        self.gone = self.gone + 1 if page["gone"] else 0
        if self.gone:
            if self.gone < 3:
                return None
            if page["path"] != self.path:       # you went somewhere else, or it did when it was done
                return News(self._start_of("is on another page now"), "What you picked isn’t there any more", then=PICK)
            return News(self._start_of("is done" if self._was_going else "changed"), "What you picked is gone from the page",
                        then=PICK)
        return self._judged(text=page["text"])


class Box(Judged):
    """Part of a window, or all of it, as a picture."""

    def __init__(self, spot, until="done", log=False):
        super().__init__(spot.name, until, log=log, exact=False)
        self.spot, self.eye, self.size = spot, Eye(), spot.size
        self.unread, self.read_at, self.every, self.frozen = True, -READ_S, READ_S, 0

    def _keep_on(self):
        super()._keep_on()
        self.eye.carry_on()

    def _look(self):
        picture, why = self.spot.look()
        if why:
            return self._cannot_see(why)
        self._saw(True)
        frozen, self.frozen, self.trouble = self.frozen, 0, ""
        if self.spot.size != self.size:
            self.size = self.spot.size
            return self._resized(picture)
        moved = self.eye.moved(picture, self._glance)
        self.picture, text = picture, None
        self.unread = self.unread or moved
        if self.unread and self.clock - self.read_at >= self.every:
            start = time.perf_counter()
            text, self.unread, self.read_at = self._read(picture), False, self.clock
            self.every = max(READ_S, 20 * (time.perf_counter() - start))        # a whole window can take a second
        hover = self.until == "changes" and self.spot.under_mouse()     # buttons light up under it
        news = self._judged(moved, text, self.eye.away and not hover, picture)
        if frozen >= FROZE_S and not news and self.until == "done":
            return News(self._start_of("is responding again"), f"It was frozen for {_long(frozen)}", picture=picture)
        return news

    def _glance(self):
        time.sleep(0.17)
        return self.spot.look()[0]

    def _read(self, picture):
        return "\n".join(filter(None, (self.spot.title(), watch_window.read(picture))))

    def _cannot_see(self, why):
        since = self._saw(False)
        if why == watch_window.CLOSED:
            return self._closed()
        self.frozen = self.frozen + since if why == watch_window.FROZEN else 0
        self.trouble = {watch_window.MINIMIZED: "I can’t see it while it’s minimized",
                        watch_window.COVERED: "I can’t see it while it’s covered",
                        watch_window.FROZEN: "It isn’t responding" if self.frozen >= FROZE_S else ""}.get(why, self.trouble)

    def _resized(self, picture):
        """The window changed size, so what you picked may be somewhere else now."""
        text = self._read(picture)
        if self.judge.lines and not self.judge.shares_a_line(text):
            return News(f"Lost the spot in {self.name}", "Its window changed size", good=False, then=PICK)
        self.eye, self.picture, self.unread, self.read_at = Eye(), picture, False, self.clock
        self.eye.moved(picture, self._glance)
        return self._judged(text=text)

    def show(self):
        return bool(win32gui.IsWindow(self.spot.hwnd)) and windows.bring_up(self.spot.hwnd)

    def in_front(self):
        return win32gui.GetForegroundWindow() == self.spot.hwnd


class Terminal(Judged):
    """A terminal window, whose exact text Windows gives, even while it's minimized."""

    def __init__(self, hwnd, until="done"):
        super().__init__("the terminal", until, log=True)
        self.hwnd, self.text, self.lost, self.same = hwnd, None, 0, ("terminal", hwnd)

    @contextlib.contextmanager
    def _thread(self):
        import uiautomation as auto
        with auto.UIAutomationInitializerInThread():
            with contextlib.suppress(Exception):        # right away, as it reads the tab that is open now
                self.text = watch_window.terminal(self.hwnd)
            yield

    def _look(self):
        if not win32gui.IsWindow(self.hwnd):
            return self._closed()
        self.text = self.text or watch_window.terminal(self.hwnd)
        try:
            text, self.lost = self.text(), 0
        except Exception:
            self._saw(False)
            self.lost += 1      # its tab closed. Finding the text again would give another tab's
            return self._closed() if self.lost == 3 else None
        self._saw(True)
        news = self._judged(text=text)
        if news and news.line == "It looks finished":
            news.line = "It’s back at the prompt"
        return news

    def show(self):
        return bool(win32gui.IsWindow(self.hwnd)) and windows.bring_up(self.hwnd)

    def in_front(self):
        return win32gui.GetForegroundWindow() == self.hwnd


class Download(Watch):
    """A file that a browser is downloading."""

    goal = "until it has downloaded"
    opens, also = "Show in folder", "download"

    def __init__(self, path):
        info = path.stat()
        super().__init__(downloads.name(path) or "the download")
        self.path, self.file, self.same = path, info.st_ino, ("download", info.st_ino)
        self.written, self.written_at, self.missing = info.st_mtime, 0, 0

    def _look(self):
        found = downloads.find(self.file, self.path)
        self.missing = 0 if found else self.missing + 1
        if not found:
            return News("The download is gone", f"{self.name} was cancelled, or moved", good=False, then=GONE) \
                if self.missing == 3 else None
        self._saw(True)
        self.path, self.name, info = found, downloads.name(found) or self.name, found.stat()
        if not downloads.unfinished(found):
            return News("Downloaded", f"{self.name} · {downloads.size(info.st_size)}", then=OVER)
        if info.st_mtime != self.written:       # not its size, as it can be filled in from several places at once
            self.written, self.written_at = info.st_mtime, self.clock
        quiet = self.clock - self.written_at
        self.trouble = f"Nothing has come in for {_long(quiet)}" if quiet > LOST_S else ""

    def show(self):
        """In its folder. Opening it could run it."""
        if not self.path.exists():
            return False
        ctypes.windll.user32.AllowSetForegroundWindow(-1)       # so Explorer can come to the front
        subprocess.Popen(f'explorer /select,"{self.path}"')
        return True


def _topic(title, name):
    """"Poem" of "Poem - Claude"."""
    parts = SPLIT.split(title)
    return " - ".join(parts[:-1]) if len(parts) > 1 and parts[-1].lower() == name.lower() else title


def _site_name(title, site):
    """What to call a web page: the end of its title, which is often the site's name, else its address."""
    last = SPLIT.split(title)[-1].strip()
    return CHATS.get(site) or (last if 0 < len(last) <= 24 else site.removeprefix("www.") or "the page")


# ---------------------------------------------------------------- starting one


def watch(what="", until="done", front=None):
    """Tell you when something finishes, or changes. what: "this", or its name. front: the window you were in."""
    until, what = until if until in ("done", "changes") else "done", what or ""
    hwnd = windows.current(front)
    chat = _chat_named(what)
    files = downloads.going() if until == "done" and "download" in what.lower() else []
    if files:
        return _started(*map(Download, files[:4]))
    if printer.available() and printer.mentions_print(what):
        return printer.watch_print()
    if chat == "Claude" and re.search(r"\bcode\b", what, re.I):
        if not hwnd or win32gui.GetClassName(hwnd) not in watch_window.TERMINALS:
            return Result("Claude Code tells you by itself", ["You get an alert here when it’s done or needs you"])
    elif chat:
        return _chat(chat, until, hwnd)
    elif named := _window_named(what):
        if named != win32gui.GetForegroundWindow():
            windows.bring_up(named)
            time.sleep(0.4)
        hwnd = named
    return _window(hwnd, until)


CHANGED = "It is waiting for something, until you press Stop"


def _started(*found):
    before = [w for w in running if w.same and w.same in [f.same for f in found]]
    for w in found:
        w.start()
    for w in before:        # you asked twice
        w.stop()
    names = ", ".join(w.name for w in found)

    def undo():
        for w in found:
            w.stop()
        return Result("Stopped watching", [names], undid=CHANGED, logged="Stopped watching")
    # no card of its own: the one in the corner is the answer. A name can be the title of a page, so it isn't logged
    return Result(f"Waiting for {names}", [found[0].goal], seconds=3, changed=CHANGED, undo=undo, shows_itself=True,
                  reminder=found[0].id, logged=f"Watching a {type(found[0]).__name__}")


def _box_button(until):
    return "Draw a box", lambda: draw(until)


def _no_extension(page, until):
    """Why the extension can't help, in words that say what to do."""
    if page["error"] == OLD_EXTENSION:
        return Result("The Brave extension is an older one", ["Reload it at brave://extensions, then ask again"], ok=False,
                      seconds=15, buttons=[_box_button(until)])
    if page["error"] == NOT_NOW:
        return Result("Muse is still answering", ["Ask again in a moment"], ok=False)
    return Result("I can’t see into Brave right now", ["Click the Jarvis extension there to connect it, then ask again"], ok=False,
                  seconds=15, buttons=[_box_button(until)])


def _busy(page):
    return page["stop"] or page["streaming"]


def _chat_named(what):
    """The chat site the words name, as in "the Claude chat"."""
    names = {**{re.escape(name): name for name in CHATS.values()}, **HEARD}
    return next((name for heard, name in names.items() if re.search(rf"\b{heard}\b", what, re.I)), None)


def _chat(name, until, hwnd):
    """A chat by its name, in whichever tab it is. hwnd: the window you're in, which wins if it has one."""
    found = ask(sites=[f"https://{site}/*" for site, called in CHATS.items() if called == name], patience=3)
    if "error" in found:
        return _no_extension(found, until)
    pages = found.get("tabs", [])
    busy = [p for p in pages if _busy(p)]
    title = windows.title(hwnd, 999) if hwnd else ""
    here = [p for p in busy if p["title"] and title.startswith(p["title"])]
    if len(busy) == 1 or here:
        return _started(Page((here or busy)[0]))
    if busy:
        return Result(f"Which {name} chat?", seconds=30, private=True,
                      buttons=[(_topic(p["title"], name)[:60], lambda p=p: _started(Page(p))) for p in busy[:6]])
    if not pages:
        return Result(f"{name} isn’t open in Brave", ok=False)
    return _not_replying(name, until)


def _not_replying(name, until):
    more = ["Chats in VS Code tell you by themselves"] if name == "Claude" else []
    return Result(f"{name} isn’t replying to anything", more, ok=False, buttons=[_box_button(until)])


def _window(hwnd, until):
    """What is in a window: a page that is busy, a terminal, a dialog, or else a box you draw."""
    if not hwnd:
        return draw(until)
    if windows.program(hwnd) in tabs.BROWSERS:
        page = _page_of(hwnd)
        if page and "error" not in page and until == "done":
            name = CHATS.get(page.get("site"))
            if _busy(page):
                return _started(Page(page))
            if name:        # its Stop button may have a name I don't know, so see if the reply grows
                time.sleep(1.5)
                later = ask(tab=page["tab"])
                if "size" in later and (_busy(later) or later["size"] != page["size"]):
                    return _started(Page(later, by_text=not _busy(later)))
                if not downloads.going():
                    return _not_replying(name, until)
        elif page and re.search(rf"\b(?:{'|'.join(map(re.escape, CHATS.values()))})\b", windows.title(hwnd, 999)) and until == "done":
            return _no_extension(page, until)
        files = downloads.going() if until == "done" else []
        return _started(*map(Download, files[:4])) if files else draw(until)
    if win32gui.GetClassName(hwnd) in watch_window.TERMINALS:
        with contextlib.suppress(Exception):
            import uiautomation as auto
            with auto.UIAutomationInitializerInThread():
                watch_window.terminal(hwnd)()
            return _started(Terminal(hwnd, until))
    if watch_window.seen_whole(hwnd):
        actions.before_snip()       # the bar can be over it
        return _started(Box(watch_window.Spot(hwnd), until, log=win32gui.GetClassName(hwnd) in watch_window.TERMINALS))
    return draw(until)


def _page_of(hwnd, **how):
    """What the extension says about the page in a browser window, or None for a browser without it."""
    if windows.program(hwnd) != "brave.exe":
        return None
    for _ in range(2):      # its title can change just as it's asked
        page = ask(title=win32gui.GetWindowText(hwnd), patience=3, **how)
        if page.get("error") != "No tab matches that window.":
            return page
        time.sleep(0.3)
    return None


def _window_named(what):
    """The window of an app the words name, such as Blender. Not a thing like "the download"."""
    word = windows._plain(re.sub(r"\b(?:the|my|this|that|app|window)\b", " ", what, flags=re.I))
    if len(word) < 4:
        return None
    for hwnd in windows.real_windows():
        called = windows._plain(pcstats.program_name(win32process.GetWindowThreadProcessId(hwnd)[1], windows.program(hwnd)))
        if called and (word in called or (len(called) >= 4 and called in word)):
            return hwnd
    return None


def draw(until="done", instead=None):
    """Watch a box you draw. instead: the watch it takes the place of."""
    box = pick()
    if not box:
        return Result("Cancelled", quiet=True)
    x0, y0, x1, y1 = box
    hwnd = watch_window.window_at((x0 + x1) // 2, (y0 + y1) // 2)
    if not hwnd:
        return Result("There’s no window there", ["Draw the box on an app or a page"], ok=False)
    whole, box = max(x1 - x0, y1 - y0) < 8, watch_window.inside(box, hwnd)       # just a click
    on_page = watch_window.on_page(box, hwnd, whole)
    page = on_page and _page_of(hwnd, box=on_page)
    if page and "text" in page:
        found = PageSpot(page, until)
    else:
        found = Box(watch_window.Spot(hwnd, None if whole else box), until)
    if instead:
        instead.stop()
    return _started(found)


def stop_watching(what=None):
    """Stop waiting for one of them, or for everything."""
    if not running:
        return Result("I’m not waiting for anything", ok=False)
    word = windows._plain(_chat_named(what or "") or what or "")
    found = [w for w in running if any(word in name or name in word for name in (windows._plain(w.name), w.also) if name)]
    if not found and len(running) > 1:      # "the render": its card has a Stop button for each
        return show_watches()
    found = found or list(running)
    for w in found:
        w.stop()
    return Result("Stopped watching", [", ".join(dict.fromkeys(w.name for w in found))])


def show_watches():
    """Open the card with everything it waits for, also what you hid."""
    if not running:
        return Result("I’m not waiting for anything", info=True)
    for w in running:
        w.fresh, w.hidden = True, False
    return Result("Here’s what I’m waiting for", shows_itself=True)


TOOLS = {"watch": watch, "stop_watching": stop_watching, "show_watches": show_watches}


def run_tool(name, args, front):
    return watch(**args, front=front) if name == "watch" else TOOLS[name](**args)


# ---------------------------------------------------------------- which requests these are

_TELL = r"(?:tell me|let me know|notify me|ping me|alert me|remind me|warn me|give me a (?:ping|shout|heads[- ]?up))"
_WHEN = r"(?:when|once|as soon as|the moment|if|after)"
_NOUN = (r"(?:render|export|upload|download|build|install|installation|installer|update|deploy|deployment|tests?|run|job|script|"
         r"command|terminal|process|copy|transfer|import|conversion|compile|compilation|video|files?|page|tab|window|app|"
         r"program|chat|reply|response|answer|research|report|queue|scan|backup|sync|training|simulation|code|thing|stuff)")
_CHAT = rf"(?:{'|'.join([*(re.escape(name.lower()) for name in CHATS.values()), *HEARD])})"
_THING = (rf"(?:this|that|it|(?:the |my )?{_CHAT}(?:['’]s)?(?: code)?(?: {_NOUN})?|"
          rf"(?:the|my|this|that|these|those)(?: [\w-]+){{0,2}}? {_NOUN})")
_DOING = r"(?: (?:with )?(?:this|that|it|me|\w+ing)){0,2}"         # "done uploading that", "finished with this"
_OVER = (r"(?:done|finished|complete|completed|ready|over|through|loaded|uploaded|downloaded|installed|rendered|exported|compiled|"
         r"built|replied|responded|answered|stopped|failed)")
_IS_OVER = (rf"(?:(?:is|are|gets|has|have)(?: all| fully| finally| been)*(?: {_OVER})|"
            r"finish(?:es)?|completes?|ends|stops|loads|replies|responds|answers|fails|crashes|comes? back)")
_CHANGES = r"(?:changes|updates|moves|has changed|is different|gets updated)"
_HERE = r"(?: (?:here|on here|on (?:this|the|my) (?:page|screen|site|window)|in (?:this|the) (?:app|window|page)))?"
_TO_END = r"to (?:be (?:done|ready|over)|finish|complete|load|end|stop|reply|respond|answer)"
_ENDS = [re.compile(p) for p in (
    rf"{_TELL} {_WHEN} (?P<what>{_THING}) {_IS_OVER}{_DOING}",
    rf"{_TELL} {_WHEN} (?P<app>[\w][\w .+-]{{2,30}}?) {_IS_OVER}{_DOING}",
    rf"wait (?:until|till) (?P<what>{_THING}) {_IS_OVER}{_DOING}",
    rf"wait (?:for|on) (?P<what>{_THING})(?: {_TO_END}{_DOING})?",
    rf"(?:keep|have) an eye on (?P<what>{_THING})(?: for me)?",
    r"watch (?P<what>this|that|it)(?: for me)?")]
_CHANGE = [re.compile(p) for p in (
    rf"{_TELL} {_WHEN} (?P<what>{_THING}|something|anything) {_CHANGES}{_HERE}",
    rf"(?:watch|check) (?P<what>{_THING}) for (?:any )?(?:changes|updates)")]
_STOP = re.compile(r"(?:stop|quit|cancel) (?:watching|waiting)(?: (?:for|on))?(?: (?P<what>.+))?|"
                   r"never ?mind (?:watching|waiting)(?: (?:for|on))?(?: (?P<which>.+))?")
_WHAT = re.compile(r"(?:show me )?what(?: are you|(?: a|['’])re you|['’]?re you| you(?:['’]| a)re) (?:waiting for|watching)(?: right now| now)?")


def phrase(text):
    """(tool, input) for the usual ways to ask for this, else None."""
    words = " ".join(re.sub(r"[.,!?]+(?=\s|$)", " ", text.lower()).split())
    words = re.sub(r"^(?:(?:hey|ok|okay|so|please|jarvis|can you|could you) )+|(?: please| thanks| thank you)+$", "", words)
    words = re.sub(rf"['’]s (?=(?:all |fully |finally )?(?:{_OVER}|changed)\b)", " is ", words)
    for patterns, until in (_ENDS, "done"), (_CHANGE, "changes"):
        for m in filter(None, (p.fullmatch(words) for p in patterns)):
            found = m.groupdict()
            if app := found.get("app"):
                app = actions.exact_app(app) or actions.nickname(app)
                if not app:
                    continue
            what = app or found["what"]
            if what in ("it", "that", "something", "anything"):
                what = "this"
            if what == "this" and "download" in words:      # "when it's downloaded"
                what = "the download"
            return "watch", {"what": what, "until": until}
    if found := printer.watch_phrase(words):
        return found
    if m := _STOP.fullmatch(words):
        what = m["what"] or m["which"]
        return "stop_watching", {"what": None if what in ("this", "that", "it", "everything", "for me") else what}
    return ("show_watches", {}) if _WHAT.fullmatch(words) else None
