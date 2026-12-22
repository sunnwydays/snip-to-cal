"""The bar: Alt+Space or F15 opens a box over any window, Enter sends it, focus goes back, a card shows the result.

Runs inside tray.py. tkinter stays on the main thread; the hotkey and requests use their own threads.
"""
import array
import ctypes
import io
import math
import os
import re
import threading
import time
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
import suggest
from glass import (DIM, DISPLAY, FG, FILL, GLASS, ICONS, SEARCH, TEXT, WARN, Card, Spinner, draw_edge, fit_text, hwnd_of,
                   load_fonts, make_dpi_aware, make_glass, rounded, scale_of)

HOTKEYS = {"Alt+Space": (win32con.MOD_ALT, win32con.VK_SPACE), "F15": (0, win32con.VK_F15)}
MOD_NOREPEAT = 0x4000
UNUSED_KEY = 0xE8           # a key code no app reacts to
WIDTH = 680                 # sizes are at 100% scaling
ROW, TALL_ROW = 40, 52      # one and two line rows
INSTANT_S = 2.5               # answers this quick show where the bar was, slower ones in the corner
TYPING_PAUSE_MS = 250       # wait before searching files as you type
GLYPHS = {suggest.APP: "\uecaa", suggest.ASK: "\ue945", suggest.WEB: "\ue774", suggest.FILE: "\ue8a5",
          suggest.FOLDER: "\ue8b7", suggest.RECENT: "\ue81c", suggest.SCHEDULE: "\ue787", suggest.LIST: "\ue7bf"}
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
        self.rows, self.pick = [], -1       # pick: the selected row, -1 for none
        self.typed = 0          # goes up per edit, so late file results for older text are dropped
        self.stale = False      # the text changed but the rows haven't yet
        self.fixing = None      # the phrase whose app is being chosen, after "Wrong app"
        self.quick = suggest.TypedFiles()
        self.card = None
        make_dpi_aware()
        load_fonts()
        self.root = tk.Tk()
        self.root.withdraw()
        self.scale = scale_of(self.root)
        self.width = self.px(WIDTH)
        self.name_font = tkfont.Font(self.root, family=TEXT, size=11)
        self.path_font = tkfont.Font(self.root, family=TEXT, size=9)
        self.row_images = {h: rounded(self.root, self.width - self.px(20), self.px(h), self.px(10), FILL)
                           for h in (ROW, TALL_ROW)}
        self.win = tk.Toplevel(self.root)
        self.win.withdraw()
        make_glass(self.win)
        top = tk.Frame(self.win, bg=GLASS)
        top.pack(fill="x", padx=self.px(22), pady=self.px(16))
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
        self.text.trace_add("write", lambda *_: self.edited())
        self.show_hint()
        self.spinner = Spinner(top, self.px(20))
        self.list = tk.Canvas(self.win, bg=GLASS, highlightthickness=0, width=self.width - self.px(20), cursor="hand2")
        self.list.bind("<Button-1>", self.click)
        self.entry.bind("<Return>", self.submit)
        self.entry.bind("<Escape>", lambda e: self.close())
        self.entry.bind("<Control-BackSpace>", lambda e: self.delete_word(-1))
        self.entry.bind("<Control-Delete>", lambda e: self.delete_word(1))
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

    def toggle(self, fixing=None):
        front = win32gui.GetForegroundWindow()
        if self.win.state() == "normal" and front == hwnd_of(self.win):
            self.close()
            return
        self.prev = front
        if self.win.state() != "normal" or fixing:
            self.reset(fixing)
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
        h = self.win.winfo_reqheight()
        self.win.geometry(f"{self.width}x{h}+{self.x}+{self.y}")
        draw_edge(self.win, self.width, h)

    def close(self, give_back=True):
        self.request += 1
        self.typed += 1
        self.quick.stop()
        had_focus = win32gui.GetForegroundWindow() == hwnd_of(self.win)
        if give_back and had_focus and self.prev:
            set_focus(self.prev)
        self.win.withdraw()

    def reset(self, fixing=None):
        self.waiting, self.fixing = False, fixing
        self.hint.configure(text=f"Which app is “{fixing}”?" if fixing else "What do you need?")
        self.entry.configure(state="normal")
        self.entry.delete(0, "end")
        self.edited()
        self.refresh()

    # ---- suggestions

    def edited(self):
        """The text changed. Rows wait until all pending keys are in, so fast typing never lags."""
        self.show_hint()
        self.typed += 1
        self.quick.stop()
        if not self.stale:
            self.stale = True
            self.root.after_idle(self.refresh)

    def refresh(self):
        """Bring the rows up to date with the text; matching files follow after a short pause."""
        if not self.stale:
            return
        self.stale = False
        text = self.request_text()
        if self.fixing:
            self.show_rows(suggest.app_rows(text, limit=6), 0)
        elif text:
            self.show_rows(suggest.typed_rows(text), 0)
            if self.quick.words(text) and not actions.web_query(text):
                self.root.after(TYPING_PAUSE_MS, self.find_typed, text, self.typed)
        else:
            self.show_rows(suggest.start_rows(), -1)

    def delete_word(self, way):
        """Ctrl+Backspace (-1) and Ctrl+Delete (1), which tkinter doesn't do itself."""
        entry = self.entry
        if entry.selection_present():
            entry.delete("sel.first", "sel.last")
            return "break"
        at, text = entry.index("insert"), entry.get()
        if way < 0:
            entry.delete(len(re.sub(r"(\w+|[^\w\s]+)?\s*$", "", text[:at])), at)
        else:
            entry.delete(at, at + re.match(r"\s*(\w+|[^\w\s]+)?\s*", text[at:]).end())
        return "break"

    def request_text(self):
        return " ".join(self.text.get().split())

    def find_typed(self, text, typed):
        if typed != self.typed or self.waiting:
            return

        def work():
            try:
                found = self.quick.search(text)
            except (OSError, RuntimeError):
                return  # typing suggestions are a bonus; a real search reports the problem
            if found:
                self.root.after(0, lambda: self.add_files(found, typed))
        threading.Thread(target=work, daemon=True).start()

    def add_files(self, found, typed):
        """Put files above the last row (web search), keeping the selection on the same row."""
        if typed != self.typed or self.waiting or self.win.state() != "normal":
            return
        last = len(self.rows) - 1
        self.show_rows(self.rows[:last] + found + self.rows[last:], self.pick + len(found) * (self.pick == last))

    def show_rows(self, rows, pick):
        self.rows, self.pick = rows, pick if rows else -1
        self.draw_rows()

    def row_height(self, row):
        return self.px(TALL_ROW if row.path else ROW)

    def draw_rows(self):
        """Redraw below the box. The spinner shows while waiting."""
        if self.waiting:
            self.spinner.pack(side="right", padx=(self.px(12), 0))
        else:
            self.spinner.pack_forget()
        c, w, y = self.list, self.width - self.px(20), self.px(9)
        c.delete("all")
        c.create_line(self.px(12), 0, w - self.px(12), 0, fill="#38383c")
        for i, row in enumerate(self.rows):
            h, x, room = self.row_height(row), self.px(50), w - self.px(64)
            if i == self.pick:
                c.create_image(0, y, anchor="nw", image=self.row_images[TALL_ROW if row.path else ROW])
            c.create_text(self.px(26), y + h // 2, text=GLYPHS[row.icon], fill="#d0d0d6", font=(ICONS, 14))
            if row.path:
                c.create_text(x, y + h // 2 - self.px(9), anchor="w", fill=FG, font=self.name_font,
                              text=fit_text(row.title, self.name_font, room))
                c.create_text(x, y + h // 2 + self.px(10), anchor="w", fill=DIM, font=self.path_font,
                              text=fit_text(row.detail, self.path_font, room))
            else:
                side = self.path_font.measure(row.detail) + self.px(16) if row.detail else 0
                c.create_text(x, y + h // 2, anchor="w", fill=FG, font=self.name_font,
                              text=fit_text(row.title, self.name_font, room - side))
                c.create_text(w - self.px(14), y + h // 2, anchor="e", fill=DIM, font=self.path_font, text=row.detail)
            y += h
        if self.rows:
            c.configure(height=y)
            c.pack(padx=self.px(10), pady=(0, self.px(10)))
        else:
            c.pack_forget()
        if self.win.state() == "normal":
            self.fit()

    def move(self, step):
        self.refresh()
        if self.rows:
            start = self.pick if self.pick >= 0 or step > 0 else 0
            self.pick = (start + step) % len(self.rows)
            self.draw_rows()
        return "break"

    def click(self, event):
        y = self.px(9)
        for i, row in enumerate(self.rows):
            y += self.row_height(row)
            if event.y < y:
                self.pick = i
                self.submit()
                return

    # ---- requests

    def submit(self, _event=None):
        self.refresh()  # Enter goes with what's typed now, not with older rows
        if self.waiting or self.pick < 0:
            return
        row, text = self.rows[self.pick], self.request_text()
        if row.path:
            self.open_path(row.path)  # while the bar still has focus, so the file may come to the front
            self.close(give_back=False)
            return
        if row.app and self.fixing:
            actions.learn(self.fixing, row.app, replace=True)
        elif row.app and self.pick > 0:  # chose another app than the first: put it first next time
            actions.learn(actions.app_phrase(text), row.app, replace=True)
        self.send(row.ask or row.title, row.call)

    def send(self, text, call=None):
        # Stay open if files may need picking, or if something will open: it can only come to the front from here.
        stay = call[0] in ("open_app", "search_web") if call else bool(MAY_LIST_FILES.search(text))
        if stay:
            self.request += 1
            self.typed += 1
            self.waiting = True
            self.entry.configure(state="disabled")
            self.show_rows([], -1)
        else:
            self.close()
            self.show_card(actions.Result(text, seconds=30), pending=True, spot=self.spot())
            waiting = self.card
            self.root.after(int(INSTANT_S * 1000), lambda: self.card is waiting and self.show_card(
                actions.Result(text, seconds=30), pending=True))
        request, start = self.request, time.time()

        def work():
            result = self.handle(text, call)
            self.root.after(0, lambda: self.done(result, request, stay, time.time() - start))
        threading.Thread(target=work, daemon=True).start()

    def spot(self):
        """Where the bar is, for a card that takes its place."""
        return self.x + self.width // 2, self.y

    def done(self, result, request, stay, took):
        in_bar = stay and request == self.request
        if in_bar and result.files:
            self.waiting = False
            self.entry.configure(state="normal")
            self.show_rows([suggest.file_row(p) for p in result.files], 0)
            return
        if in_bar:
            self.close(give_back=not result.took_focus)
        elif stay and result.files:
            return  # cancelled a search: nothing to report
        tone(result.ok)
        self.show_card(result, spot=self.spot() if took <= INSTANT_S else None)

    def open_path(self, path):
        try:
            actions.open_path(path)
        except OSError as e:
            tone(False)
            self.show_card(actions.Result("Couldn't open it", [str(e)], ok=False))

    def wrong_app(self, phrase):
        """Forget the guess, then let the user pick the right app. Esc leaves it forgotten."""
        actions.learn(phrase, None, replace=True)
        self.toggle(fixing=phrase)

    # ---- card

    def show_card(self, result, pending=False, spot=None):
        if self.card:
            self.card.close()
        self.card = card = Card(self.root, spot)

        def press(fn):
            card.close()

            def work():
                res = router._safely({}, fn)
                self.root.after(0, lambda: (tone(res.ok), self.show_card(res, spot=spot)))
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
            if result.guess:
                card.buttons([("Wrong app", lambda: (card.close(), self.wrong_app(result.guess)))])
        card.show(build, close_after=result.seconds, icon="busy" if pending else "good" if result.ok else "bad")

    # ---- hotkey

    def listen(self):
        """Hotkey loop, on its own thread because tkinter drops hotkey messages."""
        user32 = ctypes.windll.user32
        taken = [name for i, (name, (mods, key)) in enumerate(HOTKEYS.items(), 1)
                 if not user32.RegisterHotKey(None, i, mods | MOD_NOREPEAT, key)]
        if taken:
            self.root.after(0, lambda: self.show_card(actions.Result(
                f"{' and '.join(taken)} taken by another app", ["Change HOTKEYS in bar.py"], ok=False, seconds=30)))
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == win32con.WM_HOTKEY:
                if msg.lParam & win32con.MOD_ALT:
                    # The window underneath saw Alt go down but not Space. Alt on its own opens menus (VS Code moves
                    # focus to its menu bar), so give it another key to see.
                    win32api.keybd_event(UNUSED_KEY, 0, 0, 0)
                    win32api.keybd_event(UNUSED_KEY, 0, win32con.KEYEVENTF_KEYUP, 0)
                self.root.after(0, self.toggle)

    def run(self):
        self.root.after(0, lambda: threading.Thread(target=self.listen, daemon=True).start())
        threading.Thread(target=lambda: (actions.apps(), router.client(), actions.categories()), daemon=True).start()
        self.root.mainloop()
