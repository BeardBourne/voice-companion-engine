#!/usr/bin/env python3
"""Preview what Voice Companion would say for a text, without playing it.

Examples:
  python3 scripts/preview.py --text "It runs `npm run dev`. The file is here."
  python3 scripts/preview.py --text "Some **Markdown**" --speak
  echo "Some **Markdown**" | python3 scripts/preview.py
"""
import argparse
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from voice_companion import defects  # noqa: E402
from voice_companion import prepare  # noqa: E402
from voice_companion import state  # noqa: E402
from voice_companion import voices  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--text", help="the text; standard input when left out")
    parser.add_argument("--speak", action="store_true", help="play the rendering with the configured voice")
    parser.add_argument("--raw", action="store_true", help="show the source too")
    args = parser.parse_args()

    text = args.text if args.text is not None else sys.stdin.read()
    if not text.strip():
        print("Empty text.")
        return 1

    config = state.load_config()
    language, voice_language = prepare.languages_of(text, config)
    spoken = prepare.prepare(text, language, voice_language, config)
    if args.raw:
        print("\nSOURCE\n" + text)
    print("\nSPOKEN\n" + defects.plain(spoken))
    print("\nWITH PAUSES\n" + spoken)
    # What a front end that wants cues would send: a label after each block a sentence introduced.
    pieces = prepare.segments(text, language, voice_language, config, hint="pause")
    if any(piece.get("cue") for piece in pieces):
        print("\nSEGMENTS (a cue is said a little quieter)")
        for piece in pieces:
            print(("  cue   " if piece.get("cue") else "  text  ") + piece["text"])
    if args.speak:
        command = voices.speech_command(config.get("voice"), state.speech_rate(config), voice_language,
                                        config.get("voices"))
        return subprocess.run(command, input=spoken.encode("utf-8")).returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
