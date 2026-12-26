"""A few media and volume commands heard on this PC while the bar is open, as Wispr Flow is often not listening yet
when a short one is said."""
import logging
import threading

import pythoncom
import win32com.client as com
import win32event

import voice_dismiss

# Only harmless ones, and every one must be in actions.SYSTEM_PHRASES
PHRASES = ("pause", "play", "resume", "unpause", "next", "next song", "skip", "previous",
           "volume up", "volume down", "louder", "quieter", "mute", "unmute")
MIC = "microphone array", "intel"       # words in the name of the mic to use. Without one like it, Windows' default
RESPONSE_MS = 250                       # silence before it decides. Windows waits 500


class Listener:
    """Loaded once, as that is slow, then turned on and off. heard(words) is called on the listener's own thread."""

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
        pythoncom.CoInitialize()
        try:
            self._listen()
        except Exception:       # no speech engine. Wispr Flow still hears everything
            logging.debug("Local voice commands unavailable", exc_info=True)
        finally:
            pythoncom.CoUninitialize()

    def _listen(self):
        listener = self

        class Events:
            def OnRecognition(self, stream, position, kind, result):
                words = com.Dispatch(result).PhraseInfo.GetText().strip().casefold()
                if listener._on and words in PHRASES:
                    listener._heard(words)

        recognizer, _events, _context, grammar = voice_dismiss.load("command", PHRASES, Events)
        expect_more(grammar)
        for wait in ("ResponseSpeed", "ComplexResponseSpeed"):      # the second is for words that could go on
            recognizer.SetPropertyNumber(wait, RESPONSE_MS)
        use_mic(recognizer)
        sapi, active = com.constants, False
        while True:
            # Sleeps until it is turned on or off, or Windows has something for this thread
            win32event.MsgWaitForMultipleObjects([self._changed], False, win32event.INFINITE, win32event.QS_ALLINPUT)
            pythoncom.PumpWaitingMessages()
            if self._on == active:
                continue
            active = self._on
            try:
                if active:
                    recognizer.State = sapi.SRSActive
                else:
                    recognizer.State = sapi.SRSInactiveWithPurge    # lets go of the mic too
                    use_mic(recognizer)     # for next time, in case one was plugged in or out
            except pythoncom.com_error:     # no mic, or it is in use
                logging.debug("Local voice commands couldn't switch", exc_info=True)


def expect_more(grammar):
    """Let it also hear a phrase with anything after it, or anything at all, which are ignored. With only the phrases
    to choose from, it takes "pause the video and add an event" for "pause"."""
    sapi = com.constants
    rule = grammar.Rules.Add("other", sapi.SRATopLevel | sapi.SRADynamic, 2)
    rule.InitialState.AddSpecialTransition(None, sapi.SSTTWildcard)
    for phrase in PHRASES:
        said = rule.AddState()
        rule.InitialState.AddWordTransition(said, phrase)
        said.AddSpecialTransition(None, sapi.SSTTWildcard)
    grammar.Rules.Commit()
    grammar.CmdSetRuleState("other", sapi.SGDSActive)


def use_mic(recognizer):
    mics = recognizer.GetAudioInputs()
    names = [mics.Item(i).GetDescription().casefold() for i in range(mics.Count)]
    found = next((i for i, name in enumerate(names) if all(word in name for word in MIC)), None)
    if found is None:
        recognizer.AudioInputStream = com.Dispatch("SAPI.SpMMAudioIn")
    else:
        recognizer.AudioInput = mics.Item(found)
