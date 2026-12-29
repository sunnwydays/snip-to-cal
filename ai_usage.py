"""Standalone AI usage checker (Claude, Codex, Antigravity) and agent alert reader.

Reads Antigravity live via `agy usage --json`, Codex live from its own app server, falling
back to the newest rate_limits snapshot in its session logs, and Claude Code live from
Anthropic using its saved login, falling back to an estimate from local JSONL logs calibrated
by ai_usage.json. A tool that isn't installed is left out, and one whose usage can't be known has no numbers and says why in "error".
Agent alerts come from ~/.claude/claude-status/*.json and yield while ai-usage-tracker runs.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import datetime as dt
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
import uuid

import win32api
import win32gui

import connectors
import windows

ROOT = Path(__file__).resolve().parent
CONFIG_FILE = ROOT / "ai_usage.json"
CACHE_FILE = ROOT / "ai_cache.json"
DISMISSED_FILE = ROOT / "ai_dismissed.json"
STALE_S = 60
CODEX_LIVE_TIMEOUT_S = 10
AWAY_S = 120        # with no key or mouse for this long you may have left, so even the chat in front alerts
TRACKER_MUTEX = r"Local\AIUsageTrackerOverlayMutex"
CREATE_NO_WINDOW = 0x08000000
SYNCHRONIZE = 0x00100000

DEFAULT_CLAUDE_CONFIG = {
    "limits": {"5h": 1840293, "7d": 368660020},
    "reset_anchors": {
        "5h": None,
        "7d": 1797210000,
        "weekly_fixed": True,
        "daily_5h_triggers": ["05:05", "10:15", "15:25", "20:35"],
    },
}

PROVIDER_LABELS = {
    "claude_code": "Claude",
    "codex": "Codex",
    "antigravity_gemini": "Antigravity",
    "antigravity_partner": "Antigravity",
}

PROVIDER_DONE_WAVS = {
    "claude_code": (
        Path(r"C:\Windows\Media\Windows Notify Messaging.wav"),
        Path(r"C:\Windows\Media\Windows Notify.wav"),
    ),
    "codex": (
        Path(r"C:\Windows\Media\Windows Notify Calendar.wav"),
        Path(r"C:\Windows\Media\Windows Notify.wav"),
    ),
    "antigravity_gemini": (
        Path(r"C:\Windows\Media\Windows Notify Email.wav"),
        Path(r"C:\Windows\Media\Windows Notify.wav"),
    ),
    "antigravity_partner": (
        Path(r"C:\Windows\Media\Windows Notify Email.wav"),
        Path(r"C:\Windows\Media\Windows Notify.wav"),
    ),
}
INPUT_WAVS = (
    Path(r"C:\Windows\Media\Windows Notify System Generic.wav"),
    Path(r"C:\Windows\Media\Windows Notify Calendar.wav"),
)

_STATUS_PRIORITY = {"needs_input": 0, "done": 1}
_VSCODE_EXES = frozenset({"code.exe", "code - insiders.exe"})
_ALT_EDITOR_EXES = frozenset({"cursor.exe", "windsurf.exe"})
_TERMINAL_EXES = frozenset({
    "windowsterminal.exe", "powershell.exe", "pwsh.exe", "cmd.exe",
    "mintty.exe", "wezterm-gui.exe", "alacritty.exe", "conemu64.exe",
    "conemu.exe", "hyper.exe",
})
_GENERIC_PROJECTS = frozenset({"", "claude", "codex", "antigravity"})
_VSCODE_SUFFIX_RE = re.compile(r"\s+-\s+Visual Studio Code(?:\s+-\s+Insiders)?\s*$", re.I)
_ALT_EDITOR_SUFFIX_RE = re.compile(r"\s+-\s+(?:Cursor|Windsurf)\s*$", re.I)
_BOILERPLATE_PREFIXES = ("<", "[request interrupted", "[image:", "role: you are", "[steer:")

_CLAUDE_USAGE_CACHE: dict[tuple[str, int, int], tuple[dict[str, tuple[tuple[int, int, int], int, float]], list[tuple[str, int, int]]]] = {}
_CLAUDE_TITLE_CACHE: dict[str, tuple[int, int, str]] = {}
_CLAUDE_SESSION_PATH_CACHE: dict[tuple[str, str], Path] = {}
_CODEX_INDEX_CACHE: dict[str, tuple[int, int, dict[str, str]]] = {}
_CODEX_DB_TITLE_CACHE: dict[tuple[str, str], tuple[int, int, str]] = {}
_CACHE_LOCK = threading.Lock()
_USAGE_CACHE: dict = {"at": 0.0, "pools": None}
_REFRESH_LOCK = threading.Lock()


def _clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, float(val)))


def _parse_iso_ts(val) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        v = float(val)
        if v > 1e12:
            v /= 1000.0
        return int(v)
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return None
        if s.isdigit():
            return _parse_iso_ts(int(s))
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            parsed = dt.datetime.fromisoformat(s)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=dt.timezone.utc)
            return int(parsed.timestamp())
        except ValueError:
            return None
    return None


def _write_json_atomic(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.stem}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def load_config(path: Path = CONFIG_FILE) -> dict:
    """Load Claude calibration config, falling back to built-in defaults."""
    cfg = {
        "limits": dict(DEFAULT_CLAUDE_CONFIG["limits"]),
        "reset_anchors": {
            **DEFAULT_CLAUDE_CONFIG["reset_anchors"],
            "daily_5h_triggers": list(DEFAULT_CLAUDE_CONFIG["reset_anchors"]["daily_5h_triggers"]),
        },
    }
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            if isinstance(raw.get("limits"), dict):
                cfg["limits"].update(raw["limits"])
            if isinstance(raw.get("reset_anchors"), dict):
                cfg["reset_anchors"].update(raw["reset_anchors"])
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg: dict, path: Path = CONFIG_FILE) -> None:
    """Persist Claude calibration config atomically."""
    _write_json_atomic(Path(path), cfg)


def fmt_reset(resets_at: int | None, now_ts: int | None = None) -> str:
    """Compact reset duration: '', '42m', '2h 30m', '2h', '1d 17h', '2d'."""
    if resets_at is None:
        return ""
    now = int(time.time() if now_ts is None else now_ts)
    diff = int(resets_at) - now
    if diff <= 0:
        return ""
    mins = diff // 60
    hours = mins // 60
    days = hours // 24
    if days >= 1:
        rem_h = hours % 24
        return f"{days}d {rem_h}h" if rem_h else f"{days}d"
    if hours >= 1:
        rem_m = mins % 60
        return f"{hours}h {rem_m}m" if rem_m else f"{hours}h"
    return f"{max(1, mins)}m"


def fmt_age(updated_at_ms: int, now_ts: float | None = None) -> str:
    """Compact relative age for an alert: 'just now', '3m ago', '2h ago'."""
    now = time.time() if now_ts is None else float(now_ts)
    diff_sec = max(0, int(now - (updated_at_ms / 1000.0)))
    if diff_sec < 45:
        return "just now"
    if diff_sec < 3600:
        return f"{max(1, diff_sec // 60)}m ago"
    return f"{diff_sec // 3600}h ago"


# ---------------------------------------------------------------- usage reading

SIGN_IN = "Sign in"
UNUSED = "Not used yet"
UNAVAILABLE = "Unavailable"
OWN_FOLDERS = {"claude-status"}     # made in .claude by this app, so no sign of Claude Code


def _pool(key: str, label: str, error: str | None = None) -> dict:
    """A provider's usage, unknown until filled in. est marks numbers worked out from logs."""
    return {
        "key": key,
        "label": label,
        "rem_5h": None,
        "resets_5h_at": None,
        "rem_7d": None,
        "resets_7d_at": None,
        "error": error,
        "est": False,
    }


def _installed(folder: Path, program: str | None) -> bool:
    """Whether a tool left its folder, or its program (None to not look) is on PATH."""
    try:
        if any(p.name not in OWN_FOLDERS for p in folder.iterdir()):
            return True
    except OSError:
        pass
    return bool(program and shutil.which(program))


def _has_logs(root: Path) -> bool:
    return next(root.rglob("*.jsonl"), None) is not None


def _claude_signed_out(cred_path: Path) -> bool:
    """True only when there is surely no login: an expired token is still signed in."""
    try:
        oauth = json.loads(cred_path.read_text(encoding="utf-8")).get("claudeAiOauth")
        return not (oauth and oauth.get("accessToken"))
    except FileNotFoundError:
        return True
    except (OSError, ValueError, AttributeError):
        return False


def _codex_signed_out(folder: Path) -> bool:
    """True only when there is surely no login. Codex can also keep it in Windows' credential store."""
    try:
        auth = json.loads((folder / "auth.json").read_text(encoding="utf-8"))
        return not any(v for k, v in auth.items() if k not in ("auth_mode", "last_refresh"))
    except FileNotFoundError:
        pass
    except (OSError, ValueError, AttributeError):
        return False
    try:
        config = (folder / "config.toml").read_text(encoding="utf-8")
    except (OSError, ValueError):
        return True
    return not re.search(r'^\s*cli_auth_credentials_store\s*=\s*["\'](?:keyring|auto)', config, re.M)


def configured() -> bool:
    """Fast local check (no subprocesses): whether Claude Code, Codex, or Antigravity is installed."""
    home = Path.home()
    return (_installed(home / ".claude", "claude")
            or _installed(home / ".codex", "codex")
            or _find_agy_bin() is not None)


def available() -> bool:
    """Whether the optional AI usage & agent alerts connector is turned on."""
    return connectors.enabled("ai_usage", auto=configured)


def _find_agy_bin(agy_bin: str | Path | None = None) -> str | None:
    if agy_bin:
        p = Path(agy_bin)
        return str(p) if p.is_file() else None
    found = shutil.which("agy")
    if found:
        return found
    candidate = Path.home() / ".gemini" / "bin" / "agy.exe"
    return str(candidate) if candidate.is_file() else None


def _read_antigravity(agy_bin: str | Path | None = None) -> dict | None:
    bin_path = _find_agy_bin(agy_bin)
    if not bin_path:
        return None
    pool = _pool("antigravity", "Antigravity")
    try:
        res = subprocess.run(
            [bin_path, "usage", "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=12,
            creationflags=CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            check=False,
        )
        if res.returncode != 0 or not res.stdout.strip():
            pool["error"] = UNAVAILABLE
            return pool
        data = json.loads(res.stdout)
        groups = ((data.get("command") or {}).get("data") or {}).get("groups") or []
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        pool["error"] = UNAVAILABLE
        return pool

    gemini_buckets = []
    for g in groups:
        if not isinstance(g, dict):
            continue
        name = str(g.get("name") or "").lower()
        buckets = g.get("buckets") or []
        if "gemini" in name:
            gemini_buckets = buckets
            break
    if not gemini_buckets:
        for g in groups:
            if not isinstance(g, dict):
                continue
            for b in g.get("buckets") or []:
                if isinstance(b, dict) and str(b.get("id") or "").startswith("gemini-"):
                    gemini_buckets.append(b)

    for b in gemini_buckets:
        if not isinstance(b, dict):
            continue
        bid = str(b.get("id") or "").lower()
        window = str(b.get("window") or "").lower()
        frac = b.get("remaining_fraction")
        reset = _parse_iso_ts(b.get("reset_time"))
        if frac is None:
            continue
        pct = _clamp(float(frac) * 100.0)
        if window == "5h" or "5h" in bid:
            pool["rem_5h"] = pct
            pool["resets_5h_at"] = reset
        elif window in ("weekly", "7d") or "weekly" in bid:
            pool["rem_7d"] = pct
            pool["resets_7d_at"] = reset

    if pool["rem_5h"] is None and pool["rem_7d"] is None:
        pool["error"] = UNAVAILABLE
    return pool


def _codex_cli() -> str | None:
    """The Codex program: CODEX_BIN, the installed one, or the one inside its VS Code extension."""
    env = os.environ.get("CODEX_BIN", "").strip()
    if env and Path(env).is_file():
        return env
    inside = Path.home().glob(".vscode/extensions/openai.chatgpt-*/bin/windows-x86_64/codex.exe")
    return shutil.which("codex") or max(map(str, inside), default=None)


def _fetch_codex_live() -> dict | None:
    """Current limits in the shape the session logs use, or None. Logs miss an early reset until Codex next runs."""
    bin_path = _codex_cli()
    if not bin_path:
        return None
    try:
        proc = subprocess.Popen([bin_path, "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                                creationflags=CREATE_NO_WINDOW if sys.platform == "win32" else 0)
    except OSError:
        return None
    timer = threading.Timer(CODEX_LIVE_TIMEOUT_S, proc.kill)    # ends the read below if Codex never answers
    timer.start()

    def send(msg: dict) -> None:
        proc.stdin.write(json.dumps(msg) + "\n")
        proc.stdin.flush()

    try:
        send({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "summon", "version": "1"}}})
        for raw in proc.stdout:
            msg = json.loads(raw)
            if msg.get("id") == 1:
                send({"method": "initialized"})
                send({"id": 2, "method": "account/rateLimits/read"})
            elif msg.get("id") == 2:
                limits = msg["result"]["rateLimits"]
                rl = {name: {"used_percent": float(limits[name]["usedPercent"]), "resets_at": limits[name].get("resetsAt")}
                      for name in ("primary", "secondary") if limits.get(name)}
                return rl or None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    finally:
        timer.cancel()
        proc.kill()
        proc.wait()
        for pipe in (proc.stdin, proc.stdout):
            try:
                pipe.close()
            except OSError:
                pass
    return None


def _read_codex(codex_root: str | Path | None = None, now_ts: int | None = None) -> dict | None:
    now = int(time.time() if now_ts is None else now_ts)
    root = Path(codex_root) if codex_root is not None else Path.home() / ".codex" / "sessions"
    if not _installed(root.parent, "codex" if codex_root is None else None):
        return None
    pool = _pool("codex", "Codex")
    if _codex_signed_out(root.parent):
        pool["error"] = SIGN_IN
        return pool

    live = _fetch_codex_live() if codex_root is None else None
    files: list[tuple[float, Path]] = []
    for dirpath, _, filenames in os.walk(root, onerror=lambda _e: None) if live is None else ():
        for fname in filenames:
            if not fname.endswith(".jsonl"):
                continue
            p = Path(dirpath) / fname
            try:
                files.append((p.stat().st_mtime, p))
            except OSError:
                continue
    files.sort(key=lambda item: item[0], reverse=True)

    latest: tuple[int, dict] | None = (now, live) if live else None
    refused = 0     # when Codex last turned a request down for being out of usage
    for _, p in files[:20]:      # read them all: Windows can leave the time old on a log Codex still has open
        try:
            with p.open("r", encoding="utf-8", errors="replace") as f:
                for raw in f:
                    limit_hit = '"usage_limit_exceeded"' in raw
                    if not limit_hit and ('"token_count"' not in raw or '"rate_limits"' not in raw):
                        continue
                    try:
                        d = json.loads(raw)
                    except ValueError:
                        continue
                    if not isinstance(d, dict):
                        continue
                    payload = d.get("payload")
                    if limit_hit and isinstance(payload, dict):
                        error = payload.get("error") if payload.get("type") == "task_complete" else payload
                        if isinstance(error, dict) and error.get("codex_error_info") == "usage_limit_exceeded":
                            refused = max(refused, _parse_iso_ts(d.get("timestamp")) or 0)
                    if not isinstance(payload, dict) or payload.get("type") != "token_count":
                        continue
                    rl = payload.get("rate_limits")
                    if not isinstance(rl, dict) or not (rl.get("primary") or rl.get("secondary")):
                        continue
                    ts = _parse_iso_ts(d.get("timestamp"))
                    if ts is None:
                        continue
                    if latest is None or ts >= latest[0]:
                        latest = (ts, rl)
        except OSError:
            continue

    if latest is None:
        pool["error"] = UNAVAILABLE if files else UNUSED
        return pool

    rl = latest[1]
    primary = rl.get("primary") if isinstance(rl.get("primary"), dict) else {}
    secondary = rl.get("secondary") if isinstance(rl.get("secondary"), dict) else {}

    p_resets = _parse_iso_ts(primary.get("resets_at"))
    if primary:
        if p_resets is not None and p_resets <= now:
            pool["rem_5h"] = 100.0
            pool["resets_5h_at"] = None
        elif primary.get("used_percent") is not None:
            pool["rem_5h"] = _clamp(100.0 - float(primary["used_percent"]))
            pool["resets_5h_at"] = p_resets

    s_resets = _parse_iso_ts(secondary.get("resets_at"))
    if secondary:
        if s_resets is not None and s_resets <= now:
            pool["rem_7d"] = 100.0
            pool["resets_7d_at"] = None
        elif secondary.get("used_percent") is not None:
            pool["rem_7d"] = _clamp(100.0 - float(secondary["used_percent"]))
            pool["resets_7d_at"] = s_resets

    # A refused request logs no 100% snapshot, so the last one stops short. The fuller window at the time is the one
    # that ran out, even if it has reset since: the other one must not take the blame.
    if refused >= latest[0]:
        then = [(float(w["used_percent"]), k, resets)
                for k, w, resets in (("5h", primary, p_resets), ("7d", secondary, s_resets))
                if w.get("used_percent") is not None and (resets or 0) > refused]
        if then:
            _, key, resets = max(then)
            if resets > now:
                pool[f"rem_{key}"] = 0.0

    if pool["rem_5h"] is None and pool["rem_7d"] is None:
        pool["error"] = UNAVAILABLE
    return pool


def _expand_daily_triggers(hhmm_list: list[str], now_ts: int, min_ts: int) -> list[int]:
    parsed: list[tuple[int, int]] = []
    for item in hhmm_list:
        if not isinstance(item, str) or ":" not in item:
            continue
        try:
            hh_s, mm_s = item.strip().split(":", 1)
            hh, mm = int(hh_s), int(mm_s)
            if 0 <= hh <= 23 and 0 <= mm <= 59:
                parsed.append((hh, mm))
        except ValueError:
            continue
    if not parsed or now_ts < min_ts:
        return []
    start_date = dt.date.fromtimestamp(max(0, min_ts - 86400))
    end_date = dt.date.fromtimestamp(now_ts)
    out: list[int] = []
    day = start_date
    while day <= end_date:
        for hh, mm in parsed:
            ts = int(dt.datetime(day.year, day.month, day.day, hh, mm).timestamp())
            if min_ts <= ts <= now_ts:
                out.append(ts)
        day += dt.timedelta(days=1)
    return out


def _resolve_fixed_window(
    timestamps: list[int],
    duration_sec: int,
    now_ts: int,
    anchor_end_ts: int | None = None,
    fixed_schedule: bool = False,
    daily_triggers: list[str] | None = None,
) -> tuple[int | None, int | None]:
    if anchor_end_ts is not None and now_ts < anchor_end_ts:
        return anchor_end_ts - duration_sec, anchor_end_ts
    if anchor_end_ts is not None and fixed_schedule:
        k = ((now_ts - anchor_end_ts) // duration_sec) + 1
        end = anchor_end_ts + k * duration_sec
        return end - duration_sec, end
    floor_ts = anchor_end_ts if anchor_end_ts is not None else max(0, now_ts - 14 * 86400)
    ev_ts = [ts for ts in timestamps if floor_ts <= ts <= now_ts]
    if daily_triggers:
        merged = sorted(ev_ts + _expand_daily_triggers(daily_triggers, now_ts, floor_ts))
    else:
        merged = ev_ts
    b_start: int | None = None
    b_end = 0
    for ts in merged:
        if ts >= b_end:
            b_start = ts
            b_end = ts + duration_sec
    if b_start is None or now_ts >= b_end:
        return None, None
    return b_start, b_end


def _parse_claude_file(path: Path, st_mtime_ns: int, st_size: int):
    key = (str(path), st_mtime_ns, st_size)
    with _CACHE_LOCK:
        cached = _CLAUDE_USAGE_CACHE.get(key)
    if cached is not None:
        return cached

    events: dict[str, tuple[tuple[int, int, int], int, float]] = {}
    rejected: list[tuple[str, int, int]] = []
    fallback_session = path.stem

    try:
        with path.open("r", encoding="utf-8", errors="replace") as f:
            for line_no, raw in enumerate(f, start=1):
                if '"usage"' not in raw and '"quotaLimits"' not in raw:
                    continue
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(d, dict):
                    continue

                ts = _parse_iso_ts(d.get("timestamp"))
                ql = d.get("quotaLimits")
                if isinstance(ql, dict) and ql.get("status") == "rejected" and ql.get("resetsAt"):
                    r_ts = _parse_iso_ts(ql.get("resetsAt"))
                    r_type = str(ql.get("rateLimitType") or "").strip().lower()
                    if r_ts is not None and r_type:
                        rejected.append((r_type, r_ts, ts or 0))

                msg = d.get("message")
                if not isinstance(msg, dict):
                    continue
                usage = msg.get("usage")
                if not isinstance(usage, dict) or ts is None:
                    continue

                in_tok = int(usage.get("input_tokens") or 0)
                cw = int(usage.get("cache_creation_input_tokens") or 0)
                cr = int(usage.get("cache_read_input_tokens") or 0)
                out_tok = int(usage.get("output_tokens") or 0)
                total = in_tok + cw + cr + out_tok
                if total <= 0:
                    continue

                session_id = str(d.get("sessionId") or fallback_session)
                msg_id = msg.get("id")
                dedup_key = str(msg_id) if msg_id else f"{session_id}:{d.get('uuid') or line_no}"
                weighted = in_tok + 1.25 * cw + 0.1 * cr + 5.0 * out_tok
                rank = (out_tok, total, ts)
                prev = events.get(dedup_key)
                if prev is None or rank >= prev[0]:
                    events[dedup_key] = (rank, ts, weighted)
    except OSError:
        return {}, []

    result = (events, rejected)
    with _CACHE_LOCK:
        _CLAUDE_USAGE_CACHE[key] = result
    return result


CLAUDE_USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
CLAUDE_LIVE_MIN_S = 60
CLAUDE_LIVE_KEEP_S = 900
_CLAUDE_LIVE: dict[str, tuple[float, float, dict | None]] = {}  # path: (tried, got, windows)


def _fetch_claude_live(cred_path: Path) -> dict | None:
    """Account-wide usage as {'5h': (used_pct, resets_at), '7d': ...}, or None.

    Only reads Claude Code's token: refreshing it here could log Claude Code out.
    """
    now = time.time()
    tried, got, last = _CLAUDE_LIVE.get(str(cred_path), (0.0, 0.0, None))
    if now - tried >= CLAUDE_LIVE_MIN_S:
        tried = now
        try:
            oauth = json.loads(cred_path.read_text(encoding="utf-8"))["claudeAiOauth"]
            if float(oauth.get("expiresAt") or 0) / 1000 > now:
                req = urllib.request.Request(CLAUDE_USAGE_URL, headers={
                    "Authorization": f"Bearer {oauth['accessToken']}",
                    "anthropic-beta": "oauth-2025-04-20",
                })
                with urllib.request.urlopen(req, timeout=8) as resp:
                    data = json.load(resp)
                last = {
                    key: (float(data[name]["utilization"]), _parse_iso_ts(data[name].get("resets_at")))
                    for key, name in (("5h", "five_hour"), ("7d", "seven_day"))
                }
                got = now
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        _CLAUDE_LIVE[str(cred_path)] = (tried, got, last)
    return last if now - got < CLAUDE_LIVE_KEEP_S else None


def _read_claude(
    claude_root: str | Path | None = None,
    now_ts: int | None = None,
    config_path: Path = CONFIG_FILE,
) -> dict | None:
    now = int(time.time() if now_ts is None else now_ts)
    root = Path(claude_root) if claude_root is not None else Path.home() / ".claude" / "projects"
    if not _installed(root.parent, "claude" if claude_root is None else None):
        return None
    pool = _pool("claude", "Claude")
    cred_path = root.parent / ".credentials.json"
    if _claude_signed_out(cred_path):
        pool["error"] = SIGN_IN
        return pool
    live = _fetch_claude_live(cred_path)
    if live:
        for key, (used, resets_at) in live.items():
            if resets_at is not None and resets_at <= now:
                used, resets_at = 0.0, None
            pool[f"rem_{key}"] = _clamp(100.0 - used)
            pool[f"resets_{key}_at"] = resets_at
        return pool
    cfg = load_config(config_path)
    limits = cfg.get("limits") or DEFAULT_CLAUDE_CONFIG["limits"]
    anc = cfg.get("reset_anchors") or DEFAULT_CLAUDE_CONFIG["reset_anchors"]
    lim_5h = max(1.0, float(limits.get("5h") or DEFAULT_CLAUDE_CONFIG["limits"]["5h"]))
    lim_7d = max(1.0, float(limits.get("7d") or DEFAULT_CLAUDE_CONFIG["limits"]["7d"]))
    a5 = int(anc["5h"]) if anc.get("5h") is not None else None
    a7 = int(anc["7d"]) if anc.get("7d") is not None else None
    weekly_fixed = bool(anc.get("weekly_fixed", True))
    daily_5h = anc.get("daily_5h_triggers") or []

    cutoff = now - 15 * 86400
    merged: dict[str, tuple[tuple[int, int, int], int, float]] = {}
    rejected_all: list[tuple[str, int, int]] = []

    for dirpath, _, filenames in os.walk(root, onerror=lambda _e: None):
        for fname in filenames:
            if not fname.endswith(".jsonl"):
                continue
            p = Path(dirpath) / fname
            try:
                st = p.stat()
            except OSError:
                continue
            if st.st_mtime < cutoff:
                continue
            ev_map, rej = _parse_claude_file(p, st.st_mtime_ns, st.st_size)
            for dk, val in ev_map.items():
                prev = merged.get(dk)
                if prev is None or val[0] >= prev[0]:
                    merged[dk] = val
            rejected_all.extend(rej)

    if not merged and not rejected_all:     # nothing to estimate from, which isn't the same as nothing used
        pool["error"] = UNAVAILABLE if _has_logs(root) else UNUSED
        return pool
    pool["est"] = True

    # A logged rejection gives a real 5h reset time: nothing before it counts in the next window.
    last_5h = max((r for t, r, _ in rejected_all if t == "five_hour"), default=None)
    if last_5h is not None:
        a5 = max(a5 or 0, last_5h)

    evs = sorted(((ts, w) for _, ts, w in merged.values()), key=lambda item: item[0])
    ts_list = [ts for ts, _ in evs]

    s5, e5 = _resolve_fixed_window(ts_list, 5 * 3600, now, anchor_end_ts=a5, fixed_schedule=False, daily_triggers=daily_5h)
    s7, e7 = _resolve_fixed_window(ts_list, 7 * 86400, now, anchor_end_ts=a7, fixed_schedule=weekly_fixed)

    w_5h = sum(w for t, w in evs if s5 is not None and s5 <= t <= now + 60)
    w_7d = sum(w for t, w in evs if s7 is not None and s7 <= t <= now + 60)

    pool["rem_5h"] = _clamp(100.0 - (w_5h / lim_5h) * 100.0)
    pool["resets_5h_at"] = e5 if w_5h > 0 else None
    pool["rem_7d"] = _clamp(100.0 - (w_7d / lim_7d) * 100.0)
    pool["resets_7d_at"] = e7 if w_7d > 0 else None

    # Smart 0% snap from server-logged quotaLimits rejections still in effect.
    latest_rej: dict[str, tuple[int, int]] = {}
    for r_type, resets_at, logged_at in rejected_all:
        if resets_at <= now:
            continue
        prev = latest_rej.get(r_type)
        if prev is None or resets_at > prev[0] or (resets_at == prev[0] and logged_at > prev[1]):
            latest_rej[r_type] = (resets_at, logged_at)

    if "five_hour" in latest_rej:
        pool["rem_5h"] = 0.0
        pool["resets_5h_at"] = latest_rej["five_hour"][0]
    if "seven_day" in latest_rej:
        pool["rem_7d"] = 0.0
        pool["resets_7d_at"] = latest_rej["seven_day"][0]

    return pool


def read_usage(
    provider: str = "all",
    *,
    now_ts: int | None = None,
    claude_root: str | Path | None = None,
    codex_root: str | Path | None = None,
    agy_bin: str | Path | None = None,
    config_path: Path = CONFIG_FILE,
) -> list[dict]:
    """Usage pool dicts for 'all' or one provider, without the tools that aren't installed."""
    now = int(time.time() if now_ts is None else now_ts)
    want = (provider or "all").strip().lower()
    if want == "claude":
        found = [_read_claude(claude_root, now, config_path)]
    elif want == "codex":
        found = [_read_codex(codex_root, now)]
    elif want == "antigravity":
        found = [_read_antigravity(agy_bin)]
    else:
        ag_box: list[dict | None] = []
        t = threading.Thread(target=lambda: ag_box.append(_read_antigravity(agy_bin)), daemon=True)
        t.start()
        found = [_read_claude(claude_root, now, config_path), _read_codex(codex_root, now)]
        t.join(timeout=13)
        found.append(ag_box[0] if ag_box else _pool("antigravity", "Antigravity", UNAVAILABLE))
    return [p for p in found if p]


def _apply_expiry(pools: list[dict], now_ts: int) -> list[dict]:
    out = []
    for p in pools:
        cp = dict(p)
        if cp.get("error") is None:
            r5 = cp.get("resets_5h_at")
            if r5 is not None and int(r5) <= now_ts:
                cp["rem_5h"] = 100.0
                cp["resets_5h_at"] = None
            r7 = cp.get("resets_7d_at")
            if r7 is not None and int(r7) <= now_ts:
                cp["rem_7d"] = 100.0
                cp["resets_7d_at"] = None
        out.append(cp)
    return out


def load_disk_cache(path: Path = CACHE_FILE) -> tuple[list[dict] | None, float]:
    """Load last saved AI usage pools and capture epoch from disk."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        pools = raw.get("pools")
        at = float(raw.get("at") or 0.0)
        if isinstance(pools, list) and all(isinstance(p, dict) and "key" in p for p in pools):
            return pools, at
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return None, 0.0


def save_disk_cache(pools: list[dict], at: float, path: Path = CACHE_FILE) -> None:
    try:
        _write_json_atomic(Path(path), {"at": float(at), "pools": pools})
    except OSError:
        pass


def has_cached_usage(cache_path: Path = CACHE_FILE) -> bool:
    """True if memory or disk cache already holds AI usage pools (warms memory on disk hit)."""
    with _CACHE_LOCK:
        if _USAGE_CACHE["pools"] is not None:
            return True
    disk_pools, disk_at = load_disk_cache(cache_path)
    if disk_pools is not None:
        with _CACHE_LOCK:
            if _USAGE_CACHE["pools"] is None:
                _USAGE_CACHE["pools"] = disk_pools
                _USAGE_CACHE["at"] = disk_at
        return True
    return False


def get_cached_usage(*, now_ts: int | None = None, cache_path: Path = CACHE_FILE) -> tuple[list[dict] | None, float]:
    """Return (pools_with_expiry_applied, age_seconds) from memory or disk cache."""
    now = int(time.time() if now_ts is None else now_ts)
    with _CACHE_LOCK:
        pools = _USAGE_CACHE["pools"]
        at = _USAGE_CACHE["at"]
    if pools is None:
        disk_pools, disk_at = load_disk_cache(cache_path)
        if disk_pools is not None:
            with _CACHE_LOCK:
                if _USAGE_CACHE["pools"] is None:
                    _USAGE_CACHE["pools"] = disk_pools
                    _USAGE_CACHE["at"] = disk_at
                pools = _USAGE_CACHE["pools"]
                at = _USAGE_CACHE["at"]
    if pools is None:
        return None, float("inf")
    return _apply_expiry(pools, now), max(0.0, time.time() - at)


def refresh_cache(*, min_age_s: float = 0.0, cache_path: Path = CACHE_FILE) -> list[dict]:
    """Fetch fresh usage for every installed tool (coalesced) and persist to memory + disk cache."""
    with _REFRESH_LOCK:
        now_f = time.time()
        with _CACHE_LOCK:
            cached_pools = _USAGE_CACHE["pools"]
            cached_at = _USAGE_CACHE["at"]
        if min_age_s > 0 and cached_pools is not None and (now_f - cached_at) < min_age_s:
            return _apply_expiry(cached_pools, int(now_f))
        pools = read_usage("all")
        at = time.time()
        with _CACHE_LOCK:
            _USAGE_CACHE["pools"] = pools
            _USAGE_CACHE["at"] = at
        save_disk_cache(pools, at, cache_path)
        return _apply_expiry(pools, int(at))


def pools_signature(pools: list[dict]) -> tuple:
    """Comparable key of visible ring numbers/resets to skip no-op redraws."""
    return tuple(
        (
            p.get("key"),
            None if p.get("rem_5h") is None else round(float(p["rem_5h"])),
            p.get("resets_5h_at"),
            None if p.get("rem_7d") is None else round(float(p["rem_7d"])),
            p.get("resets_7d_at"),
            p.get("error"),
            p.get("est"),
        )
        for p in pools
    )


# ---------------------------------------------------------------- presence & alerts

def default_status_dir() -> Path:
    override = os.environ.get("CLAUDE_STATUS_DIR", "").strip()
    if override:
        return Path(override)
    return Path.home() / ".claude" / "claude-status"


def tracker_is_running() -> bool:
    """True when AI Usage Tracker holds its single-instance Windows mutex."""
    if sys.platform != "win32":
        return False
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        k32.OpenMutexW.restype = wintypes.HANDLE
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        handle = k32.OpenMutexW(SYNCHRONIZE, False, TRACKER_MUTEX)
        if handle:
            k32.CloseHandle(handle)
            return True
        return False
    except OSError:
        return False


def claim_presence(status_dir: Path | None = None, sound_enabled: bool = True) -> bool:
    """Publish Summon PID to _overlay.json so hooks don't double-play chimes. Yields to tracker."""
    if tracker_is_running():
        return False
    root = Path(status_dir) if status_dir is not None else default_status_dir()
    payload = {
        "pid": os.getpid(),
        "sound_enabled": bool(sound_enabled),
        "source": "summon",
        "updated_at_ms": int(time.time() * 1000),
    }
    try:
        _write_json_atomic(root / "_overlay.json", payload)
        return True
    except OSError:
        return False


def clear_presence(status_dir: Path | None = None) -> None:
    """Remove _overlay.json on exit only if Summon currently owns it."""
    root = Path(status_dir) if status_dir is not None else default_status_dir()
    p = root / "_overlay.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("pid") == os.getpid():
            p.unlink(missing_ok=True)
    except (OSError, ValueError):
        pass


def load_dismissed(path: Path = DISMISSED_FILE) -> dict[str, int]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, int] = {}
    for k, v in raw.items():
        try:
            out[str(k)] = int(v)
        except (TypeError, ValueError):
            continue
    return out


def save_dismissed(
    dismissed: dict[str, int],
    path: Path = DISMISSED_FILE,
    max_age_sec: int = 24 * 3600,
    now_ts: float | None = None,
) -> None:
    now = time.time() if now_ts is None else float(now_ts)
    cutoff_ms = int((now - max_age_sec) * 1000)
    pruned = {str(k): int(v) for k, v in dismissed.items() if int(v) >= cutoff_ms}
    try:
        _write_json_atomic(Path(path), pruned)
    except OSError:
        pass


def is_distinct_title(title: str, project: str) -> bool:
    t = " ".join(str(title or "").split()).lower()
    if not t:
        return False
    p = " ".join(str(project or "").split()).lower()
    if not p:
        return True
    if t == p:
        return False
    if p.endswith("…"):
        prefix = p[:-1].strip()
        if prefix and t.startswith(prefix):
            return False
    return True


def _clean_snippet(text: str, max_len: int = 60) -> str:
    clean = " ".join(str(text or "").split())
    if not clean or any(clean.lower().startswith(p) for p in _BOILERPLATE_PREFIXES):
        return ""
    return clean if len(clean) <= max_len else clean[: max_len - 1] + "…"


def _extract_claude_title(jsonl_path: Path) -> str:
    try:
        st = jsonl_path.stat()
    except OSError:
        return ""
    cache_key = str(jsonl_path)
    with _CACHE_LOCK:
        cached = _CLAUDE_TITLE_CACHE.get(cache_key)
    if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
        return cached[2]

    custom_title = ai_title = summary = first_user = ""
    try:
        with jsonl_path.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                if (
                    '"custom-title"' not in line
                    and '"ai-title"' not in line
                    and '"summary"' not in line
                    and (first_user or '"user"' not in line)
                ):
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(obj, dict):
                    continue
                rt = obj.get("type")
                if rt == "custom-title":
                    val = str(obj.get("customTitle") or obj.get("title") or "").strip()
                    if val:
                        custom_title = val
                elif rt == "ai-title":
                    val = str(obj.get("aiTitle") or obj.get("title") or "").strip()
                    if val:
                        ai_title = val
                elif rt == "summary":
                    val = str(obj.get("summary") or "").strip()
                    if val:
                        summary = val
                elif rt == "user" and not first_user:
                    msg = obj.get("message")
                    if isinstance(msg, dict):
                        content = msg.get("content")
                        if isinstance(content, list):
                            txt = " ".join(
                                str(b.get("text") or "")
                                for b in content
                                if isinstance(b, dict) and b.get("type") == "text"
                            )
                        elif isinstance(content, str):
                            txt = content
                        else:
                            txt = ""
                        snip = _clean_snippet(txt)
                        if snip:
                            first_user = snip
    except OSError:
        return ""

    title = " ".join((custom_title or ai_title or summary or first_user).split())
    with _CACHE_LOCK:
        _CLAUDE_TITLE_CACHE[cache_key] = (st.st_mtime_ns, st.st_size, title)
    return title


def _find_claude_jsonl(projects_dir: Path, session_id: str, cwd: str) -> Path | None:
    if not session_id or not projects_dir.exists():
        return None
    ck = (str(projects_dir), session_id)
    with _CACHE_LOCK:
        cached = _CLAUDE_SESSION_PATH_CACHE.get(ck)
    if cached is not None and cached.exists():
        return cached

    if cwd:
        encoded = re.sub(r"[^a-zA-Z0-9-]", "-", cwd)
        cand = projects_dir / encoded / f"{session_id}.jsonl"
        if cand.is_file():
            with _CACHE_LOCK:
                _CLAUDE_SESSION_PATH_CACHE[ck] = cand
            return cand
    try:
        for sub in projects_dir.iterdir():
            if not sub.is_dir():
                continue
            cand = sub / f"{session_id}.jsonl"
            if cand.is_file():
                with _CACHE_LOCK:
                    _CLAUDE_SESSION_PATH_CACHE[ck] = cand
                return cand
    except OSError:
        return None
    return None


def _enrich_claude_titles(alerts: list[dict], projects_dir: Path) -> list[dict]:
    if not projects_dir.exists():
        return alerts
    for a in alerts:
        if a["provider"] == "claude_code" and not a["title"]:
            fp = _find_claude_jsonl(projects_dir, a["session_id"], a["cwd"])
            if fp is not None:
                t = _extract_claude_title(fp)
                if t:
                    a["title"] = t
    return alerts


def _read_codex_index(index_path: Path) -> dict[str, str]:
    try:
        st = index_path.stat()
    except OSError:
        return {}
    key = str(index_path)
    with _CACHE_LOCK:
        cached = _CODEX_INDEX_CACHE.get(key)
    if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
        return cached[2]

    mapping: dict[str, str] = {}
    try:
        with index_path.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    tid = str(obj.get("id") or "").strip()
                    tname = " ".join(str(obj.get("thread_name") or "").split())
                    if tid and tname:
                        mapping[tid] = tname
    except OSError:
        return {}
    with _CACHE_LOCK:
        _CODEX_INDEX_CACHE[key] = (st.st_mtime_ns, st.st_size, mapping)
    return mapping


def _enrich_codex_titles(alerts: list[dict], codex_dir: Path) -> list[dict]:
    if not codex_dir.exists():
        return alerts
    needed = []
    for a in alerts:
        if a["provider"] == "codex" and not a["title"]:
            sid = a["session_id"]
            tid = sid[6:] if sid.startswith("codex:") else sid
            if tid:
                needed.append(tid)
    if not needed:
        return alerts

    resolved: dict[str, str] = {}
    idx_path = codex_dir / "session_index.jsonl"
    if idx_path.exists():
        idx = _read_codex_index(idx_path)
        for tid in needed:
            if tid in idx:
                resolved[tid] = idx[tid]

    remaining = [tid for tid in dict.fromkeys(needed) if tid not in resolved]
    if remaining:
        db_files: list[tuple[int, int, Path]] = []
        try:
            for p in codex_dir.glob("state_*.sqlite"):
                try:
                    st = p.stat()
                    db_files.append((st.st_mtime_ns, st.st_size, p))
                except OSError:
                    continue
        except OSError:
            pass
        db_files.sort(key=lambda item: item[0], reverse=True)

        for mtime_ns, size, db_path in db_files:
            if not remaining:
                break
            db_key = str(db_path)
            uncached: list[str] = []
            with _CACHE_LOCK:
                for tid in remaining:
                    ce = _CODEX_DB_TITLE_CACHE.get((db_key, tid))
                    if ce and ce[0] == mtime_ns and ce[1] == size:
                        if ce[2]:
                            resolved[tid] = ce[2]
                    else:
                        uncached.append(tid)
            if uncached:
                try:
                    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=0.05)
                except (sqlite3.Error, OSError):
                    continue
                try:
                    ph = ",".join("?" for _ in uncached)
                    found: dict[str, str] = {}
                    try:
                        rows = conn.execute(
                            f"SELECT id, name, title, first_user_message FROM threads WHERE id IN ({ph})",
                            uncached,
                        ).fetchall()
                        for r_id, r_name, r_title, r_first in rows:
                            val = (
                                " ".join(str(r_name or "").split())
                                or " ".join(str(r_title or "").split())
                                or _clean_snippet(str(r_first or ""))
                            )
                            if r_id:
                                found[str(r_id)] = val
                    except sqlite3.Error:
                        try:
                            rows = conn.execute(
                                f"SELECT id, title, first_user_message FROM threads WHERE id IN ({ph})",
                                uncached,
                            ).fetchall()
                            for r_id, r_title, r_first in rows:
                                val = (
                                    " ".join(str(r_title or "").split())
                                    or _clean_snippet(str(r_first or ""))
                                )
                                if r_id:
                                    found[str(r_id)] = val
                        except sqlite3.Error:
                            pass
                    with _CACHE_LOCK:
                        for tid in uncached:
                            val = found.get(tid, "")
                            _CODEX_DB_TITLE_CACHE[(db_key, tid)] = (mtime_ns, size, val)
                            if val:
                                resolved[tid] = val
                finally:
                    try:
                        conn.close()
                    except sqlite3.Error:
                        pass
            remaining = [tid for tid in remaining if tid not in resolved]

    for a in alerts:
        if a["provider"] == "codex" and not a["title"]:
            sid = a["session_id"]
            tid = sid[6:] if sid.startswith("codex:") else sid
            if tid in resolved:
                a["title"] = resolved[tid]
    return alerts


def _filter_and_enrich_ag(alerts: list[dict], ag_db_paths: list[Path] | tuple[Path, ...]) -> list[dict]:
    if not any(a["provider"].startswith("antigravity_") for a in alerts):
        return alerts
    dbs = [Path(p) for p in ag_db_paths if Path(p).exists()]
    if not dbs:
        return alerts
    ag_ids = {
        a["conversation_id"]
        for a in alerts
        if a["provider"].startswith("antigravity_") and a.get("conversation_id")
    }
    if not ag_ids:
        return alerts

    subagent_ids: set[str] = set()
    titles: dict[str, str] = {}
    id_list = list(ag_ids)
    ph = ",".join("?" for _ in id_list)

    for db_path in dbs:
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=0.05)
        except (sqlite3.Error, OSError):
            continue
        try:
            try:
                for (cid,) in conn.execute(
                    f"SELECT conversation_id FROM conversation_parents WHERE conversation_id IN ({ph})",
                    id_list,
                ):
                    if cid:
                        subagent_ids.add(str(cid))
            except sqlite3.Error:
                pass
            try:
                for cid, title, depth, parent in conn.execute(
                    f"SELECT conversation_id, title, nesting_depth, parent_conversation_id "
                    f"FROM conversation_summaries WHERE conversation_id IN ({ph})",
                    id_list,
                ):
                    cs = str(cid or "")
                    if not cs:
                        continue
                    if (depth and int(depth) > 0) or str(parent or "").strip():
                        subagent_ids.add(cs)
                    elif str(title or "").strip() and cs not in titles:
                        titles[cs] = str(title).strip()
            except sqlite3.Error:
                pass
        finally:
            try:
                conn.close()
            except sqlite3.Error:
                pass

    out: list[dict] = []
    for a in alerts:
        if a["provider"].startswith("antigravity_"):
            cid = a.get("conversation_id") or ""
            if cid and cid in subagent_ids:
                continue
            if cid and cid in titles:
                a["title"] = titles[cid]
                if a["project"] == "Antigravity":
                    t = titles[cid]
                    a["project"] = t if len(t) <= 24 else t[:23] + "…"
        out.append(a)
    return out


def _current_name(project: str, cwd: str) -> str:
    """The project's name now. A chat started before its folder was renamed keeps reporting the old one, so when that
    folder is gone, look the old name up in project_names.json."""
    if not cwd or os.path.isdir(cwd):
        return project
    import repos        # it imports actions, which imports this file
    return repos._names().get(windows._plain(project), project)


def read_alerts(
    dismissed: dict[str, int] | None = None,
    *,
    status_dir: Path | None = None,
    now_ts: float | None = None,
    done_ttl_sec: int = 900,
    needs_input_ttl_sec: int = 1800,
    ag_db_paths: list[Path] | tuple[Path, ...] | None = None,
    claude_projects_dir: Path | None = None,
    codex_dir: Path | None = None,
) -> list[dict]:
    """Read active, undismissed 'needs_input' and 'done' agent alerts sorted by priority."""
    root = Path(status_dir) if status_dir is not None else default_status_dir()
    if not root.exists():
        return []
    dismissed_map = dismissed or {}
    now = time.time() if now_ts is None else float(now_ts)
    now_ms = int(now * 1000)

    alerts: list[dict] = []
    try:
        entries = list(root.glob("*.json"))
    except OSError:
        return []

    for fp in entries:
        if fp.name.startswith("_"):
            continue
        try:
            raw = json.loads(fp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(raw, dict):
            continue

        status = str(raw.get("status") or "").strip()
        if status not in _STATUS_PRIORITY:
            continue

        try:
            if raw.get("updated_at_ms") is not None:
                ts_ms = int(raw["updated_at_ms"])
            elif raw.get("updated_at") is not None:
                ts_ms = int(float(raw["updated_at"]) * 1000)
            else:
                continue
        except (TypeError, ValueError):
            continue

        if (now_ms - ts_ms) > (done_ttl_sec if status == "done" else needs_input_ttl_sec) * 1000:
            continue

        provider = str(raw.get("provider") or "claude_code").strip()
        if provider not in PROVIDER_LABELS:
            provider = "claude_code"

        sid = str(raw.get("session_id") or fp.stem).strip() or fp.stem
        if int(dismissed_map.get(sid, 0)) >= ts_ms:
            continue

        default_proj = PROVIDER_LABELS[provider]
        conv_id = str(raw.get("conversation_id") or "").strip()
        if not conv_id and sid.startswith("ag:"):
            conv_id = sid[3:]

        alerts.append({
            "session_id": sid,
            "provider": provider,
            "provider_label": PROVIDER_LABELS[provider],
            "source": str(raw.get("source") or "").strip(),
            "conversation_id": conv_id,
            "cwd": str(raw.get("cwd") or "").strip(),
            "project": _current_name(str(raw.get("project") or "").strip(), str(raw.get("cwd") or "").strip()) or default_proj,
            "title": str(raw.get("title") or "").strip(),
            "status": status,
            "message": str(raw.get("message") or "").strip(),
            "updated_at_ms": ts_ms,
        })

    is_default = status_dir is None or Path(status_dir) == default_status_dir()
    if ag_db_paths is None and is_default:
        home = Path.home()
        ag_db_paths = (
            home / ".gemini" / "antigravity" / "conversation_summaries.db",
            home / ".gemini" / "antigravity-ide" / "conversation_summaries.db",
        )
    if ag_db_paths is not None:
        alerts = _filter_and_enrich_ag(alerts, ag_db_paths)

    if claude_projects_dir is None and is_default:
        claude_projects_dir = Path.home() / ".claude" / "projects"
    if claude_projects_dir is not None:
        alerts = _enrich_claude_titles(alerts, Path(claude_projects_dir))

    if codex_dir is None and is_default:
        codex_dir = Path.home() / ".codex"
    if codex_dir is not None:
        alerts = _enrich_codex_titles(alerts, Path(codex_dir))

    alerts.sort(key=lambda a: (_STATUS_PRIORITY.get(a["status"], 99), -a["updated_at_ms"]))
    return alerts


def play_chime(status: str = "done", provider: str = "claude_code") -> bool:
    """Play a distinct non-blocking Windows notification chime for the event/provider."""
    if sys.platform != "win32":
        return False
    try:
        import winsound
    except ImportError:
        return False
    candidates = INPUT_WAVS if status == "needs_input" else PROVIDER_DONE_WAVS.get(provider, PROVIDER_DONE_WAVS["claude_code"])
    for wav in candidates:
        if wav.exists():
            try:
                winsound.PlaySound(
                    str(wav),
                    winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
                )
                return True
            except RuntimeError:
                continue
    try:
        winsound.MessageBeep(winsound.MB_ICONASTERISK if status == "needs_input" else winsound.MB_OK)
        return True
    except RuntimeError:
        return False


def _strip_editor_suffix(title: str, suffix_re: re.Pattern) -> str | None:
    s = str(title or "").strip()
    if not s or not suffix_re.search(s):
        return None
    rest = suffix_re.sub("", s).strip()
    if not rest:
        return None
    seg = rest.rsplit(" - ", 1)[-1].strip()
    for _ in range(3):
        prev = seg
        seg = re.sub(r"\s*\[[^\]]+\]$", "", seg).strip()
        seg = re.sub(r"\s*\(Workspace\)$", "", seg, flags=re.I).strip()
        if seg == prev:
            break
    return seg or None


def _ws_matches(ws: str, session: dict) -> bool:
    ws_low = str(ws or "").strip().lower()
    if not ws_low:
        return False
    if str(session.get("project") or "").strip().lower() == ws_low:
        return True
    cwd = str(session.get("cwd") or "").strip()
    if not cwd:
        return False
    generic = {"users", "home", "documents", "desktop", "downloads", Path.home().name.strip().lower()}
    cur = PureWindowsPath(cwd)
    for _ in range(2):
        parent = cur.parent
        if parent == cur:
            break
        pname = parent.name.strip().lower()
        if pname and pname not in generic and pname == ws_low:
            return True
        cur = parent
    return False


def _title_has_token(title: str, token: str) -> bool:
    low = str(title or "").lower()
    tok = str(token or "").strip().lower()
    if not low or len(tok) < 2:
        return False
    if "\\" in tok or "/" in tok:
        return tok in low
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(tok)}(?![a-z0-9])", low))


def _score_ag_title(win_title: str, cand: str) -> int:
    w = " ".join(str(win_title or "").split()).lower()
    c = " ".join(str(cand or "").split()).lower()
    if not w or not c:
        return 0
    if w == c:
        return 100
    wp, cp = w.rstrip(".…").strip(), c.rstrip(".…").strip()
    if (len(wp) >= 6 and c.startswith(wp)) or (len(cp) >= 6 and w.startswith(cp)):
        return 90
    if len(c) >= 3 and c in w:
        return 70
    return 0


def _enumerate_windows() -> list[dict]:
    if sys.platform != "win32":
        return []
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    u32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    u32.EnumWindows.restype = wintypes.BOOL
    u32.IsWindowVisible.argtypes = [wintypes.HWND]
    u32.IsWindowVisible.restype = wintypes.BOOL
    u32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    u32.GetWindowTextLengthW.restype = ctypes.c_int
    u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u32.GetWindowTextW.restype = ctypes.c_int
    u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    u32.GetWindowThreadProcessId.restype = wintypes.DWORD
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL

    exe_cache: dict[int, str] = {}
    out: list[dict] = []

    def cb(hwnd, _lp):
        if not u32.IsWindowVisible(hwnd):
            return True
        length = u32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        u32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value
        if not title:
            return True
        pid = wintypes.DWORD(0)
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        pv = int(pid.value)
        exe = exe_cache.get(pv)
        if exe is None:
            exe = ""
            if pv:
                hp = k32.OpenProcess(0x1000, False, pv)
                if hp:
                    try:
                        eb = ctypes.create_unicode_buffer(512)
                        sz = wintypes.DWORD(512)
                        if k32.QueryFullProcessImageNameW(hp, 0, eb, ctypes.byref(sz)):
                            exe = os.path.basename(eb.value).lower()
                    finally:
                        k32.CloseHandle(hp)
            exe_cache[pv] = exe
        out.append({"hwnd": int(hwnd), "exe": exe, "title": title})
        return True

    cb_ref = WNDENUMPROC(cb)
    u32.EnumWindows(cb_ref, 0)
    return out


def find_session_hwnd(session: dict, win_list: list[dict] | None = None) -> int | None:
    """Return the best matching top-level HWND for an agent alert."""
    wins = win_list if win_list is not None else _enumerate_windows()
    if not session or not wins:
        return None
    provider = str(session.get("provider") or "claude_code")
    source = str(session.get("source") or "")
    project = str(session.get("project") or "").strip()
    cwd = str(session.get("cwd") or "").strip()
    ag_title = str(session.get("title") or "").strip()
    specific = bool(project and project.lower() not in _GENERIC_PROJECTS)

    best_score = 0
    best_hwnd = None
    for w in wins:
        hwnd = w.get("hwnd")
        if not hwnd:
            continue
        exe = str(w.get("exe") or "").lower()
        title = str(w.get("title") or "")
        score = 0

        if provider.startswith("antigravity_") and source != "CLI":
            # The VS Code extension keeps its chats in the app's folder, so the hook calls both of them "App"
            if exe == "antigravity.exe" and source != "VS Code":
                if ag_title:
                    score = max(score, _score_ag_title(title, ag_title))
                if specific:
                    score = max(score, _score_ag_title(title, project))
                if score == 0:
                    score = 40
            elif exe in _VSCODE_EXES:
                ws = _strip_editor_suffix(title, _VSCODE_SUFFIX_RE)
                if ws:
                    if specific and ws.lower() == project.lower():
                        score = 100
                    elif _ws_matches(ws, session):
                        score = 85
                elif specific and _title_has_token(title, project):
                    score = 60
                if score == 0 and not specific and not cwd:
                    score = 30
                if source != "VS Code":     # an app window showing this chat is surer than a folder's name
                    score -= 35
        elif provider.startswith("antigravity_") and source == "CLI":
            if exe in _TERMINAL_EXES:
                if (specific and _title_has_token(title, project)) or (cwd and cwd.lower() in title.lower()):
                    score = 90
                elif _title_has_token(title, "antigravity") or _title_has_token(title, "agy"):
                    score = 70
                else:
                    score = 25
            elif exe in _VSCODE_EXES:
                ws = _strip_editor_suffix(title, _VSCODE_SUFFIX_RE)
                if ws and _ws_matches(ws, session):
                    score = 85
        elif provider in ("claude_code", "codex"):
            kw = "claude" if provider == "claude_code" else "codex"
            if exe in _VSCODE_EXES:
                ws = _strip_editor_suffix(title, _VSCODE_SUFFIX_RE)
                if ws:
                    if specific and ws.lower() == project.lower():
                        score = 100 + (5 if _title_has_token(title, kw) else 0)
                    elif _ws_matches(ws, session):
                        score = 85 + (5 if _title_has_token(title, kw) else 0)
                elif not specific and not cwd:
                    score = 45 if _title_has_token(title, kw) else 25
            elif exe in _ALT_EDITOR_EXES:
                ws = _strip_editor_suffix(title, _ALT_EDITOR_SUFFIX_RE)
                if ws:
                    if specific and ws.lower() == project.lower():
                        score = 95 + (5 if _title_has_token(title, kw) else 0)
                    elif _ws_matches(ws, session):
                        score = 80 + (5 if _title_has_token(title, kw) else 0)
            elif exe in _TERMINAL_EXES:
                if (specific and _title_has_token(title, project)) or (cwd and cwd.lower() in title.lower()):
                    score = 90 + (5 if _title_has_token(title, kw) else 0)
                elif _title_has_token(title, kw):
                    score = 65
                elif not specific and not cwd:
                    score = 20
            elif provider == "claude_code" and exe == "claude.exe":
                score = 50
            elif provider == "codex" and exe == "codex.exe":
                score = 95 if specific and _title_has_token(title, project) else 45

        if score > best_score:
            best_score = score
            best_hwnd = int(hwnd)
    return best_hwnd


def _tab_shows(tab: str, chat: str) -> bool:
    """Whether a Claude tab is this chat. Long names are cut to 24 characters and "…", and a new chat has none."""
    tab, chat = " ".join(tab.split()), " ".join(chat.split())
    if tab.endswith("…"):
        return len(tab) > 1 and chat.startswith(tab[:-1].rstrip())
    return bool(tab) and tab == chat


def is_showing(session: dict, exe: str, title: str) -> bool:
    """Whether a window is showing the chat an alert is about. Claude chats are tabs, so the window's title names the
    one you're in. Codex and Antigravity sit in the sidebar, where all we can tell is that it's the right window."""
    provider, source = session["provider"], session["source"]
    if exe == "antigravity.exe":
        return provider.startswith("antigravity_") and source == "App"
    suffix = _VSCODE_SUFFIX_RE if exe in _VSCODE_EXES else _ALT_EDITOR_SUFFIX_RE if exe in _ALT_EDITOR_EXES else None
    ws = suffix and _strip_editor_suffix(title, suffix)
    if not ws or source == "CLI" or not _ws_matches(ws, session):
        return False
    if provider != "claude_code":
        return True
    tab, _, folder = suffix.sub("", title).rpartition(" - ")
    return bool(folder) and _tab_shows(tab, session["title"])


def away() -> bool:
    """Nobody has touched the PC for a while."""
    return ((win32api.GetTickCount() - win32api.GetLastInputInfo()) & 0xFFFFFFFF) >= AWAY_S * 1000


def already_seen(alerts: list[dict]) -> list[dict]:
    """The alerts whose chat you are in right now, so they have nothing to tell you."""
    if not alerts:
        return []
    hwnd = win32gui.GetForegroundWindow()
    if not hwnd or away():
        return []
    exe, title = windows.program(hwnd), win32gui.GetWindowText(hwnd)
    return [a for a in alerts if is_showing(a, exe, title)]


def _in_vscode_tab(session: dict) -> bool:
    """Whether a Claude chat last ran in the VS Code extension. One from a terminal would run twice if opened there."""
    fp = _find_claude_jsonl(Path.home() / ".claude" / "projects", session["session_id"], session["cwd"])
    try:
        said = fp.read_bytes() if fp else b""
    except OSError:
        return False
    key = b'"entrypoint":"'     # inside a message its quotes would be escaped, so this is only ever the real one
    return said[said.rfind(key):].startswith(key + b'claude-vscode"')


def focus_session(session: dict) -> bool:
    """Bring up the window an agent alert is about and, for a Claude chat in VS Code, go to its tab."""
    hwnd = find_session_hwnd(session)
    if not hwnd:
        return False
    try:
        if not windows.bring_up(hwnd):
            return False
    except Exception:
        return False
    if session["provider"] == "claude_code" and windows.program(hwnd) == "code.exe" and _in_vscode_tab(session):
        import agents       # it imports actions, which imports this file
        agents.show_claude_chat(hwnd, session["session_id"])
    return True
