#!/usr/bin/env python3
"""One voice at a time: at most one controller on the machine has a reading sounding.

Here: what waits while another controller has the voice, pausing, the listener, the beat, the lock
and saying at once. The other parts are test_one_voice_taking and _reads_on; the harness, and how
nothing here makes a sound, is in voices_support.py.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from voices_support import CLI, VOICE, VoicesCase, wait_until  # noqa: E402
import support  # noqa: E402
from voice_companion import say  # noqa: E402
from voice_companion import sounding  # noqa: E402
from voice_companion import state  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the
# controllers and the `vc` command.
REACHES = ["voice_companion/controller.py", "voice_companion/cli.py"]


class WaitingTest(VoicesCase):
    """What comes by itself while another controller has the voice waits, and is said when the voice is free."""

    def test_a_ping_waits_for_the_reading_of_another_controller_and_is_said_when_it_ends(self):
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        self.assertEqual(self.status("one")["voice"], "here")
        answer = self.add("two", "g", "Alpha replied: done.", "ping")
        self.assertEqual((answer["added"], answer.get("voice")), (True, "elsewhere"))
        status = self.status("two")
        self.assertEqual((status["playing"], status["queue"], status["voice"]), (False, 1, "elsewhere"))
        time.sleep(0.5)  # it asks again and again, and the voice is still not free
        self.assertEqual(self.said(), ["The app reads this."])
        self.assertEqual(self.holder(), "one")
        self.quiet()
        self.assertEqual(self.said(), ["The app reads this.", "It goes on.", "Alpha replied: done."])
        self.assertIsNone(self.holder())

    def test_a_reply_an_update_and_a_prompt_line_wait_too_and_keep_their_order(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        for reading_id, kind in (("u", "update"), ("g", "ping"), ("p", "prompt")):
            answer = self.add("two", reading_id, "Then the %s." % kind, kind)
            self.assertEqual((answer["added"], answer.get("voice")), (True, "elsewhere"), kind)
        self.assertEqual(self.status("two")["queue"], 3)
        self.quiet()
        # What waited is said by the rules of its own controller: the prompt line, the ping, the update.
        self.assertEqual(self.said(), ["The app reads this.", "Then the prompt.", "Then the ping.", "Then the update."])

    def test_the_voice_stays_with_a_controller_from_its_first_reading_to_the_last_that_waits_there(self):
        self.add("one", "a", "First of one.")
        self.wait_said("First of one.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.add("one", "b", "Second of one.")
        self.add("one", "c", "Third of one.")
        self.quiet()
        self.assertEqual(self.said(), ["First of one.", "Second of one.", "Third of one.", "Alpha replied: done."])

    def test_a_step_is_not_said_while_another_controller_has_the_voice_and_says_why(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        answer = self.add("two", "s", "Running the tests.", "step")
        self.assertEqual((answer["added"], answer.get("why")), (False, "elsewhere"))
        status = self.status("two")
        self.assertEqual((status["queue"], status["voice"]), (0, None))  # nothing waits: said at once or never
        self.quiet()
        self.assertEqual(self.said(), ["The app reads this."])

    def test_the_heartbeat_keeps_quiet_while_another_controller_has_the_voice(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        self.request("two", {"cmd": "heartbeat", "on": True, "after": 0.3, "voice": VOICE, "rate": 200})
        time.sleep(1.2)
        self.assertEqual(self.said(), ["The app reads this."])
        self.request("one", {"cmd": "interrupt"})
        self.assertTrue(wait_until(lambda: self.said()[-1:] == ["Still working."], 6), self.said())

    def test_what_waits_when_the_voice_is_switched_off_is_dropped(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        self.add("two", "f", "A reply that waits.")
        with open(os.path.join(self.home, "disabled"), "w", encoding="utf-8"):
            pass  # the switch went off by another hand: nothing is read from now on
        self.assertTrue(wait_until(lambda: self.status("two")["queue"] == 0, 5))
        self.assertEqual(self.statuses("two"), {"f": "dropped"})
        support.unlink(os.path.join(self.home, "disabled"))
        self.quiet()
        self.assertEqual(self.said(), ["The app reads this."])  # and it is not said when the voice is on again


class PauseTest(VoicesCase):
    """A pause frees the voice; Play on the paused reading takes it back."""

    def paused_with_a_ping_speaking(self):
        """Controller one is paused in its reading, and the ping that waited in two is being said."""
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Alpha replied: done. And more.", "ping")
        self.assertTrue(self.request("one", {"cmd": "pause"})["paused"])
        self.wait_said("The app reads this.", "Alpha replied: done.")

    def test_a_pause_frees_the_voice_and_what_waited_elsewhere_speaks(self):
        self.paused_with_a_ping_speaking()
        one, two = self.status("one"), self.status("two")
        self.assertEqual((one["paused"], one["voice"]), (True, None))
        self.assertEqual((two["playing"], two["voice"]), (True, "here"))
        self.assertEqual(self.holder(), "two")

    def test_play_on_the_paused_reading_takes_the_voice_from_the_controller_that_speaks(self):
        self.paused_with_a_ping_speaking()
        resumed = self.request("one", {"cmd": "resume"})
        self.assertTrue(resumed["playing"])
        # The sentence it was paused in, again; the ping gave way and is not taken up again.
        self.wait_said("The app reads this.", "Alpha replied: done.", "The app reads this.")
        two = self.status("two")
        self.assertEqual((two["playing"], two["paused"], two["queue"]), (False, False, 0))
        self.assertEqual(self.holder(), "one")
        self.quiet()
        self.assertEqual(self.said()[3:], ["It goes on."])

    def test_a_reading_paused_while_another_waits_behind_it_keeps_what_waits_there(self):
        # Paused is paused: what waits in the same controller does not start, and the voice is free for others.
        self.add("one", "a", "First of one.")
        self.wait_said("First of one.")
        self.add("one", "b", "Second of one.")
        self.request("one", {"cmd": "pause"})
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.wait_said("First of one.", "Alpha replied: done.")
        self.assertEqual(self.status("one")["queue"], 1)
        self.quiet(["two"])
        self.assertEqual(self.said(), ["First of one.", "Alpha replied: done."])
        self.request("one", {"cmd": "resume"})
        self.quiet()
        self.assertEqual(self.said()[2:], ["First of one.", "Second of one."])

    def test_two_controllers_that_resume_at_once_end_with_one_voice(self):
        self.add("one", "a", "Reading of one. More of one.")
        self.wait_said("Reading of one.")
        self.request("one", {"cmd": "pause"})
        self.add("two", "b", "Reading of two. More of two.")
        self.wait_said("Reading of one.", "Reading of two.")
        self.request("two", {"cmd": "pause"})
        self.assertEqual(self.sounding(), [])
        go = threading.Barrier(2)

        def resume(session):
            go.wait(timeout=10)
            self.request(session, {"cmd": "resume"}, timeout=20)

        threads = [threading.Thread(target=resume, args=(session,)) for session in self.SESSIONS]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        # The later of the two took the voice from the other one, whose reading gave way: one voice.
        self.assertTrue(wait_until(lambda: len(self.sounding()) == 1, 5), self.sounding())
        time.sleep(0.4)
        winner = self.sounding()
        self.assertEqual(len(winner), 1)
        self.assertEqual(self.holder(), winner[0])
        loser = self.status("two" if winner[0] == "one" else "one")
        self.assertEqual((loser["playing"], loser["voice"]), (False, None))
        self.assertIn(self.said()[2:], (["Reading of one."], ["Reading of two."],
                                        ["Reading of one.", "Reading of two."], ["Reading of two.", "Reading of one."]))


class PausedLastTest(VoicesCase):
    """With nothing sounding, the keys act on the reading that was paused last, in whichever controller it is."""

    def key_session(self):
        return self.python("from voice_companion import sounding", "print(sounding.key_session())").stdout.strip()

    def sentence(self):
        return self.python("from voice_companion import sounding", "print(sounding.now()['sentence'])").stdout.strip()

    def test_play_reaches_a_reading_that_was_paused_before_another_session_spoke(self):
        # One is paused, and the ping that waited in two is said meanwhile: two is the last session from then on.
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.request("one", {"cmd": "pause"})
        self.wait_said("The app reads this.", "Alpha replied: done.")
        self.assertEqual(self.key_session(), "two")  # what sounds is what a key acts on
        self.quiet(["two"])
        self.assertEqual(self.key_session(), "one")  # the paused reading, not the session that spoke last
        self.assertEqual(self.sentence(), "Paused: a reply.")
        self.assertEqual(self.vc("play").stdout.strip(), "Playing.")
        self.wait_said("The app reads this.", "Alpha replied: done.", "The app reads this.")
        self.assertEqual(self.status("one")["voice"], "here")

    def test_a_reply_that_came_behind_the_paused_reading_is_reached_with_it(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.request("one", {"cmd": "pause"})
        self.quiet(["two"])
        self.add("one", "f", "A later reply of one.")  # it waits behind the paused reading
        self.assertEqual(self.vc("play").stdout.strip(), "Playing.")
        self.quiet()
        self.assertEqual(self.said()[2:], ["The app reads this.", "A later reply of one."])

    def test_of_two_paused_readings_the_keys_act_on_the_one_paused_last(self):
        self.add("one", "a", "Reading of one. More of one.")
        self.wait_said("Reading of one.")
        self.request("one", {"cmd": "pause"})
        self.add("two", "b", "Reading of two. More of two.")
        self.wait_said("Reading of one.", "Reading of two.")
        self.request("two", {"cmd": "pause"})
        self.assertEqual(self.key_session(), "two")
        self.request("two", {"cmd": "interrupt"})  # the listener ends that one
        self.assertEqual(self.key_session(), "one")

    def test_a_pinned_session_gets_the_keys_only_when_no_reading_is_paused(self):
        self.python("from voice_companion import state", "state.set_keys_pin('two')")
        self.add("one", "a", "Reading of one. More of one.")
        self.wait_said("Reading of one.")
        self.request("one", {"cmd": "pause"})
        self.assertEqual(self.key_session(), "one")
        self.request("one", {"cmd": "interrupt"})
        self.assertEqual(self.key_session(), "two")


class ListenerTest(VoicesCase):
    """What the listener does takes the voice from another controller; what comes by itself never does."""

    def test_the_switch_that_is_on_already_takes_no_voice(self):
        # `vc on` goes to the session with the voice. Nothing was switched, so what waits there came by itself.
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        self.add("two", "f", "A reply that waits.")
        self.request("two", {"cmd": "on"})
        time.sleep(0.4)
        self.assertEqual(self.sounding(), ["one"])
        self.assertEqual(self.statuses("one"), {"r": "playing"})
        self.assertEqual(self.status("two")["queue"], 1)

    def test_a_key_that_starts_speech_takes_the_voice(self):
        self.add("one", "old", "An old reply.")
        self.quiet()
        self.add("two", "r", "The app reads this. It goes on.")
        self.wait_said("An old reply.", "The app reads this.")
        self.request("one", {"cmd": "previous", "at": time.time()})  # the listener goes back to the reply
        self.wait_said("An old reply.", "The app reads this.", "An old reply.")
        self.assertEqual(self.sounding(), ["one"])
        self.assertEqual(self.statuses("two"), {"r": "interrupted"})

    def test_a_reading_sent_with_take_takes_the_voice_and_one_without_waits(self):
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        waits = self.add("two", "a", "A text that waits.")
        self.assertEqual(waits.get("voice"), "elsewhere")
        time.sleep(0.3)
        self.assertEqual(self.sounding(), ["one"])
        taken = self.add("two", "b", "A text asked for now.", take=True)
        self.assertNotIn("voice", taken)
        # It took the voice, and it goes first: what only waited for the voice there is said after it.
        self.wait_said("The app reads this.", "A text asked for now.")
        self.assertEqual(self.sounding(), ["two"])
        self.assertEqual(self.statuses("one"), {"r": "interrupted"})
        self.quiet()
        self.assertEqual(self.said(), ["The app reads this.", "A text asked for now.", "A text that waits."])

    def test_next_with_nothing_newer_says_where_things_stand_over_no_other_voice(self):
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        answer = self.request("two", {"cmd": "next", "at": time.time()})
        self.assertEqual(answer.get("standing"), "Nothing is running.")
        self.wait_said("The app reads this.", "Nothing is running.")
        self.assertEqual(self.sounding(), ["two"])

    def test_on_said_while_the_line_of_the_switch_is_still_heard_leaves_the_voice_on(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        self.request("one", {"cmd": "off"})
        self.wait_said("The app reads this.", "VC off.")
        self.request("one", {"cmd": "on"})  # the listener's last word, before the line has ended
        self.let_go()
        self.wait_said("The app reads this.", "VC off.", "VC on.")
        time.sleep(0.5)
        self.assertFalse(os.path.exists(os.path.join(self.home, "disabled")))

    def test_the_switch_is_heard_once_and_ends_every_reading(self):
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        done = subprocess.run([sys.executable, CLI, "off"], env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "Voice Companion is off."), done.stderr)
        self.wait_said("The app reads this.", "VC off.")
        self.let_go()
        self.assertTrue(wait_until(lambda: os.path.exists(os.path.join(self.home, "disabled")), 10))
        time.sleep(0.5)
        self.assertEqual(self.said(), ["The app reads this.", "VC off."])  # once, and the ping is gone
        self.assertEqual([self.status(session)["queue"] for session in self.SESSIONS], [0, 0])


class BeatTest(VoicesCase):
    """What waited starts a beat after the voice is free, and what the listener does in that beat lets nothing in."""

    EXTRA_ENV = {"VC_VOICE_BEAT": "1.0"}  # long enough to act in

    def test_what_waited_starts_a_beat_after_the_voice_is_free(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.request("one", {"cmd": "interrupt"})
        freed = time.time()
        time.sleep(0.5)
        self.assertEqual(self.said(), ["The app reads this."])  # the beat between two voices
        self.assertEqual(self.status("two")["voice"], "elsewhere")  # it still waits
        self.wait_said("The app reads this.", "Alpha replied: done.")
        self.assertGreaterEqual(time.time() - freed, 0.9)

    def test_a_pause_that_is_taken_back_at_once_lets_nothing_in(self):
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.request("one", {"cmd": "pause"})
        self.request("one", {"cmd": "resume"})
        self.wait_said("The app reads this.", "The app reads this.")
        time.sleep(1.5)
        self.assertEqual(self.said(), ["The app reads this.", "The app reads this."])
        self.assertEqual(self.status("two")["queue"], 1)

    def test_what_did_not_have_to_wait_starts_at_once(self):
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.wait_said("Alpha replied: done.", timeout=0.8)

    def test_what_comes_after_a_wait_that_was_dropped_has_not_waited(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.assertEqual(self.request("two", {"cmd": "interrupt"})["queue"], 0)  # what waited is dropped
        self.quiet()
        time.sleep(0.3)  # the voice is free
        answer = self.add("two", "h", "Beta replied: done.", "ping")
        self.assertNotIn("voice", answer)
        self.wait_said("The app reads this.", "Beta replied: done.", timeout=0.8)


class LockTest(unittest.TestCase):
    """The lock itself, in a folder of the test's own: nothing here reads or writes a folder of Voice Companion."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "home", "voice.lock")
        patch = mock.patch.object(sounding, "LOCK", self.path)
        patch.start()
        self.addCleanup(patch.stop)
        support.own_home(self)  # the log, which the lock writes to
        self.voices = []

    def voice(self, session):
        found = sounding.OneVoice(session)
        self.voices.append(found)
        self.addCleanup(found.close)
        return found

    def test_one_takes_it_and_the_other_gets_it_when_it_is_let_go(self):
        one, two = self.voice("one"), self.voice("two")
        self.assertIsNone(sounding.holder())
        self.assertTrue(one.take())
        self.assertTrue(one.take())  # it has it already
        self.assertFalse(two.take())
        self.assertEqual((one.mine, two.mine, sounding.holder()), (True, False, "one"))
        one.free()
        self.assertIsNone(sounding.holder())
        self.assertTrue(two.take())
        self.assertEqual((one.mine, two.mine, sounding.holder()), (False, True, "two"))
        two.free()
        two.free()  # letting go twice is no matter

    def test_the_file_says_who_has_the_voice_and_nothing_of_what_is_read(self):
        from voice_companion import platforms
        one = self.voice("a session/with a name")
        one.take()
        if platforms.IS_WINDOWS:
            record = sounding._record()  # byte 0 is locked: the record is read from byte 1 on (see sounding._record)
        else:
            with open(self.path, encoding="utf-8") as handle:
                record = json.load(handle)
        self.assertEqual(sorted(record), ["asked", "pid", "session", "since"])
        self.assertEqual((record["session"], record["pid"]), ("a_session_with_a_name", os.getpid()))
        if not platforms.IS_WINDOWS:  # Windows has no mode bits: the state folder is private to the user
            self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        one.free()
        self.assertEqual(sounding._record(), {})
        if not platforms.IS_WINDOWS:
            self.assertEqual(os.path.getsize(self.path), 0)

    def test_a_controller_that_died_left_its_name_and_the_voice_is_free(self):
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait(timeout=30)
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"session": "dead", "pid": gone.pid, "since": time.time()}, handle)
        self.assertIsNone(sounding.holder())  # its process is gone
        one = self.voice("one")
        self.assertTrue(one.take())  # and the kernel freed its lock
        self.assertEqual(sounding.holder(), "one")

    def test_a_record_that_nobody_stands_behind_is_taken_out(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w", encoding="utf-8") as handle:  # a number that another process has now: this one
            json.dump({"session": "ghost", "pid": os.getpid(), "since": time.time()}, handle)
        self.assertEqual(sounding.holder(), "ghost")
        one = self.voice("one")
        self.assertTrue(one.clear_stale())
        self.assertIsNone(sounding.holder())
        self.assertFalse(one.mine)  # it only looked
        self.assertFalse(one.clear_stale())  # nothing is left to take out
        self.assertTrue(one.take())

    def test_the_record_of_a_controller_that_has_the_voice_is_left(self):
        one, two = self.voice("one"), self.voice("two")
        self.assertTrue(one.take())
        self.assertFalse(two.clear_stale())
        self.assertFalse(one.clear_stale())
        self.assertEqual(sounding.holder(), "one")

    def test_the_record_says_whether_the_listener_took_the_voice(self):
        one = self.voice("one")
        one.take()
        self.assertFalse(sounding.took("two"))  # it came by itself
        one.free()
        one.take(asked=True)
        self.assertTrue(sounding.took("two"))
        self.assertFalse(sounding.took("one"))  # its own
        one.free()
        self.assertFalse(sounding.took("two"))

    def test_a_take_is_under_way_until_it_is_said_to_be_over_or_is_forgotten(self):
        with mock.patch.object(sounding, "TAKING", os.path.join(self.tmp.name, "home", "voice.taking")):
            self.assertFalse(sounding.take_under_way())
            sounding.take_begins()
            self.assertTrue(sounding.take_under_way())
            sounding.take_ends()
            self.assertFalse(sounding.take_under_way())
            sounding.take_ends()  # saying it twice is no matter
            sounding.take_begins()
            long_ago = time.time() - sounding.TAKE_SECONDS - 1
            os.utime(sounding.TAKING, (long_ago, long_ago))
            self.assertFalse(sounding.take_under_way())  # whoever said so is gone

    def test_a_process_that_ends_frees_the_voice_it_had(self):
        code = ("import sys, time; sys.path.insert(0, %r)\n"
                "from voice_companion import sounding\n"
                "sounding.LOCK = %r\n"
                "voice = sounding.OneVoice('child')\n"
                "print(voice.take(), flush=True)\n"
                "time.sleep(60)\n" % (ROOT, self.path))
        child = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(child.stdout.readline().strip(), "True")
            one = self.voice("one")
            self.assertFalse(one.take())
            self.assertEqual(sounding.holder(), "child")
            child.kill()
            child.wait(timeout=10)
            self.assertTrue(wait_until(one.take, 5))
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=10)
            child.stdout.close()

    @unittest.skipIf(sys.platform == "win32", "Windows will not remove a lock file that a process holds open")
    def test_a_lock_file_that_was_removed_is_opened_again(self):
        one, two = self.voice("one"), self.voice("two")
        self.assertTrue(one.take())
        one.free()
        os.unlink(self.path)  # the state folder was cleared
        self.assertTrue(two.take())
        self.assertFalse(one.take())  # the same file again, and not the one that is gone
        self.assertEqual(sounding.holder(), "two")

    def test_where_no_lock_can_be_had_nothing_waits(self):
        blocked = os.path.join(self.tmp.name, "a-file")
        with open(blocked, "w", encoding="utf-8"):
            pass
        with mock.patch.object(sounding, "LOCK", os.path.join(blocked, "voice.lock")), \
                mock.patch.object(sounding.state, "log") as log:
            one, two = self.voice("one"), self.voice("two")
            self.assertTrue(one.take())
            self.assertTrue(two.take())  # as before there was a rule: a voice is better than none
            self.assertEqual((one.mine, two.mine), (False, False))
            one.take()
            self.assertEqual(log.call_count, 2)  # said once by each, and not at every sentence
            one.free()


class SayNowTest(unittest.TestCase):
    """`vc say --now` says that it takes the voice before it ends anything, and that the take has come once
    its text is handed over."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.seen = []
        self.answer = {"ok": True, "added": True}
        for target, name, value in (
                (sounding, "TAKING", os.path.join(self.tmp.name, "home", "voice.taking")),
                (say, "stop", lambda *a, **k: self.seen.append(("stop", sounding.take_under_way()))),
                (say, "target_session", lambda *by: "vc-say"),
                (say.state, "is_disabled", lambda: False),
                (say.state, "load_config", state.default_config),
                (say.client, "enqueue", self.enqueue),
                (say.client, "is_available", lambda session: True),
                (say.voices, "resolve_voice", lambda *a, **k: "Test Voice"),
                (say.voices, "label", lambda *a, **k: "Test Voice")):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def enqueue(self, *args, **kwargs):
        self.seen.append(("enqueue", sounding.take_under_way(), kwargs.get("take")))
        return self.answer

    def test_the_take_is_under_way_from_before_the_stop_until_the_text_is_handed_over(self):
        self.assertEqual(say.read_aloud("A text for now.", now=True)[0], True)
        self.assertEqual(self.seen, [("stop", True), ("enqueue", True, True)])
        self.assertFalse(sounding.take_under_way())

    def test_a_text_that_waits_its_turn_takes_nothing(self):
        self.assertEqual(say.read_aloud("A text for later.")[0], True)
        self.assertEqual(self.seen, [("enqueue", False, False)])

    def test_a_controller_that_is_slow_to_answer_may_still_take_the_voice(self):
        self.answer = {"ok": False, "unanswered": True}
        self.assertEqual(say.read_aloud("A text for now.", now=True)[0], True)
        self.assertTrue(sounding.take_under_way())  # the mark runs out by itself


if __name__ == "__main__":
    unittest.main()
