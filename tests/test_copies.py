#!/usr/bin/env python3
"""Two copies of the engine on one Mac, sharing one home folder.

The standalone reader lives in VC_HOME/engine. A plugin that carries a copy of
its own records its folder in VC_HOME/plugin-root. One small script at
VC_HOME/bin/vc decides which of them answers `vc`, the Quick Action and the
media-key helper: the plugin's while it is there, else the reader's.
"""
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from voice_companion import keyhelper  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the launchers, the
# media-key app and the `vc` of each copy.
REACHES = ["bin", "native", "voice_companion"]

OLD_SHIM = """#!/bin/sh
# Voice Companion command line, at a path that stays put. The plugin moves
# with every update, so its current folder is read from plugin-root.
VC_HOME=${VC_HOME:-/old}
export VC_HOME
ROOT=$(cat "$VC_HOME/plugin-root" 2>/dev/null)
exec sh "$ROOT/bin/vc" "$@"
"""


class HomeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.home = os.path.join(self.dir, "home")
        os.makedirs(self.home)
        self.env = support.env_for(self.dir)

    def tearDown(self):
        self.tmp.cleanup()

    def py(self, *code):
        done = subprocess.run(support.python(*code), env=self.env, capture_output=True, encoding="utf-8", text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def copy_with_vc(self, folder, name, addon=False, with_python=False):
        """A folder with a `vc` that says who answered, as a copy of the engine or of the add-on would.

        An engine copy has voice_companion/cli.py; the add-on's root has vc_agents/cli.py above its
        vendored engine and no voice_companion/cli.py of its own. With `with_python`, the answer ends
        with the interpreter the copy's cli.py ran in.
        """
        os.makedirs(os.path.join(folder, "bin"), exist_ok=True)
        if sys.platform == "win32":
            # A Windows copy has bin/vc.cmd and its CLI; the shared shim runs the chosen copy's
            # Python with that CLI directly, so the stand-in copy's cli.py says who answered.
            cli = "vc_agents/cli.py" if addon else "voice_companion/cli.py"
            os.makedirs(os.path.join(folder, os.path.dirname(cli)), exist_ok=True)
            fields = "[%r, os.environ.get('VC_LAUNCH_ROOT', ''), ' '.join(sys.argv[1:])]" % name
            if with_python:
                fields = "(%s + [sys.executable])" % fields
            support.write_executable(os.path.join(folder, *cli.split("/")),
                                     "import os, sys\n"
                                     "line = '|'.join(%s)\n"
                                     "os.write(1, (line + '\\n').encode('utf-8'))\n" % fields)
            support.write_executable(os.path.join(folder, "bin", "vc.cmd"), "@echo off\n")
            return folder
        support.write_executable(os.path.join(folder, "bin", "vc"),
                                 '#!/bin/sh\nprintf "%s|%s|%s\\n" "' + name + '" "$VC_LAUNCH_ROOT" "$*"\n')
        return folder

    def shim(self, *args):
        shim = os.path.join(self.home, "bin", "vc.cmd" if sys.platform == "win32" else "vc")
        # Windows starts a .cmd file itself; `cmd /c` would misread the quotes of an argument with a space.
        return subprocess.run([shim, *args], env=self.env, capture_output=True, encoding="utf-8", text=True, timeout=30)


class WhichCopyAnswersTest(HomeCase):
    def test_the_plugin_answers_while_it_is_there_and_the_standalone_reader_when_it_is_not(self):
        reader = self.copy_with_vc(os.path.join(self.home, "engine"), "reader")
        self.py("from voice_companion import state\nstate.ensure_cli_shim()")

        def answer():
            out = self.shim("status", "now")
            return out.returncode, out.stdout.strip(), out.stderr.strip()

        def python_says():
            return self.py("from voice_companion import state\nprint(state.answering_root())")

        # A Mac with only the reader: its own copy answers, so someone without a plugin has `vc`.
        self.assertEqual(answer(), (0, "reader|%s|status now" % reader, ""))
        self.assertEqual(python_says(), reader)
        # A plugin is installed: its copy answers from then on, whichever of the two came first.
        plugin = self.copy_with_vc(os.path.join(self.dir, "plugin-1"), "plugin")
        self.py("from voice_companion import state\nstate.record_plugin_root(%r)" % plugin)
        self.assertEqual(answer(), (0, "plugin|%s|status now" % plugin, ""))
        self.assertEqual(python_says(), plugin)
        # The plugin moves (an update): it answers from its new place.
        moved = self.copy_with_vc(os.path.join(self.dir, "plugin-2"), "plugin")
        self.py("from voice_companion import state\nstate.record_plugin_root(%r)" % moved)
        self.assertEqual(answer(), (0, "plugin|%s|status now" % moved, ""))
        # Its old folder goes, as an update leaves it; nothing changes.
        shutil.rmtree(plugin)
        self.assertEqual(answer()[1], "plugin|%s|status now" % moved)
        # The plugin is removed, and its record names a folder that is gone: the reader answers again.
        shutil.rmtree(moved)
        self.assertEqual(answer(), (0, "reader|%s|status now" % reader, ""))
        self.assertEqual(python_says(), reader)
        # A Mac with only a plugin: it answers, so plugin-only users keep `vc`.
        shutil.rmtree(reader)
        alone = self.copy_with_vc(os.path.join(self.dir, "plugin-3"), "plugin")
        self.py("from voice_companion import state\nstate.record_plugin_root(%r)" % alone)
        self.assertEqual(answer(), (0, "plugin|%s|status now" % alone, ""))
        self.assertEqual(python_says(), alone)
        # Both are gone: it says so, and fails.
        shutil.rmtree(alone)
        code, out, err = answer()
        self.assertEqual((code, out), (1, ""))
        self.assertIn("not installed", err)
        self.assertEqual(python_says(), "None")

    def test_the_shim_hands_the_copy_its_own_folder_and_every_argument(self):
        reader = self.copy_with_vc(os.path.join(self.home, "engine"), "reader")
        self.py("from voice_companion import state\nstate.ensure_cli_shim()")
        out = self.shim("say", "two words", "--now").stdout.strip()
        self.assertEqual(out, "reader|%s|say two words --now" % reader)

    @unittest.skipUnless(sys.platform == "win32", "the Windows shim's Python helper picks between the two cli.py layouts")
    def test_the_shim_runs_an_add_on_roots_vc_agents_cli_and_prefers_it_to_an_engine_cli(self):
        # An add-on root has bin/vc.cmd and vc_agents/cli.py, with the engine under vendor/ and no
        # voice_companion/cli.py of its own; the chosen copy's cli.py must be that one, not the engine's.
        python = shutil.which("python", path=self.env.get("PATH"))
        self.assertTrue(python, "the shim starts the Python on PATH here; this test needs one there")
        python = os.path.normcase(python)
        plugin = self.copy_with_vc(os.path.join(self.dir, "plugin-1"), "plugin", addon=True, with_python=True)
        self.py("from voice_companion import state\nstate.ensure_cli_shim()")
        self.py("from voice_companion import state\nstate.record_plugin_root(%r)" % plugin)
        self.assertEqual(self.py("from voice_companion import state\nprint(state.answering_root())"), plugin)
        self.assertFalse(os.path.exists(os.path.join(plugin, "voice_companion")),
                         "an add-on root has no voice_companion/cli.py of its own")
        out = self.shim("status", "now")
        fields = out.stdout.strip().split("|")
        self.assertEqual((out.returncode, fields[:3], out.stderr.strip()), (0, ["plugin", plugin, "status now"], ""))
        # The add-on's cli.py ran in the interpreter the shim's vc.cmd chose: the same one the engine's would.
        self.assertEqual(os.path.normcase(fields[3]), python)
        # Where a root carries both CLIs, the add-on's is the one that answers.
        os.makedirs(os.path.join(plugin, "voice_companion"))
        support.write_executable(os.path.join(plugin, "voice_companion", "cli.py"),
                                 "import os\nos.write(1, b'engine|wrong\\n')\n")
        out = self.shim("status")
        fields = out.stdout.strip().split("|")
        self.assertEqual((out.returncode, fields[:3], out.stderr.strip()), (0, ["plugin", plugin, "status"], ""))
        self.assertEqual(os.path.normcase(fields[3]), python)
        # A vc_agents folder with no cli.py is not an add-on: the engine's cli.py answers.
        odd = self.copy_with_vc(os.path.join(self.dir, "plugin-2"), "odd", with_python=True)
        os.makedirs(os.path.join(odd, "vc_agents"))
        self.py("from voice_companion import state\nstate.record_plugin_root(%r)" % odd)
        out = self.shim("status")
        fields = out.stdout.strip().split("|")
        self.assertEqual((out.returncode, fields[:3], out.stderr.strip()), (0, ["odd", odd, "status"], ""))
        self.assertEqual(os.path.normcase(fields[3]), python)
        # An engine root goes on answering with its own voice_companion/cli.py.
        engine = self.copy_with_vc(os.path.join(self.dir, "engine"), "reader", with_python=True)
        self.py("from voice_companion import state\nstate.record_plugin_root(%r)" % engine)
        out = self.shim("status")
        fields = out.stdout.strip().split("|")
        self.assertEqual((out.returncode, fields[:3], out.stderr.strip()), (0, ["reader", engine, "status"], ""))
        self.assertEqual(os.path.normcase(fields[3]), python)

    @unittest.skipIf(sys.platform == "win32", "the Quick Action is macOS-only")
    def test_the_command_for_the_quick_action_is_the_shim(self):
        command = self.py("from voice_companion import quick_action\nprint(quick_action.command())")
        self.assertEqual(command, os.path.join(self.home, "bin", "vc") + " say --now")


class ShimWritingTest(HomeCase):
    def shim_path(self):
        return os.path.join(self.home, "bin", "vc.cmd" if sys.platform == "win32" else "vc")

    def written(self):
        with open(self.shim_path(), encoding="utf-8") as handle:
            return handle.read()

    def test_a_copy_does_not_write_over_a_script_with_a_higher_number(self):
        os.makedirs(os.path.join(self.home, "bin"))
        newer = ("@echo off\nrem vc-shim 99\necho the future\n" if sys.platform == "win32"
                 else "#!/bin/sh\n# vc-shim 99\necho the future\n")
        support.write_executable(self.shim_path(), newer)
        self.assertEqual(self.py("from voice_companion import state\nprint(state.ensure_cli_shim())"), "False")
        self.assertEqual(self.written(), newer)

    def test_an_older_or_unnumbered_script_is_replaced_and_a_current_one_is_left(self):
        os.makedirs(os.path.join(self.home, "bin"))
        old = "@echo off\necho the old one\n" if sys.platform == "win32" else OLD_SHIM
        support.write_executable(self.shim_path(), old)
        self.assertEqual(self.py("from voice_companion import state\nprint(state.ensure_cli_shim())"), "True")
        self.assertEqual(re.search(r"^(?:#|rem) vc-shim (\d+)$", self.written(), re.M | re.I).group(1), "5")
        self.assertEqual(self.py("from voice_companion import state\nprint(state.ensure_cli_shim())"), "False")
        if sys.platform != "win32":  # Windows has no mode bits: the shim lives in the user's own home folder
            self.assertTrue(os.access(self.shim_path(), os.X_OK))
        self.assertEqual(self.py("from voice_companion import state\nprint(state.shim_version(open(state.CLI_SHIM).read()))"), "5")

    def test_the_script_is_private_to_the_user_and_names_the_folder_it_belongs_to(self):
        self.py("from voice_companion import state\nstate.ensure_cli_shim()")
        if sys.platform == "win32":
            self.assertIn('if not defined VC_HOME set "VC_HOME=%~dp0.."', self.written())
            self.assertTrue(os.path.isfile(os.path.join(self.home, "bin", "vc-shim.py")))
        else:
            self.assertIn("VC_HOME=${VC_HOME:-%s}" % self.home, self.written())
            self.assertEqual(oct(os.stat(os.path.join(self.home, "bin")).st_mode & 0o777), "0o700")


class SharedSettingsTest(HomeCase):
    def config(self):
        with open(os.path.join(self.home, "config.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def test_a_copy_that_does_not_know_a_setting_does_not_drop_it(self):
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as handle:
            json.dump({"rate": 200, "summary": False, "summary_min_chars": 500, "future": [1, 2], "voices": {"ja": "Kyoko"}},
                      handle)
        done = subprocess.run([sys.executable, os.path.join(ROOT, "voice_companion", "cli.py"), "config", "rate", "230"],
                              env=self.env, capture_output=True, encoding="utf-8", text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        config = self.config()
        self.assertEqual(config["rate"], 230)
        self.assertEqual((config["summary"], config["summary_min_chars"], config["future"]), (False, 500, [1, 2]))
        self.assertEqual(config["voices"], {"ja": "Kyoko"})

    def test_a_speed_for_one_language_is_a_whole_number_in_the_range(self):
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as handle:
            handle.write('{"rate": 204, "rates": {"es": 140, "ja": "fast", "zh": 5000, "es-MX": 120.9}}')
        out = json.loads(self.py(
            "import json\n"
            "from voice_companion import state\n"
            "print(json.dumps(state.load_config()['rates']))"))
        # A number out of the range is brought into it, a speed that is no number reads as none,
        # and a tag of its own is kept as written (voices.reading_rate picks the base language first).
        self.assertEqual(out, {"es": 140, "zh": 400, "es-MX": 120})

    def test_a_multiple_too_large_to_be_a_number_reads_as_none_and_no_command_fails_on_it(self):
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as handle:
            handle.write('{"rate": 204, "speed": ' + "9" * 400 + "}")  # JSON may hold a whole number of any length
        out = json.loads(self.py(
            "import json\n"
            "from voice_companion import state\n"
            "print(json.dumps([state.load_config()['speed'], state.speech_rate(state.load_config()),\n"
            "                  state.speech_rate({'rate': 204, 'speed': 10 ** 400}),\n"
            "                  state.parse_multiple(10 ** 400), state.parse_multiple(-10 ** 400)]))"))
        self.assertEqual(out, [1, 204, 204, None, None])  # as for any other speed that is no number
        for words, said in ((("speed",), "1\u00d7 (204 words a minute; normal speed 204)"), (("config", "speed"), "speed=1")):
            done = subprocess.run([sys.executable, os.path.join(ROOT, "voice_companion", "cli.py"), *words],
                                  env=self.env, capture_output=True, encoding="utf-8", text=True, timeout=30)
            self.assertEqual((done.returncode, done.stderr, done.stdout.splitlines()[:1]), (0, "", [said]), words)

    def test_a_multiple_of_zero_or_less_reads_as_the_normal_speed_like_one_that_is_no_number(self):
        speeds = [0, -1, -3.5, 0.0, -0.0, "0x", "x0", "fast", None, [], True,  # none of them says a multiple
                  0.3, 1.5, "2x", 9]  # and these do: the first and the last are held to the range
        out = json.loads(self.py(
            "import json\n"
            "from voice_companion import state\n"
            "found = []\n"
            "for speed in json.loads(%r):\n"
            "    with open(state.CONFIG, 'w') as handle:\n"
            "        json.dump({'rate': 204, 'speed': speed}, handle)\n"
            "    config = state.load_config()\n"
            "    found.append([config['speed'], state.speech_rate(config), state.speech_rate({'rate': 204, 'speed': speed})])\n"
            "print(json.dumps(found))" % json.dumps(speeds)))
        self.assertEqual(out, [[1, 204, 204]] * 11 + [[0.5, 102, 90], [1.5, 306, 306], [2, 400, 400], [4, 400, 400]])

    def test_the_speed_of_a_reading_is_its_languages_when_one_is_set(self):
        out = json.loads(self.py(
            "import json\n"
            "from voice_companion import voices\n"
            "config = {'rate': 204, 'rates': {'es': 120, 'zh-Hant': 110}}\n"
            "print(json.dumps([voices.reading_rate(config, 'es'), voices.reading_rate(config, 'es-MX'),\n"
            "                  voices.reading_rate(config, 'zh-Hant'), voices.reading_rate(config, 'ja'),\n"
            "                  voices.reading_rate({'rate': 204}, 'es')]))"))
        self.assertEqual(out, [120, 120, 110, 204, 204])

    def test_saving_one_setting_does_not_freeze_the_defaults_of_the_others(self):
        self.py("from voice_companion import state\nstate.save_config({'rate': 210})")
        self.assertEqual(self.config(), {"rate": 210})

    def test_the_settings_of_a_front_end_are_read_with_their_defaults(self):
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as handle:
            handle.write('{"flag": "off", "limit": 1e999, "floor": -4, "other": "yes"}')
        out = json.loads(self.py(
            "import json\n"
            "from voice_companion import state\n"
            "state.add_settings({'flag': (True, 'switch'), 'limit': (280, 0), 'floor': (7, 3), 'other': (False, 'switch'), 'absent': (5, 0)})\n"
            "print(json.dumps(state.load_config()))"))
        self.assertEqual((out["flag"], out["limit"], out["floor"], out["other"], out["absent"]), (False, 280, 3, True, 5))
        self.assertEqual(out["rate"], 204)

    def test_a_setting_that_is_one_of_a_few_words_is_one_of_them_when_it_is_read(self):
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as handle:
            handle.write('{"final": "BRIEF", "middle": "everything", "contract": 7, "kept": " Detail "}')
        out = json.loads(self.py(
            "import json\n"
            "from voice_companion import state\n"
            "words = ('full', 'brief', 'detail')\n"
            "state.add_settings({'final': ('full', words), 'middle': ('brief', words), 'contract': ('detail', words),\n"
            "                    'kept': ('full', words), 'absent': ('brief', words)})\n"
            "print(json.dumps(state.load_config()))"))
        # Case does not matter, and the word of the list comes back. A word that is none of them, a number,
        # and nothing at all read as the default.
        self.assertEqual((out["final"], out["middle"], out["contract"], out["kept"], out["absent"]),
                         ("brief", "brief", "detail", "detail", "brief"))

    def test_the_default_of_a_setting_of_a_few_words_must_be_one_of_them(self):
        done = subprocess.run(support.python(
            "from voice_companion import state\n"
            "state.add_settings({'final': ('everything', ('full', 'brief'))})"),
            env=self.env, capture_output=True, encoding="utf-8", text=True, timeout=60)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("The default of final must be one of full, brief", done.stderr)
        done = subprocess.run(support.python("from voice_companion import state\nstate.add_settings({'x': ('a', ())})"),
                              env=self.env, capture_output=True, encoding="utf-8", text=True, timeout=60)
        self.assertNotEqual(done.returncode, 0)

    def test_a_setting_of_phrases_is_a_list_and_reads_as_its_default_when_it_has_none(self):
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as handle:
            json.dump({"listed": [" go  ahead ", "", "yes"], "typed": "sure, ok , ", "number": 7, "marks": "!!!, ?",
                       "mixed": ["yes", 3], "empty": [], "wide": "はい、うん，お願いします ､ 好的﹐ نعم، "}, handle)
        out = json.loads(self.py(
            "import json\n"
            "from voice_companion import state\n"
            "def later():\n"
            "    return 'from, the word list'\n"
            "names = ('listed', 'typed', 'number', 'marks', 'mixed', 'empty', 'absent', 'wide')\n"
            "state.add_settings(dict((name, (('fine', 'good'), 'phrases')) for name in names))\n"
            "state.add_settings({'late': (later, 'phrases')})\n"
            "print(json.dumps([state.load_config(), state.default_config()]))"))
        loaded, defaults = out
        # A list, or one text with commas; each phrase loses its spaces, and one that is empty or only marks goes.
        self.assertEqual((loaded["listed"], loaded["typed"]), (["go ahead", "yes"], ["sure", "ok"]))
        # The commas of Japanese, Chinese and Arabic separate phrases too: a list typed in those languages has several.
        self.assertEqual(loaded["wide"], ["はい", "うん", "お願いします", "好的", "نعم"])
        # Nothing that is phrases reads as the default; a function gives its default when the setting is read.
        for name in ("number", "marks", "mixed", "empty", "absent"):
            self.assertEqual(loaded[name], ["fine", "good"], name)
        self.assertEqual((loaded["late"], defaults["late"]), (["from", "the word list"], ["from", "the word list"]))
        self.assertEqual((defaults["listed"], defaults["rate"]), (["fine", "good"], 204))

    VC_WITH_WORDS = (
        "import sys\n"
        "from voice_companion import cli\n"
        "class Mine(cli.Profile):\n"
        "    settings = {'final': ('full', ('full', 'brief', 'detail'), 'how much of a final reply is read'),\n"
        "                'level': ('brief', ('brief', 'full'), 'how much is read'),\n"
        "                'only': ('brief', ('brief',), 'a setting with one word'),\n"
        "                'limit': (280, 0, 'a number'),\n"
        "                'yes_words': (lambda: 'yes, go ahead', 'phrases', 'the replies that confirm')}\n"
        "    def changed(self, name, value):\n"
        "        sys.stderr.write('changed %s=%r\\n' % (name, value))\n"
        "sys.exit(cli.main(sys.argv[1:], Mine()))\n"
    )

    def vc_with_words(self, *args):
        return subprocess.run([sys.executable, "-c", self.VC_WITH_WORDS, *args], env=dict(self.env, PYTHONPATH=ROOT),
                              capture_output=True, encoding="utf-8", text=True, timeout=60)

    def test_vc_config_takes_one_of_the_words_and_refuses_any_other(self):
        done = self.vc_with_words("config", "final")
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "final=full"))
        done = self.vc_with_words("config", "final", "Brief")
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "final=brief"))
        self.assertEqual(self.config()["final"], "brief")
        done = self.vc_with_words("config", "final", "everything")
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stdout.strip(), "final takes full, brief or detail, not 'everything'.")
        self.assertEqual(self.config()["final"], "brief")  # what was there stays
        # Two choices are "A or B", one is "A".
        done = self.vc_with_words("config", "level", "loud")
        self.assertEqual((done.returncode, done.stdout.strip()), (1, "level takes brief or full, not 'loud'."))
        done = self.vc_with_words("config", "only", "loud")
        self.assertEqual((done.returncode, done.stdout.strip()), (1, "only takes brief, not 'loud'."))
        listing = self.vc_with_words("config").stdout.splitlines()
        self.assertIn("final=brief", listing)
        self.assertIn("limit=280", listing)
        # The other kinds go on working beside it.
        self.assertEqual(self.vc_with_words("config", "limit", "300").stdout.strip(), "limit=300")

    def test_vc_config_takes_phrases_with_commas_and_none_brings_the_default_back(self):
        done = self.vc_with_words("config", "yes-words")
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "yes_words=yes, go ahead"))
        self.assertIn("yes_words=yes, go ahead", self.vc_with_words("config").stdout.splitlines())
        done = self.vc_with_words("config", "yes-words", " sure,  OK , make it so ,")
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "yes_words=sure, OK, make it so"))
        self.assertEqual(self.config()["yes_words"], ["sure", "OK", "make it so"])
        self.assertEqual(self.vc_with_words("config", "yes-words").stdout.strip(), "yes_words=sure, OK, make it so")
        # Empty, or only marks: nothing is a phrase, and the default counts again, which is what is printed.
        for nothing in ("", " , ", "?!"):
            done = self.vc_with_words("config", "yes-words", nothing)
            self.assertEqual((done.returncode, done.stdout.strip()), (0, "yes_words=yes, go ahead"), nothing)
            self.assertEqual(self.config()["yes_words"], [], nothing)

    def test_a_list_typed_without_quotes_is_one_value_and_other_settings_still_take_one_word(self):
        # A comma list is typed, or dictated, without quotes: its words come as several arguments.
        done = self.vc_with_words("config", "yes-words", "sure,", "OK,", "make", "it", "so")
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "yes_words=sure, OK, make it so"))
        self.assertEqual(self.config()["yes_words"], ["sure", "OK", "make it so"])
        done = self.vc_with_words("config", "limit", "300", "400")
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stdout.strip(), "`config` does not take `400`. Type `vc help` for the commands.")
        self.assertNotIn("limit", self.config())

    def test_the_front_end_hears_of_each_of_its_settings_that_vc_config_saves(self):
        # So that a front-end can act on one, as the plugin drops what waits when its Confirm is turned off.
        self.assertEqual(self.vc_with_words("config", "limit", "300").stderr, "changed limit=300\n")
        self.assertEqual(self.vc_with_words("config", "final", "Brief").stderr, "changed final='brief'\n")
        self.assertEqual(self.vc_with_words("config", "yes-words", "").stderr, "changed yes_words=('yes', 'go ahead')\n")
        # Nothing is said of a setting only shown, refused, or the engine's own.
        for args in (("config", "limit"), ("config", "final", "everything"), ("config", "rate", "250"), ("config",)):
            self.assertEqual(self.vc_with_words(*args).stderr, "", args)


class MediaAppTest(unittest.TestCase):
    """The Now Playing app is shared, and only a newer bundle replaces the one in the home folder."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.source = os.path.join(self.dir, "source", "VoiceCompanionMedia.app")
        self.target = os.path.join(self.dir, "home", "VoiceCompanionMedia.app")
        patches = [mock.patch.object(keyhelper, "MEDIA_APP_SOURCE", self.source),
                   mock.patch.object(keyhelper, "MEDIA_APP", self.target),
                   mock.patch.object(keyhelper, "LSREGISTER", os.path.join(self.dir, "no-such-lsregister")),
                   mock.patch.dict(os.environ)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        os.environ.pop("VC_MEDIA_APP", None)

    def tearDown(self):
        self.tmp.cleanup()

    def bundle(self, folder, version, marker):
        os.makedirs(os.path.join(folder, "Contents", "MacOS"), exist_ok=True)
        with open(os.path.join(folder, "Contents", "Info.plist"), "wb") as handle:
            plistlib.dump({"CFBundleVersion": str(version), "CFBundleExecutable": "VoiceCompanionMedia"}, handle)
        with open(os.path.join(folder, "Contents", "MacOS", "VoiceCompanionMedia"), "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\n# " + marker + "\n")
        os.chmod(os.path.join(folder, "Contents", "MacOS", "VoiceCompanionMedia"), 0o644)

    def installed_marker(self):
        with open(os.path.join(self.target, "Contents", "MacOS", "VoiceCompanionMedia"), encoding="utf-8") as handle:
            return handle.read().split("# ")[1].strip()

    def install(self):
        keyhelper.KeyHelper().install_app()

    def test_it_is_put_in_place_and_made_runnable(self):
        self.bundle(self.source, 2, "second")
        self.install()
        self.assertEqual(self.installed_marker(), "second")
        self.assertTrue(os.access(os.path.join(self.target, "Contents", "MacOS", "VoiceCompanionMedia"), os.X_OK))

    def test_a_newer_bundle_replaces_an_older_one(self):
        self.bundle(self.target, 1, "first")
        self.bundle(self.source, 2, "second")
        self.install()
        self.assertEqual(self.installed_marker(), "second")

    def test_an_older_copy_of_the_engine_never_puts_back_an_older_bundle(self):
        self.bundle(self.target, 3, "third")
        self.bundle(self.source, 2, "second")
        self.install()
        self.assertEqual(self.installed_marker(), "third")

    def test_the_same_version_is_left_alone(self):
        self.bundle(self.target, 2, "kept")
        self.bundle(self.source, 2, "other")
        self.install()
        self.assertEqual(self.installed_marker(), "kept")

    def test_a_damaged_bundle_is_put_right(self):
        self.bundle(self.target, 9, "damaged")
        os.unlink(os.path.join(self.target, "Contents", "MacOS", "VoiceCompanionMedia"))
        self.bundle(self.source, 2, "whole")
        self.install()
        self.assertEqual(self.installed_marker(), "whole")

    def test_the_bundle_in_the_repository_has_a_version_and_starts_the_helper_through_vc(self):
        real = os.path.join(ROOT, "native", "VoiceCompanionMedia.app")
        with open(os.path.join(real, "Contents", "Info.plist"), "rb") as handle:
            self.assertGreaterEqual(int(plistlib.load(handle)["CFBundleVersion"]), 2)
        with open(os.path.join(real, "Contents", "MacOS", "VoiceCompanionMedia"), encoding="utf-8") as handle:
            script = handle.read()
        self.assertIn('exec "$VC_DIR/bin/vc" media', script)
        self.assertNotIn("plugin-root", script)


class MediaWrapperTest(HomeCase):
    @unittest.skipIf(sys.platform == "win32", "the Now Playing helper is started by a POSIX shell script")
    def test_the_app_starts_the_helper_through_the_shared_command(self):
        wrapper = os.path.join(ROOT, "native", "VoiceCompanionMedia.app", "Contents", "MacOS", "VoiceCompanionMedia")
        os.makedirs(os.path.join(self.home, "bin"))
        support.write_executable(os.path.join(self.home, "bin", "vc"),
                                 '#!/bin/sh\nprintf "%s" "$*" > "' + os.path.join(self.dir, "ran") + '"\n')
        done = subprocess.run(["sh", wrapper], env=self.env, capture_output=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(support.read(os.path.join(self.dir, "ran")), "media")

    @unittest.skipIf(sys.platform == "win32", "the Now Playing helper is started by a POSIX shell script")
    def test_without_the_shared_command_it_leaves_quietly(self):
        wrapper = os.path.join(ROOT, "native", "VoiceCompanionMedia.app", "Contents", "MacOS", "VoiceCompanionMedia")
        done = subprocess.run(["sh", wrapper], env=self.env, capture_output=True, timeout=20)
        self.assertEqual(done.returncode, 1)

    def test_a_helper_of_a_copy_that_no_longer_answers_is_stopped_by_the_controller(self):
        plugin = os.path.join(self.dir, "plugin")
        os.makedirs(os.path.join(plugin, "bin"))
        support.write_executable(os.path.join(plugin, "bin", "vc.cmd" if sys.platform == "win32" else "vc"),
                                 "@echo off\n" if sys.platform == "win32" else "#!/bin/sh\n")
        out = self.py(
            "import os, time\n"
            "from unittest import mock\n"
            "from voice_companion import controller, state\n"
            "state.ensure_dirs()\n"
            "state.record_plugin_root(%r)\n"
            "stopped = []\n"
            "with mock.patch.object(state, 'media_helper_pid', return_value=4242), \\\n"
            "     mock.patch.object(state, 'terminate', side_effect=lambda pid: stopped.append(pid)):\n"
            "    for root in (%r, %r, None):\n"
            "        state.write_json(state.MEDIA_READY, {'pid': 4242, 'root': root})\n"
            "        c = controller.Controller('unit')\n"
            "        print(c.helper.ready(), stopped)\n"
            "        stopped.clear()" % (plugin, plugin, os.path.join(self.home, "engine")))
        # The copy that answers: left running. Another copy: stopped. No copy named: left alone.
        self.assertEqual(out.splitlines(), ["True []", "False [4242]", "True []"])


if __name__ == "__main__":
    unittest.main()
