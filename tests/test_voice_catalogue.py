#!/usr/bin/env python3
"""What can be added: Piper's catalogue fetched, kept and read from its copy; every voice's size, page and terms.

The catalogue is a stand-in (tests/fixtures/piper-voices.json, cut from Piper's own list), served by a stand-in for
the network: no test reaches huggingface.co, and nothing is downloaded.
"""
import contextlib
import io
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
from voice_companion import engines  # noqa: E402
from voice_companion import state  # noqa: E402
from voice_companion.engines import catalogue  # noqa: E402

FIXTURE = os.path.join(ROOT, "tests", "fixtures", "piper-voices.json")
CLI = os.path.join(ROOT, "voice_companion", "cli.py")

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the `vc` command,
# and Piper's catalogue as the tests keep it.
REACHES = ["voice_companion/cli.py", "tests/fixtures/piper-voices.json"]

REVISION = "c" * 40


def fixture():
    with open(FIXTURE, encoding="utf-8") as handle:
        return json.load(handle)


class Response(io.BytesIO):
    """What urlopen gives: the body, and the header in which Hugging Face names the revision."""

    def __init__(self, body, revision=REVISION):
        super().__init__(body)
        self.headers = {"X-Repo-Commit": revision} if revision else {}


class CatalogueCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.engines_dir = os.path.join(self.tmp.name, "engines")
        self.asked = []
        for patch in (mock.patch.object(engines, "ENGINES_DIR", self.engines_dir),
                      mock.patch.object(state, "CONFIG", os.path.join(self.tmp.name, "config.json")),
                      mock.patch.object(catalogue.urllib.request, "urlopen", side_effect=self.serve)):
            patch.start()
            self.addCleanup(patch.stop)
        self.body = json.dumps(fixture()).encode("utf-8")
        self.offline = False

    def serve(self, request, timeout=None):
        self.asked.append(request.full_url)
        if self.offline:
            raise catalogue.urllib.error.URLError("no network")
        return Response(self.body)


class FetchAndCopyTest(CatalogueCase):
    def test_it_is_fetched_when_asked_kept_with_its_age_and_revision_and_not_fetched_again_within_the_hour(self):
        found = catalogue.piper(now=1000.0)
        self.assertEqual(self.asked, [catalogue.PIPER_CATALOGUE])
        self.assertEqual((found["fetched"], found["revision"], found["age"], found["offline"]), (1000.0, REVISION, 0.0, None))
        self.assertIn("en_GB-alba-medium", found["voices"])
        copy = state.read_json(catalogue.copy_path())
        self.assertEqual((copy["fetched"], copy["revision"]), (1000.0, REVISION))
        again = catalogue.piper(now=1000.0 + catalogue.FRESH - 1)
        self.assertEqual(len(self.asked), 1)  # the copy is fresh: the network is not asked
        self.assertEqual(again["age"], catalogue.FRESH - 1)
        catalogue.piper(now=1000.0 + catalogue.FRESH + 1)
        self.assertEqual(len(self.asked), 2)  # older than FRESH: asked again

    def test_with_the_network_away_the_copy_is_used_however_old_and_says_so(self):
        catalogue.piper(now=1000.0)
        self.offline = True
        found = catalogue.piper(now=1000.0 + 5 * 86400)
        self.assertEqual(found["age"], 5 * 86400)
        self.assertIn("no network", found["offline"])
        self.assertIn("en_GB-cori-high", found["voices"])
        self.assertEqual(catalogue.age_words(found["age"]), "fetched 5 days ago")

    def test_with_neither_network_nor_copy_it_says_what_to_do(self):
        self.offline = True
        with self.assertRaises(catalogue.CatalogueError) as raised:
            catalogue.piper()
        self.assertIn("Could not fetch Piper's list of voices", str(raised.exception))
        self.assertIn("Try again when the network is back.", str(raised.exception))

    def test_only_the_copy_is_read_without_asking(self):
        with self.assertRaises(catalogue.CatalogueError):
            catalogue.piper(ask=False)
        self.assertEqual(self.asked, [])

    def test_entries_that_could_write_elsewhere_or_lack_files_are_left_out(self):
        voices = fixture()
        bad = dict(voices["en_GB-alba-medium"])
        bad["files"] = {"../../evil/en_XX-bad-medium.onnx": {"size_bytes": 1, "md5_digest": "0" * 32},
                        "en/en_XX/bad/medium/en_XX-bad-medium.onnx.json": {"size_bytes": 1, "md5_digest": "0" * 32}}
        voices["en_XX-bad-medium"] = bad
        voices["../escape-x-medium"] = voices["en_GB-alba-medium"]
        lacking = dict(voices["en_GB-alba-medium"])
        lacking["files"] = {path: facts for path, facts in lacking["files"].items() if path.endswith(".onnx")}
        voices["en_GB-lacking-medium"] = lacking
        found = catalogue._usable(voices)
        self.assertNotIn("en_XX-bad-medium", found)
        self.assertNotIn("../escape-x-medium", found)
        self.assertNotIn("en_GB-lacking-medium", found)
        self.assertIn("en_GB-alba-medium", found)
        self.assertEqual(catalogue._usable([1, 2]), {})

    def test_a_reply_that_is_not_a_list_of_voices_keeps_the_copy(self):
        catalogue.piper(now=1000.0)
        self.body = b"<html>busy</html>"
        found = catalogue.piper(now=1000.0 + 2 * catalogue.FRESH)
        self.assertTrue(found["offline"])
        self.assertEqual(found["fetched"], 1000.0)


class RowsTest(CatalogueCase):
    def test_piper_rows_have_size_page_terms_and_whether_they_are_here(self):
        rows, found = catalogue.voices("piper", "en")
        self.assertEqual(found["revision"], REVISION)
        by_id = {row["id"]: row for row in rows}
        self.assertEqual(set(by_id), {"piper:en_GB-alba-medium", "piper:en_GB-cori-medium", "piper:en_GB-cori-high",
                                      "piper:en_GB-vctk-medium", "piper:en_US-lessac-medium", "piper:en_US-amy-low"})
        alba = by_id["piper:en_GB-alba-medium"]
        self.assertEqual((alba["name"], alba["language"], alba["quality"], alba["label"]),
                         ("Alba", "en-GB", "medium", "Piper Alba, en-GB"))
        self.assertEqual(alba["size_bytes"], 63221984 + 6295)  # the model and its settings, not the model card
        self.assertEqual(alba["page"], "https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_GB/alba/medium/MODEL_CARD")
        self.assertEqual((alba["license"], alba["terms"], alba["here"]), ("CC BY 4.0", "open", False))
        self.assertEqual(by_id["piper:en_GB-cori-high"]["label"], "Piper Cori, High, en-GB")
        self.assertEqual(by_id["piper:en_US-amy-low"]["label"], "Piper Amy, Low, en-US")

    def test_the_known_terms_and_every_other_voice_says_see_its_page(self):
        rows, _found = catalogue.voices("piper")
        terms = {row["id"].split(":", 1)[1]: (row["license"], row["terms"]) for row in rows}
        self.assertEqual(terms["en_GB-cori-medium"], ("CC BY 4.0", "open"))
        self.assertEqual(terms["es_ES-davefx-medium"], ("CC0", "open"))
        self.assertEqual(terms["en_US-lessac-medium"], ("for research use only (Blizzard 2013 licence)", "restricted"))
        self.assertEqual(terms["es_MX-claude-high"], ("its origin and terms are unclear: read its page", "unknown"))
        self.assertEqual(terms["de_DE-thorsten-medium"], ("see its page", "unknown"))
        thorsten = next(row for row in rows if row["id"] == "piper:de_DE-thorsten-medium")
        self.assertEqual(thorsten["line"], "The voice Thorsten, from Hugging Face: see its page, "
                                           "https://huggingface.co/rhasspy/piper-voices/blob/main/de/de_DE/thorsten/medium/MODEL_CARD.")

    def test_a_language_with_a_region_keeps_that_region(self):
        rows, _found = catalogue.voices("piper", "es-MX")
        self.assertEqual([row["id"] for row in rows], ["piper:es_MX-claude-high"])
        rows, _found = catalogue.voices("piper", "es")
        self.assertEqual({row["language"] for row in rows}, {"es-ES", "es-MX"})

    def test_kokoro_is_its_own_list_of_voices_it_can_speak_with_the_models_card(self):
        rows, found = catalogue.voices("kokoro")
        self.assertIsNone(found)
        self.assertEqual(self.asked, [])  # Kokoro's list needs no network
        ids = [row["id"] for row in rows]
        self.assertIn("kokoro:af_heart", ids)
        self.assertNotIn("kokoro:jf_alpha", ids)  # no pronunciation data for Japanese yet
        heart = next(row for row in rows if row["id"] == "kokoro:af_heart")
        self.assertEqual((heart["size_bytes"], heart["terms"], heart["license"], heart["label"]),
                         (522240, "open", "Apache-2.0", "Kokoro Heart, en-US"))
        self.assertEqual(heart["page"], "https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX")

    def test_each_engine_names_the_page_where_its_voices_are_heard_first(self):
        self.assertEqual(engines.ENGINES["piper"]["samples"], "https://rhasspy.github.io/piper-samples/")
        self.assertEqual(engines.ENGINES["kokoro"]["samples"], "https://huggingface.co/spaces/hexgrad/Kokoro-TTS")

    def test_lookup_by_id_with_or_without_the_engines_name(self):
        files = fixture()["en_GB-cori-high"]["files"]
        self.assertEqual(catalogue.lookup("piper:en_GB-cori-high")["size_bytes"],
                         sum(facts["size_bytes"] for path, facts in files.items() if not path.endswith("MODEL_CARD")))
        self.assertEqual(catalogue.lookup("en_US-lessac-medium")["id"], "piper:en_US-lessac-medium")
        self.assertEqual(catalogue.lookup("af_heart")["id"], "kokoro:af_heart")
        self.assertIsNone(catalogue.lookup("piper:xx_XX-nobody-medium"))
        self.assertIsNone(catalogue.lookup("kokoro:jf_alpha"))  # not one it can speak
        self.assertIsNone(catalogue.lookup("Samantha"))

    def test_a_pinned_voice_is_found_with_no_network_and_no_copy(self):
        self.offline = True
        alba = catalogue.lookup("piper:en_GB-alba-medium")
        self.assertEqual((alba["size_bytes"], alba["terms"]), (63221984 + 6295, "open"))
        files = catalogue.piper_files("en_GB-alba-medium")
        self.assertEqual([name for _url, name, _size, _sha, _md5 in files],
                         ["en_GB-alba-medium.onnx", "en_GB-alba-medium.onnx.json"])
        self.assertTrue(all(sha and md5 is None for _url, _name, _size, sha, md5 in files))  # pinned: SHA-256
        self.assertTrue(files[0][0].startswith("https://huggingface.co/rhasspy/piper-voices/resolve/a2a2ad27"))

    def test_another_voice_comes_from_the_catalogues_revision_checked_by_md5(self):
        files = catalogue.piper_files("en_GB-cori-high")
        self.assertEqual([(url, name) for url, name, _size, _sha, _md5 in files], [
            ("https://huggingface.co/rhasspy/piper-voices/resolve/%s/en/en_GB/cori/high/en_GB-cori-high.onnx" % REVISION,
             "en_GB-cori-high.onnx"),
            ("https://huggingface.co/rhasspy/piper-voices/resolve/%s/en/en_GB/cori/high/en_GB-cori-high.onnx.json"
             % REVISION, "en_GB-cori-high.onnx.json")])
        self.assertTrue(all(sha is None and len(md5) == 32 for _url, _name, _size, sha, md5 in files))
        with self.assertRaises(catalogue.CatalogueError):
            catalogue.piper_files("xx_XX-nobody-medium")


class VoiceTableTest(CatalogueCase):
    def test_a_piper_voice_is_named_from_its_id_where_the_catalogue_is_not_at_hand(self):
        self.assertEqual(engines.piper_folder("en_US-libritts_r-medium"), "en/en_US/libritts_r/medium")
        self.assertEqual(engines.voice_page("piper:es_MX-claude-high"),
                         "https://huggingface.co/rhasspy/piper-voices/blob/main/es/es_MX/claude/high/MODEL_CARD")
        self.assertIsNone(engines.find("piper:de_DE-thorsten-medium"))  # neither pinned, in a copy, nor here
        catalogue.piper()
        thorsten = engines.find("piper:de_DE-thorsten-medium")
        self.assertEqual((thorsten["name"], thorsten["language"], thorsten["quality"]), ("Thorsten", "de-DE", "medium"))
        self.assertEqual(engines.label("piper:es_ES-carlfm-x_low"), "Piper Carlfm, Extra Low (es-ES)")

    def test_the_setup_says_the_one_voice_it_brings_with_its_terms(self):
        lines = [part["line"] for part in engines.terms("piper", "piper:en_US-lessac-medium")]
        self.assertEqual(lines[1], "The voice Lessac, from Hugging Face: for research use only (Blizzard 2013 licence), "
                                   "https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/lessac/medium/MODEL_CARD.")
        self.assertEqual([part["line"] for part in engines.terms("piper")][1], "The voice Alba, from Hugging Face: CC BY 4.0.")
        self.assertFalse(any(part["what"].startswith("The voice") for part in engines.engine_parts("piper")))
        self.assertEqual(engines.first_voice("piper"), "piper:en_GB-alba-medium")
        self.assertEqual(engines.first_voice("kokoro"), "kokoro:bf_emma")
        self.assertIsNone(engines.first_voice("espeak"))


class CatalogueCommandTest(CatalogueCase):
    def run_cli(self, *words):
        from voice_companion import cli
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(engines, "installed", return_value=False):
            code = cli.main(list(words))
        return code, out.getvalue()

    def test_the_json_has_each_engine_its_samples_its_setup_and_its_voices(self):
        code, out = self.run_cli("voice", "catalogue", "--json")
        self.assertEqual(code, 0)
        found = json.loads(out)
        self.assertEqual(found["note"], "Voices are not part of Voice Companion: you download them and use them under "
                                        "their own licences.")
        by_name = {engine["name"]: engine for engine in found["engines"]}
        self.assertEqual(sorted(by_name), ["kokoro", "piper"])
        piper = by_name["piper"]
        self.assertEqual(piper["samples"], "https://rhasspy.github.io/piper-samples/")
        self.assertEqual((piper["installed"], piper["catalogue"]["revision"], piper["catalogue"]["error"]),
                         (False, REVISION, None))
        self.assertIn("en-GB", piper["languages"])
        self.assertGreater(piper["setup_bytes"], 100 * 1000 * 1000)  # the runtime and the packages, before a voice
        self.assertFalse(any(part["line"].startswith("The voice") for part in piper["downloads"]))
        self.assertEqual(len(piper["voices"]), len(fixture()))
        self.assertEqual(set(piper["voices"][0]), {"id", "engine", "name", "language", "quality", "label", "size_bytes",
                                                   "page", "license", "terms", "line", "here"})

    def test_a_language_and_an_engine_narrow_it_and_the_text_says_where_to_hear_them(self):
        code, out = self.run_cli("voice", "catalogue", "piper", "es")
        self.assertEqual(code, 0)
        self.assertIn("Piper: 3 voices for es (its list fetched just now). Hear them first: "
                      "https://rhasspy.github.io/piper-samples/", out)
        self.assertIn("piper:es_MX-claude-high", out)
        self.assertNotIn("kokoro:", out)
        self.assertIn("Voices are not part of Voice Companion", out)
        code, out = self.run_cli("voice", "catalogue", "nonsense-word")
        self.assertEqual(code, 1)

    def test_with_no_list_at_all_piper_says_why_and_kokoro_still_lists(self):
        self.offline = True
        code, out = self.run_cli("voice", "catalogue", "--json")
        piper = next(engine for engine in json.loads(out)["engines"] if engine["name"] == "piper")
        self.assertIn("Could not fetch Piper's list of voices", piper["catalogue"]["error"])
        self.assertEqual(piper["voices"], [])
        code, out = self.run_cli("voice", "catalogue", "piper")
        self.assertEqual(code, 1)


class CommandLineTest(unittest.TestCase):
    """The real command, in a private home with a copy of the catalogue: the network is never needed."""

    def test_catalogue_from_the_copy_in_a_private_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = support.env_for(tmp)
            os.makedirs(os.path.join(env["VC_HOME"], "engines"))
            import time
            with open(os.path.join(env["VC_HOME"], "engines", "piper-voices.json"), "w", encoding="utf-8") as handle:
                json.dump({"fetched": time.time(), "revision": REVISION, "voices": fixture()}, handle)
            done = subprocess.run([sys.executable, CLI, "voice", "catalogue", "piper", "de", "--json"], env=env,
                                  capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        voices = json.loads(done.stdout)["engines"][0]["voices"]
        self.assertEqual([row["id"] for row in voices], ["piper:de_DE-thorsten-medium"])


if __name__ == "__main__":
    unittest.main()
