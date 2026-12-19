#!/usr/bin/env python3
"""The key helper is started when a reader front end that answers Play says hello, not only with the first reading.
And a Play it catches where no controller runs goes to that front end, so that the first press is not lost.

The helper is the program that catches the media keys and Control-Option-R (keyhelper.py). Nothing here starts
one, a controller or a sound: `Popen` is a stand-in, the Now Playing app is a folder of this test, the front
end's key socket is a stand-in (or a socket of this test), the helpers' libraries are stand-ins, and whatever
needs a home folder has a private one.
"""
import contextlib
import importlib
import io
import json
import os
import plistlib
import socket
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from voice_companion import bridge  # noqa: E402
from voice_companion import client  # noqa: E402
from voice_companion import keyhelper  # noqa: E402
from voice_companion import readers  # noqa: E402
from voice_companion import sounding  # noqa: E402
from voice_companion import state  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the media helpers,
# loaded by name.
REACHES = ["voice_companion/media.py", "voice_companion/media_linux.py", "voice_companion/media_windows.py"]

REAL_KEY_HELPER = keyhelper.KeyHelper  # HelloTest puts a stand-in in its place


def loaded(test, name, stubs):
    """The module voice_companion.NAME, loaded while `stubs` stand in for the libraries that only a desktop has."""
    full = "voice_companion." + name
    sys.modules.pop(full, None)
    test.addCleanup(sys.modules.pop, full, None)
    with mock.patch.dict(sys.modules, stubs):
        return importlib.import_module(full)


def dbus_stubs():
    dbus, service = types.ModuleType("dbus"), types.ModuleType("dbus.service")
    service.Object = type("Object", (), {"__init__": lambda self, *more, **fields: None})
    service.method = lambda *more, **fields: (lambda function: function)
    service.signal = service.method
    dbus.service = service
    loop, glib = types.ModuleType("dbus.mainloop"), types.ModuleType("dbus.mainloop.glib")
    glib.DBusGMainLoop = lambda **fields: None
    gi, repository = types.ModuleType("gi"), types.ModuleType("gi.repository")
    repository.GLib = mock.Mock()
    return {"dbus": dbus, "dbus.service": service, "dbus.mainloop": loop, "dbus.mainloop.glib": glib,
            "gi": gi, "gi.repository": repository}


def bundle(folder, version=2):
    """A Now Playing app of this test: a version, and the program that the controller makes runnable."""
    os.makedirs(os.path.join(folder, "Contents", "MacOS"), exist_ok=True)
    with open(os.path.join(folder, "Contents", "Info.plist"), "wb") as handle:
        plistlib.dump({"CFBundleVersion": str(version)}, handle)
    program = os.path.join(folder, "Contents", "MacOS", "VoiceCompanionMedia")
    with open(program, "w", encoding="utf-8") as handle:
        handle.write("#!/bin/sh\n")
    os.chmod(program, 0o644)


class KeyHelperCase(unittest.TestCase):
    """A KeyHelper that can reach nothing: no process, no home folder, no `vc` shim, no setting file."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.source = os.path.join(self.dir, "source", "VoiceCompanionMedia.app")
        self.target = os.path.join(self.dir, "home", "VoiceCompanionMedia.app")
        bundle(self.source)
        self.launched = []  # the argv of every process that was started
        self.platform = types.SimpleNamespace(platform="darwin", executable="/usr/bin/python3", path=sys.path)
        self.config = {}
        self.running = None  # the process number of a helper that runs
        self.shims = []
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(mock.patch.dict(os.environ))
        for name in ("VC_MEDIA", "VC_MEDIA_APP"):
            os.environ.pop(name, None)
        stack.enter_context(mock.patch.object(keyhelper, "MEDIA_APP_SOURCE", self.source))
        stack.enter_context(mock.patch.object(keyhelper, "MEDIA_APP", self.target))
        stack.enter_context(mock.patch.object(keyhelper, "LSREGISTER", os.path.join(self.dir, "no-such-lsregister")))
        stack.enter_context(mock.patch.object(keyhelper, "sys", self.platform))
        stack.enter_context(mock.patch.object(keyhelper.subprocess, "Popen", side_effect=self.popen))
        stack.enter_context(mock.patch.object(keyhelper.state, "media_helper_pid", side_effect=lambda: self.running))
        stack.enter_context(mock.patch.object(keyhelper.state, "load_config", side_effect=lambda: self.config))
        stack.enter_context(mock.patch.object(keyhelper.state, "ensure_cli_shim", side_effect=lambda: self.shims.append(1)))

    def tearDown(self):
        self.tmp.cleanup()

    def popen(self, argv, **kwargs):
        self.launched.append(list(argv))
        return mock.Mock(name="process")


class StartTest(KeyHelperCase):
    def test_on_a_mac_the_app_is_put_in_place_and_opened_once_and_not_again_within_a_minute(self):
        helper = keyhelper.KeyHelper()
        self.assertTrue(helper.start())
        self.assertEqual(self.launched, [["/usr/bin/open", "-g", "-a", self.target]])
        self.assertTrue(os.access(os.path.join(self.target, "Contents", "MacOS", "VoiceCompanionMedia"), os.X_OK))
        self.assertEqual((helper.app, len(self.shims)), (True, 1))  # the app starts the helper through the `vc` shim
        self.assertFalse(helper.start())  # the helper takes a moment to come up: it is not asked for again
        self.assertEqual(len(self.launched), 1)
        helper.tried = helper.checked = 0.0  # a minute later, and it still does not run
        self.assertTrue(helper.start())
        self.assertEqual(len(self.launched), 2)

    def test_on_linux_the_player_is_started_and_the_app_is_not_touched(self):
        self.platform.platform = "linux"
        helper = keyhelper.KeyHelper()
        self.assertTrue(helper.start())
        self.assertEqual(self.launched, [["/usr/bin/python3", keyhelper.MEDIA_LINUX_HELPER]])
        self.assertEqual((helper.app, os.path.exists(self.target), self.shims), (False, False, []))
        self.assertFalse(helper.start())
        self.assertEqual(len(self.launched), 1)

    def test_on_windows_the_shortcut_helper_starts_detached_for_the_desktop_and_outlives_the_controller(self):
        self.platform.platform = "win32"
        spawned = []

        def spawn(argv, **kwargs):
            spawned.append(list(argv))
            return mock.Mock(name="process")

        with mock.patch.object(keyhelper.platforms, "spawn_detached", side_effect=spawn):
            helper = keyhelper.KeyHelper("s-one")  # the Windows helper is the machine's one shared helper
            self.assertTrue(helper.start())
            self.assertEqual(spawned, [[self.platform.executable, keyhelper.MEDIA_WINDOWS_HELPER]])
            self.assertFalse(helper.start())  # tried a moment ago: not launched again at once
            self.assertEqual(len(spawned), 1)
            self.assertFalse(os.path.exists(self.target))  # no Mac bundle work
            helper.release()  # the desktop's helper stays when the controller that asked for it ends
            helper.proc.terminate.assert_not_called()
        os.environ["VC_MEDIA"] = "0"
        with mock.patch.object(keyhelper.platforms, "spawn_detached", side_effect=spawn):
            self.assertFalse(keyhelper.KeyHelper().start())
        self.assertEqual(len(spawned), 1)

    def test_a_windows_launch_that_fails_is_no_error(self):
        self.platform.platform = "win32"
        with mock.patch.object(keyhelper.platforms, "spawn_detached", side_effect=OSError("no python")):
            helper = keyhelper.KeyHelper()
            self.assertFalse(helper.start())
            self.assertIsNone(helper.proc)

    def test_a_bare_helper_on_a_mac_follows_the_session_it_was_made_for_and_the_shared_one_follows_the_keys(self):
        for session, expected in (("s-one", ["--session", "s-one"]), (None, [])):
            self.launched.clear()
            with mock.patch.object(keyhelper, "MEDIA_APP", os.path.join(self.dir, "no-app")), \
                    mock.patch.object(keyhelper, "MEDIA_APP_SOURCE", os.path.join(self.dir, "no-source")):
                self.assertTrue(keyhelper.KeyHelper(session).start())
            self.assertEqual(self.launched, [["/usr/bin/python3", keyhelper.MEDIA_HELPER] + expected])

    def test_nothing_is_started_with_vc_media_0_with_the_setting_off_or_with_a_helper_that_runs(self):
        os.environ["VC_MEDIA"] = "0"
        self.assertFalse(keyhelper.KeyHelper().start())
        del os.environ["VC_MEDIA"]
        self.config = {"media_keys": False}
        self.assertFalse(keyhelper.KeyHelper().start())
        self.config = {}
        self.running = 4242
        with mock.patch.object(keyhelper.state, "read_json", return_value={"root": None}):
            self.assertFalse(keyhelper.KeyHelper().start())
        self.assertEqual(self.launched, [])

    def test_a_helper_of_a_copy_that_no_longer_answers_is_stopped_and_the_one_that_answers_starts_it(self):
        self.running = 4242
        stopped = []
        with mock.patch.object(keyhelper.state, "read_json", return_value={"root": "/another/copy"}), \
                mock.patch.object(keyhelper.state, "answering_root", return_value="/this/copy"), \
                mock.patch.object(keyhelper.state, "terminate", side_effect=stopped.append):
            self.assertTrue(keyhelper.KeyHelper().start())
        self.assertEqual((stopped, len(self.launched)), ([4242], 1))

    def test_a_bare_helper_is_stopped_with_its_owner_and_the_app_is_left_running(self):
        bare, app = keyhelper.KeyHelper(), keyhelper.KeyHelper()
        bare.proc, app.proc, app.app = mock.Mock(), mock.Mock(), True
        for helper in (bare, app):
            helper.collect()
            helper.release()
        self.assertEqual((bare.proc.terminate.call_count, bare.proc.poll.call_count), (1, 0))
        self.assertEqual((app.proc.terminate.call_count, app.proc.poll.call_count), (0, 1))  # `open` is collected

    def test_a_launch_that_fails_is_no_error_and_is_not_repeated_at_once(self):
        with mock.patch.object(keyhelper.subprocess, "Popen", side_effect=OSError("no such program")) as popen:
            helper = keyhelper.KeyHelper()
            self.assertFalse(helper.start())
            self.assertFalse(helper.start())
        self.assertEqual(popen.call_count, 1)


class ControllerTest(unittest.TestCase):
    def test_a_controller_starts_it_with_the_first_sentence_through_the_same_object(self):
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run(support.python(
                "from unittest import mock",
                "from voice_companion import controller, keyhelper",
                "c = controller.Controller('unit')",
                "with mock.patch.object(keyhelper.KeyHelper, 'start') as start:",
                "    c._spawn_media()",
                "print(isinstance(c.helper, keyhelper.KeyHelper), c.helper.session, start.call_count)"),
                env=support.env_for(folder), capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "True unit 1"), done.stderr)


class FakeListener:
    """What readers.Listener is to a bridge, without a socket or an entry in a home folder."""

    def __init__(self, keys, client_name=None):
        self.keys = tuple(keys)

    def close(self):
        pass

    def fileno(self):
        return -1


class HelloTest(unittest.TestCase):
    """A hello that names `keys` asks for the helper, after its answer; nothing else does."""

    def setUp(self):
        self.order = []
        self.asked = []
        outer = self

        class Helper:
            def start(self):
                outer.asked.append(1)
                outer.order.append("helper")
                return True

        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(mock.patch.object(bridge.readers, "Listener", FakeListener))
        stack.enter_context(mock.patch.object(bridge.state, "load_config", return_value={}))
        stack.enter_context(mock.patch.object(bridge.keyhelper, "KeyHelper", Helper))
        self.unit = bridge.Bridge(lambda event: self.order.append(event["event"]))

    def hello(self, **fields):
        with contextlib.redirect_stderr(io.StringIO()) as written:
            self.unit.handle(json.dumps(dict({"cmd": "hello", "client": "test"}, **fields)).encode("utf-8"))
        return written.getvalue()

    def test_a_hello_that_names_keys_asks_for_the_helper_after_it_has_answered(self):
        self.hello(keys=["play"])
        self.assertEqual(self.order, ["hello", "helper"])

    def test_a_hello_that_names_no_key_it_takes_asks_for_nothing(self):
        for fields in ({}, {"keys": []}, {"keys": ["eject"]}, {"keys": "play"}, {"keys": None}):
            self.hello(**fields)
        self.assertEqual((self.asked, self.order), ([], ["hello"] * 5))
        self.assertIsNone(self.unit.key_helper)

    def test_the_same_keys_again_do_not_ask_again(self):
        self.hello(keys=["play"])
        self.hello(keys=["play", "eject"])
        self.assertEqual(self.asked, [1])

    def test_a_front_end_that_cannot_be_listened_to_is_not_waited_for_at_all(self):
        with mock.patch.object(bridge.readers, "Listener", side_effect=OSError("no socket")):
            written = self.hello(keys=["play"])
        self.assertEqual((self.asked, self.order), ([], ["hello"]))
        self.assertIn("cannot listen for keys", written)

    def test_a_helper_that_cannot_be_started_is_no_reason_to_refuse_the_hello(self):
        with mock.patch.object(bridge.keyhelper, "KeyHelper", side_effect=RuntimeError("boom")):
            written = self.hello(keys=["play"])
        self.assertEqual(self.order, ["hello"])  # no error event: the keys work once something has been read
        self.assertIn("the key helper was not started: RuntimeError: boom", written)

    def test_the_helper_is_launched_once_however_often_the_front_end_says_hello(self):
        # With the real KeyHelper and a stand-in for the process it starts, as it would be on a Mac.
        launched = []
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        source = os.path.join(tmp.name, "source", "VoiceCompanionMedia.app")
        bundle(source)
        with mock.patch.object(bridge.keyhelper, "KeyHelper", REAL_KEY_HELPER), \
                mock.patch.dict(os.environ), \
                mock.patch.object(keyhelper, "MEDIA_APP_SOURCE", source), \
                mock.patch.object(keyhelper, "MEDIA_APP", os.path.join(tmp.name, "home", "VoiceCompanionMedia.app")), \
                mock.patch.object(keyhelper, "LSREGISTER", os.path.join(tmp.name, "none")), \
                mock.patch.object(keyhelper, "sys", types.SimpleNamespace(platform="darwin", executable="python3")), \
                mock.patch.object(keyhelper.state, "media_helper_pid", return_value=None), \
                mock.patch.object(keyhelper.state, "load_config", return_value={}), \
                mock.patch.object(keyhelper.state, "ensure_cli_shim"), \
                mock.patch.object(keyhelper.subprocess, "Popen", side_effect=lambda argv, **k: launched.append(argv)):
            os.environ.pop("VC_MEDIA", None)
            os.environ.pop("VC_MEDIA_APP", None)
            self.hello(keys=["play"])
            self.hello(keys=["play"])
            self.hello()  # keys taken back
            self.hello(keys=["play"])  # and named again: asked, but the helper is not started a second time
        self.assertEqual(len(launched), 1)
        self.assertEqual(launched[0][:3], ["/usr/bin/open", "-g", "-a"])


class LinuxHelperTest(unittest.TestCase):
    """The shared MPRIS player stays without a controller; one made for a session leaves when that controller has gone."""

    def load(self):
        return loaded(self, "media_linux", dbus_stubs())

    def polls(self, module, helper, times):
        helper.loop = mock.Mock()
        helper.publish = lambda: None
        answers = []
        with mock.patch.object(module.client, "is_available", return_value=False), \
                mock.patch.object(module, "_clear_ready"), mock.patch.object(module, "_log"):
            for _ in range(times):
                helper.last_alive_check = 0.0  # every look is a new one, however fast the test goes
                answers.append(helper.poll())
        return answers, helper.loop.quit.call_count

    def test_the_shared_player_stays_though_no_controller_answers(self):
        module = self.load()
        answers, quits = self.polls(module, module.Helper(), module.DEAD_CHECKS * 3)
        self.assertEqual((set(answers), quits), ({True}, 0))

    def test_a_player_made_for_one_session_leaves_when_its_controller_has_gone(self):
        module = self.load()
        answers, quits = self.polls(module, module.Helper("s-one"), module.DEAD_CHECKS)
        self.assertEqual((answers[-1], quits), (False, 1))
        self.assertEqual(set(answers[:-1]), {True})


class LinuxKeysFollowTest(unittest.TestCase):
    """The shared MPRIS player acts on the session the keys act on (sounding.key_session), as the Mac helper does.

    The state folder is one of this test: the pin, the session that read last and what a controller says of its
    session are files in it, and the process of this test stands for every controller that runs. Nothing is started.
    """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.answering = set()  # the sessions whose controller answers
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(mock.patch.object(state, "VC_HOME", self.dir))
        for name, leaf in (("CONTROL_DIR", "control"), ("CURRENT", "current"), ("KEYS_PIN", "keys-session"),
                           ("MEDIA_READY", "media.ready")):
            stack.enter_context(mock.patch.object(state, name, os.path.join(self.dir, leaf)))
        stack.enter_context(mock.patch.object(sounding, "LOCK", os.path.join(self.dir, "voice.lock")))
        self.module = loaded(self, "media_linux", dbus_stubs())
        stack.enter_context(mock.patch.object(self.module, "_log"))
        stack.enter_context(mock.patch.object(
            self.module.client, "is_available", side_effect=lambda session: session in self.answering))
        self.helper = self.module.Helper()
        self.helper.loop = mock.Mock()

    def controller(self, session, reading):
        """A controller that runs for `session` and says its reading `reading`: "playing", "paused" or "stopped"."""
        os.makedirs(state.CONTROL_DIR, exist_ok=True)
        with open(state.pid_path(session), "w", encoding="utf-8") as handle:
            handle.write(str(os.getpid()))
        state.write_json(state.media_path(session), {"state": reading})
        voice = {"session": session, "pid": os.getpid(), "since": 0} if reading == "playing" else {}
        state.write_json(sounding.LOCK, voice)  # the lock file says who has the voice, or that nobody has
        self.answering.add(session)

    def acts_on(self):
        """The session the player acts on now, and that is the one the rule names."""
        self.helper.refresh_session()
        self.assertEqual(self.helper.session, sounding.key_session())
        return self.helper.session

    def polls(self, times):
        """`times` looks of the player at its controller, each a new one however fast the test goes."""
        for _ in range(times):
            self.helper.last_alive_check = 0.0
            self.assertTrue(self.helper.poll())  # the shared player never leaves

    def test_the_player_acts_on_the_pin_before_the_session_that_read_last(self):
        state.set_current("bravo")
        self.assertEqual(self.acts_on(), "bravo")  # nothing pinned: the last reading
        state.set_keys_pin("alpha")
        self.assertEqual(self.acts_on(), "alpha")

    def test_what_sounds_or_is_paused_comes_before_the_pin_and_the_pin_is_back_when_it_is_over(self):
        state.set_keys_pin("alpha")
        state.set_current("bravo")
        self.controller("bravo", "playing")
        self.assertEqual(self.acts_on(), "bravo")
        self.controller("bravo", "paused")
        self.assertEqual(self.acts_on(), "bravo")  # paused where the keys act: still that session
        self.controller("bravo", "stopped")
        self.assertEqual(self.acts_on(), "alpha")
        self.controller("charlie", "playing")  # a session that is not the last one, with the voice
        self.assertEqual(self.acts_on(), "charlie")

    def test_a_pin_whose_session_has_no_controller_is_dropped_after_five_looks_and_the_keys_follow_the_last_reading(self):
        state.set_keys_pin("alpha")
        state.set_current("bravo")
        self.polls(self.module.DEAD_CHECKS - 1)
        self.assertEqual((state.keys_pin(), self.helper.session), ("alpha", "alpha"))  # not yet
        self.polls(1)
        self.assertIsNone(state.keys_pin())
        self.assertEqual(self.acts_on(), "bravo")
        self.assertEqual(self.helper.loop.quit.call_count, 0)
        self.polls(self.module.DEAD_CHECKS * 2)  # nothing is pinned any more, so there is nothing more to drop
        self.assertEqual((state.keys_pin(), state.current_session()), (None, "bravo"))

    def test_a_pin_whose_session_has_a_controller_stays(self):
        state.set_keys_pin("alpha")
        self.controller("alpha", "stopped")
        self.polls(self.module.DEAD_CHECKS * 3)
        self.assertEqual((state.keys_pin(), self.acts_on()), ("alpha", "alpha"))

    def test_a_pin_stays_while_another_session_is_read_and_goes_when_it_is_over_and_the_pin_has_no_controller(self):
        state.set_keys_pin("alpha")
        self.controller("bravo", "playing")
        self.polls(self.module.DEAD_CHECKS * 2)
        self.assertEqual(state.keys_pin(), "alpha")  # the keys are on bravo, whose controller answers
        self.answering.discard("bravo")  # a controller that does not answer is not the pin's
        self.polls(self.module.DEAD_CHECKS * 2)
        self.assertEqual(state.keys_pin(), "alpha")
        self.controller("bravo", "stopped")
        self.answering.discard("bravo")
        self.polls(self.module.DEAD_CHECKS)  # now the keys are on alpha, which has none
        self.assertIsNone(state.keys_pin())


class PlayWithoutControllerTest(unittest.TestCase):
    """The first press of Play after a login: no controller runs, and the key helper hands the press to the front end.

    Both helpers are loaded with stand-ins for AppKit, MediaPlayer and dbus, and are never started. The front end is
    a real key socket of this test (readers.Listener). The sockets of the controllers are in a folder of this test,
    where nobody listens unless a test says so, so the real client meets what it meets when no controller runs.
    """

    SESSION = "key-session"
    # What a press is, on a Mac and on Linux; "shortcut" is Control-Option-R. And what the controller is told for it.
    PLAYS = (("mac", "play"), ("mac", "toggle"), ("mac", "shortcut"), ("linux", "play"), ("linux", "toggle"))
    TOLD = {"play": "resume", "toggle": "toggle", "shortcut": "toggle"}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.control = os.path.join(tmp.name, "control")
        os.makedirs(self.control)
        self.disabled = False
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(mock.patch.object(readers, "DIR", os.path.join(tmp.name, "readers")))
        self.stack.enter_context(mock.patch.object(state, "is_disabled", side_effect=lambda: self.disabled))
        self.stack.enter_context(mock.patch.object(
            state, "socket_path", side_effect=lambda session: os.path.join(self.control, session + ".sock")))

    def front_end(self):
        """A reader front end that answers Play: the key socket of its bridge, and the entry that says where it is."""
        listener = readers.Listener(("play",), "test")
        self.addCleanup(listener.close)
        return listener

    def helper(self, platform, session=SESSION):
        """A key helper made for `session`, and its keys as a user presses them. Its log is not written."""
        if platform == "mac":
            module = loaded(self, "media", {"AppKit": mock.MagicMock(), "MediaPlayer": mock.MagicMock()})
            unit = module.MediaHelper.__new__(module.MediaHelper)  # not __init__: that registers with the system
            unit.session, unit.follow_current, unit.last_toggle = session, False, 0.0
            keys = {"play": lambda: unit._play(None), "toggle": lambda: unit._toggle(None),
                    "shortcut": lambda: unit._hot_pressed("play"), "pause": lambda: unit._pause(None),
                    "next": lambda: unit._next(None), "previous": lambda: unit._previous(None)}
        else:
            module = loaded(self, "media_linux", dbus_stubs())
            unit = module.Helper(session)
            player = module.Player(None, unit)
            keys = {"play": player.Play, "toggle": player.PlayPause, "pause": player.Pause, "next": player.Next,
                    "previous": player.Previous, "stop": player.Stop}
        self.stack.enter_context(mock.patch.object(module, "_log"))
        self.stack.enter_context(mock.patch.object(module, "GESTURE_WINDOW", 3600.0))  # two presses are a double one
        return types.SimpleNamespace(unit=unit, **keys)

    def test_play_with_no_controller_reaches_the_front_end_once(self):
        front = self.front_end()
        for platform, key in self.PLAYS:
            with self.subTest(platform=platform, key=key):
                getattr(self.helper(platform), key)()
                self.assertEqual(front.take(), [("play", self.SESSION)])

    def test_a_socket_that_nobody_listens_on_is_no_controller_either(self):
        from voice_companion import platforms
        stale_path = os.path.join(self.control, self.SESSION + ".sock")
        if platforms.IS_WINDOWS:
            stale = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            platforms.bind_endpoint(stale, stale_path)  # an endpoint file that names a port nobody listens on
            stale.close()
        else:
            stale = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            stale.bind(stale_path)
            stale.close()  # what a controller that was killed leaves behind: the file, and nobody
        front = self.front_end()
        for platform in ("mac", "linux"):
            self.helper(platform).play()
        self.assertEqual(front.take(), [("play", self.SESSION)] * 2)

    def test_with_no_session_to_send_to_the_front_end_is_asked_just_the_same(self):
        front = self.front_end()
        for platform in ("mac", "linux"):
            press = self.helper(platform)
            press.unit.session = None
            press.play()
        self.assertEqual(front.take(), [("play", None)] * 2)

    def test_with_a_controller_nothing_changes(self):
        front = self.front_end()
        with mock.patch.object(client, "command", return_value={"ok": True}) as told:
            for platform, key in self.PLAYS:
                with self.subTest(platform=platform, key=key):
                    getattr(self.helper(platform), key)()
                    self.assertEqual(told.call_args, mock.call(self.SESSION, self.TOLD[key]))
        self.assertEqual((told.call_count, front.take()), (len(self.PLAYS), []))

    def test_a_controller_that_is_slow_or_of_another_version_is_still_a_controller(self):
        front = self.front_end()
        for answer in ({"side_effect": socket.timeout("timed out")},
                       {"return_value": {"ok": False, "error": "version"}}):
            with mock.patch.object(client, "command", **answer):
                for platform in ("mac", "linux"):
                    self.helper(platform).play()
        self.assertEqual(front.take(), [])

    def test_with_no_front_end_nothing_happens_and_nothing_is_raised(self):
        self.assertEqual(readers.entries("play"), [])
        for platform, key in self.PLAYS:
            getattr(self.helper(platform), key)()
        self.assertEqual(os.listdir(self.control), [])  # and no controller was started to hear a key

    def test_with_the_voice_off_nothing_is_handed_over(self):
        front = self.front_end()
        self.disabled = True
        for platform, key in self.PLAYS:
            getattr(self.helper(platform), key)()
        self.assertEqual(front.take(), [])

    def test_the_other_keys_and_a_double_press_have_nothing_to_act_on(self):
        front = self.front_end()
        for platform in ("mac", "linux"):
            press = self.helper(platform)
            press.pause()
            press.next()
            press.previous()
        self.helper("linux").stop()
        self.assertEqual(front.take(), [])
        for platform in ("mac", "linux"):
            press = self.helper(platform)
            press.toggle()
            press.toggle()  # quickly again: that is Stop, and nothing plays
        self.assertEqual(front.take(), [("play", self.SESSION)] * 2)  # one for each helper, not two

    def test_hand_over_says_whether_a_front_end_took_the_key(self):
        self.assertFalse(readers.hand_over("toggle", self.SESSION))  # nobody listens
        front = self.front_end()
        commands = ("resume", "toggle", "pause", "next", "previous", "interrupt")
        self.assertEqual([readers.hand_over(command, self.SESSION) for command in commands],
                         [True, True, False, False, False, False])
        self.assertEqual(front.take(), [("play", self.SESSION)] * 2)

    def test_the_first_press_after_a_login_goes_to_the_front_end_and_a_pass_ends_it_there(self):
        events = []
        with mock.patch.object(bridge.state, "load_config", return_value={}), \
                mock.patch.object(bridge.keyhelper, "KeyHelper"):
            unit = bridge.Bridge(events.append)
            self.addCleanup(unit.stop_listening)
            unit.handle(b'{"cmd":"hello","client":"test","keys":["play"]}')
        self.assertEqual([event["event"] for event in events], ["hello"])
        self.helper("mac").play()  # no controller runs: the key helper hands the press to the bridge's socket
        unit._keys()
        self.assertEqual(events[1:], [{"event": "play"}])
        unit.handle(b'{"cmd":"pass"}')  # the front end finds nothing selected, and there is no controller to tell
        self.assertEqual(events[1:], [{"event": "play"}])
        self.assertEqual(os.listdir(self.control), [])  # and none was started


if __name__ == "__main__":
    unittest.main()
