"""Optional connectors: lets integrations stay completely off when not set up or turned off in connectors.json."""
import json
import os
import sys
from pathlib import Path

FILE = Path(__file__).resolve().parent / "connectors.json"
_cache = {"stamp": None, "data": {}}


def stamp():
    """Cache key reflecting connectors.json path, mtime, and size."""
    try:
        st = FILE.stat()
        return (FILE, st.st_mtime_ns, st.st_size)
    except OSError:
        return (FILE, None, None)


def _load():
    key = stamp()
    if _cache["stamp"] == key:
        return _cache["data"]
    if key[1] is None:
        data = {}
    else:
        try:
            raw = json.loads(FILE.read_text(encoding="utf-8-sig"))
            data = raw if isinstance(raw, dict) else {}
        except (OSError, ValueError):
            data = {}
    _cache["stamp"] = key
    _cache["data"] = data
    return data


def override(name: str):
    """Explicit True/False override in connectors.json, or None when using auto-detect."""
    entry = _load().get(name)
    if entry is False:
        return False
    if entry is True:
        return True
    if isinstance(entry, dict) and isinstance(entry.get("enabled"), bool):
        return entry["enabled"]
    return None


def enabled(name: str, auto=lambda: False) -> bool:
    """Whether a connector is on. connectors.json overrides auto(); missing or invalid file falls back to auto()."""
    forced = override(name)
    if forced is not None:
        return forced
    return bool(auto())


def config(name: str) -> dict:
    """Extra settings for a connector from connectors.json, without the 'enabled' flag."""
    entry = _load().get(name)
    if not isinstance(entry, dict):
        return {}
    return {k: v for k, v in entry.items() if k != "enabled"}


def anthropic_configured() -> bool:
    """Whether ANTHROPIC_API_KEY is present in the environment."""
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


def anthropic_available() -> bool:
    """Whether the Anthropic API connector (Haiku routing, screen Q&A, where to click) is on."""
    return enabled("anthropic", auto=anthropic_configured)


def template_text() -> str:
    """Starter content for connectors.json so nothing is overridden until the user adds an entry."""
    return "{}\n"


def status() -> list[dict]:
    """Inspect all optional connectors without exposing secrets. Safe to call from CLI."""
    from dotenv import load_dotenv

    load_dotenv(FILE.parent / ".env")
    import actions
    import agents
    import ai_usage
    import calendar_events
    import discord_chats
    import fixes
    import muse
    import printer
    import repos

    specs = [
        ("anthropic", anthropic_configured, anthropic_available,
         "Add ANTHROPIC_API_KEY to .env"),
        ("everything", actions.everything_configured, actions.everything_available,
         "Install Everything + winget install voidtools.Everything.Cli"),
        ("dash", actions.dash_configured, actions.dash_available,
         "Add DASH_API_KEY (and optional DASH_URL) to .env"),
        ("calendar", calendar_events.configured, calendar_events.available,
         r"Put Google OAuth credentials.json here and run .venv\Scripts\python calendar_events.py --auth"),
        ("discord", discord_chats.configured, discord_chats.available,
         r"Install BetterDiscord, run .venv\Scripts\python discord_link.py --install, enable SummonLink"),
        ("muse", muse.configured, muse.available,
         r"Load scripts/muse-probe in Brave and run .venv\Scripts\python muse.py --install <extension-id>"),
        ("ai_usage", ai_usage.configured, ai_usage.available,
         "Auto-enables when Claude Code, Codex, or Antigravity is installed"),
        ("vscode", agents.configured, agents.available,
         "Auto-enables when VS Code is installed"),
        ("git", repos.configured, repos.available,
         "Auto-enables when Git is installed"),
        ("fixes", fixes.configured, fixes.available,
         "Auto-enables when Git and Claude, Codex, or Antigravity CLI are installed"),
        ("printer", printer.configured, printer.available,
         "Pair in Bambu Studio or add serial & access_code in connectors.json"),
    ]
    rows = []
    for name, auto_fn, avail_fn, setup in specs:
        forced = override(name)
        detected = bool(auto_fn())
        on = bool(avail_fn())
        detail = ""
        if name == "everything":
            if forced is False:
                state = "OFF (forced, using Python fallback)"
            elif not detected and not on:
                state = "FALLBACK (no es.exe)"
            elif not actions.everything_running():
                state = "FALLBACK (Everything not running)"
            else:
                state = "ON"
        elif on:
            state = "ON (forced)" if forced is True and not detected else "ON"
        elif forced is False:
            state = "OFF (forced)"
        else:
            state = "OFF"
        rows.append({
            "name": name,
            "enabled": on,
            "detected": detected,
            "override": forced,
            "state": state,
            "setup": setup,
            "detail": detail,
        })
    return rows


def _voice_extras() -> list[dict]:
    import win32gui
    import voice_commands

    vosk_ok = voice_commands.MODEL.exists()
    wispr_open = bool(win32gui.FindWindow(None, "Wispr Flow"))
    return [
        {
            "name": "vosk (local voice)",
            "state": "ON" if vosk_ok else "OFF",
            "setup": r".venv\Scripts\python voice_commands.py --install",
        },
        {
            "name": "wispr flow",
            "state": "RUNNING" if wispr_open else "NOT RUNNING",
            "setup": "Optional dictation app; bar works with typing or Vosk without it",
        },
    ]


def _main(argv):
    args = argv[1:]
    if args and args[0] not in ("--status", "--json"):
        raise SystemExit("python connectors.py [--status | --json]")
    rows = status()
    extras = _voice_extras()
    if "--json" in args:
        print(json.dumps({"connectors": rows, "voice": extras}, indent=2))
        return
    width = max(len(r["name"]) for r in rows + extras)
    print("Connectors:")
    for r in rows:
        print(f"  {r['name']:<{width}}  {r['state']}")
        if r["state"] != "ON" and r["state"] != "ON (forced)":
            print(f"  {'':<{width}}  -> {r['setup']}")
    print("\nVoice (optional):")
    for e in extras:
        print(f"  {e['name']:<{width}}  {e['state']}")
        if e["state"] != "ON" and e["state"] != "RUNNING":
            print(f"  {'':<{width}}  -> {e['setup']}")


if __name__ == "__main__":
    _main(sys.argv)
