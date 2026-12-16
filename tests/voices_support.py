#!/usr/bin/env python3
"""Controllers that share one home, each for a session of its own, and the helpers the one-voice tests share.

Every session has a controller of its own, and the controllers of a machine share one home folder.
Here two or three of them share a temporary one. A controller takes the one voice (sounding.py)
before it starts a speech process, and what it has to say while another controller has the voice
waits. What comes by itself never takes the voice from another controller; what the listener does
takes it.

The controllers speak through a stand-in voice that holds every sentence until the test lets the
voices go on, so nothing depends on how fast a test is. The stand-in also notes when it begins
while another one is still sounding, in any controller: every test ends by checking that this
never happened. No test here makes a sound.

The tests are in test_one_voice*.py.
"""
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from bridge_support import BridgeCase  # noqa: E402

# What the tests built on this module reach other than by an import, for
# scripts/dev/run_tests.py --changed: the controllers and
# the `vc` command.
REACHES = ["voice_companion/controller.py", "voice_companion/cli.py"]


CONTROLLER = os.path.join(ROOT, "voice_companion", "controller.py")

CLI = os.path.join(ROOT, "voice_companion", "cli.py")

VOICE = "Test Voice"

# A stand-in for `say`, one process a sentence. It writes down the sentence it was given, and its
# own process number, and lasts until the file "open" is beside its log (or half a minute has
# passed). While it lasts, the folder "sounding" is there: a stand-in that begins while it is there
# writes its sentence into "overlaps". A stand-in that is told to stop takes the folder away first.
GATED_VOICE = """#!/bin/sh
dir=$(dirname "$VC_SAY_LOG")
text=$(cat)
mkdir "$dir/sounding" 2>/dev/null || printf '%s\\n' "$text" >> "$dir/overlaps"
trap 'rmdir "$dir/sounding" 2>/dev/null; exit 0' TERM INT
echo "$$" >> "$dir/voices.pids"
printf '%s\\n' "$text" >> "$VC_SAY_LOG"
held=0
while [ ! -e "$dir/open" ] && [ "$held" -lt 600 ]; do
    sleep 0.05
    held=$((held + 1))
done
rmdir "$dir/sounding" 2>/dev/null
"""

# The same marks for a stand-in that lasts as long as VC_SAY_SLEEP says, for the tests that run the bridge.
TIMED_VOICE = GATED_VOICE.replace(
    'held=0\nwhile [ ! -e "$dir/open" ] && [ "$held" -lt 600 ]; do\n    sleep 0.05\n    held=$((held + 1))\ndone\n',
    'sleep "${VC_SAY_SLEEP:-0.1}"\n')


assert "VC_SAY_SLEEP" in TIMED_VOICE


def read(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return ""


def wait_until(predicate, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if predicate():
                return True
        except (OSError, ValueError):
            pass  # a controller that is busy for a moment: look again
        time.sleep(0.03)
    return False


class VoicesCase(unittest.TestCase):
    """Controllers that share one temporary home, each for a session of its own; holds no tests."""

    SESSIONS = ("one", "two")
    EXTRA_ENV = {}
    VOICE_STUB = GATED_VOICE

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.home = os.path.join(self.dir, "home")
        self.say_log = os.path.join(self.dir, "say.log")
        support.write_executable(os.path.join(self.dir, "say-stub"), self.VOICE_STUB)
        self.env = support.env_for(self.dir)
        self.env.update({"VC_PAUSE_SETTLE": "0", "VC_MIC": os.path.join(self.dir, "mic.txt")})
        self.env.pop("VC_SOUND", None)
        self.env.update(self.EXTRA_ENV)
        self.env.update(self.more_env())
        self.procs = {}
        for session in self.SESSIONS:
            self.start(session)

    def more_env(self):
        """What a test class adds to the environment of the controllers once the folder of the test is there."""
        return {}

    def start(self, session):
        """Start the controller of a session in the shared home, and wait for it to listen."""
        self.procs[session] = subprocess.Popen(
            [sys.executable, CONTROLLER, "--session", session, "--voice", VOICE, "--rate", "200"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=self.env,
            start_new_session=True)
        # The pid file comes once the controller listens; its socket file is there a moment before.
        path = os.path.join(self.home, "control", session + ".pid")
        if not wait_until(lambda: os.path.exists(path)):
            self.fail("the controller of %s did not listen on its socket" % session)

    def tearDown(self):
        overlaps = self.overlaps()
        self.let_go()
        for session, proc in self.procs.items():
            try:
                self.request(session, {"cmd": "shutdown"})
            except (OSError, ValueError):
                pass  # it has left already
        for proc in self.procs.values():
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        support.stop_controllers(self.dir)  # the ones a command started, too
        self.stop_voices()
        self.tmp.cleanup()
        self.assertEqual(overlaps, [], "two voices sounded at once")

    def stop_voices(self):
        """End every stand-in voice that is still there: one whose controller was killed lasts on."""
        for word in read(os.path.join(self.dir, "voices.pids")).split():
            try:
                os.kill(int(word), signal.SIGTERM)
            except (OSError, ValueError):
                pass

    # --- talking to the controllers ---------------------------------------
    def request(self, session, payload, timeout=10):
        return support.request(self.dir, session, payload, timeout=timeout)

    def add(self, session, reading_id, text, kind="final", **more):
        payload = {"cmd": "enqueue", "text": text, "reading_id": reading_id, "voice": VOICE, "rate": 200,
                   "kind": kind}
        payload.update(more)
        return self.request(session, payload)

    def status(self, session):
        return self.request(session, {"cmd": "status"})

    def statuses(self, session):
        return {entry["id"]: entry["status"] for entry in self.request(session, {"cmd": "history"})["history"]}

    # --- what was said -------------------------------------------------------
    def said(self):
        """Every sentence a stand-in voice was given, in the order they began, whichever controller spoke."""
        return [line for line in read(self.say_log).split("\n") if line]

    def wait_said(self, *sentences, timeout=10.0):
        """Wait until exactly these sentences have been said, in this order."""
        wanted = list(sentences)
        if not wait_until(lambda: self.said() == wanted, timeout):
            self.fail("said %s, not %s" % (self.said(), wanted))

    def overlaps(self):
        return [line for line in read(os.path.join(self.dir, "overlaps")).split("\n") if line]

    def sounding(self):
        """The sessions whose controllers say that they are playing."""
        return [session for session in self.SESSIONS if self.procs[session].poll() is None
                and self.status(session)["playing"]]

    def let_go(self):
        """From now on every sentence ends at once."""
        with open(os.path.join(self.dir, "open"), "w", encoding="utf-8"):
            pass

    def quiet(self, sessions=None, timeout=20.0):
        """Let the voices go on until no controller plays or has anything waiting; then hold every sentence again.

        `sessions` names the controllers that are waited for, when one of the others is to stay as it is."""
        self.let_go()
        try:
            def idle():
                found = [self.status(session) for session in sessions or self.SESSIONS
                         if session not in self.procs or self.procs[session].poll() is None]  # or one a command started
                return not any(status["playing"] or status["queue"] for status in found)
            self.assertTrue(wait_until(idle, timeout), "the voices did not come to rest: %s" % self.said())
        finally:
            os.unlink(os.path.join(self.dir, "open"))

    def holder(self):
        """Who has the voice, as anybody reads it from the lock file of the shared home."""
        done = self.python("from voice_companion import sounding", "print(sounding.holder())")
        return None if done.stdout.strip() == "None" else done.stdout.strip()

    def python(self, *lines):
        """Run a few lines of Python against this checkout, in the shared home."""
        done = subprocess.run(support.python(*lines), env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done

    def vc(self, *words):
        """Run the `vc` command in the shared home."""
        return subprocess.run([sys.executable, CLI, *words], env=self.env, capture_output=True, text=True, timeout=60)


class BridgeVoiceCase(BridgeCase):
    """The reader bridge beside the controllers of other sessions, with stand-in voices that note an overlap."""

    def setUp(self):
        super().setUp()
        support.write_executable(os.path.join(self.dir, "say-stub"), TIMED_VOICE)

    def tearDown(self):
        overlaps = read(os.path.join(self.dir, "overlaps"))
        super().tearDown()
        for word in read(os.path.join(self.dir, "voices.pids")).split():
            try:
                os.kill(int(word), signal.SIGTERM)
            except (OSError, ValueError):
                pass
        self.assertEqual(overlaps, "", "two voices sounded at once")

    def session_with_a_reply_read(self, session="s-one"):
        """A session that has the voice, as a coding agent's: its controller runs and has read a reply."""
        self.first_reading_of_another_front_end(session, "r1", "A first reply.", owner=True)
        self.assertTrue(wait_until(lambda: self.statuses(session).get("r1") == "played"))
