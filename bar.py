"""The bar: Alt+Space or F15 opens a Liquid Glass pill over any window, Enter sends it, focus goes back, a card shows the result.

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
from glass import (CHIP, CHIP_EDGE, DIM, DISPLAY, FG, FILL, FILL_HOVER, GLASS, HOVER_FILL, ICONS, SEL_EDGE, SEL_FILL,
                   TEXT, WARN, Card, SearchOrb, circle_badge, draw_edge, fit_text, hwnd_of, load_fonts, make_dpi_aware,
                   make_glass, no_focus, rounded, scale_of)

HOTKEYS = {"Alt+Space": (win32con.MOD_ALT, win32con.VK_SPACE), "F15": (0, win32con.VK_F15)}
MOD_NOREPEAT = 0x4000
UNUSED_KEY = 0xE8           # a key code no app reacts to
WIDTH = 680                 # sizes are at 100% scaling
GAP = 10                    # space between the floating pill and detached results sheet
ROW, TALL_ROW = 42, 54      # one and two line rows
CHIP_H = 32                 # idle quick-action pill height
SECTION_H = 22              # uppercase section label height
INSTANT_S = 2.5             # answers this quick show where the bar was, slower ones in the corner
TYPING_PAUSE_MS = 250       # wait before searching files as you type
FOCUS_CHECK_MS = 100        # let Windows finish moving focus before asking where it went
GLYPHS = {suggest.APP: "\uecaa", suggest.ASK: "\ue945", suggest.WEB: "\ue774", suggest.FILE: "\ue8a5",
          suggest.FOLDER: "\ue8b7", suggest.RECENT: "\ue81c", suggest.SCHEDULE: "\ue787", suggest.LIST: "\ue7bf"}
SECTION_NAMES = {suggest.APP: "APPS", suggest.FILE: "FILES", suggest.FOLDER: "FILES",
                 suggest.ASK: "ACTIONS", suggest.WEB: "ACTIONS"}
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
        self.hover_idx = -1
        self.hits = []          # (x0, y0, x1, y1, row_index) for chips and rows
        self.typed = 0          # goes up per edit, so late file results for older text are dropped
        self.stale = False      # the text changed but the rows haven't yet
        self.fixing = None      # the phrase whose app is being chosen, after "Wrong app"
        self.quick = suggest.TypedFiles()
        self.card = None
        self.x, self.y = 0, 0
        make_dpi_aware()
        load_fonts()
        self.root = tk.Tk()
        self.root.withdraw()
        self.scale = scale_of(self.root)
        self.width = self.px(WIDTH)
        self.list_w = self.width - self.px(20)
        self.name_font = tkfont.Font(self.root, family=TEXT, size=10)
        self.path_font = tkfont.Font(self.root, family=TEXT, size=9)
        self.chip_font = tkfont.Font(self.root, family=TEXT, size=9)
        self.section_font = tkfont.Font(self.root, family=TEXT, size=8, weight="bold")
        self.nick_font = tkfont.Font(self.root, family=TEXT, size=8)
        self.enter_font = tkfont.Font(self.root, family=TEXT, size=9)

        # ---- top floating pill window
        self.win = tk.Toplevel(self.root)
        self.win.withdraw()
        make_glass(self.win)
        top = tk.Frame(self.win, bg=GLASS)
        top.pack(fill="x", padx=self.px(18), pady=self.px(12))
        self.orb = SearchOrb(top, self.px(34))
        self.orb.pack(side="left", padx=(0, self.px(14)))
        self.text = tk.StringVar(self.root)
        self.entry = tk.Entry(top, textvariable=self.text, bg=GLASS, fg=FG, insertbackground=FG, relief="flat", bd=0,
                              highlightthickness=0, font=(DISPLAY, 19), insertwidth=self.px(2),
                              selectbackground="#0a5fd0", disabledbackground=GLASS, disabledforeground=FG)
        self.entry.pack(side="left", fill="x", expand=True)
        self.hint = tk.Label(self.entry, text="What do you need?", font=(DISPLAY, 19), bg=GLASS, fg="#6e717d", bd=0,
                             padx=0, pady=0, cursor="xterm")
        self.hint.bind("<Button-1>", lambda e: self.entry.focus_set())
        self.thinking_lbl = tk.Label(top, text="Thinking…", font=(TEXT, 9), bg=GLASS, fg=DIM, bd=0)
        cb_sz = self.px(22)
        self.clear_btn = tk.Canvas(top, width=cb_sz, height=cb_sz, bg=GLASS, highlightthickness=0, cursor="hand2")
        self.clear_imgs = [
            circle_badge(self.clear_btn, cb_sz, FILL, outline=CHIP_EDGE, top_edge="#787e96"),
            circle_badge(self.clear_btn, cb_sz, FILL_HOVER, outline="#646a82", top_edge="#9299b5"),
        ]
        self.clear_bg = self.clear_btn.create_image(0, 0, anchor="nw", image=self.clear_imgs[0])
        c0, d = cb_sz // 2, max(3, self.px(3.5))
        self.clear_btn.create_line(c0 - d, c0 - d, c0 + d, c0 + d, fill=FG, width=max(1, self.px(1.5)), capstyle="round")
        self.clear_btn.create_line(c0 + d, c0 - d, c0 - d, c0 + d, fill=FG, width=max(1, self.px(1.5)), capstyle="round")
        self.clear_btn.bind("<Enter>", lambda e: self.clear_btn.itemconfigure(self.clear_bg, image=self.clear_imgs[1]))
        self.clear_btn.bind("<Leave>", lambda e: self.clear_btn.itemconfigure(self.clear_bg, image=self.clear_imgs[0]))
        self.clear_btn.bind("<ButtonRelease-1>", self.clear_input)

        self.text.trace_add("write", lambda *_: self.edited())
        self.show_hint()

        # ---- detached results sheet window (never steals focus from the pill)
        self.sheet = tk.Toplevel(self.root)
        self.sheet.withdraw()
        make_glass(self.sheet)
        no_focus(self.sheet)
        self.list = tk.Canvas(self.sheet, bg=GLASS, highlightthickness=0, width=self.list_w, cursor="hand2")
        self.list.pack(padx=self.px(10), pady=self.px(10))
        self.list.bind("<Button-1>", self.click)
        self.list.bind("<Motion>", self.motion)
        self.list.bind("<Leave>", self.leave)

        # ---- pre-rendered frosted shape caches
        self.row_images = {
            ROW: rounded(self.sheet, self.list_w, self.px(ROW), self.px(ROW) // 2,
                         SEL_FILL, outline=SEL_EDGE, top_edge="#8c95b4"),
            TALL_ROW: rounded(self.sheet, self.list_w, self.px(TALL_ROW), self.px(14),
                              SEL_FILL, outline=SEL_EDGE, top_edge="#8c95b4"),
        }
        self.row_hover_images = {
            ROW: rounded(self.sheet, self.list_w, self.px(ROW), self.px(ROW) // 2, HOVER_FILL),
            TALL_ROW: rounded(self.sheet, self.list_w, self.px(TALL_ROW), self.px(14), HOVER_FILL),
        }
        self.badge_size = self.px(28)
        self.badge_img = circle_badge(self.sheet, self.badge_size, "#222531", outline="#3e4354", top_edge="#646a82")
        self.badge_sel_img = circle_badge(self.sheet, self.badge_size, "#3e455c", outline="#6c7594", top_edge="#9aa3c2")
        self.enter_w, self.enter_h = self.px(24), self.px(20)
        self.enter_img = rounded(self.sheet, self.enter_w, self.enter_h, self.px(6),
                                 "#444b62", outline="#737c9b", top_edge="#a2abc9")
        self.chip_cache = {}
        self.nick_cache = {}

        # ---- keyboard bindings
        self.entry.bind("<Return>", self.submit)
        self.entry.bind("<Escape>", lambda e: self.close())
        self.entry.bind("<Control-BackSpace>", lambda e: self.delete_word(-1))
        self.entry.bind("<Control-Delete>", lambda e: self.delete_word(1))
        self.entry.bind("<Down>", lambda e: self.move(1))
        self.entry.bind("<Up>", lambda e: self.move(-1))
        self.win.bind("<FocusOut>", lambda e: self.root.after(FOCUS_CHECK_MS, self.close_if_left))

    def px(self, n):
        return int(n * self.scale)

    def get_chip_img(self, w, state):
        key = (w, state)
        img = self.chip_cache.get(key)
        if img is None:
            h = self.px(CHIP_H)
            if state == "sel":
                img = rounded(self.sheet, w, h, h // 2, SEL_FILL, outline=SEL_EDGE, top_edge="#8c95b4")
            elif state == "hover":
                img = rounded(self.sheet, w, h, h // 2, FILL, outline="#585e74", top_edge="#848ba6")
            else:
                img = rounded(self.sheet, w, h, h // 2, CHIP, outline=CHIP_EDGE, top_edge="#6b718a")
            self.chip_cache[key] = img
        return img

    def get_nick_img(self, w, is_sel):
        key = (w, is_sel)
        img = self.nick_cache.get(key)
        if img is None:
            h = self.px(18)
            fill = "#464d64" if is_sel else "#262936"
            edge = "#6b7492" if is_sel else "#43485a"
            img = rounded(self.sheet, w, h, h // 2, fill, outline=edge)
            self.nick_cache[key] = img
        return img

    def sync_chrome(self):
        """Sync the search orb and right-side header control (no Alt+Space hint)."""
        self.orb.set_busy(self.waiting)
        if self.waiting:
            self.clear_btn.pack_forget()
            self.thinking_lbl.pack(side="right", padx=(self.px(10), 0))
        elif self.text.get():
            self.thinking_lbl.pack_forget()
            self.clear_btn.pack(side="right", padx=(self.px(10), 0))
        else:
            self.thinking_lbl.pack_forget()
            self.clear_btn.pack_forget()

    def clear_input(self, _event=None):
        if self.waiting:
            return
        self.entry.delete(0, "end")
        self.entry.focus_force()

    def show_hint(self):
        if self.text.get():
            self.hint.place_forget()
        else:
            self.hint.place(x=self.px(1), rely=0.5, anchor="w")
        self.sync_chrome()

    # ---- open and close

    def focused(self):
        return win32gui.GetForegroundWindow() in (hwnd_of(self.win), hwnd_of(self.sheet))

    def close_if_left(self):
        """Close the bar once another window has taken the focus."""
        if self.win.state() == "normal" and not self.focused():
            self.close(give_back=False)

    def toggle(self, fixing=None):
        front = win32gui.GetForegroundWindow()
        if self.win.state() == "normal" and self.focused():
            self.close()
            return
        self.prev = front
        if self.win.state() != "normal" or fixing:
            self.reset(fixing)
        area = win32api.GetMonitorInfo(win32api.MonitorFromWindow(front, win32con.MONITOR_DEFAULTTOPRIMARY))["Work"]
        self.x = (area[0] + area[2] - self.width) // 2
        self.y = area[1] + (area[3] - area[1]) // 4
        self.win.deiconify()
        self.fit(show=True)
        self.win.lift()
        set_focus(hwnd_of(self.win))
        self.entry.focus_force()

    def fit(self, show=False):
        self.win.update_idletasks()
        pill_h = self.win.winfo_reqheight()
        self.win.geometry(f"{self.width}x{pill_h}+{self.x}+{self.y}")
        draw_edge(self.win, self.width, pill_h)
        if self.rows and not self.waiting:
            self.sheet.update_idletasks()
            sheet_h = self.sheet.winfo_reqheight()
            sy = self.y + pill_h + self.px(GAP)
            self.sheet.geometry(f"{self.width}x{sheet_h}+{self.x}+{sy}")
            draw_edge(self.sheet, self.width, sheet_h)
            if show or self.win.state() == "normal":
                if self.sheet.state() != "normal":
                    self.sheet.deiconify()
                self.sheet.lift()
                self.win.lift()
        else:
            self.sheet.withdraw()

    def close(self, give_back=True):
        self.request += 1
        self.typed += 1
        self.hover_idx = -1
        self.quick.stop()
        if give_back and self.focused() and self.prev:
            set_focus(self.prev)
        self.sheet.withdraw()
        self.win.withdraw()

    def reset(self, fixing=None):
        self.waiting, self.fixing = False, fixing
        self.hover_idx = -1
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
        if self.hover_idx >= len(self.rows):
            self.hover_idx = -1
        self.draw_rows()

    def row_height(self, row):
        return self.px(TALL_ROW if row.path else ROW)

    def _draw_row(self, c, i, row, y):
        key = TALL_ROW if row.path else ROW
        h = self.px(key)
        is_sel = i == self.pick
        is_hover = not is_sel and i == self.hover_idx
        if is_sel:
            c.create_image(0, y, anchor="nw", image=self.row_images[key])
        elif is_hover:
            c.create_image(0, y, anchor="nw", image=self.row_hover_images[key])

        mid_y = y + h // 2
        bx = self.px(24)
        c.create_image(bx, mid_y, image=self.badge_sel_img if is_sel else self.badge_img)
        c.create_text(bx, mid_y, text=GLYPHS[row.icon], fill=FG if is_sel else "#d4d6de", font=(ICONS, 12))

        x = self.px(48)
        pad_r = self.px(14)
        enter_space = (self.enter_w + self.px(8)) if is_sel else 0
        right_edge = self.list_w - pad_r

        if row.path:
            room = right_edge - x - enter_space
            c.create_text(x, mid_y - self.px(9), anchor="w", fill=FG, font=self.name_font,
                          text=fit_text(row.title, self.name_font, room))
            c.create_text(x, mid_y + self.px(10), anchor="w", fill="#b4b8c7" if is_sel else DIM, font=self.path_font,
                          text=fit_text(row.detail, self.path_font, room))
        else:
            if row.app and row.detail:
                right_label, nick = "App", row.detail
            else:
                right_label, nick = row.detail, ""
            side = (self.path_font.measure(right_label) + self.px(12)) if right_label else 0
            nick_w = (self.nick_font.measure(nick) + self.px(14)) if nick else 0
            nick_space = (nick_w + self.px(8)) if nick else 0
            room = right_edge - x - enter_space - side - nick_space
            title = fit_text(row.title, self.name_font, max(self.px(40), room))
            c.create_text(x, mid_y, anchor="w", fill=FG, font=self.name_font, text=title)
            if nick:
                nx = x + self.name_font.measure(title) + self.px(8)
                c.create_image(nx, mid_y, anchor="w", image=self.get_nick_img(nick_w, is_sel))
                c.create_text(nx + nick_w // 2, mid_y, text=nick, fill="#d7dceb" if is_sel else DIM,
                              font=self.nick_font)
            if right_label:
                c.create_text(right_edge - enter_space, mid_y, anchor="e",
                              fill="#c8ccd8" if is_sel else DIM, font=self.path_font, text=right_label)

        if is_sel:
            ex = right_edge - self.enter_w
            c.create_image(ex, mid_y, anchor="w", image=self.enter_img)
            c.create_text(ex + self.enter_w // 2, mid_y, text="↵", fill=FG, font=self.enter_font)

        self.hits.append((0, y, self.list_w, y + h, i))
        return y + h + self.px(2)

    def draw_rows(self):
        """Redraw the detached Liquid Glass sheet below the pill."""
        self.sync_chrome()
        c = self.list
        c.delete("all")
        self.hits = []
        if not self.rows or self.waiting:
            if self.win.state() == "normal":
                self.fit()
            else:
                self.sheet.withdraw()
            return

        y = 0
        idle = not self.request_text() and not self.fixing
        if idle:
            chips = [(i, r) for i, r in enumerate(self.rows) if r.icon in (suggest.SCHEDULE, suggest.LIST)]
            rest = [(i, r) for i, r in enumerate(self.rows) if r.icon not in (suggest.SCHEDULE, suggest.LIST)]
            if chips:
                chip_h = self.px(CHIP_H)
                cx = 0
                gap_x, gap_y = self.px(8), self.px(6)
                for i, row in chips:
                    cw = min(self.list_w, self.px(14) + self.px(20) + self.chip_font.measure(row.title) + self.px(14))
                    if cx > 0 and cx + cw > self.list_w:
                        cx = 0
                        y += chip_h + gap_y
                    state = "sel" if i == self.pick else "hover" if i == self.hover_idx else "normal"
                    c.create_image(cx, y, anchor="nw", image=self.get_chip_img(cw, state))
                    c.create_text(cx + self.px(20), y + chip_h // 2, text=GLYPHS[row.icon],
                                  fill=FG if state == "sel" else "#d6d9e2", font=(ICONS, 11))
                    c.create_text(cx + self.px(34), y + chip_h // 2, anchor="w", fill=FG,
                                  font=self.chip_font, text=fit_text(row.title, self.chip_font, cw - self.px(44)))
                    self.hits.append((cx, y, cx + cw, y + chip_h, i))
                    cx += cw + gap_x
                y += chip_h + (self.px(10) if rest else 0)
            if rest:
                c.create_text(self.px(12), y + self.px(SECTION_H) // 2, anchor="w", text="RECENT",
                              fill="#787c8c", font=self.section_font)
                y += self.px(SECTION_H)
                for i, row in rest:
                    y = self._draw_row(c, i, row, y)
        else:
            show_sections = bool(self.request_text() and not self.fixing)
            last_sec = None
            for i, row in enumerate(self.rows):
                if show_sections:
                    sec = SECTION_NAMES.get(row.icon)
                    if sec and sec != last_sec:
                        last_sec = sec
                        c.create_text(self.px(12), y + self.px(SECTION_H) // 2, anchor="w", text=sec,
                                      fill="#787c8c", font=self.section_font)
                        y += self.px(SECTION_H)
                y = self._draw_row(c, i, row, y)

        c.configure(height=max(1, y))
        if self.win.state() == "normal":
            self.fit()

    def _hit_at(self, x, y):
        for x0, y0, x1, y1, idx in self.hits:
            if x0 <= x <= x1 and y0 <= y <= y1:
                return idx
        return -1

    def motion(self, event):
        idx = self._hit_at(event.x, event.y)
        if idx != self.hover_idx:
            self.hover_idx = idx
            self.draw_rows()

    def leave(self, _event):
        if self.hover_idx != -1:
            self.hover_idx = -1
            self.draw_rows()

    def move(self, step):
        self.refresh()
        if self.rows:
            start = self.pick if self.pick >= 0 or step > 0 else 0
            self.pick = (start + step) % len(self.rows)
            self.draw_rows()
        return "break"

    def click(self, event):
        idx = self._hit_at(event.x, event.y)
        if idx >= 0:
            self.pick = idx
            self.submit()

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
