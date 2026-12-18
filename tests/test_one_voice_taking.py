#!/usr/bin/env python3
"""One voice at a time: taking the voice over, the end sound, and a holder that is gone.
"""
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import standins  # noqa: E402
import support  # noqa: E402
from voices_support import VoicesCase, wait_until  # noqa: E402


class TakeOverTest(VoicesCase):
    """Whoever stops what is being read to read something else leaves what only waits for the voice."""

    def test_a_text_asked_for_now_ends_the_reading_and_what_waited_elsewhere_is_said_after_it(self):
        self.python("from voice_companion import ownership", "ownership.is_owner('two', '/work/alpha')")
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Beta replied: done.", "ping")  # it waits in the session with the voice
        now = self.vc("say", "--now", "A text for now.")  # read where the replies are read, at once
        self.assertEqual(now.returncode, 0, now.stdout)
        self.wait_said("The app reads this.", "A text for now.")
        self.assertEqual(self.statuses("one"), {"r": "interrupted"})
        self.quiet()
        # The ping was never being read, so the stop did not drop it: it is said in its turn.
        self.assertEqual(self.said(), ["The app reads this.", "A text for now.", "Beta replied: done."])

    def test_a_stop_for_something_else_leaves_a_controller_that_only_waits_and_ends_one_that_reads_or_is_paused(self):
        stop = {"cmd": "interrupt", "unless_waiting": True}  # what say.stop sends
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.assertEqual(self.request("two", stop)["queue"], 1)  # nothing of it was being read
        self.assertIsNone(self.request("one", stop)["current"])  # this one was reading
        self.wait_said("The app reads this.", "Alpha replied: done.")
        self.request("two", {"cmd": "pause"})
        self.add("two", "f", "A reply behind it.")
        status = self.request("two", stop)  # paused, with a reply behind it: ended, as a stop always did
        self.assertEqual((status["paused"], status["queue"]), (False, 0))
        self.assertEqual(self.request("two", {"cmd": "interrupt"})["queue"], 0)


class TakingTest(VoicesCase):
    """While the listener's own action is taking the voice, nothing that comes by itself starts."""

    SESSIONS = ("one", "two", "three")

    def mark(self, call):
        self.python("from voice_companion import sounding", "sounding.%s()" % call)

    def test_what_waited_does_not_start_in_the_gap_of_a_take_and_is_said_after_it(self):
        # What `vc say --now` and a `read` of the bridge do when the controller they read in is slow to come:
        # the reading that sounds is ended first, and the text is handed over a while later.
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        self.add("two", "f", "A reply that waits. Its second sentence.")
        self.mark("take_begins")
        self.request("one", {"cmd": "interrupt", "unless_waiting": True})  # what say.stop sends
        time.sleep(0.8)  # three beats with the voice free
        self.assertEqual(self.said(), ["The app reads this."])  # and what waited did not start
        self.add("three", "t", "Selected text.", take=True)
        self.mark("take_ends")
        self.wait_said("The app reads this.", "Selected text.")
        self.quiet()
        self.assertEqual(self.said(), ["The app reads this.", "Selected text.", "A reply that waits.",
                                       "Its second sentence."])
        self.assertEqual(self.statuses("two"), {"f": "played"})  # it was never cut off, and never dropped

    def test_a_reply_that_comes_in_the_gap_waits_as_well(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        self.mark("take_begins")
        self.request("one", {"cmd": "interrupt"})
        answer = self.add("two", "f", "A reply that just came.")  # the voice is free, and it is not its turn
        self.assertEqual(answer.get("voice"), "elsewhere")
        time.sleep(0.5)
        self.assertEqual(self.said(), ["The app reads this."])
        self.mark("take_ends")
        self.wait_said("The app reads this.", "A reply that just came.")


class TakeForgottenTest(VoicesCase):
    EXTRA_ENV = {"VC_TAKE_SECONDS": "1.0"}

    def test_a_take_that_never_comes_is_forgotten(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        self.add("two", "f", "A reply that waits.")
        self.python("from voice_companion import sounding", "sounding.take_begins()")
        began = time.time()
        self.request("one", {"cmd": "interrupt", "unless_waiting": True})
        self.wait_said("The app reads this.", "A reply that waits.")  # whoever was to take the voice is gone
        self.assertGreaterEqual(time.time() - began, 0.9)


class EndSoundTest(VoicesCase):
    """The sound of an end is played with the voice: never over a reading of another controller."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        # a stand-in for the player of the short sounds that plays nothing
        self.EXTRA_ENV = {"VC_SOUND": standins.write(os.path.join(folder.name, "sound-stub.py"), "sound", style="quiet")}
        super().setUp()

    def test_it_is_not_played_over_the_voice_of_another_controller(self):
        self.add("one", "b1", "Batch one.", reads_on=True)
        self.wait_said("Batch one.")
        self.add("two", "g", "Alpha replied: done. And more.", "ping")
        self.let_go()
        self.assertTrue(wait_until(lambda: not self.status("one")["playing"], 5))
        os.unlink(os.path.join(self.dir, "open"))
        self.wait_said("Batch one.", "Alpha replied: done.")  # the moment the voice was kept for has passed
        self.assertEqual(self.request("one", {"cmd": "cue", "name": "end"}), {"ok": True, "played": False})
        self.assertEqual(self.sounding(), ["two"])

    def test_it_takes_a_voice_that_is_free_and_keeps_it_while_it_sounds(self):
        self.add("one", "f", "A reply.")
        self.quiet()
        self.assertIsNone(self.status("one")["voice"])
        self.assertEqual(self.request("one", {"cmd": "cue", "name": "end"}), {"ok": True, "played": True})
        self.assertEqual(self.status("one")["voice"], "here")  # what waits elsewhere is said after the sound
        self.assertTrue(wait_until(lambda: self.status("one")["voice"] is None, 5))

    def test_it_is_not_played_while_the_listener_is_taking_the_voice(self):
        self.add("one", "f", "A reply.")
        self.quiet()
        self.python("from voice_companion import sounding", "sounding.take_begins()")
        self.assertEqual(self.request("one", {"cmd": "cue", "name": "end"}), {"ok": True, "played": False})


class GhostTest(VoicesCase):
    def test_what_waits_starts_though_the_record_names_a_holder_whose_number_another_process_has(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        answer = self.add("two", "g", "Alpha replied: done.", "ping")
        self.assertEqual(answer.get("voice"), "elsewhere")  # it waits for the controller that has the voice
        # Hold the waiter still while the ghost record is put in front of it: the moment the record names a
        # live process is the moment the waiter may take it out (OneVoice.clear_stale), so the test must
        # not race it to the look. Once let go, the waiter must find the lock free, take the record out and
        # start, instead of waiting for a holder that is not there.
        support.suspend(self.procs["two"].pid)
        try:
            self.procs["one"].kill()  # no goodbye: the system frees its lock
            self.procs["one"].wait(timeout=5)
            self.stop_voices()
            # The record it left names its process number. This test's own number stands for a process that got it.
            with open(os.path.join(self.home, "voice.lock"), "w", encoding="utf-8") as handle:
                json.dump({"session": "one", "pid": os.getpid(), "since": time.time()}, handle)
            self.assertEqual(self.holder(), "one")
        finally:
            support.resume(self.procs["two"].pid)
        self.wait_said("The app reads this.", "Alpha replied: done.")
        self.assertEqual(self.status("two")["voice"], "here")
        self.assertEqual(self.holder(), "two")  # the ghost record was taken out, and the waiter's own is there


class DiesTest(VoicesCase):
    def test_a_controller_that_dies_frees_the_voice(self):
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.assertEqual(self.holder(), "one")
        self.procs["one"].kill()  # no goodbye: the system frees its lock
        self.procs["one"].wait(timeout=5)
        self.stop_voices()  # the stand-in it had started lasts on by itself; a real voice ends with its sentence
        self.wait_said("The app reads this.", "Alpha replied: done.")
        self.assertEqual(self.holder(), "two")
        self.quiet()
        self.assertIsNone(self.holder())


if __name__ == "__main__":
    unittest.main()
