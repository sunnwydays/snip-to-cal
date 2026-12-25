"""Reads and closes browser tabs through Windows UI Automation. Only the tabs' titles can be seen, not addresses."""
import re
import time

import win32con

import windows

BROWSERS = {"chrome.exe", "brave.exe", "msedge.exe", "firefox.exe", "vivaldi.exe", "opera.exe"}
BUTTON, TAB, DOCUMENT = 50000, 50019, 50030      # UI Automation control types
# Things a browser adds to a tab's name
NOISE = re.compile(r"\s+-\s+(?:Memory usage|Audio (?:playing|muted)|Part of (?:unnamed )?group|Pinned)\b.*$", re.I)


def browser_windows():
    return [h for h in windows.real_windows() if windows.program(h) in BROWSERS]


def of(hwnd):
    """[(title, control)] of a browser window's tabs. Pages can have tabs of their own, so they aren't looked into."""
    import uiautomation as auto
    found = []

    def walk(control, depth):
        for child in control.GetChildren():
            kind = child.ControlType
            if kind == TAB:
                found.append((NOISE.sub("", child.Name), child))
            elif kind != DOCUMENT and depth < 20:
                walk(child, depth + 1)
    walk(auto.ControlFromHandle(hwnd), 0)
    return found


def matching(found, words):
    """The tabs the words mean. A whole part of the title ("... - YouTube") beats a mere mention."""
    name = windows._plain(words)
    if not name:
        return []
    parts = [(t, [windows._plain(p) for p in re.split(r"\s+[-–—|·]\s+", t[0])]) for t in found]
    return ([t for t, p in parts if name in p]
            or [t for t, _ in parts if name in windows._plain(t[0])])


def select(tab):
    """Bring a tab to the front of its window. False if the browser wouldn't."""
    import uiautomation as auto
    try:
        tab[1].GetPattern(auto.PatternId.SelectionItemPattern).Select()
        return True
    except Exception:
        return False


def close(hwnd, tab):
    """Press the tab's own close button, which needs no focus. False if it couldn't be closed."""
    import uiautomation as auto
    title, control = tab
    try:
        buttons = [c for c in control.GetChildren() if c.ControlType == BUTTON]
        named = [c for c in buttons if re.search(r"close|fermer", c.Name, re.I)]
        if named or buttons:
            (named or buttons[-1:])[0].GetPattern(auto.PatternId.InvokePattern).Invoke()
            return True
        control.GetPattern(auto.PatternId.SelectionItemPattern).Select()
        time.sleep(0.1)
        return windows.send_keys(hwnd, (win32con.VK_CONTROL, ord("W")))
    except Exception:       # it went away, or the browser wouldn't say
        return False
