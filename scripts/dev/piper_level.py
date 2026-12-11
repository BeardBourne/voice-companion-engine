#!/usr/bin/env python3
"""How loud Piper voices are as the engine plays them, to choose a voice's gain. This makes no sound.

The engine turns Piper's own normalization off and plays each voice at one gain of its
own (VOICE_GAIN_DB in voice_companion/engines/piper_engine.py), so that a reading keeps
one level. This measures what that gain starts from: each voice reads the same dozen
sentences, made like an agent's replies, with no normalization and no gain, and the
script prints the level of the 20 ms frames that carry speech (those above -50 dBFS),
the peak, and the level that 99.9 % of the samples stay under. A new voice gets the gain
that brings its speech near the voices it is heard beside, as long as its peak stays
under full scale.

Usage, with the Python of the installed engine, which has Piper:

    ~/.voice-companion/engines/piper/venv/bin/python -I scripts/dev/piper_level.py \\
        ~/.voice-companion/engines/piper/voices en_US-lessac-medium en_GB-alba-medium

Measured on 2026-12-11: Lessac -19.8 dBFS (peak -2.8), Alba -25.1 (peak -5.5),
Cori -22.8 (peak -4.8).
"""
import math
import os
import sys

SENTENCES = [
    "The fix is in the session module.",
    "It took 350 milliseconds, down from 1.2 seconds.",
    "All tests pass.",
    "Question: push it now?",
    "I read the controller and the client, and the voice is chosen for each reading.",
    "Voice companion engine replied: the stream bug is fixed.",
    "Approval needed: run the tests.",
    "Two options: ship it now, or wait for the review.",
    "Nothing is committed yet.",
    "The engine keeps every voice it has loaded, so switching between two voices costs one load the first time.",
    "Done.",
    "Working for about three minutes. Last step: running the tests.",
]
RATE = 22050
FRAME = RATE // 50  # 20 ms
SPEECH_FLOOR_DB = -50.0
LENGTH_SCALE = 0.98  # the speed of the default rate, 204 words a minute


def level(voices_dir, voice):
    """(speech level, peak, 99.9th percentile), in dBFS, of a voice reading SENTENCES."""
    import numpy
    from piper import PiperVoice, SynthesisConfig
    model = PiperVoice.load(os.path.join(voices_dir, voice + ".onnx"),
                            config_path=os.path.join(voices_dir, voice + ".onnx.json"))
    config = SynthesisConfig(length_scale=LENGTH_SCALE, normalize_audio=False)
    sound = numpy.concatenate([chunk.audio_float_array for text in SENTENCES
                               for chunk in model.synthesize(text, syn_config=config)])
    frames = sound[: len(sound) // FRAME * FRAME].reshape(-1, FRAME).astype(numpy.float64)
    rms = numpy.sqrt(numpy.mean(frames ** 2, axis=1))
    speech = rms[rms > 10 ** (SPEECH_FLOOR_DB / 20)]
    return (20 * math.log10(float(numpy.sqrt(numpy.mean(speech ** 2)))),
            20 * math.log10(float(numpy.max(numpy.abs(sound)))),
            20 * math.log10(float(numpy.percentile(numpy.abs(sound), 99.9))))


def main(argv):
    if len(argv) < 2:
        print(__doc__.strip())
        return 2
    try:
        import piper  # noqa: F401
    except ImportError:
        print("This needs the Python of the installed engine, which has Piper; see the usage above.")
        return 1
    voices_dir = argv[0]
    for voice in argv[1:]:
        speech, peak, high = level(voices_dir, voice)
        print("%-24s speech %6.1f dBFS   peak %6.1f dBFS   99.9%% %6.1f dBFS" % (voice, speech, peak, high))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
