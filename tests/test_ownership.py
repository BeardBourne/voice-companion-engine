#!/usr/bin/env python3
"""Which session owns the voice, and how it changes hands."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from voices_support import VoicesCase, wait_until  # noqa: E402
import support  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: nothing but the code it hands to a new
# Python, whose imports count.
REACHES = []

PRELUDE = (
    "import json, sys, time\n"
    "sys.path.insert(0, %r)\n"
    "from voice_companion import ownership\n" % ROOT
)


def run(tmp, code, **extra):
    """Run a few lines against a private state folder and return what they print as JSON."""
    env = dict(os.environ)
    env["VC_HOME"] = os.path.join(tmp, "home")
    env.pop("VC_OWNER_IDLE_HOURS", None)
    env.update(extra)
    result = subprocess.run([sys.executable, "-c", PRELUDE + code], capture_output=True,
                            text=True, env=env, timeout=15)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


class OwnershipTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_first_session_owns_the_voice(self):
        out = run(self.dir, "print(json.dumps([ownership.is_owner('a'), ownership.is_owner('b'), ownership.owner()]))")
        self.assertEqual(out, [True, False, "a"])

    def test_asking_without_claiming(self):
        out = run(self.dir, "print(json.dumps([ownership.is_owner('a', claim=False), ownership.owner()]))")
        self.assertEqual(out, [False, None])

    def test_next_session_takes_over_after_the_owner_ends(self):
        out = run(self.dir, (
            "ownership.is_owner('a')\n"
            "released = ownership.release('a', 'other')\n"
            "print(json.dumps([released, ownership.owner(), ownership.is_owner('b'), ownership.owner()]))"
        ))
        self.assertEqual(out, [True, None, True, "b"])

    def test_only_the_owner_can_release(self):
        out = run(self.dir, "ownership.is_owner('a')\nprint(json.dumps([ownership.release('b'), ownership.owner()]))")
        self.assertEqual(out, [False, "a"])

    def test_clear_hands_over_to_the_session_that_continues(self):
        out = run(self.dir, (
            "ownership.is_owner('a', '/work/app')\n"
            "ownership.release('a', 'clear', '/work/app')\n"
            # Another window in another folder, another window in this folder,
            # a cleared session elsewhere: none of them is the one that continues.
            "ownership.touch('far', '/work/other', source='clear')\n"
            "ownership.touch('new', '/work/app', source='clear')\n"
            "print(json.dumps([ownership.is_owner('b', '/work/other'), ownership.is_owner('c', '/work/app'),\n"
            "                  ownership.is_owner('far', '/work/other'), ownership.is_owner('new', '/work/app'),\n"
            "                  ownership.owner()]))"
        ))
        self.assertEqual(out, [False, False, False, True, "new"])

    def test_a_hand_over_nobody_takes_ends_by_itself(self):
        code = (
            "ownership.HANDOFF_SECONDS = 0.2\n"
            "ownership.is_owner('a', '/work/app')\n"
            "ownership.release('a', 'clear', '/work/app')\n"
            "first = ownership.is_owner('c', '/work/app')\n"
            "time.sleep(0.4)\n"
            "print(json.dumps([first, ownership.is_owner('c', '/work/app')]))"
        )
        self.assertEqual(run(self.dir, code), [False, True])

    def test_a_restart_of_the_mac_frees_the_voice(self):
        code = (
            "from voice_companion import state\n"
            "ownership.is_owner('a')\n"
            "record = state.read_json(ownership.OWNER)\n"
            "stamped = 'boot' in record\n"
            "before = ownership.is_owner('b')\n"
            # As if the voice had been claimed before the Mac last started.
            "state.write_json(ownership.OWNER, dict(record, boot=record['boot'] - 86400))\n"
            "print(json.dumps([stamped, before, ownership.owner(), ownership.is_owner('b'), ownership.owner()]))"
        )
        self.assertEqual(run(self.dir, code), [True, False, None, True, "b"])

    def test_the_owner_keeps_the_voice_when_it_is_back_after_a_restart(self):
        code = (
            "from voice_companion import state\n"
            "ownership.is_owner('a')\n"
            "record = state.read_json(ownership.OWNER)\n"
            "state.write_json(ownership.OWNER, dict(record, boot=record['boot'] - 86400))\n"
            "print(json.dumps([ownership.is_owner('a'), ownership.is_owner('b'), ownership.owner()]))"
        )
        self.assertEqual(run(self.dir, code), [True, False, "a"])

    def test_move_changes_the_owner(self):
        out = run(self.dir, (
            "ownership.is_owner('a')\n"
            "previous = ownership.move('b')\n"
            "print(json.dumps([previous, ownership.owner(), ownership.is_owner('a'), ownership.is_owner('b')]))"
        ))
        self.assertEqual(out, ["a", "b", False, True])

    def test_silent_owner_expires(self):
        code = (
            "ownership.touch('a')\n"
            "ownership.is_owner('a')\n"
            "time.sleep(0.6)\n"
            "print(json.dumps([ownership.is_owner('b'), ownership.owner()]))"
        )
        self.assertEqual(run(self.dir, code, VC_OWNER_IDLE_HOURS="0.0001"), [True, "b"])

    def test_owner_never_expires_when_idle_limit_is_zero(self):
        code = (
            "ownership.touch('a')\n"
            "ownership.is_owner('a')\n"
            "time.sleep(0.3)\n"
            "print(json.dumps([ownership.is_owner('b'), ownership.owner()]))"
        )
        self.assertEqual(run(self.dir, code, VC_OWNER_IDLE_HOURS="0"), [False, "a"])

    def test_the_sessions_are_listed_newest_first_with_the_owner_marked(self):
        code = (
            "ownership.touch('aaaa-1111', '/work/alpha')\n"
            "time.sleep(0.05)\n"
            "ownership.touch('bbbb-2222', '/work/beta')\n"
            "ownership.is_owner('aaaa-1111')\n"
            "print(json.dumps([[r['session'], r['owner'], r['cwd']] for r in ownership.sessions()]))"
        )
        self.assertEqual(run(self.dir, code), [["bbbb-2222", False, "/work/beta"], ["aaaa-1111", True, "/work/alpha"]])

    def test_a_message_moves_the_voice_and_says_who_had_it(self):
        # The front end calls `move` when the user sends a message in a session: the voice follows the user.
        code = (
            "ownership.is_owner('a')\n"
            "first = ownership.move('b')\n"
            "again = ownership.move('b')\n"
            "print(json.dumps([first, again, ownership.owner(), ownership.is_owner('a', claim=False)]))"
        )
        self.assertEqual(run(self.dir, code), ["a", "b", "b", False])


class CurrentTest(unittest.TestCase):
    """The pointer to the session the media keys act on: written by hooks and controllers at once."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_pointer_is_written_through_a_temporary_file_of_its_own(self):
        # A name shared by every writer is taken here by something else: a writer of its own never meets it.
        code = (
            "from voice_companion import state\n"
            "state.ensure_dirs()\n"
            "os.mkdir(state.CURRENT + '.tmp')\n"
            "state.set_current('alpha')\n"
            "print(json.dumps([state.current_session(), sorted(name for name in os.listdir(state.VC_HOME)"
            " if name.startswith('.vc-'))]))"
        )
        self.assertEqual(run(self.dir, "import os\n" + code), ["alpha", []])

    def test_two_writers_at_once_never_fail(self):
        # A hook that moves the voice and a controller that starts a reading write the pointer at the same moment.
        code = (
            "import os, time\n"
            "from voice_companion import state\n"
            "failed, end = 0, time.time() + 0.7\n"
            "while time.time() < end:\n"
            "    try:\n"
            "        state.set_current(sys.argv[1])\n"
            "    except OSError:\n"
            "        failed += 1\n"
            "print(json.dumps(failed))"
        )
        env = dict(os.environ, VC_HOME=os.path.join(self.dir, "home"))
        os.makedirs(env["VC_HOME"])
        writers = [subprocess.Popen([sys.executable, "-c", PRELUDE + code, name], stdout=subprocess.PIPE, text=True,
                                    env=env) for name in ("alpha", "beta")]
        failures = [json.loads(writer.communicate(timeout=20)[0]) for writer in writers]
        self.assertEqual(failures, [0, 0])
        with open(os.path.join(env["VC_HOME"], "current"), encoding="utf-8") as handle:
            self.assertIn(handle.read(), ("alpha", "beta"))


@unittest.skipIf(sys.platform == "win32",
                 "needs a POSIX shell (the voice stand-ins are /bin/sh scripts) and POSIX signals")
class ReaderKeepsTheVoiceTest(VoicesCase):
    """A reading that a reader front end starts never moves the voice. It is one-time and sounds in a session
    of its own; the owner and the keys are exactly as they were before it, during it and after it."""

    SESSIONS = ("one",)

    def owner(self):
        done = subprocess.run(support.python("from voice_companion import ownership", "print(ownership.owner())"),
                              env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return None if done.stdout.strip() in ("", "None") else done.stdout.strip()

    def key_session(self):
        done = subprocess.run(support.python("from voice_companion import sounding", "print(sounding.key_session())"),
                              env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return None if done.stdout.strip() in ("", "None") else done.stdout.strip()

    def test_owner_and_keys_are_as_they_were_pinned_or_not(self):
        self.python("from voice_companion import ownership, state",
                    "ownership.is_owner('one', '/work/alpha')",
                    "state.set_current('one')")  # as the add-on's follow does when the user writes in the session
        self.assertEqual((self.owner(), self.key_session()), ("one", "one"))
        self.start("vc-say")
        texts = ["Page one.", "Page two.", "Page three."]
        for number, pin in enumerate((None, "one", "two")):
            self.python("from voice_companion import state", "state.set_keys_pin(%r)" % pin)
            self.assertTrue(self.add("vc-say", "r%d" % number, texts[number], by="reader")["added"])
            self.wait_said(*texts[:number + 1])
            self.assertEqual(self.owner(), "one")
            self.assertEqual(self.key_session(), "vc-say")  # while it sounds, the keys reach it
            self.quiet(sessions=("vc-say",))
            self.assertEqual(self.owner(), "one")
            self.assertEqual(self.key_session(), pin or "one")  # pinned, else the session they last wrote in

    def test_a_message_in_a_session_ends_the_reader_s_reading_as_the_add_on_s_follow_does(self):
        # Known edge: follow() reads the session the keys followed, moves the voice to the session the user
        # wrote in, sets the keys there, and stops what the voice was reading in the sessions it left.
        self.python("from voice_companion import ownership, state",
                    "ownership.is_owner('one', '/work/alpha')",
                    "state.set_current('one')")
        self.start("vc-say")
        self.add("vc-say", "r", "A page read aloud. It goes on.", by="reader")
        self.wait_said("A page read aloud.")
        self.assertEqual(self.current(), "vc-say")  # where follow finds what the keys followed
        self.python("from voice_companion import client, ownership, state",
                    "current = state.current_session()",
                    "previous = ownership.move('two')",
                    "state.set_current('two')",
                    "for other in sorted({previous, current} - {'two', None}):",
                    "    if client.is_available(other):",
                    "        client.command(other, 'interrupt')")
        self.assertTrue(wait_until(lambda: not self.status("vc-say")["playing"], 5))
        self.assertEqual((self.owner(), self.key_session(), self.current()), ("two", "two", "two"))
        self.assertEqual(self.request("vc-say", {"cmd": "history"})["history"], [])  # it ended by a stop, and left
        self.let_go()
        time.sleep(0.5)
        self.assertEqual(self.said(), ["A page read aloud."])  # nothing of the page goes on

    def test_the_keys_stay_with_a_text_that_reads_on_until_it_has_left_the_list(self):
        # Between two batches of a text that reads on, nothing plays or waits for a moment. The text has
        # not ended: the next batch may be on its way, and a key pressed then is meant for the text.
        self.python("from voice_companion import ownership, state",
                    "ownership.is_owner('one', '/work/alpha')",
                    "state.set_current('one')")
        self.env["VC_VOICE_KEEP"] = "20"  # the moment the voice is kept for the next batch, long enough to look
        self.start("vc-say")
        self.assertTrue(self.add("vc-say", "b1", "A page read aloud.", by="reader", reads_on=True)["added"])
        self.wait_said("A page read aloud.")
        self.quiet(sessions=("vc-say",))  # its sentence ends: nothing plays or waits, and the voice is kept
        self.assertEqual(self.statuses("vc-say"), {"b1": "played"})
        time.sleep(0.5)  # several looks of the serving loop
        self.assertEqual((self.current(), self.key_session()), ("vc-say", "vc-say"))
        self.request("vc-say", {"cmd": "end", "readings": ["b1"]})  # its front end says that the text has ended
        self.assertTrue(wait_until(lambda: self.current() == "one", 10))
        self.assertEqual((self.owner(), self.key_session()), ("one", "one"))

    def current(self):
        done = subprocess.run(support.python("from voice_companion import state", "print(state.current_session())"),
                              env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip() or None

    def test_with_no_agent_session_the_voice_is_nobody_s_before_during_and_after(self):
        self.assertEqual((self.owner(), self.key_session()), (None, None))
        self.start("vc-say")
        self.add("vc-say", "r", "A page read aloud.", by="reader")
        self.wait_said("A page read aloud.")
        self.assertEqual((self.owner(), self.key_session()), (None, "vc-say"))
        self.quiet(sessions=("vc-say",))
        self.assertEqual((self.owner(), self.key_session()), (None, None))


if __name__ == "__main__":
    unittest.main()
