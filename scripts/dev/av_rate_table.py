#!/usr/bin/env python3
"""The table speak.SLOWER_AT is made from: how much longer a voice takes at each AVSpeechUtterance rate.

Each voice is asked for its speech as data, at each rate, with no sound played and no output device
opened; the length of the speech at a rate, over its length at 0.53 (the rate of 204 words a minute),
is how many times slower that rate is. Run it after a macOS update, or with a voice that sounds off,
and copy the figures into SLOWER_AT when they moved.

Usage (with the Python that has the speech bindings, ~/.voice-companion/venv/bin/python3 on a Mac):

  av_rate_table.py [VOICE ...]
      Each VOICE is an identifier, for example com.apple.voice.enhanced.es-ES.Monica; with none, the
      installed Siri voices of English and Spanish.
"""
import sys
import time

import AVFoundation
from Foundation import NSDate, NSRunLoop

RATES = (0.0, 0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.53)
TEXTS = {
    "en": "The reading goes on after the table, and the highlight shows which sentence is being said. "
          "Two quick presses move by a paragraph, and the speed is the voice's own.",
    "es": "Me parece bien, y es viable. He mirado el código antes de opinar, y lo haría en tres partes, "
          "en este orden, porque cada una se apoya en la anterior.",
}


def seconds(voice, text, rate):
    """How long the voice takes to say `text` at `rate`, rendered silently."""
    synthesizer = AVFoundation.AVSpeechSynthesizer.alloc().init()
    utterance = AVFoundation.AVSpeechUtterance.speechUtteranceWithString_(text)
    utterance.setVoice_(voice)
    utterance.setRate_(rate)
    heard = {"frames": 0, "rate": 0, "done": False}

    def got(buffer):
        if buffer.frameLength() == 0:
            heard["done"] = True
            return
        heard["frames"] += buffer.frameLength()
        heard["rate"] = buffer.format().sampleRate()

    synthesizer.writeUtterance_toBufferCallback_(utterance, got)
    end = time.time() + 60
    while not heard["done"] and time.time() < end:
        NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.05))
    return heard["frames"] / heard["rate"] if heard["rate"] else None


def main(identifiers):
    if not identifiers:
        identifiers = [str(v.identifier()) for v in AVFoundation.AVSpeechSynthesisVoice.speechVoices()
                       if "siri" in str(v.identifier()).lower() and str(v.language())[:2] in TEXTS]
    for identifier in identifiers:
        voice = AVFoundation.AVSpeechSynthesisVoice.voiceWithIdentifier_(identifier)
        if voice is None:
            print("%s: not installed" % identifier)
            continue
        text = TEXTS.get(str(voice.language())[:2], TEXTS["en"])
        lengths = {rate: seconds(voice, text, rate) for rate in RATES}
        if not lengths[0.53]:
            print("%s: said nothing" % identifier)
            continue
        print(identifier)
        print("  " + ", ".join("(%s, %.2f)" % (rate, lengths[rate] / lengths[0.53]) for rate in RATES))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
