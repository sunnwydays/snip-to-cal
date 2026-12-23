"""Tray app: the Alt+Space / F15 bar (bar.py), plus calendar snips.
Click = snip the screen center; right-click for the menu.

pythonw tray.py
"""
import os
import subprocess
import sys
from pathlib import Path

import pystray
import win32api
import win32con
import win32event
import winerror
from dotenv import load_dotenv
from PIL import Image

import actions
import corrections
from bar import Bar

ROOT = Path(__file__).resolve().parent
SCRIPT = ROOT / "snip_to_cal.py"
PYTHONW = ROOT / ".venv" / "Scripts" / "pythonw.exe"


def run(*args):
    """Each snip is its own process (tkinter card needs its own main loop)."""
    subprocess.Popen([str(PYTHONW), str(SCRIPT), *args], cwd=ROOT)


def edit(path, empty):
    if not path.exists():
        path.write_text(empty, encoding="utf-8")
    subprocess.Popen(["notepad.exe", str(path)])


def wait_for(pid):
    """Let the copy being restarted exit first: it still holds the lock and the hotkeys."""
    try:
        process = win32api.OpenProcess(win32con.SYNCHRONIZE, False, pid)
    except win32api.error:  # already gone
        return
    win32event.WaitForSingleObject(process, 10000)


def main():
    if sys.argv[1:2] == ["--after"]:
        wait_for(int(sys.argv[2]))
    lock = win32event.CreateMutex(None, False, "snip-to-cal-tray")  # held until the app quits
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        return
    load_dotenv(ROOT / ".env")
    bar = Bar()

    again = []

    def restart_app(icon):
        again.append(True)
        quit_app(icon)

    def quit_app(icon):
        icon.stop()
        bar.root.after(0, bar.root.destroy)

    icon = pystray.Icon("snip-to-cal", Image.open(ROOT / "jarvis.ico"), "Snip to Calendar", pystray.Menu(
        pystray.MenuItem("Snip screen", lambda: run(), default=True),
        pystray.MenuItem("Manual snip", lambda: run("--snip")),
        pystray.MenuItem("Copy text", lambda: bar.root.after(0, bar.copy_text)),
        pystray.MenuItem("Edit app nicknames", lambda: edit(actions.NICKNAMES, "{}")),
        pystray.MenuItem("Edit corrections", lambda: edit(corrections.FILE, "[]")),
        pystray.MenuItem("Restart", restart_app),
        pystray.MenuItem("Quit", quit_app),
    ))
    icon.run_detached()
    bar.run()
    if again:       # a new process, so changes to the code are picked up
        subprocess.Popen([str(PYTHONW), str(ROOT / "tray.py"), "--after", str(os.getpid())], cwd=ROOT)
    del lock


if __name__ == "__main__":
    main()
