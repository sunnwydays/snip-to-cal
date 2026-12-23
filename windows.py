"""Finds an app's open window, so "Notepad" switches to it instead of opening another."""
import os
import re
import time

import pythoncom
import win32api
import win32con
import win32gui
import win32process
from win32com.client import Dispatch
from win32com.propsys import propsys, pscon

SHELL_WINDOWS = {"Progman", "WorkerW", "Shell_TrayWnd"}


def _window_app_id(hwnd):
    """The app id a window gives itself, or ''. Many apps don't set one."""
    try:
        store = propsys.SHGetPropertyStoreForWindow(hwnd, propsys.IID_IPropertyStore)
        return store.GetValue(pscon.PKEY_AppUserModel_ID).GetValue() or ""
    except pythoncom.com_error:
        return ""


def _process_info(hwnd):
    """(program path, Store app id) of the process behind a window; '' where unknown."""
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = wintypes.HANDLE
    pid = win32process.GetWindowThreadProcessId(hwnd)[1]
    handle = wintypes.HANDLE(kernel.OpenProcess(0x1000, False, pid))  # limited information: works for most apps
    if not handle:
        return "", ""
    try:
        found = []
        for ask in (lambda buf, size: kernel.QueryFullProcessImageNameW(handle, 0, buf, size) != 0,
                    lambda buf, size: kernel.GetApplicationUserModelId(handle, size, buf) == 0):
            buf, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
            found.append(buf.value if ask(buf, ctypes.byref(size)) else "")
        return tuple(found)
    finally:
        kernel.CloseHandle(handle)


def _is_real(hwnd):
    import ctypes
    if not win32gui.IsWindowVisible(hwnd) or not win32gui.GetWindowText(hwnd):
        return False
    if win32gui.GetClassName(hwnd) in SHELL_WINDOWS or win32gui.GetWindow(hwnd, win32con.GW_OWNER):
        return False
    if win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOOLWINDOW:
        return False
    cloaked = ctypes.c_int(0)  # suspended Store apps keep an invisible window
    ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4)
    if cloaked.value == 2 and not _elsewhere(hwnd):
        return False
    return cloaked.value in (0, 2) and win32process.GetWindowThreadProcessId(hwnd)[1] != win32api.GetCurrentProcessId()


def _elsewhere(hwnd):
    """True if a hidden window is just on another virtual desktop, not one Windows keeps for itself."""
    try:
        import pyvda
        return pyvda.AppView(hwnd=hwnd).is_shown_in_switchers()
    except Exception:
        return False


def _same_program(path, program):
    """Whether a window's program is the one in the Start menu. Some apps (Wispr Flow, Slack) start through a
    launcher of the same name, one folder above an "app-1.2.3" folder that holds the real one."""
    path, program = os.path.normcase(path), os.path.normcase(program)
    if not program.endswith(".exe"):
        return False
    folder = os.path.dirname(path)
    return path == program or (os.path.basename(path) == os.path.basename(program)
                               and os.path.basename(folder).startswith("app-")
                               and os.path.dirname(folder) == os.path.dirname(program))


def _program(app_id):
    """The program a Start menu entry runs, or '' if it passes arguments (then other apps may share the program)."""
    item = Dispatch("Shell.Application").NameSpace("shell:AppsFolder").ParseName(app_id)
    if not item or item.ExtendedProperty("System.Link.Arguments"):
        return ""
    return item.ExtendedProperty("System.Link.TargetParsingPath") or ""


def _plain(text):
    """Letters and digits only, so "snip to cal" matches "snip_to_cal"."""
    return re.sub(r"[\W_]+", "", text.casefold())


def _matching(found, name):
    """The windows whose title mentions the name. A whole part of the title (VS Code's folder) beats a mere mention."""
    name = _plain(name)
    parts = {h: [_plain(p) for p in re.split(r" [-\u2013\u2014] ", win32gui.GetWindowText(h))] for h in found}
    return ([h for h in found if name in parts[h]]
            or [h for h in found if name and any(name in p for p in parts[h])])


def app_windows(app_id, title=None):
    """(the app's windows, whether you are in the first), last used first. With title, only those that mention it."""
    pythoncom.CoInitialize()
    program, windows, found = _program(app_id), [], []
    win32gui.EnumWindows(lambda h, _: windows.append(h) if _is_real(h) else None, None)  # front to back
    for hwnd in windows:
        own_id = _window_app_id(hwnd)
        path, store_id = _process_info(hwnd)
        same_program = _same_program(path, program) and "_crx_" not in own_id  # web app
        if same_program or app_id.lower() in (own_id.lower(), store_id.lower()):
            found.append(hwnd)
    if title:
        found = _matching(found, title)
    return found, bool(found) and found[0] == windows[0]


def find_window(app_id, title=None):
    """The app's most recently used window, or None. If you are already in one and it has others, the next one."""
    found, current = app_windows(app_id, title)
    if len(found) > 1 and current:
        return found[1]
    return found[0] if found else None


def close(hwnds, wait=2):
    """Ask windows to close, as their X button does. Returns those still open after wait seconds."""
    for hwnd in hwnds:
        if win32gui.IsWindow(hwnd):     # closing one can take another with it
            win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
    end = time.time() + wait
    while True:
        left = [h for h in hwnds if win32gui.IsWindow(h) and win32gui.IsWindowVisible(h)]
        if not left or time.time() > end:
            return left
        time.sleep(0.05)


def bring_up(hwnd):
    """Switch to a window. False if Windows refuses."""
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    for _ in range(2):
        try:
            win32gui.SetForegroundWindow(hwnd)
            return True
        except win32gui.error:
            # Refused because the last key press went to another app. A key no app reacts to makes it ours again.
            win32api.keybd_event(0xE8, 0, 0, 0)
            win32api.keybd_event(0xE8, 0, win32con.KEYEVENTF_KEYUP, 0)
    return False


# ---------------------------------------------------------------- whichever window

front = None    # the window you were in when the bar opened; bar.py sets it
MODIFIERS = (win32con.VK_CONTROL, win32con.VK_SHIFT, win32con.VK_MENU, win32con.VK_LWIN, win32con.VK_RWIN)


def real_windows():
    """Every app window, front to back."""
    pythoncom.CoInitialize()
    found = []
    win32gui.EnumWindows(lambda h, _: found.append(h) if _is_real(h) else None, None)
    return found


def current(hwnd):
    """The window "this" means: the one given if it is an app window, else the frontmost one."""
    if hwnd and win32gui.IsWindow(hwnd) and _is_real(hwnd):
        return hwnd
    return next(iter(real_windows()), None)


def mentioning(name):
    """Windows whose title mentions the name, front to back."""
    return _matching(real_windows(), name)


def title(hwnd, limit=60):
    text = win32gui.GetWindowText(hwnd)
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def program(hwnd):
    """"chrome.exe"."""
    return os.path.basename(_process_info(hwnd)[0]).lower()


def on_other_desktop(hwnd):
    try:
        import pyvda
        return pyvda.AppView(hwnd=hwnd).desktop.number != pyvda.VirtualDesktop.current().number
    except Exception:       # a new Windows build can break pyvda
        return False


def send_keys(hwnd, *chords):
    """Switch to the window and press these key combinations. False, with nothing pressed, if it won't come forward."""
    if not bring_up(hwnd):
        return False
    end = time.time() + 1.5
    while win32gui.GetForegroundWindow() != hwnd or any(win32api.GetAsyncKeyState(k) & 0x8000 for k in MODIFIERS):
        if time.time() > end:
            return False
        time.sleep(0.03)
    for chord in chords:
        if win32gui.GetForegroundWindow() != hwnd:      # never type into something else
            return False
        for key in chord:
            win32api.keybd_event(key, win32api.MapVirtualKey(key, 0), 0, 0)
        for key in reversed(chord):
            win32api.keybd_event(key, win32api.MapVirtualKey(key, 0), win32con.KEYEVENTF_KEYUP, 0)
        time.sleep(0.05)
    return True


# ---------------------------------------------------------------- moving

# place: where in the screen's work area, as fractions (left, top, width, height)
PLACES = {"left": (0, 0, .5, 1), "right": (.5, 0, .5, 1), "top": (0, 0, 1, .5), "bottom": (0, .5, 1, .5),
          "top_left": (0, 0, .5, .5), "top_right": (.5, 0, .5, .5), "bottom_left": (0, .5, .5, .5),
          "bottom_right": (.5, .5, .5, .5), "center": (.15, .1, .7, .8)}
MOVES = [*PLACES, "maximize", "minimize", "restore", "other_screen"]


def screen_of(hwnd):
    return win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST)


def snapshot(hwnd):
    """Where a window is now, for put_back."""
    return win32gui.GetWindowPlacement(hwnd), win32gui.GetWindowRect(hwnd)


def put_back(hwnd, snap):
    placement, (left, top, right, bottom) = snap
    win32gui.SetWindowPlacement(hwnd, placement)
    if placement[1] == win32con.SW_SHOWNORMAL:     # a snapped window isn't where its placement says
        win32gui.SetWindowPos(hwnd, 0, left, top, right - left, bottom - top,
                              win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE)


def _set_frame(hwnd, x, y, w, h):
    """Put what you see of the window at this rectangle. Windows adds invisible resize borders around it."""
    import ctypes
    from ctypes import wintypes
    for _ in range(2):      # moving to a screen with another scaling resizes it, so set it again
        outer, seen = win32gui.GetWindowRect(hwnd), wintypes.RECT()
        left = top = right = bottom = 0
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(seen), 16) == 0:
            left, top = max(0, seen.left - outer[0]), max(0, seen.top - outer[1])
            right, bottom = max(0, outer[2] - seen.right), max(0, outer[3] - seen.bottom)
        win32gui.SetWindowPos(hwnd, 0, x - left, y - top, w + left + right, h + top + bottom,
                              win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE)


def move(hwnd, place, screen=None):
    """Move, size, minimize or maximize a window. screen is the monitor to use, by default the window's own.
    Raises win32gui.error if Windows refuses, as it does for apps run as administrator."""
    if place == "minimize":
        win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
        return
    if on_other_desktop(hwnd):     # bring it here rather than switching desktops
        try:
            import pyvda
            pyvda.AppView(hwnd=hwnd).move(pyvda.VirtualDesktop.current())
        except Exception:
            pass
    if place == "restore":
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        return
    own = screen_of(hwnd)
    maximized = win32gui.GetWindowPlacement(hwnd)[1] == win32con.SW_SHOWMAXIMIZED
    target = screen or own
    if place == "other_screen":
        screens = [m[0] for m in win32api.EnumDisplayMonitors()]
        if len(screens) < 2:
            raise ValueError("There is only one screen")
        target = screens[(screens.index(int(own)) + 1) % len(screens)] if int(own) in map(int, screens) else screens[0]
    if win32gui.IsIconic(hwnd) or maximized:
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    left, top, right, bottom = win32api.GetMonitorInfo(target)["Work"]
    width, height = right - left, bottom - top
    fx, fy, fw, fh = PLACES["center" if place in ("maximize", "other_screen") else place]
    _set_frame(hwnd, left + round(fx * width), top + round(fy * height), round(fw * width), round(fh * height))
    if place == "maximize" or (place == "other_screen" and maximized):
        win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
