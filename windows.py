"""Finds an app's open window, so "Notepad" switches to it instead of opening another."""
import contextlib
import ctypes
import os
import re
import time
from ctypes import wintypes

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
    launcher of the same name, one folder above an "app-1.2.3" folder that holds the real one. Autodesk's
    FusionLauncher.exe and Fusion360.exe are in folders side by side, each named by a long version code."""
    path, program = os.path.normcase(path), os.path.normcase(program)
    if not program.endswith(".exe"):
        return False
    folder = os.path.dirname(path)
    launcher = re.fullmatch(r"(.+)launcher\.exe", os.path.basename(program))
    if launcher and os.path.basename(path).startswith(launcher[1]):
        home = os.path.dirname(program)
        if os.path.dirname(folder) == os.path.dirname(home) and \
                all(re.fullmatch(r"[0-9a-f]{32,}", os.path.basename(f)) for f in (folder, home)):
            return True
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
    """Letters and digits only, so "my app" matches "my_app"."""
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
        # File Explorer's Start menu entry names no program and its windows no app id, so go by their class
        explorer = app_id.lower() == "microsoft.windows.explorer" and win32gui.GetClassName(hwnd) == "CabinetWClass"
        if same_program or explorer or app_id.lower() in (own_id.lower(), store_id.lower()):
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


def is_folder(hwnd):
    """Whether it is a File Explorer window."""
    return win32gui.GetClassName(hwnd) == "CabinetWClass"


def hide(hwnds):
    """Take windows off the screen that won't close."""
    for hwnd in hwnds:
        if win32gui.IsWindow(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_HIDE)


def bring_up(hwnd):
    """Switch to a window. False if Windows refuses."""
    if on_other_desktop(hwnd):     # focusing it wouldn't switch desktops
        try:
            _show_desktop(desktop_of(hwnd))
        except ValueError:
            pass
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


def titled(pattern):
    """The visible windows whose title matches, on any desktop."""
    found = []
    win32gui.EnumWindows(lambda h, _: found.append(h) if win32gui.IsWindowVisible(h)
                         and re.search(pattern, win32gui.GetWindowText(h), re.I) else None, None)
    return found


def bring_up_titled(pattern, before=(), wait=3):
    """Go to the window that comes to match, switching desktop if need be. One not in `before` wins; after half the
    wait, any match will do. False if there is none."""
    pythoncom.CoInitialize()
    start = time.time()
    while True:
        found = titled(pattern)
        new = [h for h in found if h not in before]
        if new or (found and time.time() - start > wait / 2):
            return bring_up((new or found)[0])
        if time.time() - start > wait:
            return False
        time.sleep(0.1)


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


# ---------------------------------------------------------------- on top


def on_top(hwnd):
    return bool(win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOPMOST)


def set_on_top(hwnd, on):
    """Keep a window above the others, or stop. Raises win32gui.error if Windows refuses."""
    win32gui.SetWindowPos(hwnd, win32con.HWND_TOPMOST if on else win32con.HWND_NOTOPMOST, 0, 0, 0, 0,
                          win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE)


# ---------------------------------------------------------------- moving

# place: where in the screen's work area, as fractions (left, top, width, height)
PLACES = {"left": (0, 0, .5, 1), "right": (.5, 0, .5, 1), "top": (0, 0, 1, .5), "bottom": (0, .5, 1, .5),
          "top_left": (0, 0, .5, .5), "top_right": (.5, 0, .5, .5), "bottom_left": (0, .5, .5, .5),
          "bottom_right": (.5, .5, .5, .5), "center": (.15, .1, .7, .8)}
MOVES = [*PLACES, "maximize", "minimize", "restore", "other_screen"]
SCREENS = ["left", "right", "main", "second", "other"]

_user32 = ctypes.WinDLL("user32")
_user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
_user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
_user32.GetWindowDpiAwarenessContext.restype = ctypes.c_void_p
_user32.GetWindowDpiAwarenessContext.argtypes = [ctypes.c_void_p]
_user32.GetAwarenessFromDpiAwarenessContext.argtypes = [ctypes.c_void_p]


@contextlib.contextmanager
def _true_pixels():
    """Screens with different scaling only line up in real pixels. Without this, Windows gives made-up ones."""
    before = _user32.SetThreadDpiAwarenessContext(-4)     # per monitor, v2
    try:
        yield
    finally:
        _user32.SetThreadDpiAwarenessContext(before)


@_true_pixels()
def seen_rect(hwnd):
    """The edges you can see of a window, in real pixels. None if it is closed or minimized."""
    if not win32gui.IsWindow(hwnd) or win32gui.IsIconic(hwnd):
        return None
    seen = wintypes.RECT()
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(seen), 16) == 0:
        return seen.left, seen.top, seen.right, seen.bottom
    try:
        return win32gui.GetWindowRect(hwnd)
    except win32gui.error:
        return None


@_true_pixels()
def true_screen(monitor):
    return win32api.GetMonitorInfo(monitor)["Monitor"]


def screen_of(hwnd):
    return win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST)


def screen_named(word, hwnd):
    """The monitor meant by "left", "right", "main", "second" or "other". "other" is the next one from the window's."""
    screens = sorted((int(m[0]) for m in win32api.EnumDisplayMonitors()),
                     key=lambda s: win32api.GetMonitorInfo(s)["Monitor"][:2])
    if word in ("second", "other") and len(screens) < 2:
        raise ValueError("There is only one screen")
    main = next((s for s in screens if win32api.GetMonitorInfo(s)["Flags"] & 1), screens[0])
    if word == "left":
        return screens[0]
    if word == "right":
        return screens[-1]
    if word == "main":
        return main
    if word == "second":
        return next(s for s in screens if s != main)
    own = int(screen_of(hwnd))
    return screens[(screens.index(own) + 1) % len(screens)] if own in screens else screens[0]


@_true_pixels()
def snapshot(hwnd):
    """Where a window is now, for put_back."""
    return win32gui.GetWindowPlacement(hwnd), win32gui.GetWindowRect(hwnd)


@_true_pixels()
def put_back(hwnd, snap):
    placement, (left, top, right, bottom) = snap
    if placement[1] == win32con.SW_SHOWMAXIMIZED:     # setting the placement would maximize it on the screen it's on
        move(hwnd, "maximize", win32api.MonitorFromRect((left, top, right, bottom), win32con.MONITOR_DEFAULTTONEAREST))
        return
    win32gui.SetWindowPlacement(hwnd, placement)
    if placement[1] == win32con.SW_SHOWNORMAL:     # a snapped window isn't where its placement says
        win32gui.SetWindowPos(hwnd, 0, left, top, right - left, bottom - top,
                              win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE)


def _set_frame(hwnd, x, y, w, h, screen):
    """Put what you see of the window at this rectangle. Windows adds invisible resize borders around it."""
    import ctypes
    from ctypes import wintypes
    # An older app, with no per-screen scaling, is blown up if even an invisible edge hangs onto another screen
    older = _user32.GetAwarenessFromDpiAwarenessContext(_user32.GetWindowDpiAwarenessContext(hwnd)) != 2
    for _ in range(2):      # moving to a screen with another scaling resizes it, so set it again
        outer, seen = win32gui.GetWindowRect(hwnd), wintypes.RECT()
        left = top = right = bottom = 0
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(seen), 16) == 0:
            borders = (seen.left - outer[0], seen.top - outer[1], outer[2] - seen.right, outer[3] - seen.bottom)
            # capped: while a window is being rescaled for another screen, the two rectangles can be far apart
            left, top, right, bottom = (min(max(0, b), 32) for b in borders)
        x1, y1, x2, y2 = x - left, y - top, x + w + right, y + h + bottom
        if older:
            sl, st, sr, sb = win32api.GetMonitorInfo(screen)["Monitor"]
            x1, y1, x2, y2 = max(x1, sl), max(y1, st), min(x2, sr), min(y2, sb)
        win32gui.SetWindowPos(hwnd, 0, x1, y1, x2 - x1, y2 - y1, win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE)


@_true_pixels()
def move(hwnd, place, screen=None):
    """Move, size, minimize or maximize a window. screen is the monitor to use, by default the window's own.
    With no place it goes to that screen as it is: full screen stays full screen, a half stays a half.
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
    if place == "other_screen":
        place, screen = None, screen_named("other", hwnd)
    own = int(screen_of(hwnd))
    target = int(screen or own)
    flags, shown = win32gui.GetWindowPlacement(hwnd)[:2]
    minimized = win32gui.IsIconic(hwnd)
    maximized = shown == win32con.SW_SHOWMAXIMIZED or (minimized and bool(flags & 2))     # 2: restores to maximized
    if minimized or (maximized and (place or target != own)):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    if not place:
        if target == own:
            return
        if maximized:
            place = "maximize"
    if place:
        fx, fy, fw, fh = PLACES["center" if place == "maximize" else place]
    else:   # the same part of the other screen
        left, top, right, bottom = win32api.GetMonitorInfo(own)["Work"]
        x, y, x2, y2 = win32gui.GetWindowRect(hwnd)
        fw, fh = min(1, (x2 - x) / (right - left)), min(1, (y2 - y) / (bottom - top))
        fx = min(max(0, (x - left) / (right - left)), 1 - fw)
        fy = min(max(0, (y - top) / (bottom - top)), 1 - fh)
    left, top, right, bottom = win32api.GetMonitorInfo(target)["Work"]
    width, height = right - left, bottom - top
    _set_frame(hwnd, left + round(fx * width), top + round(fy * height), round(fw * width), round(fh * height), target)
    if place == "maximize":
        win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)


# ---------------------------------------------------------------- virtual desktops
# Windows has no public way to do this to other programs' windows, so pyvda uses the shell's private interfaces.
# Desktops are numbered from 1, left to right as in Task View.


@contextlib.contextmanager
def _desktops():
    """pyvda, with anything that goes wrong as a ValueError that can be shown."""
    try:
        import pyvda
        yield pyvda
    except ValueError:
        raise
    except Exception as e:      # a new Windows build can break pyvda
        raise ValueError("Windows wouldn't do that with virtual desktops") from e


def current_desktop():
    """The number of the desktop you are on, or None if Windows won't say."""
    try:
        with _desktops() as pyvda:
            return pyvda.VirtualDesktop.current().number
    except ValueError:
        return None


def desktop_of(hwnd):
    """The number of the desktop a window is on. None if it is on all of them, or unknown."""
    try:
        with _desktops() as pyvda:
            return pyvda.AppView(hwnd=hwnd).desktop.number
    except ValueError:
        return None


def desktop_named(word):
    """The number meant by "2", "next", "previous", "other" or "here"."""
    with _desktops() as pyvda:
        count, here = len(pyvda.get_virtual_desktops()), pyvda.VirtualDesktop.current().number
    number = {"here": here, "next": here + 1, "previous": here - 1, "other": 3 - here}.get(word)
    if word == "other" and count != 2:
        raise ValueError("There is only one desktop" if count < 2 else f"Say which desktop: there are {count}")
    if number is None:
        number = int(word) if str(word).isdigit() else 0
    if not 1 <= number <= count:
        if word in ("next", "previous"):
            raise ValueError(f"There is no {word} desktop")
        raise ValueError(f"There is no desktop {word}: there {'is' if count == 1 else 'are'} {count}")
    return number


def move_to_desktop(hwnd, number):
    """Send a window to a desktop, without going there."""
    with _desktops() as pyvda:
        view = pyvda.AppView(hwnd=hwnd)
        if view.is_pinned() or view.is_app_pinned():
            raise ValueError("It is set to show on all desktops")
        view.move(pyvda.VirtualDesktop(number))
    end = time.time() + 1
    while desktop_of(hwnd) != number:
        if time.time() > end:
            raise ValueError("It didn't move")
        time.sleep(0.05)


def _show_desktop(number):
    with _desktops() as pyvda:
        pyvda.VirtualDesktop(number).go()
    time.sleep(0.15)


def go_to_desktop(number):
    """Switch desktops, and give the focus to the top window there."""
    _show_desktop(number)
    if desktop_of(win32gui.GetForegroundWindow()) != number:     # it can stay with the window left behind
        top = next((h for h in real_windows() if desktop_of(h) == number and not win32gui.IsIconic(h)), None)
        if top:
            bring_up(top)
