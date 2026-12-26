"""Optional connectors: lets integrations stay completely off when not set up or turned off in connectors.json."""
import json
from pathlib import Path

FILE = Path(__file__).resolve().parent / "connectors.json"


def _load():
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def enabled(name: str, auto=lambda: False) -> bool:
    """Whether a connector is on. connectors.json overrides auto(); missing or invalid file falls back to auto()."""
    entry = _load().get(name)
    if entry is False:
        return False
    if entry is True:
        return True
    if isinstance(entry, dict) and isinstance(entry.get("enabled"), bool):
        return entry["enabled"]
    return bool(auto())


def config(name: str) -> dict:
    """Extra settings for a connector from connectors.json, without the 'enabled' flag."""
    entry = _load().get(name)
    if not isinstance(entry, dict):
        return {}
    return {k: v for k, v in entry.items() if k != "enabled"}
