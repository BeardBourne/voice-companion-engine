#!/usr/bin/env python3
"""`vc bridge`: a program that reads on its own hands over sentences and is told where the voice is.

Every test runs the real command in a private home folder. The command starts a playback
controller of its own there, and the controller speaks through a stand-in for the voice, so
nothing is ever said out loud. A test plays the part of the front end: it writes commands to the
standard input of the bridge, reads the events from its standard output, and where another front
end or a person with a key would act, it talks to the controller directly.
"""
import contextlib
import io
import json
import os
import queue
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
import support  # noqa: E402
from voice_companion import __version__  # noqa: E402
from voice_companion import bridge  # noqa: E402
from voice_companion import protocol  # noqa: E402

CLI = os.path.join(ROOT, "voice_companion", "cli.py")
SESSION = "vc-say"  # where a reading goes when no session has the voice
TEXTS = ["Apples are red.", "Bananas are yellow.", "Cherries are dark.", "Dates are sweet.", "Eggplants are purple."]
FINISHED = {"event": "finished"}
# The hello of this version: what it takes, the normal speed of the setting and the multiple of it (the test's config has
# neither: the defaults) and the range.
HELLO = {"event": "hello", "engine": __version__, "protocol": protocol.CONTROL, "commands": list(bridge.COMMANDS),
         "cues": list(bridge.CUES), "labels": list(bridge.LABELS), "paragraphs": True, "rate": 204, "speed": 1,
         "rates": [90, 400]}


def sentence(number):
    """The sentence of the front end with this number: its id is 10 more, so that ids are plainly its own."""
    return {"id": 10 + number, "text": TEXTS[number]}


def spoke(number):
    return {"event": "sentence", "id": 10 + number}


def stopped(reason):
    return {"event": "stopped", "reason": reason}


def read(batch, *numbers, **fields):
    command = {"cmd": "read", "batch": batch, "language": None, "sentences": [sentence(n) for n in numbers]}
    command.update(fields)
    return command


def append(batch, *numbers):
    return {"cmd": "append", "batch": batch, "sentences": [sentence(n) for n in numbers]}


def marked(number):
    """The sentence of the front end with this number, marked as the start of a paragraph."""
    return dict(sentence(number), paragraph=True)


def handing(cmd, batch, *items):
    """A read or an append of these sentences, as `sentence` and `marked` give them."""
    command = {"cmd": cmd, "batch": batch, "sentences": list(items)}
    if cmd == "read":
        command["language"] = None
    return command


class Front:
    """The program on the other end of the bridge: writes commands, collects events."""

    def __init__(self, env):
        self.proc = subprocess.Popen([sys.executable, CLI, "bridge"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, env=env)
        self.events = queue.Queue()
        self.seen = []  # every event so far, in order
        self.errors = []  # lines of standard error
        self.threads = [threading.Thread(target=self._events, daemon=True),
                        threading.Thread(target=self._errors, daemon=True)]
        for thread in self.threads:
            thread.start()

    def _events(self):
        for raw in self.proc.stdout:
            try:
                event = json.loads(raw.decode("utf-8"))
            except ValueError:
                event = {"event": "NOT JSON", "line": raw.decode("utf-8", "replace")}
            self.events.put(event)
        self.events.put(None)

    def _errors(self):
        for raw in self.proc.stderr:
            self.errors.append(raw.decode("utf-8", "replace"))

    def send(self, command):
        self.send_raw((json.dumps(command) + "\n").encode("utf-8"))

    def send_raw(self, data):
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def get(self, timeout=10.0):
        """The next event; None when the bridge has ended."""
        try:
            event = self.events.get(timeout=timeout)
        except queue.Empty:
            raise AssertionError("no event within %s s; seen so far: %s; stderr: %s" % (timeout, self.seen, self.errors))
        if event is not None:
            self.seen.append(event)
        return event

    def expect(self, *wanted, **kwargs):
        """The next events are exactly these."""
        got = [self.get(**kwargs) for _ in wanted]
        if got != list(wanted):
            raise AssertionError("expected %s, got %s; seen so far: %s; stderr: %s" % (list(wanted), got, self.seen, self.errors))

    def quiet(self, seconds):
        """Nothing is written for this long."""
        try:
            event = self.events.get(timeout=seconds)
        except queue.Empty:
            return
        if event is not None:
            self.seen.append(event)
        raise AssertionError("an event came when none was due: %s; seen so far: %s" % (event, self.seen))

    def ends(self):
        """How many ends (finished or stopped) were written so far."""
        return len([event for event in self.seen if event.get("event") in ("finished", "stopped")])

    def finish(self, timeout=10.0):
        """Wait for the bridge to end and return its exit status. Its pipes are closed afterwards."""
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            code = self.proc.wait(timeout=timeout)
        finally:
            self.close()
        return code

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=5)
        for thread in self.threads:
            thread.join(timeout=5)
        for pipe in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                pipe.close()
            except OSError:
                pass


class BridgeCase(unittest.TestCase):
    """Starts nothing itself: a front end for each test that asks for one, in a private home."""

    SLEEP = "0.6"  # seconds the stand-in voice takes for each sentence

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.home = os.path.join(self.dir, "home")
        support.write_executable(os.path.join(self.dir, "say-stub"), support.STUB_SAY)
        support.write_config(self.dir)
        self.env = support.env_for(self.dir, sleep=self.SLEEP)
        self.fronts = []

    def tearDown(self):
        for front in self.fronts:
            front.close()
        support.stop_controllers(self.dir)
        self.tmp.cleanup()

    def start(self):
        front = Front(self.env)
        self.fronts.append(front)
        return front

    def control(self, payload, session=SESSION):
        """What a key, or another front end, says to the controller."""
        return support.request(self.dir, session, payload)

    def other_reading(self, reading_id, text, kind="final", session=SESSION):
        """Another front end adds a reading to the controller, as a coding agent adds a reply."""
        return self.control({"cmd": "enqueue", "text": text, "reading_id": reading_id, "voice": support.VOICE,
                             "rate": 204, "kind": kind}, session)

    def first_reading_of_another_front_end(self, session, reading_id, text, owner=False, first=None):
        """Another front end starts the controller of a session by adding a reading, as a coding agent does.

        `first` is its first sentence, when it has more than one: the one that is waited for."""
        code = ["from voice_companion import client, ownership"]
        if owner:
            code.append("ownership.is_owner(%r, '/work/alpha')" % session)
        code.append("client.enqueue(%r, %r, %r, %r, 204)" % (session, text, reading_id, support.VOICE))
        done = subprocess.run(support.python(*code), env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.wait_spoken(first or text)

    def spoken(self):
        return support.spoken(self.dir)

    def statuses(self, session=SESSION):
        return {entry["id"]: entry["status"] for entry in self.control({"cmd": "history"}, session)["history"]}

    def wait_spoken(self, text, timeout=8.0):
        self.assertTrue(support.wait_until(lambda: text in self.spoken(), timeout), "%r was not spoken: %s" % (text, self.spoken()))


class ReadingTest(BridgeCase):
    def test_hello_is_answered_and_no_controller_and_no_voice_is_started(self):
        front = self.start()
        front.send({"cmd": "hello", "client": "reader-mac", "version": "0.1"})
        front.expect(HELLO)
        front.quiet(0.5)
        control = os.path.join(self.home, "control")
        self.assertEqual(os.listdir(control) if os.path.isdir(control) else [], [])
        self.assertFalse(os.path.exists(os.path.join(self.dir, "say.log")))
        front.send({"cmd": "quit"})
        self.assertEqual(front.finish(), 0)
        self.assertEqual(front.errors, [])

    def test_the_vc_launcher_runs_it_with_the_same_pipes(self):
        # What an app starts: the `vc` script, which hands over to the right Python and then is the bridge.
        proc = subprocess.Popen([os.path.join(ROOT, "bin", "vc"), "bridge"], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env)
        try:
            out, err = proc.communicate(b'{"cmd":"hello","client":"reader-mac","version":"0.1"}\n{"cmd":"quit"}\n',
                                        timeout=30)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        self.assertEqual((proc.returncode, err), (0, b""))
        self.assertEqual(json.loads(out.decode("utf-8")), HELLO)

    def test_sentences_are_reported_in_order_and_the_reading_ends_with_one_finished(self):
        front = self.start()
        front.send(read(1, 0, 1, 2))
        front.expect(spoke(0), spoke(1), spoke(2), FINISHED)
        front.quiet(1.0)
        self.assertEqual(self.spoken(), TEXTS[:3])
        self.assertEqual(front.ends(), 1)

    def test_a_sentence_the_rules_leave_nothing_of_is_skipped_and_the_ones_around_it_are_reported(self):
        front = self.start()
        front.send({"cmd": "read", "batch": 1, "language": None, "sentences": [
            {"id": 1, "text": TEXTS[0]}, {"id": 2, "text": "---"}, {"id": 3, "text": "~~gone~~"},
            {"id": 4, "text": "..."}, {"id": 5, "text": "   "}, {"id": 6, "text": TEXTS[1]}]})
        front.expect({"event": "sentence", "id": 1}, {"event": "sentence", "id": 6}, FINISHED)
        self.assertEqual(self.spoken(), TEXTS[:2])

    def test_a_read_with_nothing_to_say_ends_at_once_and_starts_no_voice(self):
        front = self.start()
        front.send({"cmd": "read", "batch": 1, "language": None, "sentences": [
            {"id": 1, "text": "---"}, {"id": 2, "text": "~~gone~~"}]})
        front.expect(FINISHED)
        front.quiet(0.5)
        control = os.path.join(self.home, "control")
        self.assertEqual(os.listdir(control) if os.path.isdir(control) else [], [])

    def test_what_is_appended_waits_its_turn_behind_a_reply_that_came_first(self):
        # The bridge reads as final replies do: in the order the readings came. A reply that waits for
        # the batch that plays is read before the batch that is appended after it, which goes on after.
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        self.other_reading("reply", "A reply of another front end.")  # waits for its turn
        front.send(append(2, 2, 3))
        front.expect(spoke(1), spoke(2), spoke(3), FINISHED)
        self.assertEqual(self.spoken(), TEXTS[:2] + ["A reply of another front end."] + TEXTS[2:4])
        front.quiet(1.0)  # what another front end reads is none of its business
        self.assertEqual(front.ends(), 1)

    def test_a_sentence_that_comes_with_a_number_of_its_own_keeps_it(self):
        front = self.start()
        front.send({"cmd": "read", "batch": 1, "language": None, "sentences": [
            {"id": 7, "text": TEXTS[0]}, {"id": 1000000, "text": TEXTS[1]}, {"id": "s-3", "text": TEXTS[2]}]})
        front.expect({"event": "sentence", "id": 7}, {"event": "sentence", "id": 1000000},
                     {"event": "sentence", "id": "s-3"}, FINISHED)

    def test_the_reading_of_a_language_the_front_end_names_is_prepared_for_it(self):
        front = self.start()
        front.send({"cmd": "read", "batch": 1, "language": "JA", "sentences": [{"id": 1, "text": "こんにちは。"}]})
        front.expect({"event": "sentence", "id": 1}, FINISHED)
        front.send({"cmd": "read", "batch": 2, "language": 7, "sentences": [{"id": 2, "text": TEXTS[0]}]})
        event = front.get()
        self.assertEqual((event["event"], event["cmd"], event["batch"]), ("error", "read", 2))
        self.assertIn("language", event["message"])


class LabelTest(BridgeCase):
    """A block that is for the eyes is handed over as its label, and the voice names it as in a reply."""

    def table(self, identifier=20, name="table"):
        return {"id": identifier, "label": name}

    def test_a_label_is_said_where_its_block_stands_and_reported_with_its_id(self):
        front = self.start()
        front.send({"cmd": "read", "batch": 1, "language": None,
                    "sentences": [sentence(0), self.table(), sentence(1)]})
        front.expect(spoke(0), {"event": "sentence", "id": 20}, spoke(1), FINISHED)
        said = self.spoken()
        self.assertEqual(len(said), 3, said)
        self.assertEqual(said[0], TEXTS[0])
        # the label after a silence, with the hint the first few times; the silence after it leads the next sentence
        self.assertEqual(said[1], "[[slnc %d]] Table on screen. Pause if you want to look." % bridge.cues.BLOCK_LEAD_MS)
        self.assertEqual(said[2], "[[slnc %d]] %s" % (bridge.cues.BLOCK_SILENCE_MS, TEXTS[1]))
        self.assertEqual(front.ends(), 1)

    def test_the_hint_is_offered_with_the_first_label_of_a_reading_and_again_in_the_next_reading(self):
        front = self.start()
        front.send({"cmd": "read", "batch": 1, "language": None,
                    "sentences": [sentence(0), self.table(20), sentence(1)]})
        front.expect(spoke(0), {"event": "sentence", "id": 20})
        front.send({"cmd": "append", "batch": 2, "sentences": [self.table(21, "code"), sentence(2)]})
        front.expect(spoke(1), {"event": "sentence", "id": 21}, spoke(2), FINISHED)
        labels = [line for line in self.spoken() if "on screen" in line]
        self.assertEqual(len(labels), 2, labels)
        self.assertTrue(labels[0].endswith("Table on screen. Pause if you want to look."), labels)
        self.assertTrue(labels[1].endswith("Code on screen."), labels)  # the same reading: told once
        front.send({"cmd": "read", "batch": 3, "language": None, "sentences": [sentence(3), self.table(22), sentence(4)]})
        front.expect(spoke(3), {"event": "sentence", "id": 22}, spoke(4), FINISHED)
        self.assertTrue(self.spoken()[-2].endswith("Table on screen. Pause if you want to look."), self.spoken())

    def test_the_keys_do_not_stop_at_a_label(self):
        front = self.start()
        front.send({"cmd": "read", "batch": 1, "language": None,
                    "sentences": [sentence(0), self.table(), sentence(1), sentence(2)]})
        front.expect(spoke(0), {"event": "sentence", "id": 20}, spoke(1))
        front.send({"cmd": "back"})  # from the sentence after the label to the sentence before it
        front.expect(spoke(0))

    def test_a_label_in_a_language_that_has_no_words_for_it_is_left_out(self):
        front = self.start()
        front.send({"cmd": "read", "batch": 1, "language": "de", "sentences": [
            {"id": 1, "text": "Guten Tag."}, {"id": 2, "label": "table"}, {"id": 3, "text": "Auf Wiedersehen."}]})
        front.expect({"event": "sentence", "id": 1}, {"event": "sentence", "id": 3}, FINISHED)
        said = self.spoken()  # with the name of the German voice before each sentence
        self.assertEqual([line for line in said if line.endswith(".")], ["Guten Tag.", "Auf Wiedersehen."])
        self.assertFalse(any("screen" in line or "Tabelle" in line for line in said), said)

    def test_a_label_in_japanese_has_japanese_words(self):
        front = self.start()
        front.send({"cmd": "read", "batch": 1, "language": "ja", "sentences": [
            {"id": 1, "text": "こんにちは。"}, {"id": 2, "label": "table"}, {"id": 3, "text": "さようなら。"}]})
        front.expect({"event": "sentence", "id": 1}, {"event": "sentence", "id": 2}, {"event": "sentence", "id": 3}, FINISHED)
        said = [line for line in self.spoken() if "。" in line or "あります" in line]
        self.assertEqual(len(said), 3, said)
        self.assertIn("画面に表があります", said[1])

    def test_a_batch_of_labels_alone_is_said_and_ends_the_reading(self):
        # The controller takes no reading that is cues alone: the label is then said as a sentence, with no
        # event of its own, and the reading ends as any does.
        front = self.start()
        front.send(read(1, 0))
        front.expect(spoke(0))
        front.send({"cmd": "append", "batch": 2, "sentences": [self.table()]})
        front.expect(FINISHED)
        self.assertEqual(self.spoken(), [TEXTS[0], "Table on screen."])

    def test_a_label_that_is_none_and_one_with_a_text_are_refused(self):
        front = self.start()
        for item, word in (({"id": 2, "label": "picture"}, "label"), ({"id": 2, "label": 7}, "label"),
                           ({"id": 2, "label": "table", "text": "Cells."}, "one of them"),
                           ({"label": "table"}, "needs an id")):
            front.send({"cmd": "read", "batch": 1, "language": None, "sentences": [sentence(0), item]})
            event = front.get()
            self.assertEqual((event["event"], event["cmd"], event["batch"]), ("error", "read", 1), event)
            self.assertIn(word, event["message"])
        front.quiet(0.5)
        self.assertEqual(self.spoken(), [])  # a read that is refused starts nothing


class ParagraphTest(BridgeCase):
    """A sentence may begin a paragraph (protocol 10): the pause between two paragraphs stands before it."""

    PAUSE = "[[slnc 700]] "  # the pause the renderer writes between two paragraphs of a reply

    def test_a_marked_sentence_has_the_pause_before_it_and_the_first_one_of_a_read_has_none(self):
        front = self.start()
        front.send(handing("read", 1, marked(0), sentence(1), marked(2)))
        front.expect(spoke(0), spoke(1), spoke(2), FINISHED)
        self.assertEqual(self.spoken(), [TEXTS[0], TEXTS[1], self.PAUSE + TEXTS[2]])

    def test_the_first_sentence_of_an_append_may_begin_a_paragraph(self):
        front = self.start()
        front.send(read(1, 0))
        front.expect(spoke(0))
        front.send(handing("append", 2, marked(1), sentence(2)))
        front.expect(spoke(1), spoke(2), FINISHED)
        self.assertEqual(self.spoken(), [TEXTS[0], self.PAUSE + TEXTS[1], TEXTS[2]])

    def test_a_marked_label_keeps_its_own_silences(self):
        front = self.start()
        front.send(handing("read", 1, sentence(0), {"id": 20, "label": "table", "paragraph": True}, marked(1)))
        front.expect(spoke(0), {"event": "sentence", "id": 20}, spoke(1), FINISHED)
        said = self.spoken()
        # As without the mark: the label's silence before it, and its longer silence after it leads the next sentence.
        self.assertEqual(said[1], "[[slnc %d]] Table on screen. Pause if you want to look." % bridge.cues.BLOCK_LEAD_MS)
        self.assertEqual(said[2], "[[slnc %d]] %s" % (bridge.cues.BLOCK_SILENCE_MS, TEXTS[1]))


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


class TextEndTest(BridgeCase):
    """A text whose last batch the voice read to its end is `finished`, whatever a key skipped inside it."""

    SLEEP = "2"  # long enough to press a key in a sentence, short enough to reach the end

    def test_next_from_the_first_batch_into_the_second_still_ends_with_one_finished(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        front.send(append(2, 2))
        self.assertTrue(support.wait_until(lambda: len(self.statuses()) == 2, 5))
        now = time.time()
        self.control({"cmd": "next", "at": now})
        front.expect(spoke(1))
        self.control({"cmd": "next", "at": now + 0.5})  # from the last sentence of the first batch into the second
        front.expect(spoke(2), FINISHED)
        front.quiet(0.6)
        self.assertEqual(front.ends(), 1)
        self.assertEqual(list(self.statuses().values()), ["skipped", "played"])


class FastVoiceTest(BridgeCase):
    SLEEP = "0"  # a voice much faster than the bridge looks: about six times a second

    FRUITS = ["apples", "bananas", "cherries", "dates", "eggplants", "figs", "grapes", "honeydews", "kiwis", "lemons",
              "mangoes", "nectarines", "oranges", "papayas"]

    def test_every_sentence_is_reported_in_order_however_fast_the_voice_is(self):
        front = self.start()
        front.send({"cmd": "read", "batch": 1, "language": None,
                    "sentences": [{"id": 100 + number, "text": "I like %s." % fruit}
                                  for number, fruit in enumerate(self.FRUITS)]})
        front.expect(*[{"event": "sentence", "id": 100 + number} for number in range(len(self.FRUITS))], FINISHED)
        self.assertEqual(self.spoken(), ["I like %s." % fruit for fruit in self.FRUITS])
        self.assertEqual(front.ends(), 1)

    def test_an_append_that_comes_a_moment_after_everything_was_spoken_still_joins_the_reading(self):
        front = self.start()
        front.send(read(1, 0))
        front.expect(spoke(0))  # by now the voice has said it, and the end waits a moment for what may be on its way
        front.send(append(2, 1))
        front.expect(spoke(1), FINISHED)
        front.quiet(0.8)
        self.assertEqual(self.spoken(), TEXTS[:2])
        self.assertEqual(front.ends(), 1)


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


class SteeringTest(BridgeCase):
    """The controls of a front end of its own: pause, back, forward and speed, sent through the bridge."""

    SLEEP = "30"  # a sentence lasts until something moves the voice

    def rates(self):
        """The speed of every sentence the stand-in was given, in order."""
        try:
            lines = support.read(os.path.join(self.dir, "say.log")).splitlines()
        except OSError:
            return []
        return [int(lines[n + 1]) for n, line in enumerate(lines[:-1]) if line == "-r" and lines[n + 1].isdigit()]

    def test_the_hello_lists_what_the_bridge_takes(self):
        self.assertEqual(bridge.COMMANDS, ("hello", "read", "append", "pause", "resume", "toggle", "back",
                                           "forward", "rate", "pass", "key", "cue", "state", "stop", "quit"))
        self.assertEqual(bridge.CUES, ("nothing", "end"))  # the sounds a front end may ask for, listed in the hello
        self.assertEqual(bridge.LABELS, ("table", "code", "diagram", "formula"))  # the blocks it names, listed too
        # the number of the hello: 7 with one voice at a time, 8 with `cue end`, 9 with a label that carries its id,
        # 10 with a Play that no front end is asked about and the paragraph mark
        self.assertEqual(protocol.CONTROL, 10)

    def test_pause_resume_and_toggle_steer_the_voice_and_come_back_as_events(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        front.send({"cmd": "pause"})
        front.expect({"event": "paused"})
        front.send({"cmd": "resume"})
        front.expect({"event": "resumed"})
        front.send({"cmd": "toggle"})
        front.expect({"event": "paused"})
        front.send({"cmd": "toggle"})
        front.expect({"event": "resumed"})
        front.quiet(0.6)

    def test_back_and_forward_move_a_sentence_as_the_keys_do(self):
        front = self.start()
        front.send(read(1, 0, 1, 2))
        front.expect(spoke(0))
        front.send({"cmd": "forward"})
        front.expect(spoke(1))
        front.send({"cmd": "forward"})
        front.expect(spoke(2))
        front.send({"cmd": "back"})  # just after its start: the one before
        front.expect(spoke(1))
        front.quiet(0.5)

    def test_back_at_the_first_sentence_says_it_again_and_never_goes_into_the_reply_before_it(self):
        self.first_reading_of_another_front_end(SESSION, "reply", "A reply that came first.")
        front = self.start()
        front.send(read(1, 0, 1))  # takes the voice from the reply, which stays in the list before it
        front.expect(spoke(0))
        self.wait_spoken(TEXTS[0])
        self.assertEqual(list(self.statuses())[:1], ["reply"])
        front.send({"cmd": "back"})  # just after its start: the key would go into the reply
        self.assertTrue(support.wait_until(lambda: self.spoken().count(TEXTS[0]) == 2, 5), self.spoken())
        front.quiet(0.8)  # the reading goes on: no end, and the same sentence is not told twice
        self.assertEqual(self.spoken().count("A reply that came first."), 1)

    def test_forward_at_the_last_sentence_handed_over_goes_nowhere_and_then_into_what_is_appended(self):
        front = self.start()
        front.send(read(1, 0))
        front.expect(spoke(0))
        front.send({"cmd": "forward"})
        front.quiet(0.8)  # still reading: no end, and no other sentence
        front.send(append(2, 1))
        front.send({"cmd": "forward"})
        front.expect(spoke(1))

    def test_a_new_speed_is_taken_at_once_and_by_what_is_appended(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        self.wait_spoken(TEXTS[0])
        front.send({"cmd": "rate", "rate": 300})
        front.expect({"event": "rate", "rate": 300})
        self.assertTrue(support.wait_until(lambda: self.rates() == [204, 300], 5), self.rates())  # the sentence again
        front.send(append(2, 2))
        front.send({"cmd": "forward"})
        front.expect(spoke(1))
        self.wait_spoken(TEXTS[1])  # before the next step, which would cut it before the stand-in writes it
        front.send({"cmd": "forward"})
        front.expect(spoke(2))
        self.assertTrue(support.wait_until(lambda: self.rates() == [204, 300, 300, 300], 5),
                        support.read(os.path.join(self.dir, "say.log")))

    def test_the_speed_of_the_setting_is_the_normal_speed_times_the_multiple(self):
        # `vc speed 1.5x`: the hello keeps `rate`, the normal speed, and gains `speed`, the multiple. A read that names
        # no speed, and a `rate` of null, are said at the two together; a speed of its own is kept as it was given.
        support.write_config(self.dir, rate=200, speed=1.5)
        front = self.start()
        front.send({"cmd": "hello", "client": "reader-mac", "version": "0.1"})
        front.expect(dict(HELLO, rate=200, speed=1.5))
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        self.assertTrue(support.wait_until(lambda: self.rates() == [300], 5), self.rates())
        front.send({"cmd": "rate", "rate": 250})
        front.expect({"event": "rate", "rate": 250})
        front.send({"cmd": "rate", "rate": None})
        front.expect({"event": "rate", "rate": 300})
        # Held to the range, however the two come together.
        support.write_config(self.dir, rate=300, speed=2)
        front.send(read(2, 0, 1))
        front.expect({"event": "stopped", "reason": "replaced"}, spoke(0))
        self.assertTrue(support.wait_until(lambda: self.rates()[-1:] == [400], 5), self.rates())

    def test_a_read_may_carry_a_speed_of_its_own_held_to_the_range(self):
        front = self.start()
        front.send(read(1, 0, rate=1000))
        front.expect(spoke(0))
        self.assertTrue(support.wait_until(lambda: self.rates() == [400], 5), self.rates())
        front.send({"cmd": "rate", "rate": 10})
        front.expect({"event": "rate", "rate": 90})
        front.send({"cmd": "rate", "rate": None})  # back to the speed of the setting
        front.expect({"event": "rate", "rate": 204})

    def test_steering_with_nothing_being_read_is_an_error_and_a_bad_speed_is_refused(self):
        front = self.start()
        for name in ("pause", "resume", "toggle", "back", "forward", "rate"):
            front.send({"cmd": name, "rate": 250})
            event = front.get()
            self.assertEqual((event["event"], event.get("cmd")), ("error", name))
        front.send(read(1, 0, rate="fast"))
        event = front.get()
        self.assertEqual((event["event"], event.get("cmd")), ("error", "read"))
        front.quiet(0.5)  # nothing was started
        self.assertFalse(os.path.exists(os.path.join(self.dir, "say.log")))
        front.send(read(2, 0))
        front.expect(spoke(0))
        front.send({"cmd": "rate", "rate": True})
        event = front.get()
        self.assertEqual((event["event"], event.get("cmd")), ("error", "rate"))


class TitleTest(BridgeCase):
    """A `read` may say what is being read, in the front end's words: it is kept with the reading for the state."""

    SLEEP = "30"

    def record(self, session=SESSION):
        with open(os.path.join(self.home, "control", session + ".media.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def test_the_title_is_kept_with_the_reading_and_with_what_is_appended_to_it(self):
        front = self.start()
        front.send(read(1, 0, title="  Slack \n"))
        front.expect(spoke(0))
        self.assertEqual((self.record()["by"], self.record()["label"]), ("reader", "Slack"))
        front.send(append(2, 1))
        front.send({"cmd": "forward"})
        front.expect(spoke(1))
        self.assertEqual((self.record()["by"], self.record()["label"]), ("reader", "Slack"))
        front.send(read(3, 2))  # the next reading comes without one
        front.expect(stopped("replaced"), spoke(2))
        self.assertEqual((self.record()["by"], self.record()["label"]), ("reader", None))

    def test_a_title_that_is_no_text_is_refused_and_the_reading_going_on_is_left_alone(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        front.send(read(2, 2, title=7))
        error = front.get()
        self.assertEqual((error["event"], error["cmd"], error["batch"]), ("error", "read", 2))
        self.assertIn("title", error["message"])
        front.quiet(0.6)
        self.assertEqual(self.control({"cmd": "status"})["where"]["source"], 10)  # still in its first sentence


class StateTest(BridgeCase):
    """`state`: what the voice is doing now, as one object; and from then on every change of it."""

    SLEEP = "30"

    def states_until(self, front, sentence, timeout=10.0):
        """Read events until a `state` with this sentence comes. Return the sentences of the `state` events on the way."""
        seen, deadline = [], time.time() + timeout
        while time.time() < deadline:
            event = front.get(timeout=max(0.1, deadline - time.time()))
            if event is None:
                break
            if event.get("event") == "state":
                seen.append(event["sentence"])
                if event["sentence"] == sentence:
                    return seen
        self.fail("no state %r; seen: %s" % (sentence, front.seen))

    def test_it_is_answered_at_once_with_the_object_that_vc_state_prints_and_starts_nothing(self):
        front = self.start()
        front.send({"cmd": "state"})
        event = front.get()
        self.assertEqual(event, {"event": "state", "voice": "on", "sounding": None, "waiting": [], "speed": 1,
                                 "rate": 204, "sentence": "Ready."})
        printed = subprocess.run([sys.executable, CLI, "state", "--json"], env=self.env, capture_output=True,
                                 text=True, timeout=30)
        self.assertEqual(dict(json.loads(printed.stdout), event="state"), event)
        front.quiet(2.2)  # nothing changes, so nothing more is told
        control = os.path.join(self.home, "control")
        self.assertEqual(os.listdir(control) if os.path.isdir(control) else [], [])

    def test_a_front_end_that_asked_is_told_whenever_the_sentence_changes(self):
        front = self.start()
        front.send({"cmd": "state"})
        self.assertEqual(front.get()["sentence"], "Ready.")
        front.send(read(1, 0, 1, title="Slack", session="vc-say"))
        self.assertEqual(self.states_until(front, "Reading Slack."), ["Reading Slack."])
        front.send({"cmd": "pause"})
        self.assertEqual(self.states_until(front, "Paused: Slack."), ["Paused: Slack."])
        front.send({"cmd": "stop"})
        self.assertEqual(self.states_until(front, "Ready."), ["Ready."])
        self.assertEqual([event for event in front.seen if event["event"] == "state"][1]["sounding"],
                         {"session": "vc-say", "title": "Slack", "paused": False, "by": "reader"})

    def test_it_is_told_of_a_change_that_leaves_the_sentence_as_it_is(self):
        front = self.start()
        front.send({"cmd": "state"})
        self.assertEqual(front.get()["sentence"], "Ready.")
        front.send(read(1, 0, 1, title="Slack", session="vc-say"))
        self.states_until(front, "Reading Slack.")
        # A reply comes for another session and waits behind the reading: the sentence still names what sounds.
        done = subprocess.run(support.python(
            "from voice_companion import client",
            "client.enqueue('s-one', 'A reply that waits.', 'w1', %r, 204)" % support.VOICE),
            env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        deadline = time.time() + 10
        while time.time() < deadline:
            event = front.get(timeout=max(0.1, deadline - time.time()))
            if event is not None and event.get("event") == "state":
                break
        else:
            self.fail("no state after a reply came to wait; seen: %s" % front.seen)
        self.assertEqual(event["sentence"], "Reading Slack.")
        self.assertEqual([(row["session"], row["count"]) for row in event["waiting"]], [("s-one", 1)])

    def test_it_is_told_of_what_other_front_ends_read_too(self):
        done = subprocess.run(support.python("from voice_companion import standing",
                                             "standing.update('s-one', name='Alpha', state='working')"),
                              env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        front = self.start()
        front.send({"cmd": "state"})
        self.assertEqual(front.get()["sentence"], "Ready.")
        self.first_reading_of_another_front_end("s-one", "r1", "A reply of an agent. It goes on.", owner=True,
                                                first="A reply of an agent.")
        self.assertEqual(self.states_until(front, "Reading Alpha."), ["Reading Alpha."])
        self.assertEqual(front.seen[-1]["sounding"], {"session": "s-one", "title": "Alpha", "paused": False,
                                                      "by": "agent"})
        self.control({"cmd": "interrupt"}, "s-one")
        self.assertEqual(self.states_until(front, "Ready."), ["Ready."])
        self.assertEqual([event["event"] for event in front.seen], ["state"] * 3)  # and nothing else: not its reading

    def test_a_front_end_that_never_asks_is_never_told(self):
        front = self.start()
        front.send({"cmd": "hello", "client": "an-older-one", "version": "0.1"})
        front.expect(HELLO)
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        front.send({"cmd": "stop"})
        front.expect(stopped("stop"))
        front.quiet(2.5)

    def test_changes_are_told_at_most_about_once_a_second(self):
        front = self.start()
        front.send({"cmd": "state"})
        front.get()
        front.send(read(1, 0, 1, session="vc-say"))
        self.states_until(front, "Reading a selection.")
        told, ended = [time.time()], time.time() + 4.0
        pressed = 0
        while time.time() < ended:
            if pressed < 12 and time.time() >= told[0] + 0.2 * pressed:
                front.send({"cmd": "toggle"})  # the listener pauses and plays five times a second
                pressed += 1
            try:
                event = front.events.get(timeout=0.05)
            except queue.Empty:
                continue
            if event is not None and event.get("event") == "state":
                told.append(time.time())
        self.assertGreaterEqual(len(told), 2, "no change was told")
        gaps = [later - earlier for earlier, later in zip(told[1:], told[2:])]
        self.assertTrue(all(gap >= 0.8 for gap in gaps), gaps)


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


class FocusTest(BridgeCase):
    """A front end that names its own session reads there, and the takeover is not announced."""

    SLEEP = "0.1"

    def test_a_read_goes_to_the_front_ends_own_session_and_nothing_announces_it(self):
        self.first_reading_of_another_front_end("other", "first", "A first reply.")
        front = self.start()
        front.send({"cmd": "hello", "client": "test"})
        front.get()
        command = read(1, 0, 1)
        command["session"] = "vc-say"
        front.send(command)
        front.expect(spoke(0), spoke(1), FINISHED)
        self.assertFalse([t for t in self.spoken() if "VC focused" in t or "フォーカス" in t],
                         "the takeover was announced: %s" % self.spoken())
        history = support.request(self.dir, "vc-say", {"cmd": "history"})
        self.assertTrue(any(entry.get("status") == "played" for entry in history["history"]))


class StopTest(BridgeCase):
    SLEEP = "30"

    def test_stop_ends_its_own_reading_at_once_and_leaves_the_readings_of_others_alone(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        self.other_reading("reply", "A reply that waits.")
        front.send({"cmd": "stop"})
        front.expect(stopped("stop"), timeout=2.0)
        self.wait_spoken("A reply that waits.")  # it goes on at once
        self.assertEqual(self.control({"cmd": "status"})["current"]["id"], "reply")
        self.assertNotIn(TEXTS[1], self.spoken())
        statuses = self.statuses()
        self.assertEqual(sorted(statuses.values()), ["playing", "skipped"])
        # A second stop has nothing to end, and so says nothing: every read has one end.
        front.send({"cmd": "stop"})
        front.quiet(0.6)
        self.assertEqual(front.ends(), 1)

    def test_nothing_is_told_after_the_end_even_when_the_voice_had_moved_just_before_it(self):
        front = self.start()
        front.send(read(1, 0, 1, 2))
        front.expect(spoke(0))
        now = time.time()
        self.control({"cmd": "next", "at": now})  # two sentences the voice started and the bridge may not have looked at
        self.control({"cmd": "next", "at": now + 1})
        front.send({"cmd": "stop"})
        told = []
        while not told or told[-1].get("event") != "stopped":
            told.append(front.get())
        self.assertEqual(told[-1], stopped("stop"))
        self.assertTrue(all(event["event"] == "sentence" for event in told[:-1]), told)  # at most those two, before it
        front.quiet(0.8)

    def test_stop_ends_what_was_appended_and_still_waits_too(self):
        front = self.start()
        front.send(read(1, 0))
        front.expect(spoke(0))
        front.send(append(2, 1))
        self.other_reading("reply", "A reply that waits.")
        self.assertTrue(support.wait_until(lambda: self.control({"cmd": "status"})["queue"] == 2, 3))
        front.send({"cmd": "stop"})
        front.expect(stopped("stop"), timeout=2.0)
        self.wait_spoken("A reply that waits.")
        self.assertNotIn(TEXTS[1], self.spoken())  # the batch that was appended did not start, and never will
        self.assertEqual(sorted(self.statuses().values()), ["dropped", "playing", "skipped"])

    def test_a_read_takes_the_voice_from_another_front_end_as_vc_say_now_does(self):
        self.first_reading_of_another_front_end(SESSION, "busy", "Somebody else is speaking.")
        front = self.start()
        front.send(read(1, 0))
        front.expect(spoke(0))
        self.assertEqual(self.statuses()["busy"], "interrupted")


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


class OwnerTest(BridgeCase):
    """A session that has the voice, such as a coding agent's, is where the bridge reads."""

    # A reply with "interminably" in it lasts until it is cut off; any other text takes VC_SAY_SLEEP seconds.
    STUB = ("#!/bin/sh\nprintf '%s\\n' \"$@\" >> \"$VC_SAY_LOG\"\ntext=$(cat)\nprintf '%s\\n' \"$text\" >> \"$VC_SAY_LOG\"\n"
            "case \"$text\" in *interminably*) sleep 30 ;; *) sleep \"${VC_SAY_SLEEP:-0.1}\" ;; esac\n")

    def setUp(self):
        super().setUp()
        support.write_executable(os.path.join(self.dir, "say-stub"), self.STUB)

    def test_it_joins_the_session_that_has_the_voice_and_a_reply_of_that_session_comes_in_its_turn(self):
        self.first_reading_of_another_front_end("s-one", "r1", "A reply that is being read interminably.", owner=True)
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        # The bridge read in the controller of that session, taking the voice as `vc say --now` does.
        self.assertFalse(os.path.exists(os.path.join(self.home, "control", SESSION + ".pid")))
        self.assertEqual(self.control({"cmd": "status"}, "s-one")["where"]["reading"][:7], "bridge-")
        self.assertEqual(self.statuses("s-one")["r1"], "interrupted")
        # The agent's next reply is a final reading, and so is what the bridge reads: they go in the order
        # they came. The reply waits behind the reading that plays, and what the bridge appends after it
        # waits behind the reply.
        self.other_reading("r2", "The next reply of the agent.", session="s-one")
        front.send(append(2, 2))
        front.expect(spoke(1), spoke(2), FINISHED)
        self.assertEqual(self.spoken()[-4:], [TEXTS[0], TEXTS[1], "The next reply of the agent.", TEXTS[2]])
        front.quiet(0.8)

    def test_a_reading_left_in_a_controller_of_its_own_is_stopped_when_a_session_has_taken_the_voice(self):
        # While nobody had the voice, `vc say` read in a controller of its own. A session that starts takes a free
        # voice without stopping anything, and the bridge then stopped only that session and read beside the
        # reading left in the other one: two voices at once.
        self.first_reading_of_another_front_end(SESSION, "v1", "An article that is read interminably.")
        done = subprocess.run(support.python("from voice_companion import ownership",
                                             "ownership.is_owner('s-one', '/work/alpha')"),
                              env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        front = self.start()
        front.send(read(1, 0))
        front.expect(spoke(0), FINISHED)
        self.assertEqual(self.statuses()["v1"], "interrupted")
        self.assertEqual(self.control({"cmd": "status"})["current"], None)
        self.assertEqual([reading_id[:7] for reading_id in self.statuses("s-one")], ["bridge-"])  # where the voice is


class UnitTest(unittest.TestCase):
    """The parts of the bridge that need no controller. Nothing here reads a folder of Voice Companion."""

    def make(self):
        events = []
        return bridge.Bridge(events.append), events

    def handle(self, unit, command):
        raw = command if isinstance(command, bytes) else json.dumps(command).encode("utf-8")
        with contextlib.redirect_stderr(io.StringIO()) as written:
            unit.handle(raw)
        return written.getvalue()

    def quiet_state(self):
        return [mock.patch.object(bridge.state, "is_disabled", return_value=False),
                mock.patch.object(bridge.state, "load_config", return_value={"languages": True})]

    def test_a_read_that_fails_in_a_way_nobody_foresaw_still_gets_its_end(self):
        unit, events = self.make()
        patches = self.quiet_state() + [mock.patch.object(bridge.say, "stop", return_value=False),
                                        mock.patch.object(bridge.say, "target_session", side_effect=RuntimeError("boom"))]
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            written = self.handle(unit, read(1, 0))
        self.assertEqual([event["event"] for event in events], ["error", "stopped"])
        self.assertEqual((events[0]["cmd"], events[0]["batch"], events[1]["reason"]), ("read", 1, "interrupted"))
        self.assertIn("RuntimeError", written)
        self.assertNotEqual(unit.phase, "reading")

    def test_a_sentence_the_rules_cannot_take_is_skipped_and_the_rest_is_read(self):
        unit, events = self.make()
        with mock.patch.object(bridge.prepare, "prepare", side_effect=[RuntimeError("rules"), "Fine."]), \
                contextlib.redirect_stderr(io.StringIO()):
            segments = unit._segments([(1, "a", None, False), (2, "b", None, False)], "en", "en", {})
        self.assertEqual(segments, [{"text": "Fine.", "source": 2}])

    def test_a_paragraph_mark_is_true_false_or_none_and_anything_else_names_the_sentence(self):
        unit, events = self.make()
        found = unit._sentences({"sentences": [marked(0), dict(sentence(1), paragraph=False), dict(sentence(2), paragraph=None),
                                               sentence(3), {"id": 20, "label": "table", "paragraph": True}]})
        self.assertEqual([mark for _identifier, _text, _label, mark in found], [True, False, False, False, True])
        for value in ("yes", "true", 1, 0, [], {}):
            for item in (dict(sentence(1), paragraph=value), {"id": 20, "label": "table", "paragraph": value}):
                self.handle(unit, {"cmd": "read", "batch": 1, "language": None, "sentences": [sentence(0), item]})
                self.handle(unit, {"cmd": "append", "batch": 2, "sentences": [item]})
        self.assertEqual(len(events), 24)
        self.assertEqual({(event["event"], event["message"]) for event in events[0::2]},
                         {("error", "sentence 2: paragraph must be true or false")})
        self.assertEqual({(event["event"], event["message"]) for event in events[1::2]},
                         {("error", "sentence 1: paragraph must be true or false")})
        self.assertEqual(unit.phase, "none")  # refused before anything was read

    def test_a_mark_goes_to_the_next_sentence_said_and_never_to_the_first_of_a_read(self):
        unit, _events = self.make()
        with mock.patch.object(bridge.prepare, "prepare", side_effect=lambda text, *rest: text):
            first = unit._segments([(1, "One.", None, True), (2, "", "table", True), (3, "Two.", None, False),
                                    (4, "...", None, True)], "en", "en", {}, starts=True)
            later = unit._segments([(5, "Three.", None, False), (6, "Four.", None, True)], "en", "en", {})
            unit.marked = True
            again = unit._segments([(7, "Five.", None, False)], "en", "en", {}, starts=True)
        # Not on the first sentence of a read; from the label, which keeps its own silences, to the sentence after it.
        self.assertEqual([segment.get("paragraph") for segment in first], [None, None, True])
        self.assertEqual((first[1]["before"], first[1]["after"]), (bridge.cues.BLOCK_LEAD_MS, bridge.cues.BLOCK_SILENCE_MS))
        # A sentence the rules leave nothing of passes its mark on, also to the next batch.
        self.assertEqual([segment.get("paragraph") for segment in later], [True, True])
        self.assertEqual(again, [{"text": "Five.", "source": 7}])  # a new read starts with no mark left over
        self.assertFalse(unit.marked)

    def test_a_reading_goes_as_a_final_reply_and_only_an_answer_that_took_it_counts(self):
        unit, _events = self.make()
        answers = iter([{"ok": True, "added": True}, {"ok": False, "error": "disabled", "added": False},
                        {"ok": False, "error": "timed out", "unanswered": True, "added": False},
                        {"ok": True, "added": False, "why": "held"}])
        sent = []

        def enqueue(*args, **kwargs):
            sent.append(kwargs)
            return next(answers)

        with mock.patch.object(bridge.client, "enqueue", side_effect=enqueue), \
                mock.patch.object(bridge.client, "is_available", return_value=True):
            results = [unit._add("s", [{"text": "Hello.", "source": 1}], "Voice", 200, "en") for _ in range(4)]
        # A final reply is in the list, which is where the bridge learns the fate of its readings (_settle).
        self.assertEqual([kwargs["kind"] for kwargs in sent], ["final"] * 4)
        self.assertEqual([identifier is not None for identifier, _why in results], [True, False, True, False])
        self.assertEqual(results[1][1], "disabled")  # a controller that answered no did not take it
        self.assertEqual(results[3][1], "a microphone is in use, and nothing is read while it is")

    def test_an_append_names_the_reading_it_goes_on_from_and_a_read_names_none(self):
        unit, _events = self.make()
        sent = []

        def enqueue(*args, **kwargs):
            sent.append(kwargs)
            return {"ok": True, "added": True}

        unit.phase, unit.session, unit.ids = "reading", "s", ["bridge-1", "bridge-2"]
        unit.language = unit.voice_language = "en"
        with contextlib.ExitStack() as stack:
            for patch in self.quiet_state():
                stack.enter_context(patch)
            stack.enter_context(mock.patch.object(bridge.client, "enqueue", side_effect=enqueue))
            self.handle(unit, append(2, 1))
            unit._add("s", [{"text": "Hello.", "source": 1}], "Voice", 200, "en")
        # A replay of the reading it goes on from gives way to anything new, but not to the rest of its text.
        self.assertEqual([kwargs.get("continues") for kwargs in sent], ["bridge-2", None])
        self.assertEqual(len(unit.ids), 3)

    def test_a_key_is_sent_in_the_words_of_the_media_keys_to_the_session_the_keys_act_on(self):
        unit, events = self.make()
        sent = []

        def command(session, name, **fields):
            sent.append((session, name, sorted(fields)))
            return {"ok": True}

        with contextlib.ExitStack() as stack:
            for patch in self.quiet_state():
                stack.enter_context(patch)
            stack.enter_context(mock.patch.object(bridge.sounding, "key_session", return_value="s-one"))
            stack.enter_context(mock.patch.object(bridge.ownership, "owner", return_value="s-two"))
            stack.enter_context(mock.patch.object(bridge.client, "is_available", return_value=True))
            stack.enter_context(mock.patch.object(bridge.client, "command", side_effect=command))
            for name in ("play", "previous", "next", "stop"):
                self.handle(unit, {"cmd": "key", "name": name})
        # Play says that no front end that takes the key is to be asked: this one pressed it (Controller._play_unasked).
        self.assertEqual(sent, [("s-one", "toggle", ["ask"]), ("s-one", "previous", ["at"]), ("s-one", "next", ["at"]),
                                ("s-one", "interrupt", [])])
        self.assertEqual(events, [])

    def test_a_cue_goes_to_the_controller_that_read_the_text_for_the_end_and_where_a_key_goes_for_the_other(self):
        unit, events = self.make()
        unit.session = "s-read"  # the controller that read the text keeps the voice for a moment after it
        sent = []
        with contextlib.ExitStack() as stack:
            for patch in self.quiet_state():
                stack.enter_context(patch)
            stack.enter_context(mock.patch.object(bridge.sounding, "key_session", return_value="s-key"))
            stack.enter_context(mock.patch.object(bridge.ownership, "owner", return_value=None))
            available = stack.enter_context(mock.patch.object(bridge.client, "is_available", return_value=True))
            stack.enter_context(mock.patch.object(bridge.client, "command",
                                                  side_effect=lambda session, cmd, **f: sent.append((session, cmd, f)) or {}))
            for name in ("end", "nothing"):
                self.handle(unit, {"cmd": "cue", "name": name})
            available.side_effect = lambda session: session != "s-read"  # that controller has left
            self.handle(unit, {"cmd": "cue", "name": "end"})
        self.assertEqual(sent, [("s-read", "cue", {"name": "end"}), ("s-key", "cue", {"name": "nothing"}),
                                ("s-key", "cue", {"name": "end"})])
        self.assertEqual(events, [])

    def test_a_cue_with_a_name_the_bridge_does_not_take_is_an_error_and_a_voice_that_is_off_plays_nothing(self):
        unit, events = self.make()
        with contextlib.ExitStack() as stack:
            for patch in self.quiet_state():
                stack.enter_context(patch)
            command = stack.enter_context(mock.patch.object(bridge.client, "command"))
            for name in ("arrived", "tink", None, ["end"], 3):
                self.handle(unit, {"cmd": "cue", "name": name})
        self.assertEqual([(event["event"], event["cmd"]) for event in events], [("error", "cue")] * 5)
        self.assertEqual(events[0]["message"], "cue takes one of: nothing, end")
        command.assert_not_called()
        unit, events = self.make()
        with mock.patch.object(bridge.state, "is_disabled", return_value=True), \
                mock.patch.object(bridge.client, "command") as command:
            for name in bridge.CUES:
                self.handle(unit, {"cmd": "cue", "name": name})
        self.assertEqual(events, [])
        command.assert_not_called()

    def test_a_key_goes_to_a_controller_that_runs_and_only_play_and_next_start_one(self):
        unit, _events = self.make()
        started, sent = [], []
        with contextlib.ExitStack() as stack:
            for patch in self.quiet_state():
                stack.enter_context(patch)
            stack.enter_context(mock.patch.object(bridge.state, "speech_rate", return_value=204))
            stack.enter_context(mock.patch.object(bridge.sounding, "key_session", return_value="gone"))
            stack.enter_context(mock.patch.object(bridge.ownership, "owner", return_value="s-two"))
            available = stack.enter_context(mock.patch.object(bridge.client, "is_available",
                                                              side_effect=lambda session: session == "s-two"))
            stack.enter_context(mock.patch.object(bridge.client, "ensure_controller",
                                                  side_effect=lambda session, *more: started.append(session) or True))
            stack.enter_context(mock.patch.object(bridge.client, "command",
                                                  side_effect=lambda session, name, **f: sent.append((session, name)) or {}))
            self.handle(unit, {"cmd": "key", "name": "stop"})  # the session the keys act on has no controller
            self.assertEqual((sent, started), ([("s-two", "interrupt")], []))  # the session with the voice has one
            available.side_effect = lambda session: False
            for name in ("stop", "previous"):
                self.handle(unit, {"cmd": "key", "name": name})
            self.assertEqual((len(sent), started), (1, []))  # nothing runs: nothing to stop or to go back in
            for name in ("play", "next"):
                self.handle(unit, {"cmd": "key", "name": name})
        self.assertEqual(started, ["s-two", "s-two"])
        self.assertEqual(sent[1:], [("s-two", "toggle"), ("s-two", "next")])

    def following(self, phase="reading"):
        unit, events = self.make()
        unit.ids, unit.session, unit.phase = ["a"], "s", phase
        return unit, events

    def look(self, unit, status, history=None, disabled=False, at=None, voice=None, asked=True):
        """One look of the bridge at a controller that answers with `status` (and `history`), at a moment of a made-up clock.

        `voice` is the session whose controller has the one voice, for the look that asks (see sounding.py),
        and `asked` whether the listener's own action took it for that controller."""
        answers = {"status": status, "history": {"history": history or []}}
        clock = mock.patch.object(bridge.time, "monotonic", return_value=at if at is not None else 0.0)

        def took(session=None):
            return bool(voice and voice != session and asked)

        with clock, mock.patch.object(unit, "_ask", side_effect=lambda payload: answers[payload["cmd"]]), \
                mock.patch.object(bridge.state, "is_disabled", return_value=disabled), \
                mock.patch.object(bridge.sounding, "holder", return_value=voice), \
                mock.patch.object(bridge.sounding, "took", side_effect=took):
            unit.poll()

    def where(self, source, paused=False, reading="a"):
        return {"reading": reading, "chunk": 0, "chunks": 1, "source": source, "paused": paused}

    def test_the_trail_tells_every_sentence_in_order_and_the_look_at_where_adds_nothing_it_has_told(self):
        unit, events = self.following()
        self.look(unit, {"where": self.where(7), "moves": 3, "trail": [[1, "a", 5], [2, "a", 6], [3, "a", 7]]})
        self.assertEqual(events, [{"event": "sentence", "id": 5}, {"event": "sentence", "id": 6}, {"event": "sentence", "id": 7}])
        self.assertEqual(unit.moves, 3)
        self.look(unit, {"where": self.where(7), "moves": 3, "trail": []})
        self.look(unit, {"where": self.where(7), "moves": 4, "trail": [[4, "a", 7]]})  # the same sentence started again
        self.assertEqual(len(events), 3)
        self.look(unit, {"where": self.where(5), "moves": 5, "trail": [[5, "a", 5]]})
        self.assertEqual(events[-1], {"event": "sentence", "id": 5})  # a key took it back

    def test_without_a_trail_the_look_at_where_is_enough(self):
        unit, events = self.following()
        self.look(unit, {"where": self.where(9)})
        self.look(unit, {"where": self.where(9)})
        self.look(unit, {"where": self.where(10)})
        self.assertEqual(events, [{"event": "sentence", "id": 9}, {"event": "sentence", "id": 10}])

    def test_the_trail_names_other_readings_too_and_only_ours_are_told(self):
        unit, events = self.following()
        self.look(unit, {"where": self.where(1), "moves": 2, "trail": [[1, "other", 77], [2, "a", 1]]})
        self.assertEqual(events, [{"event": "sentence", "id": 1}])

    def test_paused_comes_after_the_sentence_it_belongs_to_and_resumed_before_the_next_one(self):
        unit, events = self.following()
        self.look(unit, {"where": self.where(1, paused=True), "moves": 1, "trail": [[1, "a", 1]]})
        self.assertEqual([event["event"] for event in events], ["sentence", "paused"])
        self.look(unit, {"where": self.where(2), "moves": 2, "trail": [[2, "a", 2]]})
        self.assertEqual([event["event"] for event in events], ["sentence", "paused", "resumed", "sentence"])
        self.look(unit, {"where": self.where(2), "moves": 3, "trail": [[3, "a", 2]]})
        self.assertEqual(len(events), 4)  # the same sentence again, and not paused: nothing to say

    def test_a_sentence_of_ours_after_the_end_is_the_voice_coming_back_and_the_end_is_written_again(self):
        unit, events = self.following(phase="finished")
        unit.last = None
        self.look(unit, {"where": self.where(3), "moves": 1, "trail": [[1, "a", 3]]})
        self.assertEqual((unit.phase, events), ("reading", [{"event": "sentence", "id": 3}]))
        self.look(unit, {"where": None, "moves": 1, "trail": []}, history=[{"id": "a", "status": "played"}], at=1.0)
        self.look(unit, {"where": None, "moves": 1, "trail": []}, history=[{"id": "a", "status": "played"}], at=1.5)
        self.assertEqual(events[-1], FINISHED)

    def settled(self, fates, where=None, disabled=False, error=None, ticks=(0.0, 0.2, 0.4), voice=None, asked=True,
                last=None):
        """What the bridge writes when it looks at moments `ticks` and finds the voice out of its readings.

        `last` is the (reading, sentence) told last, when one was."""
        unit, events = self.following()
        unit.ids = ["r%d" % number for number in range(len(fates))]
        unit.last = last
        history = [{"id": "r%d" % number, "status": fate} for number, fate in enumerate(fates) if fate is not None]
        status = {"where": where, "error": error}
        for tick in ticks:
            self.look(unit, status, history=history, disabled=disabled, at=tick, voice=voice, asked=asked)
        return events

    def test_the_end_of_a_reading_waits_a_moment_for_an_append_that_may_be_on_its_way(self):
        self.assertEqual(self.settled(["played"], ticks=(0.0, 0.2)), [])
        self.assertEqual(self.settled(["played"], ticks=(0.0, 0.2, 0.4)), [FINISHED])
        self.assertEqual(self.settled(["played", "played"]), [FINISHED])
        self.assertEqual(self.settled([None]), [FINISHED])  # a reading the history has dropped is long since read

    def test_a_text_whose_last_batch_was_read_to_its_end_is_finished_whatever_a_key_skipped_on_the_way(self):
        # Next pressed from one batch into the next leaves the earlier one skipped, or interrupted by a replay.
        for fates in (["skipped", "played"], ["interrupted", "played"], ["skipped", "dropped", "played"]):
            last = ("r%d" % (len(fates) - 1), 7)  # the last sentence told was in the last batch
            self.assertEqual(self.settled(fates, last=last), [FINISHED], fates)
            self.assertEqual(self.settled(fates, last=last, where=self.where(1, reading="other")), [FINISHED], fates)
        # The voice came back into an earlier batch after the end, and the text was left there: a stop, as before.
        self.assertEqual(self.settled(["interrupted", "played"], last=("r0", 3)), [stopped("interrupted")])
        self.assertEqual(self.settled(["skipped", "played"]), [stopped("interrupted")])  # nothing told: as before
        # A batch that failed is a failure, whatever came after it; and the switch is the reason when it is off.
        events = self.settled(["failed", "played"], last=("r1", 7), ticks=(0.0,))
        self.assertEqual([event["event"] for event in events], ["error", "stopped"])
        self.assertEqual(self.settled(["skipped", "interrupted"], last=("r1", 7), disabled=True, ticks=(0.0,)),
                         [stopped("off")])

    def test_the_end_of_a_reading_asks_the_controller_for_no_sound(self):
        # Only the front end knows that its text has ended: it sends a new read right after `finished` when it goes on.
        with mock.patch.object(bridge.client, "command") as command:
            self.assertEqual(self.settled(["played"]), [FINISHED])
        command.assert_not_called()

    def test_a_reading_that_waits_or_is_heard_over_is_not_over(self):
        for fates in (["queued"], ["playing"], ["replaying"], ["played", "queued"], ["interrupted", "playing"]):
            self.assertEqual(self.settled(fates, ticks=(0.0, 0.2, 0.4, 5.0)), [], fates)

    def test_a_reading_cut_short_is_replaced_when_another_reading_has_the_voice_and_interrupted_when_none_does(self):
        another = self.where(1, reading="other")
        for fates in (["interrupted"], ["skipped"], ["dropped"], ["played", "interrupted"]):
            self.assertEqual(self.settled(fates, where=another, ticks=(0.0,)), [stopped("replaced")], fates)
            self.assertEqual(self.settled(fates, ticks=(0.0, 0.2)), [], fates)  # it may be about to be replaced
            self.assertEqual(self.settled(fates), [stopped("interrupted")], fates)

    def test_a_reading_cut_short_is_replaced_when_the_listener_took_the_voice_for_another_session(self):
        # One voice at a time: a reading that took the voice in another controller ended this one.
        for fates in (["interrupted"], ["played", "dropped"]):
            self.assertEqual(self.settled(fates, ticks=(0.0,), voice="another"), [stopped("replaced")], fates)
            self.assertEqual(self.settled(fates, voice="s"), [stopped("interrupted")], fates)  # its own session has it
            # A reading that had only waited there, and is said now that this one was stopped, took nobody's place.
            self.assertEqual(self.settled(fates, voice="another", asked=False), [stopped("interrupted")], fates)
        self.assertEqual(self.settled(["played"], voice="another"), [FINISHED])  # it had finished before

    def test_the_master_switch_is_the_reason_whatever_else_speaks(self):
        self.assertEqual(self.settled(["interrupted"], disabled=True, ticks=(0.0,)), [stopped("off")])
        self.assertEqual(self.settled(["interrupted"], where=self.where(1, reading="other"), disabled=True, ticks=(0.0,)),
                         [stopped("off")])
        self.assertEqual(self.settled(["played"], disabled=True), [FINISHED])  # it had finished before it was off

    def test_a_reading_that_failed_is_told_with_the_reason_the_controller_gave(self):
        events = self.settled(["failed"], error={"message": "Voice not found."}, ticks=(0.0,))
        self.assertEqual([event["event"] for event in events], ["error", "stopped"])
        self.assertIn("Voice not found.", events[0]["message"])
        self.assertEqual(events[1], stopped("interrupted"))

    def test_what_may_name_a_sentence(self):
        for value in (1, 0, -4, 2.5, "a", "", 10 ** 30):
            self.assertTrue(bridge._is_id(value), repr(value))
        for value in (True, False, None, [1], {"a": 1}, float("nan"), float("inf")):
            self.assertFalse(bridge._is_id(value), repr(value))

    def test_what_is_left_to_say(self):
        for words in ("Hello.", "[[slnc 300]] Hello", "7", "こんにちは。", "Ünïcode"):
            self.assertTrue(bridge._speakable(words), words)
        for words in ("", "   ", "...", "[[slnc 300]]", "[[slnc 300]] ... [[slnc 50]]", "- -", None):
            self.assertFalse(bridge._speakable(words), repr(words))

    def test_a_language_is_written_as_the_voices_know_it(self):
        self.assertEqual([bridge._language(value) for value in ("en", "JA", "zh-hant", "zh_Hant", "en-gb", " es ")],
                         ["en", "ja", "zh-Hant", "zh-Hant", "en-GB", "es"])
        for value in ("", "e", "english", "en-", "12", "en-GB-x"):
            self.assertIsNone(bridge._language(value), value)

    def test_lines_are_read_whole_whatever_the_size_of_the_pieces_they_come_in(self):
        read_end, write_end = os.pipe()
        try:
            lines = bridge._Lines(read_end)
            self.assertEqual(lines.wait(0.01), [])  # nothing yet, and no waiting for it
            os.write(write_end, b'{"a":1}\n{"b":"')
            self.assertEqual(lines.wait(1.0), [b'{"a":1}'])
            os.write(write_end, "\u00e9\u3053".encode("utf-8")[:3])  # a character cut in two by the pipe
            self.assertEqual(lines.wait(1.0), [])
            os.write(write_end, "\u00e9\u3053".encode("utf-8")[3:] + b'"}\n\nx')
            self.assertEqual(lines.wait(1.0), ['{"b":"\u00e9\u3053"}'.encode("utf-8"), b""])
            self.assertFalse(lines.eof)
            os.close(write_end)
            write_end = None
            self.assertEqual(lines.wait(1.0), [b"x"])  # the last line needs no end
            self.assertTrue(lines.eof)
            self.assertEqual(lines.wait(1.0), [])
        finally:
            os.close(read_end)
            if write_end is not None:
                os.close(write_end)

    def test_events_are_one_line_of_ascii_each_and_a_closed_pipe_is_closed(self):
        read_end, write_end = os.pipe()
        try:
            bridge._writer(write_end)({"event": "sentence", "id": "s\u2028\u00e9"})
            line = os.read(read_end, 4096)
            self.assertEqual(line, b'{"event":"sentence","id":"s\\u2028\\u00e9"}\n')
            os.close(read_end)
            read_end = None
            with self.assertRaises(bridge.Closed):
                bridge._writer(write_end)({"event": "finished"})
        finally:
            os.close(write_end)
            if read_end is not None:
                os.close(read_end)


if __name__ == "__main__":
    unittest.main()
