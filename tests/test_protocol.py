#!/usr/bin/env python3
"""A copy never sends commands to a controller or a server that may misread them.

A stand-in plays the part of a controller (or an engine server) from another
copy of the engine: it holds the lock and the socket the way a real one does,
says what the test tells it to say to `ping`, and writes down every command it
receives. The tests check what it was and was not sent.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from voice_companion import protocol  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the controllers, servers and
# commands of two copies.
REACHES = ["voice_companion"]

# argv: kind (controller or engine), name, protocol ("none" for a version that has no number),
# seconds to leave after `retire`, seconds to answer `ping` after, log file
OTHER = r'''
import fcntl, json, os, select, socket, sys, time
sys.path.insert(0, %(root)r)
from voice_companion import engines, state
kind, name, number, delay, ping_delay, log = sys.argv[1:7]
path = state.socket_path(name) if kind == "controller" else engines.socket_path(name)
os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
lock = open(path + ".lock", "a+")
fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
try:
    os.unlink(path)
except OSError:
    pass
server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
server.bind(path)
server.listen(8)
if kind == "controller":
    with open(state.pid_path(name), "w") as handle:
        handle.write(str(os.getpid()))
open(log + ".ready", "w").close()
leave_at = None
while leave_at is None or time.time() < leave_at:
    ready, _, _ = select.select([server], [], [], 0.05)
    if not ready:
        continue
    conn, _ = server.accept()
    data = b""
    while not data.endswith(b"\n"):
        chunk = conn.recv(65536)
        if not chunk:
            break
        data += chunk
    if not data.strip():
        conn.close()
        continue
    command = json.loads(data.decode("utf-8")).get("cmd")
    with open(log, "a") as handle:
        handle.write(command + "\n")
    if command == "ping":
        time.sleep(float(ping_delay))
        answer = {"ok": True, "session": name, "engine": name, "version": "other", "root": "/elsewhere"}
        if number != "none":
            answer["protocol"] = int(number)
    elif command == "retire":
        leave_at = time.time() + float(delay)
        answer = {"ok": True, "busy": float(delay) > 0}
    elif command == "shutdown":
        leave_at = time.time()
        answer = {"ok": True}
    else:
        answer = {"ok": True, "misread": command}
    try:
        conn.sendall((json.dumps(answer) + "\n").encode("utf-8"))
    except OSError:
        pass  # the asker stopped waiting; whatever it sends next is still taken and written down
    conn.close()
for leftover in (path, state.pid_path(name)):
    try:
        os.unlink(leftover)
    except OSError:
        pass
'''


class OtherCopyCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        support.write_executable(os.path.join(self.dir, "say-stub"), support.STUB_SAY)
        self.env = support.env_for(self.dir)
        self.env.update({"VC_FAKE_ENGINE": "1", "VC_ENGINE_IDLE": "30", "VC_ENGINE_RETIRE_QUIET": "0.3"})
        self.log = os.path.join(self.dir, "other.log")
        self.script = os.path.join(self.dir, "other.py")
        with open(self.script, "w", encoding="utf-8") as handle:
            handle.write(OTHER % {"root": ROOT})
        self.others = []

    def tearDown(self):
        for proc in self.others:
            proc.kill()
            proc.wait(timeout=5)
        subprocess.run(support.python("from voice_companion import client, engines\nclient.shutdown_all()\nengines.stop_all('shutdown')"),
                       env=self.env, capture_output=True, timeout=30)
        support.stop_controllers(self.dir)
        self.tmp.cleanup()

    def start_other(self, kind="controller", name="s1", number="99", delay=0, ping_delay=0):
        proc = subprocess.Popen([sys.executable, self.script, kind, name, str(number), str(delay), str(ping_delay), self.log],
                                env=self.env, stdin=subprocess.DEVNULL)
        self.others.append(proc)
        self.assertTrue(support.wait_until(lambda: os.path.exists(self.log + ".ready")))
        return proc

    def received(self):
        try:
            return support.read(self.log).split()
        except OSError:
            return []

    def run_py(self, *code):
        done = subprocess.run(support.python(*code), env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()


class ControlSocketTest(OtherCopyCase):
    def test_a_controller_says_which_version_it_speaks(self):
        out = self.run_py(
            "import json, os\n"
            "from voice_companion import client, controller, state\n"
            "print(json.dumps(client.enqueue('mine', 'Hello there.', 'r1', 'Test Voice', 200)))\n"
            "print(json.dumps(client.probe('mine')))\n"
            "print(json.dumps(client.command('mine', 'status')))\n"
            "print(state.ENGINE_ROOT)\n"
        ).splitlines()
        self.assertTrue(json.loads(out[0])["ok"])
        ping, status = json.loads(out[1]), json.loads(out[2])
        for answer in (ping, status):
            self.assertEqual(answer["protocol"], protocol.CONTROL)
            self.assertEqual(answer["root"], out[3])
            self.assertRegex(answer["version"], r"^\d+\.\d+")
        self.assertEqual(ping["session"], "mine")

    def test_a_controller_of_another_protocol_is_asked_to_retire_and_replaced(self):
        self.start_other(number=99)
        out = json.loads(self.run_py(
            "import json\n"
            "from voice_companion import client\n"
            "result = client.enqueue('s1', 'A reading for the new controller.', 'r1', 'Test Voice', 200)\n"
            "print(json.dumps([result, client.probe('s1')]))"
        ))
        self.assertTrue(out[0]["ok"], out)
        self.assertEqual(out[1]["protocol"], protocol.CONTROL)
        # It was asked who it is and to leave. It was never sent the reading.
        self.assertEqual(set(self.received()), {"ping", "retire"})
        support.wait_for(os.path.join(self.dir, "say.log"), "A reading for the new controller.")

    def test_a_controller_with_no_number_is_one_of_another_version_too(self):
        self.start_other(number="none")
        out = json.loads(self.run_py(
            "import json\n"
            "from voice_companion import client\n"
            "print(json.dumps(client.enqueue('s1', 'Hello after an old one.', 'r1', 'Test Voice', 200)))"
        ))
        self.assertTrue(out["ok"], out)
        self.assertEqual(set(self.received()), {"ping", "retire"})
        support.wait_for(os.path.join(self.dir, "say.log"), "Hello after an old one.")

    def test_a_controller_from_before_cues_is_asked_to_leave_and_the_cues_are_said_by_ours(self):
        # Number 1 takes `segments` without a word, reads `text` and says no cue. Nothing replaced it
        # while the number was the same, so the number is 2 and it is asked to leave.
        self.start_other(number=1)
        out = json.loads(self.run_py(
            "import json\n"
            "from voice_companion import client\n"
            "segments = [{'text': 'The table is below.'}, {'text': 'Table on screen.', 'cue': True},\n"
            "            {'text': 'The next point follows.'}]\n"
            "text = 'The table is below. The next point follows.'\n"
            "result = client.enqueue('s1', text, 'r1', 'Test Voice', 200, segments=segments)\n"
            "print(json.dumps([result, client.probe('s1')]))"
        ))
        self.assertTrue(out[0]["ok"], out)
        self.assertEqual(out[1]["protocol"], protocol.CONTROL)
        self.assertEqual(set(self.received()), {"ping", "retire"})  # it was never sent the reading
        log = os.path.join(self.dir, "say.log")
        support.wait_for(log, "The next point follows.")
        lines = support.read(log).split("\n")
        said = [number for number, line in enumerate(lines) if "Table on screen." in line]
        self.assertEqual(len(said), 1, lines)
        self.assertEqual(lines[said[0] - 1], "200")  # the label is said at the rate of the text, 200

    def test_the_reading_waits_while_the_other_controller_finishes(self):
        self.start_other(number=99, delay=1.5)
        began = time.time()
        out = json.loads(self.run_py(
            "import json\n"
            "from voice_companion import client\n"
            "print(json.dumps(client.enqueue('s1', 'Read after the other one.', 'r1', 'Test Voice', 200)))"
        ))
        self.assertTrue(out["ok"], out)
        self.assertGreaterEqual(time.time() - began, 1.4)
        self.assertEqual(set(self.received()), {"ping", "retire"})

    def test_when_it_cannot_wait_nothing_is_sent_and_it_says_so(self):
        self.start_other(number=99, delay=30)
        out = json.loads(self.run_py(
            "import json\n"
            "from voice_companion import client, say\n"
            "client.PATIENCE = 0.6\n"
            "result = client.enqueue('s1', 'Too impatient.', 'r1', 'Test Voice', 200)\n"
            "print(json.dumps([result, say.target_session()]))"
        ))
        result = out[0]
        self.assertFalse(result["ok"])
        self.assertIs(result["sent"], False)
        self.assertIn("another version", result["error"])
        self.assertEqual(set(self.received()), {"ping", "retire"})

    def test_commands_are_not_sent_to_a_controller_of_another_version(self):
        self.start_other(number=99)
        out = json.loads(self.run_py(
            "import json\n"
            "from voice_companion import client\n"
            "print(json.dumps([client.command('s1', name) for name in ('pause', 'status', 'next', 'history', 'replay')]))"
        ))
        for answer in out:
            self.assertEqual((answer["ok"], answer["error"]), (False, "version"))
            self.assertEqual(answer["theirs"]["version"], "other")
        self.assertEqual(set(self.received()), {"ping"})

    def test_the_sound_can_always_be_stopped(self):
        proc = self.start_other(number=99)
        out = json.loads(self.run_py(
            "import json\n"
            "from voice_companion import client\n"
            "print(json.dumps(client.command('s1', 'interrupt')))"
        ))
        self.assertTrue(out["ok"])
        self.assertEqual(proc.wait(timeout=5), 0)
        self.assertEqual(self.received().count("shutdown"), 1)
        self.assertNotIn("interrupt", self.received())

    def test_off_ends_a_controller_of_another_version_and_the_switch_file_is_shared(self):
        proc = self.start_other(number=99)
        done = subprocess.run([sys.executable, os.path.join(ROOT, "voice_companion", "cli.py"), "off"],
                              env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(proc.wait(timeout=5), 0)
        self.assertTrue(os.path.exists(os.path.join(self.dir, "home", "disabled")))

    def test_a_slow_controller_of_our_own_version_is_never_taken_for_another(self):
        self.start_other(number=protocol.CONTROL, ping_delay=0.7)
        out = json.loads(self.run_py(
            "import json\n"
            "from voice_companion import client\n"
            "print(json.dumps([client.command('s1', 'pause'), client.probe('s1', timeout=0.2), client.is_available('s1')]))"
        ))
        self.assertEqual(out[0], {"ok": True, "misread": "pause"})  # sent: it is ours
        self.assertEqual(out[1], {})  # something listens that did not answer in time
        self.assertTrue(out[2])
        self.assertNotIn("retire", self.received())

    def test_a_controller_that_never_answers_is_left_alone(self):
        self.start_other(number=protocol.CONTROL, ping_delay=5)
        out = json.loads(self.run_py(
            "import json\n"
            "from voice_companion import client\n"
            "print(json.dumps([client.foreign(client.probe('s1', timeout=0.3)), client.foreign({}), client.foreign(None)]))"
        ))
        self.assertEqual(out, [False, False, False])

    def test_the_state_explains_a_controller_of_another_version(self):
        self.start_other(number=99)
        env = dict(self.env)
        done = subprocess.run([sys.executable, os.path.join(ROOT, "voice_companion", "cli.py"), "--session", "s1"],
                              env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Another version of Voice Companion is reading (version other, protocol 99", done.stdout)
        self.assertIn("vc stop", done.stdout)
        done = subprocess.run([sys.executable, os.path.join(ROOT, "voice_companion", "cli.py"), "--session", "s1", "pause"],
                              env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 1)
        self.assertIn("Another version of Voice Companion is reading", done.stdout)
        self.assertEqual(set(self.received()), {"ping"})

    def test_say_reads_in_its_own_session_and_an_agents_reading_reports_the_other_copy(self):
        # A reader's reading no longer goes to the session with the voice, so a controller of another version
        # there is not asked to leave. An agent's own reading (the speak tool) still goes there, and reports it.
        self.start_other(number=99, delay=30)
        out = json.loads(self.run_py(
            "import json\n"
            "from voice_companion import client, ownership, say\n"
            "ownership.is_owner('s1')\n"
            "client.PATIENCE = 0.6\n"
            "reader = say.read_aloud('Hello from the reader.')\n"
            "agent = say.read_aloud('An agent speaks.', by='agent')\n"
            "print(json.dumps([reader, agent]))"
        ))
        self.assertTrue(out[0][0], out)
        self.assertFalse(out[1][0])
        self.assertIn("Could not start playback: another version", out[1][1])
        self.assertEqual(set(self.received()), {"ping", "retire"})

    def test_say_now_ends_a_controller_of_another_version_and_reads(self):
        proc = self.start_other(number=99, delay=30)
        out = json.loads(self.run_py(
            "import json\n"
            "from voice_companion import ownership, say\n"
            "ownership.is_owner('s1')\n"
            "print(json.dumps(say.read_aloud('Read this at once.', now=True)))"
        ))
        self.assertTrue(out[0], out)
        self.assertEqual(proc.wait(timeout=5), 0)
        support.wait_for(os.path.join(self.dir, "say.log"), "Read this at once.")
        self.assertNotIn("enqueue", self.received())

    def test_a_step_is_said_at_once_or_not_at_all_and_the_answer_says_which(self):
        self.env["VC_SAY_SLEEP"] = "3"  # the first reading is still playing when the step is offered
        first, second = json.loads(self.run_py(
            "import json\n"
            "from voice_companion import client\n"
            "first = client.enqueue('s1', 'Nothing was going on.', 'r1', 'Test Voice', 200, kind='update')\n"
            "second = client.enqueue('s1', 'Reading.', 'r2', 'Test Voice', 200, kind='step')\n"
            "print(json.dumps([first, second]))"))
        self.assertTrue(first["ok"] and first["added"], first)
        self.assertEqual((second["ok"], second["added"], second["why"]), (True, False, "playing"))
        support.wait_for(os.path.join(self.dir, "say.log"), "Nothing was going on.")
        self.assertNotIn("Reading.", support.read(os.path.join(self.dir, "say.log")))

    def test_a_controller_of_number_2_is_never_sent_the_new_kinds(self):
        # Number 2 knew `final`, `mid` and `alert`, and read any other kind as a final reply.
        self.start_other(number=2)
        out = json.loads(self.run_py(
            "import json\n"
            "from voice_companion import client\n"
            "result = client.enqueue('s1', 'Reading.', 'r1', 'Test Voice', 200, kind='step')\n"
            "print(json.dumps([result, client.probe('s1')]))"))
        self.assertTrue(out[0]["added"], out)
        self.assertEqual(out[1]["protocol"], protocol.CONTROL)
        self.assertEqual(set(self.received()), {"ping", "retire"})  # it was never sent the step
        support.wait_for(os.path.join(self.dir, "say.log"), "Reading.")

    def test_a_step_does_not_wait_for_a_controller_of_another_version_to_finish_its_reading(self):
        # A step is said at once or not at all. It waited for the other one's whole reading, and was
        # then said long after the moment it was about.
        self.start_other(number=99, delay=30)
        began = time.time()
        answer = json.loads(self.run_py(
            "import json\n"
            "from voice_companion import client\n"
            "client.PATIENCE = 4\n"
            "print(json.dumps(client.enqueue('s1', 'Reading.', 'r1', 'Test Voice', 200, kind='step')))"))
        self.assertEqual(answer, {"ok": True, "sent": False, "added": False, "why": "version"})
        self.assertLess(time.time() - began, 3.5)
        self.assertEqual(set(self.received()), {"ping", "retire"})  # asked to leave, and sent nothing else

    def test_a_step_is_never_sent_to_a_controller_that_does_not_say_in_time_who_it_is(self):
        # One of number 2 that is busy would take a step for a final reply, and say it when its turn came.
        self.start_other(number=2, ping_delay=3)
        answer = json.loads(self.run_py(
            "import json\n"
            "from voice_companion import client\n"
            "print(json.dumps(client.enqueue('s1', 'Reading.', 'r1', 'Test Voice', 200, kind='step')))"))
        self.assertEqual(answer, {"ok": True, "sent": False, "added": False, "why": "busy"})
        time.sleep(3)  # the stand-in is done with the ping by now: anything sent after it is in its log
        self.assertEqual(self.received(), ["ping"])

    def test_a_kind_that_is_not_one_of_ours_is_refused_before_anything_is_sent(self):
        answer, said = json.loads(self.run_py(
            "import json\n"
            "from voice_companion import client, say\n"
            "answer = client.enqueue('s1', 'An old update.', 'r1', 'Test Voice', 200, kind='mid')\n"
            "print(json.dumps([answer, say.read_aloud('An old alert.', kind='alert')]))"))
        self.assertEqual((answer["ok"], answer["sent"], answer["added"], answer["error"]),
                         (False, False, False, "unknown kind: mid"))
        self.assertEqual(said, [False, "Could not start playback: unknown kind: alert"])
        self.assertFalse(os.path.exists(os.path.join(self.dir, "say.log")))  # nothing was read

    def test_the_number_and_the_commands_every_version_understands(self):
        self.assertEqual(protocol.CONTROL, 12)
        # Not raised with it: see protocol.py. `volume` is dropped by an old server, which plays a cue at full level.
        self.assertEqual(protocol.ENGINE_SERVER, 1)
        self.assertEqual(protocol.ALWAYS, ("ping", "retire", "shutdown"))


class LockTest(OtherCopyCase):
    def test_a_new_controller_waits_a_moment_for_the_lock_of_one_that_is_leaving(self):
        # A controller that leaves takes its socket away a moment before it lets go of its lock, and a
        # copy that waited for it to leave starts its own as soon as the socket is gone. One that gave up
        # at once left that copy without a controller, and its reading failed six seconds later.
        out = self.run_py(
            "import fcntl, threading\n"
            "from voice_companion import controller, state\n"
            "state.ensure_dirs()\n"
            "leaving = open(state.socket_path('s1') + '.lock', 'a+')\n"
            "fcntl.flock(leaving, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
            "threading.Timer(0.3, lambda: fcntl.flock(leaving, fcntl.LOCK_UN)).start()\n"
            "new = controller.Controller('s1')\n"
            "print(new.start())\n"
            "new.cleanup()\n"
            "leaving.close()\n")
        self.assertEqual(out, "0")

    def test_a_controller_that_stays_keeps_its_lock_and_the_new_one_leaves(self):
        out = self.run_py(
            "import fcntl\n"
            "from voice_companion import controller, state\n"
            "state.ensure_dirs()\n"
            "staying = open(state.socket_path('s1') + '.lock', 'a+')\n"
            "fcntl.flock(staying, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
            "print(controller.Controller('s1').start())\n"
            "staying.close()\n")
        self.assertEqual(out, "1")


class EngineServerTest(OtherCopyCase):
    def test_a_server_says_which_version_it_speaks(self):
        out = json.loads(self.run_py(
            "import json\n"
            "from voice_companion import engines\n"
            "print(engines.start_server('fake'))\n"
            "print(json.dumps([engines.ping('fake'), engines.request('fake', {'cmd': 'status'})]))\n"
        ).splitlines()[1])
        for answer in out:
            self.assertEqual(answer["protocol"], protocol.ENGINE_SERVER)
            self.assertTrue(answer["root"])

    def test_a_server_of_another_version_is_asked_to_retire_and_replaced(self):
        self.start_other(kind="engine", name="fake", number=99)
        out = self.run_py(
            "import json\n"
            "from voice_companion import engines\n"
            "print(engines.start_server('fake'))\n"
            "print(engines.ping('fake')['protocol'])"
        ).splitlines()
        self.assertEqual(out, ["True", str(protocol.ENGINE_SERVER)])
        self.assertEqual(set(self.received()), {"ping", "retire"})

    def test_warming_a_server_of_another_version_does_not_talk_to_it(self):
        self.start_other(kind="engine", name="fake", number=99)
        out = self.run_py("from voice_companion import engines\nprint(engines.warm('fake:en'))")
        self.assertEqual(out, "False")
        self.assertNotIn("warm", self.received())
        self.assertIn("retire", self.received())

    def test_retire_and_stop_reach_only_the_servers_of_the_copy_named(self):
        self.run_py("from voice_companion import engines\nengines.start_server('fake')")
        self.run_py("from voice_companion import engines\nengines.stop_all('retire', only_root='/some/other/copy')")
        time.sleep(0.8)
        self.assertEqual(self.run_py("from voice_companion import engines\nprint(engines.running('fake'))"), "True")
        self.run_py("from voice_companion import engines, state\nengines.stop_all('retire', only_root=state.ENGINE_ROOT)")
        self.assertTrue(support.wait_until(
            lambda: subprocess.run(support.python("from voice_companion import engines\nprint(engines.running('fake'))"),
                                   env=self.env, capture_output=True, text=True).stdout.strip() == "False"))


class HelpersCommandTest(OtherCopyCase):
    def test_helpers_of_one_copy_can_be_asked_to_leave_without_touching_another(self):
        self.run_py("from voice_companion import client\nclient.enqueue('mine', 'Hello there.', 'r1', 'Test Voice', 200)")
        cli = os.path.join(ROOT, "voice_companion", "cli.py")
        subprocess.run([sys.executable, cli, "helpers", "stop", "--root", os.path.join(self.dir, "not-this-copy")],
                       env=self.env, capture_output=True, timeout=30, check=True)
        self.assertEqual(self.run_py("from voice_companion import client\nprint(client.is_available('mine'))"), "True")
        subprocess.run([sys.executable, cli, "helpers", "stop", "--root", ROOT],
                       env=self.env, capture_output=True, timeout=30, check=True)
        self.assertTrue(support.wait_until(
            lambda: subprocess.run(support.python("from voice_companion import client\nprint(client.is_available('mine'))"),
                                   env=self.env, capture_output=True, text=True).stdout.strip() == "False"))


if __name__ == "__main__":
    unittest.main()

if sys.platform == "win32":  # skipped on Windows, for the reason given
    import unittest as _win_unittest
    _win_skip = _win_unittest.skip("its other copy and engine listen on Unix sockets")
    for _win_name, _win_value in list(globals().items()):
        if (isinstance(_win_value, type) and issubclass(_win_value, _win_unittest.TestCase)
                and _win_value is not _win_unittest.TestCase):
            globals()[_win_name] = _win_skip(_win_value)
