#!/usr/bin/env python3
"""Tests for the per-session playback controller and its Unix-socket protocol: playing, pausing and
replaying, what the queue keeps, how a reading is cut into sentences, and the speech stream.

The other parts are test_playback_keys, _list, _cues and _mic; the controller they all start is in
playback_support.py.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playback_support import (  # noqa: E402
    CONTROLLER, ControllerCase, proc_state, read, wait_for, wait_pids,
    wait_until, write_executable,
)
import support  # noqa: E402
from voice_companion import controller as vc_controller  # noqa: E402
from voice_companion import platforms  # noqa: E402
from voice_companion import voices  # noqa: E402
from unittest import mock  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the controller.
REACHES = ["voice_companion/controller.py"]


class PlaybackTest(ControllerCase):
    def test_pause_resume_interrupt_and_replay(self):
        self.assertEqual(self.request({"cmd": "ping"})["session"], "test")
        first = self.request(
            {
                "cmd": "enqueue",
                "text": "First reading. It is long enough to pause.",
                "reading_id": "r1",
                "voice": "Test Voice",
                "rate": 200,
            }
        )
        self.assertTrue(first["ok"])
        wait_for(self.say_log, "First reading")
        status = self.request({"cmd": "status"})
        self.assertTrue(status["playing"])
        self.assertEqual(status["current"]["title"], "First reading.")
        pid = status["pid"]
        self.assertIsNotNone(pid)

        self.request({"cmd": "pause"})
        status = self.request({"cmd": "status"})
        self.assertTrue(status["paused"])
        self.assertIsNone(status["pid"])
        self.assertEqual(proc_state(pid), "gone")

        self.request({"cmd": "resume"})
        self.assertTrue(self.request({"cmd": "status"})["playing"])

        second = self.request(
            {
                "cmd": "enqueue",
                "text": "Second reading. Interrupt should drop it.",
                "reading_id": "r2",
                "voice": "Test Voice",
                "rate": 200,
            }
        )
        self.assertEqual(second["queued"], 1)
        status = self.request({"cmd": "status"})
        self.assertEqual(status["queue"], 1)
        self.assertEqual(status["history"], 2)

        status = self.request({"cmd": "interrupt"})
        self.assertIsNone(status["current"])
        self.assertEqual(status["queue"], 0)
        self.assertEqual(status["history"], 2)
        history = self.request({"cmd": "history"})["history"]
        self.assertEqual(history[0]["status"], "interrupted")
        self.assertEqual(history[1]["status"], "dropped")

        self.sentence_seconds(0.5)  # the replay is only waited for: shorter sentences, still long enough to see
        replay = self.request({"cmd": "replay", "index": 0})
        self.assertTrue(replay["ok"])
        self.assertEqual(replay["index"], 0)
        self.assertTrue(
            wait_until(
                lambda: self.request({"cmd": "status"})["replaying"],
                timeout=2,
            )
        )
        self.assertTrue(
            wait_until(
                lambda: not self.request({"cmd": "status"})["replaying"],
                timeout=10,
            )
        )

        back = self.request({"cmd": "back"})
        self.assertEqual(back["index"], 0)
        forward = self.request({"cmd": "forward"})
        self.assertEqual(forward["index"], 1)
        self.assertEqual(forward["title"], "Second reading.")

    def test_replay_pause_controls_replay_and_never_overlaps(self):
        self.request(
            {
                "cmd": "enqueue",
                "text": "Live reading. This is alpha.",
                "reading_id": "alpha",
            }
        )
        live_pid = wait_pids(self.pid_log, 1)[0]
        self.request(
            {
                "cmd": "enqueue",
                "text": "Second reading. This is beta.",
                "reading_id": "beta",
            }
        )
        replay = self.request({"cmd": "replay", "index": 1})
        self.assertTrue(replay["ok"])
        replay_pid = wait_pids(self.pid_log, 2)[1]
        # A replay ends the live reading: its process is gone, never left stopped.
        self.assertEqual(proc_state(live_pid), "gone")
        self.assertEqual(self.statuses()["alpha"], "interrupted")
        self.assertNotIn("T", proc_state(replay_pid))

        status = self.request({"cmd": "status"})
        self.assertTrue(status["replaying"])
        self.assertTrue(status["playing"])
        self.assertEqual(status["pid"], replay_pid)
        self.assertEqual(status["current"]["title"], "Second reading.")

        paused = self.request({"cmd": "pause"})
        self.assertTrue(paused["paused"])
        self.assertIsNone(paused["pid"])
        self.assertEqual(proc_state(replay_pid), "gone")

        resumed = self.request({"cmd": "resume"})
        self.assertFalse(resumed["paused"])
        self.assertNotEqual(resumed["pid"], replay_pid)
        self.assertEqual(proc_state(replay_pid), "gone")
        self.assertNotIn("T", proc_state(resumed["pid"]))

        interrupted = self.request({"cmd": "interrupt"})
        self.assertIsNone(interrupted["current"])
        self.assertEqual(proc_state(live_pid), "gone")
        self.assertEqual(proc_state(replay_pid), "gone")
        self.assertEqual(proc_state(resumed["pid"]), "gone")

    def test_pause_resume_restarts_the_current_sentence(self):
        self.request(
            {
                "cmd": "enqueue",
                "text": "First sentence. Second sentence.",
                "reading_id": "sentences",
            }
        )
        first_pid = wait_pids(self.pid_log, 1)[0]
        wait_for(self.say_log, "First sentence.")
        paused = self.request({"cmd": "pause"})
        self.assertTrue(paused["paused"])
        self.assertEqual(proc_state(first_pid), "gone")
        resumed = self.request({"cmd": "resume"})
        second_pid = wait_pids(self.pid_log, 2)[1]
        self.assertEqual(proc_state(first_pid), "gone")
        self.assertNotEqual(first_pid, second_pid)
        self.assertEqual(resumed["pid"], second_pid)
        self.assertTrue(resumed["playing"])
        self.assertGreaterEqual(read(self.say_log).count("First sentence."), 2)
        self.request({"cmd": "interrupt"})

    def test_replay_only_can_pause_and_resume(self):
        self.request(
            {
                "cmd": "enqueue",
                "text": "Only reading.",
                "reading_id": "only",
            }
        )
        wait_pids(self.pid_log, 1)
        self.request({"cmd": "interrupt"})
        replay = self.request({"cmd": "replay", "index": 0})
        self.assertTrue(replay["ok"])
        replay_pid = wait_pids(self.pid_log, 2)[1]
        self.assertNotIn("T", proc_state(replay_pid))

        paused = self.request({"cmd": "pause"})
        self.assertTrue(paused["paused"])
        self.assertTrue(paused["replaying"])
        self.assertIsNone(paused["pid"])
        self.assertEqual(proc_state(replay_pid), "gone")

        resumed = self.request({"cmd": "resume"})
        self.assertTrue(resumed["playing"])
        self.assertFalse(resumed["paused"])
        self.assertNotEqual(resumed["pid"], replay_pid)
        self.assertEqual(proc_state(replay_pid), "gone")

        self.request({"cmd": "interrupt"})
        self.assertEqual(proc_state(replay_pid), "gone")

    def test_replaying_a_queued_reading_consumes_it(self):
        self.request(
            {
                "cmd": "enqueue",
                "text": "Live reading. This is alpha.",
                "reading_id": "alpha",
            }
        )
        wait_pids(self.pid_log, 1)
        self.request(
            {
                "cmd": "enqueue",
                "text": "Second reading. This is beta.",
                "reading_id": "beta",
            }
        )
        self.assertEqual(self.request({"cmd": "status"})["queue"], 1)
        replay = self.request({"cmd": "replay", "index": 1})
        self.assertTrue(replay["ok"])
        wait_pids(self.pid_log, 2)
        status = self.request({"cmd": "status"})
        self.assertEqual(status["queue"], 0)
        self.assertEqual(status["current"]["title"], "Second reading.")
        history = self.request({"cmd": "history"})["history"]
        self.assertEqual(history[1]["status"], "replaying")
        self.request({"cmd": "interrupt"})

    def test_switching_replays_closes_the_old_replay_status(self):
        self.request({"cmd": "enqueue", "text": "Alpha reading.", "reading_id": "alpha"})
        wait_pids(self.pid_log, 1)
        self.request({"cmd": "enqueue", "text": "Beta reading.", "reading_id": "beta"})
        self.request({"cmd": "interrupt"})
        self.request({"cmd": "replay", "index": 0})
        wait_pids(self.pid_log, 2)
        self.assertEqual(
            self.request({"cmd": "history"})["history"][0]["status"], "replaying"
        )
        self.request({"cmd": "forward"})
        wait_pids(self.pid_log, 3)
        history = self.request({"cmd": "history"})["history"]
        self.assertEqual(history[0]["status"], "interrupted")
        self.assertEqual(history[1]["status"], "replaying")
        self.request({"cmd": "interrupt"})

    def test_interrupt_marks_queued_readings_dropped(self):
        self.request({"cmd": "enqueue", "text": "First.", "reading_id": "first"})
        wait_pids(self.pid_log, 1)
        self.request({"cmd": "enqueue", "text": "Second.", "reading_id": "second"})
        status = self.request({"cmd": "interrupt"})
        self.assertEqual(status["queue"], 0)
        history = self.request({"cmd": "history"})["history"]
        self.assertEqual(history[0]["status"], "interrupted")
        self.assertEqual(history[1]["status"], "dropped")

    def test_second_controller_for_same_session_exits(self):
        second = platforms.spawn_detached(
            [sys.executable, CONTROLLER, "--session", "test", "--voice", "Test Voice", "--rate", "200"], env=self.env)
        self.assertEqual(second.wait(timeout=3), 0)
        self.assertTrue(self.request({"cmd": "ping"})["ok"])

    def test_media_next_on_last_skips_and_stops(self):
        self.request({"cmd": "enqueue", "text": "Only reading.", "reading_id": "only"})
        pid = wait_pids(self.pid_log, 1)[0]
        status = self.request({"cmd": "next"})
        self.assertIsNone(status["current"])
        self.assertFalse(status["playing"])
        self.assertEqual(proc_state(pid), "gone")
        history = self.request({"cmd": "history"})["history"]
        self.assertEqual(history[0]["status"], "skipped")

    def test_media_next_advances_queued_reading(self):
        self.request({"cmd": "enqueue", "text": "First reading.", "reading_id": "first"})
        first_pid = wait_pids(self.pid_log, 1)[0]
        self.request({"cmd": "enqueue", "text": "Second reading.", "reading_id": "second"})
        self.assertEqual(self.request({"cmd": "status"})["queue"], 1)
        status = self.request({"cmd": "next"})
        self.assertEqual(proc_state(first_pid), "gone")
        second_pid = wait_pids(self.pid_log, 2)[1]
        self.assertEqual(status["current"]["title"], "Second reading.")
        self.assertTrue(status["playing"])
        self.assertEqual(status["pid"], second_pid)
        history = self.request({"cmd": "history"})["history"]
        self.assertEqual(history[0]["status"], "skipped")
        self.assertEqual(history[1]["status"], "playing")

    def test_media_next_on_last_replay_stops_everything(self):
        self.request({"cmd": "enqueue", "text": "Only reading.", "reading_id": "only"})
        live_pid = wait_pids(self.pid_log, 1)[0]
        self.request({"cmd": "replay", "index": 0})
        replay_pid = wait_pids(self.pid_log, 2)[1]
        status = self.request({"cmd": "next"})
        self.assertIsNone(status["current"])
        self.assertFalse(status["playing"])
        self.assertEqual(proc_state(live_pid), "gone")
        self.assertEqual(proc_state(replay_pid), "gone")
        history = self.request({"cmd": "history"})["history"]
        self.assertEqual(history[0]["status"], "skipped")

    def test_media_previous_restarts_current_reading(self):
        self.request({"cmd": "enqueue", "text": "One reading.", "reading_id": "one"})
        first_pid = wait_pids(self.pid_log, 1)[0]
        time.sleep(1.1)
        status = self.request({"cmd": "previous"})
        second_pid = wait_pids(self.pid_log, 2)[1]
        self.assertNotEqual(first_pid, second_pid)
        self.assertEqual(proc_state(first_pid), "gone")
        self.assertEqual(status["current"]["title"], "One reading.")
        self.assertTrue(status["playing"])
        self.assertEqual(status["pid"], second_pid)
        history = self.request({"cmd": "history"})["history"]
        self.assertEqual(history[0]["status"], "playing")

    def test_media_previous_near_start_goes_to_previous_history(self):
        self.request({"cmd": "enqueue", "text": "First reading.", "reading_id": "first"})
        wait_pids(self.pid_log, 1)
        self.request({"cmd": "enqueue", "text": "Second reading.", "reading_id": "second"})
        self.request({"cmd": "next"})
        wait_pids(self.pid_log, 2)
        status = self.request({"cmd": "previous"})
        self.assertEqual(status["current"]["title"], "First reading.")
        self.assertTrue(status["replaying"])

    def test_master_off_and_on(self):
        self.request({"cmd": "enqueue", "text": "A reading.", "reading_id": "r1"})
        wait_for(self.say_log, "A reading.")
        result = self.request({"cmd": "off"})
        # The switch says "VC off." first and goes off when that line has been said (2026-12-12).
        self.assertTrue(result["enabled"])
        self.assertTrue(wait_until(lambda: os.path.exists(os.path.join(self.home_dir, "disabled")), timeout=10))
        self.assertIn("VC off.", read(self.say_log))
        rejected = self.request({"cmd": "enqueue", "text": "Rejected.", "reading_id": "r2"})
        self.assertFalse(rejected["ok"])
        rejected_replay = self.request({"cmd": "replay", "index": 0})
        self.assertFalse(rejected_replay["ok"])
        result = self.request({"cmd": "on"})
        self.assertTrue(result["enabled"])
        self.assertFalse(os.path.exists(os.path.join(self.home_dir, "disabled")))


class QueuePolicyTest(ControllerCase):
    def test_failed_speech_is_retried_with_the_fallback_voice_then_reported(self):
        self.enqueue("bad", "BROKENVOICE sentence.")
        self.assertTrue(wait_until(lambda: self.statuses().get("bad") == "failed"))
        log = read(self.say_log)
        self.assertIn("Test Voice", log)
        self.assertIn(voices.FALLBACK_VOICE, log)
        error = self.request({"cmd": "status"})["error"]
        self.assertEqual(error["code"], 3)
        self.assertIn("Voice not found", error["message"])
        # And a note is left for the hooks, so the degradation is not silent.
        with open(os.path.join(self.home_dir, "last-fallback.json"), encoding="utf-8") as handle:
            note = json.load(handle)
        self.assertEqual(note["voice"], "Test Voice")
        self.assertEqual(note["fallback"], voices.FALLBACK_VOICE)
        self.assertIn("Voice not found", note["message"])
        # The next reading still plays.
        self.enqueue("good", "A healthy sentence.")
        wait_for(self.say_log, "A healthy sentence.")

    def test_final_reply_drops_updates_still_waiting(self):
        self.enqueue("a", "Playing now. It is long enough.")
        wait_for(self.say_log, "Playing now")
        self.enqueue("b", "An update.", "update")
        self.enqueue("c", "Another update.", "update")
        self.enqueue("d", "The final answer.")
        self.assertEqual(self.statuses(), {"a": "playing", "d": "queued"})  # an update is never listed
        self.assertEqual(self.request({"cmd": "status"})["queue"], 1)

    def test_a_prompt_plays_before_waiting_updates(self):
        self.enqueue("a", "Playing now. It is long enough.")
        wait_for(self.say_log, "Playing now")
        self.enqueue("b", "An update.", "update")
        self.enqueue("x", "This needs you.", "prompt")
        self.request({"cmd": "next"})
        wait_for(self.say_log, "This needs you.")
        self.assertEqual(self.request({"cmd": "status"})["current"]["id"], "x")


    def media_state(self):
        with open(os.path.join(self.home_dir, "control", "test.media.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def test_the_record_says_how_many_replies_wait_behind_the_reading(self):
        self.enqueue("a", "Playing now. It is long enough.")
        wait_for(self.say_log, "Playing now")
        self.assertEqual(self.media_state()["waiting"], 0)
        self.enqueue("b", "An update that waits.", "update")
        self.assertEqual(self.media_state()["waiting"], 1)
        self.sentence_seconds(0.1)  # the rest is only waited for
        wait_for(self.say_log, "An update that waits.")
        self.assertEqual(self.media_state()["waiting"], 0)

    def test_now_playing_title_can_be_withheld(self):
        self.enqueue("a", "A sentence for the title. And more.")
        wait_for(self.say_log, "A sentence for the title.")
        self.assertEqual(self.media_state()["title"], "A sentence for the title.")
        self.request({"cmd": "interrupt"})
        self.assertIsNone(self.media_state()["title"])
        with open(os.path.join(self.home_dir, "config.json"), "w", encoding="utf-8") as handle:
            json.dump({"now_playing_title": False}, handle)
        self.enqueue("b", "Not for the lock screen. And more.")
        wait_for(self.say_log, "Not for the lock screen.")
        shown = self.media_state()
        self.assertEqual((shown["state"], shown["title"]), ("playing", None))

    def test_retire_finishes_the_reading_then_exits(self):
        self.enqueue("a", "Still being read. It is long enough.")
        wait_for(self.say_log, "Still being read")
        self.assertEqual(self.request({"cmd": "retire"}), {"ok": True, "busy": True})
        # It keeps reading, and still takes what arrives meanwhile.
        self.assertTrue(self.request({"cmd": "status"})["playing"])
        self.sentence_seconds(0.1)  # the rest is only waited for
        self.enqueue("b", "Arrived while retiring.")
        wait_for(self.say_log, "Arrived while retiring.", timeout=12.0)
        self.assertEqual(self.proc.wait(timeout=8), 0)
        self.assertFalse(os.path.exists(self.sock_path))
        log = read(self.say_log)
        self.assertIn("It is long enough.", log)

    def test_retire_when_idle_exits_at_once(self):
        self.assertEqual(self.request({"cmd": "retire"}), {"ok": True, "busy": False})
        self.assertEqual(self.proc.wait(timeout=5), 0)


class ReviewFixesTest(ControllerCase):
    def test_replaying_the_reading_that_is_playing_starts_it_again_once(self):
        self.enqueue("a", "Live one. Live two.")
        first = wait_pids(self.pid_log, 1)[0]
        # The stand-in writes its process id first and the text it was given a
        # moment later. Replaying before that cut it off before it wrote "Live one."
        # (the one test that failed now and then: 2 runs in 3 without user packages).
        wait_for(self.say_log, "Live one.")
        result = self.request({"cmd": "replay", "index": 0})
        self.assertTrue(result["ok"])
        self.assertEqual(proc_state(first), "gone")
        status = self.request({"cmd": "status"})
        self.assertEqual((status["playing"], status["replaying"], status["sentence"]), (True, False, 0))
        self.sentence_seconds(0.1)  # the rest is only waited for
        self.assertTrue(wait_until(lambda: self.statuses() == {"a": "played"}, timeout=10))
        time.sleep(0.5)
        log = read(self.say_log)
        # It began twice and was read to its end once: never beside itself.
        self.assertEqual((log.count("Live one."), log.count("Live two.")), (2, 1))

    def test_a_folder_that_cannot_be_written_does_not_stop_the_voice(self):
        control = os.path.join(self.home_dir, "control")
        if platforms.IS_WINDOWS:
            # Windows has no mode bits that stop writing: deny adding a file or writing in the folder
            # to this user, as a full disk or a locked-down profile would.
            user = os.environ.get("USERNAME") or os.environ.get("USER", "")
            denied = subprocess.run(["icacls", control, "/deny", "%s:(WD,AD)" % user],
                                    capture_output=True, text=True, timeout=30)
            if denied.returncode != 0:
                self.skipTest("could not deny writing to a folder here: %s" % (denied.stderr or denied.stdout).strip())
        else:
            os.chmod(control, 0o500)
        try:
            self.enqueue("a", "Read in spite of it.")
            wait_for(self.say_log, "Read in spite of it.")
            self.assertTrue(wait_until(lambda: self.statuses() == {"a": "played"}, timeout=6))
            self.assertIsNone(self.proc.poll())
        finally:
            if platforms.IS_WINDOWS:
                subprocess.run(["icacls", control, "/remove:d", user], capture_output=True, text=True, timeout=30)
            else:
                os.chmod(control, 0o700)

    def test_resume_of_a_sentence_that_cannot_start_goes_on_with_the_queue(self):
        self.enqueue("a", "First reading here.")
        self.enqueue("b", "Second reading here.")
        wait_for(self.say_log, "First reading here.")
        self.request({"cmd": "pause"})
        stub = os.path.join(self.dir, "say-stub.py")
        os.rename(stub, stub + ".away")  # the voice is gone for a moment
        self.request({"cmd": "resume"})
        # A stand-in written in Python is started through the interpreter: the interpreter starts, finds no
        # script and leaves with a failure. The stand-in is put back only once the reading has failed: put back
        # at once, the interpreter found it and read the sentence ("played", seen when the stand-in became
        # Python; the shell script was executed, or not, at the moment `resume` ran).
        self.assertTrue(wait_until(lambda: self.statuses()["a"] == "failed", timeout=8), self.statuses())
        os.rename(stub + ".away", stub)
        self.enqueue("c", "Third reading here.")
        wait_for(self.say_log, "Third reading here.", timeout=8)


class IdleExitTest(ControllerCase):
    EXTRA_ENV = {"VC_IDLE_EXIT": "1.0"}

    def test_being_asked_for_status_does_not_keep_an_idle_controller_alive(self):
        deadline = time.time() + 6
        while time.time() < deadline and self.proc.poll() is None:
            try:
                self.request({"cmd": "status"})
            except OSError:
                break
            time.sleep(0.1)
        self.assertEqual(self.proc.wait(timeout=3), 0)


class VolumeTest(unittest.TestCase):
    """A quieter piece tells the speech process its volume in VC_VOLUME, since `say` cannot take one."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = os.path.join(self.tmp.name, "volume")
        import standins
        self.voice = standins.write(os.path.join(self.tmp.name, "voice.py"), "volume")

    def tearDown(self):
        self.tmp.cleanup()

    def volume_heard(self, volume):
        with mock.patch.object(vc_controller.voices, "speech_command", return_value=[sys.executable, self.voice, self.out]):
            proc = vc_controller._spawn_speech("Test Voice", 200, "Table on screen.", volume=volume)
        proc.wait(timeout=8)
        with open(self.out, encoding="utf-8") as handle:
            return handle.read()

    def test_a_cue_or_a_step_tells_the_voice_its_volume(self):
        self.assertEqual(self.volume_heard(0.6), "0.60")

    def test_the_text_tells_it_nothing(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("VC_VOLUME", None)
            self.assertEqual(self.volume_heard(None), "unset")


class ReadingTest(unittest.TestCase):
    """What a reading given as segments is made of, without a controller."""

    def make(self, segments, text="One. Two."):
        return vc_controller.Reading("r", text, "Voice", 200, "final", "en", None, segments=segments)

    def test_the_sentences_are_the_chunks_that_are_not_cues(self):
        reading = self.make([{"text": "Lead in."}, {"text": "Table.", "cue": True, "after": 700},
                             {"text": "Then this. And that."}, {"text": "Last.", "cue": True}])
        self.assertEqual(reading.chunks, ["Lead in.", "Table.", "Then this.", "And that.", "Last."])
        self.assertEqual(reading.stops, [0, 2, 3])
        self.assertEqual(reading.numbers, [0, 0, 1, 2, 2])  # a cue belongs to the sentence before it
        self.assertEqual([reading.start_of(n) for n in range(3)], [0, 2, 3])
        # The beat before each cue (1 and 4), and the silence after the first one, which leads the sentence at 2.
        self.assertEqual(reading.leads, {1: 300, 2: 700, 4: 300})

    def test_a_long_pause_the_renderer_wrote_begins_a_sentence_too(self):
        # A heading without a stop, or a quoted lead line, is a step of its own, not glued to
        # the sentence after it: the 450 ms silence marks where it begins.
        reading = self.make([], text="Detail [[slnc 450]] The first sentence. [[slnc 200]] "
                                     "A second one [[slnc 450]] One tap of Previous, [[slnc 400]] always the sentence before.")
        self.assertEqual(reading.chunks, ["Detail", "[[slnc 450]] The first sentence.",
                                          "[[slnc 200]] A second one",
                                          "[[slnc 450]] One tap of Previous, [[slnc 400]] always the sentence before."])

    def test_a_cue_before_the_first_sentence_belongs_to_none(self):
        reading = self.make([{"text": "Brief.", "cue": True}, {"text": "One. Two."}])
        self.assertEqual((reading.stops, reading.numbers, reading.leads), ([1, 2], [-1, 0, 1], {}))
        self.assertEqual((reading.sentence_of(0), reading.start_of(-1), reading.start_of(9)), (-1, 1, 2))

    def test_the_title_is_the_first_text_of_the_segments(self):
        reading = self.make([{"text": "Brief.", "cue": True}, {"text": "The real start. More."}],
                            text="Brief. The real start. More.")
        self.assertEqual(reading.title, "The real start.")

    def test_cues_alone_are_no_reading(self):
        reading = self.make([{"text": "Table on screen.", "cue": True}], text="One. Two.")
        self.assertEqual((reading.chunks, reading.cues, reading.stops), (["One.", "Two."], set(), [0, 1]))

    def test_a_label_with_no_words_is_left_out_and_its_silence_stays_as_a_lead(self):
        reading = self.make([{"text": "Before."}, {"text": " ", "cue": True, "after": 700}, {"text": "After."}])
        self.assertEqual((reading.chunks, reading.cues, reading.leads), (["Before.", "After."], set(), {1: 700}))

    def test_a_hint_is_offered_only_under_a_name_we_know(self):
        reading = self.make([{"text": "Before."},
                             {"text": "A.", "cue": True, "hint": "skip", "with_hint": "A. [[slnc 9]] B."},
                             {"text": "C.", "cue": True, "hint": "other", "with_hint": "C. D."},
                             {"text": "E.", "cue": True, "hint": "pause"},
                             {"text": "After."}])
        self.assertEqual(reading.hints, {1: ("skip", "A. [ [slnc 9]] B.")})  # cleaned like the words of any cue

    def test_every_chunk_of_a_segment_has_its_source_and_a_cue_has_its_own(self):
        # A cue carries a source since number 9: the label a front end hands over in place of a block of its
        # document says which block it stands for. A cue of a reply carries none.
        reading = self.make([{"text": "One. Two.", "source": 7}, {"text": "Three.", "source": "s-3"},
                             {"text": "Table.", "cue": True, "source": 9}, {"text": "Four. Five. Six.", "source": 0},
                             {"text": "Code.", "cue": True}, {"text": "Seven."}])
        self.assertEqual(reading.chunks, ["One.", "Two.", "Three.", "Table.", "Four.", "Five.", "Six.", "Code.", "Seven."])
        self.assertEqual(reading.sources, [7, 7, "s-3", 9, 0, 0, 0, None, None])
        self.assertEqual(reading.cues, {3, 7})

    def test_a_source_is_a_number_or_a_string_and_nothing_else(self):
        for source, kept in ((12, 12), (-3, -3), (2.5, 2.5), ("a", "a"), ("", ""), (True, None), (False, None),
                             (None, None), ([1], None), ({"a": 1}, None), (float("nan"), None),
                             (float("inf"), None), (-float("inf"), None)):
            reading = self.make([{"text": "One.", "source": source}])
            self.assertEqual(reading.sources, [kept], repr(source))

    def test_a_reading_with_no_segments_has_a_none_for_each_chunk(self):
        reading = self.make(None, text="One. Two. Three.")
        self.assertEqual(reading.sources, [None, None, None])
        self.assertEqual(len(reading.sources), len(reading.chunks))

    def test_sources_stay_as_long_as_the_chunks_when_cues_alone_come(self):
        reading = self.make([{"text": "Table on screen.", "cue": True, "source": 5}], text="One. Two.")
        self.assertEqual((reading.chunks, reading.sources), (["One.", "Two."], [None, None]))
        empty = self.make([{"text": "Before.", "source": 1}, {"text": " ", "cue": True},
                           {"text": "After.", "source": 2}])
        self.assertEqual((empty.chunks, empty.sources), (["Before.", "After."], [1, 2]))


class CleanupTest(unittest.TestCase):
    """A controller cleans up once. `serve` ends with it and so does `main`."""

    def test_the_second_call_writes_and_removes_nothing(self):
        controller = vc_controller.Controller("unit")
        with mock.patch.object(controller, "_media") as media, \
                mock.patch.object(vc_controller.os, "unlink") as unlink, \
                mock.patch.object(vc_controller.state, "current_session", return_value=None):
            controller.cleanup()
            writes, removals = media.call_count, unlink.call_count
            controller.cleanup()
        # The state for Now Playing is written once, and the socket and the pid file are removed once.
        # A second pass would write it again after both were gone, into a folder that something that
        # waited for them to go may be removing.
        self.assertEqual((writes, removals), (1, 5))
        self.assertEqual((media.call_count, unlink.call_count), (1, 5))


class CursorTest(unittest.TestCase):
    def setUp(self):
        support.own_home(self)  # enqueue writes the record for Now Playing there

    def test_cursor_stays_on_its_reading_when_history_is_trimmed(self):
        controller = vc_controller.Controller("unit")
        with mock.patch.object(controller, "_start_next"), mock.patch.object(controller, "_mic_tick"), \
                mock.patch.object(vc_controller.state, "is_disabled", return_value=False):
            for number in range(vc_controller.MAX_HISTORY):
                controller.enqueue({"text": "reading %d" % number, "reading_id": "r%d" % number, "kind": "final"})
            controller.cursor = vc_controller.MAX_HISTORY - 1
            marked = controller.history[controller.cursor]
            controller.enqueue({"text": "one more", "reading_id": "extra", "kind": "final"})
        self.assertEqual(len(controller.history), vc_controller.MAX_HISTORY)
        self.assertIs(controller.history[controller.cursor], marked)


FAKE_STREAM_HELPER = """import json
import sys

# A stand-in for speak.py --stream: it says it began every chunk, logs it, reports it said, and is gone at once.
log = sys.argv[1]
for line in sys.stdin:
    print("began", flush=True)
    with open(log, "a", encoding="utf-8") as handle:
        handle.write(json.loads(line).get("text", "") + "\\n")
    print("spoke", flush=True)
"""

# The same, holding each chunk until the test lets it end: chunk n (counted from 1) ends once the
# file n, or the file "open", is in the folder given second.
GATED_STREAM_HELPER = """import json
import os
import sys
import time

log, gate = sys.argv[1], sys.argv[2]
for number, line in enumerate(sys.stdin, 1):
    print("began", flush=True)
    with open(log, "a", encoding="utf-8") as handle:
        handle.write(json.loads(line).get("text", "") + "\\n")
    held = time.time()
    while not any(os.path.exists(os.path.join(gate, name)) for name in (str(number), "open")):
        if time.time() - held > 30:
            break
        time.sleep(0.01)
    print("spoke", flush=True)
"""


class StreamEndTest(unittest.TestCase):
    """A reading said through one stream process is said once, however late the loop looks."""

    def test_each_sentence_is_said_once_when_the_stream_ends_before_the_loop_looks(self):
        with tempfile.TemporaryDirectory() as tmp:
            helper = os.path.join(tmp, "speak.py")  # the name that makes a voice streamable
            log = os.path.join(tmp, "spoken.log")
            write_executable(helper, FAKE_STREAM_HELPER)
            controller = vc_controller.Controller("unit")
            reading = vc_controller.Reading("r", "One. Two. Three.", "Voice", 200, "final", "en", None)
            self.assertEqual(len(reading.chunks), 3)
            spawned = []
            real_popen = vc_controller.subprocess.Popen

            def popen(*args, **kwargs):
                spawned.append(real_popen(*args, **kwargs))
                return spawned[-1]

            with mock.patch.object(vc_controller.voices, "speech_command", return_value=[sys.executable, helper, log]), \
                    mock.patch.object(vc_controller.subprocess, "Popen", side_effect=popen), \
                    mock.patch.object(vc_controller, "STREAM_ENABLED", True), \
                    mock.patch.object(vc_controller.state, "is_disabled", return_value=False), \
                    mock.patch.object(controller, "_spawn_media"), \
                    mock.patch.object(controller, "_sync_media"), \
                    mock.patch.object(controller, "_error_path",
                                      side_effect=lambda stream: os.path.join(tmp, stream + ".err")):
                self.assertTrue(controller._spawn_live_chunk(reading, 0, follows=True))
                for _ in range(10):  # one look of the loop for every run the controller starts
                    for proc in spawned:
                        proc.wait(timeout=5)  # the run is said, and its process gone, before the loop looks
                    controller._move_on()
                    if controller.proc is None:
                        break
            for proc in spawned:
                if proc.stdout is not None:
                    proc.stdout.close()
            spoken = read(log)
            self.assertEqual([spoken.count(word) for word in ("One.", "Two.", "Three.")], [1, 1, 1], spoken)
            self.assertEqual(reading.status, "played")
            self.assertEqual(len(spawned), 1)

    def test_the_chunk_being_said_is_the_one_after_the_last_report(self):
        # The stream reports a chunk once it has said it. Taken for the chunk being said, a pause
        # and a resume said a finished sentence again, and a front end that follows the voice
        # marked every sentence one late.
        with tempfile.TemporaryDirectory() as tmp:
            helper = os.path.join(tmp, "speak.py")
            log = os.path.join(tmp, "spoken.log")
            gate = os.path.join(tmp, "gate")
            os.mkdir(gate)
            write_executable(helper, GATED_STREAM_HELPER)
            controller = vc_controller.Controller("unit")
            reading = vc_controller.Reading("r", "One. Two. Three.", "Voice", 200, "final", "en", None)
            spawned = []
            real_popen = vc_controller.subprocess.Popen

            def popen(*args, **kwargs):
                spawned.append(real_popen(*args, **kwargs))
                return spawned[-1]

            def run_until(done):
                deadline = time.time() + 10
                while time.time() < deadline and not done():
                    controller._move_on()
                    time.sleep(0.02)
                self.assertTrue(done(), read(log))

            def let_end(name):
                with open(os.path.join(gate, name), "w", encoding="utf-8"):
                    pass

            with mock.patch.object(vc_controller.voices, "speech_command",
                                   return_value=[sys.executable, helper, log, gate]), \
                    mock.patch.object(vc_controller.subprocess, "Popen", side_effect=popen), \
                    mock.patch.object(vc_controller, "STREAM_ENABLED", True), \
                    mock.patch.object(vc_controller.state, "is_disabled", return_value=False), \
                    mock.patch.object(controller, "_spawn_media"), \
                    mock.patch.object(controller, "_sync_media"), \
                    mock.patch.object(controller, "_error_path",
                                      side_effect=lambda stream: os.path.join(tmp, stream + ".err")):
                self.assertTrue(controller._spawn_live_chunk(reading, 0, follows=True))
                self.assertEqual(controller.live_chunk, 0)
                let_end("1")  # the first chunk ends; the second is held until the look below is made
                run_until(lambda: controller.stream_done == 0)
                self.assertEqual((controller.live_chunk, controller.where()["chunk"]), (1, 1))
                let_end("open")
                run_until(lambda: controller.proc is None)
            for proc in spawned:
                proc.wait(timeout=5)
                if proc.stdout is not None:
                    proc.stdout.close()
            spoken = read(log)
            self.assertEqual([spoken.count(word) for word in ("One.", "Two.", "Three.")], [1, 1, 1], spoken)
            self.assertEqual(controller.moves, 3)  # each chunk started once
            self.assertEqual(reading.status, "played")

    def test_a_replay_is_streamed_and_a_pause_takes_it_up_at_its_sentence(self):
        # A replay of a Siri voice was said one process a sentence, and ticked at every sentence end.
        with tempfile.TemporaryDirectory() as tmp:
            helper = os.path.join(tmp, "speak.py")
            log = os.path.join(tmp, "spoken.log")
            gate = os.path.join(tmp, "gate")
            os.mkdir(gate)
            write_executable(helper, GATED_STREAM_HELPER)
            controller = vc_controller.Controller("unit")
            reading = vc_controller.Reading("r", "One. Two. Three.", "Voice", 200, "final", "en", None)
            reading.status = "played"
            controller.history, controller.cursor = [reading], 0
            spawned = []
            real_popen = vc_controller.subprocess.Popen

            def popen(*args, **kwargs):
                spawned.append(real_popen(*args, **kwargs))
                return spawned[-1]

            def run_until(done):
                deadline = time.time() + 10
                while time.time() < deadline and not done():
                    controller._move_on()
                    time.sleep(0.02)
                self.assertTrue(done(), read(log))

            def let_end(name):
                with open(os.path.join(gate, name), "w", encoding="utf-8"):
                    pass

            with mock.patch.object(vc_controller.voices, "speech_command",
                                   return_value=[sys.executable, helper, log, gate]), \
                    mock.patch.object(vc_controller.subprocess, "Popen", side_effect=popen), \
                    mock.patch.object(vc_controller, "STREAM_ENABLED", True), \
                    mock.patch.object(vc_controller, "RESUME_MODE", "restart"), \
                    mock.patch.object(vc_controller.state, "is_disabled", return_value=False), \
                    mock.patch.object(vc_controller.state, "set_current"), \
                    mock.patch.object(controller, "_spawn_media"), \
                    mock.patch.object(controller, "_sync_media"), \
                    mock.patch.object(controller, "_error_path",
                                      side_effect=lambda stream: os.path.join(tmp, stream + ".err")):
                self.assertTrue(controller.replay(0)["ok"])
                let_end("1")  # the first chunk ends; the second is held
                run_until(lambda: controller.stream_done == 0)
                self.assertEqual((controller.replay_chunk, controller.where()["chunk"]), (1, 1))
                self.assertTrue(controller.pause()["paused"])
                self.assertIsNotNone(spawned[0].poll())  # the paused stream's process has ended
                self.assertTrue(controller.resume()["playing"])  # the sentence it was in, again
                let_end("open")
                run_until(lambda: controller.replay_reading is None)
            for proc in spawned:
                proc.wait(timeout=5)
                if proc.stdout is not None:
                    proc.stdout.close()
            spoken = read(log)
            self.assertEqual([spoken.count(word) for word in ("One.", "Two.", "Three.")], [1, 2, 1], spoken)
            self.assertEqual(len(spawned), 2)  # one stream for the replay, one more after the pause
            self.assertEqual(reading.status, "played")


class SilentConnectionTest(ControllerCase):
    """A connection that has sent nothing does not hold the controller's loop: a key is answered at once."""

    def test_a_silent_connection_is_open_while_a_key_arrives(self):
        silent, _token = platforms.connect(self.sock_path, timeout=2.0)
        try:
            time.sleep(0.05)  # the controller accepts it and waits for its first line
            began = time.monotonic()
            answer = self.request({"cmd": "pause"})  # a key with nothing to pause: answered at once
            elapsed = time.monotonic() - began
            silent.settimeout(2.0)
            while silent.recv(4096):
                pass  # let go after the short first-line wait, with its answer, if any
        finally:
            silent.close()
        self.assertTrue(answer.get("ok"), answer)
        self.assertLess(elapsed, 0.3)


class RestartFailureTest(unittest.TestCase):
    def test_a_reading_that_cannot_start_again_leaves_the_voice_to_what_waits(self):
        # A key that read the live reading again from a sentence, and whose voice could not start,
        # left what waited there until the next command.
        controller = vc_controller.Controller("unit")
        live = vc_controller.Reading("a", "Alpha one. Alpha two.", "Voice", 200, "final")
        waiting = vc_controller.Reading("b", "Bravo one.", "Voice", 200, "final")
        controller.history, controller.current, controller.queue = [live, waiting], live, [waiting]
        with mock.patch.object(vc_controller.state, "is_disabled", return_value=False), \
                mock.patch.object(vc_controller.state, "set_current"), \
                mock.patch.object(controller, "_sync_media"), \
                mock.patch.object(controller, "_mic_tick"), \
                mock.patch.object(controller, "_spawn_live_chunk", side_effect=[False, True]) as spawn:
            answer = controller._restart_live(1)
        self.assertEqual(answer, {"ok": False, "error": "say failed"})
        self.assertEqual(live.status, "failed")
        self.assertEqual(spawn.call_args_list, [mock.call(live, 1), mock.call(waiting, 0, follows=True, lead=0)])
        self.assertEqual(controller.queue, [])


if __name__ == "__main__":
    unittest.main()
