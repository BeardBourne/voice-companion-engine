#!/usr/bin/env python3
"""The playback controller's keys: next and previous by sentence and by paragraph, where a key
leaves the reading, and the trail of what was read.
"""
import os
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playback_support import ControllerCase, read, wait_for, wait_for_count, wait_until  # noqa: E402
from voice_companion import controller as vc_controller  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()

if sys.platform == "win32":  # skipped on Windows, for the reason given
    import unittest as _win_unittest
    _win_skip = _win_unittest.skip("needs a POSIX shell (the voice stand-ins are /bin/sh scripts) and POSIX signals")
    for _win_name, _win_value in list(globals().items()):
        if (isinstance(_win_value, type) and issubclass(_win_value, _win_unittest.TestCase)
                and _win_value is not _win_unittest.TestCase):
            globals()[_win_name] = _win_skip(_win_value)
