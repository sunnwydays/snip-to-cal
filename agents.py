"""Fills in a question for Claude, Codex or Antigravity in VS Code. Never sends it. See docs/ask-agents.md.

Controls are found by name through Windows UI Automation, so screen size and layout don't matter.
uiautomation and pyvda are slow to import, so that waits until the first request.
"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

import win32api
import win32clipboard
import win32con
import win32gui

import connectors
import windows
from actions import Result

CODE = Path.home() / "AppData/Local/Programs/Microsoft VS Code/Code.exe"
TITLE = "Visual Studio Code"
BUTTON, COMBO, EDIT, TAB = 50000, 50003, 50004, 50019   # UI Automation control types
PANEL_S = 20                # longest wait for a chat to load
START_S = 30                # longest wait for VS Code itself to open
user_data_dir = None        # for tests: a separate VS Code instance

CLAUDE, CODEX, ANTIGRAVITY = "Claude", "Codex", "Antigravity"
NAMES = {"claude": CLAUDE, "claud": CLAUDE, "cloud": CLAUDE, "codex": CODEX, "codecs": CODEX,   # dictation mishears
         "gemini": ANTIGRAVITY, "antigravity": ANTIGRAVITY,
         "sonnet": CLAUDE, "opus": CLAUDE, "fable": CLAUDE, "haiku": CLAUDE, "astra": CODEX, "gpt": CODEX}
# A model named after the agent ("claude sonnet") is dropped: the chat keeps the model it has
ASK = re.compile(r"\s*(?:hey\s+|please\s+)?ask\s+(?:(?:a\s+)?new\s+(?=claude?\b|cloud|sonnet|opus|fable|haiku))?"
                 r"(?P<name>claude?|cloud|codex|codecs|gemini|anti[- ]?gravity|sonnet|opus|fable|haiku|astra|gpt)"
                 r"\b(?!['’])(?:(?:(?<=gpt)|(?<=opus)|(?<=sonnet)|(?<=fable)|(?<=haiku))[- ]?\d+(?:\.\d+)?)?(?!-)(?-i:\s+Code\b)?"
                 r"(?:\s+(?:sonnet|opus|fable|haiku|astra|neon)\b(?:\s+\d+(?:\.\d+)?)?)?"
                 r"[\s,:;.]*(?P<question>.*)", re.I | re.S)
# "in a new chat", "in this chat": which chat, said before the question. A new one unless the open one is named
WHICH = re.compile(r"(?:in|on)\s+(?:(?P<new>(?:a\s+)?(?:new|fresh)\s+)|(?:this|that|(?:(?:the|my)\s+)?"
                   r"(?:same|current|open|existing))\s+)(?:chat|conversation|tab)\b[\s,:;.]*", re.I)
# Words that point at the screen. Without one, no screenshot goes with the question
ON_SCREEN = re.compile(r"\b(this|that|these|those|here|errors?|looks?|see|screen|screenshot)\b", re.I)
WRAPPED = re.compile(r'["“]([^"“”]*)["”][.?!]?')     # dictation sometimes quotes the whole question


class Problem(Exception):
    """Why it stopped: a title and a line for the card."""


class Draft(Problem):
    """The box already holds something, so the card asks what to do."""

# ---------------------------------------------------------------- what was asked


def _code_exe():
    if CODE.is_file():
        return CODE
    prog = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft VS Code" / "Code.exe"
    if prog.is_file():
        return prog
    found = shutil.which("code")
    return Path(found) if found else None


def configured() -> bool:
    """Whether VS Code is installed or has a user globalStorage directory."""
    if _code_exe() is not None:
        return True
    appdata = os.environ.get("APPDATA", "")
    return bool(appdata) and (Path(appdata) / "Code" / "User" / "globalStorage").is_dir()


def available() -> bool:
    """Whether the optional VS Code connector (ask agents, open projects, terminal) is turned on."""
    return connectors.enabled("vscode", auto=configured)


def _project_first(text):
    """(project, the rest) for "in summon, ask Claude ...", else (None, text)."""
    lead = re.match(r"\s*(?:in|an)\s+(?:my\s+|the\s+)?(?=\S)", text, re.I)
    if lead:
        names, rest = _project_names(), text[lead.end():]
        for end in reversed([w.end() for w in re.finditer(r"\S+", rest)][:6]):
            project = names.get(windows._plain(rest[:end]))
            after = re.sub(r"^[\s,:;.]*(?:(?:project|window|folder)\b[\s,:;.]*)?", "", rest[end:], flags=re.I)
            if project and ASK.match(after):
                return project, after
    return None, text


def parse(text):
    """{agent, question, project, new} if this is a question for an agent, else None."""
    if not available():
        return None
    project, text = _project_first(text)
    m = ASK.match(text)
    if not m:
        return None
    question = m["question"].strip()
    which = WHICH.match(question)
    question = question[which.end():] if which else question
    where = re.match(r"(?:in|an)\s+(?:my\s+|the\s+)?(?=\S)", question, re.I)
    if where and not project:
        names = _project_names()
        ends = [w.end() for w in re.finditer(r"\S+", question[where.end():])][:6]
        for end in reversed(ends):  # the longest name that fits
            project = names.get(windows._plain(question[where.end():][:end]))
            if project:
                rest = question[where.end():][end:]
                question = re.sub(r"^\s*(?:(?:project|window|folder)\b)?[\s,:;]*", "", rest, flags=re.I)
                break
    if not which:   # "in summon, in this chat, ..."
        which = WHICH.match(question)
        question = question[which.end():] if which else question
    quoted = WRAPPED.fullmatch(question)
    if quoted:
        question = quoted[1].strip()
    return {"agent": NAMES[re.sub(r"[- ]", "", m["name"].lower())], "question": question, "project": project,
            "new": not which or bool(which["new"])}


def wants_screen(question):
    return bool(ON_SCREEN.search(question))


def _project_of(hwnd):
    """The folder in a VS Code title: "bar.py - summon - Visual Studio Code"."""
    parts = win32gui.GetWindowText(hwnd).split(" - ")
    return re.sub(r" \(Workspace\)$", "", parts[-2]) if len(parts) > 1 else ""


def project_folders():
    """Folders VS Code has had open, the current ones first."""
    base = Path(user_data_dir) if user_data_dir else Path(os.environ["APPDATA"]) / "Code"
    uris, recent_ws = [], []
    try:
        state = json.loads((base / "User/globalStorage/storage.json").read_text(encoding="utf-8"))
        opened = state.get("windowsState", {})
        uris = [w.get("folder") for w in [opened.get("lastActiveWindow") or {}, *opened.get("openedWindows", [])]]
        recent_ws = list(reversed(list(state.get("profileAssociations", {}).get("workspaces", {}))))
    except (OSError, ValueError, AttributeError):
        pass
    try:    # the File > Open Recent list
        db = sqlite3.connect((base / "User/globalStorage/state.vscdb").as_uri() + "?mode=ro", uri=True, timeout=1)
        try:
            row = db.execute("SELECT value FROM ItemTable WHERE key='history.recentlyOpenedPathsList'").fetchone()
        finally:
            db.close()
        uris += [e.get("folderUri") for e in json.loads(row[0])["entries"]] if row else []
    except (sqlite3.Error, ValueError, KeyError, TypeError, AttributeError):
        pass
    uris += recent_ws
    found = {}
    for uri in uris:
        if uri and uri.startswith("file:///"):
            path = Path(unquote(urlparse(uri).path).lstrip("/"))
            if path.name and path.is_dir():
                found.setdefault(str(path).casefold(), path)
    return list(found.values())


def _known_folders():
    """{plain name: path} of those folders. One plain word is left out: "in python" isn't a project."""
    found = {}
    for path in project_folders():
        plain = windows._plain(path.name)
        if plain != path.name.casefold():
            found.setdefault(plain, path)
    return found


def _project_names():
    names = {plain: path.name for plain, path in _known_folders().items()}
    names.update({windows._plain(p): p for p in map(_project_of, vscode_windows()) if p})
    return names

# ---------------------------------------------------------------- VS Code's window


def vscode_windows():
    """Last used first. Includes other virtual desktops, which UI Automation's own list leaves out."""
    found = []

    def check(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowText(hwnd).endswith(TITLE) and \
                os.path.basename(windows._process_info(hwnd)[0]).lower() == "code.exe":
            found.append(hwnd)
    win32gui.EnumWindows(check, None)
    return found


def _run_code(*args):
    exe = next((p for p in (windows._process_info(h)[0] for h in vscode_windows()) if p), None) or CODE
    if not Path(exe).exists():
        raise Problem("VS Code isn't installed", f"Looked in {CODE.parent}")
    # Started from a VS Code terminal, these would make it run as plain Node
    env = {k: v for k, v in os.environ.items() if not k.startswith(("VSCODE_", "ELECTRON_"))}
    extra = ["--user-data-dir", str(user_data_dir)] if user_data_dir else []
    subprocess.Popen([str(exe), *extra, *args], env=env, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _wait(fn, seconds):
    end = time.time() + seconds
    while time.time() < end:
        found = fn()
        if found:
            return found
        time.sleep(0.15)
    return None


def _find_window(project):
    """(window, whether VS Code had to be opened for it)."""
    def matches():
        return [h for h in vscode_windows()
                if not project or windows._plain(_project_of(h)) == windows._plain(project)]
    found = matches()
    if found:
        return found[0], False
    folder = _known_folders().get(windows._plain(project)) if project else None
    if project and not folder:
        raise Problem(f"No VS Code window for {project}", "Open it, then ask again")
    _run_code(*([str(folder)] if folder else []))
    if not _wait(matches, START_S):
        raise Problem("VS Code didn't open in time", "Ask again once it's open")
    time.sleep(1.5)  # it may be reopening several windows: let the front one settle
    return (matches() or [None])[0], True


def _bring_forward(hwnd, allowed):
    """Go to the window, unless the user has moved on: their next Enter could send the question."""
    import comtypes
    from pyvda import AppView, VirtualDesktop
    if win32gui.GetForegroundWindow() not in (0, hwnd, *allowed):
        raise Problem("Stopped: you moved to another window", "Nothing was filled in")
    try:  # focusing a window on another virtual desktop doesn't switch to it
        desktop = AppView(hwnd).desktop
        if desktop.number != VirtualDesktop.current().number:
            desktop.go()
            time.sleep(0.4)
    except (comtypes.COMError, NotImplementedError):
        pass  # a new Windows build can break pyvda; the check below still catches a failure
    if win32gui.GetForegroundWindow() != hwnd or win32gui.IsIconic(hwnd):
        windows.bring_up(hwnd)
    if not _wait(lambda: win32gui.GetForegroundWindow() == hwnd, 3):
        raise Problem("Windows wouldn't bring VS Code forward", "Nothing was filled in")


def show_claude_chat(hwnd, session_id):
    """Go to a Claude chat's tab in this window, or open it again if it was closed. VS Code gives a link to the
    window used last, so wait until that is this one."""
    if _wait(lambda: win32gui.GetForegroundWindow() == hwnd, 3):
        _run_code("--open-url", "--", "vscode://anthropic.claude-code/open?session=" + quote(session_id, safe=""))

# ---------------------------------------------------------------- the chat boxes


def _find(win, ctype, match, text=None):
    """First control of this type where match(name, class) is true, and holding `text` if given."""
    import comtypes
    import uiautomation as auto
    uia = auto.uiautomation._AutomationClient.instance().IUIAutomation
    try:
        found = win.Element.FindAll(4, uia.CreatePropertyCondition(30003, ctype))
        for i in range(found.Length):
            try:
                c = auto.Control.CreateControlFromElement(found.GetElement(i))
                if match(c.Name, c.ClassName) and (text is None or _text_of(c) == text):
                    return c
            except comtypes.COMError:
                pass  # vanished while the page was loading
    except comtypes.COMError:
        pass
    return None


def _text_of(box):
    import uiautomation as auto
    if box.ControlType == COMBO:  # Antigravity: its value can stay empty long after text arrives
        text = box.GetPattern(auto.PatternId.TextPattern).DocumentRange.GetText(-1)
        if " ".join(text.split()) == box.Name:  # an empty box reports its placeholder
            return ""
    else:
        text = box.GetPattern(auto.PatternId.ValuePattern).Value
    return " ".join((text or "").split())


def _press(control):
    import uiautomation as auto
    invoke = control.GetPattern(auto.PatternId.InvokePattern)
    if invoke:
        invoke.Invoke()
    else:
        control.GetPattern(auto.PatternId.LegacyIAccessiblePattern).DoDefaultAction()


def _claude_has_draft(box):
    """An empty Claude box reports its placeholder or a suggested prompt as text, so ask its Send button."""
    around = box
    for _ in range(3):
        around = around.GetParentControl()
        send = _find(around, BUTTON, lambda n, c: n == "Send message")
        if send:
            return send.IsEnabled
    return True  # no button to go by: leave the box alone


def _open(agent, get_box, get_opener):
    """The agent's box, opening its panel if needed."""
    found = _wait(lambda: get_box() or get_opener(), PANEL_S)
    if not found:
        raise Problem(f"Couldn't find {agent} in VS Code", "Check it's installed, or open a file and ask again")
    box = get_box()
    if not box:
        _press(found)
        box = _wait(get_box, PANEL_S)
    if not box:
        raise Problem(f"{agent} didn't open in time", "Ask again once it's open")
    return box


def _new_chat(agent, win, get_box, get_opener, is_button):
    """Press the panel's own new-chat button. Without it, stop: the question would go into an old chat."""
    _open(agent, get_box, get_opener)
    button = _wait(lambda: _find(win, BUTTON, lambda n, c: is_button(n)), 5)
    if not button:
        raise Problem(f"Couldn't start a new {agent} chat", f'Say "ask {agent} in this chat" to use the open one')
    _press(button)
    time.sleep(0.6)     # the old chat's box stays up for a moment


def _box(agent, get_box, get_opener, hwnd, mode, has_draft=_text_of):
    """The agent's box, focused, and whether it holds a draft. Opens its panel if needed.
    Without a mode (replace or append), a draft stops it."""
    import uiautomation as auto
    box = _open(agent, get_box, get_opener)
    draft = bool(has_draft(box))
    if draft and not mode:
        raise Draft(f"{agent} already has a draft", "Left it alone")
    box.SetFocus()

    def focused():
        now = auto.GetFocusedControl()
        return (win32gui.GetForegroundWindow() == hwnd and now and
                (now.ControlType, now.Name, now.ClassName) == (box.ControlType, box.Name, box.ClassName))
    if not _wait(focused, 2):
        raise Problem("Stopped: focus went somewhere else", "Nothing was filled in")
    return box, draft


def _with_clipboard(fn):
    """Open the clipboard and run fn. Another app can be holding it for a moment."""
    for attempt in range(20):
        try:
            win32clipboard.OpenClipboard()
            break
        except win32clipboard.error:
            if attempt == 19:
                raise Problem("The clipboard is busy", "Nothing was filled in. Ask again")
            time.sleep(0.05)
    try:
        return fn()
    finally:
        win32clipboard.CloseClipboard()


def _read_clipboard():
    """{format: data} of everything that can be put back."""
    found, kind = {}, win32clipboard.EnumClipboardFormats(0)
    while kind:
        try:
            data = win32clipboard.GetClipboardData(kind)
            if isinstance(data, (str, bytes)):
                found[kind] = data
        except (win32clipboard.error, TypeError, MemoryError):
            pass  # a picture handle: Windows makes it again from the raw picture, which is kept
        kind = win32clipboard.EnumClipboardFormats(kind)
    return found


def _write_clipboard(contents):
    win32clipboard.EmptyClipboard()
    for kind, data in contents.items():
        win32clipboard.SetClipboardData(kind, data)


def _keys(*keys):
    """Press the keys together."""
    for key in keys:
        win32api.keybd_event(key, 0, 0, 0)
    for key in reversed(keys):
        win32api.keybd_event(key, 0, win32con.KEYEVENTF_KEYUP, 0)


def _add_to_draft(box, text, mode):
    """Paste over the draft or after it, and return the check that it arrived."""
    old = _text_of(box)
    if mode == "replace":
        _keys(win32con.VK_CONTROL, ord("A"))
    else:
        _keys(win32con.VK_CONTROL, win32con.VK_END)

    def landed():
        now = _text_of(box)
        return now == text if mode == "replace" else now != old and now.endswith(text)
    _paste(box, text if mode == "replace" else "\n" + text, landed)
    return landed


def _paste(box, text, landed):
    """Paste text, then put the clipboard back. Typed characters arrive in the wrong order in Antigravity."""
    before = _with_clipboard(_read_clipboard)
    private = win32clipboard.RegisterClipboardFormat("ExcludeClipboardContentFromMonitorProcessing")
    ours = {win32con.CF_UNICODETEXT: text, private: b"\0"}  # keeps it out of clipboard history
    try:
        _with_clipboard(lambda: _write_clipboard(ours))
        _keys(win32con.VK_CONTROL, ord("V"))
        _wait(landed, 3)
    finally:
        _with_clipboard(lambda: _write_clipboard(before))


def _fill_claude(win, hwnd, text, mode, new):
    def get_box():
        return _find(win, EDIT, lambda n, c: n == "Message input")
    if not new and get_box():  # the chat on screen
        box, draft = _box(CLAUDE, get_box, get_box, hwnd, mode, _claude_has_draft)
        if draft:
            return _add_to_draft(box, text, mode)
        _paste(box, text, lambda: _text_of(box) == text)
        return lambda: _text_of(box) == text
    _run_code("--open-url", "--", "vscode://anthropic.claude-code/open?prompt=" + quote(text, safe=""))
    # Every open Claude tab has a box with this name, so look for the one holding the question
    return lambda: _find(win, EDIT, lambda n, c: n == "Message input", text)


def _fill_codex(win, hwnd, text, mode, new):
    import uiautomation as auto

    def get_box():
        return _find(win, EDIT, lambda n, c: "ProseMirror" in c)

    def get_opener():
        return _find(win, BUTTON, lambda n, c: n == "Open Codex Sidebar")
    if new:
        _new_chat(CODEX, win, get_box, get_opener, lambda n: n == "New chat")
    box, draft = _box(CODEX, get_box, get_opener, hwnd, mode)
    if draft:
        return _add_to_draft(box, text, mode)
    box.GetPattern(auto.PatternId.ValuePattern).SetValue(text)
    return lambda: _text_of(box) == text


def _fill_antigravity(win, hwnd, text, mode, new):
    def get_box():
        return _find(win, COMBO, lambda n, c: n == "Message input")

    def get_opener():
        return _find(win, TAB, lambda n, c: n.startswith("Antigravity"))
    if new:     # the button's name can end with its shortcut
        _new_chat(ANTIGRAVITY, win, get_box, get_opener, lambda n: n.startswith("New Conversation"))
    box, draft = _box(ANTIGRAVITY, get_box, get_opener, hwnd, mode)
    if draft:
        return _add_to_draft(box, text, mode)
    _paste(box, text, lambda: _text_of(box) == text)  # it ignores set text
    return lambda: _text_of(box) == text


FILL = {CLAUDE: _fill_claude, CODEX: _fill_codex, ANTIGRAVITY: _fill_antigravity}


def ask_agent(agent, question, project=None, image=None, new=False, mode=None):
    """Bring VS Code forward with the question filled in. Call it right after Enter in the bar: it takes focus."""
    text = " ".join(f"{question} {f'Screenshot: {image}' if image else ''}".split())  # a typed newline would send it
    if not text:
        return Result(f"What should I ask {agent}?", ok=False)
    started_in = win32gui.GetForegroundWindow()
    import comtypes
    import uiautomation as auto
    with auto.UIAutomationInitializerInThread():
        hwnd = None
        try:
            hwnd, opened = _find_window(project)
            _bring_forward(hwnd, [started_in] + (vscode_windows() if opened else []))
            landed = FILL[agent](auto.ControlFromHandle(hwnd), hwnd, text, mode, new)
            if not _wait(landed, PANEL_S + (START_S if opened else 0)):
                raise Problem(f"Couldn't check that {agent} got it",
                              "Read it before you send it. If there's nothing, VS Code may be asking "
                              "to allow the link or trust the folder" if agent == CLAUDE else "Read it before you send it")
            where = _project_of(hwnd)
            return Result(f"{agent} is ready", [f"{f'In {where}. ' if where else ''}Press Enter there to send"],
                          took_focus=True, changed=f"Your question is in {agent}'s box, not sent")
        except Draft as e:
            title, line = e.args
            where = project or _project_of(hwnd)    # the same window, whatever was used since

            def again(how):     # it worked: VS Code is in front, so no card
                done = ask_agent(agent, question, where or None, image, mode=how)
                return None if done.ok else done
            return Result(title, [line], ok=False, seconds=20, row=True, took_focus=True,
                          buttons=[("Replace", lambda: again("replace")), ("Append", lambda: again("append")),
                                   ("Cancel", lambda: None)])
        except (Problem, comtypes.COMError) as e:
            title, line = e.args if isinstance(e, Problem) else ("VS Code changed while filling it in", "Ask again")
            return Result(title, [line], ok=False, seconds=12,
                          took_focus=bool(hwnd) and win32gui.GetForegroundWindow() == hwnd)
        finally:
            auto.uiautomation._AutomationClient._instance = None  # it belongs to this thread
