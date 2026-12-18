#!/usr/bin/env python3
"""The front end's side of `vc bridge` under test, and the helpers the bridge tests share.

Every test runs the real command in a private home folder. The command starts a playback
controller of its own there, and the controller speaks through a stand-in for the voice, so
nothing is ever said out loud. A test plays the part of the front end: it writes commands to the
standard input of the bridge, reads the events from its standard output, and where another front
end or a person with a key would act, it talks to the controller directly.

The tests are in test_bridge*.py.
"""
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from voice_companion import __version__  # noqa: E402
from voice_companion import bridge  # noqa: E402
from voice_companion import protocol  # noqa: E402

# What the tests built on this module reach other than by an import, for
# scripts/dev/run_tests.py --changed: `vc bridge`.
REACHES = ["voice_companion/cli.py"]


CLI = os.path.join(ROOT, "voice_companion", "cli.py")

SESSION = "vc-say"  # where a reading goes when no session has the voice

TEXTS = ["Apples are red.", "Bananas are yellow.", "Cherries are dark.", "Dates are sweet.", "Eggplants are purple."]

FINISHED = {"event": "finished"}

# The hello of this version: what it takes, the normal speed of the setting and the multiple of it (the test's config has
# neither: the defaults) and the range.
HELLO = {"event": "hello", "engine": __version__, "protocol": protocol.CONTROL, "commands": list(bridge.COMMANDS),
         "cues": list(bridge.CUES), "labels": list(bridge.LABELS), "paragraphs": True, "rate": 204, "speed": 1,
         "rates": [90, 400]}


def sentence(number):
    """The sentence of the front end with this number: its id is 10 more, so that ids are plainly its own."""
    return {"id": 10 + number, "text": TEXTS[number]}


def spoke(number):
    return {"event": "sentence", "id": 10 + number}


def stopped(reason):
    return {"event": "stopped", "reason": reason}


def read(batch, *numbers, **fields):
    command = {"cmd": "read", "batch": batch, "language": None, "sentences": [sentence(n) for n in numbers]}
    command.update(fields)
    return command


def append(batch, *numbers):
    return {"cmd": "append", "batch": batch, "sentences": [sentence(n) for n in numbers]}


def marked(number):
    """The sentence of the front end with this number, marked as the start of a paragraph."""
    return dict(sentence(number), paragraph=True)


def handing(cmd, batch, *items):
    """A read or an append of these sentences, as `sentence` and `marked` give them."""
    command = {"cmd": cmd, "batch": batch, "sentences": list(items)}
    if cmd == "read":
        command["language"] = None
    return command


class Front:
    """The program on the other end of the bridge: writes commands, collects events."""

    def __init__(self, env):
        self.proc = subprocess.Popen([sys.executable, CLI, "bridge"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, env=env)
        self.events = queue.Queue()
        self.seen = []  # every event so far, in order
        self.errors = []  # lines of standard error
        self.threads = [threading.Thread(target=self._events, daemon=True),
                        threading.Thread(target=self._errors, daemon=True)]
        for thread in self.threads:
            thread.start()

    def _events(self):
        for raw in self.proc.stdout:
            try:
                event = json.loads(raw.decode("utf-8"))
            except ValueError:
                event = {"event": "NOT JSON", "line": raw.decode("utf-8", "replace")}
            self.events.put(event)
        self.events.put(None)

    def _errors(self):
        for raw in self.proc.stderr:
            self.errors.append(raw.decode("utf-8", "replace"))

    def send(self, command):
        self.send_raw((json.dumps(command) + "\n").encode("utf-8"))

    def send_raw(self, data):
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def get(self, timeout=10.0):
        """The next event; None when the bridge has ended."""
        try:
            event = self.events.get(timeout=timeout)
        except queue.Empty:
            raise AssertionError("no event within %s s; seen so far: %s; stderr: %s" % (timeout, self.seen, self.errors))
        if event is not None:
            self.seen.append(event)
        return event

    def expect(self, *wanted, **kwargs):
        """The next events are exactly these."""
        got = [self.get(**kwargs) for _ in wanted]
        if got != list(wanted):
            raise AssertionError("expected %s, got %s; seen so far: %s; stderr: %s" % (list(wanted), got, self.seen, self.errors))

    def quiet(self, seconds):
        """Nothing is written for this long."""
        try:
            event = self.events.get(timeout=seconds)
        except queue.Empty:
            return
        if event is not None:
            self.seen.append(event)
        raise AssertionError("an event came when none was due: %s; seen so far: %s" % (event, self.seen))

    def ends(self):
        """How many ends (finished or stopped) were written so far."""
        return len([event for event in self.seen if event.get("event") in ("finished", "stopped")])

    def finish(self, timeout=10.0):
        """Wait for the bridge to end and return its exit status. Its pipes are closed afterwards."""
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            code = self.proc.wait(timeout=timeout)
        finally:
            self.close()
        return code

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=5)
        for thread in self.threads:
            thread.join(timeout=5)
        for pipe in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                pipe.close()
            except OSError:
                pass


class BridgeCase(unittest.TestCase):
    """Starts nothing itself: a front end for each test that asks for one, in a private home."""

    SLEEP = "0.6"  # seconds the stand-in voice takes for each sentence

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.home = os.path.join(self.dir, "home")
        support.write_say(os.path.join(self.dir, support.SAY), sleep_file=True)
        support.write_config(self.dir)
        self.env = support.env_for(self.dir, sleep=self.SLEEP)
        self.fronts = []

    def tearDown(self):
        for front in self.fronts:
            front.close()
        support.stop_controllers(self.dir)
        self.tmp.cleanup()

    def say_seconds(self, seconds):
        """How long each sentence the stand-in begins from now on lasts; None: VC_SAY_SLEEP again (see standins.py)."""
        path = os.path.join(self.dir, "say-seconds")
        if seconds is None:
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass
            return
        with open(path + ".new", "w", encoding="utf-8") as handle:
            handle.write(str(seconds))
        os.replace(path + ".new", path)

    def start(self):
        front = Front(self.env)
        self.fronts.append(front)
        return front

    def control(self, payload, session=SESSION):
        """What a key, or another front end, says to the controller."""
        return support.request(self.dir, session, payload)

    def other_reading(self, reading_id, text, kind="final", session=SESSION):
        """Another front end adds a reading to the controller, as a coding agent adds a reply."""
        return self.control({"cmd": "enqueue", "text": text, "reading_id": reading_id, "voice": support.VOICE,
                             "rate": 204, "kind": kind}, session)

    def first_reading_of_another_front_end(self, session, reading_id, text, owner=False, first=None):
        """Another front end starts the controller of a session by adding a reading, as a coding agent does.

        `first` is its first sentence, when it has more than one: the one that is waited for."""
        code = ["from voice_companion import client, ownership"]
        if owner:
            code.append("ownership.is_owner(%r, '/work/alpha')" % session)
        code.append("client.enqueue(%r, %r, %r, %r, 204)" % (session, text, reading_id, support.VOICE))
        done = subprocess.run(support.python(*code), env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.wait_spoken(first or text)

    def spoken(self):
        return support.spoken(self.dir)

    def statuses(self, session=SESSION):
        return {entry["id"]: entry["status"] for entry in self.control({"cmd": "history"}, session)["history"]}

    def holder(self):
        """The key of the session whose controller has the voice now, or None (sounding.holder)."""
        done = subprocess.run(support.python("from voice_companion import sounding", "print(sounding.holder() or '')"),
                              env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip() or None

    def wait_spoken(self, text, timeout=8.0):
        self.assertTrue(support.wait_until(lambda: text in self.spoken(), timeout), "%r was not spoken: %s" % (text, self.spoken()))

    def wait_spoken_line(self, text, timeout=8.0):
        """Wait until the stand-in has written the whole line of this sentence, newline and all: the record is
        complete, so stopping its process cannot leave the line to join the next sentence's arguments."""
        self.assertTrue(support.wait_until(lambda: text in support.complete_lines(self.dir), timeout),
                        "%r was not written whole: %s" % (text, self.spoken()))
