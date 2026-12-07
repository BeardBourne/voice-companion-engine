#!/usr/bin/env python3
"""Which marks an Apple voice says by name. This makes no sound.

A voice may say the name of a mark where the text means a pause: the British Siri
voice says "semicolon" in "It only asks; it never moves it." and takes a second more
than it does for a comma. This asks a voice for its speech as buffers of audio that
are thrown away, and keeps its word marks: the pieces of the text that the voice
treats as words. No sound is played. No audio output is opened and no `say` is run.
Only the speech bindings of macOS are used, and without them this stops at once and
says so.

Usage (with the Python that has the bindings, /usr/bin/python3 on a Mac):

  voice_marks.py VOICE [--rules] TEXT [TEXT ...]
      the seconds of speech and the pieces of each text the voice treats as words.
      With --rules each text goes through the rules of this engine first, and what the
      voice is given is shown.
  voice_marks.py VOICE --sweep OUT.jsonl [--only=MARK ...]
      about seventy marks, each attached to a word, between spaces or joined to
      both neighbours, in six sentences, every one through the rules of this engine
      first: one line of JSON for each sentence in OUT.jsonl, and a table at the
      end. A sweep takes about ten minutes. Give each mark to --only with an equals
      sign, so that a mark that starts with a dash is not taken for an option.

VOICE is the identifier of a voice, for example com.apple.siri.natural.en-GB-C.

How to read a sweep. A piece without a letter or a digit that the voice marks as a
word of its own is not proof that the voice says it: for a sign it does not know, the
voice pauses for the same time (about 0.6 s) whatever the sign. So each sentence is
also timed with a comma where the mark stood. A mark is SAID when the voice marks it as
a word and the speech takes at least three quarters of a second more than with the
comma. Look at the marks side by side: a name differs from mark to mark, a pause does
not. A mark that prose says on purpose (plus, equals, a money sign) is no fault.
"""
import argparse
import json
import os
import re
import sys
import time
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# A mark follows a word with no space (attached), or has a space on both sides (spaced),
# or has none on either side (joined), in six ordinary sentences.
ATTACHED = [";", ":", ",", ".", "!", "?", "…", "...", ")", "]", "}", "\"", "'", "”", "’", "»", "%", "*", "#", "+", "°",
            "™", "©", "®", "✓", "✗", "★", "✅", "❌", "⚠️"]
SPACED = ["-", "–", "—", "--", "/", "\\", "|", "&", "+", "=", "<", ">", "~", "*", "#", "@", "^", "_", "$", "€", "£", "¥",
          "§", "¶", "•", "·", "→", "←", "↔", "⇒", "=>", "->", "≥", "≤", "≠", "≈", "×", "÷", "±", ";", ":", "(", ")", "[",
          "]", "{", "}", "“", "”", "‘", "«", "…", "...", "✓", "✗", "★", "✅", "❌", "⚠️"]
JOINED = ["-", "–", "—", "--", "/", "|", "&", "…", "..."]
FRAMES = [
    ("It only asks", "it never moves it."),
    ("Nothing is deployed yet", "you decide when to ship."),
    ("The test passes", "the build fails."),
    ("We have 5", "they have 7."),
    ("It works", "ship it."),
    ("Read the docs", "then run it."),
]
SHAPES = (("attached", ATTACHED, "{0}{1} {2}"), ("spaced", SPACED, "{0} {1} {2}"), ("joined", JOINED, "{0}{1}{2}"))
SECONDS_MORE = 0.75  # over a comma; a pause for an unknown sign is about 0.6
NO_BINDINGS = ("The speech bindings of macOS (PyObjC: AVFoundation) are not available to this Python, so there is "
               "nothing to measure with. Run this with /usr/bin/python3. Nothing was spoken: this tool never plays sound.")


def bindings():
    """The two modules of macOS this needs, or a plain message and an end."""
    try:
        import AVFoundation
        import Foundation
    except ImportError:
        sys.exit(NO_BINDINGS)
    return AVFoundation, Foundation


def spoken(voice, text, wait=40.0):
    """(seconds of speech, the pieces of `text` the voice marked as words), without playing anything.

    The speech is asked for as buffers handed to a callback, which only counts them; the synthesizer is never
    told to speak.
    """
    AVFoundation, Foundation = bindings()
    found = AVFoundation.AVSpeechSynthesisVoice.voiceWithIdentifier_(voice)
    if found is None:
        sys.exit("There is no voice %s on this Mac." % voice)
    synthesizer = AVFoundation.AVSpeechSynthesizer.alloc().init()
    utterance = AVFoundation.AVSpeechUtterance.speechUtteranceWithString_(text)
    utterance.setVoice_(found)
    utterance.setRate_(0.5)
    state = {"frames": 0, "rate": 0.0, "done": False, "marks": []}

    def got(buffer):
        length = buffer.frameLength() if hasattr(buffer, "frameLength") else 0
        if length == 0:
            state["done"] = True
            return
        state["frames"] += length
        state["rate"] = buffer.format().sampleRate()

    def marked(markers):
        for marker in markers or []:
            span = marker.textRange()
            state["marks"].append((int(span.location), int(span.length)))

    synthesizer.writeUtterance_toBufferCallback_toMarkerCallback_(utterance, got, marked)
    began = time.time()
    last = (0, began)
    while not state["done"] and time.time() - began < wait:
        Foundation.NSRunLoop.currentRunLoop().runUntilDate_(Foundation.NSDate.dateWithTimeIntervalSinceNow_(0.05))
        if state["frames"] != last[0]:
            last = (state["frames"], time.time())
        elif state["frames"] and time.time() - last[1] > 1.5:
            break
    seconds = state["frames"] / state["rate"] if state["rate"] else 0.0
    units = text.encode("utf-16-le")  # the marks count UTF-16 units
    pieces = [units[2 * start: 2 * (start + length)].decode("utf-16-le", "replace") for start, length in state["marks"]]
    return seconds, pieces


def bare(piece):
    """True for a piece with no letter and no digit in it: a mark."""
    piece = piece.strip()
    return bool(piece) and not any(unicodedata.category(char)[0] in "LN" for char in piece)


def measure(voice, rendered):
    """(seconds, the marks the voice treated as words) for a rendered text, cut at its pause markers as the
    voice gets it."""
    total, marks = 0.0, []
    for part in re.split(r"\[\[slnc \d+\]\]", rendered):
        part = part.strip()
        if part:
            seconds, pieces = spoken(voice, part)
            total += seconds
            marks += [piece.strip() for piece in pieces if bare(piece)]
    return total, marks


def rules():
    """The rules of this engine, as the front ends reach them: text in, what a voice is given out."""
    sys.path.insert(0, ROOT)
    from voice_companion import prepare, state

    config = dict(state.DEFAULT_CONFIG)
    return lambda text: prepare.prepare(text, "en", "en", config)


def sweep(voice, out_path, only=()):
    """Run each mark in each sentence through the rules, then the voice. Returns the rows."""
    through = rules()
    plain, comma = {}, {}  # seconds of each sentence without the mark, and with a comma in its place
    rows = []
    with open(out_path, "w", encoding="utf-8") as out:
        for shape, marks, pattern in SHAPES:
            for mark in marks:
                if only and mark not in only:
                    continue
                for before, after in FRAMES:
                    source = pattern.format(before, mark, after)
                    row = {"mark": mark, "kind": shape, "source": source}
                    try:
                        if (before, after) not in plain:
                            plain[(before, after)] = measure(voice, through("%s %s" % (before, after)))[0]
                            comma[(before, after)] = measure(voice, through("%s, %s" % (before, after)))[0]
                        rendered = through(source)
                        seconds, found = measure(voice, rendered)
                    except Exception as error:  # keep going, and say what failed
                        row["error"] = "%s: %s" % (type(error).__name__, error)
                    else:
                        over = seconds - comma[(before, after)]
                        row.update(rendered=rendered, bare_words=found,
                                   extra_seconds=round(seconds - plain[(before, after)], 2),
                                   over_comma=round(over, 2), spoken=bool(found) and over >= SECONDS_MORE)
                    rows.append(row)
                    out.write(json.dumps(row, ensure_ascii=False) + "\n")
                    out.flush()
    return rows


def summary(rows):
    """The marks the voice says, and every mark it listed as a word, side by side."""
    said, listed = {}, {}
    for row in rows:
        if row.get("spoken"):
            said.setdefault((row["kind"], row["mark"]), []).append(row)
        if row.get("bare_words"):
            listed.setdefault((row["kind"], row["mark"]), []).append(row)
    lines = ["sentences measured: %d | errors: %d" % (len(rows), sum(1 for row in rows if "error" in row)),
             "marks the voice says aloud (listed as a word, and %.2f s or more over a comma) in at least one sentence: %d"
             % (SECONDS_MORE, len(said))]
    for (shape, mark), hits in sorted(said.items()):
        example = max(hits, key=lambda row: row["over_comma"])
        lines.append("  %-8r %-9s in %d of %d sentences, up to +%s s  e.g. %r" % (
            mark, shape, len(hits), len(FRAMES), example["over_comma"], example["rendered"]))
    lines.append("every mark the voice listed as a word: seconds over a comma, sentence by sentence (* = listed)")
    for (shape, mark), hits in sorted(listed.items()):
        cells = {row["source"]: row for row in rows if row["mark"] == mark and row["kind"] == shape}
        lines.append("  %-8r %-9s %s" % (mark, shape, "  ".join(
            "%+.2f%s" % (row["over_comma"], "*" if row.get("bare_words") else " ")
            for row in cells.values() if "over_comma" in row)))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Which marks an Apple voice says by name. Makes no sound.")
    parser.add_argument("voice", help="identifier of a voice, e.g. com.apple.siri.natural.en-GB-C")
    parser.add_argument("texts", nargs="*", help="texts to measure")
    parser.add_argument("--rules", action="store_true", help="put each text through the rules of this engine first")
    parser.add_argument("--sweep", metavar="OUT.jsonl", help="measure about seventy marks in six sentences")
    parser.add_argument("--only", action="append", default=[], metavar="MARK",
                        help="with --sweep, only this mark (repeat it for more; write --only=MARK)")
    args = parser.parse_intermixed_args(argv)
    bindings()
    if args.sweep:
        print(summary(sweep(args.voice, args.sweep, args.only)))
        return 0
    if not args.texts:
        parser.error("give some text, or --sweep OUT.jsonl")
    through = rules() if args.rules else None
    for text in args.texts:
        given = through(text) if through else text
        seconds, pieces = spoken(args.voice, re.sub(r"\s*\[\[slnc \d+\]\]\s*", " ", given))
        print("%.2fs  %s" % (seconds, text))
        if through:
            print("        given: %s" % given)
        print("        words: %s" % pieces, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
