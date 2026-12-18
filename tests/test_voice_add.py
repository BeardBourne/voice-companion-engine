#!/usr/bin/env python3
"""One voice at a time: `vc voice add` and `vc voice remove`, the voices the user has, and a setup that brings one voice.

The engines are stand-ins (a folder with the record that the engine is installed), the catalogue is the fixture of
tests/fixtures, and every download is a stand-in: no voice and no model is downloaded, and nothing makes a sound.
"""
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from voice_companion import engines  # noqa: E402
from voice_companion import state  # noqa: E402
from voice_companion.engines import catalogue  # noqa: E402
from voice_companion.engines import install  # noqa: E402

FIXTURE = os.path.join(ROOT, "tests", "fixtures", "piper-voices.json")

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: Piper's catalogue
# as the tests keep it.
REACHES = ["tests/fixtures/piper-voices.json"]


class VoiceCase(unittest.TestCase):
    """A private engines folder with a fresh copy of the catalogue, a private settings file, and no network."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.engines_dir = os.path.join(self.tmp.name, "engines")
        os.makedirs(self.engines_dir)
        with open(FIXTURE, encoding="utf-8") as handle:
            voices = json.load(handle)
        state.write_json(os.path.join(self.engines_dir, "piper-voices.json"),
                         {"fetched": time.time(), "revision": "d" * 40, "voices": voices})
        self.config = os.path.join(self.tmp.name, "config.json")
        self.fetched = []
        for patch in (mock.patch.object(engines, "ENGINES_DIR", self.engines_dir),
                      mock.patch.object(state, "CONFIG", self.config),
                      mock.patch.object(catalogue.urllib.request, "urlopen", side_effect=AssertionError("network")),
                      mock.patch.object(install.urllib.request, "urlopen", side_effect=AssertionError("network"))):
            patch.start()
            self.addCleanup(patch.stop)

    def install_engine(self, name, record=None, files=()):
        """An engine that counts as installed: its record, its Python, and the voice files named."""
        home = engines.home(name)
        os.makedirs(os.path.join(home, "venv", "bin"), exist_ok=True)
        python = os.path.join(home, "venv", "bin", "python3")
        with open(python, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\n")
        os.chmod(python, 0o755)
        manifest = {"engine": name}
        if record is not None:
            manifest["voices"] = list(record)
        state.write_json(engines.manifest_path(name), manifest)
        for voice_id in files:
            self.write_voice(name, voice_id)
        return home

    def write_voice(self, name, voice_id, content=b"model"):
        path = engines.voice_file("%s:%s" % (name, voice_id))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(content)
        if name == "piper":
            with open(path + ".json", "w", encoding="utf-8") as handle:
                handle.write("{}")

    def stand_in_fetch(self, url, target, sha256, size=None, say=None, name=None, md5=None, steps=4, least=0):
        """A download that writes a small file and says one progress line, as fetch would."""
        self.fetched.append((url, sha256, md5, steps))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as handle:
            handle.write(b"x" * 10)
        if say and size and size >= least:
            say("      %s: %d%% of %s" % (name, 100, install.megabytes(size)))
        return target

    def settings(self, **values):
        state.write_json(self.config, values)


class AddPiperVoiceTest(VoiceCase):
    def test_add_downloads_that_voice_alone_settings_before_model_and_lists_it(self):
        self.install_engine("piper", files=["en_GB-alba-medium"])
        said = []
        with mock.patch.object(install, "fetch", side_effect=self.stand_in_fetch):
            self.assertEqual(install.add_voice("piper:en_GB-cori-high", say=said.append), 0)
        self.assertEqual([url.rsplit("/", 1)[1] for url, _sha, _md5, _steps in self.fetched],
                         ["en_GB-cori-high.onnx.json", "en_GB-cori-high.onnx"])
        self.assertTrue(all(sha is None and md5 and steps == 20 for _url, sha, md5, steps in self.fetched))
        self.assertTrue(all("/resolve/" + "d" * 40 + "/" in url for url, _sha, _md5, _steps in self.fetched))
        self.assertEqual(said[0], "Adding Piper Cori, High (en-GB): about 114 MB from huggingface.co.")
        self.assertEqual(said[1], "  The voice Cori, High, from Hugging Face: see its page, "
                                  "https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_GB/cori/high/MODEL_CARD.")
        self.assertIn("      Cori, High: 100% of 114 MB", said)
        self.assertEqual(said[-1], "Added Piper Cori, High (en-GB).")
        self.assertEqual([row["id"] for row in engines.own("piper")], ["piper:en_GB-alba-medium", "piper:en_GB-cori-high"])
        self.assertTrue(engines.usable("piper:en_GB-cori-high"))
        self.assertFalse(os.path.exists(os.path.join(self.engines_dir, "downloads", "voice")))  # nothing left behind
        with mock.patch.object(install, "fetch") as fetch:
            install.add_voice("piper:en_GB-cori-high", say=said.append)
        fetch.assert_not_called()
        self.assertEqual(said[-1], "Piper Cori, High (en-GB) is already one of your voices.")

    def test_a_pinned_voice_is_checked_by_its_sha256(self):
        self.install_engine("piper", files=["en_GB-alba-medium"])
        with mock.patch.object(install, "fetch", side_effect=self.stand_in_fetch):
            install.add_voice("piper:es_ES-davefx-medium", say=lambda line: None)
        self.assertTrue(all(sha and md5 is None for _url, sha, md5, _steps in self.fetched))

    def test_a_download_that_fails_or_is_cancelled_changes_nothing(self):
        self.install_engine("piper", files=["en_GB-alba-medium"])

        def failing(url, target, *args, **kwargs):
            if url.endswith(".onnx"):
                raise install.Cancelled("The download was cancelled. Nothing was added.")
            return self.stand_in_fetch(url, target, *args, **kwargs)

        with mock.patch.object(install, "fetch", side_effect=failing):
            with self.assertRaises(install.Cancelled):
                install.add_voice("piper:en_GB-cori-high", say=lambda line: None)
        self.assertEqual(sorted(os.listdir(os.path.join(engines.home("piper"), "voices"))),
                         ["en_GB-alba-medium.onnx", "en_GB-alba-medium.onnx.json"])
        self.assertFalse(os.path.exists(os.path.join(self.engines_dir, "downloads", "voice")))

    def test_a_dry_run_says_what_and_downloads_nothing(self):
        self.install_engine("piper", files=["en_GB-alba-medium"])
        said = []
        with mock.patch.object(install, "fetch") as fetch:
            install.add_voice("piper:en_US-lessac-medium", say=said.append, dry_run=True)
        fetch.assert_not_called()
        self.assertEqual(said[0], "Adding Piper Lessac (en-US): about 63 MB from huggingface.co.")
        self.assertIn("for research use only (Blizzard 2013 licence)", said[1])


class FetchByMD5Test(VoiceCase):
    """The real fetch, with a stand-in for the network: a file of the catalogue is kept only with its size and MD5."""

    def serve(self, body):
        def urlopen(request, timeout=None):
            response = io.BytesIO(body)
            response.headers = {"Content-Length": str(len(body))}
            return response
        return urlopen

    def test_the_right_file_is_kept_and_a_wrong_one_is_refused_and_deleted(self):
        body = b"voice" * 1000
        target = os.path.join(self.tmp.name, "dl", "a.onnx")
        with mock.patch.object(install.urllib.request, "urlopen", side_effect=self.serve(body)):
            install.fetch("https://example.invalid/a.onnx", target, None, len(body), md5=hashlib.md5(body).hexdigest())
        with open(target, "rb") as handle:
            self.assertEqual(handle.read(), body)
        other = os.path.join(self.tmp.name, "dl", "b.onnx")
        with mock.patch.object(install.urllib.request, "urlopen", side_effect=self.serve(body + b"!")):
            with self.assertRaises(install.SetupError) as raised:
                install.fetch("https://example.invalid/b.onnx", other, None, len(body), md5=hashlib.md5(body).hexdigest())
        self.assertIn("is not the expected file", str(raised.exception))
        self.assertFalse(os.path.exists(other) or os.path.exists(other + ".part"))
        with self.assertRaises(install.SetupError):  # neither SHA-256 nor MD5: nothing is trusted
            with mock.patch.object(install.urllib.request, "urlopen", side_effect=self.serve(body)):
                install.fetch("https://example.invalid/c.onnx", os.path.join(self.tmp.name, "dl", "c"), None, len(body))

    def test_progress_comes_in_twentieths_for_a_voice(self):
        body = b"v" * (3 * install.CHUNK)
        said = []
        with mock.patch.object(install.urllib.request, "urlopen", side_effect=self.serve(body)):
            install.fetch("https://example.invalid/a.onnx", os.path.join(self.tmp.name, "dl", "a"), None, len(body),
                          say=said.append, name="Amy, Low", md5=hashlib.md5(body).hexdigest(), steps=20,
                          least=install.CHUNK)
        self.assertEqual(said, ["      Amy, Low: 30% of 3 MB", "      Amy, Low: 65% of 3 MB", "      Amy, Low: 100% of 3 MB"])


class KokoroVoicesTest(VoiceCase):
    def test_the_record_says_which_voices_are_the_users_and_a_file_alone_is_not_enough(self):
        self.install_engine("kokoro", record=["bf_emma"], files=["bf_emma", "af_heart", "am_adam"])
        self.assertEqual([row["id"] for row in engines.own("kokoro")], ["kokoro:bf_emma"])
        self.settings(voices={"en": "kokoro:am_adam"})
        self.assertEqual([row["id"] for row in engines.own("kokoro")], ["kokoro:am_adam", "kokoro:bf_emma"])  # a setting names it

    def test_add_records_it_and_a_file_already_here_needs_no_download(self):
        self.install_engine("kokoro", record=["bf_emma"], files=["bf_emma", "af_heart"])
        said = []
        with mock.patch.object(install, "fetch") as fetch:
            install.add_voice("kokoro:af_heart", say=said.append)
        fetch.assert_not_called()
        self.assertEqual(said, ["Kokoro Heart (en-US) was already on this machine: it is now one of your voices."])
        self.assertEqual(engines.kokoro_record(), ["bf_emma", "af_heart"])
        with mock.patch.object(install, "fetch", side_effect=self.stand_in_fetch):
            install.add_voice("kokoro:ff_siwis", say=said.append)
        self.assertEqual(len(self.fetched), 1)
        self.assertTrue(self.fetched[0][0].endswith("/voices/ff_siwis.bin") and self.fetched[0][1])  # pinned: SHA-256
        self.assertIn("kokoro:ff_siwis", [row["id"] for row in engines.own("kokoro")])

    def test_an_engine_installed_before_the_record_keeps_what_it_could_read_with(self):
        # Every voice file is on disk, as an older setup left it; the record is not there yet.
        self.install_engine("kokoro", record=None, files=list(engines.KOKORO_VOICES))
        self.settings(voice="kokoro:af_heart", others_voices={"en": "kokoro:bm_george"})
        ids = {row["id"].split(":", 1)[1] for row in engines.own("kokoro")}
        self.assertEqual(ids, set(engines.KOKORO_DEFAULTS.values()) | {"af_heart", "bm_george"})
        self.assertIsNone(engines.kokoro_record())
        install.remove_voice("kokoro:hf_alpha", say=lambda line: None)
        self.assertEqual(set(engines.kokoro_record()), ids - {"hf_alpha"})  # the rule is written down once
        self.assertFalse(os.path.exists(engines.voice_file("kokoro:hf_alpha")))


class RemoveVoiceTest(VoiceCase):
    def test_remove_deletes_its_files_and_sets_back_to_auto_every_setting_that_named_it(self):
        self.install_engine("piper", files=["en_GB-alba-medium", "en_GB-cori-medium"])
        self.settings(voice="piper:en_GB-cori-medium", others_voices={"en": "piper:en_GB-cori-medium"},
                      voices={"en": "piper:en_GB-cori-medium", "es": "piper:es_ES-davefx-medium"})
        said = []
        self.assertEqual(install.remove_voice("piper:en_GB-cori-medium", say=said.append), 0)
        self.assertFalse(os.path.exists(engines.voice_file("piper:en_GB-cori-medium")))
        self.assertFalse(os.path.exists(engines.voice_file("piper:en_GB-cori-medium") + ".json"))
        config = state.load_config()
        self.assertEqual((config["voice"], config["others_voices"]), ("auto", {}))
        self.assertEqual(config["voices"], {"es": "piper:es_ES-davefx-medium"})  # another voice's setting stays
        self.assertTrue(said[0].startswith("Removed Piper Cori (en-GB) and freed "))
        self.assertEqual(said[1], "These settings named it and are auto again: voice, voice.en, others_voice.en.")
        self.assertEqual([row["id"] for row in engines.own("piper")], ["piper:en_GB-alba-medium"])

    def test_the_last_voice_leaves_the_engine_in_place_and_says_so(self):
        self.install_engine("piper", files=["en_GB-alba-medium"])
        said = []
        install.remove_voice("piper:en_GB-alba-medium", say=said.append)
        self.assertTrue(engines.installed("piper"))
        self.assertEqual(said[-1], "Piper has no voice now, and stays installed: `vc voice add` adds one, "
                                   "`vc setup piper --remove` removes it.")
        self.assertIsNone(engines.auto_voice("piper", "en"))

    def test_a_voice_that_is_not_here_is_said_and_nothing_changes(self):
        self.install_engine("piper", files=["en_GB-alba-medium"])
        said = []
        self.assertEqual(install.remove_voice("piper:en_GB-cori-high", say=said.append), 0)
        self.assertEqual(said, ["Piper Cori, High (en-GB) is not one of your voices."])
        install.remove_voice("piper:en_GB-alba-medium", say=said.append, dry_run=True)
        self.assertTrue(said[-1].startswith("Would delete Piper Alba (en-GB) ("))
        self.assertTrue(os.path.exists(engines.voice_file("piper:en_GB-alba-medium")))


class AutoVoiceTest(VoiceCase):
    def test_auto_reads_with_the_default_where_the_user_has_it_else_their_first_voice_of_the_language(self):
        self.install_engine("piper", files=["en_GB-cori-medium"])
        self.assertEqual(engines.auto_voice("piper", "en"), "piper:en_GB-cori-medium")  # no Alba here
        self.write_voice("piper", "en_GB-alba-medium")
        self.assertEqual(engines.auto_voice("piper", "en"), "piper:en_GB-alba-medium")
        self.assertIsNone(engines.auto_voice("piper", "es"))  # no Spanish voice: the next engine is asked


class SetupWithOneVoiceTest(VoiceCase):
    def test_kokoro_downloads_the_model_and_the_voice_picked_or_emma(self):
        parts = [path for path, _entry in install._kokoro_parts()]
        self.assertEqual(sorted(path for path in parts if path.startswith("voices/")), ["voices/bf_emma.bin"])
        self.assertIn("onnx/model.onnx", parts)
        heart = [path for path, _entry in install._kokoro_parts("kokoro:af_heart") if path.startswith("voices/")]
        self.assertEqual(heart, ["voices/af_heart.bin"])
        said = []
        install.install_kokoro(say=said.append, dry_run=True, voice="kokoro:af_heart")
        self.assertTrue(any("Kokoro model and the voice Heart" in line for line in said), said)
        with self.assertRaises(install.SetupError):
            install._kokoro_parts("kokoro:nobody")

    def test_piper_with_a_voice_of_the_catalogue_says_its_terms_before_anything(self):
        said = []
        install.install_piper(say=said.append, dry_run=True, voice="piper:en_US-amy-low")
        self.assertTrue(any(line.strip().startswith("the voice Amy, Low") for line in said), said)
        self.assertIn("  The voice Amy, Low, from Hugging Face: see its page, "
                      "https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/amy/low/MODEL_CARD.", said)
        high = []
        install.install_piper(say=high.append, dry_run=True, voice="piper:en_GB-cori-high")
        total = int(high[0].rsplit("about ", 1)[1].split(" MB")[0])
        alba = []
        install.install_piper(say=alba.append, dry_run=True)
        self.assertNotEqual(total, int(alba[0].rsplit("about ", 1)[1].split(" MB")[0]))  # the voice's own size counts

    def test_a_reinstall_keeps_the_users_voices(self):
        kept, home = os.path.join(self.tmp.name, "kokoro.before"), os.path.join(self.tmp.name, "kokoro")
        for voice_id in ("af_heart", "am_adam"):
            os.makedirs(os.path.join(kept, "model", "voices"), exist_ok=True)
            with open(os.path.join(kept, "model", "voices", voice_id + ".bin"), "w", encoding="utf-8") as handle:
                handle.write(voice_id)
        install._keep_voices(kept, home, os.path.join("model", "voices"), ["af_heart.bin"])
        self.assertEqual(os.listdir(os.path.join(home, "model", "voices")), ["af_heart.bin"])  # only the user's


class AddCommandTest(VoiceCase):
    def run_cli(self, *words, tty=False, answer=""):
        from voice_companion import cli
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(sys.stdin, "isatty", return_value=tty), \
                mock.patch("builtins.input", return_value=answer), \
                mock.patch.object(install, "add_voice", return_value=0) as add, \
                mock.patch.object(install, "install_piper", return_value=0) as setup, \
                mock.patch("signal.signal"):
            code = cli.main(list(words))
        return code, out.getvalue(), add, setup

    def test_a_voice_whose_terms_are_not_open_is_not_downloaded_without_a_yes(self):
        self.install_engine("piper", files=["en_GB-alba-medium"])
        code, out, add, _setup = self.run_cli("voice", "add", "piper:en_US-lessac-medium")
        self.assertEqual(code, 1)
        add.assert_not_called()
        self.assertEqual(out.splitlines(), [
            "Piper Lessac (en-US) is for research use only (Blizzard 2013 licence). Read its page before you use it: "
            "https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/lessac/medium/MODEL_CARD",
            "Voices are not part of Voice Companion: you download them and use them under their own licences.",
            "Run `vc voice add piper:en_US-lessac-medium --yes` to download it all the same."])
        code, out, add, _setup = self.run_cli("voice", "add", "piper:en_US-lessac-medium", "--yes")
        self.assertEqual(code, 0)
        add.assert_called_once_with("piper:en_US-lessac-medium", dry_run=False)

    def test_at_a_terminal_it_asks_once_and_takes_yes_or_nothing(self):
        self.install_engine("piper", files=["en_GB-alba-medium"])
        code, out, add, _setup = self.run_cli("voice", "add", "piper:de_DE-thorsten-medium", tty=True, answer="no")
        self.assertEqual(code, 1)
        add.assert_not_called()
        self.assertIn("The terms of Piper Thorsten (de-DE) are not known here: see its page, ", out)
        self.assertIn("Nothing was downloaded.", out)
        code, out, add, _setup = self.run_cli("voice", "add", "piper:es_MX-claude-high", tty=True, answer="yes")
        self.assertEqual(code, 0)
        self.assertIn("Piper Claude, High (es-MX): its origin and terms are unclear: read its page, https://", out)
        add.assert_called_once()

    def test_an_open_voice_asks_nothing_and_a_missing_engine_is_set_up_with_that_voice(self):
        code, out, add, setup = self.run_cli("voice", "add", "en_GB-cori-medium")
        self.assertEqual(code, 0, out)
        add.assert_not_called()
        setup.assert_called_once_with(dry_run=False, voice="piper:en_GB-cori-medium")
        self.assertIn("`vc voice piper:en_GB-cori-medium` reads with it", out)

    def test_an_unknown_voice_and_one_already_here(self):
        code, out, _add, _setup = self.run_cli("voice", "add", "piper:xx_XX-nobody-medium")
        self.assertEqual(code, 1)
        self.assertIn("is not a voice of Kokoro or Piper. `vc voice catalogue` lists them.", out)
        self.install_engine("piper", files=["en_GB-alba-medium"])
        code, out, add, _setup = self.run_cli("voice", "add", "piper:en_GB-alba-medium")
        self.assertEqual((code, out.strip()), (0, "Piper Alba (en-GB) is already one of your voices."))
        add.assert_not_called()

    def test_remove_takes_the_id_with_or_without_the_engines_name(self):
        from voice_companion import cli
        self.install_engine("piper", files=["en_GB-alba-medium", "en_GB-cori-medium"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["voice", "remove", "en_GB-cori-medium"]), 0)
        self.assertIn("Removed Piper Cori (en-GB)", out.getvalue())
        self.assertEqual([row["id"] for row in engines.own("piper")], ["piper:en_GB-alba-medium"])


class VoiceMenuListsTheUsersVoicesTest(VoiceCase):
    def test_vc_voice_json_lists_of_an_engine_only_the_voices_the_user_has(self):
        from voice_companion import cli, voices
        self.install_engine("piper", files=["en_GB-cori-high", "es_ES-davefx-medium"])
        with mock.patch.object(voices, "installed", return_value=()), mock.patch.object(voices, "say_voices", return_value={}), \
                mock.patch.object(voices, "_system_default", return_value=None), mock.patch.object(voices, "STUBBED", False):
            found = cli.voice_choices()
        engine_rows = [(entry["language"], row["label"]) for entry in found["languages"] for row in entry["voices"]
                       if row["engine"]]
        self.assertEqual(engine_rows, [("en", "Piper Cori, High, en-GB"), ("es", "Piper Davefx, es-ES")])
        piper = next(engine for engine in found["engines"] if engine["name"] == "piper")
        self.assertEqual(piper["samples"], "https://rhasspy.github.io/piper-samples/")


class ResampleTest(unittest.TestCase):
    """A low voice speaks at 16000 Hz; its sound is brought to the 22050 Hz the server plays."""

    class Numbers:  # the three NumPy functions resampled() uses, in plain Python
        @staticmethod
        def arange(count):
            return list(range(count))

        @staticmethod
        def linspace(start, stop, count):
            return [start + (stop - start) * index / (count - 1) for index in range(count)] if count > 1 else [start]

        @staticmethod
        def interp(points, xs, ys):
            found = []
            for point in points:
                low = min(int(point), len(ys) - 2)
                found.append(ys[low] + (ys[low + 1] - ys[low]) * (point - low))
            return found

    def test_a_voice_of_another_rate_is_brought_to_the_servers(self):
        from voice_companion.engines import piper_engine
        sound = [0.0, 1.0] * 800  # a tenth of a second at 16000 Hz
        done = piper_engine.resampled(sound, 16000, self.Numbers)
        self.assertEqual(len(done), 2205)  # the same tenth of a second at 22050 Hz
        self.assertIs(piper_engine.resampled(sound, 22050, self.Numbers), sound)

    def test_the_engine_loads_a_voice_that_is_here(self):
        from voice_companion.engines import piper_engine
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "voices"))
            open(os.path.join(tmp, "voices", "en_GB-cori-high.onnx"), "w").close()
            backend = piper_engine.Piper(tmp)
            with mock.patch.object(backend, "_voice") as load:
                backend.load()
            load.assert_called_once_with("en_GB-cori-high")  # Alba is not here
            os.remove(os.path.join(tmp, "voices", "en_GB-cori-high.onnx"))
            with mock.patch.object(backend, "_voice") as load:
                backend.load()
            load.assert_not_called()  # no voice: nothing to read, and no error


if __name__ == "__main__":
    unittest.main()

if sys.platform == "win32":  # skipped on Windows, for the reason given
    import unittest as _win_unittest
    _win_skip = _win_unittest.skip("starts engine servers with POSIX stand-ins and Unix sockets")
    for _win_name, _win_value in list(globals().items()):
        if (isinstance(_win_value, type) and issubclass(_win_value, _win_unittest.TestCase)
                and _win_value is not _win_unittest.TestCase):
            globals()[_win_name] = _win_skip(_win_value)
