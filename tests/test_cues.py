#!/usr/bin/env python3
"""Cues: the words, the hints that fade, the estimate of speaking time, and the segments of a reading."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from voice_companion import cues  # noqa: E402
from voice_companion import prepare  # noqa: E402
from voice_companion import state  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: nothing of ours; the system's `say`
# writes a file.
REACHES = []

DAY = 86400.0


class WordsTest(unittest.TestCase):
    def test_labels_in_each_language(self):
        # The labels of the rulebook's blocks. The labels of the parts of a reply are
        # the words of the front end that reads replies, and live in the plugin.
        expected = {
            "en": ["Table on screen.", "Code on screen.", "Diagram on screen.", "Formula on screen."],
            "ja": ["画面に表があります。", "画面にコードがあります。", "画面に図があります。", "画面に数式があります。"],
            "zh": ["屏幕上有表格。", "屏幕上有代码。", "屏幕上有图表。", "屏幕上有公式。"],
            "es": ["Tabla en pantalla.", "Código en pantalla.", "Diagrama en pantalla.", "Fórmula en pantalla."],
        }
        for language, labels in expected.items():
            self.assertEqual([cues.label(name, language) for name in cues.LABELS], labels, language)

    def test_the_tag_of_a_voice_finds_the_words(self):
        for tag in ("en", "en-US", "en_GB", "EN"):
            self.assertEqual(cues.label("table", tag), "Table on screen.", tag)
        self.assertEqual(cues.label("table", "ja-JP"), "画面に表があります。")
        for tag in ("zh", "zh-CN", "zh-Hans"):
            self.assertEqual(cues.label("table", tag), "屏幕上有表格。", tag)
        for tag in ("es", "es-ES", "es-MX"):
            self.assertEqual(cues.label("table", tag), "Tabla en pantalla.", tag)

    def test_a_language_without_cue_words_gets_no_cues(self):
        # Traditional Chinese is not Simplified: its words are not these.
        for tag in ("zh-Hant", "zh-TW", "fr", "de", "ko", "ru", "", None):
            for name in cues.LABELS:
                self.assertEqual(cues.label(name, tag), "", (tag, name))
            for name in cues.HINTS:
                self.assertEqual(cues.hint(name, tag), "", (tag, name))
        self.assertEqual(cues.label("nonsense", "en"), "")

    def test_the_parts_of_an_agent_reply_are_not_the_engines_labels(self):
        # The words brief, detail, update and final belong to the front end that
        # reads agent replies; the engine knows only the labels of its blocks.
        for name in ("brief", "detail", "update", "final"):
            self.assertEqual(cues.label(name, "en"), "", name)
            self.assertEqual(prepare.cue(name, "en"), [], name)

    def test_the_duration_is_said_from_a_minute_on(self):
        cases = {
            None: "", 0: "", 59: "", 60: ", about one minute",
            89: ", about one minute", 90: ", about two minutes", 130: ", about two minutes",
            600: ", about ten minutes", 720: ", about 12 minutes",
        }
        for seconds, expected in cases.items():
            self.assertEqual(cues.duration("en", seconds), expected, seconds)
        self.assertEqual(cues.duration("ja", 130), "、約2分")
        self.assertEqual(cues.duration("zh", 130), "，约2分钟")
        self.assertEqual(cues.duration("es", 60), ", un minuto")
        self.assertEqual(cues.duration("es", 130), ", unos 2 minutos")
        self.assertEqual(cues.duration("es", 720), ", unos 12 minutos")
        # A front end composes its own label: its word, the duration, the stop.
        self.assertEqual("Answer" + cues.duration("en", 130) + ".", "Answer, about two minutes.")
        self.assertEqual("Answer" + cues.duration("en", 59) + ".", "Answer.")

    def test_the_two_hints(self):
        # One press of the next key goes to the next sentence and two go to the next reading,
        # so the hint to skip says twice. It must stay true for the keys as they are.
        self.assertEqual(cues.hint("skip", "en"), "Press next twice to skip.")
        self.assertEqual(cues.hint("skip", "ja"), "次へを2回押すと、スキップできます。")
        self.assertEqual(cues.hint("skip", "zh"), "按两次“下一个”可以跳过。")
        self.assertEqual(cues.hint("skip", "es"), "Pulsa Siguiente dos veces para saltar.")
        self.assertEqual(cues.hint("pause", "en"), "Pause if you want to look.")
        self.assertEqual(cues.hint("pause", "es"), "Pausa si quieres mirar.")
        for language in ("ja", "zh"):
            self.assertTrue(cues.hint("pause", language))
        self.assertEqual(cues.hint("label", "en"), "")

    def test_joined_sentences_are_spaced_as_the_language_is_written(self):
        self.assertEqual(cues.join("Table on screen.", "Pause if you want to look.", "en"),
                         "Table on screen. Pause if you want to look.")
        self.assertEqual(cues.join("概要。", "見たいときは一時停止してください。", "ja"),
                         "概要。見たいときは一時停止してください。")
        self.assertEqual(cues.join("A.", "", "en"), "A.")

    def test_no_word_carries_a_control_sequence(self):
        everything = []
        self.assertEqual(sorted(cues.WORDS), ["es", "ja", "zh"])  # English comes from the word list
        for language in ("en", "ja", "zh", "es"):
            for name in cues.LABELS + cues.HINTS:
                everything.append(cues.label(name, language) if name in cues.LABELS else cues.hint(name, language))
            everything.append(cues.duration(language, 400))
        self.assertTrue(everything)
        for text in everything:
            self.assertNotIn("[[", text)
            self.assertNotRegex(text, "[\x00-\x1f\x7f-\x9f]")


class HintTest(unittest.TestCase):
    """Said the first three times, then never, and again once the keys have gone unused for a fortnight."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        home = self.tmp.name
        patches = [mock.patch.object(state, "VC_HOME", home),
                   mock.patch.object(state, "CONTROL_DIR", os.path.join(home, "control")),
                   mock.patch.object(state, "HINTS", os.path.join(home, "hints.json")),
                   mock.patch.object(state, "KEYS_USED", os.path.join(home, "keys-used"))]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def say(self, name, now):
        self.assertTrue(cues.hint_due(name, now))
        cues.hint_given(name, now)

    def test_the_first_three_times_then_never(self):
        for time_now in (1000.0, 1001.0, 1002.0):
            self.say("pause", time_now)
        for later in (1003.0, 1000.0 + DAY, 1000.0 + 13 * DAY):
            self.assertFalse(cues.hint_due("pause", later), later)

    def test_asking_is_not_saying(self):
        for _ in range(10):
            self.assertTrue(cues.hint_due("skip", 1000.0))

    def test_each_hint_has_its_own_count(self):
        for time_now in (1000.0, 1001.0, 1002.0):
            self.say("pause", time_now)
        self.assertTrue(cues.hint_due("skip", 1003.0))

    def test_it_comes_back_when_the_keys_have_gone_unused_for_fourteen_days(self):
        for time_now in (1000.0, 1001.0, 1002.0):
            self.say("pause", time_now)
        self.assertFalse(cues.hint_due("pause", 1002.0 + 14 * DAY - 1))
        self.assertTrue(cues.hint_due("pause", 1002.0 + 14 * DAY))
        # And then it is said three times again, not for ever.
        for time_now in (1002.0 + 14 * DAY, 1002.0 + 14 * DAY + 1, 1002.0 + 14 * DAY + 2):
            self.say("pause", time_now)
        self.assertFalse(cues.hint_due("pause", 1002.0 + 14 * DAY + 3))
        self.assertFalse(cues.hint_due("pause", 1002.0 + 20 * DAY))

    def test_using_a_key_puts_the_return_off(self):
        for time_now in (1000.0, 1001.0, 1002.0):
            self.say("pause", time_now)
        state.note_keys_used(1002.0 + 10 * DAY)
        self.assertFalse(cues.hint_due("pause", 1002.0 + 14 * DAY))
        self.assertFalse(cues.hint_due("pause", 1002.0 + 24 * DAY - 1))
        self.assertTrue(cues.hint_due("pause", 1002.0 + 24 * DAY))
        self.assertEqual(state.keys_last_used(), 1002.0 + 10 * DAY)

    def test_a_damaged_record_is_not_a_reason_to_stay_silent_or_to_fail(self):
        with open(state.HINTS, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        self.assertTrue(cues.hint_due("pause", 1000.0))
        with open(state.HINTS, "w", encoding="utf-8") as handle:
            json.dump({"pause": {"count": "many", "last": None}, "skip": 7}, handle)
        self.assertTrue(cues.hint_due("pause", 1000.0))
        self.assertTrue(cues.hint_due("skip", 1000.0))
        cues.hint_given("pause", 1000.0)
        with open(state.HINTS, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["pause"]["count"], 1)

    def test_the_record_holds_numbers_and_times_only(self):
        cues.hint_given("pause", 1000.0)
        state.note_keys_used(1001.0)
        with open(state.HINTS, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), {"pause": {"count": 1, "last": 1000.0}})
        if sys.platform != "win32":  # Windows has no mode bits; the state folder's ACL keeps the file private
            self.assertEqual(oct(os.stat(state.KEYS_USED).st_mode & 0o777), "0o600")
        self.assertEqual(os.path.getsize(state.KEYS_USED), 0)


class EstimateTest(unittest.TestCase):
    def test_words_at_a_rate_and_the_pauses_between(self):
        ten = "one two three four five six seven eight nine ten"
        self.assertAlmostEqual(cues.speaking_seconds(ten, 204, "en"), 10 * 60 / (204 * 0.9), places=3)
        self.assertAlmostEqual(cues.speaking_seconds(ten + " [[slnc 450]] " + ten, 204, "en"),
                               20 * 60 / (204 * 0.9) + 0.45, places=3)
        # Twice the rate takes half the time; a pause does not shrink.
        self.assertAlmostEqual(cues.speaking_seconds(ten, 408, "en"), 5 * 60 / (204 * 0.9), places=3)
        self.assertEqual(cues.speaking_seconds("", 204, "en"), 0.0)
        self.assertEqual(cues.speaking_seconds(None), 0.0)
        self.assertGreater(cues.speaking_seconds(ten, "fast"), 0)

    def test_japanese_and_chinese_are_counted_by_character(self):
        self.assertAlmostEqual(cues.speaking_seconds("修正は完了しました。", 204, "ja"), 9 / 6.0, places=3)
        self.assertAlmostEqual(cues.speaking_seconds("修复已经完成了。", 204, "zh"), 7 / 4.5, places=3)

    def test_the_estimate_follows_the_silent_measuring_tool(self):
        """Compare with `say -o`, which writes the sound to a file and plays nothing."""
        spoken = (
            "The fix is in the session file. It compares the cookie name, not its expiry. [[slnc 450]] "
            "All 37 tests pass, and the table below shows the three checks that were run twice. [[slnc 600]] "
            "Run the tests once more before you ship it, and tell me if anything else fails."
        )
        seconds = measure("Samantha (English (US))", spoken)
        if seconds is None:
            self.skipTest("this Mac has no Samantha voice to measure with")
        estimate = cues.speaking_seconds(spoken, 204, "en")
        self.assertLess(abs(estimate - seconds) / seconds, 0.25, (estimate, seconds))


def measure(voice, text, rate=204):
    """Seconds of speech `say` makes of `text`, written to a file and never played; None when it cannot."""
    import wave
    if not os.access("/usr/bin/say", os.X_OK):
        return None
    with tempfile.TemporaryDirectory() as folder:
        target = os.path.join(folder, "out.wav")
        try:
            done = subprocess.run(["/usr/bin/say", "-v", voice, "-r", str(rate), "-o", target,
                                   "--data-format=LEI16@22050", "--", text],
                                  stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
            if done.returncode != 0:
                return None
            with wave.open(target) as handle:
                return handle.getnframes() / float(handle.getframerate())
        except (OSError, subprocess.SubprocessError, wave.Error, EOFError):
            return None


class SegmentsTest(unittest.TestCase):
    TABLE = "| Check | Result |\n|---|---|\n| a | pass |\n"
    CONFIG = {}

    def segments(self, text, language="en", config=None, hint=None):
        return prepare.segments(text, language, language, self.CONFIG if config is None else config, hint=hint)

    def test_a_label_follows_the_sentence_that_introduced_a_block(self):
        text = "The table is below.\n\n" + self.TABLE + "\nAnd that is all."
        self.assertEqual(self.segments(text), [
            {"text": "The table is below."},
            {"text": "Table on screen.", "cue": True, "after": cues.BLOCK_SILENCE_MS, "before": cues.BLOCK_LEAD_MS},
            {"text": "And that is all."},
        ])

    def test_each_kind_of_block_has_its_label(self):
        blocks = {"table": self.TABLE, "code": "```py\nx = 1\n```", "diagram": "```mermaid\ngraph TD; A-->B\n```",
                  "formula": "$$E = mc^2$$"}
        labels = {"table": "Table on screen.", "code": "Code on screen.", "diagram": "Diagram on screen.",
                  "formula": "Formula on screen."}
        for kind, block in blocks.items():
            made = self.segments("Look at this.\n\n" + block + "\n\nDone.")
            self.assertEqual([segment["text"] for segment in made], ["Look at this.", labels[kind], "Done."], kind)
            self.assertTrue(made[1]["cue"])

    def test_no_label_for_a_block_nobody_introduced(self):
        made = self.segments("## Results\n\n" + self.TABLE + "\nAnd that is all.")
        self.assertEqual(len(made), 1)
        self.assertFalse(any(segment.get("cue") for segment in made))

    def test_the_pause_hint_is_offered_with_the_first_label_only(self):
        text = ("The table is below.\n\n" + self.TABLE + "\nAnd the code.\n\n```py\nx = 1\n```\n\nDone.")
        made = self.segments(text, hint="pause")
        labels = [segment for segment in made if segment.get("cue")]
        # The label stays a label. The longer words, with the hint, are offered beside it, and the
        # controller says them while the hint is due.
        self.assertEqual(labels[0]["text"], "Table on screen.")
        self.assertEqual(labels[0]["hint"], "pause")
        self.assertEqual(labels[0]["with_hint"], "Table on screen. Pause if you want to look.")
        self.assertEqual(labels[1]["text"], "Code on screen.")
        self.assertNotIn("hint", labels[1])
        self.assertNotIn("with_hint", labels[1])
        # Without a hint asked for, none is offered.
        offered = [s for s in self.segments(text) if s.get("cue")]
        self.assertEqual([s["text"] for s in offered], ["Table on screen.", "Code on screen."])
        self.assertFalse(any("hint" in s or "with_hint" in s for s in offered))

    def test_a_language_without_cue_words_gets_the_plain_text(self):
        text = "La tabla está abajo.\n\n" + self.TABLE + "\nY eso es todo."
        made = prepare.segments(text, "fr", "fr", self.CONFIG, hint="pause")
        self.assertEqual(made, [{"text": prepare.prepare(text, "fr", "fr", {})}])

    def test_a_spanish_reading_gets_its_label(self):
        text = "Mira la tabla.\n\n" + self.TABLE + "\nY eso es todo."
        made = prepare.segments(text, "es", "es", self.CONFIG, hint="pause")
        self.assertEqual(made[1]["text"], "Tabla en pantalla.")
        self.assertEqual(made[1]["with_hint"], "Tabla en pantalla. Pausa si quieres mirar.")

    def test_the_label_is_in_the_language_of_the_voice(self):
        text = "次の表を見てください。\n\n" + self.TABLE + "\n以上です。"
        made = prepare.segments(text, "ja", "ja", self.CONFIG, hint="pause")
        self.assertEqual(made[1]["text"], "画面に表があります。")
        self.assertEqual(made[1]["with_hint"], "画面に表があります。見たいときは一時停止してください。")
        self.assertEqual([made[0]["text"], made[2]["text"]], ["次の表を見てください。", "以上です。"])
        # A Japanese text read by an English voice: the voice says English words.
        made = prepare.segments(text, "ja", "en", self.CONFIG)
        self.assertEqual(made[1]["text"], "Table on screen.")

    def test_a_text_without_blocks_is_one_segment_with_no_cue(self):
        made = self.segments("Run `make test` now.")
        self.assertEqual(made, [{"text": prepare.prepare("Run `make test` now.", "en", "en", {})}])

    def test_the_label_of_a_block_of_a_reading(self):
        self.assertEqual(prepare.cue("table", "en"), [{"text": "Table on screen.", "cue": True}])
        self.assertEqual(prepare.cue("table", "en", hint="pause", after=300),
                         [{"text": "Table on screen.", "cue": True, "hint": "pause", "after": 300,
                           "with_hint": "Table on screen. Pause if you want to look."}])
        self.assertEqual(prepare.cue("table", "fr"), [])
        self.assertEqual(prepare.cue("table", "es"), [{"text": "Tabla en pantalla.", "cue": True}])
        self.assertEqual(prepare.cue("code", "ja", after=300),
                         [{"text": "画面にコードがあります。", "cue": True, "after": 300}])


if __name__ == "__main__":
    unittest.main()
