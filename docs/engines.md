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
vc setup piper                  install it with one voice, Alba (downloads about 183 MB,
                                takes about 0.5 GB)
vc setup kokoro                 install it with one voice, Emma (downloads about 481 MB,
                                takes about 1 GB)
vc setup espeak                 use the espeak-ng program already installed
vc voice catalogue piper en     the voices you can add: size, page, terms, which are here
vc voice add piper:en_GB-cori-medium   download that voice alone (its engine first
                                where it is not installed)
vc voice piper                  list your voices of it
vc voice piper:en_GB-cori-medium  choose one
vc config voice.es piper:NAME   or one for a single language
vc voice auto                   the best installed engine again (the Mac's voices on macOS)
vc voice remove piper:en_GB-cori-medium   delete one voice; the engine stays
vc setup piper --remove         remove it: its files, its server, and the settings
                                that name its voices go back to auto
```

`vc setup NAME --remove` ends a reading in one of the engine's voices, as a skip
ends it, stops that engine's server and no other, deletes its folder (its Python
runtime, packages, model and voices) with its log and what a failed setup left in
`engines/downloads`, and sets back to auto every setting that names one of its
voices: `voice`, `voice.LANG` and `others_voice.LANG`. It deletes through a link only
the engine's own folder, moved to another disk: one that holds the engine's record
or the Python runtime setup unpacks. Any other link, and `downloads`, `NAME.before`
or the log when it is a link, is taken away alone; what it leads to stays, and its
path is said. It says what it deleted and how much disk that freed, and exits with 1 and a sentence when something could not be
deleted. Setting the engine up again works as the first time.

## One voice at a time

Voice Companion ships no engine and no voice. A setup downloads the engine and one
voice: the one you picked with `vc voice add ID`, or else Piper's Alba or Kokoro's
Emma. Every other voice of both engines can be added, one at a time; hear them first
on [Piper's samples page](https://rhasspy.github.io/piper-samples/) and
[Kokoro's demo](https://huggingface.co/spaces/hexgrad/Kokoro-TTS).

- `vc voice catalogue [ENGINE] [LANGUAGE] [--json]` lists what can be added: each
  voice's id, name, language, quality and size, its page (where its terms are), the
  words of its licence where they are known, and whether it is here; and each engine's
  sample page, and what setting it up takes before its first voice. Piper's list is
  its catalogue, `voices.json` in its voice repository on Hugging Face, fetched when it
  is asked for, at most once an hour, and kept in `engines/piper-voices.json` with the
  time it was fetched and the revision it came from; when the network is away the copy
  is used, however old, and the list says how old. An entry whose name or files are not
  plain letters, digits, `_`, `.` and `-` is left out, as an engine voice's id is written
  in those alone: in December 2026 that is one voice, Portuguese `pt_PT-tugão-medium`.
  Kokoro's list is the engine's own (`KOKORO_VOICES`, the voices it can speak), pinned
  with its files.
- `vc voice add ID` downloads that one voice: for Piper the model and its settings,
  for Kokoro the voice's file. Where the engine is not installed, its setup runs
  first, with that voice, and says what it downloads, from where and under which
  licence, as `vc setup` does. Its progress lines are setup's ("      Cori, High: 45%
  of 114 MB"), and a signal to end (the app's Cancel) ends it and deletes what was
  half-downloaded. A voice this copy pins (Alba, Cori, Davefx, every Kokoro voice)
  comes from its pinned revision and is checked by SHA-256; any other Piper voice comes
  from the revision the catalogue came from and is checked by its size and MD5, as the
  catalogue gives them.
- `vc voice remove ID` deletes one voice's files and sets back to auto every setting
  that named it. Removing an engine's last voice leaves the engine in place: `vc setup
  NAME --remove` removes the engine.

`vc voice`, `vc voice --json` and the voice menus list, of an engine, only the voices
you have: for Piper, the voices whose files are in its folder; for Kokoro, whose voice
files are small, the voices in its record (the `voices` of its `installed.json`, which
setup writes with the voice it brought, and `vc voice add` and `remove` keep) and any a
setting names. An engine installed before voices were added one at a time loses nothing
it uses: Piper's voices are the files it has, and a Kokoro without the record keeps
listing the voices a setting names and each language's default, which `auto` reads
with; the record is written from them the first time a voice is added or removed.
`auto` reads a language with the engine's default voice for it where you have that
voice, else with your first voice of the language. Setting an engine up again keeps the
voices you have.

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
lists the 4 parts, about 480 MB of downloads and 1 GB on disk.

| Part | From | Pinned by |
|---|---|---|
| CPython 3.12, self-contained | python-build-standalone on GitHub | SHA-256 |
| 77 Python packages, prebuilt | PyPI | exact version and SHA-256 |
| English language data for spaCy | spaCy models on GitHub | SHA-256 |
| Kokoro model and one voice (Emma, or the one picked) | onnx-community on Hugging Face | revision and SHA-256 per file |

Every file is checked against a SHA-256 written in this repository before it
is used; pip runs with `--require-hashes` and ignores your own pip settings.
`scripts/dev/lock_engine_packages.py` writes the package hashes after a
version changes.

The engine brings its own Python because its packages need version 3.10 or
newer and macOS ships 3.9. The engine counts as installed only after its
first test produced sound and opened the sound output. Installing again with
`--force` sets the working engine aside and brings it back if the new install
fails.

It needs a Mac with Apple silicon and macOS 14 or newer, Linux on x86_64 or
arm64 with glibc 2.28 or newer, or 64-bit x86 Windows 10 or newer: the speech
runtime has no prebuilt package for Intel Macs or arm64 Windows. The package
list is locked for each platform (`kokoro-requirements.txt` for macOS,
`kokoro-requirements-linux.txt` for Linux, `kokoro-requirements-windows.txt`
for Windows); `scripts/dev/lock_engine_packages.py --platform linux` or
`--platform windows` writes the Linux or Windows one. On 64-bit Windows the
downloads are about 437 MB in all: the Python 3.12 runtime about 22 MB, the
76 locked win_amd64 wheels about 89 MB, and the model with its English voice
Emma about 326 MB. They take about 1 GB on disk when unpacked. The model and
packages' licenses are the same as above; `vc setup kokoro` names them before
downloading anything.

## Licenses of what is installed

Voice Companion is MIT-licensed and contains none of the following. It ships
no engine and no voice: setup and `vc voice add` download them to your machine at
your request, and you use them under their own licenses. `vc setup kokoro`,
`vc setup piper` and `vc voice add` say what they download, from where and under
which license before they download anything, and the Mac app says the same; the
facts are kept in one place, `ENGINE_TERMS` and `PIPER_VOICE_TERMS` in
`voice_companion/engines/__init__.py`, and `vc voice --json` and `vc voice catalogue
--json` give them as each engine's `downloads` and each voice's `license`, `terms`
and `page`. Each was read at its source on 2026-12-15 and 2026-12-16: the model
cards on Hugging Face, the packages' metadata on PyPI, the projects on GitHub.

Each Piper voice has terms of its own, in the MODEL_CARD beside its files in Piper's
voice repository: that is its page, which `vc voice catalogue` names and the app's
Licence button opens. The ones read at their source are below. For every other voice
the line says "see its page", with the address, and its terms count as not known. A
voice whose terms are restricted or not known is downloaded only after you said yes
to them, once: `vc voice add` asks at a terminal and wants `--yes` where no one can be
asked, and the app asks in a dialog; both name the page.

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
  University of Edinburgh, CC BY 4.0; Cori (medium), made from the
  [Hi-Fi TTS](https://www.openslr.org/109/) recordings of Cori Samuel,
  CC BY 4.0; Davefx, made from the Open Home Foundation's
  [voice datasets](https://github.com/OHF-Voice/voice-datasets), CC0. Lessac, in
  each quality, made from Lessac Technologies' recordings for the Blizzard
  Challenge 2013: for research use only (Blizzard 2013 licence). Claude (es-MX):
  its model card names no dataset and no speaker, so its origin and terms are
  unclear: read its page. Every other voice: see its page.
- Kokoro's voices are part of the Kokoro-82M model: Apache-2.0.

If you pass Voice Companion on together with Piper or espeak-ng, the
GPL's terms cover that combination.

Recordings made with Kokoro's voices may be published. That is why a demo
of Voice Companion uses one: Apple's license does not allow publishing
recordings of the voices that come with macOS.

## Languages

Piper's catalogue has about 190 voices in some 60 languages, every one of which
can be added. This copy pins three of them: Alba (a Scottish speaker, the voice a
setup brings and an English text gets) and Cori (an English one), a pair of British
voices that differ a little, for the main session and the other sessions, and Davefx
(es-ES, a man's voice), the voice a Spanish text gets where you added it. Each has its
own license, named in its MODEL_CARD: Alba's recordings are the Alba speech corpus of
the University of Edinburgh, and Cori's are those of Cori Samuel, a LibriVox reader, in
NVIDIA's Hi-Fi TTS dataset, both CC BY 4.0; Davefx is CC0. Lessac (American English):
its recordings, Lessac Technologies' data for the Blizzard Challenge 2013, are licensed
for research only. Claude (Mexican Spanish): its model card names no dataset and no
speaker, so the rights in its recordings cannot be traced to their source. Both can be
added, after you said yes to their terms. The voices of the catalogue come in four
qualities: medium and high speak at 22050 Hz, the rate the server plays; a low or
extra-low voice speaks at 16000 Hz, and its sound is brought to 22050 Hz. The five
voices above play at the level measured for each with `scripts/dev/piper_level.py`
(the gains of `piper_engine.py`); any other plays at the level it is made at. eSpeak
NG reads every language in `ESPEAK_VOICES`, in its own robotic voice; it is the
fallback when no neural engine is installed.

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
