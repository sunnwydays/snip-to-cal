"""The look: true per-pixel alpha Liquid Glass windows, vector icons, and redesigned Card.

Uses Win32 UpdateLayeredWindow + fast BitBlt backdrop blur so windows get true semicircular pill corners,
true 22px sheet/card corners, soft diffused drop shadows, glossy vertical sheen, and delicate translucent rims.
"""
import ctypes
import math
import re
import threading
import time
import tkinter as tk
from functools import lru_cache
from pathlib import Path

import emoji_dll  # noqa: F401  (before PIL)
from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

FONTS = Path(__file__).resolve().parent / "fonts"
LOGOS = Path(__file__).resolve().parent / "data" / "logos"
GLASS = "#000000"
FG, DIM, WARN = "#ffffff", "#cdd0d9", "#ffb340"
MARGIN = 16
BODY_SHARE = 0.45      # most of the screen's height a card's long text takes
SHADOW_PAD = 44    # physical pixels, like the blur and offset below
PANEL_RADIUS, BADGE_SIZE, CONTROL_GAP = 22, 28, 8
TITLE_SIZE, BODY_SIZE, CAPTION_SIZE = 16, 14, 12
HERO_SIZE = 28     # the one number a card is about, such as a print's time left
THUMB_H = 72       # a picture on a card, such as a copied one
PRIMARY = (255, 255, 255, 250)
SECONDARY = (255, 255, 255, 200)
HOVER_MS, BACKDROP_MS = 75, 135
COLLAPSE_MS = 100  # the bar turning into a card
AT_ONCE = "at once"
GLIDE_MS = 220     # a card moving to the corner
RESHAPE_MS = 110   # the corner card opening from a pill or shrinking back
LINGER_S = 3        # a card stays this long after the mouse leaves it, or after you unpin it
PINNED_EVERY_MS = 400   # a pinned card can be up all day, so it looks behind itself less often
PIN_BLUE = (10, 132, 255, 225)
QUERY_FADE = 0.25  # fraction of the width change before the confirmation takes over
JOIN = 0.35        # fraction of the change in which the bar and its results become one pane
SPINNER_MS = 32    # target redraw interval, independent of the one-second rotation

_FONT_FILES = {
    "regular": FONTS / "Inter-Regular.ttf",
    "semibold": FONTS / "Inter-SemiBold.ttf",
    "bold": FONTS / "Inter-SemiBold.ttf",
    "display": FONTS / "InterDisplay-Regular.ttf",
}
EMOJI_FONT = "seguiemj.ttf"

_FONT_CACHE = {}
_ICON_CACHE = {}


def load_fonts():
    """Make the fonts in fonts/ usable by this app only. Call before the first window."""
    for font in FONTS.glob("*.ttf"):
        ctypes.windll.gdi32.AddFontResourceExW(str(font), 0x10, 0)  # 0x10 = private to this process


def _cursor():
    import win32api
    try:
        return win32api.GetCursorPos()
    except win32api.error:      # the PC is locked
        return 0, 0


def make_dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except OSError:
        pass


def hwnd_of(win):
    return ctypes.windll.user32.GetAncestor(win.winfo_id(), 2)


def scale_of(win):
    return win.winfo_fpixels("1i") / 96


# ---------------------------------------------------------------- typography (PIL + Tk)

def font_of(family="regular", size=14):
    """Cached Pillow TrueType font from fonts/."""
    key = (family, int(size))
    f = _FONT_CACHE.get(key)
    if f is None:
        path = _FONT_FILES.get(family, _FONT_FILES["regular"])
        try:
            # BASIC keeps Inter drawn the same whether or not FriBidi loaded
            f = ImageFont.truetype(str(path), int(size), layout_engine=ImageFont.Layout.BASIC)
        except OSError:
            try:
                f = ImageFont.truetype("arial.ttf", int(size))
            except OSError:
                f = ImageFont.load_default()
        _FONT_CACHE[key] = f
    return f


# ---------------------------------------------------------------- emoji
# Inter has no emoji, so they're cut out of the text and drawn in colour with Windows' emoji font.

_PICTURE = "[\u00a9\u00ae\u203c\u2049\u2122\u2139\u2194-\u21aa\u2300-\u23ff\u2600-\u27bf\u2b00-\u2bff\U0001f000-\U0001faff]"
_JOINED = _PICTURE + "[\ufe0e\ufe0f\U0001f3fb-\U0001f3ff\U000e0020-\U000e007f]*"
_CLUSTER = re.compile("[\U0001f1e6-\U0001f1ff]{2}|[0-9#*]\ufe0f?\u20e3|"
                      f"{_JOINED}(?:\u200d{_JOINED})*|.", re.DOTALL)
# The older symbols that Windows shows in colour without being asked
_COLOURED = set("⌚⌛⏩⏪⏫⏬⏰⏳◽◾☔☕♈♉♊♋♌♍♎♏♐♑♒♓♿⚓⚡⚪⚫⚽⚾⛄⛅⛎⛔⛪⛲⛳⛵⛺⛽✅✊✋✨❌❎❓❔❕❗➕➖➗➰➿⬛⬜⭐⭕")


def clusters(text):
    """The text as the characters you see: an emoji made of several code points stays in one piece."""
    return _CLUSTER.findall(text)


@lru_cache(maxsize=1024)
def _is_emoji(cluster):
    first = cluster[0]
    if first >= "\U0001f000" or first in _COLOURED or "\ufe0f" in cluster or "\u20e3" in cluster:
        return True
    if not re.match(_PICTURE, first):
        return False
    font = font_of("regular", 20)       # a symbol Inter lacks would be an empty box
    glyph, missing = font.getmask(first), font.getmask("\uffff")
    return glyph.size == missing.size and bytes(glyph) == bytes(missing)


@lru_cache(maxsize=64)
def _emoji_font(size):
    return ImageFont.truetype(EMOJI_FONT, size)


@lru_cache(maxsize=2048)
def _runs(text):
    """(is emoji, piece) pairs: each emoji alone, and the plain text between them."""
    if text.isascii() and "\u20e3" not in text:
        return ((False, text),)
    runs = []
    for c in clusters(text):
        emoji = _is_emoji(c)
        if runs and not emoji and not runs[-1][0]:
            runs[-1] = (False, runs[-1][1] + c)
        else:
            runs.append((emoji, c))
    return tuple(runs)


@lru_cache(maxsize=256)
def _emoji_image(emoji, gfont, alpha):
    """One emoji in colour, placed like _text_mask places text."""
    font = _emoji_font(gfont.px_size)
    img = Image.new("RGBA", (int(font.getlength(emoji)) + 5, gfont.height + 4), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((2, 2 + gfont.ascent), emoji, font=font, anchor="ls", embedded_color=True,
                             fill=(255, 255, 255, 255))
    if alpha < 255:
        img.putalpha(img.getchannel("A").point(lambda v: v * alpha // 255))
    return img


# ---------------------------------------------------------------- gamma-lifted Inter text

_LUT_LIGHT = [min(255, int(round(((i / 255.0) ** 0.72) * 255))) for i in range(256)]
_LUT_DARK = list(range(256))
_GDI_FONT_CACHE = {}


class GdiFont:
    """Inter at one size, measured at 2x so widths are accurate to half a pixel."""

    def __init__(self, style, px_size):
        self.style = style
        self.px_size = max(8, int(round(px_size)))
        self.font = font_of(style, self.px_size)
        self.font2x = font_of(style, self.px_size * 2)
        asc, desc = self.font2x.getmetrics()
        self.ascent = int(round(asc / 2.0))
        self.descent = int(round(desc / 2.0))
        self.height = int(round((asc + desc) / 2.0))
        self._width_cache = {}

    def measure(self, text):
        if not text:
            return 0
        cached = self._width_cache.get(text)
        if cached is not None:
            return cached
        w = sum(_emoji_font(self.px_size).getlength(piece) if emoji else self.font2x.getlength(piece) / 2.0
                for emoji, piece in _runs(text))
        w = max(0, int(round(w)))
        if len(self._width_cache) < 2048:
            self._width_cache[text] = w
        return w


def gdi_font(style="regular", px_size=14):
    """Return a cached Inter font."""
    key = (style, max(8, int(round(px_size))))
    f = _GDI_FONT_CACHE.get(key)
    if f is None:
        f = GdiFont(style, key[1])
        _GDI_FONT_CACHE[key] = f
    return f


def fit_text_gdi(text, gfont, max_w, middle=False):
    if gfont.measure(text) <= max_w:
        return text
    parts = clusters(text)      # cut between emoji, never through one
    if middle:
        # A path component can be hundreds of characters. Bound the number of font measurements.
        lo, hi = 0, len(parts)
        fitted = "…"
        while lo + 1 < hi:
            keep = (lo + hi) // 2
            candidate = "".join(parts[:keep // 3]) + "…" + "".join(parts[-(keep - keep // 3):])
            if gfont.measure(candidate) <= max_w:
                fitted, lo = candidate, keep
            else:
                hi = keep
        return fitted
    keep = len(parts)
    while keep > 1 and gfont.measure("".join(parts[:keep]) + "…") > max_w:
        keep -= 1
    return "".join(parts[:keep]).rstrip() + "…"


def _slots(text, gfont):
    """(character, offset in its slot, slot width). Every digit gets a slot as wide as the widest one, so a
    ticking clock stays put."""
    digit = max(gfont.measure(d) for d in "0123456789")
    for c in clusters(text):
        width = digit if c.isdigit() else gfont.measure(c)
        yield c, (width - gfont.measure(c)) // 2, width


def steady_width(text, gfont):
    return sum(width for _, _, width in _slots(text, gfont))


def steady_ops(x, y, text, gfont, color):
    """Text ops that draw a time with each digit in its own slot."""
    ops = []
    for c, offset, width in _slots(text, gfont):
        if c != " ":
            ops.append((x + offset, y, c, gfont, color))
        x += width
    return ops


def _file_label(path, folder_font, name_font, width):
    """Give the filename two thirds of a long row. Either part can use the other's spare room."""
    folder = path.parent.name or path.drive
    name = path.name or str(path)
    if not folder:
        return "", fit_text_gdi(name, name_font, width, middle=True)
    separator = "  ›  "
    room = width - folder_font.measure(separator)
    folder_limit = max(room // 3, room - name_font.measure(name))
    prefix = fit_text_gdi(folder, folder_font, folder_limit, middle=True) + separator
    return prefix, fit_text_gdi(name, name_font, width - folder_font.measure(prefix), middle=True)


def wrap_text_gdi(text, gfont, max_w):
    lines = []
    for raw_line in (text or "").splitlines() or [""]:
        words = raw_line.split()
        if not words:
            lines.append("")
            continue
        cur = words[0]
        while len(cur) > 1 and gfont.measure(cur) > max_w:
            cut = len(cur) - 1
            while cut > 1 and gfont.measure(cur[:cut]) > max_w:
                cut -= 1
            lines.append(cur[:cut])
            cur = cur[cut:]
        for w in words[1:]:
            cand = f"{cur} {w}"
            if gfont.measure(cand) <= max_w:
                cur = cand
            else:
                lines.append(cur)
                cur = w
                while len(cur) > 1 and gfont.measure(cur) > max_w:
                    cut = len(cur) - 1
                    while cut > 1 and gfont.measure(cur[:cut]) > max_w:
                        cut -= 1
                    lines.append(cur[:cut])
                    cur = cur[cut:]
        lines.append(cur)
    return lines or [""]


@lru_cache(maxsize=512)
def _text_mask(text, gfont, color):
    """The text's shape as an alpha mask, 2 px larger on every side. Never draw on it: it's shared."""
    # Draw at the final size: the font's hinting then puts baselines and crossbars on whole pixel rows.
    # Shrinking a larger drawing leaves them between rows, and Lanczos adds a faint halo.
    pad = 2
    mask = Image.new("L", (gfont.measure(text) + pad * 2 + 1, gfont.height + pad * 2), 0)
    d = ImageDraw.Draw(mask)
    x = float(pad)
    for emoji, piece in _runs(text):
        if emoji:       # left blank here, and drawn over in colour
            x += _emoji_font(gfont.px_size).getlength(piece)
            continue
        for c in piece:     # one at a time, as Pillow rounds each letter's width to a whole pixel at this size
            d.text((x, pad + gfont.ascent), c, font=gfont.font, fill=255, anchor="ls")
            x += gfont.font2x.getlength(c) / 2
    mask = mask.point(_LUT_LIGHT if sum(color[:3]) >= 384 else _LUT_DARK)
    alpha = color[3] if len(color) == 4 else 255
    return mask.point(lambda v: v * alpha // 255) if alpha < 255 else mask


def render_gdi_texts(canvas_rgba, ops):
    """Composite text ops using hinted FreeType with gamma lift (smooth curves, zero fringing).
    Each op is (x, y, text, gfont, color) or (x, y, text, gfont, color, clip_rect).
    """
    if not ops:
        return canvas_rgba
    cw, ch = canvas_rgba.size
    for op in ops:
        if len(op) == 6:
            x, y, text, gfont, color, clip = op
        else:
            x, y, text, gfont, color = op
            clip = None
        if not text:
            continue

        mask = _text_mask(text, gfont, color)
        layer = Image.new("RGBA", mask.size, tuple(color[:3]) + (0,))
        layer.putalpha(mask)
        layers = [(layer, 0)]       # (image, how far right of the text's start)
        offset = 0.0
        for emoji, piece in _runs(text):
            if emoji:
                layers.append((_emoji_image(piece, gfont, color[3] if len(color) == 4 else 255), offset))
                offset += _emoji_font(gfont.px_size).getlength(piece)
            else:
                offset += gfont.font2x.getlength(piece) / 2

        # Clip against canvas and optional clip_rect
        bx0 = max(0, clip[0]) if clip is not None else 0
        by0 = max(0, clip[1]) if clip is not None else 0
        bx1 = min(cw, clip[2]) if clip is not None else cw
        by1 = min(ch, clip[3]) if clip is not None else ch

        for layer, offset in layers:
            dx = int(round(x + offset)) - 2     # both kinds are 2 px larger on every side
            dy = int(round(y)) - 2
            sx0, sy0 = max(0, bx0 - dx), max(0, by0 - dy)
            sx1, sy1 = min(layer.width, bx1 - dx), min(layer.height, by1 - dy)
            if sx1 > sx0 and sy1 > sy0:
                canvas_rgba.alpha_composite(layer, (dx + sx0, dy + sy0), (sx0, sy0, sx1, sy1))

    return canvas_rgba


# ---------------------------------------------------------------- backdrop blur & Liquid Glass surface

def _fallback_backdrop(w, h):
    """Subtle cool dark twilight gradient when screen capture is unavailable."""
    grid = Image.new("RGB", (3, 3))
    grid.putpixel((0, 0), (18, 30, 56))
    grid.putpixel((1, 0), (26, 22, 48))
    grid.putpixel((2, 0), (44, 24, 54))
    grid.putpixel((0, 1), (16, 22, 40))
    grid.putpixel((1, 1), (22, 20, 34))
    grid.putpixel((2, 1), (34, 20, 42))
    grid.putpixel((0, 2), (14, 20, 36))
    grid.putpixel((1, 2), (24, 18, 36))
    grid.putpixel((2, 2), (30, 22, 44))
    return grid.resize((max(1, w), max(1, h)), Image.BICUBIC)


def capture_screen(x, y, w, h):
    """Fast desktop capture via Win32 BitBlt, on any monitor."""
    import win32con
    import win32gui
    import win32ui

    hdc_src = win32gui.GetDC(0)
    src_dc = win32ui.CreateDCFromHandle(hdc_src)
    mem_dc = src_dc.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    bmp.CreateCompatibleBitmap(src_dc, w, h)
    mem_dc.SelectObject(bmp)
    mem_dc.BitBlt((0, 0), (w, h), src_dc, (int(x), int(y)), win32con.SRCCOPY)
    bits = bmp.GetBitmapBits(True)
    img = Image.frombuffer("RGB", (w, h), bits, "raw", "BGRX", 0, 1).copy()
    mem_dc.DeleteDC()
    src_dc.DeleteDC()
    win32gui.ReleaseDC(0, hdc_src)
    win32gui.DeleteObject(bmp.GetHandle())
    return img


_OURS = set()       # hwnds of our glass windows, which grabs of what's behind them leave out


class _MagHeader(ctypes.Structure):
    _fields_ = [("width", ctypes.c_uint), ("height", ctypes.c_uint), ("format", ctypes.c_byte * 16),
                ("stride", ctypes.c_uint), ("offset", ctypes.c_uint), ("size", ctypes.c_size_t)]


class _Behind:
    """Grabs the screen without our own windows, through Windows' Magnifier, which can skip chosen windows.
    Other programs' screenshots still show them. Main thread only. Resizing a magnifier crashes, so when a
    grab doesn't fit, a bigger one replaces it."""

    def __init__(self):
        self.mag = self.host = None
        self.size = (0, 0)
        self.img = None
        self.broken = False

    def _start(self):
        from ctypes import wintypes as wt
        self.user, self.dll = ctypes.WinDLL("user32"), ctypes.WinDLL("magnification")
        callback = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, ctypes.c_void_p, _MagHeader, ctypes.c_void_p, _MagHeader,
                                      wt.RECT, wt.RECT, wt.HANDLE)
        self.user.CreateWindowExW.restype = wt.HWND
        self.user.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD] + [ctypes.c_int] * 4 \
            + [wt.HWND, wt.HANDLE, wt.HANDLE, ctypes.c_void_p]
        self.user.DestroyWindow.argtypes = [wt.HWND]
        self.user.SetLayeredWindowAttributes.argtypes = [wt.HWND, wt.DWORD, ctypes.c_ubyte, wt.DWORD]
        self.dll.MagSetWindowSource.argtypes = [wt.HWND, wt.RECT]
        self.dll.MagSetImageScalingCallback.argtypes = [wt.HWND, callback]
        self.dll.MagSetWindowFilterList.argtypes = [wt.HWND, wt.DWORD, ctypes.c_int, ctypes.POINTER(wt.HWND)]
        self.wt, self.callback = wt, callback(self._got)     # kept, or Python would free it while in use
        if not self.dll.MagInitialize():
            raise OSError("no magnifier")
        # layered, no-activate, tool window; never shown
        self.host = self.user.CreateWindowExW(0x08080080, "Static", "", 0x80000000, 0, 0, 10, 10,
                                              None, None, None, None)
        self.user.SetLayeredWindowAttributes(self.host, 0, 255, 2)

    def _got(self, _hwnd, src, head, *_):
        data = ctypes.string_at(src + head.offset, head.stride * head.height)
        self.img = Image.frombuffer("RGB", (head.width, head.height), data, "raw", "BGRX", head.stride, 1)
        return 1

    def _fit(self, w, h):
        if self.mag and w <= self.size[0] and h <= self.size[1]:
            return
        w, h = max(w, self.size[0], 800), max(h, self.size[1], 760)
        if self.mag:
            self.user.DestroyWindow(self.mag)
        self.mag = self.user.CreateWindowExW(0, "Magnifier", "", 0x50000000, 0, 0, w, h, self.host, None, None, None)
        if not self.mag or not self.dll.MagSetImageScalingCallback(self.mag, self.callback):
            raise OSError("no magnifier")
        self.size = (w, h)

    def grab(self, x, y, w, h):
        """The area as an image, or None if this PC can't do it."""
        if self.broken:
            return None
        try:
            if not self.host:
                self._start()
            self._fit(w, h)
            hwnds = (self.wt.HWND * len(_OURS))(*_OURS)
            if _OURS and not self.dll.MagSetWindowFilterList(self.mag, 0, len(hwnds), hwnds):    # 0: leave out
                return None
            self.img = None
            self.dll.MagSetWindowSource(self.mag, self.wt.RECT(x, y, x + self.size[0], y + self.size[1]))
            img, self.img = self.img, None
            return img.crop((0, 0, w, h)) if img and img.size == self.size else None
        except (OSError, AttributeError):
            self.broken = True
            return None


_behind = _Behind()


def capture_behind(x, y, w, h):
    """What's on the screen under our own windows, or None."""
    return _behind.grab(int(x), int(y), max(1, int(w)), max(1, int(h)))


def behind_ours(area):
    """[(rectangle, what is under it)] for each window of ours that is up in this area. Main thread only."""
    import win32gui
    found = []
    for hwnd in _OURS:
        if win32gui.IsWindow(hwnd) and win32gui.IsWindowVisible(hwnd):
            x0, y0, x1, y1 = win32gui.GetWindowRect(hwnd)
            box = max(x0, area[0]), max(y0, area[1]), min(x1, area[2]), min(y1, area[3])
            if box[0] < box[2] and box[1] < box[3]:
                img = capture_behind(box[0], box[1], box[2] - box[0], box[3] - box[1])
                if img:
                    found.append((box, img))
    return found


class LiveBackdrop:
    """The blurred screen behind a window, kept up to date while the window is open."""

    EVERY_MS = 120

    def __init__(self, root, area, changed, paused):
        """area() gives (x, y, w, h), or None to skip a turn. changed() redraws the window."""
        self.root, self.area, self.changed = root, area, changed
        self.paused = paused
        self.raw = self.blurred = self.timer = None
        self.box = None

    def grab(self):
        """Look again. True if it's different."""
        box = self.area()
        if not box:
            return False
        raw = capture_behind(*box)
        if raw is None:
            if box == self.box:     # a plain grab would show our own window, so keep the last one
                return False
            self.raw, self.blurred = None, capture_blur(*box)
        elif box == self.box and self.raw and ImageChops.difference(raw, self.raw).getbbox() is None:
            return False
        else:
            self.raw, self.blurred = raw, frost(raw)
        self.box = box
        return True

    def start(self):
        self.stop()
        self.timer = self.root.after(self.EVERY_MS, self._look)

    def stop(self):
        if self.timer:
            try:
                self.root.after_cancel(self.timer)
            except tk.TclError:
                pass
            self.timer = None

    def _look(self):
        self.timer = None
        if self.paused():
            self.timer = self.root.after(20, self._look)
            return
        began = time.perf_counter()
        if self.grab():
            self.changed()
        took = int((time.perf_counter() - began) * 1000)
        self.timer = self.root.after(max(self.EVERY_MS, took * 3), self._look)   # never most of the main thread


def capture_monitor(hwnd):
    """The whole monitor a window is on. Uses real pixels: with a differently scaled second monitor, this
    process's own coordinates are scaled and would cover only part of it."""
    import win32api
    before = u32.SetThreadDpiAwarenessContext(-4)  # per monitor, v2
    try:
        x0, y0, x1, y1 = win32api.GetMonitorInfo(win32api.MonitorFromWindow(hwnd, 1))["Monitor"]
        return capture_screen(x0, y0, x1 - x0, y1 - y0)
    finally:
        u32.SetThreadDpiAwarenessContext(before)


def frost(img, blur_r=9, sat=1.85):
    """Frosted blur + saturation boost. Blurred at a third of the size, which looks the same and is much faster."""
    w, h = img.size
    small = img.resize((max(1, w // 3), max(1, h // 3)), Image.BOX).filter(ImageFilter.GaussianBlur(blur_r / 3))
    return ImageEnhance.Color(small.resize((w, h), Image.BICUBIC)).enhance(sat)


def capture_blur(x, y, w, h):
    """The frosted screen, including any window of ours that's there."""
    w, h = max(1, int(w)), max(1, int(h))
    try:
        return frost(capture_screen(x, y, w, h))
    except Exception:
        return _fallback_backdrop(w, h)


_LINEAR = [(v / 255 / 12.92) if v <= 10 else ((v / 255 + 0.055) / 1.055) ** 2.4 for v in range(256)]
_TINT_RGB = (16, 18, 28)
_MAX_LIGHT = 0.055      # how bright (0 to 1) the glass may get behind text; lower is darker and easier to read


@lru_cache(maxsize=128)
def _tinted_channels(alpha):
    t = alpha / 255
    return tuple([_LINEAR[int(v * (1 - t) + c * t)] for v in range(256)] for c in _TINT_RGB)


def readable_tint(bg_rgb):
    """The lightest tint that keeps text readable over the brighter parts of this background."""
    raw = bg_rgb.resize((16, 8), Image.BOX).tobytes()
    pixels = [raw[i:i + 3] for i in range(0, len(raw), 3)]

    def light(alpha):
        r, g, b = _tinted_channels(alpha)
        return sorted(0.2126 * r[p[0]] + 0.7152 * g[p[1]] + 0.0722 * b[p[2]] for p in pixels)[-6]

    lo, hi = 48, 225
    if light(lo) <= _MAX_LIGHT:
        return (*_TINT_RGB, lo)
    while hi - lo > 2:
        mid = (lo + hi) // 2
        lo, hi = (lo, mid) if light(mid) <= _MAX_LIGHT else (mid, hi)
    return (*_TINT_RGB, hi)


def _column(h, alpha):
    """A 1 px wide mask, alpha(y) all the way down."""
    return Image.frombytes("L", (1, h), bytes(int(alpha(y)) for y in range(h)))


@lru_cache(maxsize=512)     # tiny, and the bar turning into a card goes through many radii
def _corner_tile(rad, h, inset=0, outline=False, blur=0):
    """A small rounded rectangle, solid or as a 1 px outline. _stretch() makes bigger ones from it."""
    k, w = 4, 2 * rad + 24
    tile = Image.new("L", (w * k, h * k), 0)
    ImageDraw.Draw(tile).rounded_rectangle(
        (inset * k, inset * k, (w - inset) * k - 1, (h - inset) * k - 1), max(0, rad - inset) * k,
        **(dict(outline=255, width=k) if outline else dict(fill=255)))
    tile = tile.resize((w, h), Image.BOX)
    return tile.filter(ImageFilter.GaussianBlur(blur)) if blur else tile


def _stretch(w, h, rad, bottom=None, **shape):
    """A rounded rectangle this size: a small one with its straight edges made longer. Drawing it whole is slow.
    bottom is the radius of the lower corners, if not the same."""
    if bottom not in (None, rad):
        out = _stretch(w, h, bottom, **shape)
        out.paste(_stretch(w, h, rad, **shape).crop((0, 0, w, h // 2)), (0, 0))
        return out
    tile = _corner_tile(rad, min(h, 2 * rad + 24), **shape)
    tw, th = tile.size
    out = Image.new("L", (w, h), tile.getpixel((tw // 2, th // 2)))
    for x, tx in ((0, 0), (w - rad, tw - rad)):
        out.paste(tile.crop((tx, th // 2, tx + rad, th // 2 + 1)).resize((rad, h), Image.NEAREST), (x, 0))
    for y, ty in ((0, 0), (h - rad, th - rad)):
        out.paste(tile.crop((tw // 2, ty, tw // 2 + 1, ty + rad)).resize((w, rad), Image.NEAREST), (0, y))
        for x, tx in ((0, 0), (w - rad, tw - rad)):
            out.paste(tile.crop((tx, ty, tx + rad, ty + rad)), (x, y))
    return out


def _sheen_column(h):
    """Glossy Liquid Glass vertical highlight gradient (strong top, clear middle, whisper bottom)."""
    def alpha(y):
        t = y / max(1, h - 1)
        if t < 0.45:
            return 46 + (12 - 46) * (1 - (1 - t / 0.45) ** 1.8)
        return 12 + (4 - 12) * (t - 0.45) / 0.55
    return _column(h, alpha)


def _rim_colours():
    """Delicate translucent 1px rim, from a few colours smoothly interpolated across it."""
    rgb = Image.new("RGB", (3, 2))
    rgb.putpixel((0, 0), (205, 232, 255))   # top-left cool ice
    rgb.putpixel((1, 0), (255, 255, 255))   # top crisp white
    rgb.putpixel((2, 0), (255, 214, 240))   # top-right soft rose
    rgb.putpixel((0, 1), (130, 200, 255))   # left cyan whisper
    rgb.putpixel((1, 1), (255, 255, 255))   # bottom neutral
    rgb.putpixel((2, 1), (240, 155, 215))   # right rose whisper
    return rgb


def _rim_columns(h):
    """How strong the rim is down its height, and a delicate extra top-edge highlight 1px inside its top curve."""
    # Vertical opacity curve: bright top (116), gentle sides (50), soft bottom (36)
    fade_top = max(6, int(h * 0.36))

    def alpha(y):
        if y < fade_top:
            return 116 + (50 - 116) * (y / fade_top) ** 0.75
        return 50 + (34 - 50) * (y - fade_top) / max(1, h - 1 - fade_top)
    ih = max(4, int(h * 0.30))
    return _column(h, alpha), _column(h, lambda y: 58 * (1 - y / ih) ** 1.7 if y < ih else 0)


def _highlights(w, h, rad):
    """The sheen and the rim as one layer."""
    rim, inner = (ImageChops.multiply(_stretch(w, h, rad, inset=inset, outline=True), column.resize((w, h), Image.NEAREST))
                  for inset, column in enumerate(_rim_columns(h)))
    sheen = Image.new("RGBA", (w, h), (255, 255, 255, 0))
    top = sheen.copy()
    sheen.putalpha(_sheen_column(h).resize((w, h), Image.NEAREST))
    top.putalpha(inner)
    colours = _rim_colours().resize((w, h), Image.BILINEAR).convert("RGBA")
    colours.putalpha(rim)
    return Image.alpha_composite(sheen, Image.alpha_composite(colours, top))


def _refraction_mask(w, h, rad):
    # Only the outer few pixels pick up the refracted view.
    inside = _stretch(w, h, rad, inset=min(5, rad // 3), blur=3)
    return inside.point(lambda v: 245 - v * 245 // 255)


@lru_cache(maxsize=64)
def _cached_mask_and_shadow(w, h, rad, pad):
    cw, ch = w + 2 * pad, h + 2 * pad
    mask = _stretch(w, h, rad)

    # The pill sits above the sheet. Keep its shadow clear of the first clickable row.
    pill = rad * 2 >= h - 1
    s1 = Image.new("L", (cw, ch), 0)
    s1.paste(mask.point(lambda v: v * 118 // 255), (pad, pad + (4 if pill else 8)))
    s1 = s1.filter(ImageFilter.GaussianBlur(6 if pill else 14))

    # Tight contact shadow (offset_y=2, blur=4, alpha=68)
    s2 = Image.new("L", (cw, ch), 0)
    s2.paste(mask.point(lambda v: v * 68 // 255), (pad, pad + 2))
    s2 = s2.filter(ImageFilter.GaussianBlur(4))

    shadow_a = ImageChops.lighter(s1, s2)
    # Keep shadow slightly outside/behind glass cleanly
    shadow = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    shadow.putalpha(shadow_a)
    return mask, shadow, _highlights(w, h, rad), _refraction_mask(w, h, rad)


def _lift_and_tint(img, sample):
    """Lighten img if sample is dark (terminal / VS Code), so it still shows. Returns it and the tint sample needs."""
    luma = sum(sample.convert("L").resize((8, 8)).tobytes()) / 64.0
    if luma < 65:
        lift = 1 + 0.18 * min(1.0, (65 - luma) / 20)
        lifted = ImageEnhance.Brightness(sample).enhance(lift)
        img = lifted if img is sample else ImageEnhance.Brightness(img).enhance(lift)
        sample = lifted
    return img, readable_tint(sample)


_SURFACES = []      # the latest few (backdrop, key, canvas), so redrawing over an unchanged screen is quick


def glass_surface(w, h, radius, backdrop=None, pad=SHADOW_PAD, bg_offset=(0, 0), tint=None):
    """Build a per-pixel-alpha Liquid Glass surface with shadow, blur, adaptive airy tint, sheen & prismatic rim.
    Returns (canvas_rgba, pad).
    """
    w, h, pad = max(2, int(w)), max(2, int(h)), max(0, int(pad))
    rad = min(int(radius), h // 2)
    key = (w, h, rad, pad, tuple(bg_offset), tint)
    for behind, k, canvas in _SURFACES:
        if behind is backdrop and k == key:
            return canvas.copy(), pad
    mask, shadow, highlights, edge = _cached_mask_and_shadow(w, h, rad, pad)

    canvas = shadow.copy()

    ox, oy = int(bg_offset[0]), int(bg_offset[1])
    if backdrop is not None:
        bg_rgb = backdrop.crop((ox, oy, ox + w, oy + h)).convert("RGB")
        if bg_rgb.size != (w, h):
            bg_rgb = _fallback_backdrop(w, h)
    else:
        bg_rgb = _fallback_backdrop(w, h)

    if tint is None:
        bg_rgb, tint = _lift_and_tint(bg_rgb, bg_rgb)
    # Sample a little farther inside the panel at the rim. Leave the text layer untouched.
    n = min(14, rad // 2)
    if n:
        shifted = bg_rgb.resize((w, h), Image.BILINEAR, box=(n, n, w - n, h - n))
        bg_rgb.paste(shifted, (0, 0), edge)
    bg = bg_rgb.convert("RGBA")
    tint_layer = Image.new("RGBA", (w, h), tint)
    glass = Image.alpha_composite(bg, tint_layer)
    glass = Image.alpha_composite(glass, highlights)

    glass.putalpha(mask.copy())
    canvas.alpha_composite(glass, (pad, pad))
    _SURFACES.append((backdrop, key, canvas))
    del _SURFACES[:-6]
    return canvas.copy(), pad


def draw_glass_pill(canvas, x, y, w, h, radius, fill, border=None, top_sheen=None):
    """Draw a 4x-supersampled translucent RGBA pill/rounded-rect composited onto canvas."""
    pill = _glass_pill_img(max(2, int(w)), max(2, int(h)), int(radius), fill, border, top_sheen)
    canvas.alpha_composite(pill, (int(x), int(y)))


@lru_cache(maxsize=256)
def _glass_pill_img(w, h, radius, fill, border, top_sheen):
    k = 4
    w4, h4 = w * k, h * k
    rad4 = min(radius * k, (h4 - 1) // 2)
    layer = Image.new("RGBA", (w4, h4), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    b_col = border if border else None
    d.rounded_rectangle((0, 0, w4 - 1, h4 - 1), rad4, fill=fill, outline=b_col, width=k if b_col else 0)
    if top_sheen:
        stroke = Image.new("L", (w4, h4), 0)
        ImageDraw.Draw(stroke).rounded_rectangle((0, 0, w4 - 1, h4 - 1), rad4, outline=255, width=k)
        fade_h = max(4, int(h4 * 0.45))
        fade = Image.new("L", (1, h4), 0)
        for yy in range(fade_h):
            fade.putpixel((0, yy), int(255 * (1 - yy / fade_h) ** 1.5))
        smask = ImageChops.multiply(stroke, fade.resize((w4, h4), Image.NEAREST))
        ts = Image.new("RGBA", (w4, h4), (*top_sheen[:3], 0))
        ts_a = top_sheen[3] if len(top_sheen) > 3 else 180
        ts.putalpha(smask.point(lambda v: v * ts_a // 255))
        layer = Image.alpha_composite(layer, ts)
    return layer.resize((w, h), Image.BOX)


@lru_cache(maxsize=8)
def _bullet_dot_img(dot_r):
    """4x-supersampled crisp frosted circular bullet dot with faint halo."""
    k = 4
    pad = max(2, dot_r)
    sz = (dot_r + pad) * 2
    layer = Image.new("RGBA", (sz * k, sz * k), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    c = sz * k / 2.0
    hr = (dot_r + max(1.5, dot_r * 0.7)) * k
    dr = dot_r * k
    d.ellipse((c - hr, c - hr, c + hr, c + hr), fill=(255, 255, 255, 32))
    d.ellipse((c - dr, c - dr, c + dr, c + dr), fill=(255, 255, 255, 190))
    return layer.resize((sz, sz), Image.BOX)


def _ring_color(pct, is_outer):
    if pct is None:
        return (255, 255, 255, 55)
    if pct <= 15.0:
        return (255, 98, 92, 250)
    if pct <= 35.0:
        return (255, 190, 72, 250)
    return (96, 196, 255, 245) if is_outer else (72, 224, 148, 245)


def _draw_dot(canvas, cx, cy, r, color, halo=False):
    k = 4
    pad = max(2, int(round(r))) if halo else 2
    sz = max(4, int(round((r + pad) * 2)))
    layer = Image.new("RGBA", (sz * k, sz * k), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    c = sz * k / 2.0
    if halo:
        hr = (r + max(1.5, r * 0.7)) * k
        d.ellipse((c - hr, c - hr, c + hr, c + hr), fill=(*color[:3], 68))
    dr = r * k
    d.ellipse((c - dr, c - dr, c + dr, c + dr), fill=color)
    small = layer.resize((sz, sz), Image.BOX)
    canvas.alpha_composite(small, (int(round(cx - sz / 2)), int(round(cy - sz / 2))))


def _week_left_pct(resets_7d_at):
    if resets_7d_at is None:
        return None
    diff = int(resets_7d_at) - int(time.time())
    if diff <= 0 or diff >= 7 * 86400:
        return None
    return (diff / (7 * 86400)) * 100.0


def _draw_concentric_ring(canvas, cx, cy, outer_d, stroke, gap, rem_7d, rem_5h, pace_7d=None):
    """4x-supersampled concentric ring: outer=7d, inner=5h, clockwise from 12 o'clock."""
    k = 4
    sz = int(round(outer_d)) + 8
    N = sz * k
    layer = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    sw = max(2, int(round(stroke * k)))
    track = (255, 255, 255, 36)
    center = (N - 1) / 2.0

    for idx, (rem, is_outer) in enumerate(((rem_7d, True), (rem_5h, False))):
        inset = 4 * k + idx * (stroke + gap) * k
        box = (inset, inset, N - 1 - inset, N - 1 - inset)
        d.ellipse(box, outline=track, width=sw)
        if rem is None or rem <= 0:
            continue
        color = _ring_color(rem, is_outer)
        if rem >= 99.5:
            d.ellipse(box, outline=color, width=sw)
            continue
        sweep = 360.0 * (rem / 100.0)
        start, end = -90.0, -90.0 + sweep
        d.arc(box, start, end, fill=color, width=sw)
        cap = (sw - 1) / 2.0
        r = (N - 1) / 2.0 - inset - cap
        for a in (math.radians(start), math.radians(end)):
            x, y = center + r * math.cos(a), center + r * math.sin(a)
            d.ellipse((x - cap, y - cap, x + cap, y + cap), fill=color)

    if pace_7d is not None:
        angle = math.radians(-90.0 + 360.0 * (pace_7d / 100.0))
        r_outer = center - 4 * k
        r_inner = r_outer - sw
        r0 = r_inner - 1.5 * k
        r1 = r_outer + 2.0 * k
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        p0 = (center + r0 * cos_a, center + r0 * sin_a)
        p1 = (center + r1 * cos_a, center + r1 * sin_a)
        for col, width in (
            ((14, 18, 28, 200), max(3, int(round(3.6 * k)))),
            ((255, 255, 255, 245), max(2, int(round(1.8 * k)))),
        ):
            d.line((p0, p1), fill=col, width=width)
            cr = width / 2.0
            for px_c, py_c in (p0, p1):
                d.ellipse((px_c - cr, py_c - cr, px_c + cr, py_c + cr), fill=col)

    small = layer.resize((sz, sz), Image.BOX)
    canvas.alpha_composite(small, (int(round(cx - sz / 2)), int(round(cy - sz / 2))))


@lru_cache(maxsize=32)
def _provider_logo(key, box_px, dimmed=False):
    """Cached glassy provider logo sprite sized to box_px (represents a 40px logical square)."""
    path = LOGOS / f"{key}.png"
    if not path.is_file():
        return None
    with Image.open(path) as img:
        out = img.convert("RGBA").resize((box_px, box_px), Image.LANCZOS)
    if dimmed:
        out.putalpha(out.getchannel("A").point(lambda a: a * 102 // 255))
    return out


def _fmt_ring_clock(resets_at):
    """The time it resets: "7:40 PM", or to the nearest hour with its day, "Sat 1 PM", if 12 hours away or more."""
    if resets_at is None or resets_at <= time.time():
        return ""
    far = resets_at - time.time() >= 12 * 3600
    step = 3600 if far else 60      # there is no room for a day and minutes
    when = time.localtime((resets_at + step // 2) // step * step)
    return time.strftime("%a ", when) * far + time.strftime("%I:%M %p" if when.tm_min else "%I %p", when).lstrip("0")


def _fmt_ring_reset(resets_at):
    if resets_at is None:
        return ""
    diff = int(resets_at) - int(time.time())
    if diff <= 0:
        return ""
    mins = diff // 60
    hours = mins // 60
    days = hours // 24
    if days >= 1:
        rem_h = hours % 24
        return f"{days}d {rem_h}h" if rem_h else f"{days}d"
    if hours >= 1:
        rem_m = mins % 60
        return f"{hours}h {rem_m}m" if rem_m else f"{hours}h"
    return f"{max(1, mins)}m"


def draw_bullet_dot(canvas, cx, cy, dot_r=3):
    dot = _bullet_dot_img(max(2, int(dot_r)))
    canvas.alpha_composite(dot, (int(round(cx - dot.width / 2)), int(round(cy - dot.height / 2))))


def _spinner_angles(phase):
    """The arc stretches as it accelerates. Both ends keep moving forward across the loop."""
    angle = math.tau * phase
    middle = 360 * phase - 32 * math.sin(angle) - 90
    half = 85 - 40 * math.cos(angle)
    return middle - half, middle + half


def draw_spinner_arc(canvas, cx, cy, radius, width):
    """Draw a rounded arc at the current time, even if the last frame ran late."""
    start, end = _spinner_angles(time.perf_counter() % 1)
    color = (255, 255, 255, 240)
    k = 4
    sz = max(6, int(round((radius + width + 2) * 2)))
    layer = Image.new("RGBA", (sz * k, sz * k), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    pad = (width + 1) * k
    box = (pad, pad, sz * k - 1 - pad, sz * k - 1 - pad)
    # Faint track ring
    d.ellipse(box, outline=(255, 255, 255, 52), width=max(1, width * k))
    d.arc(box, start, end, fill=color, width=width * k)
    center = (sz * k - 1) / 2
    cap = (width * k - 1) / 2
    r = center - pad - cap
    for a in (math.radians(start), math.radians(end)):
        x, y = center + r * math.cos(a), center + r * math.sin(a)
        d.ellipse((x - cap, y - cap, x + cap, y + cap), fill=color)
    small = layer.resize((sz, sz), Image.BOX)
    canvas.alpha_composite(small, (int(round(cx - sz / 2)), int(round(cy - sz / 2))))


# ---------------------------------------------------------------- vector SF-Symbol-style icons

def _render_icon(name, size, color):
    """Render crisp 4x-supersampled thin-stroke vector icon centered in size×size RGBA."""
    s = max(8, int(round(size)))
    k = 4
    N = s * k
    img = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    p = lambda v: v * N / 24.0
    sw = max(2, int(round(1.7 * N / 24.0)))
    sw_bold = max(2, int(round(2.4 * N / 24.0)))

    def line(x1, y1, x2, y2, w=sw):
        d.line((p(x1), p(y1), p(x2), p(y2)), fill=color, width=w)
        r = w / 2.0
        for xx, yy in ((x1, y1), (x2, y2)):
            d.ellipse((p(xx) - r, p(yy) - r, p(xx) + r, p(yy) + r), fill=color)

    def poly(pts, w=sw):
        for i in range(len(pts) - 1):
            line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], w=w)

    if name == "search":
        d.ellipse((p(4.0), p(4.0), p(17.5), p(17.5)), outline=color, width=sw)
        line(16.0, 16.0, 20.4, 20.4, w=sw)
    elif name == "undo":    # from the bottom, round the right, pointing left at the top
        poly([(9, 3.5), (4, 8.5), (9, 13.5)])
        line(4, 8.5, 14, 8.5)
        inset = 12 * sw / N     # an arc is drawn inside its box, so grow it to meet the lines
        d.arc((p(8 - inset), p(8.5 - inset), p(20 + inset), p(20.5 + inset)), 270, 90, fill=color, width=sw)
        line(14, 20.5, 9, 20.5)
    elif name == "refresh":
        r, inset = 7.8, 12 * sw / N
        d.arc((p(12 - r - inset), p(12.4 - r - inset), p(12 + r + inset), p(12.4 + r + inset)), 20, 325,
              fill=color, width=sw)
        ends = [(12 + r * math.cos(math.radians(a)), 12.4 + r * math.sin(math.radians(a))) for a in (20, 325)]
        line(*ends[0], *ends[0])            # a round end
        line(*ends[1], 19.6, 8.9)           # on into the arrow's corner
        poly([(19.6, 3.3), (19.6, 8.9), (14.0, 8.9)])
    elif name == "flag":
        line(6, 3.5, 6, 21)
        poly([(6, 4.5), (18, 4.5), (15, 9), (18, 13.5), (6, 13.5)])
    elif name == "edit":
        poly([(4.4, 19.6), (5.8, 15.0), (16.2, 4.6), (19.4, 7.8), (9.0, 18.2), (4.4, 19.6)])
        line(13.8, 7.0, 17.0, 10.2)
    elif name == "open":    # an arrow leaving a box
        poly([(10.5, 5), (5, 5), (5, 19), (19, 19), (19, 13.5)])
        line(11, 13, 19.5, 4.5)
        poly([(13.5, 4.5), (19.5, 4.5), (19.5, 10.5)])
    elif name == "chevron_down":
        poly([(5, 9), (12, 16), (19, 9)], w=sw_bold)
    elif name == "chevron_up":
        poly([(5, 15), (12, 8), (19, 15)], w=sw_bold)
    elif name == "clear":
        line(6.8, 6.8, 17.2, 17.2, w=sw_bold)
        line(17.2, 6.8, 6.8, 17.2, w=sw_bold)
    elif name == "schedule":
        d.rounded_rectangle((p(3.2), p(4.8), p(20.8), p(20.8)), radius=p(3.0), outline=color, width=sw)
        line(8.0, 2.8, 8.0, 6.6)
        line(16.0, 2.8, 16.0, 6.6)
        line(3.6, 9.6, 20.4, 9.6)
    elif name == "list":
        d.rounded_rectangle((p(4.0), p(4.0), p(20.0), p(20.0)), radius=p(3.2), outline=color, width=sw)
        poly([(8.2, 9.6), (9.9, 11.3), (13.2, 8.0)])
        line(8.2, 15.2, 15.8, 15.2)
    elif name == "media":
        d.ellipse((p(3.6), p(3.6), p(20.4), p(20.4)), outline=color, width=sw)
        d.polygon([(p(x), p(y)) for x, y in ((10.0, 8.4), (16.0, 12.0), (10.0, 15.6))], fill=color)
    elif name in ("play", "next", "previous"):      # joints drawn over the fill, to round its corners
        shape = [(8.2, 5.4), (19.0, 12.0), (8.2, 18.6)] if name == "play" else [(5.4, 6.2), (15.0, 12.0), (5.4, 17.8)]
        d.polygon([(p(x), p(y)) for x, y in shape], fill=color)
        poly(shape + shape[:1])
        if name != "play":
            line(18.8, 5.8, 18.8, 18.2, w=sw_bold)
        if name == "previous":
            img = img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    elif name == "wheel":       # a mouse, with its wheel
        d.rounded_rectangle((p(5.6), p(2.6), p(18.4), p(21.4)), radius=p(6.4), outline=color, width=sw)
        line(12.0, 7.0, 12.0, 10.6, w=sw_bold)
    elif name == "pause":
        for x in (6.4, 13.8):
            d.rounded_rectangle((p(x), p(4.8), p(x + 3.8), p(19.2)), radius=p(1.3), fill=color)
    elif name in ("ahead", "back"):     # most of a circle, with an arrowhead at the top. The number goes inside
        thin = max(2, int(round(1.4 * N / 24.0)))
        d.arc((p(2.4), p(3.4), p(21.6), p(22.6)), 312, 630, fill=color, width=thin)
        d.polygon([(p(x), p(y)) for x, y in ((11.6, 0.8), (16.2, 4.1), (11.6, 7.4))], fill=color)
        if name == "back":
            img = img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    elif name in ("minus", "plus"):
        line(5.0, 12.0, 19.0, 12.0, w=sw_bold)
        if name == "plus":
            line(12.0, 5.0, 12.0, 19.0, w=sw_bold)
    elif name == "pc":      # a pulse line
        poly([(3.2, 12.4), (7.4, 12.4), (10.2, 5.0), (13.8, 19.0), (16.6, 12.4), (20.8, 12.4)])
    elif name == "copy":    # one sheet in front of another
        d.rounded_rectangle((p(8.4), p(8.4), p(20.2), p(20.2)), radius=p(2.8), outline=color, width=sw)
        poly([(5.4, 15.4), (3.8, 14.0), (3.8, 5.4), (5.4, 3.8), (14.0, 3.8), (15.4, 5.4)])
    elif name in ("recent", "timer"):
        d.ellipse((p(3.6), p(3.6), p(20.4), p(20.4)), outline=color, width=sw)
        poly([(12.0, 7.6), (12.0, 12.2), (15.4, 14.0)])
    elif name == "watch":       # an eye: two arcs that meet at the corners
        for middle, start in ((15.7, 202), (8.3, 22)):
            d.arc((p(2.1), p(middle - 9.9), p(21.9), p(middle + 9.9)), start, start + 136, fill=color, width=sw)
        line(2.9, 12, 2.9, 12)
        line(21.1, 12, 21.1, 12)
        d.ellipse((p(9.0), p(9.0), p(15.0), p(15.0)), outline=color, width=sw)
    elif name == "printer":     # a 3D printer: gantry frame, toolhead, nozzle and bed
        poly([(4.2, 20.0), (4.2, 4.2), (19.8, 4.2), (19.8, 20.0)])
        line(4.2, 9.5, 19.8, 9.5)
        d.rounded_rectangle((p(9.5), p(7.0), p(14.5), p(12.2)), radius=p(1.0), outline=color, width=sw)
        line(12.0, 12.2, 12.0, 14.3, w=sw_bold)
        line(6.2, 17.0, 17.8, 17.0)
        line(3.2, 20.0, 20.8, 20.0)
    elif name == "app":
        d.rounded_rectangle((p(3.5), p(4.2), p(20.5), p(19.8)), radius=p(3.0), outline=color, width=sw)
        line(3.9, 9.0, 20.1, 9.0)
        for dx in (7.0, 9.6):
            r = p(0.85)
            d.ellipse((p(dx) - r, p(6.6) - r, p(dx) + r, p(6.6) + r), fill=color)
    elif name == "ask":
        # Four-point sparkle + small companion star
        star = [(11.5, 3.0), (13.5, 8.6), (19.1, 10.6), (13.5, 12.6),
                (11.5, 18.2), (9.5, 12.6), (3.9, 10.6), (9.5, 8.6)]
        d.polygon([(p(x), p(y)) for x, y in star], outline=color, width=max(1, sw - 1))
        line(18.5, 15.0, 18.5, 20.0, w=max(2, sw - 1))
        line(16.0, 17.5, 21.0, 17.5, w=max(2, sw - 1))
    elif name == "person":
        d.ellipse((p(8.0), p(3.6), p(16.0), p(11.6)), outline=color, width=sw)
        d.arc((p(4.0), p(14.0), p(20.0), p(28.0)), 180, 360, fill=color, width=sw)
        line(4.0, 20.6, 20.0, 20.6)
    elif name == "file":
        pts = [(7.4, 3.5), (14.2, 3.5), (18.4, 7.8), (18.4, 18.8), (16.8, 20.4), (7.4, 20.4), (5.6, 18.8), (5.6, 5.2)]
        d.polygon([(p(x), p(y)) for x, y in pts], outline=color, width=sw)
        poly([(14.0, 3.8), (14.0, 8.2), (18.2, 8.2)])
    elif name == "folder":
        pts = [(3.4, 6.2), (5.0, 4.8), (9.6, 4.8), (11.6, 7.0), (19.2, 7.0),
               (20.6, 8.6), (20.6, 17.8), (19.2, 19.4), (4.8, 19.4), (3.4, 17.8)]
        d.polygon([(p(x), p(y)) for x, y in pts], outline=color, width=sw)
    elif name == "web":
        d.ellipse((p(3.6), p(3.6), p(20.4), p(20.4)), outline=color, width=sw)
        d.ellipse((p(8.4), p(3.6), p(15.6), p(20.4)), outline=color, width=sw)
        line(4.0, 9.6, 20.0, 9.6)
        line(4.0, 14.4, 20.0, 14.4)
    elif name in ("pin", "pinned"):     # a pushpin: tilted and hollow until it is pushed in
        head = [(8.0, 3.8), (16.0, 3.8), (14.8, 5.8), (14.8, 10.4), (17.8, 14.4), (6.2, 14.4), (9.2, 10.4),
                (9.2, 5.8)]
        if name == "pinned":
            d.polygon([(p(x), p(y)) for x, y in head], fill=color)
        poly(head + head[:1])
        line(12.0, 14.8, 12.0, 21.0)
        if name == "pin":
            img = img.rotate(-45, Image.BICUBIC)
    elif name == "place":       # a map marker
        d.arc((p(5.4), p(3.0), p(18.6), p(16.2)), 150, 390, fill=color, width=sw)
        poly([(6.7, 12.6), (12.0, 21.0), (17.3, 12.6)])
        d.ellipse((p(9.8), p(7.4), p(14.2), p(11.8)), outline=color, width=sw)
    elif name == "check":
        poly([(5.2, 12.6), (9.8, 17.2), (18.8, 7.4)], w=sw_bold)
    elif name == "alert":
        line(12.0, 6.2, 12.0, 13.4, w=sw_bold)
        r = p(1.35)
        d.ellipse((p(12.0) - r, p(17.4) - r, p(12.0) + r, p(17.4) + r), fill=color)

    return img.resize((s, s), Image.BOX)


def draw_icon(canvas, name, cx, cy, size, color=(255, 255, 255, 240)):
    key = (name, int(round(size)), color)
    icon = _ICON_CACHE.get(key)
    if icon is None:
        icon = _render_icon(name, int(round(size)), color)
        _ICON_CACHE[key] = icon
    canvas.alpha_composite(icon, (int(round(cx - icon.width / 2)), int(round(cy - icon.height / 2))))


# ---------------------------------------------------------------- Win32 LayeredWindow

class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
        ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
        ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_int32), ("biYPelsPerMeter", ctypes.c_int32),
        ("biClrUsed", ctypes.c_uint32), ("biClrImportant", ctypes.c_uint32),
    ]


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _SIZE(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]


class _BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte),
    ]


def _typed(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = result, args


# Our own copies: ctypes.windll is shared, and uiautomation changes the types on it, which broke drawing.
u32, g32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
_P = ctypes.c_void_p
_typed(u32, "GetDC", _P, _P)
_typed(u32, "ReleaseDC", ctypes.c_int, _P, _P)
_typed(u32, "UpdateLayeredWindow", ctypes.c_int, _P, _P, _P, _P, _P, _P, ctypes.c_uint32, _P, ctypes.c_uint32)
_typed(u32, "SetThreadDpiAwarenessContext", _P, _P)
_typed(g32, "CreateCompatibleDC", _P, _P)
_typed(g32, "CreateDIBSection", _P, _P, _P, ctypes.c_uint, _P, _P, ctypes.c_uint32)
_typed(g32, "SelectObject", _P, _P, _P)
_typed(g32, "DeleteObject", ctypes.c_int, _P)
_typed(g32, "DeleteDC", ctypes.c_int, _P)


def _update_layered(hwnd, img_rgba, x, y, opacity=255):
    """Push a premultiplied-alpha RGBA PIL image directly to a WS_EX_LAYERED Win32 window."""
    w, h = img_rgba.size
    raw = img_rgba.tobytes("raw", "BGRa")  # premultiply and swap channels in one pass
    hdc_s = u32.GetDC(0)
    hdc_m = g32.CreateCompatibleDC(hdc_s)
    bmi = _BITMAPINFOHEADER(ctypes.sizeof(_BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    bits = ctypes.c_void_p()
    hbmp = g32.CreateDIBSection(hdc_m, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
    old = g32.SelectObject(hdc_m, hbmp)
    ctypes.memmove(bits, raw, len(raw))
    pt_d = _POINT(int(x), int(y))
    pt_s = _POINT(0, 0)
    sz = _SIZE(w, h)
    bf = _BLENDFUNCTION(0, 0, opacity, 1)  # AC_SRC_OVER, AC_SRC_ALPHA
    ok = u32.UpdateLayeredWindow(hwnd, hdc_s, ctypes.byref(pt_d), ctypes.byref(sz),
                                 hdc_m, ctypes.byref(pt_s), 0, ctypes.byref(bf), 2)
    g32.SelectObject(hdc_m, old)
    g32.DeleteObject(hbmp)
    g32.DeleteDC(hdc_m)
    u32.ReleaseDC(0, hdc_s)
    return bool(ok)


@lru_cache(maxsize=2)
def _edge_fade(inset):
    # Blend the moving edge into the glass so it doesn't leave a seam over colourful backgrounds.
    ramp = bytes(round(255 * i / (inset - 1)) for i in range(inset))
    return Image.frombytes("L", (1, inset + SHADOW_PAD), ramp + b"\xff" * SHADOW_PAD)


def _paste_edge(img, strip, pos, fade):
    mask = fade.resize(strip.size, Image.NEAREST)
    # Keep the rounded corners and their shadows fully intact.
    mask.paste(255, (0, 0, *strip.size), strip.getchannel("A").point(lambda a: 255 if a < 255 else 0))
    img.paste(strip, pos, mask)


def _reveal_card(img, cut_x, cut_y):
    """Reveal content at its real size, keeping the rounded edges and shadow as the card grows."""
    w, h = img.size
    if cut_y:
        seam = h - SHADOW_PAD - 16
        bottom = img.crop((0, seam, w, h))
        h -= cut_y
        img = img.crop((0, 0, w, h))
        _paste_edge(img, bottom, (0, seam - cut_y), _edge_fade(16))
    if cut_x:
        seam = w - SHADOW_PAD - 18
        right = img.crop((seam, 0, w, h))
        img = img.crop((0, 0, w - cut_x, h))
        fade = _edge_fade(18).transpose(Image.Transpose.TRANSPOSE)
        _paste_edge(img, right, (seam - cut_x, 0), fade)
    return img


def _collapse_frame(pill, empty, result, t):
    """One outline throughout. Fade the query out before bringing the confirmation in."""
    width = round(pill.width + (result.width - pill.width) * t)
    # Keep both end caps intact. Scaling the shadow margins would produce two visible rims.
    surface = Image.blend(pill, empty, t / QUERY_FADE) if t < QUERY_FADE else empty
    edge = pill.height // 2
    middle = surface.crop((edge, 0, pill.width - edge, pill.height))
    right = surface.crop((pill.width - edge, 0, *pill.size))
    surface = surface.crop((0, 0, width, pill.height))
    surface.paste(middle.resize((width - 2 * edge, pill.height),
                                Image.BILINEAR if t < QUERY_FADE else Image.NEAREST), (edge, 0))
    surface.paste(right, (width - edge, 0))
    if t <= QUERY_FADE:
        return surface

    # Insert spare width just inside the right rim so the icon and type stay at native size.
    extra = width - result.width
    seam = result.width - SHADOW_PAD - (result.height - SHADOW_PAD * 2) // 3
    expanded = result.crop((0, 0, width, result.height))
    if extra:
        column = result.crop((seam, 0, seam + 1, result.height))
        expanded.paste(column.resize((extra, result.height), Image.NEAREST), (seam, 0))
        expanded.paste(result.crop((seam, 0, *result.size)), (seam + extra, 0))
    return Image.blend(surface, expanded, (t - QUERY_FADE) / (1 - QUERY_FADE))


def _drawn_on(img, empty):
    """What was drawn on a piece of glass: its colours, and a mask of the pixels that differ from the empty glass."""
    box = (SHADOW_PAD, SHADOW_PAD, img.width - SHADOW_PAD, img.height - SHADOW_PAD)
    img = img.crop(box).convert("RGB")
    r, g, b = ImageChops.difference(img, empty.crop(box).convert("RGB")).split()
    return img, ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v > 3 else 0)


def _soft_shadow(mask, pad, lift):
    """The shadow of glass_surface(), between the bar's (lift 0) and a card's (1). Blurred small, to be quick."""
    w, h, k = mask.width + 2 * pad, mask.height + 2 * pad, 4
    layers = []
    for strength, drop, blur in ((118, round(4 + 4 * lift), 6 + 8 * lift), (68, 2, 4)):
        layer = Image.new("L", (-(-w // k) * k, -(-h // k) * k), 0)
        layer.paste(strength, (pad, pad + drop), mask)
        layers.append(layer.reduce(k).filter(ImageFilter.GaussianBlur(blur / k)))
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    shadow.putalpha(ImageChops.lighter(*layers).resize((w, h), Image.BICUBIC, box=(0, 0, w / k, h / k)))
    return shadow


def _polish(glass, panes, joined=1):
    """Add glass_surface()'s refraction, sheen and rim to a plain RGB picture, touching only the borders where it can.
    Returns its mask. panes are (top, bottom, upper radius, lower radius), one above the other. As joined goes from 0
    to 1, the rims between two of them fade and the light falls as on a single one."""
    w, h = glass.size
    plain, colours = glass.copy(), _rim_colours()

    def shape(fill=0, **kind):
        out = Image.new("L", (w, h), fill)
        for top, bottom, upper, lower in panes:
            out.paste(_stretch(w, bottom - top, upper, lower, **kind), (0, top))
        return out

    def light(columns):
        """Each pane's own light blended with that of a single pane. Between panes only their own, which fades."""
        out = Image.new("L", (1, h), 0)
        for top, bottom, *_ in panes:
            out.paste(columns(bottom - top), (0, top))
        return Image.blend(out, columns(h), joined) if len(panes) > 1 else out
    sheen = light(_sheen_column)
    rims = [light(lambda n: _rim_columns(n)[i]) for i in range(2)]
    if len(panes) > 1:
        (_, end, _, lower), (start, _, upper, _) = panes
        for i, rim in enumerate(rims):
            for y1, y2, pane in ((end - lower, end, (0, end)), (start, start + upper, (start, h))):
                own = _rim_columns(pane[1] - pane[0])[i].crop((0, y1 - pane[0], 1, y2 - pane[0]))
                rim.paste(own.point(lambda v: round(v * (1 - joined))), (0, y1))
    masks = [ImageChops.multiply(shape(inset=i, outline=True), rim.resize((w, h), Image.NEAREST))
             for i, rim in enumerate(rims)]

    rad = max(panes[0][2], panes[-1][3])
    n, edge = min(14, rad // 2), shape(255, inset=min(5, rad // 3), blur=3).point(lambda v: 245 - v * 245 // 255)
    borders = [(0, 0, w, rad), (0, h - rad, w, h), (0, rad, rad, h - rad), (w - rad, rad, w, h - rad)]
    borders = [b for b in borders if b[3] > b[1]]

    def part(img, box, inset=0):
        """That part of img once img, less an inset all round, is stretched over the whole picture."""
        across, down = (img.width - 2 * inset) / w, (img.height - 2 * inset) / h
        return img.resize((box[2] - box[0], box[3] - box[1]), Image.BILINEAR,
                          box=(inset + box[0] * across, inset + box[1] * down,
                               inset + box[2] * across, inset + box[3] * down))
    for box in borders:
        glass.paste(part(plain, box, n), box, edge.crop(box))
    glass.paste((255, 255, 255), (0, 0, w, h), sheen.resize((w, h), Image.NEAREST))
    if len(panes) > 1:
        borders.append((rad, end - lower, w - rad, start + upper))
    for box in borders:
        glass.paste(part(colours, box), box, masks[0].crop(box))
        glass.paste((255, 255, 255), box, masks[1].crop(box))
    return shape()


def _grow_frames(pill, clear, card, empty, strip, backdrop, radius, sheet=None):
    """The bar turning into a taller, narrower card as one piece of glass. Returns its picture and frame(t), t below 1.

    pill and card are the finished pictures, clear and empty the same glass with nothing on it, all with SHADOW_PAD
    around them. strip and backdrop are the blurred screen behind the bar and behind the card. sheet is the results
    under the bar, as (picture, the same glass empty, how far its top is below the bar's). The gap above it closes
    first, so the two become one pane.

    Each frame draws its own glass, so there is one rim. Nothing written is stretched: the bar's text fades out, then
    the card's contents fade in where they will stay."""
    pad = SHADOW_PAD
    pw, ph, w, h = (n - 2 * pad for n in (*pill.size, *card.size))
    inside, inside_mask = _drawn_on(card, empty)
    old, old_mask = _drawn_on(pill, clear)
    old_h = ph
    if sheet:
        sheet_img, sheet_clear, top = sheet
        old_h = top + sheet_img.height - 2 * pad
        whole = Image.new("RGBA", (pill.width, old_h + 2 * pad), (0, 0, 0, 0))
        whole.alpha_composite(sheet_img, (0, top))
        whole.alpha_composite(pill)
        pill = whole
        rows, rows_mask = _drawn_on(sheet_img, sheet_clear)
        texts, masks = Image.new("RGB", (pw, old_h)), Image.new("L", (pw, old_h), 0)
        for text, mask, y in ((old, old_mask, 0), (rows, rows_mask, top)):
            texts.paste(text, (0, y))
            masks.paste(mask, (0, y))
        old, old_mask = texts, masks

    # What is behind the widest and tallest it gets, tinted like the bar and its results, and like the card.
    at, most = pw // 2 - w // 2, max(h, old_h)
    have = min(most, strip.height)
    behind = strip.convert("RGB").crop((0, 0, pw, most))
    if have < most:
        behind.paste(behind.crop((0, have - 1, pw, have)).resize((pw, most - have)), (0, have))
    behind.paste(backdrop.convert("RGB").crop((0, 0, w, h)), (at, 0))

    def tinted(box):
        look, tint = _lift_and_tint(behind, behind.crop(box))
        return Image.blend(look, Image.new("RGB", look.size, tint[:3]), tint[3] / 255)
    before, after = tinted((0, 0, pw, ph)), tinted((at, 0, at + w, h))
    if sheet:
        below = _column(most, lambda y: 255 * min(1, max(0, (y - ph) / (top - ph))))
        before.paste(tinted((0, top, pw, old_h)), (0, 0), below.resize(before.size, Image.NEAREST))

    def frame(t):
        cw, ch = round(pw + (w - pw) * t), round(old_h + (h - old_h) * t)
        rad = min(round(ph // 2 + (radius - ph // 2) * t), ch // 2)
        bottom = min(radius, ch // 2) if sheet else rad
        left = pw // 2 - cw // 2
        box = (left, 0, left + cw, ch)
        glass = Image.blend(before.crop(box), after.crop(box), t)
        panes, joined = [(0, ch, rad, bottom)], min(1, t / JOIN) if sheet else 1
        if joined < 1:      # the two move together, and the corners between them get squarer
            close, square = round((top - ph) * joined / 2), 1 - joined
            if ph + close < top - close:
                panes = [(0, ph + close, rad, max(1, round(ph // 2 * square))),
                         (top - close, ch, max(1, min(round(radius * square), (ch - top + close) // 2)),
                          min(bottom, (ch - top + close) // 2))]
        mask = _polish(glass, panes, joined)
        if t < QUERY_FADE:      # each end stays with its side of the bar
            shown = old_mask.point(lambda v: round(v * (1 - t / QUERY_FADE)))
            tall = min(old_h, ch - 2) if ch < old_h else old_h
            for x, part in ((0, (0, 0, cw - 2 * ph, tall)), (cw - 2 * ph, (pw - 2 * ph, 0, pw, tall))):
                glass.paste(old.crop(part), (x, 0), shown.crop(part))
        else:
            tall = min(h, ch)
            shown = inside_mask.crop((0, 0, w, tall)).point(lambda v: round(v * (t - QUERY_FADE) / (1 - QUERY_FADE)))
            if ch < h:      # the lower edge uncovers the contents softly, so no line of text touches the rim
                fade = _column(ch, lambda y: 255 * min(1, max(0, ch - 4 - y) / 18))
                shown = ImageChops.multiply(shown, fade.resize(shown.size, Image.NEAREST))
            glass.paste(inside.crop((0, 0, w, tall)), (cw // 2 - w // 2, 0), shown)
        glass.putalpha(mask)
        canvas = _soft_shadow(mask, pad, 1 if sheet else t)
        canvas.alpha_composite(glass, (pad, pad))
        return canvas
    return pill, frame


class LayeredWindow:
    """Borderless, topmost, per-pixel alpha Win32 window backed by a tk.Toplevel."""

    def __init__(self, parent=None, no_focus_flag=False, click_through=False):
        self.win = tk.Toplevel(parent) if parent else tk.Tk()
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg=GLASS, highlightthickness=0)
        self.win.update_idletasks()
        self.hwnd = hwnd_of(self.win)
        import win32con
        import win32gui
        ex = win32gui.GetWindowLong(self.hwnd, win32con.GWL_EXSTYLE)
        ex |= win32con.WS_EX_LAYERED
        if no_focus_flag:
            ex |= win32con.WS_EX_NOACTIVATE | win32con.WS_EX_TOOLWINDOW
        self.always_through = click_through     # clicks always go to what is under it
        if click_through:
            ex |= win32con.WS_EX_TRANSPARENT
        win32gui.SetWindowLong(self.hwnd, win32con.GWL_EXSTYLE, ex)
        _OURS.add(self.hwnd)
        self.shown = False
        self.last_img = None
        self.rect = (0, 0, 0, 0)
        self._placed = None     # the size and place tkinter was last given
        self._frame = None
        self._opacity = 255
        self._leaving = False
        self._blending = False
        self.spinner = None  # (cx, cy, radius, stroke) in this window's bitmap
        self._spin_timer = None

    def _paint(self, img, x, y, opacity=255, *, spin=True):
        # Keep the wheel out of cached text and backdrop blends. A spin only needs a bitmap copy.
        if spin and self.spinner:
            img = img.copy()
            draw_spinner_arc(img, *self.spinner)
            if self.shown and self._spin_timer is None:
                self._spin_timer = self.win.after(SPINNER_MS, self._spin)
        elif self._spin_timer:
            self._stop_spin()
        _update_layered(self.hwnd, img, x, y, opacity)

    def _spin(self):
        self._spin_timer = None
        # Fades and backdrop blends already paint the wheel and schedule its next tick.
        if self.spinner and self.shown and not self.animating():
            self._paint(self.last_img, *self.rect[:2])

    def _stop_spin(self):
        if self._spin_timer:
            self.win.after_cancel(self._spin_timer)
            self._spin_timer = None

    def _cancel_frame(self):
        self._blending = False
        if self._frame:
            self.win.after_cancel(self._frame)
            self._frame = None

    def animating(self):
        return self._frame is not None

    def _animate(self, ms, draw, *, first_frame_visible=False, ease_in_out=False, after_setup=False,
                 on_done=None):
        """One clock per window. Drop late frames instead of queuing work behind input."""
        self._cancel_frame()
        start = time.perf_counter()

        def tick():
            self._frame = None
            began = time.perf_counter()
            t = min(1, (began - start) * 1000 / ms)
            # Smoothstep for size changes. Fades and hover keep their fast start.
            draw(t * t * (3 - 2 * t) if ease_in_out else 1 - (1 - t) ** 3)
            if t < 1:
                cost = (time.perf_counter() - began) * 1000
                self._frame = self.win.after(max(1, round(16 - cost)), tick)
            elif on_done:
                on_done()

        def begin():
            # Withdrawing the old Tk window can block. Don't skip ahead on the first tick.
            nonlocal start
            start = time.perf_counter()
            self._frame = self.win.after(14, tick)

        if after_setup:
            self._frame = self.win.after(1, begin)
        elif first_frame_visible:
            self._frame = self.win.after(16, tick)
        else:
            tick()

    def blend_to(self, target, ms=BACKDROP_MS):
        """Blend two finished renders, including their tints. Input supersedes the blend."""
        if not self.shown:
            return
        x, y, w, h = self.rect
        if target.size != (w, h) or self._opacity != 255:
            self.present(target, x, y, show=False)
            return
        start = self.last_img

        def draw(t):
            self.last_img = target if t == 1 else Image.blend(start, target, t)
            self._paint(self.last_img, x, y)

        self._animate(ms, draw, first_frame_visible=True)
        self._blending = True

    def _click_through(self, leaving):
        import win32con
        import win32gui
        self._leaving = leaving
        style = win32gui.GetWindowLong(self.hwnd, win32con.GWL_EXSTYLE)
        flag = win32con.WS_EX_TRANSPARENT
        win32gui.SetWindowLong(self.hwnd, win32con.GWL_EXSTYLE,
                               style | flag if leaving or self.always_through else style & ~flag)

    def present(self, img_rgba, x, y, show=True, rise=0, from_size=None, anchor_bottom=False, from_bar=None,
                morph=None, on_presented=None):
        """from_bar is (the bar's picture, frame(t) for the ones between): the bar turns into this, centred on it.
        morph is (image, x, y, ms): what to move and reshape from, e.g. a card in the middle going to the corner."""
        opening = show and not self.shown
        if self._leaving:
            self._cancel_frame()
            self._click_through(False)
        animate = opening or rise or from_size is not None or morph is not None
        if self._blending or animate or self.rect != (x, y, *img_rgba.size):
            self._cancel_frame()
            self._opacity = 255
        w, h = img_rgba.size
        self.last_img = img_rgba
        self.rect = (int(x), int(y), w, h)
        if opening or self.rect != self._placed:    # this also runs waiting redraws, so not on every key
            self._placed = self.rect
            self.win.geometry(f"{w}x{h}+{int(x)}+{int(y)}")
            if opening:
                self.win.deiconify()
                self.shown = True
            self.win.update_idletasks()
        if from_size:
            grow_x = max(0, w - 2 * SHADOW_PAD - from_size[0])
            grow_y = max(0, h - 2 * SHADOW_PAD - from_size[1])
            animate = grow_x or grow_y
        if from_bar:
            source, between = from_bar
            self._paint(source, x + w // 2 - source.width // 2, y, spin=False)

            def turn(t):
                frame = self.last_img if t == 1 else between(t)     # the contents may have changed meanwhile
                self._paint(frame, x + w // 2 - frame.width // 2, y, spin=t > QUERY_FADE)

            self._animate(COLLAPSE_MS, turn, ease_in_out=True, after_setup=True, on_done=on_presented)
        elif morph:
            old, old_x, old_y, ms = morph

            def glide(t):
                new = self.last_img
                if t == 1:
                    self._paint(new, x, y)
                    return
                size = round(old.width + (w - old.width) * t), round(old.height + (h - old.height) * t)
                a, b = (i if i.size == size else i.resize(size, Image.BILINEAR) for i in (old, new))
                self._paint(a if old is new else Image.blend(a, b, t), round(old_x + (x - old_x) * t),
                            round(old_y + (y - old_y) * t), spin=False)

            self._animate(ms, glide, ease_in_out=True, on_done=on_presented)
        elif animate:
            def enter(t):
                # Use the latest text, even if the user typed during the fade.
                img = self.last_img
                self._opacity = round(110 + 145 * t) if from_size is None else 255
                dx, dy = 0, round(rise * (1 - t))
                if from_size:
                    cut_x, cut_y = round(grow_x * (1 - t)), round(grow_y * (1 - t))
                    img = _reveal_card(img, cut_x, cut_y)
                    dx, dy = (cut_x, cut_y) if anchor_bottom else (cut_x // 2, 0)
                self._paint(img, x + dx, y + dy, self._opacity)

            if from_size:
                self._animate(110, enter, ease_in_out=True, on_done=on_presented)
            else:
                self._animate(110, enter, on_done=on_presented)
        else:
            self._paint(img_rgba, x, y, self._opacity)
            if on_presented:
                on_presented()

    def hide(self, fade=False, destroy=False, fold_to=None):
        self._cancel_frame()
        self._stop_spin()
        visible = self.shown
        self.shown = False
        finish = self.destroy if destroy else self.win.withdraw
        if fade and visible:
            self._click_through(True)
            x, y, w, h = self.rect
            opacity = self._opacity

            def leave(t):
                if t == 1:
                    self._click_through(False)
                    finish()
                elif fold_to:
                    tx, ty, tw, th = fold_to
                    size = round(w + (tw - w) * t), round(h + (th - h) * t)
                    # Bound resampling work for tall sheets and high display scaling.
                    method = Image.BILINEAR if w * h < 200_000 and t < 0.5 else Image.NEAREST
                    frame = self.last_img.resize(size, method)
                    self._paint(frame, round(x + (tx - x) * t), round(y + (ty - y) * t),
                                round(opacity * (1 - t) ** 2))
                else:
                    self._paint(self.last_img, x, y, round(opacity * (1 - t)))

            self._animate(COLLAPSE_MS if fold_to else 90, leave, first_frame_visible=True,
                          ease_in_out=bool(fold_to), after_setup=bool(fold_to))
        else:
            if self._leaving:
                self._click_through(False)
            finish()

    def lift(self):
        if self.win.winfo_exists():
            self.win.lift()

    def destroy(self):
        self._cancel_frame()
        self._stop_spin()
        if self.win.winfo_exists():
            _OURS.discard(self.hwnd)
            self.win.destroy()
        self.shown = False


# ---------------------------------------------------------------- Liquid Glass Card

def _hex_rgba(c, alpha=255):
    if isinstance(c, tuple):
        return c if len(c) == 4 else (*c, alpha)
    rgb = ImageColor.getrgb(c)
    return (*rgb, alpha)


SCROLL_S = 5        # seconds one notch of the wheel skips on a media card: down is forward, as down a page

# (narrowest, widest). "list" is anything with a header or rows, "text" a plain card known to need the room.
CARD_WIDTHS = {"": (280, 410), "text": (410, 410), "list": (468, 468)}


class Main(str):
    """The label of the button you most likely want, which is blue."""


DOTS = "•••"        # the button for the ones you need less. The app's font has no "⋯"


class Card:
    """True per-pixel alpha Liquid Glass result card (toast, confirmation, or bulleted list).
    With a parent it lives in that app (bar.py) and never takes focus.
    """

    def __init__(self, parent=None, spot=None):
        self.spot = spot
        self.lift = 0           # pixels above the usual corner, to clear another card
        self.aside = 0          # pixels left of it, when a column of cards is full
        self.arrange = None     # arrange(card) gives (aside, lift), from the app that stacks them
        self.pinnable = False   # it has a pin button
        self.pinned = False     # it stays until unpinned or closed
        self.let_go = False     # it unpinned itself, as what it controls is gone
        self.on_pin = None      # on_pin(card): the pin was clicked
        self.on_closed = None
        self.on_end = None      # on_end(why): it is closing, and how
        self.hovered = 0        # seconds the mouse was on it on purpose
        self._ticked = time.perf_counter()
        self._still = None      # where the mouse was when it opened, until it moves
        self.working = threading.Lock()     # held while one of its buttons does its job
        self._thumbs = {}       # (picture, width, height) -> it at that size with round corners
        self._pin_hit = None    # (x0, y0, x1, y1)
        self.voice_tips = None  # button name -> (unpinned, pinned): the words its hover label says instead
        make_dpi_aware()
        if not parent:
            load_fonts()
        self.lw = LayeredWindow(parent, no_focus_flag=bool(parent))
        self.root = self.lw.win
        self.scale = scale_of(self.root)
        self.pad = SHADOW_PAD
        self.hover = False
        self.timer = None
        self.shown = False
        self._items = []          # recorded layout ops from build()
        self._tools = []          # (icon, name, function) for the small buttons beside the pin
        self._tool_hits = []
        self._checked = set()     # numbers of the ticked options
        self._anchor = None       # where a Shift+click range starts
        self._scroll = 0          # first line of a long body shown
        self._scroll_max = 0
        self._page = 1
        self._track = None        # (x0, y0, x1, y1, thumb middle) of a long body's scrollbar
        self._wheel = 0           # how far it turned since the last whole notch
        self.wheel_timer = None   # sends what was scrolled
        self.following = False   # something keeps its player up to date
        self.player = None        # what the media controls on it show: actions.Player
        self._seek_hit = None     # (x0, y0, x1, y1, bar's left, bar's right) of its timeline
        self._seek_x = 0          # where the mouse is on it
        self._quick = False
        self._btn_hits = []       # (x0, y0, x1, y1, fn, is_primary, label)
        self.dismissible = False
        self._close_hit = None    # (x0, y0, x1, y1)
        self._time_left = False   # usage rings say how long until they reset, not what time
        self._times_hit = None    # (x0, y0, x1, y1) of those times
        self._hover_key = None    # ("close",) or ("btn", idx) or None
        self._pressed = None
        self._icon = None
        self._has_list = False
        self.size = ""            # the least room it takes, a key of CARD_WIDTHS: set before show()
        self._live = LiveBackdrop(self.root, self._area, lambda: self._redraw(BACKDROP_MS), self.lw.animating)
        self._card_size = (0, 0)
        self._pos = (0, 0)
        self._place = (0, 0, 0, 0)  # (card_w, card_h, screen_x, screen_y)

        self.root.bind("<Enter>", self._on_motion)
        self.root.bind("<Leave>", self._on_leave)
        self.root.bind("<Motion>", self._on_motion)
        self.root.bind("<Button-1>", self._on_press)
        self.root.bind("<ButtonRelease-1>", self._on_click)
        self.root.bind("<MouseWheel>", self._on_wheel)

    def px(self, n):
        return int(round(n * self.scale))

    def _area(self):
        w, h, x, y = self._place
        return x, y, w, h

    @property
    def held_open(self):
        """The mouse is on it on purpose. One that opened under the mouse isn't held until the mouse moves."""
        if self._still:
            x, y = _cursor()
            if abs(x - self._still[0]) + abs(y - self._still[1]) > 4:
                self._still = None
        return self.hover and not self._still

    def close(self, fade=True, why="button"):
        """why, for the log: button, ×, timeout, esc, click away, voice or replaced."""
        if not self.shown:
            if not fade:
                self.lw.destroy()
            return
        self.shown = False
        self._live.stop()
        if self.timer:
            try:
                self.root.after_cancel(self.timer)
            except tk.TclError:
                pass
            self.timer = None
        self.lw.hide(fade=fade, destroy=True)
        if self.on_end:
            self.on_end(why)
        if self.on_closed:
            self.on_closed()

    def pin(self):
        """Stay up until unpinned or closed."""
        self.pinned, self.dismissible, self._quick = True, False, False
        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer = None
        self._live.EVERY_MS = PINNED_EVERY_MS
        self._live.start()
        self._redraw(HOVER_MS)

    def unpin(self, seconds=LINGER_S):
        """You're done with it, so it goes soon, however long it had left when pinned."""
        self.pinned = False
        del self._live.EVERY_MS
        self._ticked = time.perf_counter()
        self.deadline = self._ticked + seconds
        self.timer = self.root.after(500, self._tick)
        self._redraw(HOVER_MS)

    def moved(self):
        """True if its place in the stack is no longer where it is."""
        before = self._place
        self._locate()
        return self._place != before

    # ---- builder API

    def header(self, title, subtitle=""):
        self._has_list = True
        self._items.append(("header", title, subtitle))

    def divider(self):
        self._items.append(("divider",))

    def bullet(self, text, tag=None, done=False, on_click=None):
        """done puts a green check where the dot goes. With on_click the row is a button."""
        self._has_list = True
        self._items.append(("bullet", text, tag, done, on_click))

    def section(self, text):
        """A small heading over the bullets that follow."""
        self._has_list = True
        self._items.append(("section", text))

    def body(self, text):
        """Long text: as much as fits, and the wheel or the scrollbar shows the rest."""
        self._has_list = True
        self._items.append(("body", text))

    def _on_wheel(self, event):
        if not self.player:
            self.scroll(-3 if event.delta > 0 else 3)
        elif self.hover and self.player.now.can_seek:
            self._wheel += event.delta      # touchpads send it in small bits
            notches = int(self._wheel / 120)
            if notches:
                self._wheel -= notches * 120
                control = next(item[1] for item in self._items if item[0] == "media")
                control("scroll", -notches * SCROLL_S)

    def scroll(self, lines):
        to = max(0, min(self._scroll_max, self._scroll + lines))
        if to != self._scroll and self.shown:
            self._scroll = to
            self._redraw()

    def footer(self, text):
        self._items.append(("footer", text))

    def clock(self, text):
        """A large time that stays still as it counts."""
        self._items.append(("clock", text))

    def hero(self, value, unit="", side="", percent=None, note="", numbered=False):
        """The one thing the card is about, large: value and unit, a second fact on the right, a progress bar
        for percent (numbered writes the percent beside it), and a muted line for the rest."""
        self._items.append(("hero", value, unit, side, percent, note, numbered))

    def separator(self):
        """A line with room around it, between two things on one card."""
        self._items.append(("separator",))

    def pill(self, time, more="", dot=None):
        """The whole card is one small pill, such as a timer's time left, with a note after it such as "+1".
        With dot=(r, g, b, a), draws a tinted status dot before the label."""
        self._items.append(("pill", time, more, dot))

    def rings(self, pools):
        """Concentric usage rings (outer 7d, inner 5h) for one or more AI providers. One without numbers says why."""
        self._has_list = True
        self._items.append(("rings", list(pools)))

    def label(self, text, fg=FG, bold=False, size=None, on_click=None):
        """With on_click the text is a button too, and lights up under the mouse."""
        size = size or (TITLE_SIZE if bold else BODY_SIZE)
        self._items.append(("label", text, fg, bold, size, on_click))

    def media(self, player, control):
        """What is playing, its timeline and its buttons: control(action, seconds or speed). It keeps one size for an
        app, whatever that allows, so nothing moves under the mouse. The wheel skips by SCROLL_S."""
        self.player = player
        self.size = self.size or "text"
        self._items.append(("media", control))

    def tool(self, icon, name, fn):
        """A small button at the top right. Its name shows under it on hover."""
        self._tools.append((icon, name, fn))

    def buttons(self, specs, *, every=False):
        """every marks an "all of them" button, so it stands apart from the single ones above it."""
        self._items.append(("buttons", list(specs), "all" if every else ""))

    def choices(self, options, every, verb, on_picked):
        """A list to take one, several or all of. A click takes one. Its checkbox, Ctrl+click or Shift+click
        ticks it instead, and the "all" button then does the ticked ones: on_picked(numbers, label)."""
        for i, (label, fn) in enumerate(options):
            self._items.append(("option", i, label, fn))
        self._items.append(("every", *every, verb, len(options), on_picked))

    def _tick_option(self, i, shift):
        if shift and self._anchor is not None:
            self._checked.update(range(min(i, self._anchor), max(i, self._anchor) + 1))
        else:
            self._checked ^= {i}
            self._anchor = i
        if self.timer:      # time to finish choosing
            self.deadline = max(self.deadline, time.perf_counter() + 20)
        self._redraw(HOVER_MS)

    def _click_option(self, i, fn):
        ctrl, shift = (ctypes.windll.user32.GetAsyncKeyState(key) & 0x8000 for key in (0x11, 0x10))
        if ctrl or shift or self._checked:     # once choosing, a stray click must not act
            self._tick_option(i, shift)
        else:
            fn()

    def file_button(self, path, fn):
        self._has_list = True
        self.buttons([(Path(path), fn)])

    # ---- layout & rendering

    def _render_pill(self, text, more, dot, backdrop, measure_only):
        px = self.px
        fnt = gdi_font("semibold", px(BODY_SIZE))
        label = fit_text_gdi(text, fnt, px(220)) if dot is not None else text
        more = f"  {more}" if more else ""
        dot_space = px(14) if dot is not None else 0
        main_w = steady_width(label, fnt) if dot is None else fnt.measure(label)
        wide = dot_space + main_w + fnt.measure(more)
        w, h = max(px(66), wide + px(28)), px(34)
        self._card_size = (w, h)
        if measure_only:
            return None
        canvas, pad = glass_surface(w, h, h // 2, backdrop=backdrop, pad=self.pad)
        self._btn_hits, self._tool_hits, self.lw.spinner = [], [], None
        self._close_hit = self._pin_hit = self._track = None
        x = pad + (w - wide) // 2
        y = pad + (h - fnt.height) // 2
        if dot is not None:
            _draw_dot(canvas, x + px(4), pad + h // 2, max(3, px(3.5)), dot, halo=True)
            ops = [(x + dot_space, y, label, fnt, PRIMARY), (x + dot_space + main_w, y, more, fnt, SECONDARY)]
        else:
            ops = steady_ops(x, y, label, fnt, PRIMARY) + [(x + main_w, y, more, fnt, PRIMARY)]
        return render_gdi_texts(canvas, ops)

    def _measure_and_render(self, backdrop=None, measure_only=False):
        if self._items and self._items[0][0] == "pill":
            return self._render_pill(*self._items[0][1:], backdrop, measure_only)
        px = self.px
        pad_x = px(20)
        pad_y = px(18)
        icon_col = px(40) if self._icon else 0
        min_w, max_w = map(px, CARD_WIDTHS["list" if self._has_list else self.size])
        max_body = max_w - pad_x * 2 - icon_col

        f_header = gdi_font("semibold", px(TITLE_SIZE))
        f_sub = f_footer = gdi_font("regular", px(CAPTION_SIZE))
        f_bullet = gdi_font("regular", px(BODY_SIZE))
        f_tag = f_btn = gdi_font("semibold", px(CAPTION_SIZE))

        ops = []
        y = pad_y
        content_w = min_w - pad_x * 2 - icon_col
        close_reserve = px(32) if self._has_list or self.dismissible or self.pinnable or self._tools else 0
        close_reserve += px(28) * (len(self._tools) + self.pinnable)

        for item in self._items:
            kind = item[0]
            if kind == "header":
                _, title, subtitle = item
                sub_w = f_sub.measure(subtitle) + px(12) if subtitle else 0
                title = fit_text_gdi(title, f_header, max_body - sub_w - close_reserve)
                needed = f_header.measure(title) + sub_w + close_reserve
                content_w = max(content_w, min(max_body, needed))
                lh = f_header.height
                ops.append(("header", y, title, subtitle, lh))
                y += lh + px(8)
            elif kind == "divider":
                ops.append(("divider", y))
                y += px(11)
            elif kind == "section":
                text = fit_text_gdi(item[1].upper(), f_tag, max_body)
                content_w = max(content_w, f_tag.measure(text))
                if ops and ops[-1][0] == "bullet":
                    y += px(5)
                ops.append(("section", y, text))
                y += f_tag.height + px(8)
            elif kind == "bullet":
                _, text, tag, done, on_click = item
                indent = px(24 if on_click else 22 if done else 16)     # ticking a box mustn't move its text
                tag_str = f"  {tag}" if tag else ""
                tag_w = f_tag.measure(tag_str) if tag else 0
                wrap_w = max(px(120), (max_body if self._has_list else content_w) - indent)
                content_w = max(content_w, min(max_body, max(px(220), f_bullet.measure(text) + indent + tag_w)))
                lines = wrap_text_gdi(text, f_bullet, wrap_w)
                lh = f_bullet.height
                step = lh + px(4)
                tag_mode = None
                if tag:
                    if len(lines) == 1 and f_bullet.measure(lines[0]) + indent + tag_w + px(8) <= max_body:
                        tag_mode = "inline"
                    else:
                        tag_mode = "below"
                tall = lh + (len(lines) - 1) * step + (px(3) + f_tag.height if tag_mode == "below" else 0)
                ops.append(("bullet", y, lines, lh, step, indent, tag, tag_mode, done, on_click, tall))
                y += lh + (len(lines) - 1) * step
                if tag_mode == "below":
                    y += px(3) + f_tag.height
                y += px(9)
            elif kind == "body":
                _, text = item
                fnt = f_bullet
                lines = []
                for raw in text.splitlines():       # keep indentation, as in code
                    indent = raw[:len(raw) - len(raw.lstrip())][:12]
                    lines += [indent + x for x in wrap_text_gdi(raw, fnt, max_body - px(12) - fnt.measure(indent))]
                step = fnt.height + px(3)
                room = int(self.root.winfo_screenheight() * BODY_SHARE)
                shown = min(len(lines), max(3, room // step))
                self._page, self._scroll_max = shown - 1, len(lines) - shown
                self._scroll = min(self._scroll, self._scroll_max)
                content_w = max_body
                ops.append(("body", y, lines[self._scroll:self._scroll + shown], fnt, step, len(lines)))
                y += shown * step + px(4)
            elif kind == "clock":
                fnt = gdi_font("semibold", px(22))
                content_w = max(content_w, steady_width(item[1], fnt))
                ops.append(("clock", y, item[1], fnt))
                y += fnt.height + px(2)
            elif kind == "hero":
                _, value, unit, side, percent, note, numbered = item
                f_value, f_side = gdi_font("semibold", px(HERO_SIZE)), gdi_font("semibold", px(BODY_SIZE))
                value_w = steady_width(value, f_value) if ":" in value else f_value.measure(value)
                side = fit_text_gdi(side, f_side, max_body * 9 // 20)
                side_w = f_side.measure(side) + px(20) if side else 0
                unit = fit_text_gdi(unit, f_bullet, max_body - value_w - px(8) - side_w) if unit else ""
                needed = value_w + px(8) + f_bullet.measure(unit) + side_w
                content_w = max_body if self._has_list else max(content_w, min(max_body, max(needed, px(220))))
                bar_h = 0 if percent is None else px(18) if not numbered else px(10) + max(px(8), f_btn.height)
                note = fit_text_gdi(note, f_sub, max_body, middle=True)
                ops.append(("hero", y, value, value_w, unit, side, percent, note, numbered, f_value, f_side, bar_h))
                y += f_value.height + bar_h + (px(8) + f_sub.height if note else 0) + px(8)
            elif kind == "rings":
                pools = item[1]
                content_w = max_body
                h_block = px(4) + px(84) + px(10) + 2 * f_sub.height + px(10)
                ops.append(("rings", y, pools, h_block))
                y += h_block + px(6)
            elif kind == "media":
                now = self.player.now
                spare = 0 if any(icon == "undo" for icon, _, _ in self._tools) else px(28)   # it comes with a press
                title = fit_text_gdi(now.title or "Something without a title", f_header, max_body - close_reserve - spare)
                who = fit_text_gdi(self.player.trouble or " · ".join(x for x in (now.artist, self.player.app) if x), f_bullet,
                                   max_body - close_reserve - spare - px(16))
                content_w = max_body
                ops.append(("media", y, title, who, item[1]))
                y += f_header.height + px(4) + f_bullet.height + px(14 + 16 + 14 + 70 + (12 + 32 if getattr(self.player, "can_speed", self.player.browser) else 0))
            elif kind == "separator":
                y += px(8)
                ops.append(("divider", y))
                y += px(17)
            elif kind == "footer":
                _, text = item
                lh = f_footer.height
                ops.append(("footer", y, text, lh))
                y += lh + px(4)
            elif kind == "label":
                _, text, fg, bold, size, on_click = item
                fnt = gdi_font("semibold" if bold else "regular", px(size))
                reserve = 0 if ops else close_reserve
                lines = wrap_text_gdi(text, fnt, max_body - reserve)
                for ln in lines:
                    content_w = max(content_w, min(max_body, fnt.measure(ln) + reserve))
                lh = fnt.height
                step = lh + px(3)
                ops.append(("label", y, lines, fnt, fg, step, on_click))
                y += lh + (len(lines) - 1) * step + px(4)
            elif kind in ("buttons", "option", "every"):
                roomy = ""      # an "all" button keeps one width, whatever it says
                if kind == "buttons":
                    _, specs, style = item
                elif kind == "option":
                    _, i, label, fn = item
                    specs = [(label, lambda i=i, fn=fn: self._click_option(i, fn))]
                    style = "on" if i in self._checked else ""
                else:
                    _, label, fn, verb, n, on_picked = item
                    style, roomy = "all", f"{verb} {n} selected"
                    if self._checked:
                        picked = sorted(self._checked)
                        label = f"{verb} {len(picked)} selected"
                        fn = lambda picked=picked, label=label: on_picked(picked, label)
                        style = "chosen"
                    specs = [(label, fn)]
                # more room under text than between two rows of buttons
                after = ops[-1][0] if ops else ""
                lead = px(6) if after == "buttons" else 0 if after == "divider" else px(12)
                if style in ("all", "chosen") and after == "buttons":
                    lead = px(12)
                bh, gap = px(30), px(CONTROL_GAP)
                btn_infos = []
                bx = 0
                padding = px(28)
                for label, fn in specs:
                    prefix = None
                    if isinstance(label, Image.Image):      # all of it, unless it is very wide or tall
                        bh = px(THUMB_H)
                        bw = max(px(44), min(px(190), round(label.width * bh / label.height)))
                    elif isinstance(label, Path):
                        prefix, label = _file_label(label, f_sub, f_btn, max_body - padding)
                        bw = max_body
                    else:
                        fitted = fit_text_gdi(label, f_btn, max_body - padding, middle=True)
                        label = Main(fitted) if isinstance(label, Main) else fitted
                        bw = max(f_btn.measure(label), f_btn.measure(roomy)) + padding
                    if bx and bx + bw > max_body:
                        ops.append(("buttons", y + lead, btn_infos, bh, style))
                        y += bh + gap
                        btn_infos, bx = [], 0
                    btn_infos.append((bx, bw, bh, prefix, label, fn))
                    content_w = max(content_w, bx + bw)
                    bx += bw + gap
                if kind == "option":
                    ops.append(("check", y + lead, bh, i))
                ops.append(("buttons", y + lead, btn_infos, bh, style))
                y += lead + bh + px(4)

        card_w = max(min_w, min(max_w, content_w + pad_x * 2 + icon_col))
        if ops and ops[-1][0] == "bullet":
            y -= px(9)
        elif ops and ops[-1][0] == "hero":
            y -= px(8)
        elif ops and ops[-1][0] == "label":
            y -= px(4)
        elif ops and ops[-1][0] == "buttons":
            y -= px(6)          # as much room below the buttons as above them
        card_h = max(px(60), y + pad_y)
        self._card_size = (card_w, card_h)
        if measure_only:
            return

        # A lone message (e.g. while a request runs) sits level with its icon
        icon_mid = None
        if self._icon and not self._has_list and len(ops) == 1 and ops[0][0] == "label":
            _, _, lines, fnt, fg, step, on_click = ops[0]
            block = fnt.height + (len(lines) - 1) * step
            ops[0] = ("label", (card_h - block) // 2, lines, fnt, fg, step, on_click)
            icon_mid = card_h // 2
        elif ops and ops[0][0] == "hero":       # no header, so level with the large number
            icon_mid = pad_y + ops[0][9].height // 2

        canvas, pad = glass_surface(card_w, card_h, px(PANEL_RADIUS), backdrop=backdrop, pad=self.pad)

        ox = pad + pad_x
        bx_start = ox + icon_col
        body_right = pad + card_w - pad_x

        self.lw.spinner = None
        if self._icon:
            ic_sz = px(BADGE_SIZE)
            ic_cx = ox + ic_sz // 2
            ic_cy = pad + (icon_mid or pad_y + f_header.height // 2)
            if self._icon == "busy":
                draw_glass_pill(canvas, ic_cx - ic_sz // 2, ic_cy - ic_sz // 2, ic_sz, ic_sz, ic_sz // 2,
                                fill=(255, 255, 255, 26), border=(255, 255, 255, 56), top_sheen=(255, 255, 255, 92))
                self.lw.spinner = (ic_cx, ic_cy, px(7), max(2, px(2)))
            elif self._icon == "good":
                draw_glass_pill(canvas, ic_cx - ic_sz // 2, ic_cy - ic_sz // 2, ic_sz, ic_sz, ic_sz // 2,
                                fill=(48, 209, 88, 42), border=(48, 209, 88, 128), top_sheen=(140, 255, 175, 95))
                draw_icon(canvas, "check", ic_cx, ic_cy, px(14), color=(82, 235, 122, 255))
            elif self._icon == "bad":
                draw_glass_pill(canvas, ic_cx - ic_sz // 2, ic_cy - ic_sz // 2, ic_sz, ic_sz, ic_sz // 2,
                                fill=(255, 179, 64, 42), border=(255, 179, 64, 130), top_sheen=(255, 224, 150, 95))
                draw_icon(canvas, "alert", ic_cx, ic_cy, px(14), color=(255, 198, 92, 255))
            elif self._icon in ("list", "schedule", "timer", "media", "pc", "watch", "printer", "edit"):
                draw_glass_pill(canvas, ic_cx - ic_sz // 2, ic_cy - ic_sz // 2, ic_sz, ic_sz, ic_sz // 2,
                                fill=(255, 255, 255, 26), border=(255, 255, 255, 56), top_sheen=(255, 255, 255, 96))
                draw_icon(canvas, self._icon, ic_cx, ic_cy, px(14), color=(255, 255, 255, 238))

        draw = ImageDraw.Draw(canvas)
        text_ops = []
        self._btn_hits = []
        self._close_hit = self._pin_hit = self._track = self._seek_hit = self._times_hit = None
        self._tool_hits = []
        tips = {}       # hover key -> (name, box) of the small buttons
        btn_global_idx = 0
        if close_reserve:
            csz = px(22)
            cx0 = body_right - csz
            cy0 = pad + pad_y + (f_header.height - csz) // 2
            hov = self._hover_key == ("close",)
            down = hov and self._pressed == self._hover_key
            draw_glass_pill(canvas, cx0, cy0, csz, csz, csz // 2,
                            fill=(255, 255, 255, 82 if down else 48 if hov else 22),
                            border=(255, 255, 255, 76 if hov else 40))
            draw_icon(canvas, "clear", cx0 + csz // 2, cy0 + csz // 2, px(10),
                      color=(255, 255, 255, 245 if hov else 185))
            self._close_hit = (cx0, cy0, cx0 + csz, cy0 + csz)
            if self.pinnable:   # beside the x: white and tilted, or blue and upright once pinned
                cx0 -= csz + px(6)
                hov = self._hover_key == ("pin",)
                down = hov and self._pressed == self._hover_key
                if self.pinned:
                    fill = (*PIN_BLUE[:3], 255 if hov else PIN_BLUE[3])
                    border = (150, 205, 255, 255)
                else:
                    fill = (255, 255, 255, 82 if down else 48 if hov else 22)
                    border = (255, 255, 255, 76 if hov else 40)
                draw_glass_pill(canvas, cx0, cy0, csz, csz, csz // 2, fill=fill, border=border)
                draw_icon(canvas, "pinned" if self.pinned else "pin", cx0 + csz // 2, cy0 + csz // 2, px(13),
                          color=(255, 255, 255, 255 if hov or self.pinned else 185))
                self._pin_hit = (cx0, cy0, cx0 + csz, cy0 + csz)
                tips[("pin",)] = ("Unpin" if self.pinned else "Pin", self._pin_hit)
            tips[("close",)] = ("Close", self._close_hit)
            for i, (icon, name, _) in reversed(list(enumerate(self._tools))):
                cx0 -= csz + px(6)
                hov = self._hover_key == ("tool", i)
                down = hov and self._pressed == self._hover_key
                draw_glass_pill(canvas, cx0, cy0, csz, csz, csz // 2,
                                fill=(255, 255, 255, 82 if down else 48 if hov else 22),
                                border=(255, 255, 255, 76 if hov else 40))
                amber = hov and icon in ("flag", "app")     # saying it was wrong
                draw_icon(canvas, icon, cx0 + csz // 2, cy0 + csz // 2, px(13),
                          color=(255, 205, 130, 255) if amber else (255, 255, 255, 245 if hov else 185))
                box = (cx0, cy0, cx0 + csz, cy0 + csz)
                self._tool_hits.append((i, box))
                tips[("tool", i)] = (name, box)
            for key, (name, box) in list(tips.items()):
                what = self._tools[key[1]][0] if key[0] == "tool" else key[0]
                if self.voice_tips and what in self.voice_tips:
                    tips[key] = (self.voice_tips[what][self.pinned], box)     # the words say what it does

        for op in ops:
            kind = op[0]
            if kind == "header":
                _, oy, title, subtitle, lh = op
                text_ops.append((bx_start, pad + oy, title, f_header, PRIMARY))
                if subtitle:
                    sw = f_sub.measure(subtitle)
                    text_ops.append((cx0 - px(10) - sw, pad + oy + (lh - f_sub.height) // 2,
                                     subtitle, f_sub, SECONDARY))
            elif kind == "divider":
                _, oy = op
                ly = pad + oy + px(2)
                canvas.alpha_composite(Image.new("RGBA", (body_right - bx_start, 1), (255, 255, 255, 34)), (bx_start, ly))
            elif kind == "section":
                _, oy, text = op
                text_ops.append((bx_start, pad + oy, text, f_tag, (148, 200, 255, 240)))
            elif kind == "bullet":
                _, oy, lines, lh, step, indent, tag, tag_mode, done, on_click, tall = op
                if on_click:
                    row = (ox - px(6), pad + oy - px(4), body_right + px(6), pad + oy + tall + px(4))
                    if self._hover_key == ("btn", btn_global_idx):
                        down = self._pressed == self._hover_key
                        draw_glass_pill(canvas, row[0], row[1], row[2] - row[0], row[3] - row[1], px(9),
                                        fill=(255, 255, 255, 42 if down else 24), border=(255, 255, 255, 34),
                                        top_sheen=(255, 255, 255, 0))
                    self._btn_hits.append((*row, on_click))
                    btn_global_idx += 1
                dot_r = max(2, px(3))
                dcx = bx_start + dot_r + px(1)
                dcy = pad + oy + lh // 2 + px(1)
                if on_click:        # a box, so it looks like something to tick
                    size = px(14)
                    x0, y0 = bx_start, dcy - size // 2
                    draw_glass_pill(canvas, x0, y0, size, size, px(4), top_sheen=(255, 255, 255, 0),
                                    fill=(48, 209, 88, 235) if done else (255, 255, 255, 18),
                                    border=(140, 255, 175, 255) if done else (255, 255, 255, 150))
                    if done:
                        draw_icon(canvas, "check", x0 + size // 2, dcy, px(10))
                elif done:
                    draw_icon(canvas, "check", bx_start + px(7), dcy, px(14), color=(82, 235, 122, 255))
                else:
                    draw_bullet_dot(canvas, dcx, dcy, dot_r=dot_r)
                draw = ImageDraw.Draw(canvas)
                tx = bx_start + indent
                for li, ln in enumerate(lines):
                    struck = done and on_click
                    text_ops.append((tx, pad + oy + li * step, ln, f_bullet, (255, 255, 255, 130 if struck else 242)))
                    if struck:
                        canvas.alpha_composite(Image.new("RGBA", (f_bullet.measure(ln), max(1, px(1))),
                                                         (255, 255, 255, 120)), (tx, pad + oy + li * step + lh // 2 + 1))
                        draw = ImageDraw.Draw(canvas)
                if tag:
                    if tag_mode == "inline":
                        tw = f_tag.measure(tag)
                        text_ops.append((body_right - tw, pad + oy + (lh - f_tag.height) // 2,
                                         tag, f_tag, (148, 200, 255, 240)))
                    else:
                        ty = pad + oy + lh + (len(lines) - 1) * step + px(2)
                        text_ops.append((tx, ty, tag, f_tag, (148, 200, 255, 240)))
            elif kind == "body":
                _, oy, lines, fnt, step, total = op
                for li, ln in enumerate(lines):
                    text_ops.append((bx_start + fnt.measure(ln[:len(ln) - len(ln.lstrip())]), pad + oy + li * step,
                                     ln.lstrip(), fnt, (255, 255, 255, 242)))
                if total > len(lines):
                    top, tall = pad + oy, len(lines) * step
                    thumb = max(px(24), tall * len(lines) // total)
                    ty = top + (tall - thumb) * self._scroll // self._scroll_max
                    draw.rounded_rectangle((body_right - px(4), top, body_right, top + tall), px(2),
                                           fill=(255, 255, 255, 30))
                    draw.rounded_rectangle((body_right - px(4), ty, body_right, ty + thumb), px(2),
                                           fill=(255, 255, 255, 170))
                    self._track = (body_right - px(12), top, body_right + px(6), top + tall, ty + thumb // 2)
            elif kind == "clock":
                _, oy, text, fnt = op
                text_ops += steady_ops(bx_start, pad + oy, text, fnt, PRIMARY)
            elif kind == "hero":
                _, oy, value, value_w, unit, side, percent, note, numbered, f_value, f_side, bar_h = op
                top = pad + oy
                base = top + f_value.ascent
                if ":" in value:        # it counts down, so its digits keep their places
                    text_ops += steady_ops(bx_start, top, value, f_value, PRIMARY)
                else:
                    text_ops.append((bx_start, top, value, f_value, PRIMARY))
                if unit:
                    text_ops.append((bx_start + value_w + px(8), base - f_bullet.ascent, unit, f_bullet, SECONDARY))
                if side:
                    text_ops.append((body_right - f_side.measure(side), base - f_side.ascent, side, f_side,
                                     (148, 200, 255, 255)))
                y2 = top + f_value.height
                if percent is not None:
                    number = f"{percent}%" if numbered else ""
                    bw = body_right - bx_start - (f_btn.measure("100%") + px(12) if numbered else 0)
                    bh, by = px(8), y2 + px(10) + (bar_h - px(10) - px(8)) // 2
                    draw_glass_pill(canvas, bx_start, by, bw, bh, bh // 2, fill=(255, 255, 255, 34),
                                    top_sheen=(255, 255, 255, 0))
                    if percent > 0:
                        draw_glass_pill(canvas, bx_start, by, max(bh, bw * min(100, percent) // 100), bh, bh // 2,
                                        fill=(10, 132, 255, 255), top_sheen=(255, 255, 255, 0))
                    draw = ImageDraw.Draw(canvas)
                    if number:
                        text_ops.append((body_right - f_btn.measure(number), by + (bh - f_btn.height) // 2, number,
                                         f_btn, PRIMARY))
                    y2 += bar_h
                if note:
                    text_ops.append((bx_start, y2 + px(8), note, f_sub, SECONDARY))
            elif kind == "footer":
                _, oy, text, _ = op
                text_ops.append((bx_start, pad + oy, text, f_footer, SECONDARY))
            elif kind == "label":
                _, oy, lines, fnt, fg, step, on_click = op
                col = _hex_rgba(fg, 250 if fg == FG else 240)
                if on_click:
                    if self._hover_key == ("btn", btn_global_idx):
                        col = PRIMARY
                    self._btn_hits.append((bx_start - px(4), pad + oy - px(3), bx_start + max(map(fnt.measure, lines)) + px(4),
                                           pad + oy + len(lines) * step + px(1), on_click))
                    btn_global_idx += 1
                for li, ln in enumerate(lines):
                    text_ops.append((bx_start, pad + oy + li * step, ln, fnt, col))
            elif kind == "rings":
                _, oy, pools, h_block = op
                top = pad + oy
                row_w = body_right - ox
                n = max(1, len(pools))
                col_w = row_w / n
                ring_d = px(84)
                ring_top = top + px(4)
                times_y = ring_top + ring_d + px(10)
                self._times_hit = (ox, times_y - px(4), body_right, times_y + 2 * f_sub.height + px(8))
                for idx, p in enumerate(pools):
                    col_cx = int(round(ox + (idx + 0.5) * col_w))
                    max_col = int(col_w) - px(8)
                    ring_cy = ring_top + ring_d // 2
                    _draw_concentric_ring(
                        canvas, col_cx, ring_cy, ring_d, px(6), px(4),
                        p.get("rem_7d"), p.get("rem_5h"),
                        pace_7d=None if p.get("error") else _week_left_pct(p.get("resets_7d_at")),
                    )
                    logo_box = px(40)
                    logo = _provider_logo(p["key"], logo_box, dimmed=bool(p.get("error")))
                    if logo is not None:
                        canvas.alpha_composite(logo, (col_cx - logo_box // 2, ring_cy - logo_box // 2))
                    else:
                        fallback = fit_text_gdi(p["label"], f_sub, ring_d - px(28))
                        text_ops.append((col_cx - f_sub.measure(fallback) // 2, ring_cy - f_sub.height // 2,
                                         fallback, f_sub, SECONDARY if p.get("error") else PRIMARY))
                    ly = times_y
                    if p.get("error"):      # why there are no numbers, in place of them
                        why = fit_text_gdi(p["error"], f_sub, max_col)
                        text_ops.append((col_cx - f_sub.measure(why) // 2, ly, why, f_sub, SECONDARY))
                        continue
                    for tag, rem, rst, is_outer in (
                        ("5h", p.get("rem_5h"), p.get("resets_5h_at"), False),
                        ("7d", p.get("rem_7d"), p.get("resets_7d_at"), True),
                    ):
                        dot_col = _ring_color(rem, is_outer)
                        pct_str = "—" if rem is None else f"{'~' if p.get('est') else ''}{rem:.0f}%"
                        r_str = (_fmt_ring_reset if self._time_left else _fmt_ring_clock)(rst)
                        tail = f" · {r_str}" if r_str else ""
                        tag_s = f"{tag} "
                        w_dot = px(10)
                        w_tag = f_sub.measure(tag_s)
                        w_pct = f_btn.measure(pct_str)
                        tail = fit_text_gdi(tail, f_sub, max(0, max_col - w_dot - w_tag - w_pct)) if tail else ""
                        w_tail = f_sub.measure(tail) if tail else 0
                        total_w = w_dot + w_tag + w_pct + w_tail
                        sx = col_cx - total_w // 2
                        _draw_dot(canvas, sx + px(3), ly + f_sub.height // 2, max(2, px(3)), dot_col)
                        tx = sx + w_dot
                        text_ops.append((tx, ly, tag_s, f_sub, SECONDARY))
                        tx += w_tag
                        text_ops.append((tx, ly, pct_str, f_btn, PRIMARY if rem is not None else SECONDARY))
                        if tail:
                            text_ops.append((tx + w_pct, ly, tail, f_sub, SECONDARY))
                        ly += f_sub.height + px(4)
                draw = ImageDraw.Draw(canvas)
            elif kind == "media":
                _, oy, title, who, control = op
                now = self.player.now
                # Both lines are one button, which goes to the window it plays in
                key = ("btn", len(self._btn_hits))
                box = (bx_start - px(8), pad + oy - px(5), min(cx0 - px(6), body_right - px(88)),
                       pad + oy + f_header.height + px(4) + f_bullet.height + px(5))
                self._btn_hits.append((*box, lambda control=control: control("show")))
                over = self._hover_key == key
                if over:
                    draw_glass_pill(canvas, box[0], box[1], box[2] - box[0], box[3] - box[1], px(10),
                                    fill=(255, 255, 255, 42 if key == self._pressed else 24), border=(255, 255, 255, 34))
                draw_icon(canvas, "open", bx_start + f_bullet.measure(who) + px(13),
                          pad + oy + f_header.height + px(4) + f_bullet.height // 2, px(13),
                          color=(255, 255, 255, 255 if over else 165))
                text_ops += [(bx_start, pad + oy, title, f_header, PRIMARY),
                             (bx_start, pad + oy + f_header.height + px(4), who, f_bullet, SECONDARY)]
                if now.can_seek:        # says the wheel works, then how far it went
                    went = self.player.scrolled
                    hint, bright = (f"{went:+g}s".replace("-", "−"), 255) if went else (f"Scroll ±{SCROLL_S}s", 150)
                    f = gdi_font("semibold" if went else "regular", px(CAPTION_SIZE))
                    hx, hy = body_right - f.measure(hint), pad + oy + f_header.height + px(4) + f_bullet.height // 2
                    draw_icon(canvas, "wheel", hx - px(10), hy, px(13), color=(255, 255, 255, bright))
                    text_ops.append((hx, hy - f.height // 2, hint, f, (255, 255, 255, bright)))
                top = pad + oy + f_header.height + px(4) + f_bullet.height + px(14)
                text_ops += self._draw_media(canvas, ox, body_right, top, control)
                btn_global_idx = len(self._btn_hits)
                draw = ImageDraw.Draw(canvas)
            elif kind == "check":
                _, oy, bh, i = op
                size = px(18)
                x0, y0 = ox + (px(BADGE_SIZE) - size) // 2, pad + oy + (bh - size) // 2
                hov = self._hover_key == ("btn", btn_global_idx)
                on = i in self._checked
                draw_glass_pill(canvas, x0, y0, size, size, px(6),
                                fill=(10, 132, 255, 235) if on else (255, 255, 255, 56 if hov else 22),
                                border=(150, 205, 255, 255) if on else (255, 255, 255, 170 if hov else 100))
                if on:
                    draw_icon(canvas, "check", x0 + size // 2, y0 + size // 2, px(11))
                draw = ImageDraw.Draw(canvas)
                self._btn_hits.append((ox - px(6), pad + oy, bx_start - px(4), pad + oy + bh,
                                       lambda i=i: self._tick_option(
                                           i, ctypes.windll.user32.GetAsyncKeyState(0x10) & 0x8000)))
                btn_global_idx += 1
            elif kind == "buttons":
                _, oy, btn_infos, bh, style = op
                for bx_rel, bw, bh, prefix, label, fn in btn_infos:
                    bx0 = bx_start + bx_rel
                    by0 = pad + oy
                    if isinstance(label, Image.Image):
                        canvas.alpha_composite(self._thumb(label, bw, bh), (bx0, by0))
                        hov = self._hover_key == ("btn", btn_global_idx)
                        down = hov and self._pressed == self._hover_key
                        draw_glass_pill(canvas, bx0, by0, bw, bh, px(10), top_sheen=(255, 255, 255, 0),
                                        fill=(255, 255, 255, 70 if down else 36 if hov else 0),
                                        border=(255, 255, 255, 230 if hov else 90))
                        draw = ImageDraw.Draw(canvas)
                        self._btn_hits.append((bx0, by0, bx0 + bw, by0 + bh, fn))
                        btn_global_idx += 1
                        continue
                    is_primary = prefix is None and label in ("Open", "Add anyway", "Copy")
                    hov = self._hover_key == ("btn", btn_global_idx)
                    down = hov and self._pressed == self._hover_key
                    if is_primary:
                        fill = (255, 255, 255, 190 if down else 250 if hov else 230)
                        bdr = (255, 255, 255, 255)
                        tcol = (14, 16, 24, 255)
                    elif style == "chosen" or isinstance(label, Main):
                        fill = (10, 132, 255, 255 if down else 245 if hov else 220)
                        bdr = (150, 205, 255, 255)
                        tcol = (255, 255, 255, 255)
                    elif style == "all":
                        fill = (10, 132, 255, 160 if down else 125 if hov else 85)
                        bdr = (120, 190, 255, 220 if hov else 170)
                        tcol = (255, 255, 255, 255)
                    else:
                        if style == "on":
                            fill = (255, 255, 255, 100 if down else 84 if hov else 66)
                        else:
                            fill = (255, 255, 255, 82 if down else 50 if hov else 28)
                        bdr = (255, 255, 255, 120 if style == "on" else 88 if hov else 52)
                        tcol = (255, 255, 255, 248)
                    draw_glass_pill(canvas, bx0, by0, bw, bh, bh // 2,
                                    fill=fill, border=bdr, top_sheen=(255, 255, 255, 92 if not is_primary else 0))
                    draw = ImageDraw.Draw(canvas)
                    if prefix is not None:
                        tx = bx0 + px(14)
                        text_ops.append((tx, by0 + (bh - f_sub.height) // 2, prefix, f_sub, SECONDARY))
                        tx += f_sub.measure(prefix)
                    else:
                        tx = bx0 + (bw - f_btn.measure(label)) // 2
                    text_ops.append((tx, by0 + (bh - f_btn.height) // 2,
                                     label, f_btn, tcol))
                    self._btn_hits.append((bx0, by0, bx0 + bw, by0 + bh, fn))
                    btn_global_idx += 1

        img = render_gdi_texts(canvas, text_ops)
        if self._hover_key in tips:     # over the text, so drawn after it
            name, (x0, _, x1, y1) = tips[self._hover_key]
            w, h = f_footer.measure(name) + px(16), f_footer.height + px(8)
            x, y = min((x0 + x1 - w) // 2, pad + card_w - px(6) - w), y1 + px(5)
            draw_glass_pill(img, x, y, w, h, h // 2, fill=(22, 24, 34, 248), border=(255, 255, 255, 60))
            img = render_gdi_texts(img, [(x + px(8), y + px(4), name, f_footer, PRIMARY)])
        if self._hover_key == ("seek",) and self._seek_hit:     # the time a click would go to
            name = self.player.clock(self._seek_to())
            w, h = f_footer.measure(name) + px(16), f_footer.height + px(8)
            x, y = self._seek_x - w // 2, self._seek_hit[1] - h
            draw_glass_pill(img, x, y, w, h, h // 2, fill=(22, 24, 34, 248), border=(255, 255, 255, 60))
            img = render_gdi_texts(img, [(x + px(8), y + px(4), name, f_footer, PRIMARY)])
        return img

    def _draw_media(self, canvas, left, right, y, control):
        """The timeline, the buttons under it and, in a browser, the speed. Returns the text to draw."""
        px, now, texts = self.px, self.player.now, []
        fnt = gdi_font("regular", px(CAPTION_SIZE))
        mid = y + px(8)
        bar0, bar1 = left, right
        if now.length:
            end = self.player.clock(now.length)
            wide = steady_width(end, fnt)       # the time so far is never wider, so the bar stays still
            at = self.player.clock(now.where())
            ty = mid - fnt.height // 2
            texts += steady_ops(left + wide - steady_width(at, fnt), ty, at, fnt, SECONDARY)
            texts += steady_ops(right - wide, ty, end, fnt, SECONDARY)
            bar0, bar1 = left + wide + px(10), right - wide - px(10)
        hov = self._hover_key == ("seek",) and now.can_seek
        tall = px(6 if hov else 4)
        draw_glass_pill(canvas, bar0, mid - tall // 2, bar1 - bar0, tall, tall // 2, fill=(255, 255, 255, 52))
        if now.length:
            done = round((bar1 - bar0) * now.where() / now.length)
            draw_glass_pill(canvas, bar0, mid - tall // 2, max(tall, done), tall, tall // 2, fill=(255, 255, 255, 235))
            if hov:
                knob = px(12)
                x = self._seek_x if self._pressed == ("seek",) else bar0 + done
                draw_glass_pill(canvas, x - knob // 2, mid - knob // 2, knob, knob, knob // 2, fill=(255, 255, 255, 255))
        if now.can_seek:
            self._seek_hit = (bar0 - px(4), mid - px(9), bar1 + px(4), mid + px(9), bar0, bar1)

        def state(fn, x, top, w, h):
            """(mouse over it, held down) for a button, which can be clicked from now on."""
            key = ("btn", len(self._btn_hits))
            self._btn_hits.append((x, top, x + w, top + h, fn))
            return self._hover_key == key, self._hover_key == key == self._pressed

        def strip(x, top, w, h, cells):
            """A pill of side-by-side buttons: (icon or "", text, what a click does or None if it can't, chosen)."""
            draw_glass_pill(canvas, x, top, w, h, h // 2, fill=(255, 255, 255, 22), border=(255, 255, 255, 46),
                            top_sheen=(255, 255, 255, 80))
            for i, (icon, text, fn, chosen) in enumerate(cells):
                x0, x1 = x + w * i // len(cells), x + w * (i + 1) // len(cells)
                over = down = False
                if fn:
                    over, down = state(fn, x0, top, x1 - x0 - 1, h)
                if over or chosen:
                    draw_glass_pill(canvas, x0 + px(2), top + px(2), x1 - x0 - px(4), h - px(4), h // 2,
                                    fill=(255, 255, 255, 96 if down else 72 if chosen else 44))
                color = (255, 255, 255, 80 if not fn else 255 if over or chosen else 215)
                mx, my = (x0 + x1) // 2, top + h // 2
                if icon:
                    draw_icon(canvas, icon, mx, my - (px(1) if text else 0), px(25 if text else 14), color=color)
                if text:        # in the icon's ring if there is one
                    f = gdi_font("semibold", px(10 if icon else CAPTION_SIZE))
                    texts.append((mx - f.measure(text) // 2, my - f.height // 2 + (px(1) if icon else 0), text, f, color))

        # Two columns. Each skip is right above its opposite, for when you go too far
        big, small, high = px(48), px(34), px(32)
        wide = big + 2 * (small + px(8))
        x2, top = left + wide + px(16), y + px(16 + 14)
        cx, cy = left + wide // 2, top + high + px(3)
        for icon, sign, row in (("ahead", 1, top), ("back", -1, top + high + px(6))):
            strip(x2, row, right - x2, high, [
                (icon, str(n), (lambda n=n * sign: control("skip", n)) if now.can_seek else None, False)
                for n in (5, 10, 30)])
        if getattr(self.player, "can_speed", self.player.browser):
            speed, row = self.player.speed, top + 2 * high + px(6 + 12)
            to = lambda rate: (lambda: control("speed", rate)) if speed and rate != speed else None
            lower, higher = (self.player.step(by) if speed else 0 for by in (-1, 1))
            strip(left, row, wide, high, [("minus", "", to(lower), False), ("", "", None, False),
                                          ("plus", "", to(higher), False)])
            name, f = f"{speed:.4g}×" if speed else "Speed", gdi_font("semibold", px(CAPTION_SIZE + 1))
            texts.append((left + (wide - f.measure(name)) // 2, row + (high - f.height) // 2, name, f,
                          (255, 255, 255, 250 if speed else 80)))
            strip(x2, row, right - x2, high, [
                ("", f"{rate:g}×", (lambda rate=rate: control("speed", rate)) if speed else None, rate == speed)
                for rate in (0.5, 1, 1.5, 2)])
        for action, x, can in (("previous", left, now.can_previous), ("next", left + wide - small, now.can_next)):
            over = down = False
            if can:
                over, down = state(lambda action=action: control(action), x, cy - small // 2, small, small)
            if over:
                draw_glass_pill(canvas, x, cy - small // 2, small, small, small // 2,
                                fill=(255, 255, 255, 76 if down else 44))
            draw_icon(canvas, action, x + small // 2, cy, px(18),
                      color=(255, 255, 255, 80 if not can else 255 if over else 225))
        action = "pause" if now.playing else "play"
        over, down = state(lambda: control(action), cx - big // 2, cy - big // 2, big, big)
        draw_glass_pill(canvas, cx - big // 2, cy - big // 2, big, big, big // 2,
                        fill=(255, 255, 255, 190 if down else 255 if over else 232), border=(255, 255, 255, 255))
        draw_icon(canvas, action, cx, cy, px(24), color=(14, 16, 24, 255))
        return texts

    def _seek_to(self):
        """The time under the mouse on the timeline."""
        *_, bar0, bar1 = self._seek_hit
        return self.player.now.length * max(0, min(1, (self._seek_x - bar0) / (bar1 - bar0)))

    def _hit_at(self, x, y):
        for name, box in (("close", self._close_hit), ("pin", self._pin_hit)):
            if box and box[0] <= x <= box[2] and box[1] <= y <= box[3]:
                return (name,)
        for i, box in self._tool_hits:
            if box[0] <= x <= box[2] and box[1] <= y <= box[3]:
                return ("tool", i)
        if self._seek_hit and self._seek_hit[0] <= x <= self._seek_hit[2] and self._seek_hit[1] <= y <= self._seek_hit[3]:
            return ("seek",)
        for i, (x0, y0, x1, y1, _) in enumerate(self._btn_hits):
            if x0 <= x <= x1 and y0 <= y <= y1:
                return ("btn", i)
        return None

    def _redraw(self, blend_ms=0):
        if self.shown and self._items:
            img = self._measure_and_render(backdrop=self._live.blurred)
            if blend_ms:
                self.lw.blend_to(img, blend_ms)
            else:
                self.lw.present(img, self._pos[0] - self.pad, self._pos[1] - self.pad, show=False)

    def _flip_times(self, x, y):
        """Usage rings show how long is left while the mouse is on their times. True if that just changed."""
        box, before = self._times_hit, self._time_left
        self._time_left = bool(box and self.held_open and box[0] <= x <= box[2] and box[1] <= y <= box[3])
        return self._time_left != before

    def _on_motion(self, event):
        w, h = self._card_size
        self.hover = 0 <= event.x - self.pad < w and 0 <= event.y - self.pad < h
        key = self._hit_at(event.x, event.y)
        if key == ("seek",):
            self._seek_x = max(self._seek_hit[4], min(self._seek_hit[5], event.x))
            if key == self._hover_key:      # its time follows the mouse
                self._redraw()
        flipped = self._flip_times(event.x, event.y)
        if key != self._hover_key:
            self.root.configure(cursor="hand2" if key else "")
            self._hover_key = key
            flipped = True
        if flipped:
            self._redraw(HOVER_MS)

    def _on_leave(self, _event):
        self.hover = False
        flipped, self._time_left = self._time_left, False
        if self._hover_key is not None:
            self._hover_key = None
            self.root.configure(cursor="")
            flipped = True
        if flipped:
            self._redraw(HOVER_MS)

    def _on_press(self, event):
        self._pressed = self._hit_at(event.x, event.y)
        if self._pressed:
            self._hover_key = self._pressed
            self._redraw()

    def _on_click(self, event):
        key = self._hit_at(event.x, event.y)
        pressed, self._pressed = self._pressed, None
        if pressed:
            self._redraw(HOVER_MS)
        if key != pressed or not self.shown:
            return
        if self._track:     # a click on the scrollbar, above or below its thumb
            x0, y0, x1, y1, middle = self._track
            if x0 <= event.x <= x1 and y0 <= event.y <= y1:
                self.scroll(-self._page if event.y < middle else self._page)
                return
        if key == ("close",):
            self.close(why="×")
        elif key == ("pin",):
            self.on_pin(self)
        elif key == ("seek",):
            self._seek_x = event.x
            control = next(item[1] for item in self._items if item[0] == "media")
            control("go_to", self._seek_to())
        elif key and key[0] == "tool":
            self._tools[key[1]][2]()
        elif key and key[0] == "btn":
            fn = self._btn_hits[key[1]][4]
            fn()

    def _locate(self):
        """Where the card goes at its current size: its spot, else the bottom-right corner."""
        w, h = self._card_size
        if self.arrange and not self.spot:
            self.aside, self.lift = self.arrange(self)
        x = self.root.winfo_screenwidth() - w - self.px(MARGIN) - self.aside
        y = self.root.winfo_screenheight() - h - self.px(48 + MARGIN) - self.lift
        if self.spot:
            x, y = self.spot[0] - w // 2, self.spot[1]
        self._place = (w, h, x, y)

    def show(self, build, close_after=None, icon=None, from_size=None, strip=None, pill=None, glide_from=None,
             quick=False, sheet=None):
        """Show the card. Return what the bar should do with its results: fold them into this rectangle, go AT_ONCE
        because the card takes them over, or None to fade. sheet is (their picture, how far below the bar's top).
        glide_from is where it moves here from: a card that is up, or a (centre x, top) spot."""
        if self.shown and self._icon == "busy":
            from_size = self._card_size
        self._live.stop()
        self._items, self._tools, self.player = [], [], None
        self._track = None
        self._has_list = False
        self._icon = icon
        self._time_left = False
        self._hover_key = self._pressed = None
        self._checked, self._anchor = set(), None
        build()

        # First pass to get dimensions
        self._measure_and_render(measure_only=True)
        self._locate()
        w, h = self._card_size
        if strip is not None and w <= strip.width and h <= strip.height:
            # A card replacing the bar shares its top edge and horizontal centre.
            left = strip.width // 2 - w // 2
            self._live.blurred = strip.crop((left, 0, left + w, h))
        else:
            self._live.grab()
        img = self._measure_and_render(backdrop=self._live.blurred)

        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer = None
        self._quick = quick
        if self.pinned:         # it opens pinned
            self._live.EVERY_MS = PINNED_EVERY_MS
        self._still = _cursor()

        def start_timer():
            if self.timer or self.pinned or not close_after:
                return
            self._ticked = time.perf_counter()
            self.deadline = self._ticked + close_after
            self.timer = self.root.after(max(1, min(500, round(close_after * 1000))), self._tick)

        bar = glide = fold_to = None
        if pill and strip is not None:
            source, pad = pill
            pw, ph = source.width - 2 * pad, source.height - 2 * pad
            margin = self.pad - pad
            # Match the card's larger shadow margin without scaling the search bar.
            box = (-margin, -margin, source.width + margin, source.height + margin)
            ready = not quick and icon != "busy"
            if pw > w and (ph == h or h > ph and ready):
                clear, _ = glass_surface(pw, ph, ph // 2, backdrop=strip, pad=pad)
                source, clear = source.crop(box), clear.crop(box)
                if ph == h:         # a loading card, or one line of text
                    bar = source, lambda t: _collapse_frame(source, clear, img, t)
                    fold_to = self._place[2] - self.pad, self._place[3] - self.pad, *img.size
                else:
                    radius = self.px(PANEL_RADIUS)
                    empty, _ = glass_surface(w, h, radius, backdrop=self._live.blurred, pad=self.pad)
                    if sheet and sheet[0].width == source.width:
                        size = pw, sheet[0].height - 2 * SHADOW_PAD
                        sheet = sheet[0], glass_surface(*size, radius, backdrop=strip, bg_offset=(0, sheet[1]))[0], sheet[1]
                    else:
                        sheet = None
                    bar = _grow_frames(source, clear, img, empty, strip, self._live.blurred, radius, sheet)
                    fold_to = AT_ONCE

        if not bar:
            if isinstance(glide_from, Card):
                glide = (glide_from.lw.last_img, *glide_from.lw.rect[:2], GLIDE_MS)
            elif glide_from:
                glide = (img, glide_from[0] - img.width // 2, glide_from[1] - self.pad, GLIDE_MS)
        self._present(img, None if glide else from_size, bar=bar, glide=glide,
                      on_presented=start_timer if quick else None)
        if not quick:
            start_timer()
        return fold_to

    def update(self, build, glide=False):
        """Change what is on a card that is up. With glide it reshapes into it, staying in its corner."""
        old, before = (self.lw.last_img, *self.lw.rect[:2]), self._place
        self._items, self._tools, self._has_list, self.player = [], [], False, None
        if glide:
            self._hover_key = self._pressed = None
        build()
        self._measure_and_render(measure_only=True)
        self._locate()
        if self._place != before:
            self._live.grab()
        img = self._measure_and_render(backdrop=self._live.blurred)
        self._pos = self._place[2:]
        if glide:
            self._present(img, None, glide=(*old, RESHAPE_MS))
        elif self.lw.animating() and self._place == before and not self.lw._blending:     # a blend ends on the old one
            self.lw.last_img = img      # the move under way ends on it
        else:
            self._redraw()

    def change(self, build, icon, close_after):
        """Show something else on a card that is up, where it is. Its time to close starts again."""
        before, self._icon, self._close_after = self._card_size, icon, close_after
        self._thumbs = {}
        self.update(build)
        if self._card_size != before:
            self._hover_key = self._pressed = None
        if self.timer:
            self.deadline = time.perf_counter() + (close_after or 0)

    def _thumb(self, img, w, h):
        key = id(img), w, h
        if key not in self._thumbs:
            small = ImageOps.fit(img, (w, h), Image.LANCZOS).convert("RGBA")
            mask = Image.new("L", (w * 4, h * 4))
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, w * 4 - 1, h * 4 - 1), self.px(10) * 4, fill=255)
            small.putalpha(mask.resize((w, h), Image.BOX))
            self._thumbs[key] = small
        return self._thumbs[key]

    def dock(self):
        """Move a card that took the bar's place to the corner. Its close timer carries on."""
        old = (self.lw.last_img, *self.lw.rect[:2])
        self.spot = None
        self._locate()
        self._live.grab()
        self._present(self._measure_and_render(backdrop=self._live.blurred), glide=(*old, GLIDE_MS))

    def _present(self, img, from_size=None, bar=None, glide=None, on_presented=None):
        self._pos = x, y = self._place[2:]
        rise = self.px(12) if not (self.spot or self.shown or glide) and from_size is None else 0
        self.shown = True
        self.lw.present(img, x - self.pad, y - self.pad, rise=rise, from_size=from_size,
                        anchor_bottom=not self.spot, from_bar=bar, morph=glide, on_presented=on_presented)
        if not self._quick:  # a capture on the Tk thread can delay a short timeout
            self._live.start()

    def _tick(self):
        self.timer = None
        now = time.perf_counter()
        if self.held_open and not self._quick:
            self.deadline = max(self.deadline, now + LINGER_S)
            self.hovered += max(0, now - self._ticked)
        self._ticked = now
        if now >= self.deadline:
            self.close(fade=not self._quick, why="timeout")
        else:
            left = int((self.deadline - now) * 1000) + 1
            self.timer = self.root.after(max(1, min(500, left)), self._tick)
