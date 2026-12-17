#!/usr/bin/env python3
"""The places where the engine meets the platform it runs on.

Everything a Windows machine does differently from a Mac or a Linux desktop lives here, and
nothing here changes what those do: their tests pass without an edit.

  - file locks: flock on macOS and Linux, msvcrt byte locks on Windows;
  - whether a process lives, and ending one;
  - starting a child that outlives its caller (a controller, a voice's server), and one
    with no console window (a speech process);
  - the endpoint of a controller or a voice's server: a Unix socket on macOS and Linux, and
    on Windows a loopback socket with a token, named by a small file in the state folder;
  - replacing a file another program may be reading, which Windows refuses for a moment;
  - the time this machine started;
  - standard input and output as UTF-8, whatever the console's code page is;
  - reading a pipe where Windows cannot select on it.

Standard library and ctypes only.
"""
import os
import secrets
import socket
import subprocess
import sys
import time

IS_WINDOWS = os.name == "nt"
IS_MAC = sys.platform == "darwin"

# --- file locks ---------------------------------------------------------------

if IS_WINDOWS:
    import msvcrt

    def try_lock(handle):
        """Lock the first byte of the open file without waiting. False when somebody has it.

        The lock is on byte 0 only (see sounding.py): Windows refuses reads of a locked byte to
        other processes, so what is written beside it is read from byte 1 on.
        """
        try:
            fd = handle.fileno()
            if os.fstat(fd).st_size == 0:
                os.lseek(fd, 0, os.SEEK_SET)
                os.write(fd, b"\0")  # byte 0 is what is locked; a file of no length cannot be
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError as error:
            if getattr(error, "errno", None) in (13, 36, None):  # EACCES, EDEADLK: somebody has it
                return False
            if isinstance(error, PermissionError):
                return False
            raise

    def lock(handle, poll=0.02):
        """Take the lock, waiting for whatever holds it."""
        while not try_lock(handle):
            time.sleep(poll)
        return True

    def unlock(handle):
        try:
            fd = handle.fileno()
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except (OSError, ValueError):
            pass

else:
    import fcntl

    def try_lock(handle):
        """Lock the open file without waiting. False when another process has it."""
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False

    def lock(handle, poll=0.0):
        fcntl.flock(handle, fcntl.LOCK_EX)
        return True

    def unlock(handle):
        try:
            fcntl.flock(handle, fcntl.LOCK_UN)
        except (OSError, ValueError):
            pass


# --- processes ----------------------------------------------------------------

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    _PROCESS_TERMINATE = 0x0001
    _STILL_ACTIVE = 259
    _k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    _k32.GetExitCodeProcess.restype = wintypes.BOOL
    _k32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
    _k32.TerminateProcess.restype = wintypes.BOOL
    _k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _k32.CloseHandle.restype = wintypes.BOOL
    _k32.GetTickCount64.argtypes = ()
    _k32.GetTickCount64.restype = ctypes.c_ulonglong

    def pid_alive(value):
        """True when a process with this number runs.

        Never `os.kill(pid, 0)` here: on Windows any signal but the two console events ends the
        process it is sent to. A process we cannot open is not ours to judge, and counts as gone.
        """
        try:
            pid = int(value or 0)
        except (TypeError, ValueError):
            return False
        if pid <= 1:
            return False
        handle = _k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            if not _k32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == _STILL_ACTIVE
        finally:
            _k32.CloseHandle(handle)

    def terminate_pid(pid):
        """End a process at once. True when it was asked to end."""
        handle = _k32.OpenProcess(_PROCESS_TERMINATE, False, int(pid))
        if not handle:
            return False
        try:
            return bool(_k32.TerminateProcess(handle, 1))
        finally:
            _k32.CloseHandle(handle)

    def machine_start_time():
        """When this machine started, in seconds since 1970, or None if unknown."""
        try:
            return time.time() - _k32.GetTickCount64() / 1000.0
        except (AttributeError, OSError, ValueError):
            return None

else:
    import signal as _signal

    def pid_alive(value):
        """True when a process with this number runs."""
        try:
            pid = int(value or 0)
        except (TypeError, ValueError):
            return False
        if pid <= 1:
            return False
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

    def terminate_pid(pid):
        """Ask a process to stop."""
        try:
            os.kill(int(pid), _signal.SIGTERM)
            return True
        except OSError:
            return False

    def machine_start_time():
        """When this machine started, in seconds since 1970, or None if unknown."""
        try:
            return time.time() - time.clock_gettime(time.CLOCK_MONOTONIC)
        except (AttributeError, OSError):
            return None


def spawn_detached(argv, **kwargs):
    """Start a program that outlives the caller, with no console window and no pipe of the caller's.

    A controller or a voice's server must survive the hook that started it and its console: its
    standard input, output and error go to nothing, and it inherits none of the caller's handles.
    """
    kwargs.setdefault("stdin", subprocess.DEVNULL)
    kwargs.setdefault("stdout", subprocess.DEVNULL)
    kwargs.setdefault("stderr", subprocess.DEVNULL)
    kwargs.setdefault("close_fds", True)
    if IS_WINDOWS:
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | flags
        kwargs.pop("start_new_session", None)
    else:
        kwargs.setdefault("start_new_session", True)
    return subprocess.Popen(argv, **kwargs)


def child_kwargs():
    """Keywords for one short-lived child, such as a speech process: no window, and a group to end."""
    if IS_WINDOWS:
        return {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def can_suspend():
    """True where a speech process can be stopped with SIGSTOP and continued with SIGCONT."""
    return not IS_WINDOWS


# --- endpoint of a controller or a voice's server -------------------------------

def endpoint_file(path):
    """Where the endpoint of a session or an engine is recorded.

    On macOS and Linux the endpoint is a Unix socket at this path, moved to a short temporary
    folder when the home folder is long. On Windows there is no Unix socket to rely on: the file
    holds the port of a loopback socket and the token every request must carry (see bind_endpoint).
    """
    if IS_WINDOWS:
        return path
    from voice_companion import state
    return state.socket_file(path)


def _write_endpoint(path, record):
    import json
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(record, handle)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    replace_file(tmp, path)


def read_endpoint(path):
    """The {"host", "port", "token"} a Windows endpoint file holds, or None."""
    import json
    try:
        with open(path, "r", encoding="utf-8") as handle:
            record = json.load(handle)
    except (OSError, ValueError):
        return None
    if (isinstance(record, dict) and isinstance(record.get("port"), int)
            and isinstance(record.get("token"), str) and record.get("token")):
        return record
    return None


def bind_endpoint(server, path):
    """Bind `server` to `path` and make it reachable. Return the token, or None on a Unix socket.

    On Windows the server listens on 127.0.0.1 at a port the system chooses, and the endpoint
    file (in the private state folder of the user, mode 0600) names the port and a token of its
    own. Every request must carry the token: the loopback port alone lets any program of any
    user on the machine connect, where a Unix socket's mode kept them out.
    """
    if not IS_WINDOWS:
        server.bind(path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return None
    server.bind(("127.0.0.1", 0))
    token = secrets.token_hex(32)
    _write_endpoint(path, {"host": "127.0.0.1", "port": server.getsockname()[1], "token": token})
    return token


def connect(path, timeout=2.0):
    """A connected stream socket to the endpoint recorded at `path`. Return (socket, token or None)."""
    if not IS_WINDOWS:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            sock.connect(path)
        except OSError:
            sock.close()
            raise
        return sock, None
    record = read_endpoint(path)
    if record is None:
        raise FileNotFoundError(2, "no endpoint", path)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((record["host"], record["port"]))
    except OSError:
        sock.close()
        raise
    return sock, record["token"]


def authorized(payload, token):
    """True when a request carries the endpoint's token (always true on a Unix socket)."""
    if token is None:
        return True
    return isinstance(payload, dict) and payload.get("token") == token


# --- replacing a file -------------------------------------------------------------

def replace_file(source, target, attempts=40, pause=0.025):
    """os.replace, tried again for a moment where the system refuses while another program reads the target.

    Windows will not rename a file another process has open (a hook reading the state folder,
    the settings, the pointer). It does for a moment: the attempt is repeated with a growing
    pause, up to about a second. On macOS and Linux the first attempt succeeds.
    """
    delay = pause
    for number in range(attempts):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if not IS_WINDOWS or number == attempts - 1:
                raise
            time.sleep(delay)
            delay = min(0.2, delay * 1.5)


# --- text -----------------------------------------------------------------------

def utf8_stdio():
    """Standard input, output and error as UTF-8, whatever the console's code page is.

    A Windows console or pipe has a code page of its own (932 on a Japanese machine, 1252 on
    an English one), and the product's words and texts are Japanese, Chinese and Spanish too.
    """
    for name in ("stdin", "stdout", "stderr"):
        stream = getattr(sys, name, None)
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace" if name == "stdin" else "strict")
        except (ValueError, OSError):
            pass


# --- a pipe where select does not work --------------------------------------------

def pipe_selectable(stream):
    """True where select() can watch this pipe, as on macOS and Linux; never on Windows."""
    return not IS_WINDOWS


class PipeReader:
    """Read a pipe in a thread, for a platform that cannot select on one.

    Windows selects on sockets only. A thread reads whatever is there as it comes and keeps it
    until the caller asks for it; a caller may wait a moment for the first bytes.
    """

    def __init__(self, stream):
        import threading
        self.stream = stream
        self.buffer = b""
        self.eof = False
        self.cond = threading.Condition()
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()

    def _fd(self):
        return self.stream if isinstance(self.stream, int) else self.stream.fileno()

    def _read(self):
        while True:
            try:
                piece = os.read(self._fd(), 4096)
            except (OSError, ValueError):
                piece = b""
            with self.cond:
                if piece:
                    self.buffer += piece
                else:
                    self.eof = True
                self.cond.notify_all()
            if not piece:
                return

    def read_available(self, wait=0.0):
        """What has arrived since the last look, waiting up to `wait` seconds for something to come."""
        with self.cond:
            if not self.buffer and not self.eof and wait > 0:
                self.cond.wait(wait)
            found, self.buffer = self.buffer, b""
        return found

    def close(self):
        if not isinstance(self.stream, int):
            try:
                self.stream.close()
            except OSError:
                pass
