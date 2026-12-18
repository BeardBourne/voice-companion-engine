#!/usr/bin/env python3
"""The playback controller and the microphone: speech is held while a program records.
"""
import os
import signal
import subprocess
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from playback_support import (  # noqa: E402
    ControllerCase, MicCase, proc_state, read, wait_for, wait_for_count,
    wait_pids, wait_until,
)
from voice_companion import controller as vc_controller  # noqa: E402
from voice_companion import microphone  # noqa: E402
from unittest import mock  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the `vc` command.
REACHES = ["voice_companion/cli.py"]


class MicTest(MicCase):
    """A microphone in use ends what plays or is paused, drops what waits, and takes nothing new until it is free.

    The owner's rule: the user is speaking, so what plays would be talked over, and what waits, was
    paused or comes meanwhile is stale by the time they have finished. A final reply that comes
    meanwhile goes into the list unheard, where the previous key finds it.
    """

    def test_a_microphone_that_comes_into_use_ends_the_reading_at_once(self):
        self.start_reading()
        pid = self.status()["pid"]
        self.mic("input running")
        self.assertTrue(wait_until(self.held, timeout=3))
        status = self.status()
        self.assertEqual((status["playing"], status["paused"], status["current"]), (False, False, None))
        self.assertIsNone(status["pid"])
        self.assertEqual(proc_state(pid), "gone")
        self.assertEqual(self.statuses()["a"], "interrupted")  # still in the list: the previous key brings it back
        self.assertEqual(status["held_by"], ["a program (Windows does not say which)" if sys.platform == "win32"
                                             else "a program (macOS does not say which)"])
        self.assertIn("MIC held: the default input device is running", self.logged())

    def test_an_app_named_in_the_privacy_records_is_held_and_named(self):
        # The Windows reader names an app, with no process id; the same stand-in line drives the rule here and there.
        self.start_reading()
        pid = self.status()["pid"]
        self.mic("app chrome.exe")
        self.assertTrue(wait_until(self.held, timeout=3))
        status = self.status()
        self.assertEqual(status["held_by"], ["chrome.exe"])
        self.assertEqual((status["playing"], status["paused"], status["current"]), (False, False, None))
        self.assertEqual(proc_state(pid), "gone")
        self.assertEqual(self.statuses()["a"], "interrupted")
        self.assertIn("MIC held: chrome.exe is using the microphone (Windows privacy records)", self.logged())
        support.unlink(self.mic_file)
        self.assertTrue(wait_until(lambda: not self.held(), timeout=4))
        self.assertIn("MIC released: the microphone is free", self.logged())

    def test_what_arrives_while_a_microphone_is_in_use_is_refused_and_a_final_reply_is_listed_unheard(self):
        self.start_reading()
        self.mic("input running")
        self.assertTrue(wait_until(self.held, timeout=3))
        final = self.enqueue("b", "Second reading here.")
        self.assertEqual((final["ok"], final["added"], final["why"], final["listed"]), (True, False, "held", True))
        for reading_id, kind in (("u", "update"), ("x", "prompt"), ("s", "step"), ("g", "ping")):
            answer = self.enqueue(reading_id, "Not read: a %s." % kind, kind)
            self.assertEqual((answer["ok"], answer["added"], answer["why"]), (True, False, "held"), kind)
            self.assertNotIn("listed", answer)
        status = self.status()
        self.assertEqual((status["queue"], status["playing"], status["held"]), (0, False, True))
        self.assertEqual(self.statuses(), {"a": "interrupted", "b": "dropped"})
        self.assertTrue(self.enqueue("u", "Not read: a update, sent again.", "update")["duplicate"])

    def test_when_the_microphone_is_free_nothing_plays_and_previous_says_the_reply_that_came_meanwhile(self):
        self.start_reading()
        self.mic("input running")
        self.assertTrue(wait_until(self.held, timeout=3))
        self.enqueue("f", "The final reply here.")
        self.enqueue("x", "This needs you now.", "prompt")
        before = read(self.say_log)
        support.unlink(self.mic_file)
        self.assertTrue(wait_until(lambda: not self.held(), timeout=4))
        self.assertIn("MIC released: the microphone is free", self.logged())
        time.sleep(0.6)
        self.assertFalse(self.status()["playing"])  # nothing was kept for this moment
        self.assertEqual(read(self.say_log), before)
        self.request({"cmd": "previous"})
        wait_for(self.say_log, "The final reply here.", timeout=8)
        self.assertNotIn("This needs you now.", read(self.say_log))

    def test_a_second_of_silence_is_needed_before_readings_are_taken_again(self):
        self.start_reading()
        self.mic("input running")
        self.assertTrue(wait_until(self.held, timeout=3))
        support.unlink(self.mic_file)
        time.sleep(0.5)
        self.assertTrue(self.held())  # not yet: a flicker is no release
        self.mic("input running")
        time.sleep(0.9)
        support.unlink(self.mic_file)
        time.sleep(0.5)
        self.assertTrue(self.held())
        self.assertTrue(wait_until(lambda: not self.held(), timeout=4))
        self.assertTrue(self.enqueue("b", "Second reading here.")["added"])
        wait_for(self.say_log, "Second reading here.", timeout=8)

    def test_a_reading_the_listener_paused_ends_too_and_play_has_nothing_to_take_up(self):
        # The owner: "the microphone interrupts anything". A pause is no shelter from it.
        self.start_reading()
        self.request({"cmd": "pause"})
        self.assertTrue(self.status()["paused"])
        self.mic("input running")
        self.assertTrue(wait_until(self.held, timeout=3))
        status = self.status()
        self.assertEqual((status["paused"], status["playing"], status["current"], status["queue"]),
                         (False, False, None, 0))
        self.assertEqual(self.statuses()["a"], "interrupted")  # still in the list: the previous key brings it back
        for key in ("resume", "toggle"):
            answer = self.request({"cmd": key})  # the listener has nothing paused to take up
            self.assertEqual((answer["playing"], answer["held"]), (False, True), key)
        time.sleep(0.4)
        self.assertEqual(read(self.say_log).count("A long reading."), 1)
        self.assertNotIn("MIC hold overridden", self.logged())
        answer = self.enqueue("b", "Second reading here.")  # and what arrives meanwhile is refused, as ever
        self.assertEqual((answer["added"], answer["why"]), (False, "held"))

    def test_the_previous_key_says_a_reading_that_the_hold_ended_while_it_was_paused(self):
        self.start_reading()
        self.request({"cmd": "pause"})
        self.mic("input running")
        self.assertTrue(wait_until(self.held, timeout=3))
        self.request({"cmd": "previous"})  # the listener wins, as for any reading the hold ended
        wait_for_count(self.say_log, "A long reading.", 2)
        self.assertIn("MIC hold overridden", self.logged())
        self.assertFalse(self.held())
        self.assertTrue(self.status()["replaying"])  # it is read from the list, no longer a reading paused

    def test_a_final_reply_that_came_while_the_microphone_was_in_use_is_said_by_previous_and_not_by_play(self):
        self.mic("input running")
        answer = self.enqueue("a", "Came while you spoke. It waits in the list.")
        self.assertEqual((answer["added"], answer["why"], answer["listed"]), (False, "held", True))
        self.assertTrue(self.held())
        self.request({"cmd": "toggle"})  # nothing is paused and nothing waits: play has nothing to start
        time.sleep(0.4)
        self.assertNotIn("Came while you spoke.", read(self.say_log))
        self.request({"cmd": "previous"})  # the listener wins, and the keys start from that reply
        wait_for(self.say_log, "Came while you spoke.")
        self.assertFalse(self.held())

    def kept_while_held(self, text):
        """A final reply comes while the microphone is in use, and the microphone is free again."""
        self.mic("input running")
        self.assertTrue(self.enqueue("k", text)["listed"])
        support.unlink(self.mic_file)
        self.assertTrue(wait_until(lambda: not self.held(), timeout=4))

    def test_next_after_the_hold_reads_the_reply_kept_meanwhile_from_its_start(self):
        # Nobody heard it, so Next starts at its first sentence. It went on from there as if it had been heard.
        self.kept_while_held("Kept one. Kept two. Kept three.")
        status = self.request({"cmd": "next"})
        self.assertEqual((status["current"]["id"], status["sentence"]), ("k", 0))
        wait_for(self.say_log, "Kept one.", timeout=4)

    def test_next_after_the_hold_reads_a_kept_reply_of_one_sentence(self):
        # It was never read by Next: Next found nothing after it and said where things stand instead.
        self.kept_while_held("Kept only.")
        status = self.request({"cmd": "next"})
        self.assertNotIn("standing", status)
        wait_for(self.say_log, "Kept only.", timeout=4)

    def test_next_twice_after_the_hold_reads_the_kept_reply_from_its_start_too(self):
        # Two quick presses move by a reply, and the reply nobody heard is the next one, as Previous twice finds
        # it. The second press left it for the end of the list: it was skipped, and nothing of it was heard.
        self.kept_while_held("Kept one. Kept two. Kept three.")
        now = time.time()
        self.request({"cmd": "next", "at": now})
        status = self.request({"cmd": "next", "at": now + 0.2})
        self.assertEqual((status["current"]["id"], status["sentence"], status["replaying"]), ("k", 0, True))
        wait_for(self.say_log, "Kept one.", timeout=4)
        self.assertNotEqual(self.statuses()["k"], "skipped")

    def test_a_hold_ends_when_the_microphone_is_free_after_the_controller_stood_still(self):
        # The Mac slept, or the controller stood still, while speech was held, and the microphone was set
        # free meanwhile. The first look after such a gap forgot the hold with what it had seen before, and
        # never said that it was over: every reading was refused until a key or a new use of the microphone.
        self.start_reading()
        self.mic("input running")
        self.assertTrue(wait_until(self.held, timeout=3))
        support.suspend(self.proc.pid)
        try:
            support.unlink(self.mic_file)
            time.sleep(microphone.GAP_SECONDS + 0.5)
        finally:
            support.resume(self.proc.pid)
        self.assertTrue(wait_until(lambda: not self.held(), timeout=microphone.LAPSED_SECONDS + 3))
        self.assertIn("MIC released: the microphone is free", self.logged())
        self.assertTrue(self.enqueue("b", "Second reading here.")["added"])
        wait_for(self.say_log, "Second reading here.", timeout=8)

    def test_a_dictation_that_goes_on_while_the_controller_stood_still_keeps_speech_held(self):
        # On a headset (one device for input and output) the built-in dictation is the only signal, and after a
        # gap it takes a second of looks to be found again. The first look after the gap let the hold go, and a
        # reply that came at once was read over the user's dictation until the hold came back.
        self.start_reading()
        self.mic("same device", "dictation flag", "dictation busy")
        self.assertTrue(wait_until(self.held, timeout=5))
        support.suspend(self.proc.pid)
        try:
            time.sleep(microphone.GAP_SECONDS + 0.5)
        finally:
            support.resume(self.proc.pid)
        answer = self.enqueue("f", "Burst one. Burst two.")  # it looks first, so this is the look after the gap
        self.assertEqual((answer["added"], answer["why"], answer["listed"]), (False, "held", True))
        time.sleep(microphone.LAPSED_SECONDS + 0.5)  # long enough to be let go, unless the dictation is found again
        self.assertTrue(self.held())
        self.assertNotIn("Burst one.", read(self.say_log))
        self.assertNotIn("MIC released", self.logged())

    def test_apples_speech_service_listed_as_running_input_during_our_own_reading_holds_nothing(self):
        # The trap: that flag is on for the whole of every reading by a voice of ours.
        self.mic("dictation flag", "program 826 com.apple.CoreSpeech")
        self.start_reading()
        for _ in range(8):
            time.sleep(0.25)
            status = self.status()
            self.assertEqual((status["held"], status["paused"], status["playing"]), (False, False, True))
        self.mic("same device", "input running", "dictation flag", "program 826 com.apple.CoreSpeech")
        time.sleep(1.0)
        status = self.status()
        self.assertEqual((status["held"], status["paused"]), (False, False))
        self.assertNotIn("MIC held", self.logged())

    def test_a_program_that_records_through_a_device_we_share_is_named_and_held(self):
        self.start_reading()
        self.mic("same device", "input running", "program 826 com.apple.CoreSpeech", "program 900 com.example.Call")
        self.assertTrue(wait_until(self.held, timeout=3))
        self.assertEqual(self.status()["held_by"], ["com.example.Call (process 900)"])
        done = subprocess.run([sys.executable, os.path.join(ROOT, "voice_companion", "cli.py"), "--session", "test"],
                              capture_output=True, text=True, env=self.env, timeout=20)  # `vc` alone is the state
        self.assertIn("speech is held: the microphone is in use by com.example.Call (process 900)", done.stdout)

    def test_the_built_in_dictation_stops_speech_and_is_over_a_moment_after_it_stops(self):
        self.start_reading()
        self.mic("dictation flag")  # the flag with no work behind it: nothing
        time.sleep(1.5)
        self.assertFalse(self.held())
        self.mic("dictation flag", "dictation busy")
        self.assertTrue(wait_until(self.held, timeout=5))
        self.assertFalse(self.status()["playing"])
        self.assertEqual(self.status()["held_by"], ["the Mac's built-in dictation"])
        log = self.logged()
        self.assertIn("MIC held: dictation: input flag of com.apple.CoreSpeech on", log)
        self.mic("dictation flag")  # still listed, no longer working
        self.assertTrue(wait_until(lambda: not self.held(), timeout=6))
        self.assertEqual(self.statuses()["a"], "interrupted")


class StepMicTest(MicCase):
    """A microphone in use holds speech back, so a step is not taken either."""

    def test_a_microphone_in_use_turns_a_step_away_and_queues_nothing(self):
        self.mic("input running")
        answer = self.request({"cmd": "enqueue", "text": "Reading.", "reading_id": "a",
                               "voice": "Test Voice", "rate": 200, "kind": "step"})
        self.assertEqual((answer["ok"], answer["added"], answer["why"]), (True, False, "held"))
        status = self.request({"cmd": "status"})
        self.assertEqual((status["queue"], status["history"], status["held"]), (0, 0, True))
        self.assertNotIn("Reading.", read(self.say_log))
        # Free again, the same call is said.
        self.mic()
        self.assertTrue(wait_until(lambda: not self.held(), timeout=5))
        answer = self.request({"cmd": "enqueue", "text": "Reading.", "reading_id": "b",
                               "voice": "Test Voice", "rate": 200, "kind": "step"})
        self.assertTrue(answer["added"], answer)
        wait_for(self.say_log, "Reading.")


@unittest.skipIf(sys.platform == "win32", "a pause that suspends a process: VC_RESUME_MODE=signal is POSIX only")
class MicPausedSignalTest(MicCase):
    """A reading paused with a signal (VC_RESUME_MODE, not the default) has a process held: the hold ends it too."""

    EXTRA_ENV = {"VC_MIC_FIRST_LOOK": "0", "VC_SAY_SLEEP": "2", "VC_RESUME_MODE": "signal"}

    def test_a_paused_reading_whose_process_is_stopped_is_ended_with_the_process(self):
        self.start_reading()
        self.request({"cmd": "pause"})
        status = self.status()
        self.assertTrue(status["paused"])
        pid = status["pid"]
        self.assertTrue(proc_state(pid).startswith("T"), proc_state(pid))  # stopped, not ended
        self.mic("input running")
        self.assertTrue(wait_until(self.held, timeout=3))
        status = self.status()
        self.assertEqual((status["paused"], status["playing"], status["current"], status["pid"]),
                         (False, False, None, None))
        self.assertEqual(proc_state(pid), "gone")
        self.assertEqual(self.statuses()["a"], "interrupted")


class MicCeilingTest(MicCase):
    """No hold lasts for ever: after the ceiling, with nothing changed, speech is released."""

    EXTRA_ENV = {"VC_MIC_FIRST_LOOK": "0", "VC_SAY_SLEEP": "2", "VC_MIC_CEILING": "2"}

    def test_a_hold_that_nothing_changes_is_released_at_the_ceiling(self):
        self.start_reading()
        self.mic("input running")
        self.assertTrue(wait_until(self.held, timeout=3))
        self.assertTrue(wait_until(lambda: not self.held(), timeout=12))
        self.enqueue("b", "Second reading here.")
        wait_for(self.say_log, "Second reading here.", timeout=8)
        log = self.logged()
        self.assertEqual(log.count("MIC held for"), 1)  # one line says it all
        self.assertIn("background listening", log)
        self.assertNotIn("MIC released", log)
        self.assertEqual(self.statuses()["a"], "interrupted")
        # And it does not hold again while the same program goes on.
        self.enqueue("c", "Third reading here.")
        wait_for(self.say_log, "Third reading here.", timeout=8)


class MicFirstLookTest(ControllerCase):
    """What is in use when the controller first looks is background, until it has stopped once."""

    # The reading must outlast the test on any machine. A controller with nothing to say looks at nobody,
    # and a reading of two sentences of two seconds each ended, on a slow machine, before the microphone
    # was in use again: it was never held, and the test failed for want of a look and not of a rule.
    EXTRA_ENV = {"VC_SAY_SLEEP": "60"}

    def mic(self, *lines):
        with open(self.mic_file, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")

    def held(self):
        return self.request({"cmd": "status"})["held"]

    def test_a_microphone_in_use_from_the_first_look_never_holds_speech(self):
        self.mic("input running")
        self.enqueue("a", "A long reading. It has a second sentence.")
        wait_pids(self.pid_log, 1)
        for _ in range(12):
            time.sleep(0.25)
            self.assertFalse(self.held())
        self.assertTrue(self.request({"cmd": "status"})["playing"])
        # Once it has stopped, it is a person again. For that the controller must look while the microphone
        # is quiet and look again while it is in use, and how soon it does depends on the machine. So this
        # tries again for as long as it takes, and never counts on a look in one stretch of time.
        deadline = time.time() + 30
        held = False
        while not held and time.time() < deadline:
            support.unlink(self.mic_file)
            time.sleep(0.6)  # the controller looks five times a second: this is about three looks
            self.mic("input running")
            held = wait_until(self.held, timeout=2)
        self.assertTrue(held, "speech was not held when the microphone was in use again after it had stopped")

    def test_the_built_in_dictation_busy_from_the_first_look_and_never_idle_is_ignored(self):
        self.mic("dictation flag", "dictation busy")
        self.enqueue("a", "A long reading. It has a second sentence.")
        wait_pids(self.pid_log, 1)
        for _ in range(16):
            time.sleep(0.25)
            self.assertFalse(self.held())


class MicIdleTest(unittest.TestCase):
    """An idle controller asks nobody about the microphone."""

    def controller(self):
        controller = vc_controller.Controller("unit")
        controller.mic = mock.Mock()
        controller.mic.look.return_value = frozenset()
        return controller

    def test_nothing_is_asked_while_nothing_plays_waits_or_is_held(self):
        controller = self.controller()
        self.assertFalse(controller._mic_wanted())
        for _ in range(5):
            controller._mic_tick()
            controller._mic_tick(force=True)
        controller.mic.look.assert_not_called()

    def test_it_is_asked_while_something_plays_waits_or_is_held(self):
        for name, value in (("proc", object()), ("replay_proc", object()), ("queue", [object()]),
                            ("live_paused", True), ("replay_paused", True), ("held", True)):
            controller = self.controller()
            setattr(controller, name, value)
            self.assertTrue(controller._mic_wanted(), name)
            controller._mic_tick(force=True)
            self.assertEqual(controller.mic.look.call_count, 1, name)

    def test_looks_are_not_closer_together_than_the_poll(self):
        controller = self.controller()
        controller.queue = [object()]
        for _ in range(20):
            controller._mic_tick()
        self.assertEqual(controller.mic.look.call_count, 1)


if __name__ == "__main__":
    unittest.main()
