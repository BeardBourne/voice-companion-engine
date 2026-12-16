#!/usr/bin/env python3
"""What the engine's README says to a stranger is what the program does: its figures, and the reader app."""
import os
import re
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from voice_companion.engines import install  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the README and
# the `vc` command's source, read as text.
REACHES = ["README.md", "voice_companion/cli.py"]


class FiguresTest(unittest.TestCase):
    def test_the_figures_the_readme_gives_are_the_ones_the_setups_print(self):
        readme = support.read(os.path.join(ROOT, "README.md"))
        piper_voices = len(install.piper_files()["files"]) // 2
        kokoro_voices = sum(1 for path in install.kokoro_files()["files"] if path.startswith("voices/"))
        for name, plan in (("piper", install.piper_plan), ("kokoro", install.kokoro_plan)):
            said = int(re.search(r"vc setup %s .*downloads about (\d+) MB" % name, readme).group(1))
            for machine in ("arm64", "x86_64", "aarch64"):
                with mock.patch.object(install, "_runtime", return_value=install.RUNTIME[machine]):
                    printed = sum(size for _what, _source, size in plan()) / 1e6
                self.assertLess(abs(printed - said) / printed, 0.02, "%s on %s prints %.0f MB" % (name, machine, printed))
        self.assertIn("%d voices" % piper_voices, readme)
        self.assertIn("%d voices" % kokoro_voices, readme)
        self.assertNotIn("three English voices", readme)


class ReaderTest(unittest.TestCase):
    def test_the_reader_apps_address_is_in_no_message(self):
        source = support.read(os.path.join(ROOT, "voice_companion", "cli.py"))
        printed = re.findall(r'print\((?:[^()]|\([^()]*\))*READER_URL', source)
        self.assertEqual(printed, [], "a message names the repository, which is not public: it would lead to a 404")
        readme = support.read(os.path.join(ROOT, "README.md"))
        self.assertNotIn("voice-companion-desktop-app", readme)
        self.assertIn("not public yet", readme)


if __name__ == "__main__":
    unittest.main()
