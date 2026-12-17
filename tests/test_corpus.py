#!/usr/bin/env python3
"""The sample corpus: each text must sound exactly as recorded.

A failure here means a rule changed what is spoken. If that was intended, run
`python3 scripts/update_corpus.py` and review the diff.
"""
import glob
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from voice_companion import defects  # noqa: E402
import update_corpus  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the scripts
# and the corpus they read.
REACHES = [
    "scripts/preview.py",
    "scripts/corpus_lint.py",
    "scripts/update_corpus.py",
    "scripts/dev/voice_marks.py",
    "tests/corpus",
]

CORPUS = os.path.join(ROOT, "tests", "corpus")


class CorpusTest(unittest.TestCase):
    def samples(self):
        paths = sorted(glob.glob(os.path.join(CORPUS, "*.md")))
        self.assertGreaterEqual(len(paths), 10)
        return paths

    def test_samples_sound_as_recorded(self):
        for path in self.samples():
            with open(path, encoding="utf-8") as handle:
                source = handle.read()
            with open(path[:-3] + ".spoken.txt", encoding="utf-8") as handle:
                expected = handle.read()
            self.assertEqual(update_corpus.layout(update_corpus.spoken(source)), expected,
                             os.path.basename(path))

    def test_samples_have_no_generic_defects(self):
        for path in self.samples():
            with open(path, encoding="utf-8") as handle:
                source = handle.read()
            found = defects.find(update_corpus.spoken(source), source)
            self.assertFalse(found["any"], (os.path.basename(path), found))

    def test_developer_scripts_run(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        env = dict(os.environ, VC_HOME=home.name)
        preview = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "preview.py"),
                                  "--text", "Run `make test` now."], capture_output=True, text=True, timeout=20,
                                 env=env)
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertIn("Run make test now.", preview.stdout)
        lint = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "corpus_lint.py"),
                               os.path.join(CORPUS, "missing.md")],
                              capture_output=True, text=True, timeout=20, env=env)
        self.assertEqual(lint.returncode, 0, lint.stderr)
        self.assertIn("Corpus: 0 texts", lint.stdout)
        real = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "corpus_lint.py"),
                               os.path.join(CORPUS, "04-commands-and-fences.md")],
                              capture_output=True, text=True, timeout=20, env=env)
        self.assertEqual(real.returncode, 0, real.stderr)
        self.assertIn("Corpus: 1 texts", real.stdout)

    def voice_marks(self):
        import importlib.util

        path = os.path.join(ROOT, "scripts", "dev", "voice_marks.py")
        spec = importlib.util.spec_from_file_location("voice_marks", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return path, module

    def test_the_voice_marks_tool_says_plainly_and_stops_without_the_speech_bindings(self):
        path, module = self.voice_marks()
        # A child process in which the speech bindings cannot be imported, as on a Python that has none.
        code = ("import runpy, sys\n"
                "sys.modules['AVFoundation'] = None\n"
                "sys.argv = [%r, 'com.example.voice', 'Hello.']\n"
                "runpy.run_path(%r, run_name='__main__')\n") % (path, path)
        run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual(run.stdout, "")
        self.assertIn("not available to this Python", run.stderr)
        self.assertIn("/usr/bin/python3", run.stderr)
        self.assertIn("Nothing was spoken", run.stderr)
        self.assertEqual(run.stderr.strip(), module.NO_BINDINGS)

    def test_the_voice_marks_tool_never_plays_sound(self):
        import ast

        path, _module = self.voice_marks()
        with open(path, encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        names = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
        names |= {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
        names |= {alias.name.split(".")[0] for node in ast.walk(tree)
                  if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}
        names |= {(node.module or "").split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
        for forbidden in ("speakUtterance_", "AVAudioPlayer", "AVAudioEngine", "AVAudioPlayerNode", "NSSound",
                          "subprocess", "system", "Popen", "popen", "play", "afplay", "say"):
            self.assertNotIn(forbidden, names)
        self.assertIn("writeUtterance_toBufferCallback_toMarkerCallback_", names)  # speech as data, not as sound

    def test_the_voice_marks_tool_tells_a_mark_from_a_word_and_reads_a_sweep(self):
        _path, module = self.voice_marks()
        self.assertTrue(module.bare(" ; "))
        self.assertTrue(module.bare("\u2014"))
        self.assertFalse(module.bare("asks"))
        self.assertFalse(module.bare("5"))
        self.assertFalse(module.bare(""))
        rows = [
            {"mark": ";", "kind": "attached", "source": "A; b", "rendered": "A; b", "bare_words": [";"],
             "extra_seconds": 1.0, "over_comma": 1.0, "spoken": True},
            {"mark": "(", "kind": "spaced", "source": "A ( b", "rendered": "A ( b", "bare_words": ["("],
             "extra_seconds": 0.6, "over_comma": 0.6, "spoken": False},
            {"mark": "-", "kind": "spaced", "source": "A - b", "rendered": "A, b", "bare_words": [],
             "extra_seconds": 0.0, "over_comma": 0.0, "spoken": False},
        ]
        report = module.summary(rows)
        self.assertIn("sentences measured: 3", report)
        self.assertIn("up to +1.0 s", report)
        self.assertIn("';'", report)
        # A piece the voice marks as a word is no proof that it says it: ( costs what a comma costs.
        self.assertIn("marks the voice says aloud (listed as a word, and 0.75 s or more over a comma) in at least one "
                      "sentence: 1", report)
        self.assertNotIn("'-'", report)

    def test_the_defect_check_sees_what_it_is_meant_to_see(self):
        self.assertTrue(defects.find("It ran , and then stopped.")["seam"])
        self.assertTrue(defects.find("Read the the file.")["duplicate"])
        self.assertTrue(defects.find("Open this [[slnc 300]] this file.", "Open `a.b` this file.")["duplicate"])
        self.assertFalse(defects.find("Read the the file.", "Read the the file.")["duplicate"])
        self.assertTrue(defects.find("Use `x` here.")["leak"])
        self.assertFalse(defects.find("A clean sentence. [[slnc 450]] And another.")["any"])

    def test_the_defect_check_has_no_class_for_a_reading_the_rules_cannot_make(self):
        # The rules no longer say "this code" or "a short expression" for a literal, and no longer choose
        # between "a" and "an", so neither a vague fallback nor a wrong article is a thing to look for.
        self.assertEqual(defects.CLASSES, ["seam", "duplicate", "leak", "any"])
        self.assertEqual(sorted(defects.find("It is this code. Set a AWS key.")), sorted(defects.CLASSES))
        self.assertFalse(defects.find("It is this code. Set a AWS key.")["any"])


if __name__ == "__main__":
    unittest.main()

if sys.platform == "win32":  # skipped on Windows, for the reason given
    import unittest as _win_unittest
    _win_skip = _win_unittest.skip("checks a script's message that names /usr/bin/python3, and the Mac's voice marks tool")
    for _win_name, _win_value in list(globals().items()):
        if (isinstance(_win_value, type) and issubclass(_win_value, _win_unittest.TestCase)
                and _win_value is not _win_unittest.TestCase):
            globals()[_win_name] = _win_skip(_win_value)
