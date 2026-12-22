"""The look: frosted glass windows, rounded shapes, and the result card used by the bar and the calendar snip.

Windows blurs what's behind the window. Pixels painted pure black show the glass, anything lighter is added on top,
so GLASS is the background color everywhere.
"""
import ctypes
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageTk

FONTS = Path(__file__).resolve().parent / "fonts"
GLASS = "#000000"
FG, DIM, WARN, ACC, GOOD = "#ffffff", "#98989f", "#ffb340", "#0a84ff", "#30d158"
FILL, FILL_HOVER = "#2c2c30", "#404046"     # buttons and the selected row
TINT = 0xA02A2424                           # opacity, blue, green, red: how dark the glass is
TEXT, DISPLAY, BOLD = "Inter", "Inter Display", "Inter SemiBold"
ICONS = "Segoe Fluent Icons"
SEARCH, CHECK, ALERT = "\ue721", "\ue73e", "\ue783"
RADIUS = 8                                  # Windows' own corner size; the blur can't be cut any rounder
MARGIN = 16                                 # gap between a card and the screen edge


def load_fonts():
    """Make the fonts in fonts/ usable by this app only. Call before the first window."""
    for font in FONTS.glob("*.ttf"):
        ctypes.windll.gdi32.AddFontResourceExW(str(font), 0x10, 0)  # 0x10 = private to this process


def make_dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except OSError:
        pass  # already set


def hwnd_of(win):
    return ctypes.windll.user32.GetAncestor(win.winfo_id(), 2)


def scale_of(win):
    return win.winfo_fpixels("1i") / 96


def make_glass(win):
    """Borderless, always on top, rounded, with the blurred background."""
    class Accent(ctypes.Structure):
        _fields_ = [("state", ctypes.c_int), ("flags", ctypes.c_int), ("color", ctypes.c_uint), ("anim", ctypes.c_int)]

    class Attribute(ctypes.Structure):
        _fields_ = [("id", ctypes.c_int), ("data", ctypes.c_void_p), ("size", ctypes.c_size_t)]

    win.overrideredirect(True)
    win.attributes("-topmost", True)
    win.configure(bg=GLASS, highlightthickness=0)
    win.update_idletasks()
    hwnd = hwnd_of(win)
    for attribute, value in ((33, 2), (34, -2)):  # rounded corners; no border, draw_edge() makes a nicer one
        v = ctypes.c_int(value)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(v), 4)
    accent = Accent(4, 0, TINT, 0)  # 4 = acrylic blur; unlike the newer API it stays on without focus
    data = Attribute(19, ctypes.cast(ctypes.pointer(accent), ctypes.c_void_p), ctypes.sizeof(accent))
    ctypes.windll.user32.SetWindowCompositionAttribute(hwnd, ctypes.byref(data))


def fit_text(text, font, width):
    """Shorten the middle so the text fits."""
    if font.measure(text) <= width:
        return text
    keep = len(text)
    while keep > 4 and font.measure(text[:keep // 3] + "…" + text[-(keep - keep // 3):]) > width:
        keep -= 1
    return text[:keep // 3] + "…" + text[-(keep - keep // 3):]


def draw_edge(win, w, h):
    """Draw the frosted edge, brightest along the top. Call when the size changes."""
    if getattr(win, "shaped", None) == (w, h):
        return
    win.shaped = (w, h)
    r = int(RADIUS * scale_of(win))
    if not hasattr(win, "rim"):
        win.rim = tk.Canvas(win, bg=GLASS, highlightthickness=0)
        win.rim.place(x=0, y=0, relwidth=1, relheight=1)
        tk.Misc.lower(win.rim)
    win.rim.delete("all")
    k, side = 4, 0x46
    win.rim_images = []
    for top in (True, False):  # only the two rounded ends are drawn as images
        mask = Image.new("L", (w * k, (r + 1) * k), 0)
        y0 = 0 if top else -r * 4 * k
        y1 = r * 5 * k if top else (r + 1) * k - 1
        ImageDraw.Draw(mask).rounded_rectangle((0, y0, w * k - 1, y1), r * k, outline=255, width=int(1.3 * k))
        mask = mask.resize((w, r + 1), Image.LANCZOS)
        fade = Image.new("L", (1, r + 1))
        bright = 0xA8 if top else 0x5C
        for y in range(r + 1):
            t = (y if top else r - y) / r
            fade.putpixel((0, y), int(bright + (side - bright) * t))
        img = ImageTk.PhotoImage(ImageChops.multiply(mask, fade.resize(mask.size)).convert("RGB"), master=win)
        win.rim_images.append(img)
        win.rim.create_image(0, 0 if top else h, anchor="nw" if top else "sw", image=img)
    gray = f"#{side:02x}{side:02x}{side + 4:02x}"
    for x in (0, w - 1):
        win.rim.create_line(x, r + 1, x, h - r - 1, fill=gray)


def _smooth(win, w, h, draw):
    """Draw at 4x and shrink, because tkinter's own shapes have jagged edges."""
    img = Image.new("RGB", (w * 4, h * 4), GLASS)
    draw(ImageDraw.Draw(img))
    return ImageTk.PhotoImage(img.resize((w, h), Image.LANCZOS), master=win)


def rounded(win, w, h, radius, color):
    return _smooth(win, w, h, lambda d: d.rounded_rectangle((0, 0, w * 4 - 1, h * 4 - 1), radius * 4, fill=color))


class Button(tk.Canvas):
    """Rounded button."""
    def __init__(self, parent, text, command):
        s, font = scale_of(parent), tkfont.Font(parent, family=TEXT, size=9)
        w, h = font.measure(text) + int(26 * s), int(28 * s)
        super().__init__(parent, width=w, height=h, bg=GLASS, highlightthickness=0, cursor="hand2")
        self.font = font
        self.images = [rounded(self, w, h, int(8 * s), c) for c in (FILL, FILL_HOVER)]
        shape = self.create_image(0, 0, anchor="nw", image=self.images[0])
        self.create_text(w // 2, h // 2, text=text, fill=FG, font=font)
        self.bind("<Enter>", lambda e: self.itemconfigure(shape, image=self.images[1]))
        self.bind("<Leave>", lambda e: self.itemconfigure(shape, image=self.images[0]))
        self.bind("<ButtonRelease-1>", lambda e: command())


class Spinner(tk.Canvas):
    def __init__(self, parent, size):
        super().__init__(parent, width=size, height=size, bg=GLASS, highlightthickness=0)
        box, line = (8, 8, size * 4 - 9, size * 4 - 9), max(6, size // 2)
        self.frames = [_smooth(self, size, size, lambda d, a=a: d.arc(box, a, a + 270, fill=DIM, width=line))
                       for a in range(0, 360, 24)]
        self.shape = self.create_image(0, 0, anchor="nw")
        self.turn(0)

    def turn(self, i):
        self.itemconfigure(self.shape, image=self.frames[i % len(self.frames)])
        self.after(50, self.turn, i + 1)


class Card:
    """Result card, in the corner or at spot = (center x, top). With a parent it lives in that app (bar.py)
    and never takes focus."""

    def __init__(self, parent=None, spot=None):
        self.spot = spot
        make_dpi_aware()
        if not parent:
            load_fonts()
        self.root = tk.Toplevel(parent) if parent else tk.Tk()
        self.root.withdraw()
        make_glass(self.root)
        self.scale = scale_of(self.root)
        px = lambda n: int(n * self.scale)
        self.frame = tk.Frame(self.root, bg=GLASS, padx=px(16), pady=px(14))
        self.frame.pack(fill="both", padx=3, pady=3)
        self.side = tk.Frame(self.frame, bg=GLASS)
        self.body = tk.Frame(self.frame, bg=GLASS)
        self.body.pack(side="right", fill="both", expand=True)
        self.hover, self.timer, self.shown = False, None, False
        self.root.bind("<Enter>", lambda e: setattr(self, "hover", True))
        self.root.bind("<Leave>", lambda e: setattr(self, "hover", False))
        if parent:
            self._no_focus()

    def _no_focus(self):
        import win32con
        import win32gui
        hwnd = hwnd_of(self.root)
        style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        win32gui.SetWindowLong(hwnd, win32con.GWL_EXSTYLE,
                               style | win32con.WS_EX_NOACTIVATE | win32con.WS_EX_TOOLWINDOW)

    def close(self):
        if self.root.winfo_exists():
            if self.timer:
                self.root.after_cancel(self.timer)
            self.root.destroy()

    def label(self, text, fg=FG, bold=False, size=10):
        tk.Label(self.body, text=text, fg=fg, bg=GLASS, justify="left", anchor="w", bd=0, pady=1,
                 wraplength=int(340 * self.scale), font=(BOLD if bold else TEXT, size)).pack(fill="x", anchor="w")

    def buttons(self, specs):
        row = tk.Frame(self.body, bg=GLASS)
        row.pack(fill="x", pady=(int(8 * self.scale), 0))
        for text, fn in specs:
            Button(row, text, fn).pack(side="left", padx=(0, int(6 * self.scale)))

    def show(self, build, close_after=None, icon=None):
        """icon: "good", "bad", "busy" or None."""
        for w in (*self.side.winfo_children(), *self.body.winfo_children()):
            w.destroy()
        self.side.pack_forget()
        if icon:
            self.side.pack(side="left", anchor="n", padx=(0, int(12 * self.scale)))
            if icon == "busy":
                Spinner(self.side, int(18 * self.scale)).pack(pady=int(2 * self.scale))
            else:
                glyph, color = (CHECK, GOOD) if icon == "good" else (ALERT, WARN)
                tk.Label(self.side, text=glyph, fg=color, bg=GLASS, bd=0, font=(ICONS, 13)).pack(pady=int(2 * self.scale))
        build()
        self.root.update_idletasks()
        w, h = max(self.root.winfo_reqwidth(), int(240 * self.scale)), self.root.winfo_reqheight()
        x = self.root.winfo_screenwidth() - w - int(MARGIN * self.scale)
        y = self.root.winfo_screenheight() - h - int((48 + MARGIN) * self.scale)  # 48 = taskbar
        if self.spot:
            x, y = self.spot[0] - w // 2, self.spot[1]
        self.place = (w, h, x, y)
        draw_edge(self.root, w, h)
        if self.shown:
            self.root.geometry(f"{w}x{h}+{x}+{y}")
        else:
            self.shown = True
            self._rise()
        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer = None
        if close_after:
            self.deadline = time.time() + close_after
            self.timer = self.root.after(500, self._tick)

    def _rise(self, step=0, steps=9):
        """Slide up into place, slowing down."""
        if not self.root.winfo_exists():
            return
        w, h, x, y = self.place  # read each step: the content can change meanwhile
        left = 0 if self.spot else (1 - step / steps) ** 3  # in the middle it just appears
        self.root.geometry(f"{w}x{h}+{x}+{y + int(24 * self.scale * left)}")
        if step == 0:
            self.root.deiconify()
        if step < steps:
            self.root.after(14, self._rise, step + 1)

    def _tick(self):
        self.timer = None
        if self.hover:
            self.deadline = max(self.deadline, time.time() + 5)
        if time.time() >= self.deadline:
            self.close()
        else:
            self.timer = self.root.after(500, self._tick)
