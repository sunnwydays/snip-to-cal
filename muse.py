"""Text-only bridge between Jarvis and the Muse extension in Brave.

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

HOME = Path(os.environ["LOCALAPPDATA"]) / "Jarvis" / "Muse"
KEY = HOME / "pipe.key"
HOST = "com.jarvis.muse"
PIPE = r"\\.\pipe\jarvis-muse-" + os.environ["USERNAME"]
ADDRESS = r"(?:ask\s+)?(?:muse|arlo)"
BUSY = threading.Lock()
UNCERTAIN = "Connection lost. Check Muse before asking again."


def parse(text):
    """Accept a leading command or a trailing spoken address. Only the prefix can be abbreviated."""
    match = re.fullmatch(rf"\s*(?:{ADDRESS}|m)(?:[,:]|[.!?]+(?=\s|$)|\s|$)\s*(.*)", text, re.I | re.S)
    if match:
        return match[1].strip()
    suffix = re.search(rf"(?:\s+|,\s*){ADDRESS}[.!?,]*\s*$", text, re.I)
    if suffix:
        return text[:suffix.start()].strip()


def exchange(**data):
    if not BUSY.acquire(blocking=False):
        return {"error": "Still waiting for Muse."}
    try:
        with Client(PIPE, authkey=KEY.read_bytes()) as conn:
            try:
                conn.send_bytes(json.dumps(data).encode())
                if conn.poll(75):
                    return json.loads(conn.recv_bytes(1 << 20))
            except (EOFError, OSError, ValueError):
                pass
            return {"error": UNCERTAIN}
    except (OSError, EOFError, AuthenticationError):
        return {"error": "Open Brave and click the Jarvis Muse extension to reconnect."}
    finally:
        BUSY.release()


def ask(question):
    from actions import Result

    if not question:
        return Result("What should I ask Muse?", ok=False)
    if len(question) > 8000:
        return Result("Ask Muse in 8,000 characters or fewer", ok=False)
    return result_card(exchange(question=question))


def result_card(response):
    from actions import ANSWER_S, Result

    buttons = []
    if "tag" in response:
        def check():
            return result_card(exchange(checkTab=response["tab"], tag=response["tag"]))
        buttons.append(("Check reply", check))
    if "tab" in response:
        def open_chat():
            opened = exchange(openTab=response["tab"])
            if "error" in opened:
                return Result("Check Muse", [opened["error"]], ok=False)
        buttons.append(("Open Muse", open_chat))
    if "reply" in response:
        return Result("Muse replied", body=response["reply"], copy=response["reply"], buttons=buttons, seconds=ANSWER_S)
    return Result("Muse needs attention", [response["error"]], ok=False, buttons=buttons, seconds=60 if "tag" in response else 20)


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
        "name": HOST, "description": "Jarvis Muse", "type": "stdio", "path": str(launcher),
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
