#!/usr/bin/env python3
"""Helpers the tests share: a stand-in for `say`, private homes, waiting for sound.

No test here makes a sound. Every voice goes to a stand-in script that writes
what it was asked to say into a log (VC_SAY), the media-key helper is off
(VC_MEDIA=0) and every state folder is a temporary one (VC_HOME). The stand-ins
themselves are in standins.py, in Python, and run on every system alike.
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from voice_companion import platforms  # noqa: E402
from voice_companion import state  # noqa: E402

# What the tests built on this module reach other than by an import, for
# scripts/dev/run_tests.py --changed: nothing. It starts `ps`, and the code
# python() is handed comes from a test, which names what that code reaches.
REACHES = []

VOICE = "Samantha (English (US))"

# The stand-in voice every test that names none gets: it writes what it was asked to say into VC_SAY_LOG
# and lasts VC_SAY_SLEEP seconds (0.1 when that is not set). Its file is "say-stub.py" in the test's folder.
SAY = "say-stub.py"


def write_say(path, **options):
    """Write the stand-in voice at `path`: the plain one unless `options` ask for more (see standins.py)."""
    import standins
    return standins.write(path, "say", **options)


def write_executable(path, content):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(content)
    os.chmod(path, 0o755)


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def wait_for(path, needle, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            data = read(path)
            if needle in data:
                return data
        except OSError:
            pass
        time.sleep(0.05)
    raise AssertionError(f"{needle!r} did not appear in {path}")


def write_config(tmp, **updates):
    """Write the settings file of the private home inside `tmp`."""
    home_dir = os.path.join(tmp, "home")
    os.makedirs(home_dir, exist_ok=True)
    config = {"voice": VOICE}
    config.update(updates)
    with open(os.path.join(home_dir, "config.json"), "w", encoding="utf-8") as handle:
        json.dump(config, handle)


def env_for(tmp, sleep="0.05"):
    """An environment for a program that must make no sound and touch no real state."""
    env = dict(os.environ)
    for name in ("CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID", "VC_OFF",
                 "VC_LAUNCH_ROOT", "VC_CONFIG", "VC_OWNER_IDLE_HOURS"):
        env.pop(name, None)
    env.update(
        {
            "VC_HOME": os.path.join(tmp, "home"),
            "VC_SAY": os.path.join(tmp, SAY),
            "VC_SAY_LOG": os.path.join(tmp, "say.log"),
            "VC_SAY_SLEEP": sleep,
            "VC_MEDIA": "0",
            "VC_SERVICES_DIR": os.path.join(tmp, "Services"),
        }
    )
    return env


def request(tmp, session, payload, timeout=2):
    """Talk to the controller of a session in the private home inside `tmp`."""
    path = os.path.join(tmp, "home", "control", session + ".sock")
    sock, token = platforms.connect(path, timeout=timeout)
    try:
        if token:
            payload = dict(payload, token=token)
        sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        data = b""
        while not data.endswith(b"\n"):
            chunk = sock.recv(65536)
            if not chunk:
                break
            data += chunk
        return json.loads(data.decode("utf-8")) if data.strip() else {}
    finally:
        sock.close()


def _pids(control):
    """The process ids that the pid files in a control folder name."""
    found = set()
    try:
        names = os.listdir(control)
    except OSError:
        return found
    for name in names:
        if name.endswith(".pid"):
            try:
                pid = int(read(os.path.join(control, name)).strip())
            except (OSError, ValueError):
                continue
            if pid > 1:
                found.add(pid)
    return found


def _running(pid):
    """True while a process is there. One that has ended and was not collected yet is not."""
    if platforms.IS_WINDOWS:
        return platforms.pid_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True  # there, and not ours to signal
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


def stop_controllers(tmp):
    """Shut every controller in the private home inside `tmp` down, and wait until they are gone.

    A controller is gone when its process has ended, and not when its socket has: it takes the socket and
    the pid file away first and goes on cleaning up. A folder removed meanwhile can be "not empty" by
    the time it is asked to go, because the controller wrote in it once more. So the pid files are read
    before the controllers are asked to leave, and then once more at every look, and the process ids
    they name must be gone. Then no socket may still take connections; one that does not is what a
    killed controller left behind, which nobody takes away.
    """
    control = os.path.join(tmp, "home", "control")
    if not os.path.isdir(control):
        return
    pids = _pids(control)
    for name in os.listdir(control):
        if name.endswith(".sock"):
            try:
                request(tmp, name[:-5], {"cmd": "shutdown"})
            except OSError:
                pass
    deadline = time.time() + 15
    while time.time() < deadline:
        pids |= _pids(control)
        if not any(_running(pid) for pid in pids) and not any(
                _listening(os.path.join(control, name)) for name in os.listdir(control) if name.endswith(".sock")):
            return
        time.sleep(0.05)


def _listening(path):
    """True while a program takes connections on the socket at `path`. A controller that was killed
    leaves its socket behind, and nothing will take that away: it is no controller."""
    try:
        probe, _token = platforms.connect(path, timeout=0.5)
    except OSError:
        return False
    probe.close()
    return True


def complete_lines(tmp):
    """The lines of the stand-in's log that a newline has ended: a stand-in that is stopped can leave its last
    line without one, and the next sentence's arguments then land on the same line."""
    try:
        log = read(os.path.join(tmp, "say.log"))
    except OSError:
        return []
    return log.split("\n")[:-1]


def spoken(tmp):
    """The lines the stand-in received as text, without its argument lines."""
    try:
        log = read(os.path.join(tmp, "say.log"))
    except OSError:
        return []
    return [line for line in log.splitlines()
            if line and line not in ("-v", "-r", VOICE, "204")]


def wait_until(predicate, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if predicate():
                return True
        except Exception:
            pass
        time.sleep(0.05)
    return False


def own_home(case):
    """A home of its own for a test that runs engine code in the test process itself, not in a child given VC_HOME:
    the state folder, its control folder and the log, which would otherwise be in the home of the whole run, point
    into a temporary folder until the test ends. Returns that home."""
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    home = os.path.join(tmp.name, "home")
    for name, path in (("VC_HOME", home), ("CONTROL_DIR", os.path.join(home, "control")),
                       ("LOG", os.path.join(home, "voice-companion.log"))):
        patch = mock.patch.object(state, name, path)
        patch.start()
        case.addCleanup(patch.stop)
    return home


# --- symbolic links -----------------------------------------------------------
# Asked once per test process, in a folder of its own: a runner with the right to make a link runs the
# tests that need one; a Windows PC without Developer Mode or the symlink privilege skips them.
_LINK = []


def link_refusal():
    """Why no symbolic link can be made here, or None when one can: asked once, in a folder of its own.

    A Windows PC without Developer Mode or the symlink privilege refuses os.symlink with WinError 1314
    ("a required privilege is not held by the client"). The tests that make links skip with this reason;
    where a link can be made, on the runner, they run.
    """
    if not _LINK:
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, "target")
            link = os.path.join(folder, "link")
            os.mkdir(target)
            try:
                os.symlink(target, link, target_is_directory=True)
            except OSError as error:
                if getattr(error, "winerror", None) == 1314:
                    _LINK.append("this PC cannot make a symbolic link (WinError 1314: a required privilege is not "
                                 "held by the client). Developer Mode or the symlink privilege is off")
                else:
                    _LINK.append("cannot make a symbolic link here: %s" % (error,))
            else:
                _LINK.append(None)
    return _LINK[0]


def skip_without_links(case):
    """Skip `case` with the reason when no symbolic link can be made here (see link_refusal)."""
    reason = link_refusal()
    if reason:
        case.skipTest(reason)


# Code for support.python: stop every engine's server at once and wait until their processes are gone.
# On Windows a server's log file stays open (and cannot be removed) until its process has ended.
STOP_ENGINES = (
    "from voice_companion import engines, platforms\n"
    "import time\n"
    "pids = []\n"
    "for name in engines.live():\n"
    "    try:\n"
    "        pids.append(engines.request(name, {'cmd': 'status'}, timeout=1.0).get('pid'))\n"
    "    except (OSError, ValueError):\n"
    "        pass\n"
    "engines.stop_all('shutdown', wait=5)\n"
    "deadline = time.time() + 5\n"
    "while any(platforms.pid_alive(pid) for pid in pids if pid) and time.time() < deadline:\n"
    "    time.sleep(0.02)\n"
)


def wait_unlinked(folder, timeout=10.0):
    """Remove the files under `folder`, waiting up to `timeout` seconds for each that another process is closing.

    On Windows a voice server's log file cannot be removed while its process still holds it, which can be a
    moment after the server stopped answering. Returns True when all are gone.
    """
    deadline = time.time() + timeout
    for base, _dirs, names in os.walk(folder):
        for name in names:
            path = os.path.join(base, name)
            while True:
                try:
                    os.unlink(path)
                    break
                except FileNotFoundError:
                    break
                except PermissionError:
                    if time.time() >= deadline:
                        return False
                    time.sleep(0.05)
                except OSError:
                    break
    return True


def unlink(path, attempts=20):
    """Remove a file, trying again for a moment where Windows refuses because another program is reading it
    (a controller polls the microphone stand-in file five times a second)."""
    for number in range(attempts):
        try:
            os.unlink(path)
            return
        except PermissionError:
            if not platforms.IS_WINDOWS or number == attempts - 1:
                raise
            time.sleep(0.05)


def suspend(pid):
    """Stand a process still where it is: SIGSTOP on macOS and Linux, NtSuspendProcess on Windows."""
    if not platforms.IS_WINDOWS:
        import signal
        os.kill(pid, signal.SIGSTOP)
        return
    _nt_process(pid, "NtSuspendProcess")


def resume(pid):
    """Let a process that `suspend` stood still go on."""
    if not platforms.IS_WINDOWS:
        import signal
        os.kill(pid, signal.SIGCONT)
        return
    _nt_process(pid, "NtResumeProcess")


def _nt_process(pid, name):
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    handle = kernel32.OpenProcess(0x0800, False, int(pid))  # PROCESS_SUSPEND_RESUME
    if not handle:
        raise OSError(ctypes.get_last_error(), "OpenProcess for process %d" % pid)
    try:
        ntdll = ctypes.WinDLL("ntdll")
        call = getattr(ntdll, name)
        call.argtypes = [wintypes.HANDLE]
        call.restype = ctypes.c_long
        status = call(handle)
        if status != 0:
            raise OSError("%s for process %d failed: %#x" % (name, pid, status))
    finally:
        kernel32.CloseHandle(handle)


def python(*code_lines):
    """The command that runs a few lines of Python against this checkout. Its output is UTF-8, as a test
    reads it: on Windows a pipe is given the console code page unless the child asks for UTF-8."""
    prelude = ("import sys; sys.path.insert(0, %r)\n"
               "sys.stdout.reconfigure(encoding='utf-8'); sys.stderr.reconfigure(encoding='utf-8')\n" % ROOT)
    return [sys.executable, "-c", prelude + "\n".join(code_lines)]
