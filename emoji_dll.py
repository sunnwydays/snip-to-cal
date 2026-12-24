"""Loads FriBiDi, so Pillow can join emoji made of several characters. Import before anything imports
PIL.ImageDraw or PIL.ImageFont, which look for it only once, as they load."""

import ctypes
from pathlib import Path

try:
    ctypes.WinDLL(str(Path(__file__).with_name("lib") / "libfribidi-0.dll"))
except OSError:
    pass    # emoji still draw, but a family comes out as three people
