#!/usr/bin/env python3
"""`vc bridge` at its ends: the end of a reading, the list, after the end, the end of the input, and
input it cannot read.
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bridge_support import BridgeCase, FINISHED, HELLO, SESSION, TEXTS, append, read, spoke, stopped  # noqa: E402
import support  # noqa: E402


class EndsTest(BridgeCase):
    SLEEP = "30"

    def test_another_front_ends_reading_that_takes_the_voice_replaces_it(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        # What `vc say --now` does: interrupt, then add a reading of its own a moment later.
        self.control({"cmd": "interrupt"})
        self.other_reading("someone", "Someone else speaks now.")
        front.expect(stopped("replaced"))
        front.quiet(1.0)
        self.assertEqual(front.ends(), 1)

    def test_a_reading_that_is_skipped_for_another_front_ends_is_replaced_too(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        self.other_reading("reply", "A reply that was waiting.")
        self.control({"cmd": "reply_forward"})  # the key that leaves this reading for the next one
        front.expect(stopped("replaced"))

    def test_an_interrupt_with_nothing_else_to_speak_is_interrupted(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        self.control({"cmd": "interrupt"})
        front.expect(stopped("interrupted"))
        front.quiet(1.0)

    def test_the_master_switch_ends_the_reading_and_refuses_the_next_read_until_it_is_on(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        self.control({"cmd": "off"})
        # The switch says "VC off." first, and goes off when nothing plays any more (Controller.off): the line
        # has the voice meanwhile, so the reading is replaced by it, and a read is refused only after. The
        # stand-in voice is slow, so the line is stopped, as a press of Stop would.
        front.expect(stopped("replaced"))
        self.control({"cmd": "interrupt"})
        self.assertTrue(support.wait_until(lambda: os.path.exists(os.path.join(self.home, "disabled")), 10))
        front.send(read(2, 2))
        error = front.get()
        self.assertEqual((error["event"], error["cmd"], error["batch"]), ("error", "read", 2))
        self.assertIn("is off", error["message"])
        front.expect(stopped("off"))  # the end of that read
        self.assertNotIn(TEXTS[2], self.spoken())
        self.control({"cmd": "on"})
        front.send(read(3, 3))
        front.expect(spoke(3))

    def test_a_new_read_ends_the_reading_going_on_with_replaced_before_the_events_of_the_new_one(self):
        front = self.start()
        front.send(read(1, 0, 1, 2))
        front.expect(spoke(0))
        front.send(read(2, 3, 4))
        front.expect(stopped("replaced"), spoke(3))
        self.control({"cmd": "next", "at": time.time()})
        front.expect(spoke(4))
        self.assertNotIn(TEXTS[1], self.spoken())
        self.assertEqual(front.ends(), 1)  # the old read's; the new one is still going on
        front.send({"cmd": "stop"})
        front.expect(stopped("stop"))
        self.assertEqual(front.ends(), 2)  # two reads, two ends

    def test_a_read_that_has_nothing_to_say_still_replaces_the_one_going_on(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        front.send({"cmd": "read", "batch": 2, "language": None, "sentences": [{"id": 5, "text": "---"}]})
        front.expect(stopped("replaced"), FINISHED)
        self.assertTrue(support.wait_until(lambda: self.control({"cmd": "status"})["where"] is None, 3))
        self.assertEqual(front.ends(), 2)


class PlaylistTest(BridgeCase):
    """The list is a plain playlist: a key that goes back ends the reading that plays, and the list comes back to it."""

    SLEEP = "1.5"  # long enough for the bridge to look several times while the reply is said again

    def test_a_key_that_goes_back_to_another_reading_replaces_this_one_until_the_list_comes_back_to_it(self):
        self.first_reading_of_another_front_end(SESSION, "reply", "A reply that came first.")
        self.assertTrue(support.wait_until(lambda: self.statuses().get("reply") == "played", 10))
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        self.wait_spoken(TEXTS[0])  # the stand-in writes the text a moment after it starts
        self.control({"cmd": "replay", "index": 0})  # a key goes back to the reply: this reading ends here
        front.expect(stopped("replaced"))
        # Once the reply is said again, the list goes on to this reading: from its start, followed and ended again.
        front.expect(spoke(0), spoke(1), FINISHED)
        self.assertEqual(self.spoken().count(TEXTS[0]), 2)

    def test_what_it_appends_while_the_list_reads_its_reading_again_follows_the_whole_of_it(self):
        # A front end adds its next batch as the voice nears the end of the last one. While the list read
        # the reading again, the batch was new to it, and the sentences left of the reading were never read.
        self.first_reading_of_another_front_end(SESSION, "reply", "A reply that came first.")
        self.assertTrue(support.wait_until(lambda: self.statuses().get("reply") == "played", 10))
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        self.wait_spoken(TEXTS[0])
        self.control({"cmd": "replay", "index": 0})
        front.expect(stopped("replaced"))
        front.expect(spoke(0))  # the list came back to this reading
        front.send(append(2, 2))
        front.expect(spoke(1), spoke(2), FINISHED)
        self.assertEqual(self.spoken(), ["A reply that came first.", TEXTS[0], "A reply that came first.",
                                         TEXTS[0], TEXTS[1], TEXTS[2]])
        self.assertEqual(sorted(self.statuses().values()), ["played"] * 3)


class ReaderSessionTest(BridgeCase):
    """A reading a reader front end starts is one-time, and in a session of its own (the locked policy)."""

    SLEEP = "0.6"

    def test_a_reply_that_arrives_while_a_page_is_read_survives_a_stop_and_previous_reaches_it(self):
        # The fault of 2026-12-17: the page was read in the session that had the voice, so the newest reply
        # waited behind it in the same queue, and the stop that ended the page dropped it.
        self.first_reading_of_another_front_end("s-one", "r1", "The reply before.", owner=True)
        self.assertTrue(support.wait_until(lambda: self.statuses("s-one").get("r1") == "played", 10))
        front = self.start()
        front.send(read(1, 0, 1))  # the page, read in the session that has the voice
        front.expect(spoke(0))
        self.other_reading("r2", "The newest reply. It has a second sentence.", session="s-one")
        self.wait_spoken(TEXTS[0])
        self.control({"cmd": "interrupt"}, self.holder())  # the listener's Stop: it ends what sounds
        self.wait_spoken("It has a second sentence.")  # the reply is said once the page has stopped
        self.assertTrue(support.wait_until(lambda: self.statuses("s-one").get("r2") == "played", 10))
        self.control({"cmd": "previous", "at": time.time()}, "s-one")
        self.assertTrue(support.wait_until(lambda: self.spoken().count("The newest reply.") == 2, 8),
                        self.spoken())


class AfterTheEndTest(BridgeCase):
    def test_an_append_after_the_end_is_an_error_and_a_read_right_after_finished_goes_on(self):
        front = self.start()
        front.send(read(1, 0))
        front.expect(spoke(0), FINISHED)
        front.send(append(2, 1))
        error = front.get()
        self.assertEqual((error["event"], error["cmd"], error["batch"]), ("error", "append", 2))
        self.assertIn("nothing is being read", error["message"])
        front.send(read(3, 2, 3))
        front.expect(spoke(2), spoke(3), FINISHED)
        self.assertEqual(self.spoken(), [TEXTS[0], TEXTS[2], TEXTS[3]])
        self.assertEqual(front.ends(), 2)

    def test_a_key_that_brings_the_voice_back_into_the_reading_is_followed_and_ends_again(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0), spoke(1), FINISHED)
        # With nothing playing, previous goes to the sentence before the last one, as it does anywhere
        # (one press is always the sentence before), and the reading goes on from there to its end.
        self.control({"cmd": "previous", "at": time.time()})
        front.expect(spoke(0), spoke(1), FINISHED)

    def test_a_stopped_reading_stays_stopped_for_an_append(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        front.send({"cmd": "stop"})
        front.expect(stopped("stop"))
        front.send(append(2, 2))
        self.assertEqual(front.get()["event"], "error")
        front.quiet(0.5)
        self.assertNotIn(TEXTS[2], self.spoken())


class EndOfInputTest(BridgeCase):
    SLEEP = "30"

    def reading_with_another_waiting(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        self.other_reading("reply", "A reply that waits.")
        return front

    def check_it_ended_only_its_own(self):
        self.wait_spoken("A reply that waits.")  # the other front end's reading goes on
        self.assertNotIn(TEXTS[1], self.spoken())
        self.assertEqual(self.control({"cmd": "status"})["current"]["id"], "reply")
        self.assertEqual(sorted(self.statuses().values()), ["playing", "skipped"])

    def test_standard_input_closing_ends_its_reading_and_leaves_other_readings_alone(self):
        front = self.reading_with_another_waiting()
        self.assertEqual(front.finish(), 0)  # closes its standard input
        self.check_it_ended_only_its_own()
        self.assertEqual(front.errors, [])

    def test_quit_ends_its_reading_and_leaves_other_readings_alone(self):
        front = self.reading_with_another_waiting()
        front.send({"cmd": "quit"})
        self.assertEqual(front.finish(), 0)
        self.check_it_ended_only_its_own()
        self.assertEqual(front.errors, [])

    def test_a_signal_ends_it_the_same_way(self):
        front = self.reading_with_another_waiting()
        front.proc.terminate()
        self.assertEqual(front.finish(), 0)
        self.check_it_ended_only_its_own()


class BadInputTest(BridgeCase):
    def test_a_bad_line_gives_an_error_and_the_bridge_lives_on(self):
        front = self.start()
        front.send_raw(b"this is not json\n")
        error = front.get()
        self.assertEqual(error["event"], "error")
        self.assertIn("not JSON", error["message"])
        self.assertNotIn("this is not", error["message"])  # what went wrong, never the line
        front.send_raw(b"[1, 2]\n")
        self.assertEqual(front.get()["event"], "error")
        front.send_raw(b"\xff\xfe not utf-8\n")
        self.assertEqual(front.get()["event"], "error")
        front.send({"cmd": "dance"})
        error = front.get()
        self.assertEqual((error["event"], error["message"], error["cmd"]), ("error", "unknown command: dance", "dance"))
        front.send({"nothing": "here"})
        self.assertEqual(front.get()["event"], "error")
        front.send_raw(b"\n   \n")  # blank lines are nothing
        front.send({"cmd": "hello", "client": "reader-mac", "version": "0.1"})
        front.expect(HELLO)
        front.send({"cmd": "quit"})
        self.assertEqual(front.finish(), 0)
        self.assertEqual(front.errors, [])

    def test_a_command_that_is_wrong_is_refused_and_a_reading_going_on_is_left_alone(self):
        front = self.start()
        front.send(read(1, 0, 1, 2))
        front.expect(spoke(0))
        for command in ({"cmd": "read", "batch": 2, "language": None, "sentences": []},
                        {"cmd": "read", "batch": 3, "language": None, "sentences": [{"id": None, "text": "x"}]},
                        {"cmd": "read", "batch": 4, "language": None, "sentences": [{"id": 1}]},
                        {"cmd": "read", "batch": 5, "language": None, "sentences": "no"},
                        {"cmd": "append", "batch": 6, "sentences": [{"id": True, "text": "x"}]},
                        {"cmd": "append", "batch": 7}):
            front.send(command)
            error = front.get()
            self.assertEqual((error["event"], error["cmd"], error["batch"]), ("error", command["cmd"], command["batch"]))
        front.expect(spoke(1), spoke(2), FINISHED)  # the reading went on as if nothing had been said
        self.assertEqual(front.ends(), 1)

    def test_a_batch_that_is_too_long_is_refused(self):
        front = self.start()
        front.send({"cmd": "read", "batch": 1, "language": None,
                    "sentences": [{"id": number, "text": "A."} for number in range(5001)]})
        self.assertIn("at most 5000", front.get()["message"])
        front.send({"cmd": "read", "batch": 2, "language": None, "sentences": [{"id": 1, "text": "x" * 200001}]})
        self.assertIn("at most 200000", front.get()["message"])


if __name__ == "__main__":
    unittest.main()
