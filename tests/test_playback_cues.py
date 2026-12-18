#!/usr/bin/env python3
"""The playback controller's cues: the labels of blocks, the keys while one plays, and the hints.
"""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playback_support import ControllerCase, read, wait_for, wait_for_count, wait_until  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()

if sys.platform == "win32":  # skipped on Windows, for the reason given
    import unittest as _win_unittest
    _win_skip = _win_unittest.skip("needs a POSIX shell (the voice stand-ins are /bin/sh scripts) and POSIX signals")
    for _win_name, _win_value in list(globals().items()):
        if (isinstance(_win_value, type) and issubclass(_win_value, _win_unittest.TestCase)
                and _win_value is not _win_unittest.TestCase):
            globals()[_win_name] = _win_skip(_win_value)
