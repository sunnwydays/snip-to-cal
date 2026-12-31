"""Words dictation gets wrong: swaps learned from Edit prompt, kept in mishearings.json.

A swap is {id, heard, written, count, state}. state is waiting (seen once), saved (applied to dictated text) or
rejected (you undid it, so it isn't learned again). Only dictated text is ever changed.
"""
import json
import os
import re
import time
import uuid
from difflib import SequenceMatcher
from pathlib import Path

import corrections

FILE = Path(__file__).resolve().parent / "mishearings.json"
WORD = re.compile(r"\w(?:[\w'’.+#-]*[\w+#])?")
MOST_WORDS, MOST_CHARS = 3, 40
ALIKE = 0.4             # most letters that may differ, as a share of the longer side
TIMES = 2               # edits it takes to save a swap that isn't saved at once
# A change between only these is a change of mind, however alike they look
EVERYDAY = set("""
a about after again all also am an and any app apps are around as at back be been before best big but by call can
change check close could day did do does done down each east end every file files find first folder for from get
give go going good got had has have he her here hers him his hour hours how i if in into is it its just last late
later left less like list little look lot make many may me mine minute minutes month months more most much my near
new next no north not note notes now of off old on one ones only open or other our out over past pause play please
put remind right run same say search second seconds see send set she show so some south start stop tab tabs tell
dos lock mute unlock unmute
than that the their them then there these they thing this those time timer to today tomorrow tonight too turn two
under up us use very volume want was way we week weekend weeks well were west what when where which who why will
window windows with without would year years yes yesterday yet you your

monday tuesday wednesday thursday friday saturday sunday mon tue tues wed thu thur thurs fri sat sun
january february march april june july august september october november december jan feb mar apr jun jul aug sep
sept oct nov dec morning afternoon evening noon midnight am pm

zero three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen
nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million half quarter third fourth
fifth percent
""".split())


def _tokens(text):
    """[(word without capitals, start, end)]"""
    return [(m[0].casefold().replace("’", "'"), m.start(), m.end()) for m in WORD.finditer(text)]


def _words(text):
    return tuple(w for w, _, _ in _tokens(text))


def changed(before, after):
    """(old, new) if exactly one stretch of words was replaced and another word stayed, else None."""
    a, b = _tokens(before), _tokens(after)
    ops = SequenceMatcher(None, [t[0] for t in a], [t[0] for t in b], autojunk=False).get_opcodes()
    edits = [op for op in ops if op[0] != "equal"]
    if len(edits) != 1 or edits[0][0] != "replace" or len(ops) == 1:
        return None
    _, i, j, k, l = edits[0]
    return before[a[i][1]:a[j - 1][2]], after[b[k][1]:b[l - 1][2]]


def _distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (x != y))
    return row[-1]


def _everyday(words):
    return all(w in EVERYDAY or w.replace("-", "") in EVERYDAY or w.replace(".", "").isdigit()
               or all(part in EVERYDAY for part in w.split("-")) for w in words)


def judge(old, new, known, listed):
    """"now" to save this swap at once, "later" to wait for it to happen again, or None. known and listed are sets of
    word tuples: every name there is, and the ones in words.txt."""
    a, b = _words(old), _words(new)
    if not all(1 <= len(side) <= MOST_WORDS for side in (a, b)) or max(len(old), len(new)) > MOST_CHARS:
        return None
    if re.findall(r"\d+", old) != re.findall(r"\d+", new) and b not in listed:
        return None
    if _everyday(a) or _everyday(b) or a in known:
        return None
    x, y = ("".join(c for c in " ".join(side) if c.isalnum()) for side in (a, b))
    if _distance(x, y) > ALIKE * max(len(x), len(y)):
        return None
    return "now" if b in known and (len(a) > 1 or any(c.isdigit() for c in old)) else "later"


def known_names():
    """(every name there is, the ones in words.txt), as sets of word tuples. Slow the first time."""
    import actions
    import agents
    listed = {_words(w) for w in corrections.words()}
    names = [*actions.AI_TOOLS.values()]
    for more in (lambda: [n for n, _ in actions.apps()], lambda: [p.name for p in agents.project_folders()]):
        try:
            names += more()
        except Exception:       # one list failing leaves the others
            pass
    found = set(listed)
    for name in names:
        name = re.sub(r" \d+(?:\.\d+)+$", "", name)        # "Blender 5.3" is also "Blender"
        found |= {_words(name), _words(re.sub(r"[-_]", " ", name))}
    return found, listed


# ---- the file

def _read():
    """The swaps; None if the file is there but can't be read, so it is never written over."""
    try:
        rows = json.loads(FILE.read_text(encoding="utf-8-sig"))
        return [r for r in rows if isinstance(r, dict) and isinstance(r.get("heard"), str)
                and isinstance(r.get("written"), str) and _words(r["heard"]) and _words(r["written"])]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, TypeError):
        return None


def _write(rows):
    """Replace the file in one go, so a crash can't leave half of it. False if it couldn't be."""
    new = FILE.with_name(FILE.name + ".tmp")
    try:
        new.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        for left in (3, 2, 1, 0):
            try:
                os.replace(new, FILE)
                return True
            except PermissionError:     # something is reading it, usually only for a moment
                if not left:
                    return False
                time.sleep(0.02)
    except OSError:
        return False
    finally:
        try:
            new.unlink(missing_ok=True)
        except OSError:
            pass


class Swaps:
    """The swaps, kept in memory so applying them never waits for the disk. Use it from one thread."""

    def __init__(self):
        self._keep(_read() or [])

    def _keep(self, rows):
        self.saved = sorted(((_words(r["heard"]), r["written"]) for r in rows if r.get("state") == "saved"),
                            key=lambda s: (len(s[0]), len(" ".join(s[0]))), reverse=True)

    def apply(self, text):
        """The text with every saved swap made. Only whole words match, and a replacement isn't scanned again."""
        if not self.saved:
            return text
        tokens = _tokens(text)
        out, done, i = [], 0, 0
        while i < len(tokens):
            for heard, written in self.saved:
                span = tokens[i:i + len(heard)]
                if tuple(t[0] for t in span) == heard \
                        and all(not text[x[2]:y[1]].strip() for x, y in zip(span, span[1:])):
                    out += [text[done:span[0][1]], written]
                    done, i = span[-1][2], i + len(heard)
                    break
            else:
                i += 1
        return "".join(out) + text[done:]

    def learn(self, before, after, known, listed):
        """Take in one edit. The swap if it has just been saved, else None."""
        swap = changed(before, after)
        rows = _read()
        if not swap or rows is None:
            return None
        old, new = swap
        a, b = _words(old), _words(new)
        # editing it back takes the swap away
        back = [r for r in rows if r.get("state") != "rejected" and (_words(r["written"]), _words(r["heard"])) == (a, b)]
        if back:
            rows = [r for r in rows if r not in back]
            if _write(rows):
                self._keep(rows)
            return None
        how = judge(old, new, known, listed)
        if not how:
            return None
        row = next((r for r in rows if (_words(r["heard"]), _words(r["written"])) == (a, b)), None)
        if row and row.get("state") != "waiting":
            return None
        if not row:
            row = {"id": uuid.uuid4().hex, "heard": old, "written": new, "count": 0, "state": "waiting"}
            rows.append(row)
        row["count"] = row.get("count", 0) + 1
        if how == "now" or row["count"] >= TIMES:
            row["state"] = "saved"
            # one swap per misheard word
            rows = [r for r in rows if r is row or r.get("state") == "rejected" or _words(r["heard"]) != a]
        if not _write(rows):
            return None
        self._keep(rows)
        return dict(row) if row["state"] == "saved" else None

    def undo(self, swap):
        """Stop making this swap and never learn it again. False if the file couldn't be changed."""
        rows = _read()
        if rows is None:
            return False
        for r in rows:
            if r.get("id") == swap["id"]:
                r["state"] = "rejected"
        if not _write(rows):
            return False
        self._keep(rows)
        return True
