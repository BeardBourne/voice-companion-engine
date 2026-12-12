#!/usr/bin/env python3
"""The voice checks: what a voice is actually given, without a listener and without sound.

Layer one of the bench is the invariants of tests/test_invariants.py, which
need no voice at all and run on every push (a warning kept, a minus said, no
forbidden mark, no determiner beside a placeholder).

This is layer two. Each corpus text goes through the rules, then the voice is
asked for its speech as data: no audio is played and no output device is
opened, only the speech bindings of macOS are used. For each text it checks
that the voice says something at all, compares the length of the speech with
the engine's own estimate, and lists the pieces the voice treats as words but
that hold no letter or digit. Such a piece is a mark the voice may be saying
by name ("semicolon"): the sweep of scripts/dev/voice_marks.py tells which
marks a voice names, sentence by sentence; this runs the real corpus past it.

Layer three, the speech-recognition round trip (synthesise, transcribe, compare
the words), needs a recogniser and is not built; the notes of this project say
what it would catch and what it cannot (it hides misread kanji and polyphones).

Usage (with the Python that has the speech bindings, /usr/bin/python3 on a Mac):

  voice_checks.py VOICE [--corpus DIR] [--limit N]
      VOICE is a voice identifier, for example com.apple.voice.compact.es-ES.Monica.
      Exit status 1 when a voice says nothing for a text; the mark findings are
      printed and do not fail the run (a money sign is said on purpose).
"""
import argparse
import glob
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)

import voice_marks  # noqa: E402
from voice_companion import cues  # noqa: E402
from voice_companion import languages  # noqa: E402
from voice_companion import prepare  # noqa: E402
from voice_companion import state  # noqa: E402

PAUSES = re.compile(r"\s*\[\[slnc \d+\]\]\s*")
# The speech an estimate this far off is worth a look, not a failure: every estimate
# is an average over voices.
BAND = (0.5, 2.0)
RATE = 204


def texts(folder, limit=None):
    for path in sorted(glob.glob(os.path.join(folder, "*.md")))[:limit]:
        with open(path, encoding="utf-8") as handle:
            yield os.path.basename(path), handle.read()


def main(argv=None):
    parser = argparse.ArgumentParser(description="What a voice is given, without sound.")
    parser.add_argument("voice", help="identifier of a voice, e.g. com.apple.voice.compact.es-ES.Monica")
    parser.add_argument("--corpus", default=os.path.join(ROOT, "tests", "corpus"))
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args(argv)
    voice_marks.bindings()
    config = dict(state.DEFAULT_CONFIG)

    def through(text):
        language = languages.detect(text)
        return prepare.prepare(text, language, language, config)

    failures, findings = 0, []
    for name, text in texts(args.corpus, args.limit):
        language = languages.detect(text)
        given = PAUSES.sub(" ", through(text))
        try:
            seconds, pieces = voice_marks.spoken(args.voice, given)
        except Exception as error:  # a binding that fails is a finding too
            print("FAIL  %-28s the voice failed: %r" % (name, error))
            failures += 1
            continue
        estimate = cues.speaking_seconds(given, RATE, language)
        ratio = seconds / estimate if estimate else 0.0
        empty = seconds <= 0.05
        if empty:
            failures += 1
        band = "" if BAND[0] <= ratio <= BAND[1] else "  <- outside %.1f to %.1f" % BAND
        print("%s  %-28s %5.1fs  estimate %5.1fs  ratio %.2f%s"
              % ("FAIL" if empty else "ok  ", name, seconds, estimate, ratio, band))
        for piece in pieces:
            if voice_marks.bare(piece):
                findings.append((name, piece))
    if findings:
        print("\nPieces the voice marks as words but that hold no letter or digit (a mark it may say by name):")
        for name, piece in findings:
            print("  %-28s %r" % (name, piece))
    print("\n%d texts, %d said nothing, %d mark findings" % (
        sum(1 for _ in texts(args.corpus, args.limit)), failures, len(findings)))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
