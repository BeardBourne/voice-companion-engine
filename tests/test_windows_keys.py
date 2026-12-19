#!/usr/bin/env python3
"""The keys on Windows: seven Ctrl+Alt+Shift shortcuts through RegisterHotKey, and the helper that serves them.

What is tested without Windows: the shortcut table and the words `vc doctor` uses, the rules for taking
and letting go of a shortcut, a refused key and the retry, Play's double press, Previous/Next carrying the
moment pressed, Faster/Slower stepping the speed and telling the sounding reading its rate, the switch,
the session rule and the helper's exit rule, and `--probe`'s lines. Everything through `ctypes` is a
stand-in here: a fake user32 records the calls.

On Windows itself the same shortcuts are registered for real and let go; a second owner is refused while
they are held; a synthetic Ctrl+Alt+Shift chord sent through SendInput arrives as WM_HOTKEY and `drain`
reads it; and one helper process, started as the controller starts it, pauses, resumes and stops a real
controller through a stand-in voice, steps sentences (twice: a paragraph) and the speed, and switches the
voice off and on. `vc doctor` is run as a command in a private home. No test makes a sound.
"""
import contextlib
import ctypes
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import playback_support  # noqa: E402
import support  # noqa: E402
from voice_companion import hotkeys_windows  # noqa: E402
from voice_companion import media_windows  # noqa: E402
from voice_companion import platforms  # noqa: E402

WINDOWS = sys.platform == "win32"
CLI = os.path.join(ROOT, "voice_companion", "cli.py")
MEDIA_HELPER = os.path.join(ROOT, "voice_companion", "media_windows.py")
REACHES = ["voice_companion/hotkeys_windows.py", "voice_companion/media_windows.py",
           "voice_companion/controller.py", "voice_companion/cli.py"]

if WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort), ("dwFlags", ctypes.c_ulong),
                    ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_size_t)]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", ctypes.c_ulong),
                    ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_size_t)]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", ctypes.c_ulong), ("wParamL", ctypes.c_ushort), ("wParamH", ctypes.c_ushort)]

    class _InputUnion(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", ctypes.c_ulong), ("u", _InputUnion)]

    user32.SendInput.argtypes = (ctypes.c_uint, ctypes.POINTER(INPUT), ctypes.c_int)
    user32.SendInput.restype = ctypes.c_uint
    KEYEVENTF_KEYUP = 0x0002
    VK_CONTROL, VK_MENU, VK_SHIFT = 0x11, 0x12, 0x10

    def _key(vk, up=False):
        item = INPUT()
        item.type = 1  # INPUT_KEYBOARD
        item.u.ki = KEYBDINPUT(wVk=vk, wScan=0, dwFlags=KEYEVENTF_KEYUP if up else 0, time=0, dwExtraInfo=0)
        return item

    def send_shortcut(action):
        """Press Ctrl+Alt+Shift and the key of `action` through SendInput; the number of events Windows took."""
        vk = hotkeys_windows.KEYCODES[action]
        sequence = ([_key(modifier) for modifier in (VK_CONTROL, VK_MENU, VK_SHIFT)]
                    + [_key(vk)] + [_key(vk, up=True)]
                    + [_key(modifier, up=True) for modifier in (VK_SHIFT, VK_MENU, VK_CONTROL)])
        array = (INPUT * len(sequence))(*sequence)
        return int(user32.SendInput(len(sequence), array, ctypes.sizeof(INPUT)))


def wait_until(predicate, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if predicate():
                return True
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(0.05)
    return False


def read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""


class FakeUser32:
    """What RegisterHotKey, UnregisterHotKey and PeekMessageW of Windows do, without Windows."""

    def __init__(self, refusing=(), raising=()):
        self.calls = []
        self.unregistered = []
        self.refusing = set(refusing)
        self.raising = set(raising)
        self.last_error = 0

    def RegisterHotKey(self, hwnd, number, modifiers, vk):
        self.calls.append(("register", hwnd, number, modifiers, vk))
        if vk in self.raising:
            self.last_error = 5  # access denied, as a stand-in status
            raise OSError("RegisterHotKey failed")
        if vk in self.refusing:
            self.last_error = 1409  # ERROR_HOTKEY_ALREADY_REGISTERED
            return 0
        self.last_error = 0
        return 1

    def UnregisterHotKey(self, hwnd, number):
        self.unregistered.append((hwnd, number))
        return 1


class ShortcutTableTest(unittest.TestCase):
    def test_the_seven_shortcuts_are_ctrl_alt_shift_on_r_v_period_and_the_arrows(self):
        self.assertEqual(hotkeys_windows.ACTIONS, ("play", "stop", "previous", "next", "faster", "slower", "switch"))
        self.assertEqual(hotkeys_windows.KEYCODES, {"play": 0x52, "switch": 0x56, "stop": 0xBE,
                                                     "previous": 0x25, "next": 0x27, "faster": 0x26, "slower": 0x28})
        self.assertEqual(hotkeys_windows.MOD_CONTROL | hotkeys_windows.MOD_ALT | hotkeys_windows.MOD_SHIFT, 0x0007)
        self.assertEqual(hotkeys_windows.MODIFIERS, 0x4007)  # with MOD_NOREPEAT: holding a key is one press
        self.assertEqual(hotkeys_windows.SHORTCUTS, {
            "play": "Ctrl+Alt+Shift+R", "stop": "Ctrl+Alt+Shift+Period",
            "previous": "Ctrl+Alt+Shift+Left Arrow", "next": "Ctrl+Alt+Shift+Right Arrow",
            "faster": "Ctrl+Alt+Shift+Up Arrow", "slower": "Ctrl+Alt+Shift+Down Arrow",
            "switch": "Ctrl+Alt+Shift+V"})

    def test_the_summary_names_each_action_in_the_words_of_the_macs_shortcut_table(self):
        self.assertEqual(set(hotkeys_windows.ACTIONS_IN_WORDS), set(hotkeys_windows.ACTIONS))
        self.assertEqual(hotkeys_windows.summary(),
                         "Ctrl+Alt+Shift with R Play/Pause, Period Stop, Left Arrow Previous Sentence, "
                         "Right Arrow Next Sentence, Up Arrow Faster, Down Arrow Slower, V Voice On or Off")

    def test_a_refusal_is_explained_in_words(self):
        self.assertEqual(hotkeys_windows.refusal(1409), "another program holds it")
        self.assertEqual(hotkeys_windows.refusal(5), "error 5")

    def test_without_windows_functions_nothing_is_registered(self):
        with mock.patch.object(hotkeys_windows, "_user32", return_value=None):
            keys = hotkeys_windows.HotKeys(lambda name: None)
            self.assertEqual(keys.register(), [])
            self.assertEqual((keys.errors, keys.taken), ({}, []))
            keys.unregister()  # safe with nothing registered
            self.assertEqual(hotkeys_windows.drain(keys), [])


class HotKeysTest(unittest.TestCase):
    def keys(self, fake, seen=None):
        return hotkeys_windows.HotKeys((seen.append if seen is not None else (lambda name: None)), user32=fake)

    def test_register_asks_windows_for_all_seven_with_the_same_modifier_and_ids_of_their_own(self):
        fake = FakeUser32()
        keys = self.keys(fake)
        self.assertEqual(keys.register(), list(hotkeys_windows.ACTIONS))
        self.assertEqual(keys.errors, {})
        self.assertEqual(fake.calls, [("register", None, number, hotkeys_windows.MODIFIERS,
                                       hotkeys_windows.KEYCODES[name])
                                      for number, name in enumerate(hotkeys_windows.ACTIONS, 1)])
        self.assertEqual(keys.ids, {name: number for number, name in enumerate(hotkeys_windows.ACTIONS, 1)})
        for number, name in enumerate(hotkeys_windows.ACTIONS, 1):
            self.assertEqual(keys.name_for(number), name)
        self.assertIsNone(keys.name_for(99))

    def test_a_press_reaches_the_handler_by_name(self):
        seen = []
        keys = self.keys(FakeUser32(), seen)
        keys.register()
        keys.press("play")
        keys.press("switch")
        self.assertEqual(seen, ["play", "switch"])

    def test_a_key_another_program_holds_is_left_with_its_error_and_the_rest_are_taken(self):
        fake = FakeUser32(refusing={hotkeys_windows.KEYCODES["play"]})
        keys = self.keys(fake)
        taken = keys.register()
        self.assertEqual(taken, [name for name in hotkeys_windows.ACTIONS if name != "play"])
        self.assertEqual(keys.errors, {"play": 1409})
        self.assertEqual(hotkeys_windows.refusal(keys.errors["play"]), "another program holds it")
        self.assertEqual(keys.name_for(1), "play")  # its number still maps, once it is taken

    def test_a_refused_key_is_asked_for_again_by_itself_and_taken_over_when_free(self):
        fake = FakeUser32(refusing={hotkeys_windows.KEYCODES["play"]})
        keys = self.keys(fake)
        keys.register()
        before = len(fake.calls)
        fake.refusing.clear()
        self.assertEqual(keys.retry(), ["play"])
        self.assertEqual(keys.errors, {})
        self.assertIn("play", keys.taken)
        self.assertEqual([call[4] for call in fake.calls[before:]], [hotkeys_windows.KEYCODES["play"]])
        self.assertEqual(keys.retry(), [])  # nothing is refused: nothing is asked for

    def test_a_refused_key_that_is_still_held_keeps_its_error(self):
        fake = FakeUser32(refusing={hotkeys_windows.KEYCODES["next"]})
        keys = self.keys(fake)
        keys.register()
        self.assertEqual(keys.retry(), [])
        self.assertEqual(keys.errors, {"next": 1409})
        self.assertNotIn("next", keys.taken)

    def test_a_registration_that_raises_is_a_key_not_taken_never_a_helper_that_dies(self):
        fake = FakeUser32(raising={hotkeys_windows.KEYCODES["next"]})
        keys = self.keys(fake)
        taken = keys.register()
        self.assertEqual(taken, [name for name in hotkeys_windows.ACTIONS if name != "next"])
        self.assertEqual(keys.errors, {"next": 5})

    def test_unregister_lets_go_of_what_took_only_and_safe_to_call_twice(self):
        fake = FakeUser32(refusing={hotkeys_windows.KEYCODES["play"]})
        keys = self.keys(fake)
        keys.register()
        keys.unregister()
        self.assertEqual(fake.unregistered,
                         [(None, number) for number, name in enumerate(hotkeys_windows.ACTIONS, 1) if name != "play"])
        self.assertEqual(keys.taken, [])
        calls = len(fake.unregistered)
        keys.unregister()
        self.assertEqual(len(fake.unregistered), calls)

    @unittest.skipUnless(WINDOWS, "WM_HOTKEY and the MSG structure are Windows's")
    def test_drain_reads_each_hotkey_id_as_its_action_and_ignores_other_messages(self):
        class QueueUser32(FakeUser32):
            def __init__(self, queue):
                super().__init__()
                self.queue = list(queue)

            def PeekMessageW(self, pointer, hwnd, low, high, remove):
                if not self.queue:
                    return 0
                message, wparam = self.queue.pop(0)
                target = pointer._obj
                target.message = message
                target.wParam = wparam
                return 1

        keys = self.keys(FakeUser32())
        keys.register()
        keys.user32 = QueueUser32([(hotkeys_windows.WM_HOTKEY, 1), (0x0100, 1), (hotkeys_windows.WM_HOTKEY, 4),
                                  (hotkeys_windows.WM_HOTKEY, 99), (hotkeys_windows.WM_HOTKEY, 7)])
        self.assertEqual(hotkeys_windows.drain(keys), ["play", "next", "switch"])
        self.assertEqual(hotkeys_windows.drain(keys), [])


class HelperCase(unittest.TestCase):
    """A helper whose logging, ready file and controller connection are stand-ins."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="vc-c-windows-keys-")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.commands = []
        self.logs = []
        self.replies = {}

    def command(self, session, name, **extra):
        self.commands.append((session, name, extra))
        reply = self.replies.get(name, {"ok": True})
        return reply(session, name, extra) if callable(reply) else reply

    @contextlib.contextmanager
    def recording(self):
        with mock.patch.object(media_windows, "_log", self.logs.append), \
                mock.patch.object(media_windows, "_write_ready", lambda helper: None), \
                mock.patch.object(media_windows.client, "command", side_effect=self.command):
            yield self

    def helper(self, session="test"):
        return media_windows.Helper(session)


class PressTest(HelperCase):
    def test_play_pauses_or_continues_and_a_quick_second_press_stops(self):
        clock = [1000.0]

        def now():
            return clock[0]

        with self.recording(), mock.patch.object(media_windows.time, "time", side_effect=now):
            helper = self.helper()
            helper.on_press("play")
            self.assertEqual(self.commands, [("test", "toggle", {})])
            clock[0] = 1000.20
            helper.on_press("play")  # within 0.45 s: Stop
            self.assertEqual(self.commands[-1], ("test", "interrupt", {}))
            clock[0] = 1000.30
            helper.on_press("play")  # a fresh press after a double press starts again
            self.assertEqual(self.commands[-1], ("test", "toggle", {}))
            clock[0] = 1000.75  # more than 0.45 s since it: another single press
            helper.on_press("play")
            self.assertEqual(self.commands[-1], ("test", "toggle", {}))
            self.assertEqual(len([c for c in self.commands if c[1] == "interrupt"]), 1)

    def test_the_double_press_window_is_the_macs_forty_five_hundredths(self):
        clock = [1000.0]
        with self.recording(), mock.patch.object(media_windows.time, "time", side_effect=lambda: clock[0]):
            helper = self.helper()
            helper.on_press("play")
            clock[0] = 1000.44
            helper.on_press("play")  # within 0.45 s, as on the Mac: a double press
            self.assertEqual(self.commands[-1][1], "interrupt")
            clock[0] = 1001.0
            helper.on_press("play")  # a fresh press
            self.assertEqual(self.commands[-1][1], "toggle")
            clock[0] = 1001.46
            helper.on_press("play")  # over the window: another single press, not a double
            self.assertEqual(self.commands[-1][1], "toggle")

    def test_a_plain_stop_does_not_wait_for_a_second_press(self):
        with self.recording():
            helper = self.helper()
            helper.on_press("stop")
            self.assertEqual(self.commands, [("test", "interrupt", {})])

    def test_previous_and_next_are_sent_with_the_moment_pressed_and_the_controller_counts_twice(self):
        clock = [1234.5]
        with self.recording(), mock.patch.object(media_windows.time, "time", side_effect=lambda: clock[0]):
            helper = self.helper()
            helper.on_press("previous")
            clock[0] = 1234.6
            helper.on_press("previous")
            helper.on_press("next")
            self.assertEqual(self.commands, [("test", "previous", {"at": 1234.5}),
                                             ("test", "previous", {"at": 1234.6}),
                                             ("test", "next", {"at": 1234.6})])
            self.assertEqual(helper.last_toggle, 0.0)  # the arrows do not touch Play's gesture

    def test_a_controller_of_another_version_is_logged_as_refusing_the_command(self):
        self.replies["toggle"] = {"ok": False, "error": "version"}
        with self.recording():
            self.helper().on_press("play")
        self.assertIn("REFUSED toggle: that controller is another version of Voice Companion", self.logs)

    def test_with_no_controller_play_is_handed_to_a_reader_front_end(self):
        with self.recording(), mock.patch.object(media_windows.client, "command",
                                                 side_effect=FileNotFoundError()), \
                mock.patch.object(media_windows.readers, "hand_over", return_value=True) as hand_over:
            helper = self.helper("test")
            helper.on_press("play")
            helper.on_press("stop")
        self.assertEqual(hand_over.call_args_list, [mock.call("toggle", "test"), mock.call("interrupt", "test")])
        self.assertEqual(self.logs.count("HANDED toggle to a reader front end"), 1)
        self.assertEqual(self.logs.count("HANDED interrupt to a reader front end"), 1)

    def test_previous_next_slower_and_faster_do_nothing_when_no_controller_answers(self):
        with self.recording(), mock.patch.object(media_windows.client, "command",
                                                 side_effect=ConnectionRefusedError()), \
                mock.patch.object(media_windows.readers, "hand_over", return_value=False) as hand_over, \
                mock.patch.object(media_windows.vc_state, "load_config", return_value={"speed": 1, "rate": 204}), \
                mock.patch.object(media_windows.vc_state, "save_config",
                                  return_value={"speed": 0.9, "rate": 204}) as save_config:
            helper = self.helper()
            helper.on_press("next")
            helper.on_press("slower")
        save_config.assert_called_once_with({"speed": 0.9})
        # Next has nowhere to go and is offered to the reader front ends; Slower is only kept for the next reading.
        self.assertEqual(hand_over.call_args_list, [mock.call("next", "test")])
        self.assertEqual(self.logs.count("HANDED"), 0)


class SpeedTest(HelperCase):
    def test_faster_and_slower_step_the_setting_and_tell_the_sounding_reading_its_rate(self):
        config = {"speed": 1, "rate": 204}
        self.replies["status"] = {"ok": True, "current": {"id": "r-one"}, "playing": True}

        def save(updates):
            config.update(updates)
            return dict(config)

        with self.recording(), mock.patch.object(media_windows.vc_state, "load_config", side_effect=lambda: dict(config)), \
                mock.patch.object(media_windows.vc_state, "save_config", side_effect=save):
            helper = self.helper()
            helper.on_press("faster")
            self.assertEqual(config["speed"], 1.1)
            self.assertEqual(self.commands, [("test", "status", {"timeout": 0.5}),
                                             ("test", "rate", {"readings": ["r-one"], "rate": 224})])
            self.commands.clear()
            helper.on_press("slower")
            self.assertEqual(config["speed"], 1)
            self.assertEqual(self.commands[1], ("test", "rate", {"readings": ["r-one"], "rate": 204}))

    def test_with_nothing_sounding_the_speed_is_kept_for_the_next_reading(self):
        config = {"speed": 1, "rate": 204}
        self.replies["status"] = {"ok": True, "current": None, "playing": False}
        with self.recording(), mock.patch.object(media_windows.vc_state, "load_config", side_effect=lambda: dict(config)), \
                mock.patch.object(media_windows.vc_state, "save_config", side_effect=lambda updates: config.update(updates) or dict(config)):
            helper = self.helper()
            helper.on_press("faster")
        self.assertEqual(config["speed"], 1.1)
        self.assertEqual([name for _session, name, _extra in self.commands], ["status"])  # asked; nothing to steer

    def test_at_either_end_nothing_changes_and_nothing_is_sent(self):
        for speed, action, word in ((2, "faster", "fastest"), (0.5, "slower", "slowest")):
            config = {"speed": speed, "rate": 204}
            self.commands.clear()
            self.logs.clear()
            with self.recording(), mock.patch.object(media_windows.vc_state, "load_config", side_effect=lambda: dict(config)), \
                    mock.patch.object(media_windows.vc_state, "save_config") as save:
                self.helper().on_press(action)
            save.assert_not_called()
            self.assertEqual(self.commands, [])
            self.assertIn("SPEED already the %s: %g" % (word, speed), self.logs)

    def test_the_speed_reaches_the_setting_as_vc_faster_does_from_a_speed_off_the_steps(self):
        config = {"speed": 1.3, "rate": 204}
        with self.recording(), mock.patch.object(media_windows.vc_state, "load_config", side_effect=lambda: dict(config)), \
                mock.patch.object(media_windows.vc_state, "save_config", side_effect=lambda updates: config.update(updates) or dict(config)):
            self.replies["status"] = {"ok": True, "current": None}
            self.helper().on_press("faster")
        self.assertEqual(config["speed"], 1.5)
        self.replies["status"] = {"ok": True, "current": None}
        with self.recording(), mock.patch.object(media_windows.vc_state, "load_config", side_effect=lambda: dict(config)), \
                mock.patch.object(media_windows.vc_state, "save_config", side_effect=lambda updates: config.update(updates) or dict(config)):
            self.helper().on_press("slower")
        self.assertEqual(config["speed"], 1.25)


class SwitchTest(HelperCase):
    def test_the_switch_runs_the_shared_command_with_the_word_the_setting_is_not(self):
        shim = os.path.join(self.dir, "bin-vc.cmd")
        with open(shim, "w", encoding="utf-8") as handle:
            handle.write("@echo off\r\n")
        with self.recording(), mock.patch.object(media_windows.vc_state, "CLI_SHIM", shim), \
                mock.patch.object(media_windows.vc_state, "is_disabled", return_value=False), \
                mock.patch.object(media_windows.vc_state, "set_disabled") as set_disabled, \
                mock.patch.object(media_windows.platforms, "spawn_detached", return_value=mock.Mock()) as spawn:
            self.helper().on_press("switch")
            spawn.assert_called_once_with([shim, "off"])
            set_disabled.assert_not_called()
            self.assertIn("SWITCH off through vc", self.logs)
            spawn.reset_mock()
            with mock.patch.object(media_windows.vc_state, "is_disabled", return_value=True):
                self.helper().on_press("switch")
            spawn.assert_called_once_with([shim, "on"])
            self.assertIn("SWITCH on through vc", self.logs)

    def test_without_the_command_the_setting_is_written_silently(self):
        missing = os.path.join(self.dir, "no-such-vc.cmd")
        with self.recording(), mock.patch.object(media_windows.vc_state, "CLI_SHIM", missing), \
                mock.patch.object(media_windows.vc_state, "is_disabled", return_value=False), \
                mock.patch.object(media_windows.vc_state, "set_disabled") as set_disabled, \
                mock.patch.object(media_windows.platforms, "spawn_detached") as spawn:
            self.helper().on_press("switch")
        spawn.assert_not_called()
        set_disabled.assert_called_once_with(True)
        self.assertIn("SWITCH off silently", self.logs)

    def test_a_switch_that_could_not_be_started_is_written_silently_not_lost(self):
        shim = os.path.join(self.dir, "bin-vc.cmd")
        with open(shim, "w", encoding="utf-8") as handle:
            handle.write("@echo off\r\n")
        with self.recording(), mock.patch.object(media_windows.vc_state, "CLI_SHIM", shim), \
                mock.patch.object(media_windows.vc_state, "is_disabled", return_value=False), \
                mock.patch.object(media_windows.vc_state, "set_disabled") as set_disabled, \
                mock.patch.object(media_windows.platforms, "spawn_detached", side_effect=OSError("no command")):
            self.helper().on_press("switch")
        set_disabled.assert_called_once_with(True)
        self.assertIn("SWITCH off silently", self.logs)


class RegistrationByHelperTest(HelperCase):
    def test_a_refused_shortcut_is_logged_once_and_asked_for_again_after_two_seconds(self):
        fake = FakeUser32(refusing={hotkeys_windows.KEYCODES["play"]})
        helper = self.helper()
        with self.recording(), mock.patch.object(hotkeys_windows, "_user32", return_value=fake):
            helper.register()
            self.assertIn("HOTKEY Ctrl+Alt+Shift+R refused (another program holds it)", self.logs)
            self.assertIn("HOTKEY Ctrl+Alt+Shift+Period registered", self.logs)
            self.assertEqual(list(helper.hotkeys.errors), ["play"])
            fake.refusing.clear()
            self.assertFalse(helper.retry_hotkeys(now=helper.last_retry + 0.5))  # too soon
            self.assertEqual(list(helper.hotkeys.errors), ["play"])
            self.assertTrue(helper.retry_hotkeys(now=helper.last_retry + 2.0))
            self.assertEqual(helper.hotkeys.errors, {})
            self.assertIn("HOTKEY Ctrl+Alt+Shift+R registered", self.logs)
            self.assertFalse(helper.retry_hotkeys(now=helper.last_retry + 5.0))  # nothing is refused now
            helper.hotkeys.unregister()
        self.assertEqual(len(fake.unregistered), len(hotkeys_windows.ACTIONS))

    def test_a_retry_that_is_still_refused_changes_nothing_and_is_tried_again_later(self):
        fake = FakeUser32(refusing={hotkeys_windows.KEYCODES["play"]})
        helper = self.helper()
        with self.recording(), mock.patch.object(hotkeys_windows, "_user32", return_value=fake):
            helper.register()
            self.assertFalse(helper.retry_hotkeys(now=helper.last_retry + 2.0))
            self.assertEqual(helper.hotkeys.errors, {"play": 1409})
            fake.refusing.clear()
            self.assertTrue(helper.retry_hotkeys(now=helper.last_retry + 2.0))
            self.assertEqual(helper.hotkeys.errors, {})
            helper.hotkeys.unregister()


class SessionTest(HelperCase):
    def test_the_shared_helper_follows_the_session_the_keys_act_on(self):
        current = ["alpha"]
        with self.recording(), mock.patch.object(media_windows.sounding, "key_session", side_effect=lambda: current[0]), \
                mock.patch.object(media_windows, "_write_ready") as ready:
            helper = media_windows.Helper()
            self.assertTrue(helper.refresh_session())
            self.assertEqual(helper.session, "alpha")
            self.assertEqual(helper.state_path, media_windows.vc_state.media_path("alpha"))
            self.assertEqual(ready.call_count, 1)
            self.assertTrue(helper.refresh_session())
            self.assertEqual(ready.call_count, 1)  # unchanged: nothing rewritten
            current[0] = "beta"
            self.assertTrue(helper.refresh_session())
            self.assertEqual(helper.session, "beta")
            self.assertEqual(ready.call_count, 2)
            self.assertIn("SESSION beta", self.logs)

    def test_a_helper_bound_to_a_session_keeps_it_whatever_sounds(self):
        with self.recording(), mock.patch.object(media_windows.sounding, "key_session", return_value="other"), \
                mock.patch.object(media_windows, "_write_ready") as ready:
            helper = self.helper("test")
            self.assertFalse(helper.follow_current)
            self.assertTrue(helper.refresh_session())
            self.assertEqual(helper.session, "test")
            self.assertEqual(ready.call_count, 0)

    def test_a_helper_bound_to_one_session_leaves_after_its_controller_is_gone(self):
        clock = [1000.0]
        with self.recording(), mock.patch.object(media_windows.time, "time", side_effect=lambda: clock[0]), \
                mock.patch.object(media_windows.client, "is_available", return_value=False) as available:
            helper = self.helper("test")
            for _ in range(media_windows.DEAD_CHECKS - 1):
                clock[0] += media_windows.ALIVE_SECONDS + 0.1
                self.assertTrue(helper.poll())
            clock[0] += media_windows.ALIVE_SECONDS + 0.1
            self.assertFalse(helper.poll())
            self.assertIn("EXIT controller gone", self.logs)
            self.assertEqual(available.call_args_list[0], mock.call("test"))

    def test_the_shared_helper_stays_when_no_controller_answers(self):
        clock = [1000.0]
        with self.recording(), mock.patch.object(media_windows.time, "time", side_effect=lambda: clock[0]), \
                mock.patch.object(media_windows.sounding, "key_session", return_value="alpha"), \
                mock.patch.object(media_windows.client, "is_available", return_value=False), \
                mock.patch.object(media_windows.vc_state, "keys_pin", return_value=None):
            helper = media_windows.Helper()
            for _ in range(media_windows.DEAD_CHECKS + 2):
                clock[0] += media_windows.ALIVE_SECONDS + 0.1
                self.assertTrue(helper.poll())
        self.assertNotIn("EXIT controller gone", self.logs)

    def test_a_pin_whose_session_has_gone_is_dropped_and_the_keys_follow_the_last_reading(self):
        clock = [1000.0]
        cleared = []
        with self.recording(), mock.patch.object(media_windows.time, "time", side_effect=lambda: clock[0]), \
                mock.patch.object(media_windows.sounding, "key_session", return_value="pinned"), \
                mock.patch.object(media_windows.client, "is_available", return_value=False), \
                mock.patch.object(media_windows.vc_state, "keys_pin", return_value="pinned"), \
                mock.patch.object(media_windows.vc_state, "set_keys_pin", side_effect=cleared.append):
            helper = media_windows.Helper()
            for _ in range(media_windows.DEAD_CHECKS):
                clock[0] += media_windows.ALIVE_SECONDS + 0.1
                self.assertTrue(helper.poll())
        self.assertEqual(cleared, [None])
        self.assertIn("PIN cleared: its session is gone", self.logs)


class ProbeTest(HelperCase):
    def test_probe_registers_says_what_took_and_what_was_refused_and_lets_them_go(self):
        fake = FakeUser32(refusing={hotkeys_windows.KEYCODES["switch"]})
        out = io.StringIO()
        with self.recording(), mock.patch.object(hotkeys_windows, "_user32", return_value=fake), \
                contextlib.redirect_stdout(out):
            self.assertEqual(media_windows.probe(), 0)
        text = out.getvalue()
        for name in hotkeys_windows.ACTIONS:
            if name == "switch":
                self.assertIn("%s: refused (another program holds it)" % hotkeys_windows.SHORTCUTS[name], text)
            else:
                self.assertIn("%s: registered" % hotkeys_windows.SHORTCUTS[name], text)
        self.assertIn("media keys: left to Windows's own media controls", text)
        self.assertEqual(len(fake.unregistered), len(hotkeys_windows.ACTIONS) - 1)


class RunLoopTest(HelperCase):
    @unittest.skipUnless(WINDOWS, "WM_HOTKEY and the MSG structure are Windows's")
    def test_serve_registers_drains_presses_and_lets_go_in_the_end(self):
        class ServeUser32(FakeUser32):
            def __init__(self, queue):
                super().__init__()
                self.queue = list(queue)

            def PeekMessageW(self, pointer, hwnd, low, high, remove):
                if not self.queue:
                    return 0
                message, wparam = self.queue.pop(0)
                target = pointer._obj
                target.message = message
                target.wParam = wparam
                return 1

        fake = ServeUser32([(hotkeys_windows.WM_HOTKEY, 1), (hotkeys_windows.WM_HOTKEY, 3)])
        helper = self.helper("test")
        pressed = []
        helper.on_press = pressed.append
        with self.recording(), mock.patch.object(hotkeys_windows, "_user32", return_value=fake), \
                mock.patch.object(media_windows, "_clear_ready"), \
                mock.patch.object(media_windows, "POLL_SECONDS", 0.001), \
                mock.patch.object(media_windows.client, "is_available", return_value=True):
            self.assertEqual(helper.serve(limit=0.15), 0)
        self.assertEqual(pressed, ["play", "previous"])
        self.assertEqual(len(fake.unregistered), len(hotkeys_windows.ACTIONS))
        self.assertEqual(helper.hotkeys.taken, [])


@unittest.skipUnless(WINDOWS, "RegisterHotKey, SendInput and WM_HOTKEY exist only on Windows")
class WindowsRegistrationTest(unittest.TestCase):
    def register_or_skip(self, keys):
        taken = keys.register()
        if len(taken) != len(hotkeys_windows.ACTIONS):
            refused = {hotkeys_windows.SHORTCUTS[name]: keys.errors.get(name)
                       for name in hotkeys_windows.ACTIONS if name not in taken}
            keys.unregister()
            if all(code == 1409 for name, code in keys.errors.items() if name not in taken):
                self.skipTest("another program on this PC holds %s" % refused)
            self.fail("RegisterHotKey refused %s" % refused)
        return taken

    def test_the_seven_shortcuts_register_and_are_let_go_again(self):
        first = hotkeys_windows.HotKeys(lambda name: None)
        self.assertEqual(self.register_or_skip(first), list(hotkeys_windows.ACTIONS))
        try:
            second = hotkeys_windows.HotKeys(lambda name: None)
            taken = second.register()
            try:
                self.assertEqual(taken, [])  # one owner per key while the first helper holds them
                self.assertEqual({name: code for name, code in second.errors.items()}, {
                    name: 1409 for name in hotkeys_windows.ACTIONS})
            finally:
                second.unregister()
        finally:
            first.unregister()
        third = hotkeys_windows.HotKeys(lambda name: None)
        try:
            self.assertEqual(third.register(), list(hotkeys_windows.ACTIONS))  # let go: free to take again
        finally:
            third.unregister()

    def test_a_synthetic_ctrl_alt_shift_chord_arrives_as_wm_hotkey_for_all_seven(self):
        seen = []
        keys = hotkeys_windows.HotKeys(seen.append)
        self.register_or_skip(keys)
        try:
            for action in hotkeys_windows.ACTIONS:
                before = len(seen)
                sent = send_shortcut(action)
                if sent != 8:
                    self.skipTest("SendInput did not accept synthetic input on this desktop (%d of 8 events)" % sent)
                deadline = time.time() + 2.0
                while time.time() < deadline and len(seen) == before:
                    for name in hotkeys_windows.drain(keys):
                        keys.press(name)
                    time.sleep(0.02)
                self.assertEqual(seen[before:], [action], "no WM_HOTKEY for %s" % action)
        finally:
            keys.unregister()


@unittest.skipUnless(WINDOWS, "vc doctor's Windows key lines")
class DoctorTest(unittest.TestCase):
    def doctor(self, **config):
        tmp = tempfile.TemporaryDirectory(prefix="vc-c-doctor-")
        self.addCleanup(tmp.cleanup)
        home = os.path.join(tmp.name, "home")
        os.makedirs(home)
        with open(os.path.join(home, "config.json"), "w", encoding="utf-8") as handle:
            json.dump(config, handle)
        voice = os.path.join(tmp.name, "say-stub.py")
        with open(voice, "w", encoding="utf-8") as handle:
            handle.write("pass\n")
        env = dict(os.environ)
        env.update({"VC_HOME": home, "VC_MEDIA": "0", "VC_SAY": voice, "VC_SAY_LOG": os.path.join(tmp.name, "say.log"),
                    "VC_MIC": os.path.join(tmp.name, "mic.txt")})
        done = subprocess.run([sys.executable, CLI, "doctor"], env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120)
        self.assertNotIn("Traceback", done.stdout + done.stderr)
        return done.stdout

    def test_doctor_names_the_live_shortcuts_and_leaves_the_media_keys_with_windows(self):
        out = self.doctor()
        self.assertIn("info     shortcuts: Ctrl+Alt+Shift with R Play/Pause, Period Stop, Left Arrow Previous "
                      "Sentence, Right Arrow Next Sentence, Up Arrow Faster, Down Arrow Slower, V Voice On or Off" + "\n", out)
        self.assertIn("info     media keys: left to Windows's own media controls, so they are never taken from another player", out)
        self.assertNotIn("media keys: not on Windows yet", out)
        self.assertRegex(out, r"info     key helper: (running|starts with the next reading)")

    def test_with_the_shortcuts_off_doctor_says_so_and_the_media_keys_still_stay_with_windows(self):
        out = self.doctor(media_keys=False)
        self.assertIn("info     shortcuts: off (the media-keys setting)\n", out)
        self.assertNotIn("shortcuts: Ctrl+Alt+Shift", out)
        self.assertIn("info     media keys: left to Windows's own media controls", out)


@unittest.skipUnless(WINDOWS, "the Windows key helper, RegisterHotKey and SendInput")
class RealControllerTest(playback_support.ControllerCase):
    """One helper process, started with the environment of a reading, and a real controller with a stand-in voice."""

    SAY_OPTIONS = dict(playback_support.SAY_OPTIONS, sleep="2")

    def wait_status(self, predicate, timeout=10.0, what="the controller did not reach the state"):
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            last = self.request({"cmd": "status"})
            if predicate(last):
                return last
            time.sleep(0.05)
        self.fail("%s: %r" % (what, last))

    def test_windows_hotkeys_steer_a_real_controller_by_the_macs_rules(self):
        self.enqueue("a", "Alpha one. Alpha two. Alpha three.")
        self.enqueue("b", "Bravo one. Bravo two.")
        playback_support.wait_for(self.say_log, "Alpha one.")
        env = dict(self.env)
        env["VC_MEDIA"] = "1"
        media_log = os.path.join(self.dir, "media.log")
        env["VC_MEDIA_LOG"] = media_log
        helper = platforms.spawn_detached([sys.executable, MEDIA_HELPER], env=env)
        try:
            ready_path = os.path.join(self.home_dir, "media.ready")

            def ready():
                try:
                    with open(ready_path, encoding="utf-8") as handle:
                        return json.load(handle).get("session") == "test"
                except (OSError, ValueError):
                    return False

            if not wait_until(ready, 15):
                self.fail("the key helper did not follow the reading: %r %r" % (read_text(media_log), read_text(ready_path)))
            log = read_text(media_log)
            if "refused" in log:
                self.skipTest("another program on this PC holds a shortcut: %s" % log.strip().splitlines()[-1])
            self.assertIn("HOTKEY Ctrl+Alt+Shift+R registered", log)

            # Play: pause, then continue after the double-press window; twice quickly stops.
            self.assertEqual(send_shortcut("play"), 8)
            self.wait_status(lambda s: s["paused"] and not s["playing"], what="Play did not pause")
            time.sleep(0.6)
            self.assertEqual(send_shortcut("play"), 8)
            self.wait_status(lambda s: s["playing"] and not s["paused"], what="a second Play did not continue")
            time.sleep(0.6)
            self.assertEqual(send_shortcut("play"), 8)
            time.sleep(0.05)
            self.assertEqual(send_shortcut("play"), 8)
            self.wait_status(lambda s: not s["playing"] and not s["paused"], what="two quick Plays did not stop")
            self.assertEqual(self.statuses().get("a"), "interrupted")
            status = self.request({"cmd": "status"})
            self.assertEqual(status["queue"], 0)  # Stop end what plays and drops what waits

            # Next once: one sentence. Next twice quickly: the next paragraph (here, the next reading).
            self.enqueue("c", "Charlie one. Charlie two. Charlie three.")
            self.enqueue("d", "Delta one. Delta two.")
            playback_support.wait_for(self.say_log, "Charlie one.")
            self.wait_status(lambda s: (s["current"] or {}).get("id") == "c", what="the new reading did not start")
            self.assertEqual(send_shortcut("next"), 8)
            self.wait_status(lambda s: (s["current"] or {}).get("id") == "c" and s["sentence"] == 1,
                             what="Next did not step one sentence")
            time.sleep(0.4)  # past the controller's 0.25 s window, so the next press is a fresh gesture
            self.assertEqual(send_shortcut("next"), 8)
            time.sleep(0.05)
            self.assertEqual(send_shortcut("next"), 8)
            self.wait_status(lambda s: (s["current"] or {}).get("id") == "d" and s["sentence"] == 0,
                             what="two quick Nexts did not step a paragraph")
            self.assertEqual(send_shortcut("previous"), 8)
            time.sleep(0.05)
            self.assertEqual(send_shortcut("previous"), 8)
            self.wait_status(lambda s: (s["current"] or {}).get("id") == "c" and s["sentence"] == 0,
                             what="two quick Previouses did not go back a paragraph")

            # Faster and Slower: the setting steps, and the sounding sentence is said again at the new rate.
            config_path = os.path.join(self.home_dir, "config.json")

            def speed():
                try:
                    with open(config_path, encoding="utf-8") as handle:
                        return json.load(handle).get("speed")
                except (OSError, ValueError):
                    return None

            before = read_text(self.say_log).count("Charlie one.")
            self.assertEqual(send_shortcut("faster"), 8)
            self.assertTrue(wait_until(lambda: speed() == 1.1, 8), "Faster did not set 1.1: %r %r" % (speed(), read_text(media_log)))
            self.assertTrue(wait_until(lambda: read_text(self.say_log).count("Charlie one.") > before, 10),
                            "the sounding sentence was not restarted at the new rate: %r" % read_text(media_log))
            before = read_text(self.say_log).count("Charlie one.")
            self.assertEqual(send_shortcut("slower"), 8)
            self.assertTrue(wait_until(lambda: speed() == 1, 8), "Slower did not set 1 again: %r" % speed())
            self.assertTrue(wait_until(lambda: read_text(self.say_log).count("Charlie one.") > before, 10),
                            "the sounding sentence was not restarted at the slower rate")

            # Voice off, and on again: with no shared command in this private home the switch is written silently.
            disabled = os.path.join(self.home_dir, "disabled")
            self.assertEqual(send_shortcut("switch"), 8)
            self.assertTrue(wait_until(lambda: os.path.exists(disabled), 8), read_text(media_log))
            self.assertEqual(send_shortcut("switch"), 8)
            self.assertTrue(wait_until(lambda: not os.path.exists(disabled), 8), read_text(media_log))
            self.assertIn("SWITCH off silently", read_text(media_log))
            self.assertIn("SWITCH on silently", read_text(media_log))
        finally:
            helper.terminate()
            try:
                helper.wait(timeout=5)
            except Exception:
                helper.kill()
                helper.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
