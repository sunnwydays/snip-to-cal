"""Experiment: fill in a question for Claude, Codex or Antigravity in VS Code. Never sends it.

    pip install uiautomation pyvda
    python scripts/try_ask_agent.py claude "why is this broken?" [--project snip-to-cal]
    python scripts/try_ask_agent.py codex|antigravity "..."

Controls are found by name through Windows UI Automation, so screen size and layout don't matter.
claude       opens a new chat from a link, question filled in
codex        opens the sidebar and sets the text directly, no focus needed
antigravity  ignores set text, so it needs focus and typed characters
A box that already has a draft is left alone.
"""
import argparse
import ctypes
import ctypes.wintypes as wt
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

import comtypes
import uiautomation as auto
from pyvda import AppView, VirtualDesktop

CODE = Path.home() / "AppData/Local/Programs/Microsoft VS Code/Code.exe"
BUTTON, COMBO, EDIT, TAB = 50000, 50003, 50004, 50019	# UI Automation control types
WAIT_S = 20			# limit for a panel to load, seconds
user32 = ctypes.windll.user32


def find(win, ctype, match, text=None):
    """First control of this type where match(name, class) is true, and holding `text` if given."""
    uia = auto.uiautomation._AutomationClient.instance().IUIAutomation
    try:
        found = win.Element.FindAll(4, uia.CreatePropertyCondition(30003, ctype))
        for i in range(found.Length):
            try:
                c = auto.Control.CreateControlFromElement(found.GetElement(i))
                if match(c.Name, c.ClassName) and (text is None or text_of(c) == text):
                    return c
            except comtypes.COMError:
                pass  # vanished while the page was loading
    except comtypes.COMError:
        pass
    return None


def wait(fn, seconds=WAIT_S):
    end = time.time() + seconds
    while time.time() < end:
        r = fn()
        if r:
            return r
        time.sleep(0.2)
    return None


def text_of(box):
    return (box.GetPattern(auto.PatternId.ValuePattern).Value or "").strip()


def press(c):
    p = c.GetPattern(auto.PatternId.InvokePattern)
    p.Invoke() if p else c.GetPattern(auto.PatternId.LegacyIAccessiblePattern).DoDefaultAction()


def vscode_window(project):
    """Front-most match. EnumWindows also lists other virtual desktops; UI Automation's own list doesn't."""
    end = f" - {project} - Visual Studio Code" if project else "Visual Studio Code"
    hits = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def check(hwnd, _):
        buf = ctypes.create_unicode_buffer(512)
        user32.GetClassNameW(hwnd, buf, 512)
        if buf.value == "Chrome_WidgetWin_1" and user32.IsWindowVisible(hwnd):
            user32.GetWindowTextW(hwnd, buf, 512)
            if f" - {buf.value}".endswith(end):
                hits.append(hwnd)
        return True
    user32.EnumWindows(check, 0)
    if not hits:
        sys.exit(f"No VS Code window for {project or 'any project'}")
    return auto.ControlFromHandle(hits[0])


def bring_forward(win):
    # Focusing a window on another virtual desktop doesn't switch to it, so switch first
    desktop = AppView(win.NativeWindowHandle).desktop
    if desktop.number != VirtualDesktop.current().number:
        desktop.go()
        time.sleep(0.4)
    if user32.GetForegroundWindow() != win.NativeWindowHandle:
        win.SetActive()
    if not wait(lambda: user32.GetForegroundWindow() == win.NativeWindowHandle, 3):
        sys.exit("Windows would not bring VS Code forward")


def type_text(text):
    """Send all characters in one burst, so other typing can't land in the middle."""
    class KEY(ctypes.Structure):
        _fields_ = [("vk", wt.WORD), ("scan", wt.WORD), ("flags", wt.DWORD), ("time", wt.DWORD),
                    ("extra", ctypes.c_size_t)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wt.DWORD), ("ki", KEY), ("pad", ctypes.c_ubyte * 8)]

    data = text.encode("utf-16-le")
    units = [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]
    keys = [INPUT(1, KEY(0, u, 4 | up, 0, 0)) for u in units for up in (0, 2)]
    user32.SendInput(len(keys), (INPUT * len(keys))(*keys), ctypes.sizeof(INPUT))


def ask_claude(win, text, user_data_dir):
    bring_forward(win)  # the link opens in the VS Code window used last
    extra = ["--user-data-dir", user_data_dir] if user_data_dir else []
    link = "vscode://anthropic.claude-code/open?prompt=" + urllib.parse.quote(text, safe="")
    subprocess.Popen([str(CODE), *extra, "--open-url", "--", link],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # Every open Claude tab has a box with this name, so look for the one holding the question
    return lambda: find(win, EDIT, lambda n, c: n == "Message input", text)


def ask_codex(win, text):
    get = lambda: find(win, EDIT, lambda n, c: "ProseMirror" in c)
    if not get():
        b = find(win, BUTTON, lambda n, c: n == "Open Codex Sidebar") or sys.exit("No Codex button: open a file first")
        press(b)
    box = wait(get) or sys.exit("Codex box did not appear")
    if text_of(box):
        sys.exit("Codex has a draft: left alone")
    box.GetPattern(auto.PatternId.ValuePattern).SetValue(text)
    return get


def ask_antigravity(win, text):
    get = lambda: find(win, COMBO, lambda n, c: n == "Message input")
    if not get():
        press(find(win, TAB, lambda n, c: n.startswith("Antigravity")) or sys.exit("No Antigravity icon"))
    box = wait(get) or sys.exit("Antigravity box did not appear")
    if text_of(box):
        sys.exit("Antigravity has a draft: left alone")
    bring_forward(win)
    box.SetFocus()

    def focused():
        f = auto.GetFocusedControl()
        return (f and f.ControlType == COMBO and f.Name == "Message input"
                and user32.GetForegroundWindow() == win.NativeWindowHandle)
    if not wait(focused, 2):
        sys.exit("Focus is somewhere else: nothing typed")
    type_text(text)
    return get


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("agent", choices=["claude", "codex", "antigravity"])
    ap.add_argument("question")
    ap.add_argument("--project", help="folder name shown in the VS Code title")
    ap.add_argument("--user-data-dir", help="for testing in a separate VS Code instance")
    args = ap.parse_args()
    text = " ".join(args.question.split())  # a typed newline would send the message
    t0 = time.time()
    win = vscode_window(args.project)
    if args.agent == "claude":
        get = ask_claude(win, text, args.user_data_dir)
    else:
        get = {"codex": ask_codex, "antigravity": ask_antigravity}[args.agent](win, text)

    def landed():
        box = get()
        return box and text_of(box) == text
    ok = wait(landed)
    print(f"{args.agent}: {'filled in, not sent' if ok else 'could NOT confirm the text'} ({time.time() - t0:.1f}s)")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
