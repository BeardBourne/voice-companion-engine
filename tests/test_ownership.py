#!/usr/bin/env python3
"""Which session owns the voice, and how it changes hands."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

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


if __name__ == "__main__":
    unittest.main()
