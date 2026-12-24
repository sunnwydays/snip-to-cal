"""Windows Night light. There is no API, so this edits the binary values Windows keeps for it in the registry
(layout worked out by others, e.g. github.com/nathanbabcock/nightlight-cli).

Both values hold a time at bytes 10-14, which has to move forward or Windows ignores the change, and at byte 18 the
length of what follows."""
import time
import winreg

_STORE = r"Software\Microsoft\Windows\CurrentVersion\CloudStore\Store\DefaultAccount\Current"
_NAME = r"{0}\default$windows.data.bluelightreduction.{1}\windows.data.bluelightreduction.{1}"
STATE = _NAME.format(_STORE, "bluelightreductionstate")
SETTINGS = _NAME.format(_STORE, "settings")

WEAKEST_K, STRONGEST_K = 6500, 1200     # colour temperature at 0% and 100% strength
ON = b"\x10\x00"        # these two bytes at 23 are there only while it is on
KELVIN = b"\xcf\x28"    # the colour temperature follows this
FLIP_S = 0.5            # how long it stays off so that Windows notices


def _read(path):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
        return winreg.QueryValueEx(key, "Data")[0]


def _write(path, data):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "Data", 0, winreg.REG_BINARY, data)


def _stamped(data, now=None):
    """data with a newer time: five bytes of 7 bits each, lowest first."""
    old = sum((b & 0x7F) << 7 * i for i, b in enumerate(data[10:15]))
    new = max(int(now or time.time()), old + 1)
    stamp = bytes((new >> 7 * i & 0x7F) | (0x80 if i < 4 else 0) for i in range(5))
    return data[:10] + stamp + data[15:]


def is_on(data):
    return data[23:25] == ON


def switched(data, on):
    """The state value, turned on or off."""
    if on == is_on(data):
        return data
    body = data[:23] + (ON + data[23:] if on else data[25:])
    return _stamped(body[:18] + bytes([data[18] + (2 if on else -2)]) + body[19:])


def _at(data):
    i = data.find(KELVIN, 23)
    if i < 0:       # Windows leaves it out until the slider has been moved
        raise RuntimeError("Move the Night light strength slider in Windows Settings once, then try again")
    return i + 2


def strength_of(data):
    """0 to 100, from the settings value."""
    i = _at(data)
    kelvin = data[i + 1] * 64 + (data[i] - 128) // 2
    return max(0, min(100, round(100 * (WEAKEST_K - kelvin) / (WEAKEST_K - STRONGEST_K))))


def with_strength(data, strength):
    i = _at(data)
    kelvin = round(WEAKEST_K - strength / 100 * (WEAKEST_K - STRONGEST_K))
    return _stamped(data[:i] + bytes([kelvin % 64 * 2 + 128, kelvin // 64]) + data[i + 2:])


def get():
    """(is it on, strength or None if Windows hasn't stored one)."""
    try:
        strength = strength_of(_read(SETTINGS))
    except RuntimeError:
        strength = None
    return is_on(_read(STATE)), strength


def set(on=None, strength=None):
    """Change what is given and leave the rest. Windows only redraws the tint with a new strength when it turns on,
    so one that is already on is turned off first."""
    lit = is_on(_read(STATE))
    on = lit if on is None else on
    if strength is not None:
        new = with_strength(_read(SETTINGS), strength)     # fails here, before anything changes
        if lit and on:
            _write(STATE, switched(_read(STATE), False))
            time.sleep(FLIP_S)
        _write(SETTINGS, new)
    _write(STATE, switched(_read(STATE), on))   # no change if it is already like that
