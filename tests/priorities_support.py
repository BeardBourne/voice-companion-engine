#!/usr/bin/env python3
"""A controller whose stand-in for `say` holds every sentence until the test lets it go on.

The tests of kinds and priorities are in test_priorities*.py; test_pings builds on PriorityCase too.
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playback_support import ControllerCase, read, wait_until  # noqa: E402


# The silence between a reading that was cut and the reading that cut it. The plan asks for a short
# pause; 300 ms is the length docs/architecture.md gives, written out so that a change of it is seen.
CUT = "[[slnc 300]] "

# A stand-in for `say` that writes down what it was given, as the one of test_playback does, and
# then holds the sentence until the file "open" is next to its log (PriorityCase.quiet). It gives up
# holding after half a minute, so that nothing is left behind. (See standins.py.)
GATED_SAY = {"pid_log": True, "gate": True}


class PriorityCase(ControllerCase):
    """Every sentence is held until the test lets the voice go on, so that what is cut and what follows can be watched."""

    SAY_OPTIONS = GATED_SAY

    def add(self, reading_id, text, kind="final"):
        return self.request({"cmd": "enqueue", "text": text, "reading_id": reading_id,
                             "voice": "Test Voice", "rate": 200, "kind": kind})

    def said(self):
        """The texts the voice was handed, in order: the last line of what each process was given."""
        lines = read(self.say_log).split("\n")
        return [line for number, line in enumerate(lines) if line and number >= 4 and lines[number - 4] == "-v"]

    def rate_of(self, text):
        """The rate a text was said at."""
        lines = read(self.say_log).split("\n")
        return lines[lines.index(text) - 1]

    def quiet(self):
        """Let the voice go on until nothing plays or waits; then every sentence that starts is held again."""
        gate = os.path.join(self.dir, "open")
        with open(gate, "w", encoding="utf-8"):
            pass
        try:
            self.assertTrue(wait_until(self.idle, timeout=20))
        finally:
            os.unlink(gate)

    def idle(self):
        status = self.request({"cmd": "status"})
        return not status["playing"] and not status["queue"]

    def wait_for_tick(self):
        """Let the wall clock pass the instant readings just enqueued were stamped with.

        Windows' time.time() can have a 15 ms step. A reading that waited before a replay began
        must have created < replay_began; without waiting for a new tick both can share one value
        and the controller would rightly count the older reading as new to the replay.
        """
        now = time.time()
        deadline = now + 0.2
        while time.time() <= now and time.time() < deadline:
            time.sleep(0.001)
