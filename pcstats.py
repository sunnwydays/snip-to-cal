"""How busy the PC is, and what is in it. Everything is read on the spot; nothing runs in the background."""
import collections
import ctypes
import os
import struct
import time
import winreg
from functools import lru_cache

import psutil
import win32api

GB = 2 ** 30
SAMPLE_S = 0.7          # CPU use is measured over this long
NAMES = {"svchost.exe": "Windows services", "Memory Compression": "Memory compression", "dwm.exe": "Windows desktop",
         "explorer.exe": "File Explorer", "MsMpEng.exe": "Windows Defender"}
_ntdll = ctypes.WinDLL("ntdll")


def _processes():
    """[(pid, program, private memory, CPU time so far)]. One call for all of them, in milliseconds; asking each
    process takes seconds, and some refuse. The offsets are SYSTEM_PROCESS_INFORMATION on 64-bit Windows."""
    size = 1 << 20
    while True:
        buffer, needed = ctypes.create_string_buffer(size), ctypes.c_ulong()
        status = _ntdll.NtQuerySystemInformation(5, buffer, size, ctypes.byref(needed)) & 0xFFFFFFFF
        if status != 0xC0000004:    # the buffer was too small
            break
        size = needed.value + (1 << 18)
    if status:
        raise OSError(f"Windows didn't list the processes ({status:#x})")
    rows, at = [], 0
    while True:
        following, _, private = struct.unpack_from("<IIq", buffer, at)
        user, kernel, length = struct.unpack_from("<qqH", buffer, at + 40)
        name, = struct.unpack_from("<Q", buffer, at + 64)
        pid, = struct.unpack_from("<Q", buffer, at + 80)
        rows.append((pid, ctypes.wstring_at(name, length // 2) if name else "", private, user + kernel))
        if not following:
            return rows
        at += following


@lru_cache(maxsize=200)
def described(path):
    """What a program calls itself: "Brave Browser" for brave.exe."""
    try:
        language, page = win32api.GetFileVersionInfo(path, r"\VarFileInfo\Translation")[0]
        text = win32api.GetFileVersionInfo(path, rf"\StringFileInfo\{language:04x}{page:04x}\FileDescription")
    except Exception:       # no version information
        text = ""
    return (text or "").strip() or os.path.splitext(os.path.basename(path))[0]


def program_name(pid, program):
    if program in NAMES:
        return NAMES[program]
    try:
        path = psutil.Process(pid).exe()
    except (psutil.Error, OSError):
        path = ""
    return described(path) if path else program.removesuffix(".exe")


def _top(amounts, pids, count):
    return [(program_name(pids[p], p), amount) for p, amount in amounts.most_common(count)]


def memory_by_app(count=6):
    """([(app, bytes)], bytes compressed): the largest first, all of an app's processes together. What Windows has
    compressed belongs to other apps, but it doesn't say which, so it isn't listed as one."""
    amounts, pids = collections.Counter(), {}
    for pid, program, private, _ in _processes():
        if pid:
            amounts[program] += private
            pids.setdefault(program, pid)
    compressed = amounts.pop("Memory Compression", 0)
    return _top(amounts, pids, count), compressed


def cpu(count=6):
    """(percent in use, [(app, percent)]), over SAMPLE_S."""
    start, before = time.perf_counter(), {pid: used for pid, _, _, used in _processes()}
    time.sleep(SAMPLE_S)
    now = _processes()
    whole = (time.perf_counter() - start) * 1e7 * (os.cpu_count() or 1)      # in 100 ns, like the CPU times
    amounts, pids, idle = collections.Counter(), {}, 0
    for pid, program, _, used in now:
        share = 100 * max(0, used - before.get(pid, used)) / whole
        if pid == 0:        # "System Idle Process"
            idle = share
        else:
            amounts[program] += share
            pids.setdefault(program, pid)
    return max(0, min(100, 100 - idle)), _top(amounts, pids, count)


def memory():
    """(bytes used, bytes in total, percent)."""
    m = psutil.virtual_memory()
    return m.total - m.available, m.total, m.percent


def disk():
    """(bytes free, bytes in total) of the drive Windows is on."""
    d = psutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\")
    return d.free, d.total


def battery():
    """"78%, plugged in", or None without a battery."""
    b = psutil.sensors_battery()
    if not b:
        return None
    if b.power_plugged:
        return f"{round(b.percent)}%, plugged in"
    if b.secsleft and b.secsleft > 0:
        return f"{round(b.percent)}%, about {b.secsleft // 3600} h {b.secsleft % 3600 // 60} min left"
    return f"{round(b.percent)}%, on battery"


def _registry(path, name):
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            return str(winreg.QueryValueEx(key, name)[0]).strip()
    except OSError:
        return ""


def _graphics():
    found, i = [], 0
    while True:
        try:
            name = win32api.EnumDisplayDevices(None, i).DeviceString
        except win32api.error:
            return found
        if name and name not in found:
            found.append(name)
        i += 1


def specs():
    """[(part, what it is)]."""
    clean = lambda text: " ".join(text.replace("(R)", "").replace("(TM)", "").split())
    bios, windows = r"HARDWARE\DESCRIPTION\System\BIOS", r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
    build = _registry(windows, "CurrentBuildNumber")
    parts = [("Model", " ".join(filter(None, (_registry(bios, "SystemManufacturer").title(),
                                              _registry(bios, "SystemVersion"))))),
             ("CPU", clean(_registry(r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString"))
              + f", {psutil.cpu_count(logical=False)} cores"),
             ("RAM", f"{memory()[1] / GB:.0f} GB"),
             ("Graphics", ", ".join(map(clean, _graphics()))),
             (os.environ.get("SystemDrive", "C:") + " drive", f"{disk()[1] / GB:.0f} GB"),
             ("Windows", f"{'11' if build.isdigit() and int(build) >= 22000 else '10'} "
                         f"{_registry(windows, 'DisplayVersion')}, build {build}")]
    return [(part, text) for part, text in parts if text]
