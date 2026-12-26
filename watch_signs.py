"""Works out, from what a part of the screen says and shows, whether the thing there has finished.

It only sees text and pictures it is handed, so it can be tried on made-up ones.
"""
import re
from dataclasses import dataclass
from difflib import SequenceMatcher

import emoji_dll  # noqa: F401  (before PIL)
from PIL import ImageChops

SETTLE_S = 8            # nothing moved for this long at the start: wait for a change, not an end
SIGN_S = 6              # "100%" or "Upload complete" has to stay this long to count
LINE_S = 15             # in a terminal that isn't back at its prompt, where more lines can follow
QUIET_S = (20, 180)     # with no other sign, it stopped after 3 times the longest pause so far, within these
SLOW_S = 60             # at least this long for a terminal, which can go quiet halfway
STUCK_S = 900           # "45%" or "Processing" that hasn't moved for this long
STATUS_LEN = 100        # a longer line is a sentence that happens to have "done" in it
FEW = 6                 # up to this many lines, any of them can say how it's going

_FAILED = (r"errors?|err!|fail(?:ed|ures?|ing)|fatal|exception|traceback|aborted|cancell?ed|crashed|denied|rejected|timed out|"
           r"unable to|(?:could|can|did|was)(?: ?not|n['’]?t)|not responding|stopped working|went wrong|interrupted")
_DONE = (r"done|complete|completed|finished|success|successful|successfully|succeeded|ready|passed|uploaded|downloaded|exported|"
         r"imported|installed|built|compiled|published|deployed|rendered|converted|saved|merged|up[- ]to[- ]date|exit(?:ed)? "
         r"(?:with )?code:? 0")
FAILED = re.compile(rf"(?<!\w)(?:{_FAILED})(?!\w)", re.I)
DONE = re.compile(rf"(?<!\w)(?:{_DONE})(?!\w)", re.I)
# "0 errors", "no failures", "errors: 0"
_NONE = re.compile(rf"\b(?:0|no|zero|without(?: any)?)\s+(?:\w+\s+)?(?:{_FAILED})(?!\w)|(?<!\w)(?:{_FAILED})\s*[:=]\s*0\b", re.I)
# "we'll tell you when it's ready", "almost done", "isn't saved"
_NOT_YET = re.compile(rf"(?:\b(?:when|once|until|till|if|after|before|almost|nearly|not|never|be|being|get|getting)|n['’]t)\b"
                      rf"[^.!\n]{{0,40}}?(?<!\w)(?:{_DONE})(?!\w)", re.I)
BUSY = re.compile(
    r"\b(?:(?:up|down|re)?load|render|process|(?:ex|im|trans)port|(?:un|re)?install|(?:re)?build|compil|generat|prepar|convert|"
    r"check|cop[yi]|(?:un|re)?pack|extract|(?:en|de|trans)cod|optimi[sz]|sav|publish|deploy|start|finish|finali[sz]|verify|"
    r"analy[sz]|scann|sync|transcrib|updat|upgrad|writ|fetch|clon|push|pull|resolv|link|bundl|mov|delet|clean|connect|wait|"
    r"queu|creat|calculat|simulat|slic|print|heat|train|test|runn|initiali[sz]|configur|think|search|find|look|join|work|"
    r"stream|buffer|(?:de)?compress|archiv|back|restor|migrat|index|collect|comput|solv|mesh|match|research|send|receiv|"
    r"apply|submitt)ing\b|\b\w+ing\s?(?:…|\.\.)|\b(?:in progress|please wait|pending|queued)\b|"
    r"\b\d+ ?(?:s|m|h|secs?|mins?|hrs?|seconds?|minutes?|hours?|days?) (?:left|remaining|to go)\b|\b(?:remaining|eta):? ?\d", re.I)
_DOING = re.compile(r"\b[a-z]{2,}ing\b", re.I)
_PERCENT = re.compile(r"(?<![\d.,])(\d{1,3}(?:[.,]\d+)?)\s?%")
_COUNT = re.compile(r"(?<![\d/.,:-])(\d+(?:\.\d+)?) ?([kmgt]i?b)? ?(?:/|of|out of) ?(\d+(?:\.\d+)?) ?([kmgt]i?b)?(?![\d/:-])", re.I)
# A terminal waiting for the next command, and one that was given one. Read off a picture, "PS C:\code>" is often just "PS C:".
_SHELL = r"^(?:\(\S+\) ?)?(?:PS )?[A-Z]:\\[^<>|]*>$|^PS(?: [A-Z]:)?$|^\S+@\S+.*[$#]$|[❯➜λ]$"      # only a terminal says these
PROMPT = re.compile(rf"{_SHELL}|(?:^|[\w~/\])\s])[$#]$|\bpress any key\b", re.I)
_COMMAND = re.compile(r"^(?:\(\S+\) ?)?(?:PS )?[A-Z]:\\[^<>|]*(?<![-=])> ?\S|^PS [A-Z]: \S|^\S*[$❯➜λ] \S|^\S+@\S+[#$] \S")
_ASKS = re.compile(r"[\[(]y(?:es)?(?:/no?)?[\])]\W*$|\b(?:password|passphrase)\b.*:$|\b(?:proceed|continue|overwrite|sure)\b.*\?\W*$", re.I)


@dataclass
class Sign:
    """Why it's time to tell you."""
    kind: str           # done, failed, asks, stopped, changed or stuck
    words: str = ""     # what it says there, such as "Upload complete" or "45%"


def tidy(text):
    """Text read off a picture, with the usual slips in numbers put right: "100%" is read as "1000/0" or "løø%"."""
    text = re.sub(r"(?<!\S)([\doøl]{1,3}?)[0oø]/[0oø](?!\S)", r"\1%", text, flags=re.I)
    number = lambda m: re.sub("[Il|]", "1", re.sub("[OoøØ@Q]", "0", m[0]))
    return re.sub(r"(?<!\S)[\dOoøØ@QIl|]{1,3}(?= ?%| (?:warn|err|fail|min|sec|pass|of \d))", number, text, flags=re.I)


def _shares(line):
    """How far along each number in the line is, from 0 to 1, and how it is written: 45% or 12 of 40."""
    found = [(m.start(), float(m[1].replace(",", ".")) / 100, m[0]) for m in _PERCENT.finditer(line)]
    for m in _COUNT.finditer(line):
        have, whole = float(m[1]), float(m[3])
        if whole:
            same = (m[2] or m[4] or "").lower() == (m[4] or m[2] or "").lower()
            found.append((m.start(), min(have / whole, 1) if same else 0.5, m[0].strip()))
    return [(share, text) for _, share, text in sorted(found)]


def _shape(line):
    return re.sub(r"\d+", "#", line)


def _alike(a, b):
    """The same line, though text read off a picture comes out a little different each time."""
    if a == b or re.findall(r"\d+", a) != re.findall(r"\d+", b):
        return a == b
    match = SequenceMatcher(None, a, b)
    return match.real_quick_ratio() >= 0.8 and match.quick_ratio() >= 0.8 and match.ratio() >= 0.8


def _times(line, lines):
    return sum(_alike(line, s) for s in lines)


class Judge:
    """Feed it each look at a spot. It answers with a Sign once there is something to tell.

    until: "done", or "changes" to be told at the first change. log: text that grows at the bottom, as in a terminal.
    exact: False for text read off a picture. Words come out right, but a number is often missing.
    """

    def __init__(self, until="done", log=False, exact=True):
        self.asked = self.until = until
        self.log, self.exact = log, exact
        self.patience = 1       # goes up each time you say to keep watching
        self.kept = False       # you did, though it looked done
        self.lines = None
        self.prompt = False     # a terminal that has been waiting for a command since you asked

    def _start(self, now):
        self.started = self.changed_at = self.text_at = now
        self.longest, self.moved, self.restless, self.apart = 0, False, False, 0
        self.shares, self.going, self.was_busy, self.mutable = [], [], False, set()
        self.known = {s: 0 for s in self.lines}         # what it said when you asked, until that is gone
        self.first = list(self.lines)
        self.prompt = self._at_prompt()

    # ------------------------------------------------------------ what it says

    def _at_prompt(self):
        return bool(self.lines and PROMPT.search(self.lines[-1]))

    def _live(self):
        """The lines that say how it's going: all of a short text, else the last ones and those that change in place."""
        last = 1 if self.log else 3 if len(self.lines) > FEW else FEW
        lines = [s for i, s in enumerate(self.lines) if i >= len(self.lines) - last or _shape(s) in self.mutable]
        return list({_shape(s): s for s in lines}.values())     # of "10%", "20%", "30%" under each other, the last

    def _read(self, text, now):
        old, self.lines = self.lines, [s for s in (" ".join(s.split()) for s in text.splitlines()) if s][-80:]
        lines = self.lines
        self.log = self.log or any(_COMMAND.search(s) for s in lines) or bool(lines and re.search(_SHELL, lines[-1], re.I))
        if old is None:
            self._start(now)
        elif lines != old:
            self.text_at = now
            up = sum(a in lines[:i] for i, a in enumerate(old)) >= 0.5 * len(old)
            same = sum(a == b for a, b in zip(old, lines))
            if len(lines) == len(old) and not up:
                self.mutable |= {_shape(b) for a, b in zip(old, lines) if a != b and (self.exact or not _alike(a, b))
                                 and SequenceMatcher(None, a, b).ratio() >= 0.5}
            elif len(lines) > FEW and len(old) > 1 and (up or (len(lines) > len(old) and same >= 0.6 * (len(old) - 1))):
                self.log = True     # lines moved up, or more came below
            if not self._at_prompt():
                self.prompt = False
            here = set(lines)
            self.known = {s: gone for s, gone in ((s, 0 if s in here or _times(s, lines) else gone + 1)
                                                  for s, gone in self.known.items()) if gone < 2}
        shares = [share for line in self._live() for share in _shares(line)]
        if len(shares) == len(self.shares):
            self.going = [g or a[0] != b[0] for g, a, b in zip(self.going, self.shares, shares)]
        else:
            self.going = [False] * len(shares)
        self.shares = shares

    def _is_new(self, line):
        """It wasn't there when you asked, or is there once more."""
        return _times(line, self.lines) > _times(line, [s for s in self.first if s in self.known])

    def _says(self, pattern):
        """A new short line with one of these words."""
        for line in reversed(self.lines[-4:] if self.log else self.lines):
            if self.log and _COMMAND.search(line):      # "git commit -m 'Fix the failed build'"
                continue
            plain = _NOT_YET.sub(" ", _NONE.sub(" ", line))
            if len(line) <= STATUS_LEN and pattern.search(plain) and self._is_new(line):
                return line

    @property
    def number(self):
        """The number that has been moving and isn't there yet, such as "45%"."""
        return next((text for g, (share, text) in zip(self.going, self.shares) if g and share < 1), None)

    @property
    def doing(self):
        """A line such as "Uploading holiday.mp4" or "Almost done"."""
        return next((s for s in self._live() if not DONE.search(_NOT_YET.sub(" ", s)) and
                     (BUSY.search(s) or _NOT_YET.search(s) or (_shape(s) in self.mutable and _DOING.search(s)))), None)

    @property
    def progress(self):
        """What to show while waiting: "45%", or "" if there is no number."""
        return next((text for share, text in self.shares if share < 1 and "%" in text), None) or self.number or ""

    # ------------------------------------------------------------ what that means

    def look(self, now, moved=False, text=None, away=False):
        """now: seconds, not counting any time it couldn't see. moved: it looks different from the last look, and away:
        from the first one. text: what it says, or None if it wasn't read this time."""
        if self.lines is None:
            self._read(text or "", now)
            return None
        before = self.lines
        if text is not None:
            self._read(text, now)
        settling = now - self.started < SETTLE_S
        if self.lines != before:
            moved = True
        elif moved and settling:
            self.restless = True        # it moves without saying anything new, like a spinner
        if moved:
            if self.moved:
                self.longest = max(self.longest, now - self.changed_at)
            self.moved, self.changed_at = True, now
        doing = self.doing
        self.was_busy = self.was_busy or bool(self.number or doing)
        if not (settling or self.moved or self.kept or doing or self.progress or self.log):
            self.until = "changes"
        if self.until == "done":
            return self._end(now, doing)
        if away or (self.exact and text is not None):
            return self._change(away)
        self.apart = 0

    def _fresh(self):
        """What it says now and didn't at the start."""
        return [s for s in self.lines if not _times(s, self.first) and (self.exact or re.search(r"[^\W\d_]{3}", s))]

    def _change(self, away):
        fresh = self._fresh()
        self.apart = self.apart + 1 if fresh or (self.exact and self.lines != self.first) or (away and not self.restless) else 0
        if self.apart >= 2:     # not just for a moment
            return Sign("changed", next((s for s in reversed(fresh) if len(s) <= STATUS_LEN), ""))

    def _end(self, now, doing):
        still, quiet = now - self.text_at, now - self.changed_at
        least, most = QUIET_S
        if not self.number and any(g and share >= 1 and "%" in text for g, (share, text) in zip(self.going, self.shares)) \
                and (quiet >= least * self.patience if doing else still >= SIGN_S):     # "Uploading 100%" may not be all
            if line := self._says(FAILED):
                return Sign("failed", line)
            return Sign("done", self._says(DONE) or "100%")
        ended = self.moved and self._at_prompt() and not self.prompt
        if still >= (LINE_S if self.log and not ended else SIGN_S) and (ended or not (self.number or doing)):
            if line := self._says(FAILED):
                return Sign("failed", line)
            if line := self._says(DONE):
                return Sign("done", line)
            if ended or (self.was_busy and self.moved and not self.log and (self.exact or self._fresh())):
                return Sign("done")
            if self.log and self.moved and _ASKS.search(self.lines[-1]):
                return Sign("asks", self.lines[-1])
        label = doing and self.moved and not self._is_new(doing)        # there all along while the rest moved
        if self.number or (doing and not label and not self.log):
            return Sign("stuck", self.number or doing) if quiet >= STUCK_S * self.patience else None
        if self.log and _COMMAND.search(self.lines[-1]):       # it has nothing to say yet, or you're still typing it
            return None
        if doing or self.log:
            least = SLOW_S
        if self.moved and quiet >= min(max(least, 3 * self.longest), most) * self.patience:
            return Sign("stopped")

    def shares_a_line(self, text):
        """Some of what it said last is still in this text, whatever the numbers are now."""
        now = [_shape(" ".join(s.split())) for s in text.splitlines()]
        return any(_times(_shape(s), now) for s in self.lines if s)

    def carry_on(self, now):
        """You said to keep watching: what it says now is no longer news. Something has to move first, and then be quiet
        for longer than before."""
        self._start(now)
        self.kept, self.until = self.until == "done", self.asked
        self.patience *= 3


class Eye:
    """Tells whether a picture changed, leaving out a blinking text cursor."""

    def __init__(self):
        self.first = self.last = None

    def moved(self, picture, again):
        """again() waits a moment and gives another picture, or None."""
        now, before = picture.convert("L"), self.last
        if before is None or before.size != now.size:
            self.last = now
            self.first = self.first or now
            return before is not None
        box = _difference(before, now)
        if not box or (box[2] - box[0] <= 30 and box[3] - box[1] <= 60 and _blinks(before, now, again)):
            return False
        self.last = now
        return True

    @property
    def away(self):
        """It's not what it was at the start."""
        return self.first.size != self.last.size or _difference(self.first, self.last) is not None

    def carry_on(self):
        self.first = self.last


def _blinks(before, now, again):
    """A text cursor is there or not, and changes twice a second or so. A spinner has more than two looks."""
    back = False
    for _ in range(8):
        later = again()
        if later is None or later.size != now.size:
            return False
        later = later.convert("L")
        if not _difference(before, later):
            back = True
        elif _difference(now, later):
            return False
    return back


def _difference(a, b):
    """The box around what differs, or None. Leaves out slight differences in shade and single dots."""
    marked = ImageChops.difference(a, b).point(lambda v: 255 if v > 24 else 0)
    box = marked.getbbox()
    return box if box and marked.crop(box).histogram()[255] >= 4 else None
