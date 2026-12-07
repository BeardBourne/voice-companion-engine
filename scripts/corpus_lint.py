#!/usr/bin/env python3
"""Count rendering defects in texts of your own.

Give it Markdown or plain text files. Each is run through the rulebook, and
the result is checked for shapes that should never reach a listener: a space
before punctuation, a doubled word the text did not have, Markdown that leaked
into speech. Nothing is written to disk.

  python3 scripts/corpus_lint.py notes.md messages/*.txt
  python3 scripts/corpus_lint.py --examples 5 notes.md
"""
import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from voice_companion import defects  # noqa: E402
from voice_companion import prepare  # noqa: E402
from voice_companion import state  # noqa: E402


def texts(paths):
    """(name, text) for each readable file."""
    for path in paths:
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                text = handle.read().strip()
        except OSError:
            continue
        if text:
            yield os.path.basename(path), text


def rate(count, total):
    return f"{count} ({count / total:.1%})" if total else "0"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="*", help="Markdown or text files")
    parser.add_argument("--examples", type=int, default=3)
    parser.add_argument("--max-example", type=int, default=160)
    args = parser.parse_args()

    config = dict(state.DEFAULT_CONFIG)
    found = list(texts(args.files))
    total = len(found)
    chars = sum(len(text) for _name, text in found)
    print(f"Corpus: {total} texts, {chars:,} characters")
    if not total:
        return 0
    print()

    counts = {name: 0 for name in defects.CLASSES}
    examples = []
    for name, text in found:
        language, voice_language = prepare.languages_of(text, config)
        spoken = prepare.prepare(text, language, voice_language, config)
        problems = defects.find(spoken, text)
        for kind in defects.CLASSES:
            counts[kind] += int(problems[kind])
        if problems["any"] and len(examples) < args.examples:
            examples.append((name, spoken, problems))

    print(f"{'defect':<12} {'texts':>18}")
    print("-" * 31)
    for kind in defects.CLASSES:
        print(f"{kind:<12} {rate(counts[kind], total):>18}")
    if examples:
        print("\nExamples (truncated):")
        for name, spoken, problems in examples:
            flags = ", ".join(kind for kind in defects.CLASSES[:-1] if problems[kind])
            print(f"\n[{name}] {flags}")
            print("  " + defects.plain(spoken)[: args.max_example])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
