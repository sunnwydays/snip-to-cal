"""Looks at part of a window for watch.py: takes its picture even while it's covered, and reads what it says. All on this PC."""
import contextlib
import ctypes
import re
import time
from ctypes import wintypes

import emoji_dll  # noqa: F401  (before PIL)
import psutil
import win32api
import win32con
import win32gui
import win32process
import win32ui
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat

import pcstats
import screen
import windows
from watch_signs import tidy

TERMINALS = ("CASCADIA_HOSTING_WINDOW_CLASS", "ConsoleWindowClass", "mintty")
DIALOG = 760, 460       # a window up to this size is watched whole, with no need to draw a box
ANSWER_MS = 500         # a window that takes longer to answer is frozen, and taking its picture would wait for it
DRAWS_ITSELF_S = 0, .15, .4     # pauses between tries, as one taken while the program is drawing can come out black
BLANK_LOOKS = 10        # one flat colour for this many looks in a row is believed
ROWS = 5                # a box with up to this many lines is read line by line, which finds lone numbers

# Why there is no picture
CLOSED, MINIMIZED, FROZEN, COVERED, LOCKED, BLANK = "closed", "minimized", "frozen", "covered", "locked", "blank"

_NUMBER = re.compile(r"\d{1,3}(?:[.,]\d+)? ?%|\d+ ?/ ?\d+")
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.OpenInputDesktop.restype = wintypes.HANDLE
_user32.CloseDesktop.argtypes = [wintypes.HANDLE]
_user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
_user32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM, wintypes.UINT,
                                        wintypes.UINT, ctypes.c_void_p]


# ---------------------------------------------------------------- taking a picture


@contextlib.contextmanager
def _canvas(w, h):
    """(dc, bitmap) to draw on. Windows runs out of these if they aren't given back."""
    screen_dc = win32gui.GetDC(0)
    source = win32ui.CreateDCFromHandle(screen_dc)
    memory, bitmap = source.CreateCompatibleDC(), win32ui.CreateBitmap()
    try:
        bitmap.CreateCompatibleBitmap(source, w, h)
        before = memory.SelectObject(bitmap)
        yield source, memory, bitmap
        memory.SelectObject(before)
    finally:
        memory.DeleteDC()
        source.DeleteDC()
        win32gui.ReleaseDC(0, screen_dc)
        with contextlib.suppress(win32ui.error, win32gui.error):
            win32gui.DeleteObject(bitmap.GetHandle())


def _image(bitmap, w, h):
    return Image.frombuffer("RGB", (w, h), bitmap.GetBitmapBits(True), "raw", "BGRX", 0, 1).copy()


def of_window(hwnd, box):
    """A box of the window as it draws itself, even covered or off the screen. None if it won't. Real pixels only."""
    x0, y0, x1, y1 = win32gui.GetWindowRect(hwnd)
    left, top, w, h = box[0], box[1], box[2] - box[0], box[3] - box[1]
    if x1 - x0 < 1 or y1 - y0 < 1:
        return None
    with _canvas(x1 - x0, y1 - y0) as (_, whole, _):
        drew = _user32.PrintWindow(hwnd, whole.GetSafeHdc(), 2)
        with contextlib.suppress(win32gui.error):
            # Drawing itself can use up a message the program was about to fetch, and some (Tk ones) then wait for
            # another and stand still until it comes. An empty one gets them going.
            win32gui.PostMessage(hwnd, win32con.WM_NULL, 0, 0)
        if not drew:
            return None
        with _canvas(w, h) as (_, part, bitmap):      # copying only the box out is several times faster
            part.BitBlt((0, 0), (w, h), whole, (left, top), win32con.SRCCOPY)
            return _image(bitmap, w, h)


def of_screen(box):
    """What you see there now. Real pixels only."""
    x0, y0, x1, y1 = box
    with _canvas(x1 - x0, y1 - y0) as (source, memory, bitmap):
        memory.BitBlt((0, 0), (x1 - x0, y1 - y0), source, (x0, y0), win32con.SRCCOPY)
        return _image(bitmap, x1 - x0, y1 - y0)


# ---------------------------------------------------------------- can it be seen


def _answers(hwnd):
    result = ctypes.c_size_t()
    ctypes.set_last_error(0)        # it isn't always set when time runs out
    return bool(_user32.SendMessageTimeoutW(hwnd, win32con.WM_NULL, 0, 0, win32con.SMTO_ABORTIFHUNG, ANSWER_MS, ctypes.byref(result))
                or ctypes.get_last_error() == 5)        # an app run as administrator doesn't take messages from us


def locked():
    """The PC is locked, or an admin prompt is up."""
    desktop = _user32.OpenInputDesktop(0, False, 0x100)
    if desktop:
        _user32.CloseDesktop(desktop)
    return not desktop


def _cloaked(hwnd):
    value = ctypes.c_int(0)
    ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(value), 4)
    return bool(value.value)


def _solid(hwnd):
    """You can't see through it."""
    style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
    if style & win32con.WS_EX_TRANSPARENT:
        return False
    if style & win32con.WS_EX_LAYERED:
        with contextlib.suppress(win32gui.error):
            _, alpha, flags = win32gui.GetLayeredWindowAttributes(hwnd)
            return flags == win32con.LWA_ALPHA and alpha == 255
        return False
    return True


def _in_sight(hwnd, box, through_glass=True):
    """The parts of a box on the screen that no window above this one is over. A see-through window counts only
    if through_glass is off."""
    if _cloaked(hwnd):      # on another desktop
        return []
    above = []

    def add(other, _):
        if other == hwnd:
            return False
        if win32gui.IsWindowVisible(other) and not win32gui.IsIconic(other) and not _cloaked(other) \
                and (_solid(other) or not through_glass):
            above.append(windows.seen_rect(other))
        return True
    with contextlib.suppress(win32gui.error):       # raised when stopped early
        win32gui.EnumWindows(add, None)
    left = [box]
    for x0, y0, x1, y1 in filter(None, above):
        pieces = []
        for a0, b0, a1, b1 in left:
            i0, j0, i1, j1 = max(a0, x0), max(b0, y0), min(a1, x1), min(b1, y1)
            if i0 >= i1 or j0 >= j1:
                pieces.append((a0, b0, a1, b1))
                continue
            pieces += [p for p in ((a0, b0, a1, j0), (a0, j1, a1, b1), (a0, j0, i0, j1), (i1, j0, a1, j1))
                       if p[0] < p[2] and p[1] < p[3]]
        left = pieces
    return left


def _sleeps_when_covered(hwnd, at):
    """Browsers, and apps built on one, don't draw while none of the window can be seen, so its picture is an old one.
    An app can turn that off, as VS Code does, and then it's on the command lines of its processes."""
    inner = win32gui.WindowFromPoint(at)
    names = [win32gui.GetClassName(hwnd)]
    while inner and inner != hwnd:
        names.append(win32gui.GetClassName(inner))
        inner = win32gui.GetParent(inner)
    if "MozillaWindowClass" in names:
        return True
    if not any(name.startswith("Chrome_") for name in names):
        return False
    with contextlib.suppress(psutil.Error, OSError):
        app = psutil.Process(win32process.GetWindowThreadProcessId(hwnd)[1])
        for process in (app, *app.children(recursive=True)):
            with contextlib.suppress(psutil.Error, OSError):
                if any("CalculateNativeWinOcclusion" in part for part in process.cmdline() if "disable-features" in part):
                    return False
    return True


# ---------------------------------------------------------------- a box in a window


class Spot:
    """A box in a window, or all of it. look() can take a moment, so call it on a thread of its own."""

    @windows._true_pixels()
    def __init__(self, hwnd, box=None):
        """box: on the screen, in real pixels, with nothing over it right now."""
        self.hwnd, self.pid = hwnd, win32process.GetWindowThreadProcessId(hwnd)[1]
        self.name = pcstats.program_name(self.pid, windows.program(hwnd)) or windows.title(hwnd) or "that window"
        self.whole = box is None
        x0, y0, x1, y1 = win32gui.GetWindowRect(hwnd)
        if self.whole:          # without the title bar, as the title can be read exactly
            left, top = win32gui.ClientToScreen(hwnd, (0, 0))
            _, _, w, h = win32gui.GetClientRect(hwnd)
            box = left, top, left + w, top + h
        self.size = x1 - x0, y1 - y0
        self.box = tuple(v - o for v, o in zip(box, (x0, y0, x0, y0)))
        self.drawn = False      # it has shown more than one flat colour
        self.blanks = 0
        self.sleeps = _sleeps_when_covered(hwnd, ((box[0] + box[2]) // 2, (box[1] + box[3]) // 2))
        for wait in DRAWS_ITSELF_S:
            time.sleep(wait)
            if draws := self._draws_itself(box):
                break
        self.from_screen = not draws

    def _draws_itself(self, box):
        """Some programs draw straight to the screen, and their own picture is black."""
        own = of_window(self.hwnd, self.box)
        if own and _in_sight(self.hwnd, box, through_glass=False) == [box]:
            with contextlib.suppress(win32ui.error):        # the screen can't be read for a moment, as when an admin prompt is up
                seen = of_screen(box)
                return _similar(seen, own) and _shows_something(own) >= _shows_something(seen)      # a dark app is close to black too
        return bool(own) and _shows_something(own)      # with something over it there is nothing to compare with

    @windows._true_pixels()
    def look(self):
        """(picture, "") or (None, why not). A window that changed size has moved its box along: see refit."""
        hwnd = self.hwnd
        try:
            if not win32gui.IsWindow(hwnd) or win32process.GetWindowThreadProcessId(hwnd)[1] != self.pid:
                return None, CLOSED
            if locked():
                return None, LOCKED
            if win32gui.IsIconic(hwnd) or not win32gui.IsWindowVisible(hwnd):
                return None, MINIMIZED
            if not _answers(hwnd):
                return None, FROZEN
            x0, y0, x1, y1 = win32gui.GetWindowRect(hwnd)
            if (x1 - x0, y1 - y0) != self.size:
                self._refit(x1 - x0, y1 - y0)
            box = tuple(v + o for v, o in zip(self.box, (x0, y0, x0, y0)))
            if self.sleeps and not (_display.on and _in_sight(hwnd, windows.seen_rect(hwnd))):
                return None, COVERED
            if self.from_screen:
                if _in_sight(hwnd, box, through_glass=False) != [box]:
                    return None, COVERED
                picture = of_screen(box)
            else:
                picture = of_window(hwnd, self.box)
        except (win32gui.error, win32ui.error):     # it closed just now, or an admin prompt came up
            return None, FROZEN if win32gui.IsWindow(hwnd) else CLOSED
        if not picture:
            return None, FROZEN
        if _shows_something(picture):
            self.drawn, self.blanks = True, 0
        elif self.drawn and self.blanks < BLANK_LOOKS:      # as while a window comes back from being minimized
            self.blanks += 1
            return None, BLANK
        return picture, ""

    def _refit(self, w, h):
        """The window changed size. A box keeps its distance from the nearest edges, or stretches if it was most of it."""
        def along(low, high, was, now):
            if high - low > 0.6 * was:
                return low, high + now - was
            return (low, high) if low < was - high else (low + now - was, high + now - was)
        (x0, x1), (y0, y1) = (along(self.box[i], self.box[i + 2], self.size[i], n) for i, n in ((0, w), (1, h)))
        self.box = max(0, x0), max(0, y0), max(x0 + 1, min(w, x1)), max(y0 + 1, min(h, y1))
        self.size = w, h

    def title(self):
        return win32gui.GetWindowText(self.hwnd) if self.whole else ""

    @windows._true_pixels()
    def under_mouse(self):
        """The mouse is over it, which can light up what's there."""
        with contextlib.suppress(win32gui.error, win32api.error):
            x0, y0, *_ = win32gui.GetWindowRect(self.hwnd)
            x, y = win32api.GetCursorPos()
            return self.box[0] <= x - x0 < self.box[2] and self.box[1] <= y - y0 < self.box[3]
        return False


def _shows_something(picture):
    """It isn't one flat colour."""
    low, high = picture.convert("L").getextrema()
    return high - low >= 8


def _similar(a, b):
    """Roughly the same picture. What moves in it differs a little."""
    small = [p.convert("L").resize((24, 24), Image.BOX) for p in (a, b)]
    return ImageStat.Stat(ImageChops.difference(*small)).mean[0] < 24


@windows._true_pixels()
def seen_whole(hwnd):
    """A window to watch without drawing a box: a terminal, or one as small as a dialog."""
    if win32gui.GetClassName(hwnd) in TERMINALS:
        return True
    x0, y0, x1, y1 = win32gui.GetWindowRect(hwnd)
    f = _user32.GetDpiForWindow(hwnd) / 96 or 1
    return x1 - x0 <= DIALOG[0] * f and y1 - y0 <= DIALOG[1] * f


@windows._true_pixels()
def window_at(x, y):
    """The app window at a point on the screen, looking through windows of ours. None for the desktop."""
    found = []

    def see(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and not win32gui.IsIconic(hwnd) and not _cloaked(hwnd) and _solid(hwnd) \
                and win32process.GetWindowThreadProcessId(hwnd)[1] != win32api.GetCurrentProcessId():
            x0, y0, x1, y1 = windows.seen_rect(hwnd) or (0, 0, 0, 0)
            if x0 <= x < x1 and y0 <= y < y1:
                found.append(hwnd)
                return False
        return True
    with contextlib.suppress(win32gui.error):       # raised when stopped early
        win32gui.EnumWindows(see, None)
    return found[0] if found and win32gui.GetClassName(found[0]) not in windows.SHELL_WINDOWS else None


@windows._true_pixels()
def inside(box, hwnd):
    """The part of a box that is in the window."""
    x0, y0, x1, y1 = windows.seen_rect(hwnd)
    return max(box[0], x0), max(box[1], y0), min(box[2], x1), min(box[3], y1)


@windows._true_pixels()
def on_page(box, hwnd, whole=False):
    """[left, top, width, height] of a box, or of the whole page, from the top left corner of the web page it's on.
    None if it's somewhere else."""
    pages = []

    def see(child, _):
        if win32gui.GetClassName(child) == "Chrome_RenderWidgetHostHWND" and win32gui.IsWindowVisible(child):
            pages.append(win32gui.GetWindowRect(child))
        return True
    with contextlib.suppress(win32gui.error):
        win32gui.EnumChildWindows(hwnd, see, None)
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    for x0, y0, x1, y1 in pages:
        if x0 <= x < x1 and y0 <= y < y1:
            return [0, 0, x1 - x0, y1 - y0] if whole else [box[0] - x0, box[1] - y0, box[2] - box[0], box[3] - box[1]]
    return None


# ---------------------------------------------------------------- terminals


def terminal(hwnd):
    """A function that gives the exact text you see in a terminal window. Raises if it doesn't give it.
    The thread it's used on has to be set up for UI Automation."""
    import uiautomation as auto

    def search(control, depth):
        for child in control.GetChildren():
            if child.ClassName == "TermControl" or child.ControlType == auto.ControlType.DocumentControl:
                return child
            if depth and (found := search(child, depth - 1)):
                return found
        return None
    pattern = search(auto.ControlFromHandle(hwnd), 8).GetPattern(auto.PatternId.TextPattern)

    def text():
        return "\n".join(part.GetText(-1) for part in pattern.GetVisibleRanges())
    text()
    return text


# ---------------------------------------------------------------- is the screen on


class _Display:
    """Whether the screen is on. Browsers stop drawing when it goes off. Windows says so whenever it changes."""

    def __init__(self):
        self._on, self._handle = True, None

    @property
    def on(self):
        if self._handle is None:
            self._ask()
        return self._on

    def _ask(self):
        class Setting(ctypes.Structure):
            _fields_ = [("which", ctypes.c_byte * 16), ("length", wintypes.DWORD), ("state", wintypes.DWORD)]
        kind = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG, ctypes.POINTER(Setting))

        class Subscription(ctypes.Structure):
            _fields_ = [("tell", kind), ("context", ctypes.c_void_p)]

        def tell(_context, _type, setting):
            self._on = setting.contents.state != 0      # 0 off, 1 on, 2 dimmed
            return 0
        self._handle = wintypes.HANDLE()
        self._kept = Subscription(kind(tell), None)     # Windows keeps calling it
        display = (ctypes.c_byte * 16).from_buffer_copy(bytes.fromhex("5695e66f4a70a0478f24c28d936fda47"))
        ctypes.windll.powrprof.PowerSettingRegisterNotification(display, 2, ctypes.byref(self._kept), ctypes.byref(self._handle))


_display = _Display()


# ---------------------------------------------------------------- reading


def read(picture):
    """What the picture says. Windows often misses a number on its own, like "45%", so a small box gets a few tries."""
    gray = ImageOps.grayscale(picture)
    if ImageStat.Stat(gray).median[0] < 128:
        gray = ImageOps.invert(gray)
    rows = _rows(gray)
    if not rows:
        return ""
    text = tidy(screen.read_text(picture)) if len(rows) > ROWS else "\n".join(filter(None, map(_read_row, rows)))
    # VS Code draws a hollow cursor when focus leaves the terminal. Windows reads it as a command like "Cl".
    head, sep, last = text.rpartition("\n")
    if re.search(r"\bPS [A-Z]:[^<>]*> ?\S{1,2}$", last, re.I):
        if row := _without_cursor(rows[-1]):
            clean = _ocr(row, 2)
            if clean.endswith(">"):
                return head + sep + clean
    return text


def _without_cursor(row):
    """Remove only a separate hollow rectangle at the right edge of the writing."""
    back = row.getpixel((0, 0))
    ink = row.point(lambda v: 255 if abs(v - back) > 40 else 0)
    _, top, right, bottom = ink.getbbox()
    # VS Code's scrollbar can put a narrow tick far beyond the cursor on the same row.
    columns = bytes(ink.getprojection()[0])
    x = columns.rfind(b"\0", 0, right) + 1
    if right - x <= 4:
        previous = columns.rfind(b"\1", 0, x) + 1
        if not previous or x - previous < bottom - top:
            return None
        right = previous
        x = columns.rfind(b"\0", 0, right) + 1
    box = ink.crop((x, top, right, bottom))
    box = box.crop(box.getbbox())
    w, h = box.size
    if not 5 <= w < h:
        return None
    outline = Image.new("L", box.size)
    ImageDraw.Draw(outline).rectangle((0, 0, w - 1, h - 1), outline=255)
    if not ImageChops.difference(box, outline).getbbox():
        return ImageOps.expand(row.crop((0, 0, x, row.height)), (0, 0, 10, 0), back)


def _rows(gray):
    """The picture cut into its lines of text, each with a little room around it."""
    back = int(ImageStat.Stat(gray).median[0])
    marked = ImageChops.difference(gray, Image.new("L", gray.size, back)).point(lambda v: 255 if v > 40 else 0)
    inked = [marked.crop((0, y, gray.width, y + 1)).getbbox() is not None for y in range(gray.height)]
    rows, top = [], None
    for y, ink in enumerate([*inked, False]):
        if ink and top is None:
            top = y
        elif not ink and top is not None:
            if rows and top - rows[-1][1] < 3:      # the dot of an i
                rows[-1][1] = y
            else:
                rows.append([top, y])
            top = None
    cut = []
    for top, bottom in rows:
        if bottom - top >= 5:
            left, _, right, _ = marked.crop((0, top, gray.width, bottom)).getbbox()
            cut.append(ImageOps.expand(gray.crop((left, top, right, bottom)), 10, back))
    return cut


def _read_row(row):
    text = _ocr(row, 2)
    if not _NUMBER.search(text):
        numbers = [_read_number(cell) for cell in _cells(_written(row)) if cell.width < 6 * cell.height]
        text = " ".join(filter(None, [text, *numbers]))
    return text


def _written(row):
    """Only the writing, black on white: a progress bar behind it goes."""
    ink = ImageChops.difference(row, row.filter(ImageFilter.MedianFilter(9))).point(lambda v: min(255, v * 2))
    for y in range(ink.height):         # the frame of a bar
        if ink.crop((0, y, ink.width, y + 1)).point(lambda v: 255 if v > 40 else 0).histogram()[255] > 0.6 * ink.width:
            ink.paste(0, (0, y, ink.width, y + 1))
    return ink


def _cells(ink):
    """The pieces with a wide gap between them, such as a label and the number at the other end."""
    marked = ink.point(lambda v: 255 if v > 40 else 0)
    columns = [marked.crop((x, 0, x + 1, ink.height)).getbbox() for x in range(ink.width)]
    pieces = []
    for x, column in enumerate(columns):
        if column and pieces and x - pieces[-1][1] <= ink.height * 0.5:
            pieces[-1][1] = x
        elif column:
            pieces.append([x, x])
    for left, right in pieces:
        if right - left >= 4:
            top, bottom = (f(edges) for f, edges in zip((min, max), zip(*(c[1::2] for c in columns[left:right + 1] if c))))
            yield ImageOps.expand(ImageOps.invert(ink.crop((left, top, right + 1, bottom))), 10, 255)


def _read_number(cell):
    """A number that is all there is to read. Windows finds it more often three times over, or after a word."""
    copies = Image.new("L", (cell.width * 3, cell.height), 255)
    for i in range(3):
        copies.paste(cell, (cell.width * i, 0))
    font = ImageFont.truetype("segoeui.ttf", max(10, min(40, round((cell.height - 20) * 1.3))))
    word = int(font.getlength("Progress")) + 8
    after = Image.new("L", (cell.width + word, cell.height), 255)
    after.paste(cell, (word, 0))
    ImageDraw.Draw(after).text((10, cell.height / 2), "Progress", font=font, fill=20, anchor="lm")
    for picture, scale, part in (cell, 2, 0), (copies, 1.5, 0), (after, 3, 1), (copies, 2, 0), (after, 2, 1):
        said = _ocr(picture, scale).split()
        if len(said) > part and _NUMBER.fullmatch(said[part]):
            return said[part]


def _ocr(gray, scale):
    return " ".join(tidy(screen.read_text(gray, scale)).split())
