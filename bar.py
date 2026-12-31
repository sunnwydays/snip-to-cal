"""The bar: Alt+Space, F15 or the forward mouse button opens a true Liquid Glass pill over any window, Enter sends it, focus goes back, a card shows the result.

Runs inside tray.py. tkinter stays on the main thread; the hotkey and requests use their own threads.
"""
import array
import ctypes
import dataclasses
import datetime as dt
import io
import itertools
import math
import re
import threading
import time
import tkinter as tk
import wave
import winsound
from ctypes import wintypes

import win32api
import win32clipboard
import win32con
import win32gui
import win32ui
from PIL import Image, ImageDraw

import actions
import agents
import ai_usage
import bookmarks
import connectors
import corrections
import discord_chats
import mishearings
import muse
import pcstats
import pointing
import reminders
import retries
import router
import shortcuts
import suggest
import voice_commands
import voice_dismiss
import watch_cards
import windows
from glass import (AT_ONCE, BADGE_SIZE, BODY_SIZE, CAPTION_SIZE, CONTROL_GAP, DIM, HOVER_MS, PANEL_RADIUS, PRIMARY,
                   SECONDARY, WARN, Card, LayeredWindow, LiveBackdrop, SHADOW_PAD, capture_behind, capture_monitor,
                   draw_glass_pill, draw_icon, fit_text_gdi, gdi_font, glass_surface, load_fonts, make_dpi_aware,
                   render_gdi_texts, scale_of, steady_ops, steady_width, clusters)

HOTKEYS = {"Alt+Space": (win32con.MOD_ALT, win32con.VK_SPACE), "F15": (0, win32con.VK_F15)}
MOUSE_BUTTON = 2        # the forward side button does what a hotkey does (1 is back, None is neither)
DICTATE = (win32con.VK_LWIN, 0xC0)     # Win+`, Wispr Flow's hands-free shortcut. None: opening the bar doesn't start it
MOD_NOREPEAT = 0x4000
UNUSED_KEY = 0xE8           # a key code no app reacts to
WM_BUTTON = win32con.WM_APP     # our own message: the mouse button was pressed
WM_XBUTTONDOWN, WM_XBUTTONUP = 0x20B, 0x20C     # not in win32con
WIDTH = 680                 # sizes are at 100% scaling
PILL_H = 60                 # true semicircular pill (radius = 30)
GAP = 10                    # gap between the pill and detached results sheet
ROW, TALL_ROW = 42, 54      # one and two line rows
CHIP_H = 34                 # idle quick-action pill height
KEY_H = 26                  # line of shortcuts under the recent requests
SECTION_H = 22              # uppercase section label height
HOLD_MS = 150               # the bar waits this long for a card that is nearly ready, before a loading card replaces it
READY_MS = 150              # after the bar opens, once it is drawn, it gets likely answers ready
INSTANT_S = 3               # without Haiku, answers this quick show where the bar was, slower ones in the corner
SILENT_S = 1                # a success this quick, where you're already looking, makes no sound
PLAYER_EVERY_MS = 1000      # how often a media card asks the app where it is
WHEEL_MS = 150              # scrolling on a media card is sent as one skip once it pauses this long
SCROLLED_MS = 1200          # how long it then shows how far you scrolled
COPIED_MS = 1500            # how long a pinned card's Copy button says "Copied"
TROUBLE_MS = 4000           # how long a media card says what went wrong
PLAYER_PRESS_S = 3          # a press on a media card keeps it up at least this long
PLAYER_SETTLE_S = 0.7       # an app takes this long to report a press
PLAYER_GONE_S = 10          # a media card unpins itself when nothing is left to control, and closes after this
QUICK_CARD_S = 1            # time fully visible after the entrance animation
LEARNED_S = 10              # how long the card about something it learned by itself stays, to undo it
SEND_TICK_MS = 100      # how often a message's countdown looks at the clock
CORNER_S = 8                # least time in the corner, where you may not be looking when it comes
DOCK_MS = 5000              # an answer where the bar was moves to the corner after this
REMINDER_CHECK_MS = 1000
MAX_POPUP = 4           # reminders on the popup at once
AI_ALERT_MS = 500
AI_ALERT_CARD_S = 7
AI_ALERT_LINGER_S = 0.4
AI_PRESENCE_REFRESH_S = 60
AI_REFRESH_MS = 5 * 60 * 1000
MAX_AI_ALERTS = 4
CIRCLE_MS = 40          # how often the circle looks at the mouse, Esc and the window
TIMER_MS = 60           # how often the countdown looks at the clock and the mouse
TIMER_CARD_S = 5        # a new timer or reminder's card shows this long, then shrinks to a pill
TIMER_LINGER_S = 0.35   # it stays open this long after the mouse leaves
TYPING_PAUSE_MS = 250       # wait before searching files as you type
CARET_BLINK_MS = 530
ACCENT = (164, 210, 255, 255)    # the name of the shortcut that is on, and the letters that turn one on
OUR_KEYS = 0x4A525653       # marks keys that press_for_hooks sends
DICTATED_MS = 150           # dictated text shows this long before it is sent
VOICE_DISMISS_S = 10        # seconds to listen from first display, 0 disables it
LOCAL_COMMANDS = True       # while the bar is open, voice_commands.py listens for short commands beside Wispr Flow
SECTION_NAMES = {suggest.APP: "APPS", suggest.FILE: "FILES", suggest.FOLDER: "FILES",
                 suggest.ASK: "ACTIONS", suggest.WEB: "ACTIONS", suggest.PLACE: "ACTIONS"}
# These may list files to pick from, so the bar stays open until the answer is in.
PIN_HOVER = -2          # hover_idx on the file list's pin, which is no row
MAY_LIST_FILES = re.compile(r"\b(find|where|search|look for|locate|show|open)\b", re.I)


def only_confirms(result):
    """A success with nothing to read or press, so a glance is enough. A short answer sets info, so it isn't one."""
    return (result.ok and 0 < result.seconds <= 5
            and not (result.buttons or result.entries
                     or not all(isinstance(it, actions.Done) for it in result.items)
                     or (result.items and result.undo)      # time to reach the undo arrow
                     or result.body or result.files or result.info
                     or result.copy or result.notes or result.saved or result.guess))


def set_focus(hwnd):
    """Bring a window to the front. Windows allows it because our hotkey or bar had the last key press."""
    try:
        win32gui.SetForegroundWindow(hwnd)
        return True
    except win32gui.error:
        return False


def press_keys(*keys, mark=0):
    """mark is a number that hooks can tell these presses by."""
    for key in keys:
        win32api.keybd_event(key, win32api.MapVirtualKey(key, 0), 0, mark)
    for key in reversed(keys):
        win32api.keybd_event(key, win32api.MapVirtualKey(key, 0), win32con.KEYEVENTF_KEYUP, mark)


def held(*keys):
    return any(win32api.GetAsyncKeyState(key) & 0x8000 for key in keys)


def clicked_now(*keys):
    """Whether any went down since this was last asked, even if it is up again."""
    return any([win32api.GetAsyncKeyState(key) & 1 for key in keys])


_esc = threading.Lock()             # whoever has Esc as a hotkey: a card, or press_unseen for a moment
_esc_wanted = threading.Event()     # press_unseen is waiting for it, so the card lets go


def keep_esc(stop, pressed):
    """Until stop is set, Esc is ours and no window sees it. pressed is set when it is pressed. Run on a thread."""
    user32, msg = ctypes.windll.user32, wintypes.MSG()
    while not stop.is_set():
        if _esc_wanted.is_set() or not _esc.acquire(blocking=False):
            time.sleep(0.01)
            continue
        try:
            if not user32.RegisterHotKey(None, 1, MOD_NOREPEAT, win32con.VK_ESCAPE):
                return      # another app has it. The card still sees the key go down
            try:
                while not (stop.is_set() or _esc_wanted.is_set()):
                    if user32.PeekMessageW(ctypes.byref(msg), None, win32con.WM_HOTKEY, win32con.WM_HOTKEY,
                                           win32con.PM_REMOVE):
                        pressed.set()
                    time.sleep(0.01)
            finally:
                user32.UnregisterHotKey(None, 1)
        finally:
            _esc.release()


def press_unseen(key):
    """Press a key that keyboard hooks such as Wispr Flow's see, but the window in front doesn't. False if it's taken.

    For a moment it is our hotkey: hooks get a key first, then Windows gives it to
    the hotkey's owner. The window still sees the key go up, which almost nothing reacts to.
    Call it from a short-lived thread: it waits for the key to arrive, and tkinter drops hotkey messages.
    """
    _esc_wanted.set()
    while not _esc.acquire(timeout=0.05):
        _esc_wanted.set()
    try:
        return _press_unseen(key)
    finally:
        _esc_wanted.clear()
        _esc.release()


def _press_unseen(key):
    user32 = ctypes.windll.user32
    if not user32.RegisterHotKey(None, 1, MOD_NOREPEAT, key):
        return False
    try:
        press_keys(key)
        msg, end = wintypes.MSG(), time.time() + 1      # letting go of it too early would let the key through
        while time.time() < end:
            if user32.PeekMessageW(ctypes.byref(msg), None, win32con.WM_HOTKEY, win32con.WM_HOTKEY, win32con.PM_REMOVE):
                break
            time.sleep(0.002)
    finally:
        user32.UnregisterHotKey(None, 1)
    return True


def taken(modifiers, key):
    """Whether another app has this shortcut."""
    user32 = ctypes.windll.user32
    if not user32.RegisterHotKey(None, 1, modifiers | MOD_NOREPEAT, key):
        return True
    user32.UnregisterHotKey(None, 1)
    return False


def press_for_hooks(*keys):
    """Press a shortcut that only keyboard hooks such as Wispr Flow's see: no window, and no app that has the shortcut.

    Our own hook passes each key on to the other hooks, then stops it there, before Windows looks for a shortcut.
    Call it from a short-lived thread: the hook needs a message loop.
    """
    user32 = ctypes.WinDLL("user32")        # our own copy, so the argument types stay here
    proc_type = ctypes.WINFUNCTYPE(wintypes.LPARAM, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, proc_type, wintypes.HINSTANCE, wintypes.DWORD]
    user32.SetWindowsHookExW.restype = wintypes.HHOOK
    user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallNextHookEx.restype = wintypes.LPARAM
    user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    left = [2 * len(keys)]      # each goes down and up

    def seen(code, event, data):
        passed = user32.CallNextHookEx(None, code, event, data)
        # data points at KBDLLHOOKSTRUCT: key, scan code, flags, time, then the mark. Yours go through untouched
        if code >= 0 and ctypes.cast(data + 16, ctypes.POINTER(ctypes.c_size_t))[0] == OUR_KEYS:
            left[0] -= 1
            return 1
        return passed

    proc = proc_type(seen)
    hook = user32.SetWindowsHookExW(win32con.WH_KEYBOARD_LL, proc, win32api.GetModuleHandle(None), 0)
    if not hook:
        return
    try:
        press_keys(*keys, mark=OUR_KEYS)
        msg, end = wintypes.MSG(), time.time() + 1
        while left[0] and time.time() < end:
            user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, win32con.PM_REMOVE)
            time.sleep(0.002)
    finally:
        user32.UnhookWindowsHookEx(hook)


def press_dictate():
    """Press Wispr Flow's shortcut. While Windows Terminal is open it has Win+` too, and would drop down over the bar."""
    mods = {win32con.VK_LWIN: win32con.MOD_WIN, win32con.VK_CONTROL: win32con.MOD_CONTROL,
            win32con.VK_MENU: win32con.MOD_ALT, win32con.VK_SHIFT: win32con.MOD_SHIFT}
    (press_for_hooks if taken(sum(mods[k] for k in DICTATE[:-1]), DICTATE[-1]) else press_keys)(*DICTATE)


def hook_button(button):
    """Post WM_BUTTON to this thread when a side button is pressed, and keep the click from other apps.

    A low-level hook sees all mouse input before any window does. The thread that sets it must run a message loop.
    """
    user32 = ctypes.WinDLL("user32")        # our own copy, so the argument types stay here
    proc_type = ctypes.WINFUNCTYPE(wintypes.LPARAM, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, proc_type, wintypes.HINSTANCE, wintypes.DWORD]
    user32.SetWindowsHookExW.restype = wintypes.HHOOK
    user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallNextHookEx.restype = wintypes.LPARAM
    thread = win32api.GetCurrentThreadId()

    def seen(code, event, data):
        if code >= 0 and event in (WM_XBUTTONDOWN, WM_XBUTTONUP):
            # data points at MSLLHOOKSTRUCT: x, y, then mouseData with the button in its high half
            if ctypes.cast(data, ctypes.POINTER(wintypes.DWORD))[2] >> 16 == button:
                if event == WM_XBUTTONDOWN:              # only post: a slow hook gets dropped by Windows
                    user32.PostThreadMessageW(thread, WM_BUTTON, 0, 0)
                return 1
        return user32.CallNextHookEx(None, code, event, data)

    proc = proc_type(seen)
    user32.SetWindowsHookExW(win32con.WH_MOUSE_LL, proc, win32api.GetModuleHandle(None), 0)
    return proc


def tone(ok, notes=None):
    """Two quiet notes: up for done, down for a problem."""
    rate, notes = 22050, notes or ((660, 880) if ok else (440, 330))
    data = array.array("h")
    for hz in notes:
        n = int(rate * 0.09)
        data.extend(int(5000 * math.sin(math.pi * i / n) * math.sin(2 * math.pi * hz * i / rate)) for i in range(n))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", ""))
        w.writeframes(data.tobytes())
    threading.Thread(target=winsound.PlaySound, args=(buf.getvalue(), winsound.SND_MEMORY), daemon=True).start()


def char_index(text, i):
    """A position in tkinter's entry as one in the Python string. tkinter counts most emoji as two."""
    return len(text.encode("utf-16-le")[:2 * i].decode("utf-16-le", "ignore"))


def tk_index(text, n):
    return len(text[:n].encode("utf-16-le")) // 2


class Bar:
    def __init__(self, handle=router.handle):
        self.handle = handle
        self.prev = None        # window to give focus back to
        self.request = 0        # goes up per request; an answer to an older one never reopens the bar
        self.waiting = False
        self._quick_control = False
        self.sent = ""          # the latest request's text
        self.escaped_at = 0     # when the bar last took an Esc, which the card must leave alone
        self.left_at = 0        # when you last clicked away from one that was still going
        self.rows, self.pick = [], -1       # pick: the selected row, -1 for none
        self.recent_expanded = False
        self.hover_idx = -1
        self.hover_btn = None
        self._sheet_pressed = self._pill_pressed = None
        self.hits = []          # (x0, y0, x1, y1, row_index) in sheet layered-window coords
        self.typed = 0          # goes up per edit, so late file results for older text are dropped
        self.stale = False      # the text changed but the rows haven't yet
        self.fixing = None      # the phrase whose app is being chosen, after "Wrong app"
        self.correcting = None  # the log row being corrected, after "Wrong" or "Fix"
        self.dictating = None   # the clipboard's number when Wispr Flow was started, until its text arrives
        self._filling = False   # true while pre-filling the box, so heard()/word_by_word() leave it alone
        self._pasted = False    # true when a paste came from a newer clipboard (Wispr Flow over a selection)
        self.shortcut = None    # the one that is on, e.g. after "yt" and Space
        self.people = None      # your Discord chats while that shortcut is on: a list, or why there is none
        self.picked = ""        # what was typed when one was picked, which Backspace brings back
        self.shortcut_typed = ""    # what was typed to turn it on, which Backspace brings back
        self.before = ""        # the text before the latest edit
        self.length = 0         # of the text before the latest edit
        self.sending = None     # the timer that sends dictated text
        self.listening = False  # our presses of the shortcut have left Wispr Flow recording
        self.commands = voice_commands.Listener(lambda words: self.root.after(0, self._command_heard, words))
        self.fix_hits = []      # the "Fix" pills beside recent requests, like hits
        self.edit_hits = []     # the "Edit" pills left of "Fix" beside recent requests
        self.quick = suggest.TypedFiles()
        self.card = None
        self.voice_card = None
        self.pins = []          # cards you pinned, bottom of the corner first; unpinned ones stay until they close
        self.outgoing = []      # cards of messages about to be sent, and how that went
        self.found = None       # the result whose files are listed in the bar, for their pin
        self.pin_hit = None     # that pin, in the sheet
        self.popup = None       # the card for reminders that are due
        self.popup_rows = []    # [(id, due)] on it
        self.late = {}          # id -> whether it was late when it first showed
        self.countdown = None   # the card for timers and reminders still to come, or their pill
        self.counting = None    # what is on it, to know when to redraw
        self.small = False      # it is the pill
        self.hidden = set()     # ones you hid from the screen; they still go off
        self.seen_timers = set()
        self.open_until = 0     # that card is full size until then
        self.running = []       # [(id, time left or time)] of everything still to come
        self.made = {}          # id -> the request that set it, for "Wrong"
        self.ai_alert = None    # corner card/pill for agent done/needs-input alerts
        self.ai_alert_state = None
        self.ai_alert_small = False
        self.ai_alert_open_until = 0
        self.ai_alert_seen = {}
        self.ai_alert_inited = False
        self.ai_dismissed = ai_usage.load_dismissed() if ai_usage.available() else {}
        self._ai_presence_at = 0
        self.watches = watch_cards.WatchCards(self, tone)
        self.retries = retries.Tracker(lambda s, fn: self.root.after(int(s * 1000), fn), self._in_background,
                                       self.show_learned, undone=retries.taken_back(router._logged))
        self.learned = None     # the card that says what it saved by itself
        self.learned_save = None    # that save
        self.swaps = mishearings.Swaps()    # words dictation gets wrong
        self.editing = None     # the prompt as Edit prompt put it in the box, until it is sent
        self.swapped = None     # the card that says a dictation fix was saved
        self.on_timers = None   # tray.py sets it: what to show on hovering the tray icon
        self.tooltip = ""
        self.sent_at, self.sent_middle = 0, False
        self.x, self.y = 0, 0
        self._scroll_x = 0
        self._caret_on = True
        self._caret_timer = None
        self._has_focus = True
        self._clear_hit = None
        self._clear_hover = False
        self._text_box = (0, 0, 0, 0)
        self.asked = None       # {agent, question, project} while the text is a question for an agent
        self.shot = None        # the screen from before the bar opened, for those questions
        self._thumb = None
        self._shot_hit = None   # the thumbnail's x
        self._shot_hover = False

        make_dpi_aware()
        load_fonts()
        self.root = tk.Tk()
        self.root.withdraw()
        self._live = LiveBackdrop(self.root, self._area, self._backdrop_changed,
                                  lambda: self.pill_lw.animating() or self.sheet_lw.animating())
        capture_behind(0, 0, 1, 1)      # the first grab is slow, so do it before the bar is needed
        self.scale = scale_of(self.root)
        self.width = self.px(WIDTH)
        self.pill_h = self.px(PILL_H)
        self.pad = 20    # the pill's tighter shadow keeps each keystroke bitmap small

        # Gamma-lifted Inter fonts matching V2 Liquid Glass typography
        self.f_input = gdi_font("display", self.px(20))
        self.f_name = gdi_font("regular", self.px(BODY_SIZE))
        self.f_name_sel = gdi_font("semibold", self.px(BODY_SIZE))
        self.f_path = gdi_font("regular", self.px(CAPTION_SIZE))
        self.f_key = gdi_font("semibold", self.px(CAPTION_SIZE))    # a shortcut's letters, inside its name
        self.f_chip = gdi_font("regular", self.px(13))
        self.f_section = gdi_font("semibold", self.px(11))
        self.f_nick = gdi_font("regular", self.px(11))
        self.f_badge = gdi_font("regular", self.px(CAPTION_SIZE))

        # ---- top floating Liquid Glass pill window
        self.pill_lw = LayeredWindow(self.root, no_focus_flag=False)
        self.win = self.pill_lw.win
        self.text = tk.StringVar(self.root)
        # Hidden native Entry preserves full keyboard/IME/dictation/clipboard behavior
        self.entry = tk.Entry(self.win, textvariable=self.text, bd=0, relief="flat", highlightthickness=0)
        self.entry.place(x=-200, y=0, width=10, height=10)
        self.text.trace_add("write", lambda *_: self.edited())

        self.win.bind("<Motion>", self._pill_motion)
        self.win.bind("<Leave>", self._pill_leave)
        self.win.bind("<Button-1>", self._pill_press)
        self.win.bind("<ButtonRelease-1>", self._pill_click)

        # Keyboard bindings on the hidden Entry
        self.entry.bind("<Return>", self.submit)
        self.entry.bind("<Escape>", self.escape)
        self.entry.bind("<<Paste>>", self._on_paste)
        self.entry.bind("<KeyPress>", self._on_key)
        self.entry.bind("<Control-BackSpace>", lambda e: self.delete_word(-1))
        self.entry.bind("<Control-Delete>", lambda e: self.delete_word(1))
        self.entry.bind("<space>", lambda e: self.shortcut_key())
        self.entry.bind("<Tab>", lambda e: self.pick_person() or self.shortcut_key() or self.edit_selected() or "break")
        self.entry.bind("<BackSpace>", lambda e: self.shortcut_off() or self.delete_emoji(-1))
        self.entry.bind("<Delete>", lambda e: self.delete_emoji(1))
        self.entry.bind("<Left>", lambda e: self.step_emoji(-1))
        self.entry.bind("<Right>", lambda e: self.step_emoji(1))
        self.entry.bind("<Shift-Left>", lambda e: self.step_emoji(-1, select=True))
        self.entry.bind("<Shift-Right>", lambda e: self.step_emoji(1, select=True))
        self.entry.bind("<Down>", lambda e: self.move(1))
        self.entry.bind("<Up>", lambda e: self.move(-1))
        self.entry.bind("<FocusIn>", self._on_focus_in)
        self.entry.bind("<FocusOut>", self._on_focus_out)
        for ev in ("<KeyRelease>", "<Home>", "<End>", "<Control-a>"):
            self.entry.bind(ev, lambda e: self.root.after_idle(self._cursor_moved))

        # around what to click. Clicks go through it, and it never takes focus
        self.circle_lw = LayeredWindow(self.root, no_focus_flag=True, click_through=True)
        self.circled = None     # (x0, y0, x1, y1) it covers while it is up, which cards keep clear of

        actions.before_snip = self.clear_screen

        # ---- detached floating Liquid Glass results sheet (never steals focus)
        self.sheet_lw = LayeredWindow(self.root, no_focus_flag=True)
        self.sheet = self.sheet_lw.win
        self.sheet.bind("<Button-1>", self._sheet_press)
        self.sheet.bind("<ButtonRelease-1>", self.click)
        self.sheet.bind("<Motion>", self.motion)
        self.sheet.bind("<Leave>", self.leave)

    def px(self, n):
        return int(round(n * self.scale))

    # ---- caret

    def _on_focus_in(self, _e=None):
        self._has_focus = True
        self._reset_caret()

    def _on_focus_out(self, _e=None):
        self._has_focus = False
        if self._caret_timer:
            self.root.after_cancel(self._caret_timer)
            self._caret_timer = None
        if self.pill_lw.shown:
            self.render_pill(show=False)
        # Was it you (a click or Alt+Tab), or an app opening? Only known while the button is still down
        you = held(win32con.VK_LBUTTON, win32con.VK_RBUTTON, win32con.VK_MBUTTON, win32con.VK_MENU)
        # Wait for Windows to finish moving focus before asking where it went
        self.root.after(50, self._close_if_left, you)

    def _close_if_left(self, you=False):
        """Clicking or switching anywhere outside the bar hides it. A request that was sent carries on."""
        if self.pill_lw.shown and win32gui.GetForegroundWindow() not in (self.pill_lw.hwnd, self.sheet_lw.hwnd):
            filling_in = self.waiting and self.asked
            left = self.waiting and you
            if left:
                self.left_at = time.time()
            self.close(give_back=False)
            if filling_in:  # VS Code is in front now, but its chat takes a few seconds to load
                self.show_card(actions.Result(f"Filling in {filling_in['agent']}…", seconds=90), pending=True, size="")
            elif left and not self._quick_control:
                self.show_card(actions.Result(self.sent, seconds=30), pending=True, size=self.sent_size)

    def _cursor_moved(self):
        self._reset_caret()

    def _reset_caret(self):
        if self._caret_timer:
            self.root.after_cancel(self._caret_timer)
            self._caret_timer = None
        self._caret_on = True
        if self.pill_lw.shown:
            self.render_pill(show=False)
            if not self.waiting and self._has_focus:
                self._caret_timer = self.root.after(CARET_BLINK_MS, self._blink_caret)

    def _blink_caret(self):
        self._caret_timer = None
        if not self.pill_lw.shown or self.waiting or not self._has_focus:
            return
        self._caret_on = not self._caret_on
        self.render_pill(show=False)
        self._caret_timer = self.root.after(CARET_BLINK_MS, self._blink_caret)

    # ---- rendering

    def render_pill_image(self, backdrop=None, bg_offset=(0, 0)):
        """Render the true semicircular Liquid Glass search pill RGBA image."""
        w, h, pad = self.width, self.pill_h, self.pad
        canvas, pad = glass_surface(w, h, h // 2, backdrop=backdrop, pad=pad, bg_offset=bg_offset)

        # Left calm frosted circular orb (NO focus glow/pulse)
        orb_sz = self.px(36)
        orb_x = pad + self.px(14)
        orb_y = pad + (h - orb_sz) // 2
        draw_glass_pill(canvas, orb_x, orb_y, orb_sz, orb_sz, orb_sz // 2,
                        fill=(255, 255, 255, 26), border=(255, 255, 255, 56), top_sheen=(255, 255, 255, 100))
        ocx, ocy = orb_x + orb_sz // 2, orb_y + orb_sz // 2
        thinking = self.waiting and not self._quick_control
        self.pill_lw.spinner = (ocx, ocy, self.px(8), max(2, self.px(2))) if thinking else None
        if not thinking:
            draw_icon(canvas, self.shortcut.icon if self.shortcut else "search", ocx, ocy, self.px(16), color=(255, 255, 255, 232))

        # Right-side controls (NO Alt+Space hint!)
        text_ops = []
        text = self.text.get()
        right_reserve = 0
        self._clear_hit = self._shot_hit = None
        if thinking:
            lbl = "Thinking…"
            lw = self.f_badge.measure(lbl) + self.px(22)
            lh = self.px(26)
            lx = pad + w - self.px(16) - lw
            ly = pad + (h - lh) // 2
            draw_glass_pill(canvas, lx, ly, lw, lh, lh // 2,
                            fill=(255, 255, 255, 26), border=(255, 255, 255, 48), top_sheen=(255, 255, 255, 80))
            text_ops.append((lx + (lw - self.f_badge.measure(lbl)) // 2,
                             ly + (lh - self.f_badge.height) // 2, lbl, self.f_badge, (255, 255, 255, 210)))
            right_reserve = lw + self.px(12)
        elif (text or self.shortcut) and not self.waiting:
            csz = self.px(24)
            cx = pad + w - self.px(18) - csz
            cy = pad + (h - csz) // 2
            down = self._clear_hover and self._pill_pressed == "clear"
            draw_glass_pill(canvas, cx, cy, csz, csz, csz // 2,
                            fill=(255, 255, 255, 90 if down else 58 if self._clear_hover else 34),
                            border=(255, 255, 255, 88 if self._clear_hover else 50),
                            top_sheen=(255, 255, 255, 90))
            draw_icon(canvas, "clear", cx + csz // 2, cy + csz // 2, self.px(11),
                      color=(255, 255, 255, 245))
            self._clear_hit = (cx, cy, cx + csz, cy + csz)
            right_reserve = csz + self.px(14)
            self._shot_hit = None
            if self.asked and self.shot and agents.wants_screen(self.asked["question"]):
                right_reserve += self._draw_thumb(canvas, cx - self.px(16), pad + h // 2)

        # Clipped input text area (drawn with smooth 2x-supersampled Inter)
        tx0 = orb_x + orb_sz + self.px(14)
        tx1 = pad + w - self.px(20) - right_reserve
        if self.shortcut:
            label = fit_text_gdi(self.shortcut.label, self.f_input, self.px(240))
            text_ops.append((tx0, pad + (h - self.f_input.height) // 2, label, self.f_input, ACCENT))
            tx0 += self.f_input.measure(label) + self.px(12)
            line_h, line_w = self.px(22), max(1, int(round(self.scale)))
            line_y = pad + (h - line_h) // 2
            ImageDraw.Draw(canvas).rectangle((tx0, line_y, tx0 + line_w - 1, line_y + line_h), fill=ACCENT[:3] + (120,))
            tx0 += line_w + self.px(12)
        avail_w = max(self.px(60), tx1 - tx0)
        self._text_box = (tx0, pad, tx1, pad + h)
        clip_rect = (tx0, pad, tx1, pad + h)

        flh = self.f_input.height
        ty = pad + (h - flh) // 2
        caret_d = ImageDraw.Draw(canvas)
        cw = max(1, int(round(self.scale)))
        cy0 = pad + (h - self.px(22)) // 2
        cy1 = cy0 + self.px(22)

        if not text:
            hint = f"Which app is “{self.fixing}”?" if self.fixing else \
                "What did you mean?" if self.correcting else \
                self.shortcut.hint if self.shortcut else "What do you need?"
            text_ops.append((tx0 + cw + self.px(5), ty, hint, self.f_input, SECONDARY, clip_rect))
            self._scroll_x = 0
            if not self.waiting and self._caret_on and self._has_focus:
                caret_d.rectangle((tx0, cy0, tx0 + cw - 1, cy1), fill=(255, 255, 255, 232))
        else:
            caret_idx = char_index(text, self.entry.index("insert"))
            caret_x_raw = self.f_input.measure(text[:caret_idx])
            if caret_x_raw - self._scroll_x > avail_w - self.px(4):
                self._scroll_x = caret_x_raw - (avail_w - self.px(4))
            if caret_x_raw < self._scroll_x:
                self._scroll_x = caret_x_raw
            self._scroll_x = max(0, self._scroll_x)

            # Selection highlight
            try:
                if self.entry.selection_present():
                    s0 = char_index(text, self.entry.index("sel.first"))
                    s1 = char_index(text, self.entry.index("sel.last"))
                    sx0 = max(tx0, tx0 + self.f_input.measure(text[:s0]) - self._scroll_x)
                    sx1 = min(tx1, tx0 + self.f_input.measure(text[:s1]) - self._scroll_x)
                    if sx1 > sx0:
                        sel_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
                        ImageDraw.Draw(sel_layer).rounded_rectangle(
                            (sx0 - 1, ty - 1, sx1 + 1, ty + flh + 1), 4, fill=(10, 132, 255, 140))
                        canvas.alpha_composite(sel_layer)
                        caret_d = ImageDraw.Draw(canvas)
            except tk.TclError:
                pass

            text_ops.append((tx0 - self._scroll_x, ty, text, self.f_input, PRIMARY, clip_rect))
            if not self.waiting and self._caret_on and self._has_focus:
                cx = tx0 + caret_x_raw - self._scroll_x
                if tx0 <= cx <= tx1:
                    caret_d.rectangle((cx, cy0, cx + cw - 1, cy1), fill=(255, 255, 255, 232))

        return render_gdi_texts(canvas, text_ops)

    def _draw_thumb(self, canvas, right, cy):
        """The screenshot that goes with the question, with an x to leave it out. Returns the room it takes."""
        px, tw, th = self.px, *self._thumb.size
        x, y = right - tw, cy - th // 2
        canvas.paste(self._thumb, (x, y), self._thumb)
        draw_glass_pill(canvas, x, y, tw, th, px(7), fill=(255, 255, 255, 0), border=(255, 255, 255, 110))
        sz = px(18)
        bx, by = right - sz + px(6), y - px(6)
        red = (155, 38, 38, 255) if self._pill_pressed == "shot" else (200, 60, 60, 255)
        draw_glass_pill(canvas, bx, by, sz, sz, sz // 2, border=(255, 255, 255, 130),
                        fill=red if self._shot_hover else (44, 48, 58, 245))
        draw_icon(canvas, "clear", bx + sz // 2, by + sz // 2, px(9), color=PRIMARY)
        self._shot_hit = (bx - px(3), by - px(3), bx + sz + px(3), by + sz + px(3))
        return tw + px(22)

    def render_sheet_image(self, backdrop=None, bg_offset=(0, 0)):
        """Render the detached 22px-rounded Liquid Glass results sheet RGBA image and update hitboxes."""
        if not self.rows or self.waiting:
            self.hits, self.fix_hits, self.edit_hits = [], [], []
            return None

        px = self.px
        w = self.width
        pad_x = px(10)
        pad_y = px(10)
        inner_w = w - pad_x * 2
        idle = not (self.request_text() or self.fixing or self.correcting or self.shortcut)

        # ---- Pass 1: measure height & compute layout operations
        ops = []
        y = pad_y
        if idle:
            timers = [(i, r) for i, r in enumerate(self.rows) if r.timer]
            rest = [(i, r) for i, r in enumerate(self.rows) if r.icon == suggest.RECENT]
            keys = [(i, r) for i, r in enumerate(self.rows) if r.shortcut]
            chips = [(i, r) for i, r in enumerate(self.rows)
                     if r.icon not in (suggest.RECENT, suggest.RECENT_TOGGLE) and not (r.shortcut or r.timer)]
            if chips:
                chip_h = px(CHIP_H)
                cx = 0
                gap_x, gap_y = px(CONTROL_GAP), px(6)
                for i, row in chips:
                    cw = min(inner_w, px(14) + px(20) + self.f_chip.measure(row.title) + px(16))
                    if cx > 0 and cx + cw > inner_w:
                        cx = 0
                        y += chip_h + gap_y
                    ops.append(("chip", i, row, cx, y, cw, chip_h))
                    cx += cw + gap_x
                y += chip_h + (px(10) if rest or timers else 0)
            if timers:
                ops.append(("section", "COMING UP", y))
                y += px(SECTION_H)
                for i, row in timers:
                    ops.append(("row", i, row, y, px(ROW)))
                    y += px(ROW) + px(2)
            if rest:
                ops.append(("section", "RECENT", y))
                for i, row in enumerate(self.rows):
                    if row.icon == suggest.RECENT_TOGGLE:
                        ops.append(("toggle", i, row, y))
                y += px(SECTION_H)
                for i, row in rest:
                    rh = px(TALL_ROW if row.path else ROW)
                    ops.append(("row", i, row, y, rh))
                    y += rh + px(2)
            if keys:    # a quiet line at the bottom
                y += px(6)
                kx = 0
                for i, row in keys:
                    kw = self._key_width(row)
                    if kx and kx + kw > inner_w:
                        kx, y = 0, y + px(KEY_H)
                    ops.append(("key", i, row, kx, y, kw))
                    kx += kw + px(4)
                y += px(KEY_H)
        else:
            show_sections = bool(self.found) or bool(self.request_text()) \
                and not (self.fixing or self.correcting or self.shortcut)
            last_sec = None
            for i, row in enumerate(self.rows):
                if show_sections:
                    sec = "SHORTCUTS" if row.shortcut else SECTION_NAMES.get(row.icon)
                    if sec and sec != last_sec:
                        last_sec = sec
                        ops.append(("section", sec, y))
                        y += px(SECTION_H)
                rh = px(TALL_ROW if row.path or row.sub else ROW)
                ops.append(("row", i, row, y, rh))
                y += rh + px(2)

        if ops and ops[-1][0] == "row":
            y -= px(2)
        sheet_h = max(px(48), y + pad_y)
        self.pin_hit = None

        # ---- Pass 2: render onto Liquid Glass surface
        canvas, pad = glass_surface(w, sheet_h, px(PANEL_RADIUS), backdrop=backdrop, bg_offset=bg_offset)
        text_ops = []
        self.hits, self.fix_hits, self.edit_hits = [], [], []

        for op in ops:
            kind = op[0]
            if kind == "section":
                _, label, oy = op
                text_ops.append((pad + pad_x + px(12), pad + oy + (px(SECTION_H) - self.f_section.height) // 2,
                                 label, self.f_section, SECONDARY))
                if self.found and label == "FILES" and not self.pin_hit:
                    size = px(SECTION_H)
                    bx, by = pad + w - pad_x - px(6) - size, pad + oy
                    lit = self.hover_idx == PIN_HOVER
                    draw_glass_pill(canvas, bx, by, size, size, size // 2,
                                    fill=(255, 255, 255, 48 if lit else 22), border=(255, 255, 255, 76 if lit else 40))
                    draw_icon(canvas, "pin", bx + size // 2, by + size // 2, px(13),
                              color=(255, 255, 255, 245 if lit else 185))
                    self.pin_hit = (bx, by, bx + size, by + size)
            elif kind == "toggle":
                _, i, row, oy = op
                tw, th = self.f_badge.measure(row.title) + px(32), px(SECTION_H)
                tx, ty = pad + w - pad_x - px(6) - tw, pad + oy
                lit = i in (self.pick, self.hover_idx)
                color = SECONDARY if lit else (255, 255, 255, 160)
                text_ops.append((tx + px(8), ty + (th - self.f_badge.height) // 2,
                                 row.title, self.f_badge, color))
                caret = "chevron_up" if self.recent_expanded else "chevron_down"
                draw_icon(canvas, caret, tx + tw - px(12), ty + th // 2, px(13), color=color)
                self.hits.append((tx, ty, tx + tw, ty + th - 1, i))
            elif kind == "chip":
                _, i, row, cx_rel, oy, cw, ch = op
                cx0 = pad + pad_x + cx_rel
                cy0 = pad + oy
                is_sel = i == self.pick
                is_hov = not is_sel and i == self.hover_idx
                if self._sheet_pressed == ("row", i) and i == self.hover_idx:
                    fill, bdr, ts = (255, 255, 255, 78), (255, 255, 255, 110), (255, 255, 255, 60)
                elif is_sel:
                    fill, bdr, ts = (255, 255, 255, 62), (255, 255, 255, 108), (255, 255, 255, 130)
                elif is_hov:
                    fill, bdr, ts = (255, 255, 255, 42), (255, 255, 255, 76), (255, 255, 255, 105)
                else:
                    fill, bdr, ts = (255, 255, 255, 22), (255, 255, 255, 48), (255, 255, 255, 82)
                draw_glass_pill(canvas, cx0, cy0, cw, ch, ch // 2, fill=fill, border=bdr, top_sheen=ts)
                draw_icon(canvas, row.icon, cx0 + px(19), cy0 + ch // 2, px(14),
                          color=(255, 255, 255, 245 if is_sel else 218))
                lbl = fit_text_gdi(row.title, self.f_chip, cw - px(46))
                text_ops.append((cx0 + px(33), cy0 + (ch - self.f_chip.height) // 2,
                                 lbl, self.f_chip, (255, 255, 255, 248)))
                self.hits.append((cx0, cy0, cx0 + cw, cy0 + ch, i))
            elif kind == "key":
                _, i, row, x_rel, oy, kw = op
                x0, y0, kh, cap_h = pad + pad_x + x_rel, pad + oy, px(KEY_H), px(18)
                lit = i in (self.pick, self.hover_idx)
                if lit:
                    down = self._sheet_pressed == ("row", i)
                    draw_glass_pill(canvas, x0, y0, kw, kh, kh // 2, fill=(255, 255, 255, 60 if down else 34),
                                    border=(255, 255, 255, 60))
                color = PRIMARY if lit else (255, 255, 255, 165)
                tx, parts = x0 + px(12), row.shortcut.key_parts()
                if not parts:       # the letters aren't in the name, so they go in a keycap before it
                    cap_w, cap_y = self._cap_width(row), y0 + (kh - cap_h) // 2
                    draw_glass_pill(canvas, tx, cap_y, cap_w, cap_h, px(5), fill=(255, 255, 255, 18),
                                    border=(255, 255, 255, 40))
                    text_ops.append((tx + (cap_w - self.f_nick.measure(row.shortcut.key)) // 2,
                                     cap_y + (cap_h - self.f_nick.height) // 2, row.shortcut.key, self.f_nick, ACCENT))
                    tx += cap_w + px(6)
                for part, on in parts or [(row.title, False)]:
                    font = self.f_key if on else self.f_path
                    text_ops.append((tx, y0 + (kh - font.height) // 2, part, font, ACCENT if on else color))
                    tx += font.measure(part)
                self.hits.append((x0, y0, x0 + kw, y0 + kh, i))
            elif kind == "row":
                _, i, row, oy, rh = op
                rx0 = pad + pad_x
                ry0 = pad + oy
                is_sel = i == self.pick
                is_hov = not is_sel and i == self.hover_idx
                two_lines = row.path or row.sub
                rrad = px(15) if two_lines else rh // 2
                if self._sheet_pressed == ("row", i) and i == self.hover_idx:
                    draw_glass_pill(canvas, rx0, ry0, inner_w, rh, rrad,
                                    fill=(255, 255, 255, 70), border=(255, 255, 255, 92))
                elif is_sel:
                    draw_glass_pill(canvas, rx0, ry0, inner_w, rh, rrad,
                                    fill=(255, 255, 255, 50), border=(255, 255, 255, 78),
                                    top_sheen=(255, 255, 255, 96))
                elif is_hov:
                    draw_glass_pill(canvas, rx0, ry0, inner_w, rh, rrad,
                                    fill=(255, 255, 255, 24), border=(255, 255, 255, 36))

                bsz = px(BADGE_SIZE)
                bcx = rx0 + px(24)
                bcy = ry0 + rh // 2
                draw_glass_pill(canvas, bcx - bsz // 2, bcy - bsz // 2, bsz, bsz, bsz // 2,
                                fill=(255, 255, 255, 42 if is_sel else 24),
                                border=(255, 255, 255, 72 if is_sel else 42),
                                top_sheen=(255, 255, 255, 86))
                draw_icon(canvas, row.icon, bcx, bcy, px(14),
                          color=(255, 255, 255, 250 if is_sel else 218))

                tx = rx0 + px(48)
                right_edge = rx0 + inner_w - px(12)
                enter_w, enter_h = px(24), px(20)
                enter_space = (enter_w + px(8)) if is_sel else 0
                name_font = self.f_name_sel if is_sel else self.f_name

                if two_lines:
                    room = right_edge - tx - enter_space
                    nlh, plh = name_font.height, self.f_path.height
                    title = fit_text_gdi(row.title, name_font, room, middle=True)
                    sub = fit_text_gdi(row.sub or row.detail, self.f_path, room, middle=True)
                    block_h = nlh + px(2) + plh
                    top_y = bcy - block_h // 2
                    text_ops.append((tx, top_y, title, name_font, PRIMARY))
                    text_ops.append((tx, top_y + nlh + px(2), sub, self.f_path,
                                     SECONDARY))
                else:
                    if row.app and row.detail:
                        right_label, nick = "App", row.detail
                    else:
                        right_label, nick = row.detail, ""
                    wide = steady_width if row.timer else lambda text, font: font.measure(text)
                    side_w = (wide(right_label, self.f_path) + px(12)) if right_label else 0
                    nick_w = (self.f_nick.measure(nick) + px(14)) if nick else 0
                    nick_space = (nick_w + px(8)) if nick else 0
                    pill_space = 0      # taken by icon buttons or "Cancel", left of which the detail goes
                    if row.timer:
                        word = "Cancel"
                        fw, fh = self.f_badge.measure(word) + px(20), px(22)
                        fx = right_edge - enter_space - fw
                        fy = bcy - fh // 2
                        down = self._sheet_pressed == ("fix", i) and self.hover_btn == ("fix", i)
                        hov = self.hover_btn == ("fix", i)
                        draw_glass_pill(canvas, fx, fy, fw, fh, fh // 2,
                                        fill=(255, 255, 255, 86 if down else 56 if hov else 40),
                                        border=(255, 255, 255, 76))
                        text_ops.append((fx + px(10), fy + (fh - self.f_badge.height) // 2,
                                         word, self.f_badge, (255, 255, 255, 235)))
                        self.fix_hits.append((fx, fy, fx + fw, fy + fh, i))
                        pill_space = fw + px(8)
                        side_w += pill_space
                    elif row.past:
                        bs = px(24)
                        by = bcy - bs // 2

                        def _row_icon(kind, icon_name, bx):
                            down = self._sheet_pressed == (kind, i) and self.hover_btn == (kind, i)
                            hov = self.hover_btn == (kind, i)
                            fill = (255, 255, 255, 92 if down else 62 if hov else 32)
                            border = (255, 255, 255, 110 if down else 92 if hov else 62)
                            draw_glass_pill(canvas, bx, by, bs, bs, bs // 2,
                                            fill=fill, border=border, top_sheen=(255, 255, 255, 84))
                            draw_icon(canvas, icon_name, bx + bs // 2, bcy, px(12),
                                      color=(255, 255, 255, 248 if (hov or down) else 225))

                        if row.ask:
                            ex = right_edge - enter_space - bs
                            _row_icon("edit", "edit", ex)
                            self.edit_hits.append((ex, by, ex + bs, by + bs, i))
                            fx = ex - px(6) - bs
                        else:
                            fx = right_edge - enter_space - bs
                        _row_icon("fix", "flag", fx)
                        self.fix_hits.append((fx, by, fx + bs, by + bs, i))
                        pill_space = (right_edge - enter_space - fx) + px(8)
                        side_w += pill_space
                    room = max(px(40), right_edge - tx - enter_space - side_w - nick_space)
                    title = fit_text_gdi(row.title, name_font, room)
                    text_ops.append((tx, bcy - name_font.height // 2, title, name_font,
                                     (255, 255, 255, 250 if is_sel else 238)))
                    if nick:
                        nh = px(18)
                        nx = tx + name_font.measure(title) + px(8)
                        ny = bcy - nh // 2
                        draw_glass_pill(canvas, nx, ny, nick_w, nh, nh // 2,
                                        fill=(255, 255, 255, 42 if is_sel else 26),
                                        border=(255, 255, 255, 62 if is_sel else 38))
                        text_ops.append((nx + (nick_w - self.f_nick.measure(nick)) // 2,
                                         ny + (nh - self.f_nick.height) // 2,
                                         nick, self.f_nick, (255, 255, 255, 222)))
                    if right_label:
                        rw = self.f_path.measure(right_label)
                        at, top = right_edge - enter_space - pill_space, bcy - self.f_path.height // 2
                        if row.timer:   # counting down: the digits keep their places
                            text_ops += steady_ops(at - steady_width(right_label, self.f_path), top, right_label,
                                                   self.f_path, SECONDARY)
                        else:
                            text_ops.append((at - rw, top, right_label, self.f_path, SECONDARY))

                if is_sel:
                    ex = right_edge - enter_w
                    ey = bcy - enter_h // 2
                    draw_glass_pill(canvas, ex, ey, enter_w, enter_h, px(6),
                                    fill=(255, 255, 255, 44), border=(255, 255, 255, 76),
                                    top_sheen=(255, 255, 255, 96))
                    ew = self.f_badge.measure("↵")
                    text_ops.append((ex + (enter_w - ew) // 2, ey + (enter_h - self.f_badge.height) // 2,
                                     "↵", self.f_badge, (255, 255, 255, 245)))

                if not row.note:
                    self.hits.append((rx0, ry0, rx0 + inner_w, ry0 + rh, i))

        return render_gdi_texts(canvas, text_ops)

    def _key_width(self, row):
        """Width of a shortcut on the line at the bottom."""
        parts = row.shortcut.key_parts()
        cap = 0 if parts else self._cap_width(row) + self.px(6)
        return cap + self.px(24) + sum((self.f_key if on else self.f_path).measure(part)
                                       for part, on in parts or [(row.title, False)])

    def _cap_width(self, row):
        """Width of the keycap with a shortcut's letters."""
        return max(self.px(18), self.f_nick.measure(row.shortcut.key) + self.px(12))

    def _area(self):
        return self.x, self.y, self.width, self.px(680)

    def _backdrop_changed(self):
        bg = self._live.blurred
        self.pill_lw.blend_to(self.render_pill_image(bg))
        if self.sheet_lw.shown:
            self.sheet_lw.blend_to(self._sheet_image())

    def render_pill(self, show=True):
        if self.waiting and self._quick_control:
            return  # A key release or focus change mustn't redraw the frozen search frame.
        img = self.render_pill_image(backdrop=self._live.blurred)
        self.pill_lw.present(img, self.x - self.pad, self.y - self.pad, show=show)

    def _sheet_image(self):
        return self.render_sheet_image(self._live.blurred, (0, self.pill_h + self.px(GAP)))

    def render_sheet(self, show=True):
        if not self.rows or self.waiting:
            self.hits, self.fix_hits, self.edit_hits = [], [], []
            self.sheet_lw.hide()
            return
        sy = self.y + self.pill_h + self.px(GAP)
        img = self._sheet_image()
        if img is not None:
            opening = show and not self.sheet_lw.shown
            self.sheet_lw.present(img, self.x - SHADOW_PAD, sy - SHADOW_PAD, show=show)
            if opening:
                self.sheet_lw.lift()
                self.pill_lw.lift()
        else:
            self.sheet_lw.hide()

    # ---- mouse events on pill

    @staticmethod
    def _over(box, event):
        return bool(box) and box[0] <= event.x <= box[2] and box[1] <= event.y <= box[3]

    def _pill_motion(self, event):
        hov, shot_hov = self._over(self._clear_hit, event), self._over(self._shot_hit, event)
        if hov or shot_hov:
            self.win.configure(cursor="hand2")
        else:
            tx0, ty0, tx1, ty1 = self._text_box
            self.win.configure(cursor="xterm" if (tx0 <= event.x <= tx1 and ty0 <= event.y <= ty1) else "")
        if (hov, shot_hov) != (self._clear_hover, self._shot_hover):
            self._clear_hover, self._shot_hover = hov, shot_hov
            if self.pill_lw.shown:
                self.pill_lw.blend_to(self.render_pill_image(self._live.blurred), HOVER_MS)

    def _pill_leave(self, _event):
        if self._clear_hover or self._shot_hover:
            self._clear_hover = self._shot_hover = False
            if self.pill_lw.shown:
                self.pill_lw.blend_to(self.render_pill_image(self._live.blurred), HOVER_MS)

    def _pill_click(self, event):
        pressed, self._pill_pressed = self._pill_pressed, None
        if not pressed or not self.pill_lw.shown:
            return
        if pressed == "clear" and self._over(self._clear_hit, event):
            self.clear_input()
            return
        if pressed == "shot" and self._over(self._shot_hit, event):
            self.shot, self._shot_hover = None, False
            self.entry.focus_force()
            self._reset_caret()
        else:
            self.render_pill(show=False)

    def _pill_press(self, event):
        self._clear_hover = self._over(self._clear_hit, event)
        self._shot_hover = self._over(self._shot_hit, event)
        if self._clear_hover or self._shot_hover:
            self._pill_pressed = "clear" if self._clear_hover else "shot"
            self.render_pill(show=False)
            return
        self.drop_dictation()
        self.entry.selection_clear()
        self.entry.focus_force()
        text = self.text.get()
        if text:
            rel_x = event.x - self._text_box[0] + self._scroll_x
            best, best_dist = 0, abs(rel_x)
            for i in range(1, len(text) + 1):
                dist = abs(self.f_input.measure(text[:i]) - rel_x)
                if dist < best_dist:
                    best, best_dist = i, dist
            self.entry.icursor(tk_index(text, best))
        self._reset_caret()

    def clear_input(self, _event=None):
        if self.waiting:
            return
        self._clear_hover = False
        self.shortcut = None
        self.entry.delete(0, "end")
        self.edited()       # the text may have been empty already
        self.entry.focus_force()
        self._reset_caret()

    # ---- open and close

    def toggle(self, fixing=None, correcting=None, prefill=None, speak=True):
        front = win32gui.GetForegroundWindow()
        ours = front in (self.pill_lw.hwnd, self.sheet_lw.hwnd)
        if self.pill_lw.shown and ours and not (fixing or correcting or prefill is not None):
            if self.waiting or not self.can_dictate():
                self.close()
            else:
                self.listen_for_commands()
                self.dictate()      # the second tap stops Wispr Flow, which then puts the text in
            return
        if fixing or correcting:
            self.retries.stop()
        elif not self.pill_lw.shown:
            self.retries.opened()
        if not ours:
            self.prev = windows.front = front
        fill_text = prefill if prefill is not None else (
            (correcting.get("text") or corrections.chain(correcting)["said"]) if correcting else None
        )
        if not self.pill_lw.shown or fixing or correcting or prefill is not None:
            self.reset(fixing, correcting)
            if fill_text is not None:
                self._prefill(fill_text)
        if not self.pill_lw.shown:
            self.take_shot(front)
        self.hide_circle()
        area = win32api.GetMonitorInfo(win32api.MonitorFromWindow(front, win32con.MONITOR_DEFAULTTOPRIMARY))["Work"]
        self.x = (area[0] + area[2] - self.width) // 2
        self.y = area[1] + (area[3] - area[1]) // 4
        # One blurred strip behind both the pill and the sheet
        self._live.grab()
        self._live.start()
        self._has_focus = True
        self._caret_on = True
        self.render_pill(show=True)
        self.render_sheet(show=True)
        self.pill_lw.lift()
        set_focus(self.pill_lw.hwnd)
        self.entry.focus_force()
        self._reset_caret()
        if speak and not (fixing or correcting):
            self.listen_for_commands()      # already on if the hotkey opened it
        if speak and not fixing and self.dictating is None:
            self.dictate()
        self.root.after(READY_MS, self.get_ready)
        for file in (shortcuts, bookmarks):
            problem = file.take_problem()
            if problem:
                self.show_card(actions.Result(f"{file.FILE.name} has a mistake", [problem], ok=False, seconds=12))

    def get_ready(self):
        """Do the slow parts of likely requests while you are still talking."""
        for part in (pcstats.prepare, actions.warm_lists, router.connect):
            threading.Thread(target=part, daemon=True).start()

    # ---- dictation

    @staticmethod
    def can_dictate():
        return bool(DICTATE and win32gui.FindWindow(None, "Wispr Flow"))

    def dictate(self):
        """Press Wispr Flow's shortcut, which starts or stops it. Its text is sent when it arrives."""
        if not self.can_dictate():
            return
        if self.dictating is None:
            self.dictating, self.listening = win32clipboard.GetClipboardSequenceNumber(), False
        self.root.after(15, self._press_dictate)

    def _press_dictate(self):
        if self.dictating is None or win32gui.GetForegroundWindow() != self.pill_lw.hwnd:
            self.dictating = None
        elif held(win32con.VK_MENU, win32con.VK_SHIFT, win32con.VK_CONTROL, *(key for _, key in HOTKEYS.values())):
            self.root.after(15, self._press_dictate)    # with Alt still down it would be another shortcut
        else:
            threading.Thread(target=press_dictate, daemon=True).start()
            self.listening = not self.listening

    def drop_dictation(self):
        """Make Wispr Flow drop what it's hearing or about to paste. Works wherever focus is, and no window gets the Esc."""
        self.commands.stop()
        if self.dictating is None and not self.listening:
            return
        recording, self.dictating, self.listening = self.listening, None, False
        self._press_drop(recording)

    def _press_drop(self, recording):
        if held(win32con.VK_MENU, win32con.VK_SHIFT, win32con.VK_CONTROL, win32con.VK_LWIN, win32con.VK_RWIN):
            self.root.after(15, self._press_drop, recording)    # still Alt+Tabbing, and Alt+Esc is another shortcut
            return
        self.escaped_at = time.time()       # a card must leave this Esc alone

        def work():
            if not press_unseen(win32con.VK_ESCAPE) and recording:  # another app has Esc: its shortcut stops it, but pastes
                press_dictate()
        threading.Thread(target=work, daemon=True).start()

    def _on_paste(self, _e=None):
        if self.dictating is None:
            return
        if win32clipboard.GetClipboardSequenceNumber() != self.dictating:
            self._pasted = True
        else:       # manual Ctrl+V with an older clipboard
            self.drop_dictation()

    def _on_key(self, event):
        if win32api.GetKeyState(win32con.VK_LWIN) < 0:
            return "break"
        if self.dictating is not None:
            ctrl = bool(event.state & 0x4)
            alt = bool(event.state & 0x20000) or win32api.GetKeyState(win32con.VK_MENU) < 0
            nav = event.keysym in ("Left", "Right", "Home", "End", "BackSpace", "Delete")
            typing = bool(event.char) and event.char >= " " and not ctrl and not alt
            if nav or typing:
                self.drop_dictation()

    def heard(self):
        """Send the text if this edit was Wispr Flow's: a paste of something copied since it was started."""
        if self._filling:
            self.length = len(self.text.get())
            return
        text = self.text.get()
        length, self.length = self.length, len(text)
        if self.sending:
            self.root.after_cancel(self.sending)
            self.sending = None
        elif self.dictating is None:
            self._pasted = False
            return
        elif not text:      # Tkinter clears a selection before inserting the replacement
            return
        elif win32clipboard.GetClipboardSequenceNumber() == self.dictating:
            return
        elif self.length < length + 2 and not self._pasted:
            return
        self._pasted = False
        self.dictating, self.listening = None, False
        self.sending = self.root.after(DICTATED_MS, self._send_heard)

    def _send_heard(self):
        self.sending = None
        if not self.pill_lw.shown:
            return
        self.editing = None     # spoken, so there is no typed change to learn from
        self._fix_heard()
        self.refresh()
        row = self.rows[self.pick] if self.pick >= 0 else None
        if row and row.unsure:      # you haven't seen who it would go to, so Enter is yours to press
            self.pick_person(row)
        else:
            self.submit()

    def _fix_heard(self):
        """Make the saved dictation fixes in the box. Muse and Discord requests stay as dictated, and so do words that
        have a correction of their own."""
        text = self.text.get()
        fixed = self.swaps.apply(text)
        if fixed == text or self.shortcut and self.shortcut.kind in ("discord", "muse"):
            return
        words = corrections.without_meant(text)
        if muse.parse(words) is not None or discord_chats.looks_like(words) or corrections.replay(text):
            return
        self._filling = True        # or heard() would take it for new dictation
        try:
            self.entry.delete(0, "end")
            self.entry.insert(0, fixed)
            self.entry.icursor("end")
        finally:
            self._filling = False

    def listen_for_commands(self):
        if LOCAL_COMMANDS:
            self.commands.start()

    def _command_heard(self, words):
        """voice_commands.py heard a whole command, so send it without waiting for Wispr Flow."""
        if not self.pill_lw.shown or self.waiting or self.sending or self.fixing or self.correcting \
                or self.shortcut or self.text.get():
            return      # typed, already sent, or part of something else
        self.drop_dictation()       # first, so Wispr Flow isn't started once Alt is up
        if held(win32con.VK_MENU, win32con.VK_SHIFT, win32con.VK_CONTROL):
            self.root.after(15, self._command_heard, words)     # with Alt still down, a media key is another shortcut
            return
        self.entry.insert(0, words)
        self.submit(local=True)

    def escape(self, _event):
        self.escaped_at = time.time()
        self.dictating, self.listening = None, False    # your Esc stopped Wispr Flow too
        self.close()

    def take_shot(self, hwnd):
        """Keep the window's whole monitor in memory. It is saved only if a request uses it."""
        try:
            self.shot = capture_monitor(hwnd)
            self.shot.info["window"] = pointing.look(hwnd)      # for show_me, as it may move before you ask
        except (win32gui.error, win32ui.error):  # e.g. an admin prompt is up
            self.shot = None
            return
        th = self.px(38)
        tw = min(self.px(110), th * self.shot.width // self.shot.height)
        thumb = self.shot.resize((tw, th), Image.BILINEAR, reducing_gap=2).convert("RGBA")
        mask = Image.new("L", (tw * 4, th * 4), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, tw * 4 - 1, th * 4 - 1), self.px(7) * 4, fill=255)
        thumb.putalpha(mask.resize((tw, th), Image.BOX))
        self._thumb = thumb

    def fit(self, show=False):
        if self.pill_lw.shown or show:
            self.render_pill(show=show)
            self.render_sheet(show=show)

    def close(self, give_back=True, fade=True, fold_to=None):
        if fold_to == AT_ONCE:
            fade, fold_to = False, None
        self.retries.closed()
        self.request += 1
        self.typed += 1
        self.hover_idx = -1
        self.hover_btn = None
        self._sheet_pressed = self._pill_pressed = None
        self._clear_hover = False
        self.quick.stop()
        if self._caret_timer:
            self.root.after_cancel(self._caret_timer)
            self._caret_timer = None
        had_focus = win32gui.GetForegroundWindow() in (self.pill_lw.hwnd, self.sheet_lw.hwnd)
        if give_back and had_focus and self.prev:
            set_focus(self.prev)
        self._live.stop()
        self.sheet_lw.hide(fade=fade, fold_to=fold_to)
        self.pill_lw.hide(fade=fade and not fold_to)
        self.shot = None
        self.correcting = self.editing = None
        self.drop_dictation()
        if self.sending:
            self.root.after_cancel(self.sending)
            self.sending = None

    def _prefill(self, text):
        """Fill the box with text, highlighted so speaking or typing replaces it and arrows let you edit."""
        self.commands.stop()
        self._filling = True
        try:
            self.entry.delete(0, "end")
            self.entry.insert(0, text)
            self.entry.selection_range(0, "end")
            self.entry.icursor("end")
            self.before = text
            self.length = len(text)
            self._pasted = False
        finally:
            self._filling = False
        self.stale = True
        self.refresh()

    def _fill_sent(self, text):
        """Put a clicked request in the empty box, so what follows looks the same as if it had been typed."""
        self._filling = True
        try:
            self.entry.insert(0, text)
        finally:
            self._filling = False
        self.stale = False      # the answer brings the rows, not the text

    def correct(self, row):
        """Reopen the bar to hear what was meant instead. Esc drops it."""
        self.retries.stop()
        self.request += 1
        fill_text = row.get("text") or corrections.chain(row)["said"]
        if self.pill_lw.shown:  # "Fix" was clicked in the open bar
            self.reset(correcting=row)
            self._prefill(fill_text)
            self.entry.focus_force()
            if self.dictating is None:
                self.dictate()
        else:
            self.toggle(correcting=row, prefill=fill_text)

    def edit_prompt(self, text, speak=True):
        """Reopen the bar with the prompt pre-filled and highlighted, as a fresh request (no correction saved)."""
        self.retries.stop()
        self.request += 1
        if self.pill_lw.shown:
            self.reset()
            self._prefill(text)
            set_focus(self.pill_lw.hwnd)
            self.entry.focus_force()
            if speak and self.dictating is None:
                self.dictate()
        else:
            self.toggle(prefill=text, speak=speak)
        self.editing = text     # after reset() and toggle(), which clear it

    def edit_selected(self):
        """Tab on a recent row loads its prompt into the bar instead of running it."""
        if not self.waiting and not self.fixing and not self.correcting and 0 <= self.pick < len(self.rows):
            row = self.rows[self.pick]
            if row.icon == suggest.RECENT and row.ask:
                self.edit_prompt(row.ask)
                return True
        return False

    def try_phrase(self, text):
        """Put an example from the help card in the bar, to edit or send. It doesn't run it."""
        if not self.pill_lw.shown:
            self.request += 1
            self.toggle(speak=False)
        else:
            self.drop_dictation()       # or what it hears is added and sent
            self.request += 1
            self.reset()
            set_focus(self.pill_lw.hwnd)
            self.entry.focus_force()
        self.entry.insert(0, text)
        self.entry.icursor("end")

    def reset(self, fixing=None, correcting=None):
        self.waiting, self.fixing, self.correcting = False, fixing, correcting
        self.editing = None
        self._quick_control = False
        if fixing or correcting:
            self.commands.stop()
        self.shortcut = self.found = None
        self.hover_idx = -1
        self.hover_btn = None
        self._clear_hover = False
        self._scroll_x = 0
        self.entry.configure(state="normal")
        self.entry.delete(0, "end")
        self.edited()
        self.refresh()

    # ---- suggestions

    def edited(self):
        """The text changed. Rows wait until all pending keys are in, so fast typing never lags."""
        self.found = None
        self.typed += 1
        self.quick.stop()
        self.heard()
        self.word_by_word()
        if self.pill_lw.shown:
            self._live.start()   # let a burst of typing finish before the next screen grab
            self._reset_caret()
        if not self.stale:
            self.stale = True
            self.root.after_idle(self.refresh)

    def refresh(self):
        """Bring the rows up to date with the text; matching files follow after a short pause."""
        if not self.stale:
            return
        self.stale = False
        text = self.request_text()
        self.asked = None if self.fixing or self.shortcut else self._parse_agent(text)
        if self.fixing:
            self.show_rows(suggest.app_rows(text, limit=6), 0)
        elif self.correcting:
            rows = suggest.correction_rows(self.correcting, text)
            self.show_rows(rows, len(rows) - 1 if text else -1)
        elif self.shortcut and self.shortcut.kind == "discord":
            rows = suggest.discord_rows(self.shortcut, text, self.shortcut_typed, self.people)
            self.show_rows(rows, -1 if rows[0].note else 0)
        elif self.shortcut:
            self.show_rows(suggest.shortcut_rows(self.shortcut, text, self.shortcut_typed), 0)
            if self.shortcut.kind == "find" and self.quick.words(text):
                self.root.after(TYPING_PAUSE_MS, self.find_typed, text, self.typed)
        elif text:
            self.show_rows(suggest.typed_rows(text), 0)
            if self.quick.words(text) and not self.asked and muse.parse(text) is None \
                    and not discord_chats.parse(text) and not actions.web_query(text) \
                    and not corrections.is_correction(text):
                self.root.after(TYPING_PAUSE_MS, self.find_typed, text, self.typed)
        else:
            self.recent_expanded = False
            self.show_rows(suggest.start_rows(), -1)

    # ---- shortcuts

    def _shortcut_for(self, text):
        """The shortcut these letters or words turn on, or None. "search" can still move on to a site: "search youtube"."""
        if self.fixing or self.correcting or self.waiting or text != text.strip():
            return None
        word = shortcuts.find_word(text)
        if not self.shortcut:
            return shortcuts.find(text) or word
        moves = self.shortcut_typed.lower() == "search " and word and word.kind == "url" and word != self.shortcut
        return word if moves else None

    def shortcut_key(self):
        """Space or Tab was pressed. Turns a shortcut on if its letters or word are all there is."""
        text = self.text.get()
        found = self._shortcut_for(text)
        if not found or self.entry.selection_present() or self.entry.index("insert") != self.entry.index("end"):
            return None
        self.shortcut_on(found)
        return "break"

    def word_by_word(self):
        """Windows voice typing puts words in as you say them, with no Space key. Only whole words count here, and not
        Wispr Flow's text, which comes all at once and is sent as it is."""
        if self._filling:
            self.before = self.text.get()
            return
        old, self.before = self.before, self.text.get()
        new = self.before
        if self.sending or old == new:
            return
        word = old if new.startswith(old + " ") else new[:-1] if not old and new.endswith(" ") else ""
        if word and shortcuts.find_word(word) and self._shortcut_for(word):
            # tkinter is still in the middle of this edit
            self.root.after_idle(self._word_said, word)

    def _word_said(self, word):
        text = self.text.get()
        found = self._shortcut_for(word)
        if found and text.startswith(word + " ") and self.pill_lw.shown:
            self.shortcut_on(found, word, text[len(word):].lstrip())

    def shortcut_on(self, shortcut, typed=None, rest=""):
        """Turn it on. typed is what did that, by default all of the text; rest is what came after it."""
        typed = self.text.get() if typed is None else typed
        self.shortcut_typed = (self.shortcut_typed if self.shortcut else "") + (typed + " " if typed else "")
        self.shortcut = shortcut
        self._scroll_x = 0
        self.entry.delete(0, "end")
        self.before, self.length = rest, len(rest)
        self.entry.insert(0, rest)
        if shortcut.kind == "discord" and not shortcut.chat:
            self.load_people()
        self.edited()       # a chip is clicked with no text, so nothing else says so
        self.entry.focus_force()

    def load_people(self):
        """Get your Discord chats for the list. The ones from last time show until then."""
        if isinstance(self.people, Exception):
            self.people = None

        def work():
            try:
                found = discord_chats.load_chats()
            except Exception as e:
                found = e

            def show():
                self.people = found
                if self.shortcut and self.shortcut.kind == "discord" and not self.shortcut.chat and not self.waiting:
                    self.stale = True
                    self.refresh()
            self.root.after(0, show)
        threading.Thread(target=work, daemon=True).start()

    def pick_person(self, row=None):
        """Put a person from the list in the chip, so the rest is the message. Tab takes the selected one, else the first."""
        if not row:
            if not self.shortcut or self.shortcut.kind != "discord" or self.shortcut.chat or self.waiting:
                return None
            self.refresh()
            rows = [*self.rows[max(0, self.pick):], *self.rows]
            row = next((r for r in rows if r.chat), None)
            if not row:
                return None
        text = self.request_text()
        self.picked = text[:len(text) - len(row.rest)].strip()
        self.shortcut_on(dataclasses.replace(self.shortcut, chat=row.chat), "", row.rest)
        self.entry.icursor("end")
        return "break"

    def shortcut_off(self):
        """Backspace at the very start gives back what was typed, as plain text."""
        if not self.shortcut or self.waiting or self.entry.selection_present() or self.entry.index("insert"):
            return None
        back = self.shortcut_typed
        if self.shortcut.chat:      # back to the list, with the name as it was typed
            back, self.shortcut = self.picked + " " * bool(self.picked and self.text.get()), dataclasses.replace(self.shortcut, chat=None)
        else:
            self.shortcut = None
        self.before = back + self.text.get()     # so it isn't taken for dictated text
        self.length = len(self.before)
        self.entry.insert(0, back)
        self.edited()
        return "break"

    def delete_word(self, way):
        """Ctrl+Backspace (-1) and Ctrl+Delete (1), which tkinter doesn't do itself."""
        entry = self.entry
        if way < 0 and self.shortcut_off():
            return "break"
        if entry.selection_present():
            entry.delete("sel.first", "sel.last")
            return "break"
        text = entry.get()
        at = char_index(text, entry.index("insert"))
        if way < 0:
            start, end = len(re.sub(r"(\w+|[^\w\s]+)?\s*$", "", text[:at])), at
        else:
            start, end = at, at + re.match(r"\s*(\w+|[^\w\s]+)?\s*", text[at:]).end()
        entry.delete(tk_index(text, start), tk_index(text, end))
        return "break"

    def _emoji_beside(self, way):
        """Where the cursor lands past the emoji before (-1) or after (1) it, or None if that's plain text.
        tkinter counts an emoji as two characters or more, and on its own would cut one in half."""
        text, at = self.entry.get(), self.entry.index("insert")
        ends = [0]
        for c in clusters(text):
            ends.append(ends[-1] + tk_index(c, len(c)))
        beside = [e for e in ends if (e - at) * way > 0]
        if not beside:
            return None
        to = max(beside) if way < 0 else min(beside)
        return to if abs(to - at) > 1 else None

    def delete_emoji(self, way):
        to = None if self.entry.selection_present() else self._emoji_beside(way)
        if to is None:
            return None
        self.entry.delete(*sorted((to, self.entry.index("insert"))))
        return "break"

    def step_emoji(self, way, select=False):
        self.root.after_idle(self._cursor_moved)
        to = self._emoji_beside(way)
        if to is None:
            return None
        if select:
            self.entry.tk.call("tk::EntryKeySelect", self.entry, to)
        else:
            self.entry.icursor(to)
            self.entry.selection_clear()
        return "break"

    @staticmethod
    def _parse_agent(text):
        return agents.parse(corrections.without_meant(text))

    def request_text(self):
        return " ".join(self.text.get().split())

    def find_typed(self, text, typed):
        if typed != self.typed or self.waiting:
            return

        def work():
            try:
                found = self.quick.search(text, actions.MAX_FILES) if self.shortcut else self.quick.search(text)
            except (OSError, RuntimeError):
                return
            if found:
                self.root.after(0, lambda: self.add_files(found, typed))
        threading.Thread(target=work, daemon=True).start()

    def add_files(self, found, typed):
        """Put files above the last row (web search), keeping the selection on the same row. With "Files and folders" on,
        they come first and Enter opens the top one."""
        if typed != self.typed or self.waiting or not self.pill_lw.shown:
            return
        if self.shortcut:
            self.show_rows(found + self.rows, 0)
            return
        last = len(self.rows) - 1
        pick = self.pick + len(found) * (self.pick == last)
        self.show_rows(self.rows[:last] + found + self.rows[last:], pick)

    def show_rows(self, rows, pick):
        self._sheet_pressed = None  # a delayed file match may replace the row under the mouse
        self.rows, self.pick = rows, pick if rows else -1
        if self.hover_idx >= len(self.rows):
            self.hover_idx = -1
        self.draw_rows()

    def draw_rows(self):
        """Redraw pill chrome + detached sheet."""
        if self.pill_lw.shown:
            self.render_pill(show=False)
            self.render_sheet(show=True)
        else:
            # Keep hitboxes updated even when withdrawn (for headless checks)
            self.render_sheet_image(backdrop=self._live.blurred)

    def _hit_at(self, x, y):
        for x0, y0, x1, y1, idx in self.hits:
            if x0 <= x <= x1 and y0 <= y <= y1:
                return idx
        return -1

    def _fix_at(self, x, y):
        return next((i for x0, y0, x1, y1, i in self.fix_hits if x0 <= x <= x1 and y0 <= y <= y1), -1)

    def _edit_at(self, x, y):
        return next((i for x0, y0, x1, y1, i in self.edit_hits if x0 <= x <= x1 and y0 <= y <= y1), -1)

    def _on_pin(self, x, y):
        box = self.pin_hit
        return bool(box and box[0] <= x <= box[2] and box[1] <= y <= box[3])

    def motion(self, event):
        target = self._sheet_target(event)
        btn = target if target and target[0] in ("fix", "edit") else None
        idx = PIN_HOVER if self._on_pin(event.x, event.y) else self._hit_at(event.x, event.y)
        self.sheet.configure(cursor="hand2" if idx != -1 else "")
        if idx != self.hover_idx or btn != self.hover_btn:
            self.hover_idx = idx
            self.hover_btn = btn
            self._ease_sheet()

    def leave(self, _event):
        if self.hover_idx != -1 or self.hover_btn is not None:
            self.hover_idx = -1
            self.hover_btn = None
            self._ease_sheet()

    def _ease_sheet(self):
        if self.sheet_lw.shown and not self.waiting:
            self.sheet_lw.blend_to(self._sheet_image(), HOVER_MS)

    def move(self, step):
        self.refresh()
        if self.rows and not self.correcting:    # correcting has at most one row to pick
            start = self.pick if self.pick >= 0 or step > 0 else 0
            self.pick = (start + step) % len(self.rows)
            self.draw_rows()
        return "break"

    def _sheet_target(self, event):
        if self._on_pin(event.x, event.y):
            return "pin", PIN_HOVER
        fix = self._fix_at(event.x, event.y)
        if fix >= 0:
            return "fix", fix
        edit = self._edit_at(event.x, event.y)
        if edit >= 0:
            return "edit", edit
        idx = self._hit_at(event.x, event.y)
        return ("row", idx) if idx >= 0 else None

    def _sheet_press(self, event):
        self._sheet_pressed = self._sheet_target(event)
        if self._sheet_pressed:
            self.hover_idx = self._sheet_pressed[1]
            self.render_sheet(show=False)

    def click(self, event):
        pressed, self._sheet_pressed = self._sheet_pressed, None
        if not pressed:
            return
        if pressed != self._sheet_target(event):
            self._ease_sheet()
            return
        kind, idx = pressed
        if kind == "pin":
            self.pin_files()
        elif kind == "fix" and self.rows[idx].timer:
            self.cancel_timer(self.rows[idx].timer)
        elif kind == "fix":
            self.correct(self.rows[idx].past)
        elif kind == "edit":
            self.edit_prompt(self.rows[idx].ask)
        else:
            self.pick = idx
            self.submit()

    # ---- requests

    def submit(self, _event=None, local=False):
        self.refresh()
        if self.waiting or self.pick < 0:
            return
        if self.rows[self.pick].icon == suggest.RECENT_TOGGLE:
            self.recent_expanded = not self.recent_expanded
            rows = suggest.start_rows(self.recent_expanded)
            toggle = next((i for i, row in enumerate(rows) if row.icon == suggest.RECENT_TOGGLE), -1)
            self.hover_idx = -1
            self.show_rows(rows, toggle)
            return
        if self.rows[self.pick].note:
            return
        if self.rows[self.pick].chat and self.rows[self.pick].shortcut:
            self.pick_person(self.rows[self.pick])
            return
        if self.rows[self.pick].shortcut:
            self.shortcut_on(self.rows[self.pick].shortcut)     # Wispr Flow carries on, so you can say the rest
            return
        self.drop_dictation()       # typed or clicked instead of speaking
        row, text = self.rows[self.pick], self.request_text()
        if row.edit and row.ask:
            self.edit_prompt(row.ask)
            return
        if row.timer:
            self.retries.stop()
            self.show_timers()
            self.close()
            return
        if row.path:
            self.retries.stop()
            router.log_click("open file", path=row.path, typed=text)
            self.open_path(row.path)
            self.close(give_back=False)
            return
        if row.app and self.fixing:
            actions.learn(self.fixing, row.app, replace=True)
            corrections.forget(self.fixing)
        elif row.app and self.pick > 0 and not self.shortcut:     # with one on, the text is only part of it
            actions.learn(actions.app_phrase(text), row.app, replace=True)
            corrections.forget(text)
        discord = self.shortcut and self.shortcut.kind == "discord"     # what you type there isn't logged
        if row.call and text and text != (row.ask or row.title) and not discord:    # a row picked instead of the typed words
            router.log_click("row", typed=text, picked=row.title)
        self.send(row.ask or row.title, row.call, local)

    def send(self, text, call=None, local=False):
        text = actions.unquoted(text)
        # what Edit prompt filled in and what the box says now, which the bar closing forgets
        before, self.editing = None if self.shortcut else self.editing, None
        after = actions.unquoted(self.request_text())
        wrong, self.correcting = self.correcting, None
        attempt = self.retries.sent()
        if wrong or local or not call and corrections.is_correction(text):
            self.retries.stop()
        self.asked = None if call else self._parse_agent(text)
        shot = self.shot
        self.sent = text
        # Keep the text in place for local media keys. Don't flash a loading card or
        # run the full router on the Tk thread just to decide whether to show one.
        asking_muse = not call and router.muse_question(text, wrong) is not None
        if asking_muse:
            control = None
        elif call:
            control = call[1].get("action") if call[0] == "control_pc" else None
        else:
            control = None if wrong else actions.system_phrase(text)
        discord = not call and not wrong and discord_chats.parse(text) is not None
        hold = not wrong and not asking_muse and not discord and router.nearly_ready(text, call)
        self._quick_control = control in actions.KEYS or hold
        # An agent takes focus straight from the bar, so the bar has to keep it until then
        stay = call[0] in ("open_app", "open_url", "open_bookmark", "open_maps", "search_web", "find_files") if call else bool(self.asked or MAY_LIST_FILES.search(text))
        pointing_at = not wrong and router.points(text, call)
        stay = not asking_muse and not discord and not pointing_at and (stay or self._quick_control)
        # Haiku takes long enough that you've moved on, so its card never starts where the bar was
        corner = asking_muse or bool(wrong) or pointing_at or router.needs_haiku(text, call)
        self.sent_at, self.sent_middle = time.time(), not corner
        self.sent_size = "" if wrong else router.card_size(text, call)

        def load():
            """Put a loading card where the bar is, or in the corner. Returns where the results fold to."""
            fold_to = self.show_card(actions.Result(text, seconds=30), pending=True,
                                     spot=None if corner else self.spot(), from_bar=True, size=self.sent_size)
            waiting = self.card
            if not corner:
                left = INSTANT_S - (time.time() - self.sent_at)
                self.root.after(int(left * 1000), lambda: self.card is waiting and waiting.shown
                                and self.show_card(actions.Result(text, seconds=30), pending=True))
            return fold_to

        if stay:
            self.request += 1
            self.typed += 1
            self.waiting = True
            if not self._quick_control and not self.request_text():
                self._fill_sent(text)
            self.entry.configure(state="disabled")
            if self._quick_control:
                # Keep the last search frame intact until we know the target card's size.
                self._live.stop()
                self.rows, self.pick, self.hits, self.fix_hits, self.edit_hits = [], -1, [], [], []
                self._clear_hit = self._shot_hit = None
            else:
                self.show_rows([], -1)
        else:
            snipping = not asking_muse and actions.snip_phrase(text)
            fold_to = None
            if asking_muse:
                self.show_card(actions.Result("Asking Muse…", seconds=75), pending=True, size=self.sent_size)
            elif not snipping and (wrong or not router.shows_itself(text, call)):
                fold_to = load()
            self.close(fade=not snipping, fold_to=fold_to)
        request, start = self.request, time.time()

        def work():
            more = {"wrong": wrong} if wrong else {"local": True} if local else {}
            result = self.handle(text, call, shot, **more)

            def show():
                self.done(result, request, stay, start, corner)
                self.retries.done(attempt, result.tried)
                if before:
                    self._learn_swap(before, after, result)
            self.root.after(0, show)
        threading.Thread(target=work, daemon=True).start()

        def give_up():
            if request == self.request and self.waiting:    # else it is answered, or you closed the bar
                self._quick_control = False
                self.close(fold_to=load())
        if hold:
            self.root.after(HOLD_MS, give_up)

    def clear_screen(self):
        """Take the bar and the card off the screen before a snip. Called from a request's thread."""
        done = threading.Event()

        def hide():
            if self.pill_lw.shown:
                self.close(fade=False)
            if self.card:
                self.card.close(fade=False, why="replaced")
                self.card = None
            done.set()
        self.root.after(0, hide)
        done.wait(2)
        time.sleep(0.2)     # until Windows has redrawn without them

    def spot(self):
        """Where the bar is, for a card that takes its place."""
        return self.x + self.width // 2, self.y

    def sound(self, result, took, looking=True):
        """The tone for a result, unless you just saw it happen. looking: it came up where your eyes already were."""
        if not result.ok or result.audible or not looking or took > SILENT_S:
            tone(result.ok)

    def done(self, result, request, stay, start, corner):
        took = time.time() - start
        in_bar = stay and request == self.request
        left = self.left_at >= start      # you clicked away, so it all goes to the corner
        if result.reminder and result.request:
            self.made[result.reminder] = result.request
        if result.quiet:
            if in_bar:
                self.close()
            elif left and self.card:
                self.card.close()
            return
        if in_bar and result.files:
            self.waiting = False
            self.entry.configure(state="normal")
            self.found = result
            self.show_rows([suggest.file_row(p) for p in result.files], 0)
            if result.notes:    # the files are in the bar, so the correction needs its own card
                self.show_card(actions.Result("Files are in the bar", notes=result.notes, saved=result.saved,
                                              request=result.request, seconds=10))
            return
        if not in_bar and stay and result.files and not left:     # Esc dropped the search
            return
        reopened = self.pill_lw.shown and not in_bar     # the card would cover it
        away = left or corner or reopened
        self.sound(result, took, looking=not away)
        fold_to = None
        circle = self.place_circle(result.circle, in_bar) if result.circle else None
        if result.ok and result.shows_itself and not (result.notes or result.saved or result.guess):
            if self.card and self.card._icon == "busy":
                self.card.close()
        else:
            # what is playing goes to the corner, to stay beside what you watch
            spot = self.spot() if took <= INSTANT_S and not away and not result.player else None
            fold_to = self.show_card(result, spot=spot, from_bar=in_bar)
        if in_bar:
            self.close(give_back=not result.took_focus, fold_to=fold_to)
        if circle:
            self.restack()
            self.show_circle(circle, result.circle, self.card)

    # ---- the circle around what to click

    def place_circle(self, target, in_bar):
        """(image, x, y) of the circle, or None if the window isn't as it was. Cards keep clear of it from now on."""
        self.hide_circle()
        front = win32gui.GetForegroundWindow()
        if self.pill_lw.shown and not in_bar or windows.seen_rect(target["hwnd"]) != target["at"] \
                or not (in_bar or front == target["hwnd"]):
            return None
        img, x, y = pointing.draw(target["box"], self.px)
        self.circled = x, y, x + img.width, y + img.height
        return img, x, y

    def show_circle(self, circle, target, card):
        self.circle_lw.present(*circle)
        self.circle_lw.lift()
        keys = win32con.VK_LBUTTON, win32con.VK_RBUTTON, win32con.VK_ESCAPE
        clicked_now(*keys)      # forget the click or key that came before it
        self._watch_circle(self.circled, target, card, time.perf_counter() + pointing.CIRCLE_S, keys, held(*keys))

    def _watch_circle(self, mine, target, card, end, keys, was_down):
        """It goes on a click, Esc, when its card goes, or when the window moves or isn't in front any more."""
        if self.circled is not mine:        # gone, or another has taken its place
            return
        down = held(*keys)
        front = win32gui.GetForegroundWindow()
        if (clicked_now(*keys) or down and not was_down or not card.shown or time.perf_counter() > end
                or front not in (0, target["hwnd"], self.pill_lw.hwnd)     # the bar may still be handing focus back
                or windows.seen_rect(target["hwnd"]) != target["at"]):
            self.hide_circle()
            return
        self.root.after(CIRCLE_MS, self._watch_circle, mine, target, card, end, keys, down)

    def hide_circle(self):
        if self.circled:
            self.circled = None
            self.circle_lw.hide(fade=True)

    def open_path(self, path):
        try:
            actions.open_path(path)
        except OSError as e:
            tone(False)
            self.show_card(actions.Result("Couldn't open it", [str(e)], ok=False))

    def wrong_app(self, phrase):
        """Forget the guess, then let the user pick the right app. Esc leaves it forgotten."""
        actions.learn(phrase, None, replace=True)
        corrections.forget(phrase)
        self.toggle(fixing=phrase)

    # ---- learning from a second try

    def _in_background(self, work, then):
        """Give then what work returns, on tkinter's thread."""
        def run():
            got = work()
            self.root.after(0, then, got)
        threading.Thread(target=run, daemon=True).start()

    def show_learned(self, saved):
        """Say what retries.py saved, on a card of its own beside the answer. A better save for the same words changes
        the card that is up."""
        router.log_click("Learned", said=saved["said"], does=saved["label"])
        up = self.learned if self.learned and self.learned.shown and self.learned_save["id"] == saved["id"] else None
        if self.learned and not up:
            self.learned.close(fade=False)
        card, self.learned_save = up or Card(self.root), saved

        def build():
            card.label(f"Automatically saved “{saved['said']}” → {saved['label']}")
            card.buttons([("Undo save", undo)])

        def undo():
            gone = self.retries.undo(saved)
            router.log_click("Undo save", ok=gone, said=saved["said"], action=saved["does"])
            tell = lambda: card.label("Forgotten" if gone else "Couldn’t undo it: check corrections.json")
            card.change(tell, "good" if gone else "bad", 2 if gone else CORNER_S)
            self.restack()
        if up:
            card.change(build, "good", LEARNED_S)
        else:
            self.learned = card
            card.arrange, card.dismissible = self.arrange, True
            card.on_closed = self.restack
            card.show(build, close_after=LEARNED_S, icon="good")
        self.restack()      # the answer moves up to make room

    # ---- learning misheard words from an edit

    def _learn_swap(self, before, after, result):
        """An edited prompt worked, so see whether the edit fixed a misheard word. Muse, Discord, private and unlogged
        requests are never compared."""
        if not result.ok or result.request is None or result.private or result.unlogged \
                or not mishearings.changed(before, after):
            return
        for text in map(corrections.without_meant, (before, after)):
            if muse.parse(text) is not None or discord_chats.looks_like(text):
                return

        def learn(names):
            swap = self.swaps.learn(before, after, *names)
            if swap:
                self.show_swapped(swap)
        self._in_background(mishearings.known_names, learn)     # listing the apps and projects can take a second

    def show_swapped(self, swap):
        """Say which dictation fix was saved, on a card of its own."""
        router.log_click("Dictation fix", heard=swap["heard"], written=swap["written"])
        if self.swapped:
            self.swapped.close(fade=False)
        card = self.swapped = Card(self.root)

        def build():
            card.label(f"Dictation fix saved: “{swap['heard']}” → “{swap['written']}”")
            card.buttons([("Undo", undo)])

        def undo():
            gone = self.swaps.undo(swap)
            router.log_click("Undo dictation fix", ok=gone)
            tell = lambda: card.label("Forgotten" if gone else "Couldn’t undo it: check mishearings.json")
            card.change(tell, "good" if gone else "bad", 2 if gone else CORNER_S)
            self.restack()
        card.arrange, card.dismissible = self.arrange, True
        card.on_closed = self.restack
        card.show(build, close_after=LEARNED_S, icon="good")
        self.restack()

    # ---- pinned cards

    def _in_corner(self):
        """Every card that has a place in the corner, bottom first."""
        return [c for c in (*self.pins, *self.outgoing, self.popup, self.watches.popup, self.countdown, self.watches.card,
                            self.ai_alert, self.learned, self.swapped,
                            self.card) if c]

    def arrange(self, card):
        """How far left of the corner and above it a card goes: pins at the bottom, then the reminders, the
        countdown and the latest answer. A full column starts another to its left, and none covers the circle."""
        room = self.root.winfo_screenheight() - self.px(64)
        gap = self.px(10)
        aside = lift = widest = 0
        before = [c for c in itertools.takewhile(lambda c: c is not card, self._in_corner()) if c.shown and not c.spot]
        for c in (*before, card):
            w, h = c._card_size
            if lift and lift + h > room:
                aside, lift, widest = aside + widest + gap, 0, 0
            aside, lift = self._clear_of_circle(w, h, aside, lift, room, gap)
            if c is not card:
                lift, widest = lift + h + gap, max(widest, w)
        return aside, lift

    def _clear_of_circle(self, w, h, aside, lift, room, gap):
        """Where a card of this size goes so the circle isn't under it: above it, or left of it if there is no room."""
        if not self.circled:
            return aside, lift
        x0, y0, x1, y1 = self.circled
        right, bottom = self.root.winfo_screenwidth() - self.px(16) - aside, room - lift
        if x0 >= right or x1 <= right - w or y0 >= bottom or y1 <= bottom - h:
            return aside, lift
        above = room - y0 + gap
        if above + h <= room:
            return aside, above
        return aside + right - x0 + gap, lift

    def restack(self):
        """Move every card in the corner to where it now belongs."""
        for c in self._in_corner():
            if c.shown and not c.spot and c.moved():
                c.dock()

    def toggle_pin(self, card):
        card.let_go = False     # from now on it's your choice
        if card.pinned:
            router.log_click("Unpin")
            card.unpin()
            return
        router.log_click("Pin")
        if card.on_end:
            card.on_end("pinned")
            card.on_end = None
        if card not in self.pins:
            self.pins.append(card)
            card.on_closed = lambda: self._pin_closed(card)
        if self.card is card:
            self.card = None    # the next answer gets its own card
        card.spot = None        # one in the middle goes to the corner
        card.pin()
        self.restack()

    def _pin_closed(self, card):
        if card in self.pins:
            self.pins.remove(card)
            self.restack()

    def pin_files(self):
        """Keep the files listed in the bar on a pinned card in the corner."""
        found, self.found = self.found, None
        router.log_click("Pin", found.request)
        self.show_card(actions.Result(found.title, files=found.files, request=found.request), from_bar=True, pin=True)
        self.close()

    # ---- card

    def show_card(self, result, pending=False, spot=None, from_bar=False, pin=False, into=None, size=None):
        """pin makes it a pinned card. A pinned card given as pin is replaced by this one. into is a card that is up,
        pinned or not, to show this on instead of a new one. size is a key of CARD_WIDTHS; without it, a card that
        replaces a loading one is never narrower than that was.
        What is playing opens pinned, on the card that already shows it if there is one."""
        if result.outgoing:
            return self.show_outgoing(result)
        keep = bool(result.player and not (pending or pin or into))
        if keep:
            into = next((c for c in self.pins if c.shown and c.player), None)
            if into:
                if self.card and self.card._icon == "busy":
                    self.card.close()
                into.let_go = False
                if not into.pinned:
                    into.pin()
        from_size = None
        previous = None if into or pin is True else pin if isinstance(pin, Card) else self.card
        if previous and previous.shown and previous._icon == "busy" and previous.spot == spot and not pending:
            from_size = previous._card_size
        card = into or Card(self.root, spot)
        if size is not None:
            card.size = size
        elif not into and previous and previous.shown and previous._icon == "busy":
            card.size = previous.size
        if not into:
            self.voice_card = card      # the newest answer, which you can talk to
        card.arrange, card.on_pin = self.arrange, self.toggle_pin
        if VOICE_DISMISS_S and not result.player:
            card.voice_tips = {"pin": ("Say “pin that”", "Say “unpin”"),
                               "undo": ("Say “Undo”", "Say “Undo”"),
                               "open": ("Say “open in browser”",) * 2,
                               "flag": ("Say “Wrong”", "Say “Wrong”"),
                               "close": ("Say “ok”, “close”, or “dismiss”", "Say “close” or “dismiss”")}
        if into:
            pass
        elif pin:
            card.pinned = True
            card.on_closed = lambda: self._pin_closed(card)
            if previous:
                self.pins[self.pins.index(previous)] = card
                previous.on_closed = None
            else:
                self.pins.append(card)
        elif keep:
            card.pinned = True
            card.on_closed = lambda: self._pin_closed(card)
            self.pins.append(card)
            self.card = None
        else:
            self.card = card

        def clicked(label, **more):
            if result.unlogged:
                return
            router.log_click(label, result.request, on=result.logged or result.title, **more)

        def book(res):
            """Remember what a button did, for "undo" and in case the request turns out to be wrong."""
            router.pressed(res)
            res.request = result.request
            if res.changed and res.request is not None:
                res.request.setdefault("left", []).append(res.changed)

        def control(do, seconds=None):
            """A media button, or "scroll". seconds is the speed for "speed". The card stays as it is and shows the
            change at once. No tone, over what is playing."""
            player = result.player
            if do == "show":
                return carry_out(do)
            if do == "scroll":
                def send():
                    owed, player.owed = player.owed, 0
                    if owed:
                        carry_out("skip", owed)
                player.owed += seconds
                if card.wheel_timer:
                    self.root.after_cancel(card.wheel_timer)
                card.wheel_timer = self.root.after(WHEEL_MS, send)
                player.scrolled += seconds
                now = player.scrolled_at = time.perf_counter()

                def settle():
                    if player.scrolled_at == now:       # you stopped, so the hint is back
                        player.scrolled = 0
                        if card.shown:
                            card._redraw(HOVER_MS)
                self.root.after(SCROLLED_MS, settle)
            elif do == "go_to":
                player.owed = 0     # it goes to that time, wherever the scrolling got to
            player.press("skip" if do == "scroll" else do, seconds)
            if card.timer:
                card.deadline = max(card.deadline, time.perf_counter() + PLAYER_PRESS_S)
            card._redraw(0 if do == "scroll" else HOVER_MS)
            if do != "scroll":
                carry_out(do, seconds)

        def carry_out(do, seconds=None):
            player = result.player

            def work():
                row = {}
                with card.working:
                    res = router._safely(row, lambda: player.do(do, seconds))
                label = f"{do} {seconds:+.0f}" if do == "skip" else f"{do} {seconds:g}" if do == "speed" else do
                clicked(label, ok=res.ok, **row)
                if res.ok:
                    book(res)

                def show():
                    if not res.ok:
                        tone(False)
                        player.pressed = 0      # it didn't happen, so ask again now
                        if do == "speed":
                            player.speed = None
                        player.trouble = res.title      # on the card, as one of its own would take its place
                        if card.shown:
                            card._redraw(HOVER_MS)
                        self.root.after(TROUBLE_MS, over, res.title)
                        return
                    if do == "show":
                        return
                    new, result.undo = not result.undo, res.undo
                    if new and card.shown and card.player is player:
                        card.update(build)

                def over(said):
                    if player.trouble == said:
                        player.trouble = ""
                        if card.shown:
                            card._redraw(HOVER_MS)
                self.root.after(0, show)
            threading.Thread(target=work, daemon=True).start()

        def press(fn, label, whole=False):
            """whole: it takes back everything the request did."""
            if label != "Refresh":
                self.retries.stop()
            if not (card.pinned or result.live):
                card.close()

            start = time.time()

            def work():
                row, now = {}, None
                res = router._safely(row, fn)
                if result.live and (res is None or res.ok):
                    now = res if res and res.live else router._safely(row, result.live)
                clicked("(private)" if result.private else label, ok=res is None or res.ok, **row)
                if res is None:     # nothing to report, e.g. "Open"
                    return
                if whole and res.ok and result.request is not None:
                    result.request.pop("left", None)
                book(res)
                if res.undid and res.request is not None and res.undid in res.request.get("left", []):
                    res.request["left"].remove(res.undid)
                if now and now is not res:
                    now.undo, now.request = res.undo, res.request

                def show():
                    if res.quiet or res.ok and res.shows_itself and res.reminder:   # what it started has its own card
                        return
                    self.sound(res, time.time() - start)
                    if now:
                        if card.shown:      # else you closed it meanwhile
                            self.show_card(now, into=card)
                        return
                    if result.live and not card.pinned:
                        card.close()
                    # a new version of a pinned list takes its place; anything else gets its own card
                    over = card.pinned and card.shown and res.title == result.title
                    self.show_card(res, spot=card.spot, pin=card if over else False)
                self.root.after(0, show)

            def in_turn():      # or of two quick clicks, the first could be shown last
                with card.working:
                    work()
            threading.Thread(target=in_turn, daemon=True).start()

        def undo():
            fn, result.undo = result.undo, None     # once is enough
            router.forget_undo(fn)
            if card.pinned and not result.live:
                card.update(build)
                self.restack()
            press(lambda: fn() or actions.Result("Undone"), "Undo", whole=True)

        def undo_save():
            self.retries.stop()
            card.close()
            clicked("Undo save")
            said = result.saved

            def forget():
                corrections.forget(said)
                return actions.Result("Forgotten", [f"“{said}” isn't saved any more"])
            res = router._safely({}, forget)
            self.show_card(res, spot=card.spot)

        # Without Haiku it did what it was taught or told exactly; "Fix" in the bar still corrects it
        by_haiku = result.request is not None and bool(result.request.get("haiku"))
        copied, error_copied = [], []
        quick = bool(spot and not into and not pending and not by_haiku and only_confirms(result))

        def copy():
            ok = actions.set_clipboard(result.copy)
            clicked("Copy", ok=ok)
            if ok:
                if not card.pinned:
                    card.close()
                    return
                copied[:] = ["Copied"]
                redraw()

                def over():
                    copied.clear()
                    redraw()
                self.root.after(COPIED_MS, over)
            else:
                tone(False)
                copied[:] = ["Clipboard busy"]
                card.show(build, close_after=seconds, icon=icon)    # the card stays, to try again

        def copy_error():
            ok = actions.set_clipboard("\n".join([result.title, *result.lines, *(
                " · ".join(x for x in it if x) if isinstance(it, tuple) else it for it in result.items)]))
            clicked("Copy error", ok=ok)
            if not ok:
                tone(False)
            error_copied[:] = [ok]
            redraw()

        def try_it(text):
            if not card.pinned:
                card.close(fade=False)
            clicked("Try", phrase=text)
            self.root.after(100, self.try_phrase, text)     # so the card isn't in the bar's screenshot

        def shuffle():
            clicked("Shuffle")
            result.phrases = result.shuffle()
            card.update(build)
            if card.pinned:
                self.restack()

        def open_link():
            if not card.pinned:
                card.close()
            clicked("Open in Dash")
            threading.Thread(target=actions.open_page, args=(result.link,), daemon=True).start()

        def redraw():
            if card.shown:
                card.update(build)
                if card.pinned:
                    self.restack()

        def tick(note):
            if note.busy:
                return
            note.busy = result.touched = True
            if card.timer:      # time to tick the next one
                card.deadline = max(card.deadline, time.perf_counter() + 10)
            redraw()

            def work():
                try:
                    actions.tick_note(note)
                    error = None
                except Exception as e:
                    error = str(e)
                self.root.after(0, lambda: finish(error))

            def finish(error):
                note.busy = False
                clicked("Tick" if note.done else "Untick", ok=not error)
                result.notes = [error] if error else []
                if error:
                    tone(False)
                redraw()

            threading.Thread(target=work, daemon=True).start()

        def build():
            if pending:
                card.label(result.title, fg=DIM)
                return
            if result.player:
                card.media(result.player, control)
            elif result.phrases:
                card.header(result.title, subtitle="Click to fill in")
                for text in result.phrases:
                    card.buttons([(text, lambda text=text: try_it(text))])
                card.divider()
            elif result.entries:
                card.label(result.title, fg=DIM, size=CAPTION_SIZE)
                for i, (title, detail, warning, buttons) in enumerate(result.entries):
                    if i:
                        card.separator()
                    card.label(title, bold=True)
                    card.label(detail, fg=DIM)
                    if warning:
                        card.label("Which one?" if buttons else "Please check · " + warning, fg=DIM, size=CAPTION_SIZE)
                    if buttons:
                        card.buttons([(text, lambda fn=fn, text=text: press(fn, text)) for text, fn in buttons])
                for line in result.lines:
                    card.label(line, fg=DIM)
            elif result.rings:
                card.header(result.title, subtitle=result.subtitle)
                card.divider()
                card.rings(result.rings)
                if result.footer:
                    card.footer(result.footer)
                for line in result.lines:
                    card.label(line, fg=DIM, size=CAPTION_SIZE)
            elif result.items or result.hero:
                card.header(result.title, subtitle=result.subtitle)
                rows = result.items
                if result.hero:
                    card.hero(**result.hero)
                    rows = result.under
                if rows:
                    card.divider()
                for it in rows:
                    text, tag = it if isinstance(it, tuple) else (it, None)
                    if isinstance(text, actions.Head):
                        card.section(text)
                    else:
                        note = text if isinstance(text, actions.Note) else None
                        # a click shows at once; while Dash hasn't answered, the other way round from how it was
                        done = note.done != note.busy if note else isinstance(text, actions.Done)
                        card.bullet(text, tag=tag or None, done=done,
                                    on_click=(lambda note=note: tick(note)) if note else None)
                if result.footer:
                    card.footer(result.footer)
                for line in result.lines:
                    card.label(line, fg=DIM, size=CAPTION_SIZE)
            elif result.body:
                card.header(result.title)
                card.body(result.body)
                for line in result.lines:
                    card.label(line, fg=DIM)
            else:
                card.label(result.title, bold=True)
                for line in result.lines:
                    card.label(line, fg=DIM)
            for path in result.files:
                card.file_button(path, lambda p=path: (card.pinned or card.close(), clicked("open file", path=p),
                                                       self.open_path(p)))
            # "Undo" and "Reopen" are the arrow at the top
            specs = [(text, lambda fn=fn, text=text: press(fn, text)) for text, fn in result.buttons
                     if fn is not result.undo and not (text in ("Undo", "Reopen") and result.undo is None)]
            if result.phrases:
                card.buttons([("Shuffle", shuffle)] + specs)
            elif result.many:
                verb, act = result.many
                *options, every = specs
                card.choices(options, every, verb,
                             lambda picked, label: press(lambda: act(picked), label))
            else:
                groups = [specs] if result.row else []
                for spec in [] if result.row else specs:    # one to a line, but pictures side by side
                    if groups and not isinstance(spec[0], str) and not isinstance(groups[-1][-1][0], str):
                        groups[-1].append(spec)
                    else:
                        groups.append([spec])
                for group in groups:
                    if group:
                        card.buttons(group)
            for note in result.notes:
                card.label(note, fg=DIM)
            feedback = []
            if result.copy:
                feedback.append((copied[0] if copied else "Copy", copy))
            if result.saved:
                feedback.append(("Undo save", undo_save))
            if feedback:
                card.buttons(feedback)
            if quick:       # gone before you could reach them
                return
            if result.guess:
                card.tool("app", "Wrong app", lambda: (card.close(), clicked("Wrong app"),
                                                       self.wrong_app(result.guess)))
                if card.voice_tips and not by_haiku:    # else "wrong" means the flag
                    card.voice_tips["app"] = ("Say “Wrong”",) * 2
            if by_haiku:
                card.tool("flag", "Wrong", lambda: (card.close(), clicked("Wrong"), self.correct(result.request)))
            if result.link:
                card.tool("open", "Open in Dash", open_link)
            if result.chat:
                card.tool("open", "Open Muse", lambda: press(result.chat, "Open Muse"))
                if card.voice_tips:
                    card.voice_tips["open"] = ("Say “open in browser”",) * 2
            if result.discord:
                card.tool("open", "Show in Discord", lambda: press(result.discord, "Show in Discord"))
                if card.voice_tips:
                    card.voice_tips["open"] = ("Say “show in Discord”",) * 2
            if result.undo:
                card.tool("undo", "Undo", undo)
            if result.refresh:
                card.tool("refresh", "Refresh", lambda: press(result.refresh, "Refresh"))
            if not result.ok:       # last, so it is beside the pin
                state = ("copy", "Copy") if not error_copied else ("check", "Copied") if error_copied[0] \
                    else ("copy", "Clipboard busy")
                card.tool(*state, copy_error)
        seconds = result.seconds
        if quick:
            seconds = QUICK_CARD_S
        elif not pending and seconds and (by_haiku or result.notes):
            seconds = max(seconds, 10 if result.notes else 4)   # time to reach a button
        if seconds and not (pending or spot or into or pin or result.watched or only_confirms(result)):
            seconds = max(seconds, CORNER_S)
        icon = "busy" if pending else (result.icon or ("good" if result.ok else "bad"))
        card.dismissible = not (pending or quick or pin or card.pinned)
        card.pinnable = not (pending or quick or card in self.outgoing) and bool(
            result.items or result.hero or result.rings or result.body or result.entries or result.files or result.lines
            or result.copy or result.phrases)
        if into:
            card.change(build, icon, seconds)
            self.restack()
            self._follow(card)
            return None
        if not (pending or quick or card.pinned or into or result.unlogged):
            opened, place = time.perf_counter(), "middle" if spot else "corner"
            card.on_end = lambda why: router.log_card(
                result.request, ok=result.ok, place=place, limit=seconds, up=round(time.perf_counter() - opened, 1),
                hover=round(card.hovered, 1), end=why)
        glide = previous if pin else None
        if not (spot or pin):    # whatever was in the middle moves to the corner
            if previous and previous.shown and previous.spot:
                glide = previous
            elif from_bar and self.pill_lw.shown:
                glide = self.spot()
        elif pin and from_bar:
            glide = self.spot()
        replacing_bar = from_bar and self.pill_lw.shown and spot == self.spot()
        strip = self._live.blurred if replacing_bar else None
        pill = (self.pill_lw.last_img, self.pad) if replacing_bar else None
        sheet = (self.sheet_lw.last_img, self.sheet_lw.rect[1] + SHADOW_PAD - self.y) \
            if replacing_bar and self.sheet_lw.shown else None
        fold_to = card.show(build, close_after=seconds, icon=icon, from_size=from_size, strip=strip, pill=pill,
                            glide_from=glide, quick=quick, sheet=sheet)
        self._follow(card)
        if not into and not pending and result.stale_refresh:
            self._silent_refresh(card, result)
        if previous:
            previous.close(fade=False, why="replaced")
        if card.pinned:
            self.restack()
            return fold_to
        if card.dismissible:
            self.root.after_idle(self._listen_for_dismissal, card)
        long = not seconds or seconds >= 60 or bool(result.body or result.phrases)
        if not (pending or quick) and (spot or long):
            self._watch_escape(card, held(win32con.VK_ESCAPE), long)
            if spot and long and not 0 < seconds < DOCK_MS / 1000 + 3:      # else it is gone about as soon as it moves
                self.root.after(DOCK_MS, self._dock_unless_hovered, card)
        if spot and not quick:
            clicked_now(win32con.VK_LBUTTON, win32con.VK_RBUTTON)       # forget the click that sent the request
            self._watch_click(card, held(win32con.VK_LBUTTON, win32con.VK_RBUTTON), pending, bool(result.body))
        return fold_to

    def _silent_refresh(self, card, result):
        """Fetch fresher data in the background and swap the open card in place without sound."""
        def work():
            fresh = router._safely({}, result.stale_refresh)
            if not fresh.ok:
                return
            if fresh.signature is not None and fresh.signature == result.signature:
                return
            fresh.request, fresh.notes, fresh.saved = result.request, result.notes, result.saved
            self.root.after(0, lambda: card.shown and not result.touched and self.show_card(fresh, into=card))
        threading.Thread(target=work, daemon=True).start()

    def _follow(self, card):
        """Keep a media card on what is playing, also when it is changed in the app itself. Once that is gone, the card
        unpins itself and soon closes, unless something plays before then."""
        if not card.player or card.following:
            return
        card.following, gone = True, False
        reading = threading.Lock()

        def draw(ms):
            if card.lw.animating():     # don't cut its entrance short
                self.root.after(50, draw, ms)
            elif card.shown:
                card._redraw(ms)

        def tick():
            player = card.player
            if not card.shown or not player:
                card.following = False
                return
            self.root.after(PLAYER_EVERY_MS, tick)
            if player.now.playing and not card.lw.animating():
                card._redraw()
            pressed = player.pressed
            if time.perf_counter() - pressed < PLAYER_SETTLE_S or card.working.locked() or reading.locked():
                return

            def read():
                other = None
                with reading:
                    try:
                        now, speed = player.read()
                        if not now:
                            other = actions.playing_now()
                    except Exception:       # the app is closing, or Windows is busy. The next one may work
                        return
                self.root.after(0, got, now, speed, other)

            def got(now, speed, other):
                nonlocal gone
                if not card.shown or card.player is not player or player.pressed != pressed:
                    return      # you pressed something meanwhile, so this is old
                was_gone, gone = gone, not (now or other)
                if gone and not was_gone and card.pinned:
                    card.let_go = True
                    card.unpin(PLAYER_GONE_S)
                elif not gone and card.let_go:
                    card.let_go = False
                    card.pin()
                if other:       # another app took over
                    self.show_card(other, into=card)
                    return
                before, was, player.speed = player.now, player.speed, speed
                player.now = now or dataclasses.replace(before, position=before.where(), playing=False)
                same = all(getattr(before, k) == getattr(player.now, k)
                           for k in ("title", "artist", "playing", "length", "can_seek", "can_next", "can_previous"))
                moved = abs(before.where() - player.now.where()) > 1
                if not same or moved or was != speed:
                    draw(HOVER_MS)
            threading.Thread(target=read, daemon=True).start()
        self.root.after(1, tick)

    def show_outgoing(self, result):
        """A message that sends itself when its countdown ends. It has a card of its own, so nothing else you ask can
        take its place, and closing that card in any way cancels it."""
        message, text = result.outgoing, result.body
        left, last = discord_chats.SEND_S, time.perf_counter()
        busy = self.card if self.card and self.card.shown and self.card._icon == "busy" else None
        card = Card(self.root)
        card.arrange = self.arrange
        self.outgoing.append(card)

        def closed():
            self.outgoing.remove(card)
            self.restack()
            if message.cancel():
                self.show_card(discord_chats.linked(
                    actions.Result("Cancelled, nothing was sent", ok=False, seconds=4, unlogged=True), message.chat))

        def build():
            card.label(result.title, bold=True)
            (card.label if len(text) <= 300 and text.count("\n") < 6 else card.body)(text)     # a long one scrolls
            card.label(f"Sending in {math.ceil(left)}" if left > 0 else "Sending…", fg=DIM, size=CAPTION_SIZE)
            if left > 0:
                card.buttons([("Cancel", card.close)])
            if result.discord:      # the card stays, as closing it would cancel the message
                card.tool("open", "Show in Discord",
                          lambda: threading.Thread(target=result.discord, daemon=True).start())

        def tick():
            nonlocal left, last
            if not card.shown:
                return
            if message.state != "waiting":      # taken back by "undo"
                card.close()
                return
            # only time you could see it: after the PC has slept, the countdown carries on instead of ending at once
            now, before = time.perf_counter(), math.ceil(left)
            left, last = max(0, left - min(now - last, 0.5)), now
            if left > 0:
                if math.ceil(left) != before:
                    card.update(build)
                self.root.after(SEND_TICK_MS, tick)
                return
            card.update(build)      # Cancel is gone
            threading.Thread(target=work, daemon=True).start()

        def work():
            done = router._safely({}, message.go)
            self.root.after(0, lambda: finish(done))

        def finish(done):
            router.forget_undo(result.undo)
            router.pressed(done)
            tone(done.ok)
            if not card.shown:      # closed while it was going, so the answer gets a new card
                self.show_card(done)
                return
            self.show_card(done, into=card)
            card.deadline = time.perf_counter() + done.seconds
            card.timer = self.root.after(500, card._tick)

        result.undo = message.take_back
        router.pressed(result)
        card.on_closed = closed
        card.show(build, icon="busy", glide_from=busy)
        if busy:
            busy.close(fade=False)
        self.root.after(SEND_TICK_MS, tick)

    def _watch_click(self, card, was_down, pending, written):
        """Clicking outside a card where the bar was clears it. One still loading moves to the corner, and so does a
        written answer, which you may still be reading; the rest close.
        It never has focus, so there is no event for that: look at the mouse instead."""
        if self.card is not card or not card.shown or not card.spot:
            return
        tapped = clicked_now(win32con.VK_LBUTTON, win32con.VK_RBUTTON)      # a touchpad tap can be over already
        down = held(win32con.VK_LBUTTON, win32con.VK_RBUTTON)
        if (down or tapped) and not was_down:       # not the click that sent the request
            w, h, x, y = card._place
            mx, my = win32api.GetCursorPos()
            if not (x <= mx <= x + w and y <= my <= y + h):
                if pending:
                    self.left_at = time.time()
                if pending or written:
                    card.dock()
                else:
                    card.close(why="click away")
                return
        self.root.after(30, self._watch_click, card, down, pending, written)

    def _watch_escape(self, card, was_down, long, keeping=None):
        """Close a card on Esc. It never has focus, so look at the key. Where the bar was, the card has Esc to itself;
        in the corner only a long one closes, and the app in front gets the Esc too."""
        up = self.card is card and card.shown
        ours = up and card.spot and not self.pill_lw.shown      # the bar has its own use for Esc
        if keeping and not ours:
            keeping[0].set()
            keeping = None
        if not up or not (card.spot or long):
            return
        if ours and not keeping:
            keeping = threading.Event(), threading.Event()
            threading.Thread(target=keep_esc, args=keeping, daemon=True).start()
        down = held(win32con.VK_ESCAPE)
        if (keeping and keeping[1].is_set()) or (
                down and not was_down and not self.pill_lw.shown and time.time() - self.escaped_at > 0.3):
            card.close(why="esc")
            if keeping:
                keeping[0].set()
            return
        self.root.after(30, self._watch_escape, card, down, long, keeping)

    def _dock_unless_hovered(self, card):
        if self.card is not card or not card.shown or not card.spot:
            return
        if card.held_open:
            self.root.after(DOCK_MS, self._dock_unless_hovered, card)
        else:
            card.dock()

    def _listen_for_dismissal(self, card):
        """Listen a while for "dismiss", "undo", "pin that" or "unpin". Pinning or unpinning starts the while again."""
        def tool(*icons):   # what the first of these buttons on the card does, if it has one
            return next((fn for want in icons for icon, _, fn in card._tools if icon == want), None)

        def eligible():
            return (self.voice_card is card and card.shown and (card.dismissible or card.pinnable or tool("undo", "flag", "app", "open") is not None)
                    and not self.pill_lw.shown and self.dictating is None)

        def act(words):
            if words in voice_dismiss.PIN + voice_dismiss.UNPIN:
                if card.pinnable and card.pinned != (words in voice_dismiss.PIN):
                    self.toggle_pin(card)
            elif words in voice_dismiss.UNDO + voice_dismiss.WRONG + voice_dismiss.OPEN:
                press = (tool("undo") if words in voice_dismiss.UNDO else
                         tool("open") if words in voice_dismiss.OPEN else tool("flag", "app"))
                if press:
                    press()     # its answer is a new card, which listens for itself, or the bar
                    if not (words in voice_dismiss.OPEN and card.shown):    # a pinned one stays, still listening
                        return
            elif not (card.pinned and words in voice_dismiss.OKAY):     # too loose to close one you kept
                card.close(why="voice")
                return
            self._listen_for_dismissal(card)

        # The microphone hears what is playing too, and an "okay" in a video would close its own card
        if not VOICE_DISMISS_S or card.player or not eligible():
            return
        stop, heard = threading.Event(), []

        def check():
            if not eligible():
                stop.set()
            elif heard:
                stop.set()
                act(heard[0])
            elif not stop.is_set():
                self.root.after(40, check)

        threading.Thread(target=voice_dismiss.listen, args=(VOICE_DISMISS_S, stop, heard), daemon=True).start()
        check()

    # ---- reminders

    def check_timers(self):
        self.root.after(TIMER_MS, self.check_timers)
        self.update_timers()
        self.watches.tick()

    def update_timers(self):
        """Keep the corner card, the tray icon's hover text and the bar's rows up to date. It never takes focus.
        A new timer or reminder gets a card, which shrinks to a pill; pointing at the pill opens it again."""
        try:
            running = reminders.upcoming()
        except RuntimeError:
            return
        tooltip = "\n".join(["Summon"] + [f"{left}  {r['text']}" for r, left in running])[:127]
        if tooltip != self.tooltip and self.on_timers:
            self.tooltip = tooltip
            self.on_timers(tooltip)
        now_running = [(r["id"], left) for r, left in running]
        if now_running != self.running:
            self.running = now_running
            self._refresh_timer_rows()
        new = {r["id"] for r, _ in running} - self.seen_timers
        if new:
            self.seen_timers |= new
            self.open_until = time.time() + TIMER_CARD_S
        visible = [(r["id"], r["text"], left) for r, left in running
                   if r["id"] not in self.hidden and reminders.soon(r)]
        shown, more = visible[:MAX_POPUP], max(0, len(visible) - MAX_POPUP)
        kinds = {r["id"]: "timer" if r.get("timer") else "reminder" for r, _ in running}
        records = {r["id"]: r for r, _ in running}
        # Haiku picked it, so the card offers "Wrong"
        doubtful = {rid for rid, request in self.made.items() if request.get("haiku")}
        card = self.countdown if self.countdown and self.countdown.shown else None
        if not shown:
            if card:
                card.close()
            self.countdown = self.counting = None
            return
        if card:
            w, h, x, y = card._place
            mx, my = win32api.GetCursorPos()
            if x <= mx <= x + w and y <= my <= y + h:
                self.open_until = max(self.open_until, time.time() + TIMER_LINGER_S)
        small = time.time() >= self.open_until
        state = (small, shown[0][2], len(visible)) if small else (small, shown, more, doubtful)
        if card and state == self.counting:
            return
        reshape = small != self.small
        self.counting, self.small = state, small

        def build():
            if small:
                card.pill(shown[0][2], f"+{len(visible) - 1}" if len(visible) > 1 else "")
                return
            for i, (rid, text, left) in enumerate(shown):
                if i:
                    card.separator()
                if kinds[rid] == "timer":
                    rings, percent = reminders.progress(records[rid])
                    card.hero(left, "left", side=rings, percent=percent)
                else:
                    card.clock(left)        # a reminder's is the time it is due
                card.label(text, fg=DIM, size=CAPTION_SIZE)
                buttons = [("Cancel", lambda i=rid, k=kinds[rid]: self.cancel_timer(i, k))]
                if len(shown) == 1:
                    buttons.append(("Hide", self.hide_timers))
                if rid in doubtful:
                    buttons.append(("Wrong", lambda i=rid: self.wrong_timer(i)))
                card.buttons(buttons)
            if more:
                card.label(f"+ {more} more", fg=DIM)
            if len(shown) > 1:
                card.separator()
                card.buttons([("Hide all", self.hide_timers)], every=True)

        if card:
            card.update(build, glide=reshape)
            return
        self.countdown = card = Card(self.root)
        card.arrange = self.arrange
        # one you just asked for comes over from where the bar was
        from_bar = new and self.sent_middle and time.time() - self.sent_at < INSTANT_S
        card.show(build, icon="timer", glide_from=self.spot() if from_bar else None)

    def hide_timers(self):
        """Take every running timer off the screen. They still go off."""
        self.hidden.update(rid for rid, _ in self.running)

    def show_timers(self):
        """Put them back on screen, at full size."""
        self.hidden.clear()
        self.open_until = time.time() + TIMER_CARD_S

    def cancel_timer(self, rid, kind="timer"):
        router.log_click("cancel " + kind, self.made.get(rid))
        reminders.cancel(rid)

    def wrong_timer(self, rid):
        request = self.made.pop(rid)
        router.log_click("Wrong", request)
        self.correct(request)

    def _refresh_timer_rows(self):
        """Count down in the open bar too, while nothing is typed."""
        if not self.pill_lw.shown or self.waiting or self.request_text() or self.fixing or self.correcting \
                or self.shortcut:
            return
        rows = suggest.start_rows(self.recent_expanded)
        if [r.timer for r in rows] != [r.timer for r in self.rows]:
            self.show_rows(rows, -1)
        elif any(r.timer for r in rows):
            self.rows = rows    # not show_rows, which would drop a click half made
            self.render_sheet(show=True)

    def check_reminders(self):
        """Show what is due. Runs every second, so it also catches up after the PC has slept."""
        self.root.after(REMINDER_CHECK_MS, self.check_reminders)
        try:
            due = reminders.due()
        except RuntimeError:
            return      # unreadable file: asking about reminders says so
        rows = [(r["id"], r["due"]) for r in due]
        if rows != self.popup_rows:
            new = set(rows) - set(self.popup_rows)
            self.popup_rows = rows
            self.show_popup(due)
            if new:
                tone(True, notes=(880, 660, 880))

    def show_popup(self, due):
        """One card for everything due. It stays until dismissed and never takes focus."""
        if self.popup:
            self.popup.close(fade=not due)
            self.popup = None
        if not due:
            return
        now = dt.datetime.now()
        self.popup = card = Card(self.root)
        card.arrange = self.arrange
        if self.countdown:      # the countdown moves up to make room, on its next tick
            self.countdown.close(fade=False)
            self.countdown = self.counting = None

        def press(fn, rid):
            router.log_click(fn.__name__ + " reminder")
            fn(rid)
            self.popup_rows = []        # redraw from the file, without sounding again for the rest
            left = reminders.due()
            self.popup_rows = [(r["id"], r["due"]) for r in left]
            self.show_popup(left)

        def build():
            for i, r in enumerate(due[:MAX_POPUP]):
                if i:
                    card.separator()
                late = self.late.setdefault((r["id"], r["due"]), (now - dt.datetime.fromisoformat(r["due"]))
                                            .total_seconds() > reminders.LATE_S)
                at = reminders.time_text(r["due"])
                card.label(r["text"], bold=True)
                what = "Time's up" if r.get("timer") else "Reminder"
                card.label(f"Late: it was due at {at}" if late else f"{what} · {at}", fg=WARN if late else DIM,
                           size=CAPTION_SIZE)
                card.buttons([(f"Snooze {reminders.SNOOZE_MIN} min", lambda i=r["id"]: press(reminders.snooze, i)),
                              ("Dismiss", lambda i=r["id"]: press(reminders.cancel, i))])
            if len(due) > MAX_POPUP:
                card.label(f"+ {len(due) - MAX_POPUP} more", fg=DIM)
        card.show(build, icon="timer")
        if self.card:
            self.card.lw.lift()

    # ---- agent alerts

    def check_ai_alerts(self):
        self.root.after(AI_ALERT_MS, self.check_ai_alerts)
        self.update_ai_alerts()

    def update_ai_alerts(self):
        """Show agent done / needs-input alerts in the corner, yielding when AI Usage Tracker is running."""
        if ai_usage.tracker_is_running():
            if self.ai_alert and self.ai_alert.shown:
                self.ai_alert.close(fade=True)
                self.restack()
            self.ai_alert = self.ai_alert_state = None
            self._ai_presence_at = 0
            return
        now = time.time()
        if now - self._ai_presence_at >= AI_PRESENCE_REFRESH_S:
            ai_usage.claim_presence()
            self._ai_presence_at = now

        alerts = ai_usage.read_alerts(self.ai_dismissed, now_ts=now)
        seen = ai_usage.already_seen(alerts)
        if seen:        # you're in that chat, so no card and no sound
            self._mark_ai_dismissed(seen)
            alerts = [a for a in alerts if a not in seen]
            if any(a["status"] == "done" for a in seen):
                self.refresh_ai_cache_bg(min_age_s=60)
        if not self.ai_alert_inited:
            self.ai_alert_seen = {a["session_id"]: a["updated_at_ms"] for a in alerts}
            self.ai_alert_inited = True
        else:
            fresh = [a for a in alerts if a["updated_at_ms"] > self.ai_alert_seen.get(a["session_id"], 0)]
            for a in fresh:
                self.ai_alert_seen[a["session_id"]] = a["updated_at_ms"]
            if fresh:
                ai_usage.play_chime(fresh[0]["status"], fresh[0]["provider"])
                self.ai_alert_open_until = now + AI_ALERT_CARD_S
                if any(a["status"] == "done" for a in fresh):
                    self.refresh_ai_cache_bg(min_age_s=60)

        card = self.ai_alert if self.ai_alert and self.ai_alert.shown else None
        if not alerts:
            if card:
                card.close()
                self.ai_alert = self.ai_alert_state = None
                self.restack()
            return

        if card:
            w, h, x, y = card._place
            mx, my = win32api.GetCursorPos()
            if x <= mx <= x + w and y <= my <= y + h:
                self.ai_alert_open_until = max(self.ai_alert_open_until, now + AI_ALERT_LINGER_S)

        small = now >= self.ai_alert_open_until
        ages = tuple(ai_usage.fmt_age(a["updated_at_ms"], now) for a in alerts[:MAX_AI_ALERTS])
        key_items = tuple((a["session_id"], a["status"], a["updated_at_ms"], a["project"], a["title"], a["message"])
                          for a in alerts[:MAX_AI_ALERTS])
        state = (small, key_items, len(alerts), () if small else ages)
        if card and state == self.ai_alert_state:
            return
        reshape = small != self.ai_alert_small
        self.ai_alert_state, self.ai_alert_small = state, small

        def build():
            if small:
                a = alerts[0]
                dot = (255, 190, 72, 255) if a["status"] == "needs_input" else (82, 235, 122, 255)
                more = f"+{len(alerts) - 1}" if len(alerts) > 1 else ""
                card.pill(f"{a['provider_label']} · {a['project']}", more, dot=dot)
                return
            for i, a in enumerate(alerts[:MAX_AI_ALERTS]):
                if i:
                    card.separator()
                needs = a["status"] == "needs_input"
                prefix = "! " if needs else "✓ "
                card.label(f"{prefix}{a['provider_label']} · {a['project']}", bold=True)
                age = ages[i]
                if needs and a["message"]:
                    sub = f"{a['message']} · {age}"
                elif ai_usage.is_distinct_title(a["title"], a["project"]):
                    sub = f"{a['title']} · {age}"
                else:
                    sub = f"Done · {age}"
                card.label(sub, fg=WARN if needs else DIM, size=CAPTION_SIZE)
                card.buttons([("Open", lambda a=a: self._open_ai_alert(a)),
                              ("Dismiss", lambda a=a: self._dismiss_ai_alert(a))])
            if len(alerts) > MAX_AI_ALERTS:
                card.label(f"+ {len(alerts) - MAX_AI_ALERTS} more", fg=DIM)
            if len(alerts) > 1:
                card.separator()
                card.buttons([("Dismiss all", lambda alerts=alerts: self._dismiss_all_ai_alerts(alerts))], every=True)

        if card:
            card.update(build, glide=reshape)
            self.restack()
            return
        self.ai_alert = card = Card(self.root)
        card.arrange = self.arrange
        card.show(build, icon="list")
        self.restack()

    def _mark_ai_dismissed(self, alerts):
        for a in alerts:
            self.ai_dismissed[a["session_id"]] = int(a["updated_at_ms"])
        ai_usage.save_dismissed(self.ai_dismissed)

    def _dismiss_ai_alert(self, alert):
        self._dismiss_all_ai_alerts([alert])

    def _dismiss_all_ai_alerts(self, alerts):
        self._mark_ai_dismissed(alerts)
        self.ai_alert_state = None
        self.update_ai_alerts()

    def _open_ai_alert(self, alert):
        self._dismiss_ai_alert(alert)

        def work():
            if not ai_usage.focus_session(alert):
                self.root.after(0, lambda: self.show_card(actions.Result(
                    f"Couldn't find the {alert['provider_label']} window",
                    [f"No open window matches {alert['project']}"], ok=False)))
        threading.Thread(target=work, daemon=True).start()

    def refresh_ai_cache_bg(self, min_age_s=60):
        def work():
            try:
                ai_usage.refresh_cache(min_age_s=min_age_s)
            except Exception:
                pass
        threading.Thread(target=work, daemon=True).start()

    def schedule_ai_refresh(self):
        self.root.after(AI_REFRESH_MS, self.schedule_ai_refresh)
        self.refresh_ai_cache_bg(min_age_s=60)

    # ---- hotkey

    def listen(self):
        """Hotkey loop, on its own thread because tkinter drops hotkey messages."""
        user32 = ctypes.windll.user32
        taken = [name for i, (name, (mods, key)) in enumerate(HOTKEYS.items(), 1)
                 if not user32.RegisterHotKey(None, i, mods | MOD_NOREPEAT, key)]
        if taken:
            self.root.after(0, lambda: self.show_card(actions.Result(
                f"{' and '.join(taken)} taken by another app", ["Change HOTKEYS in bar.py"], ok=False, seconds=30)))
        hook = MOUSE_BUTTON and hook_button(MOUSE_BUTTON)    # kept: the callback must outlive the loop
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            button = msg.message == WM_BUTTON
            if button or msg.message == win32con.WM_HOTKEY:
                # After Alt, this stops the app in front opening its menu. After the button, it lets us take focus.
                if button or msg.lParam & win32con.MOD_ALT:
                    press_keys(UNUSED_KEY)
                if not self.pill_lw.shown:      # before the bar is drawn, so the first word isn't missed
                    self.listen_for_commands()
                self.root.after(0, self.toggle)

    def run(self):
        self.root.after(1000, self.check_reminders)
        self.root.after(1000, self.check_timers)
        has_ai_usage = ai_usage.available()
        if has_ai_usage:
            self.root.after(1000, self.check_ai_alerts)
            self.root.after(AI_REFRESH_MS, self.schedule_ai_refresh)
        self.root.after(0, lambda: threading.Thread(target=self.listen, daemon=True).start())
        if LOCAL_COMMANDS:
            self.commands.load()

        def warm():
            actions.apps()
            if connectors.anthropic_available():
                router.client()
            if actions.dash_available():
                actions.categories()
        threading.Thread(target=warm, daemon=True).start()
        if has_ai_usage:
            threading.Thread(target=lambda: self.refresh_ai_cache_bg(min_age_s=0), daemon=True).start()
        self.get_ready()
        self.root.mainloop()
