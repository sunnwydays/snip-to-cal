"""Tray app: the Alt+Space / F15 bar (bar.py), plus calendar snips.
Click = snip the screen center; right-click for the menu.

pythonw tray.py
"""
import subprocess
import sys
from pathlib import Path

import pystray
import win32api
import win32event
import winerror
from dotenv import load_dotenv
from PIL import Image, ImageDraw

import actions
from bar import Bar

ROOT = Path(__file__).resolve().parent
SCRIPT = ROOT / "snip_to_cal.py"
PYTHONW = ROOT / ".venv" / "Scripts" / "pythonw.exe"


def run(*args):
    """Each snip is its own process (tkinter card needs its own main loop)."""
    subprocess.Popen([str(PYTHONW), str(SCRIPT), *args], cwd=ROOT)


def make_icon():
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((4, 8, 60, 60), 8, fill="#7aa2f7")
    d.rectangle((4, 8, 60, 22), fill="#3b5bdb")
    d.rectangle((16, 2, 22, 14), fill="#ececf1")
    d.rectangle((42, 2, 48, 14), fill="#ececf1")
    d.rectangle((18, 32, 46, 48), outline="#1f1f23", width=3)
    return img


def edit_nicknames():
    if not actions.NICKNAMES.exists():
        actions.NICKNAMES.write_text("{}", encoding="utf-8")
    subprocess.Popen(["notepad.exe", str(actions.NICKNAMES)])


def main():
    lock = win32event.CreateMutex(None, False, "snip-to-cal-tray")  # held until the app quits
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        return
    load_dotenv(ROOT / ".env")
    bar = Bar()

    def quit_app(icon):
        icon.stop()
        bar.root.after(0, bar.root.destroy)

    icon = pystray.Icon("snip-to-cal", make_icon(), "Snip to Calendar", pystray.Menu(
        pystray.MenuItem("Snip screen", lambda: run(), default=True),
        pystray.MenuItem("Manual snip", lambda: run("--snip")),
        pystray.MenuItem("Edit app nicknames", edit_nicknames),
        pystray.MenuItem("Quit", quit_app),
    ))
    icon.run_detached()
    bar.run()
    del lock


if __name__ == "__main__":
    main()
