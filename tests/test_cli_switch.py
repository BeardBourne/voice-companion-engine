#!/usr/bin/env python3
"""The vc command line: the switch, the keys typed as commands, the state, doctor, setup and the Quick Action."""
import contextlib
import io
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cli_support  # noqa: E402
import support  # noqa: E402
from cli_support import CLI  # noqa: E402
from voice_companion import cli as vc_cli  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the `vc` command.
REACHES = ["voice_companion/cli.py"]


class SwitchTest(cli_support.CliCase):
    """The switch, the keys typed as commands, what `vc` alone shows, doctor and setup."""

    def test_on_turns_the_switch_on_and_says_so_when_playback_does_not_answer_in_time(self):
        # `vc on` sent `on` with a wait of two seconds that nothing caught: a new controller that was still listing
        # the voices made it end with a traceback and print nothing, and it left the switch to the controller.
        self.use_stub_voice()
        self.assertEqual(self.vc("off").stdout.strip(), "Voice Companion is off.")
        slow = self.slow_playback(switches=False)
        done = self.vc_patient("on")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(done.stdout.strip(), vc_cli.ON_UNHEARD)
        self.assertFalse(os.path.exists(os.path.join(self.home, "disabled")))  # on, whatever playback does
        slow.kill()
        slow.wait()

    def test_on_says_its_line_when_playback_turned_the_switch_on_and_answered_late(self):
        self.use_stub_voice()
        self.vc("off")
        slow = self.slow_playback(switches=True)
        done = self.vc_patient("on")
        self.assertEqual((done.returncode, done.stderr, done.stdout.strip()), (0, "", "Voice Companion is on."))
        self.assertFalse(os.path.exists(os.path.join(self.home, "disabled")))
        slow.kill()
        slow.wait()

    def test_a_key_typed_as_a_command_says_so_when_playback_does_not_answer_in_time(self):
        self.use_stub_voice()
        slow = self.slow_playback(switches=False, late=30.0)
        with open(os.path.join(self.dir, "slow-on"), "w"):
            pass  # `pause` is as slow as `on`: see SLOW_PLAYBACK
        done = subprocess.run([sys.executable, CLI, "--session", "vc-say", "pause"], capture_output=True, encoding="utf-8", text=True,
                              env=self.env, timeout=20)
        self.assertEqual((done.returncode, done.stderr), (1, ""))
        self.assertEqual(done.stdout.strip(), "Playback did not answer in time. Try again in a moment.")
        slow.kill()
        slow.wait()

    def test_switch_settings_take_only_on_or_off(self):
        self.assertEqual(self.vc("config", "languages", "off").stdout.strip(), "languages=off")
        self.assertFalse(self.config()["languages"])
        bad = self.vc("config", "languages", "enabled")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("takes on or off", bad.stdout)
        self.assertFalse(self.config()["languages"])
        self.assertEqual(self.vc("config", "now-playing-title", "no").stdout.strip(), "now_playing_title=off")

    def test_media_keys_off_without_a_helper_harms_nothing(self):
        # A missing helper has no process id. Signalling id 0 would stop every
        # process in the caller's group, so this runs in a group of its own.
        result = subprocess.run([sys.executable, CLI, "config", "media-keys", "off"], capture_output=True,
                                encoding="utf-8", text=True, env=self.env, timeout=20, start_new_session=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "media_keys=off")

    def test_bare_vc_shows_the_state_and_says_nothing(self):
        self.use_stub_voice()
        out = self.vc()
        self.assertEqual((out.returncode, out.stdout.splitlines()[0]), (0, "enabled=True"))
        self.assertIn("No playback controller is running.", out.stdout)
        self.assertEqual(self.vc("--session", "s-one").stdout, out.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "say.log")))  # nothing was said
        self.assertEqual([name for name in os.listdir(os.path.join(self.home, "control"))
                          if name.endswith(".sock")] if os.path.isdir(os.path.join(self.home, "control")) else [], [])
        self.vc("off")
        self.assertEqual(self.vc().stdout.splitlines()[0], "enabled=False")

    def test_the_keys_say_that_the_voice_is_off(self):
        # A controller lives on after `vc off`; the keys used to print its bare answer, "disabled".
        self.use_stub_voice()
        self.env["VC_IDLE_EXIT"] = "60"
        self.seed("ownership.is_owner('s-one', '/work/alpha')\n"
                  "from voice_companion import client\n"
                  "client.enqueue('s-one', 'A short reply.', 'r1', 'Samantha (English (US))', 204)\n")
        self.wait_log("A short reply.")
        self.assertEqual(self.vc("off").stdout.strip(), "Voice Companion is off.")
        # The controller says "VC off." first and turns the switch off when the line has been said (Controller.off).
        # Wait for the switch itself: a stand-in that takes longer to say the line (VC_SAY_SLEEP=2) showed the keys
        # reaching the controller before it was off, and answering "Nothing to play.".
        self.assertTrue(support.wait_until(lambda: os.path.exists(os.path.join(self.home, "disabled")), 10),
                        "the switch did not go off after the line")
        for word in ("play", "pause", "stop", "previous", "next"):
            out = self.vc(word)
            self.assertEqual((out.returncode, out.stdout.strip()),
                             (1, "Voice Companion is off. Type `vc on` to turn it on."), word)
        self.assertEqual(self.vc("on").stdout.strip(), "Voice Companion is on.")
        # `on` answers while the controller is still saying "VC on."; wait until the line has been said, or `pause`
        # pauses the line and answers "Paused.".
        self.wait_quiet(session="s-one")
        self.assertEqual(self.vc("pause").stdout.strip(), "Nothing is playing.")

    def test_the_keys_typed_as_commands_need_a_session(self):
        for word in ("play", "pause", "stop", "previous", "next"):
            out = self.vc(word)
            self.assertEqual((out.returncode, out.stdout.strip()), (1, "No session is active."), word)

    def test_play_pause_and_stop_act_on_what_is_read(self):
        self.use_stub_voice()
        self.env["VC_SAY_SLEEP"] = "8"  # long enough to still be reading after five commands on a busy machine
        self.seed("ownership.is_owner('s-one', '/work/alpha')\n"
                  "from voice_companion import client\n"
                  "client.enqueue('s-one', 'A reply that is being read. It has two sentences.', 'r1', "
                  "'Samantha (English (US))', 204)\n"
                  "client.enqueue('s-one', 'A second reply waits.', 'r2', 'Samantha (English (US))', 204)\n")
        self.wait_log("A reply that is being read.")
        self.assertEqual(self.vc("play").stdout.strip(), "Playing.")  # it plays already
        self.assertEqual(self.vc("pause").stdout.strip(), "Paused.")
        self.assertEqual(self.vc("play").stdout.strip(), "Playing.")
        # Stop is what a double press does: what plays ends, and what waits is dropped.
        self.assertEqual(self.vc("stop").stdout.strip(), "Stopped. What comes next will play.")
        statuses = {entry["title"]: entry["status"] for entry in self.history("s-one")}
        self.assertEqual(statuses, {"A reply that is being read.": "interrupted", "A second reply waits.": "dropped"})
        self.assertEqual(self.vc("pause").stdout.strip(), "Nothing is playing.")
        self.assertEqual(self.vc("play").stdout.strip(), "Nothing to play.")
        self.assertEqual(self.vc("previous").returncode, 0)

    def test_doctor_says_plainly_whether_the_voice_is_switched_on_or_off(self):
        self.use_stub_voice()
        on = self.vc("doctor").stdout
        self.assertIn("ok       the voice is switched on", on.splitlines())
        self.assertNotIn("switched off", on)
        self.assertEqual(self.vc("off").stdout.strip(), "Voice Companion is off.")
        off = self.vc("doctor")
        self.assertEqual(off.returncode, 1)  # being off is a problem, and the line says so
        lines = off.stdout.splitlines()
        self.assertIn("PROBLEM  the voice is switched off", lines)
        self.assertEqual(lines[lines.index("PROBLEM  the voice is switched off") + 1].strip(), "Run `vc on`.")
        for text in (on, off.stdout):
            self.assertNotIn("master switch", text)  # it read as if being on were the problem
        self.assertEqual(self.vc("on").stdout.strip(), "Voice Companion is on.")
        self.assertIn("ok       the voice is switched on", self.vc("doctor").stdout.splitlines())

    def test_the_microphone_rule_is_not_a_setting_and_doctor_says_it(self):
        for key in ("mic-pause", "cues"):
            gone = self.vc("config", key)
            self.assertEqual(gone.returncode, 1, key)
            self.assertIn("Unknown setting", gone.stdout)
            self.assertNotIn(key, self.vc("config").stdout)
        out = self.vc("doctor").stdout
        self.assertIn("info     speech stops while a microphone is in use\n", out)
        self.assertIn("no microphone is in use", out)  # a stand-in voice never asks the real microphone
        self.env["VC_MIC"] = os.path.join(self.dir, "mic.txt")
        with open(os.path.join(self.dir, "mic.txt"), "w", encoding="utf-8") as handle:
            handle.write("same device\nprogram 900 com.example.Call\n")
        self.assertIn("a microphone is in use now: com.example.Call (process 900)", self.vc("doctor").stdout)
        with open(os.path.join(self.dir, "mic.txt"), "w", encoding="utf-8") as handle:
            handle.write("app chrome.exe\n")  # a Windows privacy record names an app, with no process id
        self.assertIn("a microphone is in use now: chrome.exe", self.vc("doctor").stdout)

    def test_doctor_says_so_when_the_microphone_cannot_be_read(self):
        from voice_companion import microphone
        out = io.StringIO()
        reader = microphone.WindowsReader(source=lambda: None)  # a Windows whose privacy store cannot be read
        with mock.patch.object(microphone, "default_reader", lambda: reader), \
                mock.patch.object(vc_cli.client, "live_sessions", lambda: []), \
                contextlib.redirect_stdout(out):
            vc_cli._microphone_notes()
        self.assertEqual(out.getvalue().splitlines(), [
            "info     speech stops while a microphone is in use",
            "info     the microphone cannot be read on this machine, so speech is never held"])

    @unittest.skipUnless(sys.platform == "darwin", "the PyObjC setup is macOS-only")
    def test_setup_dry_run_shows_the_plan_and_changes_nothing(self):
        out = self.vc("setup", "--dry-run", "--force").stdout
        venv = os.path.join(self.home, "venv")
        self.assertIn(venv, out)
        self.assertIn("pyobjc-framework-AVFoundation", out)
        # Prebuilt packages only, so it never tries to compile on the user's Mac.
        self.assertIn("--only-binary :all:", out)
        self.assertFalse(os.path.exists(venv))
        self.assertIn("no private environment", self.vc("setup", "--remove").stdout)
        self.assertIn("vc setup", self.vc("help").stdout)

    @unittest.skipUnless(sys.platform == "darwin", "the Quick Action is macOS-only")
    def test_quick_action_is_a_workflow_that_pipes_the_selection_to_say(self):
        import plistlib
        services = os.path.join(self.dir, "Services")
        self.env["VC_SERVICES_DIR"] = services
        self.assertIn("Would write", self.vc("setup", "quick-action", "--dry-run").stdout)
        self.assertFalse(os.path.exists(services))
        out = self.vc("setup", "quick-action")
        self.assertEqual(out.returncode, 0, out.stdout)
        bundle = os.path.join(services, "Read with Voice Companion.workflow", "Contents")
        with open(os.path.join(bundle, "Info.plist"), "rb") as handle:
            service = plistlib.load(handle)["NSServices"][0]
        self.assertEqual(service["NSMenuItem"]["default"], "Read with Voice Companion")
        self.assertEqual(service["NSSendTypes"], ["public.utf8-plain-text"])
        with open(os.path.join(bundle, "document.wflow"), "rb") as handle:
            document = plistlib.load(handle)
        parameters = document["actions"][0]["action"]["ActionParameters"]
        self.assertEqual(parameters["inputMethod"], 0)  # standard input, not arguments
        self.assertTrue(parameters["COMMAND_STRING"].endswith("/bin/vc say --now"))
        self.assertIn(os.path.join(self.home, "bin", "vc"), parameters["COMMAND_STRING"])
        self.assertEqual(document["workflowMetaData"]["serviceInputTypeIdentifier"], "com.apple.Automator.text")
        # The command it runs exists.
        self.assertTrue(os.access(os.path.join(self.home, "bin", "vc"), os.X_OK))
        self.assertIn("Quick Action for selected text: installed", self.vc("doctor").stdout)
        self.assertIn("Removed", self.vc("setup", "quick-action", "--remove").stdout)
        self.assertFalse(os.path.exists(os.path.dirname(bundle)))

    def test_unknown_setup_target_names_the_real_ones(self):
        out = self.vc("setup", "nosuch")
        self.assertEqual(out.returncode, 1)
        self.assertIn("vc setup quick-action", out.stdout)
        self.assertIn("vc setup kokoro", out.stdout)


if __name__ == "__main__":
    unittest.main()
