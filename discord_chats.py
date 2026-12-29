"""Send and check Discord messages from the bar, through the plugin discord_link.py talks to.

Names are matched here, on this PC. A message goes to the exact chat the popup named, once, and what it says is never
logged, saved or repeated by "again". Received messages are only shown: nothing in them is acted on or sent to Haiku.
"""
import datetime as dt
import difflib
import json
import os
import re
import threading
from pathlib import Path

import connectors
import discord_link
import reminders
from actions import ASK_S, Result, reading_time
from discord_link import Failed, Lost, Offline

FILE = Path(__file__).resolve().parent / "discord_names.json"    # your short names: {"lab": a channel's link or a username}
SEND_S = 5          # how long the popup waits for Cancel
LONGEST = 2000      # characters Discord takes without Nitro
MAX_WORDS = 5       # in a name
MAX_CHOICES = 5
MAX_CHATS = 5       # with something new, on one card
MAX_MESSAGES = 10   # of one person
PREVIEW = 160       # characters of a message when several chats are listed
CLOSE = 0.75        # how alike a name must look to be asked about, 1 being the same

TOOLS = ("send_discord", "check_discord")     # what Haiku can pick, for words parse() doesn't know

VERY_CLOSE = 0.85   # the same, for a longer name when a shorter one is someone too

NOT_PEOPLE = r"(?!(?:me|us|claude|codex|gemini|muse|arlo|haiku|summon)\b)"
PLEASE = r"(?:please\s+|can you\s+|could you\s+)?(?:on discord,?\s+)?"
KIND = r"(?:discord\s+)?(?:message|dm|text)"
SEND = [re.compile(rf"\s*{PLEASE}send\s+{NOT_PEOPLE}(?P<name>\S+(?:\s+\S+){{0,4}}?)\s+an?\s+{KIND}\b"
                   r"(?P<text>.+)", re.I | re.S),       # send Alex a message saying hi
        re.compile(rf"\s*{PLEASE}(?:send|write)\s+an?\s+{KIND}\s+to\s+{NOT_PEOPLE}(?P<rest>.+)", re.I | re.S),
        re.compile(rf"\s*{PLEASE}(?:tell|message|dm|text)\s+{NOT_PEOPLE}(?P<rest>.+)", re.I | re.S)]
# Other ways to ask for a message, which only Haiku can work out
LIKE_SEND = re.compile(rf"\s*{PLEASE}(?:let\s+{NOT_PEOPLE}.+?\s+know\b|(?:reply|respond|get back)\b|"
                       rf"(?:send|write|say|forward|pass|answer)\s.*?\bto\s+{NOT_PEOPLE}(?!(?:the|my|this|a|an)\b)|"
                       rf"ask\s+{NOT_PEOPLE}\S+(?:\s+\S+){{0,3}}?\s+(?:if|whether|to|for|about|what|when|where|who|why|how)\b)|"
                       r".*\b(?:discord|dm)\b", re.I | re.S)
# What joins the name and the message. "that" only where it can't be part of the message ("that was fun")
GAP = r"(?:\s|[,.:;!?–—-]+(?=\s))*"       # punctuation counts only before a space, so ":)" is kept
JOIN = re.compile(rf"{GAP}(?:(?:on|in) discord\b{GAP})?(?:(?:saying|to say|and say)\b(?:\s+that\b)?{GAP}|"
                  r"that\s+(?=(?:i|i['’]\w+|we|we['’]\w+|he|she|they|you|it|my|the|there)\b))?", re.I)
ANYONE = r"(?:any ?(?:one|body)|some(?:one|body))"
WROTE = (r"(?:message|messaged|dm|dmed|dm'd|text|texted|reply|replied|respond|responded|write|written|wrote|send|sent|"
         r"answer|answered|get back|gotten back)")
END = r"(?: (?:to )?me)?(?: (?:anything|something|a (?:message|dm|text)))?(?: back)?(?: yet)?"
MINE = r"(?: my| the)?(?: new| unread| latest| last| recent)?"
MESSAGES = r"(?:(?:discord )?(?:messages?|dms?)|discord)"
CHECK = [re.compile(p) for p in (
    rf"(?:did|has|have) (?P<who>.+?) {WROTE}{END}",                              # did Alex message me
    rf"(?:any|(?:are there|is there|do i have|have i got|did i get) (?:any|a))(?: new| unread)? (?:discord )?(?:messages?|dms?)"
    r"(?: from (?P<who>.+))?",                                                   # any new messages from Alex
    rf"(?:check|check for|show|show me|read|read me|see){MINE} (?:discord )?(?:messages?|dms?)(?: from (?P<who>.+))?",
    r"check(?: my)? discord|what's new|(?:is there |do i have )?anything new(?: for me)?|who (?:has )?(?:messaged|dmed|dm'd|texted) me",
    rf"what did (?P<who>.+?) (?:just )?(?:say|send|write|message|text|dm|reply)(?: (?:to )?me)?",
    rf"(?:new|unread) (?:discord )?(?:messages?|dms?)(?: from (?P<who>.+))?")]
ENDS = re.compile(r"[.,:;!?]$")


def configured() -> bool:
    """Whether the SummonLink BetterDiscord plugin is installed."""
    return discord_link.installed()


def available() -> bool:
    """Whether the optional Discord connector is turned on."""
    return connectors.enabled("discord", auto=configured)


def parse(text):
    """{"do": "send", ...} if this asks for something on Discord, else None."""
    if not available():
        return None
    for pattern in SEND:
        m = pattern.fullmatch(text)
        if m:
            found = m.groupdict()
            if "name" in found:
                return {"do": "send", "name": found["name"], "text": _message(found["text"])}
            return {"do": "send", "rest": found["rest"].strip()}
    words = " ".join(re.sub(r"[,!?]|\.(?=\s|$)", " ", text.casefold().replace("’", "'")).split())
    words, on_discord = re.subn(r"^on discord | (?:on|in) discord$", "", re.sub(r"^(?:please|can you|could you) | please$", "", words))
    for pattern in CHECK:
        m = pattern.fullmatch(words)
        if m and (words != "what's new" or on_discord):
            name = m.groupdict().get("who")
            if name and re.fullmatch(r"(?:i|you|we|they|he|she|it|that|this)", name):    # "did you send it"
                return None
            return {"do": "check", "name": None if not name or re.fullmatch(ANYONE, name) else name}
    return None


def looks_like(text):
    """Whether this may hold a name or message for Discord, so it stays out of the log if nothing came of it."""
    return available() and bool(parse(text) or LIKE_SEND.match(text))


def run(asked):
    """Do what parse() found and return a card. Nothing about it is logged."""
    what = {k: v for k, v in asked.items() if k != "do"}
    try:
        result = send(**what) if asked["do"] == "send" else check(**what)
    except (Offline, Lost, Failed) as e:
        result = trouble(e, asked["do"])
    result.unlogged = True
    return linked(result)


def uses(calls):
    return any(name in TOOLS for name, _ in calls)


def run_tool(name, args):
    """chat is one picked in the bar, which needs no matching."""
    if name == "check_discord":
        return run({"do": "check", "name": args.get("who") or None, "chat": args.get("chat")})
    return run({"do": "send", "name": args.get("to") or "", "text": (args.get("message") or "").strip(),
                "chat": args.get("chat")})


def trouble(e, do="send"):
    """The card when it didn't get as far as an answer. It must never read like "nothing new"."""
    checking = do == "check"
    so = "I couldn’t check." if checking else "Nothing was sent."
    if isinstance(e, Offline):
        return Result("Can’t reach Discord", [f"{so} Open Discord, then ask again."], ok=False, seconds=12,
                      buttons=[("Open Discord", show)], unlogged=True)
    if isinstance(e, Lost):
        return Result("Discord didn’t answer", [f"{so} Try again in a moment."], ok=False, seconds=12, unlogged=True)
    return Result("Couldn’t check Discord" if checking else "Discord couldn’t do that", [str(e)], ok=False, seconds=12,
                  unlogged=True)


def show(chat=None):
    """Switch to Discord, starting it if need be, and go to the chat if there is one. None unless it couldn't."""
    import actions
    opened = actions.open_app("Discord")
    if not opened.ok:
        return opened
    if chat and chat.get("id"):     # a server channel also needs its server's id
        os.startfile(f"discord://-/channels/{chat.get('guild') or '@me'}/{chat['id']}")
    return None


def linked(result, chat=None):
    """Give a card its "Show in Discord" arrow, to the chat it is about. One it already has is kept."""
    result.discord = result.discord or (lambda: show(chat))
    return result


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
            chat["names"] = [n for n in chat["names"] if squash(n) != squash(name)]
        for chat in chats:
            if number and number in (chat["id"], chat["user"]) or not number and chat["handle"].casefold() == "@" + username:
                chat["names"].append(name)
                break
    return chats


def squash(text):
    """The name without spaces, dots or underscores, so "Eric Rosen" is also "eric_rosen" and "ericrosen"."""
    return re.sub(r"[\W_]+", "", norm(text)) or norm(text)


def called(name, chats):
    return [c for c in chats if squash(name) in map(squash, c["names"])]


def _ratio(name, chat):
    name = squash(name)
    return max((difflib.SequenceMatcher(None, name, squash(n)).ratio() for n in chat["names"]), default=0)


def like(name, chats):
    """Chats whose name starts with this one or sounds close: [(how close, chat)]. Only ever to ask about."""
    out = []
    for chat in chats if len(norm(name)) > 1 else []:
        best = 1 if any(n.startswith(norm(name) + " ") for n in chat["names"]) else _ratio(name, chat)
        if best >= CLOSE:
            out.append((best, chat))
    return sorted(out, key=lambda pair: -pair[0])      # stable, so the newest chat is first among equals


def starting(text, chats):
    """Chats with a name, or a word in one, that starts with what is typed so far. The newest are first among equals."""
    want, out = norm(text), []
    for chat in chats if want else []:
        names = [*chat["names"], norm(chat["title"])]
        if any(squash(n).startswith(squash(want)) for n in names):
            out.append((squash(want) not in map(squash, names), chat))      # someone called just that comes first
        elif any(word.startswith(want) for n in names for word in re.split(r"[\W_]+", n)):
            out.append((2, chat))
    return [c for _, c in sorted(out, key=lambda pair: pair[0])]


def split(rest, chats):
    """([(chat, message)], whether the name is exactly theirs, name) from "Alex I'm late". The longest name wins."""
    words = list(re.finditer(r"\S+", rest))
    tries = []
    for n in range(min(MAX_WORDS, len(words)), 0, -1):
        if any(ENDS.search(w[0]) for w in words[:n - 1]):       # in "test. Hey are", the name ends at the full stop
            continue
        if n > 1 and not re.search(r"\w", words[n - 1][0]):      # a dash or ":)" is no part of a name
            continue
        end = words[n - 1].end()
        tries.append((rest[:end], rest[end:]))

    def wordy(name):        # every word after the first could be part of a name, unlike "I" or "is"
        return all(len(squash(w)) > 2 for w in name.split()[1:])
    for i, (name, text) in enumerate(tries):
        hits = called(name, chats)
        if not hits:
            continue
        found = [(c, _message(text)) for c in hits]
        # "Sam I am late" joins up to "sami": if Sam is someone too, ask
        if not wordy(name) and not any(norm(name) in c["names"] for c in hits):
            shorter = next(((called(n, chats), t) for n, t in tries[i + 1:] if called(n, chats)), ([], ""))
            found = [(c, _message(shorter[1])) for c in shorter[0]] + found
        # "Eric Rosan" is close to "ericrosen", even if there is an Eric: ask
        for longer, after in reversed(tries[:i]):
            if wordy(longer):
                found += [(c, _message(after)) for c in chats if c not in [f[0] for f in found]
                          and _ratio(longer, c) >= VERY_CLOSE and _ratio(longer, c) > _ratio(name, c)]
        return found, True, name
    best = max(((close[0][0], close, name, text) for name, text in tries if (close := like(name, chats))),
               key=lambda t: t[0], default=None)
    if best:
        return [(c, _message(best[3])) for _, c in best[1]], False, best[2]
    return [], False, words[0][0] if words else ""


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
            return linked(Result("Cancelled, nothing was sent", ok=False, seconds=4), self.chat)
        return linked(Result("Too late to stop it", ["It is being sent."], ok=False), self.chat)

    def go(self):
        """Send it, once. The countdown on the card calls this."""
        if not self._move("sent"):
            return None
        return linked(self._send(), self.chat)

    def _send(self):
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
        return linked(self._delete(message), self.chat)

    def _delete(self, message):
        try:
            discord_link.ask("delete", timeout=10, channel=self.chat["id"], message=message)
        except (Offline, Failed, Lost):
            return Result("Couldn’t delete that message", ["Check the chat in Discord."], ok=False, seconds=12, unlogged=True)
        return Result("Deleted from Discord", ["They may already have seen it."], undid="sent", unlogged=True)


def confirm(chat, text):
    """The popup. The chat is settled here: what it shows is where it goes."""
    if len(text) > LONGEST:
        return Result("That’s too long for Discord", [f"It takes up to {LONGEST:,} characters."], ok=False, seconds=8, unlogged=True)
    if not chat["id"]:      # a friend you have no chat with yet
        chat = {**chat, "id": discord_link.ask("open", user=chat["user"])}
    outgoing = Outgoing(chat, text)
    return linked(Result(f"To {who(chat)}", body=text, outgoing=outgoing, unlogged=True), chat)


def send(rest=None, name=None, text="", chat=None):
    """rest is a name and a message run together. name and text when they came apart already."""
    if chat:
        return confirm(chat, text)
    chats = load_chats()
    if name is not None:
        hits = called(name, chats)
        exact = bool(hits)
        found = [(c, text) for c in hits or [c for _, c in like(name, chats)]]
    else:
        found, exact, name = split(rest, chats)
    hits, text = [c for c, _ in found], found[0][1] if found else ""
    name = re.sub(r"[\s.,:;!?]+$", "", name)
    if not hits:
        return Result(f"No Discord chat called “{name}”", ["Nothing was sent."], ok=False, seconds=8)
    if not text:
        return Result(f"What should I tell {hits[0]['title'] if exact and len(hits) == 1 else name}?",
                      ["Say it all at once, like “tell Alex I’m running late”."], ok=False, seconds=8)
    if exact and len(hits) == 1:
        return confirm(hits[0], text)
    says = {c["id"] or c["user"]: t for c, t in found}      # where the name ends depends on who it is
    same = len(set(says.values())) == 1
    return which(hits, exact, name, lambda chat: confirm(chat, says[chat["id"] or chat["user"]]), text if same else "",
                 title="" if same else "Who is this for?")


def which(hits, exact, name, act, quote="", do="send", title=""):
    """Ask which chat was meant. Nothing happens until one is clicked."""
    def picked(chat):
        try:
            return linked(act(chat), chat)
        except (Offline, Lost, Failed) as e:
            return linked(trouble(e, do), chat)
    more = len(hits) - MAX_CHOICES
    lines = [f"“{quote}”"] if quote else []
    if more > 0:
        lines.append(f"{more} more match. Say more of the name, or the username.")
    return Result(title or f"Which {name}?" if exact else f"Nobody is called exactly “{name}”. Did you mean…", lines, seconds=ASK_S, ok=exact,
                  buttons=[(who(c), lambda c=c: picked(c)) for c in hits[:MAX_CHOICES]], unlogged=True)


# ---------------------------------------------------------------- checking

def when(ms):
    return reminders.time_text(dt.datetime.fromtimestamp(ms / 1000))


def short(text):
    text = " ".join(text.split())
    return text if len(text) <= PREVIEW else text[:PREVIEW].rstrip() + "…"


def check(name=None, chat=None):
    """What is new from one chat, or from everyone. It leaves everything unread."""
    if chat:
        return check_chat(chat)
    if name is None:
        return check_all()
    chats = load_chats()
    hits = called(name, chats)
    if len(hits) == 1:
        return check_chat(hits[0])
    exact = bool(hits)
    hits = hits or [c for _, c in like(name, chats)]
    if not hits:
        return Result(f"No Discord chat called “{name}”", ["I couldn’t check."], ok=False, seconds=8)
    return which(hits, exact, name, check_chat, do="check")


def check_chat(chat):
    return linked(_read(chat), chat)


def _read(chat):
    to = chat["title"]
    if not chat["id"]:
        return Result(f"Nothing from {to}", ["You have no chat with them yet."], seconds=8, unlogged=True)
    got = discord_link.ask("read", timeout=12, channel=chat["id"], limit=MAX_MESSAGES)
    theirs = [m for m in got["messages"] if not m["mine"]]
    group = chat["kind"] != "dm"

    def said(m):
        return f"{m['author']}: {m['text']}" if group else m["text"]
    new = theirs[:got["unread"]]
    if new:
        more = got["unread"] - len(new)
        return Result(to, items=[(said(m), when(m["at"])) for m in reversed(new)], subtitle=f"{got['unread']} new",
                      footer=f"+ {more} earlier" if more > 0 else "", unlogged=True,
                      seconds=reading_time(" ".join(said(m) for m in new)))
    last = [f"Last message, {when(theirs[0]['at'])}: {short(said(theirs[0]))}"] if theirs else []
    return Result(f"Nothing new from {to}", last, seconds=12, unlogged=True)


def check_all():
    """New DMs and group messages from people. Servers and their bots are left out; ask for one by name instead."""
    got = discord_link.ask("unread", timeout=15, limit=MAX_CHATS)
    if not got["total"]:
        return Result("No new Discord messages", seconds=5, info=True, unlogged=True)
    entries = []
    for c in got["chats"]:
        last, detail = c["last"], "Couldn’t load the message"
        if last:
            by = f"{'You' if last['mine'] else last['author']}: " if c["kind"] != "dm" or last["mine"] else ""
            detail = f"{by}{short(last['text'])} · {when(last['at'])}"
        entries.append((f"{c['title']} · {c['unread']} new", detail, None, []))
    more, n = got["total"] - len(entries), got["total"]
    card = Result(f"{n} chat{'s' if n > 1 else ''} with new messages", [f"+ {more} more"] if more > 0 else [],
                  entries=entries, unlogged=True,
                  seconds=reading_time(" ".join(f"{e[0]} {e[1]}" for e in entries)))
    return linked(card, got["chats"][0] if n == 1 else None)
