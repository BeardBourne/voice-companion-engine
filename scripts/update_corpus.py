#!/usr/bin/env python3
"""Regenerate the expected spoken text for the sample corpus.

Each `tests/corpus/NAME.md` is a sample text. `NAME.spoken.txt` holds what the
rulebook should say for it, one pause marker per line break so a diff reads
well. Run this after changing a rule on purpose, then read the diff:

  python3 scripts/update_corpus.py
  git diff tests/corpus
"""
import glob
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from voice_companion import prepare  # noqa: E402
from voice_companion import state  # noqa: E402

CORPUS = os.path.join(ROOT, "tests", "corpus")


def spoken(markdown):
    """What a text sounds like with the default settings."""
    return prepare.prepare(markdown, "en", "en", dict(state.DEFAULT_CONFIG))


def layout(text):
    """Put each pause on its own line so changes are easy to review."""
    return text.replace(" [[slnc", "\n[[slnc").strip() + "\n"


def main():
    changed = 0
    for path in sorted(glob.glob(os.path.join(CORPUS, "*.md"))):
        with open(path, encoding="utf-8") as handle:
            expected = layout(spoken(handle.read()))
        target = path[:-3] + ".spoken.txt"
        try:
            with open(target, encoding="utf-8") as handle:
                current = handle.read()
        except OSError:
            current = None
        if current != expected:
            with open(target, "w", encoding="utf-8") as handle:
                handle.write(expected)
            changed += 1
            print("updated", os.path.relpath(target, ROOT))
    print("%d file(s) updated" % changed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
