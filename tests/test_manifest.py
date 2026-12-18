#!/usr/bin/env python3
"""The engine stands alone: no agent in it, one door for text, a pure rulebook, true docs."""
import ast
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import voice_companion  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the
# package, the launchers and the docs, read as text.
REACHES = ["voice_companion", "bin", "docs", "README.md", "LICENSE"]

PACKAGE = os.path.join(ROOT, "voice_companion")


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return handle.read()


def modules():
    """(relative path, source) of every Python file of the package."""
    for folder, _dirs, names in os.walk(PACKAGE):
        for name in sorted(names):
            if name.endswith(".py"):
                relative = os.path.relpath(os.path.join(folder, name), ROOT)
                yield relative, read(relative)


def tracked_text():
    """(relative path, text) of the files that say something about the engine."""
    for path, source in modules():
        yield path, source
    for name in ("README.md", "CHANGELOG.md", "install.sh", "install.ps1"):
        yield name, read(name)
    for name in sorted(os.listdir(os.path.join(ROOT, "docs"))):
        if name.endswith(".md"):
            yield os.path.join("docs", name), read("docs", name)


class StandsAloneTest(unittest.TestCase):
    def test_no_agent_is_named_or_imported(self):
        self.assertFalse(os.path.exists(os.path.join(PACKAGE, "claude_code")))
        for path, text in tracked_text():
            for pattern in (r"Claude Code", r"claude_code", r"CLAUDE_CODE", r"CLAUDE_PLUGIN"):
                self.assertNotRegex(text, pattern, "%s names %s" % (path, pattern))

    def test_the_words_of_an_agent_front_end_are_not_in_the_rulebook(self):
        from voice_companion import languages
        for name in ("SUMMARY_WORDS", "DETAIL_WORDS", "heading_pattern", "PLAN_READY"):
            self.assertFalse(hasattr(languages, name), name)
        for language in languages.supported():
            self.assertNotIn("plan", languages.PACKS[language], language)

    def test_the_settings_are_the_engines_own(self):
        from voice_companion import state
        self.assertEqual(sorted(state.DEFAULT_CONFIG),
                         ["languages", "media_keys", "now_playing_title", "rate", "speed", "voice"])
        self.assertEqual(state.EXTRA_SETTINGS, {})


class OneDoorTest(unittest.TestCase):
    def test_only_prepare_calls_the_rulebook(self):
        for path, source in modules():
            if path.endswith("prepare.py") or path.endswith("render.py"):
                continue
            for node in ast.walk(ast.parse(source)):
                names = []
                if isinstance(node, ast.ImportFrom):
                    names = [node.module or ""] + ["%s.%s" % (node.module, alias.name) for alias in node.names]
                elif isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                for imported in names:
                    self.assertFalse(imported.endswith("render"), "%s imports %s" % (path, imported))

    def test_prepare_runs_the_local_rules_and_does_no_input_or_output(self):
        from voice_companion import prepare
        from voice_companion import render
        text = "Run `make test` in `src/auth/session.py`."
        config = {"languages": True}
        self.assertEqual(prepare.prepare(text, "en", "en", config), render.render(text, "en", "en"))
        self.assertEqual(prepare.prepare("", "en", "en", config), "")
        spanish = "El error está en la función y no se puede reproducir con los datos de prueba."
        self.assertEqual(prepare.languages_of(spanish, config)[0], "es")
        self.assertEqual(prepare.languages_of(spanish, {"languages": False}), ("en", "en"))
        tree = ast.parse(read("voice_companion", "prepare.py"))
        called = {node.func.id for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
        self.assertEqual(called & {"open", "print", "input", "exec", "eval"}, set())
        used = {node.value.id for node in ast.walk(tree) if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)}
        self.assertEqual(used & {"os", "sys", "subprocess", "socket", "time", "state"}, set())


class PureRulebookTest(unittest.TestCase):
    def test_render_is_a_pure_function(self):
        allowed = {"render.py": {"re", "unicodedata", "voice_companion"}, "languages.py": {"re"}}
        for name, imports in allowed.items():
            tree = ast.parse(read("voice_companion", name))
            found = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    found.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom):
                    found.add(node.module or "")
            self.assertLessEqual(found, imports, name)
            names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
            called = {node.func.id for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
            self.assertEqual(called & {"open", "print", "input", "exec", "eval", "__import__"}, set(), name)
            self.assertEqual(names & {"os", "sys", "subprocess", "socket", "time", "state", "voices"}, set(), name)


@unittest.skipIf(sys.platform == "win32", "the launchers (bin/vc, bin/vc-python, install.sh) are POSIX shell scripts")
class LauncherTest(unittest.TestCase):
    """bin/vc-python picks the interpreter. Before the Command Line Tools, /usr/bin/python3 is a stub that asks
    to install them and fails, so it is never picked then. The launcher is run as a copy that names the
    interpreter instead of starting it, with a stand-in for xcode-select."""

    def chosen(self, folders, tools, words=(), env=None, given=None):
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            xcode_select = os.path.join(tmp, "xcode-select")
            with open(xcode_select, "w", encoding="utf-8") as handle:
                handle.write("#!/bin/sh\nexit %d\n" % (0 if tools else 2))
            os.chmod(xcode_select, 0o755)
            # These tests are about the macOS launcher; say Darwin wherever we run.
            uname = os.path.join(tmp, "uname")
            with open(uname, "w", encoding="utf-8") as handle:
                handle.write("#!/bin/sh\necho Darwin\n")
            os.chmod(uname, 0o755)
            script = read("bin", "vc-python")
            self.assertIn("/usr/bin/xcode-select -p", script)
            self.assertIn('exec "$PY" "$@"', script)
            launcher = os.path.join(tmp, "vc-python")
            with open(launcher, "w", encoding="utf-8") as handle:
                handle.write(script.replace("/usr/bin/xcode-select", xcode_select)
                             .replace('exec "$PY" "$@"', 'echo "$PY"'))
            done = subprocess.run(["/bin/sh", launcher, *words], capture_output=True, text=True, timeout=20,
                                  input=given or "",
                                  env=dict(env or {}, PATH=os.pathsep.join([tmp] + list(folders)),
                                           VC_HOME=os.path.join(tmp, "home")))
            return done.returncode, done.stdout.strip(), done.stderr.strip()

    def test_the_system_python_is_used_once_the_tools_are_there(self):
        if not os.access("/usr/bin/python3", os.X_OK):
            self.skipTest("no /usr/bin/python3 on this machine")
        self.assertEqual(self.chosen(["/usr/bin", "/bin"], tools=True), (0, "/usr/bin/python3", ""))

    @unittest.skipUnless(sys.platform == "darwin", "simulates a Mac before the Command Line Tools")
    def test_without_the_tools_the_stub_is_never_run(self):
        import tempfile
        with tempfile.TemporaryDirectory() as other:
            python = os.path.join(other, "python3")
            with open(python, "w", encoding="utf-8") as handle:
                handle.write("#!/bin/sh\n")
            os.chmod(python, 0o755)
            # Another python3 on the PATH is used, even after /usr/bin.
            self.assertEqual(self.chosen(["/usr/bin", other, "/bin"], tools=False), (0, python, ""))
        # With none, nothing runs, and the line says how to get one.
        code, out, err = self.chosen(["/usr/bin", "/bin"], tools=False)
        self.assertEqual(out, "")
        self.assertIn("xcode-select --install", err)

    @unittest.skipUnless(sys.platform == "darwin", "simulates a Mac before the Command Line Tools")
    def test_without_any_python_the_status_says_so(self):
        # 127, as a shell answers for a command it cannot find.
        code, _out, _err = self.chosen(["/usr/bin", "/bin"], tools=False)
        self.assertEqual(code, 127)

    @unittest.skipUnless(sys.platform == "darwin", "simulates a Mac before the Command Line Tools")
    def test_without_any_python_a_front_end_answers_in_its_place(self):
        # A hook's output is never seen, so the plugin's hook entry names a script that tells the session instead.
        # It runs in this very process, as Python would have, so whatever ends the hook on its timeout ends it.
        import tempfile
        with tempfile.TemporaryDirectory() as other:
            script = os.path.join(other, "no-python.sh")
            with open(script, "w", encoding="utf-8") as handle:
                handle.write('printf "%s|%s|%s" "$1" "$(cat)" "$PPID"\nexit 0\n')
            code, out, err = self.chosen(["/usr/bin", "/bin"], tools=False, words=("start_hook.py",),
                                         env={"VC_NO_PYTHON": script}, given='{"hook_event_name": "SessionStart"}')
            self.assertEqual((code, err), (0, ""))
            words, given, parent = out.split("|")
            self.assertEqual((words, given), ("start_hook.py", '{"hook_event_name": "SessionStart"}'))
            self.assertEqual(int(parent), os.getpid())  # the launcher's own process: no shell waits in between
            # A script that is not there changes nothing.
            gone = os.path.join(other, "gone.sh")
            self.assertEqual(self.chosen(["/usr/bin", "/bin"], tools=False, env={"VC_NO_PYTHON": gone})[0], 127)


class DocsTest(unittest.TestCase):
    def test_one_version_everywhere(self):
        self.assertIn("## " + voice_companion.__version__, read("CHANGELOG.md"))

    def test_license_is_mit(self):
        self.assertIn("MIT License", read("LICENSE"))
        self.assertIn("[MIT](LICENSE)", read("README.md"))

    def test_launchers_and_installer_exist_and_run(self):
        for name in (("bin", "vc"), ("bin", "vc-python"), ("install.sh",), ("install.ps1",)):
            path = os.path.join(ROOT, *name)
            self.assertTrue(os.path.isfile(path), name)
            if sys.platform != "win32" and not name[-1].endswith(".ps1"):  # Windows keeps no mode bits; PowerShell runs .ps1
                self.assertTrue(os.access(path, os.X_OK), name)
        for name in (("bin", "vc.cmd"), ("bin", "vc-python.cmd")):
            self.assertTrue(os.path.isfile(os.path.join(ROOT, *name)), name)

    def test_every_setting_is_documented(self):
        from voice_companion import cli
        from voice_companion import state
        readme = read("README.md")
        for key in list(cli.BOOL_SETTINGS) + ["voice", "rate", "speed"]:
            self.assertIn(key, state.DEFAULT_CONFIG, key)
            self.assertIn("| `%s` |" % key.replace("_", "-"), readme, key)
        self.assertIn("| `%s.LANG` |" % cli.OTHERS_VOICE.replace("_", "-"), readme)  # one voice per language
        self.assertEqual(sorted(cli.BOOL_SETTINGS), sorted(state.BOOL_KEYS))

    def test_the_readme_names_the_other_repository_and_the_install_script(self):
        readme = read("README.md")
        self.assertIn("voice-companion-for-agents", readme)
        self.assertIn("./install.sh", readme)
        self.assertIn("./install.sh --uninstall", readme)
        self.assertIn(".\\install.ps1", readme)
        self.assertIn(".\\install.ps1 -Uninstall", readme)

    def test_help_and_readme_name_the_same_commands(self):
        from voice_companion import cli
        readme = read("README.md")
        listed = set()  # the words typed in the first column of the help: "play | pause | stop" is three
        for line in cli.help_text().splitlines():
            if line.startswith("vc "):
                listed.update(part.split()[0] for part in line[3:29].split("|") if part.strip())
        self.assertGreaterEqual(len(listed), 8)
        for command in listed:
            self.assertRegex(readme, r"`vc %s\b" % command, command)
        # Every command there is has a line in the help, and a command that is gone has none.
        self.assertEqual(listed, set(cli.command_names()))
        for gone in ("status", "history", "replay", "back", "forward", "resume", "interrupt", "voices", "sessions",
                     "here", "move", "toggle"):
            self.assertNotIn(gone, listed)
            self.assertNotRegex(readme, r"`vc %s\b" % gone, gone)

    def test_the_architecture_page_names_no_switch_that_is_gone(self):
        from voice_companion import state
        page = read("docs", "architecture.md")
        for name in re.findall(r"[Ww]ith `([a-z_-]+)` (?:off|on)\b", page):
            self.assertIn(name.replace("-", "_"), set(state.DEFAULT_CONFIG) | set(state.BOOL_KEYS), name)

    def test_the_architecture_page_says_what_the_protocol_number_is(self):
        from voice_companion import protocol
        page = read("docs", "architecture.md")
        self.assertIn("protocol %d" % protocol.CONTROL, page)
        for command in protocol.ALWAYS:
            self.assertIn("`%s`" % command, page)


if __name__ == "__main__":
    unittest.main()
