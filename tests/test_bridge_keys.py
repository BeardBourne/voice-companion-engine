#!/usr/bin/env python3
"""`vc bridge` and the keys: by paragraph, pause, play, and play from the front end.
"""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bridge_support import (  # noqa: E402
    BridgeCase, FINISHED, SESSION, TEXTS, append, handing,
    marked, read, sentence, spoke, stopped,
)
import support  # noqa: E402


class ParagraphKeysTest(BridgeCase):
    """Two quick presses in a text a reader front end hands over: by its paragraphs, and never out of it."""

    SLEEP = "30"  # a sentence lasts until a key moves the voice

    last = 0.0  # the moment of the last press of `twice`

    def press(self, key, at):
        """The media key, pressed at a moment the test chooses: two within DOUBLE_PRESS are one gesture."""
        return self.control({"cmd": key, "at": at})

    def twice(self, key):
        """Two quick presses, well after the last two: a gesture of their own, not a third press of those."""
        now = max(time.time(), self.last + 1.0)
        self.press(key, now)
        self.last = now + 0.1
        return self.press(key, self.last)

    def once(self, key):
        """One press, well after the last ones: never the second press of a gesture."""
        self.last = max(time.time(), self.last + 1.0)
        return self.press(key, self.last)

    def until(self, front, wanted):
        """Read events until `wanted`. Only sentences may come before it: the first of two presses may be told."""
        while True:
            event = front.get()
            if event == wanted:
                return
            if event is None or event.get("event") != "sentence":
                raise AssertionError("expected %s, got %s; seen so far: %s" % (wanted, event, front.seen))

    def test_two_quick_presses_move_by_the_paragraphs_the_marks_give(self):
        front = self.start()
        front.send(handing("read", 1, sentence(0), sentence(1), marked(2), sentence(3), marked(4)))
        front.expect(spoke(0))
        self.twice("next")  # a sentence on the first press, the next paragraph on the second
        self.until(front, spoke(2))
        self.twice("next")  # from the first sentence of a paragraph: the paragraph after it
        self.until(front, spoke(4))
        self.twice("previous")  # the paragraph before the one the listener was in
        self.until(front, spoke(2))
        front.quiet(0.6)

    def test_two_quick_presses_of_next_with_no_later_paragraph_leave_the_listener_in_the_text(self):
        front = self.start()
        front.send(read(1, 0, 1, 2))
        front.expect(spoke(0))
        self.twice("next")  # no paragraph after this one: the sentence step of the first press stands
        self.until(front, spoke(1))
        front.quiet(0.8)  # no end: the text is still being read, from the sentence the first press went to
        self.assertTrue(self.control({"cmd": "status"})["playing"])

    def test_two_quick_presses_of_next_go_on_into_a_batch_that_begins_a_paragraph(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        front.send(handing("append", 2, marked(2), sentence(3)))
        self.assertTrue(support.wait_until(lambda: len(self.statuses()) == 2, 5))  # the second batch is in the list
        self.twice("next")  # the paragraph after this one begins the batch that goes on with it
        self.until(front, spoke(2))
        self.twice("next")  # and none comes after that one: the text is not left
        self.until(front, spoke(3))
        front.quiet(0.8)

    def test_two_quick_presses_of_previous_in_the_first_paragraph_go_to_the_start_of_the_text(self):
        self.first_reading_of_another_front_end(SESSION, "reply", "A reply that came first.")
        front = self.start()
        front.send(read(1, 0, 1, 2))  # takes the voice from the reply, which stays in the list before it
        front.expect(spoke(0))
        self.press("next", time.time() - 2)
        front.expect(spoke(1))
        self.twice("previous")  # never into the reply before the text
        self.until(front, spoke(0))
        front.quiet(0.8)
        self.assertEqual(self.spoken().count("A reply that came first."), 1)

    def test_previous_at_the_first_sentence_of_the_text_says_it_again_once_or_twice_quickly(self):
        self.first_reading_of_another_front_end(SESSION, "reply", "A reply that came first.")
        front = self.start()
        front.send(read(1, 0, 1))  # takes the voice from the reply, which stays in the list before it
        front.expect(spoke(0))
        self.wait_spoken(TEXTS[0])
        self.once("previous")  # never into the reply before the text: its first sentence again
        self.assertTrue(support.wait_until(lambda: self.spoken().count(TEXTS[0]) == 2, 5), self.spoken())
        front.quiet(0.8)  # no `stopped`, and the same sentence is not told twice
        self.twice("previous")
        self.assertTrue(support.wait_until(lambda: self.spoken().count(TEXTS[0]) >= 3, 5), self.spoken())
        front.quiet(0.8)
        self.assertEqual(self.spoken().count("A reply that came first."), 1)
        self.assertTrue(self.control({"cmd": "status"})["playing"])

    def test_next_at_the_last_sentence_handed_over_changes_nothing(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        self.once("next")
        front.expect(spoke(1))
        self.wait_spoken(TEXTS[1])
        self.once("next")  # the voice reads on: no end, and the sentence is not said again
        front.quiet(0.8)
        self.assertEqual(self.spoken().count(TEXTS[1]), 1)
        self.assertTrue(self.control({"cmd": "status"})["playing"])
        front.send(append(2, 2))  # the text goes on, and Next goes on with it
        self.assertTrue(support.wait_until(lambda: len(self.statuses()) == 2, 5))
        self.once("next")
        front.expect(spoke(2))

    def test_a_reply_keeps_its_rules_at_both_edges(self):
        self.first_reading_of_another_front_end(SESSION, "r1", "Reply one. It ends here.", first="Reply one.")
        self.other_reading("r2", "Reply two. Its end.")
        self.once("next")
        self.wait_spoken("It ends here.")
        self.once("next")  # the last sentence of a reply: on to the next reply
        self.wait_spoken("Reply two.")
        self.once("previous")  # the first sentence of a reply: back into the end of the one before
        self.assertTrue(support.wait_until(lambda: self.spoken().count("It ends here.") == 2, 5), self.spoken())

    def test_a_paragraph_step_past_a_batch_that_waits_skips_that_batch(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        front.send(append(2, 2))
        front.send(handing("append", 3, marked(3)))
        self.assertTrue(support.wait_until(lambda: len(self.statuses()) == 3, 5))
        self.twice("next")  # the next paragraph begins the third batch: the second is not read after it
        self.until(front, spoke(3))
        self.assertEqual(list(self.statuses().values())[1], "skipped")
        front.quiet(0.6)
        self.assertNotIn(TEXTS[2], self.spoken())

    def test_two_quick_presses_of_previous_go_back_across_the_batches_of_one_text(self):
        front = self.start()
        front.send(handing("read", 1, sentence(0), marked(1), sentence(2)))
        front.expect(spoke(0))
        front.send(handing("append", 2, marked(3), sentence(4)))
        self.assertTrue(support.wait_until(lambda: len(self.statuses()) == 2, 5))  # the second batch is in the list
        for ago in (4.5, 3.0, 1.5):  # one press at a time: a sentence each, the last into the second batch
            self.press("next", time.time() - ago)
        self.until(front, spoke(3))
        self.twice("previous")  # from the paragraph that begins the second batch, to the one before it in the first
        self.until(front, spoke(1))
        front.quiet(0.6)


class KeysAndPauseTest(BridgeCase):
    SLEEP = "30"  # a sentence lasts until a key moves the voice

    def test_the_next_and_previous_keys_move_the_event(self):
        front = self.start()
        front.send(read(1, 0, 1, 2))
        front.expect(spoke(0))
        now = time.time()
        # Each press a second after the one before it, so that no two make a step by a reading.
        self.control({"cmd": "next", "at": now})
        front.expect(spoke(1))
        self.control({"cmd": "next", "at": now + 1})
        front.expect(spoke(2))
        self.control({"cmd": "previous", "at": now + 2})  # just after its start: the one before
        front.expect(spoke(1))
        self.control({"cmd": "sentence_back"})
        front.expect(spoke(0))
        front.quiet(0.5)

    def test_pause_and_resume_are_events_and_the_sentence_is_not_said_to_have_started_again(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        self.control({"cmd": "pause"})
        front.expect({"event": "paused"})
        self.control({"cmd": "resume"})
        front.expect({"event": "resumed"})
        front.quiet(0.6)

    def test_the_sentence_a_key_moves_to_while_paused_comes_after_resumed(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        self.control({"cmd": "pause"})
        front.expect({"event": "paused"})
        self.control({"cmd": "next", "at": time.time()})  # a key that starts speech goes on from there
        front.expect({"event": "resumed"}, spoke(1))


class KeyTest(BridgeCase):
    """`key`: what a media key does, on whatever is sounding. For buttons that steer every reading."""

    SLEEP = "30"

    def test_play_pauses_and_continues_the_reading_and_stop_ends_it(self):
        front = self.start()
        front.send(read(1, 0, 1, session="vc-say"))
        front.expect(spoke(0))
        front.send({"cmd": "key", "name": "play"})
        front.expect({"event": "paused"})
        front.send({"cmd": "key", "name": "play"})
        front.expect({"event": "resumed"})
        front.send({"cmd": "key", "name": "stop"})
        front.expect(stopped("interrupted"))  # as after the key itself: the listener stopped it

    def test_next_and_previous_move_by_a_sentence(self):
        front = self.start()
        front.send(read(1, 0, 1, 2, session="vc-say"))
        front.expect(spoke(0))
        front.send({"cmd": "key", "name": "next"})
        front.expect(spoke(1))
        time.sleep(0.5)  # two presses that are no double press
        front.send({"cmd": "key", "name": "next"})
        front.expect(spoke(2))
        time.sleep(0.5)
        front.send({"cmd": "key", "name": "previous"})
        front.expect(spoke(1))

    def test_the_keys_steer_a_reply_that_an_agent_reads_in_a_session_of_its_own(self):
        self.first_reading_of_another_front_end("s-one", "r1", "A reply of an agent. It goes on.", owner=True,
                                                first="A reply of an agent.")
        front = self.start()
        front.send({"cmd": "key", "name": "play"})
        self.assertTrue(support.wait_until(lambda: self.control({"cmd": "status"}, "s-one")["paused"], 5))
        front.send({"cmd": "key", "name": "play"})
        self.assertTrue(support.wait_until(lambda: self.control({"cmd": "status"}, "s-one")["playing"], 5))
        front.send({"cmd": "key", "name": "next"})
        self.wait_spoken("It goes on.")
        front.send({"cmd": "key", "name": "stop"})
        self.assertTrue(support.wait_until(lambda: self.statuses("s-one").get("r1") == "interrupted", 5))
        front.quiet(0.6)
        self.assertEqual(front.seen, [])  # none of it was a reading of this bridge: it has nothing to tell

    def test_next_with_nothing_running_gets_a_controller_and_says_where_things_stand(self):
        front = self.start()
        front.send({"cmd": "key", "name": "next"})
        self.wait_spoken("Nothing is running.")
        front.quiet(0.5)

    def test_stop_and_previous_with_nothing_running_do_nothing_and_start_nothing(self):
        front = self.start()
        for name in ("stop", "previous"):
            front.send({"cmd": "key", "name": name})
        front.quiet(0.8)
        control = os.path.join(self.home, "control")
        self.assertEqual(os.listdir(control) if os.path.isdir(control) else [], [])

    def test_a_key_there_is_none_of_and_a_key_while_the_voice_is_off_are_errors(self):
        front = self.start()
        for name in ("pause", "", None, 7):
            front.send({"cmd": "key", "name": name})
            error = front.get()
            self.assertEqual((error["event"], error["cmd"], error["message"]),
                             ("error", "key", "key must be one of play, previous, next, stop"), name)
        os.makedirs(self.home, exist_ok=True)
        with open(os.path.join(self.home, "disabled"), "w", encoding="utf-8"):
            pass
        front.send({"cmd": "key", "name": "play"})
        error = front.get()
        self.assertEqual((error["event"], error["cmd"]), ("error", "key"))
        self.assertIn("is off", error["message"])


class PlayKeyTest(BridgeCase):
    """Play pressed with nothing to read goes to a front end that takes the key (readers.py)."""

    SLEEP = "0.1"

    def readers(self):
        folder = os.path.join(self.home, "readers")
        return sorted(os.listdir(folder)) if os.path.isdir(folder) else []

    def idle_controller_with_a_ping(self):
        """A controller with nothing to read, and a ping that announced a reply: Play reads that reply without a reader."""
        self.first_reading_of_another_front_end(SESSION, "first", "A first reply.")  # starts the controller
        self.control({"cmd": "enqueue", "kind": "ping", "text": "Alpha replied: done.", "reading_id": "p1",
                      "voice": support.VOICE, "rate": 204,
                      "reply": {"reading_id": "reply-p1", "text": "The whole reply.", "language": "en"}})
        self.wait_spoken("Alpha replied: done.")
        self.assertTrue(support.wait_until(lambda: not self.control({"cmd": "status"})["playing"], 5))

    def test_a_front_end_that_takes_play_says_so_in_its_hello(self):
        front = self.start()
        front.send({"cmd": "hello", "client": "test", "keys": ["play", "eject"]})
        hello = front.get()
        self.assertIn("pass", hello["commands"])
        self.assertEqual(self.readers(), ["%d.json" % front.proc.pid, "%d.sock" % front.proc.pid])
        with open(os.path.join(self.home, "readers", "%d.json" % front.proc.pid), encoding="utf-8") as handle:
            entry = json.load(handle)
        self.assertEqual(entry["keys"], ["play"])  # keys it cannot take are left out
        front.send({"cmd": "hello", "client": "test"})  # a later hello without keys takes none
        front.get()
        self.assertEqual(self.readers(), [])

    def test_play_with_nothing_to_read_is_handed_to_the_front_end_which_reads(self):
        front = self.start()
        front.send({"cmd": "hello", "client": "test", "keys": ["play"]})
        front.get()
        self.idle_controller_with_a_ping()
        self.control({"cmd": "toggle"})  # the Play key
        front.expect({"event": "play"})
        front.send({"cmd": "pass", "taken": True})   # a selection: this front end reads it
        front.send(read(1, 0, 1))
        front.expect(spoke(0), spoke(1), FINISHED)
        self.assertNotIn("The whole reply.", self.spoken())

    def test_pass_hands_the_key_back(self):
        front = self.start()
        front.send({"cmd": "hello", "client": "test", "keys": ["play"]})
        front.get()
        self.idle_controller_with_a_ping()
        self.control({"cmd": "resume"})
        front.expect({"event": "play"})
        front.send({"cmd": "pass"})
        self.wait_spoken("The whole reply.")
        front.quiet(0.5)  # nothing to say about it: the reply is another front end's

    def test_a_pass_with_no_play_before_it_does_nothing(self):
        front = self.start()
        front.send({"cmd": "hello", "client": "test", "keys": ["play"]})
        front.get()
        self.idle_controller_with_a_ping()
        front.send({"cmd": "pass"})
        front.quiet(0.5)
        self.assertNotIn("The whole reply.", self.spoken())

    def test_without_keys_play_does_what_it_did(self):
        front = self.start()
        front.send({"cmd": "hello", "client": "test"})
        front.get()
        self.assertEqual(self.readers(), [])
        self.idle_controller_with_a_ping()
        self.control({"cmd": "resume"})
        self.wait_spoken("The whole reply.")
        front.quiet(0.5)

    def test_play_while_the_front_end_reads_is_the_key_as_ever(self):
        front = self.start()
        front.send({"cmd": "hello", "client": "test", "keys": ["play"]})
        front.get()
        front.send(read(1, 0, 1, 2))
        front.expect(spoke(0))
        self.control({"cmd": "toggle"})  # asked first: with nothing selected it pauses
        front.expect({"event": "play"})
        front.send({"cmd": "pass", "taken": False})
        front.expect({"event": "paused"})
        self.control({"cmd": "toggle"})
        front.expect({"event": "play"})
        front.send({"cmd": "pass", "taken": False})
        front.expect({"event": "resumed"})

    def test_a_bridge_that_ends_takes_its_entry_and_socket_away(self):
        front = self.start()
        front.send({"cmd": "hello", "client": "test", "keys": ["play"]})
        front.get()
        self.assertEqual(len(self.readers()), 2)
        self.assertEqual(front.finish(), 0)
        self.assertEqual(self.readers(), [])

    def test_a_key_play_with_nothing_to_continue_reads_the_announced_reply_and_asks_no_front_end(self):
        front = self.start()
        front.send({"cmd": "hello", "client": "test", "keys": ["play"]})
        front.get()
        self.idle_controller_with_a_ping()
        front.send({"cmd": "key", "name": "play"})  # the front end pressed it: it is not asked back
        self.wait_spoken("The whole reply.")
        front.quiet(0.5)


class PlayFromTheFrontEndTest(BridgeCase):
    """A Play a front end sends (`key` play, its own `toggle` and `resume`) is never handed back to a front end."""

    SLEEP = "30"  # a sentence lasts until a key moves the voice

    def listening(self):
        front = self.start()
        front.send({"cmd": "hello", "client": "test", "keys": ["play"]})
        front.get()
        return front

    def paused(self):
        return support.wait_until(lambda: self.control({"cmd": "status"})["paused"], 5)

    def playing(self):
        return support.wait_until(lambda: self.control({"cmd": "status"})["playing"], 5)

    def test_a_key_play_while_another_reading_sounds_pauses_it_and_the_front_end_is_not_asked(self):
        front = self.listening()
        self.first_reading_of_another_front_end(SESSION, "reply", "A reply of an agent. It goes on.",
                                                first="A reply of an agent.")
        front.send({"cmd": "key", "name": "play"})  # whatever is selected, the press is the voice's
        self.assertTrue(self.paused())
        front.quiet(0.6)  # no `play`: it was asked back and read its selection in place of the reply
        front.send({"cmd": "key", "name": "play"})
        self.assertTrue(self.playing())
        front.quiet(0.6)
        self.control({"cmd": "toggle"})  # the media key asks the front end first, as before
        front.expect({"event": "play"})

    def test_a_key_play_of_one_front_end_is_not_handed_to_another_that_takes_the_key(self):
        other = self.listening()
        front = self.start()
        self.first_reading_of_another_front_end(SESSION, "reply", "A reply of an agent. It goes on.",
                                                first="A reply of an agent.")
        front.send({"cmd": "key", "name": "play"})
        self.assertTrue(self.paused())
        other.quiet(0.6)
        front.quiet(0.1)

    def test_play_on_its_own_reading_pauses_and_continues_it_and_the_media_key_still_asks(self):
        front = self.listening()
        front.send(read(1, 0, 1, 2))
        front.expect(spoke(0))
        front.send({"cmd": "key", "name": "play"})
        front.expect({"event": "paused"})  # and no `play` before it
        front.send({"cmd": "key", "name": "play"})
        front.expect({"event": "resumed"})
        front.send({"cmd": "toggle"})  # its own steering is not asked back either
        front.expect({"event": "paused"})
        front.send({"cmd": "resume"})
        front.expect({"event": "resumed"})
        self.control({"cmd": "toggle"})  # the media key: the front end is asked, and with nothing selected it passes
        front.expect({"event": "play"})
        front.send({"cmd": "pass", "taken": False})
        front.expect({"event": "paused"})
        front.quiet(0.5)


if __name__ == "__main__":
    unittest.main()

if sys.platform == "win32":  # skipped on Windows, for the reason given
    import unittest as _win_unittest
    _win_skip = _win_unittest.skip("needs a POSIX shell (the voice stand-ins are /bin/sh scripts) and POSIX signals")
    for _win_name, _win_value in list(globals().items()):
        if (isinstance(_win_value, type) and issubclass(_win_value, _win_unittest.TestCase)
                and _win_value is not _win_unittest.TestCase):
            globals()[_win_name] = _win_skip(_win_value)
