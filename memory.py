"""What Haiku picked before, so the same words skip it. Only the tool and its settings are kept: the tool runs again,
so what it finds and says comes from how things are now. Built from the rows of bar.jsonl, oldest first.
"""
import re

# Haiku writes the reply itself, works out a date, or picks what a later version may do better
NEVER = {"cant_do", "tell_joke", "add_event", "remind", "undo", "again", "ask_agent",
         "send_discord", "check_discord"}
REJECTED = {"Undo", "Reopen", "Wrong"}      # card buttons that say the result wasn't wanted
MONTHS = re.compile(r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december)\b")

_learned = {}       # key -> calls
_asked = {}         # a request's ts -> its key, to forget it if the result is taken back
_last = None        # key of the request before this one


def key(text):
    """The words without capitals, punctuation or spacing, so "What's my mic volume?" is "whats mymic volume".
    What changes the meaning of a number or a sum stays."""
    text = text.casefold().replace("’", "'").replace("'", "")
    text = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", text)
    text = re.sub(r"[^\w\s.%$#+\-*/×÷=]|(?<!\d)\.|\.(?!\d)", " ", text)
    return re.sub(r"(?<!\d) | (?!\d)", "", " ".join(text.split()))


def _strings(value):
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return [value] if isinstance(value, str) else []


def _lasting(tool, args, said, schemas):
    """Whether these words will mean this same call another day."""
    schema = schemas.get(tool)
    if tool in NEVER or not schema or not set(args) <= set(schema["properties"]) \
            or not set(schema.get("required", [])) <= set(args):      # the tool has changed since
        return False
    if tool == "answer" and args.get("answer"):     # a sum is worked out again; a stated fact would be replayed
        return False
    if tool == "control_pc" and args.get("action") in ("lock", "sleep", "hibernate"):     # only ever from the exact phrases
        return False
    if tool == "search_web" and "{clipboard}" not in args["query"] and key(args["query"]) not in key(said):
        return False    # reworded, which Haiku no longer should
    if tool == "read_schedule":
        return args.get("date") in ("today", "tomorrow") and not re.search(r"\d|day\b|next|last|week", said, re.I)
    # a year or month Haiku added itself belongs to the day it was asked
    text = " ".join(_strings(args)).casefold()
    said = said.casefold()
    return all(x in said for x in re.findall(r"\b20\d\d\b", text) + MONTHS.findall(text))


def note(row, schemas):
    """Take in one log row. schemas is {tool name: its input schema}."""
    global _last
    if "click" in row:
        if row["click"] in REJECTED:
            _learned.pop(_asked.get(row.get("of")), None)
        return
    if not row.get("text"):
        return
    said, calls = row["text"], row.get("calls") or []
    k = key(said)
    if row.get("fix"):      # the first wording got it wrong; corrections.json now says what it meant
        _learned.pop(key(row["fix"]["said"]), None)
    elif any(name == "undo" for name, _ in calls):
        _learned.pop(_last, None)
    elif row.get("haiku") and row.get("ok") and calls and not row.get("error") \
            and all(_lasting(name, args, said, schemas) for name, args in calls):
        _learned[k] = calls
    _asked[row.get("ts")], _last = k, k


def recall(text):
    """The calls these words ran before, else None."""
    calls = _learned.get(key(text))
    return [(name, dict(args)) for name, args in calls] if calls else None
