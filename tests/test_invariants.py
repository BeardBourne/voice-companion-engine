#!/usr/bin/env python3
"""The rulebook's invariants, checked without a listener.

These are the promises that must never break, whatever a rule does to a text:

  * a warning is never dropped;
  * a minus sign is never dropped;
  * no mark the renderer forbids ever reaches a voice;
  * no determiner stands beside a placeholder.

They are shape checks on the renderer's output, cheap enough to run on every
push, and they run over the corpus of the engine beside the hand-made cases.
"""
import glob
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
import sys
sys.path.insert(0, ROOT)

from voice_companion import languages  # noqa: E402
from voice_companion import render  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the corpus.
REACHES = ["tests/corpus"]

CORPUS = sorted(glob.glob(os.path.join(ROOT, "tests", "corpus", "*.md")))
OWN_PAUSES = re.compile(r"\[\[slnc \d+\]\]")

# One text with everything a voice must never be handed straight, per language.
MARKS = ("It only asks; it never moves it: fine - ok. Use **bold**, `code`, ~~gone~~, "
         "a → b, and 12:30 with 16:9 kept.")


def say(text, language="en"):
    return render.render(text, language)


def corpus_texts():
    texts = []
    for path in CORPUS:
        with open(path, encoding="utf-8") as handle:
            texts.append((os.path.basename(path), handle.read()))
    return texts


class WarningTest(unittest.TestCase):
    def test_a_warning_sign_is_always_said(self):
        cases = {"en": ("Warning", "⚠ Do not delete this folder."),
                 "es": ("Atención", "⚠ No borres esta carpeta."),
                 "ja": ("注意", "⚠ このフォルダーを消さないでください。"),
                 "zh": ("注意", "⚠ 不要删除这个文件夹。")}
        for language, (word, text) in cases.items():
            self.assertIn(word, say(text, language), language)


class MinusTest(unittest.TestCase):
    def test_a_minus_figure_is_always_said(self):
        cases = {"en": ("minus", "Net profit was -6.4% this year."),
                 "es": ("menos", "El beneficio fue -6,4 % este año."),
                 "ja": ("マイナス", "利益は-5%でした。"),
                 "zh": ("负", "净利润为-3820万美元。")}
        for language, (word, text) in cases.items():
            self.assertIn(word, say(text, language), language)


class ForbiddenMarksTest(unittest.TestCase):
    """No mark the rulebook forbids reaches a voice: the renderer makes commas of them."""

    SPACED = ("en", "es", "fr", "de", "pt", "it")

    def check(self, text, language):
        out = say(text, language)
        bare = OWN_PAUSES.sub(" ", out)
        self.assertNotIn("", bare, "a left-out marker leaked")  # the renderer's own
        self.assertNotIn("[[", bare, "a bracket pair reached the voice")
        self.assertNotIn("**", bare)
        self.assertNotIn("`", bare)
        self.assertNotIn("~~", bare)
        self.assertNotIn(";", bare)  # a voice may say its name
        if language in self.SPACED:
            # A colon between words is a pause; one inside a time or a ratio stays.
            without_times = re.sub(r"\d[:：]\d", "0", bare)
            self.assertNotIn(":", without_times, "a colon reached the voice")

    def test_the_marks_never_reach_a_voice(self):
        for language in ("en", "es", "ja", "zh"):
            self.check(MARKS, language)

    def test_they_never_reach_a_voice_in_the_corpus_either(self):
        for name, text in corpus_texts():
            self.check(text, "en")


class PlaceholderTest(unittest.TestCase):
    """A determiner never stands beside a placeholder: "the this", "el archivo esto"."""

    def test_with_english(self):
        out = say("Edit the `src/x.py` file.")
        self.assertNotIn("the this", out)
        self.assertNotIn("a this", out)

    def test_with_spanish(self):
        out = say("Edita el archivo `config.json` y el `README.md`.", "es")
        self.assertNotRegex(out, r"\b(?:el|la|los|las|del|al)\s+esto\b")
        self.assertIn("este archivo", out)


class CorpusRenderTest(unittest.TestCase):
    """Every corpus text renders: no crash, no runaway, nothing empty when the text says something."""

    def test_every_corpus_text_renders(self):
        for name, text in corpus_texts():
            out = say(text)
            self.assertTrue(out.strip(), name)
            self.assertLess(len(out), 20 * max(len(text), 1), name)


if __name__ == "__main__":
    unittest.main()
