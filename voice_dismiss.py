"""One short, local Windows speech session per dismissible result."""
import logging
import time

import pythoncom
import win32com.client as com

OKAY = ("okay", "ok", "kay", "k", "oh kay", "o k", "oh k", "okay okay")
PHRASES = OKAY + ("close", "close it", "close that", "dismiss", "dismiss it", "got it", "thanks")


def listen(seconds, stop, heard):
    """Run on a worker. Only the UI thread decides which card can close."""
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


def _recognize(deadline, stop, heard):
    class Events:
        def OnHypothesis(self, stream, position, result):
            # Accept a tentative "okay" even if Windows later rejects the short utterance.
            words = com.Dispatch(result).PhraseInfo.GetText().strip().casefold()
            if words in OKAY:
                heard.set()

        def OnRecognition(self, stream, position, kind, result):
            heard.set()

    recognizer = com.gencache.EnsureDispatch("SAPI.SpInprocRecognizer")
    sapi = com.constants
    recognizer.State = sapi.SRSInactive
    recognizer.Recognizer = recognizer.GetRecognizers("Language=409").Item(0)
    recognizer.AudioInputStream = com.Dispatch("SAPI.SpMMAudioIn")
    context = recognizer.CreateRecoContext()
    grammar = context.CreateGrammar()
    rule = grammar.Rules.Add("dismiss", sapi.SRATopLevel | sapi.SRADynamic, 1)
    for phrase in PHRASES:
        rule.InitialState.AddWordTransition(None, phrase)
    grammar.Rules.Commit()
    grammar.CmdSetRuleState("dismiss", sapi.SGDSActive)
    events = com.WithEvents(context, Events)
    try:
        if stop.is_set() or time.monotonic() >= deadline:
            return
        recognizer.State = sapi.SRSActive
        while time.monotonic() < deadline and not stop.is_set():
            pythoncom.PumpWaitingMessages()
            if heard.is_set() or stop.wait(0.03):
                break
    finally:
        recognizer.State = sapi.SRSInactiveWithPurge
        events.close()
