"""Tray app: the Alt+Space / F15 / forward button bar (bar.py) and its icon. Click = open the bar; right-click for the menu.

pythonw tray.py
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import emoji_dll  # noqa: F401  (before anything imports PIL)
import pystray
import pythoncom
import win32api
import win32con
import win32event
import winerror
from win32com.client import Dispatch
from win32com.shell import shell, shellcon
from dotenv import load_dotenv
from PIL import Image

import actions
import ai_usage
import bookmarks
import connectors
import corrections
import discord_chats
import discord_link
import fixes
import printer
import shortcuts
from bar import Bar

ROOT = Path(__file__).resolve().parent
PYTHONW = ROOT / ".venv" / "Scripts" / "pythonw.exe"
STARTUP = Path(shell.SHGetFolderPath(0, shellcon.CSIDL_STARTUP, None, 0)) / "JARVIS.lnk"


def edit(path, empty):
    if not path.exists():
        path.write_text(empty, encoding="utf-8")
    subprocess.Popen(["notepad.exe", str(path)])


def shortcuts_text():
    """The built-in shortcuts, one per line, to start the file with."""
    return "{\n" + ",\n".join(f"  {json.dumps(k)}: {json.dumps(v)}" for k, v in shortcuts.DEFAULTS.items()) + "\n}\n"


def toggle_startup():
    """A shortcut in the Startup folder is what starts the app at login."""
    if STARTUP.exists():
        STARTUP.unlink()
        return
    pythoncom.CoInitialize()    # the menu runs on the tray's thread
    link = Dispatch("WScript.Shell").CreateShortcut(str(STARTUP))
    link.TargetPath = str(PYTHONW)
    link.Arguments = f'"{ROOT / 'tray.py'}"'
    link.WorkingDirectory = str(ROOT)
    link.IconLocation = str(ROOT / "jarvis.ico")
    link.Save()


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
    if discord_chats.available():
        discord_link.start()
    bar = Bar()

    again = []

    def restart_app(icon):
        again.append(True)
        quit_app(icon)

    def quit_app(icon):
        icon.stop()
        bar.root.after(0, bar.root.destroy)

    icon = pystray.Icon("snip-to-cal", Image.open(ROOT / "jarvis.ico"), "Jarvis", pystray.Menu(
        pystray.MenuItem("Open the bar", lambda: bar.root.after(0, bar.toggle), default=True),
        pystray.MenuItem("Edit", pystray.Menu(
            pystray.MenuItem("Connectors", lambda: edit(connectors.FILE, connectors.template_text())),
            pystray.MenuItem("Bookmarks", lambda: edit(bookmarks.FILE, bookmarks.as_text(bookmarks.DEFAULTS))),
            pystray.MenuItem("Shortcuts", lambda: edit(shortcuts.FILE, shortcuts_text())),
            pystray.MenuItem("App nicknames", lambda: edit(actions.NICKNAMES, "{}")),
            pystray.MenuItem("Discord names", lambda: edit(discord_chats.FILE, "{}"),
                             visible=lambda item: discord_chats.available()),
            pystray.MenuItem("Corrections", lambda: edit(corrections.FILE, "[]")),
        )),
        pystray.MenuItem("What can I say?", lambda: os.startfile(ROOT / "docs" / "demo.html")),
        pystray.MenuItem("Start with Windows", lambda: toggle_startup(), checked=lambda item: STARTUP.exists()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Restart", restart_app),
        pystray.MenuItem("Quit", quit_app),
    ))
    icon.run_detached()
    bar.on_timers = lambda text: setattr(icon, "title", text)    # hovering the icon shows the timers
    bar.run()
    if ai_usage.available():
        ai_usage.clear_presence()
    printer.close()
    fixes.stop_running()
    if again:       # a new process, so changes to the code are picked up
        subprocess.Popen([str(PYTHONW), str(ROOT / "tray.py"), "--after", str(os.getpid())], cwd=ROOT)
    del lock


if __name__ == "__main__":
    main()
