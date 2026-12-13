#!/usr/bin/env python3
"""The key helper is started when a reader front end that answers Play says hello, not only with the first reading.

The helper is the program that catches the media keys and Control-Option-R (keyhelper.py). Nothing here starts
one, a controller or a sound: `Popen` is a stand-in, the Now Playing app is a folder of this test, the front
end's key socket is a stand-in, and whatever needs a home folder has a private one.
"""
import contextlib
import importlib
import io
import json
import os
import plistlib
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
from voice_companion import keyhelper  # noqa: E402

REAL_KEY_HELPER = keyhelper.KeyHelper  # HelloTest puts a stand-in in its place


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
        dbus, service = types.ModuleType("dbus"), types.ModuleType("dbus.service")
        service.Object = type("Object", (), {"__init__": lambda self, *more, **fields: None})
        service.method = lambda *more, **fields: (lambda function: function)
        service.signal = service.method
        dbus.service = service
        loop, glib = types.ModuleType("dbus.mainloop"), types.ModuleType("dbus.mainloop.glib")
        glib.DBusGMainLoop = lambda **fields: None
        gi, repository = types.ModuleType("gi"), types.ModuleType("gi.repository")
        repository.GLib = mock.Mock()
        modules = {"dbus": dbus, "dbus.service": service, "dbus.mainloop": loop, "dbus.mainloop.glib": glib,
                   "gi": gi, "gi.repository": repository}
        sys.modules.pop("voice_companion.media_linux", None)
        self.addCleanup(sys.modules.pop, "voice_companion.media_linux", None)
        with mock.patch.dict(sys.modules, modules):
            return importlib.import_module("voice_companion.media_linux")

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


if __name__ == "__main__":
    unittest.main()
