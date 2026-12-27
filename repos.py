"""Git in your projects, and a terminal in one with a command typed but not sent. See docs/bar.md#git-and-terminal.

Nothing here force pushes, waits for a password or leaves a merge half done: one that would conflict is never started.
"""
import base64
import contextlib
import difflib
import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import psutil
import win32gui

import actions
import agents
import connectors
import corrections
import windows
from actions import ASK_S, LOOK_S, MAX_FILES, MAX_LINES, Result

TOOLS = {"run_git", "open_terminal"}
NAMES = Path(__file__).resolve().parent / "project_names.json"     # misheard names: {"sniptical": "snip-to-cal"}
GIT = shutil.which("git") or r"C:\Program Files\Git\cmd\git.exe"
LOCAL_S, NET_S, CHANGE_S = 20, 120, 300     # longest wait for git: on this PC, with GitHub, and while it changes files
RECENT = 8                                  # commits listed by "git log"
FEW, ONE_LINE = 3, 46                       # commits shown after a pull, push or fetch, and letters of each
TERMINAL = "CASCADIA_HOSTING_WINDOW_CLASS"  # Windows Terminal's windows
OPEN_S = 5                                  # longest wait for one to open


class Stopped(Exception):
    """Git couldn't do it. Holds the card that says why."""

    def __init__(self, result):
        super().__init__(result.title)
        self.result = result


@dataclass
class State:
    branch: str = ""        # "" when it isn't on one
    upstream: str = ""      # the branch on GitHub it follows, e.g. "origin/main"
    ahead: int = None       # commits GitHub doesn't have, as of the last fetch. None if that branch is gone
    behind: int = None
    files: list = field(default_factory=list)   # not committed: (path, what happened to it)


def run_tool(name, args, said="", front=None):
    return globals()[name](**args, said=said, front=front)

# ---------------------------------------------------------------- what was asked


def _names():
    try:
        return json.loads(NAMES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _sounds_like(name, least=0.6):
    """Projects spelled nearly like this, closest first. least is how close, up to 1."""
    names = {windows._plain(p.name): p for p in reversed(agents.project_folders())}
    return [names[n] for n in difflib.get_close_matches(windows._plain(name), names, 3, least)]


def configured() -> bool:
    """Whether Git is installed."""
    return bool(shutil.which("git") or Path(r"C:\Program Files\Git\cmd\git.exe").is_file())


def available() -> bool:
    """Whether the optional Git connector is turned on."""
    return connectors.enabled("git", auto=configured)


def phrase(words):
    """(tool, input) for "git pull", "push snip to cal" and the like, else None, which leaves it to Haiku."""
    if not available():
        return None
    words = re.sub(r"^get (?=(?:pull|push|status|fetch|log)\b)", "git ", words)     # how dictation hears it
    m = re.fullmatch(r"git (pull|push|status|fetch|log)(?: (?:in|on|for|from))?(?: (.+))?", words) or \
        re.fullmatch(r"(pull|push)(?: in)? (.+)", words)
    if not m:
        return None
    name = re.sub(r"^(?:my|the) | (?:project|folder|repo)$", "", m[2] or "")
    if not name or name == "this" and words not in ("pull this", "push this"):
        return "run_git", {"action": m[1], "project": None}
    heard = windows._plain(name)
    known = [p for p in agents.project_folders() if windows._plain(p.name) == heard]
    if known:
        return "run_git", {"action": m[1], "project": known[0].name}
    if re.match(r"-|(?:origin|upstream)\b|(?:main|master)$", name):     # part of the command
        return None
    git = words.startswith("git ")      # without it, "pull up notepad" isn't about a project
    if heard in _names() or _sounds_like(name, 0.6 if git else 0.8) or git and actions.projects_called(name):
        return "run_git", {"action": m[1], "project": name}     # _which asks if it isn't sure
    return None


def _which(name, front, said, verb, act, git=True):
    """act(folder) for the project they mean, or a card that asks when that isn't certain."""
    plain = windows._plain
    known = agents.project_folders()
    heard, teach = plain(name or ""), False
    if name:
        learned = _names()
        found = actions.projects_called(learned.get(heard, name))
        # Haiku can pick a project they didn't name, so git needs to hear the name or have been taught it
        certain = bool(found) and plain(found[0].name) == plain(learned.get(heard, name)) and (
            not git or any(n in plain(said) for n in [plain(found[0].name)] + [
                n for n, meant in learned.items() if meant == found[0].name]) or bool(corrections.replay(said)))
        teach = not found or len(found) == 1    # part of several names stays a question
        found = found or _sounds_like(name)
        nothing = Result(f"No project called “{name}”", ["It has to have been opened in VS Code before"], ok=False)
    else:
        code = agents.vscode_windows()
        here = plain(agents._project_of(front)) if front in code else ""
        found = [p for p in known if plain(p.name) == here]
        certain = bool(found)
        if not found:
            opened = [plain(agents._project_of(h)) for h in code]
            found = [p for p in known if plain(p.name) in opened]
        nothing = Result("Which project?", ["Say its name, or ask from its VS Code window"], ok=False)
    if git:
        repos = [p for p in found if actions.in_repo(str(p))]
        if found and not repos and (name or certain):
            return Result(f"{found[0].name} isn't a git repo", ok=False)
        found = repos
    if not found:
        return nothing
    if certain and len(found) == 1:
        return act(found[0])

    def pick(folder):
        result = act(folder)
        if teach and heard != plain(folder.name):
            with contextlib.suppress(OSError):
                NAMES.write_text(json.dumps({**_names(), heard: folder.name}, ensure_ascii=False, indent=2), encoding="utf-8")
                result.notes.append(f"“{name}” means {folder.name} from now on")
        return result
    names = [p.name for p in found]
    label = lambda p: p.name if names.count(p.name) == 1 else f"{p.parent.name} › {p.name}"
    return Result(f"{verb} {names[0]}?" if len(found) == 1 else "Which project?", seconds=ASK_S,
                  buttons=[(f"{verb} {label(p)}", lambda p=p: pick(p)) for p in found[:MAX_FILES]])

# ---------------------------------------------------------------- git


def _git(folder, *args, seconds=LOCAL_S):
    """(exit code, what it printed, its errors). It fails instead of asking for a password or opening an editor."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "", "GCM_INTERACTIVE": "never", "GIT_EDITOR": "true",
           "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"}
    proc = subprocess.Popen([GIT, "-c", "core.quotepath=off", "-C", str(folder), *args], env=env,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        out, err = proc.communicate(timeout=seconds)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(psutil.Error):     # the programs it started would keep this waiting
            for child in psutil.Process(proc.pid).children(recursive=True):
                child.kill()
        proc.kill()
        proc.communicate()
        raise Stopped(Result("Git took too long, so I stopped it", [folder.name], ok=False)) from None
    return proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


def _failed(title, folder, err, command=""):
    """A Stopped with git's own reason, and a terminal to try the command in."""
    err = re.sub(r"//[^/@\s]+@", "//", err)     # a sign-in can be part of the address
    buttons = [("Open a terminal", lambda: _open(folder, command))] if command else []
    if re.search(r"could not resolve host|failed to connect|connection (?:timed out|was reset)|timed out after", err, re.I):
        return Stopped(Result("Can't reach GitHub", ["Check your internet. Nothing was changed."], ok=False))
    if re.search(r"could not read username|interactivity has been disabled|authentication failed", err, re.I):
        return Stopped(Result("GitHub wants you to sign in", ["Press Enter in the terminal and it will ask."],
                              ok=False, buttons=buttons))
    said = [m[1] for m in re.finditer(r"^(?:remote: )?(?:fatal|error): *(.+)", err, re.M)] or err.split("\n")
    return Stopped(Result(title, [folder.name, said[0].strip()[:300]], ok=False, buttons=buttons))


def _state(folder):
    code, out, err = _git(folder, "status", "--porcelain=v2", "--branch", "-z")
    if code:
        raise _failed("Git couldn't read that project", folder, err)
    now, rows = State(), iter(out.split("\0"))
    for row in rows:
        kind, _, rest = row.partition(" ")
        if kind == "#":
            key, _, value = rest.partition(" ")
            if key == "branch.head" and value != "(detached)":
                now.branch = value
            elif key == "branch.upstream":
                now.upstream = value
            elif key == "branch.ab":
                now.ahead, now.behind = (abs(int(n)) for n in value.split())
        elif kind == "?":
            now.files.append((rest, "new"))
        elif kind == "u":
            now.files.append((rest.split(" ", 9)[9], "conflict"))
        elif kind == "1":
            how = rest[:2]
            now.files.append((rest.split(" ", 7)[7], "deleted" if "D" in how else "new" if "A" in how else "changed"))
        elif kind == "2":
            now.files.append((rest.split(" ", 8)[8], "renamed"))
            next(rows, None)        # its old name
    return now


def _count(n, thing):
    return f"{n} {thing}" if n == 1 else f"{n} {thing}s"


def _commits(folder, *which):
    """[(its first line, how long ago)], newest first."""
    out = _git(folder, "log", "--format=%s%x1f%cr", *which)[1]
    return [tuple(row.split("\x1f")) for row in out.splitlines() if "\x1f" in row]


def _head(folder):
    return _git(folder, "rev-parse", "HEAD")[1].strip()


def _merging(folder):
    return _git(folder, "rev-parse", "-q", "--verify", "MERGE_HEAD")[0] == 0


def _list(title, folder, rows, **more):
    """A card of files or commits."""
    left = len(rows) - MAX_LINES
    return Result(title, items=rows[:MAX_LINES], subtitle=folder.name, footer=f"+ {left} more" if left > 0 else "",
                  **{"seconds": LOOK_S, **more})


def _glance(title, folder, commits, note="", **more):
    """A small card after a pull, push or fetch: the newest few commits, a line each. "git log" lists them in full."""
    rows = [text if len(text) <= ONE_LINE else text[:ONE_LINE - 1].rstrip() + "…" for text, _ in commits[:FEW]]
    left = len(commits) - FEW
    return Result(title, items=rows, subtitle=folder.name, seconds=LOOK_S,
                  footer=" · ".join(filter(None, [f"+ {left} more" if left > 0 else "", note])), **more)


def _button(action, folder):
    return action.capitalize(), lambda: _do(action, folder)


def _in_code(folder):
    return "Open in VS Code", lambda: actions.open_project(folder.name)


def _fetch(folder, command):
    code, _, err = _git(folder, "fetch", seconds=NET_S)
    if code:
        raise _failed("Couldn't check GitHub", folder, err, command)


def _on_branch(folder, now):
    if not now.branch:
        raise Stopped(Result(f"{folder.name} isn't on a branch", ["Nothing was changed."], ok=False,
                             buttons=[_in_code(folder)]))


def _pull(folder):
    now = _state(folder)
    _on_branch(folder, now)
    if not now.upstream:
        return Result(f"{now.branch} isn't on GitHub yet", [f"There is nothing to pull into {folder.name}."], ok=False)
    if _merging(folder):
        return Result("A merge is already under way", [f"Finish or cancel it in {folder.name} first."], ok=False,
                      buttons=[_in_code(folder)])
    _fetch(folder, "git pull")
    now = _state(folder)
    if now.behind is None:
        return Result(f"GitHub has no {now.upstream.partition('/')[2]} branch any more", [folder.name], ok=False)
    if not now.behind:
        return Result("Already up to date", [folder.name + (f" has {_count(now.ahead, 'commit')} to push" if now.ahead
                                                            else "")],
                      buttons=[_button("push", folder)] if now.ahead else [])
    if now.ahead:
        return _apart(folder, now, "Not pulled")
    return _bring_in(folder, now, "--ff-only")


def _bring_in(folder, now, how):
    """Add GitHub's commits to this branch."""
    before = _head(folder)
    code, _, err = _git(folder, "merge", how, "--no-autostash", now.upstream, seconds=CHANGE_S)
    if code:
        if _merging(folder):        # there was none before, so it is this one
            _git(folder, "merge", "--abort", seconds=CHANGE_S)
        files = [line.strip() for line in err.splitlines() if line.startswith("\t")]
        if files:
            return _list("Not pulled: uncommitted work", folder, files, ok=False, seconds=ASK_S,
                         lines=["Pulling would overwrite these. Commit or undo them first."], buttons=[_in_code(folder)])
        raise _failed("Couldn't pull", folder, err, "git pull")
    after = _head(folder)

    def undo():
        if (_head(folder), _state(folder).branch) != (after, now.branch):
            return Result("Can't undo that pull", [f"{folder.name} has newer commits or is on another branch."], ok=False)
        # --keep refuses rather than lose changes that aren't committed
        if _git(folder, "reset", "--keep", before, seconds=CHANGE_S)[0]:
            return Result("Can't undo that pull", ["You've since changed files that it brought in."], ok=False)
        return Result("Pull undone", [f"{folder.name} is back to how it was."], undid=changed)
    changed = f"{folder.name} was pulled"
    files = _git(folder, "diff", "--shortstat", before, after)[1].strip().partition(",")[0]
    return _glance(f"Pulled {_count(now.behind, 'commit')}", folder, _commits(folder, f"{before}..{now.upstream}"),
                   files, undo=undo, changed=changed)


def _apart(folder, now, title):
    """You and GitHub both have new commits. Tries the merge without touching a file, to say whether it conflicts."""
    code, out, _ = _git(folder, "merge-tree", "--write-tree", "--name-only", "--no-messages", "-z", "HEAD", now.upstream)
    sides = f"You have {_count(now.ahead, 'new commit')} and GitHub has {now.behind}."
    if code == 1:
        files = [f for f in dict.fromkeys(out.split("\0")[1:]) if f]
        return _list(f"{title}: merge conflict", folder, files, ok=False, seconds=ASK_S,
                     lines=[f"{sides} Nothing was changed."], buttons=[_in_code(folder)])
    merge = [("Merge them", lambda: _tried(lambda: _bring_in(folder, _state(folder), "--no-edit")))] if not code else []
    return Result(f"{title}: GitHub has commits you don't",
                  [sides + (" They don't conflict." if merge else ""), f"Nothing was changed in {folder.name}."],
                  ok=False, seconds=ASK_S, buttons=merge + [_in_code(folder)], row=True)


def _push(folder):
    now = _state(folder)
    _on_branch(folder, now)
    if now.upstream.partition("/")[2] != now.branch:      # it follows none, or another one such as origin/main
        remotes = _git(folder, "remote")[1].split()
        if not remotes:
            return Result(f"{folder.name} isn't linked to GitHub", ok=False)
        command = f"git push -u {'origin' if 'origin' in remotes else remotes[0]} {now.branch}"
        return Result(f"{now.branch} follows {now.upstream}" if now.upstream else f"{now.branch} isn't on GitHub yet",
                      [f"This gives it its own branch on GitHub: {command}"], ok=False, seconds=ASK_S,
                      buttons=[("Type it in a terminal", lambda: _open(folder, command))])
    if now.ahead == 0:
        return _nothing_to_push(folder, now)
    # "simple" pushes this branch only, and only to its namesake
    _, out, err = _git(folder, "-c", "push.default=simple", "push", "--porcelain", seconds=NET_S)
    row = next((line.split("\t") for line in out.splitlines() if re.match(r".\t\S*:refs/heads/\S+\t", line)), None)
    if not row:
        raise _failed("Couldn't push", folder, err, "git push")
    flag, _, what = row[:3]
    if flag == "!" and re.search(r"fetch first|non-fast-forward", what):
        _fetch(folder, "git pull")
        now = _state(folder)
        return _apart(folder, now, "Not pushed") if now.ahead and now.behind else _nothing_to_push(folder, now)
    if flag == "!":
        raise _failed("GitHub refused the push", folder, err if "remote: error" in err else f"error: {what}", "git push")
    if flag == "=":
        return _nothing_to_push(folder, now)
    sent = _commits(folder, what.split()[0]) if ".." in what else _commits(folder, "-1")
    return _glance(f"Pushed {_count(len(sent), 'commit')}" if ".." in what else "Pushed the branch", folder, sent,
                   f"to {now.branch}", changed=f"{folder.name} was pushed")


def _nothing_to_push(folder, now):
    left = f"{folder.name} has {_count(len(now.files), 'file')} with changes to commit first." if now.files else folder.name
    return Result("Nothing to push", [left], buttons=[_button("pull", folder)] if now.behind else [])


def _fetch_new(folder):
    _fetch(folder, "git fetch")
    now = _state(folder)
    if not now.behind:
        return Result("Nothing new on GitHub", [folder.name])
    return _glance(f"{_count(now.behind, 'new commit')} on GitHub", folder, _commits(folder, f"HEAD..{now.upstream}"),
                   buttons=[_button("pull", folder)])


def _status(folder):
    now = _state(folder)
    waiting = [_count(now.ahead, "commit") + " to push"] if now.ahead else []
    waiting += [f"{now.behind} to pull"] if now.behind else []
    where = f"On {now.branch}" if now.branch else "Not on a branch"
    if now.ahead is not None:       # only a fetch asks GitHub
        where += f": {', '.join(waiting) or 'level with GitHub'} as of the last fetch"
    buttons = [_button("pull" if now.behind else "push", folder)] if waiting else []
    if not now.files:
        return Result("Nothing to commit", [folder.name, where], info=True, seconds=LOOK_S, buttons=buttons)
    return _list(f"{_count(len(now.files), 'file')} to commit", folder, now.files, lines=[where], buttons=buttons)


def _log(folder):
    recent = _commits(folder, f"-{RECENT}")
    return _list("Recent commits", folder, recent) if recent else Result("No commits yet", [folder.name], ok=False)


ACTIONS = {"pull": _pull, "push": _push, "fetch": _fetch_new, "status": _status, "log": _log}
ASKING = {"pull": "Pull", "push": "Push", "fetch": "Check", "status": "Status of", "log": "Commits in"}


def _tried(fn):
    try:
        return fn()
    except Stopped as e:
        return e.result


def _do(action, folder):
    return _tried(lambda: ACTIONS[action](folder))


def run_git(action, project=None, said="", front=None):
    return _which(project, front, said, ASKING[action], lambda folder: _do(action, folder))

# ---------------------------------------------------------------- terminal


def _typed(command):
    """A PowerShell script that types the command at the first prompt and leaves Enter to you."""
    # As base64, no quote in the command can end the string early and run the rest
    text = base64.b64encode(command.encode()).decode()
    script = ("$null = Register-EngineEvent PowerShell.OnIdle -MaxTriggerCount 1 -Action { $row = [Console]::CursorTop; "
              "[Microsoft.PowerShell.PSConsoleReadLine]::Insert([Text.Encoding]::UTF8.GetString("
              f"[Convert]::FromBase64String('{text}'))); "
              # PowerShell draws the prompt again if the cursor ends on another row, showing a wrapped command twice
              "if ([Console]::CursorTop -ne $row) { [Microsoft.PowerShell.PSConsoleReadLine]::BeginningOfLine() } }")
    return base64.b64encode(script.encode("utf-16-le")).decode()


def _terminals():
    found = []
    win32gui.EnumWindows(lambda h, _: found.append(h) if win32gui.IsWindowVisible(h)
                         and win32gui.GetClassName(h) == TERMINAL else None, None)
    return found


def _open(folder, command=""):
    """Open a terminal there with the command typed. Never sends it."""
    command = re.sub(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+", " ", command)     # a line break in it would be an Enter
    command = actions.unquoted(command).strip()
    shell = ["powershell.exe", "-NoExit"] + (["-EncodedCommand", _typed(command)] if command else [])
    before, wt = _terminals(), shutil.which("wt")
    if wt:      # it takes ; as the end of a command
        subprocess.Popen([wt, "-w", "new", "-d", str(folder).replace(";", r"\;"), *shell])
        end = time.time() + OPEN_S
        while time.time() < end:
            new = [h for h in _terminals() if h not in before]
            if new:
                if win32gui.GetForegroundWindow() != new[0]:
                    windows.bring_up(new[0])
                break
            time.sleep(0.1)
    else:
        subprocess.Popen(shell, cwd=folder, creationflags=subprocess.CREATE_NEW_CONSOLE)
    return Result(f"Terminal in {folder.name}", [f"Press Enter to run: {command}"] if command else [], seconds=3,
                  took_focus=True)


def open_terminal(project=None, command="", said="", front=None):
    return _which(project, front, said, "Open", lambda folder: _open(folder, command or ""), git=False)
