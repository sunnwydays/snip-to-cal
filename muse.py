"""Text-only bridge between Summon and the Muse extension in Brave.

Brave starts this file as a Native Messaging host. The tray connects to that
process over an authenticated local pipe. Only JSON bytes cross either link.
"""
import json
import os
import queue
import re
import struct
import sys
import threading
import time
import uuid
from multiprocessing import AuthenticationError
from multiprocessing.connection import Client, Listener
from pathlib import Path

import connectors

HOME = Path(os.environ["LOCALAPPDATA"]) / "Summon" / "Muse"
KEY = HOME / "pipe.key"
HOST = "com.summon.muse"
PIPE = r"\\.\pipe\summon-muse-" + os.environ["USERNAME"]
ADDRESS = r"(?:ask\s+)?(?:muse|arlo)"
BUSY = threading.Lock()
UNCERTAIN = "Connection lost. Check Muse before asking again."


def configured() -> bool:
    """Whether the Muse Native Messaging host and pipe key have been installed."""
    return (HOME / "host.json").is_file() and KEY.is_file()


def available() -> bool:
    """Whether the optional Muse / Arlo connector is turned on."""
    return connectors.enabled("muse", auto=configured)


def asks_to_open(text):
    """"Open Muse" or "show me in Muse" is about the window, not a question to send."""
    if not available():
        return False
    return bool(re.fullmatch(rf"\s*(?:open|show)(?: me)?(?: up)?(?: it| this)?(?: in| on)? {ADDRESS}[.!?]*\s*",
                             text, re.I))


def parse(text):
    """Accept a leading command or a trailing spoken address. Only the prefix can be abbreviated."""
    if not available() or asks_to_open(text):
        return None
    match = re.fullmatch(rf"\s*(?:{ADDRESS}|m)(?:[,:]|[.!?]+(?=\s|$)|\s|$)\s*(.*)", text, re.I | re.S)
    if match:
        return match[1].strip()
    suffix = re.search(rf"(?:\s+|,\s*){ADDRESS}[.!?,]*\s*$", text, re.I)
    if suffix:
        return text[:suffix.start()].strip()


def exchange(wait=75, **data):
    if not BUSY.acquire(timeout=1):     # reading a video's speed takes a moment, a question to Muse much longer
        return {"error": "Still waiting for Muse."}
    try:
        with Client(PIPE, authkey=KEY.read_bytes()) as conn:
            try:
                conn.send_bytes(json.dumps(data).encode())
                if conn.poll(wait):
                    return json.loads(conn.recv_bytes(1 << 20))
            except (EOFError, OSError, ValueError):
                pass
            return {"error": UNCERTAIN}
    except (OSError, EOFError, AuthenticationError):
        return {"error": "Open Brave and click the Summon Muse extension to reconnect."}
    finally:
        BUSY.release()


def video_speed(title, rate=None):
    """The speed of what plays in Brave with this title, after setting it if a rate is given. Else {"error": ...}."""
    # An extension from before this existed only sees openTab, and says that tab is closed
    return exchange(wait=5, speed={"title": title, "rate": rate}, openTab=-1)


def play_pause(name, action, tab=None):
    """"play" or "pause" one Brave tab, by a site ("YouTube Music"), "music", "video", words in its title, or its id.
    {"done", "title", "tab"}, {"already", "title"} or {"error"}. None if the extension didn't answer."""
    # An extension from before this existed only sees openTab, like in video_speed
    got = exchange(wait=5, media={"name": name, "action": action, "tab": tab}, openTab=-1)
    return got if got.get("media") else None


_tab = None     # the tab of the last answer


def raise_window():
    """Go to Brave's Muse window, on any desktop, which the extension alone can't do. False if none is found."""
    import windows

    # the window takes the tab's title, such as "Chat — Arlo - Brave"
    return windows.bring_up_titled(rf"\b{ADDRESS}\b.*- Brave$", wait=1)


def open_chat(tab=None):
    """Show the Muse chat: the tab given or last answered from, else its window, else the site."""
    from actions import Result, webbrowser

    tab = tab if tab is not None else _tab
    if tab is not None:
        opened = exchange(openTab=tab)
        if "error" in opened:
            return Result("Check Muse", [opened["error"]], ok=False)
        time.sleep(0.2)     # for the tab to take over the window's title
    if not raise_window() and tab is None:
        webbrowser.open("https://muse.ai/")


def ask(question):
    from actions import Result

    if not question:
        return Result("What should I ask Muse?", ok=False)
    if len(question) > 8000:
        return Result("Ask Muse in 8,000 characters or fewer", ok=False)
    return result_card(exchange(question=question))


def result_card(response):
    from actions import Result, reading_time

    chat = None
    if "tab" in response:
        global _tab
        _tab = response["tab"]
        chat = lambda tab=_tab: open_chat(tab)
    if "reply" in response:
        return Result("Muse replied", body=response["reply"], copy=response["reply"], chat=chat,
                      seconds=reading_time(response["reply"]))
    return Result("Muse needs attention", [response["error"]], ok=False, chat=chat,
                  seconds=60 if "tag" in response else 20)


def serve(listener, replies):
    while True:
        try:
            with listener.accept() as conn:
                request = json.loads(conn.recv_bytes(1 << 20))
                request["id"] = uuid.uuid4().hex
                encoded = json.dumps(request).encode()
                sys.stdout.buffer.write(struct.pack("<I", len(encoded)) + encoded)
                sys.stdout.buffer.flush()
                # A slow reply to a timed-out request must never reach the next card.
                deadline = time.monotonic() + 70
                while True:
                    try:
                        answer = replies.get(timeout=max(0, deadline - time.monotonic()))
                    except queue.Empty:
                        answer = {"error": UNCERTAIN}
                        break
                    if answer.get("id") == request["id"]:
                        break
                conn.send_bytes(json.dumps(answer).encode())
        except (EOFError, OSError, ValueError, AuthenticationError):
            continue


def host():
    replies = queue.Queue()
    with Listener(PIPE, authkey=KEY.read_bytes()) as listener:
        threading.Thread(target=serve, args=(listener, replies), daemon=True).start()
        # EOF means Brave closed the port. Don't leave a listener behind.
        stream = sys.stdin.buffer
        while header := stream.read(4):
            size, = struct.unpack("<I", header)
            if size > 1 << 20:
                break
            replies.put(json.loads(stream.read(size)))


def install(extension_id):
    import winreg

    if not re.fullmatch("[a-p]{32}", extension_id):
        raise SystemExit("Supply the extension ID from brave://extensions")
    HOME.mkdir(parents=True, exist_ok=True)
    if not KEY.exists():
        KEY.write_bytes(os.urandom(32))
    launcher = HOME / "host.cmd"
    launcher.write_text(f'@echo off\n"{sys.executable}" "{Path(__file__).resolve()}" --host\n')
    manifest = HOME / "host.json"
    manifest.write_text(json.dumps({
        "name": HOST, "description": "Summon Muse", "type": "stdio", "path": str(launcher),
        "allowed_origins": [f"chrome-extension://{extension_id}/"],
    }))
    path = rf"Software\Google\Chrome\NativeMessagingHosts\{HOST}"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, str(manifest))


if __name__ == "__main__":
    if sys.argv[1:] == ["--host"]:
        host()
    elif len(sys.argv) == 3 and sys.argv[1] == "--install":
        install(sys.argv[2])
