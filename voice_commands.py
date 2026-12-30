"""Short commands heard on this PC while the bar is open, as Wispr Flow is often not listening yet when one is said.

A small Vosk model picks from the phrases below and nothing else, which it does well and fast. Get the model with
.venv\\Scripts\\python.exe voice_commands.py --install
"""
import array
import contextlib
import ctypes
import json
import logging
import re
import sys
import threading
import time
import zipfile
from ctypes import wintypes
from pathlib import Path

import requests
import win32event

MODEL = Path(__file__).resolve().parent / "models" / "vosk-model-small-en-us-0.15"
MODEL_URL = f"https://alphacephei.com/vosk/models/{MODEL.name}.zip"

# Only ones that do no harm if misheard, so nothing that sends, saves or deletes. CLOSE is the exception.
# router._direct must know every one, so none waits for Haiku.
MEDIA = ("pause", "play", "resume", "unpause", "next", "next song", "skip", "previous",
         "volume up", "volume down", "louder", "quieter", "mute", "unmute",
         "faster", "slower", "normal speed", "go to the video")
# One thing of several: "pause my YouTube Music". Needs the Summon extension
NAMED = tuple(f"{do} {what}" for do in ("pause", "resume", "unpause")
              for what in ("my YouTube Music", "YouTube Music", "YouTube", "my YouTube", "my music", "the music", "the video"))
STARTS = ("pause", "play", "resume", "unpause")     # these wait like CARDS, as a name can follow: "pause ... my music"
SCREEN = ("night light on", "night light off", "toggle night light", "toggle the night light",
          "turn on night light", "turn off night light",
          "turn on the night light", "turn off the night light", "turn the night light on", "turn the night light off",
          "brightness up", "brightness down", "brighter", "dimmer")
WINDOWS = ("minimize", "minimize this", "maximize", "maximize this", "full screen", "go back", "switch back",
           "pin this", "keep this on top", "unpin this", "snap left", "snap right",
           *(f"{put} the {side}" for put in ("put this on", "move this to") for side in ("left", "right", "top", "bottom")),
           *(f"{put} {my} {which} {screen}" for put in ("put this on", "move this to") for my in ("my", "the")
             for which in ("left", "right", "main", "second", "other") for screen in ("monitor", "screen")))
CLOSE = tuple(f"close {which}{what}" for what in ("window", "tab", "app") for which in ("", "this ", "the "))     # these wait like CARDS, to be surer nothing follows
DESKTOPS = ("next desktop", "previous desktop", "move this to the next desktop", "move this to the previous desktop",
            *(f"{go} desktop {n}" for go in ("switch to", "go to", "move this to") for n in ("one", "two", "three")))
CARDS = ("to do", "to do list", "my to do list", "schedule", "my schedule", "today's schedule", "buy list", "media",
         "what's playing", "clipboard", "volume mixer", "copy text",
         "PC", "my PC", "PC usage", "PC stats", "PC info", "PC specs", "my computer", "computer usage", "computer resources",
         "CPU", "CPU usage", "memory", "memory usage", "RAM", "RAM usage", "what's using my memory", "what's using my RAM",
         "what's using my CPU", "GPU", "GPU usage", "my GPU", "what's using my GPU",
         "battery", "battery life", "storage", "disk space", "disk usage",
         "AI usage", "Claude usage", "Codex usage", "Antigravity usage", "Gemini usage")
_DASH_CARDS = ("to do", "to do list", "my to do list", "schedule", "my schedule", "today's schedule", "buy list")
_AI_CARDS = ("AI usage", "Claude usage", "Codex usage", "Antigravity usage", "Gemini usage")
_PRINTER_CARDS = ("printer", "printer status", "print status", "how's my print", "check my print")
_SPEED_MEDIA = ("faster", "slower", "normal speed")
APPS = ("open discord", "open spotify", "open notepad", "open settings", "open brave", "open wispr flow",
        "check discord")
QUICK = MEDIA + NAMED + SCREEN + WINDOWS + DESKTOPS
PHRASES = QUICK + CLOSE + CARDS + APPS


def active_phrases() -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return (quick, all_phrases) filtered to the connectors that are currently enabled."""
    import actions
    import ai_usage
    import discord_chats
    import muse
    import printer

    media_phrases = MEDIA + NAMED if muse.available() else tuple(p for p in MEDIA if p not in _SPEED_MEDIA)
    cards = tuple(
        p for p in CARDS
        if not (p in _DASH_CARDS and not actions.dash_available())
        and not (p in _AI_CARDS and not ai_usage.available())
    )
    if printer.available():
        cards += _PRINTER_CARDS
    apps = APPS if discord_chats.available() else tuple(p for p in APPS if p != "check discord")
    every = media_phrases + SCREEN + WINDOWS + DESKTOPS
    return tuple(p for p in every if p not in STARTS), every + CLOSE + cards + apps


# How a phrase sounds in words the model knows, where that differs
SOUNDS = {"unpause": ("un pause", "on pause"), "unmute": ("un mute", "on mute"),
          "unpin this": ("un pin this", "on pin this"),
          "open wispr flow": ("open whisper flow", "open whisper", "whisper flow"),
          "open discord": ("open discord", "discord"),
          "check discord": ("check discord", "discord messages"),
          # "antigravity" isn't a word it knows. A tool's name by itself asks for its usage
          "AI usage": ("ai usage", "a i usage", "usage"),
          "Claude usage": ("claude usage", "claude"), "Codex usage": ("codex usage", "codex"),
          "Antigravity usage": ("anti gravity usage", "anti gravity")}
MIC = "intel"           # in the name of the mic to use. Without one like it, Windows' default
QUIET_MS = 200          # this much quiet ends a command
LONGER_MS = 500         # and this much one of STARTS, CLOSE, CARDS or APPS, which often start a longer request: "to do, email Alex"
ALONE_MS = 1100         # a command said sooner than this after something else is part of that. The model makes words
                        # out about 400 ms late, so it is a gap of about 700
NOISE_MS = 300          # a sound that is no word and is shorter than this is a click or a key, and doesn't count
QUIET = 0.12            # quiet is below this share of the loudest moment of what was said
RATE = 16000
CHUNK_MS = 20


class Ear:
    """Works out commands from sound, a chunk at a time."""

    def __init__(self):
        import vosk
        vosk.SetLogLevel(-1)
        self._quick, phrases = active_phrases()
        self._phrases = {sound: phrase for phrase in phrases for sound in _sounds(phrase)}
        self._vosk = vosk.KaldiRecognizer(vosk.Model(str(MODEL)), RATE, json.dumps([*self._phrases, "[unk]"]))
        self.reset()
        self.hear(bytes(RATE))      # the first time is slow
        self.reset()

    def reset(self):
        self._vosk.Reset()
        self._now = 0               # ms of sound so far
        self._over = -ALONE_MS      # when something was last said
        self._held = None           # a phrase that waits for more quiet
        self._next()

    def _next(self):
        self._loudest = self._quiet = 0
        self._began = None          # when the words being said were first made out

    def hear(self, chunk):
        """The phrase that was just finished, or None."""
        self._now += CHUNK_MS
        ended = self._vosk.AcceptWaveform(chunk)
        level = max(map(abs, array.array("h", chunk)))
        self._loudest = max(self._loudest, level)
        self._quiet = self._quiet + CHUNK_MS if level < QUIET * self._loudest else 0
        if self._held:
            phrase = self._held
            if self._quiet and self._quiet < LONGER_MS:
                return None
            done, self._held, self._over = self._quiet > 0, None, self._now     # not quiet: more is being said
            self._next()
            return phrase if done else None
        if self._began is None and json.loads(self._vosk.PartialResult())["partial"]:
            self._began = self._now
        # Over music it never gets quiet, but the model can still tell when the words have ended
        if not ended and self._quiet < QUIET_MS:
            return None
        said = json.loads(self._vosk.Result() if ended else self._vosk.FinalResult())["text"]
        began = self._now if self._began is None else self._began
        phrase = self._phrases.get(said) if began - self._over >= ALONE_MS else None
        if phrase and phrase not in self._quick and not ended:
            self._held = phrase
            return None
        if said and (said != "[unk]" or self._now - began > NOISE_MS):
            self._over = self._now
        self._next()
        return phrase


class _Format(ctypes.Structure):
    _pack_, _layout_ = 1, "ms"
    _fields_ = [("tag", wintypes.WORD), ("channels", wintypes.WORD), ("rate", wintypes.DWORD),
                ("bytes_a_second", wintypes.DWORD), ("align", wintypes.WORD), ("bits", wintypes.WORD), ("extra", wintypes.WORD)]


class _Buffer(ctypes.Structure):
    _fields_ = [("data", ctypes.c_void_p), ("size", wintypes.DWORD), ("filled", wintypes.DWORD),
                ("user", ctypes.c_void_p), ("flags", wintypes.DWORD), ("loops", wintypes.DWORD),
                ("next", ctypes.c_void_p), ("reserved", ctypes.c_void_p)]


class _Caps(ctypes.Structure):
    _fields_ = [("maker", wintypes.WORD), ("product", wintypes.WORD), ("version", wintypes.DWORD),
                ("name", wintypes.WCHAR * 32), ("formats", wintypes.DWORD), ("channels", wintypes.WORD), ("spare", wintypes.WORD)]


class Mic:
    """The microphone, through Windows' waveIn functions. ready is set whenever there is sound to read."""
    DONE, ON_EVENT, ANY = 1, 0x50000, 0xFFFFFFFF    # WHDR_DONE, CALLBACK_EVENT, WAVE_MAPPER

    def __init__(self):
        self._api = ctypes.WinDLL("winmm")
        self.ready = win32event.CreateEvent(None, False, False, None)
        size = RATE * CHUNK_MS // 1000 * 2
        form = _Format(1, 1, RATE, RATE * 2, 2, 16, 0)
        self._handle = ctypes.c_void_p()
        self._call("waveInOpen", ctypes.byref(self._handle), wintypes.UINT(self._find()), ctypes.byref(form),
                   ctypes.c_void_p(int(self.ready)), None, self.ON_EVENT)
        self._sound = [ctypes.create_string_buffer(size) for _ in range(25)]     # half a second, if this thread is held up
        self._buffers = [_Buffer(ctypes.addressof(sound), size) for sound in self._sound]
        self._at = 0
        try:
            for buffer in self._buffers:
                self._give("waveInPrepareHeader", buffer)
                self._give("waveInAddBuffer", buffer)
            self._call("waveInStart", self._handle)
        except OSError:
            self.close()
            raise

    def _find(self):
        caps = _Caps()
        for i in range(self._api.waveInGetNumDevs()):
            if not self._api.waveInGetDevCapsW(ctypes.c_size_t(i), ctypes.byref(caps), ctypes.sizeof(caps)) \
                    and MIC in caps.name.casefold():
                return i
        return self.ANY

    def _call(self, name, *args):
        error = getattr(self._api, name)(*args)
        if error:
            raise OSError(f"{name} failed: {error}")

    def _give(self, name, buffer):
        self._call(name, self._handle, ctypes.byref(buffer), ctypes.sizeof(buffer))

    def read(self):
        """The chunks that have come in since the last time."""
        while (buffer := self._buffers[self._at]).flags & self.DONE:
            chunk = self._sound[self._at].raw[:buffer.filled]
            self._give("waveInAddBuffer", buffer)
            self._at = (self._at + 1) % len(self._buffers)
            if chunk:
                yield chunk

    def close(self):
        self._api.waveInReset(self._handle)
        for buffer in self._buffers:
            self._api.waveInUnprepareHeader(self._handle, ctypes.byref(buffer), ctypes.sizeof(buffer))
        self._api.waveInClose(self._handle)


class Listener:
    """Loaded once, as that is slow, then turned on and off. heard(phrase) is called on the listener's own thread."""

    def __init__(self, heard):
        self._heard = heard
        self._on = False
        self._changed = win32event.CreateEvent(None, False, False, None)

    def load(self):
        threading.Thread(target=self._run, daemon=True).start()

    def start(self):
        self._set(True)

    def stop(self):
        self._set(False)

    def _set(self, on):
        """Any thread may call this, and it never waits."""
        self._on = on
        win32event.SetEvent(self._changed)

    def _run(self):
        try:
            ear = Ear()
        except Exception:       # not installed. Wispr Flow still hears everything
            logging.debug("Local voice commands unavailable", exc_info=True)
            return
        while True:
            win32event.WaitForSingleObject(self._changed, win32event.INFINITE)
            if self._on:
                try:
                    self._listen(ear)
                except OSError:     # no mic, or it was unplugged
                    logging.debug("Local voice commands couldn't use the mic", exc_info=True)

    def _listen(self, ear):
        ear.reset()
        with contextlib.closing(Mic()) as mic:
            while self._on:
                win32event.WaitForMultipleObjects([self._changed, mic.ready], False, 1000)
                for chunk in mic.read():
                    phrase = ear.hear(chunk)
                    if phrase and self._on:
                        self._heard(phrase)


def _sounds(phrase):
    said = phrase.lower()
    if phrase in NAMED:
        do, what = said.split(" ", 1)
        return {f"{start} {what.replace('youtube', tube)}" for start in SOUNDS.get(do, (do,))
                for tube in ("youtube", "you tube")}
    return SOUNDS.get(phrase) or {said, re.sub(r"\b(?:pc|cpu|gpu)\b", lambda m: " ".join(m[0]), said)}


def install():
    """Download the model, about 40 MB, carrying on where it left off if the connection drops."""
    if MODEL.exists():
        return
    MODEL.parent.mkdir(exist_ok=True)
    part = MODEL.with_suffix(".part")
    for _ in range(20):
        have = part.stat().st_size if part.exists() else 0
        try:
            with requests.get(MODEL_URL, headers={"Range": f"bytes={have}-"}, stream=True, timeout=20) as answer:
                if answer.status_code != 416:       # 416: there is nothing left to get
                    answer.raise_for_status()
                    with part.open("ab" if answer.status_code == 206 else "wb") as f:
                        for piece in answer.iter_content(1 << 16):
                            f.write(piece)
            break
        except requests.RequestException:
            time.sleep(1)
    with zipfile.ZipFile(part) as z:
        z.extractall(MODEL.parent)
    part.unlink()


if __name__ == "__main__":
    if sys.argv[1:] != ["--install"]:
        raise SystemExit("python voice_commands.py --install")
    install()
    print("Installed. Restart Summon.")
