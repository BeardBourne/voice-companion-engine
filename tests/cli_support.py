#!/usr/bin/env python3
"""What the tests of the vc command line share: a private home, a stand-in for `say`, and `vc` run as typed.

The tests are in test_cli.py (the commands there are, help, voices), test_cli_switch.py (the switch, the keys
typed as commands, doctor, setup), test_cli_speed.py (speeds) and test_cli_say.py (`vc say`).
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

# What the tests built on this module reach other than by an import, for scripts/dev/run_tests.py --changed: the
# `vc` command.
REACHES = ["voice_companion/cli.py"]

CLI = os.path.join(ROOT, "voice_companion", "cli.py")
STUB_SAY = """#!/bin/sh
printf '%s\\n' "$@" >> "$VC_SAY_LOG"
cat >> "$VC_SAY_LOG"
printf '\\n' >> "$VC_SAY_LOG"
sleep "${VC_SAY_SLEEP:-0}"
"""
# The same stand-in, holding every sentence until the file "open" is next to its log (CliCase.let_go),
# so that what is cut and what follows never depends on how fast the test is. It gives up after half a
# minute, so that nothing is left behind.
GATED_STUB_SAY = STUB_SAY.replace(
    'sleep "${VC_SAY_SLEEP:-0}"\n',
    'gate="$(dirname "$VC_SAY_LOG")/open"\nheld=0\n'
    'while [ ! -e "$gate" ] && [ "$held" -lt 600 ]; do\n    sleep 0.05\n    held=$((held + 1))\ndone\n')


# A controller made slow on purpose: it says who it is at once, as a controller does, and answers `on` (and, once the
# file "slow-on" is next to its home, every other command) only `late` seconds after it is sent. With `switches` it
# turns the switch on first, as a real controller does before it says "VC on.".
SLOW_PLAYBACK = """
import json, os, socket, sys, time
sys.path.insert(0, %(root)r)
from voice_companion import protocol, state
state.ensure_dirs()
server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
server.bind(state.socket_path(%(session)r))
server.listen(8)
with open(state.pid_path(%(session)r), "w") as handle:
    handle.write(str(os.getpid()))
everything = os.path.join(os.path.dirname(state.VC_HOME), "slow-on")
while True:
    conn, _ = server.accept()
    data = b""
    while not data.endswith(b"\\n"):
        chunk = conn.recv(4096)
        if not chunk:
            break
        data += chunk
    asked = json.loads(data.decode() or "{}").get("cmd")
    if asked == "shutdown":
        break
    if asked == "on" and %(switches)r:
        state.set_disabled(False)
    if asked == "on" or (asked != "ping" and os.path.exists(everything)):
        time.sleep(%(late)r)
    try:
        conn.sendall((json.dumps({"ok": True, "session": %(session)r, "protocol": protocol.CONTROL}) + "\\n").encode())
    except OSError:
        pass
    conn.close()
"""


def installed_english_voice():
    """A voice name `say` knows on this machine, whatever macOS calls it."""
    try:
        listing = subprocess.run(["/usr/bin/say", "-v", "?"], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    names = [line.split(" en_US ")[0].strip() for line in listing.splitlines() if " en_US " in line]
    for name in names:
        if name.startswith("Samantha"):
            return name
    return names[0] if names else None


class CliCase(unittest.TestCase):
    """`vc` in a private home, with a stand-in for `say`; holds no tests."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.home = os.path.join(self.dir, "home")
        stub = os.path.join(self.dir, "say-stub")
        with open(stub, "w", encoding="utf-8") as handle:
            handle.write(STUB_SAY)
        os.chmod(stub, 0o755)
        self.env = dict(os.environ)
        for name in ("CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID", "VC_OFF"):
            self.env.pop(name, None)
        self.env.update({"VC_HOME": self.home, "VC_SAY": stub, "VC_MEDIA": "0",
                         "VC_SAY_LOG": os.path.join(self.dir, "say.log"),
                         "VC_SERVICES_DIR": os.path.join(self.dir, "Services")})

    def tearDown(self):
        self.vc("off")
        for key in ("s-one", "s-two", "vc-say"):
            self.vc("--session", key, "stop")
        support.stop_controllers(self.dir)  # gone, and not only asked to go, before their folder is
        subprocess.run([sys.executable, "-c", (
            "import sys; sys.path.insert(0, %r)\n"
            "from voice_companion import client; client.shutdown_all()" % ROOT)],
            env=self.env, capture_output=True, timeout=10)
        self.tmp.cleanup()

    def vc(self, *args):
        return subprocess.run([sys.executable, CLI, *args], capture_output=True, text=True,
                              env=self.env, timeout=20)

    def config(self):
        with open(os.path.join(self.home, "config.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def wait_log(self, needle, timeout=8.0):
        deadline, log = time.time() + timeout, ""
        while time.time() < deadline:
            try:
                with open(os.path.join(self.dir, "say.log"), encoding="utf-8") as handle:
                    log = handle.read()
            except OSError:
                log = ""
            if needle in log:
                return log
            time.sleep(0.05)
        raise AssertionError("%r was not spoken; log: %r" % (needle, log[-300:]))

    def use_stub_voice(self):
        """Name a voice in the file itself, so playback always goes to the `say` stub."""
        os.makedirs(self.home, exist_ok=True)
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as handle:
            json.dump({"voice": "Samantha (English (US))"}, handle)

    def history(self, session):
        """The readings a session's controller lists, as it lists them: [{"status": ..., "title": ..., ...}]."""
        code = ("import sys, json; sys.path.insert(0, %r)\n"
                "from voice_companion import client\n"
                "print(json.dumps(client.command(%r, 'history').get('history', [])))" % (ROOT, session))
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=self.env, timeout=10)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def seed(self, code):
        prelude = "import sys, time; sys.path.insert(0, %r)\nfrom voice_companion import ownership\n" % ROOT
        result = subprocess.run([sys.executable, "-c", prelude + code], capture_output=True,
                                text=True, env=self.env, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def slow_playback(self, switches, late=4.0):
        """A stand-in controller for `vc-say` that answers `on` only `late` seconds after it is sent: a controller made
        slow on purpose. With `switches` it turns the switch on first, as a real one does before "VC on."."""
        code = SLOW_PLAYBACK % {"root": ROOT, "session": "vc-say", "switches": switches, "late": late}
        proc = subprocess.Popen([sys.executable, "-c", code], env=self.env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (proc.kill(), proc.wait()))
        pid = os.path.join(self.home, "control", "vc-say.pid")
        self.assertTrue(support.wait_until(lambda: os.path.exists(pid), 10), "the stand-in did not listen")
        return proc

    def vc_patient(self, *args, patience=1):
        """`vc ARGS` as a front end that someone waits for runs it: no wait for the controller longer than `patience`."""
        code = ("import sys; sys.path.insert(0, %r)\nfrom voice_companion import cli, client\n"
                "client.PATIENCE = %r\nsys.exit(cli.main(sys.argv[1:]))" % (ROOT, patience))
        return subprocess.run([sys.executable, "-c", code, *args], capture_output=True, text=True, env=self.env,
                              timeout=20)

    @staticmethod
    def typed_commands(text):
        """The command words a `vc help` lists: the first word of each thing typed, and the list of what was typed."""
        typed = [line[3:29].strip() for line in text.splitlines() if line.startswith("vc ")]
        words = {part.split()[0] for entry in typed for part in entry.split("|") if part.strip()}
        return words, [entry for entry in typed if entry]

    def run_where_the_slash_is_typed(self, *args):
        """Run a command the way a front end inside a session does: with the command written `/vc`."""
        code = ("import sys; sys.path.insert(0, %r)\n"
                "from voice_companion import cli\n"
                "cli.TYPED = '/vc'\n"
                "print(cli.run(sys.argv[1:])[1], end='')\n" % ROOT)
        done = subprocess.run([sys.executable, "-c", code, *args], capture_output=True, text=True, env=self.env,
                              timeout=20)
        self.assertEqual(done.stderr, "")
        return done.stdout

    def wait_count(self, needle, count, timeout=10.0):
        deadline, log = time.time() + timeout, ""
        while time.time() < deadline:
            try:
                with open(os.path.join(self.dir, "say.log"), encoding="utf-8") as handle:
                    log = handle.read()
            except OSError:
                log = ""
            if log.count(needle) >= count:
                return log
            time.sleep(0.05)
        raise AssertionError("%r was not spoken %d times; log: %r" % (needle, count, log[-300:]))

    @staticmethod
    def calls(log):
        """[(rate, text)] of what the `say` stub was asked: -v, the voice, -r, the rate, the text."""
        found, lines, index = [], log.split("\n"), 0
        while index < len(lines):
            if lines[index] == "-v" and index + 4 < len(lines) and lines[index + 2] == "-r":
                found.append((int(lines[index + 3]), lines[index + 4]))
                index += 5
            else:
                index += 1
        return found

    def hold_voice(self):
        """Every sentence of the stand-in voice is held until `let_go`."""
        support.write_executable(os.path.join(self.dir, "say-stub"), GATED_STUB_SAY)

    def let_go(self):
        with open(os.path.join(self.dir, "open"), "w", encoding="utf-8"):
            pass

    def wait_quiet(self, timeout=10.0, session="vc-say"):
        """Wait until the controller of `vc say` (or of `session`) has nothing playing or waiting."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            status = support.request(self.dir, session, {"cmd": "status"})
            if not status["playing"] and not status["queue"]:
                return
            time.sleep(0.05)
        raise AssertionError("the voice did not go quiet")

    def article_left_in_its_own_session(self):
        """While nobody had the voice, `vc say` read in a controller of its own; then a session took the voice.

        As a session that starts takes a voice nobody has (the plugin's SessionStart), without hushing
        anything. Every sentence of the stand-in voice is held, so the article is still being read.
        """
        self.use_stub_voice()
        self.hold_voice()
        self.assertEqual(self.vc("say", "Article one. Article two. Article three.").returncode, 0)
        self.wait_log("Article one.")
        self.seed("ownership.is_owner('s-one', '/work/alpha')\n")
