# Architecture

Voice Companion turns text into speech you want to listen to. This repository is
the engine and the reader: everything that prepares and speaks text, and the
ways to hand it text from any app. Programs that read something specific, such
as the replies of a coding agent, are separate repositories that sit on it.

## Three layers

```text
front-ends        vc say, the Quick Action     the speak tool       other programs
                         |                          |                    |
core              prepare -> rules -> queue and playback -> one voice at a time
                         |
engines           say        AVFoundation (Siri)        Kokoro
```

**Front-ends** know where their text comes from. They hold no speech logic:
they give text to `prepare` and hand what comes back to a playback controller.
The four that live here are the `vc say` command, the Quick Action for
selected text (`quick_action.py`), the speak tool server that an agent calls
when it is asked to (`mcp_server.py`) and the reader bridge for a program that
reads on its own (`bridge.py`). The server also has the unlock tool, which only
answers: a front end that holds an agent's tools until the user confirms a
request watches for its call, and the engine knows none of its rules.

**The core** knows nothing about any front-end.

- `prepare.py` is the one door text goes through. Today it runs the rulebook in
  `render.py` and `languages.py`, a pure function that asks nobody: the same
  text always gives the same speech, and the rulebook's few words of its own come
  from the word list. Every front-end calls `prepare` and never the rulebook, and a test
  keeps it so. This is where a different way of preparing text can be chosen
  later, with the rules as the fallback, without any front-end changing.
  A front-end that wants cues asks `prepare.segments` for a reading in pieces.
- `words.py` is the word list: every fixed line Voice Companion says in words
  of its own, from the rulebook's "this" to the prompt line and the words of a
  step, in one file that a theme can replace. See [words.md](words.md).
- `cues.py` holds the labels of the rulebook's blocks, the rule that fades the
  hints, and an estimate of speaking time. The words of the parts of an agent
  reply (brief, answer, update, final) are the front end's own: it composes
  them with `cues.duration` and `cues.join`. See [rulebook.md](rulebook.md).
- `microphone.py` tells the controller when a microphone is in use. See below.
- `voices.py` picks the voice for a language. On a Mac it asks the system for the
  voices it has (`say -v ?` and AVFoundation, most of a second, seconds on a busy
  Mac) and keeps the lists between starts in `~/.voice-companion/system-voices.json`,
  so that a `vc` command, a controller or a voice menu that starts does not ask again.
  A kept list is used while nothing has changed where macOS keeps its voices: the
  asset folders under `/System/Library/AssetsV2` (a downloaded voice is a folder there,
  made when its download begins and removed with the voice), the `Speech/Voices`
  folders, the Applications folders and the voice settings, three levels deep in
  AssetsV2, a few milliseconds to look. A list asked within two minutes of a change
  there (a download may still be under way) is kept for 15 seconds only, and no list
  is kept longer than ten minutes. A process holds what it read for 15 seconds, then
  looks again: a voice downloaded or removed is found by the next process at once,
  and by a controller that runs within 15 seconds, as before; a change macOS makes
  somewhere else is found within ten minutes. Nothing is kept off macOS, where the
  voices are the engines' own files, and nothing makes the home folder for it.
- `controller.py` and `client.py` are playback: one controller per session
  that queues readings, speaks them sentence by sentence and takes pause,
  resume, interrupt, previous and next.
- `ownership.py` lets one session at a time have the voice, for front-ends that
  read in sessions: the one the user last wrote in, or the one pinned with `vc stay`.
  A reading that a reader front end starts (`vc say`, the Quick Action, the reader
  bridge) does not join it: it is one-time and sounds in a controller of its own
  (`vc-say`), whether or not an agent session has the voice. An agent's own reading
  (the speak tool) keeps the session that has the voice, and starts its controller
  when none runs. Ownership is not touched by a reader's reading: while it sounds it
  holds the one voice of the machine, and when it ends the voice is with the session
  it was with before (`say.py`, `sounding.py`).
- `sounding.py` is the rule between the controllers: at most one of them has a
  reading sounding, on the whole machine. See "One voice at a time".
- `keyhelper.py` starts the key helper, the program that catches the media keys and
  Control-Option-R (`media.py` on a Mac, `media_linux.py` on Linux, `media_windows.py`
  on Windows, where seven Ctrl+Alt+Shift shortcuts take the place of the media keys,
  which stay with Windows): when a controller speaks its first sentence, and at the
  `hello` of a front end that answers Play, so that the keys are caught after a login,
  before anything has been read.
- `bridge.py` is `vc bridge`: sentences handed over a batch at a time, and the
  sentence being spoken told back; and for a front end that shows everything that
  sounds, its keys and its state. See below.
- `cli.py` is the `vc` command.

**Engines** make sound. The voices of macOS are reached through `say` and
AVFoundation. An optional engine such as Kokoro runs as a small server that keeps
its model in memory; see [engines.md](engines.md).

## The shared entry

Every front-end does the same thing: it gives text to the core.

```sh
vc say "any text, Markdown included"      # from a terminal, a key, another program
```

`voice_companion/say.py` is that entry as a function. Another program can call
`say.read_aloud(text)`, or run the command. What it reads is read as a final reply
(see "Kinds and priorities"). A reader front end's reading (`by` "reader", the
default) is one-time: it plays in the session `vc-say` of its own, cuts an update
or a step that plays in that controller and drops the ones that wait, and leaves
the list when it has finished or is stopped, so Previous and Next find nothing of
it afterwards. An agent's own reading (`by` "agent", the speak tool) plays in the
session that has the voice and is in its list as a final reply is.

A front-end that carries its own settings, commands or checks passes a
`cli.Profile` to `cli.main`. Its settings are saved in the same file as the
engine's and are read back with `state.load_config` once the front-end has
registered them with `state.add_settings`. A setting is a switch (`"switch"`), a
whole number (the smallest it may be), one of a few words (a tuple of them, with
a default that is one of them), or a list of phrases (`"phrases"`), typed with
commas between them and read as its default when it has none; that default may be
a function, such as one that reads a line of the word list. A word is checked when
the file is read, where anything else reads as the default, and in `vc config`,
which refuses it. When `vc config` saves one of these settings, it tells the
front-end with `Profile.changed`, so that the front-end can act on it, as the
plugin drops what Confirm holds when Confirm is turned off. Its commands, the notes
in the state that `vc` shows and the checks in `vc doctor` appear beside the
engine's, and its lines for `vc help` come after the engine's first two.
The reader on its own adds nothing. A front-end that runs a command where the user
types it another way, such as `/vc` inside an agent's session, sets `cli.TYPED`
first: the help and every line that names a command are written that way. A line
that cannot be run as typed is answered in one line that points to the help, never
with argparse's usage.

## The control socket

A playback controller talks over a Unix socket that only the user can open, one
line of JSON per request:

| Request | Meaning |
|---|---|
| `enqueue` | add a reading of a `kind`: `final`, `update`, `prompt`, `step` or `ping` (see "Kinds and priorities"); `segments` says the same reading in pieces, some of them cues, and a piece of text may carry a `source` and `paragraph` true, which begins a paragraph (see "The reader bridge"); a line may name the session it speaks for in `sender`, and the line of another session is read in the voice of the setting `others_voice` (see "The voice of other sessions"). With `take`, the listener asked for the reading now, and it takes the voice from the controller of another session; `reads_on` says that more of its text may follow (see "One voice at a time"). `by` `reader` says that a reader front end started the reading, and `label` what that front end calls it (see "The state"); such a reading is one-time and leaves the list when its text ends (see "One voice at a time"). The answer says `added`, and for a reading that was not (a step, or any reading while a microphone is in use), `why`; for a reading that waits for the controller that has the voice, it says `voice` `elsewhere` |
| `pause`, `resume`, `toggle`, `interrupt` | control what is playing; `resume` and `toggle` are Play, which asks a reader front end that takes the key first, unless `ask` is false: a reader front end sent it itself (see "The reader bridge"); `interrupt` ends everything that plays or waits, except the readings of the kinds its `keep` lists: one of them that waits is said at once, and one that is being said is said to its end (the hush of a new message keeps the prompt lines of other sessions). With `hand_over`, those readings leave the controller instead, listed in the answer's `handed`, for the controller the voice moved to. With `unless_waiting`, a controller in which nothing plays or is paused, and whose readings only wait for the controller that has the voice, is left as it is (see "One voice at a time") |
| `end` | end the readings named in `readings` and no others: the one that waits is dropped, the one that plays is left as a skip leaves it, and what waits goes on. A reader's reading among them then leaves the list |
| `list` | make the list the session's own replies, `readings` oldest first, listed unheard (see "Pings and where things stand"); an older controller answers `unknown command` and keeps its list |
| `previous`, `next` | a key press: once a sentence, twice quickly a paragraph (see the keys in the README); no press leaves a text a reader front end is reading (see "The reader bridge") |
| `sentence_back`, `sentence_forward`, `reply_back`, `reply_forward` | the same steps, said outright |
| `replay`, `back`, `forward` | move through the readings |
| `status`, `history` | what is playing and what was read; the sentences counted, and the title, are those of the reading, never its cues. `status` also says `where` the voice is, see below, and `voice`: `here` while this controller has the one voice of the machine, `elsewhere` while a reading waits for the controller that has it. `history` also lists in `ended` the fate of the latest readings that left the list when they ended (`{"id", "status"}`), a reader's reading being one-time: the bridge that added one learns from it how it ended |
| `ping` | who are you: the session, the protocol, the version and the folder of the copy |
| `retire` | finish what you are reading, then leave |
| `shutdown` | leave now |
| `off`, `on` | the master switch |
| `heartbeat` | arm (`on` true) or end the heartbeat of a turn, "Still working." after a silence: see "The heartbeat" |
| `cue` | play one of the three short sounds, `name`: `arrived`, `end` or `nothing` (see "The three sounds"); the answer says `played` |

### The protocol number

A controller lives for hours and keeps the code it started with. Several copies
of Voice Companion can share one home folder, so a copy cannot assume that what
answers on a socket speaks its own version.

Every controller answers `ping` and `status` with **protocol 12** today, with its
version and with the folder it runs from. The number is in `protocol.py`. It is
raised when a command, an argument or an answer changes meaning.

- Three commands are understood by every version, for good: `ping`, `retire` and
  `shutdown`. Nothing else is sent to a controller whose number is not ours.
- A copy that finds a controller of another number, or one that gives none,
  sends it `retire`. The controller finishes what it is reading and leaves. The
  copy waits for it, up to two minutes, and starts a controller of its own. If
  the other one is still reading by then, nothing is sent, and the caller is
  told. A step, which is said at once or not at all, waits only a second: one
  that is still reading goes on, and the step is turned away (`why` is
  `version`).
- `interrupt` and `off` end a controller of another version outright, so the
  sound can always be stopped. Any other command is refused with an answer that
  says whose controller it is.
- A controller that is only slow to answer `ping` is never taken for one of
  another version. It is sent no step either (`why` is `busy`): if it were one of
  another version, it would read the step as a final reply that waits its turn.
- An answer to `enqueue` with `ok` false and `unanswered` true was sent and not
  answered in time: a controller that is alive but slow has the text and will read
  it. Any other `ok` false means the reading was not taken.

The servers of the speech engines follow the same rule with their own number,
`ENGINE_SERVER`.

Cues raised the number from 1 to 2. `enqueue` gained an optional field,
`segments`, and a controller of number 1 takes it without a word: it reads `text`,
which is always the reading without its cues and complete by itself, and says no
cue. Nothing replaced such a controller while the number was the same, so the
cues were lost for as long as it lived. With number 2 it is asked to retire at the
next reading, and a controller of ours reads that reading with its cues.

The microphone hold needed no number of its own. `status` gained two fields,
`held` and `held_by`; a copy that does not know them ignores them.

The reader bridge needed no number either. Three things went into number 2, which no
copy has released or installed yet: a `source` on a text segment, `where` and `moves`
in `status` (with `trail` for an asker that gives `since`), and `end`. A controller that
lacks `end` refuses it like any command it does not know. `interrupt` is no fallback, for
it ends the readings of other front ends too.

The kinds of the plan of record raised the number from 2 to 3. `mid` became
`update` and `alert` became `prompt`, `step` and `ping` are new, and
`enqueue_if_idle` is gone: a step is said at once or not at all. A controller of
number 2 reads a kind it does not know as a final reply, so it is asked to retire
before a reading of a new kind reaches it. A controller of number 3 refuses a kind
it does not know. Number 3 was not released yet when its rules changed after the
review, so they changed within it: updates are kept out of the history, a reading
that comes while a microphone is in use is answered `added` false with `why`
`held` (a final reply with `listed`), and a replay gives way to anything new.

Pings raised the number from 3 to 4. The `enqueue` of a ping may hold `reply`, the
reply the ping announces, which Play reads when nothing plays (see "Pings and where
things stand"). A controller of number 3 takes the field without a word, and Play would
find nothing for as long as it lived; with number 4 it is asked to retire at the next
reading. The answer of Next gained `standing`, which a copy that does not know it ignores.

The servers of the engines stay at number 1. `volume`, the one new field in a
request to them, is dropped by an old server, which plays a cue at its full level
and says every word of it. All the copies on a Mac share one server for an engine,
and a copy retires a server of another number and loads the model again, so two
copies that differed by a number would do that to each other whenever they took
turns. A server that nobody uses leaves after fifteen minutes.

Three rules inside the controller changed after the kinds were installed, and none
needed a number: `vc say`, the Quick Action and the reader bridge send a `final`
where they sent a `prompt`; a `prompt` is kept out of the history, as an `update`
is; and a microphone that comes into use ends a reading that the listener paused,
which it had left paused. No command, field or answer changed meaning. A `final`
from a copy that has the new rules goes into the list of an older controller, as any
final reply does, and a `prompt` from an older copy is said by a newer controller
and not listed.

The replay became a plain playlist the same way, with no number: a replay ends the
reading that played or was paused, where it had set it aside and handed back to it
when the replay ended with nothing new. The answers say the same things; the reading
that a replay ends says `interrupted` at once. A reader bridge whose reading is ended
this way for another front end's reading says `stopped` with `replaced`, and follows
its reading again when the list comes back to it.

`continues` in an `enqueue` needed no number either. A final reply may name in it the
reading whose text it goes on with, as the reader bridge's next batch does, and a
replay of that reading does not give way to it. A controller that does not know the
field is older than the plain playlist: it handed the reading that played back after
a replay, and a batch added then waited behind it, as a final reply waits behind a
live one.

`follows` in an `enqueue` needed none either. A final reply may name in it the reading
it is said right after (see "Kinds and priorities"); a controller that does not know
the field puts it in line as any final reply, so a prompt line or a ping that comes
meanwhile is said between the two, as before.

One voice at a time raised the number from 6 to 7. A controller of number 6 knows
nothing of the rule between the controllers (see "One voice at a time"): it speaks
the moment a reading comes, over the controller that has the voice, and the rule
holds only when every controller keeps it. With number 7 it is asked to retire at the
next reading. What came with the rule would have needed no number: `take` and
`reads_on` in an `enqueue`, `voice` in its answer and in `status`, `elsewhere` as
one more reason why a step is not said, `unless_waiting` in an `interrupt`, and the
command `cue`.

The sound of the end asked for raised it from 7 to 8. The bridge's `hello` gives the
number as its `protocol`, and the bridge used to play the sound `end` by itself when it
wrote `finished`. It cannot know that the text of its front end has ended, so it plays it
only when the front end sends `cue` with the name `end`, and its `hello` lists the names it
takes (`cues`). A front end tells the two bridges apart by the number or by the list. Nothing
a controller takes or answers changed, so a controller of number 7 would misread nothing; it
is asked to retire at the next reading all the same, which is what one number for both
conversations costs. No copy with number 7 was released.

The protocol is internal. It becomes a public contract when a second front-end
needs it.

## Cues on the way to the voice

A cue is a label of our own ("Table on screen."), said a little quieter
than the text, at the same speed. It travels as a flagged segment, beside the text and not
inside it, because anything inside the text that a voice could obey is exactly
what the guard on outgoing text exists to stop.

```text
{"text": "The table is below."}
{"text": "Table on screen.", "cue": true, "before": 600, "after": 1200, "hint": "pause",
 "with_hint": "Table on screen. Pause if you want to look."}
{"text": "The next point follows."}
```

A cue is not a sentence of the reading. The previous and next keys do not stop at
it, the count of sentences leaves it out, and it is not in the history or in the
Now Playing title, which come from the first text of the reading. `text` stays the
reading without its cues, for a controller that does not know them.

How a front end passes a cue: it makes the label of its own part with its own
word, `cues.duration` and `cues.hint`, builds a segment with `"cue": True`, and
sends the segments beside the text.

```python
from voice_companion import client, cues
label = "Answer" + cues.duration("en", 95) + "."    # "Answer, about two minutes."
hint = cues.hint("skip", "en")                       # "Press next twice to skip."
cue = {"text": label, "cue": True, "hint": "skip", "with_hint": cues.join(label, hint, "en")}
client.enqueue(session, brief + " " + detail, reading_id, voice, rate, segments=[{"text": brief}, cue, {"text": detail}])
```

`hint` and `with_hint` are optional. The front end offers its hint every time and
does not ask whether it is due: the controller decides when the cue is about to be
said. While the hint is due (the first three times, and again after the media keys
have gone unused for fourteen days) it says `with_hint` and counts it, once, in
`~/.voice-companion/hints.json`. After that it says `text`. A reading that is never
played, or is declined, uses up nothing. The name must be one of `cues.HINTS`. The
time of the last media key press is the modification time of
`~/.voice-companion/keys-used`; neither file holds any text.

The renderer marks where a sentence introduced a block (`render.render_parts`).
`prepare.segments` puts the label there, from the words of the language of the
voice, and a front end that reads a reply in parts builds the labels of the parts
itself, as the segment above shows. `client.enqueue` sends the segments beside
`text`.

The controller plays a cue as a chunk of its own, at 1.15 times the rate and at
0.6 of the volume, with a beat of 300 ms before it, or `before` milliseconds when the
cue asks for more (a block's label asks for 600), and `after` milliseconds of
silence after it (1200 for a block's label). The silence leads the sentence that follows, where every voice
honours a pause, and there is none after the last cue of a reading. It is said when
that sentence follows the cue and not when a key jumps to it, so a press of the next
key is never answered by a second of nothing. A cue belongs to the sentence before it,
or to none at the start of a reading. So the keys step over it:

- Next, from the sentence before a cue, goes to the sentence after it. Previous,
  from the sentence after a cue, goes to the sentence before it. Neither stops at
  the cue.
- Heard in a cue, next goes to the sentence after it, and previous goes to the
  sentence before the one it follows, as it does from that sentence itself. At the
  start of a reading, next goes to the first sentence.
- Two quick presses of next go to the start of the next paragraph, and from the last paragraph
  to the next reading, as they do anywhere in a reply (a text a reader front end hands over is
  never left: see "The reader bridge").

That is why the hint says "Press next twice to skip." and not once: one press goes
only to the next sentence. Two quick presses leave the reading from its last
paragraph, as they do from a detail that is one; from a detail of several
paragraphs they go on a paragraph at a time.

How the volume is lowered depends on the voice:

| Voice | Rate | Volume |
|---|---|---|
| a Siri or other AVFoundation voice | `--rate` | `--volume`, which `speak.py` gives the utterance |
| an engine voice | the speed | the samples are scaled by the server when the sound is played, so what it keeps for a sentence serves a quiet cue and a loud sentence alike |
| a voice that `say` speaks | `-r` | none: `say` cannot, and an embedded volume command is exactly what must never be sent |

An engine prepares the next sentence while this one plays, at the speed of this
one. So nothing is prepared across the edge of a cue.

What arrives as a cue is checked once more: control characters go and a pair of
square brackets is opened up, as in the renderer. No pause is longer than two
seconds.

## Where the voice is

A front end that follows the voice, such as a reader that marks the sentence being
spoken, gives each text segment a `source` of its own: any JSON number or string, kept
as it came. The controller keeps it for every chunk that comes from the segment (a
segment may be cut into several sentences, and all of them have its source). A cue has
none. `status` then says where the voice is:

```text
"where": {"reading": "r1", "chunk": 3, "chunks": 12, "source": 7, "paused": false}
"moves": 41
```

`where` is null when nothing plays or is paused. `reading` is the id the front end gave
the reading, which is how it tells its own readings from others. `chunk` counts from 0 and
includes cues, `chunks` is how many there are, and `source` is that of the chunk being
said, or null. While a replay is audible, it is the replay that is meant.

A look now and then can miss a chunk that a fast voice says between two looks. So the
controller counts the chunks it has started (`moves`) and keeps the latest 64 that had a
source. `{"cmd":"status","since":41}` adds `"trail": [[42, "r1", 7], ...]`, the starts after
number 41 as [number, reading, source], oldest first. A pause and a resume start the chunk
again, and so do a key that says it again and a replay, and each is in the trail. A chunk
counts as started when its words begin: one that a cut left unsaid is never in the trail.

`end` takes `{"cmd":"end","readings":["r1","r2"]}` and ends those and no others. A front
end that leaves, or that replaces its own reading, must not use `interrupt`, which ends the
readings of other front ends as well.

## The reader bridge

`vc bridge` is for a program that reads on its own and stays connected: an app that finds
the text a user selected, hands over the sentences from there on and marks the sentence
being spoken. It is not for people. It talks JSON lines, one object per line on standard
input and on standard output, each flushed at once. It starts no controller and no voice
before the first `read`; only a `key` that has something to do when nothing runs (Play,
Next) and a `cue` get a controller before that.

```text
{"cmd":"hello","client":"reader-mac","version":"0.1","keys":["play"]}
    ->  {"event":"hello","engine":"0.1.0","protocol":12,"commands":[...],"cues":["nothing","end"],
         "labels":["table","code","diagram","formula"],"paragraphs":true,"rate":204,"speed":1,"rates":[90,400]}
{"cmd":"read","batch":1,"language":null,"rate":null,"title":"Slack","sentences":[{"id":1,"text":"First."},{"id":2,"text":"Second."}]}
{"cmd":"append","batch":2,"sentences":[{"id":3,"text":"Third.","paragraph":true},{"id":4,"label":"table"},{"id":5,"text":"After the table."}]}
{"cmd":"pause"}   {"cmd":"resume"}   {"cmd":"toggle"}
{"cmd":"back"}    {"cmd":"forward"}  {"cmd":"rate","rate":250}
{"cmd":"key","name":"play"|"previous"|"next"|"stop"}
{"cmd":"cue","name":"nothing"|"end"}  {"cmd":"state"}
{"cmd":"pass"}    {"cmd":"stop"}     {"cmd":"quit"}

{"event":"sentence","id":2}      the voice has started sentence 2, also after a key moved it there
{"event":"paused"}   {"event":"resumed"}
{"event":"rate","rate":250}      the speed of this bridge's readings from now on
{"event":"play"}                 the media key's Play was pressed: read the selection, or pass
{"event":"finished"}             everything handed over so far has been spoken
{"event":"stopped","reason":"stop"|"interrupted"|"replaced"|"off"}
{"event":"state","voice":"on","sounding":null,"waiting":[],"speed":1,"rate":204,"sentence":"Ready."}
{"event":"error","message":"..."}
```

- **What it takes.** The `hello` lists the bridge's `commands`, so that a front end shows
  only the controls it can use; a bridge from before them lists none and takes `hello`,
  `read`, `append`, `stop` and `quit`. `key`, `cue` and `state` are in the list since
  protocol 7. `cues` lists the short sounds `cue` takes, `nothing` and `end` since protocol 8,
  so that a front end asks only for what exists; a bridge from before it sends none, and a
  front end then asks for no sound. It also gives the normal speed of the setting (`rate`, in
  words a minute), the multiple of it that `vc speed 1.5x`, `vc faster` and `vc slower` set (`speed`;
  1 is the normal speed; a bridge from before it sends none) and the range a voice is given (`rates`).
  The speed a voice is given is `rate` times `speed`, held to that range. `paragraphs` true says, since
  protocol 10, that the bridge knows the paragraph mark (see below); a bridge from before it sends none.
- **A block that is for the eyes.** A sentence may be a `label` in place of a `text`: the
  name of a block the front end does not hand over to be read: `table`, `code`, `diagram`
  or `formula`. The voice says there what it says for such a block in an agent's reply:
  "Table on screen.", a little quieter than the text, after a silence and with one after it,
  and the first few times "Pause if you want to look." with the first label of a reading
  (cues.py). It is in the language of the reading; in a language that has no words for it
  nothing is said. `labels` in the hello lists the names a bridge takes, since protocol 9;
  a bridge from before it lists none and refuses such a sentence, so a front end hands a
  label over only where the hello names it, and reads the block or leaves it out by its own
  rule elsewhere. The label carries its id to the controller as the `source` of its cue, and
  `sentence` is written with that id when the voice comes to it, so that the front end can
  show which block is meant. It is no sentence for the keys: Previous, Next, `back` and
  `forward` do not stop at it. A batch that holds nothing but labels is said all the same,
  but as plain sentences with no event of their own: a controller takes no reading that is
  cues alone.
- **Paragraphs.** A sentence may say `"paragraph": true`, since protocol 10: it begins a
  paragraph. The voice makes there the pause that stands between two paragraphs of a reply
  (700 ms), so that the listener hears the break, and the two quick presses of Previous and
  Next stop there. The bridge hands it to the controller as `paragraph` on the sentence's
  segment, and the pause is the segment's lead: said when the voice comes to the sentence,
  not when a key jumps to it. Without marks a text has no paragraph but its start, and an
  `append` goes on with the paragraph before it unless its first sentence is marked: where a
  batch begins is the front end's choice. A mark on the first sentence of a `read` adds
  nothing. `false`, null or none: no paragraph; any other value is an `error` that names the
  sentence. A label may carry the mark: it keeps its own silences, which are longer, and the
  paragraph begins with the sentence said after it, as the keys never stop at a label. So
  does the mark of a sentence the rules leave nothing of, also into the next batch.
- **The keys in a reader's text.** The batches of a `read` and the `append`s that name them
  (`continues`) are one text, and while it plays or is paused no key leaves it, as `back` and
  `forward` never did. Previous at its first sentence says that sentence again, and Next at
  the last sentence handed over does nothing: the voice reads on. Two quick presses move by
  its paragraphs and never out of it: with no later paragraph known the second press of Next
  does nothing more, and in the first paragraph two presses of Previous go to the start of
  the text. A paragraph step past a batch that still waits skips that batch. A new `read` is
  a text of its own. Only Stop, the end of the text, or another reading that takes the voice
  end it. A reply keeps every rule of the keys. A text that has ended has left the list:
  Previous and Next find nothing of it, as on an empty list, and a second `read` of the same
  text is a new reading.
- **Steering.** `pause`, `resume` and `toggle` do to the reading going on what the media
  key does, but ask no front end first (see the next item), and `back` and `forward` what
  Previous and Next do once, a sentence at a
  time, but never out of the bridge's own readings (`within`, see protocol.py): back at
  the first sentence says it again, and forward at the last sentence handed over goes
  nowhere. `rate` gives the bridge's readings a new speed at once: the sentence being said
  starts again at it, and what is appended later is read at it too. `rate` in a `read`
  is the speed of that reading, in words a minute as given; null or none is the speed of
  the setting, `rate` times `speed`. A speed is held to the range. The events that follow
  come from the looks, as for a key: `paused`, `resumed`, `sentence`. Without a reading
  going on, each of these is an `error`.
- **The Play key and a selection.** A front end that names `"keys": ["play"]` in its
  `hello` is asked first about every Play of the media key, Control-Option-R and `vc play`,
  so that Play reads what the user selected, as the front end's own shortcut does: a
  selection and Play is always the listener's wish to hear it. Its bridge listens on a
  datagram socket of its own and leaves an entry beside it in `readers/` in the state
  folder (readers.py). A controller told `resume` or `toggle` sends the key there, to the
  newest such bridge, and waits; the bridge writes `play`. The front end reads its
  selection with a `read`, or answers `pass` when nothing is selected; the bridge then
  tells the controller `passed`, and Play does what it does without a reader: it pauses
  what sounds, continues what is paused, or reads the reply the last ping announced. One
  that does not answer within about a third of a second is passed over in the same way.
  With no controller running, the key helper sends the key there itself (see the next
  item). A Play that a front end sends itself (`key` play, `toggle`, `resume`) says `ask`
  false since protocol 10, and no front end is asked about it, that one or another: it
  decided that the press is the voice's before it sent it, and asked back it read its
  selection in place of what sounded. A bridge before protocol 10 asks all the same, and
  the front end that sent the key answers the `play` it is written with `pass`. Only
  the name of the key and the session are sent, never text. A later `hello` changes the
  keys, and one without `keys` takes none. The key reaches the engine only while its
  Now Playing helper is the app that macOS sends the media keys to: after music or a
  video played in another app, Play goes there, and the front end's own shortcut is the
  way to start. An older controller never sends `play`, and an older bridge ignores
  `keys`: Play then does what it did.
- **The key helper.** The program that catches the media keys and Control-Option-R was
  started only when a controller spoke its first sentence, so after a login or a restart
  the keys were not caught until something had been read once. A `hello` that names
  `keys` starts it too (`keyhelper.py`), after the bridge has answered: the same launch as
  a reading's, with no sound and no controller. A helper that runs is left alone, a
  launch that came to nothing is not repeated for a minute, and the same keys named again
  ask for nothing. Not at all with `VC_MEDIA=0` or the setting `media-keys` off. On Linux
  it is the MPRIS player, which now stays without a controller as the Mac helper does:
  it used to leave ten seconds after the controller it followed was gone. A caught key
  goes to the controller of the session the keys act on. When none answers (after a
  login, after a restart, or after a controller left for being idle, which it does
  after an hour), the helper hands Play and Control-Option-R to the reader front ends
  directly, as a controller does with nothing to play (`readers.hand_over`). A front end
  that reads its selection then starts a controller with its `read`, as it always does.
  One that finds nothing selected passes, and with no controller to tell the press does
  nothing more; the sound for nothing is the front end's to ask for, with `cue`. With no
  front end listening, or with the voice off, nothing happens either. No controller is
  started to hear a key. Previous, Next and a double press have nothing to act on then,
  and do nothing, as before.
- **The keys on Windows.** `media_windows.py` is the same helper with the same lock, ready
  file, session rule (`sounding.key_session`), hand-over of Play and exit rule for a helper
  bound with `--session`. It does not speak to the shell's media controls: RegisterHotKey
  (`hotkeys_windows.py`, through `ctypes`) takes seven global shortcuts instead, on
  Ctrl+Alt+Shift with R, V, Period, Left, Right, Up and Down; Show Controls,
  Ctrl+Alt+Shift+C, belongs to the Windows app. RegisterHotKey makes a shortcut single-owner,
  so the keys are never taken from another player and the hardware media keys stay with
  Windows's own media controls. The helper drains its thread's `WM_HOTKEY` messages with
  `PeekMessage` (no window), maps the id to an action and sends the controller's existing
  commands: Play is `toggle`, a second press within 0.45 s `interrupt` (Stop is `interrupt`
  too), Previous and Next carry the moment pressed so the controller counts a double press
  as a paragraph, Faster and Slower step the `speed` setting like `vc faster`/`vc slower`
  and send `rate` for the reading that is sounding in the keys' session, and the switch runs
  `vc on`/`vc off` through the shared command (the setting is written silently when no shim
  exists). A shortcut another program holds is put in `errors`, logged, and asked for again
  every two seconds without restarting the helper. The helper is started with
  `platforms.spawn_detached` (no console window) and, unlike a bare helper of a Mac, it stays
  when its controller ends: it is the machine's one helper and the next reading, or the
  shared command, finds it. `vc media --probe` registers, reports and releases the seven.

- **Everything that sounds.** A front end may be the place where the listener sees and
  steers every reading, an agent's reply as well as its own. Four things are for that.
  `title` in a `read` says what is being read, in the front end's words, such as the name
  of the app the text is in: it is kept with the reading, and with what is appended to
  it, and the state shows it. `key` does what a media key does, on whatever is sounding,
  as `vc play`, `vc previous`, `vc next` and `vc stop` do (see "The state" for where a key
  goes): `play` is the key that pauses and plays, and with nothing to continue it reads the
  reply the last ping announced or plays the sound for nothing, with no front end asked
  (Play does what its name says); `stop` is that key pressed twice; `previous` and `next`
  move by a sentence, twice quickly by a paragraph. Play and Next get a controller when none runs,
  since they have something to do then; Stop and Previous do nothing then. `cue` with the
  name `nothing` plays the sound that says there is nothing to read, for a front end
  that looked and found nothing, and `end` the sound that says its text has ended, for a
  front end that knows it has (see "The three sounds"). `state` is answered with what
  the voice is doing now, the object of "The state" as one event, and a front end that
  has asked once is told again whenever any part of it changes (the sentence, what
  waits, the speed), at most about once a second. One that never asks is never told,
  so an older front end sees no event it
  does not know. The steering commands above keep their meaning: they act on the
  bridge's own reading and never leave it.
- **How it reads.** Each sentence goes through `prepare` as plain text and is a segment of
  its own with its id as the `source`. A sentence the rules leave nothing to say of is
  skipped, and the sentences around it are reported as they are. `language` null is found
  as `vc say` finds it, from the text of the first batch; the voice is chosen as `vc say`
  chooses it. An `append` goes into the same controller and takes its place in line as any
  final reply does: right behind the batch that plays when nothing else waits, so that it
  follows the sentences before it without a gap, and behind a reply of another front end
  that was waiting already. It names the batch it goes on from (`continues`), so that a
  replay of that batch, which gives way to anything new, does not give way to it: when a
  key has sent the voice back and the list reads the batch again, the batch is read to its
  end before the next one. A `read` or an `append` holds at most 5000 sentences and 200000
  characters, as many as `vc say` takes; more is an `error`.
- **One end for each `read`.** A `read`, with the `append`s that follow it, ends with exactly
  one `finished` or `stopped`. A new `read` while one is going on ends it: the old reading
  gets `stopped` with the reason `replaced`, and only then come the events of the new one.
  `finished` comes a little after the last sentence, because the bridge waits about a third
  of a second for an `append` that may be on its way. An `append` after the end is an
  `error`: the next batch is a new `read`. A `read` with nothing to say ends with `finished`
  at once. One that cannot start (the switch is off, no controller) gets an `error` and
  then `stopped`.
- **Where the voice is.** The bridge asks the controller about six times a second, with
  `since`, so that it tells every sentence the voice started, in order, however fast the
  voice is. `sentence` is written when the sentence changes. When a key brings the voice
  back into a reading that had ended, it is followed again and ends again.
- **Reasons.** `finished` is a text whose last batch the voice read to its end, whatever a
  key skipped or left inside it on the way. `stop` is the front end's own `stop`, answered at
  once, and only when there was a reading to end. `off` is the master switch. `replaced` is another reading
  having taken its place: this front end's next `read`, another reading in the same
  controller, or one the listener started elsewhere, which took the voice (the
  lock's record says `asked`). `interrupted` is anything else: a key, an interrupt,
  a controller that went away. A reading the listener stopped was `interrupted`
  also when a reply that had waited elsewhere is said next: that one took nobody's
  place.
- **Other front ends.** The bridge reads in a session of its own (`vc-say`), as `vc say`
  does: a reading a reader front end starts is one-time. A `read` takes the voice as
  `vc say --now` does: it interrupts a reading still going in `vc say`'s own controller,
  and the controller that is sounding, whichever session it belongs to (see "One voice
  at a time"), so what another front end was reading there is ended and what it had
  waiting is dropped; an agent's readings stay in the list, and a reader's leave it.
  A controller that was not reading, and only waited for the voice, keeps what waits:
  it is said after the new reading. Everything else the bridge does ends only the
  readings it added (`end`): `stop`, `quit`, the end of its input and a signal leave
  the readings of others alone, and when the bridge writes `finished` or `stopped` it
  sends `end` too, so its own readings leave the list. The controller keeps their fate
  for a moment (`ended` in the answer of `history`), which is how the bridge learns
  what became of them. A `key` is the one command that reaches them: it is the
  listener's key, and acts on whatever sounds. The bridge's readings are of the kind
  `final`, as `vc say` is: they cut an update or a step that plays and drop the ones
  that wait, as a reply does. They go in the order the readings came: a reply that
  another front end adds while the bridge reads waits for the voice in the controller
  of its own session and is read before a batch that is appended after it. A prompt
  line, which needs the user now, is said between two of its batches.
- **The end.** `quit`, the end of standard input and a signal end the bridge with status 0
  after it has ended its own reading. Status 1 is a failure, written to standard error.
  A line that is not JSON, or not a command, gets an `error` and the bridge goes on.

## Kinds and priorities

Every reading has a kind, and the kind decides where it waits, what it cuts and
what it drops. The rules are those of the plan of record ("Priorities and cutting" and "True verbose").

| Kind | What it is | It cuts, while it plays | It drops, while they wait |
|---|---|---|---|
| `final` | a final reply; also a reading the user asked for (`vc say`, the Quick Action, the bridge) | an update, a step, a ping | updates, steps |
| `update` | what the agent writes between its tool calls | a step | updates, steps |
| `prompt` | the prompt line: something waits for the user | an update, a step | steps |
| `step` | what the agent is doing now: "Reading.", "Running the tests" | a step | steps |
| `ping` | a line from another session: "Voice companion engine replied: the stream bug is fixed." | nothing | steps |

- **What waits** is said in this order: prompt lines, then final replies, then
  pings, then updates; within a kind, in the order they came. So a prompt line
  follows a final reply that plays, and is said before anything else that waits.
  The current session's reply goes before another session's ping, and a ping
  before an update: a long turn sends update after update, and behind them a ping
  would wait for the turn to end.
- **An update waits for the update that plays.** It is said to its end, and of
  the updates that come meanwhile only the newest waits: the voice falls behind
  the agent by one update at most. A final reply still cuts an update.
- **A reading that follows another is heard with it.** A final reply may name the
  reading it is said right after (`follows`), such as the line of the answers a
  question offers, which a front end says after the reply that asks it: "Choices:
  yes read them, or not now." It goes first in line while that reading plays or is
  paused, right after it while it waits, and nothing that comes later goes between
  them, so a prompt line or a ping waits for both. When that reading is over and
  something else was said after it, the reply is not said: heard then, it would
  seem to answer what was heard last. It is in the list all the same, after the
  reading it follows, and the answer says `added` false, `why` `late` and `listed`.
  A replay of the reading it follows does not give way to it, as to its own rest.
- **A cut is gentle.** The sentence being said finishes, then a pause of 300 ms,
  then the reading that cut it. A reading cut on its last sentence was simply
  played. A voice spoken one process a sentence is cut between two processes. A
  stream (a Siri voice, or Windows's own voice) is fed the rest of the reading
  at once, so it is asked to stop after the sentence it is saying. On macOS a
  Siri voice's stream (`speak.py`) is asked with SIGINFO, a signal macOS ignores
  unless a program listens for it (`speak.py` does from its start). An ask that
  comes before the stream listens is lost and asked again after the next sentence.
  On Windows `windows_voices.py` is asked with a `{"stop": true}` line on its
  input, which stays open until the reading is over. One helper and one
  PowerShell worker with the voice loaded (`windows_voices.ps1 -Action serve`)
  last for the reading; the next chunk is made while the current one plays. The
  worker is in a job object, so it ends with the helper even when the helper is
  ended at once (pause, stop, a key). The silence before a chunk's first words is
  not yet sound: an ask to stop in it leaves the chunk unsaid. A stream started
  while a cut stands is fed one sentence only. The stream says `began` when the
  words of a chunk begin and `spoke` when the chunk is said, so a chunk that a cut
  left unsaid is never counted as started. `VC_SPEECH_STREAM=0` brings back one
  process a sentence.
- **A prompt line is said in full.** Nothing cuts it but the listener: a key, an
  interrupt, a microphone that comes into use.
- **A step is said at once or never.** It is said only when nothing but a step
  or a replay plays and nothing waits, nothing is paused, no microphone holds
  speech and no other controller has the voice; otherwise the answer says `added`
  false and `why`: `playing`, `waiting`, `paused`, `held` or `elsewhere` (and from
  the client, `busy` or `version`, see "The protocol number"). A step that comes while a step plays cuts it, and a newer one
  replaces the one that waits for that cut: the newest wins, and the voice never
  falls behind the agent. A step that waits for that cut is dropped when the
  listener pauses, when a microphone comes into use and when a replay starts: it
  can no longer be said at once. The same words as the step said last, with nothing
  else said since, are not said again (`why` is `repeat`). A step is said a little
  quieter, at the same speed, as a cue is.
- **A ping waits for the pause between two readings** and never cuts one. A final
  reply cuts a ping that plays, after its sentence: the reply the ping announces was
  announced when the ping began, so Play reads it all the same. Pings
  that pile up are said one after another. When three wait, the next ones merge
  into one line of the word list, "One more session finished.", then "Two more
  sessions finished." and so on, and the answer says `merged`. A ping may name the
  session it speaks for (`sender`): a newer ping of that session takes the place
  of the one that waits, so a session that finishes twice before its ping is said
  is announced once, with its newest reply, and the answer says `replaced`. When
  the older one was merged, the line counts the session once and takes the newer
  reply.
- **Updates, prompt lines, steps and pings play live only.** The list, which the
  history, the replays and the previous and next keys go through, holds final
  replies. An agent's final replies stay in it, and so does an agent's own reading
  (`by` "agent", the speak tool). A reading a reader front end starts (`vc say`, the
  Quick Action, the reader bridge) is read as a final reply too, and cuts and drops
  what a reply does, but it is one-time: it plays in its own session and is in the
  list only while its text goes on; when the text ends, finished or stopped, it
  leaves the list (see "One voice at a time"). An update, a prompt line, a step or a
  ping is never in it: the keys never come back to one. While one plays, Previous
  acts from where the voice stopped last, and Next skips it and what waits plays:
  Next never goes back into the list from one, not even into a reply that was cut
  off before it (the owner: play what comes, by priority). A replay ends one that
  plays or that the listener paused, and it is gone (see below).
- **The list is a plain playlist.** A key that moves to a reading in the list plays
  it from there, and the readings after it follow in order to the end of the list;
  then the voice stops. Nothing remembers where the voice was before (the owner,
): whatever plays or is paused when a replay starts
  ends there, whatever its kind, and is not taken up again. A final reply cut off
  that way is in the list, so the list reads it from its start when it comes to it.
  What already waited when the run began (a prompt line, a ping, an update) is not
  new: it neither cuts the run nor ends it, and is said in its turn when the list
  has played to its end, or when Next leaves the newest reading of the list, which
  ends the run the same way. A reading of the list that still waits to be read has never
  been heard, so the list does not replay it: the run ends there, and the reading is
  read as it would have been anyway, live, after a prompt line or a ping that waits.
  From there on what comes waits or cuts by the rules above.
- **A replay gives way to anything new.** A replay is the listener's look back
  with the keys. A reading of any kind that comes while one plays, a step and a
  ping included, cuts it gently: the replayed sentence finishes, the short pause,
  then the new reading. Neither the replay nor the list it would have gone on
  with is taken up again; the keys bring them back. What already waited when the
  replay began does not cut it, and neither does the rest of the replayed reading's
  own text: a final reply that names it in `continues` (the reader bridge's next
  batch, see below) waits for its end, as it does behind a live reading.
- **A replay is spoken as the live reading is.** A Siri voice, and Windows's own
  voice, speak a replay through one stream, so its sentences do not tick and the
  next one is made while the current one plays; a voice of `say` speaks it one
  process a sentence. Pause, the keys and the cuts work on it as on a live one.

```python
answer = client.enqueue(session, "Running the tests.", reading_id, voice, rate, kind="step")
if not answer["added"]:
    print(answer.get("why"))    # playing, waiting, paused, held, elsewhere or repeat; busy or version
```

The look and the taking are one step of the controller, so no other reading can
come between them. A reading whose id was seen before is not taken again
(`duplicate`).

### The heartbeat

No hook fires while an agent thinks or a long command runs, so the line for a
silence, "Still working." (`step.still_working` in the word list), comes from the
controller's own timer. A front end arms it when a turn starts and renews it as
the turn goes on, and ends it when the turn ends:

```python
client.command(session, "heartbeat", on=True, after=20, turn=prompt_id, voice=voice, rate=rate)
client.command(session, "heartbeat", on=False, turn=prompt_id)   # the turn ended
```

- The line comes once the voice has been quiet for `after` seconds (twenty unless
  the front end says otherwise), counted from the arming or from the end of the
  last reading. It is a step: a little quieter, said at once or never,
  and the same words twice in a row are said once, so a long silence hears it
  once, until something else is said.
- Never while anything plays, waits or is paused, while a microphone holds speech
  back, while the voice is off, in a session that does not have the voice, or
  while the controller of another session is sounding. The silence is counted
  again after each.
- A prompt line means that something waits for the user: the heartbeat keeps
  quiet from then until the front end renews it, once the user has answered.
- `interrupt` (a double press, a new prompt's hush, `off`) ends it, and so does an
  arming that is not renewed for `lasts` seconds (ten minutes): a turn that the
  user stops can end with no word to the front end.
- A turn the user stops is seen sooner when the front end says how: `watch` names
  a file the agent writes to and `ends_on` the texts it writes there then (an
  agent's transcript, say, and the line it writes there when the user stops a
  turn). Before the line is said, the controller looks at what the file gained
  since the turn was first armed; once one of those texts is there, the turn is
  over and nothing is said. The controller only searches the file for the front
  end's texts: what they mean is the front end's. So a front end names each text
  whole: an agent may copy a stopped turn's line into what it writes for the next
  turn, after that turn was armed, in a form that differs only at its end (with a
  newline, say), and a text that matched the copy too would end the next turn's
  heartbeat unheard.
- `turn` names the turn. Once a turn is ended, a renewal of it that comes late
  arms nothing (`why` is `ended`), so a hook that runs after the end of its turn
  cannot start the heartbeat again.
- `status` says `heartbeat`: whether it is armed.
- `chime` true on an arming plays a short, quiet system sound (Tink, at 0.3 of
  full volume; on Windows, the system's notification sound) that says the user's
  message arrived, the plan's "Your message received"; the answer says `chimed`.
  Never with the voice off, in a session that does not have the voice, or while a
  microphone is in use. `afplay` plays it on macOS, `winsound` on Windows, or the
  program named in `VC_SOUND`; with a stand-in for `say` (`VC_SAY`) and none for
  the player, nothing plays, so no test makes a sound.

## Pings and where things stand

One session owns the voice: the session the user last sent a message in (see
`ownership.py`). The front end moves it there with `move` the moment the user sends
one, silently, marks that session current (`state.set_current`), so that the media
keys follow at once, and stops what the session it left was reading. A controller
marks its session current too when it starts a reading. Each writer writes the
pointer through a temporary file of its own, and a pointer that cannot be written
leaves the keys where they were and stops nothing else. Every other
session pings through the owner's controller, with the kind `ping`: one line when its
turn ends, "Voice companion engine replied: the stream bug is fixed.", then what the
user needs to do. A ping may carry the reply it announces, prepared as a final reply
is:

```python
client.enqueue(owner, line, reading_id, voice, rate, kind="ping",
               reply={"reading_id": reply_id, "text": text, "segments": segments, "language": "en"})
```

- **Play with nothing to take up reads the reply the last ping announced**,
  whichever session it came from: `resume` or `toggle` when nothing plays, nothing
  is paused and nothing waits, and no reader front end takes the key (see the reader
  bridge: one that does reads the selection, and hands the key back when there is none). A ping announces its reply when it starts to be
  said; one that was dropped before that announced nothing. The merged line ("Two
  more sessions finished.") announces the reply of the newest ping it took in. The
  reply is read as a final reply is, in the voice of the ping, but live: it belongs
  to the list of its own session, not to this one. Play again reads it again.
- **Each session's list is its own replies.** When the voice moves to a session,
  its front end sends that session's latest replies with `list`, oldest first, and
  they become the list, unheard: the keys start from the newest, and Previous and
  Next go through that session's replies, those it finished while another session
  had the voice included. What was in the list goes. While a reply of the list
  plays, is paused or waits, the list stays as it is and the answer says `why`
  busy.
- **Next with nothing newer says where things stand.** When Next finds nothing
  playing, nothing waiting and nothing newer in the list, or an empty list, the
  controller says one line, made by rules from the word list and the records of
  `standing.py`. It is said at once as a prompt line is, never put in the list, and
  the answer holds it as `standing`. First the session that owns the voice (or the
  controller's own, when nobody owns it): "Working for about three minutes. Last
  step: Running the tests.", "Waiting for you. Approval needed: run the tests." or
  "Done."; then the others: "Two other sessions are working. Voice companion engine
  waits for you. Question: push it?" (one other session that waits says what for;
  several are only named, and several of one name counted: "Docs and two web app
  sessions wait for you."). With nothing to say of anybody: "Nothing is running."
  No hook tells of a turn stopped with Esc, so a session that works and has sent no
  event for ten minutes says "No news for about forty minutes." instead of how long
  it works, and among the others it is not counted as working.
- **The records** are one small JSON file per session in `VC_HOME/status`, which
  the front end writes again at each event of the session and removes when it
  ends: `name`, `state` (`working`, `waiting` or `done`), `since` (the user's last
  message), `step` (the words of its last step), `waits` (the line of what waits for
  the user) and `at`. They hold no reply. A record nobody wrote for a day, or one
  written before the Mac started, is from a session that ended without a word: it
  is left out and removed.
- `vc next` starts a controller for the session that owns the voice when none
  runs, so that the line can be said. Like a press of Play that has something to
  read, a press of Next wins over a microphone that holds speech back.

### The voice of other sessions

The lines of other sessions may have a voice of their own, so that the user hears
at once that a line comes from elsewhere: one per language, as the main session
has (`voice.LANG`), kept in the setting `others_voices` (language to voice), which
`vc voice others NAME` sets for the language of the voice named and
`vc config others_voice.LANG NAME` for the language named. The session that has
the voice is the main session, and every other one is one of the other sessions.
A language with no entry, the default, has the main session's voice; `vc voice
others auto` clears every entry and `vc voice others LANG auto` one. An older copy
kept one voice, `others_voice`, which read the lines of its own language only and
left the others in the main session's voice without a word; the first reading of
the settings carries it over to the entry of its voice's language and deletes the
old key (`state._carried_over`). Removing a voice or an engine clears the entries
that name it, as it clears `voice.LANG`.

- **A line names the session it speaks for in `sender`.** A ping always did, for
  `_replace_ping`; the line of what waits in another session does too, and so does
  the reply a ping announces, which keeps its ping's `sender` when Play reads it.
  The controller reads a line in the voice of other sessions when its `sender` is
  not the controller's own session. A line that names none, such as `vc say`, a
  reply of the session itself, or a ping of the session itself at the rung of Ping,
  keeps the voice of all.
- **A line takes its language's entry** (`voices.for_others`): the entry of the
  line's language, or of that language without its region. It is put among the
  reading's voices per language, for the line's language, where it wins over a
  voice chosen for that language with `voice.LANG`. A language with no entry, or
  whose entry cannot read it now, keeps the voice it would have had: the main
  session's.
- **Any voice will do**: a `say` voice, a Siri voice, or an engine voice (Piper,
  Kokoro, eSpeak). Each reading starts its own speech process, or asks the engine
  server for its own voice, so two voices simply take turns. A server keeps every
  voice it has loaded: only the first line in a voice it has not loaded yet waits
  for that. The next sentence is prepared ahead only when the same voice reads it.
- **A hand-over keeps it.** When the voice moves on, the lines handed over keep
  their `sender` (protocol 5), so the controller they go to tells them apart the
  same way: a line of the session that has the voice now is read in the voice of
  all.

## One voice at a time

Every session has a playback controller of its own, and the rules above keep the
readings of one controller from talking over each other. One more rule holds between
the controllers: at any moment at most one controller on the machine has a reading
sounding (`sounding.py`). Without it, a ping that reached the controller of the session
with the voice was spoken on top of a selection that a reader app was reading in a
session of its own.

- **The rule is a lock.** A controller takes `voice.lock` in the state folder, with
  `flock`, before it starts a speech process. It lets the lock go when nothing of it
  sounds any more: its readings have ended and nothing waits there, or the listener
  paused it. So the voice stays with a controller from the first sentence of a
  reading to the end of the last reading that waits behind it. The kernel frees the
  lock of a controller that dies. The controller that has the voice writes its
  session and its process number into the file, and nothing of what it reads:
  `sounding.holder()` says who has the voice, without locking anything. It goes by
  whether that process still runs. A controller that waits for the voice asks the
  lock itself once a second: a record left by a controller that died, whose process
  number another process has since, is taken out, so nothing waits for ever.
- **What comes by itself waits.** A reply, an update, a prompt line or a ping that
  reaches a controller while another one has the voice is taken, and waits in line
  there by the rules of its kind. The controller asks again about ten times a second.
  The answer of `enqueue` says `voice` `elsewhere`, and so does `status` for as long
  as the reading waits. A step is said at once or never, so it is not taken (`why`
  is `elsewhere`), and the heartbeat keeps quiet.
- **What waited starts a beat after the voice is free,** a quarter of a second, and
  not the instant it is. That is the pause between two voices, as there is one
  between a reading that was cut and the one that cut it. It is also the listener's
  time: a reader app that ends its reading to read the next selection, or a pause
  that is taken back at once, lets nothing in between. A reading that comes while
  the voice is free starts at once. One that comes within the beat, behind what
  waits, gives no sound: its words are a moment away.
- **What the listener does takes the voice.** Play on a paused reading, Previous,
  Next and every other key that starts speech; a `read` of the reader bridge and
  `vc say --now`, whose readings say `take`; the switch. The controller that acts
  for the listener tells the one that has the voice `interrupt`, which ends what
  plays there and drops what waits, as `vc say --now` always did. It starts when the
  voice is free. A controller that does not give way
  within a second and a half keeps the voice: what was to start waits, and a
  paused reading stays paused.
- **A reader's reading is one-time and a session of its own.** `vc say`, the Quick
  Action and the reader bridge (web pages included) play in the controller `vc-say`,
  never in the agent's. While one sounds, it is what the listener attends to: the
  keys act on it (`key_session`), and nothing talks over it. A reply, an update, a
  prompt line or a ping of the owner's session that comes meanwhile waits in the
  owner's controller and gives the `arrived` sound once for each reading that comes;
  it is said when the reading ends, is paused or is stopped, by the rules that hold
  for what waits for the voice. Ownership (`owner.json`) is not touched: the reader's
  reading never moved the voice. It marks the session the keys follow current while
  it sounds, so that whoever stops what the voice was reading (the add-on's `follow`,
  when the user writes in a session) finds it; when it ends and nothing else plays,
  is paused or waits in its controller, the pointer goes back to the session with
  the voice (`ownership.owner`: the pinned one or the one the user last wrote in),
  or to nobody when there is none. The reading is thrown away when it ends, finished
  or stopped or replaced by a new `read`: it leaves the list, Previous, Next and Play
  find nothing of it (as on an empty list), and a second read of the same text is a
  new reading. Paused is not ended: it stays, and Play takes it up. The controller
  decides by the reading's `by` ("reader"), not by the name of its session.

- **Nothing slips into a take.** The voice is free for a moment in the middle of a
  take: between the reading that is ended and the one that starts, and for longer
  when the controller that is to read has to be started first. Whoever takes the
  voice for the listener says so before it ends anything (`sounding.take_begins`, the
  file `voice.taking`, whose age counts), and says when the take has come. Until
  then nothing that comes by itself starts, anywhere: what waited keeps waiting, and
  a reply that arrives in that moment waits too. A take that never comes is
  forgotten after three seconds. Without this, a reply that had waited would start
  in the gap, say a word and be cut off, and the take would drop it.
- **What only waited is not lost to a stop.** `vc say --now` and a `read` of the
  bridge stop what is being read before they read (`say.stop`): in the session with
  the voice, in `vc say`'s own, and in the one that is sounding. A controller there
  in which nothing plays or is paused, and whose readings only wait for the voice,
  is left as it is (`unless_waiting`): a ping that waited was not being read. The
  reading the listener asked for goes first in line where it is read, and what
  waited is said after it.
- **A pause frees the voice.** What waited in another controller is said then. Play
  on the paused reading takes the voice back, and the reading goes on with the
  sentence it was paused in. The keys still reach it when the other one has ended:
  with nothing sounding they act on the reading that was paused last (see "The
  state"), not on the session that spoke last.
- **A reading that reads on keeps the voice for a moment.** The reader bridge hands
  a text over in batches, and each batch says `reads_on`. The next batch is in line
  before the last one ends, so nothing of another controller comes between them.
  After the last sentence the controller keeps the voice for 0.8 seconds more: a
  batch that comes a moment late still goes first.
- **The keys act on what sounds.** A controller marks its session current when it
  takes the voice, so the media keys follow it. `vc play`, `vc pause`, `vc stop`,
  `vc previous` and `vc next` go to the reading that sounds, whichever session it
  is in, or with nothing sounding to the one that is paused where the keys act
  (see "The state"). `vc say` without `--now` says so when its text waits for the
  voice.
- **The switch is heard once.** `vc off` tells one controller to say "VC off.", the
  one that is sounding first, and it takes the voice for the line. The others are
  only told to stop. What still waits in a controller when the voice goes off is
  dropped: said when the voice comes on again, it would be old. `on` to a voice that
  is on already switches nothing, so it takes no voice: what waits there waits on.
- **Where the lock cannot be used,** as in a state folder that cannot be written,
  nothing waits: every controller speaks, as before there was a rule.

### The three sounds

Three short sounds say what no voice says, one meaning each. The engine plays them,
so every front end has the same ones.

| Sound | It means | When it is played |
|---|---|---|
| `arrived` | something came for the listener, and waits because another controller has the voice | once, when the reading comes: its words follow when that reading ends or is paused. A reading that takes the place of one that waited already (a newer update, a newer ping of the same session) gives none |
| `end` | the text that a reader front end handed over through the bridge has ended | when the front end asks for it with `cue`, after the `finished` of its last batch and with no `read` to follow. The bridge never plays it by itself: it cannot know whether the text goes on. Never for an agent's reply, and never over a reading that has begun meanwhile, in any controller |
| `nothing` | Play was pressed, and there is nothing to read | no reading to continue, no reader front end took the key (or there is none), and no reply waits. Also when a front end asks for it, having found nothing to read |

- A fourth sound is older and stays as it was: the chime for the user's own message
  that arrived (see "The heartbeat").
- The three are WAV files of the package, in `voice_companion/sounds`: sine tones
  with a short fade, soft and under half a second. `scripts/make_sounds.py` makes
  them, and says in its first lines which notes each one is.
- They are played as the chime is: by `afplay`, on Linux by `paplay` or `pw-play`,
  on Windows by `winsound`, or by the program named in `VC_SOUND`. Never while the voice is off, never while
  a microphone is in use, and never two sounds at once. Where no player is there,
  nothing is played, silently. With a stand-in for `say` and none for the player,
  nothing plays, so no test makes a sound.
- After the last sentence of a reading that reads on, the voice is kept for the
  moment in which the bridge decides that the reading is over. A front end that asks
  for `end` then is heard before what waited in another controller: the voice is kept
  until the sound has been heard. The sound is played with the voice. A request that
  comes after the voice was let go takes it again for the sound when it is free;
  when another controller has it by then, or the listener is taking it, the end
  goes unmarked (`played` is false).

### The state

What the voice is doing now is one object and one sentence, made in one place for
every front end (`sounding.now`). `vc state` prints the sentence and `vc state --json`
the object; `vc` alone shows the sentence among its lines.

```text
{"voice":"on","sounding":{"session":"vc-say","title":"Slack","paused":false,"by":"reader"},
 "waiting":[{"session":"s-one","name":"Voice companion engine","count":1}],
 "speed":1,"rate":204,"sentence":"Reading Slack."}
```

- `voice` is the master switch, `on` or `off`.
- `sounding` is null, or the reading that sounds or is paused: the key of its
  `session`, a `title` to show, whether it is `paused`, and `by`: `reader` when a
  reader front end started it (the bridge, `vc say`, the Quick Action), `agent` when
  an agent's session did.
- `waiting` lists the sessions whose readings wait, each with its `name` and a
  `count`: the session with the voice first, then by name. A reading counts for the
  session it speaks for, wherever it waits: a ping of another session waits in the
  controller of the session with the voice, and counts for the session that sent it.
- `speed` is the multiple of the normal speed, and `rate` the normal speed in words a
  minute, as in the bridge's `hello`.
- `sentence` is the first of these that is true: "Voice off." · "Reading TITLE." ·
  "Paused: TITLE." · "NAME has a reply waiting." or "NAME has N replies waiting.",
  for the first session of `waiting` · "Ready."
- The title of a reader's reading is the one its front end gave it (`label` in the
  `enqueue`: the name of the app the text is in, say), or "a selection". The title
  of an agent's reading is the name of its session, or of the session a line speaks
  for, or "a reply" when that session has no name. A title is never text of the
  reading.
- **Nothing new is written for the state.** It is read from what was there: the
  switch, the settings, and the record each controller keeps of its own session,
  `control/KEY.media.json`, which the Now Playing helper and a menu read too. That
  record says whether a reading plays there or is paused (`state`) and how many
  readings wait (`waiting`; a batch that goes on with a reading is more of that
  reading, and is not counted). It gained `waiting_by`, which says for which
  sessions they wait, three fields for the reading that plays or is paused:
  `by`, `label` and `sender`, the session a line speaks for, and `paused_since`,
  the time since when a reading is paused. A record whose
  controller is gone counts for nothing. The names come from the records of the
  sessions in `status/` (see "Pings and where things stand").
- **The line Next says is another matter.** "Where things stand" says how the work
  of the sessions stands, from those same records of the sessions. The state says
  what the voice is doing.
- **What the sentence names is what the keys steer** (`sounding.key_session`): the
  session whose reading sounds; with nothing sounding, the session whose reading
  was paused last, in whichever controller it is; else the session the keys are
  pinned to (`vc keys --session`), else the session that read last. A paused reading
  lets the voice go, and what is said meanwhile in another controller makes that
  session the last: the paused reading is still the one Play takes up. A reader's
  reading marks its session current only while it sounds: when it ends, its controller
  puts the pointer back to the session with the voice, the one pinned or the one the
  user last wrote in, or to nobody when there is none. The media-key helper
  goes by this rule. A key typed as a command (`vc play`, `vc next`) goes by it
  while a reading sounds or is paused; with neither it goes to the session with the
  voice, as it always did. So of several readings that are paused, each in a
  controller of its own, the one Play takes up is the one shown.

## A microphone in use

A voice that talks while its listener dictates, joins a call or records talks
over them, and the microphone can pick it up. So while something is playing,
paused, waiting or held, the controller looks at the audio system five times a
second, and once when a reading arrives (`microphone.py`; an idle controller
asks nobody otherwise). On the Mac it reads properties of CoreAudio and libproc
through `ctypes`, on Linux it asks PulseAudio or PipeWire through `pactl`, and
on Windows it reads Windows's microphone privacy records with `winreg`. It
never opens a microphone, needs no permission and records nothing.

The rule is the owner's ("the microphone interrupts anything"): the user is
speaking, so what plays would be talked over, and what waits, was paused or comes
meanwhile is stale once they have finished.

- **A microphone comes into use:** what plays or is paused ends at once, a replay
  included, and what waits is dropped. An agent's final reply stays in the history, so
  the previous key brings it back; a reader's reading leaves it, as when it is stopped.
  An update, a prompt line, a step or a ping plays live only and is gone. A reading
  the listener paused ends too: a pause is no shelter, and Play has nothing left to
  take up.
- **While it is in use,** nothing new is taken: the answer says `added` false and
  `why` `held`. A final reply still goes into the history, unheard (`dropped`),
  and the keys start from it, so Previous or Next, pressed once or twice, reads it
  from its start once the user has spoken; the answer says `listed`. An update, a
  prompt line, a step or a ping is dropped.
- **When it has been free for about a second,** readings are taken again. Nothing
  was kept for that moment, so nothing plays then. A controller that could not look
  for a while, because the Mac slept or it stood still, has forgotten what it saw
  before: it ends the hold once its looks have found no microphone in use for two
  and a half seconds. The built-in dictation, on a headset the only signal, needs a
  second to be recognised again, and then counts as it always does.
- **If the listener presses a key that starts speech while it is in use,** the
  listener wins: the hold ends, and what the key starts plays (Previous says the
  last reading again).
- **There is no setting** for it: the rule is always on. `vc` and `vc doctor` say
  when speech is held and name the program.

### What counts as a microphone

Measured on one Mac with silent watchers that logged the signals beside our own
playback, and kept as the reasons in `microphone.py`:

1. **A program records.** The default input device is running ('gone' on it).
   In the capture it ran only while the Claude app's dictation recorded and never
   while we played. A call or a browser that opens the microphone shows here too.
2. **One device for input and output,** as a headset can be. The device then runs
   whenever we speak, so its state means nothing. The programs whose own input flag
   is on are listed instead ('prs#' and 'piri'). The list leaves out Apple's speech
   service and every process of ours: the controller, what it started, the engine
   server and the media helper.
3. **The Mac's built-in dictation.** It does not run the microphone's device. The
   service behind it is `com.apple.CoreSpeech`. Its input flag is on, and its
   process (`corespeechd`) is busy. In a 27 second dictation it used at least
   0.03 s of CPU in every half second. In the twelve minutes around it, it used
   none. The CPU is read with `proc_pidinfo`, as a share of one core over half a
   second. Busy in two readings in a row is a dictation. About one and a half
   seconds without work is the end of it.

The input flag of `com.apple.CoreSpeech` alone never counts. It is on for the whole
of every reading by a voice of ours, and for a second or two after the sound stops.
A controller that took it for a microphone would pause itself the moment it began
to speak, drop the reading, start the next and pause again. A test reproduces that
trap.

### On Windows

Windows keeps, for each user, a Capability Access Manager record for every app
that has asked for the microphone, in
`HKCU\Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone`.
It is the store behind Settings > Privacy & security > Microphone, and it is the
one signal (`WindowsReader`, read with the standard library's `winreg`):

- A **packaged app** has its own subkey, named by its package family name
  (`Microsoft.WindowsSoundRecorder_8wekyb3d8bbwe`).
- A **desktop app** is under `NonPackaged`, named by the path of its executable
  with each backslash written as `#`
  (`C:#Program Files#Google#Chrome#Application#chrome.exe`). It is shown by the
  executable's file name (`chrome.exe`). A key nested under that top-level key
  belongs to the same app.
- An app is using the microphone while its `LastUsedTimeStart` is set and its
  `LastUsedTimeStop` is 0. Windows writes the stop time when the app lets the
  microphone go. A record with no start, a missing or non-numeric time, or a stop
  other than 0 is not in use: it could not be read.
- A record has no process id, so a held app is named without one (`chrome.exe`).
  Nothing of ours opens a microphone, so no process of ours has to be left out.

The rule is the same as on the Mac: a hold at once; released about a second after
the last look that saw the app; what is in use at the first look is background;
a hold ends at the ceiling. Windows's own dictation has no special signal: if
Windows records it in this store, it counts like any other app (not tested).

### Limits

- The built-in dictation rule rests on two dictations and some minutes of our own
  playback. So every hold, and the reason for it, is written to
  `~/.voice-companion/voice-companion.log` (never spoken), which lets daily use
  produce the evidence.
- A program that already uses the microphone when the controller first looks, in
  its first two seconds of looking, is taken for background listening and ignored
  until it has stopped once. Time in which the controller stood still while looks
  were wanted, as it does while it prepares its first reading, counts as 0.4 s at
  most: on a busy machine that took three seconds, used the first look up, and a
  dictation in use from the start was found only after it and taken for a person. A Mac that keeps `corespeechd` busy all the time, for a spoken
  wake word, loses the dictation detector in the same way. A dictation that is
  already running at that first look is not held either.
- No hold lasts longer than ten minutes with nothing about it changed. After that
  the held readings are released, the log says so, and the program is ignored until
  it has stopped once. Apple's speech service stayed listed for two minutes after one
  dictation; a noise filter keeps the microphone open for hours.
- A microphone that a program opens on a device other than the default is not seen.
- macOS itself silences other sound while its dictation listens. The owner heard the
  voice go quiet the moment a dictation started. The controller had not been told to
  pause, so it went on reading into that silence until the reading was over. Part of
  a reading was spoken unheard. That is one more reason for the pause.
- Not tested here: a headset that is one device for input and output, a call, a
  Mac without a microphone, and a Mac that listens for a wake word.
- On Windows a record is per app, not per device or stream: any app that records
  counts, including one recording from a virtual input, and the store does not say
  which device it opened.
- Only this user's session is asked. Another user's apps, and services outside the
  user's store, are not seen. A Windows that keeps no such store, or one where the
  store cannot be opened, says "cannot tell" and holds nothing; `vc doctor` says so.
- Windows writes the records itself. How quickly `LastUsedTimeStop` becomes 0 when
  an app starts and non-zero when it stops, and whether a zero can be left behind
  by an app that crashed, were not measured with a real recording on this PC. A
  record left at zero is subject to the same first-look and ceiling rules as any
  background listener.
- A browser or a call is named by its executable or package, not by the tab or the
  call; two apps in use at once are named separately.
- Not tested here: a real app recording through Windows's microphone, Windows's
  own dictation, a PC without a microphone, and Windows 10 (this PC is Windows 11).

### In the tests

The tests never look at the real audio system, which would make them depend on what
this Mac is doing. `VC_MIC` names a file that stands in for it, one line for each
thing that is true: `input running`, `same device`, `program 900 com.example.Rec`,
`app chrome.exe` (an app in Windows's privacy records), `dictation flag`,
`dictation busy`. A missing file is a quiet Mac. With `VC_SAY` set
and no `VC_MIC`, the controller sees a quiet Mac too. `VC_MIC_FIRST_LOOK` and
`VC_MIC_CEILING` shorten the two waits that would be too long to test. One test, in
`tests/test_microphone.py`, does read the real audio system. It checks that every
call works, that the values are of the right kind and that a look is quick enough
to be made five times a second. It decides nothing from what it finds.
The Windows reader's parsing is tested with invented store trees; its one real
test reads this user's microphone consent store, checks the shape of the records
and the speed of a look, and decides nothing from what it finds.

## Two copies on one Mac

The standalone reader keeps its copy of the engine in `~/.voice-companion/engine`.
A program that carries a pinned copy of the engine, such as a plugin, keeps it in
its own folder and records that folder in `~/.voice-companion/plugin-root`. Both
share the rest of `~/.voice-companion`.

**Which copy answers.** One small script at `~/.voice-companion/bin/vc` runs
`vc`, the Quick Action, the speak tool and the Now Playing app. The copy named in
`plugin-root` answers while its folder is there. Otherwise the standalone reader's
own copy answers, so a Mac that has only the reader has its `vc`, and so has one
with only a plugin. Where both are installed the reader app is the front of the
plugin: what it shows of an agent's sessions needs the plugin's commands, and one
copy does all the speaking, whichever of the two was installed first. The
standalone copy stays where it is, unused, and answers again when the plugin is
removed. It was the other way round until 2026-12-14; the script carries a number
(2 since then), and a copy never writes over a script with a higher one, so an
older copy cannot bring the old order back. `vc doctor` says which copy answers.

**What is shared.** The settings file, the master switch, the owner of the voice,
the private Python environment, the engines, the Now Playing app and the log.
A copy that does not know a setting keeps it when it saves another. The Now
Playing app in the home folder is only replaced by a bundle with a higher
`CFBundleVersion`.

**Playback.** A controller belongs to the copy that started it. A copy never
sends commands to a controller of another protocol: see above.

**Removing one.** `./install.sh --uninstall` stops the helpers that run the
standalone copy and removes `~/.voice-companion/engine`. If a plugin is still
recorded and present, the shared script goes on answering with the plugin's copy,
and the settings, the Quick Action and the downloads stay. If none
is left, everything under `~/.voice-companion` goes, unless `--keep-data` keeps the
settings and the downloads. Removing a plugin needs nothing from the reader: its
recorded folder stops counting once it is gone.

| In `~/.voice-companion` | Made by | Used by |
|---|---|---|
| `engine/` | the installer | the reader |
| `bin/vc` | whichever copy ran last, if its number is not lower | every copy |
| `plugin-root` | a plugin | the shared script |
| `config.json`, `disabled`, `owner.json`, `sessions.json`, `current` | any copy | every copy |
| `hints.json`, `keys-used` | the controllers | every copy |
| `system-voices.json` | any copy on a Mac: the lists of its voices, kept between starts | every copy |
| `voice.lock` | the controller that is sounding | every copy |
| `voice.taking` | whoever takes the voice for the listener, for the moment of the take | the controllers |
| `control/` | the controllers | every copy |
| `venv/`, `engines/` | `vc setup` | every copy |
| `VoiceCompanionMedia.app`, `media.*` | the controllers, and bridges that answer Play | every copy |

## Adding a front-end

A front-end needs a moment when it has text, and a way to say who owns the voice:

1. Take the text and call `prepare.languages_of` and `prepare.prepare`.
2. Call `client.enqueue(session, text, reading_id, voice, rate, kind, language)`.
   The `rate` of the setting is `state.speech_rate(config)`: the normal speed `rate` times
   the multiple `speed` (`vc speed 1.5x`, `vc faster`, `vc slower`), held to 90 to 400
   words a minute; the bare `config["rate"]` is the normal speed only. A reading that
   is given this number is said at its language's own speed times the multiple, if the
   setting `rate.LANG` names one. A reading that is going on keeps its speed: what is
   read next takes a new one, as it does after `vc speed 204`.
   It starts the controller of the session when none is running. The `kind` is
   one of "Kinds and priorities" above. To have cues, pass the reading as
   `segments=` (see "Cues on the way to the voice"); `text` stays the reading
   without its cues. A line of Voice Companion's own words comes from the word
   list: `words.say(key, **fields)` (see [words.md](words.md)).
3. If it reads in sessions, call `ownership.is_owner` first, so that only one
   session speaks.

A program that does this inside another project carries a pinned copy of the
engine, because an installer such as a plugin manager takes exactly one
repository.

## The family

One focused repository per front-end, so each has a page for its own users:

| Repository | For | State |
|---|---|---|
| `voice-companion` (this one) | text read from any app, the engine | works |
| `voice-companion-for-agents` | people who code with agents | works; carries a pinned copy of this engine |
| a browser extension | reading chat and web pages | planned |
| a Mac app | reading any app's window | planned |

Kokoro was chosen with this in mind: it runs on macOS, Linux and Windows through
ONNX Runtime, and in a browser through WebAssembly, so one voice can follow the
user to every front-end.
