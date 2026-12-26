"""How busy the PC is, and what is in it. Everything is read on the spot. CPU and GPU use need two readings, and
opening the bar takes the first, so nothing runs in between."""
import collections
import ctypes
import os
import re
import struct
import threading
import time
import winreg
from functools import lru_cache

import psutil
import pywintypes
import win32api
import win32pdh

GB = 2 ** 30
SAMPLE_S = 0.7          # CPU and GPU use are measured over at least this long
START_MAX_S = 30        # a first reading older than this isn't used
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


class _Start:
    """The first reading of CPU and GPU use."""

    def __init__(self):
        self.gpu = _GpuSample()
        self.at, self.cpu = time.perf_counter(), {pid: used for pid, _, _, used in _processes()}

    def age(self):
        return time.perf_counter() - self.at


_start = None           # the one taken when the bar opened, used once
_start_lock = threading.Lock()


def _take():
    global _start
    with _start_lock:
        taken, _start = _start, None
    return taken


def prepare():
    """Take the first reading now, so asking within START_MAX_S doesn't have to wait for SAMPLE_S."""
    global _start
    new = _Start()
    with _start_lock:
        old, _start = _start, new
    if old:
        old.gpu.close()

    def drop():
        global _start
        with _start_lock:
            if _start is not new:       # used, or replaced
                return
            _start = None
        new.gpu.close()
    timer = threading.Timer(START_MAX_S, drop)
    timer.daemon = True
    timer.start()


def prepared():
    """Whether CPU and GPU use can be told at once."""
    start = _start
    return start is not None and SAMPLE_S <= start.age() < START_MAX_S


def _begin(fresh):
    """A first reading at least SAMPLE_S old. fresh: not the one from when the bar opened."""
    start = _take()
    if start and (fresh or start.age() >= START_MAX_S):
        start.gpu.close()
        start = None
    start = start or _Start()
    time.sleep(max(0, SAMPLE_S - start.age()))
    return start


def cpu(count=6, fresh=False):
    """(percent in use, [(app, percent)]), since the bar opened or over SAMPLE_S."""
    start = _begin(fresh)
    start.gpu.close()
    return _cpu_since(start, count)


def _cpu_since(start, count=6):
    before, now = start.cpu, _processes()
    whole = start.age() * 1e7 * (os.cpu_count() or 1)      # in 100 ns, like the CPU times
    amounts, pids, idle = collections.Counter(), {}, 0
    for pid, program, _, used in now:
        share = 100 * max(0, used - before.get(pid, used)) / whole
        if pid == 0:        # "System Idle Process"
            idle = share
        else:
            amounts[program] += share
            pids.setdefault(program, pid)
    return max(0, min(100, 100 - idle)), _top(amounts, pids, count)


class _GpuSample:
    """GPU use from when this is made until read(). Windows counts it for any brand of GPU, for each engine (3D, video,
    copying...) and each process. The first one takes a third of a second to make."""

    def __init__(self):
        self._query = win32pdh.OpenQuery()
        try:
            self._engines = win32pdh.AddEnglishCounter(self._query, r"\GPU Engine(*)\Utilization Percentage")
            self._memory = win32pdh.AddEnglishCounter(self._query, r"\GPU Adapter Memory(*)\Dedicated Usage")
            win32pdh.CollectQueryData(self._query)
        except pywintypes.error:        # this PC doesn't have the counters
            self.close()

    def close(self):
        if self._query is not None:
            win32pdh.CloseQuery(self._query)
            self._query = None

    def read(self, count=6):
        """(percent in use, [(app, percent)], bytes of video memory in use), or None if Windows can't tell. Like Task
        Manager, a percent is that of the busiest engine, as they work side by side."""
        if self._query is None:
            return None
        try:
            win32pdh.CollectQueryData(self._query)
            use = win32pdh.GetFormattedCounterArray(self._engines, win32pdh.PDH_FMT_DOUBLE)
            memory_used = sum(win32pdh.GetFormattedCounterArray(self._memory, win32pdh.PDH_FMT_LARGE).values())
        except pywintypes.error:
            return None
        finally:
            self.close()
        programs = {pid: program for pid, program, _, _ in _processes()}
        engines, by_app, pids = collections.Counter(), collections.Counter(), {}
        for name, percent in use.items():       # "pid_1120_luid_0x00000000_0x00011842_phys_0_eng_0_engtype_3D"
            pid, engine = re.match(r"pid_(\d+)_(.+?)_engtype", name).groups()
            engines[engine] += percent
            program = programs.get(int(pid))
            if program:
                by_app[program, engine] += percent
                pids.setdefault(program, int(pid))
        amounts = collections.Counter()
        for (program, _), percent in by_app.items():
            amounts[program] = max(amounts[program], percent)
        return min(100, max(engines.values(), default=0)), _top(amounts, pids, count), memory_used


def gpu(count=6, fresh=False):
    """What _GpuSample.read gives, since the bar opened or over SAMPLE_S."""
    return _begin(fresh).gpu.read(count)


def cpu_and_gpu(fresh=False):
    """(CPU percent, GPU percent or None), over the same time."""
    start = _begin(fresh)
    percent, _ = _cpu_since(start)
    graphics = start.gpu.read()
    return percent, graphics and graphics[0]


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


def graphics():
    """The names of the graphics cards."""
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
             ("Graphics", ", ".join(map(clean, graphics()))),
             (os.environ.get("SystemDrive", "C:") + " drive", f"{disk()[1] / GB:.0f} GB"),
             ("Windows", f"{'11' if build.isdigit() and int(build) >= 22000 else '10'} "
                         f"{_registry(windows, 'DisplayVersion')}, build {build}")]
    return [(part, text) for part, text in parts if text]
