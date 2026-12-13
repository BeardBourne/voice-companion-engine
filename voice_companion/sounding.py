#!/usr/bin/env python3
"""One voice at a time: which controller has a reading sounding.

Every session has a playback controller of its own (controller.py). The rules of a controller
keep its own readings from talking over each other. This is the rule between controllers: at
any moment at most one controller on the machine has a reading sounding.

The rule is a lock, not a convention. A controller takes the file LOCK with `flock` before it
starts a speech process, and lets it go when nothing of it sounds any more: its readings have
ended and nothing waits there, or the listener paused it. The kernel frees the lock of a
controller that dies. A controller that has something to say while another one has the voice
does not start. It keeps the reading in line, asks again from its serving loop, and starts
when the voice is free.

What comes by itself never takes the voice from another controller: a reply, an update, a
prompt line, a ping, a step, the heartbeat line. What the listener does takes it: a key that
starts speech (Play on a paused reading, Previous, Next), a `read` of the reader bridge,
`vc say --now`, the switch. The controller that acts for the listener asks the one that has
the voice to give way, with `interrupt`, and starts when the voice is free
(Controller._take_voice).

The controller that has the voice writes its session and its process number into the lock
file, and takes them out when it lets go. So anybody can read who has the voice without
locking anything: `holder`. Nothing of what is read is ever in that file.
"""
import fcntl
import json
import os
import time

from voice_companion import state

LOCK = os.path.join(state.VC_HOME, "voice.lock")


class OneVoice:
    """The one voice of the machine, as one controller takes it and lets it go."""

    def __init__(self, session):
        self.session = state.session_key(session)
        self.handle = None  # the lock file, kept open for as long as the controller lives
        self.mine = False  # this controller has the voice
        self.complained = False

    def _open(self):
        """The lock file, opened once. None when it cannot be opened.

        A file that was removed since (the state folder was cleared) is opened again: a lock on
        the file that is gone would shut nobody out.
        """
        if self.handle is not None:
            try:
                if os.fstat(self.handle.fileno()).st_ino == os.stat(LOCK).st_ino:
                    return self.handle
            except OSError:
                pass
            self.close()
        try:
            os.makedirs(os.path.dirname(LOCK), mode=0o700, exist_ok=True)
            self.handle = open(LOCK, "a+", encoding="utf-8")
            os.chmod(LOCK, 0o600)
        except OSError as error:
            self._complain(error)
        return self.handle

    def _complain(self, error):
        if not self.complained:
            self.complained = True
            state.log("VOICE lock cannot be used: %s: %s" % (type(error).__name__, str(error)[:120]))

    def take(self):
        """Take the voice when it is free. True when this controller has it, now or already.

        It never waits. Where the lock cannot be used at all (a folder that cannot be written, a
        file system without locks), nothing is shut out and nothing waits: every controller
        speaks, as before there was a rule.
        """
        if self.mine:
            return True
        handle = self._open()
        if handle is None:
            return True
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False  # another controller has it
        except OSError as error:
            self._complain(error)
            return True
        self.mine = True
        self._write({"session": self.session, "pid": os.getpid(), "since": time.time()})
        return True

    def free(self):
        """Let the voice go. The record goes first, so that nobody reads a name that no longer has it."""
        if not self.mine:
            return
        self.mine = False
        self._write(None)
        try:
            fcntl.flock(self.handle, fcntl.LOCK_UN)
        except (OSError, ValueError):
            pass

    def _write(self, record):
        """Say in the lock file who has the voice, or with None that nobody does."""
        try:
            number = self.handle.fileno()
            os.ftruncate(number, 0)
            if record is not None:
                os.write(number, json.dumps(record, separators=(",", ":")).encode("utf-8"))
        except (OSError, ValueError):
            pass  # the lock is what counts: the record is for those who look

    def close(self):
        """Let the voice go and close the file: the controller leaves."""
        self.free()
        if self.handle is not None:
            try:
                self.handle.close()
            except OSError:
                pass
            self.handle = None


def holder():
    """The key of the session whose controller has the voice now, or None.

    None when the voice is free, and when nobody can tell: the record is read in the instant
    between a controller taking the lock and writing its name. A controller that died left its
    record behind: its process is gone, so the voice is free. Nothing is locked to find this out.
    """
    record = state.read_json(LOCK)
    session = record.get("session")
    if not isinstance(session, str) or not session or not state.pid_alive(record.get("pid")):
        return None
    return session
