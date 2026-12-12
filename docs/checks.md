# Checks without a listener

The owner's listening is the quality signal this project runs on, but most of
what can go wrong can be caught first, without an ear and without sound. Three
layers do it, cheapest first.

## 1. The invariants (every push, no voice)

`tests/test_invariants.py` holds the promises that no rule may break:

- a warning sign is always said (the pack's word for it);
- a minus before a figure is always said (minus, menos, マイナス, 负);
- no mark the rulebook forbids reaches a voice: no semicolon, no stray
  `[[`, no backtick, no `**`, no colon between words;
- no determiner stands beside a placeholder ("the this", "el archivo esto").

They run over hand-made cases and over every text in `tests/corpus`. The first
run of the minus invariant found that English prose said "-6.4 percent" and let
the voice decide the sign; the renderer says "minus" now.

## 2. The voice checks (by hand, no sound)

`scripts/dev/voice_checks.py VOICE` sends each corpus text through the rules,
then asks the voice for its speech as data — no audio is played, no output
device opened — and checks that the voice says something, that the length is
near the engine's own estimate, and lists pieces the voice treats as words
without a letter or digit (a mark it may be saying by name). The sweep of
`scripts/dev/voice_marks.py` tells which marks a given voice names; this runs
the real corpus past the same question.

## 3. The speech-recognition round trip (not built)

Synthesise, transcribe with a local recogniser, compare the words: the method
of Seed-TTS-eval and of this project's research notes. It needs a recogniser
(the notes name Whisper and Paraformer), and it has a known blind spot: a
recogniser writes back the intended characters, so a misread kanji or a wrong
polyphone can pass it. Build it when the pause and chunk work needs measuring;
until then the two layers above and the owner's ear carry the quality.
