"""Decides what a request means. Questions for agents, app names, nicknames and web searches go directly,
everything else through Haiku."""
import datetime as dt
import json
import time
import traceback
from pathlib import Path
from zoneinfo import ZoneInfo

import actions
import agents
from actions import Result
from snip_to_cal import CAPTURES, MODEL, TZ

ROOT = Path(__file__).resolve().parent
LOG = ROOT / "bar.jsonl"    # every request and where it went
_client = None


def _load_history():
    try:
        return [json.loads(line) for line in LOG.read_text(encoding="utf-8").splitlines()[-500:]]
    except (OSError, ValueError):
        return []


history = _load_history()   # recent requests, newest last


def _tool(name, description, /, **props):
    return {"name": name, "description": description, "strict": True,
            "input_schema": {"type": "object", "properties": props, "required": list(props),
                             "additionalProperties": False}}


STR = {"type": "string"}
OPT = {"type": ["string", "null"]}
WORDS = {"type": "array", "items": STR}

TOOLS = [
    _tool("open_app", "Open an installed app, or switch to it if it is already open.",
          name={**STR, "description": "Exactly as written in the app list. If it isn't in the list, the name the user said"},
          new_window={"type": "boolean", "description": "true only if they ask for a new or another window"},
          window={**OPT, "description": "Only if they name one window of the app, e.g. its project or document: "
                                        "just that name. Else null"}),
    _tool("find_files", "Find files or folders on this PC by name. Not by their contents.",
          any_of={**WORDS, "description": "The one distinctive term, plus other spellings of it. The file's name or a "
                                          "folder it is in must contain one of these. e.g. ['ece345', 'ece 345']"},
          also={**WORDS, "description": "Other words likely in the name, with synonyms, best first. e.g. ['lab', 'report']"},
          extensions={**WORDS, "description": "Only if the kind of file is clear, e.g. ['pdf', 'docx'] for a report. Else []"},
          folders_only={"type": "boolean"}),
    _tool("add_note", "Add notes or to-dos to Dash. Also for 'remind me to ...'.",
          text={**STR, "description": "Just the item, in the user's words, without the list name. One per line"},
          category={**OPT, "description": "A Dash category. null if unclear"}),
    _tool("read_notes", "Show notes from Dash.",
          category={**OPT, "description": "'Todo' for what they have to do. null only for a search across everything"},
          search={**OPT, "description": "Words every note must contain"},
          open_only={"type": "boolean", "description": "true for to-dos that have no time yet"}),
    _tool("complete_note", "Tick a Dash note off as done.",
          search={**STR, "description": "1-2 words certain to be in the note"}, category=OPT),
    _tool("read_schedule", "Show the user's planned day.",
          date={**STR, "description": "'today', 'tomorrow' or YYYY-MM-DD"},
          days={"type": "integer", "description": "1 to 7"}),
    _tool("search_web", "Search the web in the browser, for questions about the world: facts, news, weather, prices.",
          query={**STR, "description": "A good search query"}),
    _tool("cant_do", "Anything the other tools don't do: calendar events, email, controlling apps.",
          needs={"type": "string", "enum": ["calendar", "email", "other"]}),
]

SYSTEM = """You route one spoken or typed request to a tool. Always call a tool; never answer in text.
The text comes from dictation, so expect misheard words and fix obvious ones.
Use one tool per task. Only call several when the user clearly asks for several things.
Never use a near miss: if no tool really does it, use cant_do.

Examples:
- "add toothpaste to buy" -> add_note text "toothpaste", category "Buy"
- "I need to email Sam tomorrow" -> add_note (a to-do, not a request to send email)
- "find my ECE345 lab report" -> find_files any_of ["ece345", "ece 345"], also ["lab", "report"], extensions ["pdf", "docx"]
- "open my snip to cal VS Code window" -> open_app name "Visual Studio Code", window "snip to cal"
- "open my resume" -> find_files (a file, not an app)
- "I called the dentist" -> complete_note search "dentist"
- "is it going to rain tomorrow" -> search_web "rain forecast tomorrow"
- "put dentist on my calendar Tuesday at 3" -> cant_do calendar"""


def log(row):
    history.append(row)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def client():
    """Shared Haiku client. Importing the SDK is slow the first time, so bar.py calls this at startup."""
    global _client
    if _client is None:
        import anthropic
        _client = anthropic.Anthropic(timeout=15, max_retries=1)
    return _client


def ask_haiku(text):
    """[(tool name, input)] for the request."""
    now = dt.datetime.now(ZoneInfo(TZ))
    cats = [c["name"] for c in actions.categories() if c.get("writable") or c.get("readable")]
    system = (f"{SYSTEM}\n\nDash categories: {', '.join(cats or actions.CATEGORIES)}\n"
              f"Installed apps: {'; '.join(dict.fromkeys(n for n, _ in actions.apps()))}\n"
              f"Now: {now:%A %Y-%m-%d %H:%M}")
    msg = client().messages.create(
        model=MODEL, max_tokens=2000, system=system, tools=TOOLS,
        tool_choice={"type": "any"}, thinking={"type": "disabled"}, output_config={"effort": "low"},
        messages=[{"role": "user", "content": text}])
    calls = [(b.name, b.input) for b in msg.content if b.type == "tool_use"]
    if msg.stop_reason != "tool_use" or not calls:
        raise RuntimeError(f"Haiku gave no usable answer ({msg.stop_reason})")
    return calls


def run_tool(name, args):
    if name == "cant_do":
        return Result("Can't do that yet", [f"Needs: {args['needs']}. Logged."], ok=False)
    if name == "ask_agent":
        return agents.ask_agent(**args)
    return getattr(actions, name)(**args)


def merge(results):
    """Several results on one card."""
    if len(results) == 1:
        return results[0]
    lines = []
    for r in results:
        lines.append(r.title)
        if r.items:
            for it in r.items:
                if isinstance(it, tuple):
                    text, tag = it
                    lines.append(f"  • {text} ({tag})" if tag else f"  • {text}")
                else:
                    lines.append(f"  • {it}")
        else:
            lines += [f"  {x}" for x in r.lines]
    return Result("Done" if all(r.ok for r in results) else "Partly done", lines, all(r.ok for r in results),
                  [f for r in results for f in r.files], [b for r in results for b in r.buttons],
                  max(r.seconds for r in results), any(r.took_focus for r in results))


def _safely(row, fn):
    try:
        return fn()
    except Exception as e:
        row["error"] = traceback.format_exc()
        return Result("That didn't work", [str(e)[:300]], ok=False, seconds=12)


def _direct(text):
    """(calls, guessed phrase) when Haiku isn't needed, else (None, None)."""
    asked = agents.parse(text)
    if asked:
        return [("ask_agent", asked)], None
    phrase = actions.app_phrase(text)
    learned = actions.nickname(phrase)
    if learned:
        return [("open_app", {"name": learned})], phrase
    app = actions.exact_app(text)
    if app:
        return [("open_app", {"name": app})], None
    query = actions.web_query(text)
    if query:
        return [("search_web", {"query": query})], None
    return None, None


def _save_shot(shot, ts):
    CAPTURES.mkdir(exist_ok=True)
    path = CAPTURES / f"ask_{ts}.png"
    shot.save(path, compress_level=1)  # about 0.1 s, half the default's time
    return str(path)


def handle(text, call=None, shot=None):
    """Do the request and return a Result. Never raises. With call, run that tool instead of working it out.
    shot is the screen as an image; it is saved only if the request uses it."""
    t0, row = time.time(), {"ts": f"{dt.datetime.now():%Y%m%d_%H%M%S}", "text": text}

    def go():
        calls, guess = ([call], None) if call else _direct(text)
        by_haiku = not calls
        if by_haiku:
            calls = ask_haiku(text)
            row["haiku_s"] = round(time.time() - t0, 1)
        if shot and calls[0][0] == "ask_agent":
            calls[0][1]["image"] = _save_shot(shot, row["ts"])
        row.update(calls=calls, haiku=by_haiku)
        # one failing part must not hide what the others already did
        result = merge([_safely(row, lambda: run_tool(n, a)) for n, a in calls])
        if by_haiku and result.ok and len(calls) == 1 and calls[0][0] == "open_app" and \
                not calls[0][1].get("new_window") and \
                not calls[0][1].get("window"):
            guess = actions.app_phrase(text)
            if actions.learn(guess, calls[0][1]["name"]):
                result.lines.append(f"“{guess}” will open this from now on")
        if result.ok and guess:
            result.guess, result.seconds = guess, 6
        return result
    result = _safely(row, go)
    row.update(ok=result.ok, title=result.title, s=round(time.time() - t0, 1))
    log(row)
    return result
