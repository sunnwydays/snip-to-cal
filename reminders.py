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


def upcoming(now=None):
    """[(reminder, when)] for those not yet due, soonest first. when is a timer's time left, "4:59", or a
    reminder's time, "3:00 PM"."""
    now = now or dt.datetime.now()
    found = []
    for r in pending():
        left = math.ceil((dt.datetime.fromisoformat(r["due"]) - now).total_seconds())
        if left <= 0:
            continue
        hours, minutes, seconds = left // 3600, left // 60 % 60, left % 60
        clock = f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"
        found.append((r, clock if r.get("timer") else time_text(r["due"])))
    return found


def progress(r, now=None):
    """(when a timer rings, the percent of it gone by, or None for one saved without its start)."""
    now = now or dt.datetime.now()
    due = dt.datetime.fromisoformat(r["due"])
    percent = None
    if "set" in r:
        start = dt.datetime.fromisoformat(r["set"])
        whole = (due - start).total_seconds()
        if whole > 0:
            percent = max(0, min(100, int(100 * (now - start).total_seconds() / whole)))
    return time_text(due), percent


def soon(r, now=None):
    """Whether it belongs in the corner: today, or within 12 hours. Later ones only show on the tray icon and bar."""
    now = now or dt.datetime.now()
    due = dt.datetime.fromisoformat(r["due"])
    return bool(r.get("timer")) or due.date() == now.date() or due - now <= dt.timedelta(hours=12)


def due(now=None):
    now = (now or dt.datetime.now()).isoformat(timespec="seconds")
    return [r for r in pending() if r["due"] <= now]


def add(text, when, timer=False):
    reminder = {"id": uuid.uuid4().hex[:8], "text": text, "due": when.isoformat(timespec="seconds")}
    if timer:
        reminder["timer"] = True
        reminder["set"] = dt.datetime.now().isoformat(timespec="seconds")      # for its progress bar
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
        now = dt.datetime.now().isoformat(timespec="seconds")
        _write([{**r, "due": when, **({"set": now} if "set" in r else {})} if r["id"] == rid else r for r in _read()])


def time_text(when):
    """"5:00 PM", with the day if it isn't today."""
    when = dt.datetime.fromisoformat(when) if isinstance(when, str) else when
    text = when.strftime("%I:%M %p").lstrip("0")
    return text if when.date() == dt.date.today() else f"{when:%a %b} {when.day}, {text}"
