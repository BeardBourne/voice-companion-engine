#!/usr/bin/env python3
"""The vc command line: the commands there are, help, settings and voices are checked, and a voice menu's list.

The switch, doctor and setup are in test_cli_switch.py, speeds in test_cli_speed.py and `vc say` in
test_cli_say.py; what they share is in cli_support.py."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cli_support  # noqa: E402
from cli_support import installed_english_voice  # noqa: E402
from cli_support import CLI  # noqa: E402
from voice_companion import cli as vc_cli  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the `vc` command.
REACHES = ["voice_companion/cli.py"]

ENGLISH_VOICE = installed_english_voice()


class CliTest(cli_support.CliCase):
    """The commands there are, help, settings that are checked, and the voices."""

    def test_unknown_voice_is_rejected(self):
        bad = self.vc("voice", "Samantah")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("No installed voice is named Samantah", bad.stdout)
        self.assertIn("Run `vc voice` to list them", bad.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.home, "config.json")))  # nothing was chosen
        if not ENGLISH_VOICE:
            self.skipTest("no English voice is installed")
        good = self.vc("voice", ENGLISH_VOICE)
        self.assertEqual(good.returncode, 0, good.stdout)
        self.assertIn("The voice is now ", good.stdout)
        self.assertEqual(self.config()["voice"], ENGLISH_VOICE)
        # The name may be typed as several words, as in a typed command.
        self.assertEqual(self.vc("voice", *ENGLISH_VOICE.split()).returncode, 0)
        self.assertEqual(self.config()["voice"], ENGLISH_VOICE)
        self.assertEqual(self.vc("voice", "auto").returncode, 0)
        self.assertEqual(self.config()["voice"], "auto")
        # The settings file takes the same words, as an escape hatch.
        self.assertEqual(self.vc("config", "voice", "Samantah").returncode, 1)
        self.assertEqual(self.vc("config", "voice", ENGLISH_VOICE).returncode, 0)

    def with_espeak_voices(self):
        """eSpeak NG's voices, as an installed engine in the private home: a filter has voices to match on any
        system, also where there are none of `say` (Linux). Nothing is run."""
        folder = os.path.join(self.home, "engines", "espeak")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "installed.json"), "w", encoding="utf-8") as handle:
            json.dump({"engine": "espeak"}, handle)
        self.env["VC_ESPEAK"] = sys.executable  # an executable file is all that listing eSpeak's voices asks

    def test_a_voice_that_is_not_named_lists_the_voices_that_match_it(self):
        self.with_espeak_voices()  # voices to match, also on a machine with no voices of `say`
        out = self.vc("voice", "en")
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertIn("No voice is named en. These voices match it:", out.stdout)
        self.assertIn("Use one of these names with `vc voice NAME`.", out.stdout)
        self.assertIn("espeak:en-us", out.stdout)  # the engine voices the user has
        self.assertNotIn("kokoro:", out.stdout)  # no kokoro is installed in this home
        self.assertFalse(os.path.exists(os.path.join(self.home, "config.json")))  # nothing was chosen
        nothing = self.vc("voice", "zzzz")
        self.assertEqual(nothing.returncode, 1)
        self.assertNotIn("These voices match", nothing.stdout)

    def test_voice_for_one_language(self):
        if not ENGLISH_VOICE:
            self.skipTest("no English voice is installed")
        self.assertEqual(self.vc("config", "voice.en").stdout.strip(), "voice.en=auto")
        good = self.vc("config", "voice.EN", ENGLISH_VOICE)
        self.assertEqual(good.stdout.strip(), "voice.en=" + ENGLISH_VOICE)
        self.assertEqual(self.config()["voices"], {"en": ENGLISH_VOICE})
        self.assertIn("voice.en=" + ENGLISH_VOICE, self.vc("config").stdout)
        self.assertIn("(your choice)", self.vc("voice").stdout)
        bad = self.vc("config", "voice.ja", "Kyokoo")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("vc voice ja", bad.stdout)
        self.assertEqual(self.vc("config", "voice.japanese!", ENGLISH_VOICE).returncode, 1)
        self.assertEqual(self.vc("config", "voice.en", "auto").stdout.strip(), "voice.en=auto")
        self.assertEqual(self.config()["voices"], {})

    def test_the_voice_of_other_sessions(self):
        shown = self.vc("voice", "others")
        self.assertEqual(shown.returncode, 0, shown.stdout)
        self.assertIn("Other sessions speak in the main session's voice.", shown.stdout)
        self.assertIn("vc voice others NAME", shown.stdout)
        bad = self.vc("voice", "others", "Samantah")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("No installed voice is named Samantah", bad.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.home, "config.json")))  # nothing was chosen
        self.with_espeak_voices()  # voices to match, also on a machine with no voices of `say`
        self.assertIn("vc voice others NAME", self.vc("voice", "others", "en").stdout)  # a filter lists what matches
        if not ENGLISH_VOICE:
            self.skipTest("no English voice is installed")
        good = self.vc("voice", "others", *ENGLISH_VOICE.split())  # typed as several words, too
        self.assertEqual(good.returncode, 0, good.stdout)
        self.assertIn("en: other sessions now speak in ", good.stdout)
        self.assertEqual(self.config()["others_voices"], {"en": ENGLISH_VOICE})  # under its own language
        self.assertEqual(self.config().get("voice", "auto"), "auto")  # the voice of all is left alone
        shown = self.vc("voice", "others").stdout
        self.assertIn("en: other sessions speak in ", shown)
        self.assertIn("vc voice others auto` gives them the main session's voice again", shown)
        self.assertIn("others_voice.en=" + ENGLISH_VOICE, self.vc("config").stdout)
        self.assertIn("vc voice others auto", self.vc("voice").stdout)
        self.assertEqual(self.vc("voice", "others", "auto").stdout.strip(),
                         "Other sessions speak in the main session's voice again.")
        self.assertIn("auto is the main session's voice", self.vc("help").stdout)
        self.assertIn("Other sessions speak in the main session's voice;", self.vc("voice").stdout)
        self.assertEqual(self.config()["others_voices"], {})
        # The settings file takes the same words, as an escape hatch.
        self.assertEqual(self.vc("config", "others-voice", "Samantah").returncode, 1)
        self.assertTrue(self.vc("config", "others-voice", ENGLISH_VOICE).stdout.strip().startswith("en: other sessions now"))
        self.assertEqual(self.vc("config", "others-voice.en").stdout.strip(), "others_voice.en=" + ENGLISH_VOICE)

    def test_voice_alone_lists_a_voice_per_language(self):
        out = self.vc("voice").stdout
        for language in ("en", "ja", "zh", "es"):
            self.assertRegex(out, r"(?m)^%s\s+\S" % language)
        self.assertIn("vc voice NAME", out)
        self.assertIn("vc config voice.ja NAME", out)
        for gone in ("vc voices", "vc status", "vc history"):
            self.assertNotIn(gone, out)

    def test_unknown_setting(self):
        result = self.vc("config", "volume", "11")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Unknown setting", result.stdout)

    def test_help_explains_the_media_keys(self):
        out = self.vc("help").stdout
        self.assertIn("Double-press that key. Stop: end what plays, and drop what waits.", out)
        self.assertIn("vc say", out)
        # What two quick presses do, in matching words for the two keys: a paragraph, and at the edges the
        # reading before or after (Controller.paragraph_back and paragraph_forward; tests.test_playback).
        self.assertIn("The previous media key. Go back to the sentence before this one, wherever in it you are.", out)
        self.assertIn("Double-press that key. Go back to the start of the paragraph before this one; from the first "
                      "paragraph, to the last paragraph of the reading before it (in the first reading, to its "
                      "start).", out)
        self.assertIn("Double-press that key. Skip to the start of the next paragraph; from the last paragraph, to "
                      "the next reading.", out)
        self.assertIn("previous | next", out)
        self.assertIn("what the keys do: once a sentence, twice quickly a paragraph", out)
        self.assertNotIn("quickly a reading", out)
        self.assertNotIn("Say the sentence again", out)
        # The reader has no sessions of its own to move the voice between.
        for word in ("vc here", "vc sessions", "vc move", "vc report"):
            self.assertNotIn(word, out)

    def test_the_commands_there_are(self):
        from voice_companion import cli
        self.assertEqual(sorted(cli.command_names()),
                         sorted(["on", "off", "help", "doctor", "play", "pause", "stop", "previous", "next", "keys",
                                 "voice", "speed", "faster", "slower", "test", "say", "setup"]))
        # Hidden: the settings file, and what programs and installers start.
        self.assertEqual(sorted(cli.command_names(hidden=True)), ["bridge", "config", "helpers", "mcp", "state"])

    def test_help_lists_every_command_once_and_the_hidden_ones_never(self):
        from voice_companion import cli
        out = self.vc("help").stdout
        words, typed = self.typed_commands(out)
        self.assertEqual(words, set(cli.command_names()))
        self.assertEqual(len(typed), len(set(typed)), typed)
        for hidden in cli.command_names(hidden=True):
            self.assertNotIn("vc " + hidden, out)
        self.assertEqual(self.vc("--help").stdout, out)  # and the usual way to ask gives the same
        self.assertEqual(self.vc("-h").stdout, out)

    def test_a_front_end_lists_its_own_commands_after_the_state_and_help(self):
        from voice_companion import cli

        class FrontEnd(cli.Profile):
            help_lines = (cli.command_line("read", "read mode"),)

            def add_parsers(self, sub):
                sub.add_parser("read")

        lines = [line for line in cli.help_text(FrontEnd()).splitlines() if line.startswith("vc ")]
        names = [line[3:29].split()[0] if line[3:29].strip() else "" for line in lines]  # "" is the state's line
        self.assertEqual(names[:4], ["", "help", "read", "on"])
        self.assertEqual(lines[2], "vc read                      read mode")
        self.assertEqual(cli.command_names(FrontEnd())[-1], "read")
        # The reader on its own has no such line, and a command only a front end has is no command of the reader.
        self.assertNotIn("vc read", cli.help_text())
        self.assertEqual(cli.run(["read"])[0], 1)

    def test_the_commands_that_are_gone_are_not_commands(self):
        for word in ("status", "history", "replay", "back", "forward", "resume", "interrupt", "toggle", "voices",
                     "sessions", "here", "move"):
            for typed in ((word,), ("--session", "s-one", word)):
                out = self.vc(*typed)
                self.assertEqual((out.returncode, out.stdout.strip()),
                                 (1, "`%s` is not a command. Type `vc help` for the commands." % word), typed)
        self.assertEqual(self.vc("replay", "2").returncode, 1)  # a command is the first word that is no option

    def test_a_line_that_cannot_be_run_as_typed_gets_one_line_and_never_the_usage(self):
        # Inside a session a front end shows what this prints: argparse's usage listed the hidden commands too.
        for typed, said in (
            (("on", "please"), "`on` takes nothing after it. Type `vc help` for the commands."),
            (("--session", "s-one", "help", "me"), "`help` takes nothing after it. Type `vc help` for the commands."),
            # Only the words a command does not take are named: `speed` takes a number.
            (("speed", "230", "now"), "`speed` does not take `now`. Type `vc help` for the commands."),
            (("helpers",), "`helpers` needs more after it. Type `vc help` for the commands."),
            (("helpers", "bogus"), "`helpers` does not take `bogus`. Type `vc help` for the commands."),
            (("--bogus",), "`--bogus` is not a command. Type `vc help` for the commands."),
            # A shortened --help is no way into argparse's usage either.
            (("speed", "--he"), "`speed` does not take `--he`. Type `vc help` for the commands."),
            (("--session", "s-one", "pause", "--hel"), "`pause` takes nothing after it. Type `vc help` for the commands."),
            (("voice", "Samantha", "--h"), "`voice` does not take `--h`. Type `vc help` for the commands."),
        ):
            out = self.vc(*typed)
            self.assertEqual((out.returncode, out.stdout.strip(), out.stderr), (1, said, ""), typed)
        # -h and --help are the help wherever they are, also after the --session a front end puts first.
        listing = self.vc("help").stdout
        for typed in (("--session", "s-one", "-h"), ("--session", "s-one", "--help"), ("pause", "-h")):
            out = self.vc(*typed)
            self.assertEqual((out.returncode, out.stdout), (0, listing), typed)

    def test_help_says_what_next_does_with_nothing_newer_and_what_voice_shows(self):
        out = self.vc("help").stdout
        self.assertIn("The next media key. Skip to the next sentence; with nothing newer, say where things stand.", out)
        self.assertIn("the voice: with a name, use it; without one, the voice each language gets", out)
        self.assertNotIn("list the voices", out)

    def test_a_front_end_has_the_commands_written_as_they_are_typed_where_it_runs(self):
        lines = [line for line in self.run_where_the_slash_is_typed("help").splitlines() if "vc " in line]
        self.assertIn("/vc %-26s%s" % ("help", "this list"), lines)
        self.assertEqual([line for line in lines if not line.startswith("/vc ")], [])
        for typed, said in (
            (("status",), "`status` is not a command. Type `/vc help` for the commands."),
            (("on", "please"), "`on` takes nothing after it. Type `/vc help` for the commands."),
        ):
            self.assertEqual(self.run_where_the_slash_is_typed(*typed).strip(), said, typed)
        said = self.run_where_the_slash_is_typed("speed")
        for typed in ("`/vc faster`", "`/vc slower`", "`/vc speed 1.5x`", "`/vc speed NUMBER`"):
            self.assertIn(typed, said)
        self.assertEqual(self.run_where_the_slash_is_typed("speed", "5x").strip(),
                         "A multiple of the normal speed is from 0.5× to 4×.")
        self.assertIn("Choose one with `/vc voice NAME`.", self.run_where_the_slash_is_typed("voice"))
        self.vc("off")
        self.assertEqual(self.run_where_the_slash_is_typed("next").strip(),
                         "Voice Companion is off. Type `/vc on` to turn it on.")
        # A terminal keeps `vc`.
        self.assertEqual(self.vc("next").stdout.strip(), "Voice Companion is off. Type `vc on` to turn it on.")

    def test_every_command_it_names_is_in_quotes_and_the_last_two_are_joined_by_or(self):
        out = self.vc("setup", "bogus")
        self.assertEqual((out.returncode, out.stdout.strip()), (1, (
            "`vc setup bogus` is not known. Use `vc setup`, `vc setup quick-action`, `vc setup reader`, "
            "`vc setup espeak`, `vc setup kokoro` or `vc setup piper`.")))
        self.assertEqual(out.stdout.count("`") % 2, 0)  # no quote is left open


class FakeVoice:
    """A voice as AVFoundation lists it."""

    def __init__(self, name, language, identifier):
        self.row = (name, language, identifier)

    def name(self):
        return self.row[0]

    def language(self):
        return self.row[1]

    def identifier(self):
        return self.row[2]


class VoicesFilterTest(unittest.TestCase):
    """`vc voices FILTER` lists the voices of a language when the filter names one, and no others.

    "en" is also inside "Enhanced" and "eloquence", which every language has a voice of, so the German
    voices came first in the list for en. No test lists the voices of this Mac or runs say.
    """

    LISTED = (
        ("Samantha", "en-US", "com.apple.voice.compact.en-US.Samantha"),
        ("Daniel", "en-GB", "com.apple.voice.enhanced.en-GB.Daniel"),
        ("Anna", "de-DE", "com.apple.voice.enhanced.de-DE.Anna"),
        ("Eddy", "de-DE", "com.apple.eloquence.de-DE.Eddy"),
        ("Kyoko", "ja-JP", "com.apple.voice.compact.ja-JP.Kyoko"),
        ("Meijia", "zh-TW", "com.apple.voice.compact.zh-TW.Meijia"),
        ("Tingting", "zh-CN", "com.apple.voice.compact.zh-CN.Tingting"),
    )

    def printed(self, needle, avfoundation, say=None):
        """What `vc voices NEEDLE` prints, with made-up lists of voices, none of an engine, and `say` never run."""
        from voice_companion import cli, engines, voices
        out = io.StringIO()
        with mock.patch.dict(sys.modules, {"AVFoundation": avfoundation}), \
                mock.patch.object(engines, "voices", return_value=[]), \
                mock.patch.object(voices, "say_voices", return_value=say or {}), contextlib.redirect_stdout(out):
            cli.print_voices(needle)
        return out.getvalue().splitlines()

    def names(self, needle):
        speech = types.SimpleNamespace(speechVoices=lambda: [FakeVoice(*row) for row in self.LISTED])
        lines = self.printed(needle, types.SimpleNamespace(AVSpeechSynthesisVoice=speech))
        return [line[:22].strip() for line in lines]

    def test_a_language_lists_its_voices_and_no_others(self):
        self.assertEqual(self.names("en"), ["Daniel", "Samantha"])
        self.assertEqual(self.names("EN"), ["Daniel", "Samantha"])
        self.assertEqual(self.names("de"), ["Anna", "Eddy"])
        self.assertEqual(self.names("ja"), ["Kyoko"])

    def test_a_region_lists_its_voices(self):
        self.assertEqual(self.names("en-GB"), ["Daniel"])
        self.assertEqual(self.names("zh"), ["Tingting", "Meijia"])
        self.assertEqual(self.names("zh-Hant"), ["Meijia"])
        self.assertEqual(self.names("zh-Hans"), ["Tingting"])

    def test_any_other_filter_is_a_part_of_a_name(self):
        self.assertEqual(self.names("enhanced"), ["Anna", "Daniel"])  # in the identifier
        self.assertEqual(self.names("kyo"), ["Kyoko"])
        self.assertEqual(self.names("ann"), ["Anna"])  # as short as a language, but no voice speaks one called that
        self.assertEqual(self.names("eloquence"), ["Eddy"])

    def test_nothing_matching_says_so(self):
        self.assertEqual(self.names("xx"), ["No matching voices."])

    def test_the_list_of_say_is_filtered_the_same_way(self):
        # What `say -v ?` lists: "en" is inside Karen, Ellen, Milena, French and Enhanced.
        say = {
            "karen": ("Karen", "en-AU"), "ellen": ("Ellen", "nl-BE"), "milena": ("Milena", "ru-RU"),
            "eddy (french (canada))": ("Eddy (French (Canada))", "fr-CA"),
            "eddy (english (uk))": ("Eddy (English (UK))", "en-GB"), "anna (enhanced)": ("Anna (Enhanced)", "de-DE"),
        }
        lines = self.printed("en", None, say)  # no AVFoundation: only `say` lists voices
        self.assertEqual(lines[:2], ["Eddy (English (UK))", "Karen"])
        self.assertEqual(len(lines), 3)  # and the line that says how to get more
        self.assertEqual(self.printed("enhanced", None, say)[0], "Anna (Enhanced)")


class VoiceChoicesTest(unittest.TestCase):
    """`vc voice --json`: per language the voice it gets, who chose it, and what could read it, for a voice menu.

    The voices are made up; no test lists the voices of this Mac, runs `say` or asks an engine's installer.
    """

    def choices(self, config, installed, engines_installed=(), supported=("kokoro", "piper"), have=()):
        from voice_companion import cli, engines, state as vc_state, voices
        from voice_companion.engines import install

        def own(name, language=None):  # the engine voices the user has: `have`
            rows = [engines.find(voice) for voice in have if voice.startswith(name + ":")]
            return [row for row in rows if not language or row["language"].split("-")[0] == language.split("-")[0]]

        def checked(name):
            def check():
                if name not in supported:
                    raise install.SetupError("%s does not run here." % name)
            return check

        patches = [mock.patch.object(vc_state, "load_config", return_value=dict(vc_state.default_config(), **config)),
                   mock.patch.object(voices, "installed", return_value=installed),
                   mock.patch.object(voices, "_system_default", return_value=None),
                   mock.patch.object(voices, "say_voices", return_value={}),
                   mock.patch.object(voices, "STUBBED", False),
                   mock.patch.object(engines, "installed", side_effect=lambda name: name in engines_installed),
                   mock.patch.object(engines, "own", side_effect=own),
                   mock.patch.object(install, "removal_bytes", return_value=1_100_000_000)]
        for name in ("kokoro", "piper", "espeak"):
            patches.append(mock.patch.object(install, name + "_supported", checked(name)))
            patches.append(mock.patch.object(install, name + "_plan", return_value=[("all", "here", 1000)]))
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            return json.loads(json.dumps(cli.voice_choices()))

    def spanish(self):
        from voice_companion.voices import Voice as V
        return (
            V("com.apple.voice.compact.es-ES.Monica", "Mónica", "es-ES", 1, False),
            V("com.apple.voice.super-compact.es-ES.Monica", "Mónica", "es-ES", 1, False),
            V("com.apple.voice.enhanced.es-ES.Monica", "Mónica", "es-ES", 2, False),
            V("com.apple.voice.premium.es-ES.Marisol", "Marisol (Premium)", "es-ES", 3, False),
            V("com.apple.ttsbundle.gryphon_Carmen_es-MX_premium", "Voice 2", "es-MX", 2, True),
        )

    def language(self, found, tag):
        return next(entry for entry in found["languages"] if entry["language"] == tag)

    def test_the_default_voice_is_the_best_installed_and_nobody_chose_it(self):
        es = self.language(self.choices({}, self.spanish()), "es")
        self.assertEqual(es["chosen_by"], None)
        apple = [row for row in es["voices"] if row["engine"] is None]
        self.assertEqual([row["label"] for row in apple],
                         ["Siri Voice 2, es-MX", "Marisol, Premium, es-ES", "Mónica, Enhanced, es-ES", "Mónica, es-ES"])
        self.assertEqual([row["quality"] for row in apple], ["siri", "premium", "enhanced", "basic"])
        self.assertEqual([row["used"] for row in apple], [True, False, False, False])

    def test_a_voice_chosen_for_a_language_and_the_voice_of_all_are_told_apart(self):
        found = self.choices({"voice": "com.apple.ttsbundle.gryphon_Carmen_es-MX_premium",
                              "voices": {"es": "com.apple.voice.enhanced.es-ES.Monica"}}, self.spanish())
        es = self.language(found, "es")
        self.assertEqual((es["chosen_by"], es["voice"]), ("voice.es", "com.apple.voice.enhanced.es-ES.Monica"))
        self.assertEqual([row["label"] for row in es["voices"] if row["used"]], ["Mónica, Enhanced, es-ES"])
        found = self.choices({"voice": "com.apple.ttsbundle.gryphon_Carmen_es-MX_premium"}, self.spanish())
        self.assertEqual(self.language(found, "es")["chosen_by"], "voice")
        self.assertIsNone(self.language(found, "en")["chosen_by"])  # a Spanish voice of all does not read English

    def test_engines_say_whether_they_are_installed_or_can_be_and_only_those_offer_voices(self):
        found = self.choices({}, self.spanish(), engines_installed=("piper",), supported=("kokoro",),
                             have=("piper:es_ES-davefx-medium",))
        engines = {engine["name"]: engine for engine in found["engines"]}
        self.assertEqual({name: (engine["installed"], engine["supported"]) for name, engine in engines.items()},
                         {"espeak": (False, False), "kokoro": (False, True), "piper": (True, False)})
        self.assertEqual(engines["espeak"]["why"], "espeak does not run here.")
        self.assertEqual(engines["kokoro"]["download_bytes"], 1000)
        offered = {row["engine"] for row in self.language(found, "es")["voices"] if row["engine"]}
        self.assertEqual(offered, {"piper"})  # the voices the user has: of an installed engine only
        self.assertIn("Piper Davefx, es-ES", [row["label"] for row in self.language(found, "es")["voices"]])
        self.assertNotIn("Piper Claude, es-MX", [row["label"] for row in self.language(found, "es")["voices"]])

    def test_the_voice_of_other_sessions_is_null_with_the_main_sessions_voice(self):
        found = self.choices({}, self.spanish())
        self.assertNotIn("others", found)  # one per language now
        self.assertEqual(self.language(found, "es")["others"], {"voice": None, "label": None})

    def test_the_voice_of_other_sessions_is_the_id_and_line_of_its_row(self):
        found = self.choices({"others_voices": {"es": "com.apple.voice.enhanced.es-ES.Monica"}}, self.spanish())
        self.assertEqual(self.language(found, "es")["others"], {"voice": "com.apple.voice.enhanced.es-ES.Monica",
                                                                "label": "Mónica, Enhanced, es-ES"})
        # A smaller copy of a listed voice is that row: a menu finds its check mark by the id.
        found = self.choices({"others_voices": {"es": "com.apple.voice.super-compact.es-ES.Monica"}}, self.spanish())
        row = next(row for row in self.language(found, "es")["voices"] if row["label"] == "Mónica, es-ES")
        self.assertEqual(self.language(found, "es")["others"], {"voice": row["id"], "label": "Mónica, es-ES"})

    def test_an_engine_voice_of_other_sessions_and_one_that_cannot_read_now(self):
        from voice_companion import engines
        with mock.patch.object(engines, "downloaded", return_value=True):
            found = self.choices({"others_voices": {"en": "piper:en_GB-cori-medium"}}, self.spanish(),
                                 engines_installed=("piper",), have=("piper:en_GB-cori-medium",))
        self.assertEqual(self.language(found, "en")["others"], {"voice": "piper:en_GB-cori-medium", "label": "Piper Cori, en-GB"})
        with mock.patch.object(engines, "downloaded", return_value=False):
            found = self.choices({"others_voices": {"en": "piper:en_GB-cori-medium"}}, self.spanish(), engines_installed=("piper",))
        self.assertEqual(self.language(found, "en")["others"], {"voice": "piper:en_GB-cori-medium", "label": "Piper Cori, en-GB"})
        self.assertNotIn("piper:en_GB-cori-medium", [row["id"] for row in self.language(found, "en")["voices"]])
        # its files are not here: it is not listed, and no setting takes it now

    def test_engines_say_the_disk_they_take_and_what_they_download_under_which_licence(self):
        from voice_companion import engines
        found = self.choices({}, self.spanish(), engines_installed=("piper",), have=("piper:es_ES-davefx-medium",))
        by_name = {engine["name"]: engine for engine in found["engines"]}
        self.assertEqual((by_name["piper"]["disk_bytes"], by_name["kokoro"]["disk_bytes"]), (1_100_000_000, 0))
        self.assertEqual(by_name["piper"]["downloads"], engines.terms("piper"))
        self.assertIn("The voice Alba, from Hugging Face: CC BY 4.0.", [part["line"] for part in by_name["piper"]["downloads"]])
        self.assertEqual(by_name["kokoro"]["licenses"], engines.LICENSES_URL)
        davefx = next(row for row in self.language(found, "es")["voices"] if row["id"] == "piper:es_ES-davefx-medium")
        self.assertEqual((davefx["license"], davefx["source"]), engines.voice_terms("piper:es_ES-davefx-medium"))
        monica = next(row for row in self.language(found, "es")["voices"] if row["engine"] is None)
        self.assertEqual((monica["license"], monica["source"]), (None, None))

    def test_a_voice_the_engine_offers_no_more_is_listed_where_a_setting_reads_with_it(self):
        from voice_companion import engines
        with mock.patch.object(engines, "downloaded", return_value=True):
            found = self.choices({"voices": {"en": "piper:en_US-lessac-medium"}}, self.spanish(), engines_installed=("piper",),
                                 have=("piper:en_US-lessac-medium",))
        en = self.language(found, "en")
        used = [row for row in en["voices"] if row["used"]]
        self.assertEqual([(row["label"], row["installed"]) for row in used], [("Piper Lessac, en-US", True)])
        self.assertEqual(en["chosen_by"], "voice.en")
        found = self.choices({}, self.spanish(), engines_installed=("piper",))
        self.assertNotIn("Piper Lessac, en-US", [row["label"] for row in self.language(found, "en")["voices"]])

    def test_it_is_one_json_object_on_the_command_line(self):
        from voice_companion import cli
        out = io.StringIO()
        with mock.patch.object(cli, "voice_choices", return_value={"languages": [], "engines": []}), \
                contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["voice", "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue()), {"languages": [], "engines": []})


class SetupReaderTest(unittest.TestCase):
    """`vc setup reader` fetches the app's repository and runs its install.sh.

    Git and install.sh are stand-ins here, and the platform is whatever a test says: nothing is cloned or installed.
    The home folder, where the app's repository is kept, is a folder of the test.
    """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.join(tmp.name, "home")
        self.folder = os.path.join(self.home, "reader-app")  # where the repository is kept
        self.fetches = 0  # how many repositories were fetched: the file `fetch` in each says which it is
        self.calls = []  # (argv, keywords) of every process it started
        self.clone_status = 0
        self.script_status = 0
        self.has_script = True
        self.problem = None  # what starting git raises
        self.platform = types.SimpleNamespace(platform="darwin")
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(mock.patch.object(vc_cli, "sys", self.platform))
        stack.enter_context(mock.patch.object(vc_cli.vc_state, "VC_HOME", self.home))
        stack.enter_context(mock.patch.object(vc_cli.subprocess, "run", side_effect=self.fake_run))

    def fake_run(self, argv, **keywords):
        self.calls.append((list(argv), keywords))
        if argv[0] == "git":
            if self.problem is not None:
                raise self.problem
            if self.clone_status == 0:
                self.fetches += 1
                os.makedirs(argv[-1])
                with open(os.path.join(argv[-1], "fetch"), "w", encoding="utf-8") as handle:
                    handle.write(str(self.fetches))
                if self.has_script:
                    with open(os.path.join(argv[-1], "install.sh"), "w", encoding="utf-8") as handle:
                        handle.write("exit 0\n")
            return types.SimpleNamespace(returncode=self.clone_status)
        return types.SimpleNamespace(returncode=self.script_status)

    def fetched(self):
        """Which fetch the kept copy is from, or None when there is no copy."""
        try:
            with open(os.path.join(self.folder, "fetch"), encoding="utf-8") as handle:
                return int(handle.read())
        except OSError:
            return None

    def setup(self, target="reader", **fields):
        args = types.SimpleNamespace(target=target, remove=False, force=False, dry_run=False, app_dir=None,
                                     no_launch=False)
        vars(args).update(fields)
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            status = vc_cli.setup(args)
        return status, printed.getvalue()

    def test_it_fetches_the_repository_to_a_folder_under_the_home_and_runs_its_install_with_yes_there(self):
        status, printed = self.setup()
        self.assertEqual(status, 0)
        (git, git_keywords), (script, script_keywords) = self.calls
        self.assertEqual(git, ["git", "clone", "--quiet", "--depth", "1", vc_cli.READER_URL, self.folder + ".new"])
        self.assertEqual(vc_cli.READER_URL, "https://github.com/BeardBourne/voice-companion-desktop-app")
        self.assertEqual(git_keywords["env"]["GIT_TERMINAL_PROMPT"], "0")  # the user's own access, never a prompt
        self.assertEqual(script, ["sh", "install.sh", "--yes"])
        self.assertEqual(script_keywords, {"cwd": self.folder})  # and the environment as it is: VC_HOME stays
        # The folder stays: what install.sh says to do later, `git pull` and `./install.sh`, and `./uninstall.sh`,
        # is about the folder it ran in. And it is said where that is.
        self.assertEqual((self.fetched(), os.listdir(self.home)), (1, ["reader-app"]))
        self.assertEqual(printed, "The app's repository is kept in %s: update the app with `git pull` and "
                                  "`./install.sh` there, remove it with `./uninstall.sh`.\n" % self.folder)

    def test_each_run_replaces_the_copy_there_was_and_a_fetch_that_fails_leaves_it(self):
        self.setup()
        self.setup()
        self.assertEqual(self.fetched(), 2)  # the second copy took the place of the first
        os.makedirs(self.folder + ".new")  # what a fetch that was cut off left beside it
        self.clone_status = 128
        self.assertEqual(self.setup()[0], 1)
        self.assertEqual((self.fetched(), os.listdir(self.home)), (2, ["reader-app"]))  # the copy, and nothing else
        self.clone_status, self.has_script = 0, False  # a fetch with no install.sh in it is no better
        self.assertEqual(self.setup()[0], 1)
        self.assertEqual((self.fetched(), os.listdir(self.home)), (2, ["reader-app"]))

    def test_a_copy_that_cannot_take_its_place_is_said_and_install_is_not_run(self):
        with mock.patch.object(vc_cli.os, "replace", side_effect=PermissionError(13, "Permission denied")):
            self.assertEqual(self.setup(), (1, "The reader app could not be put in %s: Permission denied\n" % self.folder))
        self.assertEqual([argv[0] for argv, _ in self.calls], ["git"])
        self.assertEqual(os.listdir(self.home), [])  # and nothing is left of the fetch

    def test_the_app_dir_and_no_launch_are_passed_on_and_the_app_dir_is_made_absolute(self):
        self.setup(app_dir="Apps", no_launch=True)
        self.assertEqual(self.calls[1][0], ["sh", "install.sh", "--yes", "--app-dir", os.path.abspath("Apps"),
                                            "--no-launch"])

    def test_the_exit_status_of_install_is_passed_on_and_where_the_repository_is_is_said_only_when_it_worked(self):
        for status in (0, 1, 2):
            self.script_status = status
            done, printed = self.setup()
            self.assertEqual((done, "is kept in" in printed), (status, status == 0))
        self.script_status = -9  # a signal ended it
        self.assertEqual(self.setup(), (1, ""))

    def test_a_clone_that_fails_says_plainly_that_the_app_is_not_public_yet_and_installs_nothing(self):
        # The repository is not public: its address would lead a stranger to a page that is not there.
        sentence = ("The reader app could not be fetched. It is not public yet, so only people the developer has "
                    "given access to can install it. Nothing was changed.\n")
        self.clone_status = 128
        self.assertEqual(self.setup(), (1, sentence))
        self.assertNotIn("github.com", sentence)
        self.assertEqual([argv[0] for argv, _ in self.calls], ["git"])
        self.clone_status, self.has_script = 0, False  # a clone with no install.sh in it is no better
        self.assertEqual(self.setup(), (1, sentence))
        self.problem, self.has_script = subprocess.TimeoutExpired("git", 1), True
        self.assertEqual(self.setup(), (1, sentence))
        self.assertNotIn("sh", [argv[0] for argv, _ in self.calls])

    def test_without_git_it_says_so(self):
        self.problem = FileNotFoundError("git")
        self.assertEqual(self.setup(), (1, "Fetching the reader app needs git, which was not found.\n"))

    def test_elsewhere_it_says_so_in_one_sentence_and_starts_nothing(self):
        self.platform.platform = "linux"
        self.assertEqual(self.setup(), (1, "The reader app is for the Mac, so `vc setup reader` does nothing here.\n"))
        self.assertEqual(self.calls, [])

    def test_a_dry_run_changes_nothing_and_the_options_it_does_not_take_are_refused(self):
        status, printed = self.setup(dry_run=True, no_launch=True)
        self.assertEqual(status, 0)
        self.assertEqual(printed, "Would fetch the reader app into %s "
                                  "and run: sh install.sh --yes --no-launch\n" % self.folder)
        self.assertNotIn("github.com", printed)
        self.assertFalse(os.path.exists(self.home))
        for fields in ({"remove": True}, {"force": True}):
            self.assertEqual(self.setup(**fields)[0], 1)  # it installs: --remove must not install
        self.assertEqual(self.setup(target="kokoro", no_launch=True)[0], 1)
        self.assertEqual(self.setup(target=None, app_dir="Apps")[0], 1)
        self.assertEqual(self.calls, [])

    def test_an_option_it_does_not_take_is_refused_in_one_line_with_status_1_before_anything_is_fetched(self):
        refused = (("--bogus", "`setup` does not take `--bogus`. Type `vc help` for the commands."),
                   ("--app-dir", "`setup` needs more after it. Type `vc help` for the commands."))
        with tempfile.TemporaryDirectory() as folder:  # the real command: the platform and the parser are the real ones
            env = dict(os.environ, VC_HOME=os.path.join(folder, "home"), VC_MEDIA="0")
            for option, said in refused:
                real = subprocess.Popen([sys.executable, CLI, "setup", "reader", option], stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, text=True, env=env)
                out, err = real.communicate(timeout=30)
                self.assertEqual((real.returncode, out.strip(), err), (1, said, ""), option)  # not 2: install.sh is not run
        self.assertEqual(self.calls, [])

    def test_it_is_in_the_help_beside_the_other_setup_commands_and_the_command_takes_the_options(self):
        words = [typed for typed, _what in vc_cli.COMMAND_HELP]
        self.assertEqual(words[words.index("setup quick-action") + 1], "setup reader")
        with tempfile.TemporaryDirectory() as folder:  # the real command, whose dry run starts nothing
            real = subprocess.Popen([sys.executable, CLI, "setup", "reader", "--dry-run", "--app-dir", "/Apps",
                                     "--no-launch"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                    env=dict(os.environ, VC_HOME=os.path.join(folder, "home"), VC_MEDIA="0"))
            out, err = real.communicate(timeout=30)
        self.assertEqual(err, "")
        if sys.platform == "darwin":
            self.assertIn("run: sh install.sh --yes --app-dir /Apps --no-launch", out)
        else:
            self.assertEqual(out, "The reader app is for the Mac, so `vc setup reader` does nothing here.\n")


if __name__ == "__main__":
    unittest.main()

if sys.platform == "win32":  # skipped on Windows, for the reason given
    import unittest as _win_unittest
    _win_skip = _win_unittest.skip("needs a POSIX shell (the voice stand-ins are /bin/sh scripts) and POSIX signals")
    for _win_name, _win_value in list(globals().items()):
        if (isinstance(_win_value, type) and issubclass(_win_value, _win_unittest.TestCase)
                and _win_value is not _win_unittest.TestCase):
            globals()[_win_name] = _win_skip(_win_value)
