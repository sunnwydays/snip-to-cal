"""Dims the screen so you can drag a box around something. A click takes the whole window, and Esc or a right click cancels."""
import ctypes
import threading
import time
import tkinter as tk

import win32api
import win32con
import win32gui

import windows
from glass import CAPTION_SIZE, DIM, Card, hwnd_of
from pointing import _between

GIVE_UP_S = 60
SHADE = 0.4                 # how dark the rest gets
KEY = "#010203"             # what's painted in this colour is a hole
EDGES = ("#ffffff", 6), ("#0a6eff", 2)      # white on both sides of the blue, to stand out on anything

_asked = 0      # goes up each time, so asking again ends the one before
_up = None      # the one on the screen


def pick(root, keep_esc, title, line="Click for the whole window  ·  Esc to cancel"):
    """(left, top, right, bottom) in real pixels, very small for a click, or None if you changed your mind.
    Call it from a request's thread. keep_esc is bar.py's."""
    global _asked
    _asked = mine = _asked + 1
    stop, esc, done, box = threading.Event(), threading.Event(), threading.Event(), []
    threading.Thread(target=keep_esc, args=(stop, esc), daemon=True).start()
    end = time.time() + GIVE_UP_S
    _esc_pressed()      # forget one from before

    def given_up():
        return esc.is_set() or _esc_pressed() or mine != _asked or time.time() > end

    def finish(chosen):
        box.append(chosen)
        done.set()

    root.after(0, lambda: _Shades(root, given_up, finish).show(title, line))
    try:
        done.wait(GIVE_UP_S + 5)
    finally:
        stop.set()
    _let_draw()
    return box[0] if box else None


def cancel():
    """Take it off the screen, as you're doing something else now. Main thread only."""
    if _up:
        _up.end(None)
        _let_draw()


def _let_draw():
    """Wait until the screen has been drawn without it."""
    for _ in range(3):
        ctypes.windll.dwmapi.DwmFlush()


def _esc_pressed():
    """Since the last time this was asked. keep_esc hears nothing if another app has Esc for itself."""
    return win32api.GetAsyncKeyState(win32con.VK_ESCAPE) & 1


@windows._true_pixels()
def _mouse():
    return win32api.GetCursorPos()


def _screens():
    """[(as this process sees it, in real pixels)] of every screen. They differ on one with other scaling."""
    return [(win32api.GetMonitorInfo(m)["Monitor"], windows.true_screen(m)) for m, *_ in win32api.EnumDisplayMonitors()]


def _within(point, box):
    return box[0] <= point[0] < box[2] and box[1] <= point[1] < box[3]


def _add_style(hwnd, style):
    win32gui.SetWindowLong(hwnd, win32con.GWL_EXSTYLE, win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE) | style)


class _Shades:
    """One shade on each screen. The box you drag is a hole in it. Main thread only."""

    def __init__(self, root, given_up, finish):
        self.root, self.given_up, self.finish = root, given_up, finish
        self.covers, self.card, self.over = [], None, False     # covers: (window, how dark)
        self.start = self.on = None     # where the drag began, and its screen

    def show(self, title, line):
        global _up
        cancel()
        _up = self
        try:
            screens = _screens()
            self._cover_all(screens)
            here = next((ours for ours, true in screens if _within(_mouse(), true)), screens[0][0])
            self.root.after(20, self._reveal, here, title, line)
        except Exception:
            self.end(None)      # never leave the screen covered
            raise

    def _cover_all(self, screens):
        for ours, true in screens:
            dark, lines = self._cover(ours, "black", alpha=SHADE), self._cover(ours, KEY, through=True)
            dark.configure(cursor="crosshair")
            hole = dark.create_rectangle(-9, -9, -9, -9, fill=KEY, outline="")
            rims = [lines.create_rectangle(-9, -9, -9, -9, outline=colour, width=width) for colour, width in EDGES]
            screen = {"ours": ours, "true": true, "dark": dark, "lines": lines, "hole": hole, "rims": rims}
            dark.bind("<Button-1>", lambda e, s=screen: self._press(e, s))
            dark.bind("<B1-Motion>", lambda _: self._drag())
            dark.bind("<ButtonRelease-1>", self._release)
            dark.bind("<Button-3>", lambda _: self.end(None))

    def _reveal(self, here, title, line):
        """They are painted by now, so none shows as a black screen first."""
        if self.over:
            return
        try:
            for win, alpha in self.covers:
                win.attributes("-alpha", alpha)
            self.card = card = Card(self.root, ((here[0] + here[2]) // 2, here[1]))
            card.spot = card.spot[0], card.spot[1] + card.px(48)

            def build():
                card.label(title, bold=True)
                card.label(line, fg=DIM, size=CAPTION_SIZE)
            card.show(build, icon="watch")
            _add_style(card.lw.hwnd, win32con.WS_EX_TRANSPARENT)       # you can start a box right through it
            card.lw.lift()
            self._watch()
        except Exception:
            self.end(None)
            raise

    def _cover(self, screen, colour, alpha=1, through=False):
        """A canvas over a whole screen, which never takes focus."""
        x0, y0, x1, y1 = screen
        win = tk.Toplevel(self.root)
        self.covers.append((win, alpha))
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True, "-transparentcolor", KEY, "-alpha", 0)
        canvas = tk.Canvas(win, bg=colour, highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        win.geometry(f"{x1 - x0}x{y1 - y0}+{x0}+{y0}")      # "+-1920" on a screen to the left: "-1920" is from the right
        win.update_idletasks()
        _add_style(hwnd_of(win), win32con.WS_EX_NOACTIVATE | win32con.WS_EX_TOOLWINDOW | (win32con.WS_EX_TRANSPARENT if through else 0))
        win.deiconify()
        return canvas

    def _watch(self):
        if not self.over:
            if self.given_up():
                self.end(None)
            else:
                self.root.after(30, self._watch)

    def _point(self, event):
        """Where the mouse was then, in real pixels. By now it can be somewhere else."""
        x, y = event.x_root, event.y_root
        return _between((x, y, x, y), self.on["ours"], self.on["true"])[:2]

    def _press(self, event, screen):
        self.on = screen
        self.start = self._point(event)
        if self.card:
            self.card.close()
            self.card = None

    def _box(self, to):
        """From where it began, on the screen it began on."""
        (x0, y0), (x1, y1) = self.start, to
        left, top, right, bottom = self.on["true"]
        x1, y1 = max(left, min(x1, right)), max(top, min(y1, bottom))
        return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)

    def _drag(self):
        if not self.start:
            return
        s = self.on
        x0, y0, x1, y1 = _between(self._box(_mouse()), s["true"], s["ours"])
        dx, dy = s["ours"][:2]
        s["dark"].coords(s["hole"], x0 - dx, y0 - dy, x1 - dx, y1 - dy)
        for rim in s["rims"]:
            s["lines"].coords(rim, x0 - dx - 3, y0 - dy - 3, x1 - dx + 2, y1 - dy + 2)

    def _release(self, event):
        if self.start:
            self.end(self._box(self._point(event)))

    def end(self, box):
        global _up
        if self.over:
            return
        self.over = True
        if self.card:
            self.card.close(fade=False)
        for win, _ in self.covers:
            win.destroy()
        self.covers, _up = [], None
        self.finish(box)
