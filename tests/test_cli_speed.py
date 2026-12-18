#!/usr/bin/env python3
"""The vc command line: speeds, as words a minute and as multiples."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cli_support  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the `vc` command.
REACHES = ["voice_companion/cli.py"]


class SpeedTest(cli_support.CliCase):
    """The speed: words a minute, a multiple of them, and the steps of faster and slower."""

    def test_a_speed_for_one_language(self):
        done = self.vc("config", "rate.es", "140")
        self.assertEqual(done.stdout.strip(), "rate.es=140")
        self.assertEqual(self.config()["rates"], {"es": 140})
        self.assertIn("rate.es=140", self.vc("config").stdout)
        self.assertEqual(self.vc("config", "rate.es").stdout.strip(), "rate.es=140")
        self.assertEqual(self.vc("config", "rate.es", "10").returncode, 1)
        self.assertEqual(self.vc("config", "rate.japanese!", "140").returncode, 1)
        self.assertEqual(self.vc("config", "rate.es", "204").stdout.strip(), "rate.es=204")
        self.assertEqual(self.config()["rates"], {})  # the setting's own speed: no line of its own

    def test_speed_has_limits(self):
        said = self.vc("speed", "240")
        self.assertEqual((said.returncode, said.stdout.strip()), (0, "The voice now speaks 240 words a minute."))
        self.assertEqual(self.config()["rate"], 240)
        for bad in ("fast", "20", "900", "4.5", "0.4"):  # neither words a minute nor a multiple, bare or written
            result = self.vc("speed", bad)
            self.assertEqual(result.returncode, 1, bad)
            self.assertIn("Speed is a number of words a minute from 90 to 400. The default is 204.", result.stdout)
        self.assertEqual(self.config()["rate"], 240)
        # Alone, it says the speed (see test_the_speed_alone_says_the_multiple_and_the_normal_speed); the settings
        # file takes the same number, as an escape hatch.
        self.assertEqual(self.vc("speed").stdout.splitlines()[0], "1× (240 words a minute; normal speed 240)")
        self.assertEqual(self.vc("config", "rate", "250").stdout.strip(), "rate=250")
        self.assertEqual(self.vc("config", "rate", "900").returncode, 1)
        self.assertEqual(self.config()["rate"], 250)

    def test_a_multiple_of_the_normal_speed_is_written_three_ways(self):
        for written in ("1.5x", "1.5\u00d7", "x1.5", "X1.5", "\u00d71.5", "1.5 x"):
            done = self.vc("speed", written)
            self.assertEqual((done.returncode, done.stdout.strip()),
                             (0, "The voice now speaks at 1.5\u00d7 (306 words a minute; normal speed 204)."), written)
            self.assertEqual(self.config()["speed"], 1.5)
            self.vc("speed", "1x")
            self.assertEqual(self.config()["speed"], 1)
        # None of them touched the normal speed.
        self.assertNotIn("rate", self.config())

    def test_a_number_alone_from_half_to_four_is_a_multiple_and_a_comma_may_be_the_decimal_mark(self):
        # Words a minute run from 90 to 400, so a number that small cannot be them; and 1,5x is how many write 1.5x.
        for typed, kept in (("2", 2), ("1.5", 1.5), ("1,5", 1.5), ("1,5x", 1.5), ("x1,25", 1.25), ("0,75\u00d7", 0.75),
                            ("0.5", 0.5), (".75", 0.75), ("4", 4), ("1", 1), ("2.50", 2.5)):
            self.vc("speed", "1.25x")
            done = self.vc("speed", typed)
            self.assertEqual((done.returncode, self.config()["speed"]), (0, kept), typed)
            self.assertTrue(done.stdout.startswith("The voice now speaks at %g\u00d7 (" % kept), done.stdout)
        self.assertNotIn("rate", self.config())  # none of them touched the normal speed
        # The words a minute are as they were, at both ends, and so is the settings command.
        for typed in ("90", "204", "400"):
            self.assertEqual(self.vc("speed", typed).returncode, 0, typed)
            self.assertEqual((self.config()["rate"], self.config()["speed"]), (int(typed), 2.5), typed)
        self.assertEqual(self.vc("config", "speed", "1,5").stdout.strip(), "speed=1.5")
        self.assertEqual(self.vc("config", "speed", "3").stdout.strip(), "speed=3")

    def test_the_speed_alone_says_the_multiple_and_the_normal_speed(self):
        self.assertEqual(self.vc("speed").stdout.splitlines()[0], "1\u00d7 (204 words a minute; normal speed 204)")
        self.vc("speed", "1.25x")
        out = self.vc("speed").stdout.splitlines()
        self.assertEqual(out[0], "1.25\u00d7 (255 words a minute; normal speed 204)")
        self.assertIn("`vc faster`", out[1])  # and how to change it
        self.assertEqual(self.vc("speed", "240").stdout.strip(),
                         "The normal speed is now 240 words a minute; at 1.25\u00d7 the voice speaks 300.")
        self.assertEqual(self.vc("speed").stdout.splitlines()[0], "1.25\u00d7 (300 words a minute; normal speed 240)")
        # Held to the range there is for a voice, and said as it is held.
        self.vc("speed", "2x")
        self.vc("speed", "250")
        self.assertEqual(self.vc("speed").stdout.splitlines()[0], "2\u00d7 (400 words a minute; normal speed 250)")
        self.vc("speed", "0.5x")
        self.vc("speed", "120")
        self.assertEqual(self.vc("speed").stdout.splitlines()[0], "0.5\u00d7 (90 words a minute; normal speed 120)")

    def test_a_number_of_words_a_minute_sets_the_normal_speed_and_leaves_the_multiple_alone(self):
        self.vc("speed", "1.5x")
        self.assertEqual(self.vc("speed", "240").returncode, 0)
        self.assertEqual((self.config()["rate"], self.config()["speed"]), (240, 1.5))
        self.vc("faster")
        self.vc("speed", "180")
        self.assertEqual((self.config()["rate"], self.config()["speed"]), (180, 1.75))

    def test_faster_and_slower_step_through_the_steps_and_stop_at_the_ends(self):
        # From the normal speed up: each step, with the words a minute a voice is given at it (204 times it, held).
        for step, said in ((1.1, "1.1\u00d7 (224"), (1.25, "1.25\u00d7 (255"), (1.5, "1.5\u00d7 (306"), (1.75, "1.75\u00d7 (357"),
                           (2, "2\u00d7 (400")):
            done = self.vc("faster")
            self.assertEqual((done.returncode, self.config()["speed"]), (0, step))
            self.assertEqual(done.stdout.strip(), "The voice now speaks at %s words a minute; normal speed 204)." % said)
        done = self.vc("faster")  # the end: nothing changes, and it says so
        self.assertEqual((done.returncode, self.config()["speed"]), (0, 2))
        self.assertEqual(done.stdout.strip(), "That is already the fastest: 2\u00d7 (400 words a minute; normal speed 204).")
        for step in (1.75, 1.5, 1.25, 1.1, 1, 0.9, 0.8, 0.7, 0.6, 0.5):
            self.assertEqual(self.vc("slower").returncode, 0)
            self.assertEqual(self.config()["speed"], step)
        done = self.vc("slower")
        self.assertEqual((done.returncode, self.config()["speed"]), (0, 0.5))
        self.assertEqual(done.stdout.strip(),
                         "That is already the slowest: 0.5\u00d7 (102 words a minute; normal speed 204).")
        self.vc("faster")
        self.assertEqual(self.config()["speed"], 0.6)
        # A multiple that is no step goes to the step beside it, and one past the ends to the nearest step.
        for typed, after_faster, after_slower in (("1.3x", 1.5, 1.25), ("3x", 3, 2), ("0.75x", 0.8, 0.7)):
            self.vc("speed", typed)
            self.vc("faster")
            self.assertEqual(self.config()["speed"], after_faster, typed)
            self.vc("speed", typed)
            self.vc("slower")
            self.assertEqual(self.config()["speed"], after_slower, typed)

    def test_a_multiple_set_beyond_the_last_step_is_not_called_the_fastest_and_the_way_on_is_said(self):
        # `vc speed 3x` is allowed, so "already the fastest" would be untrue: the stop is the step's, and the way on is told.
        for typed, command, said in (
            ("3x", "faster", "The voice speaks at 3\u00d7 (400 words a minute; normal speed 204). "
                             "`vc faster` stops at 2\u00d7; `vc speed Nx` sets a multiple up to 4\u00d7."),
            # The limits themselves are the fastest and the slowest there are (the first step is the slowest limit).
            ("4x", "faster", "That is already the fastest: 4\u00d7 (400 words a minute; normal speed 204)."),
            ("0.5x", "slower", "That is already the slowest: 0.5\u00d7 (102 words a minute; normal speed 204)."),
        ):
            self.vc("speed", typed)
            done = self.vc(command)
            self.assertEqual((done.returncode, done.stdout.strip(), self.config()["speed"]),
                             (0, said, float(typed[:-1])), typed)  # and nothing moved
        self.vc("speed", "3x")
        self.assertEqual(self.vc("slower").stdout.strip(),  # the other way, it goes on to the step beside it
                         "The voice now speaks at 2\u00d7 (400 words a minute; normal speed 204).")

    def test_a_multiple_out_of_range_and_what_is_no_speed_are_refused(self):
        self.vc("speed", "1.25x")
        for bad in ("5x", "0.1x", "0x", "100x", "x0.4"):
            done = self.vc("speed", bad)
            self.assertEqual((done.returncode, done.stdout.strip()),
                             (1, "A multiple of the normal speed is from 0.5\u00d7 to 4\u00d7."), bad)
        for bad in ("x", "1.5xx", "1,5,5x", "1,x", "1.5.5", "4.5", "0.4", "5", "0", "fast", "x1.5x"):
            done = self.vc("speed", bad)
            self.assertEqual(done.returncode, 1, bad)
            self.assertIn("Speed is a number of words a minute from 90 to 400. The default is 204.", done.stdout)
            self.assertIn("A multiple of it is written 1.5x, from 0.5\u00d7 to 4\u00d7.", done.stdout)
        self.assertEqual(self.config()["speed"], 1.25)
        self.assertEqual(self.vc("faster", "now").stdout.strip(),
                         "`faster` takes nothing after it. Type `vc help` for the commands.")

    def test_the_settings_file_takes_the_multiple_too(self):
        self.assertIn("speed=1\n", self.vc("config").stdout)
        self.assertEqual(self.vc("config", "speed").stdout.strip(), "speed=1")
        for typed, kept in (("1.25", "speed=1.25"), ("2x", "speed=2"), ("x0.75", "speed=0.75"), ("1.333", "speed=1.33")):
            self.assertEqual(self.vc("config", "speed", typed).stdout.strip(), kept, typed)
        self.assertEqual(self.config()["speed"], 1.33)
        self.assertIn("speed=1.33\n", self.vc("config").stdout)
        for bad in ("9", "abc", "0", "5x"):
            self.assertEqual(self.vc("config", "speed", bad).returncode, 1, bad)
        self.assertEqual(self.config()["speed"], 1.33)
        self.assertIn("speed", self.vc("config", "nonsense").stdout)  # listed among the settings there are


if __name__ == "__main__":
    unittest.main()

if sys.platform == "win32":  # skipped on Windows, for the reason given
    import unittest as _win_unittest
    _win_skip = _win_unittest.skip("needs a POSIX shell (the voice stand-ins are /bin/sh scripts) and POSIX signals")
    for _win_name, _win_value in list(globals().items()):
        if (isinstance(_win_value, type) and issubclass(_win_value, _win_unittest.TestCase)
                and _win_value is not _win_unittest.TestCase):
            globals()[_win_name] = _win_skip(_win_value)
