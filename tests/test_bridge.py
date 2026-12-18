#!/usr/bin/env python3
"""`vc bridge`: a program that reads on its own hands over sentences and is told where the voice is.

Here: reading, the labels of blocks, paragraphs, the end of a text, a fast voice, and the parts of
the bridge without a process. The other parts are test_bridge_keys, _steering and _ends; the
harness, and how nothing here makes a sound, is in bridge_support.py.
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bridge_support import (  # noqa: E402
    BridgeCase, FINISHED, HELLO, TEXTS, append, handing,
    marked, read, sentence, spoke, stopped,
)
import support  # noqa: E402
from voice_companion import bridge  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: `vc bridge` through
# the launcher.
REACHES = ["bin/vc", "bin/vc-python", "voice_companion/cli.py"]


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
        self.assertEqual(self.statuses(), {})  # both batches left the list when the text ended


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

        def command(session, name, timeout=2.0, **fields):  # how long it waits is not what is sent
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

    def test_the_end_of_a_reading_ends_its_readings_in_the_controller_and_asks_no_sound(self):
        # Only the front end knows that its text has ended: it sends a new read right after `finished` when it goes on.
        # The bridge never asks for the `end` sound. It does tell the controller that its reading is over, so that
        # a reader's reading leaves the list.
        with mock.patch.object(bridge.client, "command") as command:
            self.assertEqual(self.settled(["played"]), [FINISHED])
        command.assert_called_once_with("s", "end", readings=["r0"])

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

if sys.platform == "win32":  # skipped on Windows, for the reason given
    import unittest as _win_unittest
    _win_skip = _win_unittest.skip("needs a POSIX shell (the voice stand-ins are /bin/sh scripts) and POSIX signals")
    for _win_name, _win_value in list(globals().items()):
        if (isinstance(_win_value, type) and issubclass(_win_value, _win_unittest.TestCase)
                and _win_value is not _win_unittest.TestCase):
            globals()[_win_name] = _win_skip(_win_value)
