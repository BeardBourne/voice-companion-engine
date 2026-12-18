#!/usr/bin/env python3
"""install.sh: it installs the reader, offers the Quick Action, changes nothing else, and takes itself away.

Every run uses a private home (VC_HOME) and a private Services folder. A stand-in
takes the place of `say` and fails the test if anything calls it: installing and
removing never make a sound.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: all of it: install.sh copies
# the checkout.
REACHES = ["."]

INSTALL = os.path.join(ROOT, "install.sh")


class InstallCase(unittest.TestCase):
    # A test that makes the reader read something sets this; the others never may.
    speaks = False

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name
        self.home = os.path.join(self.dir, "home")
        self.services = os.path.join(self.dir, "Services")
        support.write_executable(os.path.join(self.dir, "say-stub"), support.STUB_SAY)
        self.env = support.env_for(self.dir)
        self.env.update({"PYTHONDONTWRITEBYTECODE": "1"})

    def tearDown(self):
        support.stop_controllers(self.dir)  # gone, and not only asked to go, before their folder is
        subprocess.run(support.python("from voice_companion import client\nclient.shutdown_all()"), env=self.env,
                       capture_output=True, timeout=30)
        if not self.speaks:
            # The stand-in for `say` writes a log when it is called. Installing and removing never call it.
            self.assertFalse(os.path.exists(os.path.join(self.dir, "say.log")), "something was said")

    def script(self, *args, source=ROOT):
        return subprocess.run(["sh", os.path.join(source, "install.sh"), *args], env=self.env, capture_output=True,
                              text=True, timeout=120, stdin=subprocess.DEVNULL)

    def vc(self, *args):
        return subprocess.run([os.path.join(self.home, "bin", "vc"), *args], env=self.env, capture_output=True,
                              text=True, timeout=60)

    def listing(self, folder):
        found = []
        for base, _dirs, names in os.walk(folder):
            found.extend(os.path.relpath(os.path.join(base, name), folder) for name in names)
        return sorted(found)

    def plugin(self, name="plugin"):
        """A folder that looks like a plugin carrying a copy of the engine, recorded in plugin-root."""
        folder = os.path.join(self.dir, name)
        os.makedirs(os.path.join(folder, "bin"))
        support.write_executable(os.path.join(folder, "bin", "vc"), '#!/bin/sh\nprintf "plugin answers: %s\\n" "$*"\n')
        os.makedirs(self.home, exist_ok=True)
        with open(os.path.join(self.home, "plugin-root"), "w", encoding="utf-8") as handle:
            handle.write(folder)
        return folder


class InstallTest(InstallCase):
    def test_it_copies_the_engine_writes_the_command_and_the_command_answers(self):
        done = self.script("--no-quick-action")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        engine = os.path.join(self.home, "engine")
        files = self.listing(engine)
        for needed in ("voice_companion/state.py", "voice_companion/cli.py", "voice_companion/render.py", "bin/vc",
                       "bin/vc-python", "native/VoiceCompanionMedia.app/Contents/Info.plist", "LICENSE",
                       "voice_companion/engines/kokoro-files.json"):
            self.assertIn(needed, files)
        for path in files:
            self.assertNotIn("__pycache__", path)
            self.assertFalse(path.endswith(".pyc"), path)
            self.assertFalse(path.split("/")[0] in ("tests", "docs", "scripts", ".git"), path)
        self.assertTrue(os.access(os.path.join(engine, "bin", "vc"), os.X_OK))
        self.assertTrue(os.access(os.path.join(engine, "native", "VoiceCompanionMedia.app", "Contents", "MacOS",
                                               "VoiceCompanionMedia"), os.X_OK))
        status = self.vc()
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertIn("enabled=True", status.stdout)
        helped = self.vc("help")
        self.assertEqual(helped.returncode, 0, helped.stderr)
        self.assertIn("vc say", helped.stdout)
        self.assertIn("Installed Voice Companion", done.stdout)
        if sys.platform == "darwin":
            self.assertIn("setup quick-action", done.stdout)
        else:
            self.assertIn("vc setup piper", done.stdout)
        self.assertFalse(os.path.exists(self.services), "no Quick Action was asked for")

    def test_the_command_runs_the_copy_in_the_home_folder(self):
        self.assertEqual(self.script("--no-quick-action").returncode, 0)
        out = subprocess.run([os.path.join(self.home, "bin", "vc"), "doctor"], env=self.env, capture_output=True,
                             text=True, timeout=60).stdout
        engine = os.path.join(self.home, "engine")
        self.assertIn("the shared `vc` command runs: " + engine, out)
        self.assertIn("engine copy: version", out)

    @unittest.skipUnless(sys.platform == "darwin", "the Quick Action is macOS-only")
    def test_it_offers_the_quick_action_and_says_how_to_give_it_a_key(self):
        done = self.script("--quick-action")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(os.path.isdir(os.path.join(self.services, "Read with Voice Companion.workflow")))
        self.assertIn("System Settings, Keyboard, Keyboard Shortcuts, Services", done.stdout)
        self.assertIn("Text", done.stdout)
        self.assertIn("never changes a keyboard setting", " ".join(done.stdout.split()))
        self.assertIn("Quick Action for selected text: installed", self.vc("doctor").stdout)

    def test_without_a_terminal_it_does_not_ask_and_adds_no_quick_action(self):
        done = self.script()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertFalse(os.path.exists(self.services))
        self.assertNotIn("[y/N]", done.stdout)

    def test_it_changes_no_setting_and_makes_no_sound(self):
        text = support.read(INSTALL)
        for word in ("defaults ", "osascript", "systemsetup", "launchctl", "sudo", "afplay", "pbs ", "killall"):
            self.assertNotIn(word, text, word)
        # Nothing here speaks, and nothing sets a variable of the shell that runs it on for good.
        self.assertNotRegex(text, r"(?m)^\s*(/usr/bin/)?say\b")
        self.assertNotRegex(text, r"(?m)^\s*(export )?PATH=")
        self.assertEqual(self.script("--quick-action").returncode, 0)

    def test_it_refuses_to_run_away_from_its_files(self):
        alone = os.path.join(self.dir, "alone")
        os.makedirs(alone)
        shutil.copy(INSTALL, alone)
        done = self.script(source=alone)
        self.assertEqual(done.returncode, 1)
        self.assertIn("Run this script from the Voice Companion folder", done.stderr)
        self.assertFalse(os.path.exists(self.home))

    def test_an_unknown_option_is_refused_with_the_usage(self):
        done = self.script("--frobnicate")
        self.assertEqual(done.returncode, 2)
        self.assertIn("Unknown option: --frobnicate", done.stderr)
        self.assertIn("--uninstall", done.stderr)
        self.assertEqual(self.script("--help").returncode, 0)

    def test_installing_again_updates_the_engine_and_keeps_the_settings(self):
        self.assertEqual(self.script("--no-quick-action").returncode, 0)
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as handle:
            json.dump({"rate": 222, "summary": False}, handle)
        newer = os.path.join(self.dir, "newer")
        shutil.copytree(ROOT, newer, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"))
        init = os.path.join(newer, "voice_companion", "__init__.py")
        with open(init, "w", encoding="utf-8") as handle:
            handle.write('"""A newer copy."""\n\n__version__ = "9.9.9"\n')
        done = self.script("--no-quick-action", source=newer)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Installed Voice Companion 9.9.9", done.stdout)
        self.assertIn("version 9.9.9", self.vc("doctor").stdout)
        self.assertEqual(support.read(os.path.join(self.home, "config.json")), '{"rate": 222, "summary": false}')
        self.assertFalse(os.path.exists(os.path.join(self.home, "engine.old")))
        self.assertFalse(os.path.exists(os.path.join(self.home, "engine.new")))

    def test_an_update_asks_the_old_controllers_to_finish_and_leave(self):
        self.speaks = True
        self.assertEqual(self.script("--no-quick-action").returncode, 0)
        support.write_config(self.dir)
        said = self.vc("say", "A reading that is under way.")
        self.assertEqual(said.returncode, 0, said.stdout + said.stderr)
        support.wait_for(os.path.join(self.dir, "say.log"), "A reading that is under way.")
        self.assertIn("playback controllers running: 1", self.vc("doctor").stdout)
        self.assertEqual(self.script("--no-quick-action").returncode, 0)
        self.assertTrue(support.wait_until(lambda: "playback controllers running: 0" in self.vc("doctor").stdout, timeout=15))


class UninstallTest(InstallCase):
    def test_it_leaves_nothing_behind(self):
        self.assertEqual(self.script("--quick-action").returncode, 0)
        done = self.script("--uninstall")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertFalse(os.path.exists(self.home), "the home folder is gone")
        if sys.platform == "darwin":
            self.assertEqual(os.listdir(self.services), [], "the Quick Action is gone")
            self.assertIn("No setting of your Mac was changed", done.stdout)
        else:
            self.assertIn("No setting of your machine was changed", done.stdout)

    def test_the_helpers_of_the_copy_stop_with_it(self):
        self.speaks = True
        self.assertEqual(self.script("--no-quick-action").returncode, 0)
        support.write_config(self.dir)
        self.assertEqual(self.vc("say", "Going to be stopped.").returncode, 0)
        self.assertIn("playback controllers running: 1", self.vc("doctor").stdout)
        self.assertEqual(self.script("--uninstall").returncode, 0)
        self.assertFalse(os.path.exists(self.home))
        control = subprocess.run(support.python("import os\nfrom voice_companion import client\nprint(client.live_sessions())"),
                                 env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(control.stdout.strip(), "[]")

    def start_elsewhere(self):
        """A playback controller and a voice server that code other than the installed copy started, as a plugin's
        copy of the engine does. Return their process ids."""
        self.env["VC_FAKE_ENGINE"] = "1"
        said = subprocess.run([sys.executable, os.path.join(ROOT, "voice_companion", "cli.py"), "say", "Left running."],
                              env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(said.returncode, 0, said.stdout + said.stderr)
        started = subprocess.run(support.python(
            "from voice_companion import engines",
            "assert engines.start_server('fake')",
            "print(engines.request('fake', {'cmd': 'status'})['pid'])"), env=self.env, capture_output=True, text=True,
            timeout=60)
        self.assertEqual(started.returncode, 0, started.stderr)
        pids = (int(support.read(os.path.join(self.home, "control", "vc-say.pid"))), int(started.stdout))
        self.assertTrue(all(self.alive(pid) for pid in pids))
        return pids

    @staticmethod
    def alive(pid):
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True

    def test_what_a_plugin_that_went_first_left_running_stops_too_and_is_named(self):
        # The plugin's folder is gone, and with it the record of whose helpers these are: the controller and the voice
        # server it started run code of a copy that no longer exists, so a stop of this copy's own helpers misses them.
        self.speaks = True
        self.assertEqual(self.script("--no-quick-action").returncode, 0)
        support.write_config(self.dir)
        pids = self.start_elsewhere()
        done = self.script("--uninstall")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Stopped 1 playback controller and the Fake voice server.", done.stdout)
        self.assertTrue(support.wait_until(lambda: not any(self.alive(pid) for pid in pids), timeout=15),
                        "something of Voice Companion still runs after the uninstall")
        self.assertFalse(os.path.exists(self.home))

    def test_while_a_plugin_is_installed_only_what_runs_this_copy_stops(self):
        self.speaks = True
        self.assertEqual(self.script("--no-quick-action").returncode, 0)
        support.write_config(self.dir)
        self.plugin()
        pids = self.start_elsewhere()
        done = self.script("--uninstall")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn("Stopped", done.stdout)
        self.assertTrue(all(self.alive(pid) for pid in pids), "the plugin's helpers were left alone")
        self.addCleanup(lambda: [os.kill(pid, 15) for pid in pids if self.alive(pid)])

    def test_keep_data_keeps_the_settings_and_the_downloads_and_nothing_else(self):
        self.assertEqual(self.script("--quick-action").returncode, 0)
        for name in ("config.json",):
            with open(os.path.join(self.home, name), "w", encoding="utf-8") as handle:
                handle.write("{}")
        for folder in ("venv", "engines"):
            os.makedirs(os.path.join(self.home, folder))
            with open(os.path.join(self.home, folder, "kept"), "w", encoding="utf-8") as handle:
                handle.write("x")
        done = self.script("--uninstall", "--keep-data")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(sorted(os.listdir(self.home)), ["config.json", "engines", "venv"])
        if sys.platform == "darwin":
            self.assertEqual(os.listdir(self.services), [])

    def test_when_nothing_is_installed_it_says_so_and_touches_nothing(self):
        os.makedirs(self.home)
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as handle:
            handle.write('{"rate": 200}')
        done = self.script("--uninstall")
        self.assertEqual(done.returncode, 0)
        self.assertIn("No standalone Voice Companion is installed", done.stdout)
        self.assertEqual(support.read(os.path.join(self.home, "config.json")), '{"rate": 200}')

    def test_it_never_removes_a_folder_it_did_not_make(self):
        # No engine copy of ours in it: not ours to remove, whatever is said.
        os.makedirs(os.path.join(self.home, "engine"))
        with open(os.path.join(self.home, "engine", "precious"), "w", encoding="utf-8") as handle:
            handle.write("x")
        done = self.script("--uninstall")
        self.assertEqual(done.returncode, 0)
        self.assertEqual(support.read(os.path.join(self.home, "engine", "precious")), "x")


class BothInstalledTest(InstallCase):
    """The reader and a plugin's copy share the home folder; removing one leaves the other working."""

    def seed_plugin_files(self):
        for name in ("hook-state.json", "format-state.json", "owner.json", "sessions.json", "summary-trace.jsonl", "welcomed"):
            with open(os.path.join(self.home, name), "w", encoding="utf-8") as handle:
                handle.write("{}")

    def test_the_plugin_answers_from_the_moment_it_is_there_and_goes_on_when_the_reader_goes(self):
        self.assertEqual(self.script("--quick-action").returncode, 0)
        engine = os.path.join(self.home, "engine")
        self.assertIn("the shared `vc` command runs: " + engine, self.vc("doctor").stdout)  # the reader alone
        plugin = self.plugin()
        # A plugin's copy answers once it is recorded, though the reader was installed first.
        out = self.vc("anything", "at", "all")
        self.assertEqual((out.returncode, out.stdout.strip()), (0, "plugin answers: anything at all"))
        self.seed_plugin_files()
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as handle:
            json.dump({"rate": 215, "summary": False}, handle)

        done = self.script("--uninstall")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertFalse(os.path.exists(engine))
        # The command is still there, and the plugin's copy answers it as before.
        out = self.vc("anything", "at", "all")
        self.assertEqual((out.returncode, out.stdout.strip()), (0, "plugin answers: anything at all"))
        # What the plugin uses is untouched.
        for name in ("hook-state.json", "format-state.json", "owner.json", "sessions.json", "summary-trace.jsonl",
                     "welcomed", "plugin-root"):
            self.assertTrue(os.path.exists(os.path.join(self.home, name)), name)
        self.assertEqual(json.loads(support.read(os.path.join(self.home, "config.json"))), {"rate": 215, "summary": False})
        # The Quick Action calls the command, so it works through the plugin.
        if sys.platform == "darwin":
            self.assertTrue(os.path.isdir(os.path.join(self.services, "Read with Voice Companion.workflow")))
        self.assertIn(plugin, done.stdout)
        self.assertIn("still uses that folder", done.stdout)

    def test_the_plugin_can_go_first_and_the_reader_keeps_everything_working(self):
        self.assertEqual(self.script("--quick-action").returncode, 0)
        plugin = self.plugin()
        self.seed_plugin_files()
        shutil.rmtree(plugin)  # the plugin is uninstalled: its folder goes, plugin-root stays behind
        status = self.vc()
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertIn("enabled=True", status.stdout)
        if sys.platform == "darwin":
            self.assertTrue(os.path.isdir(os.path.join(self.services, "Read with Voice Companion.workflow")))
        done = self.script("--uninstall")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        # A recorded plugin that is no longer there does not count: everything goes.
        self.assertFalse(os.path.exists(self.home))
        if sys.platform == "darwin":
            self.assertEqual(os.listdir(self.services), [])


if __name__ == "__main__":
    unittest.main()

if sys.platform == "win32":  # skipped on Windows, for the reason given
    import unittest as _win_unittest
    _win_skip = _win_unittest.skip("needs a POSIX shell (the voice stand-ins are /bin/sh scripts) and POSIX signals")
    for _win_name, _win_value in list(globals().items()):
        if (isinstance(_win_value, type) and issubclass(_win_value, _win_unittest.TestCase)
                and _win_value is not _win_unittest.TestCase):
            globals()[_win_name] = _win_skip(_win_value)
