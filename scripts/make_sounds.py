#!/usr/bin/env python3
"""Make the three short sounds of the engine: arrived, end and nothing.

Each sound has one meaning (see docs/architecture.md, "One voice at a time"):

  arrived  something came for the listener, and waits because another reading has the voice
  end      a reading that a reader front end handed over reached its end by itself
  nothing  Play was pressed, and there is nothing to read

They are plain sine tones with a short fade in and a decay, soft and under half a second, made
with nothing but the standard library. The files are part of the package, in
voice_companion/sounds, so that every copy of the engine has them and no machine needs a sound
of its own. The same notes always give the same files.

  scripts/make_sounds.py              write the three files into voice_companion/sounds
  scripts/make_sounds.py --out DIR    write them into another folder
"""
import argparse
import math
import os
import struct
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FOLDER = os.path.join(ROOT, "voice_companion", "sounds")
RATE = 22050  # samples a second: the notes are far below what this can hold
FULL = 32767  # the loudest a sample can be
ATTACK = 0.006  # seconds a note takes to come in, so that it does not click
RELEASE = 0.03  # seconds a note takes to go out at its end

# What each sound is made of: notes of (pitch in Hz, seconds, how loud of full, how fast it dies away, in
# seconds), each followed by a silence in seconds. A higher note is heard louder than a lower one of the
# same level, so the low ones are given a little more.
SOUNDS = {
    # Two notes that rise: something came.
    "arrived": (((659.26, 0.11, 0.20, 0.10), 0.0), ((880.00, 0.22, 0.20, 0.09), 0.0)),
    # Two notes that fall, the second one long: this is the end.
    "end": (((783.99, 0.13, 0.20, 0.11), 0.0), ((523.25, 0.34, 0.22, 0.13), 0.0)),
    # The same low note twice, short: nothing there.
    "nothing": (((329.63, 0.08, 0.26, 0.07), 0.05), ((329.63, 0.10, 0.26, 0.07), 0.0)),
}


def note(pitch, seconds, level, decay):
    """One note as samples: a sine that comes in quickly, dies away, and is silent at its end."""
    count = int(round(seconds * RATE))
    found = []
    for number in range(count):
        at = number / RATE
        fade = min(1.0, at / ATTACK) * min(1.0, (seconds - at) / RELEASE)
        shape = 0.5 - 0.5 * math.cos(math.pi * max(0.0, fade))  # a rounded edge at both ends
        found.append(int(round(FULL * level * shape * math.exp(-at / decay) * math.sin(2 * math.pi * pitch * at))))
    return found


def samples(name):
    """The samples of one sound, as whole numbers from -FULL to FULL."""
    found = []
    for (pitch, seconds, level, decay), silence in SOUNDS[name]:
        found += note(pitch, seconds, level, decay)
        found += [0] * int(round(silence * RATE))
    return found


def write(folder=FOLDER):
    """Write the three sounds into `folder` as WAV files, one channel, 16 bits. Return the paths."""
    os.makedirs(folder, exist_ok=True)
    paths = []
    for name in sorted(SOUNDS):
        found = samples(name)
        path = os.path.join(folder, name + ".wav")
        with wave.open(path, "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(RATE)
            handle.writeframes(struct.pack("<%dh" % len(found), *found))
        paths.append(path)
    return paths


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=FOLDER, help="the folder to write into")
    args = parser.parse_args()
    for path in write(args.out):
        with wave.open(path, "rb") as handle:
            print("%s  %.2f s" % (path, handle.getnframes() / float(handle.getframerate())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
