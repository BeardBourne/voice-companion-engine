# Speech engines

Voice Companion speaks with the voices macOS provides. On macOS those need
nothing installed, so they are the default. An engine is an optional second
way to make speech: a model that runs on your machine. On Linux there is no
`say` command, so an engine is the voice: `auto` picks the first installed one
in the order **Piper**, **Kokoro**, **eSpeak NG**.

Three engines are included:

- **Piper**, an open neural voice. Small and fast: on a modest laptop it makes
  speech faster than it plays.
- **Kokoro**, an open neural voice. The same voices as on macOS; the heaviest
  of the three, and on a slow CPU it can fall behind the reading.
- **eSpeak NG**, a small robotic voice. No model and no download; it uses the
  `espeak-ng` program the system installs.

## Using an engine

```text
vc setup piper                  install it (downloads about 309 MB, takes about 0.6 GB,
                                3 voices); again later, add the voices a newer copy
                                offers, and nothing else
vc setup kokoro                 install it (downloads about 510 MB, takes about 1 GB)
vc setup espeak                 use the espeak-ng program already installed
vc voice piper                  list its voices
vc voice piper:en_GB-cori-medium  choose one
vc config voice.es piper:NAME   or one for a single language
vc voice auto                   the best installed engine again (the Mac's voices on macOS)
vc setup piper --remove         remove it: its files, its server, and the settings
                                that name its voices go back to auto
```

`vc setup NAME --remove` ends a reading in one of the engine's voices, as a skip
ends it, stops that engine's server and no other, deletes its folder (its Python
runtime, packages, model and voices) with its log and what a failed setup left in
`engines/downloads`, and sets back to auto every setting that names one of its
voices: `voice`, `voice.LANG` and `others_voice`. It deletes through a link only
the engine's own folder, moved to another disk: one that holds the engine's record
or the Python runtime setup unpacks. Any other link, and `downloads`, `NAME.before`
or the log when it is a link, is taken away alone; what it leads to stays, and its
path is said. It says what it deleted and how much disk that freed, and exits with 1 and a sentence when something could not be
deleted. Setting the engine up again works as the first time.

An engine voice is written `engine:name`. It is used for its own language
only; texts in other languages keep the voice they had. If the engine
fails, the text is read by another voice instead, and `vc` shows the reason.

## On Linux

- **Sound output.** The engine server plays through PortAudio when it is
  installed and has a sound output. Otherwise it streams raw PCM to `paplay`
  (PulseAudio) or `pw-play` (PipeWire), whichever is on the machine, and that
  needs the sound server running. A desktop has both; a server or a container
  usually has neither, and then nothing can be heard. Setup plays a moment of
  silence the same two ways before it downloads anything, and says what is
  missing (on Ubuntu or Debian, `sudo apt install pulseaudio-utils` gives
  `paplay`); `vc doctor` asks again. When a reading cannot start for this reason,
  the engine's log (`~/.voice-companion/engines/NAME.log`) says "no sound output".
- **eSpeak NG** needs the program: `sudo apt install espeak-ng` on Debian and
  Ubuntu, `sudo dnf install espeak-ng` on Fedora. `vc setup espeak` finds it.
- **Piper and Kokoro** bring their own CPython 3.12 runtime, their packages
  and their models; nothing outside `~/.voice-companion` changes. What a setup
  downloads waits in `engines/downloads`, with pip's cache, until it has worked;
  when it fails, it stays there so that the next try does not fetch it again.
  They need x86_64 or arm64 and glibc 2.28 or newer.
- **Media keys.** A small MPRIS player (`org.mpris.MediaPlayer2.voicecompanion`)
  follows the session the keys act on, by the same rule as on the Mac: the
  session whose reading sounds; with nothing sounding, one whose reading is
  paused; else the session pinned with `vc keys --session NAME`; else the one
  that read last. A pin whose session has had no controller for about ten
  seconds is dropped. The desktop's media keys and its Now Playing menu talk to
  it. PlayPause pauses or resumes (a quick double press interrupts), Next and
  Previous step sentence by sentence, and a double press steps a paragraph. The
  title comes from the setting `now-playing-title`.
- **Microphone hold.** A program recording on the microphone holds speech back,
  asked of PulseAudio or PipeWire through `pactl`, the same rule as on macOS.
  A program that records what plays, the monitor of a sink (a screen recorder
  that takes the system's sound), does not: while something records, the look
  also asks `pactl list short sources`, and a recording from a source whose
  name ends in `.monitor` holds nothing.
- **Selected text.** The Quick Action is macOS-only; on Linux bind a shortcut to
  `vc say --selection --now` for the primary selection (`wl-clipboard` on
  Wayland, `xclip` on X11).

## How it works

A model takes seconds to load, far too long to do for every sentence. So an
engine has two halves.

- **The server** loads the model once, keeps it in memory and plays the sound.
  It starts with the first sentence that needs it and leaves after 15 idle
  minutes.
- **The client** is a small program the playback controller starts for each
  sentence, exactly as it starts `say` for a Mac voice. It hands the sentence
  to the server and waits until the sound has finished.

Stopping the client stops the sound at once, so pause, resume and interrupt
work the same for every voice. With each sentence the controller also passes
the one that follows; the server prepares it while the current one plays, and
sentences follow each other without a gap.

A server lives for a while and keeps the code it started with, and a plugin
that carries its own copy of the engine can start one too. So a server says its
protocol number when it is pinged, and a copy that finds one of another number
asks it to retire and starts its own; see [architecture.md](architecture.md).

Client and server talk over a Unix socket that only you can open. Text and
sound stay in memory. Nothing is written to disk and nothing leaves your Mac.

The renderer marks short pauses around inline code. They help the Mac voices,
which read flatly without them. A neural voice phrases a sentence by itself
and sounds chopped when it is cut there, so the server never cuts at a pause
under 400 milliseconds: where no comma, stop or colon stands next to it, a
comma takes its place and the voice breaks at the comma of its own accord
(about a fifth of a second; where it already pauses, the silence is not
lengthened). The placeholder's pause, the only audible mark of what was left
out, is kept this way too. The real breaks, 400 milliseconds and up, stay
inserted silence.

Three more things the server does for a neural voice:

- **A dash gets a pause.** The renderer already makes a comma of a dash with
  spaces around it ([rulebook.md](rulebook.md)), so this is for an em dash with
  none between two words. The model leaves next to no gap at it, where the Mac's
  voices leave a quarter of a second. The server ends the phrase there and adds
  a short silence. A dash between two figures (3 – 5, a range), which the
  renderer leaves as it is, stays inside its phrase.
- **A long sentence is made part by part.** Past a length of its own it is cut
  where a clause ends, so the first words are heard sooner and a newer request
  never waits long for an old one: at a comma, a semicolon or a colon with a
  space after it (12,500 stays whole), and at a full-width one (、，；：), which
  Japanese and Chinese write with none. A Japanese, Chinese or Korean character
  counts three, about the time it takes to say, and each part is said as it was
  written. The length is each engine's own (`phrase_chars`): 400 for Piper and
  eSpeak NG, which make speech faster than they play, and 220 for Kokoro, the
  heaviest, where the sentence is cut sooner so the first words are heard. A
  part under 40 characters rides with its neighbour rather than costing a
  synthesis of its own.
- **A cue is quieter.** A request may carry a volume from 0 to 1, and the
  server scales the samples by it when it plays them. The sound it keeps for a
  sentence is not changed, so the same sentence serves a cue and a loud reading.
  The speed of a cue comes with the request like any other. Nothing is
  prepared across the edge of a cue, since the next sentence would be made at
  the wrong speed. See [architecture.md](architecture.md).

The parts of a sentence are made in the order they are heard. When a request
is stopped, what was not yet started for it is not made at all.

## What `vc setup kokoro` installs

Everything goes into `~/.voice-companion/engines/kokoro`. The table below
lists the 4 parts, about 500 MB of downloads and 1 GB on disk.

| Part | From | Pinned by |
|---|---|---|
| CPython 3.12, self-contained | python-build-standalone on GitHub | SHA-256 |
| 77 Python packages, prebuilt | PyPI | exact version and SHA-256 |
| English language data for spaCy | spaCy models on GitHub | SHA-256 |
| Kokoro model and 54 voices | onnx-community on Hugging Face | revision and SHA-256 per file |

Every file is checked against a SHA-256 written in this repository before it
is used; pip runs with `--require-hashes` and ignores your own pip settings.
`scripts/dev/lock_engine_packages.py` writes the package hashes after a
version changes.

The engine brings its own Python because its packages need version 3.10 or
newer and macOS ships 3.9. The engine counts as installed only after its
first test produced sound and opened the sound output. Installing again with
`--force` sets the working engine aside and brings it back if the new install
fails.

It needs a Mac with Apple silicon and macOS 14 or newer, or Linux on x86_64
or arm64 with glibc 2.28 or newer: the speech runtime has no prebuilt package
for Intel Macs. The package list is locked for each platform
(`kokoro-requirements.txt` for macOS, `kokoro-requirements-linux.txt` for
Linux); `scripts/dev/lock_engine_packages.py --platform linux` writes the
Linux one.

## Licenses of what is installed

Voice Companion is MIT-licensed and contains none of the following. It ships
neither Kokoro nor Piper: setup downloads them to your machine at your request,
and you use them under their own licenses. `vc setup kokoro` and `vc setup piper`
say what they download, from where and under which license before they download
anything, and the Mac app's question to install one says the same; the facts are
kept in one place, `ENGINE_TERMS` and `PIPER_VOICE_TERMS` in
`voice_companion/engines/__init__.py`, and `vc voice --json` gives them as each
engine's `downloads`. Each was read at its source on 2026-12-15 and 2026-12-16:
the model cards on Hugging Face, the packages' metadata on PyPI, the projects on
GitHub.

- Kokoro-82M, the model: Apache-2.0, by hexgrad. The ONNX files setup downloads
  are onnx-community's, Apache-2.0 as well.
- misaki, the pronunciation library: Apache-2.0.
- phonemizer-fork, the wrapper around espeak-ng that misaki uses for words it
  does not know and for languages other than English: GPL-3.0-or-later.
- espeakng-loader, which brings espeak-ng (GPL-3.0-or-later) into Kokoro's
  environment: its PyPI page names no license, so setup says "see its page"
  (https://pypi.org/project/espeakng-loader/).
- ONNX Runtime, spaCy, spaCy's English data (from GitHub) and sounddevice: MIT.
  NumPy: BSD-3-Clause, with parts under 0BSD, MIT, Zlib and CC0-1.0.
- The other packages these need: each under the license on its PyPI page.
- python-build-standalone, the Python runtime both engines run on: Python and
  the libraries it bundles are under several licenses, which its documentation
  lists, so setup says "see its page"
  (https://github.com/astral-sh/python-build-standalone).
- Piper, the program (the `piper-tts` package): GPL-3.0-or-later. It
  embeds espeak-ng.
- The Piper voices, from Piper's voice repository on Hugging Face: Alba, made
  from the [Alba corpus](https://datashare.ed.ac.uk/handle/10283/3270) of the
  University of Edinburgh, CC BY 4.0; Cori, made from the
  [Hi-Fi TTS](https://www.openslr.org/109/) recordings of Cori Samuel,
  CC BY 4.0; Davefx, made from the Open Home Foundation's
  [voice datasets](https://github.com/OHF-Voice/voice-datasets), CC0.

If you pass Voice Companion on together with Piper or espeak-ng, the
GPL's terms cover that combination.

Recordings made with Kokoro's voices may be published. That is why a demo
of Voice Companion uses one: Apple's license does not allow publishing
recordings of the voices that come with macOS.

## Languages

Piper offers three voices in this copy: Alba (a Scottish speaker, the voice
an English text gets) and Cori (an English one), a pair of British voices that
differ a little, for the main session and the other sessions, and
Davefx (es-ES, a man's voice), the voice a Spanish text gets. Each
has its own license, named in its MODEL_CARD: Alba's recordings are the Alba
speech corpus of the University of Edinburgh, and Cori's are those of Cori
Samuel, a LibriVox reader, in NVIDIA's Hi-Fi TTS dataset, both CC BY 4.0;
Davefx is CC0. Two voices of earlier copies are offered no more. Lessac
(American English): its recordings, Lessac Technologies' data for the Blizzard
Challenge 2013, are licensed for research only. Claude (Mexican Spanish): its
model card names no dataset and no speaker, so the rights in its recordings
cannot be traced to their source. Where the files of either are still on the
machine and a setting names it, it reads on, at the level measured for it;
setting Piper up again neither downloads it nor takes it away. Piper's
own catalogue has many more voices. One is added to `piper-files.json`, the
voice table and the gains of `piper_engine.py`, measured with
`scripts/dev/piper_level.py`; an engine installed before then gets it with
`vc setup piper`, which downloads that voice alone. eSpeak NG reads every language in `ESPEAK_VOICES`, in its own robotic
voice; it is the fallback when no neural engine is installed.

Kokoro reads English (American and British), Spanish, French, Italian,
Brazilian Portuguese and Hindi here. Its Japanese and Chinese voices need
large pronunciation dictionaries that setup does not bring yet; those
languages keep your Mac's voices.

## Adding an engine

An engine is three things, all in `voice_companion/engines/`:

1. A table of voices and their languages in `__init__.py`.
2. A backend class with `load()` and `synthesize(text, voice, speed, language)`
   that returns mono 32-bit float sound, like `kokoro.py` or
   `piper_engine.py`. (The module is not named after the third-party package
   it imports: the server runs from this folder, and a module called `piper.py`
   would shadow the `piper` package.) The server, the client, the cache and
   the playback are shared.
3. An install recipe in `install.py` with every download pinned.

The tests use a silent stand-in engine, so the server, the client and the
controller are covered without a model.
