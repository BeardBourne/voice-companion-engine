#!/usr/bin/env python3
"""One playback controller with a slow stand-in for `say`, and the helpers the playback tests share.

The controller speaks through the stand-in, which writes down what it was given and sleeps for
VC_SAY_SLEEP; nothing here makes a sound. The tests are in test_playback*.py; other modules build on
ControllerCase and MicCase too.
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from voice_companion import platforms  # noqa: E402

# What the tests built on this module reach other than by an import, for
# scripts/dev/run_tests.py --changed: the controller.
REACHES = ["voice_companion/controller.py"]


CONTROLLER = os.path.join(ROOT, "voice_companion", "controller.py")

# The stand-in voice of these tests (see standins.py): it writes down its process number and what it was given,
# fails on a sentence that says BROKENVOICE, and sleeps VC_SAY_SLEEP seconds (2 here), or the seconds a test
# gives in "say-seconds" beside its log (ControllerCase.sentence_seconds).
SAY_OPTIONS = {"pid_log": True, "broken": True, "sleep_file": True, "sleep": "0.3"}


def write_executable(path, content):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(content)
    os.chmod(path, 0o755)


def read(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return ""


def wait_for(path, needle, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        data = read(path)
        if needle in data:
            return data
        time.sleep(0.05)
    raise AssertionError(f"{needle!r} did not appear in {path}")


def wait_for_count(path, needle, count, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        data = read(path)
        if data.count(needle) >= count:
            return data
        time.sleep(0.05)
    raise AssertionError(f"{needle!r} appeared fewer than {count} times in {path}")


def read_pids(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return [int(value) for value in handle.read().split()]
    except (OSError, ValueError):
        return []


def wait_pids(path, count, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        pids = read_pids(path)
        if len(pids) >= count:
            return pids
        time.sleep(0.05)
    raise AssertionError(f"fewer than {count} say processes appeared in {path}")


def proc_state(pid):
    """The state of a process as `ps` gives it ("T" while stopped, "gone" when it has ended).

    Windows has no `ps` and no stopped process: one is "running" while it lives, as platforms says.
    """
    if not pid:
        return "gone"
    if platforms.IS_WINDOWS:
        return "running" if platforms.pid_alive(pid) else "gone"
    result = subprocess.run(
        ["ps", "-o", "state=", "-p", str(pid)],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip() or "gone"


def wait_until(predicate, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


class ControllerCase(unittest.TestCase):
    """Starts one controller with a slow stand-in for `say`; holds no tests."""

    EXTRA_ENV = {}
    SAY_OPTIONS = SAY_OPTIONS  # the stand-in for `say` (see standins.py)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.home_dir = os.path.join(self.dir, "home")
        self.say_log = os.path.join(self.dir, "say.log")
        self.pid_log = os.path.join(self.dir, "say.pids")
        self.say_stub = os.path.join(self.dir, support.SAY)
        support.write_say(self.say_stub, **self.SAY_OPTIONS)
        self.sock_path = os.path.join(self.home_dir, "control", "test.sock")
        self.env = dict(os.environ)
        self.env.update(
            {
                "VC_HOME": self.home_dir,
                "VC_SAY": os.path.join(self.dir, support.SAY),
                "VC_SAY_LOG": self.say_log,
                "VC_SAY_PID_LOG": self.pid_log,
                "VC_SAY_SLEEP": "2",
                "VC_RESTART_THRESHOLD": "1.0",
                "VC_PAUSE_SETTLE": "0",
                "VC_MEDIA": "0",
                # A stand-in for the microphone: a file that says who is using one. It is not there.
                "VC_MIC": os.path.join(self.dir, "mic.txt"),
            }
        )
        self.env.update(self.EXTRA_ENV)
        self.mic_file = os.path.join(self.dir, "mic.txt")
        self.proc = platforms.spawn_detached(
            [
                sys.executable,
                CONTROLLER,
                "--session",
                "test",
                "--voice",
                "Test Voice",
                "--rate",
                "200",
            ],
            env=self.env,
        )
        # The socket file is there a moment before the controller listens on it; the pid file comes
        # once it listens. A request sent in that moment is refused.
        pid_path = os.path.join(self.home_dir, "control", "test.pid")
        if not wait_until(lambda: os.path.exists(pid_path)):
            self.fail("controller did not listen on its socket")

    def tearDown(self):
        try:
            self.request({"cmd": "shutdown"})
        except OSError:
            pass  # it already exited
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=2)
        self.tmp.cleanup()

    def request(self, payload):
        # The first reading of a controller lists the voices (`say -v ?`), which takes most of a
        # second alone and seconds while every shard of the suite starts controllers: as patient
        # as the client is (client.ENQUEUE_TIMEOUT), and more.
        return support.request(self.dir, "test", payload, timeout=10)

    def sentence_seconds(self, seconds):
        """How long each sentence the stand-in begins from now on lasts; None: VC_SAY_SLEEP again.

        For the part of a test that only waits for sentences to end; a part that acts while one plays
        keeps the long ones."""
        path = os.path.join(self.dir, "say-seconds")
        if seconds is None:
            os.unlink(path)
            return
        with open(path + ".new", "w", encoding="utf-8") as handle:
            handle.write(str(seconds))
        os.replace(path + ".new", path)

    def enqueue(self, reading_id, text, kind="final"):
        return self.request({"cmd": "enqueue", "text": text, "reading_id": reading_id,
                             "voice": "Test Voice", "rate": 200, "kind": kind})

    def statuses(self):
        return {r["id"]: r["status"] for r in self.request({"cmd": "history"})["history"]}


class MicCase(ControllerCase):
    """Starts a controller whose microphone is a file; holds no tests."""

    # The look at the start is not a first look here: a microphone in use is found at once.
    EXTRA_ENV = {"VC_MIC_FIRST_LOOK": "0", "VC_SAY_SLEEP": "2"}

    def mic(self, *lines):
        with open(self.mic_file, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")

    def status(self):
        return self.request({"cmd": "status"})

    def held(self):
        return self.status()["held"]

    def start_reading(self, text="A long reading. It has a second sentence."):
        self.enqueue("a", text)
        wait_pids(self.pid_log, 1)
        wait_for(self.say_log, "A long reading.")

    def logged(self):
        return read(os.path.join(self.home_dir, "voice-companion.log"))
