"""The bar: Alt+Space opens a box over any window, Enter sends it, focus goes back, a card shows the result.

Runs inside tray.py. tkinter stays on the main thread; the hotkey and requests use their own threads.
"""
import array
import ctypes
import io
import math
import os
import re
import threading
import tkinter as tk
import tkinter.font as tkfont
import wave
import winsound
from ctypes import wintypes

import win32api
import win32con
import win32gui

import actions
import router
from glass import (DIM, DISPLAY, FG, FILE, FILL, FOLDER, GLASS, ICONS, SEARCH, TEXT, WARN, Card, Spinner,
                   fit_text, hwnd_of, make_dpi_aware, make_glass, rounded, scale_of)

HOTKEY = (win32con.MOD_ALT, win32con.VK_SPACE)
HOTKEY_NAME = "Alt+Space"
MOD_NOREPEAT = 0x4000
UNUSED_KEY = 0xE8           # a key code no app reacts to
WIDTH = 680                 # bar width, at 100% scaling
# These may list files to pick from, so the bar stays open until the answer is in.
MAY_LIST_FILES = re.compile(r"\b(find|where|search|look for|locate|show|open)\b", re.I)


def set_focus(hwnd):
    """Bring a window to the front. Windows allows it because our hotkey or bar had the last key press."""
    try:
        win32gui.SetForegroundWindow(hwnd)
        return True
    except win32gui.error:
        return False


def tone(ok):
    """Two quiet notes: up for done, down for a problem."""
    rate, notes = 22050, ((660, 880) if ok else (440, 330))
    data = array.array("h")
    for hz in notes:
        n = int(rate * 0.09)
        data.extend(int(5000 * math.sin(math.pi * i / n) * math.sin(2 * math.pi * hz * i / rate)) for i in range(n))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", ""))
        w.writeframes(data.tobytes())
    threading.Thread(target=winsound.PlaySound, args=(buf.getvalue(), winsound.SND_MEMORY), daemon=True).start()


class Bar:
    def __init__(self, handle=router.handle):
        self.handle = handle
        self.prev = None        # window to give focus back to
        self.request = 0        # goes up per request; an answer to an older one never reopens the bar
        self.waiting = False
        self.files, self.pick, self.searched = [], 0, None
        self.card = None
        make_dpi_aware()
        self.root = tk.Tk()
        self.root.withdraw()
        self.scale = scale_of(self.root)
        self.width = self.px(WIDTH)
        self.name_font = tkfont.Font(self.root, family=TEXT, size=11)
        self.path_font = tkfont.Font(self.root, family=TEXT, size=9)
        self.row_image = rounded(self.root, self.width - self.px(20), self.px(52), self.px(10), FILL)
        self.win = tk.Toplevel(self.root)
        self.win.withdraw()
        make_glass(self.win)
        top = tk.Frame(self.win, bg=GLASS)
        top.pack(fill="x", padx=self.px(22), pady=self.px(15))
        self.icon = tk.Label(top, text=SEARCH, font=(ICONS, 16), bg=GLASS, fg=DIM, bd=0)
        self.icon.pack(side="left", padx=(0, self.px(14)))
        self.text = tk.StringVar(self.root)
        self.entry = tk.Entry(top, textvariable=self.text, bg=GLASS, fg=FG, insertbackground=FG, relief="flat", bd=0,
                              highlightthickness=0, font=(DISPLAY, 19), insertwidth=self.px(2),
                              selectbackground="#0a5fd0", disabledbackground=GLASS, disabledforeground=FG)
        self.entry.pack(side="left", fill="x", expand=True)
        self.hint = tk.Label(self.entry, text="What do you need?", font=(DISPLAY, 19), bg=GLASS, fg="#5c5c62", bd=0,
                             padx=0, pady=0, cursor="xterm")
        self.hint.bind("<Button-1>", lambda e: self.entry.focus_set())
        self.text.trace_add("write", lambda *_: self.show_hint())
        self.show_hint()
        self.spinner = Spinner(top, self.px(20))
        self.list = tk.Frame(self.win, bg=GLASS)
        self.entry.bind("<Return>", self.submit)
        self.entry.bind("<Escape>", lambda e: self.close())
        self.entry.bind("<Down>", lambda e: self.move(1))
        self.entry.bind("<Up>", lambda e: self.move(-1))

    def px(self, n):
        return int(n * self.scale)

    def show_hint(self):
        if self.text.get():
            self.hint.place_forget()
        else:
            self.hint.place(x=self.px(1), rely=0.5, anchor="w")

    # ---- open and close

    def toggle(self):
        front = win32gui.GetForegroundWindow()
        if self.win.state() == "normal" and front == hwnd_of(self.win):
            self.close()
            return
        self.prev = front
        if self.win.state() != "normal":
            self.reset()
        area = win32api.GetMonitorInfo(win32api.MonitorFromWindow(front, win32con.MONITOR_DEFAULTTOPRIMARY))["Work"]
        self.x = (area[0] + area[2] - self.width) // 2
        self.y = area[1] + (area[3] - area[1]) // 4
        self.fit()
        self.win.deiconify()
        self.win.lift()
        set_focus(hwnd_of(self.win))
        self.entry.focus_force()

    def fit(self):
        self.win.update_idletasks()
        self.win.geometry(f"{self.width}x{self.win.winfo_reqheight()}+{self.x}+{self.y}")

    def close(self, give_back=True):
        self.request += 1
        had_focus = win32gui.GetForegroundWindow() == hwnd_of(self.win)
        if give_back and had_focus and self.prev:
            set_focus(self.prev)
        self.win.withdraw()

    def reset(self):
        self.waiting = False
        self.files, self.searched = [], None
        self.entry.configure(state="normal")
        self.entry.delete(0, "end")
        self.show_list()

    # ---- requests

    def submit(self, _event=None):
        text = " ".join(self.entry.get().split())
        if not text or self.waiting:
            return
        if self.files and text == self.searched:
            self.open_pick(self.pick)
            return
        stay = bool(MAY_LIST_FILES.search(text))
        if stay:
            self.request += 1
            self.waiting, self.searched, self.files = True, text, []
            self.entry.configure(state="disabled")
            self.show_list()
        else:
            self.close()
            self.show_card(actions.Result(text, seconds=30), pending=True)
        request = self.request

        def work():
            result = self.handle(text)
            self.root.after(0, lambda: self.done(result, request, stay))
        threading.Thread(target=work, daemon=True).start()

    def done(self, result, request, stay):
        in_bar = stay and request == self.request
        if in_bar and result.files:
            self.waiting = False
            self.entry.configure(state="normal")
            self.files, self.pick = result.files, 0
            self.show_list()
            return
        if in_bar:
            self.close(give_back=not result.took_focus)
        elif stay and result.files:
            return  # cancelled a search: nothing to report
        tone(result.ok)
        self.show_card(result)

    # ---- file list

    def show_list(self):
        """Redraw below the box: files if there are any. The spinner shows while waiting."""
        if self.waiting:
            self.spinner.pack(side="right", padx=(self.px(12), 0))
        else:
            self.spinner.pack_forget()
        for w in self.list.winfo_children():
            w.destroy()
        self.list.pack_forget()
        if self.files:
            self.list.pack(fill="x", padx=self.px(10), pady=(0, self.px(10)))
            tk.Frame(self.list, bg="#303034", height=1).pack(fill="x", padx=self.px(12), pady=(0, self.px(8)))
        w, h = self.width - self.px(20), self.px(52)
        for i, path in enumerate(self.files):
            row = tk.Canvas(self.list, width=w, height=h, bg=GLASS, highlightthickness=0, cursor="hand2")
            row.pack()
            if i == self.pick:
                row.create_image(0, 0, anchor="nw", image=self.row_image)
            folder = os.path.dirname(path).replace(str(actions.HOME), "~").replace("\\", "  ›  ")
            room = w - self.px(64)
            row.create_text(self.px(26), h // 2, text=FOLDER if os.path.isdir(path) else FILE, fill="#4da3ff",
                            font=(ICONS, 15))
            row.create_text(self.px(50), h // 2 - self.px(9), anchor="w", fill=FG, font=self.name_font,
                            text=fit_text(os.path.basename(path), self.name_font, room))
            row.create_text(self.px(50), h // 2 + self.px(11), anchor="w", fill=DIM, font=self.path_font,
                            text=fit_text(folder, self.path_font, room))
            row.bind("<Button-1>", lambda e, i=i: self.open_pick(i))
        if self.win.state() == "normal":
            self.fit()

    def move(self, step):
        if self.files:
            self.pick = (self.pick + step) % len(self.files)
            self.show_list()
        return "break"

    def open_pick(self, i):
        path = self.files[i]
        self.open_path(path)  # while the bar still has focus, so the file may come to the front
        self.close(give_back=False)

    def open_path(self, path):
        try:
            actions.open_path(path)
        except OSError as e:
            tone(False)
            self.show_card(actions.Result("Couldn't open it", [str(e)], ok=False))

    # ---- card

    def show_card(self, result, pending=False):
        if self.card:
            self.card.close()
        self.card = card = Card(self.root)

        def press(fn):
            card.close()

            def work():
                res = router._safely({}, fn)
                self.root.after(0, lambda: (tone(res.ok), self.show_card(res)))
            threading.Thread(target=work, daemon=True).start()

        def build():
            if pending:
                card.label(result.title, fg=DIM)
                return
            card.label(result.title, fg=FG if result.ok else WARN, bold=True, size=11)
            for line in result.lines:
                card.label(line, fg=DIM)
            for path in result.files:
                card.buttons([(os.path.basename(path), lambda p=path: (card.close(), self.open_path(p)))])
            for text, fn in result.buttons:
                card.buttons([(text, lambda fn=fn: press(fn))])
        card.show(build, close_after=result.seconds, icon="busy" if pending else "good" if result.ok else "bad")

    # ---- hotkey

    def listen(self):
        """Hotkey loop, on its own thread because tkinter drops hotkey messages."""
        user32 = ctypes.windll.user32
        if not user32.RegisterHotKey(None, 1, HOTKEY[0] | MOD_NOREPEAT, HOTKEY[1]):
            self.root.after(0, lambda: self.show_card(actions.Result(
                f"{HOTKEY_NAME} is taken by another app", ["Change HOTKEY in bar.py"], ok=False, seconds=30)))
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == win32con.WM_HOTKEY:
                # The window underneath saw Alt go down but not Space. Alt on its own opens menus (VS Code moves
                # focus to its menu bar), so give it another key to see.
                win32api.keybd_event(UNUSED_KEY, 0, 0, 0)
                win32api.keybd_event(UNUSED_KEY, 0, win32con.KEYEVENTF_KEYUP, 0)
                self.root.after(0, self.toggle)

    def run(self):
        self.root.after(0, lambda: threading.Thread(target=self.listen, daemon=True).start())
        threading.Thread(target=lambda: (actions.apps(), router.client(), actions.categories()), daemon=True).start()
        self.root.mainloop()
