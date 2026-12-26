"""Files a browser is still downloading. They have a stand-in name until they're all there, so the folder says it all."""
import re
import time
from pathlib import Path

from win32com.shell import shell, shellcon

import pcstats

UNFINISHED = (".crdownload", ".part", ".opdownload")        # Brave, Chrome and Edge, Firefox, Opera
GOING_S = 60        # one that nothing was written to for this long is paused, or was left behind


def folder():
    return Path(shell.SHGetKnownFolderPath(shellcon.FOLDERID_Downloads))


def unfinished(path):
    return path.suffix.lower() in UNFINISHED


def going():
    """The ones being downloaded right now, latest first."""
    found = []
    for path in folder().iterdir():
        if unfinished(path):
            try:
                info = path.stat()
            except OSError:     # it finished just now
                continue
            if time.time() - info.st_mtime < GOING_S:
                found.append((info.st_ctime, path))
    return [path for _, path in sorted(found, reverse=True)]


def find(number, path):
    """Where the file with this number is now. It keeps that number when it's renamed. path: where it was."""
    for at in (path, *path.parent.iterdir()):
        try:
            if at.stat().st_ino == number:
                return at
        except OSError:
            continue
    return None


def name(path):
    """What it is, or will be, called. "" if the browser doesn't know yet."""
    called = path.stem if unfinished(path) else path.name
    return "" if unfinished(path) and re.fullmatch(r"Unconfirmed \d+|[\w-]{8,}", called) else called


def size(n):
    return f"{n / pcstats.GB:.1f} GB" if n >= pcstats.GB else f"{n / 2 ** 20:.0f} MB" if n >= 2 ** 20 else f"{n / 1024:.0f} KB"
