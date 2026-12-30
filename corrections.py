"""What the user meant when a request went wrong: saved pairs in corrections.json, and the words.txt list.

A pair is {said, did, wanted}. did and wanted are lists of [tool, input]. One that retries.py saved by itself also has
auto, its id: it only counts for exactly those words, and Haiku never sees it as an example.
"""
import json
import os
import re
import threading
import time
from pathlib import Path

import actions

ROOT = Path(__file__).resolve().parent
FILE = ROOT / "corrections.json"
WORDS_FILE = ROOT / "words.txt"
EXAMPLES = 30           # latest pairs shown to Haiku
_lock = threading.RLock()       # held from reading the file to writing it, as requests run on their own threads

# "no, I meant ..." corrects the request before it
MEANT = re.compile(r"^\s*(?:(?:no|nope|not that)\b[\s,.!;:\-–—]+i\s+(?:meant|mean|said)\b|i\s+meant\b(?!\s+to\s))"
                   r"[\s,:;.\-–—]*", re.I)
# Words that point at one particular day, which "today" or "tomorrow" in a saved call may have stood for
DATED = re.compile(r"\d|\b(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day|january|february|march|april|june|july|august|"
                   r"september|october|november|december|next|last|weekend|yesterday)\b", re.I)
# Text inputs that only ever name something fixed. Any other text in a call, for new tools too, keeps it from
# being replayed.
NAMES = {("open_app", "name"), ("close_app", "name"), ("read_notes", "category"), ("list_windows", "app"), ("open_bookmark", "name"), ("open_maps", "place"),
         ("open_maps", "origin"), ("open_maps", "mode"),
         ("close_tabs", "match"), ("open_project", "name"), ("run_git", "project"),
         ("open_terminal", "project"), ("pin_window", "name"),
         ("set_audio_device", "name"), ("app_volume", "app"), ("control_media", "app"),
         ("stop_watching", "what")}


def is_correction(text):
    return bool(MEANT.match(text))


def without_meant(text):
    """The words after "no, I meant"."""
    return MEANT.sub("", text).strip() or text


def _norm(text):
    return " ".join(re.findall(r"[\w'-]+", text.casefold().replace("’", "'")))


def _read():
    """The saved pairs; None if the file is there but can't be read, so it is never written over."""
    try:
        pairs = json.loads(FILE.read_text(encoding="utf-8-sig"))
        return [p for p in pairs if isinstance(p, dict) and p.get("said") and p.get("wanted")]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, TypeError):
        return None


def pairs():
    return _read() or []


def _write(rows):
    """Replace the file in one go, so a crash can't leave half of it."""
    new = FILE.with_name(FILE.name + ".tmp")
    try:
        new.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        for left in (3, 2, 1, 0):
            try:
                os.replace(new, FILE)
                return
            except PermissionError:     # something is reading it, usually only for a moment
                if not left:
                    raise
                time.sleep(0.02)
    finally:
        new.unlink(missing_ok=True)


def add(pair):
    """Save a pair, replacing one for the same words. False if the file can't be read."""
    with _lock:
        rows = _read()
        if rows is None:
            return False
        _write([p for p in rows if _norm(p["said"]) != _norm(pair["said"])] + [pair])
        return True


def add_auto(pair, replacing=False):
    """Save a pair that has an auto id. False if these words already have a pair, or with replacing, if they no longer
    have the one with this id."""
    with _lock:
        rows = _read()
        if rows is None:
            return False
        there = [p.get("auto") for p in rows if _norm(p["said"]) == _norm(pair["said"])]
        if there != ([pair["auto"]] if replacing else []):
            return False
        _write([p for p in rows if p.get("auto") != pair["auto"]] + [pair])
        return True


def forget_auto(auto):
    """Drop only the pair with this id. False if the file can't be read."""
    with _lock:
        rows = _read()
        if rows is None:
            return False
        kept = [p for p in rows if p.get("auto") != auto]
        if len(kept) < len(rows):
            _write(kept)
        return True


def forget(said):
    """Drop the pair for these words, or for the app they name ("open chrome" and "chrome")."""
    with _lock:
        rows = _read()
        if not rows:
            return
        phrase = actions.app_phrase(said)
        kept = [p for p in rows if _norm(p["said"]) != _norm(said) and actions.app_phrase(p["said"]) != phrase]
        if len(kept) < len(rows):
            _write(kept)


def _fixed(tool, key, value, said):
    """True if this input means the same every time these words are said."""
    if value is None or value == "" or value == [] or isinstance(value, (bool, int, float)) \
            or value in (actions.CLIPBOARD, actions.SCREEN):    # whatever is copied or on screen at the time
        return True
    if (tool, key) == ("read_schedule", "date"):
        return value in ("today", "tomorrow") and not DATED.search(said)
    return (tool, key) in NAMES or (tool, key) in ENUMS


ENUMS = set()           # (tool, input) limited to set choices; router fills it from the tool list


def lasting(said, calls):
    """Whether these calls mean the same every time these words are said."""
    return all(_fixed(tool, k, v, said) for tool, args in calls for k, v in args.items())


def replay(text, auto=None):
    """The saved calls if these words were corrected before and nothing in the calls can go stale, else None.
    auto: only pairs that were saved by themselves (True), or only the others (False)."""
    words = _norm(text)
    for p in reversed(pairs()):
        if _norm(p["said"]) == words and auto in (None, "auto" in p):
            return [(tool, dict(args)) for tool, args in p["wanted"]] if lasting(p["said"], p["wanted"]) else None
    return None


def describe(calls):
    """Calls in short: "search web: ramen". Works for any tool."""
    parts = []
    for tool, args in calls:
        values = [", ".join(map(str, v)) if isinstance(v, list) else str(v)
                  for k, v in args.items() if v not in (None, "", [], False, True) and k != "image"]
        parts.append(tool.replace("_", " ") + (": " + " · ".join(values) if values else ""))
    return "; ".join(parts) or "nothing"


def _calls(calls):
    return " + ".join(f"{tool} {json.dumps(args, ensure_ascii=False)}" for tool, args in calls)


def words():
    try:
        lines = WORDS_FILE.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, ValueError):
        return []
    return [w.strip() for w in lines if w.strip() and not w.startswith("#")]


def prompt(examples=True, allowed=None):
    """What Haiku is told about the user's own words. allowed filters examples to active tools."""
    out = ""
    if words():
        out += ("\n\nThe user's course codes and names. Dictation often mishears them, so use these spellings: "
                + ", ".join(words()))
    saved = [p for p in pairs() if "auto" not in p] if examples else []
    if allowed is not None:
        saved = [p for p in saved if all(tool in allowed for tool, _ in p["wanted"])]
    saved = saved[-EXAMPLES:]
    if saved:
        out += ("\n\nThe user corrected these before. Do the same for similar words; dates and text in them "
                "belong to that time:\n" + "\n".join(f'- "{p["said"]}" -> {_calls(p["wanted"])}' for p in saved))
    return out


def chain(row):
    """What is being corrected, from the log row of the wrong result. Earlier failed tries are kept."""
    fix = row.get("fix")
    tried = (fix["tried"] if fix else []) + [{"words": row["text"], "calls": row.get("calls", [])}]
    return {"said": fix["said"] if fix else row["text"], "tried": tried}


def question(fix, words):
    """The message Haiku gets for a correction."""
    lines = ["This may correct an earlier request.", f'First said: "{fix["said"]}"',
             f"What was done: {_calls(fix['tried'][0]['calls']) or 'nothing'}"]
    for t in fix["tried"][1:]:
        lines += [f'Then said: "{t["words"]}"', f"Done, also wrong: {_calls(t['calls']) or 'nothing'}"]
    lines += [f'Now says: "{words}"',
              "If the new words say or reword what the first request meant, call the tool that does that. "
              "If they are a separate request that has nothing to do with it, call only new_request."]
    return "\n".join(lines)
