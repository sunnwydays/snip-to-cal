"""Optional read-only 3D printer status and print watching for Bambu Lab printers on the local network.

Reads LAN pairing details from connectors.json / environment variables, or from Bambu Studio's local config.
Strictly read-only telemetry: the only MQTT publish is Bambu's "pushall" snapshot request. Never logs, caches,
displays, copies, or raises the access code.
"""
import contextlib
import datetime as dt
import json
import os
import re
import select
import socket
import ssl
import threading
import time
import uuid
from pathlib import Path

import win32gui

import connectors
import windows
from actions import LOOK_S, Result

ROOT = Path(__file__).resolve().parent
CERT = ROOT / "data" / "bambu.cert"
CACHE_FILE = ROOT / "printer_cache.json"
STUDIO_CONF = Path(os.environ.get("APPDATA", "")) / "BambuStudio" / "BambuStudio.conf"
MQTT_PORT = 8883
SSDP_GROUP = "239.255.255.250"
SSDP_PORTS = (2021, 1990)
SSDP_TARGET = "urn:bambulab-com:device:3dprinter:1"
PUSHALL_COOLDOWN_S = 15
IDLE_DISCONNECT_S = 300
CONNECT_WAIT_S = 6
CONNECT_PASSIVE_WAIT_S = 12
REFRESH_WAIT_S = 2.5
DISCOVER_TIMEOUT_S = 3.5

ACTIVE_STATES = ("RUNNING", "PREPARE", "PAUSE")
MODELS = {
    "N2S": "Bambu A1",
    "N1": "A1 mini",
    "C11": "P1P",
    "C12": "P1S",
    "C13": "X1E",
    "BL-P001": "X1C",
    "BL-P002": "X1",
    "O1D": "H2D",
    "O1S": "H2S",
    "O1C": "H2C",
}
STAGES = {
    0: "Printing",
    1: "Auto bed leveling",
    2: "Heatbed preheating",
    3: "Sweeping XY mech mode",
    4: "Changing filament",
    5: "M400 pause",
    6: "Filament runout pause",
    7: "Heating hotend",
    8: "Calibrating extrusion",
    9: "Scanning bed surface",
    10: "Inspecting first layer",
    11: "Identifying build plate",
    13: "Homing toolhead",
    14: "Cleaning nozzle tip",
    15: "Checking extruder temp",
    16: "Paused by user",
    17: "Front cover fell off",
    19: "Calibrating extrusion flow",
    22: "Filament unloading",
    24: "Filament loading",
    25: "Calibrating motor noise",
    29: "Cooling chamber",
    30: "Paused by G-code",
    34: "Paused: nozzle temp malfunction",
    35: "Paused: heatbed temp malfunction",
}
SPEEDS = {1: "Silent", 3: "Sport", 4: "Ludicrous"}
FIELDS = (
    "gcode_state", "mc_percent", "mc_remaining_time", "subtask_name", "gcode_file",
    "layer_num", "total_layer_num", "stg_cur", "spd_lvl", "bed_temper", "nozzle_temper",
    "bed_target_temper", "nozzle_target_temper", "print_error", "hms",
)


# ---------------------------------------------------------------- connector availability & config


def _read_studio_conf():
    try:
        raw = STUDIO_CONF.read_text(encoding="utf-8-sig").strip()
        data, _ = json.JSONDecoder().raw_decode(raw)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _credentials():
    """Return dict(serial, access_code, ip, name, model) without exposing secrets on failure, or None."""
    cfg = connectors.config("printer")
    serial = str(cfg.get("serial") or os.environ.get("BAMBU_SERIAL") or "").strip()
    code = str(cfg.get("access_code") or os.environ.get("BAMBU_ACCESS_CODE") or "").strip()
    ip = str(cfg.get("ip") or os.environ.get("BAMBU_PRINTER_IP") or "").strip()
    name = str(cfg.get("name") or "").strip()
    model = str(cfg.get("model") or "").strip()
    if serial and code:
        cached = _load_cache()
        if cached.get("serial") == serial:
            ip = ip or cached.get("ip", "")
            name = name or cached.get("name", "")
            model = model or cached.get("model", "")
        return {"serial": serial, "access_code": code, "ip": ip, "name": name, "model": model}

    data = _read_studio_conf()
    if not data:
        return None
    codes = data.get("access_code")
    if not isinstance(codes, dict):
        return None
    last = str((data.get("app") or {}).get("user_last_selected_machine") or "").strip()
    if last and codes.get(last):
        serial, code = last, str(codes[last]).strip()
    else:
        pair = next(((s, str(c).strip()) for s, c in codes.items() if s and c), None)
        if not pair:
            return None
        serial, code = pair
    if not code:
        return None
    cached = _load_cache()
    if cached.get("serial") == serial:
        ip = ip or cached.get("ip", "")
        name = name or cached.get("name", "")
        model = model or cached.get("model", "")
    return {"serial": serial, "access_code": code, "ip": ip, "name": name, "model": model}


def configured() -> bool:
    """Fast local check (no network): whether pairing details are available."""
    return _credentials() is not None


def available() -> bool:
    """Whether the optional 3D printer connector is turned on."""
    return connectors.enabled("printer", auto=configured)


def _load_cache() -> dict:
    try:
        data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {k: str(data[k]) for k in ("serial", "ip", "name", "model") if data.get(k)}
    except (OSError, ValueError):
        pass
    return {}


def _save_cache(serial: str, ip: str = "", name: str = "", model: str = ""):
    """Persist only non-secret discovery info (never access_code)."""
    safe = {k: v for k, v in (("serial", serial), ("ip", ip), ("name", name), ("model", model)) if v}
    if not safe.get("serial"):
        return
    tmp = CACHE_FILE.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(safe, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, CACHE_FILE)
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink()


def _scrub(text: str, secret: str = "") -> str:
    if secret and secret in text:
        return text.replace(secret, "[redacted]")
    return text


def _display_name(info: dict) -> str:
    return (info.get("name") or info.get("model") or "3D printer").strip()


# ---------------------------------------------------------------- passive LAN SSDP discovery


def _parse_ssdp(raw: bytes, sender_ip: str):
    """Parse a Bambu SSDP NOTIFY packet into dict(serial, ip, name, model), or None."""
    text = raw.decode("utf-8", "replace")
    headers = {}
    for line in text.splitlines()[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    if headers.get("nt") != SSDP_TARGET and "bambulab" not in headers.get("nt", "").lower():
        return None
    serial = headers.get("usn", "").strip()
    if not serial:
        return None
    ip = headers.get("location", "").strip() or sender_ip
    raw_model = headers.get("devmodel.bambu.com", "").strip()
    model = MODELS.get(raw_model, raw_model)
    name = headers.get("devname.bambu.com", "").strip()
    return {"serial": serial, "ip": ip, "name": name, "model": model}


def _discover_lan(serial: str = "", timeout: float = DISCOVER_TIMEOUT_S):
    """Passively listen for Bambu's SSDP broadcast on ports 2021 and 1990."""
    sockets = []
    try:
        for port in SSDP_PORTS:
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("", port))
                mreq = socket.inet_aton(SSDP_GROUP) + socket.inet_aton("0.0.0.0")
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
                sock.setblocking(False)
                sockets.append(sock)
            except OSError:
                with contextlib.suppress(OSError):
                    sock.close()
        if not sockets:
            return None
        deadline = time.monotonic() + timeout
        fallback = None
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return fallback
            ready, _, _ = select.select(sockets, [], [], min(left, 0.5))
            for sock in ready:
                try:
                    data, addr = sock.recvfrom(4096)
                except OSError:
                    continue
                found = _parse_ssdp(data, addr[0])
                if not found:
                    continue
                if not serial or found["serial"] == serial:
                    return found
                fallback = fallback or found
    finally:
        for sock in sockets:
            with contextlib.suppress(OSError):
                sock.close()


# ---------------------------------------------------------------- state helpers & formatting


def merge_state(base: dict, update: dict) -> dict:
    """Merge incoming MQTT print payload keys into existing state, keeping previous values on sparse deltas."""
    merged = dict(base)
    for k in FIELDS:
        if k in update:
            merged[k] = update[k]
    return merged


def _clean_job(state: dict) -> str:
    raw = str(state.get("subtask_name") or state.get("gcode_file") or "").strip()
    if not raw:
        return ""
    raw = raw.replace("\\", "/").rsplit("/", 1)[-1]
    return re.sub(r"\.(?:gcode\.3mf|3mf|gcode)$", "", raw, flags=re.I).strip()


def _duration(minutes) -> str:
    try:
        mins = max(0, int(round(float(minutes))))
    except (TypeError, ValueError):
        return ""
    if mins < 60:
        return f"{mins} min"
    hours, rem = divmod(mins, 60)
    return f"{hours}h {rem}m" if rem else f"{hours}h"


def _eta(minutes) -> str:
    try:
        mins = max(0, int(round(float(minutes))))
    except (TypeError, ValueError):
        return ""
    when = dt.datetime.now() + dt.timedelta(minutes=mins)
    return f"{when:%I:%M %p}".lstrip("0")


def _temp_text(value, target=None) -> str:
    try:
        t = float(value)
    except (TypeError, ValueError):
        return ""
    try:
        tgt = float(target) if target is not None else 0
    except (TypeError, ValueError):
        tgt = 0
    return f"{t:.0f}° / {tgt:.0f}°C" if tgt > 0 else f"{t:.0f}°C"


def _stage_text(state: dict) -> str:
    stg = state.get("stg_cur")
    if isinstance(stg, int) and stg in STAGES:
        return STAGES[stg]
    return ""


def _error_lines(state: dict) -> list:
    lines = []
    err = state.get("print_error")
    if err:
        try:
            code = int(err)
            if code:
                lines.append(f"Printer reported error 0x{code:X}")
        except (TypeError, ValueError):
            lines.append(f"Printer reported error {err}")
    hms = state.get("hms")
    if isinstance(hms, list) and hms:
        count = len(hms)
        lines.append("1 HMS warning — check Bambu Studio" if count == 1 else f"{count} HMS warnings — check Bambu Studio")
    return lines


def _is_watching() -> bool:
    import watch
    return any(isinstance(w, PrintWatch) for w in watch.running)


def _open_studio():
    import actions
    return actions.open_app("Bambu Studio")


def format_status(state: dict, info: dict, *, refresh_fn=None, age_s: float = None, note: str = "", watching=None) -> Result:
    """Build a Summon Result card from a merged telemetry dict. Reports only fields actually received."""
    name = _display_name(info)
    gstate = str(state.get("gcode_state") or "").upper()
    pct = state.get("mc_percent")
    has_pct = isinstance(pct, (int, float))
    pct_s = f"{int(round(pct))}%" if has_pct else ""
    job = _clean_job(state)
    ok = True

    if gstate == "RUNNING":
        title = f"Printing · {pct_s}" if has_pct else "Printing"
    elif gstate == "PREPARE":
        title = "Preparing print"
    elif gstate == "PAUSE":
        title = f"Paused · {pct_s}" if has_pct else "Paused"
    elif gstate == "FINISH":
        title = "Print finished"
    elif gstate == "FAILED":
        title = "Print failed"
        ok = False
    elif gstate == "IDLE":
        title = "Printer idle"
    else:
        title = "Printer status unknown"

    items, hero = [], None
    if job:
        items.append(("File" if gstate in ACTIVE_STATES else "Last print", job))
    if gstate in ACTIVE_STATES:
        rem = state.get("mc_remaining_time")
        if isinstance(rem, (int, float)) and rem > 0:
            items.append(("Time left", f"{_duration(rem)} (done ~{_eta(rem)})"))
        layer, total = state.get("layer_num"), state.get("total_layer_num")
        if isinstance(total, (int, float)) and total > 0 and isinstance(layer, (int, float)):
            items.append(("Layer", f"{int(layer)} / {int(total)}"))
        stage = _stage_text(state)
        if stage and (gstate == "PREPARE" or state.get("stg_cur") not in (0, 255, None)):
            items.append(("Stage", stage))
        else:
            stage = ""
        if isinstance(rem, (int, float)) and rem > 0:      # time left and progress are the card
            paused = gstate == "PAUSE"      # no finish time while it waits
            layers = f"layer {int(layer)} / {int(total)}" \
                if isinstance(total, (int, float)) and total > 0 and isinstance(layer, (int, float)) else ""
            hero = {"value": _duration(rem), "unit": "left", "label": "" if paused else "Done at",
                    "side": "" if paused else _eta(rem), "percent": int(round(pct)) if has_pct else None,
                    "note": " · ".join(x for x in (job, stage or layers) if x)}
            title = {"RUNNING": "Printing", "PAUSE": "Paused"}.get(gstate, title)
            if has_pct:
                items.insert(0, ("Progress", pct_s))      # the title no longer says it, for a merged card

    nozzle = _temp_text(state.get("nozzle_temper"), state.get("nozzle_target_temper"))
    if nozzle:
        items.append(("Nozzle", nozzle))
    bed = _temp_text(state.get("bed_temper"), state.get("bed_target_temper"))
    if bed:
        items.append(("Bed", bed))
    if gstate == "RUNNING" and state.get("spd_lvl") in SPEEDS:
        items.append(("Speed", SPEEDS[state["spd_lvl"]]))

    lines = _error_lines(state)
    if note:
        lines.append(note)
    elif age_s is not None and age_s >= 30:
        lines.append(f"Last updated {int(round(age_s))} s ago")

    if watching is None:
        watching = _is_watching()
    buttons = []
    if gstate in ACTIVE_STATES and not watching:
        buttons.append(("Notify when done", watch_print))
    if gstate in ("FAILED", "PAUSE") or state.get("print_error") or state.get("hms"):
        buttons.append(("Open Bambu Studio", _open_studio))

    return Result(
        title,
        lines=lines,
        ok=ok,
        subtitle=name,
        items=items,
        hero=hero,
        buttons=buttons,
        icon="printer",
        seconds=LOOK_S,
        row=True,
        live=refresh_fn,
        refresh=refresh_fn,
    )


def _offline_result(info: dict, why: str, refresh_fn=None) -> Result:
    name = _display_name(info)
    low = why.lower()
    if "refused" in low or "missing" in low or "pair your printer" in low:
        title = f"Can’t reach {name}"
    else:
        title = f"{name} is offline"
    return Result(
        title,
        [why],
        ok=False,
        icon="printer",
        seconds=LOOK_S,
        live=refresh_fn,
        refresh=refresh_fn,
    )


# ---------------------------------------------------------------- MQTT read-only session


class _Session:
    """One shared read-only MQTT session with the printer. Disconnects after IDLE_DISCONNECT_S of inactivity."""

    def __init__(self):
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._client = None
        self._serial = ""
        self._access_code = ""
        self._info = {}
        self._state = {}
        self._connected = False
        self._full_at = 0.0
        self._updated_at = 0.0
        self._last_pushall = 0.0
        self._last_used = 0.0
        self._error = ""
        self._thread = None
        self._stop = False
        self._msg_seq = 0
        self._connect_lock = threading.Lock()

    def info(self) -> dict:
        with self._lock:
            if self._info:
                return dict(self._info)
        creds = _credentials()
        if creds:
            return {k: v for k, v in creds.items() if k != "access_code"}
        return _load_cache()

    def has_live_status(self) -> bool:
        """Fast lock-free check for router.nearly_ready()."""
        return self._connected and self._full_at > 0

    def snapshot(self):
        """(state dict, info dict, connected bool, updated_at float, error str)."""
        with self._lock:
            return dict(self._state), dict(self._info), self._connected, self._updated_at, self._error

    def _publish_pushall(self, client, serial: str, force: bool = False):
        now = time.monotonic()
        if not force and now - self._last_pushall < PUSHALL_COOLDOWN_S:
            return
        self._last_pushall = now
        # The only publish this module ever performs: Bambu's read-only status snapshot request.
        with contextlib.suppress(Exception):
            client.publish(f"device/{serial}/request", json.dumps({"pushing": {"sequence_id": "0", "command": "pushall"}}))

    def _start_client(self, creds: dict, ip: str):
        import paho.mqtt.client as mqtt

        if not CERT.exists():
            raise RuntimeError("Missing data/bambu.cert for printer TLS verification.")
        serial = creds["serial"]
        access_code = creds["access_code"]

        class PrinterTLS(ssl.SSLContext):
            # Bambu's certificate identifies the printer by serial number, not LAN IP.
            def wrap_socket(self, sock, **options):
                options["server_hostname"] = serial
                return super().wrap_socket(sock, **options)

        tls = PrinterTLS(ssl.PROTOCOL_TLS_CLIENT)
        tls.load_verify_locations(cafile=str(CERT))
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        client.tls_set_context(tls)
        client.username_pw_set("bblp", access_code)
        client.connect_timeout = 5

        def on_connect(m, _userdata, _flags, reason, _props):
            with self._cond:
                if reason.is_failure:
                    self._connected = False
                    self._error = "Printer refused login. Check pairing in Bambu Studio."
                    self._cond.notify_all()
                    return
                self._connected = True
                self._error = ""
                m.subscribe(f"device/{serial}/report")
                self._publish_pushall(m, serial, force=True)
                self._cond.notify_all()

        def on_disconnect(_m, _userdata, _flags, _reason, _props):
            with self._cond:
                self._connected = False
                self._cond.notify_all()

        def on_message(_m, _userdata, message):
            try:
                payload = json.loads(message.payload).get("print", {})
            except (ValueError, TypeError, AttributeError):
                return
            if not isinstance(payload, dict):
                return
            with self._cond:
                self._state = merge_state(self._state, payload)
                now = time.monotonic()
                self._updated_at = now
                self._msg_seq += 1
                if "gcode_state" in payload:
                    self._full_at = now
                self._cond.notify_all()

        client.on_connect = on_connect
        client.on_disconnect = on_disconnect
        client.on_message = on_message
        try:
            client.connect(ip, MQTT_PORT, 45)
        except OSError as error:
            with contextlib.suppress(Exception):
                client.disconnect()
            raise OSError(_scrub(f"Cannot connect to printer ({type(error).__name__})", access_code)) from None

        with self._lock:
            self._client = client
            self._serial = serial
            self._access_code = access_code
            self._info = {k: v for k, v in creds.items() if k != "access_code"}
            self._info["ip"] = ip
            self._stop = False
            self._last_used = time.monotonic()
            self._thread = threading.Thread(target=self._loop, args=(client,), daemon=True)
            self._thread.start()

    def _loop(self, client):
        import paho.mqtt.client as mqtt

        while True:
            with self._lock:
                stop = self._stop or self._client is not client
                idle = time.monotonic() - self._last_used > IDLE_DISCONNECT_S
            if stop or (idle and not _is_watching()):
                break
            try:
                rc = client.loop(timeout=0.5)
                if rc != mqtt.MQTT_ERR_SUCCESS:
                    time.sleep(0.5)
            except Exception:
                time.sleep(0.5)
        with self._cond:
            if self._client is client:
                self._client = None
                self._connected = False
                self._full_at = 0.0
                self._cond.notify_all()
        with contextlib.suppress(Exception):
            client.disconnect()

    def close(self):
        with self._cond:
            self._stop = True
            client = self._client
            self._client = None
            self._connected = False
            self._full_at = 0.0
            self._cond.notify_all()
        if client is not None:
            with contextlib.suppress(Exception):
                client.disconnect()

    def ensure_connected(self):
        """Connect to the printer, discovering its LAN IP via SSDP if missing or stale. Returns (ok, error_msg)."""
        with self._connect_lock:
            with self._lock:
                if self._client is not None and self._connected:
                    self._last_used = time.monotonic()
                    return True, ""
                if self._client is not None:
                    client = self._client
                else:
                    client = None
            if client is not None:
                # Existing client is still connecting or reconnecting; give it a moment.
                deadline = time.monotonic() + 3
                with self._cond:
                    while not self._connected and not self._error and self._client is client:
                        left = deadline - time.monotonic()
                        if left <= 0:
                            break
                        self._cond.wait(left)
                    if self._connected:
                        self._last_used = time.monotonic()
                        return True, ""
                    err = self._error
                if err:
                    self.close()
                    return False, err
                self.close()

            creds = _credentials()
            if not creds:
                return False, "Pair your printer in Bambu Studio or configure it in connectors.json."

            ip = creds.get("ip", "")
            found = None
            if not ip:
                found = _discover_lan(creds["serial"])
                if not found:
                    return False, "Check that it’s powered on and on the same Wi-Fi."
                ip = found["ip"]
                creds.update({k: v for k, v in found.items() if v})

            try:
                self._start_client(creds, ip)
            except OSError:
                # Cached or configured IP may be stale: try SSDP once before giving up.
                rediscovered = _discover_lan(creds["serial"])
                if not rediscovered or rediscovered["ip"] == ip:
                    return False, "Check that it’s powered on and on the same Wi-Fi."
                creds.update({k: v for k, v in rediscovered.items() if v})
                ip = rediscovered["ip"]
                try:
                    self._start_client(creds, ip)
                except OSError:
                    return False, "Check that it’s powered on and on the same Wi-Fi."
                found = rediscovered
            except Exception as error:
                return False, _scrub(str(error) or type(error).__name__, creds.get("access_code", ""))

            # Cache only non-secret fields once connected.
            if found or not _load_cache().get("ip"):
                _save_cache(creds["serial"], ip, creds.get("name", ""), creds.get("model", ""))
            return True, ""

    def read(self, fresh: bool = False):
        """Return (state, info, age_s, error_msg). Reuses live session if already connected with full state."""
        with self._lock:
            self._last_used = time.monotonic()
            if self._connected and self._full_at > 0 and not fresh:
                age = max(0.0, time.monotonic() - self._updated_at) if self._updated_at else 0.0
                return dict(self._state), dict(self._info), age, ""

        ok, err = self.ensure_connected()
        if not ok:
            return {}, self.info(), None, err

        with self._cond:
            client, serial = self._client, self._serial
            if not client:
                return {}, self.info(), None, "Check that it’s powered on and on the same Wi-Fi."
            seq_before = self._msg_seq
            if fresh and self._full_at > 0:
                self._publish_pushall(client, serial, force=False)
                deadline = time.monotonic() + REFRESH_WAIT_S
                while self._msg_seq == seq_before and self._connected and not self._error:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        break
                    self._cond.wait(left)
            else:
                # Waiting for the initial full report containing gcode_state.
                start = time.monotonic()
                deadline = start + CONNECT_WAIT_S
                extended = False
                while self._full_at == 0 and not self._error and self._client is client:
                    if self._msg_seq > seq_before and not extended:
                        # Passive packets are flowing even if pushall was throttled.
                        deadline = max(deadline, start + CONNECT_PASSIVE_WAIT_S)
                        extended = True
                    left = deadline - time.monotonic()
                    if left <= 0:
                        break
                    self._cond.wait(left)
            age = max(0.0, time.monotonic() - self._updated_at) if self._updated_at else None
            return dict(self._state), dict(self._info), age, self._error


_session = _Session()


def has_live_status() -> bool:
    """True when a live session already holds a full printer state (instant card open)."""
    return available() and _session.has_live_status()


def close():
    _session.close()


def status(fresh: bool = False) -> Result:
    """Show the 3D printer's current status card."""
    if not available():
        return Result("3D printer isn’t connected", ["Pair it in Bambu Studio or enable it in connectors.json."], ok=False)
    do_refresh = lambda: status(fresh=True)
    state, info, age_s, err = _session.read(fresh=fresh)
    if not state and err:
        return _offline_result(info, err, refresh_fn=do_refresh)
    if not state:
        return _offline_result(info, "No fresh status received yet. Check that it’s powered on and on the same Wi-Fi.",
                               refresh_fn=do_refresh)
    note = err if err else ""
    return format_status(state, info, refresh_fn=do_refresh, age_s=age_s, note=note)


# ---------------------------------------------------------------- watching a print


def _watch_module():
    import watch
    return watch


class PrintWatch:
    """Watches an active 3D print via the shared MQTT session."""

    until = "done"
    opens = "Bambu Studio"
    also = "print 3d print printer 3d printer bambu a1"

    def __init__(self, state: dict, info: dict):
        import watch
        self._watch = watch
        self.serial = info.get("serial", "")
        self.same = ("printer", self.serial)
        self.id = uuid.uuid4().hex
        self.name = _display_name(info)
        self.began = time.time()
        self.progress = ""
        self.trouble = ""
        self.news = None
        self.picture = None
        self.fresh = True
        self.hidden = False
        self._stopped = threading.Event()
        self._last_state = str(state.get("gcode_state") or "").upper()
        self._last_error = int(state.get("print_error") or 0) if str(state.get("print_error") or "0").isdigit() else 0
        self._paused_told = self._last_state == "PAUSE"
        self._saw_active = self._last_state in ACTIVE_STATES
        self._offline_since = 0.0
        self._last_retry = 0.0
        self._update_summary(state)

    @property
    def goal(self):
        return self._goal

    def _update_summary(self, state: dict):
        gstate = str(state.get("gcode_state") or "").upper()
        pct = state.get("mc_percent")
        rem = state.get("mc_remaining_time")
        job = _clean_job(state)
        if gstate == "PREPARE":
            self.progress = _stage_text(state) or "Preparing"
        elif isinstance(pct, (int, float)):
            self.progress = f"{int(round(pct))}%"
        else:
            self.progress = ""
        parts = []
        if job:
            parts.append(job)
        if gstate == "PAUSE":
            parts.append("paused")
        elif isinstance(rem, (int, float)) and rem > 0 and gstate == "RUNNING":
            parts.append(f"{_duration(rem)} left")
        self._goal = " · ".join(parts) or "until the print finishes"

    def check_transition(self, state: dict):
        """Pure state-transition check returning a watch.News or None (safe to call from tests)."""
        w = self._watch
        gstate = str(state.get("gcode_state") or "").upper()
        job = _clean_job(state)
        self._update_summary(state)
        if gstate in ACTIVE_STATES:
            self._saw_active = True

        err_raw = state.get("print_error")
        err_code = int(err_raw) if isinstance(err_raw, (int, float)) else 0
        new_error = err_code and err_code != self._last_error
        self._last_error = err_code

        news = None
        if gstate == "FINISH" and self._last_state != "FINISH":
            news = w.News(f"{self.name} finished printing", job or "It reached 100%", good=True, final=True, then=w.OVER)
        elif gstate == "FAILED" and self._last_state != "FAILED":
            line = f"Error 0x{err_code:X}" if err_code else (job or "Check Bambu Studio")
            news = w.News(f"{self.name} print failed", line, good=False, final=True, then=w.OVER)
        elif gstate == "IDLE" and self._saw_active and self._last_state != "IDLE":
            news = w.News(f"{self.name} is idle", job or "The print stopped", good=True, final=True, then=w.OVER)
        elif gstate == "PAUSE" and not self._paused_told:
            self._paused_told = True
            stage = _stage_text(state)
            news = w.News(f"{self.name} paused", stage or job or "Check Bambu Studio", good=False, final=False, then=w.OVER)
        elif gstate == "RUNNING":
            self._paused_told = False
            if new_error:
                news = w.News(f"{self.name} reported an error", f"Error 0x{err_code:X}", good=False, final=False, then=w.OVER)
        elif new_error:
            news = w.News(f"{self.name} reported an error", f"Error 0x{err_code:X}", good=False, final=False, then=w.OVER)

        if gstate:
            self._last_state = gstate
        return news

    def start(self):
        self._watch.running.append(self)
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def stop(self):
        with contextlib.suppress(ValueError):
            self._watch.running.remove(self)
        self._stopped.set()

    def carry_on(self):
        self.news = None

    def heard(self):
        if self.news and self.news.final:
            self.stop()
        self.news = None

    def show(self):
        res = _open_studio()
        return bool(res and res.ok)

    def in_front(self):
        hwnd = win32gui.GetForegroundWindow()
        return bool(hwnd and "bambu" in (windows.program(hwnd) or "").lower())

    def _run(self):
        while not self._stopped.wait(2.0):
            if self.news and self.news.final:
                continue
            state, _info, connected, _updated_at, _err = _session.snapshot()
            if not (connected and _session.has_live_status()):
                now = time.monotonic()
                if not self._offline_since:
                    self._offline_since = now
                if now - self._offline_since >= 6:
                    self.trouble = f"Can’t reach {self.name}"
                if now - self._last_retry >= 15:
                    self._last_retry = now
                    _session.ensure_connected()
                continue
            self._offline_since = 0.0
            self.trouble = ""
            news = self.check_transition(state)
            if news:
                self.news = news


def watch_print() -> Result:
    """Start watching the active 3D print and notify when it finishes, pauses or fails."""
    if not available():
        return Result("3D printer isn’t connected", ["Pair it in Bambu Studio or enable it in connectors.json."], ok=False)
    watch = _watch_module()
    state, info, _age, err = _session.read(fresh=False)
    name = _display_name(info)
    if not state:
        return _offline_result(info, err or "Check that it’s powered on and on the same Wi-Fi.")
    gstate = str(state.get("gcode_state") or "").upper()
    if gstate not in ACTIVE_STATES:
        summary = {"FINISH": "The last print is already finished.", "FAILED": "The last print failed.",
                   "IDLE": "Nothing is printing."}.get(gstate, "No active print right now.")
        return Result(f"{name} isn’t printing right now", [summary], ok=False, icon="printer")
    return watch._started(PrintWatch(state, info))


# ---------------------------------------------------------------- direct phrases


def _printer_names_regex() -> str:
    names = ["3d printer", "printer", "bambu a1", "bambu lab a1", "bambu", "a1"]
    cached = _load_cache().get("name", "").strip().lower()
    if cached and len(cached) >= 3:
        names.append(re.escape(cached))
    names.sort(key=len, reverse=True)
    return "|".join(names)


def _clean_words(text: str) -> str:
    words = " ".join(re.sub(r"[.,!?]+(?=\s|$)", " ", text.lower().replace("’", "'")).split())
    return re.sub(r"^(?:(?:hey|ok|okay|so|please|summon|can you|could you) )+|(?: please| thanks| thank you)+$", "", words)


def phrase(text: str):
    """Direct 3D printer status questions and print notification requests."""
    if not available():
        return None
    words = _clean_words(text)
    if not words:
        return None
    # Never catch normal document/screen printing requests like "print this" or "print my resume".
    if re.match(r"^print (?:this|that|it|the page|page|screen|my )", words):
        return None
    printers = _printer_names_regex()
    job = rf"(?:(?:my|the) )?(?:3d )?print"
    machine = rf"(?:(?:my|the) )?(?:{printers})"
    patterns = (
        rf"{machine}",
        rf"(?:my|the) (?:3d )?print",
        r"(?:(?:my|the) )?bamb(?:u|oo)(?: labs?)?(?: (?:3d )?print(?:er)?)?(?: status)?",     # dictation hears "bamboo"
        rf"(?:check|show|show me|what's|what is|get) (?:on )?(?:{machine}|{job})(?: status| progress| doing)?",
        rf"(?:{machine}|{job}) (?:status|progress|info|check|temps?|temperatures?)",
        rf"how(?:'s| is) (?:{machine}|{job})(?: going| doing| looking)?",
        rf"is (?:{machine}|{job}) (?:done|finished|complete|completed|ready|still going|still printing|printing|running|paused|idle|offline)",
        rf"how (?:long|much time)(?: is)? left (?:on|for) (?:{machine}|{job})",
        rf"how long until (?:{machine}|{job}) (?:is )?(?:done|finished|finishes)",
        rf"when (?:will|is) (?:{machine}|{job}) (?:be )?(?:done|finished|finish|finishes|finishing)",
        rf"what(?:'s| is) (?:currently )?printing(?: on (?:{machine}))?",
        rf"what percent(?: is)? (?:{machine}|{job})(?: at)?",
    )
    if any(re.fullmatch(p, words) for p in patterns):
        return "printer_status", {}
    return watch_phrase(words)


def watch_phrase(words: str):
    """Recognize requests to follow the active print."""
    if not available():
        return None
    words = re.sub(r"'s (?=(?:all |fully |finally )?(?:done|finished|complete|completed|ready|over)\b)", " is ", words)
    printers = _printer_names_regex()
    thing = rf"(?:(?:my|the|this) )?(?:3d print|print|{printers})"
    tell = r"(?:tell me|let me know|notify me|ping me|alert me|remind me|warn me|give me a (?:ping|shout|heads[- ]?up))"
    when = r"(?:when|once|as soon as|the moment|if|after)"
    over = (r"(?:(?:is|gets|has)(?: all| fully| finally)*(?: (?:done|finished|complete|completed|ready|over))|"
            r"finish(?:es)?|completes?|ends|stops|fails|pauses)")
    patterns = (
        rf"{tell} {when} {thing} {over}",
        rf"wait (?:until|till) {thing} {over}",
        rf"wait (?:for|on) {thing}(?: to (?:be (?:done|ready|over)|finish|complete))?",
        rf"(?:keep|have) an eye on {thing}(?: for me)?",
        rf"watch {thing}(?: for me)?",
    )
    if any(re.fullmatch(p, words) for p in patterns):
        return "watch_print", {}
    return None
