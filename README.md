# Voice Companion

Voice Companion reads text aloud on Windows, macOS and Linux. On macOS and
Linux, select text in any app, press a key, and hear it; on Linux the same is a
command you bind to a key. It also reads from a terminal, and it is the speech
engine that the coding-agent front ends build on.

It is free, has no time limit, and runs entirely on your machine. On Windows
the speech comes from the voices Windows already has; on macOS from the voices
macOS has, including Siri voices. Linux has no voice built in: you install one
speech engine once (Piper, Kokoro or eSpeak NG), and nothing is heard until you
do. A small set of fixed
rules turns code, tables, paths and links into something worth hearing; no model
is asked and nothing is sent anywhere. There is no account, no server and no API
key.

```text
written   The fix is in `src/auth/session.py`. It took 350ms, down from 1.2s.
spoken    The fix is in this. It took 350 milliseconds, down from 1.2 seconds.
```

## What works today

- Read selected text in any app, from the Services menu, with a key you choose;
  on Linux, `vc say --selection --now`, bound to a shortcut.
- Read text from a terminal, a clipboard or a pipe: `vc say`.
- Rules for Markdown, code, tables, paths, links, numbers and units.
- A voice of the right language for each text, found by looking at the text.
- Play, pause, stop, previous and next, from the media keys of your
  keyboard or from the command. Next, with nothing newer, says where things stand.
- Control-Option-R and Control-Option-V, which reach Voice Companion even when another app
  owns the media keys: the first is Play with its double press to stop, the second the switch.
  On Windows seven global shortcuts do the same and more, on Ctrl+Alt+Shift: R, V, Period
  and the four arrows. The media keys stay with Windows's own media controls.
- Speech that stops while a program records from your microphone.
- One voice at a time, whatever reads: a reading that comes by itself while another one
  sounds waits for its end or for your pause, and what you start yourself takes the voice.
  Three short sounds say that something waits, that a text has ended (a reader app asks
  for that one), and that there is nothing to read.
- Neural voices, Piper and Kokoro, that run on your own machine. On Linux they, or eSpeak NG,
  are the voices.
- A speak tool, `vc mcp`, that an agent calls when it is asked to, as the plugin's
  Brief mode does. The same server has an unlock tool for a front end that holds an
  agent's tools until you confirm a request, as the plugin's Confirm does.
- A bridge, `vc bridge`, for a program of your own that hands over text a batch at a time
  and wants to know which sentence is being spoken.
- Fixed lines of its own, such as "Table on screen.", that come from one word list.

If you want a coding agent's replies read aloud as they arrive, see
[voice-companion-for-agents](https://github.com/BeardBourne/voice-companion-for-agents).
It carries its own copy of this engine, and the two can share a machine.

## Install

There are two ways to get this engine. Use one of them.

- **With a coding agent's plugin.** [voice-companion-for-agents](https://github.com/BeardBourne/voice-companion-for-agents)
  carries a copy of this engine, so installing the plugin is enough and you do not
  need `install.sh`. In a session of the agent, type `/vc setup piper` (see
  "Speech engines" below). In a terminal, run the plugin's own launcher:
  `~/.claude/plugins/cache/voice-companion/voice-companion/VERSION/bin/vc setup piper`,
  where VERSION is the folder of the installed version. Once a session has started,
  the same command is `~/.voice-companion/bin/vc setup piper`.
- **On its own.** Download this repository or clone it, open a terminal in its
  folder and run:

```sh
./install.sh
```

It copies the engine to `~/.voice-companion/engine` and writes the `vc`
command at `~/.voice-companion/bin/vc`. On macOS it asks whether to add the
Quick Action. It changes no setting of your machine, adds nothing to your
`PATH` and makes no sound. To type just `vc`, add this line to your shell profile:

```sh
export PATH="$HOME/.voice-companion/bin:$PATH"
```

Run `./install.sh` again after you download a newer version. Your settings stay.

### Windows

On 64-bit Windows with Windows PowerShell 5.1, run the installer from Windows
PowerShell; no Python has to be installed first:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

It copies the engine to `%USERPROFILE%\.voice-companion\engine`, brings its own
Python 3.12 runtime into `%USERPROFILE%\.voice-companion\python`, and writes the
shared `vc` command at `%USERPROFILE%\.voice-companion\bin\vc.cmd`. It needs no
administrator rights, changes no setting and makes no sound. It adds nothing to
your `PATH`; to type just `vc` in a new terminal, run it again with `-AddToPath`
(or use the command for this terminal that it prints). Run `.\install.ps1`
again after you download a newer version. Your settings stay. Set `VC_HOME`
before running it to install under another folder.

### Requirements

- **macOS**: speech uses the `say` command and AVFoundation. Python 3.8 or
  newer; the one in the Xcode Command Line Tools is enough (install those
  with `xcode-select --install`).
- **Linux**: there is no `say`, so you need a speech engine (see below); without
  one, nothing is read. Python 3.8 or newer. Piper and Kokoro bring their own
  runtime; eSpeak NG needs the `espeak-ng` program (`sudo apt install espeak-ng`).
  You also need a way to play sound: `paplay` (PulseAudio) or `pw-play` (PipeWire)
  with its sound server running, or PortAudio with a sound output. A desktop has
  these; a server or a container usually does not. Setup tries to play a moment of
  silence before it downloads anything, and says what is missing. On Ubuntu or
  Debian, `sudo apt install pulseaudio-utils` gives `paplay`.
- **Windows**: 64-bit x86 Windows with Windows PowerShell 5.1. Windows's own
  voices read with no setup; a reading keeps one PowerShell voice process and
  makes the next sentence while the current one plays (set `VC_SPEECH_STREAM=0`
  to start one process a sentence). `install.ps1` brings Python 3.12 and
  `vc setup piper` adds Piper and `vc setup kokoro` adds Kokoro. The global shortcuts on Ctrl+Alt+Shift work; the hardware
  media keys stay with Windows's own media controls. While a program uses the
  microphone, speech stops and returns about a second after it is free, read
  from Windows's microphone privacy records. The Quick Action is not on Windows yet.
- On Linux the media keys go through MPRIS, microphone use holds speech back
  through PulseAudio or PipeWire, and selected text is read with
  `vc say --selection --now` (bind it to a shortcut; needs `wl-clipboard` on
  Wayland or `xclip` on X11).

### Siri voices and the media keys

These two need PyObjC, which macOS does not include. Run this once:

```sh
vc setup
```

It makes a private Python environment in `~/.voice-companion/venv` and
downloads PyObjC into it, about 17 MB. Nothing else on your Mac changes, and
`vc setup --remove` deletes it again. Without it Voice Companion still works,
with the other system voices.

### Speech engines (needed on Linux, optional on a Mac)

```sh
vc setup piper        # neural, fast; with one voice, Alba; downloads about 183 MB
vc setup kokoro       # neural, larger; with one voice, Emma; downloads about 481 MB
vc setup espeak       # robotic; no download; needs the espeak-ng program
```

Voice Companion ships no engine and no voice: each setup downloads the engine and
one voice, and says what it downloads, from where, under which licence and how big
it is, before it starts; the figures above are the ones it prints, and they differ by
a few MB with the machine. Piper takes about 0.5 GB of disk and Kokoro about 1 GB;
eSpeak NG takes only the few MB its package needs. Everything goes into
`~/.voice-companion`, and `vc setup <engine> --remove` removes it again, sets every
voice that was one of its back to automatic, and says how much disk that freed. A
setup that fails keeps what it had downloaded, so the next try does not fetch it again.

[Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) is an open neural voice.
It puts about 1 GB on disk in `~/.voice-companion/engines/kokoro`: a Python
runtime of its own, the speech packages, the model and one voice. English
text is then read by Emma. `vc voice add kokoro:af_heart` adds another;
`vc voice auto` goes back to the best installed engine (the Mac's voices on macOS).

Kokoro needs a Mac with Apple silicon and macOS 14 or newer, Linux on
x86_64 or arm64 with glibc 2.28 or newer, or 64-bit x86 Windows. On Windows
its setup downloads about 437 MB (runtime, 76 locked wheels, model and voice).
While it speaks it holds about
750 MB of memory, and it leaves after 15 idle minutes. It reads English,
Spanish, French, Italian, Portuguese and Hindi here.

[Piper](https://github.com/OHF-Voice/piper1-gpl) is the lighter neural voice, fast
enough to keep up with the reading on a modest machine; its setup brings Alba, a
Scottish voice. It is the first engine `auto` picks on Linux. eSpeak NG is the
smallest of all and needs only its program; it speaks every language, robotically.
[docs/engines.md](docs/engines.md) says what is installed and how it works.

### More voices, one at a time

Kokoro and Piper have many more voices: Piper's catalogue has about 190, in some 60
languages. Hear them first, on [Piper's samples page](https://rhasspy.github.io/piper-samples/)
and [Kokoro's demo](https://huggingface.co/spaces/hexgrad/Kokoro-TTS), then add the
ones you like:

```sh
vc voice catalogue piper en            # what you can add: size, page, terms, and which are here
vc voice add piper:en_GB-cori-medium   # that voice alone; its engine first where it is not installed
vc voice remove piper:en_GB-cori-medium
```

Voices are not part of Voice Companion: you download them and use them under their
own licences. Each voice's terms are on its page (for Piper, the MODEL_CARD beside its
files). A voice whose terms are not known to be open, such as Lessac (research use
only) or Claude (its origin and terms are unclear), is downloaded only after you say
yes; where no one can be asked, `--yes` says it. `vc voice remove` deletes one voice
and sets back to automatic every setting that named it; the engine stays, also with
no voice left. `vc voice` and the voice menus list only the voices you have. Piper's
list of voices is fetched from huggingface.co when it is asked for, at most once an
hour, and the copy kept of it is used when the network is away.

## Read selected text

Add the Quick Action if the installer did not (macOS only; on Linux, bind a key to
`vc say --selection --now`):

```sh
vc setup quick-action
```

That adds "Read with Voice Companion" to the Services menu of every app. Select
text, open the app's menu, then Services, then Read with Voice Companion. A new
Quick Action can take a minute, or a restart of the app, to show up.

To give it a key, open System Settings, Keyboard, Keyboard Shortcuts, Services,
then Text, and set a key for "Read with Voice Companion". Voice Companion never
sets it for you. `vc setup quick-action --remove` takes the Quick Action away.

The Quick Action runs `vc say --now`. What it reads sounds in a session of its
own, one-time: Previous and Next work in it while it is read, and it is gone from
the list when it ends.

The Mac app that reads what you select, and marks the sentence being spoken, is a
repository of its own, and it is not public yet. On a Mac, `vc setup reader` fetches it into `reader-app` in the
Voice Companion folder (`~/.voice-companion`), replacing the copy there was, and runs its
`install.sh --yes` there. The folder stays: the installer's own advice, `git pull` and
`./install.sh` there to update the app and `./uninstall.sh` to remove it, is about that
folder. `--app-dir DIR` says where the app goes and `--no-launch` does not start it;
`--dry-run` says what would run. The exit status is the script's: 0 done, 1 failed. An
option `vc` does not take, or one that lacks its value, is refused in one line with
status 1, before anything is fetched. Because the app is not public yet, the fetch uses
your own git access and never asks for a password; without access the command says that
the app is not public yet and changes nothing. Elsewhere it says that the app is for
the Mac.

## From a terminal

```sh
vc say "Run `make test` first."
pbpaste | vc say
vc say --clipboard --now
```

`vc say` reads whatever you give it with the same rules and voices. `--now`
stops what is being read first. A reading of `vc say`, of the Quick Action or of
a reader app is one-time and sounds in a session of its own: it never joins an
agent session's queue, so two readings never talk over each other. While it
sounds, a reply or a ping of an agent session waits for it in that session's own
controller, with the little arrival sound, and is read when the reading ends or is
paused. What `vc say` reads is in the list of readings while it goes on, so
Previous and Next work in it; it leaves the list when it has ended, finished or
stopped, and to hear it again you run it again. While a microphone is in use
nothing is read: `vc say` keeps the text in the list, says "Kept in the list,
where Previous reaches it", and succeeds.

## What you hear

Code is not read out character by character. A literal in code marks that is
plain words is read as words. Anything else, a path, an address, a flag, an id,
is "this", with a short pause, and the rules never say what it is. The table
below shows what the rules do with 10 kinds of content.

| Written | Spoken |
|---|---|
| `` `make test` `` | make test |
| `` `v0.1.0` `` | v 0 point 1 point 0 |
| `` `src/auth/session.py` `` | this |
| `` `127.0.0.1:8080` `` | this |
| `https://github.com/vitest-dev/vitest/releases` | this |
| a table, code or a diagram after a sentence that introduces it | the sentence, then "Table on screen."; the block is skipped |
| a block that no sentence introduced | nothing: it is skipped |
| `` `npm install --save-dev vitest` `` on its own as a block | "npm install" |
| `- [x] write tests` and `- [ ] ship` | "Done: write tests. To do: ship." |
| `$E = mc^2$` | "a formula" |
| `(-6.4%)` | "minus 6.4 percent" |

[docs/rulebook.md](docs/rulebook.md) says what is read and what is left out, and
the principles behind the rules.

## Controls

These work from any terminal.

| Command | What it does |
|---|---|
| `vc` | Show the state: whether the voice is on, and what is happening now. It says nothing aloud |
| `vc help` | This list, and the media keys |
| `vc on`, `vc off` | The master switch |
| `vc play`, `vc pause`, `vc stop` | Control the current reading; `stop` ends it and drops what waits, as a double press of the play/pause key does |
| `vc previous`, `vc next` | What the keys below do, for a key of your own; `vc next` with nothing newer says where things stand |
| `vc keys [--session NAME]` | Which session the media keys act on. They follow the last reading; `vc keys --session NAME` pins them to a session: they act on it whenever nothing else is being read or paused, and the pin is dropped when that session's controller has ended (it ends after an hour with nothing to read). `vc keys --last` lets them follow the last reading again, and `vc keys` alone says which |
| `vc voice [NAME]` | Use a voice; without a name, the voice each language gets. `vc voice --json` gives the same for a program, such as a voice menu: per language the voice in use, the setting that chose it and the voices that could read it (of an engine, only the voices you have); per engine whether it is installed or can be, the disk it takes, and what its setup downloads, from where and under which license; and the voice of other sessions |
| `vc voice others [NAME]` | A voice of their own for the lines of other sessions, in that voice's language; alone, what they speak in each language that has one. `auto` gives them the main session's voice in every language, `vc voice others LANG auto` in one |
| `vc voice catalogue [ENGINE] [LANGUAGE]` | The voices of Kokoro and Piper you can add: size, page, terms, and whether each is here, with the page where an engine's voices can be heard. `--json` gives the same for a program, such as the app's Add a Voice window |
| `vc voice add ID` | Download one voice (for Piper its files only), and its engine first where it is not installed, with the progress setup prints. A voice whose terms are not known to be open asks first; `--yes` answers for a program. `--dry-run` says what it would download |
| `vc voice remove ID` | Delete one voice; every setting that named it goes back to auto. The engine stays: `vc setup NAME --remove` removes it |
| `vc speed [NUMBER]` | How fast it speaks. `vc speed` alone says both numbers, as in "1.25× (255 words a minute; normal speed 204)". `vc speed 204` sets the normal speed, in words a minute (90 to 400), and leaves the multiple alone; `vc speed 1.5x` (also `1.5×` and `x1.5`) sets a multiple of the normal speed, from 0.5× to 4×; a number from 0.5 to 4 alone, as `vc speed 1.5`, is a multiple too, and a comma may be the decimal mark (`1,5x`) |
| `vc faster`, `vc slower` | Step the multiple through 0.5, 0.6, 0.7, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75 and 2, and stop at the ends (`vc speed Nx` goes further, up to 4×). A reading that is going on is not touched: what is read next takes the new speed, as with `vc speed 204` |
| `vc say TEXT` | Read any text aloud |
| `vc test` | Speak one test sentence |
| `vc setup [piper \| kokoro \| espeak \| quick-action \| reader]` | Install a speech engine (Linux needs one). On a Mac, `vc setup` alone adds Siri voices and the media keys, `quick-action` the Services entry, and `reader` the Mac app that reads what you select |
| `vc doctor` | Check the installation |

While the voice is off, the key commands say so and do nothing. A word that is no
command, or a command with words it does not take, gets one line that points to
`vc help`.

With the media keys set up, the keyboard works too.

Two shortcuts do not depend on which app macOS gave the media keys to: **Control-Option-R**
does exactly what Play/pause does (a press pauses, continues or starts a reading; two quick
presses stop), and **Control-Option-V** turns the whole engine off and on again.

| Media key | What it does |
|---|---|
| Play/pause | Pause or play |
| Play/pause, twice | Stop: end what plays and drop what waits |
| Previous | The sentence before this one, wherever in it you are |
| Previous, twice | Go back to the start of the paragraph before this one; from the first paragraph, to the last paragraph of the reading before it (in the first reading, to its start) |
| Next | Skip to the next sentence; with nothing newer, say where things stand |
| Next, twice | Skip to the start of the next paragraph; from the last paragraph, to the next reading |

One press moves by a sentence, two quick presses by a paragraph. There is no
timing rule but the one that tells a double press: a single press acts at once.
Two quick presses count from where you were before the first one: Previous goes
to the start of the paragraph before yours, Next to the start of the one after it.
To hear a sentence again from its start, press Previous once and then Next once.
While a reader app reads a text, no press leaves it: Previous at its first
sentence says that sentence again, Next at its last does nothing, and two quick
presses move by its paragraphs, from the first one to the start of the text.

### The keys on Windows

The hardware media keys on Windows (Play/pause, Stop, Previous, Next) belong to Windows's own
media controls. Voice Companion does not take them, so they keep going to whichever player you
started, Spotify or a browser tab, also one you started after a reading of ours. Instead the key
helper registers seven global shortcuts, which reach the voice whatever window is in front:

| Shortcut | What it does |
|---|---|
| Ctrl+Alt+Shift+R | Play/pause; twice quickly: Stop |
| Ctrl+Alt+Shift+Period | Stop |
| Ctrl+Alt+Shift+Left Arrow | Previous sentence; twice quickly: the paragraph before |
| Ctrl+Alt+Shift+Right Arrow | Next sentence; twice quickly: the paragraph after |
| Ctrl+Alt+Shift+Up Arrow | Faster |
| Ctrl+Alt+Shift+Down Arrow | Slower |
| Ctrl+Alt+Shift+V | The voice off, and on again |

They follow the same rules as the media keys and Control-Option above: Play does what its name
says, and a double press stops; the four arrows move by a sentence or, twice quickly, by a
paragraph. Faster and Slower step the speed as `vc faster` and `vc slower` do, and tell the
reading that is sounding in the keys' session to take the new speed at once. The
shortcuts act on the session the keys act on (`vc keys`). Ctrl+Alt+Shift was chosen because
Windows and common programs hold much of Ctrl+Alt and Ctrl+Shift already; the app's Show Controls
key is Ctrl+Alt+Shift+C. A key another program already holds is said in the helper's log and
asked for again every two seconds. `vc media --probe` registers the shortcuts, says which took
and lets them go again; `vc doctor` says whether the helper runs and that the media keys stay
with Windows.

Readings are a list: the final replies of a coding agent, and what an agent reads
through the speak tool. What `vc say`, the Quick Action and a reader app read
sounds in a session of its own and is one-time: it is in the list while it goes
on, and leaves it when it ends. The list is a plain playlist: the reading you go to plays,
and the later ones follow by themselves, in order, to the end of the list.
Nothing remembers what was playing when you pressed the key: it stops there, and
if it is in the list it is read from its start when the list comes to it. What
was already waiting is said when the list has played to its end, or when Next
leaves its newest reading, and a reading nobody has heard yet is read in its
turn, as it would have been. A replay gives way to anything new: the sentence
being said finishes, the new reading plays, and the replay is over. During a
line that is not in the list (an update, a step, a ping, a prompt line), Next
skips it and what waits plays; it never goes back into a reply that was cut off
before. With nothing playing, the keys count from where
the voice stopped: Previous goes to the sentence before it and Next to the one after it. When nothing
is newer, Next says where things stand in one line made by rules, from what the
front ends that run sessions have recorded: "Working for about three minutes. Last
step: Running the tests.", or "Nothing is running." when there is nothing to say.

## A chat window

A chat app runs nothing of yours when a reply arrives, so nothing can pick the
reply out of it. Select the reply and use the Quick Action above, as in any
other app. Nothing reads a chat by itself.

The speak tool, `vc mcp`, is a small Model Context Protocol server that an agent
calls only when asked, as the plugin's Brief mode asks once at the end of a turn.
There is no setup for a chat app: the tool never asks to be called after every
reply, and it gives no instructions when it connects, so a session that has it is
told nothing about the voice. What it is given reads as a final reply, so
Previous and Next reach it.

The same server has an unlock tool. A front end that holds the agent's tools until
you confirm a request, such as the plugin's Confirm, asks the agent to call it with
its reading of your answer: `go` to carry the request out, `drop` to leave it. The
tool only answers; the front end sees the call before it runs and lets the agent's
tools run again. Like the speak tool, it is called only when asked.

## From your own program

`vc bridge` is for a program that reads on its own and stays connected, such as an app
that marks the sentence being spoken. It reads one JSON object per line on standard input
(`hello`, `read`, `append`, `stop`, `quit`) and writes one per line on standard output
(`sentence`, `paused`, `resumed`, `finished`, `stopped`, `error`). It uses your voice and
your settings, reads in a session of its own like `vc say` (one-time: what it read
leaves the list when the reading ends), and ends only its own reading when it leaves. For a program that shows and steers everything that sounds, it
also takes `key` (what a media key does, on whatever is sounding), `cue` (the sound that
says there is nothing to read, or that its text has ended) and `state` (what the voice is doing now, and every change
of it). A front end that answers Play in its `hello` gets the key helper started then, so
that the media keys and Control-Option-R are caught before anything has been read, and the
first Play pressed with no controller running goes to the front end, which reads what is selected.
The whole conversation is in [docs/architecture.md](docs/architecture.md).

`vc state` says in one sentence what the voice is doing now, for a program that shows
it: "Reading Slack.", "Paused: Slack.", "Voice companion engine has a reply waiting.",
"Ready." or "Voice off." `vc state --json` gives the same as one object: the switch,
the reading that sounds or is paused, the sessions whose replies wait, and the speed.

## Languages

Each text is read by a voice of the language it is written in. The language is
detected from the text itself, on your machine. For every language Voice
Companion picks the best voice installed: a Siri voice first, then Premium,
Enhanced and basic voices.

```sh
vc voice
```

shows the choice per language and says where a better voice would help.
Download voices in System Settings, Accessibility, Spoken Content, System
Voice, Manage Voices. To choose one yourself, for every language or for one:

```sh
vc voice "Samantha (Enhanced)"
vc voice auto
vc config voice.ja "Kyoko (Enhanced)"
vc config voice.ja auto
```

A front end that reads in sessions, such as the coding-agent plugin, lets one
session have the voice; every other session speaks through it, with a ping when
its turn ends and a line when something waits there. Those lines can have a voice
of their own, so you hear at once that they come from elsewhere:

```sh
vc voice others piper:en_GB-cori-medium   # their English lines
vc voice others kokoro:ef_dora            # their Spanish lines
vc voice others                           # what they speak in, per language
vc voice others es auto                   # Spanish in the main session's voice again
vc voice others auto                      # every language in the main session's voice again
```

Any voice will do: one of your Mac's, a Siri voice, or a Piper, Kokoro or eSpeak
voice. Each is set for its own language, the only one it can read, and reads
their lines in it, and the reply that Play reads after a ping; a language with no
voice of their own has the main session's voice.

Japanese, Chinese (Simplified and Traditional), Korean, Spanish, French,
German, Portuguese and Italian have their own phrases for the few things
Voice Companion says itself, such as "here is a table". Other languages are
still read by a matching voice; those phrases are left out there.

## Settings

`vc voice`, `vc speed`, `vc faster` and `vc slower` change the voice and the speed. The rest are in
`~/.voice-companion/config.json`. `vc config` lists them and `vc config NAME
VALUE` changes one; it is not in `vc help`, because these are for a rare need,
such as turning the media keys off.

| Setting | Default | Meaning |
|---|---|---|
| `voice` | auto | A voice name, an identifier or an engine voice such as `kokoro:bf_emma`, or `auto` |
| `voice.LANG` | auto | A voice for one language, for example `voice.ja` |
| `others-voice.LANG` | auto | The voice of the lines of other sessions in one language, for example `others-voice.es`, as `vc voice others` sets it for its voice's language; `auto` is the main session's voice. One `others-voice` of an older copy becomes the entry of its voice's language |
| `rate` | 204 | The normal speed, in words per minute, 90 to 400 |
| `speed` | 1 | A multiple of the normal speed, 0.5 to 4: `1.5` or `1.5x` is one and a half times. The speed a voice is given is `rate` times `speed`, held to 90 to 400 words a minute |
| `rate.LANG` | — | A normal speed for one language, for example `rate.es` 140; setting it to `rate`'s own speed removes the line. `speed` applies to it too |
| `languages` | on | Read each text with a voice of its own language |
| `media-keys` | on | The media keys control playback; on Windows, the global shortcuts |
| `now-playing-title` | on | macOS Now Playing shows the first sentence being read |

Two rules have no switch. Short spoken labels, such as "Table on screen", are
always said, a little quieter than the text and at the same speed. And while a program
records from the microphone, whatever plays or is paused ends (a reading you
paused too), what waits is dropped, and nothing new is read until the microphone
is free. A final reply that comes meanwhile goes into the list unheard, so
Previous or Next reads it from its start. `vc` says when speech is held and
names the program; see [docs/architecture.md](docs/architecture.md).

## Privacy

- Everything happens on your machine. There is no server, account or API key.
- Text is not stored. The history used for replay lives in memory and is gone
  when the playback process ends.
- While a reading plays, its first sentence is its title in macOS Now Playing,
  as a song title would be, so it can appear in Control Center. It is cleared
  when playback stops. `vc config now-playing-title off` shows only the name
  Voice Companion there.
- What `~/.voice-companion` holds: the copy of the engine, your settings, what
  is playing now, counts and error lines that never contain the text, one small
  record for each session that a front end runs (its name, whether it works,
  waits or is done, its last step and the line of what waits, never a reply), the
  list of your Mac's voices, kept so that it is not asked at every start, and
  whatever you chose to download. Files there are readable only by you.
- To stop while you dictate or talk, Voice Companion looks at whether a
  program is recording. It reads the audio system's own account of microphone
  use: CoreAudio on macOS, PulseAudio or PipeWire on Linux, and Windows's
  microphone privacy records on Windows. It never opens a microphone, needs no
  permission and records nothing.
- Nothing is downloaded unless you ask: PyObjC from PyPI when you run
  `vc setup`, and an engine when you run `vc setup piper` or `vc setup kokoro`: its
  Python runtime from github.com, its packages from pypi.org (Kokoro's also from
  github.com) and its voices from huggingface.co. Those downloads, and pip's cache,
  stay inside `~/.voice-companion`. An engine speaks on your machine too; no text
  leaves it.

## Next to another copy

[voice-companion-for-agents](https://github.com/BeardBourne/voice-companion-for-agents)
carries a copy of this engine, possibly an older or newer one. Both can be
installed, and they share `~/.voice-companion`.

- `vc`, the Quick Action and the media keys run this copy when it is
  installed, and the other copy when it is not. Nothing changes for someone who
  has only the other one.
- A copy never sends commands to a playback controller of another version. It
  asks that controller to finish its reading and leave, and starts its own.
  `vc stop` always works; it ends the other controller outright.
- `./install.sh --uninstall` removes this copy and leaves the other working,
  with your settings. It removes everything only when no other copy is left.

[docs/architecture.md](docs/architecture.md) has the details.

## Troubleshooting

Start with `vc doctor`. It checks Python, the voice, the state folder and
which copy answers `vc`.

- **`vc: command not found`.** `vc` is on no PATH yet. Run it by its full path,
  `~/.voice-companion/bin/vc`, or add that folder to your PATH. Where it is not on
  the PATH, the commands it tells you to run are written with the full path.
- **Nothing is read.** `vc` says why: the master switch is off (`vc on`), a
  microphone is in use (it names the program, and speech returns about a second
  after it stops), or a controller of another version is reading.
- **No voice is installed.** On Linux nothing can be read until an engine is
  installed: `vc setup piper`, `vc setup kokoro` or `vc setup espeak`. `vc say` and
  `vc test` say so instead of claiming to read.
- **No sound output was found.** Linux only. Setup refuses before it downloads
  anything, and `vc doctor` and `vc test` say so too. Install the player for your
  sound system (on Ubuntu or Debian, `sudo apt install pulseaudio-utils`) and make
  sure its sound server runs; a server or a container with no sound system has
  nowhere to play. The engine's log, `~/.voice-companion/engines/NAME.log`, says
  "no sound output" in words when that is the cause.
- **A voice sounds robotic.** That language has only a basic voice. `vc voice`
  shows it; on macOS, download a better one in System Settings.
- **Kokoro is chosen but a system voice reads.** The engine failed and Voice
  Companion fell back, so you are never left in silence. `vc` shows
  the last error and `vc doctor` says whether the engine is installed.
- **The media keys do nothing.** Run `vc setup`. Another app that is playing
  media, such as a browser tab, may hold the keys; macOS gives them to the app
  that played most recently. On Windows the media keys stay with Windows's own
  media controls: use the Ctrl+Alt+Shift shortcuts above. `vc media --probe`
  says whether another program holds one of them.
- **The Quick Action is missing from the menu.** It can take a minute, or a
  restart of the app, to show up. `vc doctor` says whether it is installed.
- **It read something badly.** Please open an issue with the text as it was
  written and what you heard. See [docs/rulebook.md](docs/rulebook.md).

## Uninstall

```sh
./install.sh --uninstall
```

That stops what is running, takes away the Quick Action if you added it, and
removes `~/.voice-companion`, with your settings, the private Python environment
and any engine you installed. Add `--keep-data` to keep the settings and the
downloads. It changes no setting of your machine.

On Windows, run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -Uninstall
```

Add `-KeepData` to keep the settings, the voices and the Python runtime. It
removes the `%VC_HOME%\bin` entry from your user `PATH` if `-AddToPath` added
it. It changes no other setting of your machine.

It stops every playback controller, voice server and media-key helper of Voice
Companion, also those that a plugin's copy of this engine started, and it prints what
it stopped. Only while a plugin's copy is still installed does it stop just its own,
so that the plugin keeps working. If you installed only the plugin, stop everything
yourself before you delete the folder:

```sh
~/.voice-companion/bin/vc helpers stop
```

Deleting `~/.voice-companion` alone does not stop a program that already runs. A
voice server left alone ends after 15 idle minutes, and a playback controller after
an hour.

## Development

```sh
/usr/bin/python3 scripts/dev/run_tests.py --changed     # during work: the tests a change can affect
/usr/bin/python3 scripts/dev/run_tests.py               # before a pin or a release: every test
/usr/bin/python3 scripts/preview.py --text 'Run `make test` first.'   # how a text renders, without playing it
/usr/bin/python3 scripts/corpus_lint.py notes.md        # measure rendering defects on your own texts
/usr/bin/python3 scripts/dev/voice_marks.py VOICE --rules 'He asks: why?'   # does a voice say a mark by name? plays nothing
```

The runner starts every test module in a process of its own, the longest first by the
times in `scripts/dev/test_durations.json`. `--changed` takes the files changed since
`origin/main` (or the base you name), committed or not, picks the modules whose tests
can reach one of them, and says what it picked and why; a change it cannot map, such
as a doc, a data file or the runner itself, runs everything. A test module that
starts a program or reads a file of the checkout names what it reaches in `REACHES`.
`--durations` and `--slowest N` say where the time goes; `--save-durations` keeps the
times after a module was split or grew. Its header says the rest.

```text
voice_companion/    rulebook, voices, languages, playback controller, CLI
  prepare.py        the one door text goes through before a voice says it
  words.py          every fixed line Voice Companion says, from themes/default/en.json
  controller.py     playback: the list of readings, kinds and priorities, the heartbeat
  standing.py       where each session stands, for Next
  microphone.py     whether a program records, so that speech can stop
  protocol.py       the version number of the controller's socket
  say.py            read any text: the entry all front-ends share
  mcp_server.py     the speak and unlock tools an agent calls when asked
  quick_action.py   the Services menu entry for selected text
  engines/          optional speech engines: server, client, installer, Kokoro
bin/                the vc launcher and the choice of Python
native/             a small app that owns the media keys
install.sh          install and uninstall for one user
install.ps1         install and uninstall for one user on Windows
tests/              unit tests and a sample corpus with expected speech
docs/               the rulebook, the engines, how it fits together
```

A front-end hands its text to `prepare` and speaks what comes back. Each reading
has a kind (a final reply, an update, a prompt line, a step or a ping), and the
kind decides what plays first, what it cuts and what it drops. A program that wants
its own settings, commands or checks inside `vc` passes a profile to
`voice_companion.cli.main`. [docs/architecture.md](docs/architecture.md)
describes all of it.

## License

[MIT](LICENSE)
