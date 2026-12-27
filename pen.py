"""Draw on a still of your screen to show a coding agent what you mean. For small fixes: fixes.py.

The still is the picture taken when the bar opened, so a menu that has closed since is still there, and what you draw
lines up with what the agent sees. It is sent a moment after you stop drawing. A click sends it as it is, and Esc or a
right click cancels. Nothing here is saved.
"""
import threading
import time
import tkinter as tk
from dataclasses import dataclass, field

import win32api
import win32con
import win32gui

import pointing
from glass import CAPTION_SIZE, DIM, Card, hwnd_of
from PIL import Image, ImageDraw, ImageFont, ImageTk

GIVE_UP_S = 90
SEND_S = 1.5            # this long after you lift the pen. Drawing again starts it over
CLICK = 6               # pixels: a shorter line than this is a click
SHADE = 0.45            # how dark what isn't sent gets
RED, WHITE, BLUE = (255, 45, 85), (255, 255, 255), "#0a6eff"

_up = None      # the one on the screen


@dataclass
class Drawing:
    """What the agent gets: the window that was in front, or the whole screen if you drew outside it."""
    clean: Image.Image
    marked: Image.Image = None                      # the same with your marks, if there are any
    marks: list = field(default_factory=list)       # (left, top, right, bottom) of each, in its pixels
    whole: bool = False


def ask(root, keep_esc, shot):
    """A Drawing, None if you changed your mind, or False if nothing happened for GIVE_UP_S. Call it from a request's
    thread, with the bar's picture. keep_esc is bar.py's."""
    seen, ours = shot.info.get("window"), shot.info["ours"]
    screen = pointing.uncovered(shot, seen) if seen else shot
    window = _window_in(screen, seen)
    size = ours[2] - ours[0], ours[3] - ours[1]     # as this process sees it: another size if the screen is scaled
    fx, fy = screen.width / size[0], screen.height / size[1]
    bright = screen.convert("RGB")
    if bright.size != size:
        bright = bright.resize(size, Image.LANCZOS)
    dim, frame = bright, None
    if window:
        frame = tuple(round(v / f) for v, f in zip(window, (fx, fy) * 2))
        dim = Image.blend(bright, Image.new("RGB", size), SHADE)
        dim.paste(bright.crop(frame), frame[:2])

    stop, esc, done, drawn = threading.Event(), threading.Event(), threading.Event(), []
    threading.Thread(target=keep_esc, args=(stop, esc), daemon=True).start()
    end = time.monotonic() + GIVE_UP_S
    _esc_pressed()      # forget one from before

    def finish(strokes):
        drawn.append(strokes)
        done.set()

    pad = _Pad(root, ours, bright, dim, frame, lambda: esc.is_set() or _esc_pressed(), finish)
    root.after(0, pad.show)
    try:
        while not done.wait(0.1):
            if time.monotonic() > end and not pad.strokes and not pad.line:
                root.after(0, pad.end, None)
                done.wait(5)
                return False
    finally:
        stop.set()
    if drawn[0] is None:
        return None
    return drawing(screen, window, [[(x * fx, y * fy) for x, y in line] for line in drawn[0]])


def cancel():
    """Take it off the screen, as you're doing something else now. Main thread only."""
    if _up:
        _up.end(None)


def _esc_pressed():
    """Since the last time this was asked. keep_esc hears nothing if another app has Esc for itself."""
    return win32api.GetAsyncKeyState(win32con.VK_ESCAPE) & 1


def _window_in(screen, seen):
    """The window's rectangle in the picture of its screen, or None if there was none."""
    if not seen:
        return None
    sx, sy = seen["screen"][:2]
    x0, y0, x1, y1 = seen["at"]
    box = max(0, x0 - sx), max(0, y0 - sy), min(screen.width, x1 - sx), min(screen.height, y1 - sy)
    return box if box[2] - box[0] >= 20 and box[3] - box[1] >= 20 else None

# ---------------------------------------------------------------- the pictures for the agent


def _box(line):
    xs, ys = zip(*line)
    return min(xs), min(ys), max(xs), max(ys)


def _inside(line, box):
    """Whether its middle is. You can go over the edge when you circle something near it."""
    x0, y0, x1, y1 = _box(line)
    return box[0] <= (x0 + x1) / 2 < box[2] and box[1] <= (y0 + y1) / 2 < box[3]


def drawing(screen, window, lines):
    """The Drawing for lines of (x, y) in pixels of the picture of the screen."""
    whole = not window or not all(_inside(line, window) for line in lines)
    left, top, right, bottom = (0, 0, *screen.size) if whole else window
    clean = screen.convert("RGB").crop((left, top, right, bottom))
    if not lines:
        return Drawing(clean, whole=whole)
    w, h = clean.size
    lines = [[(x - left, y - top) for x, y in line] for line in lines]
    marks = []
    for x0, y0, x1, y1 in map(_box, lines):
        marks.append((max(0, round(x0)), max(0, round(y0)), min(w, round(x1)), min(h, round(y1))))
    marked, width = clean.copy(), max(4, round(min(w, h) / 220))
    for line in lines:
        _ink(marked, line, width)
    if len(lines) > 1:      # so the words about them can say which
        for n, (x0, y0, *_) in enumerate(marks, 1):
            _number(marked, n, x0, y0, width * 4)
    return Drawing(clean, marked, marks, whole)


def _ink(img, line, width):
    """Draw it in red with white on both sides, for any background. Drawn larger, then shrunk, for smooth edges."""
    pad, k = width * 2 + 2, 3
    x0, y0, x1, y1 = _box(line)
    left, top = int(x0) - pad, int(y0) - pad
    size = int(x1) + pad - left, int(y1) + pad - top
    points = [((x - left) * k, (y - top) * k) for x, y in line]
    for colour, wide in ((WHITE, width * 2), (RED, width)):
        mask = Image.new("L", (size[0] * k, size[1] * k))
        draw, r = ImageDraw.Draw(mask), wide * k / 2
        draw.line(points, fill=255, width=wide * k, joint="curve")
        for x, y in (points[0], points[-1]):
            draw.ellipse((x - r, y - r, x + r, y + r), fill=255)
        img.paste(colour, (left, top), mask.resize(size, Image.BOX))


def _number(img, n, x, y, r):
    """A numbered dot at the top left of a mark, moved so all of it shows."""
    x, y = max(r, min(img.width - r, x)), max(r, min(img.height - r, y))
    draw = ImageDraw.Draw(img)
    draw.ellipse((x - r, y - r, x + r, y + r), fill=RED, outline=WHITE, width=max(2, r // 6))
    draw.text((x, y), str(n), fill=WHITE, font=ImageFont.load_default(r * 1.3), anchor="mm")

# ---------------------------------------------------------------- what you draw on


class _Pad:
    """The still over its screen, which never takes the focus. Main thread only, except to look at strokes and line."""

    def __init__(self, root, ours, bright, dim, frame, given_up, finish):
        self.root, self.ours, self.bright, self.dim, self.frame = root, ours, bright, dim, frame
        self.given_up, self.finish = given_up, finish
        self.strokes, self.line, self.ids = [], None, ()       # line: the one being drawn, and its two on the canvas
        self.win = self.card = self.send_at = None
        self.over = False

    def show(self):
        global _up
        cancel()
        _up = self
        try:
            x0, y0, x1, y1 = self.ours
            self.win = win = tk.Toplevel(self.root)
            win.withdraw()
            win.overrideredirect(True)
            win.attributes("-topmost", True, "-alpha", 0)
            self.canvas = canvas = tk.Canvas(win, highlightthickness=0, cursor="pencil")
            canvas.pack(fill="both", expand=True)
            win.geometry(f"{x1 - x0}x{y1 - y0}+{x0}+{y0}")      # "+-1920" on a screen to the left
            win.update_idletasks()
            hwnd = hwnd_of(win)
            win32gui.SetWindowLong(hwnd, win32con.GWL_EXSTYLE, win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
                                   | win32con.WS_EX_NOACTIVATE | win32con.WS_EX_TOOLWINDOW)
            self.photo = ImageTk.PhotoImage(self.dim, master=win)
            self.back = canvas.create_image(0, 0, image=self.photo, anchor="nw")
            fx0, fy0, fx1, fy1 = self.frame or (0, 0, x1 - x0, y1 - y0)
            self.edge = canvas.create_rectangle(fx0 + 1, fy0 + 1, fx1 - 2, fy1 - 2, outline=BLUE, width=3)
            canvas.bind("<Button-1>", self._press)
            canvas.bind("<B1-Motion>", self._drag)
            canvas.bind("<ButtonRelease-1>", self._release)
            canvas.bind("<Button-3>", lambda _: self.end(None))
            win.deiconify()
            self.root.after(20, self._reveal)
        except Exception:
            self.end(None)      # never leave the screen covered
            raise

    def _reveal(self):
        """It is painted by now, so it doesn't show as a blank screen first."""
        if self.over:
            return
        try:
            self.win.attributes("-alpha", 1)
            self.card = card = Card(self.root, ((self.ours[0] + self.ours[2]) // 2, self.ours[1]))
            card.spot = card.spot[0], card.spot[1] + card.px(48)

            def build():
                card.label("Circle what you mean", bold=True)
                card.label("Sends when you stop  ·  Click to skip  ·  Esc cancels", fg=DIM, size=CAPTION_SIZE)
            card.show(build, icon="edit")
            hwnd = card.lw.hwnd     # you can start drawing right through it
            win32gui.SetWindowLong(hwnd, win32con.GWL_EXSTYLE,
                                   win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE) | win32con.WS_EX_TRANSPARENT)
            card.lw.lift()
            self._watch()
        except Exception:
            self.end(None)
            raise

    def _watch(self):
        if self.over:
            return
        if self.given_up():
            self.end(None)
        elif self.send_at and time.monotonic() >= self.send_at:
            self.end(self.strokes)
        else:
            self.root.after(30, self._watch)

    def _press(self, event):
        self.send_at, self.line = None, [(event.x, event.y)]
        if self.card:
            self.card.close()
            self.card = None
        style = {"capstyle": "round", "joinstyle": "round", "smooth": True}
        at = (event.x, event.y) * 2
        self.ids = (self.canvas.create_line(*at, fill="#ffffff", width=8, **style),
                    self.canvas.create_line(*at, fill="#%02x%02x%02x" % RED, width=4, **style))

    def _drag(self, event):
        if self.line:
            self.line.append((event.x, event.y))
            flat = [v for point in self.line for v in point]
            for i in self.ids:
                self.canvas.coords(i, *flat)

    def _release(self, event):
        if not self.line:
            return
        self._drag(event)
        line, self.line = self.line, None
        x0, y0, x1, y1 = _box(line)
        if max(x1 - x0, y1 - y0) < CLICK:
            self.end(self.strokes)
            return
        self.strokes.append(line)
        if self.frame and not _inside(line, self.frame):        # all of the screen goes now, so show that
            self.frame = None
            self.photo = ImageTk.PhotoImage(self.bright, master=self.win)
            self.canvas.itemconfigure(self.back, image=self.photo)
            self.canvas.coords(self.edge, 1, 1, self.bright.width - 2, self.bright.height - 2)
        self.send_at = time.monotonic() + SEND_S

    def end(self, strokes):
        global _up
        if self.over:
            return
        self.over = True
        if _up is self:
            _up = None
        try:
            if self.card:
                self.card.close(fade=False)
            if self.win:
                self.win.destroy()
        finally:
            self.finish(strokes)
