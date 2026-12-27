"""Shared background jobs and notification cards for printer.py and fixes.py."""
import re
from dataclasses import dataclass

import windows
from actions import Result

OVER, GONE = "only open it", "nothing"
running = []


@dataclass
class News:
    """What to tell you."""
    title: str
    line: str = ""
    good: bool = True
    final: bool = True      # a paused print can still send another update
    then: str = OVER
    picture: object = None
    buttons: list = None    # optional [(label, fn)] replacing the default popup buttons
    more: list = None       # the ones you need less, behind "•••"
    aside: tuple = None     # (small text under the line, what a click on either does)
    warn: str = ""          # something to know before you press a button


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
    # The corner card is the answer. Keep job names out of the log.
    return Result(f"Waiting for {names}", [found[0].goal], seconds=3, changed=CHANGED, undo=undo, shows_itself=True,
                  reminder=found[0].id, logged=f"Watching a {type(found[0]).__name__}")


def stop_watching(what=None):
    """Stop waiting for one of them, or for everything."""
    if not running:
        return Result("I’m not waiting for anything", ok=False)
    word = windows._plain(what or "")
    found = [w for w in running if any(word in name or name in word for name in (windows._plain(w.name), w.also) if name)]
    if word and not found:  # A request about a retired watch must never cancel an unrelated fix.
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


_STOP = re.compile(r"(?:stop|quit|cancel) (?:watching|waiting)(?: (?:for|on))?(?: (?P<what>.+))?|"
                   r"never ?mind (?:watching|waiting)(?: (?:for|on))?(?: (?P<which>.+))?")
_WHAT = re.compile(r"(?:show me )?what(?: are you|(?: a|['’])re you|['’]?re you| you(?:['’]| a)re) (?:waiting for|watching)(?: right now| now)?")


def phrase(text):
    """(tool, input) for the usual ways to ask for this, else None."""
    if not running:
        return None
    words = " ".join(re.sub(r"[.,!?]+(?=\s|$)", " ", text.lower()).split())
    words = re.sub(r"^(?:(?:hey|ok|okay|so|please|jarvis|can you|could you) )+|(?: please| thanks| thank you)+$", "", words)
    if m := _STOP.fullmatch(words):
        what = m["what"] or m["which"]
        return "stop_watching", {"what": None if what in ("this", "that", "it", "everything", "for me") else what}
    return ("show_watches", {}) if _WHAT.fullmatch(words) else None
