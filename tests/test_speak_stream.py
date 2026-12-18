#!/usr/bin/env python3
"""The stream helper: its line parsing, and the rules that let a cut work with a Siri voice.

`speak.stream` is run here with stand-ins for AVFoundation, Foundation and objc, so nothing is
ever said: a stand-in synthesizer writes down what it was given and finishes it at the next turn
of the stand-in run loop.
"""
import contextlib
import io
import json
import os
import sys
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from voice_companion import speak  # noqa: E402


class ParsedTest(unittest.TestCase):
    def test_a_line_with_no_volume_is_at_full_level(self):
        # The controller sent "volume": null once, float(None) crashed the helper,
        # and every Siri reading fell back to the basic voice.
        self.assertEqual(speak.parsed('{"text": "Hello.", "rate": 235, "volume": null}'),
                         ("Hello.", 235, 1.0))
        self.assertEqual(speak.parsed('{"text": "Hello."}'), ("Hello.", None, 1.0))

    def test_a_cue_line_keeps_its_volume(self):
        self.assertEqual(speak.parsed('{"text": "Brief.", "rate": 235, "volume": 0.6}'),
                         ("Brief.", 235, 0.6))

    def test_a_broken_line_is_skipped_and_a_bad_number_is_the_usual_level(self):
        self.assertIsNone(speak.parsed("not json"))
        self.assertIsNone(speak.parsed("[1, 2]"))
        self.assertEqual(speak.parsed('{"text": "x", "rate": "loud", "volume": "quiet"}'), ("x", None, 1.0))


class World:
    """Stand-ins for what speak.stream needs from PyObjC, with hooks for when the ask to stop comes."""

    def __init__(self):
        self.said = []      # the words handed to the synthesizer, in order
        self.volumes = []   # the volume each was given, 1.0 when none
        self.pending = None
        self.delegate = None
        self.stop_on = None      # set the stop when these words are handed over (the ask comes while they play)
        self.stop_in_pause = False  # set the stop at the first turn of the run loop with nothing being said
        world = self

        class NSObject:
            def __init_subclass__(cls, **kwargs):
                pass  # the protocols keyword

            @classmethod
            def alloc(cls):
                return cls.__new__(cls)

            def init(self):
                return self

        class Utterance:
            def __init__(self, words):
                self.words, self.volume = words, 1.0

            def setVoice_(self, voice):
                pass

            def setRate_(self, rate):
                pass

            def setVolume_(self, volume):
                self.volume = volume

        class Synthesizer:
            @classmethod
            def alloc(cls):
                return cls()

            def init(self):
                return self

            def setDelegate_(self, delegate):
                world.delegate = delegate

            def speakUtterance_(self, utterance):
                world.said.append(utterance.words)
                world.volumes.append(utterance.volume)
                world.pending = utterance
                if world.stop_on == utterance.words:
                    speak._stop.append(True)

            def stopSpeakingAtBoundary_(self, boundary):
                world.pending = None

        class Loop:
            def runUntilDate_(self, _date):
                if world.pending is not None:
                    world.pending = None
                    world.delegate.speechSynthesizer_didFinishSpeechUtterance_(None, None)
                elif world.stop_in_pause and world.said:
                    speak._stop.append(True)
                time.sleep(0.001)

        loop = Loop()
        self.AVFoundation = mock.Mock(
            AVSpeechSynthesisVoice=mock.Mock(voiceWithIdentifier_=lambda identifier: object()),
            AVSpeechSynthesizer=Synthesizer,
            AVSpeechUtterance=mock.Mock(speechUtteranceWithString_=Utterance),
            AVSpeechBoundaryImmediate=0,
        )
        self.Foundation = mock.Mock(NSObject=NSObject,
                                    NSRunLoop=mock.Mock(currentRunLoop=lambda: loop),
                                    NSDate=mock.Mock(dateWithTimeIntervalSinceNow_=lambda seconds: seconds))
        self.objc = mock.Mock(protocolNamed=lambda name: name, super=super)


class StreamTest(unittest.TestCase):
    """What the helper says and reports when it is asked to stop: the gentle cut on the Siri route."""

    def setUp(self):
        del speak._stop[:]
        self.addCleanup(speak._stop.clear)
        self.world = World()

    def run_stream(self, *texts, volumes=None):
        """Run the helper on one line for each text. Return (exit code, the lines it printed, seconds)."""
        lines = "".join(json.dumps({"text": text, "rate": 200, "volume": (volumes or {}).get(text, 1.0)}) + "\n"
                        for text in texts)
        printed = io.StringIO()
        began = time.time()
        with mock.patch.object(speak, "_setup", return_value=(self.world.AVFoundation, self.world.Foundation,
                                                               self.world.objc)), \
                mock.patch.object(speak.sys, "stdin", io.StringIO(lines)), contextlib.redirect_stdout(printed):
            code = speak.stream("com.apple.voice.test", 200)
        return code, printed.getvalue().split(), time.time() - began

    def test_every_chunk_is_begun_and_reported_in_turn(self):
        code, printed, _ = self.run_stream("One.", "Two.", "Reading.", volumes={"Reading.": 0.6})
        self.assertEqual(code, 0)
        self.assertEqual(self.world.said, ["One.", "Two.", "Reading."])
        self.assertEqual(printed, ["began", "spoke"] * 3)
        self.assertEqual(self.world.volumes, [1.0, 1.0, 0.6])

    def test_asked_to_stop_during_a_chunk_it_finishes_that_chunk_reports_it_and_says_no_more(self):
        self.world.stop_on = "One."
        code, printed, seconds = self.run_stream("One. [[slnc 500]] Still one.", "Two.", "Three.")
        self.assertEqual(code, 0)
        self.assertEqual(self.world.said, ["One.", "Still one."])  # its words had begun: the whole chunk is said
        self.assertGreaterEqual(seconds, 0.5)  # with the silence in it
        self.assertEqual(printed, ["began", "spoke"])

    def test_asked_to_stop_in_the_silence_before_a_chunk_it_ends_the_silence_and_says_nothing_of_it(self):
        self.world.stop_in_pause = True
        code, printed, seconds = self.run_stream("One.", "[[slnc 3000]] Two.", "Three.")
        self.assertEqual(code, 0)
        self.assertEqual(self.world.said, ["One."])
        self.assertEqual(printed, ["began", "spoke"])  # "Two." was neither begun nor reported
        self.assertLess(seconds, 2.0)  # the three seconds of silence were not waited out

    def test_asked_to_stop_before_it_began_it_says_nothing(self):
        speak._stop.append(True)
        code, printed, _ = self.run_stream("One.", "Two.")
        self.assertEqual((code, printed, self.world.said), (0, [], []))


if __name__ == "__main__":
    unittest.main()

if sys.platform == "win32":  # skipped on Windows, for the reason given
    import unittest as _win_unittest
    _win_skip = _win_unittest.skip("tests the Mac speech helper speak.py")
    for _win_name, _win_value in list(globals().items()):
        if (isinstance(_win_value, type) and issubclass(_win_value, _win_unittest.TestCase)
                and _win_value is not _win_unittest.TestCase):
            globals()[_win_name] = _win_skip(_win_value)
