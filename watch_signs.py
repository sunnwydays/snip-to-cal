"""Works out, from what a part of the screen says and shows, whether the thing there has finished.

It only sees text and pictures it is handed, so it can be tried on made-up ones.
"""
import re
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher

import emoji_dll  # noqa: F401  (before PIL)
from PIL import ImageChops

SETTLE_S = 8            # nothing moved for this long at the start: wait for a change, not an end
SIGN_S = 6              # "100%" or "Upload complete" has to stay this long to count
WAIT_S = 4              # it was quiet, and something changed: this long to see whether that is only the beginning
LINE_S = 15             # in a terminal that isn't back at its prompt, where more lines can follow
QUIET_S = (20, 180)     # with no other sign, it stopped after 3 times the longest pause so far, within these
SLOW_S = 60             # at least this long for a terminal, which can go quiet halfway
STUCK_S = 900           # "45%" or "Processing" that hasn't moved for this long
STATUS_LEN = 100        # a longer line is a sentence that happens to have "done" in it
FEW = 6                 # up to this many lines, any of them can say how it's going
NEAR = 3                # a line that changes where it is moves up at most this many lines between two looks
WORDY = 18              # this many words that read like sentences are something to read, not how it's going

_FAILED = (r"errors?|err!|fail(?:ed|ures?|ing)|fatal|exception|traceback|aborted|cancell?ed|crashed|denied|rejected|timed out|"
           r"unable to|(?:could|can|did|was)(?: ?not|n['’]?t)|not responding|stopped working|went wrong|interrupted")
_DONE = (r"done|complete|completed|finished|success|successful|successfully|succeeded|ready|passed|uploaded|downloaded|exported|"
         r"imported|installed|built|compiled|published|deployed|rendered|converted|saved|merged|up[- ]to[- ]date|exit(?:ed)? "
         r"(?:with )?code:? 0")
FAILED = re.compile(rf"(?<!\w)(?:{_FAILED})(?!\w)", re.I)
DONE = re.compile(rf"(?<!\w)(?:{_DONE})(?!\w)", re.I)
# "0 errors", "no failures", "errors: 0", and "Error(s)" on its own, which lost its number when it was read
_NONE = re.compile(rf"\b(?:0|no|zero|without(?: any)?)\s+(?:\w+\s+)?(?:{_FAILED})(?!\w)|(?<!\w)(?:{_FAILED})\s*[:=]\s*0\b|"
                   r"^\W*(?:errors|error\(s\)|failures)\W*$", re.I)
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
# A terminal waiting for the next command, and one that was given one. Read off a picture, "PS C:\code grind\app>" can be
# "PS C: grind\app>", and "PS C:\code>" just "PS C:\code", "PS C" or "PS". Git Bash loses the "$" it has on a line of its own.
_ENV = r"^(?:[^<>|]{0,30}\) ?)?"        # "(.venv) "
_PS = _ENV + r"PS (?:[A-Za-z]:|[C-H](?=$|[ \\]))"
_SHELL = (rf"{_PS}(?:\S*|[^<>|]*>)$|^PS$|{_ENV}[A-Z]:\\[^<>|]*>$|^\S+@\S+.*[$#]$|[❯➜λ]$|"       # only a terminal says these
          r"\bgit: ?\([^()]+\)(?: \S{1,2})?$|^(?:\S+ )?\S{1,4}NG[WI]\S*6")     # "sam@LAPTOP MINGW64 ~/code (main)"
PROMPT = re.compile(rf"{_SHELL}|(?:^|[\w~/\])\s])[$#]$|\bpress any key\b", re.I)
_COMMAND = re.compile(rf"{_PS}(?:[^<>|]*(?<![-=])> ?\S|\S* [^<>|]*[^<>|\s]$)|^PS [a-z.](?!:)|{_ENV}[A-Z]:\\[^<>|]*(?<![-=])> ?\S|"
                      r"^\S*[$❯➜λ] \S|^\S+@\S+[^$#]*[#$] \S")
_SMALL = frozenset("""a about after again all also am an and any are as at be because been before being both but by can could did
                   do does each every few for from had has have he her here him his how i if in into is it its just let ll may
                   me might more most must my no not of on once only or other our out over she should since so some still such
                   t than that the their them then there these they this those through to too under until up us ve very was we
                   were what when where which while who will with without would you your""".split())
_ASKS = re.compile(r"[\[(]y(?:es)?(?:/no?)?[\])]\W*$|\b(?:password|passphrase)\b.*:$|\b(?:proceed|continue|overwrite|sure)\b.*\?\W*$", re.I)
_CODEX = re.compile(r"\b(?:Codex|Work locally|Ask for follow[- ]up changes|IDE context)\b", re.I)
_WORKED = re.compile(r"^\W*Worked for(?:\s+\d+\s*[hms]){1,3}\W*$", re.I)


@dataclass
class Sign:
    """Why it's time to tell you."""
    kind: str           # done, failed, asks, stopped, changed or stuck
    words: str = ""     # what it says there, such as "Upload complete" or "45%"


def tidy(text):
    """Text read off a picture, with the usual slips put right: "100%" is read as "1000/0" or "løø%", "C:\\code" as "C: \\code"."""
    text = re.sub(r"\b([A-Za-z]) ?: ?(?=\\)", lambda m: m[1].upper() + ":", text)
    text = re.sub(r"(?<=[\w>.]) ?\\ ?(?=[\w.])", r"\\", text) if re.search(r"\b[A-Z]:\\", text) else text
    text = re.sub(r"(?<!\S)([\doøl]{1,3}?)[0oø]/[0oø](?!\S)", r"\1%", text, flags=re.I)
    text = re.sub(r"(?<!\S)(\d{1,2})/0(?!\S)", r"\1%", text)
    number = lambda m: re.sub("[Il|]", "1", re.sub("[OoøØ@Q]", "0", m[0]))
    return re.sub(r"(?<![^\s(\[,:])[\dOoøØ@QIl|]{1,3}(?= ?%| (?:warn|err|fail|min|sec|pass|of \d))", number, text, flags=re.I)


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
    """The same line, though text read off a picture comes out a little different each time. "a.zip uploading" and
    "a.zip uploaded" are two."""
    if a == b:
        return True
    if abs(len(a) - len(b)) > max(3, len(a) / 10) or re.findall(r"\d+", a) != re.findall(r"\d+", b) \
            or any(bool(p.search(a)) != bool(p.search(b)) for p in (FAILED, DONE)):
        return False
    match = SequenceMatcher(None, a, b)
    return match.real_quick_ratio() >= 0.8 and match.quick_ratio() >= 0.8 and match.ratio() >= 0.8


def _reads(lines):
    """How many words this is, if it reads like sentences: a third of them are small ones. Otherwise 0."""
    words = re.findall(r"[^\W\d_]+", " ".join(lines).lower())
    return len(words) if sum(w in _SMALL for w in words) >= len(words) / 3 else 0


def _writing(lines):
    """The lines that are something to read: a few sentences, wrapped so that one goes on in the next line."""
    kinds = Counter(map(_shape, lines))
    found, part, odd = set(), [], False
    for line, after in zip(lines, [*lines[1:], ""]):
        part.append(line)
        if after[:1].islower():
            odd = False
        elif after and not odd and line[-1] not in ".!?:" and _reads([line]) >= 6:
            odd = True          # a name or a number starts the next line. Twice in a row is a log
        else:
            if _reads(part) >= WORDY and all(kinds[_shape(s)] == 1 for s in part):
                found |= set(part)
            part, odd = [], False
    return found


def _grows(a, b, same=_alike):
    """How many words b adds to a, if it is a with more after it. Typing a command doesn't count."""
    if len(b) <= len(a) or not any(x == y for x, y in zip(a.split()[:3], b.split())) or _COMMAND.search(b):
        return 0
    return len(re.findall(r"[^\W\d_]{2,}", b[len(a):])) if same(a, b[:len(a)]) else 0


def _set_apart(lines):
    """What only one of these lines has, a word or its shape: which line that is."""
    has = [{*line.split(), (_shape(line),)} for line in lines]
    times = Counter(key for keys in has for key in keys)
    return {key: i for i, keys in enumerate(has) for key in keys if times[key] == 1}


class Judge:
    """Feed it each look at a spot. It answers with a Sign once there is something to tell.

    until: "done", or "changes" to be told at the first change. log: text that grows at the bottom, as in a terminal.
    exact: False for text read off a picture. Words come out right, but a number is often missing.
    """

    def __init__(self, until="done", log=False, exact=True):
        self.asked = self.until = until
        self.log, self.exact = log, exact
        self.same = str.__eq__ if exact else _alike
        self.patience = 1       # goes up each time you say to keep watching
        self.kept = False       # you did, though it looked done
        self.lines = None
        self.writing = set()    # the lines that are something to read
        self.prompt = False     # a terminal that has been waiting for a command since you asked
        self.codex = False

    def _start(self, now):
        self.started = self.changed_at = self.text_at = now
        self.longest, self.moved, self.restless, self.apart = 0, False, False, 0
        self.shares, self.going, self.kinds, self.was_busy = [], set(), [], False      # going: the kinds of numbers that move
        self.moving = set()     # lines that change where they are, such as "a.zip 45%"
        self.growth, self.prose = 0, False      # writing that grows by some words at a time, such as a chat reply
        self.known = {s: 0 for s in self.lines}         # what it said when you asked, until that is gone
        self.first = list(self.lines)
        self.prompt = self._at_prompt()

    # ------------------------------------------------------------ what it says

    def _at_prompt(self):
        return bool(self.lines and PROMPT.search(self.lines[-1]))

    def _at_command(self):
        """A command that has nothing to say yet, or that you're still typing."""
        return bool(self.log and self.lines and _COMMAND.search(self.lines[-1]))

    def _live(self):
        """The lines that say how it's going: all of a short text, else the last ones, and those that change in place."""
        last = 0 if self.prose else 1 if self.log else 3 if len(self.lines) > FEW else FEW
        lists = set() if self.log else self._lists()        # "a1.zip 45%", "a2.zip 12%": all of them count
        lines = {}
        for i, s in enumerate(self.lines):
            beside = self._kind(s) in lists
            if i >= len(self.lines) - last or s in self.moving or beside:
                lines[i if beside else _shape(s)] = s       # of "10%", "20%", "30%" under each other, the last
        return list(lines.values())

    def _kind(self, line):
        """What sort of number the line has: the same for "b1.zip 45%" and "b2.zip 12%". None without one."""
        if not _shares(line):
            return None
        shape = _shape(line)
        kind = next((k for k in self.kinds if self.same(k, shape)), None)       # names are read a little differently
        if kind is None:
            self.kinds = [*self.kinds[-50:], shape]
        return kind or shape

    def _lists(self):
        """The kinds of numbers that change where they are."""
        return {self._kind(s) for s in self.moving} - {None}

    def _numbers(self, line):
        """Each number in the line: how far along, how it is written, and its kind."""
        return [(share, text, (self._kind(line), i)) for i, (share, text) in enumerate(_shares(line))]

    def _read(self, text, now):
        old, self.lines = self.lines, [s for s in (" ".join(s.split()) for s in text.splitlines()) if s][-80:]
        lines = self.lines
        if not self.exact and not self.codex and not self.log:
            cues = {s.lower() for s in _CODEX.findall(text)}
            self.codex = len(cues) >= 2 or any(_WORKED.match(s) for s in lines)
        self.writing = _writing(lines)
        self.log = self.log or any(_COMMAND.search(s) for s in lines) or bool(lines and re.search(_SHELL, lines[-1], re.I))
        if old is None:
            self._start(now)
        elif lines != old:
            self.text_at = now
            self._follow(old, lines)
            if not self._at_prompt():
                self.prompt = False
            here = set(lines)
            self.known = {s: gone for s, gone in ((s, 0 if s in here or self._times(s, lines) else gone + 1)
                                                  for s, gone in self.known.items()) if gone < 2}
        # Beside the ones that move, "b2.zip 0%" has yet to start, but "b2.zip 12%" had stopped before you asked.
        lists = self._lists()
        shares = [share for line in self._live() for share in self._numbers(line)
                  if line in self.moving or share[0] in (0, 1) or share[2][0] not in lists]
        if len(shares) == len(self.shares):
            self.going |= {b[2] for a, b in zip(self.shares, shares) if a[0] != b[0] or a[2] in self.going}
        self.shares = shares

    def _follow(self, old, lines):
        """What became of each line since the last look: is this a log, which lines change where they are, and is it
        writing that grows?"""
        was, now = set(old), set(lines)
        gone, fresh = [i for i, a in enumerate(old) if a not in now], [i for i, b in enumerate(lines) if b not in was]
        same = {(i, j) for i in gone for j in fresh if self.same(old[i], lines[j])}     # read a little differently
        up = sum(a in lines[:i] or any(k == i and j < i for k, j in same) for i, a in enumerate(old))
        still = sum(a == b or (i, i) in same for i, (a, b) in enumerate(zip(old, lines)))
        if len(lines) > FEW and len(old) > 1 and (
                up >= 0.5 * len(old) or (len(lines) > len(old) and still >= 0.6 * (len(old) - 1))):
            self.log = True         # lines moved up, or more came below

        gone, fresh = [i for i in gone if i not in {i for i, _ in same}], [j for j in fresh if j not in {j for _, j in same}]
        # A new version of a line that is gone: close to where that was, and only these two have some word or shape. In a
        # log that runs on there are none, bar the odd one by chance.
        one, other = _set_apart(old), _set_apart(lines)
        pairs = {(one[key], other[key]) for key in one.keys() & other.keys() if abs(one[key] - other[key]) <= NEAR}
        if len(lines) == len(old) and len(gone) <= 2:
            pairs |= {(i, i) for i in gone}
        pairs = [(i, j) for i, j in pairs if i in gone and j in fresh and not _grows(old[i], lines[j], self.same) and (
            old[i].split()[0] == lines[j].split()[0] or SequenceMatcher(None, old[i], lines[j]).ratio() >= 0.5)]
        changed = {j for _, j in pairs} if 2 * len(pairs) >= len(fresh) else set()
        self.moving = {lines[j] for j in changed | {j for i, j in same if old[i] in self.moving}} | (self.moving & now)

        added = max((_grows(old[i], lines[j], self.same) for i in gone for j in fresh), default=0)
        if added and _reads(lines) >= WORDY:
            self.growth = 6
        elif added >= 3:
            self.growth = min(6, self.growth + 2)
        elif set(fresh) - changed:
            self.growth = max(0, self.growth - 1)
        self.prose = self.growth >= 4 or (self.prose and self.growth > 0)

    def _times(self, line, lines):
        return sum(self.same(line, s) for s in lines)

    def _is_new(self, line):
        """It wasn't there when you asked, or is there once more."""
        return self._times(line, self.lines) > self._times(line, [s for s in self.first if s in self.known])

    def _says(self, pattern):
        """A new short line with one of these words. In writing they mean nothing."""
        if self.prose:
            return None
        for i in reversed(range(max(0, len(self.lines) - 4) if self.log else 0, len(self.lines))):
            line = self.lines[i]
            if len(line) > STATUS_LEN or line in self.writing or not pattern.search(line) or \
                    (self.log and _COMMAND.search(line)):       # "git commit -m 'Fix the failed build'"
                continue
            whole = f"{self.lines[i - 1]} {line}" if i and line[0].islower() else line      # "we'll tell you when", "it's done"
            if pattern.search(_NOT_YET.sub(" ", _NONE.sub(" ", whole))) and self._is_new(line):
                return line

    def _news(self):
        """A new line that says how it ended."""
        for kind, pattern in (("failed", FAILED), ("done", DONE)):
            if line := self._says(pattern):
                return Sign(kind, line)

    def _beside(self, line):
        """It is one of several, and another one has changed: "b.zip uploading", now that a.zip is uploaded."""
        words = {m[0].lower() for m in BUSY.finditer(line)}
        return any(words & {m[0].lower() for m in BUSY.finditer(s)} and not self._times(s, self.lines) for s in self.first)

    def _last_word(self, line):
        """It stands below everything that was going on in a log, and isn't about one of several, such as "a1b2: Pull complete"."""
        below = self.lines[len(self.lines) - self.lines[::-1].index(line):]
        return self.log and line not in self.moving and not any(
            self._busy(s) or any(kind in self.going and share < 1 for share, _, kind in self._numbers(s)) for s in below)

    def _busy(self, line):
        """It says that something is going on."""
        if DONE.search(_NOT_YET.sub(" ", line)):
            return False
        if line in self.writing:        # "We're building your project", but not "you can start by building"
            return bool(line[0].isupper() and BUSY.search(" ".join(line.split()[:3])))
        return bool(BUSY.search(line) or _NOT_YET.search(line) or (line in self.moving and _DOING.search(line)))

    @property
    def number(self):
        """The number that has been moving and isn't there yet, such as "45%", or one of its kind that has yet to start."""
        return next((text for share, text, kind in self.shares if kind in self.going and share < 1), None)

    @property
    def doing(self):
        """A line such as "Uploading holiday.mp4" or "Almost done"."""
        return next(filter(self._busy, self._live()), None)

    @property
    def progress(self):
        """What to show while waiting: "45%", or "" if there is no number."""
        return next((text for share, text, _ in self.shares if share < 1 and "%" in text), None) or self.number or ""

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
        if self.asked == "done" and self.codex:
            # The reply and the user's draft can both say "failed" or "done". Only a new turn summary counts.
            self.until = "done"
            if now - self.text_at >= SIGN_S and any(_WORKED.match(s) and self._is_new(s) for s in self.lines):
                return Sign("done")
            if self.moved and not doing and now - self.changed_at >= SLOW_S * self.patience:
                return Sign("stopped")
            return None
        if not (settling or self.moved or self.kept or doing or self.progress or self.log):
            self.until = "changes"
        elif self.asked == "done" and (self.number or self.prose or self._at_command()):
            self.until = "done"         # you asked before it began
        if self.until == "done":
            return self._end(now, doing)
        if away or (self.exact and text is not None):
            return self._change(now, away)
        self.apart = 0

    def _fresh(self):
        """What it says now and didn't at the start."""
        return [s for s in self.lines if not self._times(s, self.first) and (self.exact or re.search(r"[^\W\d_]{3}", s))]

    def _change(self, now, away):
        fresh = self._fresh()
        self.apart = self.apart + 1 if fresh or (self.exact and self.lines != self.first) or (away and not self.restless) else 0
        # Not just for a moment. If you asked for the end, see first whether it goes on from here.
        if self.apart >= 2 and (self.asked == "changes" or now - self.changed_at >= WAIT_S or self.apart >= 6):
            return Sign("changed", next((s for s in reversed(fresh) if len(s) <= STATUS_LEN), ""))

    def _end(self, now, doing):
        still, quiet = now - self.text_at, now - self.changed_at
        least, most = QUIET_S
        label = bool(doing) and self.moved and not self._is_new(doing)      # there all along while the rest moved
        calm, busy = quiet >= least * self.patience, self.number or doing or self.prose
        ended = self.moved and self._at_prompt() and not self.prompt
        news = self._news() if still >= SIGN_S else None
        if not self.number and any(kind in self.going and share >= 1 and "%" in text for share, text, kind in self.shares) \
                and (calm if doing else still >= SIGN_S):       # "Uploading 100%" may not be all
            return news or Sign("done", "100%")
        if still >= (LINE_S if self.log and not ended else SIGN_S):
            if news and (ended or not busy or self._last_word(news.words) or (
                    not self.number and quiet >= (least if label else SLOW_S) * self.patience and not self._beside(doing))):
                return news
            gone = self.was_busy and self.moved and not (busy or self.log)      # what it said about going on
            if ended or (gone and (self.exact or (quiet >= min(1.5 * self.longest, SLOW_S) and self._fresh()))):
                return Sign("done")         # off a picture it may only have been misread, so see whether it moves again
            if self.log and self.lines and self.moved and not (self.number or doing) and _ASKS.search(self.lines[-1]):
                return Sign("asks", self.lines[-1])
        if (self.number and (not self.log or self.number in "".join(self.lines[-1:]))) or (doing and not label and not self.log):
            return Sign("stuck", self.number or doing) if quiet >= STUCK_S * self.patience else None
        if self._at_command() and not (self.changed_at > self.text_at and quiet >= STUCK_S * self.patience):
            return None         # if more came that can't be read, such as "$", this may be over
        if doing or (self.log and not self.prose):
            least = SLOW_S
        if self.moved and quiet >= min(max(least, 3 * self.longest), most) * self.patience:
            return Sign("stopped")

    def shares_a_line(self, text):
        """Some of what it said last is still in this text, whatever the numbers are now."""
        now = [_shape(" ".join(s.split())) for s in text.splitlines()]
        return any(_alike(_shape(s), line) for s in self.lines for line in now)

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
