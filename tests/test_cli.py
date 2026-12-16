#!/usr/bin/env python3
"""The vc command line: the commands there are, settings are checked, text is read, the Quick Action is made."""
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from voice_companion import cli as vc_cli  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the `vc` command.
REACHES = ["voice_companion/cli.py"]

CLI = os.path.join(ROOT, "voice_companion", "cli.py")
STUB_SAY = """#!/bin/sh
printf '%s\\n' "$@" >> "$VC_SAY_LOG"
cat >> "$VC_SAY_LOG"
printf '\\n' >> "$VC_SAY_LOG"
sleep "${VC_SAY_SLEEP:-0}"
"""
# The same stand-in, holding every sentence until the file "open" is next to its log (CliTest.let_go),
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


ENGLISH_VOICE = installed_english_voice()


class CliTest(unittest.TestCase):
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

    def test_on_turns_the_switch_on_and_says_so_when_playback_does_not_answer_in_time(self):
        # `vc on` sent `on` with a wait of two seconds that nothing caught: a new controller that was still listing
        # the voices made it end with a traceback and print nothing, and it left the switch to the controller.
        self.use_stub_voice()
        self.assertEqual(self.vc("off").stdout.strip(), "Voice Companion is off.")
        slow = self.slow_playback(switches=False)
        done = self.vc_patient("on")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(done.stdout.strip(), vc_cli.ON_UNHEARD)
        self.assertFalse(os.path.exists(os.path.join(self.home, "disabled")))  # on, whatever playback does
        slow.kill()
        slow.wait()

    def test_on_says_its_line_when_playback_turned_the_switch_on_and_answered_late(self):
        self.use_stub_voice()
        self.vc("off")
        slow = self.slow_playback(switches=True)
        done = self.vc_patient("on")
        self.assertEqual((done.returncode, done.stderr, done.stdout.strip()), (0, "", "Voice Companion is on."))
        self.assertFalse(os.path.exists(os.path.join(self.home, "disabled")))
        slow.kill()
        slow.wait()

    def test_a_key_typed_as_a_command_says_so_when_playback_does_not_answer_in_time(self):
        self.use_stub_voice()
        slow = self.slow_playback(switches=False, late=30.0)
        with open(os.path.join(self.dir, "slow-on"), "w"):
            pass  # `pause` is as slow as `on`: see SLOW_PLAYBACK
        done = subprocess.run([sys.executable, CLI, "--session", "vc-say", "pause"], capture_output=True, text=True,
                              env=self.env, timeout=20)
        self.assertEqual((done.returncode, done.stderr), (1, ""))
        self.assertEqual(done.stdout.strip(), "Playback did not answer in time. Try again in a moment.")
        slow.kill()
        slow.wait()

    def test_switch_settings_take_only_on_or_off(self):
        self.assertEqual(self.vc("config", "languages", "off").stdout.strip(), "languages=off")
        self.assertFalse(self.config()["languages"])
        bad = self.vc("config", "languages", "enabled")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("takes on or off", bad.stdout)
        self.assertFalse(self.config()["languages"])
        self.assertEqual(self.vc("config", "now-playing-title", "no").stdout.strip(), "now_playing_title=off")

    def test_unknown_voice_is_rejected(self):
        bad = self.vc("voice", "Samantah")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("No installed voice is named Samantah", bad.stdout)
        self.assertIn("Run `vc voice` to list them", bad.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.home, "config.json")))  # nothing was chosen
        if not ENGLISH_VOICE:
            self.skipTest("no English voice is installed")
        good = self.vc("voice", ENGLISH_VOICE)
        self.assertEqual(good.returncode, 0, good.stdout)
        self.assertIn("The voice is now ", good.stdout)
        self.assertEqual(self.config()["voice"], ENGLISH_VOICE)
        # The name may be typed as several words, as in a typed command.
        self.assertEqual(self.vc("voice", *ENGLISH_VOICE.split()).returncode, 0)
        self.assertEqual(self.config()["voice"], ENGLISH_VOICE)
        self.assertEqual(self.vc("voice", "auto").returncode, 0)
        self.assertEqual(self.config()["voice"], "auto")
        # The settings file takes the same words, as an escape hatch.
        self.assertEqual(self.vc("config", "voice", "Samantah").returncode, 1)
        self.assertEqual(self.vc("config", "voice", ENGLISH_VOICE).returncode, 0)

    def test_a_voice_that_is_not_named_lists_the_voices_that_match_it(self):
        out = self.vc("voice", "en")
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertIn("No voice is named en. These voices match it:", out.stdout)
        self.assertIn("Use one of these names with `vc voice NAME`.", out.stdout)
        self.assertNotIn("kokoro:", out.stdout)  # the voices the user has: no engine is installed in this home
        self.assertFalse(os.path.exists(os.path.join(self.home, "config.json")))  # nothing was chosen
        nothing = self.vc("voice", "zzzz")
        self.assertEqual(nothing.returncode, 1)
        self.assertNotIn("These voices match", nothing.stdout)

    @unittest.skipUnless(sys.platform == "linux", "the selection is read through wl-paste or xclip on Linux")
    def test_say_reads_the_primary_selection(self):
        tools = os.path.join(self.dir, "tools")
        os.makedirs(tools)
        stub = os.path.join(tools, "xclip")
        with open(stub, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\nprintf 'Selected words.'\n")
        os.chmod(stub, 0o755)
        self.env["PATH"] = tools + os.pathsep + self.env.get("PATH", "")
        self.env.pop("WAYLAND_DISPLAY", None)
        out = self.vc("say", "--selection", "--now")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        support.wait_for(os.path.join(self.dir, "say.log"), "Selected words.")

    def test_voice_for_one_language(self):
        if not ENGLISH_VOICE:
            self.skipTest("no English voice is installed")
        self.assertEqual(self.vc("config", "voice.en").stdout.strip(), "voice.en=auto")
        good = self.vc("config", "voice.EN", ENGLISH_VOICE)
        self.assertEqual(good.stdout.strip(), "voice.en=" + ENGLISH_VOICE)
        self.assertEqual(self.config()["voices"], {"en": ENGLISH_VOICE})
        self.assertIn("voice.en=" + ENGLISH_VOICE, self.vc("config").stdout)
        self.assertIn("(your choice)", self.vc("voice").stdout)
        bad = self.vc("config", "voice.ja", "Kyokoo")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("vc voice ja", bad.stdout)
        self.assertEqual(self.vc("config", "voice.japanese!", ENGLISH_VOICE).returncode, 1)
        self.assertEqual(self.vc("config", "voice.en", "auto").stdout.strip(), "voice.en=auto")
        self.assertEqual(self.config()["voices"], {})

    def test_a_speed_for_one_language(self):
        done = self.vc("config", "rate.es", "140")
        self.assertEqual(done.stdout.strip(), "rate.es=140")
        self.assertEqual(self.config()["rates"], {"es": 140})
        self.assertIn("rate.es=140", self.vc("config").stdout)
        self.assertEqual(self.vc("config", "rate.es").stdout.strip(), "rate.es=140")
        self.assertEqual(self.vc("config", "rate.es", "10").returncode, 1)
        self.assertEqual(self.vc("config", "rate.japanese!", "140").returncode, 1)
        self.assertEqual(self.vc("config", "rate.es", "204").stdout.strip(), "rate.es=204")
        self.assertEqual(self.config()["rates"], {})  # the setting's own speed: no line of its own

    def test_the_voice_of_other_sessions(self):
        shown = self.vc("voice", "others")
        self.assertEqual(shown.returncode, 0, shown.stdout)
        self.assertIn("Other sessions speak in the main session's voice.", shown.stdout)
        self.assertIn("vc voice others NAME", shown.stdout)
        bad = self.vc("voice", "others", "Samantah")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("No installed voice is named Samantah", bad.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.home, "config.json")))  # nothing was chosen
        self.assertIn("vc voice others NAME", self.vc("voice", "others", "en").stdout)  # a filter lists what matches
        if not ENGLISH_VOICE:
            self.skipTest("no English voice is installed")
        good = self.vc("voice", "others", *ENGLISH_VOICE.split())  # typed as several words, too
        self.assertEqual(good.returncode, 0, good.stdout)
        self.assertIn("en: other sessions now speak in ", good.stdout)
        self.assertEqual(self.config()["others_voices"], {"en": ENGLISH_VOICE})  # under its own language
        self.assertEqual(self.config().get("voice", "auto"), "auto")  # the voice of all is left alone
        shown = self.vc("voice", "others").stdout
        self.assertIn("en: other sessions speak in ", shown)
        self.assertIn("vc voice others auto` gives them the main session's voice again", shown)
        self.assertIn("others_voice.en=" + ENGLISH_VOICE, self.vc("config").stdout)
        self.assertIn("vc voice others auto", self.vc("voice").stdout)
        self.assertEqual(self.vc("voice", "others", "auto").stdout.strip(),
                         "Other sessions speak in the main session's voice again.")
        self.assertIn("auto is the main session's voice", self.vc("help").stdout)
        self.assertIn("Other sessions speak in the main session's voice;", self.vc("voice").stdout)
        self.assertEqual(self.config()["others_voices"], {})
        # The settings file takes the same words, as an escape hatch.
        self.assertEqual(self.vc("config", "others-voice", "Samantah").returncode, 1)
        self.assertTrue(self.vc("config", "others-voice", ENGLISH_VOICE).stdout.strip().startswith("en: other sessions now"))
        self.assertEqual(self.vc("config", "others-voice.en").stdout.strip(), "others_voice.en=" + ENGLISH_VOICE)

    def test_voice_alone_lists_a_voice_per_language(self):
        out = self.vc("voice").stdout
        for language in ("en", "ja", "zh", "es"):
            self.assertRegex(out, r"(?m)^%s\s+\S" % language)
        self.assertIn("vc voice NAME", out)
        self.assertIn("vc config voice.ja NAME", out)
        for gone in ("vc voices", "vc status", "vc history"):
            self.assertNotIn(gone, out)

    def test_speed_has_limits(self):
        said = self.vc("speed", "240")
        self.assertEqual((said.returncode, said.stdout.strip()), (0, "The voice now speaks 240 words a minute."))
        self.assertEqual(self.config()["rate"], 240)
        for bad in ("fast", "20", "900", "4.5", "0.4"):  # neither words a minute nor a multiple, bare or written
            result = self.vc("speed", bad)
            self.assertEqual(result.returncode, 1, bad)
            self.assertIn("Speed is a number of words a minute from 90 to 400. The default is 204.", result.stdout)
        self.assertEqual(self.config()["rate"], 240)
        # Alone, it says the speed (see test_the_speed_alone_says_the_multiple_and_the_normal_speed); the settings
        # file takes the same number, as an escape hatch.
        self.assertEqual(self.vc("speed").stdout.splitlines()[0], "1× (240 words a minute; normal speed 240)")
        self.assertEqual(self.vc("config", "rate", "250").stdout.strip(), "rate=250")
        self.assertEqual(self.vc("config", "rate", "900").returncode, 1)
        self.assertEqual(self.config()["rate"], 250)

    def test_media_keys_off_without_a_helper_harms_nothing(self):
        # A missing helper has no process id. Signalling id 0 would stop every
        # process in the caller's group, so this runs in a group of its own.
        result = subprocess.run([sys.executable, CLI, "config", "media-keys", "off"], capture_output=True,
                                text=True, env=self.env, timeout=20, start_new_session=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "media_keys=off")

    def test_unknown_setting(self):
        result = self.vc("config", "volume", "11")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Unknown setting", result.stdout)

    def test_help_explains_the_media_keys(self):
        out = self.vc("help").stdout
        self.assertIn("Double-press that key. Stop: end what plays, and drop what waits.", out)
        self.assertIn("vc say", out)
        # What two quick presses do, in matching words for the two keys: a paragraph, and at the edges the
        # reading before or after (Controller.paragraph_back and paragraph_forward; tests.test_playback).
        self.assertIn("The previous media key. Go back to the sentence before this one, wherever in it you are.", out)
        self.assertIn("Double-press that key. Go back to the start of the paragraph before this one; from the first "
                      "paragraph, to the last paragraph of the reading before it (in the first reading, to its "
                      "start).", out)
        self.assertIn("Double-press that key. Skip to the start of the next paragraph; from the last paragraph, to "
                      "the next reading.", out)
        self.assertIn("previous | next", out)
        self.assertIn("what the keys do: once a sentence, twice quickly a paragraph", out)
        self.assertNotIn("quickly a reading", out)
        self.assertNotIn("Say the sentence again", out)
        # The reader has no sessions of its own to move the voice between.
        for word in ("vc here", "vc sessions", "vc move", "vc report"):
            self.assertNotIn(word, out)

    @staticmethod
    def typed_commands(text):
        """The command words a `vc help` lists: the first word of each thing typed, and the list of what was typed."""
        typed = [line[3:29].strip() for line in text.splitlines() if line.startswith("vc ")]
        words = {part.split()[0] for entry in typed for part in entry.split("|") if part.strip()}
        return words, [entry for entry in typed if entry]

    def test_the_commands_there_are(self):
        from voice_companion import cli
        self.assertEqual(sorted(cli.command_names()),
                         sorted(["on", "off", "help", "doctor", "play", "pause", "stop", "previous", "next", "keys",
                                 "voice", "speed", "faster", "slower", "test", "say", "setup"]))
        # Hidden: the settings file, and what programs and installers start.
        self.assertEqual(sorted(cli.command_names(hidden=True)), ["bridge", "config", "helpers", "mcp", "state"])

    def test_help_lists_every_command_once_and_the_hidden_ones_never(self):
        from voice_companion import cli
        out = self.vc("help").stdout
        words, typed = self.typed_commands(out)
        self.assertEqual(words, set(cli.command_names()))
        self.assertEqual(len(typed), len(set(typed)), typed)
        for hidden in cli.command_names(hidden=True):
            self.assertNotIn("vc " + hidden, out)
        self.assertEqual(self.vc("--help").stdout, out)  # and the usual way to ask gives the same
        self.assertEqual(self.vc("-h").stdout, out)

    def test_a_front_end_lists_its_own_commands_after_the_state_and_help(self):
        from voice_companion import cli

        class FrontEnd(cli.Profile):
            help_lines = (cli.command_line("read", "read mode"),)

            def add_parsers(self, sub):
                sub.add_parser("read")

        lines = [line for line in cli.help_text(FrontEnd()).splitlines() if line.startswith("vc ")]
        names = [line[3:29].split()[0] if line[3:29].strip() else "" for line in lines]  # "" is the state's line
        self.assertEqual(names[:4], ["", "help", "read", "on"])
        self.assertEqual(lines[2], "vc read                      read mode")
        self.assertEqual(cli.command_names(FrontEnd())[-1], "read")
        # The reader on its own has no such line, and a command only a front end has is no command of the reader.
        self.assertNotIn("vc read", cli.help_text())
        self.assertEqual(cli.run(["read"])[0], 1)

    def test_bare_vc_shows_the_state_and_says_nothing(self):
        self.use_stub_voice()
        out = self.vc()
        self.assertEqual((out.returncode, out.stdout.splitlines()[0]), (0, "enabled=True"))
        self.assertIn("No playback controller is running.", out.stdout)
        self.assertEqual(self.vc("--session", "s-one").stdout, out.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "say.log")))  # nothing was said
        self.assertEqual([name for name in os.listdir(os.path.join(self.home, "control"))
                          if name.endswith(".sock")] if os.path.isdir(os.path.join(self.home, "control")) else [], [])
        self.vc("off")
        self.assertEqual(self.vc().stdout.splitlines()[0], "enabled=False")

    def test_the_commands_that_are_gone_are_not_commands(self):
        for word in ("status", "history", "replay", "back", "forward", "resume", "interrupt", "toggle", "voices",
                     "sessions", "here", "move"):
            for typed in ((word,), ("--session", "s-one", word)):
                out = self.vc(*typed)
                self.assertEqual((out.returncode, out.stdout.strip()),
                                 (1, "`%s` is not a command. Type `vc help` for the commands." % word), typed)
        self.assertEqual(self.vc("replay", "2").returncode, 1)  # a command is the first word that is no option

    def test_a_line_that_cannot_be_run_as_typed_gets_one_line_and_never_the_usage(self):
        # Inside a session a front end shows what this prints: argparse's usage listed the hidden commands too.
        for typed, said in (
            (("on", "please"), "`on` takes nothing after it. Type `vc help` for the commands."),
            (("--session", "s-one", "help", "me"), "`help` takes nothing after it. Type `vc help` for the commands."),
            # Only the words a command does not take are named: `speed` takes a number.
            (("speed", "230", "now"), "`speed` does not take `now`. Type `vc help` for the commands."),
            (("helpers",), "`helpers` needs more after it. Type `vc help` for the commands."),
            (("helpers", "bogus"), "`helpers` does not take `bogus`. Type `vc help` for the commands."),
            (("--bogus",), "`--bogus` is not a command. Type `vc help` for the commands."),
            # A shortened --help is no way into argparse's usage either.
            (("speed", "--he"), "`speed` does not take `--he`. Type `vc help` for the commands."),
            (("--session", "s-one", "pause", "--hel"), "`pause` takes nothing after it. Type `vc help` for the commands."),
            (("voice", "Samantha", "--h"), "`voice` does not take `--h`. Type `vc help` for the commands."),
        ):
            out = self.vc(*typed)
            self.assertEqual((out.returncode, out.stdout.strip(), out.stderr), (1, said, ""), typed)
        # -h and --help are the help wherever they are, also after the --session a front end puts first.
        listing = self.vc("help").stdout
        for typed in (("--session", "s-one", "-h"), ("--session", "s-one", "--help"), ("pause", "-h")):
            out = self.vc(*typed)
            self.assertEqual((out.returncode, out.stdout), (0, listing), typed)

    def test_help_says_what_next_does_with_nothing_newer_and_what_voice_shows(self):
        out = self.vc("help").stdout
        self.assertIn("The next media key. Skip to the next sentence; with nothing newer, say where things stand.", out)
        self.assertIn("the voice: with a name, use it; without one, the voice each language gets", out)
        self.assertNotIn("list the voices", out)

    def test_the_keys_say_that_the_voice_is_off(self):
        # A controller lives on after `vc off`; the keys used to print its bare answer, "disabled".
        self.use_stub_voice()
        self.env["VC_IDLE_EXIT"] = "60"
        self.seed("ownership.is_owner('s-one', '/work/alpha')\n"
                  "from voice_companion import client\n"
                  "client.enqueue('s-one', 'A short reply.', 'r1', 'Samantha (English (US))', 204)\n")
        self.wait_log("A short reply.")
        self.assertEqual(self.vc("off").stdout.strip(), "Voice Companion is off.")
        for word in ("play", "pause", "stop", "previous", "next"):
            out = self.vc(word)
            self.assertEqual((out.returncode, out.stdout.strip()),
                             (1, "Voice Companion is off. Type `vc on` to turn it on."), word)
        self.assertEqual(self.vc("on").stdout.strip(), "Voice Companion is on.")
        self.assertEqual(self.vc("pause").stdout.strip(), "Nothing is playing.")

    def test_a_multiple_of_the_normal_speed_is_written_three_ways(self):
        for written in ("1.5x", "1.5\u00d7", "x1.5", "X1.5", "\u00d71.5", "1.5 x"):
            done = self.vc("speed", written)
            self.assertEqual((done.returncode, done.stdout.strip()),
                             (0, "The voice now speaks at 1.5\u00d7 (306 words a minute; normal speed 204)."), written)
            self.assertEqual(self.config()["speed"], 1.5)
            self.vc("speed", "1x")
            self.assertEqual(self.config()["speed"], 1)
        # None of them touched the normal speed.
        self.assertNotIn("rate", self.config())

    def test_a_number_alone_from_half_to_four_is_a_multiple_and_a_comma_may_be_the_decimal_mark(self):
        # Words a minute run from 90 to 400, so a number that small cannot be them; and 1,5x is how many write 1.5x.
        for typed, kept in (("2", 2), ("1.5", 1.5), ("1,5", 1.5), ("1,5x", 1.5), ("x1,25", 1.25), ("0,75\u00d7", 0.75),
                            ("0.5", 0.5), (".75", 0.75), ("4", 4), ("1", 1), ("2.50", 2.5)):
            self.vc("speed", "1.25x")
            done = self.vc("speed", typed)
            self.assertEqual((done.returncode, self.config()["speed"]), (0, kept), typed)
            self.assertTrue(done.stdout.startswith("The voice now speaks at %g\u00d7 (" % kept), done.stdout)
        self.assertNotIn("rate", self.config())  # none of them touched the normal speed
        # The words a minute are as they were, at both ends, and so is the settings command.
        for typed in ("90", "204", "400"):
            self.assertEqual(self.vc("speed", typed).returncode, 0, typed)
            self.assertEqual((self.config()["rate"], self.config()["speed"]), (int(typed), 2.5), typed)
        self.assertEqual(self.vc("config", "speed", "1,5").stdout.strip(), "speed=1.5")
        self.assertEqual(self.vc("config", "speed", "3").stdout.strip(), "speed=3")

    def test_the_speed_alone_says_the_multiple_and_the_normal_speed(self):
        self.assertEqual(self.vc("speed").stdout.splitlines()[0], "1\u00d7 (204 words a minute; normal speed 204)")
        self.vc("speed", "1.25x")
        out = self.vc("speed").stdout.splitlines()
        self.assertEqual(out[0], "1.25\u00d7 (255 words a minute; normal speed 204)")
        self.assertIn("`vc faster`", out[1])  # and how to change it
        self.assertEqual(self.vc("speed", "240").stdout.strip(),
                         "The normal speed is now 240 words a minute; at 1.25\u00d7 the voice speaks 300.")
        self.assertEqual(self.vc("speed").stdout.splitlines()[0], "1.25\u00d7 (300 words a minute; normal speed 240)")
        # Held to the range there is for a voice, and said as it is held.
        self.vc("speed", "2x")
        self.vc("speed", "250")
        self.assertEqual(self.vc("speed").stdout.splitlines()[0], "2\u00d7 (400 words a minute; normal speed 250)")
        self.vc("speed", "0.5x")
        self.vc("speed", "120")
        self.assertEqual(self.vc("speed").stdout.splitlines()[0], "0.5\u00d7 (90 words a minute; normal speed 120)")

    def test_a_number_of_words_a_minute_sets_the_normal_speed_and_leaves_the_multiple_alone(self):
        self.vc("speed", "1.5x")
        self.assertEqual(self.vc("speed", "240").returncode, 0)
        self.assertEqual((self.config()["rate"], self.config()["speed"]), (240, 1.5))
        self.vc("faster")
        self.vc("speed", "180")
        self.assertEqual((self.config()["rate"], self.config()["speed"]), (180, 1.75))

    def test_faster_and_slower_step_through_the_steps_and_stop_at_the_ends(self):
        # From the normal speed up: each step, with the words a minute a voice is given at it (204 times it, held).
        for step, said in ((1.1, "1.1\u00d7 (224"), (1.25, "1.25\u00d7 (255"), (1.5, "1.5\u00d7 (306"), (1.75, "1.75\u00d7 (357"),
                           (2, "2\u00d7 (400")):
            done = self.vc("faster")
            self.assertEqual((done.returncode, self.config()["speed"]), (0, step))
            self.assertEqual(done.stdout.strip(), "The voice now speaks at %s words a minute; normal speed 204)." % said)
        done = self.vc("faster")  # the end: nothing changes, and it says so
        self.assertEqual((done.returncode, self.config()["speed"]), (0, 2))
        self.assertEqual(done.stdout.strip(), "That is already the fastest: 2\u00d7 (400 words a minute; normal speed 204).")
        for step in (1.75, 1.5, 1.25, 1.1, 1, 0.9, 0.8, 0.7, 0.6, 0.5):
            self.assertEqual(self.vc("slower").returncode, 0)
            self.assertEqual(self.config()["speed"], step)
        done = self.vc("slower")
        self.assertEqual((done.returncode, self.config()["speed"]), (0, 0.5))
        self.assertEqual(done.stdout.strip(),
                         "That is already the slowest: 0.5\u00d7 (102 words a minute; normal speed 204).")
        self.vc("faster")
        self.assertEqual(self.config()["speed"], 0.6)
        # A multiple that is no step goes to the step beside it, and one past the ends to the nearest step.
        for typed, after_faster, after_slower in (("1.3x", 1.5, 1.25), ("3x", 3, 2), ("0.75x", 0.8, 0.7)):
            self.vc("speed", typed)
            self.vc("faster")
            self.assertEqual(self.config()["speed"], after_faster, typed)
            self.vc("speed", typed)
            self.vc("slower")
            self.assertEqual(self.config()["speed"], after_slower, typed)

    def test_a_multiple_set_beyond_the_last_step_is_not_called_the_fastest_and_the_way_on_is_said(self):
        # `vc speed 3x` is allowed, so "already the fastest" would be untrue: the stop is the step's, and the way on is told.
        for typed, command, said in (
            ("3x", "faster", "The voice speaks at 3\u00d7 (400 words a minute; normal speed 204). "
                             "`vc faster` stops at 2\u00d7; `vc speed Nx` sets a multiple up to 4\u00d7."),
            # The limits themselves are the fastest and the slowest there are (the first step is the slowest limit).
            ("4x", "faster", "That is already the fastest: 4\u00d7 (400 words a minute; normal speed 204)."),
            ("0.5x", "slower", "That is already the slowest: 0.5\u00d7 (102 words a minute; normal speed 204)."),
        ):
            self.vc("speed", typed)
            done = self.vc(command)
            self.assertEqual((done.returncode, done.stdout.strip(), self.config()["speed"]),
                             (0, said, float(typed[:-1])), typed)  # and nothing moved
        self.vc("speed", "3x")
        self.assertEqual(self.vc("slower").stdout.strip(),  # the other way, it goes on to the step beside it
                         "The voice now speaks at 2\u00d7 (400 words a minute; normal speed 204).")

    def test_a_multiple_out_of_range_and_what_is_no_speed_are_refused(self):
        self.vc("speed", "1.25x")
        for bad in ("5x", "0.1x", "0x", "100x", "x0.4"):
            done = self.vc("speed", bad)
            self.assertEqual((done.returncode, done.stdout.strip()),
                             (1, "A multiple of the normal speed is from 0.5\u00d7 to 4\u00d7."), bad)
        for bad in ("x", "1.5xx", "1,5,5x", "1,x", "1.5.5", "4.5", "0.4", "5", "0", "fast", "x1.5x"):
            done = self.vc("speed", bad)
            self.assertEqual(done.returncode, 1, bad)
            self.assertIn("Speed is a number of words a minute from 90 to 400. The default is 204.", done.stdout)
            self.assertIn("A multiple of it is written 1.5x, from 0.5\u00d7 to 4\u00d7.", done.stdout)
        self.assertEqual(self.config()["speed"], 1.25)
        self.assertEqual(self.vc("faster", "now").stdout.strip(),
                         "`faster` takes nothing after it. Type `vc help` for the commands.")

    def test_the_settings_file_takes_the_multiple_too(self):
        self.assertIn("speed=1\n", self.vc("config").stdout)
        self.assertEqual(self.vc("config", "speed").stdout.strip(), "speed=1")
        for typed, kept in (("1.25", "speed=1.25"), ("2x", "speed=2"), ("x0.75", "speed=0.75"), ("1.333", "speed=1.33")):
            self.assertEqual(self.vc("config", "speed", typed).stdout.strip(), kept, typed)
        self.assertEqual(self.config()["speed"], 1.33)
        self.assertIn("speed=1.33\n", self.vc("config").stdout)
        for bad in ("9", "abc", "0", "5x"):
            self.assertEqual(self.vc("config", "speed", bad).returncode, 1, bad)
        self.assertEqual(self.config()["speed"], 1.33)
        self.assertIn("speed", self.vc("config", "nonsense").stdout)  # listed among the settings there are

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

    def test_a_front_end_has_the_commands_written_as_they_are_typed_where_it_runs(self):
        lines = [line for line in self.run_where_the_slash_is_typed("help").splitlines() if "vc " in line]
        self.assertIn("/vc %-26s%s" % ("help", "this list"), lines)
        self.assertEqual([line for line in lines if not line.startswith("/vc ")], [])
        for typed, said in (
            (("status",), "`status` is not a command. Type `/vc help` for the commands."),
            (("on", "please"), "`on` takes nothing after it. Type `/vc help` for the commands."),
        ):
            self.assertEqual(self.run_where_the_slash_is_typed(*typed).strip(), said, typed)
        said = self.run_where_the_slash_is_typed("speed")
        for typed in ("`/vc faster`", "`/vc slower`", "`/vc speed 1.5x`", "`/vc speed NUMBER`"):
            self.assertIn(typed, said)
        self.assertEqual(self.run_where_the_slash_is_typed("speed", "5x").strip(),
                         "A multiple of the normal speed is from 0.5× to 4×.")
        self.assertIn("Choose one with `/vc voice NAME`.", self.run_where_the_slash_is_typed("voice"))
        self.vc("off")
        self.assertEqual(self.run_where_the_slash_is_typed("next").strip(),
                         "Voice Companion is off. Type `/vc on` to turn it on.")
        # A terminal keeps `vc`.
        self.assertEqual(self.vc("next").stdout.strip(), "Voice Companion is off. Type `vc on` to turn it on.")

    def test_the_keys_typed_as_commands_need_a_session(self):
        for word in ("play", "pause", "stop", "previous", "next"):
            out = self.vc(word)
            self.assertEqual((out.returncode, out.stdout.strip()), (1, "No session is active."), word)

    def test_play_pause_and_stop_act_on_what_is_read(self):
        self.use_stub_voice()
        self.env["VC_SAY_SLEEP"] = "8"  # long enough to still be reading after five commands on a busy machine
        self.seed("ownership.is_owner('s-one', '/work/alpha')\n"
                  "from voice_companion import client\n"
                  "client.enqueue('s-one', 'A reply that is being read. It has two sentences.', 'r1', "
                  "'Samantha (English (US))', 204)\n"
                  "client.enqueue('s-one', 'A second reply waits.', 'r2', 'Samantha (English (US))', 204)\n")
        self.wait_log("A reply that is being read.")
        self.assertEqual(self.vc("play").stdout.strip(), "Playing.")  # it plays already
        self.assertEqual(self.vc("pause").stdout.strip(), "Paused.")
        self.assertEqual(self.vc("play").stdout.strip(), "Playing.")
        # Stop is what a double press does: what plays ends, and what waits is dropped.
        self.assertEqual(self.vc("stop").stdout.strip(), "Stopped. What comes next will play.")
        statuses = {entry["title"]: entry["status"] for entry in self.history("s-one")}
        self.assertEqual(statuses, {"A reply that is being read.": "interrupted", "A second reply waits.": "dropped"})
        self.assertEqual(self.vc("pause").stdout.strip(), "Nothing is playing.")
        self.assertEqual(self.vc("play").stdout.strip(), "Nothing to play.")
        self.assertEqual(self.vc("previous").returncode, 0)

    @unittest.skipUnless(sys.platform == "darwin", "the PyObjC setup is macOS-only")
    def test_setup_dry_run_shows_the_plan_and_changes_nothing(self):
        out = self.vc("setup", "--dry-run", "--force").stdout
        venv = os.path.join(self.home, "venv")
        self.assertIn(venv, out)
        self.assertIn("pyobjc-framework-AVFoundation", out)
        # Prebuilt packages only, so it never tries to compile on the user's Mac.
        self.assertIn("--only-binary :all:", out)
        self.assertFalse(os.path.exists(venv))
        self.assertIn("no private environment", self.vc("setup", "--remove").stdout)
        self.assertIn("vc setup", self.vc("help").stdout)

    def test_say_reads_any_text_through_the_rules(self):
        self.use_stub_voice()
        out = self.vc("say", "Run `make test` in `src/auth/session.py`.")
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertIn("Reading 41 characters", out.stdout)
        log = self.wait_log("make test")
        self.assertIn("in this.", log)
        self.assertNotIn("session.py", log)
        # Piped in, the same.
        piped = subprocess.run([sys.executable, CLI, "say"], input="Piped text is read too.", text=True,
                               capture_output=True, env=self.env, timeout=20)
        self.assertEqual(piped.returncode, 0, piped.stdout)
        self.wait_log("Piped text is read too.")
        nothing = subprocess.run([sys.executable, CLI, "say"], input="   ", text=True, capture_output=True,
                                 env=self.env, timeout=20)
        self.assertEqual(nothing.returncode, 1)
        self.assertIn("nothing to read", nothing.stdout)
        self.vc("--session", "vc-say", "stop")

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

    def test_say_labels_a_block_after_its_sentence_and_hints_three_times(self):
        self.use_stub_voice()
        text = "The table is below.\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\nThat is all."
        for number in range(4):
            self.assertEqual(self.vc("say", "--now", text).returncode, 0)
            log = self.wait_count("That is all.", number + 1)
        labels = [call for call in self.calls(log) if "Table on screen." in call[1]]
        self.assertEqual(len(labels), 4)
        # At the text's own rate (204 is the default), with the silence of 1200 ms after it.
        self.assertEqual({rate for rate, _text in labels}, {204})
        self.assertEqual([("Pause if you want to look." in words) for _rate, words in labels],
                         [True, True, True, False])
        self.assertIn("[[slnc 1200]] That is all.", log)
        # The sentence and the rest are read at the rate that was set, and nothing describes the table.
        self.assertEqual({rate for rate, words in self.calls(log) if "screen" not in words}, {204})
        for word in ("rows", "columns", "Here's a table"):
            self.assertNotIn(word, log)
        with open(os.path.join(self.home, "hints.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["pause"]["count"], 3)

    def test_say_says_no_label_when_no_sentence_came_before(self):
        self.use_stub_voice()
        self.assertEqual(self.vc("say", "--now", "## Results\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\nEnd of it.").returncode, 0)
        log = self.wait_count("End of it.", 1)
        self.assertNotIn("on screen", log)
        self.assertFalse(os.path.exists(os.path.join(self.home, "hints.json")))

    def test_the_microphone_rule_is_not_a_setting_and_doctor_says_it(self):
        for key in ("mic-pause", "cues"):
            gone = self.vc("config", key)
            self.assertEqual(gone.returncode, 1, key)
            self.assertIn("Unknown setting", gone.stdout)
            self.assertNotIn(key, self.vc("config").stdout)
        out = self.vc("doctor").stdout
        self.assertIn("info     speech stops while a microphone is in use\n", out)
        self.assertIn("no microphone is in use", out)  # a stand-in voice never asks the real microphone
        self.env["VC_MIC"] = os.path.join(self.dir, "mic.txt")
        with open(os.path.join(self.dir, "mic.txt"), "w", encoding="utf-8") as handle:
            handle.write("same device\nprogram 900 com.example.Call\n")
        self.assertIn("a microphone is in use now: com.example.Call (process 900)", self.vc("doctor").stdout)

    def test_doctor_says_plainly_whether_the_voice_is_switched_on_or_off(self):
        self.use_stub_voice()
        on = self.vc("doctor").stdout
        self.assertIn("ok       the voice is switched on", on.splitlines())
        self.assertNotIn("switched off", on)
        self.assertEqual(self.vc("off").stdout.strip(), "Voice Companion is off.")
        off = self.vc("doctor")
        self.assertEqual(off.returncode, 1)  # being off is a problem, and the line says so
        lines = off.stdout.splitlines()
        self.assertIn("PROBLEM  the voice is switched off", lines)
        self.assertEqual(lines[lines.index("PROBLEM  the voice is switched off") + 1].strip(), "Run `vc on`.")
        for text in (on, off.stdout):
            self.assertNotIn("master switch", text)  # it read as if being on were the problem
        self.assertEqual(self.vc("on").stdout.strip(), "Voice Companion is on.")
        self.assertIn("ok       the voice is switched on", self.vc("doctor").stdout.splitlines())

    def test_say_uses_the_playback_of_the_session_that_has_the_voice(self):
        self.use_stub_voice()
        self.env["VC_SAY_SLEEP"] = "3"  # long enough to still be reading
        self.seed("ownership.is_owner('s-one', '/work/alpha')\n"
                  "from voice_companion import client\n"
                  "client.enqueue('s-one', 'A reply that is being read. It has two sentences.', 'r1', "
                  "'Samantha (English (US))', 204)\n")
        self.wait_log("A reply that is being read.")
        self.assertEqual(self.vc("say", "--now", "Read this instead.").returncode, 0)
        self.wait_log("Read this instead.")
        history = self.history("s-one")
        self.assertEqual([entry["status"] for entry in history][:1], ["interrupted"])
        self.assertIn("Read this instead.", [entry["title"] for entry in history])
        # No second controller was started beside the owner's.
        self.assertFalse(os.path.exists(os.path.join(self.home, "control", "vc-say.pid")))

    def test_say_starts_the_controller_of_the_session_that_has_the_voice_when_none_runs(self):
        # Its controller left after an idle hour. `vc say` read in a controller of its own, and the next ping
        # or reply of that session started the owner's controller beside it: two voices at once.
        self.use_stub_voice()
        self.seed("ownership.is_owner('s-one', '/work/alpha')\n")
        self.assertEqual(self.vc("say", "Read in the list of the owner.").returncode, 0)
        self.wait_log("Read in the list of the owner.")
        self.assertEqual([entry["title"] for entry in self.history("s-one")], ["Read in the list of the owner."])
        self.assertFalse(os.path.exists(os.path.join(self.home, "control", "vc-say.pid")))

    def test_what_say_reads_is_a_final_reply_in_the_list_and_previous_says_it_again(self):
        # The Quick Action runs `vc say --now` (see the test of its workflow below), so it reads the same way.
        self.use_stub_voice()
        self.assertEqual(self.vc("say", "--now", "First one. Second one.").returncode, 0)
        self.wait_count("Second one.", 1)
        history = support.request(self.dir, "vc-say", {"cmd": "history"})["history"]
        self.assertEqual([(entry["kind"], entry["title"]) for entry in history], [("final", "First one.")])
        support.request(self.dir, "vc-say", {"cmd": "previous"})  # nothing plays: the sentence said last, again
        self.wait_count("Second one.", 2)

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

    def test_say_now_stops_a_reading_left_in_its_own_session_and_reads_in_the_session_that_took_the_voice(self):
        # The Quick Action (`vc say --now`) stopped only the session that has the voice, where nothing played,
        # and started that session's controller beside the article: two voices at once.
        self.article_left_in_its_own_session()
        self.assertEqual(self.vc("say", "--now", "New selection here.").returncode, 0)
        status = support.request(self.dir, "vc-say", {"cmd": "status"})
        self.assertEqual((status["current"], status["queue"]), (None, 0))
        self.assertEqual([entry["status"] for entry in self.history("vc-say")], ["interrupted"])
        self.assertEqual([entry["title"] for entry in self.history("s-one")], ["New selection here."])
        self.wait_log("New selection here.")
        self.let_go()
        self.wait_quiet(session="s-one")
        self.assertNotIn("Article two.", self.wait_log("New selection here."))

    def test_stop_speaking_stops_a_reading_left_in_its_own_session_too(self):
        # The speak tool's stop_speaking stopped only the session that has the voice, and the article went on.
        self.article_left_in_its_own_session()
        done = subprocess.run([sys.executable, "-c", (
            "import sys; sys.path.insert(0, %r)\n"
            "from voice_companion import mcp_server\n"
            "print(mcp_server.call_tool('stop_speaking', {})['content'][0]['text'])" % ROOT)],
            capture_output=True, text=True, env=self.env, timeout=20)
        self.assertEqual(done.stdout.strip(), "Stopped.", done.stderr)
        self.assertEqual([entry["status"] for entry in self.history("vc-say")], ["interrupted"])
        self.assertFalse(os.path.exists(os.path.join(self.home, "control", "s-one.pid")))  # nothing started there

    def test_say_waits_behind_a_reading_left_in_its_own_session_instead_of_reading_beside_it(self):
        # Without --now nothing is stopped, so the text waits its turn where the article is read. The controller
        # of the session that took the voice, started for it, read it at once over the article.
        self.article_left_in_its_own_session()
        self.assertEqual(self.vc("say", "Read after the article.").returncode, 0)
        self.assertEqual(support.request(self.dir, "vc-say", {"cmd": "status"})["queue"], 1)
        self.assertFalse(os.path.exists(os.path.join(self.home, "control", "s-one.pid")))
        self.let_go()
        log = self.wait_log("Read after the article.")
        self.assertLess(log.index("Article three."), log.index("Read after the article."))

    def test_what_say_reads_cuts_an_update_that_plays_after_its_sentence(self):
        # Read as a final reply, it cuts an update after the sentence being said, as a reply does.
        self.use_stub_voice()
        self.hold_voice()
        self.seed("from voice_companion import client\n"
                  "client.enqueue('vc-say', 'Update one. Update two.', 'u', 'Samantha (English (US))', 204, "
                  "kind='update')\n")
        self.wait_log("Update one.")
        self.assertEqual(self.vc("say", "Read this instead.").returncode, 0)
        self.let_go()
        self.wait_log("Read this instead.")
        self.wait_quiet()
        log = self.wait_log("Update one.")
        self.assertLess(log.index("Update one."), log.index("Read this instead."))
        self.assertNotIn("Update two.", log)

    def test_what_say_reads_drops_the_updates_that_wait_as_a_reply_does(self):
        self.use_stub_voice()
        self.hold_voice()
        self.seed("from voice_companion import client\n"
                  "client.enqueue('vc-say', 'A reply is being read.', 'f', 'Samantha (English (US))', 204)\n")
        self.wait_log("A reply is being read.")
        self.seed("from voice_companion import client\n"
                  "client.enqueue('vc-say', 'An update that waits.', 'u', 'Samantha (English (US))', 204, "
                  "kind='update')\n")
        self.assertEqual(self.vc("say", "Read this too.").returncode, 0)
        self.let_go()
        self.wait_log("Read this too.")
        self.wait_quiet()
        log = self.wait_log("A reply is being read.")
        self.assertLess(log.index("A reply is being read."), log.index("Read this too."))
        self.assertNotIn("An update that waits.", log)

    def test_what_say_is_given_while_a_microphone_is_in_use_is_not_read_and_is_listed_for_previous(self):
        # Read as a final reply, it is not read while a microphone is in use, and listed unheard, as a reply is.
        # That counts as taken (say.read_aloud): the Quick Action, which runs `vc say --now`, shows no error.
        self.use_stub_voice()
        mic = os.path.join(self.dir, "mic.txt")
        self.env.update({"VC_MIC": mic, "VC_MIC_FIRST_LOOK": "0"})  # a microphone in use is found at once
        with open(mic, "w", encoding="utf-8") as handle:
            handle.write("input running\n")
        said = self.vc("say", "Said during a call.")
        self.assertEqual(said.returncode, 0)
        self.assertIn("Kept in the list, where Previous reaches it: a microphone is in use, and nothing is read "
                      "while it is.", said.stdout)
        history = support.request(self.dir, "vc-say", {"cmd": "history"})["history"]
        self.assertEqual([(entry["kind"], entry["status"]) for entry in history], [("final", "dropped")])
        self.assertFalse(os.path.exists(os.path.join(self.dir, "say.log")))  # nothing was said
        support.request(self.dir, "vc-say", {"cmd": "previous"})  # the listener wins over the hold
        self.wait_log("Said during a call.")

    @unittest.skipUnless(sys.platform == "darwin", "the Quick Action is macOS-only")
    def test_quick_action_is_a_workflow_that_pipes_the_selection_to_say(self):
        import plistlib
        services = os.path.join(self.dir, "Services")
        self.env["VC_SERVICES_DIR"] = services
        self.assertIn("Would write", self.vc("setup", "quick-action", "--dry-run").stdout)
        self.assertFalse(os.path.exists(services))
        out = self.vc("setup", "quick-action")
        self.assertEqual(out.returncode, 0, out.stdout)
        bundle = os.path.join(services, "Read with Voice Companion.workflow", "Contents")
        with open(os.path.join(bundle, "Info.plist"), "rb") as handle:
            service = plistlib.load(handle)["NSServices"][0]
        self.assertEqual(service["NSMenuItem"]["default"], "Read with Voice Companion")
        self.assertEqual(service["NSSendTypes"], ["public.utf8-plain-text"])
        with open(os.path.join(bundle, "document.wflow"), "rb") as handle:
            document = plistlib.load(handle)
        parameters = document["actions"][0]["action"]["ActionParameters"]
        self.assertEqual(parameters["inputMethod"], 0)  # standard input, not arguments
        self.assertTrue(parameters["COMMAND_STRING"].endswith("/bin/vc say --now"))
        self.assertIn(os.path.join(self.home, "bin", "vc"), parameters["COMMAND_STRING"])
        self.assertEqual(document["workflowMetaData"]["serviceInputTypeIdentifier"], "com.apple.Automator.text")
        # The command it runs exists.
        self.assertTrue(os.access(os.path.join(self.home, "bin", "vc"), os.X_OK))
        self.assertIn("Quick Action for selected text: installed", self.vc("doctor").stdout)
        self.assertIn("Removed", self.vc("setup", "quick-action", "--remove").stdout)
        self.assertFalse(os.path.exists(os.path.dirname(bundle)))

    def test_unknown_setup_target_names_the_real_ones(self):
        out = self.vc("setup", "nosuch")
        self.assertEqual(out.returncode, 1)
        self.assertIn("vc setup quick-action", out.stdout)
        self.assertIn("vc setup kokoro", out.stdout)

    def test_every_command_it_names_is_in_quotes_and_the_last_two_are_joined_by_or(self):
        out = self.vc("setup", "bogus")
        self.assertEqual((out.returncode, out.stdout.strip()), (1, (
            "`vc setup bogus` is not known. Use `vc setup`, `vc setup quick-action`, `vc setup reader`, "
            "`vc setup espeak`, `vc setup kokoro` or `vc setup piper`.")))
        self.assertEqual(out.stdout.count("`") % 2, 0)  # no quote is left open


class SayTest(unittest.TestCase):
    """`vc say` hands its reading over as a final reply, and believes only an answer that took it."""

    def read_aloud(self, answer, available=True):
        """say.read_aloud on a short text, with `answer` from the controller. Return (its result, what was sent)."""
        from voice_companion import say
        sent = []

        def enqueue(*args, **kwargs):
            sent.append(kwargs)
            return dict(answer)

        with mock.patch.object(say.state, "is_disabled", return_value=False), \
                mock.patch.object(say.state, "load_config", return_value={}), \
                mock.patch.object(say, "target_session", return_value="s"), \
                mock.patch.object(say.client, "enqueue", side_effect=enqueue), \
                mock.patch.object(say.client, "is_available", return_value=available), \
                mock.patch.object(say.voices, "resolve_voice", return_value="Voice"), \
                mock.patch.object(say.voices, "label", return_value="Voice"):
            return say.read_aloud("Hello there."), sent

    def test_the_session_that_has_the_voice_reads_it_whether_or_not_its_controller_runs(self):
        # client.enqueue starts that controller. One of `vc say`'s own beside it would talk over it, since a
        # ping or a reply of that session starts the owner's controller too. Only while nobody has the voice
        # does `vc say` read in a session of its own.
        from voice_companion import say
        with mock.patch.object(say.ownership, "owner", return_value="s-one"), \
                mock.patch.object(say.client, "is_available", return_value=False):
            self.assertEqual(say.target_session(), "s-one")
        with mock.patch.object(say.ownership, "owner", return_value=None), \
                mock.patch.object(say.client, "is_available", return_value=False):
            self.assertEqual(say.target_session(), say.SESSION)

    def test_a_reading_still_going_in_its_own_session_keeps_the_text_there_while_the_owner_has_no_controller(self):
        # A reading begun there while nobody had the voice. Starting the owner's controller would read beside it.
        from voice_companion import say
        for status, where in (({"ok": True, "current": {"id": "a"}, "queue": 0}, say.SESSION),  # plays or is paused
                              ({"ok": True, "current": None, "queue": 1}, say.SESSION),  # waits
                              ({"ok": True, "current": None, "queue": 0}, "s-one")):  # over
            with mock.patch.object(say.ownership, "owner", return_value="s-one"), \
                    mock.patch.object(say.client, "is_available", side_effect=lambda name: name == say.SESSION), \
                    mock.patch.object(say.client, "command", return_value=status):
                self.assertEqual(say.target_session(), where, status)
        with mock.patch.object(say.ownership, "owner", return_value="s-one"), \
                mock.patch.object(say.client, "is_available", return_value=True), \
                mock.patch.object(say.client, "command", return_value={"ok": True, "current": {"id": "a"}}) as command:
            self.assertEqual(say.target_session(), "s-one")  # the owner's controller runs: it reads, as ever
        command.assert_not_called()

    def test_stop_ends_what_plays_in_its_own_session_as_well_as_in_the_session_that_has_the_voice(self):
        # And in the session whose controller is sounding, whichever it is: one voice at a time (sounding.py).
        from voice_companion import say
        for owner, sounds, told in (
                ("s-one", None, [("s-one", "interrupt"), (say.SESSION, "interrupt")]),
                (None, None, [(say.SESSION, "interrupt")]),
                ("s-one", "s-three", [("s-one", "interrupt"), (say.SESSION, "interrupt"), ("s-three", "interrupt")]),
                ("s-one", "s-one", [("s-one", "interrupt"), (say.SESSION, "interrupt")]),
                (None, "s-three", [(say.SESSION, "interrupt"), ("s-three", "interrupt")])):
            sent = []
            fields = []
            with mock.patch.object(say.ownership, "owner", return_value=owner), \
                    mock.patch.object(say.sounding, "holder", return_value=sounds), \
                    mock.patch.object(say.client, "is_available", return_value=True), \
                    mock.patch.object(say.client, "command",
                                      side_effect=lambda *args, **more: sent.append(args) or fields.append(more) or {}):
                self.assertTrue(say.stop())
            self.assertEqual(sent, told, (owner, sounds))
            # What only waits for the voice there was not being read: it is left to be said later.
            self.assertEqual(fields, [{"unless_waiting": True}] * len(told))
        with mock.patch.object(say.client, "is_available", return_value=False), \
                mock.patch.object(say.sounding, "holder", return_value=None):
            self.assertFalse(say.stop("s-two"))

    def test_now_stops_first_and_then_chooses_where_to_read(self):
        # Once what played in a session of its own is stopped, nothing keeps the text there (target_session).
        from voice_companion import say
        order = []
        with mock.patch.object(say.state, "is_disabled", return_value=False), \
                mock.patch.object(say.state, "load_config", return_value={}), \
                mock.patch.object(say, "stop", side_effect=lambda *args: order.append("stop")), \
                mock.patch.object(say, "target_session", side_effect=lambda: order.append("choose") or "s"), \
                mock.patch.object(say.client, "enqueue", return_value={"ok": True, "added": True}) as enqueue, \
                mock.patch.object(say.voices, "resolve_voice", return_value="Voice"), \
                mock.patch.object(say.voices, "label", return_value="Voice"):
            self.assertTrue(say.read_aloud("Hello there.", now=True)[0])
        self.assertEqual(order, ["stop", "choose"])
        self.assertIs(enqueue.call_args[1]["take"], True)  # and the reading takes the voice, wherever it is

    def test_a_reading_the_user_asked_for_is_a_final_reply(self):
        # In the list that Previous and Next go through, and it cuts an update or a step that plays and
        # drops the ones that wait, as a reply does (see controller.KINDS). It is no prompt line: those
        # are kept out of the list. The Quick Action runs `vc say --now`, so it reads the same way.
        result, sent = self.read_aloud({"ok": True, "added": True})
        self.assertEqual(result, (True, "Reading 12 characters with Voice."))
        self.assertEqual((sent[0]["kind"], sent[0]["take"]), ("final", False))  # it waits its turn

    def test_a_reading_that_waits_for_the_voice_was_taken_and_says_that_it_waits(self):
        # One voice at a time: the controller of another session is sounding, and the text is read after it.
        result, _sent = self.read_aloud({"ok": True, "added": True, "voice": "elsewhere"})
        self.assertEqual(result, (True, "Waiting for the voice: another reading has it. 12 characters with Voice."))

    def test_a_controller_that_answered_no_did_not_take_the_reading(self):
        # Switched off between the check here and the controller's own: it was reported as read.
        result, _sent = self.read_aloud({"ok": False, "error": "disabled", "added": False})
        self.assertEqual(result, (False, "Could not start playback: disabled"))

    def test_a_reading_turned_away_while_a_microphone_is_in_use_is_reported(self):
        result, _sent = self.read_aloud({"ok": True, "added": False, "why": "held"})
        self.assertEqual(result, (False, "Not read: a microphone is in use, and nothing is read while it is."))

    def test_a_final_reply_kept_in_the_list_while_a_microphone_is_in_use_was_taken(self):
        # The speak tool reads as a final reply: during a hold it goes into the list unheard, and the agent
        # that called the tool is told so, with no error to retry or to explain.
        result, _sent = self.read_aloud({"ok": True, "added": False, "why": "held", "listed": True})
        self.assertEqual(result, (True, "Kept in the list, where Previous reaches it: a microphone is in use, "
                                        "and nothing is read while it is."))

    def test_a_controller_that_is_alive_but_slow_to_answer_has_the_reading(self):
        slow = {"ok": False, "error": "timed out", "unanswered": True, "added": False}
        self.assertTrue(self.read_aloud(slow)[0][0])
        self.assertEqual(self.read_aloud(slow, available=False)[0], (False, "Could not start playback: timed out"))


class FakeVoice:
    """A voice as AVFoundation lists it."""

    def __init__(self, name, language, identifier):
        self.row = (name, language, identifier)

    def name(self):
        return self.row[0]

    def language(self):
        return self.row[1]

    def identifier(self):
        return self.row[2]


class VoicesFilterTest(unittest.TestCase):
    """`vc voices FILTER` lists the voices of a language when the filter names one, and no others.

    "en" is also inside "Enhanced" and "eloquence", which every language has a voice of, so the German
    voices came first in the list for en. No test lists the voices of this Mac or runs say.
    """

    LISTED = (
        ("Samantha", "en-US", "com.apple.voice.compact.en-US.Samantha"),
        ("Daniel", "en-GB", "com.apple.voice.enhanced.en-GB.Daniel"),
        ("Anna", "de-DE", "com.apple.voice.enhanced.de-DE.Anna"),
        ("Eddy", "de-DE", "com.apple.eloquence.de-DE.Eddy"),
        ("Kyoko", "ja-JP", "com.apple.voice.compact.ja-JP.Kyoko"),
        ("Meijia", "zh-TW", "com.apple.voice.compact.zh-TW.Meijia"),
        ("Tingting", "zh-CN", "com.apple.voice.compact.zh-CN.Tingting"),
    )

    def printed(self, needle, avfoundation, say=None):
        """What `vc voices NEEDLE` prints, with made-up lists of voices, none of an engine, and `say` never run."""
        from voice_companion import cli, engines, voices
        out = io.StringIO()
        with mock.patch.dict(sys.modules, {"AVFoundation": avfoundation}), \
                mock.patch.object(engines, "voices", return_value=[]), \
                mock.patch.object(voices, "say_voices", return_value=say or {}), contextlib.redirect_stdout(out):
            cli.print_voices(needle)
        return out.getvalue().splitlines()

    def names(self, needle):
        speech = types.SimpleNamespace(speechVoices=lambda: [FakeVoice(*row) for row in self.LISTED])
        lines = self.printed(needle, types.SimpleNamespace(AVSpeechSynthesisVoice=speech))
        return [line[:22].strip() for line in lines]

    def test_a_language_lists_its_voices_and_no_others(self):
        self.assertEqual(self.names("en"), ["Daniel", "Samantha"])
        self.assertEqual(self.names("EN"), ["Daniel", "Samantha"])
        self.assertEqual(self.names("de"), ["Anna", "Eddy"])
        self.assertEqual(self.names("ja"), ["Kyoko"])

    def test_a_region_lists_its_voices(self):
        self.assertEqual(self.names("en-GB"), ["Daniel"])
        self.assertEqual(self.names("zh"), ["Tingting", "Meijia"])
        self.assertEqual(self.names("zh-Hant"), ["Meijia"])
        self.assertEqual(self.names("zh-Hans"), ["Tingting"])

    def test_any_other_filter_is_a_part_of_a_name(self):
        self.assertEqual(self.names("enhanced"), ["Anna", "Daniel"])  # in the identifier
        self.assertEqual(self.names("kyo"), ["Kyoko"])
        self.assertEqual(self.names("ann"), ["Anna"])  # as short as a language, but no voice speaks one called that
        self.assertEqual(self.names("eloquence"), ["Eddy"])

    def test_nothing_matching_says_so(self):
        self.assertEqual(self.names("xx"), ["No matching voices."])

    def test_the_list_of_say_is_filtered_the_same_way(self):
        # What `say -v ?` lists: "en" is inside Karen, Ellen, Milena, French and Enhanced.
        say = {
            "karen": ("Karen", "en-AU"), "ellen": ("Ellen", "nl-BE"), "milena": ("Milena", "ru-RU"),
            "eddy (french (canada))": ("Eddy (French (Canada))", "fr-CA"),
            "eddy (english (uk))": ("Eddy (English (UK))", "en-GB"), "anna (enhanced)": ("Anna (Enhanced)", "de-DE"),
        }
        lines = self.printed("en", None, say)  # no AVFoundation: only `say` lists voices
        self.assertEqual(lines[:2], ["Eddy (English (UK))", "Karen"])
        self.assertEqual(len(lines), 3)  # and the line that says how to get more
        self.assertEqual(self.printed("enhanced", None, say)[0], "Anna (Enhanced)")


class VoiceChoicesTest(unittest.TestCase):
    """`vc voice --json`: per language the voice it gets, who chose it, and what could read it, for a voice menu.

    The voices are made up; no test lists the voices of this Mac, runs `say` or asks an engine's installer.
    """

    def choices(self, config, installed, engines_installed=(), supported=("kokoro", "piper"), have=()):
        from voice_companion import cli, engines, state as vc_state, voices
        from voice_companion.engines import install

        def own(name, language=None):  # the engine voices the user has: `have`
            rows = [engines.find(voice) for voice in have if voice.startswith(name + ":")]
            return [row for row in rows if not language or row["language"].split("-")[0] == language.split("-")[0]]

        def checked(name):
            def check():
                if name not in supported:
                    raise install.SetupError("%s does not run here." % name)
            return check

        patches = [mock.patch.object(vc_state, "load_config", return_value=dict(vc_state.default_config(), **config)),
                   mock.patch.object(voices, "installed", return_value=installed),
                   mock.patch.object(voices, "_system_default", return_value=None),
                   mock.patch.object(voices, "say_voices", return_value={}),
                   mock.patch.object(voices, "STUBBED", False),
                   mock.patch.object(engines, "installed", side_effect=lambda name: name in engines_installed),
                   mock.patch.object(engines, "own", side_effect=own),
                   mock.patch.object(install, "removal_bytes", return_value=1_100_000_000)]
        for name in ("kokoro", "piper", "espeak"):
            patches.append(mock.patch.object(install, name + "_supported", checked(name)))
            patches.append(mock.patch.object(install, name + "_plan", return_value=[("all", "here", 1000)]))
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            return json.loads(json.dumps(cli.voice_choices()))

    def spanish(self):
        from voice_companion.voices import Voice as V
        return (
            V("com.apple.voice.compact.es-ES.Monica", "Mónica", "es-ES", 1, False),
            V("com.apple.voice.super-compact.es-ES.Monica", "Mónica", "es-ES", 1, False),
            V("com.apple.voice.enhanced.es-ES.Monica", "Mónica", "es-ES", 2, False),
            V("com.apple.voice.premium.es-ES.Marisol", "Marisol (Premium)", "es-ES", 3, False),
            V("com.apple.ttsbundle.gryphon_Carmen_es-MX_premium", "Voice 2", "es-MX", 2, True),
        )

    def language(self, found, tag):
        return next(entry for entry in found["languages"] if entry["language"] == tag)

    def test_the_default_voice_is_the_best_installed_and_nobody_chose_it(self):
        es = self.language(self.choices({}, self.spanish()), "es")
        self.assertEqual(es["chosen_by"], None)
        apple = [row for row in es["voices"] if row["engine"] is None]
        self.assertEqual([row["label"] for row in apple],
                         ["Siri Voice 2, es-MX", "Marisol, Premium, es-ES", "Mónica, Enhanced, es-ES", "Mónica, es-ES"])
        self.assertEqual([row["quality"] for row in apple], ["siri", "premium", "enhanced", "basic"])
        self.assertEqual([row["used"] for row in apple], [True, False, False, False])

    def test_a_voice_chosen_for_a_language_and_the_voice_of_all_are_told_apart(self):
        found = self.choices({"voice": "com.apple.ttsbundle.gryphon_Carmen_es-MX_premium",
                              "voices": {"es": "com.apple.voice.enhanced.es-ES.Monica"}}, self.spanish())
        es = self.language(found, "es")
        self.assertEqual((es["chosen_by"], es["voice"]), ("voice.es", "com.apple.voice.enhanced.es-ES.Monica"))
        self.assertEqual([row["label"] for row in es["voices"] if row["used"]], ["Mónica, Enhanced, es-ES"])
        found = self.choices({"voice": "com.apple.ttsbundle.gryphon_Carmen_es-MX_premium"}, self.spanish())
        self.assertEqual(self.language(found, "es")["chosen_by"], "voice")
        self.assertIsNone(self.language(found, "en")["chosen_by"])  # a Spanish voice of all does not read English

    def test_engines_say_whether_they_are_installed_or_can_be_and_only_those_offer_voices(self):
        found = self.choices({}, self.spanish(), engines_installed=("piper",), supported=("kokoro",),
                             have=("piper:es_ES-davefx-medium",))
        engines = {engine["name"]: engine for engine in found["engines"]}
        self.assertEqual({name: (engine["installed"], engine["supported"]) for name, engine in engines.items()},
                         {"espeak": (False, False), "kokoro": (False, True), "piper": (True, False)})
        self.assertEqual(engines["espeak"]["why"], "espeak does not run here.")
        self.assertEqual(engines["kokoro"]["download_bytes"], 1000)
        offered = {row["engine"] for row in self.language(found, "es")["voices"] if row["engine"]}
        self.assertEqual(offered, {"piper"})  # the voices the user has: of an installed engine only
        self.assertIn("Piper Davefx, es-ES", [row["label"] for row in self.language(found, "es")["voices"]])
        self.assertNotIn("Piper Claude, es-MX", [row["label"] for row in self.language(found, "es")["voices"]])

    def test_the_voice_of_other_sessions_is_null_with_the_main_sessions_voice(self):
        found = self.choices({}, self.spanish())
        self.assertNotIn("others", found)  # one per language now
        self.assertEqual(self.language(found, "es")["others"], {"voice": None, "label": None})

    def test_the_voice_of_other_sessions_is_the_id_and_line_of_its_row(self):
        found = self.choices({"others_voices": {"es": "com.apple.voice.enhanced.es-ES.Monica"}}, self.spanish())
        self.assertEqual(self.language(found, "es")["others"], {"voice": "com.apple.voice.enhanced.es-ES.Monica",
                                                                "label": "Mónica, Enhanced, es-ES"})
        # A smaller copy of a listed voice is that row: a menu finds its check mark by the id.
        found = self.choices({"others_voices": {"es": "com.apple.voice.super-compact.es-ES.Monica"}}, self.spanish())
        row = next(row for row in self.language(found, "es")["voices"] if row["label"] == "Mónica, es-ES")
        self.assertEqual(self.language(found, "es")["others"], {"voice": row["id"], "label": "Mónica, es-ES"})

    def test_an_engine_voice_of_other_sessions_and_one_that_cannot_read_now(self):
        from voice_companion import engines
        with mock.patch.object(engines, "downloaded", return_value=True):
            found = self.choices({"others_voices": {"en": "piper:en_GB-cori-medium"}}, self.spanish(),
                                 engines_installed=("piper",), have=("piper:en_GB-cori-medium",))
        self.assertEqual(self.language(found, "en")["others"], {"voice": "piper:en_GB-cori-medium", "label": "Piper Cori, en-GB"})
        with mock.patch.object(engines, "downloaded", return_value=False):
            found = self.choices({"others_voices": {"en": "piper:en_GB-cori-medium"}}, self.spanish(), engines_installed=("piper",))
        self.assertEqual(self.language(found, "en")["others"], {"voice": "piper:en_GB-cori-medium", "label": "Piper Cori, en-GB"})
        self.assertNotIn("piper:en_GB-cori-medium", [row["id"] for row in self.language(found, "en")["voices"]])
        # its files are not here: it is not listed, and no setting takes it now

    def test_engines_say_the_disk_they_take_and_what_they_download_under_which_licence(self):
        from voice_companion import engines
        found = self.choices({}, self.spanish(), engines_installed=("piper",), have=("piper:es_ES-davefx-medium",))
        by_name = {engine["name"]: engine for engine in found["engines"]}
        self.assertEqual((by_name["piper"]["disk_bytes"], by_name["kokoro"]["disk_bytes"]), (1_100_000_000, 0))
        self.assertEqual(by_name["piper"]["downloads"], engines.terms("piper"))
        self.assertIn("The voice Alba, from Hugging Face: CC BY 4.0.", [part["line"] for part in by_name["piper"]["downloads"]])
        self.assertEqual(by_name["kokoro"]["licenses"], engines.LICENSES_URL)
        davefx = next(row for row in self.language(found, "es")["voices"] if row["id"] == "piper:es_ES-davefx-medium")
        self.assertEqual((davefx["license"], davefx["source"]), engines.voice_terms("piper:es_ES-davefx-medium"))
        monica = next(row for row in self.language(found, "es")["voices"] if row["engine"] is None)
        self.assertEqual((monica["license"], monica["source"]), (None, None))

    def test_a_voice_the_engine_offers_no_more_is_listed_where_a_setting_reads_with_it(self):
        from voice_companion import engines
        with mock.patch.object(engines, "downloaded", return_value=True):
            found = self.choices({"voices": {"en": "piper:en_US-lessac-medium"}}, self.spanish(), engines_installed=("piper",),
                                 have=("piper:en_US-lessac-medium",))
        en = self.language(found, "en")
        used = [row for row in en["voices"] if row["used"]]
        self.assertEqual([(row["label"], row["installed"]) for row in used], [("Piper Lessac, en-US", True)])
        self.assertEqual(en["chosen_by"], "voice.en")
        found = self.choices({}, self.spanish(), engines_installed=("piper",))
        self.assertNotIn("Piper Lessac, en-US", [row["label"] for row in self.language(found, "en")["voices"]])

    def test_it_is_one_json_object_on_the_command_line(self):
        from voice_companion import cli
        out = io.StringIO()
        with mock.patch.object(cli, "voice_choices", return_value={"languages": [], "engines": []}), \
                contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["voice", "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue()), {"languages": [], "engines": []})


class SetupReaderTest(unittest.TestCase):
    """`vc setup reader` fetches the app's repository and runs its install.sh.

    Git and install.sh are stand-ins here, and the platform is whatever a test says: nothing is cloned or installed.
    The home folder, where the app's repository is kept, is a folder of the test.
    """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.join(tmp.name, "home")
        self.folder = os.path.join(self.home, "reader-app")  # where the repository is kept
        self.fetches = 0  # how many repositories were fetched: the file `fetch` in each says which it is
        self.calls = []  # (argv, keywords) of every process it started
        self.clone_status = 0
        self.script_status = 0
        self.has_script = True
        self.problem = None  # what starting git raises
        self.platform = types.SimpleNamespace(platform="darwin")
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(mock.patch.object(vc_cli, "sys", self.platform))
        stack.enter_context(mock.patch.object(vc_cli.vc_state, "VC_HOME", self.home))
        stack.enter_context(mock.patch.object(vc_cli.subprocess, "run", side_effect=self.fake_run))

    def fake_run(self, argv, **keywords):
        self.calls.append((list(argv), keywords))
        if argv[0] == "git":
            if self.problem is not None:
                raise self.problem
            if self.clone_status == 0:
                self.fetches += 1
                os.makedirs(argv[-1])
                with open(os.path.join(argv[-1], "fetch"), "w", encoding="utf-8") as handle:
                    handle.write(str(self.fetches))
                if self.has_script:
                    with open(os.path.join(argv[-1], "install.sh"), "w", encoding="utf-8") as handle:
                        handle.write("exit 0\n")
            return types.SimpleNamespace(returncode=self.clone_status)
        return types.SimpleNamespace(returncode=self.script_status)

    def fetched(self):
        """Which fetch the kept copy is from, or None when there is no copy."""
        try:
            with open(os.path.join(self.folder, "fetch"), encoding="utf-8") as handle:
                return int(handle.read())
        except OSError:
            return None

    def setup(self, target="reader", **fields):
        args = types.SimpleNamespace(target=target, remove=False, force=False, dry_run=False, app_dir=None,
                                     no_launch=False)
        vars(args).update(fields)
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            status = vc_cli.setup(args)
        return status, printed.getvalue()

    def test_it_fetches_the_repository_to_a_folder_under_the_home_and_runs_its_install_with_yes_there(self):
        status, printed = self.setup()
        self.assertEqual(status, 0)
        (git, git_keywords), (script, script_keywords) = self.calls
        self.assertEqual(git, ["git", "clone", "--quiet", "--depth", "1", vc_cli.READER_URL, self.folder + ".new"])
        self.assertEqual(vc_cli.READER_URL, "https://github.com/BeardBourne/voice-companion-desktop-app")
        self.assertEqual(git_keywords["env"]["GIT_TERMINAL_PROMPT"], "0")  # the user's own access, never a prompt
        self.assertEqual(script, ["sh", "install.sh", "--yes"])
        self.assertEqual(script_keywords, {"cwd": self.folder})  # and the environment as it is: VC_HOME stays
        # The folder stays: what install.sh says to do later, `git pull` and `./install.sh`, and `./uninstall.sh`,
        # is about the folder it ran in. And it is said where that is.
        self.assertEqual((self.fetched(), os.listdir(self.home)), (1, ["reader-app"]))
        self.assertEqual(printed, "The app's repository is kept in %s: update the app with `git pull` and "
                                  "`./install.sh` there, remove it with `./uninstall.sh`.\n" % self.folder)

    def test_each_run_replaces_the_copy_there_was_and_a_fetch_that_fails_leaves_it(self):
        self.setup()
        self.setup()
        self.assertEqual(self.fetched(), 2)  # the second copy took the place of the first
        os.makedirs(self.folder + ".new")  # what a fetch that was cut off left beside it
        self.clone_status = 128
        self.assertEqual(self.setup()[0], 1)
        self.assertEqual((self.fetched(), os.listdir(self.home)), (2, ["reader-app"]))  # the copy, and nothing else
        self.clone_status, self.has_script = 0, False  # a fetch with no install.sh in it is no better
        self.assertEqual(self.setup()[0], 1)
        self.assertEqual((self.fetched(), os.listdir(self.home)), (2, ["reader-app"]))

    def test_a_copy_that_cannot_take_its_place_is_said_and_install_is_not_run(self):
        with mock.patch.object(vc_cli.os, "replace", side_effect=PermissionError(13, "Permission denied")):
            self.assertEqual(self.setup(), (1, "The reader app could not be put in %s: Permission denied\n" % self.folder))
        self.assertEqual([argv[0] for argv, _ in self.calls], ["git"])
        self.assertEqual(os.listdir(self.home), [])  # and nothing is left of the fetch

    def test_the_app_dir_and_no_launch_are_passed_on_and_the_app_dir_is_made_absolute(self):
        self.setup(app_dir="Apps", no_launch=True)
        self.assertEqual(self.calls[1][0], ["sh", "install.sh", "--yes", "--app-dir", os.path.abspath("Apps"),
                                            "--no-launch"])

    def test_the_exit_status_of_install_is_passed_on_and_where_the_repository_is_is_said_only_when_it_worked(self):
        for status in (0, 1, 2):
            self.script_status = status
            done, printed = self.setup()
            self.assertEqual((done, "is kept in" in printed), (status, status == 0))
        self.script_status = -9  # a signal ended it
        self.assertEqual(self.setup(), (1, ""))

    def test_a_clone_that_fails_says_plainly_that_the_app_is_not_public_yet_and_installs_nothing(self):
        # The repository is not public: its address would lead a stranger to a page that is not there.
        sentence = ("The reader app could not be fetched. It is not public yet, so only people the developer has "
                    "given access to can install it. Nothing was changed.\n")
        self.clone_status = 128
        self.assertEqual(self.setup(), (1, sentence))
        self.assertNotIn("github.com", sentence)
        self.assertEqual([argv[0] for argv, _ in self.calls], ["git"])
        self.clone_status, self.has_script = 0, False  # a clone with no install.sh in it is no better
        self.assertEqual(self.setup(), (1, sentence))
        self.problem, self.has_script = subprocess.TimeoutExpired("git", 1), True
        self.assertEqual(self.setup(), (1, sentence))
        self.assertNotIn("sh", [argv[0] for argv, _ in self.calls])

    def test_without_git_it_says_so(self):
        self.problem = FileNotFoundError("git")
        self.assertEqual(self.setup(), (1, "Fetching the reader app needs git, which was not found.\n"))

    def test_elsewhere_it_says_so_in_one_sentence_and_starts_nothing(self):
        self.platform.platform = "linux"
        self.assertEqual(self.setup(), (1, "The reader app is for the Mac, so `vc setup reader` does nothing here.\n"))
        self.assertEqual(self.calls, [])

    def test_a_dry_run_changes_nothing_and_the_options_it_does_not_take_are_refused(self):
        status, printed = self.setup(dry_run=True, no_launch=True)
        self.assertEqual(status, 0)
        self.assertEqual(printed, "Would fetch the reader app into %s "
                                  "and run: sh install.sh --yes --no-launch\n" % self.folder)
        self.assertNotIn("github.com", printed)
        self.assertFalse(os.path.exists(self.home))
        for fields in ({"remove": True}, {"force": True}):
            self.assertEqual(self.setup(**fields)[0], 1)  # it installs: --remove must not install
        self.assertEqual(self.setup(target="kokoro", no_launch=True)[0], 1)
        self.assertEqual(self.setup(target=None, app_dir="Apps")[0], 1)
        self.assertEqual(self.calls, [])

    def test_an_option_it_does_not_take_is_refused_in_one_line_with_status_1_before_anything_is_fetched(self):
        refused = (("--bogus", "`setup` does not take `--bogus`. Type `vc help` for the commands."),
                   ("--app-dir", "`setup` needs more after it. Type `vc help` for the commands."))
        with tempfile.TemporaryDirectory() as folder:  # the real command: the platform and the parser are the real ones
            env = dict(os.environ, VC_HOME=os.path.join(folder, "home"), VC_MEDIA="0")
            for option, said in refused:
                real = subprocess.Popen([sys.executable, CLI, "setup", "reader", option], stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, text=True, env=env)
                out, err = real.communicate(timeout=30)
                self.assertEqual((real.returncode, out.strip(), err), (1, said, ""), option)  # not 2: install.sh is not run
        self.assertEqual(self.calls, [])

    def test_it_is_in_the_help_beside_the_other_setup_commands_and_the_command_takes_the_options(self):
        words = [typed for typed, _what in vc_cli.COMMAND_HELP]
        self.assertEqual(words[words.index("setup quick-action") + 1], "setup reader")
        with tempfile.TemporaryDirectory() as folder:  # the real command, whose dry run starts nothing
            real = subprocess.Popen([sys.executable, CLI, "setup", "reader", "--dry-run", "--app-dir", "/Apps",
                                     "--no-launch"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                    env=dict(os.environ, VC_HOME=os.path.join(folder, "home"), VC_MEDIA="0"))
            out, err = real.communicate(timeout=30)
        self.assertEqual(err, "")
        if sys.platform == "darwin":
            self.assertIn("run: sh install.sh --yes --app-dir /Apps --no-launch", out)
        else:
            self.assertEqual(out, "The reader app is for the Mac, so `vc setup reader` does nothing here.\n")


if __name__ == "__main__":
    unittest.main()
