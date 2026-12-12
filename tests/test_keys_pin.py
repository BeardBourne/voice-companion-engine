#!/usr/bin/env python3
"""`vc keys`: the session the media keys act on, pinned or following the last reading."""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "voice_companion", "cli.py")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from voice_companion import state  # noqa: E402


class PinTest(unittest.TestCase):
    def test_pinned_and_released(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "home")
            old = state.VC_HOME
            try:
                state.VC_HOME = home
                state.KEYS_PIN = os.path.join(home, "keys-session")
                self.assertIsNone(state.keys_pin())
                state.set_keys_pin("alpha")
                self.assertEqual(state.keys_pin(), "alpha")
                state.set_keys_pin(None)
                self.assertIsNone(state.keys_pin())
            finally:
                state.VC_HOME = old

    def test_the_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = support.env_for(tmp)
            def run(*words):
                return subprocess.run([sys.executable, CLI, "keys", *words], env=env,
                                      capture_output=True, text=True, timeout=30).stdout.strip()
            self.assertIn("follow the last reading", run())
            self.assertIn("demo-1", run("--session", "demo-1"))
            self.assertIn("demo-1", run())
            self.assertIn("follow the last reading", run("--last"))


if __name__ == "__main__":
    unittest.main()
