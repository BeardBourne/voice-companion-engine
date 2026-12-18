#!/usr/bin/env python3
"""Tests for voice selection and the AVFoundation pause conversion."""
import contextlib
import json
import os
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from voice_companion import speak  # noqa: E402
from voice_companion import state  # noqa: E402
from voice_companion import voices  # noqa: E402
from unittest import mock  # noqa: E402

V = voices.Voice
REAL_STAMP = voices._stamp  # KeptListsTest stands in for it
INSTALLED = (
    V("com.apple.ttsbundle.siri_Martha_en-GB_premium", "Martha (Enhanced)", "en-GB", 2, True),
    V("com.apple.siri.natural.en-GB-C", "Voice 3", "en-GB", 2, True),
    V("com.apple.voice.premium.en-GB.Serena", "Serena", "en-GB", 3, False),
    V("com.apple.voice.compact.en-US.Samantha", "Samantha", "en-US", 1, False),
    V("com.apple.siri.natural.zh-CN-D", "Voice 4", "zh-CN", 2, True),
    V("com.apple.siri.natural.zh-CN-C", "Voice 3", "zh-CN", 2, True),
    V("com.apple.voice.compact.zh-TW.Meijia", "Meijia", "zh-TW", 1, False),
    V("com.apple.voice.compact.ja-JP.Kyoko", "Kyoko", "ja-JP", 1, False),
    V("com.apple.voice.enhanced.ja-JP.Otoya", "Otoya", "ja-JP", 2, False),
    V("com.apple.voice.compact.fr-FR.Thomas", "Thomas", "fr-FR", 1, False),
    V("com.apple.voice.compact.fr-CA.Amelie", "Amélie", "fr-CA", 1, False),
)
SAY_TABLE = {
    "samantha (english (us))": ("Samantha (English (US))", "en-US"),
    "serena (premium)": ("Serena (Premium)", "en-GB"),
    "kyoko (japanese (japan))": ("Kyoko (Japanese (Japan))", "ja-JP"),
    "otoya (enhanced)": ("Otoya (Enhanced)", "ja-JP"),
    "meijia": ("Meijia", "zh-TW"),
    "thomas": ("Thomas", "fr-FR"),
    "amélie": ("Amélie", "fr-CA"),
    "mónica (spanish (spain))": ("Mónica (Spanish (Spain))", "es-ES"),
    "paulina": ("Paulina", "es-MX"),
    "zarvox": ("Zarvox", "en-US"),
}


@contextlib.contextmanager
def machine(installed=INSTALLED, say=SAY_TABLE, default=None):
    """Pretend this Mac has exactly these voices.

    The platform is part of the pretence: on Linux there is no `say` ladder,
    and these tests are about the ladder macOS runs.
    """
    with mock.patch.object(voices, "installed", return_value=tuple(installed)), \
            mock.patch.object(voices, "say_voices", return_value=dict(say)), \
            mock.patch.object(voices, "_system_default", return_value=default), \
            mock.patch.object(voices.sys, "platform", "darwin"):
        yield


class LadderTest(unittest.TestCase):
    def test_siri_voice_comes_first_and_voice_3_before_others(self):
        with machine():
            self.assertEqual(voices.resolve_voice("auto", "en"), "com.apple.siri.natural.en-GB-C")
            self.assertEqual(voices.resolve_voice("auto", "zh"), "com.apple.siri.natural.zh-CN-C")
            self.assertTrue(voices.siri_available("zh"))

    def test_without_siri_the_best_quality_wins_and_say_speaks_it(self):
        # Korean, because Japanese keeps the basic Kyoko whatever its quality
        # (see test_japanese_keeps_the_voice_the_ear_chose).
        korean = (
            V("com.apple.voice.compact.ko-KR.Yuna", "Yuna", "ko-KR", 1, False),
            V("com.apple.voice.premium.ko-KR.Sora", "Sora", "ko-KR", 3, False),
        )
        table = dict(SAY_TABLE)
        table["sora (premium)"] = ("Sora (Premium)", "ko-KR")
        with machine(installed=korean, say=table):
            self.assertEqual(voices.resolve_voice("auto", "ko"), "Sora (Premium)")
            self.assertFalse(voices.siri_available("ko"))
            self.assertEqual(voices.speech_command("auto", 204, "ko")[0], voices.SAY)

    def test_traditional_chinese_prefers_its_own_region(self):
        with machine():
            self.assertEqual(voices.resolve_voice("auto", "zh-Hant"), "Meijia")

    def test_system_default_breaks_a_tie(self):
        with machine(default="com.apple.voice.compact.fr-FR.Thomas"):
            self.assertEqual(voices.resolve_voice("auto", "fr"), "Thomas")
        with machine(default="com.apple.voice.compact.fr-CA.Amelie"):
            self.assertEqual(voices.resolve_voice("auto", "fr"), "Amélie")

    def test_without_pyobjc_say_voices_are_used(self):
        with machine(installed=()), mock.patch("voice_companion.engines.installed", return_value=False):
            self.assertEqual(voices.resolve_voice("auto", "es"), "Mónica (Spanish (Spain))")
            self.assertEqual(voices.resolve_voice("auto", "ja"), "Otoya (Enhanced)")
            self.assertEqual(voices.resolve_voice("auto", "en"), "Serena (Premium)")
            self.assertEqual(voices.resolve_voice("auto", "sw"), voices.FALLBACK_VOICE)

    def test_a_chosen_voice_is_used_for_its_own_language_only(self):
        with machine(), mock.patch("voice_companion.engines.installed", return_value=False):
            samantha = "Samantha (English (US))"
            self.assertEqual(voices.resolve_voice(samantha, "en"), samantha)
            self.assertEqual(voices.resolve_voice(samantha, "ja"), "Otoya (Enhanced)")      # the ladder's best

    def test_a_voice_chosen_for_one_language_wins_there(self):
        with machine():
            chosen = {"ja": "Kyoko (Japanese (Japan))"}
            self.assertEqual(voices.resolve_voice("auto", "ja", chosen), "Kyoko (Japanese (Japan))")
            self.assertEqual(voices.resolve_voice("auto", "en", chosen), "com.apple.siri.natural.en-GB-C")

    def test_a_voice_speaks_the_language_of_its_tag_and_of_nothing_it_only_contains(self):
        for tag, language, expected in (
            ("en-GB", "en", True), ("en_US", "EN", True), ("en-GB", "en-GB", True), ("en-US", "en-GB", False),
            ("de-DE", "en", False), ("ja-JP", "ja", True), ("zh-CN", "zh", True), ("zh-TW", "zh", True),
            ("zh-TW", "zh-Hant", True), ("zh-HK", "zh-Hant", True), ("zh-CN", "zh-Hant", False),
            ("zh-CN", "zh-Hans", True), ("zh-TW", "zh-Hans", False), ("", "en", False), ("en-US", "", False),
        ):
            self.assertEqual(voices.speaks(tag, language), expected, (tag, language))

    def test_fallback_is_the_plainest_voice_of_the_same_language(self):
        with machine():
            self.assertEqual(voices.fallback_voice("en"), voices.FALLBACK_VOICE)
            self.assertEqual(voices.fallback_voice("zh"), "Meijia")
            self.assertEqual(voices.fallback_voice("ja"), "Otoya (Enhanced)")

    def test_describe_says_what_would_be_better(self):
        with machine():
            self.assertEqual(voices.describe("zh"), ("Siri Voice 3 (zh-CN)", ""))
            label, hint = voices.describe("fr")
            self.assertIn("basic", label)
            self.assertIn("would sound better", hint)
            self.assertEqual(voices.describe("sw")[0], None)

    def test_japanese_prefers_kokoro_when_usable_else_the_ladders_best(self):
        # The owner heard the old Kyoko as primitive (2026-12-12 evening) and asked for the
        # better voices: Kokoro's Japanese where it can speak, else the ladder's own ranking
        # (a Siri or Premium voice first, then Enhanced), not the basic Kyoko the ear once chose.
        with machine():
            with mock.patch("voice_companion.engines.usable", return_value=True):
                self.assertEqual(voices.resolve_voice("auto", "ja"), "kokoro:jf_alpha")
            with mock.patch("voice_companion.engines.usable", return_value=False):
                self.assertEqual(voices.resolve_voice("auto", "ja"), "Otoya (Enhanced)")
            self.assertIn("Siri or Premium", voices.describe("ja")[1])
            self.assertEqual(voices.fallback_voice("ja"), "Otoya (Enhanced)")

    def test_novelty_voices_are_never_chosen(self):
        with machine(installed=(), say={"zarvox": ("Zarvox", "en-US")}):
            self.assertEqual(voices.resolve_voice("auto", "en"), voices.FALLBACK_VOICE)


class SpeedTest(unittest.TestCase):
    """The speed a voice is given: the normal speed times the multiple, held to the range (state.speech_rate)."""

    def test_the_normal_speed_times_the_multiple_is_held_to_the_range(self):
        for config, wanted in (({"rate": 204}, 204), ({"rate": 204, "speed": 1}, 204), ({"rate": 204, "speed": 1.25}, 255),
                               ({"rate": 204, "speed": 0.75}, 153), ({"rate": 204, "speed": 2}, 400),
                               ({"rate": 400, "speed": 2}, 400), ({"rate": 90, "speed": 0.5}, 90),
                               ({"rate": 120, "speed": 0.5}, 90), ({"rate": 200, "speed": 1.333}, 267),
                               ({"rate": 204, "speed": "1.5x"}, 306), ({"rate": 204, "speed": "junk"}, 204),
                               ({"rate": 204, "speed": None}, 204), ({"rate": 204, "speed": True}, 204)):
            self.assertEqual(state.speech_rate(config), wanted, config)
        # A normal speed of its own, as a language has (`rate.es`), takes the same multiple.
        self.assertEqual(state.speech_rate({"rate": 204, "speed": 1.5}, 120), 180)
        self.assertEqual(state.speech_rate({"rate": 204, "speed": 3}, 150), 400)
        self.assertEqual(state.speech_rate({}), 204)  # nothing to go by: the default

    def test_what_a_settings_file_says_of_the_multiple_is_checked_when_it_is_read(self):
        for stored, read in ((None, 1), (1, 1), (1.0, 1), (1.25, 1.25), ("1.5x", 1.5), ("x2", 2), (9, 4), (0.1, 0.5),
                             ("junk", 1), (True, 1), ([1.5], 1), (1.234, 1.23), (float("inf"), 1)):
            config = state.default_config() if stored is None else state._checked({"speed": stored})
            self.assertEqual(config["speed"], read, stored)
        self.assertEqual(state.DEFAULT_CONFIG["speed"], 1)

    def test_a_multiple_is_a_number_with_an_x_before_or_after_it(self):
        for text in ("1.5x", "1.5\u00d7", "x1.5", "X1.5", "\u00d71.5", "1.5 x", " 1.5x ", "1.50x", "1.5X"):
            self.assertEqual(state.parse_multiple(text), 1.5, text)
        for text in ("2x", ".5x", "x2", "10x"):
            self.assertIn(state.parse_multiple(text), (2.0, 0.5, 10.0), text)
        # A number alone is words a minute; anything else is no multiple.
        for text in ("204", "1.5", "x", "xx1", "1.5xx", "1,5x", "-1x", "fast", "", "1.5y", None, True, [1]):
            self.assertIsNone(state.parse_multiple(text), text)
        self.assertEqual(state.parse_multiple(1.5), 1.5)  # a number a settings file holds is one already
        self.assertEqual(state.held_multiple(1.0), 1)
        self.assertIsInstance(state.held_multiple(1.0), int)

    def test_the_steps_go_from_half_to_twice_and_stop_at_the_ends(self):
        self.assertEqual(state.SPEED_STEPS, (0.5, 0.6, 0.7, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2))
        up = [state.next_speed(step, 1) for step in state.SPEED_STEPS]
        down = [state.next_speed(step, -1) for step in state.SPEED_STEPS]
        self.assertEqual(up, [0.6, 0.7, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2, None])
        self.assertEqual(down, [None, 0.5, 0.6, 0.7, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75])
        # Between two steps, or past the ends, the step beside it in that direction; nothing beyond the ends.
        self.assertEqual((state.next_speed(1.3, 1), state.next_speed(1.3, -1)), (1.5, 1.25))
        self.assertEqual((state.next_speed(3, 1), state.next_speed(3, -1)), (None, 2))
        self.assertEqual((state.next_speed(0.75, 1), state.next_speed(0.75, -1)), (0.8, 0.7))  # a step of before

    def test_a_languages_normal_speed_takes_the_multiple_too(self):
        config = {"rate": 204, "speed": 1.5, "rates": {"es": 120}}
        self.assertEqual((voices.reading_rate(config, "es"), voices.reading_rate(config, "es-MX"),
                          voices.reading_rate(config, "ja"), voices.reading_rate(config, None)), (180, 180, 306, 306))
        self.assertEqual(voices.reading_rate({"rate": 204, "rates": {"es": 120}}, "es"), 120)  # no multiple: as it was


class SpeechCommandTest(unittest.TestCase):
    def test_siri_voice_uses_the_av_helper(self):
        with machine():
            command = voices.speech_command("auto", 204, "en")
        self.assertEqual(command[0], sys.executable)
        self.assertTrue(command[1].endswith("speak.py"))
        self.assertIn("com.apple.siri.natural.en-GB-C", command)

    def test_named_voice_uses_say_and_takes_no_text_argument(self):
        with machine():
            command = voices.speech_command("Samantha (English (US))", 204)
        self.assertEqual(command, [voices.SAY, "-v", "Samantha (English (US))", "-r", "204"])

    def test_a_volume_reaches_the_voices_that_can_take_one_and_never_say(self):
        with machine():
            quiet = voices.speech_command("auto", 204, "en", None, 0.6)
            self.assertEqual(quiet[-2:], ["--volume", "0.60"])
            self.assertNotIn("--volume", voices.speech_command("auto", 204, "en"))
            # `say` has no volume, and an embedded volume command is exactly what must never be sent.
            say = voices.speech_command("Samantha (English (US))", 204, "en", None, 0.6)
            self.assertEqual(say, [voices.SAY, "-v", "Samantha (English (US))", "-r", "204"])

    def test_unknown_name_is_rejected_with_a_suggestion(self):
        with machine():
            ok, problem = voices.check_voice("Samantah (English (US))")
            self.assertFalse(ok)
            self.assertIn("Samantha (English (US))", problem)
            self.assertEqual(voices.check_voice("Meijia"), (True, ""))
            self.assertEqual(voices.check_voice("auto"), (True, ""))


class ChosenVoiceTest(unittest.TestCase):
    def test_a_name_no_voice_has_is_not_used(self):
        # `say` would not fail on it: it would read with the system voice.
        with machine():
            self.assertEqual(voices.resolve_voice("Samantah", "en"), "com.apple.siri.natural.en-GB-C")
            self.assertEqual(voices.resolve_voice("com.apple.voice.gone", "en"), "com.apple.siri.natural.en-GB-C")

    def test_a_voice_for_a_language_must_be_able_to_read_it(self):
        with machine(), mock.patch("voice_companion.engines.installed", return_value=False):
            wrong = {"ja": "Samantha (English (US))"}
            self.assertEqual(voices.resolve_voice("auto", "ja", wrong), "Otoya (Enhanced)")
            right = {"ja": "Kyoko (Japanese (Japan))"}
            self.assertEqual(voices.resolve_voice("auto", "ja", right), "Kyoko (Japanese (Japan))")
            self.assertEqual(voices.resolve_voice("auto", "ja", {"ja": "auto"}), "Otoya (Enhanced)")

    def test_setting_a_voice_for_the_wrong_language_is_refused(self):
        with machine():
            ok, problem = voices.check_voice("Samantha (English (US))", "ja")
            self.assertFalse(ok)
            self.assertIn("en-US", problem)
            self.assertEqual(voices.check_voice("Kyoko (Japanese (Japan))", "ja"), (True, ""))
            self.assertEqual(voices.check_voice("Samantha (English (US))", "en"), (True, ""))

    def test_a_short_name_is_taken_for_the_voice_say_lists(self):
        table = dict(SAY_TABLE)
        table["eddy (english (us))"] = ("Eddy (English (US))", "en-US")
        table["eddy (japanese (japan))"] = ("Eddy (Japanese (Japan))", "ja-JP")
        with machine(say=table), mock.patch("voice_companion.engines.installed", return_value=False):
            # `say` takes "Kyoko" for "Kyoko (Japanese (Japan))", and so do we.
            self.assertEqual(voices.resolve_voice("Kyoko", "ja"), "Kyoko (Japanese (Japan))")
            self.assertEqual(voices.resolve_voice("samantha", "en"), "Samantha (English (US))")
            self.assertEqual(voices.resolve_voice("Samantha", "ja"), "Otoya (Enhanced)")
            self.assertEqual(voices.check_voice("Kyoko", "ja"), (True, ""))
            self.assertFalse(voices.check_voice("Kyoko", "en")[0])
            # A name that exists for several languages reads each of them.
            self.assertEqual(voices.resolve_voice("Eddy", "ja"), "Eddy (Japanese (Japan))")
            self.assertEqual(voices.resolve_voice("Eddy", "en"), "Eddy (English (US))")
            self.assertEqual(voices.check_voice("Eddy", "ja"), (True, ""))
            ok, problem = voices.check_voice("Samantah")
            self.assertFalse(ok)
            self.assertIn("Samantha (English (US))", problem)

    def test_where_voices_cannot_be_listed_a_name_is_trusted(self):
        with machine(installed=(), say={}):
            self.assertEqual(voices.resolve_voice("Some Voice", "en"), "Some Voice")

    def test_a_stand_in_for_say_gets_every_system_voice(self):
        with machine(), mock.patch.object(voices, "STUBBED", True):
            self.assertEqual(voices.speech_command("auto", 204, "en")[0], voices.SAY)
            self.assertEqual(voices.speech_command("Test Voice", 204, "en"),
                             [voices.SAY, "-v", "Test Voice", "-r", "204"])


class OthersVoiceTest(unittest.TestCase):
    """The voice of other sessions (voices.for_others) reads the lines of its own language, and only those."""

    SAMANTHA = "Samantha (English (US))"
    KYOKO = "Kyoko (Japanese (Japan))"

    def test_it_reads_a_line_of_its_own_language_whatever_voice_that_language_had(self):
        with machine():
            chosen = voices.for_others({"en": self.SAMANTHA, "ja": self.KYOKO}, "serena (premium)", "en")
            self.assertEqual(chosen, {"en": "Serena (Premium)", "ja": self.KYOKO})
            self.assertEqual(voices.resolve_voice(self.SAMANTHA, "en", chosen), "Serena (Premium)")
            # A line whose language has a region is read by it too.
            chosen = voices.for_others({"en-GB": self.SAMANTHA}, "Serena (Premium)", "en-GB")
            self.assertEqual(voices.resolve_voice("auto", "en-GB", chosen), "Serena (Premium)")

    def test_a_line_of_another_language_keeps_its_voices(self):
        with machine():
            given = {"ja": self.KYOKO}
            self.assertIs(voices.for_others(given, "Serena (Premium)", "ja"), given)
            self.assertEqual(voices.resolve_voice(self.SAMANTHA, "ja", given), self.KYOKO)
            self.assertIsNone(voices.for_others(None, "Serena (Premium)", "fr"))

    def test_auto_and_a_name_no_voice_has_change_nothing(self):
        with machine():
            given = {"en": self.SAMANTHA}
            for others in ("auto", "", None, "Nobody At All"):
                self.assertIs(voices.for_others(given, others, "en"), given, others)
            self.assertIsNone(voices.for_others(None, "auto", "en"))

    def test_a_siri_voice_may_read_them(self):
        with machine():
            siri = "com.apple.siri.natural.en-GB-C"
            self.assertEqual(voices.for_others(None, siri, "en"), {"en": siri})
            self.assertEqual(voices.resolve_voice(self.SAMANTHA, "en", {"en": siri}), siri)


WINDOWS_ROWS = [
    {"name": "Microsoft David", "language": "en-US", "gender": "Male"},
    {"name": "Microsoft Zira", "language": "en-US", "gender": "Female"},
    {"name": "Microsoft Mark", "language": "en-US", "gender": "Male"},
    {"name": "Microsoft Haruka", "language": "ja-JP", "gender": "Female"},
    {"name": "Microsoft Ayumi", "language": "ja-JP", "gender": "Female"},
]


@contextlib.contextmanager
def windows_machine(rows=None, default="Microsoft David", stubbed=False):
    """Pretend this Windows machine has exactly these OneCore voices and this default."""
    rows = list(WINDOWS_ROWS if rows is None else rows)
    tmp = tempfile.TemporaryDirectory()
    try:
        with mock.patch.object(voices.sys, "platform", "win32"), \
                mock.patch.object(voices, "_windows_voices", return_value=(rows, default)), \
                mock.patch.object(voices, "STUBBED", stubbed), \
                mock.patch.object(voices, "_stamp", lambda: ("windows-test", 0.0)), \
                mock.patch.object(voices, "_has_avfoundation", lambda: False), \
                mock.patch.dict(os.environ, {"VC_SYSTEM_VOICES": os.path.join(tmp.name, "system-voices.json")}):
            voices._forget()
            yield
            voices._forget()
    finally:
        tmp.cleanup()


class WindowsVoicesTest(unittest.TestCase):
    """Windows's own (OneCore) voices are the system ladder on Windows, chosen and checked like `say`'s."""

    def test_windows_voices_are_the_ladder_and_their_default_breaks_ties(self):
        with windows_machine(default="Microsoft David"):
            self.assertEqual(voices.resolve_voice("auto", "en"), "Microsoft David")
            self.assertEqual(voices.resolve_voice("auto", "ja"), "Microsoft Ayumi")  # no default for ja: by name
            self.assertIn("Microsoft Zira", [voice.name for voice in voices.installed()])
        with windows_machine(default="Microsoft Zira"):
            self.assertEqual(voices.resolve_voice("auto", "en"), "Microsoft Zira")

    def test_windows_voices_are_named_checked_chosen_and_given_to_other_sessions(self):
        with windows_machine():
            self.assertEqual(voices.language_of("Microsoft Zira"), "en-US")
            self.assertEqual(voices.language_of("Zira"), "en-US")
            self.assertEqual(voices.resolve_voice("David", "en"), "Microsoft David")
            self.assertEqual(voices.check_voice("Microsoft Zira"), (True, ""))
            self.assertEqual(voices.check_voice("Zira"), (True, ""))
            ok, problem = voices.check_voice("Zirra")
            self.assertFalse(ok)
            self.assertIn("Microsoft Zira", problem)
            self.assertEqual(voices.language_key("Microsoft Haruka"), "ja")
            self.assertEqual(voices.for_others(None, "Microsoft Zira", "en"), {"en": "Microsoft Zira"})
            self.assertEqual(voices.resolve_voice("Microsoft Haruka", "en"), "Microsoft David")

    def test_the_windows_speech_helper_is_told_the_voice_and_rate(self):
        with windows_machine():
            command = voices.speech_command("auto", 204, "en")
            from voice_companion import windows_voices
            self.assertEqual(command[0], sys.executable)
            self.assertTrue(command[1].endswith("windows_voices.py"))
            self.assertEqual(command[2:], ["--voice", "Microsoft David", "--rate", "204"])
            self.assertEqual(voices.speech_command("auto", 180, "en", None, 0.6)[2:],
                             ["--voice", "Microsoft David", "--rate", "180", "--volume", "0.60"])
            self.assertEqual(voices.describe("en")[0], "Microsoft David (basic, en-US)")
            self.assertEqual(voices.fallback_voice("en"), "Microsoft David")
            from voice_companion import engines
            with mock.patch.object(engines, "installed", return_value=False):
                self.assertEqual(voices.describe("en")[1], "a Piper voice would sound better: vc setup piper")
                self.assertEqual(voices.describe("ja")[1], "")  # the voices Settings adds sound no better
            with mock.patch.object(engines, "installed", return_value=True):
                self.assertEqual(voices.describe("en")[1], "")

    def test_a_list_powershell_could_not_give_is_asked_again_and_not_kept(self):
        with windows_machine():
            with mock.patch.object(voices, "_windows_voices", return_value=([], None)):
                self.assertEqual(voices.installed(), ())
            voices._forget()
            self.assertIn("Microsoft Zira", [voice.name for voice in voices.installed()])

    def test_a_stand_in_still_speaks_the_windows_voice_chosen(self):
        with windows_machine(stubbed=True), mock.patch.object(voices, "SAY", "/usr/bin/say"):
            self.assertEqual(voices.speech_command("auto", 204, "en"),
                             ["/usr/bin/say", "-v", "Microsoft David", "-r", "204"])

    def test_a_language_without_a_windows_voice_keeps_its_engine(self):
        rows = [{"name": "Microsoft David", "language": "en-US", "gender": "Male"}]
        with windows_machine(rows=rows), \
                mock.patch.object(voices, "_engine_default", return_value=None), \
                mock.patch.object(voices, "_engine_fallback", return_value="espeak:ja"):
            self.assertEqual(voices.resolve_voice("auto", "ja"), "espeak:ja")
            self.assertEqual(voices.fallback_voice("ja"), "espeak:ja")


class SpeakHelperTest(unittest.TestCase):
    def test_a_long_sentence_in_any_language_gets_the_time_it_needs(self):
        # A slow voice says two or three Japanese characters a second.
        self.assertGreaterEqual(speak.patience("あ" * 300), 300 / 2.0)
        self.assertGreaterEqual(speak.patience("Short."), 30)

    def test_a_pause_is_never_endless(self):
        pieces = list(speak.segments("One. [[slnc 99999999]] Two."))
        self.assertEqual(pieces[1], ("pause", speak.MAX_PAUSE_MS))

    def test_say_rate_maps_to_av_rate(self):
        self.assertAlmostEqual(speak.av_rate(204), 0.53)
        self.assertGreater(speak.av_rate(240), speak.av_rate(204))

    def test_a_slower_speed_takes_as_much_longer_as_it_asks_down_to_the_slowest_rate(self):
        # 102 is half of 204: twice as long, which the table puts near rate 0.03; slower than 0.0 can say is 0.0.
        self.assertAlmostEqual(speak.av_rate(102), 0.032, places=3)
        self.assertEqual((speak.av_rate(90), speak.av_rate(1)), (0.0, 0.0))
        self.assertAlmostEqual(speak.av_rate(120), 0.15, places=2)  # 1.7 times as long
        rates = [speak.av_rate(wpm) for wpm in range(80, 401)]
        self.assertEqual(rates, sorted(rates))  # faster is never a lower rate
        self.assertTrue(all(0.0 <= rate <= 1.0 for rate in rates))
        longer = [longer for _, longer in speak.SLOWER_AT]
        self.assertEqual(longer, sorted(longer, reverse=True))

    def test_the_lists_of_voices_are_asked_again_once_they_are_old(self):
        asked = []
        clock = [100.0]

        @voices._fresh_for(15)
        def listed(language):
            asked.append(language)
            return len(asked)

        with mock.patch.object(voices.time, "monotonic", lambda: clock[0]):
            self.assertEqual((listed("es"), listed("es"), listed("en")), (1, 1, 2))
            clock[0] += 14.9
            self.assertEqual(listed("es"), 1)  # still fresh
            clock[0] += 0.2
            self.assertEqual(listed("es"), 3)  # a voice downloaded meanwhile is found now
        for name in ("installed", "say_voices", "_system_default"):
            self.assertTrue(hasattr(getattr(voices, name), "cache_clear"), name)

    def test_pause_markers_become_real_pauses(self):
        pieces = list(speak.segments("First. [[slnc 450]] Second."))
        self.assertEqual(
            pieces,
            [("text", "First. "), ("pause", 450), ("text", " Second.")],
        )


class KeptListsTest(unittest.TestCase):
    """The lists of the Mac's voices are kept between starts, and asked again when a voice may have come or gone."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(self.home)
        self.kept = os.path.join(self.home, "system-voices.json")
        self.asked = []
        self.places = ("digest-1", 1000.0)  # what _stamp() finds: the places were last changed at 1000
        self.clock = [5000.0]
        voices._forget()
        self.addCleanup(voices._forget)
        for patch in (mock.patch.dict(os.environ, {"VC_HOME": self.home, "VC_SYSTEM_VOICES": self.kept}),
                      mock.patch.object(voices.sys, "platform", "darwin"),
                      mock.patch.object(voices, "_stamp", lambda: self.places),
                      mock.patch.object(voices, "_has_avfoundation", lambda: True),
                      mock.patch.object(voices, "_ask_installed", self.ask_installed),
                      mock.patch.object(voices, "_ask_say", self.ask_say),
                      mock.patch.object(voices, "_ask_default", lambda language: "default-" + language),
                      mock.patch.object(voices.time, "time", lambda: self.clock[0])):
            patch.start()
            self.addCleanup(patch.stop)

    def ask_installed(self):
        self.asked.append("installed")
        return INSTALLED[:2]

    def ask_say(self):
        self.asked.append("say")
        return dict(SAY_TABLE)

    def start(self):
        """What a process that starts now finds: nothing held in memory, only what is kept."""
        voices._forget()
        return voices.installed(), voices.say_voices(), voices._system_default("en")

    def test_a_process_that_starts_takes_the_lists_the_one_before_it_asked(self):
        first = self.start()
        self.assertEqual(self.asked, ["installed", "say"])
        self.clock[0] += 300
        self.assertEqual(self.start(), first)
        self.assertEqual(self.asked, ["installed", "say"])  # nothing was asked again
        self.assertEqual(first[2], "default-en")
        with open(self.kept, encoding="utf-8") as handle:
            self.assertEqual({part["stamp"] for part in json.load(handle).values()}, {"digest-1"})
        from voice_companion import platforms
        if not platforms.IS_WINDOWS:  # Windows has no mode bits; the state folder's ACL keeps the file private
            self.assertEqual(oct(os.stat(self.kept).st_mode & 0o777), "0o600")

    def test_a_voice_downloaded_or_removed_is_asked_for_by_the_next_process(self):
        self.start()
        self.places = ("digest-2", 5010.0)  # an asset folder came or went
        self.clock[0] += 200
        self.start()
        self.assertEqual(self.asked, ["installed", "say"] * 2)

    def test_lists_asked_while_the_places_had_just_changed_are_kept_only_for_a_moment(self):
        self.places = ("digest-1", self.clock[0] - 30)  # a download may still be under way
        self.start()
        self.clock[0] += voices.VOICE_LIST_SECONDS - 1
        self.start()
        self.assertEqual(self.asked, ["installed", "say"])
        self.clock[0] += voices.SETTLE_SECONDS  # the places are still since: what is asked now is kept
        self.start()
        self.clock[0] += voices.KEPT_SECONDS - 1
        self.start()
        self.assertEqual(self.asked, ["installed", "say"] * 2)

    def test_kept_lists_are_asked_again_once_they_are_old_whatever_the_places_say(self):
        self.start()
        self.clock[0] += voices.KEPT_SECONDS
        self.start()
        self.assertEqual(self.asked, ["installed", "say"] * 2)

    def test_a_python_that_can_load_avfoundation_does_not_take_the_lists_of_one_that_cannot(self):
        self.start()
        with mock.patch.object(voices, "_has_avfoundation", lambda: False):
            self.start()
        self.assertEqual(self.asked, ["installed", "say", "installed"])  # `say` lists the same voices for both

    def test_a_list_held_in_memory_is_looked_at_again_after_fifteen_seconds(self):
        with mock.patch.object(voices.time, "monotonic", lambda: self.clock[0]):
            voices.say_voices()
            self.places = ("digest-2", 5000.0)
            self.clock[0] += voices.VOICE_LIST_SECONDS - 0.1
            voices.say_voices()
            self.assertEqual(self.asked, ["say"])  # each list is asked only when it is needed
            self.clock[0] += 0.2
            voices.say_voices()  # the voice downloaded meanwhile is found now
        self.assertEqual(self.asked, ["say", "say"])

    def test_nothing_is_kept_where_there_is_no_home_and_off_macos(self):
        os.rmdir(self.home)
        self.start()
        self.start()
        self.assertFalse(os.path.exists(self.home))  # keeping the lists never makes the home
        self.assertEqual(self.asked, ["installed", "say"] * 2)
        os.makedirs(self.home)
        with mock.patch.object(voices.sys, "platform", "linux"):
            self.start()
        self.assertFalse(os.path.exists(self.kept))

    def test_a_file_that_is_not_whole_is_asked_again(self):
        with open(self.kept, "w", encoding="utf-8") as handle:
            handle.write('{"format": 1, "asked": 5000.0, "stamp": "digest-1"')
        self.start()
        self.assertEqual(self.asked, ["installed", "say"])

    def test_the_stamp_changes_when_a_voice_folder_comes_or_goes(self):
        assets = os.path.join(self.tmp.name, "AssetsV2")
        kind = os.path.join(assets, "com_apple_MobileAsset_Voice")
        os.makedirs(kind)
        with mock.patch.object(voices, "_VOICE_PLACES", ((assets, 3), (os.path.join(self.tmp.name, "none"), 1))):
            os.utime(kind, ns=(1, 1))
            before = REAL_STAMP()
            os.makedirs(os.path.join(kind, "1234.asset", "AssetData"))  # a download begins
            during = REAL_STAMP()
            os.rmdir(os.path.join(kind, "1234.asset", "AssetData"))
            os.rmdir(os.path.join(kind, "1234.asset"))  # the voice is removed
            os.utime(kind, ns=(1, 1))
            after = REAL_STAMP()
        self.assertNotEqual(before[0], during[0])
        self.assertEqual(before, after)  # the same folders as before, down to their times
        self.assertGreaterEqual(during[1], time.time() - 60)  # the newest change: the folder made just now


if __name__ == "__main__":
    unittest.main()
