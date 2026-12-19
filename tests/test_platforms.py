#!/usr/bin/env python3
"""The platform layer (`platforms.py`) and the traps of the Windows port.

Locks and the record beside them, whether a process lives (without os.kill on Windows), detached
children that outlive the hook that started them, endpoints (a Unix socket on macOS and Linux; on
Windows a loopback socket with a token), replacing a file another program reads, the machine's
start time, UTF-8 on a console of any code page, and reading a pipe where select does not work.

Everything here runs on macOS, Linux and Windows except what is marked: the byte-lock and token
checks, the console code page test and the .cmd launchers are Windows's own.
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from voice_companion import ownership  # noqa: E402
from voice_companion import platforms  # noqa: E402
from voice_companion import state  # noqa: E402

# What these tests reach other than by an import: the controller and the `vc` command, started by name.
REACHES = ["voice_companion/controller.py", "voice_companion/cli.py", "voice_companion/platforms.py"]

WINDOWS = sys.platform == "win32"
CLI = os.path.join(ROOT, "voice_companion", "cli.py")
CONTROLLER = os.path.join(ROOT, "voice_companion", "controller.py")

# A stand-in voice in Python, so the tests need no POSIX shell on Windows. It reads the text as
# UTF-8 from its standard input and writes what it was asked to say into VC_SAY_LOG.
VOICE_STUB = """import os, sys, time
text = sys.stdin.buffer.read().decode("utf-8")
log = os.environ.get("VC_SAY_LOG")
if log:
    with open(log, "a", encoding="utf-8") as handle:
        handle.write(text + "\\n")
time.sleep(float(os.environ.get("VC_SAY_SLEEP") or "0.05"))
done = os.environ.get("VC_SAY_DONE")
if done:
    with open(done, "a", encoding="utf-8") as handle:
        handle.write(text + "\\n")
"""


def read(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return ""


def wait_until(predicate, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if predicate():
                return True
        except (OSError, ValueError):
            pass
        time.sleep(0.05)
    return False


class PlatformCase(unittest.TestCase):
    """A private home folder and a Python stand-in voice; nothing touches the user's own state."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name
        self.home = os.path.join(self.dir, "home")
        os.makedirs(self.home)
        self.voice = os.path.join(self.dir, "say-stub.py")
        with open(self.voice, "w", encoding="utf-8") as handle:
            handle.write(VOICE_STUB)
        self.say_log = os.path.join(self.dir, "say.log")
        self.procs = []

    def tearDown(self):
        for proc in self.procs:
            if proc.poll() is None:
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass

    def env(self, **more):
        env = dict(os.environ)
        for name in ("VC_SAY", "VC_HOME", "VC_MEDIA", "VC_MIC", "VC_SOUND", "VC_VOICE", "VC_RATE", "VC_CONFIG",
                     "VC_ENGINE_SINK", "PYTHONUTF8", "PYTHONIOENCODING", "PYTHONLEGACYWINDOWSSTDIO"):
            env.pop(name, None)
        env.update({"VC_HOME": self.home, "VC_MEDIA": "0", "VC_SAY": self.voice, "VC_SAY_LOG": self.say_log,
                    "VC_MIC": os.path.join(self.dir, "mic.txt")})
        env.update(more)
        return env

    def run_py(self, code, env=None, timeout=30):
        done = subprocess.run(support.python(*code.split("\n")) if isinstance(code, list) else support.python(code),
                              env=env or self.env(), capture_output=True, text=True, timeout=timeout)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def start_controller(self, session, sleep="1.5", **more):
        env = self.env(VC_SAY_SLEEP=sleep, **more)
        proc = subprocess.Popen([sys.executable, CONTROLLER, "--session", session, "--voice", "Test Voice",
                                 "--rate", "200"], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, **platforms.child_kwargs())
        self.procs.append(proc)
        pid_path = os.path.join(self.home, "control", session + ".pid")
        self.assertTrue(wait_until(lambda: os.path.exists(pid_path), 20), "the controller did not listen")
        return proc, env

    def enqueue(self, session, reading_id, text):
        return support.request(self.dir, session, {"cmd": "enqueue", "text": text, "reading_id": reading_id,
                                                   "voice": "Test Voice", "rate": 200, "kind": "final"}, timeout=10)


class SessionKeyTest(unittest.TestCase):
    """A session id becomes part of a file name: none that Windows refuses may come out."""

    def test_a_key_has_nothing_windows_refuses(self):
        for raw in ('a/b\\c:d*e?f"g<h>i|j', "CON", "con.txt", "nul", "COM1", "LPT9", "x.", "x ", "  . ", ""):
            key = state.session_key(raw)
            for bad in '\\/:*?"<>|':
                self.assertNotIn(bad, key, raw)
            self.assertFalse(key.endswith((".", " ")), raw)
            self.assertNotIn(key.split(".")[0].upper(), state._RESERVED_NAMES, raw)
            self.assertTrue(key, raw)

    def test_letters_of_every_language_stay(self):
        self.assertEqual(state.session_key("日本語 セッション"), "日本語_セッション")
        self.assertEqual(state.session_key("e4970f10-1234"), "e4970f10-1234")


class LockTest(PlatformCase):
    """A byte lock: one holder at a time, and the system frees it when the holder dies."""

    HOLDER = ("import sys, time\n"
              "sys.path.insert(0, %r)\n"
              "from voice_companion import platforms\n"
              "handle = open(sys.argv[1], 'a+', encoding='utf-8')\n"
              "print('locked' if platforms.try_lock(handle) else 'busy', flush=True)\n"
              "time.sleep(60)\n" % ROOT)
    CHECK = ("import sys\n"
             "sys.path.insert(0, %r)\n"
             "from voice_companion import platforms\n"
             "handle = open(sys.argv[1], 'a+', encoding='utf-8')\n"
             "print('busy' if not platforms.try_lock(handle) else 'free')\n" % ROOT)

    def check(self, path):
        done = subprocess.run([sys.executable, "-c", self.CHECK, path], capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def test_the_lock_is_freed_when_its_holder_is_killed(self):
        path = os.path.join(self.dir, "test.lock")
        holder = subprocess.Popen([sys.executable, "-c", self.HOLDER, path], stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: holder.poll() is None and (holder.kill(), holder.wait()))
        self.addCleanup(holder.stdout.close)
        self.assertEqual(holder.stdout.readline().strip(), "locked")
        self.assertEqual(self.check(path), "busy")  # another process is shut out
        holder.kill()
        holder.wait(timeout=10)
        self.assertTrue(wait_until(lambda: self.check(path) == "free", 10))


class OneVoiceRecordTest(PlatformCase):
    """The one voice of the machine: a record beside the lock byte, and a holder that died."""

    HOLDER = ("import sys, time\n"
              "sys.path.insert(0, %r)\n"
              "from voice_companion import sounding\n"
              "voice = sounding.OneVoice('holder')\n"
              "print(voice.take(), flush=True)\n"
              "time.sleep(60)\n" % ROOT)

    def ask(self, code):
        done = subprocess.run(support.python(*("from voice_companion import sounding", *code.split("\n"))),
                              env=self.env(), capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def test_holder_is_read_while_locked_and_a_killed_holder_frees_the_voice(self):
        holder = subprocess.Popen([sys.executable, "-c", self.HOLDER], env=self.env(), stdout=subprocess.PIPE,
                                  text=True)
        self.addCleanup(lambda: holder.poll() is None and (holder.kill(), holder.wait()))
        self.addCleanup(holder.stdout.close)
        self.assertEqual(holder.stdout.readline().strip(), "True")
        self.assertEqual(self.ask("print(sounding.holder())"), "holder")
        self.assertEqual(self.ask("print(sounding.OneVoice('other').take())"), "False")  # another controller is shut out
        holder.kill()
        holder.wait(timeout=10)
        self.assertEqual(self.ask("print(sounding.holder())"), "None")
        self.assertEqual(self.ask("print(sounding.OneVoice('other').take(), sounding.holder())"), "True other")


class ProcessTest(PlatformCase):
    """Whether a process lives, never by `os.kill(pid, 0)` on Windows (which would end it)."""

    def test_asking_whether_a_process_lives_does_not_end_it(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(lambda: child.poll() is None and (child.kill(), child.wait()))
        self.assertTrue(platforms.pid_alive(child.pid))
        time.sleep(0.3)
        self.assertIsNone(child.poll())  # still running: the question did not end it
        self.assertTrue(platforms.terminate_pid(child.pid))
        child.wait(timeout=10)
        self.assertTrue(wait_until(lambda: not platforms.pid_alive(child.pid), 5))

    def test_a_process_that_ended_does_not_live(self):
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        child.wait(timeout=10)
        self.assertTrue(wait_until(lambda: not platforms.pid_alive(child.pid), 5))
        self.assertFalse(platforms.pid_alive(0))
        self.assertFalse(platforms.pid_alive(None))

    def test_the_machine_start_time_is_known(self):
        started = platforms.machine_start_time()
        self.assertIsNotNone(started)
        self.assertLess(started, time.time() - 60)
        self.assertGreater(started, time.time() - 365 * 86400)
        self.assertIsNotNone(ownership.boot_time())

    @unittest.skipUnless(WINDOWS, "job objects and the breakaway flag are Windows's")
    def test_spawn_detached_asks_to_break_away_from_a_job_and_falls_back_without_it(self):
        from unittest import mock
        calls = []
        real_popen = subprocess.Popen

        def popen(argv, **kwargs):
            calls.append(kwargs.get("creationflags", 0))
            if len(calls) == 1:
                error = OSError(13, "Access is denied")
                error.winerror = 5  # ERROR_ACCESS_DENIED: the job does not allow leaving it
                raise error
            return real_popen(argv, **kwargs)

        with mock.patch.object(platforms.subprocess, "Popen", side_effect=popen):
            child = platforms.spawn_detached([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(lambda: child.poll() is None and (child.kill(), child.wait()))
        self.assertIsNone(child.poll())
        breakaway = platforms.subprocess.CREATE_BREAKAWAY_FROM_JOB
        self.assertEqual(len(calls), 2)
        self.assertTrue(calls[0] & breakaway, "breakaway is asked for first")
        self.assertFalse(calls[1] & breakaway, "refused, the child is made again without it")
        for flags in calls:
            self.assertTrue(flags & platforms.subprocess.CREATE_NO_WINDOW, "a console without a window")
            self.assertTrue(flags & platforms.subprocess.CREATE_NEW_PROCESS_GROUP, "a group of its own")
            self.assertFalse(flags & platforms.subprocess.DETACHED_PROCESS,
                             "DETACHED_PROCESS gives a venv launcher's child a new console, with a window")
        child.kill()
        child.wait(timeout=10)

    @unittest.skipUnless(WINDOWS, "job objects and the breakaway flag are Windows's")
    def test_spawn_detached_leaves_a_job_that_allows_it_and_starts_in_one_that_does_not(self):
        # Both ways, in a child process of its own so that the job made here holds nothing else of the suite.
        for allowed, in_job in ((True, False), (False, True)):
            done = subprocess.run([sys.executable, "-c", JOB_HELPER % {"root": ROOT}, "1" if allowed else "0"],
                                  capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
            answer = json.loads(done.stdout.strip().splitlines()[-1])
            self.assertTrue(answer["alive"], answer)
            self.assertEqual(answer["in_job"], in_job, (allowed, answer))


JOB_HELPER = r'''
import ctypes, json, sys, time
import ctypes.wintypes as wintypes
sys.path.insert(0, %(root)r)
from voice_companion import platforms
allowed = sys.argv[1] == "1"

class Basic(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

class Io(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ulonglong) for name in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

class Extended(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", Io), ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t)]

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
k32.CreateJobObjectW.restype = wintypes.HANDLE
k32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
k32.SetInformationJobObject.restype = wintypes.BOOL
k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
k32.AssignProcessToJobObject.restype = wintypes.BOOL
k32.GetCurrentProcess.restype = wintypes.HANDLE
k32.IsProcessInJob.argtypes = (wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL))
k32.IsProcessInJob.restype = wintypes.BOOL
k32.CloseHandle.argtypes = (wintypes.HANDLE,)
k32.CloseHandle.restype = wintypes.BOOL

job = k32.CreateJobObjectW(None, None)
assert job, ctypes.get_last_error()
info = Extended()
info.BasicLimitInformation.LimitFlags = 0x800 if allowed else 0  # JOB_OBJECT_LIMIT_BREAKAWAY_OK
assert k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)), ctypes.get_last_error()
assert k32.AssignProcessToJobObject(job, k32.GetCurrentProcess()), ctypes.get_last_error()
child = platforms.spawn_detached([sys.executable, "-c", "import time; time.sleep(30)"])
inside = wintypes.BOOL()
assert k32.IsProcessInJob(int(child._handle), job, ctypes.byref(inside)), ctypes.get_last_error()
print(json.dumps({"alive": child.poll() is None, "in_job": bool(inside.value)}))
platforms.terminate_pid(child.pid)
child.wait(timeout=10)
k32.CloseHandle(job)
'''

# Run by a venv's Scripts\python.exe (a launcher that starts the real interpreter as its child): the
# script starts a grandchild with no flags at all, and the grandchild writes the window handle of
# its console. A console without a window gives 0; a new console with a window gives its handle.
GRANDCHILD_CONSOLE = (
    "import ctypes, json, os, sys\n"
    "window = int(ctypes.windll.kernel32.GetConsoleWindow())\n"
    "part = sys.argv[1] + '.part'\n"
    "with open(part, 'w', encoding='utf-8') as handle:\n"
    "    json.dump({'window': window, 'pid': os.getpid()}, handle)\n"
    "os.replace(part, sys.argv[1])\n"
)
MIDDLE_CONSOLE = (
    "import subprocess, sys\n"
    "child = subprocess.Popen([sys.executable, sys.argv[1], sys.argv[2]])\n"
    "raise SystemExit(child.wait())\n"
)

# The command that starts a detached child, in a console of its own: it records the child's number
# and its own console window, then closes its console and ends. It is the only process on that
# console, so letting go of it (FreeConsole) closes it, on a console host that draws a window and
# on one that does not alike.
STARTER_CONSOLE = r'''
import ctypes, json, os, sys, time
sys.path.insert(0, %(root)r)
from voice_companion import platforms
child = platforms.spawn_detached([sys.executable, sys.argv[1], sys.argv[2]])
window = int(ctypes.windll.kernel32.GetConsoleWindow())
with open(sys.argv[3] + ".part", "w", encoding="utf-8") as handle:
    json.dump({"child": child.pid, "window": window, "pid": os.getpid()}, handle)
os.replace(sys.argv[3] + ".part", sys.argv[3])
time.sleep(0.5)
freed = bool(ctypes.windll.kernel32.FreeConsole())
with open(sys.argv[3] + ".closed.part", "w", encoding="utf-8") as handle:
    json.dump({"freed": freed, "console": int(ctypes.windll.kernel32.GetConsoleWindow())}, handle)
os.replace(sys.argv[3] + ".closed.part", sys.argv[3] + ".closed")
time.sleep(0.2)
'''

# A detached child that says it is alive every 0.1 s for half a minute, then ends by itself.
BEATING_CHILD = (
    "import os, sys, time\n"
    "began = time.time()\n"
    "with open(sys.argv[1], 'a', encoding='utf-8') as handle:\n"
    "    handle.write('started %d %.3f\\n' % (os.getpid(), time.time()))\n"
    "while time.time() - began < 30:\n"
    "    time.sleep(0.1)\n"
    "    with open(sys.argv[1], 'a', encoding='utf-8') as handle:\n"
    "        handle.write('beat %d %.3f\\n' % (os.getpid(), time.time()))\n"
)


@unittest.skipUnless(WINDOWS, "console windows and venv launchers are Windows's")
class DetachedConsoleTest(PlatformCase):
    """A detached program has a console without a window, which its children inherit, and keeps its
    own console when the console of the command that started it is closed."""

    def stop_process(self, proc):
        if proc.poll() is None:
            proc.kill()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass

    def stop_pid(self, pid):
        if platforms.pid_alive(pid):
            platforms.terminate_pid(pid)
            wait_until(lambda: not platforms.pid_alive(pid), 10)

    def test_a_grandchild_of_a_detached_venv_launcher_has_no_console_window(self):
        import venv
        env = os.path.join(self.dir, "venv")
        venv.EnvBuilder(with_pip=False, symlinks=False).create(env)  # pip is not needed: just the launcher and its Python
        python = os.path.join(env, "Scripts", "python.exe")
        self.assertTrue(os.path.isfile(python), python)
        middle = os.path.join(self.dir, "middle.py")
        grandchild = os.path.join(self.dir, "grandchild.py")
        answer = os.path.join(self.dir, "console.json")
        with open(middle, "w", encoding="utf-8") as handle:
            handle.write(MIDDLE_CONSOLE)
        with open(grandchild, "w", encoding="utf-8") as handle:
            handle.write(GRANDCHILD_CONSOLE)
        child = platforms.spawn_detached([python, middle, grandchild, answer])
        self.addCleanup(self.stop_process, child)
        self.assertTrue(wait_until(lambda: os.path.exists(answer), 30), "the grandchild did not report")
        child.wait(timeout=30)
        seen = json.loads(read(answer))
        self.assertEqual(seen["window"], 0, "the venv launcher's child and its grandchild had a console window: %r" % seen)

    def test_a_detached_child_outlives_the_console_of_the_command_that_started_it(self):
        child = os.path.join(self.dir, "beat.py")
        starter = os.path.join(self.dir, "starter.py")
        beats = os.path.join(self.dir, "beats.txt")
        report = os.path.join(self.dir, "starter.json")
        with open(child, "w", encoding="utf-8") as handle:
            handle.write(BEATING_CHILD)
        with open(starter, "w", encoding="utf-8") as handle:
            handle.write(STARTER_CONSOLE % {"root": ROOT})
        # A console of its own, so that closing it leaves the test runner's console alone.
        command = subprocess.Popen([sys.executable, starter, child, beats, report],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=subprocess.CREATE_NEW_CONSOLE)
        self.addCleanup(self.stop_process, command)
        self.assertTrue(wait_until(lambda: os.path.exists(report), 30), "the starting command did not report its child")
        started = json.loads(read(report))
        self.assertNotEqual(started["window"], 0, "the starting command had no console of its own")
        keep = started["child"]
        self.addCleanup(self.stop_pid, keep)
        closed_path = report + ".closed"
        self.assertTrue(wait_until(lambda: os.path.exists(closed_path), 20), "the starting console did not close")
        closed = json.loads(read(closed_path))
        self.assertTrue(closed["freed"], closed)
        self.assertEqual(closed["console"], 0, closed)  # it let go of its console: the console is gone
        command.wait(timeout=15)
        before = read(beats).count("beat")
        self.assertTrue(wait_until(lambda: read(beats).count("beat") > before and platforms.pid_alive(keep), 15),
                        "the detached child stopped when the console of the command that started it closed")


class ReplaceTest(PlatformCase):
    """A file another program is reading is replaced: at once on Unix, after a retry on Windows."""

    def test_a_file_is_replaced_while_a_reader_holds_it(self):
        target = os.path.join(self.dir, "target.json")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("{}")
        reader = subprocess.Popen([sys.executable, "-c",
                                   "import sys, time\n"
                                   "handle = open(sys.argv[1], 'rb')\n"
                                   "print('open', flush=True)\n"
                                   "time.sleep(0.6)\n"
                                   "handle.close()\n", target],
                                  stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: reader.poll() is None and (reader.kill(), reader.wait()))
        self.addCleanup(reader.stdout.close)
        self.assertEqual(reader.stdout.readline().strip(), "open")
        began = time.time()
        state.write_json(target, {"hello": "world"})
        took = time.time() - began
        self.assertEqual(state.read_json(target), {"hello": "world"})
        if WINDOWS:
            self.assertGreater(took, 0.05)  # it waited for the reader to let go
        reader.wait(timeout=10)

    @unittest.skipUnless(WINDOWS, "Windows refuses to replace a file that is being read")
    def test_a_refused_replace_is_tried_again_for_a_moment(self):
        from unittest import mock
        target = os.path.join(self.dir, "target")
        source = os.path.join(self.dir, "source")
        with open(source, "w", encoding="utf-8") as handle:
            handle.write("new")
        real = os.replace
        calls = []

        def flaky(first, second):
            calls.append(1)
            if len(calls) < 3:
                raise PermissionError(13, "in use", second)
            return real(first, second)

        with mock.patch.object(os, "replace", side_effect=flaky):
            platforms.replace_file(source, target)
        self.assertEqual(len(calls), 3)
        self.assertEqual(read(target), "new")


class PipeTest(PlatformCase):
    """A pipe read where select cannot watch it (Windows): a thread gathers what arrives."""

    def test_a_pipe_is_read_without_select(self):
        child = subprocess.Popen([sys.executable, "-c",
                                  "import sys, time\n"
                                  "sys.stdout.write('one\\n'); sys.stdout.flush()\n"
                                  "time.sleep(0.2)\n"
                                  "sys.stdout.write('two\\n'); sys.stdout.flush()\n"],
                                 stdout=subprocess.PIPE)
        self.addCleanup(lambda: child.poll() is None and (child.kill(), child.wait()))
        reader = platforms.PipeReader(child.stdout)
        self.addCleanup(reader.close)
        seen = b""
        deadline = time.time() + 10
        while time.time() < deadline and b"two" not in seen:
            seen += reader.read_available(wait=0.5)
        self.assertIn(b"one", seen)
        self.assertIn(b"two", seen)
        child.wait(timeout=10)

    def test_a_pipe_with_nothing_waits_only_as_long_as_asked(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"], stdout=subprocess.PIPE)
        self.addCleanup(lambda: child.poll() is None and (child.kill(), child.wait()))
        reader = platforms.PipeReader(child.stdout)
        self.addCleanup(reader.close)
        began = time.time()
        self.assertEqual(reader.read_available(wait=0.15), b"")
        self.assertGreaterEqual(time.time() - began, 0.1)
        self.assertLess(time.time() - began, 3.0)


class ModuleImportTest(PlatformCase):
    """Modules that exist only for macOS or Linux import cleanly on Windows (and are never used there)."""

    def test_the_platform_modules_import(self):
        names = ["speak", "media", "media_linux", "microphone", "keyhelper", "hotkeys", "quick_action", "readers"]
        out = self.run_py("\n".join("import voice_companion.%s" % name for name in names) + "\nprint('ok')")
        self.assertEqual(out, "ok")


class LineEndingsTest(unittest.TestCase):
    """Shell launchers stay LF on a Windows checkout; the .cmd launchers are CRLF."""

    def test_line_endings(self):
        for name in ("vc", "vc-python"):
            with open(os.path.join(ROOT, "bin", name), "rb") as handle:
                self.assertNotIn(b"\r", handle.read(), name)
        for name in ("vc.cmd", "vc-python.cmd"):
            with open(os.path.join(ROOT, "bin", name), "rb") as handle:
                data = handle.read()
            lines = data.split(b"\n")
            self.assertTrue(all(line.endswith(b"\r") or line == b"" for line in lines), name)
            self.assertIn(b"\r\n", data)


class ControllerTest(PlatformCase):
    """A controller starts detached, serves its commands, reads a text to its end with a stand-in voice, and leaves."""

    def test_a_controller_started_by_a_captured_command_outlives_it(self):
        # The hook starts a controller and exits at once while its output is captured: the controller must
        # not hold the pipes (or the command would wait), and must still be there afterwards.
        out = self.run_py("from voice_companion import client\n"
                          "print(client.ensure_controller('detached', 'Test Voice', 200))\n"
                          "print((client.probe('detached') or {}).get('ok'))", timeout=25)
        self.assertEqual(out.split(), ["True", "True"])
        status = support.request(self.dir, "detached", {"cmd": "status"})
        self.assertTrue(status.get("ok"))
        support.request(self.dir, "detached", {"cmd": "shutdown"})
        self.assertTrue(wait_until(lambda: not os.path.exists(os.path.join(self.home, "control", "detached.pid")), 10))

    def test_a_reading_is_said_to_its_end_with_the_stand_in_voice(self):
        proc, env = self.start_controller("reader", sleep="0.1")
        answer = self.enqueue("reader", "r1", "Apples are red. Bananas are yellow.")
        self.assertTrue(answer.get("added"), answer)
        self.assertTrue(wait_until(lambda: "Apples are red." in read(self.say_log), 15), read(self.say_log))
        self.assertTrue(wait_until(lambda: "Bananas are yellow." in read(self.say_log), 15), read(self.say_log))
        self.assertTrue(wait_until(lambda: not support.request(self.dir, "reader", {"cmd": "status"})["playing"], 15))
        history = support.request(self.dir, "reader", {"cmd": "history"})
        self.assertEqual([entry["status"] for entry in history["history"]], ["played"])
        support.request(self.dir, "reader", {"cmd": "shutdown"})
        proc.wait(timeout=10)
        self.assertEqual(proc.returncode, 0)  # left cleanly through its socket, not killed

    def test_two_controllers_obey_the_one_voice_and_a_killed_holder_frees_it(self):
        done_log = os.path.join(self.dir, "say.done")
        one, _env = self.start_controller("one", sleep="1", VC_SAY_DONE=done_log)
        two, _env = self.start_controller("two", sleep="0.1", VC_SAY_DONE=done_log)
        self.assertTrue(self.enqueue("one", "f1", "The first reading. It goes on.").get("added"))
        self.assertTrue(wait_until(lambda: support.request(self.dir, "one", {"cmd": "status"})["playing"], 15))
        self.assertEqual(self.run_py("from voice_companion import sounding\nprint(sounding.holder())"), "one")
        answer = self.enqueue("two", "f2", "The second reading.")
        self.assertTrue(answer.get("added"), answer)
        self.assertEqual(answer.get("voice"), "elsewhere")  # it waits for the controller that has the voice
        time.sleep(0.3)
        self.assertNotIn("The second reading.", read(self.say_log))
        one.kill()  # the holder dies without a word: the system frees its lock
        one.wait(timeout=10)
        self.assertTrue(wait_until(lambda: "The second reading." in read(self.say_log), 20),
                        "%r %r" % (read(self.say_log), support.request(self.dir, "two", {"cmd": "status"})))
        support.request(self.dir, "two", {"cmd": "shutdown"})
        two.wait(timeout=10)
        # The killed holder's speech stand-in finishes its sentence on its own and lets its files go
        # (Windows cannot remove a file another process still holds): wait for it before the folder goes.
        self.assertTrue(wait_until(lambda: "The first reading." in read(done_log), 10), read(done_log))

    @unittest.skipUnless(WINDOWS, "the token is on the named-pipe endpoint of Windows")
    def test_the_windows_endpoint_asks_for_its_token(self):
        proc, _env = self.start_controller("tokens", sleep="0.1")
        endpoint = os.path.join(self.home, "control", "tokens.sock")
        with open(endpoint, encoding="utf-8") as handle:
            record = json.load(handle)
        self.assertTrue(record["token"])
        self.assertTrue(record["pipe"].startswith("\\\\.\\pipe\\voice-companion-"))

        def ask(payload):
            sock, _token = platforms.connect(endpoint, timeout=5)
            try:
                sock.settimeout(5)
                sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))
                data = b""
                while not data.endswith(b"\n"):
                    piece = sock.recv(65536)
                    if not piece:
                        break
                    data += piece
                return json.loads(data.decode("utf-8"))
            finally:
                sock.close()

        refused = ask({"cmd": "status"})
        self.assertEqual((refused.get("ok"), refused.get("error")), (False, "unauthorized"))
        wrong = ask({"cmd": "status", "token": "not the token"})
        self.assertEqual(wrong.get("error"), "unauthorized")
        accepted = ask({"cmd": "status", "token": record["token"]})
        self.assertTrue(accepted.get("ok"))
        self.assertEqual(accepted.get("session"), "tokens")
        support.request(self.dir, "tokens", {"cmd": "shutdown"})
        proc.wait(timeout=10)

    def test_on_windows_the_shortcut_helper_starts_detached_and_not_with_media_off(self):
        from voice_companion import keyhelper
        if not WINDOWS:
            self.assertTrue(hasattr(keyhelper.KeyHelper("s"), "start"))
            return
        with mock.patch.dict(os.environ, {"VC_MEDIA": "0"}):
            helper = keyhelper.KeyHelper("s")
            self.assertFalse(helper.start())
            self.assertIsNone(helper.proc)
        with mock.patch.dict(os.environ), \
                mock.patch.object(keyhelper.state, "media_helper_pid", return_value=None), \
                mock.patch.object(keyhelper.state, "load_config", return_value={}), \
                mock.patch.object(keyhelper.platforms, "spawn_detached", return_value=mock.Mock()) as spawn:
            os.environ.pop("VC_MEDIA", None)
            helper = keyhelper.KeyHelper("s")
            self.assertTrue(helper.start())
            self.assertEqual(spawn.call_args[0][0], [sys.executable, keyhelper.MEDIA_WINDOWS_HELPER])
            helper.release()  # the Windows helper is the desktop's: it is not terminated with the controller
            helper.proc.terminate.assert_not_called()


@unittest.skipUnless(WINDOWS, "UTF-8 on a Windows console of code page 932, and the .cmd launchers")
class WindowsConsoleTest(PlatformCase):
    """Text is UTF-8 by decision: the console's code page (932 on a Japanese machine) does not change it."""

    def write_home(self, label="日本語のページ"):
        control = os.path.join(self.home, "control")
        os.makedirs(control, exist_ok=True)
        with open(os.path.join(control, "vc-say.pid"), "w", encoding="utf-8") as handle:
            handle.write(str(os.getpid()))
        with open(os.path.join(control, "vc-say.media.json"), "w", encoding="utf-8") as handle:
            json.dump({"state": "playing", "title": None, "session": "vc-say", "updated": time.time(),
                       "paused_since": None, "waiting": 0, "waiting_by": {}, "by": "reader", "label": label,
                       "sender": None}, handle)
        with open(os.path.join(self.home, "current"), "w", encoding="utf-8") as handle:
            handle.write("vc-say")

    def test_utf8_output_on_code_page_932_and_through_the_launchers(self):
        self.write_home()
        plain = subprocess.run([sys.executable, CLI, "state"], env=self.env(), capture_output=True, timeout=30)
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertEqual(plain.stdout.decode("utf-8").strip(), "Reading 日本語のページ.")
        through_cmd = subprocess.run('chcp 932 >nul & "%s" "%s" state' % (sys.executable, CLI), shell=True,
                                     env=self.env(), capture_output=True, timeout=30)
        self.assertEqual(through_cmd.returncode, 0, through_cmd.stderr)
        self.assertEqual(through_cmd.stdout.decode("utf-8").strip(), "Reading 日本語のページ.")
        vc = os.path.join(ROOT, "bin", "vc.cmd")
        launcher = subprocess.run(["cmd", "/c", vc, "state"], env=self.env(), capture_output=True, timeout=30)
        self.assertEqual(launcher.returncode, 0, launcher.stderr)
        self.assertIn("Reading 日本語のページ.", launcher.stdout.decode("utf-8"))

    def test_utf8_input_from_a_pipe(self):
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as handle:
            json.dump({"voice": "Test Voice"}, handle)
        done = subprocess.run([sys.executable, CLI, "say"], input="日本語のテキストです。".encode("utf-8"),
                              env=self.env(), capture_output=True, timeout=40)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(wait_until(lambda: "テキスト" in read(self.say_log), 20), read(self.say_log))
        # Wait for the controller to let its files go: a temp folder that goes while it is still leaving
        # fails to remove its lock on Windows.
        self.run_py("from voice_companion import client\nclient.shutdown_all(wait=10)")

    def test_the_cmd_launchers_answer(self):
        vc = os.path.join(ROOT, "bin", "vc.cmd")
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as handle:
            json.dump({"voice": "Test Voice"}, handle)
        help_out = subprocess.run(["cmd", "/c", vc, "help"], env=self.env(), capture_output=True, timeout=30)
        self.assertEqual(help_out.returncode, 0, help_out.stderr)
        self.assertIn(b"vc", help_out.stdout)
        doctor = subprocess.run(["cmd", "/c", vc, "doctor"], env=self.env(), capture_output=True, timeout=30)
        text = doctor.stdout.decode("utf-8")
        self.assertNotIn("Traceback", text + doctor.stderr.decode("utf-8", "replace"))
        self.assertIn("Python", text)
        self.assertIn("shortcuts: Ctrl+Alt+Shift with R Play/Pause", text)
        self.assertIn("media keys: left to Windows's own media controls", text)
        self.assertNotIn("media keys: not on Windows yet", text)
        voice = subprocess.run(["cmd", "/c", vc, "voice"], env=self.env(), capture_output=True, timeout=30)
        self.assertEqual(voice.returncode, 0, voice.stderr)
        self.assertIn("Each language gets its best installed Windows voice", voice.stdout.decode("utf-8"))
        session = subprocess.run(["cmd", "/c", vc, "--session", "vc-say"], env=self.env(), capture_output=True,
                                 timeout=30)
        self.assertEqual(session.returncode, 0, session.stderr)
        self.assertIn("Ready.", session.stdout.decode("utf-8"))
        on = subprocess.run(["cmd", "/c", vc, "on"], env=self.env(), capture_output=True, timeout=30)
        self.assertEqual(on.returncode, 0, on.stderr)
        self.assertIn("Voice Companion is on.", on.stdout.decode("utf-8"))
        off = subprocess.run(["cmd", "/c", vc, "off"], env=self.env(), capture_output=True, timeout=30)
        self.assertEqual(off.returncode, 0, off.stderr)
        self.assertIn("Voice Companion is off.", off.stdout.decode("utf-8"))
        media = subprocess.run(["cmd", "/c", vc, "media", "--probe"], env=self.env(), capture_output=True, timeout=30)
        media_text = media.stdout.decode("utf-8")
        self.assertEqual(media.returncode, 0, media.stderr)
        self.assertIn("Ctrl+Alt+Shift+R: ", media_text)  # registered, or refused with the reason
        self.assertIn("media keys: left to Windows's own media controls", media_text)
        self.assertNotIn("not on Windows yet", media_text)
        quick = subprocess.run(["cmd", "/c", vc, "setup", "quick-action"], env=self.env(), capture_output=True,
                               timeout=30)
        self.assertEqual(quick.returncode, 0, quick.stderr)
        self.assertIn("not on Windows yet", quick.stdout.decode("utf-8"))
        self.run_py("from voice_companion import client\nclient.shutdown_all(wait=10)")

class EndpointTest(PlatformCase):
    """Windows endpoint files and requests, tried wherever they need no real pipe."""

    def endpoint(self, pipe, token="the token"):
        self.files = getattr(self, "files", 0) + 1
        path = os.path.join(self.dir, "endpoint-%d.sock" % self.files)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"pipe": pipe, "token": token}, handle)
        return path

    def test_the_token_is_compared_whole_and_only_a_string_passes(self):
        self.assertTrue(platforms.authorized({"cmd": "status"}, None))  # a Unix socket asks for none
        self.assertTrue(platforms.authorized({"cmd": "status", "token": "abc"}, "abc"))
        for payload in ({}, {"token": "ab"}, {"token": "abcd"}, {"token": ""}, {"token": None}, {"token": 5},
                        {"token": ["abc"]}, [], "abc", None):
            self.assertFalse(platforms.authorized(payload, "abc"), payload)

    def test_an_endpoint_must_name_a_voice_companion_pipe_and_a_token(self):
        good = "\\\\.\\pipe\\voice-companion-0123456789abcdef0123456789abcdef"
        for pipe in ("", "voice-companion-abc", "\\\\.\\pipe\\someone-else", 42, None, True):
            self.assertIsNone(platforms.read_endpoint(self.endpoint(pipe)), pipe)
        for token in ("", None, 5, []):
            self.assertIsNone(platforms.read_endpoint(self.endpoint(good, token=token)), token)
        self.assertEqual(platforms.read_endpoint(self.endpoint(good))["pipe"], good)

    def test_a_request_is_not_read_without_end(self):
        class Endless:
            def recv(self, size):
                return b"x" * size

        class Pieces:
            def __init__(self, *pieces):
                self.pieces = list(pieces)

            def recv(self, _size):
                return self.pieces.pop(0) if self.pieces else b""

        with mock.patch.object(platforms, "MAX_REQUEST_BYTES", 200000):
            with self.assertRaises(ValueError):
                platforms.read_request(Endless())
        self.assertEqual(platforms.read_request(Pieces(b'{"cmd":', b'"status"}\n')), b'{"cmd":"status"}\n')
        self.assertEqual(platforms.read_request(Pieces(b'{"cmd"')), b'{"cmd"')  # the sender stopped early

    @unittest.skipUnless(WINDOWS, "a Windows named pipe")
    def test_a_request_goes_through_a_pipe_and_the_dacl_names_only_the_user_and_system(self):
        from voice_companion import winpipes
        path = os.path.join(self.dir, "control", "pipe.sock")
        os.makedirs(os.path.dirname(path))
        server = platforms.endpoint_server(path)
        token = platforms.bind_endpoint(server, path)
        self.addCleanup(server.close)
        record = platforms.read_endpoint(path)
        self.assertTrue(record["pipe"].startswith("\\\\.\\pipe\\voice-companion-"))
        self.assertEqual(token, record["token"])
        self.assertEqual(set(winpipes.dacl_sids(record["pipe"])), {winpipes.current_user_sid(), "S-1-5-18"})
        # The DACL query opened a client handle; consume that empty connection before the request.
        probe = server.accept(2.0)
        self.assertIsNotNone(probe)
        self.assertEqual(probe.recv(16), b"")
        probe.close()

        heard = []

        def serve():
            conn = platforms.accept_ready(server, 2.0)
            data = platforms.read_request(conn, first_timeout=platforms.FIRST_REQUEST_SECONDS)
            asked = json.loads(data.decode("utf-8"))
            heard.append(platforms.authorized(asked, token))
            conn.sendall((json.dumps({"ok": True, "cmd": asked["cmd"]}) + "\n").encode("utf-8"))
            conn.close()

        thread = threading.Thread(target=serve)
        thread.start()
        client, got = platforms.connect(path, timeout=2.0)
        client.sendall((json.dumps({"cmd": "status", "token": got}) + "\n").encode("utf-8"))
        self.assertEqual(json.loads(client.recv(4096).decode("utf-8")), {"ok": True, "cmd": "status"})
        client.close()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(heard, [True])

    @unittest.skipUnless(WINDOWS, "a Windows named pipe")
    def test_a_silent_client_does_not_hold_the_pipe_loop(self):
        path = os.path.join(self.dir, "control", "silent.sock")
        os.makedirs(os.path.dirname(path))
        server = platforms.endpoint_server(path)
        platforms.bind_endpoint(server, path)
        self.addCleanup(server.close)
        silent, _token = platforms.connect(path, timeout=2.0)
        conn = platforms.accept_ready(server, 2.0)
        self.assertIsNotNone(conn)
        began = time.monotonic()
        with self.assertRaises((socket.timeout, TimeoutError)):
            platforms.read_request(conn, first_timeout=platforms.FIRST_REQUEST_SECONDS)
        self.assertLess(time.monotonic() - began, 0.5)
        conn.close()
        silent.close()

    @unittest.skipUnless(WINDOWS, "a Windows named pipe")
    def test_only_an_answer_in_our_form_counts_as_an_endpoint_answering(self):
        from voice_companion import winpipes

        def judged(behaviour):
            path = os.path.join(self.dir, "control", "judge-%d.sock" % id(behaviour))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            server = platforms.endpoint_server(path)
            platforms.bind_endpoint(server, path)
            self.addCleanup(server.close)

            def serve():
                while True:
                    try:
                        conn = server.accept(0.5)
                    except OSError:
                        return
                    if conn is None:
                        return
                    try:
                        behaviour(conn)
                    except (OSError, ValueError):
                        pass
                    finally:
                        conn.close()

            threading.Thread(target=serve, daemon=True).start()
            return path

        def ours(conn):
            asked = json.loads(platforms.read_request(conn).decode("utf-8"))
            conn.sendall((json.dumps({"ok": asked.get("cmd") == "ping"}) + "\n").encode("utf-8"))

        def refuses(conn):
            platforms.read_request(conn)
            conn.sendall(b'{"ok": false, "error": "unauthorized"}\n')

        def web(conn):
            conn.recv(4096)
            conn.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")

        def silent(conn):
            time.sleep(1.5)

        self.assertTrue(platforms.endpoint_answers(judged(ours), timeout=0.3))
        self.assertTrue(platforms.endpoint_answers(judged(refuses), timeout=0.3))
        self.assertFalse(platforms.endpoint_answers(judged(web), timeout=0.3))
        self.assertFalse(platforms.endpoint_answers(judged(silent), timeout=0.3))
        missing = os.path.join(self.dir, "endpoint-no-process.sock")
        with open(missing, "w", encoding="utf-8") as handle:
            json.dump({"pipe": winpipes.pipe_name_for(os.path.join(self.dir, "gone")), "token": "the token"}, handle)
        self.assertFalse(platforms.endpoint_answers(missing))
        self.assertFalse(platforms.endpoint_answers(os.path.join(self.dir, "no-such-file.sock")))

    @unittest.skipIf(WINDOWS, "on Windows standard input and output are made UTF-8: see WindowsConsoleTest")
    def test_standard_input_and_output_are_left_as_they_are_off_windows(self):
        def settings():
            return [(getattr(getattr(sys, name), "encoding", None), getattr(getattr(sys, name), "errors", None))
                    for name in ("stdin", "stdout", "stderr")]

        before = settings()
        platforms.utf8_stdio()
        self.assertEqual(settings(), before)


if __name__ == "__main__":
    unittest.main()


@unittest.skipIf(sys.platform == "win32", "the Unix socket's accept; Windows has its pipe")
class AcceptReadyTest(unittest.TestCase):
    """A connection that is gone before it is accepted is no reason to stop serving."""

    def test_a_failed_accept_is_no_connection_and_the_select_still_decides(self):
        from unittest import mock
        from voice_companion import platforms

        class Gone:
            def accept(self):
                raise ConnectionAbortedError(53, "Software caused connection abort")

        with mock.patch.object(platforms.select, "select", return_value=([object()], [], [])):
            self.assertIsNone(platforms.accept_ready(Gone(), 0.01))
        with mock.patch.object(platforms.select, "select", side_effect=OSError(9, "Bad file descriptor")):
            with self.assertRaises(OSError):  # a server that is closed still ends the loop
                platforms.accept_ready(Gone(), 0.01)

