#!/usr/bin/env python3
"""`vc bridge` at its ends: the end of a reading, the list, after the end, the end of the input, and
input it cannot read.
"""
import os
import sys
import time
import unittest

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
    """The list is a plain playlist of the agent's readings; a reader's reading is one-time and never in it after it ends."""

    SLEEP = "1.5"  # long enough for the bridge to look several times while the reply is said again

    def test_a_key_that_goes_back_to_another_reading_replaces_a_readers_reading_and_it_leaves_the_list(self):
        self.first_reading_of_another_front_end(SESSION, "reply", "A reply that came first.")
        self.assertTrue(support.wait_until(lambda: self.statuses().get("reply") == "played", 10))
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        self.wait_spoken(TEXTS[0])  # the stand-in writes the text a moment after it starts
        self.control({"cmd": "replay", "index": 0})  # a key goes back to the reply: this reading ends here
        front.expect(stopped("replaced"))
        # The reply is said again, and the list goes on no further: the reader's reading left it when it ended.
        self.assertTrue(support.wait_until(lambda: self.statuses() == {"reply": "played"}, 10), self.statuses())
        front.quiet(0.8)
        self.assertEqual(self.spoken(), ["A reply that came first.", TEXTS[0], "A reply that came first."])

    def test_a_readers_reading_that_ended_takes_nothing_appended_after_it(self):
        self.first_reading_of_another_front_end(SESSION, "reply", "A reply that came first.")
        self.assertTrue(support.wait_until(lambda: self.statuses().get("reply") == "played", 10))
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        self.wait_spoken(TEXTS[0])
        self.control({"cmd": "replay", "index": 0})
        front.expect(stopped("replaced"))
        front.send(append(2, 2))
        error = front.get()
        self.assertEqual((error["event"], error["cmd"], error["batch"]), ("error", "append", 2))
        self.assertIn("nothing is being read", error["message"])
        front.quiet(0.8)
        self.assertNotIn(TEXTS[2], self.spoken())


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

    def test_a_reader_s_reading_never_appears_in_an_agent_sessions_list(self):
        self.first_reading_of_another_front_end("s-one", "r1", "A reply before.", owner=True)
        self.assertTrue(support.wait_until(lambda: self.statuses("s-one").get("r1") == "played", 10))
        front = self.start()
        front.send(read(1, 0))
        front.expect(spoke(0), FINISHED)
        self.assertEqual(list(self.statuses("s-one")), ["r1"])
        self.assertEqual([entry["id"] for entry in self.control({"cmd": "history"}, "s-one")["history"]], ["r1"])

    def empty_list(self):
        """Wait until the controller's list is empty: the end event is written before its readings are ended."""
        self.assertTrue(support.wait_until(lambda: self.control({"cmd": "history"})["history"] == [], 5),
                        self.control({"cmd": "history"})["history"])
        self.assertEqual(self.control({"cmd": "previous"})["error"], "no history")

    def test_a_finished_stopped_or_replaced_reading_leaves_the_list_and_answers_as_an_empty_one(self):
        front = self.start()
        # Finished.
        front.send(read(1, 0))
        front.expect(spoke(0), FINISHED)
        self.empty_list()
        # Stopped by the front end.
        front.send(read(2, 1))
        front.expect(spoke(1))
        self.wait_spoken_line(TEXTS[1])
        front.send({"cmd": "stop"})
        front.expect(stopped("stop"))
        self.empty_list()
        # Replaced by a new read; a second read of the same text is a new reading. The first sentence of the
        # reading that is replaced lasts long and is waited for (the same words were written before, so the count
        # is waited for, not the text: on a slow runner the replaced reading once got its second sentence out
        # first, and on a fast one the new read replaced it before the voice wrote its line). The new read's
        # sentences are short.
        self.say_seconds(30)
        front.send(read(3, 0, 1))
        front.expect(spoke(0))
        self.assertTrue(support.wait_until(
            lambda: support.complete_lines(self.dir).count(TEXTS[0]) == 2, 8), self.spoken())
        self.say_seconds(0.2)
        front.send(read(4, 0, 1))
        front.expect(stopped("replaced"), spoke(0), spoke(1), FINISHED)
        self.empty_list()
        self.assertEqual(self.spoken(), [TEXTS[0], TEXTS[1], TEXTS[0], TEXTS[0], TEXTS[1]])

    def test_a_ping_that_waits_in_the_reader_s_own_session_is_said_after_the_reading(self):
        # Nobody has the voice: a ping for that session waits in the reader's controller, behind the reading.
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        self.wait_spoken(TEXTS[0])
        answer = self.other_reading("g", "Alpha replied: done.", kind="ping", session=SESSION)
        self.assertTrue(answer["added"], answer)
        front.expect(spoke(1), FINISHED)
        self.wait_spoken("Alpha replied: done.")
        self.assertEqual(self.spoken(), [TEXTS[0], TEXTS[1], "Alpha replied: done."])

    def test_a_reading_stopped_by_a_key_leaves_the_list_and_is_reported_interrupted(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        self.wait_spoken(TEXTS[0])
        self.control({"cmd": "interrupt"}, self.holder())  # the listener's Stop
        front.expect(stopped("interrupted"))
        front.quiet(0.6)
        self.empty_list()
        self.assertEqual(self.spoken(), [TEXTS[0]])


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

    def test_a_key_does_not_bring_back_a_reading_that_ended(self):
        # A reader's reading is one-time: once it has finished it has left the list, and Previous finds nothing.
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0), spoke(1), FINISHED)
        self.assertTrue(support.wait_until(lambda: self.statuses() == {}, 5), self.statuses())
        self.control({"cmd": "previous", "at": time.time()})
        front.quiet(1.0)
        self.assertEqual(self.spoken(), [TEXTS[0], TEXTS[1]])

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
        self.assertEqual(sorted(self.statuses().values()), ["playing"])  # the reader's reading left the list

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

    @unittest.skipIf(sys.platform == "win32", "a signal that ends a process politely (SIGTERM) is POSIX's")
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
