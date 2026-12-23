"""The look: frosted Liquid Glass windows, rounded shapes, and the result card used by the bar and the calendar snip.

Windows blurs what's behind the window. Pixels painted pure black show the glass, anything lighter is added on top,
so GLASS is the background color everywhere.
"""
import ctypes
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageTk

FONTS = Path(__file__).resolve().parent / "fonts"
GLASS = "#000000"
FG, DIM, WARN, ACC, GOOD = "#ffffff", "#9c9ea8", "#ffb340", "#0a84ff", "#30d158"
FILL, FILL_HOVER = "#2c2f3c", "#414558"     # buttons and selected items
CHIP, CHIP_EDGE = "#222531", "#464b5e"      # idle quick-action pills
SEL_FILL, SEL_EDGE = "#34394c", "#6a7290"   # active row/pill highlight
HOVER_FILL = "#20232e"                      # subtle hover wash
TINT = 0x9C241A18                           # AABBGGRR: ~61% opacity cool midnight glass (#181a24)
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


def no_focus(win):
    """Prevent a popup window from ever activating or stealing keyboard focus."""
    import win32con
    import win32gui

    hwnd = hwnd_of(win)
    style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
    win32gui.SetWindowLong(hwnd, win32con.GWL_EXSTYLE,
                           style | win32con.WS_EX_NOACTIVATE | win32con.WS_EX_TOOLWINDOW)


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


def _cap_gradient(w, h, top):
    """Subtle prismatic Liquid Glass gradient: cool cyan left, crisp neutral top/bottom, soft rose right."""
    grid = Image.new("RGB", (3, 2))
    if top:
        grid.putpixel((0, 0), (0xB8, 0xD2, 0xEC))
        grid.putpixel((1, 0), (0xCC, 0xCC, 0xD4))
        grid.putpixel((2, 0), (0xE2, 0xB8, 0xDA))
        grid.putpixel((0, 1), (0x4B, 0x5F, 0x72))
        grid.putpixel((1, 1), (0x50, 0x50, 0x56))
        grid.putpixel((2, 1), (0x63, 0x4C, 0x61))
    else:
        grid.putpixel((0, 0), (0x4B, 0x5F, 0x72))
        grid.putpixel((1, 0), (0x50, 0x50, 0x56))
        grid.putpixel((2, 0), (0x63, 0x4C, 0x61))
        grid.putpixel((0, 1), (0x64, 0x72, 0x82))
        grid.putpixel((1, 1), (0x6A, 0x6A, 0x72))
        grid.putpixel((2, 1), (0x7C, 0x62, 0x7A))
    return grid.resize((w, h), Image.BILINEAR)


def draw_edge(win, w, h):
    """Draw the Liquid Glass specular rim, brightest along the top with subtle prismatic side tints."""
    if getattr(win, "shaped", None) == (w, h):
        return
    win.shaped = (w, h)
    r = int(RADIUS * scale_of(win))
    if not hasattr(win, "rim"):
        win.rim = tk.Canvas(win, bg=GLASS, highlightthickness=0)
        win.rim.place(x=0, y=0, relwidth=1, relheight=1)
        tk.Misc.lower(win.rim)
    win.rim.delete("all")
    k = 4
    win.rim_images = []
    for top in (True, False):  # only the two rounded ends are drawn as images
        mask = Image.new("L", (w * k, (r + 1) * k), 0)
        y0 = 0 if top else -r * 4 * k
        y1 = r * 5 * k if top else (r + 1) * k - 1
        ImageDraw.Draw(mask).rounded_rectangle((0, y0, w * k - 1, y1), r * k, outline=255, width=int(1.3 * k))
        mask = mask.resize((w, r + 1), Image.LANCZOS)
        grad = _cap_gradient(w, r + 1, top)
        img = ImageTk.PhotoImage(ImageChops.multiply(grad, mask.convert("RGB")), master=win)
        win.rim_images.append(img)
        win.rim.create_image(0, 0 if top else h, anchor="nw" if top else "sw", image=img)
    win.rim.create_line(0, r + 1, 0, h - r - 1, fill="#4b5f72")
    win.rim.create_line(w - 1, r + 1, w - 1, h - r - 1, fill="#634c61")


def _smooth(win, w, h, draw):
    """Draw at 4x and shrink, because tkinter's own shapes have jagged edges."""
    img = Image.new("RGB", (w * 4, h * 4), GLASS)
    draw(ImageDraw.Draw(img))
    return ImageTk.PhotoImage(img.resize((w, h), Image.LANCZOS), master=win)


def _apply_top_edge(img, box, draw_shape, top_edge):
    """Overlay a crisp top specular stroke that fades gently down the upper curves."""
    w4, h4 = img.size
    stroke = Image.new("L", (w4, h4), 0)
    draw_shape(ImageDraw.Draw(stroke), box, outline=255, width=4)
    fade_h = max(2, int(h4 * 0.42))
    fade = Image.new("L", (1, h4), 0)
    for y in range(fade_h):
        fade.putpixel((0, y), int(255 * (1 - y / fade_h) ** 1.4))
    mask = ImageChops.multiply(stroke, fade.resize((w4, h4)))
    tint = Image.new("RGB", (w4, h4), ImageColor.getrgb(top_edge))
    img.paste(tint, (0, 0), mask)


def _rounded_pil(w, h, radius, color, outline=None, top_edge=None):
    k = 4
    img = Image.new("RGB", (w * k, h * k), GLASS)
    box = (0, 0, w * k - 1, h * k - 1)
    rad = min(radius * k, (h * k - 1) // 2)
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(box, rad, fill=color, outline=outline, width=k if outline else 0)
    if top_edge:
        _apply_top_edge(img, box, lambda d, b, **kw: d.rounded_rectangle(b, rad, **kw), top_edge)
    return img.resize((w, h), Image.LANCZOS)


def _circle_pil(size, fill, outline=None, top_edge=None):
    k = 4
    img = Image.new("RGB", (size * k, size * k), GLASS)
    box = (0, 0, size * k - 1, size * k - 1)
    draw = ImageDraw.Draw(img)
    draw.ellipse(box, fill=fill, outline=outline, width=k if outline else 0)
    if top_edge:
        _apply_top_edge(img, box, lambda d, b, **kw: d.ellipse(b, **kw), top_edge)
    return img.resize((size, size), Image.LANCZOS)


def rounded(win, w, h, radius, color, outline=None, top_edge=None):
    return ImageTk.PhotoImage(_rounded_pil(w, h, radius, color, outline=outline, top_edge=top_edge), master=win)


def circle_badge(win, size, fill, outline=None, top_edge=None):
    return ImageTk.PhotoImage(_circle_pil(size, fill, outline=outline, top_edge=top_edge), master=win)


class Button(tk.Canvas):
    """Pill-shaped frosted glass button."""
    def __init__(self, parent, text, command):
        s, font = scale_of(parent), tkfont.Font(parent, family=TEXT, size=9)
        w, h = font.measure(text) + int(28 * s), int(28 * s)
        super().__init__(parent, width=w, height=h, bg=GLASS, highlightthickness=0, cursor="hand2")
        self.font = font
        self.images = [
            rounded(self, w, h, h // 2, FILL, outline="#4e5368", top_edge="#747a94"),
            rounded(self, w, h, h // 2, FILL_HOVER, outline="#646a82", top_edge="#9299b5"),
        ]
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


class SearchOrb(tk.Canvas):
    """Calm frosted circular orb holding the search glyph, or a rotating arc while busy (no focus glow/pulse)."""
    def __init__(self, parent, size=None):
        s = scale_of(parent)
        self.size = size or int(34 * s)
        super().__init__(parent, width=self.size, height=self.size, bg=GLASS, highlightthickness=0)
        self.busy = False
        self._after = None
        self._step = 0
        base = _circle_pil(self.size, "#242734", outline="#52576b", top_edge="#80869e")
        self.idle_img = ImageTk.PhotoImage(base, master=self)
        pad = int(round(self.size * 0.25))
        line = max(2, int(round(self.size * 0.065)))
        self.frames = []
        base4 = base.resize((self.size * 4, self.size * 4), Image.LANCZOS)
        arc_box = (pad * 4, pad * 4, (self.size - pad) * 4 - 1, (self.size - pad) * 4 - 1)
        for angle in range(0, 360, 24):
            frame = base4.copy()
            d = ImageDraw.Draw(frame)
            d.arc(arc_box, angle, angle + 250, fill=FG, width=line * 4)
            self.frames.append(ImageTk.PhotoImage(frame.resize((self.size, self.size), Image.LANCZOS), master=self))
        self.bg_item = self.create_image(0, 0, anchor="nw", image=self.idle_img)
        icon_pt = max(10, int(round(12 * self.size / (34 * s))))
        self.glyph = self.create_text(self.size // 2, self.size // 2, text=SEARCH, fill=FG, font=(ICONS, icon_pt))

    def set_busy(self, busy):
        busy = bool(busy)
        if busy == self.busy:
            return
        self.busy = busy
        if self._after:
            self.after_cancel(self._after)
            self._after = None
        if busy:
            self.itemconfigure(self.glyph, state="hidden")
            self._step = 0
            self._turn()
        else:
            self.itemconfigure(self.bg_item, image=self.idle_img)
            self.itemconfigure(self.glyph, state="normal")

    def _turn(self):
        if not self.busy or not self.winfo_exists():
            return
        self.itemconfigure(self.bg_item, image=self.frames[self._step % len(self.frames)])
        self._step += 1
        self._after = self.after(50, self._turn)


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
            no_focus(self.root)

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
                glyph, fg, fill = (CHECK, GOOD, "#183824") if icon == "good" else (ALERT, WARN, "#3a2c16")
                sz = int(26 * self.scale)
                c = tk.Canvas(self.side, width=sz, height=sz, bg=GLASS, highlightthickness=0)
                c.img = circle_badge(c, sz, fill, outline=fg)
                c.create_image(0, 0, anchor="nw", image=c.img)
                c.create_text(sz // 2, sz // 2, text=glyph, fill=fg, font=(ICONS, 10))
                c.pack(pady=int(1 * self.scale))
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
