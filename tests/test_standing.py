#!/usr/bin/env python3
"""Where the sessions stand: the records a front end keeps, and the one line Next says about them."""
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
    "import json, os, sys, time\n"
    "sys.path.insert(0, %r)\n"
    "from voice_companion import standing\n"
    "now = time.time()\n" % ROOT
)


def run(tmp, code):
    """Run a few lines against a private state folder and return what they print as JSON."""
    env = dict(os.environ, VC_HOME=os.path.join(tmp, "home"))
    result = subprocess.run([sys.executable, "-c", PRELUDE + code], capture_output=True,
                            text=True, env=env, timeout=15)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


class RecordTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_record_takes_the_fields_given_and_a_field_given_as_none_goes(self):
        out = run(self.dir, (
            "standing.update('s-1', name='Alpha', state='working', since=now, step='Reading.')\n"
            "standing.update('s-1', step=None, state='done')\n"
            "record = standing.read('s-1')\n"
            "print(json.dumps([sorted(record), record['state'], record['name'],"
            " os.path.exists(standing.path('s-1'))]))"
        ))
        self.assertEqual(out, [["at", "name", "since", "state"], "done", "Alpha", True])

    def test_a_record_goes_when_its_session_ends_and_is_in_the_status_folder(self):
        out = run(self.dir, (
            "standing.update('s-1', state='working')\n"
            "where = os.path.dirname(standing.path('s-1'))\n"
            "standing.forget('s-1')\n"
            "standing.forget('s-1')\n"  # twice is no matter
            "print(json.dumps([os.path.basename(where), standing.read('s-1'), standing.records()]))"
        ))
        self.assertEqual(out, ["status", {}, {}])

    def test_a_record_nobody_wrote_for_a_day_is_left_out_and_removed(self):
        out = run(self.dir, (
            "standing.update('old', state='working', name='Old')\n"
            "standing.update('new', state='working', name='New')\n"
            "data = standing.read('old'); data['at'] = now - 25 * 3600\n"
            "open(standing.path('old'), 'w').write(json.dumps(data))\n"
            "print(json.dumps([sorted(standing.records()), os.path.exists(standing.path('old'))]))"
        ))
        self.assertEqual(out, [["new"], False])

    def test_a_record_written_before_this_mac_started_is_left_out_and_removed(self):
        # No session outlives a restart, and none says goodbye before one: what its record said is over.
        out = run(self.dir, (
            "from voice_companion import ownership\n"
            "ownership.boot_time = lambda: now - 600\n"  # the Mac started ten minutes ago
            "standing.update('old', state='working', name='Old')\n"
            "standing.update('new', state='working', name='New')\n"
            "data = standing.read('old'); data['at'] = now - 3600\n"
            "open(standing.path('old'), 'w').write(json.dumps(data))\n"
            "print(json.dumps([sorted(standing.records()), os.path.exists(standing.path('old'))]))"
        ))
        self.assertEqual(out, [["new"], False])

    def test_a_record_that_is_not_json_is_no_matter(self):
        out = run(self.dir, (
            "standing.update('fine', state='done')\n"
            "open(os.path.join(standing.DIR, 'broken.json'), 'w').write('{nope')\n"
            "print(json.dumps(standing.line('fine')))"
        ))
        self.assertEqual(out, "Done.")


class LineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def line(self, setup, current="me"):
        """The line after `setup`, each time in a state folder of its own."""
        folder = tempfile.mkdtemp(dir=self.dir)
        return run(folder, setup + "print(json.dumps(standing.line(%r, now)))" % current)

    def test_the_current_session_working_for_how_long_and_its_last_step(self):
        said = self.line("standing.update('me', state='working', since=now - 185, step='Running the tests.')\n")
        self.assertEqual(said, "Working for about three minutes. Last step: Running the tests.")
        said = self.line("standing.update('me', state='working', since=now - 20, step=None)\n")
        self.assertEqual(said, "Working for less than a minute.")

    def test_the_current_session_waiting_says_what_waits(self):
        said = self.line("standing.update('me', state='waiting', waits='Approval needed: run the tests.')\n")
        self.assertEqual(said, "Waiting for you. Approval needed: run the tests.")

    def test_the_current_session_done(self):
        self.assertEqual(self.line("standing.update('me', state='done')\n"), "Done.")

    def test_with_nothing_to_say_of_anybody_nothing_is_running(self):
        self.assertEqual(self.line(""), "Nothing is running.")
        self.assertEqual(self.line("standing.update('me', name='Me')\n"), "Nothing is running.")  # nothing happened yet
        self.assertEqual(self.line("standing.update('other', state='done', name='Other')\n"), "Nothing is running.")

    def test_the_others_how_many_work_and_who_waits(self):
        said = self.line(
            "standing.update('me', state='done')\n"
            "standing.update('a', state='working', name='Alpha')\n"
            "standing.update('b', state='working', name='Beta')\n"
            "standing.update('c', state='done', name='Gamma')\n"
            "standing.update('d', state='waiting', name='voice companion engine', waits='Question: push it?')\n"
        )
        # One other session that waits says what it waits for, as its ping did.
        self.assertEqual(said, "Done. Two other sessions are working. Voice companion engine waits for you. "
                               "Question: push it?")
        said = self.line("standing.update('a', state='working', name='Alpha')\n")
        self.assertEqual(said, "One other session is working.")

    def test_two_sessions_of_one_name_that_wait_are_two(self):
        said = self.line(
            "standing.update('b', state='waiting', name='Web app', waits='Approval needed: run the migrations.')\n"
            "time.sleep(0.01)\n"
            "standing.update('c', state='waiting', name='Web app', waits='Question: which branch?')\n"
        )
        self.assertEqual(said, "Two Web app sessions wait for you.")
        # Counted where the first of them waits, among the others; however the name is spaced or written.
        said = self.line(
            "standing.update('a', state='waiting', name='Docs')\n"
            "time.sleep(0.01)\n"
            "standing.update('b', state='waiting', name='Web app')\n"
            "time.sleep(0.01)\n"
            "standing.update('c', state='waiting', name='API')\n"
            "time.sleep(0.01)\n"
            "standing.update('d', state='waiting', name='web  app')\n"
        )
        self.assertEqual(said, "Docs, two Web app sessions and API wait for you.")

    def test_a_session_with_no_news_for_a_while_is_not_said_to_work(self):
        # Esc stops a turn and no hook says so: after ten quiet minutes the line says what is known.
        # A record older than the machine's boot time is left out, and a fresh test machine may have
        # booted less than forty minutes ago: the machine is made to look a week old first.
        pin = ("from voice_companion import ownership\n"
               "ownership.boot_time = lambda: now - 7 * 24 * 3600\n")
        quiet = (
            "data = standing.read(%r); data['at'] = now - 2400\n"
            "open(standing.path(%r), 'w').write(json.dumps(data))\n"
        )
        said = self.line(pin + "standing.update('me', state='working', since=now - 2400, step='Running the unit tests.')\n"
                         + quiet % ("me", "me"))
        self.assertEqual(said, "No news for about 40 minutes. Last step: Running the unit tests.")
        said = self.line(pin + "standing.update('me', state='done')\n"
                         "standing.update('a', state='working', name='Alpha')\n" + quiet % ("a", "a")
                         + "standing.update('b', state='working', name='Beta')\n")
        self.assertEqual(said, "Done. One other session is working.")
        # A long step that sends no event for nine minutes still works.
        said = self.line(pin + "standing.update('me', state='working', since=now - 540, step='Building.')\n"
                         "data = standing.read('me'); data['at'] = now - 540\n"
                         "open(standing.path('me'), 'w').write(json.dumps(data))\n")
        self.assertEqual(said, "Working for about nine minutes. Last step: Building.")

    def test_several_that_wait_are_named_the_longest_waiting_first(self):
        said = self.line(
            "for name in ('first', 'second', 'third'):\n"
            "    standing.update(name, state='waiting', name=name.capitalize())\n"
            "    time.sleep(0.01)\n"
        )
        self.assertEqual(said, "First, Second and Third wait for you.")
        said = self.line("standing.update('x', state='waiting')\n", current="nobody")
        self.assertIn("Another session waits for you.", said)

    def test_how_long_in_words(self):
        out = run(self.dir, "print(json.dumps([standing.duration(s) for s in (0, 59, 60, 89, 150, 3540, 3600, 5300,"
                            " 9000, -5)]))")
        self.assertEqual(out, ["less than a minute", "less than a minute", "about one minute", "about one minute",
                               "about three minutes", "about 59 minutes", "about one hour", "about one hour",
                               "about three hours", "less than a minute"])

    def test_a_long_field_is_cut_and_folded_into_one_line(self):
        said = self.line("standing.update('me', state='working', since=now, step='Reading\\n the   ' + 'x' * 400)\n")
        self.assertTrue(said.startswith("Working for less than a minute. Last step: Reading the xxx"), said)
        self.assertLess(len(said), 260)


if __name__ == "__main__":
    unittest.main()
