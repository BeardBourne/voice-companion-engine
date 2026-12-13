#!/usr/bin/env python3
"""One voice at a time: at most one controller on the machine has a reading sounding.

Every session has a controller of its own, and the controllers of a machine share one home folder.
Here two or three of them share a temporary one. A controller takes the one voice (sounding.py)
before it starts a speech process, and what it has to say while another controller has the voice
waits. What comes by itself never takes the voice from another controller; what the listener does
takes it.

The controllers speak through a stand-in voice that holds every sentence until the test lets the
voices go on, so nothing depends on how fast a test is. The stand-in also notes when it begins
while another one is still sounding, in any controller: every test ends by checking that this
never happened. No test here makes a sound.
"""
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTROLLER = os.path.join(ROOT, "voice_companion", "controller.py")
CLI = os.path.join(ROOT, "voice_companion", "cli.py")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from test_bridge import BridgeCase, FINISHED, TEXTS, append, read as read_batch, spoke, stopped  # noqa: E402
from voice_companion import say  # noqa: E402
from voice_companion import sounding  # noqa: E402
from voice_companion import state  # noqa: E402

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
        path = os.path.join(self.home, "control", session + ".sock")
        if not wait_until(lambda: os.path.exists(path)):
            self.fail("the controller of %s did not create its socket" % session)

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


class WaitingTest(VoicesCase):
    """What comes by itself while another controller has the voice waits, and is said when the voice is free."""

    def test_a_ping_waits_for_the_reading_of_another_controller_and_is_said_when_it_ends(self):
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        self.assertEqual(self.status("one")["voice"], "here")
        answer = self.add("two", "g", "Alpha replied: done.", "ping")
        self.assertEqual((answer["added"], answer.get("voice")), (True, "elsewhere"))
        status = self.status("two")
        self.assertEqual((status["playing"], status["queue"], status["voice"]), (False, 1, "elsewhere"))
        time.sleep(0.5)  # it asks again and again, and the voice is still not free
        self.assertEqual(self.said(), ["The app reads this."])
        self.assertEqual(self.holder(), "one")
        self.quiet()
        self.assertEqual(self.said(), ["The app reads this.", "It goes on.", "Alpha replied: done."])
        self.assertIsNone(self.holder())

    def test_a_reply_an_update_and_a_prompt_line_wait_too_and_keep_their_order(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        for reading_id, kind in (("u", "update"), ("g", "ping"), ("p", "prompt")):
            answer = self.add("two", reading_id, "Then the %s." % kind, kind)
            self.assertEqual((answer["added"], answer.get("voice")), (True, "elsewhere"), kind)
        self.assertEqual(self.status("two")["queue"], 3)
        self.quiet()
        # What waited is said by the rules of its own controller: the prompt line, the ping, the update.
        self.assertEqual(self.said(), ["The app reads this.", "Then the prompt.", "Then the ping.", "Then the update."])

    def test_the_voice_stays_with_a_controller_from_its_first_reading_to_the_last_that_waits_there(self):
        self.add("one", "a", "First of one.")
        self.wait_said("First of one.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.add("one", "b", "Second of one.")
        self.add("one", "c", "Third of one.")
        self.quiet()
        self.assertEqual(self.said(), ["First of one.", "Second of one.", "Third of one.", "Alpha replied: done."])

    def test_a_step_is_not_said_while_another_controller_has_the_voice_and_says_why(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        answer = self.add("two", "s", "Running the tests.", "step")
        self.assertEqual((answer["added"], answer.get("why")), (False, "elsewhere"))
        status = self.status("two")
        self.assertEqual((status["queue"], status["voice"]), (0, None))  # nothing waits: said at once or never
        self.quiet()
        self.assertEqual(self.said(), ["The app reads this."])

    def test_the_heartbeat_keeps_quiet_while_another_controller_has_the_voice(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        self.request("two", {"cmd": "heartbeat", "on": True, "after": 0.3, "voice": VOICE, "rate": 200})
        time.sleep(1.2)
        self.assertEqual(self.said(), ["The app reads this."])
        self.request("one", {"cmd": "interrupt"})
        self.assertTrue(wait_until(lambda: self.said()[-1:] == ["Still working."], 6), self.said())

    def test_what_waits_when_the_voice_is_switched_off_is_dropped(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        self.add("two", "f", "A reply that waits.")
        with open(os.path.join(self.home, "disabled"), "w", encoding="utf-8"):
            pass  # the switch went off by another hand: nothing is read from now on
        self.assertTrue(wait_until(lambda: self.status("two")["queue"] == 0, 5))
        self.assertEqual(self.statuses("two"), {"f": "dropped"})
        os.unlink(os.path.join(self.home, "disabled"))
        self.quiet()
        self.assertEqual(self.said(), ["The app reads this."])  # and it is not said when the voice is on again


class PauseTest(VoicesCase):
    """A pause frees the voice; Play on the paused reading takes it back."""

    def paused_with_a_ping_speaking(self):
        """Controller one is paused in its reading, and the ping that waited in two is being said."""
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Alpha replied: done. And more.", "ping")
        self.assertTrue(self.request("one", {"cmd": "pause"})["paused"])
        self.wait_said("The app reads this.", "Alpha replied: done.")

    def test_a_pause_frees_the_voice_and_what_waited_elsewhere_speaks(self):
        self.paused_with_a_ping_speaking()
        one, two = self.status("one"), self.status("two")
        self.assertEqual((one["paused"], one["voice"]), (True, None))
        self.assertEqual((two["playing"], two["voice"]), (True, "here"))
        self.assertEqual(self.holder(), "two")

    def test_play_on_the_paused_reading_takes_the_voice_from_the_controller_that_speaks(self):
        self.paused_with_a_ping_speaking()
        resumed = self.request("one", {"cmd": "resume"})
        self.assertTrue(resumed["playing"])
        # The sentence it was paused in, again; the ping gave way and is not taken up again.
        self.wait_said("The app reads this.", "Alpha replied: done.", "The app reads this.")
        two = self.status("two")
        self.assertEqual((two["playing"], two["paused"], two["queue"]), (False, False, 0))
        self.assertEqual(self.holder(), "one")
        self.quiet()
        self.assertEqual(self.said()[3:], ["It goes on."])

    def test_a_reading_paused_while_another_waits_behind_it_keeps_what_waits_there(self):
        # Paused is paused: what waits in the same controller does not start, and the voice is free for others.
        self.add("one", "a", "First of one.")
        self.wait_said("First of one.")
        self.add("one", "b", "Second of one.")
        self.request("one", {"cmd": "pause"})
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.wait_said("First of one.", "Alpha replied: done.")
        self.assertEqual(self.status("one")["queue"], 1)
        self.quiet(["two"])
        self.assertEqual(self.said(), ["First of one.", "Alpha replied: done."])
        self.request("one", {"cmd": "resume"})
        self.quiet()
        self.assertEqual(self.said()[2:], ["First of one.", "Second of one."])

    def test_two_controllers_that_resume_at_once_end_with_one_voice(self):
        self.add("one", "a", "Reading of one. More of one.")
        self.wait_said("Reading of one.")
        self.request("one", {"cmd": "pause"})
        self.add("two", "b", "Reading of two. More of two.")
        self.wait_said("Reading of one.", "Reading of two.")
        self.request("two", {"cmd": "pause"})
        self.assertEqual(self.sounding(), [])
        go = threading.Barrier(2)

        def resume(session):
            go.wait(timeout=10)
            self.request(session, {"cmd": "resume"}, timeout=20)

        threads = [threading.Thread(target=resume, args=(session,)) for session in self.SESSIONS]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        # The later of the two took the voice from the other one, whose reading gave way: one voice.
        self.assertTrue(wait_until(lambda: len(self.sounding()) == 1, 5), self.sounding())
        time.sleep(0.4)
        winner = self.sounding()
        self.assertEqual(len(winner), 1)
        self.assertEqual(self.holder(), winner[0])
        loser = self.status("two" if winner[0] == "one" else "one")
        self.assertEqual((loser["playing"], loser["voice"]), (False, None))
        self.assertIn(self.said()[2:], (["Reading of one."], ["Reading of two."],
                                        ["Reading of one.", "Reading of two."], ["Reading of two.", "Reading of one."]))


class PausedLastTest(VoicesCase):
    """With nothing sounding, the keys act on the reading that was paused last, in whichever controller it is."""

    def key_session(self):
        return self.python("from voice_companion import sounding", "print(sounding.key_session())").stdout.strip()

    def sentence(self):
        return self.python("from voice_companion import sounding", "print(sounding.now()['sentence'])").stdout.strip()

    def test_play_reaches_a_reading_that_was_paused_before_another_session_spoke(self):
        # One is paused, and the ping that waited in two is said meanwhile: two is the last session from then on.
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.request("one", {"cmd": "pause"})
        self.wait_said("The app reads this.", "Alpha replied: done.")
        self.assertEqual(self.key_session(), "two")  # what sounds is what a key acts on
        self.quiet(["two"])
        self.assertEqual(self.key_session(), "one")  # the paused reading, not the session that spoke last
        self.assertEqual(self.sentence(), "Paused: a reply.")
        self.assertEqual(self.vc("play").stdout.strip(), "Playing.")
        self.wait_said("The app reads this.", "Alpha replied: done.", "The app reads this.")
        self.assertEqual(self.status("one")["voice"], "here")

    def test_a_reply_that_came_behind_the_paused_reading_is_reached_with_it(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.request("one", {"cmd": "pause"})
        self.quiet(["two"])
        self.add("one", "f", "A later reply of one.")  # it waits behind the paused reading
        self.assertEqual(self.vc("play").stdout.strip(), "Playing.")
        self.quiet()
        self.assertEqual(self.said()[2:], ["The app reads this.", "A later reply of one."])

    def test_of_two_paused_readings_the_keys_act_on_the_one_paused_last(self):
        self.add("one", "a", "Reading of one. More of one.")
        self.wait_said("Reading of one.")
        self.request("one", {"cmd": "pause"})
        self.add("two", "b", "Reading of two. More of two.")
        self.wait_said("Reading of one.", "Reading of two.")
        self.request("two", {"cmd": "pause"})
        self.assertEqual(self.key_session(), "two")
        self.request("two", {"cmd": "interrupt"})  # the listener ends that one
        self.assertEqual(self.key_session(), "one")

    def test_a_pinned_session_gets_the_keys_only_when_no_reading_is_paused(self):
        self.python("from voice_companion import state", "state.set_keys_pin('two')")
        self.add("one", "a", "Reading of one. More of one.")
        self.wait_said("Reading of one.")
        self.request("one", {"cmd": "pause"})
        self.assertEqual(self.key_session(), "one")
        self.request("one", {"cmd": "interrupt"})
        self.assertEqual(self.key_session(), "two")


class ListenerTest(VoicesCase):
    """What the listener does takes the voice from another controller; what comes by itself never does."""

    def test_the_switch_that_is_on_already_takes_no_voice(self):
        # `vc on` goes to the session with the voice. Nothing was switched, so what waits there came by itself.
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        self.add("two", "f", "A reply that waits.")
        self.request("two", {"cmd": "on"})
        time.sleep(0.4)
        self.assertEqual(self.sounding(), ["one"])
        self.assertEqual(self.statuses("one"), {"r": "playing"})
        self.assertEqual(self.status("two")["queue"], 1)

    def test_a_key_that_starts_speech_takes_the_voice(self):
        self.add("one", "old", "An old reply.")
        self.quiet()
        self.add("two", "r", "The app reads this. It goes on.")
        self.wait_said("An old reply.", "The app reads this.")
        self.request("one", {"cmd": "previous", "at": time.time()})  # the listener goes back to the reply
        self.wait_said("An old reply.", "The app reads this.", "An old reply.")
        self.assertEqual(self.sounding(), ["one"])
        self.assertEqual(self.statuses("two"), {"r": "interrupted"})

    def test_a_reading_sent_with_take_takes_the_voice_and_one_without_waits(self):
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        waits = self.add("two", "a", "A text that waits.")
        self.assertEqual(waits.get("voice"), "elsewhere")
        time.sleep(0.3)
        self.assertEqual(self.sounding(), ["one"])
        taken = self.add("two", "b", "A text asked for now.", take=True)
        self.assertNotIn("voice", taken)
        # It took the voice, and it goes first: what only waited for the voice there is said after it.
        self.wait_said("The app reads this.", "A text asked for now.")
        self.assertEqual(self.sounding(), ["two"])
        self.assertEqual(self.statuses("one"), {"r": "interrupted"})
        self.quiet()
        self.assertEqual(self.said(), ["The app reads this.", "A text asked for now.", "A text that waits."])

    def test_next_with_nothing_newer_says_where_things_stand_over_no_other_voice(self):
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        answer = self.request("two", {"cmd": "next", "at": time.time()})
        self.assertEqual(answer.get("standing"), "Nothing is running.")
        self.wait_said("The app reads this.", "Nothing is running.")
        self.assertEqual(self.sounding(), ["two"])

    def test_on_said_while_the_line_of_the_switch_is_still_heard_leaves_the_voice_on(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        self.request("one", {"cmd": "off"})
        self.wait_said("The app reads this.", "VC off.")
        self.request("one", {"cmd": "on"})  # the listener's last word, before the line has ended
        self.let_go()
        self.wait_said("The app reads this.", "VC off.", "VC on.")
        time.sleep(0.5)
        self.assertFalse(os.path.exists(os.path.join(self.home, "disabled")))

    def test_the_switch_is_heard_once_and_ends_every_reading(self):
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        done = subprocess.run([sys.executable, CLI, "off"], env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "Voice Companion is off."), done.stderr)
        self.wait_said("The app reads this.", "VC off.")
        self.let_go()
        self.assertTrue(wait_until(lambda: os.path.exists(os.path.join(self.home, "disabled")), 10))
        time.sleep(0.5)
        self.assertEqual(self.said(), ["The app reads this.", "VC off."])  # once, and the ping is gone
        self.assertEqual([self.status(session)["queue"] for session in self.SESSIONS], [0, 0])


class BeatTest(VoicesCase):
    """What waited starts a beat after the voice is free, and what the listener does in that beat lets nothing in."""

    EXTRA_ENV = {"VC_VOICE_BEAT": "1.0"}  # long enough to act in

    def test_what_waited_starts_a_beat_after_the_voice_is_free(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.request("one", {"cmd": "interrupt"})
        freed = time.time()
        time.sleep(0.5)
        self.assertEqual(self.said(), ["The app reads this."])  # the beat between two voices
        self.assertEqual(self.status("two")["voice"], "elsewhere")  # it still waits
        self.wait_said("The app reads this.", "Alpha replied: done.")
        self.assertGreaterEqual(time.time() - freed, 0.9)

    def test_a_pause_that_is_taken_back_at_once_lets_nothing_in(self):
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.request("one", {"cmd": "pause"})
        self.request("one", {"cmd": "resume"})
        self.wait_said("The app reads this.", "The app reads this.")
        time.sleep(1.5)
        self.assertEqual(self.said(), ["The app reads this.", "The app reads this."])
        self.assertEqual(self.status("two")["queue"], 1)

    def test_what_did_not_have_to_wait_starts_at_once(self):
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.wait_said("Alpha replied: done.", timeout=0.8)

    def test_what_comes_after_a_wait_that_was_dropped_has_not_waited(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.assertEqual(self.request("two", {"cmd": "interrupt"})["queue"], 0)  # what waited is dropped
        self.quiet()
        time.sleep(0.3)  # the voice is free
        answer = self.add("two", "h", "Beta replied: done.", "ping")
        self.assertNotIn("voice", answer)
        self.wait_said("The app reads this.", "Beta replied: done.", timeout=0.8)


class TakeOverTest(VoicesCase):
    """Whoever stops what is being read to read something else leaves what only waits for the voice."""

    def test_a_text_asked_for_now_ends_the_reading_and_what_waited_elsewhere_is_said_after_it(self):
        self.python("from voice_companion import ownership", "ownership.is_owner('two', '/work/alpha')")
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Beta replied: done.", "ping")  # it waits in the session with the voice
        now = self.vc("say", "--now", "A text for now.")  # read where the replies are read, at once
        self.assertEqual(now.returncode, 0, now.stdout)
        self.wait_said("The app reads this.", "A text for now.")
        self.assertEqual(self.statuses("one"), {"r": "interrupted"})
        self.quiet()
        # The ping was never being read, so the stop did not drop it: it is said in its turn.
        self.assertEqual(self.said(), ["The app reads this.", "A text for now.", "Beta replied: done."])

    def test_a_stop_for_something_else_leaves_a_controller_that_only_waits_and_ends_one_that_reads_or_is_paused(self):
        stop = {"cmd": "interrupt", "unless_waiting": True}  # what say.stop sends
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.assertEqual(self.request("two", stop)["queue"], 1)  # nothing of it was being read
        self.assertIsNone(self.request("one", stop)["current"])  # this one was reading
        self.wait_said("The app reads this.", "Alpha replied: done.")
        self.request("two", {"cmd": "pause"})
        self.add("two", "f", "A reply behind it.")
        status = self.request("two", stop)  # paused, with a reply behind it: ended, as a stop always did
        self.assertEqual((status["paused"], status["queue"]), (False, 0))
        self.assertEqual(self.request("two", {"cmd": "interrupt"})["queue"], 0)


class TakingTest(VoicesCase):
    """While the listener's own action is taking the voice, nothing that comes by itself starts."""

    SESSIONS = ("one", "two", "three")

    def mark(self, call):
        self.python("from voice_companion import sounding", "sounding.%s()" % call)

    def test_what_waited_does_not_start_in_the_gap_of_a_take_and_is_said_after_it(self):
        # What `vc say --now` and a `read` of the bridge do when the controller they read in is slow to come:
        # the reading that sounds is ended first, and the text is handed over a while later.
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        self.add("two", "f", "A reply that waits. Its second sentence.")
        self.mark("take_begins")
        self.request("one", {"cmd": "interrupt", "unless_waiting": True})  # what say.stop sends
        time.sleep(0.8)  # three beats with the voice free
        self.assertEqual(self.said(), ["The app reads this."])  # and what waited did not start
        self.add("three", "t", "Selected text.", take=True)
        self.mark("take_ends")
        self.wait_said("The app reads this.", "Selected text.")
        self.quiet()
        self.assertEqual(self.said(), ["The app reads this.", "Selected text.", "A reply that waits.",
                                       "Its second sentence."])
        self.assertEqual(self.statuses("two"), {"f": "played"})  # it was never cut off, and never dropped

    def test_a_reply_that_comes_in_the_gap_waits_as_well(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        self.mark("take_begins")
        self.request("one", {"cmd": "interrupt"})
        answer = self.add("two", "f", "A reply that just came.")  # the voice is free, and it is not its turn
        self.assertEqual(answer.get("voice"), "elsewhere")
        time.sleep(0.5)
        self.assertEqual(self.said(), ["The app reads this."])
        self.mark("take_ends")
        self.wait_said("The app reads this.", "A reply that just came.")


class TakeForgottenTest(VoicesCase):
    EXTRA_ENV = {"VC_TAKE_SECONDS": "1.0"}

    def test_a_take_that_never_comes_is_forgotten(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        self.add("two", "f", "A reply that waits.")
        self.python("from voice_companion import sounding", "sounding.take_begins()")
        began = time.time()
        self.request("one", {"cmd": "interrupt", "unless_waiting": True})
        self.wait_said("The app reads this.", "A reply that waits.")  # whoever was to take the voice is gone
        self.assertGreaterEqual(time.time() - began, 0.9)


class EndSoundTest(VoicesCase):
    """The sound of an end is played with the voice: never over a reading of another controller."""

    EXTRA_ENV = {"VC_SOUND": "/usr/bin/true"}  # a stand-in for the player of the short sounds

    def test_it_is_not_played_over_the_voice_of_another_controller(self):
        self.add("one", "b1", "Batch one.", reads_on=True)
        self.wait_said("Batch one.")
        self.add("two", "g", "Alpha replied: done. And more.", "ping")
        self.let_go()
        self.assertTrue(wait_until(lambda: not self.status("one")["playing"], 5))
        os.unlink(os.path.join(self.dir, "open"))
        self.wait_said("Batch one.", "Alpha replied: done.")  # the moment the voice was kept for has passed
        self.assertEqual(self.request("one", {"cmd": "cue", "name": "end"}), {"ok": True, "played": False})
        self.assertEqual(self.sounding(), ["two"])

    def test_it_takes_a_voice_that_is_free_and_keeps_it_while_it_sounds(self):
        self.add("one", "f", "A reply.")
        self.quiet()
        self.assertIsNone(self.status("one")["voice"])
        self.assertEqual(self.request("one", {"cmd": "cue", "name": "end"}), {"ok": True, "played": True})
        self.assertEqual(self.status("one")["voice"], "here")  # what waits elsewhere is said after the sound
        self.assertTrue(wait_until(lambda: self.status("one")["voice"] is None, 5))

    def test_it_is_not_played_while_the_listener_is_taking_the_voice(self):
        self.add("one", "f", "A reply.")
        self.quiet()
        self.python("from voice_companion import sounding", "sounding.take_begins()")
        self.assertEqual(self.request("one", {"cmd": "cue", "name": "end"}), {"ok": True, "played": False})


class GhostTest(VoicesCase):
    EXTRA_ENV = {"VC_VOICE_BEAT": "1.0"}  # long enough to write the record before what waits looks again

    def test_what_waits_starts_though_the_record_names_a_holder_whose_number_another_process_has(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        os.kill(self.procs["one"].pid, signal.SIGKILL)
        self.procs["one"].wait(timeout=5)
        self.stop_voices()
        # The record it left names its process number. This test's own number stands for a process that got it.
        with open(os.path.join(self.home, "voice.lock"), "w", encoding="utf-8") as handle:
            json.dump({"session": "one", "pid": os.getpid(), "since": time.time()}, handle)
        self.assertEqual(self.holder(), "one")
        self.wait_said("The app reads this.", "Alpha replied: done.")
        self.assertEqual(self.status("two")["voice"], "here")


class DiesTest(VoicesCase):
    def test_a_controller_that_dies_frees_the_voice(self):
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.assertEqual(self.holder(), "one")
        os.kill(self.procs["one"].pid, signal.SIGKILL)  # no goodbye: the kernel frees its lock
        self.procs["one"].wait(timeout=5)
        self.stop_voices()  # the stand-in it had started lasts on by itself; a real voice ends with its sentence
        self.wait_said("The app reads this.", "Alpha replied: done.")
        self.assertEqual(self.holder(), "two")
        self.quiet()
        self.assertIsNone(self.holder())


class ReadsOnTest(VoicesCase):
    """A reading that reads on keeps the voice for a moment after its last sentence: its next batch may be on its way."""

    EXTRA_ENV = {"VC_VOICE_KEEP": "3"}  # long enough to tell it from the beat between two voices on a busy machine

    def test_the_voice_is_kept_for_a_moment_and_a_batch_that_comes_in_it_goes_first(self):
        self.add("one", "b1", "Batch one.", reads_on=True)
        self.wait_said("Batch one.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.let_go()
        self.assertTrue(wait_until(lambda: not self.status("one")["playing"], 5))
        self.assertEqual(self.status("one")["voice"], "here")  # nothing sounds there, and it still has the voice
        self.add("one", "b2", "Batch two.", continues="b1", reads_on=True)  # a moment late, as an append may be
        self.assertTrue(wait_until(lambda: len(self.said()) == 3, 10), self.said())
        self.assertEqual(self.said(), ["Batch one.", "Batch two.", "Alpha replied: done."])

    def test_the_voice_is_let_go_when_the_moment_has_passed(self):
        self.add("one", "b1", "Batch one.", reads_on=True)
        self.wait_said("Batch one.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.let_go()
        self.assertTrue(wait_until(lambda: not self.status("one")["playing"], 5))
        ended = time.time()
        self.wait_said("Batch one.", "Alpha replied: done.")
        self.assertGreaterEqual(time.time() - ended, 2.5)

    def test_a_reading_that_does_not_read_on_keeps_nothing_and_a_stop_keeps_nothing(self):
        self.add("one", "f", "A reply.")
        self.wait_said("A reply.")
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.let_go()
        self.wait_said("A reply.", "Alpha replied: done.", timeout=2.0)
        os.unlink(os.path.join(self.dir, "open"))
        self.quiet()
        self.add("one", "b1", "Batch one. More of it.", reads_on=True)
        self.wait_said("A reply.", "Alpha replied: done.", "Batch one.")
        self.add("two", "g2", "Beta replied: done.", "ping")
        self.request("one", {"cmd": "interrupt"})  # the listener's Stop: the reading did not end by itself
        self.wait_said("A reply.", "Alpha replied: done.", "Batch one.", "Beta replied: done.", timeout=2.0)


class CommandTest(VoicesCase):
    """The `vc` command under the rule: a key typed as a command acts on what sounds, and `vc say` waits or takes."""

    def test_pause_and_stop_act_on_the_reading_that_sounds_whichever_session_it_is_in(self):
        self.python("from voice_companion import ownership", "ownership.is_owner('one', '/work/alpha')")
        self.add("two", "r", "The app reads this. It goes on.")  # not the session with the voice
        self.wait_said("The app reads this.")
        self.assertEqual(self.vc("pause").stdout.strip(), "Paused.")
        self.assertTrue(self.status("two")["paused"])
        self.request("two", {"cmd": "resume"})
        self.wait_said("The app reads this.", "The app reads this.")
        self.assertEqual(self.vc("stop").stdout.strip(), "Stopped. What comes next will play.")
        self.assertEqual(self.statuses("two"), {"r": "interrupted"})

    def test_vc_say_waits_for_the_voice_and_says_so_and_with_now_it_takes_it(self):
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        waits = self.vc("say", "A text for later.")  # nobody has the voice: it is read in a session of its own
        self.assertEqual(waits.returncode, 0, waits.stdout)
        self.assertIn("Waiting for the voice: another reading has it.", waits.stdout)
        time.sleep(0.3)
        self.assertEqual(self.said(), ["The app reads this."])
        now = self.vc("say", "--now", "A text for now.")
        self.assertIn("Reading 15 characters", now.stdout)
        self.wait_said("The app reads this.", "A text for now.")  # at once, before the text that waited
        self.assertEqual(self.statuses("one"), {"r": "interrupted"})
        self.assertEqual(self.holder(), "vc-say")
        self.quiet(["one", "two", "vc-say"])
        self.assertEqual(self.said(), ["The app reads this.", "A text for now.", "A text for later."])

    def test_vc_test_says_that_its_sentence_waits(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        done = self.vc("test", "The test sentence.")
        self.assertEqual((done.returncode, done.stdout.strip()), (
            0, "Another reading has the voice. The test sentence is said when that reading ends or is paused."))
        self.let_go()
        self.wait_said("The app reads this.", "The test sentence.")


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


class BridgeReadOnTest(BridgeVoiceCase):
    """The app reads in a session of its own: what comes for the session with the voice waits for the whole reading."""

    SLEEP = "0.4"

    def test_a_ping_waits_through_the_batches_of_a_reading_and_is_said_after_the_last(self):
        self.session_with_a_reply_read()
        front = self.start()
        front.send(read_batch(1, 0, 1, session="vc-say"))
        front.expect(spoke(0))
        answer = self.other_reading("g", "Alpha replied: done.", kind="ping", session="s-one")
        self.assertEqual((answer["added"], answer.get("voice")), (True, "elsewhere"))
        front.send(append(2, 2, 3))  # as the voice nears the end of the first batch
        front.expect(spoke(1), spoke(2), spoke(3), FINISHED)
        self.wait_spoken("Alpha replied: done.")
        self.assertEqual(self.spoken(), ["A first reply."] + TEXTS[:4] + ["Alpha replied: done."])


class BridgeLateAppendTest(BridgeVoiceCase):
    SLEEP = "0"  # a voice that has said a sentence before the bridge has told of it

    def setUp(self):
        super().setUp()
        self.env["VC_VOICE_KEEP"] = "2"

    def test_a_batch_that_comes_a_moment_after_the_last_sentence_still_goes_before_what_waits_elsewhere(self):
        self.session_with_a_reply_read()
        front = self.start()
        front.send(read_batch(1, 0, session="vc-say"))
        front.expect(spoke(0))  # said already: the voice is kept for the moment in which a batch may still come
        answer = self.other_reading("g", "Alpha replied: done.", kind="ping", session="s-one")
        self.assertEqual(answer.get("voice"), "elsewhere")
        front.send(append(2, 1))
        front.expect(spoke(1), FINISHED)
        self.wait_spoken("Alpha replied: done.")
        self.assertEqual(self.spoken(), ["A first reply.", TEXTS[0], TEXTS[1], "Alpha replied: done."])


class BridgeNextReadTest(BridgeVoiceCase):
    SLEEP = "0.5"

    def test_a_new_read_lets_nothing_in_before_it_and_what_waited_is_said_after_it(self):
        # The listener reads another selection while a ping waits for the first one to end. The bridge ends
        # its reading and starts the next: the ping neither slips in between nor is dropped with the stop.
        self.session_with_a_reply_read()
        front = self.start()
        front.send(read_batch(1, 0, 1, session="vc-say"))
        front.expect(spoke(0))
        self.wait_spoken(TEXTS[0])  # the stand-in writes its sentence a moment after it starts
        answer = self.other_reading("g", "Alpha replied: done.", kind="ping", session="s-one")
        self.assertEqual(answer.get("voice"), "elsewhere")
        front.send(read_batch(2, 2, session="vc-say"))
        front.expect(stopped("replaced"), spoke(2), FINISHED)
        self.wait_spoken("Alpha replied: done.")
        self.assertEqual(self.spoken(), ["A first reply.", TEXTS[0], TEXTS[2], "Alpha replied: done."])


class BridgeStopTest(BridgeVoiceCase):
    SLEEP = "1.0"

    def test_a_reading_the_listener_stopped_was_interrupted_though_what_waited_speaks_next(self):
        self.session_with_a_reply_read()
        front = self.start()
        front.send(read_batch(1, 0, 1, session="vc-say"))
        front.expect(spoke(0))
        answer = self.other_reading("g", "Alpha replied: done.", kind="ping", session="s-one")
        self.assertEqual(answer.get("voice"), "elsewhere")
        self.control({"cmd": "interrupt"}, "vc-say")  # a key: the listener's Stop
        front.expect(stopped("interrupted"))  # nothing took its place: the ping had only waited
        self.wait_spoken("Alpha replied: done.")


class BridgeTakeTest(BridgeVoiceCase):
    SLEEP = "30"  # a sentence lasts until something ends it

    def test_a_read_takes_the_voice_from_whichever_controller_has_it(self):
        # Neither the session with the voice nor `vc say`'s own: nothing but the rule finds this controller.
        self.first_reading_of_another_front_end("s-two", "busy", "Somebody else is speaking.")
        front = self.start()
        front.send(read_batch(1, 0, session="vc-say"))
        front.expect(spoke(0))
        self.assertEqual(self.statuses("s-two")["busy"], "interrupted")

    def test_its_reading_is_replaced_when_a_reading_in_another_controller_takes_the_voice(self):
        front = self.start()
        front.send(read_batch(1, 0, 1, session="vc-say"))
        front.expect(spoke(0))
        done = subprocess.run(support.python(
            "from voice_companion import client",
            "client.enqueue('s-two', 'Someone else speaks now.', 'x', %r, 204, take=True)" % support.VOICE),
            env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        front.expect(stopped("replaced"))
        self.wait_spoken("Someone else speaks now.")


class LockTest(unittest.TestCase):
    """The lock itself, in a folder of the test's own: nothing here reads a folder of Voice Companion."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "home", "voice.lock")
        patch = mock.patch.object(sounding, "LOCK", self.path)
        patch.start()
        self.addCleanup(patch.stop)
        self.voices = []

    def voice(self, session):
        found = sounding.OneVoice(session)
        self.voices.append(found)
        self.addCleanup(found.close)
        return found

    def test_one_takes_it_and_the_other_gets_it_when_it_is_let_go(self):
        one, two = self.voice("one"), self.voice("two")
        self.assertIsNone(sounding.holder())
        self.assertTrue(one.take())
        self.assertTrue(one.take())  # it has it already
        self.assertFalse(two.take())
        self.assertEqual((one.mine, two.mine, sounding.holder()), (True, False, "one"))
        one.free()
        self.assertIsNone(sounding.holder())
        self.assertTrue(two.take())
        self.assertEqual((one.mine, two.mine, sounding.holder()), (False, True, "two"))
        two.free()
        two.free()  # letting go twice is no matter

    def test_the_file_says_who_has_the_voice_and_nothing_of_what_is_read(self):
        one = self.voice("a session/with a name")
        one.take()
        with open(self.path, encoding="utf-8") as handle:
            record = json.load(handle)
        self.assertEqual(sorted(record), ["asked", "pid", "session", "since"])
        self.assertEqual((record["session"], record["pid"]), ("a_session_with_a_name", os.getpid()))
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        one.free()
        self.assertEqual(os.path.getsize(self.path), 0)

    def test_a_controller_that_died_left_its_name_and_the_voice_is_free(self):
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait(timeout=30)
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"session": "dead", "pid": gone.pid, "since": time.time()}, handle)
        self.assertIsNone(sounding.holder())  # its process is gone
        one = self.voice("one")
        self.assertTrue(one.take())  # and the kernel freed its lock
        self.assertEqual(sounding.holder(), "one")

    def test_a_record_that_nobody_stands_behind_is_taken_out(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w", encoding="utf-8") as handle:  # a number that another process has now: this one
            json.dump({"session": "ghost", "pid": os.getpid(), "since": time.time()}, handle)
        self.assertEqual(sounding.holder(), "ghost")
        one = self.voice("one")
        self.assertTrue(one.clear_stale())
        self.assertIsNone(sounding.holder())
        self.assertFalse(one.mine)  # it only looked
        self.assertFalse(one.clear_stale())  # nothing is left to take out
        self.assertTrue(one.take())

    def test_the_record_of_a_controller_that_has_the_voice_is_left(self):
        one, two = self.voice("one"), self.voice("two")
        self.assertTrue(one.take())
        self.assertFalse(two.clear_stale())
        self.assertFalse(one.clear_stale())
        self.assertEqual(sounding.holder(), "one")

    def test_the_record_says_whether_the_listener_took_the_voice(self):
        one = self.voice("one")
        one.take()
        self.assertFalse(sounding.took("two"))  # it came by itself
        one.free()
        one.take(asked=True)
        self.assertTrue(sounding.took("two"))
        self.assertFalse(sounding.took("one"))  # its own
        one.free()
        self.assertFalse(sounding.took("two"))

    def test_a_take_is_under_way_until_it_is_said_to_be_over_or_is_forgotten(self):
        with mock.patch.object(sounding, "TAKING", os.path.join(self.tmp.name, "home", "voice.taking")):
            self.assertFalse(sounding.take_under_way())
            sounding.take_begins()
            self.assertTrue(sounding.take_under_way())
            sounding.take_ends()
            self.assertFalse(sounding.take_under_way())
            sounding.take_ends()  # saying it twice is no matter
            sounding.take_begins()
            long_ago = time.time() - sounding.TAKE_SECONDS - 1
            os.utime(sounding.TAKING, (long_ago, long_ago))
            self.assertFalse(sounding.take_under_way())  # whoever said so is gone

    def test_a_process_that_ends_frees_the_voice_it_had(self):
        code = ("import sys, time; sys.path.insert(0, %r)\n"
                "from voice_companion import sounding\n"
                "sounding.LOCK = %r\n"
                "voice = sounding.OneVoice('child')\n"
                "print(voice.take(), flush=True)\n"
                "time.sleep(60)\n" % (ROOT, self.path))
        child = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(child.stdout.readline().strip(), "True")
            one = self.voice("one")
            self.assertFalse(one.take())
            self.assertEqual(sounding.holder(), "child")
            child.kill()
            child.wait(timeout=10)
            self.assertTrue(wait_until(one.take, 5))
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=10)
            child.stdout.close()

    def test_a_lock_file_that_was_removed_is_opened_again(self):
        one, two = self.voice("one"), self.voice("two")
        self.assertTrue(one.take())
        one.free()
        os.unlink(self.path)  # the state folder was cleared
        self.assertTrue(two.take())
        self.assertFalse(one.take())  # the same file again, and not the one that is gone
        self.assertEqual(sounding.holder(), "two")

    def test_where_no_lock_can_be_had_nothing_waits(self):
        blocked = os.path.join(self.tmp.name, "a-file")
        with open(blocked, "w", encoding="utf-8"):
            pass
        with mock.patch.object(sounding, "LOCK", os.path.join(blocked, "voice.lock")), \
                mock.patch.object(sounding.state, "log") as log:
            one, two = self.voice("one"), self.voice("two")
            self.assertTrue(one.take())
            self.assertTrue(two.take())  # as before there was a rule: a voice is better than none
            self.assertEqual((one.mine, two.mine), (False, False))
            one.take()
            self.assertEqual(log.call_count, 2)  # said once by each, and not at every sentence
            one.free()


class SayNowTest(unittest.TestCase):
    """`vc say --now` says that it takes the voice before it ends anything, and that the take has come once
    its text is handed over."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.seen = []
        self.answer = {"ok": True, "added": True}
        for target, name, value in (
                (sounding, "TAKING", os.path.join(self.tmp.name, "home", "voice.taking")),
                (say, "stop", lambda *a, **k: self.seen.append(("stop", sounding.take_under_way()))),
                (say, "target_session", lambda: "vc-say"),
                (say.state, "is_disabled", lambda: False),
                (say.state, "load_config", state.default_config),
                (say.client, "enqueue", self.enqueue),
                (say.client, "is_available", lambda session: True),
                (say.voices, "resolve_voice", lambda *a, **k: "Test Voice"),
                (say.voices, "label", lambda *a, **k: "Test Voice")):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def enqueue(self, *args, **kwargs):
        self.seen.append(("enqueue", sounding.take_under_way(), kwargs.get("take")))
        return self.answer

    def test_the_take_is_under_way_from_before_the_stop_until_the_text_is_handed_over(self):
        self.assertEqual(say.read_aloud("A text for now.", now=True)[0], True)
        self.assertEqual(self.seen, [("stop", True), ("enqueue", True, True)])
        self.assertFalse(sounding.take_under_way())

    def test_a_text_that_waits_its_turn_takes_nothing(self):
        self.assertEqual(say.read_aloud("A text for later.")[0], True)
        self.assertEqual(self.seen, [("enqueue", False, False)])

    def test_a_controller_that_is_slow_to_answer_may_still_take_the_voice(self):
        self.answer = {"ok": False, "unanswered": True}
        self.assertEqual(say.read_aloud("A text for now.", now=True)[0], True)
        self.assertTrue(sounding.take_under_way())  # the mark runs out by itself


if __name__ == "__main__":
    unittest.main()
