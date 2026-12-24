"""Popup reminders for later today, saved in reminders.json so they survive a restart. bar.py shows them.

A reminder is {id, text, due}, and timer: true for a timer, which counts down on screen. It stays until dismissed or cancelled; snoozing moves due.
"""
import datetime as dt
import json
import math
import os
import threading
import uuid
from pathlib import Path

FILE = Path(__file__).resolve().parent / "reminders.json"
SNOOZE_MIN = 10
LATE_S = 90             # shown this long after it was due, it is marked late
_lock = threading.Lock()    # requests run on their own threads


def _read():
    """The saved reminders. Raises if the file is there but can't be read, so it is never written over."""
    try:
        rows = json.loads(FILE.read_text(encoding="utf-8-sig"))
        for r in rows:
            dt.datetime.fromisoformat(r["due"]), r["id"], r["text"]
        return rows
    except FileNotFoundError:
        return []
    except (OSError, ValueError, TypeError, KeyError) as e:
        raise RuntimeError(f"{FILE.name} can't be read: {e}")


def _write(rows):
    temp = FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, FILE)      # never half written


def pending():
    """Soonest first."""
    with _lock:
        return sorted(_read(), key=lambda r: r["due"])


def running(now=None):
    """[(timer, time left as "4:59")] for the timers still counting down, soonest first."""
    now = now or dt.datetime.now()
    found = []
    for r in pending():
        left = math.ceil((dt.datetime.fromisoformat(r["due"]) - now).total_seconds())
        if r.get("timer") and left > 0:
            hours, minutes, seconds = left // 3600, left // 60 % 60, left % 60
            found.append((r, f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"))
    return found


def due(now=None):
    now = (now or dt.datetime.now()).isoformat(timespec="seconds")
    return [r for r in pending() if r["due"] <= now]


def add(text, when, timer=False):
    reminder = {"id": uuid.uuid4().hex[:8], "text": text, "due": when.isoformat(timespec="seconds")}
    if timer:
        reminder["timer"] = True
    with _lock:
        _write(_read() + [reminder])
    return reminder


def cancel(rid):
    """Remove it. False if it was already gone."""
    with _lock:
        rows = _read()
        kept = [r for r in rows if r["id"] != rid]
        if len(kept) < len(rows):
            _write(kept)
        return len(kept) < len(rows)


def snooze(rid, minutes=SNOOZE_MIN):
    when = (dt.datetime.now() + dt.timedelta(minutes=minutes)).isoformat(timespec="seconds")
    with _lock:
        _write([{**r, "due": when} if r["id"] == rid else r for r in _read()])


def time_text(when):
    """"5:00 PM", with the day if it isn't today."""
    when = dt.datetime.fromisoformat(when) if isinstance(when, str) else when
    text = when.strftime("%I:%M %p").lstrip("0")
    return text if when.date() == dt.date.today() else f"{when:%a %b} {when.day}, {text}"
