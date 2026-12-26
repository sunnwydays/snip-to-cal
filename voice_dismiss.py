"""Short, local Windows speech sessions for the newest result card: each hears one thing to do with it."""
import logging
import time

import pythoncom
import win32com.client as com

OKAY = ("okay", "ok", "kay", "k", "oh kay", "o k", "oh k", "okay okay")
CLOSE = ("close", "close it", "close that", "dismiss", "dismiss it", "got it", "thanks")
PIN = ("pin that", "pin it")        # never just "pin", which is too easy to hear by mistake
# "unpin" on its own too, with what it gets mistaken for
UNPIN = tuple(f"{word}{end}" for word in ("unpin", "un pin", "on pin", "one pin") for end in ("", " that", " it"))
UNDO = ("undo", "undo that", "undo it")
WRONG = ("wrong", "that's wrong")
OPEN = tuple(f"{start} {end}" for start in ("open", "open it", "show", "show me", "show it")
             for end in ("in browser", "in the browser", "in dash", "in muse", "in discord")) + ("open muse",)
PHRASES = OKAY + CLOSE + PIN + UNPIN + UNDO + WRONG + OPEN


def listen(seconds, stop, heard):
    """Run on a worker. The words go in heard, a list, and only the UI thread decides what they do."""
    deadline = time.monotonic() + seconds
    pythoncom.CoInitialize()
    try:
        _recognize(deadline, stop, heard)
    except Exception:
        # Missing speech engine, disabled microphone, or device in use.
        logging.debug("Voice dismissal unavailable", exc_info=True)
    finally:
        pythoncom.CoUninitialize()
        stop.set()


def load(name, phrases, events):
    """Windows' recognizer for a fixed list of phrases, on the default mic and not listening yet.
    Keep all that is returned for as long as it is used."""
    recognizer = com.gencache.EnsureDispatch("SAPI.SpInprocRecognizer")
    sapi = com.constants
    recognizer.State = sapi.SRSInactive
    recognizer.Recognizer = recognizer.GetRecognizers("Language=409").Item(0)
    recognizer.AudioInputStream = com.Dispatch("SAPI.SpMMAudioIn")
    context = recognizer.CreateRecoContext()
    grammar = context.CreateGrammar()
    rule = grammar.Rules.Add(name, sapi.SRATopLevel | sapi.SRADynamic, 1)
    for phrase in phrases:
        rule.InitialState.AddWordTransition(None, phrase)
    grammar.Rules.Commit()
    grammar.CmdSetRuleState(name, sapi.SGDSActive)
    return recognizer, com.WithEvents(context, events), context, grammar


def _recognize(deadline, stop, heard):
    class Events:
        def OnHypothesis(self, stream, position, result):
            # Accept a tentative "okay" even if Windows later rejects the short utterance.
            words = com.Dispatch(result).PhraseInfo.GetText().strip().casefold()
            if words in OKAY:
                heard.append(words)

        def OnRecognition(self, stream, position, kind, result):
            heard.append(com.Dispatch(result).PhraseInfo.GetText().strip().casefold())

    recognizer, events, *_kept = load("dismiss", PHRASES, Events)
    sapi = com.constants
    try:
        if stop.is_set() or time.monotonic() >= deadline:
            return
        recognizer.State = sapi.SRSActive
        while time.monotonic() < deadline and not stop.is_set():
            pythoncom.PumpWaitingMessages()
            if heard or stop.wait(0.03):
                break
    finally:
        recognizer.State = sapi.SRSInactiveWithPurge
        events.close()
