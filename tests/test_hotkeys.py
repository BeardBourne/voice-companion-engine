#!/usr/bin/env python3
"""The helper's shortcuts: ⌃⌥R is the Play key, ⌃⌥V the engine switch.

The Carbon registration itself needs the running application event loop and a GUI session, so
these tests check the parts that decide what a press means, and that a registration attempt on
this Mac answers honestly (a shortcut another program holds is reported, not raised).
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from voice_companion import hotkeys  # noqa: E402


class PressTest(unittest.TestCase):
    def test_the_shortcuts_are_the_two_letters_on_every_layout(self):
        self.assertEqual(hotkeys.KEYCODES, {"play": 0x0F, "switch": 0x09})  # R and V
        self.assertEqual(hotkeys.MODIFIERS, 0x1800)  # control and option
        self.assertEqual(hotkeys.SHORTCUTS, {"play": "Control-Option-R", "switch": "Control-Option-V"})

    def test_a_press_reaches_the_handler_by_name(self):
        seen = []
        keys = hotkeys.HotKeys(seen.append)
        keys.press("play")
        keys.press("switch")
        self.assertEqual(seen, ["play", "switch"])

    @unittest.skipUnless(sys.platform == "darwin", "Carbon hot keys exist only on macOS")
    def test_registering_answers_even_when_taken(self):
        # In a terminal with no run loop this may register nothing; whatever happens, it must
        # answer without raising, and every name it did not take carries a status.
        keys = hotkeys.HotKeys(lambda name: None)
        taken = keys.register()
        self.assertTrue(set(taken) <= {"play", "switch"})
        self.assertEqual(set(taken) | set(keys.errors), {"play", "switch"})


if __name__ == "__main__":
    unittest.main()
