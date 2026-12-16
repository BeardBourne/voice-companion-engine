#!/usr/bin/env python3
"""The test runner's picker: which test modules `run_tests.py --changed` runs for a change.

The rule must be safe: a change may never pick fewer modules than those whose tests can reach the
changed code. These tests build a small checkout of their own and check the picks; one test checks the
map of the real tests against what importing each module really loads.
"""
import ast
import concurrent.futures
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNNER_PATH = os.path.join(ROOT, "scripts", "dev", "run_tests.py")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the runner,
# loaded by its file name.
REACHES = ["scripts/dev/run_tests.py"]


def load_runner():
    spec = importlib.util.spec_from_file_location("run_tests", RUNNER_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runner = load_runner()

FILES = {
    "voice_companion/__init__.py": "",
    "voice_companion/a.py": "from . import b\nPROGRAM = 'c.py'  # started by its file name\n",
    "voice_companion/b.py": "import json\n",
    "voice_companion/c.py": "from voice_companion import state\n",
    "voice_companion/state.py": "",
    "voice_companion/lonely.py": "",  # imported by nothing
    "voice_companion/data.json": "{}",
    "scripts/dev/run_tests.py": "",
    "scripts/tool.py": "",
    "tests/support.py": "import os\n",
    "tests/test_a.py": "import support\nfrom voice_companion import a\n",
    "tests/test_b.py": "from voice_companion.b import json\n",
    "tests/test_uses_a.py": "from test_a import support\n",
    "tests/test_code.py": ("import subprocess\nREACHES = []\n"
                           "CODE = 'import sys\\nfrom voice_companion import b\\n'\n"),
    "tests/test_program.py": "import subprocess\nREACHES = ['voice_companion/c.py']\n",
    "tests/test_folder.py": "import subprocess\nREACHES = ['scripts']\n",
    "tests/test_undeclared.py": "import subprocess\n",
    "tests/test_reads.py": "import os\nROOT = os.path.dirname(__file__)\nDOC = os.path.join(ROOT, 'README.md')\n",
    "tests/test_typo.py": "import subprocess\nREACHES = ['voice_companion/no_such.py']\n",
    "README.md": "",
}
ALL = sorted("tests." + name[len("tests/"):-3] for name in FILES if name.startswith("tests/test_"))


class PickTest(unittest.TestCase):
    """What a change of each kind of file picks, in a small checkout."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for name, text in FILES.items():
            path = os.path.join(self.tmp.name, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)

    def pick(self, *changed):
        modules, _why, everything = runner.pick(list(changed), self.tmp.name)
        return ALL if everything else sorted(modules)

    def test_a_package_module_picks_the_modules_that_import_it_however_far_down(self):
        self.assertEqual(self.pick("voice_companion/b.py"),
                         ["tests.test_a", "tests.test_b", "tests.test_code", "tests.test_reads", "tests.test_typo",
                          "tests.test_undeclared", "tests.test_uses_a"])

    def test_a_program_started_by_its_file_name_counts_as_imported(self):
        self.assertEqual(self.pick("voice_companion/c.py"),
                         ["tests.test_a", "tests.test_program", "tests.test_reads", "tests.test_typo",
                          "tests.test_undeclared", "tests.test_uses_a"])
        self.assertEqual(self.pick("voice_companion/state.py"), self.pick("voice_companion/c.py"))

    def test_a_test_module_picks_itself_and_the_modules_that_import_it(self):
        self.assertEqual(self.pick("tests/test_a.py"),
                         ["tests.test_a", "tests.test_reads", "tests.test_typo", "tests.test_undeclared",
                          "tests.test_uses_a"])

    def test_a_declared_folder_covers_the_files_in_it(self):
        self.assertIn("tests.test_folder", self.pick("scripts/tool.py"))
        self.assertNotIn("tests.test_folder", self.pick("voice_companion/b.py"))

    def test_a_module_that_starts_a_program_and_declares_nothing_is_always_picked(self):
        for changed in ("voice_companion/b.py", "tests/test_b.py", "tests/support.py"):
            self.assertIn("tests.test_undeclared", self.pick(changed))
        # so is one that names a file of the checkout, and one whose declaration names nothing that is there
        self.assertIn("tests.test_reads", self.pick("tests/test_b.py"))
        self.assertIn("tests.test_typo", self.pick("tests/test_b.py"))

    def test_a_file_no_map_knows_runs_everything(self):
        for changed in ("README.md", "voice_companion/data.json", "voice_companion/lonely.py",
                        "scripts/dev/run_tests.py", "voice_companion/gone.py", "bin/vc"):
            modules, why, everything = runner.pick([changed], self.tmp.name)
            self.assertTrue(everything, changed)
            self.assertIn(changed, everything)

    def test_nothing_changed_picks_nothing_and_the_durations_pick_nothing(self):
        self.assertEqual(self.pick(), [])
        self.assertEqual(self.pick("scripts/dev/test_durations.json"), [])

    def test_each_pick_says_which_changed_file_it_reaches_and_through_what(self):
        _modules, why, _everything = runner.pick(["voice_companion/b.py"], self.tmp.name)
        self.assertEqual(why["tests.test_uses_a"],
                         ["voice_companion/b.py through tests/test_a.py, voice_companion/a.py"])
        self.assertEqual(why["tests.test_b"], ["voice_companion/b.py"])
        self.assertIn("REACHES", why["tests.test_undeclared"][0])
        self.assertIn("not there", why["tests.test_typo"][0])


class NamesTheCheckoutTest(unittest.TestCase):
    """A test that names a path of the checkout reaches a file in a way no import shows, unless it only puts
    folders on sys.path."""

    def test_folders_put_on_sys_path_are_not_a_file_read(self):
        for code in ("ROOT = 'x'\nsys.path.insert(0, ROOT)\n", "ROOT = 'x'\nsys.path[:0] = [ROOT, ROOT + '/vendor']\n"):
            self.assertFalse(runner._names_the_checkout(ast.parse(code)), code)
        for code in ("ROOT = 'x'\nDOC = ROOT + '/README.md'\n", "HERE = __file__\n"):
            self.assertTrue(runner._names_the_checkout(ast.parse(code)), code)


class ChangedFilesTest(unittest.TestCase):
    """The files a change touches: committed since the base, not committed, and new."""

    def git(self, *words):
        return subprocess.run(["git", "-C", self.tmp.name, "-c", "commit.gpgsign=false", *words],
                              capture_output=True, text=True, check=True,
                              env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
                                       GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com"))

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.git("init", "-q")
        for name in ("kept.py", "renamed.py", "edited.py"):
            with open(os.path.join(self.tmp.name, name), "w", encoding="utf-8") as handle:
                handle.write("# %s\n" % name)
        self.git("add", ".")
        self.git("commit", "-q", "-m", "base")
        self.git("tag", "base")

    def test_committed_uncommitted_new_and_both_names_of_a_renamed_file(self):
        self.git("mv", "renamed.py", "new_name.py")
        self.git("commit", "-q", "-m", "rename")
        with open(os.path.join(self.tmp.name, "edited.py"), "a", encoding="utf-8") as handle:
            handle.write("x = 1\n")
        with open(os.path.join(self.tmp.name, "untracked.py"), "w", encoding="utf-8") as handle:
            handle.write("")
        self.assertEqual(sorted(runner.changed_files("base", self.tmp.name)),
                         ["edited.py", "new_name.py", "renamed.py", "untracked.py"])

    def test_a_base_git_does_not_know_is_an_error(self):
        with self.assertRaises(RuntimeError):
            runner.changed_files("no-such-base", self.tmp.name)


class RealMapTest(unittest.TestCase):
    """The map of this checkout's tests against what importing each module really loads."""

    def test_every_file_a_test_module_loads_when_imported_is_in_its_map(self):
        code = ("import json, os, sys\n"
                "root = sys.argv[1]\n"
                "sys.path[:0] = [root]\n"
                "__import__(sys.argv[2])\n"
                "print(json.dumps(sorted({os.path.relpath(m.__file__, root) for m in list(sys.modules.values())\n"
                "    if getattr(m, '__file__', None) and os.path.abspath(m.__file__).startswith(root + os.sep)})))\n")
        checkout = runner.Map(ROOT)
        names = sorted(path for path in checkout.files if path.startswith("tests/test_"))
        home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home, True)

        def loaded(path):
            name = path[:-3].replace("/", ".")
            done = subprocess.run([sys.executable, "-c", code, ROOT, name], capture_output=True, text=True,
                                  timeout=120, env=support.env_for(home))
            return path, done

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            for path, done in pool.map(loaded, names):
                self.assertEqual(done.returncode, 0, done.stderr)
                through, _everything = checkout.closure(path)
                missing = [name for name in json.loads(done.stdout) if name.replace(os.sep, "/") not in through]
                self.assertEqual(missing, [], "%s loads files its map does not have" % path)

    def test_every_declared_path_is_there(self):
        checkout = runner.Map(ROOT)
        for path in sorted(checkout.files):
            if path.startswith("tests/"):
                _found, declared, _reaching = checkout.edges(path)
                for entry in declared or ():
                    self.assertTrue(os.path.exists(os.path.join(ROOT, entry)), "%s declares %s" % (path, entry))


class EnvironmentTest(unittest.TestCase):
    """What every test process gets from the runner (process_environment)."""

    def test_a_run_that_names_no_home_gets_an_empty_one_of_its_own(self):
        with tempfile.TemporaryDirectory() as shared:
            env = runner.process_environment({"PATH": "/usr/bin", "VC_HOME": ""}, shared)
            self.assertEqual(env["VC_HOME"], os.path.join(shared, "home"))
            self.assertEqual(os.listdir(env["VC_HOME"]), [])
            self.assertEqual(env["VC_SYSTEM_VOICES"], os.path.join(shared, "system-voices.json"))
            self.assertEqual(env["PATH"], "/usr/bin")

    def test_a_home_and_a_voices_file_the_caller_names_are_kept(self):
        with tempfile.TemporaryDirectory() as shared:
            env = runner.process_environment({"VC_HOME": "/somewhere/else", "VC_SYSTEM_VOICES": "/a/file.json"}, shared)
            self.assertEqual(env["VC_HOME"], "/somewhere/else")
            self.assertEqual(env["VC_SYSTEM_VOICES"], "/a/file.json")
            self.assertFalse(os.path.exists(os.path.join(shared, "home")))


if __name__ == "__main__":
    unittest.main()
