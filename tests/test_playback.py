#!/usr/bin/env python3
"""Tests for the per-session playback controller and its Unix-socket protocol."""
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTROLLER = os.path.join(ROOT, "voice_companion", "controller.py")
sys.path.insert(0, ROOT)
from voice_companion import controller as vc_controller  # noqa: E402
from voice_companion import microphone  # noqa: E402
from voice_companion import voices  # noqa: E402
from unittest import mock  # noqa: E402

STUB_SAY = """#!/bin/sh
echo "$$" >> "$VC_SAY_PID_LOG"
printf '%s\\n' "$@" >> "$VC_SAY_LOG"
text=$(cat)
printf '%s\\n' "$text" >> "$VC_SAY_LOG"
case "$text" in
    *BROKENVOICE*) echo "Voice not found." >&2; exit 3 ;;
esac
sleep "${VC_SAY_SLEEP:-0.3}"
"""


def write_executable(path, content):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(content)
    os.chmod(path, 0o755)


def read(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return ""


def wait_for(path, needle, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        data = read(path)
        if needle in data:
            return data
        time.sleep(0.05)
    raise AssertionError(f"{needle!r} did not appear in {path}")


def wait_for_count(path, needle, count, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        data = read(path)
        if data.count(needle) >= count:
            return data
        time.sleep(0.05)
    raise AssertionError(f"{needle!r} appeared fewer than {count} times in {path}")


def read_pids(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return [int(value) for value in handle.read().split()]
    except (OSError, ValueError):
        return []


def wait_pids(path, count, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        pids = read_pids(path)
        if len(pids) >= count:
            return pids
        time.sleep(0.05)
    raise AssertionError(f"fewer than {count} say processes appeared in {path}")


def proc_state(pid):
    if not pid:
        return "gone"
    result = subprocess.run(
        ["ps", "-o", "state=", "-p", str(pid)],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip() or "gone"


def wait_until(predicate, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


class ControllerCase(unittest.TestCase):
    """Starts one controller with a slow stand-in for `say`; holds no tests."""

    EXTRA_ENV = {}
    SAY_STUB = STUB_SAY  # the stand-in for `say`

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.home_dir = os.path.join(self.dir, "home")
        self.say_log = os.path.join(self.dir, "say.log")
        self.pid_log = os.path.join(self.dir, "say.pids")
        write_executable(os.path.join(self.dir, "say-stub"), self.SAY_STUB)
        self.sock_path = os.path.join(self.home_dir, "control", "test.sock")
        self.env = dict(os.environ)
        self.env.update(
            {
                "VC_HOME": self.home_dir,
                "VC_SAY": os.path.join(self.dir, "say-stub"),
                "VC_SAY_LOG": self.say_log,
                "VC_SAY_PID_LOG": self.pid_log,
                "VC_SAY_SLEEP": "2",
                "VC_RESTART_THRESHOLD": "1.0",
                "VC_PAUSE_SETTLE": "0",
                "VC_MEDIA": "0",
                # A stand-in for the microphone: a file that says who is using one. It is not there.
                "VC_MIC": os.path.join(self.dir, "mic.txt"),
            }
        )
        self.env.update(self.EXTRA_ENV)
        self.mic_file = os.path.join(self.dir, "mic.txt")
        self.proc = subprocess.Popen(
            [
                sys.executable,
                CONTROLLER,
                "--session",
                "test",
                "--voice",
                "Test Voice",
                "--rate",
                "200",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=self.env,
            start_new_session=True,
        )
        if not wait_until(lambda: os.path.exists(self.sock_path)):
            self.fail("controller did not create its socket")

    def tearDown(self):
        try:
            self.request({"cmd": "shutdown"})
        except OSError:
            pass  # it already exited
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=2)
        self.tmp.cleanup()

    def request(self, payload):
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        # The first reading of a controller lists the voices (`say -v ?`), which takes most of a
        # second alone and seconds while every shard of the suite starts controllers: as patient
        # as the client is (client.ENQUEUE_TIMEOUT), and more.
        sock.settimeout(10)
        try:
            sock.connect(self.sock_path)
            sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))
            data = b""
            while not data.endswith(b"\n"):
                chunk = sock.recv(65536)
                if not chunk:
                    break
                data += chunk
        finally:
            sock.close()
        return json.loads(data.decode("utf-8")) if data.strip() else {}

    def enqueue(self, reading_id, text, kind="final"):
        return self.request({"cmd": "enqueue", "text": text, "reading_id": reading_id,
                             "voice": "Test Voice", "rate": 200, "kind": kind})

    def statuses(self):
        return {r["id"]: r["status"] for r in self.request({"cmd": "history"})["history"]}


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
        second = subprocess.Popen(
            [
                sys.executable,
                CONTROLLER,
                "--session",
                "test",
                "--voice",
                "Test Voice",
                "--rate",
                "200",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=self.env,
            start_new_session=True,
        )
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
        self.enqueue("b", "Arrived while retiring.")
        wait_for(self.say_log, "Arrived while retiring.", timeout=12.0)
        self.assertEqual(self.proc.wait(timeout=8), 0)
        self.assertFalse(os.path.exists(self.sock_path))
        log = read(self.say_log)
        self.assertIn("It is long enough.", log)

    def test_retire_when_idle_exits_at_once(self):
        self.assertEqual(self.request({"cmd": "retire"}), {"ok": True, "busy": False})
        self.assertEqual(self.proc.wait(timeout=5), 0)


class PlaylistTest(ControllerCase):
    """Readings form a list: going back does not strand the listener there."""

    def play_two(self):
        self.enqueue("a", "First reply here.")
        self.enqueue("b", "Second reply here.")
        self.assertTrue(wait_until(lambda: self.statuses() == {"a": "played", "b": "played"}, timeout=12))

    def test_after_going_back_the_later_readings_follow(self):
        self.play_two()
        self.assertTrue(self.request({"cmd": "replay", "index": 0})["ok"])
        # The first is read again, and then the second without any key press.
        wait_for_count(self.say_log, "First reply here.", 2)
        wait_for_count(self.say_log, "Second reply here.", 2, timeout=12)
        self.assertTrue(wait_until(lambda: not self.request({"cmd": "status"})["playing"], timeout=12))
        status = self.request({"cmd": "status"})
        self.assertEqual((status["cursor"], status["replaying"]), (1, False))
        # It stops at the newest one instead of going round.
        time.sleep(0.5)
        self.assertEqual(read(self.say_log).count("First reply here."), 2)

    def test_next_key_works_after_a_reading_has_ended(self):
        self.play_two()
        self.request({"cmd": "replay", "index": 0})
        wait_for_count(self.say_log, "First reply here.", 2)
        self.request({"cmd": "interrupt"})
        status = self.request({"cmd": "status"})
        self.assertEqual((status["playing"], status["cursor"]), (False, 0))
        moved = self.request({"cmd": "next"})
        self.assertEqual(moved.get("index"), 1)
        wait_for_count(self.say_log, "Second reply here.", 2)

    def test_next_key_at_the_newest_reading_says_where_things_stand(self):
        # Nothing is newer: the key says one line of where things stand, which is not put in the list
        # (see test_pings).
        self.play_two()
        status = self.request({"cmd": "next"})
        self.assertEqual((status["standing"], status["history"], status["cursor"]), ("Nothing is running.", 2, 1))
        wait_for(self.say_log, "Nothing is running.")

    def test_previous_key_when_idle_steps_back_a_sentence(self):
        self.play_two()
        # Nothing plays: Previous is still the sentence before the one last heard, and from
        # there the list plays on to the newest by itself.
        self.request({"cmd": "previous", "at": time.time()})
        wait_for_count(self.say_log, "First reply here.", 2)
        wait_for_count(self.say_log, "Second reply here.", 2, timeout=12)
        self.assertTrue(wait_until(lambda: not self.request({"cmd": "status"})["playing"], timeout=12))

    def test_a_prompt_does_not_wait_for_the_list_to_play_on(self):
        self.play_two()
        self.request({"cmd": "replay", "index": 0})
        wait_for_count(self.say_log, "First reply here.", 2)
        self.enqueue("ask", "Permission needed.", kind="prompt")
        log = wait_for(self.say_log, "Permission needed.", timeout=12)
        # The second reply would have followed the first; the prompt line went first.
        self.assertEqual(log.count("Second reply here."), 1)
        self.assertTrue(wait_until(lambda: not self.request({"cmd": "status"})["playing"], timeout=8))
        self.assertNotIn("ask", self.statuses())  # a prompt line plays live only: it is not in the list

    def test_next_past_the_newest_reading_ends_the_run_and_what_waited_plays(self):
        # Another session's prompt line and a ping waited behind the reply when the replay began. Next past
        # the newest reading ends the run as the end of the list does, and they are said. They were dropped,
        # and the session that waited for the user went unnoticed.
        self.enqueue("f1", "First reply here.")
        self.assertTrue(wait_until(lambda: self.statuses().get("f1") == "played", timeout=8))
        self.enqueue("f2", "Second reply here. With more to say.")
        wait_for(self.say_log, "Second reply here.")
        self.enqueue("x", "Engine waits for you.", kind="prompt")  # a prompt line never cuts a final reply
        self.enqueue("g", "Engine session replied: done.", kind="ping")
        self.assertEqual(self.request({"cmd": "status"})["queue"], 2)
        self.request({"cmd": "replay", "index": 0})
        wait_for_count(self.say_log, "First reply here.", 2)
        self.assertTrue(self.request({"cmd": "reply_forward"})["replaying"])  # on to the newest reading
        wait_for_count(self.say_log, "Second reply here.", 2)
        status = self.request({"cmd": "reply_forward"})  # past it
        self.assertEqual((status["replaying"], status["current"]["id"]), (False, "x"))
        wait_for(self.say_log, "Engine waits for you.", timeout=4)
        wait_for(self.say_log, "Engine session replied: done.", timeout=8)
        self.assertEqual(self.statuses()["f2"], "skipped")


class KeysTest(ControllerCase):
    """The previous and next keys: once a sentence, twice quickly a paragraph, wherever in a sentence the listener is."""

    A = "Alpha one. Alpha two. Alpha three."
    B = "Bravo one. Bravo two."

    def press(self, key, at=None):
        return self.request({"cmd": key, "at": time.time() if at is None else at})

    def twice(self, key):
        now = time.time()
        self.press(key, now)
        return self.press(key, now + 0.2)

    def test_next_once_goes_to_the_next_sentence(self):
        self.enqueue("a", self.A)
        wait_for(self.say_log, "Alpha one.")
        status = self.press("next")
        self.assertEqual((status["sentence"], status["sentences"], status["current"]["id"]), (1, 3, "a"))
        wait_for(self.say_log, "Alpha two.", timeout=1.0)  # at once, not after the first ended
        # From there the reading goes on by itself.
        wait_for(self.say_log, "Alpha three.", timeout=6.0)
        self.assertTrue(wait_until(lambda: self.statuses() == {"a": "played"}, timeout=6))

    def test_next_twice_goes_to_the_next_reply(self):
        self.enqueue("a", self.A)
        self.enqueue("b", self.B)
        wait_for(self.say_log, "Alpha one.")
        status = self.twice("next")
        self.assertEqual((status["current"]["id"], status["sentence"]), ("b", 0))
        wait_for(self.say_log, "Bravo one.", timeout=1.0)
        self.assertEqual(self.statuses()["a"], "skipped")
        self.assertNotIn("Alpha three.", read(self.say_log))

    def test_next_twice_on_the_last_sentence_skips_one_reply_not_two(self):
        self.enqueue("a", "Only sentence.")
        self.enqueue("b", self.B)
        self.enqueue("c", "Charlie one.")
        wait_for(self.say_log, "Only sentence.")
        status = self.twice("next")
        self.assertEqual(status["current"]["id"], "b")
        time.sleep(0.3)
        self.assertEqual(self.statuses()["c"], "queued")

    def test_two_presses_far_apart_are_two_sentence_steps(self):
        self.enqueue("a", self.A)
        self.enqueue("b", self.B)
        wait_for(self.say_log, "Alpha one.")
        now = time.time()
        self.press("next", now)
        status = self.press("next", now + 1.0)  # arrived together, pressed a second apart
        self.assertEqual((status["current"]["id"], status["sentence"]), ("a", 2))

    def test_previous_once_is_always_the_sentence_before(self):
        self.enqueue("a", self.A)
        wait_for(self.say_log, "Alpha one.")
        self.press("next")
        wait_for(self.say_log, "Alpha two.")
        # Just after its start: back to the sentence before.
        status = self.press("previous")
        self.assertEqual(status["sentence"], 0)
        wait_for_count(self.say_log, "Alpha one.", 2, timeout=1.0)
        # Well into a sentence: the same, the one before it (no timing rule any more).
        time.sleep(1.2)
        status = self.press("previous")
        self.assertEqual(status["sentence"], 0)
        wait_for_count(self.say_log, "Alpha one.", 3, timeout=1.0)
        self.assertEqual(read(self.say_log).count("Alpha two."), 1)

    def test_previous_twice_reads_the_reply_from_its_start(self):
        self.enqueue("a", self.A)
        wait_for(self.say_log, "Alpha one.")
        now = time.time()
        self.press("next", now - 3)
        self.press("next", now - 2)
        wait_for(self.say_log, "Alpha three.")
        # Twice: the previous paragraph from its start; this reply is one paragraph.
        status = self.twice("previous")
        self.assertEqual((status["current"]["id"], status["sentence"], status["replaying"]), ("a", 0, False))
        wait_for_count(self.say_log, "Alpha one.", 2, timeout=1.0)

    def test_previous_at_the_start_of_a_reply_steps_into_the_one_before(self):
        self.enqueue("a", self.A)
        self.enqueue("b", self.B)
        wait_for(self.say_log, "Alpha one.")
        self.request({"cmd": "reply_forward"})
        wait_for(self.say_log, "Bravo one.")
        status = self.press("previous")
        self.assertEqual((status["current"]["id"], status["sentence"], status["replaying"]), ("a", 2, True))
        wait_for(self.say_log, "Alpha three.", timeout=1.0)
        # When that sentence ends, the list goes on: the reply that was playing is read from its start.
        wait_for_count(self.say_log, "Bravo one.", 2, timeout=6.0)
        self.assertTrue(wait_until(lambda: self.statuses() == {"a": "played", "b": "played"}, timeout=8))
        self.assertFalse(self.request({"cmd": "status"})["replaying"])

    def test_previous_twice_at_the_start_of_a_reply_goes_to_the_reply_before(self):
        self.enqueue("a", self.A)
        self.enqueue("b", self.B)
        wait_for(self.say_log, "Alpha one.")
        self.request({"cmd": "reply_forward"})
        wait_for(self.say_log, "Bravo one.")
        status = self.twice("previous")
        self.assertEqual((status["current"]["id"], status["sentence"], status["replaying"]), ("a", 0, True))
        wait_for_count(self.say_log, "Alpha one.", 2, timeout=1.0)

    def test_keys_when_nothing_is_playing(self):
        self.enqueue("a", self.A)
        wait_for(self.say_log, "Alpha one.")
        self.press("next", time.time() - 2)
        wait_for(self.say_log, "Alpha two.")
        self.request({"cmd": "interrupt"})
        self.assertFalse(self.request({"cmd": "status"})["playing"])
        # Previous: the sentence before the one that was cut off, and on from there.
        status = self.press("previous", time.time() - 1)
        self.assertEqual((status["sentence"], status["playing"]), (0, True))
        wait_for_count(self.say_log, "Alpha one.", 2, timeout=1.0)
        self.request({"cmd": "interrupt"})
        # Next: the sentence after it.
        status = self.press("next", time.time() - 1)
        self.assertEqual((status["sentence"], status["playing"]), (1, True))
        self.request({"cmd": "interrupt"})
        # Previous twice: the whole reply from its start.
        status = self.twice("previous")
        self.assertEqual((status["sentence"], status["playing"]), (0, True))
        self.request({"cmd": "interrupt"})
        # Next at the very end: nothing more to play, so it says where things stand.
        self.press("next", time.time() - 3)
        self.press("next", time.time() - 2)
        self.request({"cmd": "interrupt"})
        status = self.press("next", time.time() - 1)
        self.assertEqual((status["standing"], status["history"]), ("Nothing is running.", 1))
        wait_for(self.say_log, "Nothing is running.")

    def test_keys_work_while_paused_and_start_playing(self):
        self.enqueue("a", self.A)
        wait_for(self.say_log, "Alpha one.")
        self.press("next", time.time() - 2)
        wait_for(self.say_log, "Alpha two.")
        self.request({"cmd": "pause"})
        status = self.press("previous", time.time() - 1)
        self.assertEqual((status["sentence"], status["playing"], status["paused"]), (0, True, False))
        self.request({"cmd": "pause"})
        status = self.press("next", time.time())
        self.assertEqual((status["sentence"], status["playing"]), (1, True))

    def test_the_explicit_steps_do_not_pair_up(self):
        self.enqueue("a", self.A)
        wait_for(self.say_log, "Alpha one.")
        self.request({"cmd": "sentence_forward"})
        status = self.request({"cmd": "sentence_forward"})
        self.assertEqual((status["current"]["id"], status["sentence"]), ("a", 2))
        status = self.request({"cmd": "reply_back"})
        self.assertEqual(status["sentence"], 0)

    def cut_off_then_an_update(self):
        """A reply cut off after its first sentence, as a new message cuts it; then an update plays, and a ping waits."""
        self.enqueue("a", self.A)
        wait_for(self.say_log, "Alpha one.")
        self.request({"cmd": "interrupt"})
        self.enqueue("u", "Update one. Update two.", "update")
        wait_for(self.say_log, "Update one.")
        self.enqueue("g", "Engine session replied: done.", "ping")  # it waits for the pause after the update

    def test_next_during_an_update_skips_it_and_never_goes_back_into_a_reply_that_was_cut_off(self):
        # The owner: Next skips what plays and plays what comes, by priority.
        # It went back into the reply cut off before, at its next sentence, and read on from there.
        self.cut_off_then_an_update()
        status = self.press("next")
        self.assertEqual((status["current"]["id"], status["replaying"]), ("g", False))
        wait_for(self.say_log, "Engine session replied: done.", timeout=4)
        log = read(self.say_log)
        self.assertNotIn("Alpha two.", log)
        self.assertNotIn("Update two.", log)
        self.assertEqual(self.statuses(), {"a": "interrupted"})

    def test_next_twice_during_an_update_skips_the_update_and_keeps_what_waits(self):
        # The second press used to leave the replay the first had started, and dropped the ping that waited.
        self.cut_off_then_an_update()
        status = self.twice("next")
        self.assertEqual((status["current"]["id"], status["replaying"]), ("g", False))
        wait_for(self.say_log, "Engine session replied: done.", timeout=4)
        self.assertNotIn("Alpha two.", read(self.say_log))


class ParagraphKeyTest(ControllerCase):
    """Twice quickly: a paragraph, which the renderer marks with its 700 ms pause between them."""

    TEXT = "P alpha. [[slnc 200]] P beta. [[slnc 700]] Q gamma. [[slnc 200]] Q delta. [[slnc 700]] R epsilon."
    SECOND = "S uno. [[slnc 700]] S dos."

    def press(self, key, at=None):
        return self.request({"cmd": key, "at": time.time() if at is None else at})

    def twice(self, key):
        now = time.time()
        self.press(key, now)
        return self.press(key, now + 0.2)

    def test_twice_previous_from_the_middle_of_a_paragraph_goes_to_the_one_before(self):
        self.enqueue("p", self.TEXT)
        wait_for(self.say_log, "P alpha.")
        self.press("next", time.time() - 4)  # P beta
        self.press("next", time.time() - 3)  # Q gamma
        self.press("next", time.time() - 2)  # Q delta, in the middle of the second paragraph
        status = self.twice("previous")  # the paragraph before the one the listener is in
        self.assertEqual(status["sentence"], 0)
        wait_for_count(self.say_log, "P alpha.", 2, timeout=1.0)

    def test_twice_previous_at_a_paragraphs_start_goes_to_the_one_before(self):
        self.enqueue("p", self.TEXT)
        wait_for(self.say_log, "P alpha.")
        self.press("next", time.time() - 3)
        self.press("next", time.time() - 2)  # Q gamma, the second paragraph's start
        self.assertEqual(self.press("previous", time.time() - 1)["sentence"], 1)
        self.assertEqual(self.press("next", time.time() - 1)["sentence"], 2)
        status = self.twice("previous")
        self.assertEqual(status["sentence"], 0)
        wait_for_count(self.say_log, "P alpha.", 2, timeout=1.0)

    def test_twice_next_goes_to_the_next_paragraphs_start(self):
        self.enqueue("p", self.TEXT)
        wait_for(self.say_log, "P alpha.")
        status = self.twice("next")
        self.assertEqual(status["sentence"], 2)
        wait_for_count(self.say_log, "Q gamma.", 1, timeout=1.0)

    def test_twice_next_from_the_last_sentence_of_a_paragraph_goes_to_the_start_of_the_next_one(self):
        # The mirror of Previous: the paragraph after the one the listener was in before the first press.
        # The second press used to count from where the first had moved to (the next paragraph's first
        # sentence), so from the last sentence of a paragraph two presses went past the next paragraph.
        self.enqueue("p", self.TEXT)
        wait_for(self.say_log, "P alpha.")
        self.press("next", time.time() - 3)  # P beta, the last sentence of the first paragraph
        status = self.twice("next")
        self.assertEqual(status["sentence"], 2)  # Q gamma; it was R epsilon, the paragraph after it
        wait_for_count(self.say_log, "Q gamma.", 1, timeout=1.0)
        self.assertNotIn("R epsilon.", read(self.say_log))

    def test_twice_next_from_the_middle_of_a_paragraph_goes_to_the_start_of_the_next_one(self):
        self.enqueue("p", self.TEXT)
        wait_for(self.say_log, "P alpha.")
        self.press("next", time.time() - 4)  # P beta
        self.press("next", time.time() - 3)  # Q gamma, the first sentence of the second paragraph
        status = self.twice("next")  # Q delta on the first press; the second goes on to the third paragraph
        self.assertEqual(status["sentence"], 4)
        wait_for_count(self.say_log, "R epsilon.", 1, timeout=1.0)

    def test_a_third_quick_press_of_next_goes_a_paragraph_further(self):
        self.enqueue("p", self.TEXT)
        wait_for(self.say_log, "P alpha.")
        now = time.time()
        self.assertEqual(self.press("next", now)["sentence"], 1)  # P beta
        self.assertEqual(self.press("next", now + 0.1)["sentence"], 2)  # Q gamma, the paragraph after the first
        self.assertEqual(self.press("next", now + 0.2)["sentence"], 4)  # and R epsilon, the one after that

    def test_twice_next_from_the_last_paragraph_goes_to_the_next_reply(self):
        self.enqueue("a", self.TEXT)
        self.enqueue("b", self.SECOND)
        wait_for(self.say_log, "P alpha.")
        self.press("next", time.time() - 4)  # P beta
        self.press("next", time.time() - 3)  # Q gamma
        self.press("next", time.time() - 2)  # Q delta
        self.press("next", time.time() - 1)  # R epsilon, the last paragraph's only sentence
        status = self.twice("next")  # no paragraph is left in this reply: the reply after it, once
        self.assertEqual((status["current"]["id"], status["sentence"]), ("b", 0))
        wait_for(self.say_log, "S uno.", timeout=1.0)
        self.assertNotIn("S dos.", read(self.say_log))

    def test_twice_previous_at_the_first_paragraph_steps_into_the_reply_before(self):
        self.enqueue("a", self.TEXT)
        self.enqueue("b", self.SECOND)
        wait_for(self.say_log, "P alpha.")
        self.request({"cmd": "reply_forward"})
        wait_for(self.say_log, "S uno.")
        status = self.twice("previous")
        self.assertEqual((status["current"]["id"], status["sentence"], status["replaying"]), ("a", 4, True))
        wait_for_count(self.say_log, "R epsilon.", 1, timeout=1.0)


class ParagraphMarkTest(unittest.TestCase):
    """A text segment may begin a paragraph: the reader bridge's mark on a sentence (protocol 10)."""

    def test_a_marked_segment_begins_a_paragraph_with_the_pause_between_paragraphs_before_it(self):
        segments = [{"text": "One.", "source": 1}, {"text": "Two.", "source": 2},
                    {"text": "Three.", "source": 3, "paragraph": True},
                    {"text": "Table on screen.", "cue": True, "after": 1200, "before": 600, "source": 4},
                    {"text": "Four.", "source": 5, "paragraph": True}, {"text": "Five.", "source": 6}]
        reading = vc_controller.Reading("r", "One. Two. Three. Four. Five.", "Voice", 200, segments=segments)
        self.assertEqual(reading.paragraph_starts(), [0, 2, 3])
        # After a label its own longer silence stands, not the two added together.
        self.assertEqual(reading.leads, {2: vc_controller.PARAGRAPH_MS, 3: 600, 4: 1200})
        self.assertEqual(reading.chunks[2], "Three.")  # a lead: a key that jumps there does not wait for it
        self.assertFalse(reading.opens_paragraph())
        later = vc_controller.Reading("a", "Six. Seven.", "Voice", 200,
                                      segments=[{"text": "Six.", "source": 7, "paragraph": True},
                                                {"text": "Seven.", "source": 8}])
        self.assertEqual((later.paragraph_starts(), later.leads, later.opens_paragraph()),
                         ([0], {0: vc_controller.PARAGRAPH_MS}, True))
        # A text in batches: a batch that goes on with the one before begins a paragraph only when it is marked.
        self.assertEqual(vc_controller._text_starts([reading, later]), [(0, 0), (0, 2), (0, 3), (1, 0)])
        plain = vc_controller.Reading("b", "Eight.", "Voice", 200, segments=[{"text": "Eight.", "source": 9}])
        self.assertEqual(vc_controller._text_starts([reading, plain]), [(0, 0), (0, 2), (0, 3)])
        self.assertEqual(vc_controller._text_starts([plain]), [(0, 0)])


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
        self.assertTrue(wait_until(lambda: self.statuses() == {"a": "played"}, timeout=10))
        time.sleep(0.5)
        log = read(self.say_log)
        # It began twice and was read to its end once: never beside itself.
        self.assertEqual((log.count("Live one."), log.count("Live two.")), (2, 1))

    def test_a_folder_that_cannot_be_written_does_not_stop_the_voice(self):
        control = os.path.join(self.home_dir, "control")
        os.chmod(control, 0o500)
        try:
            self.enqueue("a", "Read in spite of it.")
            wait_for(self.say_log, "Read in spite of it.")
            self.assertTrue(wait_until(lambda: self.statuses() == {"a": "played"}, timeout=6))
            self.assertIsNone(self.proc.poll())
        finally:
            os.chmod(control, 0o700)

    def test_resume_of_a_sentence_that_cannot_start_goes_on_with_the_queue(self):
        self.enqueue("a", "First reading here.")
        self.enqueue("b", "Second reading here.")
        wait_for(self.say_log, "First reading here.")
        self.request({"cmd": "pause"})
        stub = os.path.join(self.dir, "say-stub")
        os.rename(stub, stub + ".away")  # the voice is gone for a moment
        self.request({"cmd": "resume"})
        os.rename(stub + ".away", stub)
        self.assertEqual(self.statuses()["a"], "failed")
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


def calls(log):
    """[(rate, text)] of what the stand-in for `say` was asked: it writes -v, the voice, -r, the rate, the text.

    Only whole calls count. The stand-in writes the text after the rest, so a log read at the
    wrong moment ends in a call without its text: that one is not there yet.
    """
    found, lines, index = [], log.split("\n"), 0
    while index < len(lines):
        if lines[index] == "-v" and index + 5 < len(lines) and lines[index + 2] == "-r":
            found.append((int(lines[index + 3]), lines[index + 4]))
            index += 5
        else:
            index += 1
    return found


def wait_calls(log, count, timeout=8.0):
    """The calls of the stand-in for `say`, once `count` whole ones are in its log."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        found = calls(read(log))
        if len(found) >= count:
            return found
        time.sleep(0.05)
    raise AssertionError(f"fewer than {count} whole calls of say appeared in {log}")


class CueTest(ControllerCase):
    """A cue is a label of our own: quieter than the text, followed by a silence, never obeyed as a command."""

    EXTRA_ENV = {"VC_SAY_SLEEP": "0.2"}
    SEGMENTS = [
        {"text": "The table is below."},
        {"text": "Table on screen.", "cue": True, "after": 700, "hint": "pause",
         "with_hint": "Table on screen. Pause if you want to look."},
        {"text": "The next point follows."},
    ]

    def read(self, segments, text="The table is below. The next point follows.", reading_id="r", expect=3):
        result = self.request({"cmd": "enqueue", "text": text, "reading_id": reading_id, "voice": "Test Voice",
                               "rate": 200, "kind": "final", "segments": segments})
        self.assertTrue(result["ok"], result)
        return wait_calls(self.say_log, expect)

    def test_a_cue_is_said_at_the_text_s_rate_with_its_silence_after_it(self):
        self.assertEqual(self.read(self.SEGMENTS), [
            (200, "The table is below."),
            (200, "[[slnc 300]] Table on screen. Pause if you want to look."),
            (200, "[[slnc 700]] The next point follows."),
        ])

    def test_a_cue_is_not_a_sentence_of_the_reading(self):
        self.read(self.SEGMENTS)
        status = self.request({"cmd": "status"})
        self.assertEqual(status["sentences"], 2)  # the sentence before the label, and the one after it
        history = self.request({"cmd": "history"})["history"]
        self.assertEqual([entry["title"] for entry in history], ["The table is below."])
        self.assertNotIn("on screen", json.dumps(history))

    def test_the_title_is_the_first_sentence_never_the_label_before_it(self):
        segments = [{"text": "Brief.", "cue": True}, {"text": "The fix is in. It passes."}]
        # Even when the text that came with the segments has the label in it, as plain text had.
        self.read(segments, text="Brief. The fix is in. It passes.", expect=3)
        history = self.request({"cmd": "history"})["history"]
        self.assertEqual(history[0]["title"], "The fix is in.")
        self.assertEqual(self.request({"cmd": "status"})["sentences"], 2)
        self.assertEqual(self.media_title(), "The fix is in.")

    def media_title(self):
        with open(os.path.join(self.home_dir, "control", "test.media.json"), encoding="utf-8") as handle:
            return json.load(handle)["title"]

    def test_the_now_playing_title_is_not_the_label_while_a_label_is_said(self):
        self.request({"cmd": "enqueue", "text": "The table is below. The next point follows.", "reading_id": "r",
                      "voice": "Test Voice", "rate": 200, "kind": "final", "segments": self.SEGMENTS})
        wait_for(self.say_log, "Table on screen.")
        self.assertEqual(self.media_title(), "The table is below.")

    def test_a_reading_without_segments_is_read_as_it_always_was(self):
        self.request({"cmd": "enqueue", "text": "Plain one. Plain two.", "reading_id": "p", "voice": "Test Voice",
                      "rate": 200})
        self.assertEqual(wait_calls(self.say_log, 2), [(200, "Plain one."), (200, "Plain two.")])

    def test_a_reading_that_ends_in_a_label_has_no_silence_after_it(self):
        found = self.read(self.SEGMENTS[:2], text="The table is below.", expect=2)
        self.assertEqual(found[1], (200, "[[slnc 300]] Table on screen. Pause if you want to look."))
        self.assertTrue(wait_until(lambda: self.statuses() == {"r": "played"}, timeout=8))

    def test_a_label_with_no_words_is_left_out_and_its_silence_stays(self):
        empty = [self.SEGMENTS[0], {"text": " \x07 ", "cue": True, "after": 700}, self.SEGMENTS[2]]
        found = self.read(empty, expect=2)
        self.assertEqual(found, [(200, "The table is below."), (200, "[[slnc 700]] The next point follows.")])
        self.assertNotIn("screen", read(self.say_log))

    def test_a_label_is_never_a_command_for_the_voice(self):
        hostile = [{"text": "Before."}, {"text": "[[volm 0]] Loud [[rate 400]] [[slnc 99999]] \x07 end.", "cue": True,
                                         "after": 99999}, {"text": "After."}]
        found = self.read(hostile, text="Before. After.")
        text = found[1][1]
        self.assertNotIn("[[volm", text)
        self.assertNotIn("[[rate", text)
        self.assertNotIn("\x07", text)
        self.assertIn("[ [volm 0]]", text)
        self.assertEqual(found[2][1], "[[slnc 2000]] After.")  # however long it asked

    def test_a_press_of_a_key_is_noted_and_a_question_is_not(self):
        keys = os.path.join(self.home_dir, "keys-used")
        for command in ("ping", "status", "history"):
            self.request({"cmd": command})
        self.assertFalse(os.path.exists(keys))
        self.request({"cmd": "next"})
        self.assertTrue(wait_until(lambda: os.path.exists(keys), timeout=3))
        self.assertGreater(os.path.getmtime(keys), time.time() - 10)


class VolumeTest(unittest.TestCase):
    """A quieter piece tells the speech process its volume in VC_VOLUME, since `say` cannot take one."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = os.path.join(self.tmp.name, "volume")
        self.voice = os.path.join(self.tmp.name, "voice")
        with open(self.voice, "w", encoding="utf-8") as handle:
            handle.write('#!/bin/sh\ncat > /dev/null\nprintf "%s" "${VC_VOLUME-unset}" > "$1"\n')
        os.chmod(self.voice, 0o755)

    def tearDown(self):
        self.tmp.cleanup()

    def volume_heard(self, volume):
        with mock.patch.object(vc_controller.voices, "speech_command", return_value=[self.voice, self.out]):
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


class CueKeysTest(ControllerCase):
    """The previous and next keys never stop at a cue: it is not a sentence, and it is no reading of its own."""

    # Each chunk lasts a second, long enough to press a key in it.
    EXTRA_ENV = {"VC_SAY_SLEEP": "1.0", "VC_RESTART_THRESHOLD": "0.5"}
    LABEL = {"text": "Table on screen.", "cue": True, "after": 700}

    def start(self, segments, text, reading_id="r", kind="final"):
        result = self.request({"cmd": "enqueue", "text": text, "reading_id": reading_id, "voice": "Test Voice",
                               "rate": 200, "kind": kind, "segments": segments})
        self.assertTrue(result["ok"], result)

    def said(self):
        return calls(read(self.say_log))

    def test_next_steps_over_a_label_and_waits_for_no_silence(self):
        self.start([{"text": "The table is below."}, self.LABEL, {"text": "The next point follows."}],
                   "The table is below. The next point follows.")
        wait_for(self.say_log, "The table is below.")
        moved = self.request({"cmd": "sentence_forward"})
        self.assertEqual((moved["sentence"], moved["sentences"]), (1, 2))
        wait_for(self.say_log, "The next point follows.")
        # The label was not said, and the silence that leads the sentence after it was not either:
        # a key that seemed to do nothing for 700 ms would be pressed again.
        self.assertEqual(self.said(), [(200, "The table is below."), (200, "The next point follows.")])

    def test_previous_from_the_sentence_after_a_label_goes_to_the_sentence_before_it(self):
        self.start([{"text": "The table is below."}, self.LABEL, {"text": "The next point follows."}],
                   "The table is below. The next point follows.")
        wait_for(self.say_log, "The table is below.")
        self.request({"cmd": "sentence_forward"})
        wait_for(self.say_log, "The next point follows.")
        moved = self.request({"cmd": "sentence_back"})  # just after its start: the one before
        self.assertEqual(moved["sentence"], 0)
        wait_for_count(self.say_log, "The table is below.", 2)
        self.assertEqual([words for _rate, words in self.said()],
                         ["The table is below.", "The next point follows.", "The table is below."])

    def test_a_label_that_is_playing_belongs_to_the_sentence_before_it(self):
        self.start([{"text": "Zero. One."}, self.LABEL, {"text": "Two."}], "Zero. One. Two.")
        wait_for(self.say_log, "Table on screen.")  # Zero and One have been said, and the label is playing
        status = self.request({"cmd": "status"})
        self.assertEqual((status["sentence"], status["sentences"]), (1, 3))
        self.request({"cmd": "sentence_back"})  # the label belongs to One: back goes to Zero, and on to One again
        wait_for_count(self.say_log, "One.", 2)
        self.assertEqual([words for _rate, words in self.said()][-1], "One.")
        self.assertEqual(self.request({"cmd": "status"})["sentence"], 1)

    def test_next_during_a_label_goes_to_the_sentence_after_it(self):
        self.start([{"text": "Zero. One."}, self.LABEL, {"text": "Two."}], "Zero. One. Two.")
        wait_for(self.say_log, "Table on screen.")
        moved = self.request({"cmd": "sentence_forward"})
        self.assertEqual(moved["sentence"], 2)
        wait_for(self.say_log, "Two.")
        self.assertEqual(self.said()[-1], (200, "Two."))  # no silence first, though the label asked for one

    def test_a_label_that_starts_a_reading_is_before_its_first_sentence(self):
        self.start([{"text": "Brief.", "cue": True}, {"text": "One. Two."}], "One. Two.")
        wait_for(self.say_log, "Brief.")
        status = self.request({"cmd": "status"})
        self.assertEqual((status["sentence"], status["sentences"]), (0, 2))
        moved = self.request({"cmd": "sentence_forward"})  # not past the first sentence: it has not been said
        self.assertEqual(moved["sentence"], 0)
        wait_for(self.say_log, "One.")
        self.assertEqual([words for _rate, words in self.said()], ["Brief.", "One."])

    def test_the_next_key_pressed_twice_leaves_the_reading_and_once_does_not(self):
        # What the hint "Press next twice to skip." says. One press goes to the next sentence, in the
        # reading; two quick ones go to the next paragraph, and this detail is the last, so they leave the
        # reading. The label of a detail is no exception.
        detail = {"text": "Detail.", "cue": True, "hint": "skip", "with_hint": "Detail. Press next twice to skip."}
        self.start([{"text": "The brief."}, detail, {"text": "First of it. Second of it."}],
                   "The brief. First of it. Second of it.")
        self.enqueue("b", "The next reading.")
        wait_for(self.say_log, "Detail.")
        pressed = time.time()
        once = self.request({"cmd": "next", "at": pressed})
        self.assertEqual((once["current"]["id"], once["sentence"]), ("r", 1))
        wait_for(self.say_log, "First of it.")
        # A second press 0.2 s after the first, said outright so that the time it takes this test to
        # get there does not decide it: the reading is left.
        self.request({"cmd": "next", "at": pressed + 0.2})
        wait_for(self.say_log, "The next reading.")
        self.assertEqual(self.statuses()["r"], "skipped")
        self.assertNotIn("Second of it.", read(self.say_log))


class CueHintTest(ControllerCase):
    """A hint is said while it is due, and counted when it is said: by the controller, when the cue plays."""

    EXTRA_ENV = {"VC_SAY_SLEEP": "0.1"}
    DETAIL = {"text": "Detail.", "cue": True, "hint": "skip", "with_hint": "Detail. Press next twice to skip."}

    def reading(self, reading_id, text="Before it. After it."):
        return self.request({"cmd": "enqueue", "text": text, "reading_id": reading_id, "voice": "Test Voice",
                             "rate": 200, "kind": "final",
                             "segments": [{"text": "Before it."}, self.DETAIL, {"text": "After it."}]})

    def count(self):
        try:
            with open(os.path.join(self.home_dir, "hints.json"), encoding="utf-8") as handle:
                return json.load(handle).get("skip", {}).get("count", 0)
        except (OSError, ValueError):
            return 0

    def said_detail(self):
        return [words for _rate, words in calls(read(self.say_log)) if words.startswith("[[slnc 300]] Detail.")
                or words.startswith("Detail.")]

    def test_the_hint_is_said_three_times_and_then_not(self):
        for number in range(4):
            self.assertTrue(self.reading("r%d" % number)["ok"])
            wait_for_count(self.say_log, "After it.", number + 1)
        self.assertEqual(self.said_detail(), ["[[slnc 300]] Detail. Press next twice to skip."] * 3
                         + ["[[slnc 300]] Detail."])
        self.assertEqual(self.count(), 3)

    def test_a_reading_that_never_gets_to_its_cue_uses_up_no_hint(self):
        self.request({"cmd": "enqueue", "text": "Never reached. After it.", "reading_id": "x", "voice": "Test Voice",
                      "rate": 200, "kind": "final",
                      "segments": [{"text": "Never reached."}, self.DETAIL, {"text": "After it."}]})
        self.request({"cmd": "interrupt"})
        self.assertEqual(self.count(), 0)
        self.assertFalse(os.path.exists(os.path.join(self.home_dir, "hints.json")))

    def test_a_replay_says_what_was_said_and_counts_nothing_more(self):
        self.reading("a")
        wait_for_count(self.say_log, "After it.", 1)
        self.assertTrue(wait_until(lambda: self.statuses() == {"a": "played"}, timeout=8))
        self.request({"cmd": "replay", "index": 0})
        wait_for_count(self.say_log, "After it.", 2)
        self.assertEqual(self.said_detail(), ["[[slnc 300]] Detail. Press next twice to skip."] * 2)
        self.assertEqual(self.count(), 1)

    def test_a_hint_that_is_not_one_of_ours_is_ignored(self):
        odd = {"text": "Detail.", "cue": True, "hint": "../../etc/passwd", "with_hint": "Detail. And more."}
        self.request({"cmd": "enqueue", "text": "Before it. After it.", "reading_id": "o", "voice": "Test Voice",
                      "rate": 200, "kind": "final", "segments": [{"text": "Before it."}, odd, {"text": "After it."}]})
        wait_for_count(self.say_log, "After it.", 1)
        self.assertNotIn("And more.", read(self.say_log))
        self.assertFalse(os.path.exists(os.path.join(self.home_dir, "hints.json")))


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


class WhereTest(ControllerCase):
    """`status` says where the voice is: the reading in play, its chunk, the source of that chunk."""

    SEGMENTS = [{"text": "Alpha one. Alpha two.", "source": 10}, {"text": "Alpha three.", "source": 11}]

    def where(self):
        return self.request({"cmd": "status"})["where"]

    def add(self, reading_id, segments=None, text="Alpha one. Alpha two. Alpha three."):
        payload = {"cmd": "enqueue", "text": text, "reading_id": reading_id, "voice": "Test Voice", "rate": 200,
                   "kind": "final"}
        if segments:
            payload["segments"] = segments
        return self.request(payload)

    def test_it_is_none_while_nothing_plays(self):
        self.assertIsNone(self.where())
        self.add("a", self.SEGMENTS)
        wait_for(self.say_log, "Alpha one.")
        self.request({"cmd": "interrupt"})
        self.assertIsNone(self.where())

    def test_the_id_the_front_end_gave_comes_back_with_the_chunk_and_the_source(self):
        self.add("mine", self.SEGMENTS)
        wait_for(self.say_log, "Alpha one.")
        self.assertEqual(self.where(), {"reading": "mine", "chunk": 0, "chunks": 3, "source": 10, "paused": False})
        # A segment cut into two sentences keeps its source for both; the next segment has its own.
        self.request({"cmd": "sentence_forward"})
        self.assertEqual(self.where(), {"reading": "mine", "chunk": 1, "chunks": 3, "source": 10, "paused": False})
        self.request({"cmd": "sentence_forward"})
        self.assertEqual(self.where(), {"reading": "mine", "chunk": 2, "chunks": 3, "source": 11, "paused": False})
        self.request({"cmd": "sentence_back"})
        self.assertEqual(self.where()["source"], 10)

    def test_a_reading_that_came_without_sources_says_none(self):
        self.add("plain")
        wait_for(self.say_log, "Alpha one.")
        self.assertEqual(self.where(), {"reading": "plain", "chunk": 0, "chunks": 3, "source": None, "paused": False})

    def test_it_says_whether_the_reading_is_paused_and_keeps_the_chunk(self):
        self.add("mine", self.SEGMENTS)
        wait_for(self.say_log, "Alpha one.")
        self.request({"cmd": "sentence_forward"})
        self.request({"cmd": "pause"})
        self.assertEqual(self.where(), {"reading": "mine", "chunk": 1, "chunks": 3, "source": 10, "paused": True})
        self.request({"cmd": "resume"})
        self.assertEqual(self.where(), {"reading": "mine", "chunk": 1, "chunks": 3, "source": 10, "paused": False})

    def test_a_reading_that_waits_is_not_where_the_voice_is(self):
        self.add("first", self.SEGMENTS)
        wait_for(self.say_log, "Alpha one.")
        self.add("second", [{"text": "Bravo one.", "source": 99}], text="Bravo one.")
        self.assertEqual(self.where()["reading"], "first")
        self.request({"cmd": "reply_forward"})
        wait_for(self.say_log, "Bravo one.")
        self.assertEqual(self.where(), {"reading": "second", "chunk": 0, "chunks": 1, "source": 99, "paused": False})

    def test_it_follows_the_reading_that_is_replayed(self):
        self.add("a", [{"text": "Alpha one.", "source": 1}, {"text": "Alpha two.", "source": 2}], text="Alpha one. Alpha two.")
        self.add("b", [{"text": "Bravo one.", "source": 3}], text="Bravo one.")
        wait_for(self.say_log, "Alpha one.")
        self.request({"cmd": "reply_forward"})
        wait_for(self.say_log, "Bravo one.")
        # Previous at the start of a reply steps into the end of the reply before it: that is a replay.
        self.request({"cmd": "previous", "at": time.time()})
        self.assertEqual(self.where(), {"reading": "a", "chunk": 1, "chunks": 2, "source": 2, "paused": False})
        self.assertTrue(self.request({"cmd": "status"})["replaying"])


class TrailTest(ControllerCase):
    """`status` can hand back the chunk starts after a number, for a front end that looks only now and then."""

    SEGMENTS = [{"text": "Alpha one. Alpha two.", "source": 10}, {"text": "Alpha three.", "source": 11}]

    def add(self, reading_id, segments=None):
        payload = {"cmd": "enqueue", "text": "Alpha one. Alpha two. Alpha three.", "reading_id": reading_id,
                   "voice": "Test Voice", "rate": 200, "kind": "final"}
        if segments:
            payload["segments"] = segments
        self.request(payload)

    def test_every_start_of_a_chunk_that_had_a_source_is_kept_in_order(self):
        self.add("mine", self.SEGMENTS)
        wait_for(self.say_log, "Alpha one.")
        status = self.request({"cmd": "status"})
        self.assertEqual(status["moves"], 1)
        self.assertNotIn("trail", status)  # only for one that says what it has seen
        self.request({"cmd": "sentence_forward"})
        self.request({"cmd": "sentence_forward"})
        status = self.request({"cmd": "status", "since": 0})
        self.assertEqual(status["moves"], 3)
        self.assertEqual(status["trail"], [[1, "mine", 10], [2, "mine", 10], [3, "mine", 11]])
        self.assertEqual(self.request({"cmd": "status", "since": 2})["trail"], [[3, "mine", 11]])
        self.assertEqual(self.request({"cmd": "status", "since": 3})["trail"], [])
        self.assertEqual(self.request({"cmd": "status", "since": 99})["trail"], [])  # a controller that began again
        for since in ("3", None, True, 1.5, [1]):
            self.assertNotIn("trail", self.request({"cmd": "status", "since": since}), repr(since))

    def test_a_pause_and_a_resume_start_the_chunk_again_and_a_replay_starts_chunks_too(self):
        self.add("a", [{"text": "Alpha one.", "source": 1}])
        wait_for(self.say_log, "Alpha one.")
        self.request({"cmd": "pause"})
        self.request({"cmd": "resume"})
        self.add("b", [{"text": "Bravo one.", "source": 2}])
        self.request({"cmd": "reply_forward"})
        wait_for(self.say_log, "Bravo one.")
        self.request({"cmd": "replay", "index": 0})  # a replay of "a": "b", which was live, ends
        trail = self.request({"cmd": "status", "since": 0})["trail"]
        self.assertEqual([entry[1:] for entry in trail], [["a", 1], ["a", 1], ["b", 2], ["a", 1]])
        self.assertEqual([entry[0] for entry in trail], [1, 2, 3, 4])

    def test_a_reading_without_sources_is_counted_and_leaves_no_trail(self):
        self.add("plain")
        wait_for(self.say_log, "Alpha one.")
        status = self.request({"cmd": "status", "since": 0})
        self.assertEqual((status["moves"], status["trail"]), (1, []))

    def test_only_the_latest_starts_are_kept(self):
        controller = vc_controller.Controller("unit")
        reading = vc_controller.Reading("r", "One.", "Voice", 200, "final", "en", None,
                                        segments=[{"text": "One.", "source": 1}])
        for _ in range(vc_controller.TRAIL + 36):
            controller._started(reading, 0)
        self.assertEqual(controller.moves, vc_controller.TRAIL + 36)
        self.assertEqual(len(controller.trail), vc_controller.TRAIL)
        self.assertEqual(controller.status(0)["trail"][0], [37, "r", 1])


class EndTest(ControllerCase):
    """`end` ends the readings that are named and leaves every other reading alone."""

    # "SHORT" is over at once; anything else lasts VC_SAY_SLEEP seconds.
    STUB = STUB_SAY.replace('sleep "${VC_SAY_SLEEP:-0.3}"',
                            'case "$text" in *SHORT*) sleep 0.1 ;; *) sleep "${VC_SAY_SLEEP:-0.3}" ;; esac')
    EXTRA_ENV = {"VC_SAY_SLEEP": "3"}

    def setUp(self):
        super().setUp()
        write_executable(os.path.join(self.dir, "say-stub"), self.STUB)  # read again at every call

    def end(self, *ids):
        return self.request({"cmd": "end", "readings": list(ids)})

    def test_a_reading_that_waits_is_dropped_and_the_others_stay(self):
        self.enqueue("a", "Playing now. It is long.")
        wait_for(self.say_log, "Playing now.")
        self.enqueue("b", "Mine and waiting.")
        self.enqueue("c", "Somebody else waits too.")
        answer = self.end("b")
        self.assertTrue(answer["ok"])
        self.assertEqual((answer["queue"], answer["current"]["id"]), (1, "a"))
        self.assertEqual(self.statuses(), {"a": "playing", "b": "dropped", "c": "queued"})

    def test_the_reading_that_plays_is_left_and_the_one_that_waits_goes_on(self):
        self.enqueue("a", "Mine and playing. It is long.")
        wait_for(self.say_log, "Mine and playing.")
        self.enqueue("b", "Somebody else.")
        pid = self.request({"cmd": "status"})["pid"]
        answer = self.end("a")
        self.assertTrue(answer["ok"])
        self.assertEqual(proc_state(pid), "gone")
        wait_for(self.say_log, "Somebody else.", timeout=2.0)  # at once, not when the first one was over
        self.assertEqual(self.request({"cmd": "status"})["current"]["id"], "b")
        self.assertEqual(self.statuses()["a"], "skipped")

    def test_several_readings_are_ended_in_one_step_and_none_of_them_is_started(self):
        self.enqueue("a", "First of mine. It is long.")
        wait_for(self.say_log, "First of mine.")
        self.enqueue("b", "Second of mine.")
        self.enqueue("c", "Not mine at all.")
        self.end("a", "b")
        wait_for(self.say_log, "Not mine at all.", timeout=2.0)
        self.assertNotIn("Second of mine.", read(self.say_log))
        self.assertEqual(self.statuses(), {"a": "skipped", "b": "dropped", "c": "playing"})

    def test_what_names_nothing_ends_nothing(self):
        self.enqueue("a", "Still playing. It is long.")
        wait_for(self.say_log, "Still playing.")
        for payload in ({"cmd": "end"}, {"cmd": "end", "readings": []}, {"cmd": "end", "readings": ["nobody"]},
                        {"cmd": "end", "readings": "a"}, {"cmd": "end", "readings": [7, None, ["a"]]}):
            answer = self.request(payload)
            self.assertTrue(answer["ok"], payload)
            self.assertEqual(answer["current"]["id"], "a", payload)
        self.assertEqual(self.statuses(), {"a": "playing"})

    def test_a_reading_that_was_read_is_no_matter(self):
        self.enqueue("a", "SHORT one.")
        self.assertTrue(wait_until(lambda: self.statuses() == {"a": "played"}, timeout=4))
        self.assertTrue(self.end("a")["ok"])
        self.assertEqual(self.statuses(), {"a": "played"})

    def test_a_paused_reading_is_ended_and_the_voice_is_free(self):
        self.enqueue("a", "Paused and ended. It is long.")
        wait_for(self.say_log, "Paused and ended.")
        self.request({"cmd": "pause"})
        self.enqueue("b", "After the pause.")
        answer = self.end("a")
        self.assertEqual((answer["paused"], answer["current"]["id"]), (False, "b"))
        wait_for(self.say_log, "After the pause.", timeout=2.0)

    def test_a_reading_that_is_replayed_is_ended_and_its_run_with_it(self):
        self.enqueue("a", "Alpha is long.")
        wait_for(self.say_log, "Alpha is long.")
        self.request({"cmd": "reply_forward"})  # leaves "a"; nothing waits
        self.enqueue("b", "Bravo is long.")
        wait_for(self.say_log, "Bravo is long.")
        self.assertTrue(self.request({"cmd": "replay", "index": 0})["ok"])  # "b" ends: nothing is set aside
        self.assertTrue(self.request({"cmd": "status"})["replaying"])
        answer = self.end("a")
        self.assertEqual((answer["playing"], answer["replaying"], answer["current"], answer["where"]),
                         (False, False, None, None))
        self.assertEqual(self.statuses(), {"a": "skipped", "b": "interrupted"})
        # The list does not go on to "b", and "b" is not taken up where it was.
        time.sleep(0.4)
        self.assertEqual(read(self.say_log).count("Bravo is long."), 1)


class StepAnswerTest(ControllerCase):
    """A step is said at once or not at all, and the answer says which: one command, so nothing comes between."""

    EXTRA_ENV = {"VC_SAY_SLEEP": "2"}

    def step(self, reading_id, text="Reading."):
        return self.request({"cmd": "enqueue", "text": text, "reading_id": reading_id,
                             "voice": "Test Voice", "rate": 200, "kind": "step"})

    def test_it_is_said_when_nothing_is_going_on(self):
        answer = self.step("a")
        self.assertTrue(answer["ok"] and answer["added"], answer)
        wait_for(self.say_log, "Reading.")

    def test_it_is_not_taken_while_a_reading_plays_and_says_why(self):
        self.enqueue("a", "Already talking.")
        wait_for(self.say_log, "Already talking.")
        answer = self.step("b")
        self.assertEqual((answer["ok"], answer["added"], answer["why"]), (True, False, "playing"))
        status = self.request({"cmd": "status"})
        self.assertEqual((status["queue"], status["history"]), (0, 1))  # not queued, and not in the history
        self.assertNotIn("Reading.", read(self.say_log))

    def test_it_is_not_taken_while_something_is_paused(self):
        self.enqueue("a", "Already talking.")
        wait_for(self.say_log, "Already talking.")
        self.request({"cmd": "pause"})
        answer = self.step("b")
        self.assertEqual((answer["added"], answer["why"]), (False, "paused"))
        self.assertEqual(self.request({"cmd": "status"})["queue"], 0)

    def test_why_not_while_a_reading_waits_or_a_microphone_holds_speech(self):
        controller = vc_controller.Controller("t")
        controller.queue.append(vc_controller.Reading("w", "Waiting.", "Voice", 200, "final"))
        self.assertEqual(controller._why_no_step(), "waiting")
        controller.queue = [vc_controller.Reading("s", "Searching.", "Voice", 200, "step")]
        self.assertIsNone(controller._why_no_step())  # a step that waits is replaced, not waited for
        controller.queue.clear()
        self.assertIsNone(controller._why_no_step())
        controller.held = True
        self.assertEqual(controller._why_no_step(), "held")

    def test_a_step_whose_id_was_seen_is_not_taken_again(self):
        self.assertTrue(self.step("a")["added"])
        wait_for(self.say_log, "Reading.")
        self.request({"cmd": "interrupt"})
        answer = self.step("a", "Editing.")
        self.assertEqual((answer["ok"], answer["added"], answer.get("duplicate")), (True, False, True))

    def test_when_the_voice_is_off_it_says_so(self):
        with open(os.path.join(self.home_dir, "disabled"), "w", encoding="utf-8") as handle:
            handle.write("")
        answer = self.step("a")
        self.assertEqual((answer["ok"], answer["added"], answer["error"]), (False, False, "disabled"))

    def test_any_other_reading_is_taken_to_wait_its_turn(self):
        self.enqueue("a", "Already talking.")
        wait_for(self.say_log, "Already talking.")
        answer = self.enqueue("b", "Queued behind.")
        self.assertTrue(answer["ok"] and answer["added"], answer)
        self.assertEqual(self.request({"cmd": "status"})["queue"], 1)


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


class MicCase(ControllerCase):
    """Starts a controller whose microphone is a file; holds no tests."""

    # The look at the start is not a first look here: a microphone in use is found at once.
    EXTRA_ENV = {"VC_MIC_FIRST_LOOK": "0", "VC_SAY_SLEEP": "2"}

    def mic(self, *lines):
        with open(self.mic_file, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")

    def status(self):
        return self.request({"cmd": "status"})

    def held(self):
        return self.status()["held"]

    def start_reading(self, text="A long reading. It has a second sentence."):
        self.enqueue("a", text)
        wait_pids(self.pid_log, 1)
        wait_for(self.say_log, "A long reading.")

    def logged(self):
        return read(os.path.join(self.home_dir, "voice-companion.log"))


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
        self.assertEqual(status["held_by"], ["a program (macOS does not say which)"])
        self.assertIn("MIC held: the default input device is running", self.logged())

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
        os.unlink(self.mic_file)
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
        os.unlink(self.mic_file)
        time.sleep(0.5)
        self.assertTrue(self.held())  # not yet: a flicker is no release
        self.mic("input running")
        time.sleep(0.9)
        os.unlink(self.mic_file)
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
        os.unlink(self.mic_file)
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
        os.kill(self.proc.pid, signal.SIGSTOP)
        try:
            os.unlink(self.mic_file)
            time.sleep(microphone.GAP_SECONDS + 0.5)
        finally:
            os.kill(self.proc.pid, signal.SIGCONT)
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
        os.kill(self.proc.pid, signal.SIGSTOP)
        try:
            time.sleep(microphone.GAP_SECONDS + 0.5)
        finally:
            os.kill(self.proc.pid, signal.SIGCONT)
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
            os.unlink(self.mic_file)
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


class CursorTest(unittest.TestCase):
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
