#!/usr/bin/env python3
"""`vc keys`: the session the media keys act on, pinned or following the last reading, and what it says of it."""
import json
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

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the `vc` command.
REACHES = ["voice_companion/cli.py"]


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


class WhatItSaysTest(unittest.TestCase):
    """`vc keys` says what the keys do (sounding.key_session): what is read or paused, else the pin, else the last.

    The state folder is one of this test, and this process stands for every controller that runs: a pid file, the
    record of what is read there and the lock of the voice are written as a controller writes them. Nothing starts.
    """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.join(tmp.name, "home")
        os.makedirs(os.path.join(self.home, "control"))
        self.env = support.env_for(tmp.name)

    def write(self, name, content):
        with open(os.path.join(self.home, name), "w", encoding="utf-8") as handle:
            handle.write(content if isinstance(content, str) else json.dumps(content))

    def controller(self, session, reading):
        """A controller runs for `session` and says its reading is `reading`: "playing", "paused" or "stopped"."""
        self.write("control/%s.pid" % session, str(os.getpid()))
        self.write("control/%s.media.json" % session, {"state": reading})
        if reading == "playing":
            self.write("voice.lock", {"session": session, "pid": os.getpid(), "since": 0})
        elif os.path.exists(os.path.join(self.home, "voice.lock")):
            os.unlink(os.path.join(self.home, "voice.lock"))

    def vc(self, *words):
        done = subprocess.run([sys.executable, CLI, "keys", *words], env=self.env, capture_output=True, text=True,
                              timeout=30)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return done.stdout.strip()

    def test_a_pin_is_said_when_the_keys_act_on_it(self):
        self.write("keys-session", "alpha")
        self.assertEqual(self.vc(), "The keys act on alpha (pinned).")
        self.write("current", "bravo")  # the session that read last does not come before the pin
        self.controller("bravo", "stopped")
        self.assertEqual(self.vc(), "The keys act on alpha (pinned).")

    def test_the_session_that_is_read_or_paused_is_said_before_the_pin(self):
        self.write("keys-session", "alpha")
        self.write("current", "bravo")
        for reading in ("playing", "paused"):
            self.controller("bravo", reading)
            self.assertEqual(self.vc(), "The keys act on bravo while it is read or paused, then on alpha (pinned).")
        self.controller("charlie", "playing")  # one that did not read last has the voice
        self.assertEqual(self.vc(), "The keys act on charlie while it is read or paused, then on alpha (pinned).")
        self.controller("charlie", "stopped")
        self.controller("bravo", "stopped")
        self.assertEqual(self.vc(), "The keys act on alpha (pinned).")

    def test_without_a_pin_the_session_they_follow_now_is_said_and_with_none_nothing_is(self):
        self.assertEqual(self.vc(), "The keys follow the last reading.")
        self.write("current", "bravo")
        self.assertEqual(self.vc(), "The keys follow the last reading; now that is bravo.")
        self.controller("charlie", "playing")
        self.assertEqual(self.vc(), "The keys follow the last reading; now that is charlie.")

    def test_pinning_says_whether_the_keys_act_on_the_session_now_or_when_what_is_read_is_over(self):
        self.assertEqual(self.vc("--session", "alpha"), "The keys act on alpha.")
        self.controller("bravo", "playing")
        self.assertEqual(self.vc("--session", "alpha"), "The keys act on alpha once bravo is no longer read or paused.")
        self.assertEqual(self.vc("--session", "bravo"), "The keys act on bravo.")  # it is the one that is read
        self.controller("bravo", "stopped")
        self.assertEqual(self.vc("--session", "alpha"), "The keys act on alpha.")
        self.assertEqual(self.vc("--last"), "The keys follow the last reading.")


if __name__ == "__main__":
    unittest.main()
