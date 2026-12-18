#!/usr/bin/env python3
"""The first run on a Windows PC with no engine installed.

Windows's own voices need no setup, so before any engine exists there is no engine environment whose
sounddevice can be asked. `vc setup piper` must not be stopped by that missing environment: the engine's
first test after it is installed proves the sound output. And `vc doctor` on that PC must count the Windows
voices as the speech engine it has, name the voice each language gets, and say that Piper would sound
better, as `vc voice` does.
"""
import hashlib
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from voice_companion import cli as vc_cli  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the command line
# they start and the engine setup it runs.
REACHES = ["voice_companion/cli.py", "voice_companion/engines/install.py", "voice_companion/engines/sound.py",
           "voice_companion/voices.py", "voice_companion/windows_voices.py", "voice_companion/windows_voices.ps1"]

CLI = os.path.join(ROOT, "voice_companion", "cli.py")


@unittest.skipUnless(sys.platform == "win32", "the first run of a fresh Windows PC, with Windows's own voices")
class WindowsFirstRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name
        self.home = os.path.join(self.dir, "home")
        os.makedirs(self.home)
        self.env = support.env_for(self.dir)
        self.env["VC_SYSTEM_VOICES"] = os.path.join(self.dir, "system-voices.json")
        self.env["PYTHONDONTWRITEBYTECODE"] = "1"
        self.env.pop("VC_ENGINE_SINK", None)  # the sound check itself is what these tests are about

    def vc(self, *args):
        return subprocess.run([sys.executable, CLI, *args], env=self.env, capture_output=True, encoding="utf-8",
                              text=True, timeout=120, stdin=subprocess.DEVNULL)

    def test_the_sound_check_is_not_a_blocker_before_any_engine_is_installed(self):
        done = subprocess.run(support.python(
            "from voice_companion.engines import sound",
            "print(repr(sound.check()))"), env=self.env, capture_output=True, encoding="utf-8", text=True,
            timeout=60, stdin=subprocess.DEVNULL)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        # (ok, what, fix): with no engine there is nothing whose sounddevice can be asked, so it is no blocker;
        # the engine's first test after the download proves the output.
        self.assertEqual(done.stdout.strip(), "(True, '', '')", done.stdout)

    def test_setup_piper_gets_past_the_sound_check_and_reaches_the_download(self):
        from voice_companion.engines import install
        mirror = os.path.join(self.dir, "mirror")
        os.makedirs(mirror)
        payload = b"this stand-in is not the pinned Python runtime"
        with open(os.path.join(mirror, install.RUNTIME["windows"]["file"]), "wb") as handle:
            handle.write(payload)
        env = dict(self.env, VC_TEST_MIRROR=mirror)
        done = subprocess.run(support.python(
            "import os, pathlib",
            "from voice_companion.engines import install",
            "install.RUNTIME['base'] = pathlib.Path(os.environ['VC_TEST_MIRROR']).as_uri().rstrip('/') + '/'",
            "from voice_companion import cli",
            "raise SystemExit(cli.main(['setup', 'piper']))"),
            env=env, capture_output=True, encoding="utf-8", text=True, timeout=180, stdin=subprocess.DEVNULL)
        text = done.stdout + done.stderr
        self.assertEqual(done.returncode, 1, text)  # stopped at the download, not before it
        self.assertNotIn("No sound output can be checked yet", text)
        self.assertNotIn("sounddevice is not installed", text)
        self.assertIn("Piper is an open neural voice that runs on this machine.", text)
        self.assertIn("1/4  Python runtime", text)  # the first download was started
        # The mirror's bytes were fetched and checked: they are not the file the pin names.
        self.assertIn("not the expected file", text)
        self.assertIn("SHA-256 " + hashlib.sha256(payload).hexdigest()[:16], text)
        self.assertIn("Nothing was installed. Voice Companion keeps using the voices it had.", text)
        self.assertFalse(os.path.exists(os.path.join(self.home, "engines", "piper", "installed.json")))
        self.assertFalse(os.path.exists(os.path.join(self.home, "engines", "piper")))  # the failed setup undid itself

    def test_doctor_is_clean_with_windows_voices_alone_and_names_the_voice_of_each_language(self):
        done = self.vc("doctor")
        text = done.stdout + done.stderr
        self.assertEqual(done.returncode, 0, text)
        lines = done.stdout.splitlines()
        self.assertIn("No problems found.", lines)
        self.assertNotIn("PROBLEM", done.stdout)
        self.assertNotIn("No sound output can be checked yet", done.stdout)
        # No engine is installed: the Windows voices are the speech engine, and they are how sound is played.
        for title in ("eSpeak NG", "Kokoro", "Piper"):
            self.assertIn("info     %s engine: not installed (" % title, done.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.home, "engines", "piper", "installed.json")))
        self.assertIn("ok       a speech engine is installed: Windows's own voices", lines)
        self.assertIn("ok       sound can be played through Windows's own voices", lines)
        # Which Windows voice each language gets, and that Piper would sound better: as `vc voice` says.
        listed = self.vc("voice")
        self.assertEqual(listed.returncode, 0, listed.stdout + listed.stderr)
        wanted = [line for line in listed.stdout.splitlines()
                  if line.split() and line.split()[0] in vc_cli.VOICE_LANGUAGES]
        self.assertEqual(len(wanted), len(vc_cli.VOICE_LANGUAGES), listed.stdout)
        for line in wanted:
            self.assertIn("info     " + line, lines)
        self.assertTrue(any("a Piper voice would sound better: vc setup piper" in line for line in wanted), wanted)
        self.assertTrue(any("Microsoft " in line for line in wanted), wanted)  # the runner's own Windows voices


if __name__ == "__main__":
    unittest.main()
