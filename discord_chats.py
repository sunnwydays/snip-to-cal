"""Send Discord messages from the bar, through the plugin discord_link.py talks to.

Names are matched here, on this PC. A message goes to the exact chat the popup named, once, and what it says is never
logged, saved or repeated by "again".
"""
import difflib
import json
import re
import threading
from pathlib import Path

import discord_link
from actions import Result
from discord_link import Failed, Lost, Offline

FILE = Path(__file__).resolve().parent / "discord_names.json"    # your short names: {"lab": a channel's link or a username}
SEND_S = 5          # how long the popup waits for Cancel
LONGEST = 2000      # characters Discord takes without Nitro
MAX_WORDS = 5       # in a name
MAX_CHOICES = 5
CLOSE = 0.75        # how alike a name must look to be asked about, 1 being the same

NOT_PEOPLE = r"(?!(?:me|us|claude|codex|gemini|muse|arlo|haiku|jarvis)\b)"
PLEASE = r"(?:please\s+|can you\s+|could you\s+)?(?:on discord,?\s+)?"
KIND = r"(?:discord\s+)?(?:message|dm|text)"
SEND = [re.compile(rf"\s*{PLEASE}send\s+{NOT_PEOPLE}(?P<name>\S+(?:\s+\S+){{0,4}}?)\s+an?\s+{KIND}\b"
                   r"(?P<text>.+)", re.I | re.S),       # send Alex a message saying hi
        re.compile(rf"\s*{PLEASE}(?:send|write)\s+an?\s+{KIND}\s+to\s+{NOT_PEOPLE}(?P<rest>.+)", re.I | re.S),
        re.compile(rf"\s*{PLEASE}(?:tell|message|dm|text)\s+{NOT_PEOPLE}(?P<rest>.+)", re.I | re.S)]
# What joins the name and the message. "that" only where it can't be part of the message ("that was fun")
GAP = r"(?:\s|[,.:;!?–—-]+(?=\s))*"       # punctuation counts only before a space, so ":)" is kept
JOIN = re.compile(rf"{GAP}(?:(?:on|in) discord\b{GAP})?(?:(?:saying|to say|and say)\b(?:\s+that\b)?{GAP}|"
                  r"that\s+(?=(?:i|i['’]\w+|we|we['’]\w+|he|she|they|you|it|my|the|there)\b))?", re.I)
ENDS = re.compile(r"[.,:;!?]$")


def parse(text):
    """{"do": "send", ...} if this asks for something on Discord, else None."""
    for pattern in SEND:
        m = pattern.fullmatch(text)
        if m:
            found = m.groupdict()
            if "name" in found:
                return {"do": "send", "name": found["name"], "text": _message(found["text"])}
            return {"do": "send", "rest": found["rest"].strip()}
    return None


def run(asked):
    """Do what parse() found and return a card. Nothing about it is logged."""
    try:
        result = send(**{k: v for k, v in asked.items() if k != "do"})
    except (Offline, Lost, Failed) as e:
        result = trouble(e)
    result.unlogged = True
    return result


def trouble(e):
    if isinstance(e, Offline):
        return Result("Can’t reach Discord", ["Open Discord, then ask again. Nothing was sent."], ok=False, seconds=12,
                      buttons=[("Open Discord", _open_discord)], unlogged=True)
    if isinstance(e, Lost):
        return Result("Discord didn’t answer", ["Nothing was sent. Try again in a moment."], ok=False, seconds=12, unlogged=True)
    return Result("Discord couldn’t do that", [str(e)], ok=False, seconds=12, unlogged=True)


def _open_discord():
    import actions
    actions.open_app("Discord")


# ---------------------------------------------------------------- names

def norm(text):
    return re.sub(r"^[\s@#]+|[\s.,:;!?]+$", "", str(text).casefold().replace("’", "'"))


def who(chat):
    return f"{chat['title']} ({chat['handle']})"


def short_names():
    """{name: (channel or user id, username)} from your own file."""
    try:
        rows = json.loads(FILE.read_text(encoding="utf-8-sig"))
        rows = rows.items()
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, AttributeError):
        raise Failed("discord_names.json has a mistake in it") from None
    out = {}
    for name, target in rows:
        number = re.search(r"(\d{5,})/?\s*$", str(target))     # an id, or the end of a "Copy Link" link
        out[norm(name)] = (number[1] if number else None, norm(target))
    return out


def load_chats():
    """Every chat that can be named, with the names it answers to, newest first."""
    mine = short_names()
    chats = discord_link.ask("chats", channels=[number for number, _ in mine.values() if number])
    for chat in chats:
        chat["names"] = [norm(n) for n in chat["names"] if norm(n)]
    for name, (number, username) in mine.items():
        for chat in chats:      # your own name for a chat wins over anyone else's
            chat["names"] = [n for n in chat["names"] if n != name]
        for chat in chats:
            if number and number in (chat["id"], chat["user"]) or not number and chat["handle"].casefold() == "@" + username:
                chat["names"].append(name)
                break
    return chats


def called(name, chats):
    return [c for c in chats if norm(name) in c["names"]]


def like(name, chats):
    """Chats whose name starts with this one or sounds close: [(how close, chat)]. Only ever to ask about."""
    name, out = norm(name), []
    for chat in chats if len(name) > 1 else []:
        best = max((1 if n.startswith(name + " ") else difflib.SequenceMatcher(None, name, n).ratio()
                    for n in chat["names"]), default=0)
        if best >= CLOSE:
            out.append((best, chat))
    return sorted(out, key=lambda pair: -pair[0])      # stable, so the newest chat is first among equals


def split(rest, chats):
    """(chats, whether the name is exactly theirs, name, message) from "Alex I'm late"."""
    words = list(re.finditer(r"\S+", rest))
    tries = []
    for n in range(min(MAX_WORDS, len(words)), 0, -1):
        if any(ENDS.search(w[0]) for w in words[:n - 1]):       # in "test. Hey are", the name ends at the full stop
            continue
        end = words[n - 1].end()
        tries.append((rest[:end], rest[end:]))
    for name, text in tries:
        hits = called(name, chats)
        if hits:
            return hits, True, name, _message(text)
    best = max(((close[0][0], close, name, text) for name, text in tries if (close := like(name, chats))),
               key=lambda t: t[0], default=None)
    if best:
        return [c for _, c in best[1]], False, best[2], _message(best[3])
    return [], False, words[0][0] if words else "", ""


def _message(text):
    """The message as said, without what joined it to the name."""
    return text[JOIN.match(text).end():].strip()


# ---------------------------------------------------------------- sending

class Outgoing:
    """One message on its way: it is cancelled or it goes, never both, and never twice."""

    def __init__(self, chat, text):
        self.chat, self.text = chat, text
        self.state = "waiting"
        self.lock = threading.Lock()

    def _move(self, to):
        with self.lock:
            if self.state != "waiting":
                return False
            self.state = to
            return True

    def cancel(self):
        """True if it was stopped in time."""
        return self._move("cancelled")

    def take_back(self):
        """For "undo" said while the countdown runs."""
        if self.cancel():
            return Result("Cancelled, nothing was sent", ok=False, seconds=4)
        return Result("Too late to stop it", ["It is being sent."], ok=False)

    def go(self):
        """Send it, once. The countdown on the card calls this."""
        if not self._move("sent"):
            return None
        to = self.chat["title"]
        unsure = Result(f"Not sure it reached {to}", ["It may have gone through. Check Discord before sending it again."],
                        ok=False, seconds=30, unlogged=True)
        try:
            sent = discord_link.ask("send", timeout=15, channel=self.chat["id"], text=self.text)
        except Offline:
            return Result(f"Not sent to {to}", ["Discord closed before it could go."], ok=False, seconds=30, unlogged=True)
        except Failed as e:
            return Result(f"Not sent to {to}", [str(e)], ok=False, seconds=30, unlogged=True)
        except Lost:
            return unsure
        if not sent.get("message"):
            return unsure
        return Result(f"Sent to {to}", undo=lambda: self.delete(sent["message"]), seconds=8, unlogged=True)

    def delete(self, message):
        try:
            discord_link.ask("delete", timeout=10, channel=self.chat["id"], message=message)
        except (Offline, Failed, Lost):
            return Result("Couldn’t delete that message", ["Check the chat in Discord."], ok=False, seconds=12, unlogged=True)
        return Result("Deleted from Discord", ["They may already have seen it."], undid="sent", unlogged=True)


def confirm(chat, text):
    """The popup. The chat is settled here: what it shows is where it goes."""
    if not chat["id"]:      # a friend you have no chat with yet
        chat = {**chat, "id": discord_link.ask("open", user=chat["user"])}
    outgoing = Outgoing(chat, text)
    return Result(f"To {who(chat)}", body=text, outgoing=outgoing, unlogged=True)


def send(rest=None, name=None, text=""):
    """rest is a name and a message run together. name and text when they came apart already."""
    chats = load_chats()
    if name is not None:
        hits = called(name, chats)
        exact = bool(hits)
        hits = hits or [c for _, c in like(name, chats)]
    else:
        hits, exact, name, text = split(rest, chats)
    name = re.sub(r"[\s.,:;!?]+$", "", name)
    if not hits:
        return Result(f"No Discord chat called “{name}”", ["Nothing was sent."], ok=False, seconds=8)
    if not text:
        return Result(f"What should I tell {hits[0]['title'] if exact and len(hits) == 1 else name}?",
                      ["Say it all at once, like “tell Alex I’m running late”."], ok=False, seconds=8)
    if len(text) > LONGEST:
        return Result("That’s too long for Discord", [f"It takes up to {LONGEST:,} characters."], ok=False, seconds=8)
    if exact and len(hits) == 1:
        return confirm(hits[0], text)
    return which(hits, exact, name, lambda chat: confirm(chat, text), text)


def which(hits, exact, name, act, quote=""):
    """Ask which chat was meant. Nothing happens until one is clicked."""
    def picked(chat):
        try:
            return act(chat)
        except (Offline, Lost, Failed) as e:
            return trouble(e)
    more = len(hits) - MAX_CHOICES
    lines = [f"“{quote}”"] if quote else []
    if more > 0:
        lines.append(f"{more} more match. Say more of the name, or the username.")
    return Result(f"Which {name}?" if exact else f"Nobody is called exactly “{name}”. Did you mean…", lines, seconds=30, ok=exact,
                  buttons=[(who(c), lambda c=c: picked(c)) for c in hits[:MAX_CHOICES]], unlogged=True)
