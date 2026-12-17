#!/usr/bin/env python3
"""The playback controller's list of readings: going back and on through it, how a reading ends,
and the answer to a step.
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playback_support import (  # noqa: E402
    ControllerCase, STUB_SAY, proc_state, read, wait_for, wait_for_count,
    wait_until, write_executable,
)
from voice_companion import controller as vc_controller  # noqa: E402


class PlaylistTest(ControllerCase):
    """Readings form a list: going back does not strand the listener there."""

    def play_two(self, then=None):
        """Two replies, played to their end in short sentences; `then`: how long the sentences after last."""
        self.sentence_seconds(0.1)
        self.enqueue("a", "First reply here.")
        self.enqueue("b", "Second reply here.")
        self.assertTrue(wait_until(lambda: self.statuses() == {"a": "played", "b": "played"}, timeout=12))
        self.sentence_seconds(then)

    def test_after_going_back_the_later_readings_follow(self):
        self.play_two(then=0.1)  # nothing here acts while a sentence plays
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
        self.play_two(then=0.1)  # nothing here acts while a sentence plays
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
        self.sentence_seconds(0.1)
        self.enqueue("f1", "First reply here.")
        self.assertTrue(wait_until(lambda: self.statuses().get("f1") == "played", timeout=8))
        self.sentence_seconds(None)  # the second reply still plays when the others come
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


class ReaderListTest(ControllerCase):
    """A reading a reader front end starts (by "reader") is one-time: its text leaves the list when it ends.

    Decided by the reading's `by`, which the controller keeps, not by the name of its session: this
    controller's session is `test`, as for every other test here.
    """

    def setUp(self):
        super().setUp()
        self.sentence_seconds(5)  # long enough to act while a sentence plays

    def reader(self, reading_id, text):
        return self.request({"cmd": "enqueue", "text": text, "reading_id": reading_id, "voice": "Test Voice",
                             "rate": 200, "kind": "final", "by": "reader"})

    def ids(self):
        return [entry["id"] for entry in self.request({"cmd": "history"})["history"]]

    def ended(self):
        return self.request({"cmd": "history"})["ended"]

    def idle(self):
        status = self.request({"cmd": "status"})
        return not status["playing"] and not status["queue"] and not status["paused"]

    def test_a_reader_reading_that_was_said_to_its_end_leaves_the_list(self):
        self.sentence_seconds(0.1)
        self.assertTrue(self.reader("r1", "First one. Second one.")["added"])
        self.assertTrue(wait_until(lambda: self.idle() and self.ids() == [], 10), self.ended())
        self.assertEqual(self.ended(), [{"id": "r1", "status": "played"}])
        # Previous and Next answer as on an empty list.
        previous = self.request({"cmd": "previous", "at": time.time()})
        self.assertEqual((previous.get("ok"), previous.get("error")), (False, "no history"))
        self.request({"cmd": "next", "at": time.time()})
        wait_for(self.say_log, "Nothing is running.")
        # A second reading of the same text is a new reading (a new id: a new read gives one).
        self.assertTrue(wait_until(self.idle, 10))
        self.assertTrue(self.reader("r2", "First one. Second one.")["added"])
        self.assertTrue(wait_until(lambda: self.idle() and len(self.ended()) == 2, 10), self.ended())
        self.assertEqual(read(self.say_log).count("First one."), 2)
        self.assertEqual(read(self.say_log).count("Nothing is running."), 1)

    def test_a_reader_reading_that_is_stopped_leaves_the_list(self):
        self.assertTrue(self.reader("r1", "First one. It goes on.")["added"])
        wait_for(self.say_log, "First one.")
        self.request({"cmd": "interrupt"})
        self.assertEqual(self.ids(), [])
        self.assertEqual(self.ended(), [{"id": "r1", "status": "interrupted"}])
        self.assertEqual(self.request({"cmd": "previous"})["error"], "no history")
        self.assertNotIn("It goes on.", read(self.say_log))

    def test_a_reader_reading_ended_by_its_front_end_leaves_the_list_and_an_agent_reading_stays(self):
        self.sentence_seconds(0.1)
        self.assertTrue(self.enqueue("a1", "A reply of an agent.")["added"])
        self.assertTrue(wait_until(lambda: self.statuses() == {"a1": "played"}, 10))
        self.sentence_seconds(5)
        self.assertTrue(self.reader("r1", "A page. It goes on.")["added"])
        wait_for(self.say_log, "A page.")
        # As a new read of the bridge does: the old reading ends with `end`, and the new one is added a moment later.
        self.request({"cmd": "end", "readings": ["r1"]})
        self.assertEqual(self.ids(), ["a1"])  # the agent's reply stays in the list
        self.assertTrue(self.reader("r2", "Another page.")["added"])
        wait_for(self.say_log, "Another page.")
        self.assertEqual(self.ids(), ["a1", "r2"])
        self.request({"cmd": "end", "readings": ["r2"]})
        self.assertEqual(self.ids(), ["a1"])

    def test_a_paused_reader_reading_stays_until_it_is_taken_up_and_ends(self):
        self.assertTrue(self.reader("r1", "First one. Second one.")["added"])
        wait_for(self.say_log, "First one.")
        self.request({"cmd": "pause"})
        self.assertEqual(self.ids(), ["r1"])
        self.sentence_seconds(0.1)
        self.request({"cmd": "resume"})  # Play takes it up again
        self.assertTrue(wait_until(lambda: self.idle() and self.ids() == [], 10), self.ended())
        self.assertEqual(self.ended(), [{"id": "r1", "status": "played"}])

    def batch(self, reading_id, text, continues=None):
        """One batch of a text that reads on, as the reader bridge hands it over."""
        payload = {"cmd": "enqueue", "text": text, "reading_id": reading_id, "voice": "Test Voice", "rate": 200,
                   "kind": "final", "by": "reader", "reads_on": True}
        if continues:
            payload["continues"] = continues
        return self.request(payload)

    def test_a_replay_that_gives_way_leaves_the_batch_of_its_text_that_waits(self):
        # A text in three batches. While the second plays, the listener goes back into the first, and a
        # ping comes: the replay gives way to it after its sentence. The third batch still waits, so the
        # text is not over: that batch is read too, and the text leaves the list when its front end ends it.
        self.sentence_seconds(1)
        self.assertTrue(self.batch("b1", "Alpha one.")["added"])
        self.assertTrue(self.batch("b2", "Bravo one. Bravo two.", continues="b1")["added"])
        self.assertTrue(self.batch("b3", "Charlie one.", continues="b2")["added"])
        wait_for(self.say_log, "Bravo one.")
        self.request({"cmd": "previous", "at": time.time()})  # back one sentence: into the first batch
        self.assertTrue(wait_until(lambda: read(self.say_log).count("Alpha one.") >= 2, 10), read(self.say_log))
        answer = self.request({"cmd": "enqueue", "text": "Alpha replied: done.", "reading_id": "g",
                               "voice": "Test Voice", "rate": 200, "kind": "ping", "sender": "alpha"})
        self.assertTrue(answer["added"], answer)
        self.sentence_seconds(0.1)
        wait_for(self.say_log, "Alpha replied: done.")
        wait_for(self.say_log, "Charlie one.")
        self.assertTrue(wait_until(self.idle, 10))
        self.request({"cmd": "end", "readings": ["b1", "b2", "b3"]})
        self.assertEqual(self.ids(), [])

    def test_a_ping_that_waits_in_the_reader_s_session_is_not_thrown_away_with_the_reading(self):
        # Nobody has the voice: a ping for that session waits in the same controller, behind the reading.
        self.assertEqual(self.reader("r1", "A page read aloud. It goes on.")["added"], True)
        wait_for(self.say_log, "A page read aloud.")
        answer = self.request({"cmd": "enqueue", "text": "Alpha replied: done.", "reading_id": "g",
                               "voice": "Test Voice", "rate": 200, "kind": "ping", "sender": "alpha"})
        self.assertTrue(answer["added"], answer)
        self.sentence_seconds(0.1)
        self.assertTrue(wait_until(lambda: self.idle() and self.request({"cmd": "history"})["ended"], 10),
                        self.ended())
        self.assertEqual(read(self.say_log).count("Alpha replied: done."), 1)
        self.assertEqual(self.ids(), [])  # a ping plays live only; the reader's reading left the list


if __name__ == "__main__":
    unittest.main()

if sys.platform == "win32":  # skipped on Windows, for the reason given
    import unittest as _win_unittest
    _win_skip = _win_unittest.skip("needs a POSIX shell (the voice stand-ins are /bin/sh scripts) and POSIX signals")
    for _win_name, _win_value in list(globals().items()):
        if (isinstance(_win_value, type) and issubclass(_win_value, _win_unittest.TestCase)
                and _win_value is not _win_unittest.TestCase):
            globals()[_win_name] = _win_skip(_win_value)
