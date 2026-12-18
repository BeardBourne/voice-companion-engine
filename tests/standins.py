#!/usr/bin/env python3
"""The stand-ins the tests run in place of the voice, the sound player and the like, written once in Python.

A stand-in is a small script, written into the folder of a test by `write`: its name ends in `.py`, and the
engine starts it through the interpreter that runs the tests (`voices.speech_command`, `Controller._play`,
`engines/espeak.py`) on the Windows runner as on macOS and Linux. There is one description of each behaviour,
in `main` below, and no shell script to drift apart from it.

A stand-in reads the sentence it is given as UTF-8 from its standard input, and appends what it was asked to
say to the logs named by the environment, as the tests expect them: VC_SAY_LOG (the arguments, a line each,
and then the sentence), VC_SAY_PID_LOG (its own process number), VC_SOUND_LOG (the sounds asked of the player).
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def source(kind, options):
    """The Python script of one stand-in: it puts this folder on the path and calls `main`."""
    return ("import sys\nsys.path.insert(0, %r)\nimport standins\nsys.exit(standins.main(%r, %r))\n"
            % (HERE, kind, options))


def write(path, kind, **options):
    """Write a stand-in of this kind at `path`, whose name must end in `.py`. Return `path`.

    It is executable as well (VC_ESPEAK names a program, and platforms looks for one that can run), though the
    engine starts it through the interpreter. The first line says it is Python, so a stand-in that stands on a
    PATH under the name of a program (`paplay`) also runs where the system starts it by its first line.
    """
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("#!%s\n" % sys.executable + source(kind, options))
    os.chmod(path, 0o755)
    return path


def _append(path, text):
    """Add text to a log in one write, so that lines of two processes do not run into each other."""
    if not path:
        return
    data = text.encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        while data:
            data = data[os.write(fd, data):]
    finally:
        os.close(fd)


def _text():
    return sys.stdin.buffer.read().decode("utf-8", "replace")


def _alive(pid):
    """True while the process with this number runs (see platforms.pid_alive)."""
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    from voice_companion import platforms
    return platforms.pid_alive(pid)


def _sleep(text, options):
    """How long a sentence lasts: `say-seconds` beside the log first (ControllerCase.sentence_seconds), then
    VC_SAY_SLEEP, then the stand-in's own default."""
    folder = os.path.dirname(os.environ.get("VC_SAY_LOG", ""))
    if options.get("sleep_file"):
        try:
            with open(os.path.join(folder, "say-seconds"), encoding="utf-8") as handle:
                seconds = handle.read().strip()
            if seconds:
                return float(seconds)
        except OSError:
            pass
    return float(os.environ.get("VC_SAY_SLEEP") or options.get("sleep", "0.1"))


def _say(options):
    env = os.environ
    log = env.get("VC_SAY_LOG", "")
    folder = os.path.dirname(log) if log else os.getcwd()
    args = sys.argv[1:]
    text = _text()
    sounding = os.path.join(folder, "sounding")
    mine = None
    if options.get("sounding"):
        # While this voice sounds, a file named after its process is in "sounding". A second voice that begins
        # while another is alive writes its sentence into "overlaps". A voice ended abruptly (Windows ends a
        # process, and does not run its handlers) leaves its file behind; one whose process is gone is no sound.
        import signal
        try:
            signal.signal(signal.SIGTERM, lambda *_args: sys.exit(0))  # take our file away (the finally below)
        except (ValueError, OSError, AttributeError):
            pass
        os.makedirs(sounding, exist_ok=True)
        mine = os.path.join(sounding, str(os.getpid()))
        with open(mine, "w", encoding="utf-8") as handle:
            handle.write(text)
        for name in os.listdir(sounding):
            if name == str(os.getpid()):
                continue
            try:
                other = int(name)
            except ValueError:
                continue
            if _alive(other):
                _append(os.path.join(folder, "overlaps"), text + "\n")
            else:
                try:
                    os.unlink(os.path.join(sounding, name))
                except OSError:
                    pass
    if options.get("pid_log"):
        _append(env.get("VC_SAY_PID_LOG"), "%d\n" % os.getpid())
    if options.get("sounding"):
        _append(os.path.join(folder, "voices.pids"), "%d\n" % os.getpid())
    try:
        if log:
            if options.get("log_args", True):
                _append(log, "\n".join(args + [text]) + "\n")
            else:
                _append(log, text + "\n")
        if options.get("broken") and "BROKENVOICE" in text:
            sys.stderr.write("Voice not found.\n")
            return 3
        if options.get("counting"):
            number = _read(env.get("VC_SAY_PID_LOG", "")).count("\n")
            allow = os.path.join(folder, "allow")
            held = 0
            while held < 600:
                try:
                    with open(allow, encoding="utf-8") as handle:
                        given = handle.read().strip()
                except OSError:
                    given = ""
                if given.isdigit() and int(given) >= number:
                    return 0
                time.sleep(0.05)
                held += 1
            return 0
        if options.get("gate"):
            gate = os.path.join(folder, "open")
            held = 0
            while not os.path.exists(gate) and held < 600:
                time.sleep(0.05)
                held += 1
            return 0
        if options.get("interminably") and "interminably" in text:
            time.sleep(options.get("forever", 30.0))
            return 0
        if options.get("short_fast") and "SHORT" in text:
            time.sleep(0.1)
            return 0
        time.sleep(_sleep(text, options))
        return 0
    finally:
        if mine is not None:
            try:
                os.unlink(mine)
                os.rmdir(sounding)
            except OSError:
                pass


def _read(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return ""


def _sound(options):
    """A stand-in for the player of a short sound. Its last word is the file it was asked to play."""
    args = sys.argv[1:]
    style = options.get("style", "name")
    if style == "quiet":
        return 0
    log = os.environ.get("VC_SOUND_LOG", "")
    if style == "args":
        _append(log, " ".join(args) + "\n")
        return 0
    name = os.path.splitext(os.path.basename(args[-1]))[0] if args else ""
    _append(log, name + "\n")
    said = os.environ.get("VC_SOUND_SAID")
    if said:
        _append(os.environ.get("VC_SAY_LOG", ""), "(%s)\n" % name)
    return 0


def _player(options):
    """A stand-in for the desktop's sound player: it reads the sound and leaves with the code it is told
    (PLAYER_EXIT, or the stand-in's own `exit`)."""
    sys.stdin.buffer.read()
    return int(os.environ.get("PLAYER_EXIT") or options.get("exit", 0))


def _volume(options):
    """A speech process that writes the volume it was given (VC_VOLUME) to the file named as its first word."""
    sys.stdin.buffer.read()
    with open(sys.argv[1], "w", encoding="utf-8") as handle:
        handle.write(os.environ.get("VC_VOLUME", "unset"))
    return 0


def _espeak(options):
    """A stand-in for the espeak-ng program: writes the text it was given to a log and the WAV named to stdout."""
    text = sys.stdin.buffer.read()
    with open(options["log"], "wb") as handle:
        handle.write(text)
    with open(options["wav"], "rb") as handle:
        sys.stdout.buffer.write(handle.read())
    sys.stdout.buffer.flush()
    return 0


def main(kind, options=None):
    options = options or {}
    if kind == "say":
        return _say(options)
    if kind == "sound":
        return _sound(options)
    if kind == "player":
        return _player(options)
    if kind == "volume":
        return _volume(options)
    if kind == "espeak":
        return _espeak(options)
    raise SystemExit("stand-ins: no stand-in named %r" % (kind,))
