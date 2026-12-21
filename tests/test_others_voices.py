#!/usr/bin/env python3
"""The voice of the other sessions, per language: the setting `others_voices`, the old `others_voice` carried over
once, `vc voice others`, `vc config others_voice.LANG`, and each language's `others` in `vc voice --json`.

Settings live in a private home; the voices are the silent stand-in engine's (fake:en, fake:es) and made-up names.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from voice_companion import state  # noqa: E402
from voice_companion import voices  # noqa: E402

CLI = os.path.join(ROOT, "voice_companion", "cli.py")

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the `vc` command.
REACHES = ["voice_companion/cli.py"]


class SettingTest(unittest.TestCase):
    def test_it_is_a_voice_per_language_and_auto_is_no_entry(self):
        checked = state._checked({"others_voices": {"en": " piper:en_GB-cori-medium ", "es": "auto", "fr": 3, "ja": ""}})
        self.assertEqual(checked["others_voices"], {"en": "piper:en_GB-cori-medium"})
        self.assertEqual(state._checked({"others_voices": "Samantha"})["others_voices"], {})
        self.assertNotIn("others_voice", state._checked({"others_voice": "Samantha"}))

    def test_a_line_takes_its_languages_entry_or_else_keeps_the_main_sessions_voice(self):
        others = {"en": "fake:en", "es-MX": "fake:es"}
        with mock.patch.object(voices, "_named", side_effect=lambda value, base: value if value.endswith(base) else None):
            self.assertEqual(voices.for_others({"en": "Main"}, others, "en-GB"), {"en": "Main", "en-GB": "fake:en"})
            self.assertEqual(voices.for_others(None, others, "es-MX"), {"es-MX": "fake:es"})
            given = {"es": "Main"}
            self.assertIs(voices.for_others(given, others, "es"), given)  # es-MX's entry is not Spain's
            self.assertIs(voices.for_others(given, {"es": "fake:en"}, "es"), given)  # a voice of another language
            self.assertIs(voices.for_others(given, {}, "fr"), given)
        self.assertEqual(voices.others_entry({"zh-Hant": "Meijia"}, "zh-Hant"), "Meijia")
        self.assertIsNone(voices.others_entry(None, "en"))

    def test_a_voice_goes_under_its_own_language(self):
        self.assertEqual(voices.language_key("kokoro:ef_dora"), "es")  # the engine's table says it
        for voice, key in (("piper:en_GB-alba-medium", "en"),  # where no list can be asked, the id says it
                           ("com.apple.voice.compact.zh-TW.Meijia", "zh-Hant"),
                           ("com.apple.voice.compact.zh-CN.Tingting", "zh"),
                           ("com.apple.ttsbundle.gryphon_Carmen_es-MX_premium", "es"), ("Nobody At All", None)):
            with mock.patch.object(voices, "language_of", return_value=None):
                self.assertEqual(voices.language_key(voice), key, voice)


class CarryOverTest(unittest.TestCase):
    """An `others_voice` of an older copy becomes the entry of its voice's language, once, and the old key goes."""

    def setUp(self):
        support.own_home(self)  # the log, which says when a key is carried over
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = os.path.join(tmp.name, "config.json")
        patch = mock.patch.object(state, "CONFIG", self.config)
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, **data):
        with open(self.config, "w", encoding="utf-8") as handle:
            json.dump(data, handle)

    def read(self):
        with open(self.config, encoding="utf-8") as handle:
            return json.load(handle)

    def test_the_old_voice_becomes_its_languages_entry_and_the_old_key_goes(self):
        self.write(voice="auto", others_voice="piper:en_GB-cori-medium", rate=210)
        self.assertEqual(state.load_config()["others_voices"], {"en": "piper:en_GB-cori-medium"})
        self.assertEqual(self.read(), {"voice": "auto", "rate": 210, "others_voices": {"en": "piper:en_GB-cori-medium"}})
        self.assertEqual(state.load_config()["others_voices"], {"en": "piper:en_GB-cori-medium"})  # once is enough

    def test_an_entry_already_set_for_that_language_stays(self):
        self.write(others_voice="com.apple.voice.compact.es-ES.Monica", others_voices={"es": "kokoro:ef_dora"})
        self.assertEqual(state.load_config()["others_voices"], {"es": "kokoro:ef_dora"})
        self.assertNotIn("others_voice", self.read())

    def test_auto_and_a_voice_whose_language_is_unknown_leave_no_entry(self):
        for old in ("auto", "Nobody At All", ""):
            self.write(others_voice=old)
            with mock.patch.object(voices, "language_of", return_value=None):
                self.assertEqual(state.load_config()["others_voices"], {}, old)
            self.assertEqual(self.read(), {"others_voices": {}}, old)


class CommandTest(unittest.TestCase):
    """The real command in a private home, with the stand-in engine's voices: fake:en (en-US) and fake:es (es-ES)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = support.env_for(self.tmp.name)
        self.env["VC_FAKE_ENGINE"] = "1"
        self.home = self.env["VC_HOME"]

    def vc(self, *words):
        done = subprocess.run([sys.executable, CLI, *words], env=self.env, capture_output=True, text=True, timeout=60)
        return done.returncode, done.stdout.strip()

    def setting(self):
        with open(os.path.join(self.home, "config.json"), encoding="utf-8") as handle:
            return json.load(handle).get("others_voices")

    def test_set_list_one_language_back_and_all_back(self):
        self.assertEqual(self.vc("voice", "others"), (0, "Other sessions speak in the main session's voice. "
                                                        "`vc voice others NAME` gives them a voice of their own, in that "
                                                        "voice's language."))
        self.assertEqual(self.vc("voice", "others", "fake:es"), (0, "es: other sessions now speak in Fake Prueba (es-ES)."))
        self.assertEqual(self.vc("voice", "others", "fake:en"), (0, "en: other sessions now speak in Fake Test (en-US)."))
        self.assertEqual(self.setting(), {"es": "fake:es", "en": "fake:en"})
        code, shown = self.vc("voice", "others")
        self.assertEqual(shown.splitlines(), [
            "en: other sessions speak in Fake Test (en-US).",
            "es: other sessions speak in Fake Prueba (es-ES).",
            "Every other language: the main session's voice. `vc voice others auto` gives them the main session's "
            "voice again; `vc voice others LANG auto` for one language."])
        self.assertEqual(self.vc("voice", "others", "es", "auto"),
                         (0, "es: other sessions speak in the main session's voice again."))
        self.assertEqual(self.setting(), {"en": "fake:en"})
        self.assertIn("Other sessions have a voice of their own in en", self.vc("voice")[1])
        self.assertEqual(self.vc("voice", "others", "auto"), (0, "Other sessions speak in the main session's voice again."))
        self.assertEqual(self.setting(), {})

    def test_the_settings_file_takes_a_language_of_its_own(self):
        self.assertEqual(self.vc("config", "others_voice.es", "fake:es"),
                         (0, "es: other sessions now speak in Fake Prueba (es-ES)."))
        self.assertEqual(self.vc("config", "others-voice.es"), (0, "others_voice.es=fake:es"))
        code, said = self.vc("config", "others_voice.es", "fake:en")  # an English voice cannot read Spanish
        self.assertEqual(code, 1, said)
        self.assertIn("others_voice.es=fake:es", self.vc("config")[1])
        self.assertEqual(self.vc("config", "others_voice.es", "auto")[1], "es: other sessions speak in the main session's voice again.")
        self.assertEqual(self.vc("config", "others_voice.klingon!", "fake:en")[0], 1)

    def test_vc_voice_json_gives_each_language_its_choice_and_no_single_one(self):
        self.vc("voice", "others", "fake:es")
        code, printed = self.vc("voice", "--json")
        found = json.loads(printed)
        self.assertNotIn("others", found)
        by_language = {entry["language"]: entry["others"] for entry in found["languages"]}
        self.assertEqual(by_language["es"], {"voice": "fake:es", "label": "Fake Prueba, es-ES"})
        self.assertEqual(by_language["en"], {"voice": None, "label": None})

    def test_an_old_setting_is_carried_over_by_the_first_command_that_reads_the_settings(self):
        os.makedirs(self.home, exist_ok=True)
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as handle:
            json.dump({"others_voice": "fake:es"}, handle)
        self.assertEqual(self.vc("voice", "others")[1].splitlines()[0], "es: other sessions speak in Fake Prueba (es-ES).")
        with open(os.path.join(self.home, "config.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), {"others_voices": {"es": "fake:es"}})


if __name__ == "__main__":
    unittest.main()
