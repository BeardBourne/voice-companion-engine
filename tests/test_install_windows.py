#!/usr/bin/env python3
"""install.ps1: the standalone Windows installer, its own Python and the shared command.

The installer needs no Python on the PC. It downloads the pinned python-build-standalone
runtime, checks its size and SHA-256, unpacks it into VC_HOME\\python and writes the shared
`vc` command with state.ensure_cli_shim(). These tests run a copy of install.ps1 whose only
changes are the download source, the expected size, the expected SHA-256 and the user-PATH
functions (pointed at a file, so -AddToPath never touches a real user PATH); the archive is
made on the test machine from the interpreter running the tests. One CI job runs the
unmodified installer against the real pinned URL instead (VC_INSTALL_TEST_REAL_SOURCE=1).
"""
import atexit
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: all of it:
# install.ps1 copies the checkout.
REACHES = ["."]

WINDOWS = sys.platform == "win32"
INSTALL = os.path.join(ROOT, "install.ps1")
POWERSHELL = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell",
                          "v1.0", "powershell.exe")
REAL_SOURCE = os.environ.get("VC_INSTALL_TEST_REAL_SOURCE") == "1"
NO_PYTHON = "voice-companion: Python was not found. Run install.ps1 to install Voice Companion with its own Python."
SAY_TEXT = "A sentence read through the shared command."
PYTHON_PATH_CODE = "import sys; sys.stdout.buffer.write((sys.executable + '\\n').encode('utf-8'))"
_MIRROR = {}


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def scratch(prefix):
    folder = tempfile.mkdtemp(prefix=prefix)
    atexit.register(shutil.rmtree, folder, True)
    return folder


def mirror_archive():
    """A .tar.gz laid out as the pinned runtime is (a top folder `python` with python.exe inside).

    It is the test interpreter's own installation, without tests, Tk, pip, development files or caches:
    enough for the engine's standard library, built from disk so no test downloads anything."""
    if "archive" in _MIRROR:
        return _MIRROR["archive"]
    base = sys.base_prefix
    if not os.path.isfile(os.path.join(base, "python.exe")):
        raise unittest.SkipTest("the test interpreter has no CPython installation with python.exe at %s" % base)
    folder = scratch("vc-install-mirror-")
    archive = os.path.join(folder, "python-mirror.tar.gz")
    skip_top = {"tcl", "include", "libs", "Scripts", "Doc", "Tools"}
    skip_lib = {"test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "site-packages"}

    def keep(info):
        parts = info.name.replace("\\", "/").split("/")
        if not parts or parts[0] != "python":
            return None
        rest = parts[1:]
        if not rest:
            return info
        if rest[0] in skip_top:
            return None
        if "__pycache__" in rest or rest[-1].endswith((".pyc", ".pyo")):
            return None
        if rest[0] == "Lib":
            if len(rest) >= 2 and rest[1] in skip_lib:
                return None
            if any(part in ("test", "tests") for part in rest[1:]):
                return None
        return info

    with tarfile.open(archive, "w:gz", compresslevel=1) as tar:
        tar.add(base, arcname="python", filter=keep)
    _MIRROR.update(archive=archive, sha256=sha256_of(archive), size=os.path.getsize(archive))
    return archive


def _set_constant(text, name, value):
    literal = '"%s"' % value if isinstance(value, str) else str(value)
    pattern = re.compile(r"(?m)^\$%s = .*$" % name)
    text, count = pattern.subn(lambda _match: "$%s = %s" % (name, literal), text)
    if count != 1:
        raise AssertionError("install.ps1 must set $%s once, found %d" % (name, count))
    return text


# The tests never edit the real user PATH. In the mirror copy only, the two functions that read and
# write it are replaced by ones that use a file named by VC_INSTALL_USER_PATH. The production
# install.ps1 has no such switch (a test below says so).
PATH_OVERRIDES = '''
function Get-UserPath {
    if (Test-Path -LiteralPath $env:VC_INSTALL_USER_PATH -PathType Leaf) {
        return @{ Text = [System.IO.File]::ReadAllText($env:VC_INSTALL_USER_PATH); Kind = $null }
    }
    return @{ Text = ""; Kind = $null }
}
function Set-UserPath([string]$Text, $Kind) {
    [System.IO.File]::WriteAllText($env:VC_INSTALL_USER_PATH, $Text, (New-Object System.Text.UTF8Encoding -ArgumentList $false))
}
function Send-EnvironmentChanged {
    Add-Content -LiteralPath $env:VC_INSTALL_TEST_BROADCAST_LOG -Value "Environment"
}
'''


def make_source(overrides=None, path_override=True):
    """A copy of the checkout's installer and engine, patched to use the on-disk mirror."""
    archive = mirror_archive()
    folder = scratch("vc-install-source-")
    for item in ("install.ps1", "voice_companion", "bin", "native", "LICENSE"):
        source = os.path.join(ROOT, item)
        target = os.path.join(folder, item)
        if os.path.isdir(source):
            shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".DS_Store"))
        else:
            shutil.copy2(source, target)
    script = os.path.join(folder, "install.ps1")
    text = read(script)
    text = _set_constant(text, "RuntimeBase", pathlib.Path(os.path.dirname(archive)).as_uri() + "/")
    text = _set_constant(text, "RuntimeFile", os.path.basename(archive))
    text = _set_constant(text, "RuntimeSha256", (overrides or {}).get("RuntimeSha256", _MIRROR["sha256"]))
    text = _set_constant(text, "RuntimeSize", (overrides or {}).get("RuntimeSize", _MIRROR["size"]))
    if path_override:
        marker = "\nif ($Uninstall) {"
        if text.count(marker) != 1:
            raise AssertionError("install.ps1 must have exactly one entry point")
        text = text.replace(marker, "\n" + PATH_OVERRIDES + marker)
    with open(script, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    return folder


def mirror_source():
    if "source" not in _MIRROR:
        _MIRROR["source"] = make_source()
    return _MIRROR["source"]


def listing(folder):
    found = []
    for base, _dirs, names in os.walk(folder):
        found.extend(os.path.relpath(os.path.join(base, name), folder).replace(os.sep, "/") for name in names)
    return sorted(found)


def git_for_windows():
    """Git for Windows' shells and folder: a plugin hook has `sh` from here on Windows.

    Returns (sh.exe, bash.exe, Git's folder), with either shell None when Git for Windows is not installed.
    `usr\\bin\\sh.exe` is the `sh` a hook script runs `vc-python` with (uname says MSYS_NT); `bin\\bash.exe`
    is Git Bash itself (uname says MINGW64_NT), so a test can reach both branches of the launcher's case.
    """
    roots = []
    program_files = os.environ.get("ProgramFiles")
    if program_files:
        roots.append(os.path.join(program_files, "Git"))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        roots.append(os.path.join(local, "Programs", "Git"))
    git = shutil.which("git")
    if git:
        cmd = os.path.dirname(os.path.abspath(git))
        roots.extend([os.path.dirname(cmd), os.path.dirname(os.path.dirname(cmd))])
    for root in roots:
        if not os.path.isdir(root):
            continue
        sh = next((os.path.join(root, *parts) for parts in (("usr", "bin", "sh.exe"), ("bin", "sh.exe"))
                   if os.path.isfile(os.path.join(root, *parts))), None)
        bash = next((os.path.join(root, *parts) for parts in (("bin", "bash.exe"), ("usr", "bin", "bash.exe"))
                     if os.path.isfile(os.path.join(root, *parts))), None)
        if sh or bash:
            return sh, bash, root
    return None, None, None


def windows_spelling(path):
    """A path written the way a Windows program gives VC_HOME: C:/Users/..."""
    return os.path.abspath(path).replace("\\", "/")


def msys_spelling(path):
    """The same path written the way Git Bash writes it: /c/Users/..."""
    drive, rest = os.path.splitdrive(os.path.abspath(path))
    return "/" + drive[0].lower() + rest.replace("\\", "/") if drive else os.path.abspath(path).replace("\\", "/")


class PinsTest(unittest.TestCase):
    """The real installer pins the same runtime the engines do, and carries no test-only switch."""

    def test_install_ps1_pins_the_runtime_the_engines_use(self):
        from voice_companion.engines import install as engine_install
        runtime = engine_install.RUNTIME["windows"]
        text = read(INSTALL)
        self.assertIn('$RuntimeVersion = "%s"' % engine_install.RUNTIME["version"], text)
        self.assertIn('$RuntimeBase = "%s"' % engine_install.RUNTIME["base"], text)
        self.assertIn('$RuntimeFile = "%s"' % runtime["file"], text)
        self.assertIn('$RuntimeSha256 = "%s"' % runtime["sha256"], text)
        self.assertIn('$RuntimeSize = %d' % runtime["size"], text)

    def test_the_installer_has_no_test_only_path_switch_and_no_admin_requirement(self):
        text = read(INSTALL)
        self.assertNotIn("VC_INSTALL_USER_PATH", text)
        self.assertNotIn("VC_INSTALL_TEST", text)
        self.assertNotIn("RunAsAdministrator", text)
        # -AddToPath edits the current user's own PATH (registry Environment, value unexpanded),
        # never the machine's, and uninstall removes the same entry.
        self.assertIn('[Microsoft.Win32.Registry]::CurrentUser', text)
        self.assertIn('CreateSubKey("Environment")', text)
        self.assertIn("DoNotExpandEnvironmentNames", text)
        self.assertNotIn("LocalMachine", text)
        self.assertNotIn("setx", text.lower())
        # After changing the user's PATH it tells Explorer, so a terminal opened from the desktop sees it.
        self.assertIn("SendMessageTimeout", text)
        self.assertIn("0xffff", text)
        self.assertIn("0x1a", text)
        self.assertIn('"Environment"', text)


@unittest.skipUnless(WINDOWS, "install.ps1 is a Windows PowerShell script")
class InstallCase(unittest.TestCase):
    """A private home, a private user-PATH file and a stand-in voice; nothing of the user's is touched."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # PowerShell reports the long name of a folder whose TEMP path has an 8.3 name (RUNNER~1 on CI);
        # use the long name for our own paths too, so the installer's output and our expected paths agree.
        self.dir = os.path.realpath(self.tmp.name)
        self.home = os.path.join(self.dir, "home")
        self.path_file = os.path.join(self.dir, "user-path.txt")
        self.initial_path = r"C:\Tools;C:\Tools\日本語"
        with open(self.path_file, "w", encoding="utf-8") as handle:
            handle.write(self.initial_path)
        self.standin = os.path.join(self.dir, support.SAY)
        support.write_say(self.standin)
        self.say_log = os.path.join(self.dir, "say.log")
        self.broadcast_log = os.path.join(self.dir, "broadcast.log")

    def tearDown(self):
        support.stop_controllers(self.dir)  # gone, and not only asked to go, before their folder is
        try:
            subprocess.run(support.python("from voice_companion import client\nclient.shutdown_all()"),
                           env=self.base_env(), capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            pass

    def base_env(self, **more):
        env = dict(os.environ)
        for name in ("VC_HOME", "VC_SAY", "VC_SAY_LOG", "VC_SAY_SLEEP", "VC_MEDIA", "VC_CONFIG", "VC_LAUNCH_ROOT",
                     "VC_LAUNCHER", "PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUTF8", "PYTHONIOENCODING",
                     "VIRTUAL_ENV", "CONDA_PREFIX", "CONDA_DEFAULT_ENV"):
            env.pop(name, None)
        env.update({"VC_HOME": self.home, "VC_INSTALL_USER_PATH": self.path_file,
                    "VC_INSTALL_TEST_BROADCAST_LOG": self.broadcast_log, "VC_MEDIA": "0",
                    "VC_SAY": self.standin, "VC_SAY_LOG": self.say_log, "VC_SAY_SLEEP": "0.05"})
        env.update(more)
        return env

    @staticmethod
    def path_without_python():
        """System folders only: no WindowsApps alias, no Python directory, not even C:\\Windows with py.exe."""
        root = os.environ.get("SystemRoot", r"C:\Windows")
        folders = [os.path.join(root, "System32"), os.path.join(root, "System32", "Wbem"),
                   os.path.join(root, "System32", "WindowsPowerShell", "v1.0")]
        return os.pathsep.join(folder for folder in folders if os.path.isdir(folder))

    def command_env(self, **more):
        """The environment of a new process whose PATH has no Python on it."""
        more.setdefault("PATH", self.path_without_python())
        return self.base_env(**more)

    def source(self):
        return ROOT if REAL_SOURCE else mirror_source()

    def require_mirror(self):
        if REAL_SOURCE:
            self.skipTest("this test uses the on-disk mirror; the real-source job runs the unmodified installer only")

    def run_installer(self, *args, source=None, env=None, timeout=300):
        command = [POWERSHELL, "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                   os.path.join(source or self.source(), "install.ps1"), *args]
        return subprocess.run(command, env=env or self.command_env(), capture_output=True, encoding="utf-8",
                              errors="replace", text=True, timeout=timeout, stdin=subprocess.DEVNULL)

    def run_vc(self, *args, env=None, timeout=90):
        return subprocess.run([os.path.join(self.home, "bin", "vc.cmd"), *args], env=env or self.command_env(),
                              capture_output=True, encoding="utf-8", errors="replace", text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL)

    def write_config(self, **settings):
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as handle:
            json.dump(settings, handle, separators=(",", ":"))

    def assert_no_python_on_path(self, env):
        for name in ("python", "py"):
            probe = subprocess.run(["where.exe", name], env=env, capture_output=True, encoding="utf-8", errors="replace",
                                   text=True, timeout=30)
            self.assertNotEqual(probe.returncode, 0, "%s is on the sanitized PATH: %s" % (name, probe.stdout))
        self.assertNotIn("WindowsApps", env["PATH"], "the Store aliases are not on the sanitized PATH")


class InstallTest(InstallCase):
    def test_install_doctor_say_and_both_uninstalls(self):
        """The whole hand-over on a fresh home: install, doctor and say from a PATH without Python, then
        uninstall keeping the data, reinstall (the Python is kept), and uninstall everything."""
        done = self.run_installer()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        engine = os.path.join(self.home, "engine")
        python = os.path.join(self.home, "python", "python.exe")
        vc = os.path.join(self.home, "bin", "vc.cmd")
        files = listing(engine)
        self.assertTrue(os.path.isfile(python), python)
        for needed in ("voice_companion/state.py", "voice_companion/cli.py", "voice_companion/render.py", "bin/vc.cmd",
                       "bin/vc-python.cmd", "native/VoiceCompanionMedia.app/Contents/Info.plist", "LICENSE",
                       "voice_companion/engines/kokoro-files.json"):
            self.assertIn(needed, files)
        for path in files:
            self.assertNotIn("__pycache__", path)
            self.assertFalse(path.endswith(".pyc"), path)
            self.assertFalse(path.split("/")[0] in ("tests", "docs", "scripts", ".git"), path)
        self.assertTrue(os.path.isfile(vc))
        self.assertTrue(os.path.isfile(os.path.join(self.home, "bin", "vc-shim.py")))
        self.assertIn("Installed Voice Companion", done.stdout)
        self.assertIn(engine, done.stdout)
        self.assertIn("vc.cmd help", done.stdout)
        # Without -AddToPath the script says how to add the folder instead, and leaves PATH alone.
        self.assertIn("-AddToPath", done.stdout)
        self.assertIn("$env:Path", done.stdout)
        # It changes no setting and makes no sound.
        self.assertFalse(os.path.exists(os.path.join(self.home, "config.json")), "a setting was written")
        self.assertFalse(os.path.exists(self.say_log), "installing made a sound")
        self.assertEqual(read(self.path_file), self.initial_path, "PATH was changed without -AddToPath")

        env = self.command_env()
        self.assert_no_python_on_path(env)

        # vc doctor through the shared command, in a new process whose PATH has no Python on it.
        doctor = self.run_vc("doctor", env=env)
        self.assertEqual(doctor.returncode, 0, doctor.stdout + doctor.stderr)
        self.assertIn("No problems found.", doctor.stdout)
        self.assertNotIn("PROBLEM", doctor.stdout)
        self.assertIn("ok       Python 3.", doctor.stdout)
        self.assertIn(os.path.normcase(python), os.path.normcase(doctor.stdout))
        self.assertIn(os.path.normcase("the shared `vc` command runs: " + engine), os.path.normcase(doctor.stdout))
        self.assertIn("engine copy: version", doctor.stdout)

        # The bundled Python is chosen even when the PATH holds a real Python after the Store alias.
        alias_dir = os.path.join(self.dir, "WindowsApps")
        os.makedirs(alias_dir)
        shutil.copy2(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "where.exe"),
                     os.path.join(alias_dir, "python.exe"))
        real_python = sys.executable
        if os.path.basename(real_python).lower() != "python.exe":
            candidate = os.path.join(sys.base_prefix, "python.exe")
            if os.path.isfile(candidate):
                real_python = candidate
        chosen_env = self.command_env(PATH=os.pathsep.join([alias_dir, os.path.dirname(real_python),
                                                             self.path_without_python()]))
        chosen = subprocess.run([os.path.join(engine, "bin", "vc-python.cmd"), "-c", PYTHON_PATH_CODE],
                                env=chosen_env, capture_output=True, encoding="utf-8", errors="replace", text=True,
                                timeout=60)
        self.assertEqual(chosen.returncode, 0, chosen.stdout + chosen.stderr)
        self.assertEqual(os.path.normcase(chosen.stdout.strip()), os.path.normcase(python))

        # vc say with a stand-in voice, through the shared command, from a PATH without Python.
        self.write_config(voice="Samantha (English (US))")
        said = self.run_vc("say", "--now", SAY_TEXT, env=env)
        self.assertEqual(said.returncode, 0, said.stdout + said.stderr)
        self.assertIn("Reading", said.stdout)
        log = support.wait_for(self.say_log, SAY_TEXT, timeout=25)
        self.assertIn("Samantha (English (US))", log)
        running = self.run_vc("doctor", env=env)
        self.assertIn("playback controllers running: 1", running.stdout)

        # Keep what a user keeps: a setting and a downloaded voice.
        kept_config = '{"rate":222}'
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as handle:
            handle.write(kept_config)
        voices = os.path.join(self.home, "engines", "piper", "voices")
        os.makedirs(voices, exist_ok=True)
        voice_file = os.path.join(voices, "en_GB-alba-medium.onnx")
        with open(voice_file, "w", encoding="utf-8") as handle:
            handle.write("a voice file, kept")
        kept = self.run_installer("-Uninstall", "-KeepData")
        self.assertEqual(kept.returncode, 0, kept.stdout + kept.stderr)
        self.assertEqual(sorted(os.listdir(self.home)), ["config.json", "engines", "python"])
        self.assertEqual(read(os.path.join(self.home, "config.json")), kept_config)
        self.assertEqual(read(voice_file), "a voice file, kept")
        self.assertFalse(os.path.exists(engine))
        self.assertFalse(os.path.exists(os.path.join(self.home, "bin")))
        self.assertIn("Removed Voice Companion.", kept.stdout)
        self.assertIn("Stopped 1 playback controller.", kept.stdout)
        self.assertIn("No setting of your machine was changed", kept.stdout)
        self.assertEqual(read(self.path_file), self.initial_path)

        # Install again over the kept data: settings and voice stay, and the kept Python is reused.
        again = self.run_installer()
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertIn("Installed Voice Companion", again.stdout)
        self.assertIn("Using the Python already in", again.stdout)
        self.assertNotIn("Downloading", again.stdout, "the kept Python should be reused")
        self.assertEqual(read(os.path.join(self.home, "config.json")), kept_config)
        self.assertEqual(read(voice_file), "a voice file, kept")
        self.assertFalse(os.path.exists(os.path.join(self.home, "engine.old")))
        self.assertFalse(os.path.exists(os.path.join(self.home, "engine.new")))
        doctor = self.run_vc("doctor", env=env)
        self.assertEqual(doctor.returncode, 0, doctor.stdout + doctor.stderr)
        self.assertIn("No problems found.", doctor.stdout)

        # -Uninstall removes everything, including the settings and voices.
        gone = self.run_installer("-Uninstall")
        self.assertEqual(gone.returncode, 0, gone.stdout + gone.stderr)
        self.assertFalse(os.path.exists(self.home), "the home folder is gone")
        self.assertIn("with your settings and any voices you downloaded", gone.stdout)
        self.assertIn("No setting of your machine was changed", gone.stdout)
        self.assertEqual(read(self.path_file), self.initial_path)

    def test_it_installs_under_a_home_with_a_space_and_japanese_characters(self):
        """The installer, the shared command and the bundled Python in a path cmd and Windows can hold."""
        self.home = os.path.join(self.dir, "vc 日本語 home")
        done = self.run_installer()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.home, "python", "python.exe")))
        self.assertTrue(os.path.isfile(os.path.join(self.home, "bin", "vc.cmd")))
        doctor = self.run_vc("doctor", env=self.command_env())
        self.assertEqual(doctor.returncode, 0, doctor.stdout + doctor.stderr)
        self.assertIn("No problems found.", doctor.stdout)
        self.assertIn(os.path.normcase(os.path.join(self.home, "python", "python.exe")), os.path.normcase(doctor.stdout))
        gone = self.run_installer("-Uninstall")
        self.assertEqual(gone.returncode, 0, gone.stdout + gone.stderr)
        self.assertFalse(os.path.exists(self.home))

    def test_add_to_path_touches_the_user_path_only_with_the_flag_and_removes_it_again(self):
        self.require_mirror()  # the real-source job never edits a runner's PATH
        done = self.run_installer()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(read(self.path_file), self.initial_path, "PATH changed without -AddToPath")
        self.assertFalse(os.path.exists(self.broadcast_log), "nothing should be broadcast without -AddToPath")
        self.assertIn("-AddToPath", done.stdout)
        self.assertIn("$env:Path", done.stdout)
        self.assertEqual(self.run_installer("-Uninstall").returncode, 0)
        self.assertFalse(os.path.exists(self.broadcast_log), "nothing should be broadcast without a PATH change")

        added = self.run_installer("-AddToPath")
        self.assertEqual(added.returncode, 0, added.stdout + added.stderr)
        expected = self.initial_path + ";" + os.path.join(self.home, "bin")
        self.assertEqual(read(self.path_file), expected)
        self.assertEqual(read(self.broadcast_log).splitlines(), ["Environment"])
        self.assertIn("Added", added.stdout)
        self.assertIn("Open a new terminal", added.stdout)

        # Installing again does not add the same folder twice, and the Python is the one already there.
        again = self.run_installer("-AddToPath")
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual(read(self.path_file), expected)
        self.assertEqual(read(self.broadcast_log).splitlines(), ["Environment"], "no second broadcast when PATH is unchanged")
        self.assertIn("already on your user PATH", again.stdout)

        gone = self.run_installer("-Uninstall")
        self.assertEqual(gone.returncode, 0, gone.stdout + gone.stderr)
        self.assertEqual(read(self.path_file), self.initial_path, "uninstall removes only the folder it added")
        self.assertEqual(read(self.broadcast_log).splitlines(), ["Environment", "Environment"])
        self.assertIn("Removed", gone.stdout)
        self.assertIn("from your user PATH", gone.stdout)
        self.assertFalse(os.path.exists(self.home))

    def test_a_download_that_is_not_the_pinned_file_installs_nothing(self):
        self.require_mirror()
        archive = mirror_archive()
        wrong_hash = make_source(overrides={"RuntimeSha256": "0" * 64})
        done = self.run_installer(source=wrong_hash)
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertIn("not the expected file", done.stderr)
        self.assertIn("SHA-256", done.stderr)
        self.assertIn("Nothing was installed", done.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.home, "engine")))
        self.assertFalse(os.path.exists(os.path.join(self.home, "python")))
        self.assertFalse(os.path.exists(os.path.join(self.home, ".install")))

        wrong_size = make_source(overrides={"RuntimeSize": _MIRROR["size"] + 1})
        done = self.run_installer(source=wrong_size)
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertIn("not the expected file", done.stderr)
        self.assertIn("bytes", done.stderr)
        self.assertIn("Nothing was installed", done.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.home, "engine")))
        self.assertFalse(os.path.exists(os.path.join(self.home, "python")))
        self.assertFalse(os.path.exists(os.path.join(self.home, ".install")))
        self.assertFalse(os.path.exists(self.say_log))
        self.assertFalse(os.path.exists(os.path.join(self.home, "config.json")))
        self.assertFalse(os.path.exists(os.path.join(self.home, "bin")))
        self.assertEqual(read(self.path_file), self.initial_path)

    def test_an_update_keeps_the_settings_and_the_kept_python_and_leaves_no_old_copy(self):
        self.require_mirror()
        source = make_source()  # a copy of its own, so that its version can be raised
        first = self.run_installer(source=source)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as handle:
            handle.write('{"rate":233,"summary":false}')
        marker = os.path.join(self.home, "python", "kept-python.txt")
        with open(marker, "w", encoding="utf-8") as handle:
            handle.write("the Python the first install unpacked")
        init = os.path.join(source, "voice_companion", "__init__.py")
        with open(init, "w", encoding="utf-8") as handle:
            handle.write('"""A newer copy."""\n\n__version__ = "9.9.9"\n')

        again = self.run_installer(source=source)
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertIn("Installed Voice Companion 9.9.9", again.stdout)
        self.assertIn("Using the Python already in", again.stdout)
        self.assertNotIn("Downloading", again.stdout)
        self.assertTrue(os.path.isfile(marker), "the update should reuse the Python already there")
        self.assertEqual(read(os.path.join(self.home, "config.json")), '{"rate":233,"summary":false}')
        self.assertFalse(os.path.exists(os.path.join(self.home, "engine.old")))
        self.assertFalse(os.path.exists(os.path.join(self.home, "engine.new")))
        doctor = self.run_vc("doctor", env=self.command_env())
        self.assertEqual(doctor.returncode, 0, doctor.stdout + doctor.stderr)
        self.assertIn("version 9.9.9", doctor.stdout)


class UninstallTest(InstallCase):
    def test_while_a_plugin_is_installed_only_this_copy_goes_and_the_command_stays(self):
        self.require_mirror()
        done = self.run_installer()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.write_config(rate=211)
        plugin = os.path.join(self.dir, "plugin")
        os.makedirs(os.path.join(plugin, "bin"))
        os.makedirs(os.path.join(plugin, "voice_companion"))
        with open(os.path.join(plugin, "bin", "vc.cmd"), "w", encoding="utf-8") as handle:
            handle.write("@echo off\n")
        with open(os.path.join(plugin, "voice_companion", "cli.py"), "w", encoding="utf-8") as handle:
            handle.write("import os\nimport sys\n"
                         "line = '|'.join(['plugin', os.environ.get('VC_LAUNCH_ROOT', ''), ' '.join(sys.argv[1:])])\n"
                         "os.write(1, (line + '\\n').encode('utf-8'))\n")
        with open(os.path.join(self.home, "plugin-root"), "w", encoding="utf-8") as handle:
            handle.write(plugin)

        gone = self.run_installer("-Uninstall")
        self.assertEqual(gone.returncode, 0, gone.stdout + gone.stderr)
        self.assertIn("Removed the standalone reader", gone.stdout)
        self.assertIn("still uses that folder", gone.stdout)
        self.assertIn(plugin, gone.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.home, "engine")))
        # The command and its Python stay for the plugin, and so do the settings.
        self.assertTrue(os.path.isfile(os.path.join(self.home, "bin", "vc.cmd")))
        self.assertTrue(os.path.isfile(os.path.join(self.home, "python", "python.exe")))
        self.assertTrue(os.path.exists(os.path.join(self.home, "plugin-root")))
        self.assertEqual(read(os.path.join(self.home, "config.json")), '{"rate":211}')
        answered = self.run_vc("anything", "at", "all", env=self.command_env())
        self.assertEqual(answered.returncode, 0, answered.stdout + answered.stderr)
        self.assertEqual(answered.stdout.strip(), "plugin|%s|anything at all" % plugin)

    def test_when_nothing_is_installed_it_says_so_and_touches_nothing(self):
        os.makedirs(self.home)
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as handle:
            handle.write('{"rate": 200}')
        done = self.run_installer("-Uninstall")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("No standalone Voice Companion is installed", done.stdout)
        self.assertEqual(read(os.path.join(self.home, "config.json")), '{"rate": 200}')
        self.assertEqual(read(self.path_file), self.initial_path)

    def test_it_never_removes_a_folder_it_did_not_make(self):
        os.makedirs(os.path.join(self.home, "engine"))
        with open(os.path.join(self.home, "engine", "precious"), "w", encoding="utf-8") as handle:
            handle.write("x")
        done = self.run_installer("-Uninstall")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("No standalone Voice Companion is installed", done.stdout)
        self.assertEqual(read(os.path.join(self.home, "engine", "precious")), "x")

    def test_an_unknown_option_is_refused_with_the_usage_and_help_exits_zero(self):
        done = self.run_installer("-frobnicate")
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("Unknown option: -frobnicate", done.stderr)
        self.assertIn("-Uninstall", done.stderr)
        helped = self.run_installer("-Help")
        self.assertEqual(helped.returncode, 0, helped.stdout + helped.stderr)
        self.assertIn("-Uninstall", helped.stdout)
        self.assertIn("-AddToPath", helped.stdout)
        self.assertFalse(os.path.exists(self.home))


class LauncherChoiceTest(InstallCase):
    """bin\\vc-python.cmd, bin\\vc.cmd and the shared shim choose the interpreter and refuse the Store alias."""

    def run_launcher(self, command, env):
        return subprocess.run(command, env=env, capture_output=True, encoding="utf-8", errors="replace", text=True,
                              timeout=60, stdin=subprocess.DEVNULL)

    def test_without_any_python_the_launchers_say_to_run_install_ps1_in_one_line(self):
        env = self.command_env()
        self.assert_no_python_on_path(env)
        launchers = [[os.path.join(ROOT, "bin", "vc-python.cmd"), "-c", "print(1)"],
                     [os.path.join(ROOT, "bin", "vc.cmd"), "help"]]
        # The shared shim written by state.ensure_cli_shim(), while the home has no Python either.
        setup = subprocess.run(support.python("from voice_companion import state", "state.ensure_cli_shim()"),
                               env=self.base_env(), capture_output=True, encoding="utf-8", errors="replace", text=True,
                               timeout=60)
        self.assertEqual(setup.returncode, 0, setup.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.home, "bin", "vc.cmd")))
        launchers.append([os.path.join(self.home, "bin", "vc.cmd"), "help"])
        for command in launchers:
            done = self.run_launcher(command, env)
            self.assertEqual(done.returncode, 127, "%s: %s%s" % (command[0], done.stdout, done.stderr))
            self.assertEqual(done.stdout, "", command[0])
            self.assertEqual(done.stderr.strip(), NO_PYTHON, command[0])
            self.assertEqual(len(done.stderr.strip().splitlines()), 1, command[0])

    def test_the_store_alias_is_skipped_for_a_real_python_on_path(self):
        alias_dir = os.path.join(self.dir, "WindowsApps")
        os.makedirs(alias_dir)
        # A file with the Store alias's name whose output would not be that of a Python.
        shutil.copy2(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "where.exe"),
                     os.path.join(alias_dir, "python.exe"))
        real_python = sys.executable
        if os.path.basename(real_python).lower() != "python.exe":
            candidate = os.path.join(sys.base_prefix, "python.exe")
            if os.path.isfile(candidate):
                real_python = candidate
        real_dir = os.path.dirname(real_python)
        env = self.command_env(PATH=os.pathsep.join([alias_dir, real_dir, self.path_without_python()]))
        done = self.run_launcher([os.path.join(ROOT, "bin", "vc-python.cmd"), "-c", PYTHON_PATH_CODE],
                                 env)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(os.path.normcase(done.stdout.strip()), os.path.normcase(real_python))
        self.assertEqual(done.stderr, "")

        # With only the Store alias on PATH there is no Python at all: it is never taken.
        only_alias = self.command_env(PATH=os.pathsep.join([alias_dir, self.path_without_python()]))
        done = self.run_launcher([os.path.join(ROOT, "bin", "vc-python.cmd"), "-c", "print(1)"], only_alias)
        self.assertEqual(done.returncode, 127, done.stdout + done.stderr)
        self.assertEqual(done.stdout, "")
        self.assertEqual(done.stderr.strip(), NO_PYTHON)

    def test_the_shared_shim_takes_the_bundled_python_before_one_on_path(self):
        done = self.run_installer()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        alias_dir = os.path.join(self.dir, "WindowsApps")
        os.makedirs(alias_dir)
        shutil.copy2(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "where.exe"),
                     os.path.join(alias_dir, "python.exe"))
        env = self.command_env(PATH=os.pathsep.join([alias_dir, os.path.dirname(sys.executable),
                                                     self.path_without_python()]))
        # The shared shim answers doctor with the bundled interpreter, not the one on PATH.
        doctor = self.run_vc("doctor", env=env)
        self.assertEqual(doctor.returncode, 0, doctor.stdout + doctor.stderr)
        self.assertIn(os.path.normcase(os.path.join(self.home, "python", "python.exe")),
                      os.path.normcase(doctor.stdout))


@unittest.skipUnless(WINDOWS, "Git Bash and Windows python.exe are Windows's")
class GitBashLauncherTest(InstallCase):
    """bin/vc-python in Git Bash chooses the interpreter as bin\\vc-python.cmd does, and starts python.exe directly.

    Claude Code runs a plugin's hooks in Git Bash on Windows. The POSIX launcher used to end at the Store's
    alias there; its MINGW*/MSYS* branch now takes the private venv, then %VC_HOME%\\python\\python.exe, then a
    Python on PATH that is not the Store's alias, then a py -3 that works. It runs the Windows python.exe itself,
    so no second cmd.exe reads the arguments, and VC_HOME may be written C:/... or /c/.... No Python is on PATH
    in these tests unless one puts it there.
    """

    @classmethod
    def setUpClass(cls):
        cls.sh, cls.bash, cls.git_root = git_for_windows()
        if not (cls.sh or cls.bash):
            raise unittest.SkipTest("Git Bash (Git for Windows) is not installed on this PC")
        cls.sh = cls.sh or cls.bash
        # One real venv for the tests that run a python.exe: a venv's Scripts\python.exe is a real Windows
        # python.exe, and copied to <home>\python\python.exe with pyvenv.cfg beside the home it is a real
        # bundled interpreter too (no link or privilege is needed, and no Python is on PATH for these tests).
        import venv
        cls.shared = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.shared.cleanup)
        cls.venv_home = os.path.join(os.path.realpath(cls.shared.name), "venv home")
        venv.EnvBuilder(with_pip=False, symlinks=False).create(os.path.join(cls.venv_home, "venv"))
        cls.venv_python = os.path.join(cls.venv_home, "venv", "Scripts", "python.exe")
        if not os.path.isfile(cls.venv_python):
            raise unittest.SkipTest("the test interpreter could not make a venv with Scripts\\python.exe")

    def setUp(self):
        super().setUp()
        os.makedirs(self.home)

    def shells(self):
        """Git's sh (uname says MSYS_NT) and Git Bash (MINGW64_NT), each once when they are both here."""
        seen = []
        for shell in (self.sh, self.bash):
            if shell and os.path.normcase(shell) not in [os.path.normcase(item) for item in seen]:
                seen.append(shell)
        return seen

    def git_path(self, *folders):
        """A PATH for Git's sh: the test's folders first, then Git's own and the system's; never a Python."""
        given = list(folders) + [os.path.join(self.git_root, "usr", "bin"), os.path.join(self.git_root, "bin")]
        given += self.path_without_python().split(os.pathsep)
        return os.pathsep.join(folder for folder in given if folder and os.path.isdir(folder))

    def git_env(self, path=None, **more):
        """The environment of a new Git Bash process, with its own HOME; PATH has no Python unless given one."""
        env = self.command_env(PATH=path or self.git_path(), **more)
        env["HOME"] = os.path.join(self.dir, "git-home")
        os.makedirs(env["HOME"], exist_ok=True)
        return env

    def run_vc_python(self, *args, env, shell=None, given=None, timeout=120):
        return subprocess.run([shell or self.sh, os.path.join(ROOT, "bin", "vc-python"), *args], env=env,
                              capture_output=True, encoding="utf-8", errors="replace", text=True,
                              timeout=timeout, input=given)

    def printing_launcher(self):
        """A copy of bin/vc-python that prints the interpreter it would start instead of starting it."""
        text = read(os.path.join(ROOT, "bin", "vc-python"))
        self.assertIn('exec "$PY" "$@"', text)
        copy = os.path.join(self.dir, "vc-python-print")
        with open(copy, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text.replace('exec "$PY" $PYARGS "$@"', 'echo "$PY" $PYARGS; exit 0')
                             .replace('exec "$PY" "$@"', 'echo "$PY"; exit 0'))
        return copy

    def chosen(self, vc_home, *folders):
        """What bin/vc-python would start in each Git shell here, for a VC_HOME in the spelling given."""
        env = self.git_env(path=self.git_path(*folders), VC_HOME=vc_home)
        copy = self.printing_launcher()
        answers = []
        for shell in self.shells():
            done = subprocess.run([shell, copy, "ignored"], env=env, capture_output=True, encoding="utf-8",
                                  errors="replace", text=True, timeout=60)
            answers.append((shell, done))
        return answers

    def as_windows(self, shell, printed):
        """The Windows path a Git shell printed: /tmp/... there is the Windows temp folder, /c/... another spelling."""
        done = subprocess.run([shell, "-c", 'cygpath -w "$1"', "sh", printed], env=self.git_env(), capture_output=True,
                              encoding="utf-8", errors="replace", text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return os.path.normcase(os.path.normpath(done.stdout.strip()))

    def alias_dir(self):
        """A folder named like the Store's alias folder, holding a python.exe and py.exe that are not Pythons."""
        alias_dir = os.path.join(self.dir, "WindowsApps")
        os.makedirs(alias_dir, exist_ok=True)
        where = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "where.exe")
        for name in ("python.exe", "py.exe"):
            shutil.copy2(where, os.path.join(alias_dir, name))
        return alias_dir

    def report(self, *args, env):
        """Run a script through the real launcher in each Git shell; say which python.exe ran it and its arguments."""
        script = os.path.join(self.dir, "report.py")
        with open(script, "w", encoding="utf-8") as handle:
            handle.write("import json, sys\n"
                         "print(json.dumps({'exe': sys.executable, 'prefix': sys.prefix, 'args': sys.argv[1:]}))\n")
        reports = []
        for shell in self.shells():
            done = self.run_vc_python(script, *args, env=env, shell=shell)
            self.assertEqual(done.returncode, 0, "%s: %r %r" % (shell, done.stdout, done.stderr))
            self.assertEqual(done.stderr, "", shell)
            reports.append((shell, json.loads(done.stdout)))
        return reports

    def test_the_private_venv_is_chosen_before_the_bundled_python(self):
        venv_python = os.path.join(self.home, "venv", "Scripts", "python.exe")
        bundled = os.path.join(self.home, "python", "python.exe")
        for path in (venv_python, bundled):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("a stand-in: the printing launcher does not start it\n")
        for shell, done in self.chosen(windows_spelling(self.home)):
            self.assertEqual((done.returncode, done.stderr), (0, ""), shell)
            self.assertEqual(self.as_windows(shell, done.stdout.strip()), os.path.normcase(os.path.normpath(venv_python)), shell)
        os.unlink(venv_python)
        for shell, done in self.chosen(windows_spelling(self.home)):
            self.assertEqual((done.returncode, done.stderr), (0, ""), shell)
            self.assertEqual(self.as_windows(shell, done.stdout.strip()), os.path.normcase(os.path.normpath(bundled)), shell)

    def test_vc_home_may_be_spelled_the_windows_or_git_bash_way_and_hold_spaces_and_japanese(self):
        home = os.path.join(self.dir, "vc 日本語 home")
        bundled = os.path.join(home, "python", "python.exe")
        os.makedirs(os.path.dirname(bundled))
        with open(bundled, "w", encoding="utf-8") as handle:
            handle.write("a stand-in: the printing launcher does not start it\n")
        for spelling in (windows_spelling(home), msys_spelling(home)):
            for shell, done in self.chosen(spelling):
                self.assertEqual((done.returncode, done.stderr), (0, ""), "%s, %s" % (shell, spelling))
                self.assertEqual(self.as_windows(shell, done.stdout.strip()), os.path.normcase(os.path.normpath(bundled)),
                                 "%s, %s" % (shell, spelling))

    def test_a_python_on_path_is_used_after_the_store_alias_is_skipped(self):
        alias_dir = self.alias_dir()
        real_dir = os.path.dirname(sys.executable)
        env = self.git_env(path=self.git_path(alias_dir, real_dir))
        for shell, report in self.report("two words", env=env):
            self.assertEqual(os.path.normcase(report["exe"]), os.path.normcase(sys.executable), shell)
            self.assertEqual(report["args"], ["two words"], shell)

    def test_with_only_the_store_alias_it_prints_the_install_ps1_line_and_exits_127(self):
        env = self.git_env(path=self.git_path(self.alias_dir()))
        for shell in self.shells():
            done = self.run_vc_python("-c", "print(1)", env=env, shell=shell)
            self.assertEqual((done.returncode, done.stdout, done.stderr), (127, "", NO_PYTHON + "\n"), shell)

    def test_it_runs_the_venv_python_exe_directly_with_quoted_and_unicode_arguments(self):
        args = ["two words", 'a "quoted" & more', "日本語", "--now"]
        for spelling in (windows_spelling(self.venv_home), msys_spelling(self.venv_home)):
            env = self.git_env(VC_HOME=spelling)
            for shell, report in self.report(*args, env=env):
                self.assertEqual(os.path.normcase(report["exe"]), os.path.normcase(self.venv_python),
                                 "%s, %s" % (shell, spelling))
                self.assertEqual(report["args"], args, "%s, %s" % (shell, spelling))

    def test_it_runs_the_bundled_python_exe_directly(self):
        home = os.path.join(self.dir, "bundled home")
        os.makedirs(os.path.join(home, "python"))
        shutil.copy2(self.venv_python, os.path.join(home, "python", "python.exe"))
        shutil.copy2(os.path.join(self.venv_home, "venv", "pyvenv.cfg"), os.path.join(home, "pyvenv.cfg"))
        bundled = os.path.join(home, "python", "python.exe")
        args = ["two words", "日本語", "--now"]
        for spelling in (windows_spelling(home), msys_spelling(home)):
            env = self.git_env(VC_HOME=spelling)
            for shell, report in self.report(*args, env=env):
                self.assertEqual(report["args"], args, "%s, %s" % (shell, spelling))
                # No Python is on PATH here, so a report at all means the bundled python.exe ran. The copied
                # venv launcher reports itself; a Python that reports its base executable still names this home
                # as its prefix on the way through pyvenv.cfg.
                self.assertTrue(os.path.normcase(report["exe"]) == os.path.normcase(bundled)
                                or os.path.normcase(report["prefix"]).startswith(os.path.normcase(home)),
                                "%s, %s: %r" % (shell, spelling, report))

    def test_a_hook_script_named_in_vc_no_python_runs_in_pythons_place(self):
        script = os.path.join(self.dir, "no-python.sh")
        support.write_executable(script, '#!/bin/sh\nprintf "%s|%s" "$1" "$(cat)"\n')
        env = self.git_env(path=self.git_path(self.alias_dir()), VC_HOME=msys_spelling(self.home),
                           VC_NO_PYTHON=msys_spelling(script))
        given = '{"hook_event_name": "SessionStart"}'
        for shell in self.shells():
            done = self.run_vc_python("start_hook.py", env=env, shell=shell, given=given)
            self.assertEqual((done.returncode, done.stdout, done.stderr),
                             (0, "start_hook.py|" + given, ""), shell)
        # A script that is not there changes nothing: the one line, and 127.
        env["VC_NO_PYTHON"] = msys_spelling(os.path.join(self.dir, "gone.sh"))
        for shell in self.shells():
            done = self.run_vc_python("start_hook.py", env=env, shell=shell, given=given)
            self.assertEqual((done.returncode, done.stdout, done.stderr), (127, "", NO_PYTHON + "\n"), shell)

    def test_the_engine_vc_runs_through_it_in_git_bash(self):
        env = self.git_env(VC_HOME=windows_spelling(self.venv_home))
        for shell in self.shells():
            done = subprocess.run([shell, os.path.join(ROOT, "bin", "vc"), "help"], env=env, capture_output=True,
                                  encoding="utf-8", errors="replace", text=True, timeout=120)
            self.assertEqual((done.returncode, done.stderr), (0, ""), shell)
            self.assertIn("vc help", done.stdout)
            self.assertIn("this list", done.stdout)


if __name__ == "__main__":
    unittest.main()
