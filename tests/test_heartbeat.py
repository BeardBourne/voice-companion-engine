#!/usr/bin/env python3
"""The heartbeat: "Still working." after a silence inside a turn, from the controller's own timer.

The plan of record: the line is said after twenty seconds with
nothing said, only inside a turn, never while something waits for the user, and held while the user
dictates. No hook fires during a silence, so the controller keeps the time; the front end arms it
when a turn starts, renews it as the turn goes on and ends it when the turn ends. The tests arm it
with a silence of half a second or so, and the controller speaks through a stand-in for `say`:
nothing here makes a sound.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playback_support import ControllerCase, MicCase, read, wait_for, wait_until, write_executable  # noqa: E402
from voice_companion import controller as vc_controller  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the controller.
REACHES = ["voice_companion/controller.py"]

# What the short sound is started with, on the platform the controller runs.
CHIME_ARGS = ("-v 0.3 /System/Library/Sounds/Tink.aiff" if sys.platform == "darwin"
              else "/usr/share/sounds/freedesktop/stereo/complete.oga")

LINE = "Still working."
# What Claude Code writes in its transcript when the user stops a turn with Esc, as the plugin names it: each line
# whole, up to its closing quote.
STOPPED = ('"text":"[Request interrupted by user]"', '"text":"[Request interrupted by user for tool use]"')
# A stand-in for the player of the short sound: it writes down what it was asked to play, and plays nothing.
SOUND_STUB = """#!/bin/sh
printf '%s\\n' "$*" >> "$VC_SOUND_LOG"
"""


def stopped_record(variant="]"):
    """The line Claude Code writes when Esc stops a turn, compact as it writes it."""
    return json.dumps({"type": "user", "message": {"role": "user", "content": [
        {"type": "text", "text": "[Request interrupted by user" + variant}]}}, separators=(",", ":")) + "\n"


def next_request_record(variant="]"):
    """The record of the next turn's first request, which Claude Code writes after that turn has started: the
    stopped turn's line is copied into it, with a newline at its end, before the new prompt."""
    return json.dumps({"type": "api-request-blob", "messages": [{"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "toolu_1", "content": "ok"},
        {"type": "text", "text": "[Request interrupted by user" + variant + "\n"},
        {"type": "text", "text": "go on, but test it first"}]}]}, separators=(",", ":")) + "\n"


class HeartbeatCase(ControllerCase):
    EXTRA_ENV = {"VC_SAY_SLEEP": "0.2"}

    def arm(self, after=0.6, **more):
        payload = {"cmd": "heartbeat", "on": True, "after": after, "voice": "Test Voice", "rate": 200}
        payload.update(more)
        return self.request(payload)

    def end(self, **more):
        payload = {"cmd": "heartbeat", "on": False}
        payload.update(more)
        return self.request(payload)

    def count(self):
        return read(self.say_log).count(LINE)

    def heard_within(self, seconds):
        return wait_until(lambda: self.count() >= 1, timeout=seconds)

    def said(self):
        """The texts the voice was handed, in order: each comes four lines after its -v."""
        lines = read(self.say_log).split("\n")
        return [line for number, line in enumerate(lines) if line and number >= 4 and lines[number - 4] == "-v"]


class HeartbeatTest(HeartbeatCase):
    def test_still_working_after_a_silence_inside_an_armed_turn_as_a_step(self):
        self.assertEqual(self.arm(), {"ok": True, "armed": True})
        self.assertTrue(self.request({"cmd": "status"})["heartbeat"])
        self.assertTrue(self.heard_within(5))
        # A step is said at the reading's own rate (the owner, 2026-11-29).
        lines = read(self.say_log).split("\n")
        self.assertEqual(lines[lines.index(LINE) - 1], "200")
        self.assertEqual(self.request({"cmd": "history"})["history"], [])  # a step plays live only

    def test_a_long_silence_hears_it_once_until_something_else_is_said(self):
        self.arm(after=0.4)
        self.assertTrue(self.heard_within(5))
        time.sleep(2.0)
        self.assertEqual(self.count(), 1)  # the same words twice in a row are said once
        self.request({"cmd": "enqueue", "text": "Reading.", "reading_id": "s", "voice": "Test Voice",
                      "rate": 200, "kind": "step"})
        wait_for(self.say_log, "Reading.")
        self.assertTrue(wait_until(lambda: self.count() >= 2, timeout=5))
        self.assertEqual(self.said(), [LINE, "Reading.", LINE])

    def test_nothing_while_a_reading_plays_and_the_silence_is_counted_from_its_end(self):
        self.arm(after=1.0)
        self.request({"cmd": "enqueue", "text": "One. Two. Three. Four. Five. Six. Seven. Eight.",
                      "reading_id": "f", "voice": "Test Voice", "rate": 200, "kind": "final"})
        wait_for(self.say_log, "Eight.", timeout=10)
        self.assertEqual(self.count(), 0)  # about 1.6 seconds of reading, and no line inside it
        ended = time.time()
        self.assertTrue(self.heard_within(6))
        self.assertGreaterEqual(time.time() - ended, 0.8)

    def test_unarmed_it_says_nothing(self):
        time.sleep(1.5)
        self.assertEqual(self.count(), 0)
        self.assertFalse(self.request({"cmd": "status"})["heartbeat"])

    def test_the_end_of_the_turn_ends_it_and_a_late_renewal_of_that_turn_arms_nothing(self):
        self.assertTrue(self.arm(after=1.0, turn="t1")["armed"])
        self.assertEqual(self.end(turn="t1"), {"ok": True, "armed": False})
        self.assertEqual(self.arm(after=0.4, turn="t1"), {"ok": True, "armed": False, "why": "ended"})
        time.sleep(1.5)
        self.assertEqual(self.count(), 0)
        # The next turn arms it again.
        self.assertTrue(self.arm(after=0.4, turn="t2")["armed"])
        self.assertTrue(self.heard_within(5))

    def test_a_prompt_line_holds_it_until_the_front_end_renews_it(self):
        self.arm(after=0.4, turn="t1")
        self.request({"cmd": "enqueue", "text": "Approval needed: run the tests.", "reading_id": "p",
                      "voice": "Test Voice", "rate": 200, "kind": "prompt"})
        wait_for(self.say_log, "Approval needed")
        time.sleep(1.5)
        self.assertEqual(self.count(), 0)  # something waits for the user
        self.arm(after=0.4, turn="t1")  # the user answered, and the turn goes on
        self.assertTrue(self.heard_within(5))

    def test_interrupt_and_off_end_it(self):
        self.arm(after=0.6)
        self.request({"cmd": "interrupt"})
        self.assertFalse(self.request({"cmd": "status"})["heartbeat"])
        time.sleep(1.4)
        self.assertEqual(self.count(), 0)
        self.arm(after=0.6)
        self.request({"cmd": "off"})  # the home folder is the test's own: nothing outside it is turned off
        self.assertFalse(self.request({"cmd": "status"})["heartbeat"])
        time.sleep(1.4)
        self.assertEqual(self.count(), 0)

    def test_an_arming_that_is_not_renewed_lapses(self):
        self.arm(after=1.0, lasts=0.3)
        time.sleep(1.8)
        self.assertEqual(self.count(), 0)
        self.assertFalse(self.request({"cmd": "status"})["heartbeat"])

    def test_a_renewal_keeps_counting_the_same_silence(self):
        # Renewed every 0.3 s, the silence of the turn still reaches 1.2 s: it is heard while the renewals go on.
        # A renewal that started the silence again would never let 1.2 s pass. Three renewals and three seconds
        # to hear it could not tell the two apart, and a busy machine took longer than the three seconds.
        self.arm(after=1.2, turn="t1")
        deadline = time.time() + 20
        while self.count() == 0 and time.time() < deadline:
            time.sleep(0.3)
            self.arm(after=1.2, turn="t1")
        self.assertEqual(self.count(), 1)

    def test_a_session_that_does_not_have_the_voice_says_nothing(self):
        with open(os.path.join(self.home_dir, "owner.json"), "w", encoding="utf-8") as handle:
            json.dump({"session": "another-session", "since": time.time()}, handle)
        self.arm(after=0.4)
        time.sleep(1.5)
        self.assertEqual(self.count(), 0)
        os.unlink(os.path.join(self.home_dir, "owner.json"))  # the voice is free: no other session has it
        self.assertTrue(self.heard_within(5))

    def test_a_number_that_makes_no_sense_is_the_default(self):
        for given in (None, "soon", -1, 0, float("nan"), 10 ** 9):
            self.assertEqual(vc_controller._seconds(given, 20.0), 20.0, given)
        self.assertEqual(vc_controller._seconds("0.5", 20.0), 0.5)
        self.assertEqual(vc_controller.HEARTBEAT_AFTER, 20.0)  # the plan: twenty seconds


class HeartbeatEndTest(HeartbeatCase):
    """A turn stopped with Esc fires no event, so the front end names the file the agent writes to and the
    words written there then: once they arrive, the turn is over and its heartbeat says nothing."""

    def setUp(self):
        super().setUp()
        self.transcript = os.path.join(self.dir, "transcript.jsonl")
        self.append(stopped_record())  # an earlier turn was stopped: that is not this turn's end

    def append(self, line):
        with open(self.transcript, "a", encoding="utf-8") as handle:
            handle.write(line)

    def watch(self, after, turn, **more):
        return self.arm(after=after, turn=turn, watch=self.transcript, ends_on=list(STOPPED), **more)

    def test_a_turn_stopped_with_esc_ends_its_heartbeat_unheard(self):
        self.assertTrue(self.watch(0.6, "t1")["armed"])
        self.append(stopped_record())
        time.sleep(1.8)
        self.assertEqual(self.count(), 0)
        self.assertFalse(self.request({"cmd": "status"})["heartbeat"])
        # The turn is over: a late renewal of it arms nothing.
        self.assertEqual(self.watch(0.4, "t1"), {"ok": True, "armed": False, "why": "ended"})
        # The next turn hears it: what the file held before that turn was armed is not new to it.
        self.assertTrue(self.watch(0.4, "t2")["armed"])
        self.assertTrue(self.heard_within(5))

    def test_a_renewal_keeps_looking_from_the_turns_first_arming(self):
        self.watch(1.0, "t1")
        self.append(stopped_record(" for tool use]"))
        self.watch(1.0, "t1")  # a renewal that came after the stop, as a late event of the turn may
        time.sleep(2.2)
        self.assertEqual(self.count(), 0)
        self.assertFalse(self.request({"cmd": "status"})["heartbeat"])  # ended, not only late

    def test_a_turn_that_goes_on_hears_it_and_the_words_inside_a_tools_output_end_nothing(self):
        self.watch(0.6, "t1")
        # The words quoted in a tool's output are escaped in the file: that is no stop.
        self.append(json.dumps({"type": "user", "message": {"content": [
            {"type": "tool_result", "content": '{"type":"text","text":"[Request interrupted by user]"}'}]}},
            separators=(",", ":")) + "\n")
        self.assertTrue(self.heard_within(5))

    def test_the_turn_after_a_stop_hears_it_when_its_request_copies_the_stopped_line(self):
        # The user stops a turn with Esc and sends a new message. Claude Code copies the stopped turn's line into
        # the record of the new turn's first request, after the new turn was armed: that copy ends with a
        # newline, so the texts, named whole, do not take it for a stop of the new turn.
        for variant in ("]", " for tool use]"):
            self.assertFalse(any(mark in next_request_record(variant) for mark in STOPPED), variant)
            self.assertTrue(any(mark in stopped_record(variant) for mark in STOPPED), variant)
        self.assertTrue(self.watch(0.6, "t2")["armed"])
        self.append(next_request_record())
        self.append(next_request_record(" for tool use]"))
        self.assertTrue(self.heard_within(5))
        self.assertTrue(self.request({"cmd": "status"})["heartbeat"])
        self.assertEqual(self.watch(0.6, "t2"), {"ok": True, "armed": True})  # a renewal of it still arms

    def test_a_file_that_is_not_there_yet_counts_from_its_start_and_one_that_cannot_be_read_ends_nothing(self):
        later = os.path.join(self.dir, "later.jsonl")
        self.arm(after=0.6, turn="t1", watch=later, ends_on=STOPPED[0])  # one text alone is a list of one
        with open(later, "w", encoding="utf-8") as handle:
            handle.write(stopped_record())
        time.sleep(1.8)
        self.assertEqual(self.count(), 0)
        self.assertFalse(self.request({"cmd": "status"})["heartbeat"])  # ended, not only late
        self.arm(after=0.4, turn="t2", watch=self.dir, ends_on=[STOPPED])  # a folder: nothing to read
        self.assertTrue(self.heard_within(5))


class ChimeTest(HeartbeatCase):
    """The short sound that says the user's message arrived: played when the front end arms a turn with `chime`."""

    def setUp(self):
        sound = tempfile.TemporaryDirectory()
        self.addCleanup(sound.cleanup)
        self.sound_log = os.path.join(sound.name, "sound.log")
        write_executable(os.path.join(sound.name, "sound-stub"), SOUND_STUB)
        self.EXTRA_ENV = dict(HeartbeatCase.EXTRA_ENV, VC_SOUND=os.path.join(sound.name, "sound-stub"),
                              VC_SOUND_LOG=self.sound_log)
        super().setUp()

    def played(self):
        return [line for line in read(self.sound_log).split("\n") if line]

    def test_a_message_that_arrives_plays_the_sound_once_quietly(self):
        self.assertEqual(self.arm(turn="t1", chime=True), {"ok": True, "armed": True, "chimed": True})
        self.assertTrue(wait_until(lambda: self.played(), timeout=5))
        self.assertEqual(self.played(), [CHIME_ARGS])
        self.assertEqual(self.arm(turn="t1"), {"ok": True, "armed": True})  # a renewal plays nothing
        time.sleep(0.5)
        self.assertEqual(len(self.played()), 1)

    def test_no_sound_in_a_session_without_the_voice_with_the_voice_off_or_for_an_ended_turn(self):
        with open(os.path.join(self.home_dir, "owner.json"), "w", encoding="utf-8") as handle:
            json.dump({"session": "another-session", "since": time.time()}, handle)
        self.assertFalse(self.arm(turn="t1", chime=True)["chimed"])
        os.unlink(os.path.join(self.home_dir, "owner.json"))
        self.end(turn="t2")
        self.assertEqual(self.arm(turn="t2", chime=True), {"ok": True, "armed": False, "why": "ended"})
        self.request({"cmd": "off"})  # the home folder is the test's own: nothing outside it is turned off
        # The switch says "VC off." first, and goes off when that line has been said (Controller.off).
        self.assertTrue(wait_until(lambda: os.path.exists(os.path.join(self.home_dir, "disabled")), timeout=10))
        self.arm(turn="t3", chime=True)
        time.sleep(0.5)
        self.assertEqual(self.played(), [])

    def test_a_stand_in_voice_silences_the_sound_unless_the_player_has_a_stand_in_too(self):
        def player(**env):
            given = dict(os.environ, VC_HOME=self.home_dir, **env)  # the module is only imported: it reads names
            for name in ("VC_SAY", "VC_SOUND"):
                if name not in env:
                    given.pop(name, None)
            done = subprocess.run([sys.executable, "-c", "from voice_companion import controller; "
                                   "print(controller.SOUND_PLAYER)"], cwd=ROOT, env=given, capture_output=True,
                                  text=True, timeout=30)
            self.assertEqual(done.returncode, 0, done.stderr)
            return done.stdout.strip()

        self.assertEqual(player(VC_SAY="/bin/true"), "")  # every test that stands in for `say` hears no sound
        self.assertEqual(player(VC_SAY="/bin/true", VC_SOUND="/bin/true"), "/bin/true")
        expected = "/usr/bin/afplay" if sys.platform == "darwin" else (
            shutil.which("paplay") or shutil.which("pw-play") or "")
        self.assertEqual(player(), expected)  # only read here: nothing is played


class HeartbeatMicTest(MicCase):
    """While a microphone is in use the heartbeat says nothing; its silence is counted again after."""

    EXTRA_ENV = {"VC_MIC_FIRST_LOOK": "0", "VC_SAY_SLEEP": "0.2"}

    def test_held_while_the_microphone_is_in_use_and_counted_again_when_it_is_free(self):
        self.mic("input running")
        self.request({"cmd": "heartbeat", "on": True, "after": 0.5, "voice": "Test Voice", "rate": 200})
        # The heartbeat looks at the microphone before it speaks, as any reading that comes does.
        self.assertTrue(wait_until(self.held, timeout=4))
        time.sleep(1.5)
        self.assertNotIn(LINE, read(self.say_log))
        os.unlink(self.mic_file)
        self.assertTrue(wait_until(lambda: not self.held(), timeout=5))
        freed = time.time()
        wait_for(self.say_log, LINE, timeout=6)
        self.assertGreaterEqual(time.time() - freed, 0.4)



class ChimeMicTest(MicCase):
    """No sound for a message while a microphone is in use: the owner's rule, the microphone interrupts anything."""

    def setUp(self):
        sound = tempfile.TemporaryDirectory()
        self.addCleanup(sound.cleanup)
        self.sound_log = os.path.join(sound.name, "sound.log")
        write_executable(os.path.join(sound.name, "sound-stub"), SOUND_STUB)
        self.EXTRA_ENV = dict(MicCase.EXTRA_ENV, VC_SOUND=os.path.join(sound.name, "sound-stub"),
                              VC_SOUND_LOG=self.sound_log)
        super().setUp()

    def chime(self, turn):
        return self.request({"cmd": "heartbeat", "on": True, "after": 30, "turn": turn, "chime": True,
                             "voice": "Test Voice", "rate": 200})

    def test_no_sound_while_the_microphone_is_in_use(self):
        self.mic("input running")
        self.assertEqual(self.chime("t1"), {"ok": True, "armed": True, "chimed": False})
        self.assertTrue(self.held())
        os.unlink(self.mic_file)
        self.assertTrue(wait_until(lambda: not self.held(), timeout=5))
        self.assertTrue(self.chime("t2")["chimed"])
        self.assertTrue(wait_until(lambda: os.path.exists(self.sound_log), timeout=5))
        self.assertEqual(read(self.sound_log).split("\n").count(CHIME_ARGS), 1)


if __name__ == "__main__":
    unittest.main()

if sys.platform == "win32":  # skipped on Windows, for the reason given
    import unittest as _win_unittest
    _win_skip = _win_unittest.skip("needs a POSIX shell (the voice stand-ins are /bin/sh scripts) and POSIX signals")
    for _win_name, _win_value in list(globals().items()):
        if (isinstance(_win_value, type) and issubclass(_win_value, _win_unittest.TestCase)
                and _win_value is not _win_unittest.TestCase):
            globals()[_win_name] = _win_skip(_win_value)
