#!/usr/bin/env python3
"""What a stranger on a plain Linux machine meets: no sound, no voice, `vc` on no PATH, a setup that fails.

Each test says what a person sees and what to do next. A machine without sound or voices is made in a
child process (it sets the platform and the stand-ins after the imports, with a private VC_HOME), so no
test here touches the real home folder, downloads anything or makes a sound.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import standins  # noqa: E402
import support  # noqa: E402
from voice_companion import cli as vc_cli  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the `vc`
# command through the launcher.
REACHES = ["bin/vc", "bin/vc-python", "voice_companion/cli.py"]

PRELUDE = "import io, json, os, sys\nsys.path.insert(0, %r)\n" % ROOT
# A Linux machine, made after the imports: no system voices, and the platform says so. Anything that did speak
# would go to the stand-in for `say` that every test has (VC_SAY), never to a voice of this machine.
AS_LINUX = """
from voice_companion import voices
voices.STUBBED = False
voices.ladder = lambda language: []
sys.platform = "linux"
"""


class Linux(unittest.TestCase):
    """A child process that pretends to be Linux, with a private home folder."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.home = os.path.join(self.dir, "home")
        self.env = support.env_for(self.dir)

    def child(self, code, **extra):
        env = dict(self.env, **extra)
        done = subprocess.run([sys.executable, "-c", PRELUDE + code], env=env, capture_output=True, encoding="utf-8", text=True,
                              timeout=90)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout


class SoundTest(Linux):
    def test_what_is_missing_and_what_to_do_in_words(self):
        out = json.loads(self.child('''
from voice_companion.engines import sound
sys.platform = "linux"
out = {}
sound.player = lambda: None
sound.PORTAUDIO_CHECK = "import sys; sys.exit(2)"
sound._debian_like = lambda: True
out["nothing"] = sound.check()
sound._debian_like = lambda: False
out["other"] = sound.check()
sound.player = lambda: "/usr/bin/paplay"
sound._plays = lambda tool: False
out["no_server"] = sound.check()
sound._plays = lambda tool: True
out["plays"] = sound.check()
sound.player = lambda: None
sound.PORTAUDIO_CHECK = "import sys; sys.exit(0)"
out["portaudio"] = sound.check()
sound.PORTAUDIO_CHECK = "import sys; sys.exit(2)"
out["player_only"] = sound.check(portaudio=False)
sys.platform = "darwin"
out["mac"] = sound.check()
print(json.dumps(out))
'''))
        nothing = out["nothing"]
        self.assertEqual(nothing[0], False)
        self.assertEqual(nothing[1], "No sound output was found on this machine: there is no sound player "
                                     "(paplay or pw-play), and PortAudio has no sound output.")
        self.assertEqual(nothing[2], "On Ubuntu or Debian, `sudo apt install pulseaudio-utils` gives paplay, which plays "
                                     "to a running sound server (PulseAudio or PipeWire). Then run this again.")
        self.assertEqual(out["other"][2], "Install paplay (PulseAudio) or pw-play (PipeWire) and start its sound "
                                          "server, then run this again.")
        self.assertEqual(out["no_server"], [False, "No sound output was found on this machine: paplay is installed, "
                                                   "but no sound server answered it, and PortAudio has no sound output.",
                                            "Start your desktop's sound server (PulseAudio or PipeWire), then run this "
                                            "again."])
        self.assertEqual(out["plays"], [True, "through paplay", ""])
        self.assertEqual(out["portaudio"], [True, "through PortAudio", ""])
        self.assertEqual(out["player_only"][1], "No sound output was found on this machine: there is no sound player "
                                                "(paplay or pw-play).")
        self.assertEqual(out["mac"], [True, "", ""])  # a Mac always has an output

    def test_the_arguments_of_each_player_are_the_ones_it_takes(self):
        from voice_companion.engines import sound
        self.assertEqual(sound.pipe_argv("/usr/bin/paplay", 24000),
                         ["/usr/bin/paplay", "--raw", "--format=s16le", "--rate=24000", "--channels=1"])
        # pw-play of PipeWire 1.0.5 refused --raw ("unrecognized option") and a missing file name: it died at
        # once, and the sound went nowhere.
        self.assertEqual(sound.pipe_argv("/usr/bin/pw-play", 24000),
                         ["/usr/bin/pw-play", "--rate", "24000", "--channels", "1", "--format", "s16", "-"])

    def test_the_player_is_really_asked_to_play(self):
        bin_dir = os.path.join(self.dir, "bin")
        os.makedirs(bin_dir)
        # On Windows PATH holds no extensionless program that the system starts by its first line: the
        # stand-in is a Python file, named as the player (see sound.pipe_argv).
        name = "paplay.py" if sys.platform == "win32" else "paplay"
        standins.write(os.path.join(bin_dir, name), "player")
        told = ("sound.player = lambda: %r\n" % os.path.join(bin_dir, name)) if sys.platform == "win32" else ""
        code = '''
from voice_companion.engines import sound
sys.platform = "linux"
sound.PORTAUDIO_CHECK = "import sys; sys.exit(2)"
os.environ["PATH"] = %r
%sprint(json.dumps(sound.check()))
''' % (bin_dir, told)
        self.assertEqual(json.loads(self.child(code))[:2], [True, "through paplay"])
        failed = json.loads(self.child(code, PLAYER_EXIT="1"))
        self.assertEqual(failed[0], False)
        self.assertIn("paplay is installed, but no sound server answered it", failed[1])

    def test_a_player_that_dies_is_no_sound_and_a_sink_without_portaudio_says_so(self):
        stub = standins.write(os.path.join(self.dir, "player.py" if sys.platform == "win32" else "player"),
                              "player", exit=3)
        out = json.loads(self.child('''
from voice_companion.engines import server, sound
out = {}
argv = sound.pipe_argv(%r, 24000)
player = server._PipePlayer(argv, 24000)
player.write(b"\\x00" * 4000, lambda: False)
try:
    player.finish()
except server.NoSound as error:
    out["died"] = str(error)
quiet = server._PipePlayer(argv, 24000)
quiet.abort()
out["aborted"] = quiet.finish() is True
sys.platform = "linux"
def no_portaudio():
    raise OSError("PortAudio library not found")
server.DeviceSink = no_portaudio
server._pipe_tool = lambda: None
try:
    server.make_sink("piper")
except server.NoSound as error:
    out["no_sink"] = str(error)
server._pipe_tool = lambda: "/usr/bin/paplay"
out["pipe"] = type(server.make_sink("piper")).__name__
print(json.dumps(out))
''' % (stub,)))
        self.assertEqual(out["died"], "no sound output (player stopped with exit code 3)")
        self.assertTrue(out["aborted"])  # a player that was killed on purpose has not failed
        self.assertEqual(out["no_sink"], "no sound output (OSError: PortAudio library not found)")
        self.assertEqual(out["pipe"], "PipeSink")

    def test_an_engine_that_cannot_start_says_no_sound_output_in_its_log_and_to_whoever_asked(self):
        out = json.loads(self.child('''
import contextlib
from voice_companion import engines, state
from voice_companion.engines import client as eclient
from voice_companion.engines import server
def refuse(name):
    raise server.NoSound("no sound output (OSError: PortAudio library not found)")
server.make_sink = refuse
sys.argv = ["server.py", "--engine", "fake"]
errors = io.StringIO()
with contextlib.redirect_stderr(errors):
    code = server.main()
log = open(state.LOG).read()
# Whoever asked reads the server's own words from the engine's log, and the log's name.
os.makedirs(engines.ENGINES_DIR, exist_ok=True)
with open(engines.log_path("fake"), "a") as handle:
    handle.write("old line\\nThe Fake engine could not start: an old reason\\n")
began = engines._log_size("fake")
with open(engines.log_path("fake"), "a") as handle:
    handle.write(errors.getvalue())
engines._WHY["fake"] = engines._failure_since("fake", began)
engines.start_server = lambda name: False
engines.installed = lambda name: True
sys.argv = ["client.py", "--engine", "fake", "--voice", "en"]
sys.stdin = io.TextIOWrapper(io.BytesIO(b"hello"))
told = io.StringIO()
with contextlib.redirect_stderr(told):
    answer = eclient.main()
print(json.dumps([code, errors.getvalue(), log, answer, told.getvalue()]))
''', VC_FAKE_ENGINE="1"))
        code, errors, log, answer, told = out
        self.assertEqual(code, 1)
        self.assertEqual(errors.strip(), "The Fake engine could not start: no sound output "
                                         "(OSError: PortAudio library not found)")
        self.assertIn("ENGINE fake could not start: no sound output (OSError: PortAudio library not found)", log)
        self.assertEqual(answer, 3)
        self.assertTrue(told.startswith("The Fake engine could not start: no sound output "
                                        "(OSError: PortAudio library not found) See "), told)


class SetupTest(Linux):
    def test_setup_refuses_before_it_downloads_anything_where_sound_cannot_be_played(self):
        out = json.loads(self.child('''
from voice_companion import engines
from voice_companion.engines import install
sys.platform = "linux"
asked = []
def no_sound(portaudio=True):
    asked.append(portaudio)
    return False, "No sound output was found on this machine: nothing.", "Install the player."
def download(*args, **keywords):
    raise AssertionError("something was downloaded")
install.sound.check = no_sound
install.fetch = download
install.piper_supported = install.kokoro_supported = lambda: None
install.platform.machine = lambda: "x86_64"  # as the Linux machine the test pretends to be (on Windows machine() reads sys.platform)
os.environ["VC_ESPEAK"] = sys.executable
messages = {}
for name in ("piper", "kokoro", "espeak"):
    try:
        getattr(install, "install_" + name)(say=lambda line: None)
    except install.SetupError as error:
        messages[name] = str(error)
print(json.dumps([messages, asked, os.path.exists(engines.ENGINES_DIR)]))
'''))
        messages, asked, made = out
        for name in ("piper", "kokoro", "espeak"):
            self.assertEqual(messages[name], "No sound output was found on this machine: nothing. Install the player. "
                                             "Nothing was downloaded.", name)
        self.assertEqual(asked, [True, True, False])  # eSpeak runs on the system Python: only the player counts
        self.assertFalse(made, "no folder was made for the engines")

    def test_a_failed_try_keeps_what_it_downloaded_and_the_next_try_does_not_fetch_it_again(self):
        out = json.loads(self.child('''
import hashlib
from voice_companion import engines
from voice_companion.engines import install
sys.platform = "linux"
bodies = {"en_GB-alba-medium.onnx": b"model one", "en_GB-alba-medium.onnx.json": b"{}", "runtime.tar.gz": b"runtime"}
sha = lambda data: hashlib.sha256(data).hexdigest()
install.piper_files = lambda: {"repository": "r/v", "revision": "abc", "files": {
    "en/en_GB-alba-medium.onnx": {"size": 9, "sha256": sha(bodies["en_GB-alba-medium.onnx"])},
    "en/en_GB-alba-medium.onnx.json": {"size": 2, "sha256": sha(bodies["en_GB-alba-medium.onnx.json"])}}}
install._runtime = lambda: {"file": "runtime.tar.gz", "sha256": sha(b"runtime"), "size": 7}
served = []
class Answer:
    def __init__(self, data):
        self.data, self.headers, self.position = data, {"Content-Length": str(len(data))}, 0
    def read(self, count):
        chunk, self.position = self.data[self.position:self.position + count], self.position + count
        return chunk
    def __enter__(self):
        return self
    def __exit__(self, *failure):
        return False
def urlopen(request, timeout=0):
    served.append(os.path.basename(request.full_url))
    return Answer(bodies[os.path.basename(request.full_url)])
install.urllib.request.urlopen = urlopen
install.piper_supported = lambda: None
install.sound.check = lambda portaudio=True: (True, "", "")
install._free_bytes = lambda path: 10 ** 12
engines.stop_all = lambda *a, **k: None
def unpack(archive, folder):
    binary = os.path.join(folder, "python", "bin")
    os.makedirs(binary)
    open(os.path.join(binary, "python3"), "w").write("#!/bin/sh\\n")
    os.chmod(os.path.join(binary, "python3"), 0o755)
install._extract = unpack
runs, works = [], [False]
def run(argv, timeout, what):
    runs.append(argv)
    if "--selftest" in argv:
        if not works[0]:
            raise install.SetupError("The engine's first test failed: selftest failed: no sound output (X)")
        return "ok: loaded"
    return ""
install._run = run
lines = []
downloads = os.path.join(engines.ENGINES_DIR, "downloads")
try:
    install.install_piper(say=lines.append)
except install.SetupError as error:
    message = str(error)
kept = sorted(os.listdir(downloads))
served_first = list(served)
works[0] = True
install.install_piper(say=lines.append)
pip = [argv for argv in runs if "pip" in argv][0]
print(json.dumps([message, kept, served_first, served, os.path.exists(downloads),
                  os.path.exists(os.path.join(engines.home("piper"), "installed.json")),
                  pip[pip.index("--cache-dir") + 1] == os.path.join(downloads, "pip"), downloads]))
'''))
        message, kept, first, served, downloads_left, installed, cache_kept_inside, downloads = out
        self.assertIn("The engine's first test failed", message)
        self.assertIn("What was downloaded stays in %s, so that the next try does not fetch it again." % downloads,
                      message)
        self.assertIn("`vc setup piper --remove`", message)
        self.assertEqual(len(kept), 3, kept)  # the runtime and the two files of the voice
        self.assertEqual(sorted(first), ["en_GB-alba-medium.onnx", "en_GB-alba-medium.onnx.json", "runtime.tar.gz"])
        self.assertEqual(served, first, "the second try fetched nothing again")
        self.assertTrue(installed)
        self.assertFalse(downloads_left, "the downloads go once setup has worked")
        self.assertTrue(cache_kept_inside, "pip keeps its cache with the downloads, not in ~/.cache/pip")

    def test_a_download_names_what_it_is_in_its_progress_lines(self):
        out = json.loads(self.child('''
import hashlib
from voice_companion.engines import install
size = 53 * install.CHUNK  # progress is shown from 50 MB on
body = b"\\0" * size
class Answer:
    headers = {"Content-Length": str(size)}
    position = 0
    def read(self, count):
        chunk, self.position = body[self.position:self.position + count], self.position + count
        return chunk
    def __enter__(self):
        return self
    def __exit__(self, *failure):
        return False
install.urllib.request.urlopen = lambda request, timeout=0: Answer()
lines = []
install.fetch("https://example.test/voice.onnx", os.path.join(%r, "voice.onnx"), hashlib.sha256(body).hexdigest(),
              size, lines.append, "Alba")
unnamed = []
install.fetch("https://example.test/voice.onnx", os.path.join(%r, "other.onnx"), hashlib.sha256(body).hexdigest(),
              size, unnamed.append)
print(json.dumps([lines, unnamed]))
''' % (self.dir, self.dir)))
        self.assertEqual(out[0], ["      Alba: %d%% of 56 MB" % percent for percent in (25, 50, 75, 100)])
        self.assertTrue(all(re.match(r"      \d+% of 56 MB$", line) for line in out[1]), out[1])


class SilenceTest(Linux):
    """No voice, or no way to play it: say so, and say what to do, instead of claiming to read."""

    def say_and_test(self, setup=""):
        return json.loads(self.child(AS_LINUX + setup + '''
from voice_companion import cli
out = []
for words in (["say", "hello there"], ["test"]):
    out.append(cli.run(words))
print(json.dumps(out))
'''))

    def test_with_no_voice_installed_nothing_claims_to_read(self):
        said, tested = self.say_and_test()
        self.assertEqual(said[0], 1)
        self.assertEqual(said[1].strip(), "No voice is installed, so nothing can be read. Install one with "
                                          "`vc setup piper` (neural), `vc setup kokoro` (neural, larger) or "
                                          "`vc setup espeak` (small, robotic).")
        self.assertEqual(tested[0], 1)
        self.assertIn("No voice is installed, so nothing can be read.", tested[1])
        self.assertIn("Test sentence was not played.", tested[1])
        self.assertNotIn("Reading", said[1] + tested[1])

    def test_with_a_voice_and_no_sound_the_failure_and_the_fix_are_printed(self):
        setup = '''
from voice_companion import engines, state
from voice_companion.engines import sound
os.environ["VC_ESPEAK"] = sys.executable
os.makedirs(engines.home("espeak"))
state.write_json(engines.manifest_path("espeak"), {"engine": "espeak"})
sound.player = lambda: None
sound.PORTAUDIO_CHECK = "import sys; sys.exit(2)"
sound._debian_like = lambda: False  # the shared wording, whatever system runs the test (SoundTest has Debian's)
'''
        said, tested = self.say_and_test(setup)
        words = ("No sound output was found on this machine: there is no sound player (paplay or pw-play). "
                 "Install paplay (PulseAudio) or pw-play (PipeWire) and start its sound server, then run this again.")
        self.assertEqual((said[0], said[1].strip()), (1, words))
        self.assertEqual(tested[0], 1)
        self.assertIn(words, tested[1])
        self.assertNotIn("Reading", said[1])

    def test_a_test_sentence_that_failed_says_what_is_wrong_with_the_sound_and_what_to_do(self):
        out = json.loads(self.child(AS_LINUX + '''
import time
from voice_companion import cli, client, say
from voice_companion.engines import sound
say.silent_reason = lambda config, language: None  # a voice is there; the sound is what fails
sound.check = lambda portaudio=True: (False, "No sound output was found on this machine: nothing.", "Install the player.")
time.sleep = lambda seconds: None
client.enqueue = lambda *args, **keywords: {"ok": True}
def command(session, name, **keywords):
    if name == "history":
        return {"history": [{"status": "failed", "created": 1}]}
    return {"ok": True, "error": {"at": 5, "voice": "piper:en_GB-alba-medium", "code": 4,
                                  "message": "Piper: no sound output (PortAudioError: Error querying device -1)"}}
client.command = command
print(json.dumps(cli.run(["test"])))
'''))
        code, text = out
        self.assertEqual(code, 1)
        self.assertIn("exit 4: Piper: no sound output (PortAudioError: Error querying device -1)", text)
        self.assertTrue(text.rstrip().endswith("Test sentence was not played (status: failed).\n"
                                               "No sound output was found on this machine: nothing. Install the player."),
                        text)

    def test_doctor_calls_a_machine_with_no_sound_a_problem_and_an_old_error_one_until_something_played(self):
        out = json.loads(self.child(AS_LINUX + '''
from voice_companion import cli, client
from voice_companion.engines import sound
sound.player = lambda: None
sound.PORTAUDIO_CHECK = "import sys; sys.exit(2)"
cli._microphone_notes = lambda: None
history = [{"status": "failed", "created": 1765799990}]
client.live_sessions = lambda: ["s1"]
def command(session, name, **keywords):
    if name == "history":
        return {"history": list(history)}
    return {"ok": True, "error": {"at": 1765800000, "voice": "espeak:en-us", "code": 3,
                                  "message": "The eSpeak NG engine could not start: no sound output (X)."}}
client.command = command
first = cli.run(["doctor"])
history.append({"status": "played", "created": 1765800100})  # a later reading was played to its end
second = cli.run(["doctor"])
print(json.dumps([first, second]))
'''))
        (code, text), (_code, later) = out
        self.assertEqual(code, 1)
        self.assertIn("PROBLEM  No sound output was found on this machine", text)
        self.assertRegex(text, r"PROBLEM  last speech error on \d{4}-\d\d-\d\d at \d\d:\d\d:\d\d: voice espeak:en-us, "
                               r"exit 3: The eSpeak NG engine could not start: no sound output")
        self.assertIn("Run `vc test` to try again.", text)
        self.assertNotIn("No problems found.", text)
        self.assertIn("engine copy: version", text)
        self.assertNotIn("last speech error", later)  # it went away with the next reading that played

    def test_help_on_linux_lists_the_engines_it_has_and_not_the_commands_of_a_mac(self):
        help_text = json.loads(self.child('''
from voice_companion import cli
out = {}
sys.platform = "darwin"
out["mac"] = cli.help_text()
sys.platform = "linux"
out["linux"] = cli.help_text()
print(json.dumps(out))
'''))
        linux, mac = help_text["linux"], help_text["mac"]
        for wanted in ("vc setup piper", "vc setup kokoro", "vc setup espeak", "Linux needs one"):
            self.assertIn(wanted, linux)
        self.assertLess(linux.index("setup piper"), linux.index("setup kokoro"))
        for mac_only in ("quick-action", "reader", "Siri"):
            self.assertNotIn(mac_only, linux)
        for kept in ("vc say", "vc doctor", "vc speed", "vc voice"):
            self.assertIn(kept, linux)
        for line in ("setup quick-action", "setup reader", "Siri voices"):
            self.assertIn(line, mac)

    def test_an_error_shows_its_date_and_goes_with_the_next_reading_that_played(self):
        error = {"at": 86400 * 365, "voice": "piper:x", "code": 4, "message": "Run `vc setup piper`."}
        self.assertRegex(vc_cli._describe_error(error), r"^last speech error on 1971-01-0\d at \d\d:\d\d:\d\d: ")
        with mock.patch.object(vc_cli.client, "command", return_value={"history": [
                {"status": "played", "created": 10}, {"status": "failed", "created": 86400 * 365}]}):
            self.assertEqual(vc_cli._live_error("s", {"error": error}), error)
        with mock.patch.object(vc_cli.client, "command", return_value={"history": [
                {"status": "failed", "created": 86400 * 365}, {"status": "played", "created": 86400 * 365 + 5}]}):
            self.assertIsNone(vc_cli._live_error("s", {"error": error}))
        self.assertIsNone(vc_cli._live_error("s", {"error": None}))


class PathTest(Linux):
    """Where `vc` is on no PATH, the messages that send a person to a command give its full path."""

    def launcher(self, *words, on_path=False):
        env = dict(self.env)
        name = "vc.cmd" if sys.platform == "win32" else "vc"
        script = os.path.join(ROOT, "bin", name)
        if sys.platform != "win32":
            env["PATH"] = "/usr/bin:/bin"
        if on_path:
            folder = os.path.join(self.dir, "on-path")
            os.makedirs(folder, exist_ok=True)
            link = os.path.join(folder, name)
            if not os.path.exists(link):
                os.symlink(script, link)
            env["PATH"] = folder + os.pathsep + env["PATH"]
        command = ["cmd", "/c", script, *words] if sys.platform == "win32" else ["sh", script, *words]
        return subprocess.run(command, env=env, capture_output=True, encoding="utf-8", text=True, timeout=60)

    def test_messages_name_the_launcher_in_full_when_vc_is_on_no_path(self):
        done = self.launcher("nonsense")
        self.assertEqual(done.returncode, 1)
        name = "vc.cmd" if sys.platform == "win32" else "vc"
        self.assertIn(os.sep + os.path.join("bin", name) + " help` for the commands.", done.stdout)
        self.assertNotIn("`vc help`", done.stdout)
        shown = re.search(r"Type `(\S+) help`", done.stdout).group(1)
        self.assertEqual(os.path.realpath(os.path.expanduser(shown)),
                         os.path.realpath(os.path.join(ROOT, "bin", name)))
        helped = self.launcher("help").stdout
        self.assertTrue(helped.startswith("`vc` is not on your PATH here. Type %s where the list says vc." % shown))
        self.assertIn("\nvc setup", helped)  # the list itself keeps its short name

    def test_with_vc_on_the_path_the_messages_say_vc(self):
        support.skip_without_links(self)  # the command is put on PATH as a link to the launcher
        done = self.launcher("nonsense", on_path=True)
        self.assertEqual(done.stdout.strip(), "`nonsense` is not a command. Type `vc help` for the commands.")
        self.assertFalse(self.launcher("help", on_path=True).stdout.startswith("`vc` is not"))

    def test_a_program_that_was_not_started_by_the_launcher_has_no_terminal_to_write_for(self):
        done = subprocess.run([sys.executable, os.path.join(ROOT, "voice_companion", "cli.py"), "nonsense"],
                              env=dict(self.env, PATH="/usr/bin:/bin"), capture_output=True, encoding="utf-8", text=True, timeout=60)
        self.assertEqual(done.stdout.strip(), "`nonsense` is not a command. Type `vc help` for the commands.")


if __name__ == "__main__":
    unittest.main()
