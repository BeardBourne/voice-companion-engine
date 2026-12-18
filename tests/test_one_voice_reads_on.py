#!/usr/bin/env python3
"""One voice at a time: a reading that goes on, the vc command, and the readings of the bridge.
"""
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from voices_support import BridgeVoiceCase, VoicesCase, wait_until  # noqa: E402
import support  # noqa: E402
from bridge_support import FINISHED, TEXTS, append, read as read_batch, spoke, stopped  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: nothing but the code it hands to a
# new Python, whose imports count.
REACHES = []


class ReadsOnTest(VoicesCase):
    """A reading that reads on keeps the voice for a moment after its last sentence: its next batch may be on its way."""

    EXTRA_ENV = {"VC_VOICE_KEEP": "3"}  # long enough to tell it from the beat between two voices on a busy machine

    def test_the_voice_is_kept_for_a_moment_and_a_batch_that_comes_in_it_goes_first(self):
        self.add("one", "b1", "Batch one.", reads_on=True)
        self.wait_said("Batch one.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.let_go()
        self.assertTrue(wait_until(lambda: not self.status("one")["playing"], 5))
        self.assertEqual(self.status("one")["voice"], "here")  # nothing sounds there, and it still has the voice
        self.add("one", "b2", "Batch two.", continues="b1", reads_on=True)  # a moment late, as an append may be
        self.assertTrue(wait_until(lambda: len(self.said()) == 3, 10), self.said())
        self.assertEqual(self.said(), ["Batch one.", "Batch two.", "Alpha replied: done."])

    def test_the_voice_is_let_go_when_the_moment_has_passed(self):
        self.add("one", "b1", "Batch one.", reads_on=True)
        self.wait_said("Batch one.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.let_go()
        self.assertTrue(wait_until(lambda: not self.status("one")["playing"], 5))
        ended = time.time()
        self.wait_said("Batch one.", "Alpha replied: done.")
        self.assertGreaterEqual(time.time() - ended, 2.5)

    def test_a_reading_that_does_not_read_on_keeps_nothing_and_a_stop_keeps_nothing(self):
        # A voice kept for nothing lets the other session speak at once; one kept for the moment, 6 s here, only
        # after it. The cut between the two, 4 s, leaves a busy machine 4 s to start the other voice, and the
        # moment is 2 s longer still: it took more than the 2 s it had when the moment was 3 s.
        self.env["VC_VOICE_KEEP"] = "6"
        self.add("one", "f", "A reply.")
        self.wait_said("A reply.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.let_go()
        self.wait_said("A reply.", "Alpha replied: done.", timeout=4.0)
        os.unlink(os.path.join(self.dir, "open"))
        self.quiet()
        self.add("one", "b1", "Batch one. More of it.", reads_on=True)
        self.wait_said("A reply.", "Alpha replied: done.", "Batch one.")
        self.add("two", "g2", "Beta replied: done.", "ping")
        self.request("one", {"cmd": "interrupt"})  # the listener's Stop: the reading did not end by itself
        self.wait_said("A reply.", "Alpha replied: done.", "Batch one.", "Beta replied: done.", timeout=4.0)


class CommandTest(VoicesCase):
    """The `vc` command under the rule: a key typed as a command acts on what sounds, and `vc say` waits or takes."""

    def test_pause_and_stop_act_on_the_reading_that_sounds_whichever_session_it_is_in(self):
        self.python("from voice_companion import ownership", "ownership.is_owner('one', '/work/alpha')")
        self.add("two", "r", "The app reads this. It goes on.")  # not the session with the voice
        self.wait_said("The app reads this.")
        self.assertEqual(self.vc("pause").stdout.strip(), "Paused.")
        self.assertTrue(self.status("two")["paused"])
        self.request("two", {"cmd": "resume"})
        self.wait_said("The app reads this.", "The app reads this.")
        self.assertEqual(self.vc("stop").stdout.strip(), "Stopped. What comes next will play.")
        self.assertEqual(self.statuses("two"), {"r": "interrupted"})

    def test_vc_say_waits_for_the_voice_and_says_so_and_with_now_it_takes_it(self):
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        waits = self.vc("say", "A text for later.")  # nobody has the voice: it is read in a session of its own
        self.assertEqual(waits.returncode, 0, waits.stdout)
        self.assertIn("Waiting for the voice: another reading has it.", waits.stdout)
        time.sleep(0.3)
        self.assertEqual(self.said(), ["The app reads this."])
        now = self.vc("say", "--now", "A text for now.")
        self.assertIn("Reading 15 characters", now.stdout)
        self.wait_said("The app reads this.", "A text for now.")  # at once, before the text that waited
        self.assertEqual(self.statuses("one"), {"r": "interrupted"})
        self.assertEqual(self.holder(), "vc-say")
        self.quiet(["one", "two", "vc-say"])
        self.assertEqual(self.said(), ["The app reads this.", "A text for now.", "A text for later."])

    def test_vc_test_says_that_its_sentence_waits(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        done = self.vc("test", "The test sentence.")
        self.assertEqual((done.returncode, done.stdout.strip()), (
            0, "Another reading has the voice. The test sentence is said when that reading ends or is paused."))
        self.let_go()
        self.wait_said("The app reads this.", "The test sentence.")


class BridgeReadOnTest(BridgeVoiceCase):
    """The app reads in a session of its own: what comes for the session with the voice waits for the whole reading."""

    SLEEP = "0.4"

    def test_a_ping_waits_through_the_batches_of_a_reading_and_is_said_after_the_last(self):
        self.session_with_a_reply_read()
        front = self.start()
        front.send(read_batch(1, 0, 1, session="vc-say"))
        front.expect(spoke(0))
        answer = self.other_reading("g", "Alpha replied: done.", kind="ping", session="s-one")
        self.assertEqual((answer["added"], answer.get("voice")), (True, "elsewhere"))
        front.send(append(2, 2, 3))  # as the voice nears the end of the first batch
        front.expect(spoke(1), spoke(2), spoke(3), FINISHED)
        self.wait_spoken("Alpha replied: done.")
        self.assertEqual(self.spoken(), ["A first reply."] + TEXTS[:4] + ["Alpha replied: done."])


class BridgeLateAppendTest(BridgeVoiceCase):
    SLEEP = "0"  # a voice that has said a sentence before the bridge has told of it

    def setUp(self):
        super().setUp()
        self.env["VC_VOICE_KEEP"] = "2"

    def test_a_batch_that_comes_a_moment_after_the_last_sentence_still_goes_before_what_waits_elsewhere(self):
        self.session_with_a_reply_read()
        front = self.start()
        front.send(read_batch(1, 0, session="vc-say"))
        front.expect(spoke(0))  # said already: the voice is kept for the moment in which a batch may still come
        answer = self.other_reading("g", "Alpha replied: done.", kind="ping", session="s-one")
        self.assertEqual(answer.get("voice"), "elsewhere")
        front.send(append(2, 1))
        front.expect(spoke(1), FINISHED)
        self.wait_spoken("Alpha replied: done.")
        self.assertEqual(self.spoken(), ["A first reply.", TEXTS[0], TEXTS[1], "Alpha replied: done."])


class BridgeNextReadTest(BridgeVoiceCase):
    SLEEP = "0.5"

    def test_a_new_read_lets_nothing_in_before_it_and_what_waited_is_said_after_it(self):
        # The listener reads another selection while a ping waits for the first one to end. The bridge ends
        # its reading and starts the next: the ping neither slips in between nor is dropped with the stop.
        self.session_with_a_reply_read()
        front = self.start()
        front.send(read_batch(1, 0, 1, session="vc-say"))
        front.expect(spoke(0))
        self.wait_spoken(TEXTS[0])  # the stand-in writes its sentence a moment after it starts
        answer = self.other_reading("g", "Alpha replied: done.", kind="ping", session="s-one")
        self.assertEqual(answer.get("voice"), "elsewhere")
        front.send(read_batch(2, 2, session="vc-say"))
        front.expect(stopped("replaced"), spoke(2), FINISHED)
        self.wait_spoken("Alpha replied: done.")
        self.assertEqual(self.spoken(), ["A first reply.", TEXTS[0], TEXTS[2], "Alpha replied: done."])


class BridgeStopTest(BridgeVoiceCase):
    SLEEP = "1.0"

    def test_a_reading_the_listener_stopped_was_interrupted_though_what_waited_speaks_next(self):
        self.session_with_a_reply_read()
        front = self.start()
        front.send(read_batch(1, 0, 1, session="vc-say"))
        front.expect(spoke(0))
        answer = self.other_reading("g", "Alpha replied: done.", kind="ping", session="s-one")
        self.assertEqual(answer.get("voice"), "elsewhere")
        self.control({"cmd": "interrupt"}, "vc-say")  # a key: the listener's Stop
        front.expect(stopped("interrupted"))  # nothing took its place: the ping had only waited
        self.wait_spoken("Alpha replied: done.")


class BridgeTakeTest(BridgeVoiceCase):
    SLEEP = "30"  # a sentence lasts until something ends it

    def test_a_read_takes_the_voice_from_whichever_controller_has_it(self):
        # Neither the session with the voice nor `vc say`'s own: nothing but the rule finds this controller.
        self.first_reading_of_another_front_end("s-two", "busy", "Somebody else is speaking.")
        front = self.start()
        front.send(read_batch(1, 0, session="vc-say"))
        front.expect(spoke(0))
        self.assertEqual(self.statuses("s-two")["busy"], "interrupted")

    def test_its_reading_is_replaced_when_a_reading_in_another_controller_takes_the_voice(self):
        front = self.start()
        front.send(read_batch(1, 0, 1, session="vc-say"))
        front.expect(spoke(0))
        done = subprocess.run(support.python(
            "from voice_companion import client",
            "client.enqueue('s-two', 'Someone else speaks now.', 'x', %r, 204, take=True)" % support.VOICE),
            env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        front.expect(stopped("replaced"))
        self.wait_spoken("Someone else speaks now.")


if __name__ == "__main__":
    unittest.main()

if sys.platform == "win32":  # skipped on Windows, for the reason given
    import unittest as _win_unittest
    _win_skip = _win_unittest.skip("needs a POSIX shell (the voice stand-ins are /bin/sh scripts) and POSIX signals")
    for _win_name, _win_value in list(globals().items()):
        if (isinstance(_win_value, type) and issubclass(_win_value, _win_unittest.TestCase)
                and _win_value is not _win_unittest.TestCase):
            globals()[_win_name] = _win_skip(_win_value)
