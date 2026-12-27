"""The local connection between Summon and its BetterDiscord plugin, scripts/discord/SummonLink.plugin.js.

A plugin can't be called from outside, so it calls us: it keeps one request open to a server on this PC, and the answer
to that request is the next job. The result comes back in the plugin's next request. link.json tells the plugin the port
and a secret key. Web pages can reach a local port too, but they can't read the key and always send an Origin.
"""
import hmac
import json
import os
import queue
import secrets
import select
import shutil
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOME = Path(os.environ["LOCALAPPDATA"]) / "Summon" / "Discord"
SOURCE = Path(__file__).resolve().parent / "scripts" / "discord" / "SummonLink.plugin.js"
PLUGINS = Path(os.environ["APPDATA"]) / "BetterDiscord" / "plugins"
HOLD_S = 25         # how long a request is kept open with nothing to do. The plugin gives up after 60
CONNECT_S = 1.5     # the plugin is only away for a moment between two requests
MAX_BYTES = 1 << 20


class Offline(Exception):
    """The job never reached Discord, so nothing happened."""


class Lost(Exception):
    """The job was handed over but no result came back, so it may have been done."""


class Failed(Exception):
    """Discord says it couldn't do it."""


class Link:
    def __init__(self, home=HOME):
        self.home = home
        self.turn = threading.Lock()        # one job at a time
        self.changed = threading.Condition()
        self.parked = None      # (queue for its job, its socket) of the plugin's open request
        self.waiting = None     # (job id, queue for its result)
        self.server = None

    # ---- the plugin's side

    def start(self):
        link = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            timeout = 90

            def log_message(self, *_):
                pass

            def answer(self, code, data=None):
                body = json.dumps(data or {}).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                size = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(size) if 0 <= size <= MAX_BYTES else None
                if body is None or not link.allowed(self.headers):
                    self.close_connection = True
                    return self.answer(403)
                try:
                    result = json.loads(body or b"null")
                except ValueError:
                    return self.answer(400)
                if result:
                    link.finished(result.get("id"), result)
                link.serve(self)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.key = secrets.token_urlsafe(32)
        self.home.mkdir(parents=True, exist_ok=True)
        fresh = self.home / "link.tmp"      # swapped in whole, as the plugin may be reading it
        fresh.write_text(json.dumps({"port": self.server.server_port, "key": self.key}), encoding="utf-8")
        fresh.replace(self.home / "link.json")
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def allowed(self, headers):
        return (hmac.compare_digest(headers.get("X-Summon-Key", "").encode(), self.key.encode())
                and "Origin" not in headers and headers.get("Host") == f"127.0.0.1:{self.server.server_port}")

    def serve(self, handler):
        """Keep the plugin's request open until there is a job for it."""
        jobs = queue.Queue(1)
        mine = jobs, handler.connection
        with self.changed:
            if self.parked:
                self.parked[0].put({})      # the plugin was reloaded: let its old request go
            self.parked = mine
            self.changed.notify_all()
        try:
            job = jobs.get(timeout=HOLD_S)
        except queue.Empty:
            with self.changed:
                if self.parked is mine:
                    self.parked = None
            job = {} if jobs.empty() else jobs.get()    # handed over just as time ran out
        try:
            handler.answer(200, job)
        except OSError:
            handler.close_connection = True
            if job:
                self.finished(job["id"], Offline())

    def finished(self, job_id, result):
        with self.changed:
            if self.waiting and self.waiting[0] == job_id:      # else it is late, and nobody waits for it now
                self.waiting[1].put(result)
                self.waiting = None

    # ---- our side

    def _claim(self, wait):
        """The queue of an open request whose other end is still there."""
        until = time.monotonic() + wait
        with self.changed:
            while True:
                if self.parked:
                    (jobs, sock), self.parked = self.parked, None
                    if _alive(sock):
                        return jobs
                    jobs.put({})
                elif not self.changed.wait(max(0, until - time.monotonic())):
                    raise Offline

    def ask(self, do, timeout=8, **what):
        """Have the plugin do one job. Never tried twice. Raises Offline, Lost or Failed."""
        if not self.server:
            raise Offline
        with self.turn:
            jobs, results = self._claim(CONNECT_S), queue.Queue(1)
            job = {"id": uuid.uuid4().hex, "do": do, **what}
            with self.changed:
                self.waiting = job["id"], results
            jobs.put(job)
            try:
                result = results.get(timeout=timeout)
            except queue.Empty:
                with self.changed:
                    self.waiting = None
                raise Lost from None
        if isinstance(result, Exception):
            raise result
        if "error" in result:
            raise Failed(str(result["error"])[:200])
        return result.get("value")


def _alive(sock):
    """False once Discord has closed its end. The plugin sends nothing while it waits, so data means closed too."""
    try:
        return not select.select([sock], [], [], 0)[0]
    except (OSError, ValueError):
        return False


LINK = Link()
ask = LINK.ask


def installed() -> bool:
    """Whether the SummonLink BetterDiscord plugin is installed."""
    return (PLUGINS / SOURCE.name).is_file()


def start():
    """Called once by the tray. Summon works without Discord, so a problem here must not stop it."""
    try:
        update_plugin()
        LINK.start()
    except OSError:
        pass


def update_plugin(first_time=False):
    """Copy the plugin over the installed one if they differ. BetterDiscord then reloads it by itself."""
    installed = PLUGINS / SOURCE.name
    if first_time or installed.exists() and installed.read_bytes() != SOURCE.read_bytes():
        shutil.copyfile(SOURCE, installed)
        return True
    return False


if __name__ == "__main__":
    if sys.argv[1:] != ["--install"]:
        raise SystemExit("python discord_link.py --install")
    if not PLUGINS.exists():
        raise SystemExit("BetterDiscord isn't installed")
    update_plugin(first_time=True)
    print("Installed. Turn on SummonLink in Discord: Settings, BetterDiscord, Plugins.")
