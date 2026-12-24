"""Screen brightness. The laptop's own screen goes through WMI. Other monitors are asked over the video cable (DDC/CI),
which some don't answer, or have turned off in their own menu."""
import ctypes
from ctypes import wintypes

import pythoncom
import win32api
from win32com.client import GetObject

_dxva2 = ctypes.WinDLL("dxva2")     # our own copy, so the argument types stay here


class _Physical(ctypes.Structure):
    _fields_ = [("handle", wintypes.HANDLE), ("description", ctypes.c_wchar * 128)]


_DWORD_P = ctypes.POINTER(wintypes.DWORD)
_dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR.argtypes = [wintypes.HANDLE, _DWORD_P]
_dxva2.GetPhysicalMonitorsFromHMONITOR.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(_Physical)]
_dxva2.GetMonitorBrightness.argtypes = [wintypes.HANDLE, _DWORD_P, _DWORD_P, _DWORD_P]
_dxva2.SetMonitorBrightness.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_dxva2.DestroyPhysicalMonitor.argtypes = [wintypes.HANDLE]


def _panels(kind):
    """The laptop screen's WMI objects of one kind, by the id its monitor has in Windows."""
    pythoncom.CoInitialize()
    try:
        found = list(GetObject(r"winmgmts:\\.\root\wmi").InstancesOf(kind))
        return {p.InstanceName.rsplit("_", 1)[0].upper(): p for p in found}
    except pythoncom.com_error:     # a PC with no screen of its own
        return {}


def _monitor_id(screen):
    r"""DISPLAY\LEN8A98\4&24377900&0&UID8388688, as WMI writes it."""
    name = win32api.GetMonitorInfo(screen)["Device"]
    try:    # \\?\DISPLAY#LEN8A98#4&24377900&0&UID8388688#{...}
        return "\\".join(win32api.EnumDisplayDevices(name, 0, 1).DeviceID[4:].split("#")[:3]).upper()
    except win32api.error:
        return ""


def _ask_monitor(screen, use):
    """use(handle, lowest, now, highest) for the monitor on this screen. None if it doesn't answer."""
    count = wintypes.DWORD()
    if not _dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(screen, ctypes.byref(count)) or not count.value:
        return None
    monitors = (_Physical * count.value)()
    if not _dxva2.GetPhysicalMonitorsFromHMONITOR(screen, count, monitors):
        return None
    try:
        for m in monitors:
            low, now, high = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
            if _dxva2.GetMonitorBrightness(m.handle, ctypes.byref(low), ctypes.byref(now), ctypes.byref(high)) \
                    and high.value > low.value:
                return use(m.handle, low.value, now.value, high.value)
        return None
    finally:
        for m in monitors:
            _dxva2.DestroyPhysicalMonitor(m.handle)


def built_in():
    """The laptop's own screen, or None if it is closed or there isn't one."""
    panels = _panels("WmiMonitorBrightness")
    return next((int(m[0]) for m in win32api.EnumDisplayMonitors() if _monitor_id(int(m[0])) in panels), None)


def get(screen):
    """0 to 100, or None if this screen doesn't say."""
    panel = _panels("WmiMonitorBrightness").get(_monitor_id(screen))
    if panel:
        return panel.CurrentBrightness
    return _ask_monitor(screen, lambda _, low, now, high: round(100 * (now - low) / (high - low)))


def set(screen, level):
    """False if this screen can't be changed."""
    panel = _panels("WmiMonitorBrightnessMethods").get(_monitor_id(screen))
    if panel:
        given = panel.Methods_("WmiSetBrightness").InParameters.SpawnInstance_()
        given.Timeout, given.Brightness = 0, level
        panel.ExecMethod_("WmiSetBrightness", given)
        return True
    return bool(_ask_monitor(screen, lambda handle, low, _, high: _dxva2.SetMonitorBrightness(
        handle, low + round(level / 100 * (high - low)))))
