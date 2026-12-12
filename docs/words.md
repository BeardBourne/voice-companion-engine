# The word list

Everything Voice Companion says in words of its own, and never the agent's or the
user's, comes from one word list:
[`voice_companion/themes/default/en.json`](../voice_companion/themes/default/en.json),
read by [`voice_companion/words.py`](../voice_companion/words.py). It is one flat JSON
object of keys and lines. A line may hold fields in braces, which the code that says
it fills:

```python
from voice_companion import words
words.say("prompt.approval", action="stop the old controller")
# "Approval needed: stop the old controller."
```

- A line that begins with a field begins with a capital letter, unless the first word
  of the field has a capital inside it: "iOS tools replied" keeps the name as it is.
- A field that ends with a mark that ends a sentence (".", "!", "?", "…", or the
  Japanese and Chinese "。", "！", "？") takes the place of a full stop right after it,
  so "Approval needed: push it now?" never becomes "...now?.".
- A field's spaces and line breaks are folded into single spaces. Nothing else in a
  field is changed: a front end passes the line it composed through `prepare`, as it
  does any text, before a voice says it.
- `words.number(2)` is "two", from the `number.` lines; a count the list has no word
  for is said in figures.

The default theme has a word list for Japanese, Simplified Chinese and Spanish
too: `ja.json`, `zh.json` and `es.json` hold the same keys as the English one,
translated. A front end does not pass a language to the list yet, so the
English lines are the ones said; the other files are data for that. Their
wording is new and has no native speaker behind it yet: it should be checked
by one before it is trusted. The renderer's and the cues' words for those
languages still live in `languages.py` and `cues.py`. A theme is a file of its own,
`themes/<theme>/<language>.json`, that holds only the lines it changes. A line it
leaves out, and a line of its own that does not fit (a field the caller does not
give, a brace out of place), is the default's. A theme cannot add a key.

The lines are written as they are said. `/vc` in writing is a path to the rulebook
and would be said as "this", so the first-run line says "slash V C".

## The rulebook's own words

Said by the renderer (`render.py`) in English. Another language has the same words
in its pack in `languages.py`.

| Key | Line | When it is said |
|---|---|---|
| `rulebook.this` | this | in place of something the voice cannot say: a path, an address, a literal that is not plain words, a script the voice cannot read |
| `rulebook.these` | these | the same, for several such pieces in a row |
| `rulebook.code` | Here's some code. | a text that is nothing but code |
| `rulebook.table` | Here's a table. | a text that is nothing but a table |
| `rulebook.diagram` | Here's a diagram. | a text that is nothing but a diagram |
| `rulebook.formula_block` | Here's a formula. | a text that is nothing but a block of mathematics |
| `rulebook.formula` | a formula | in place of a formula inside a sentence |
| `rulebook.done` | Done: | before the ticked items of a checklist |
| `rulebook.todo` | To do: | before the open items of a checklist |
| `rulebook.minus` | minus | the sign of a figure in brackets: "(-6.4%)" |
| `rulebook.negative` | negative | a figure written the way accounts write it: "$(120)" |
| `rulebook.about` | about | a tilde right before a figure: "~3s" is "about 3 seconds" |
| `rulebook.warning` | Warning | the warning sign |

## Labels, hints and how long a reading takes

Said a little quieter than the text and at the same speed, as cues (`cues.py`).

| Key | Line | When it is said |
|---|---|---|
| `cue.table` | Table on screen. | after the sentence that introduced a table |
| `cue.code` | Code on screen. | after the sentence that introduced a block of code |
| `cue.diagram` | Diagram on screen. | after the sentence that introduced a diagram |
| `cue.formula` | Formula on screen. | after the sentence that introduced a formula |
| `hint.skip` | Press next twice to skip. | after a front end's label of a long part, the first few times |
| `hint.pause` | Pause if you want to look. | after the first label of a block in a reading, the first few times |
| `duration.one` | about one minute | after a front end's label of a part that takes about a minute: "Answer, about one minute." |
| `duration.more` | about {count} minutes | the same for longer parts; `count` is a number in words |
| `number.1`, `number.2`, `number.3`, `number.4`, `number.5`, `number.6`, `number.7`, `number.8`, `number.9`, `number.10` | one to ten | a count said in words, by `words.number` |

## Prompt lines

One line for each thing that waits for the user, said at once and in full. The `action` of an
approval line is what the call does, in plain words and never a path or a command: for a shell
command, the agent's own description of it as the agent wrote it; where there is none, or for
any other tool, one of the `prompt.action_` lines, which name the kind of work.

| Key | Line | When it is said |
|---|---|---|
| `prompt.approval` | Approval needed: {action}. | a tool call waits for permission; `action` is what the call does, in words |
| `prompt.approval_plain` | Approval needed. | the same, when nothing says what waits: a notice of the host that names no tool, for a wait no other line announced |
| `prompt.question` | Question: {question} | the agent asks the user a question; `question` is its words |
| `prompt.choices` | Choices: {choices}, or {last}. | after such a question, the answers the host offers under it as buttons, when there are two or more and what was said does not name them all; `choices` holds every answer but the last, with commas between them, and `last` is the last. Each is the agent's words without a comma of its own: the commas tell the answers apart, and "Yes, read them" said with its comma would sound like two |
| `prompt.plan` | A plan waits for approval. | a plan waits to be approved |
| `prompt.form` | A tool asks you to fill in a form. | a tool server asks the user to fill in a form |
| `prompt.page` | A tool asks you to open a web page. | a tool server asks the user to open an address, as a sign-in asks |
| `prompt.action_command` | run a command | the `action` of an approval line, for a shell command that came with no description of its own |
| `prompt.action_edit` | edit a file | the same, for a tool that edits a file |
| `prompt.action_write` | write a file | the same, for a tool that writes a file |
| `prompt.action_web` | open a web page | the same, for a tool that fetches a web page |
| `prompt.action_network` | connect to the network | the same, for the sandbox asking to let a command reach an address |
| `prompt.action_read` | read a file | the same, for a tool that reads a file |
| `prompt.action_search` | search the files | the same, for a tool that searches files by name or content |
| `prompt.action_web_search` | search the web | the same, for a web search |
| `prompt.action_plan` | start planning | the same, for the agent asking to enter plan mode |
| `prompt.action_skill` | use a skill | the same, for a skill |
| `prompt.action_server_tool` | use {tool} | the same, for a tool of a tool server; `tool` is its name as the host shows it, in words: "use create issue" |
| `prompt.action_tool` | use a tool | the same, for any other tool, and for a tool of a tool server whose name cannot be said |

## Pings

A line from a session other than the current one, or from the current one in Ping mode.
What the user needs to do follows it: the prompt line of what waits, or the question the reply
ended on (`prompt.question`). A prompt that waits in another session is said as its prompt line,
after `ping.waits`.

| Key | Line | When it is said |
|---|---|---|
| `ping.replied` | {session} replied: {sentence} | a turn of another session ended; `session` is its name, `sentence` the opening of its reply (the plugin gives its first paragraph) |
| `ping.finished` | {session} finished. | the same, for a reply with no sentence to say |
| `ping.waits` | {session} waits for you. | before the prompt line of something that waits for the user in another session |
| `ping.another_session` | Another session | the name of a session whose own name cannot be read |
| `ping.home_folder` | home folder | the name of a session with no title that runs in the home folder, whose own name is the login name and would sound like a person |
| `ping.failed` | {session} stopped on an error. | a turn ended on an error, such as a rate limit, instead of with a reply; said as a ping by another session, and at once by the current one |
| `ping.one_more` | One more session finished. | more than three pings wait: the one past the third |
| `ping.more` | {count} more sessions finished. | more than three pings wait: the ones past the third; `count` is a number in words |

## Steps

What the agent is doing now, said the moment it starts, a little quieter.
A front end fills a field with the agent's own words only when they can be said
as they stand; otherwise it says the line without the field.

| Key | Line | When it is said |
|---|---|---|
| `step.reading` | Reading. | the agent reads a file |
| `step.searching` | Searching. | the agent searches files |
| `step.editing` | Editing. | the agent edits a file |
| `step.writing` | Writing. | the agent writes a file |
| `step.browsing` | Browsing. | the agent fetches a web page |
| `step.tool` | Using a tool. | any other tool |
| `step.command` | {action}. | the agent runs a command; `action` is the agent's own description of it, in the "-ing" form in English: "Running the tests." |
| `step.command_plain` | Running a command. | the same, when the command has no description that can be said |
| `step.task` | {task}. | a step of the agent's task list starts; `task` is its words in the present form: "Checking the queue rules." |
| `focus.session` | The voice moved to a session: "VC focused on {name}." |
| `step.web_search` | Searching the web for {query}. | a web search; `query` is what it searches for |
| `step.web_search_plain` | Searching the web. | the same, when the query cannot be said |
| `step.helper_starts` | A helper starts: {task}. | a helper agent starts; `task` is its description |
| `step.helper_starts_plain` | A helper starts. | the same, when the description cannot be said |
| `step.helper_done` | The helper is done. | a helper agent finished |
| `step.finished` | Finished. | a step of the task list, or a long step, finished |
| `step.failed` | Failed. | a step failed |
| `step.compacting` | Making room in the conversation. | the conversation is compacted |
| `step.still_working` | Still working. | the heartbeat: nothing was said for a while inside a turn; said by the playback controller's own timer |

## Where things stand

Next, pressed when nothing plays, nothing waits and nothing newer is in the list, says one line
made of these (`standing.py`): the current session first, then the others. It is said as a
prompt line is, at once, and kept out of the list. The current session is the one the user last
sent a message in.

| Key | Line | When it is said |
|---|---|---|
| `status.working` | Working for {duration}. | the current session's turn runs; `duration` says for how long, since the user's last message, in one of the lines below |
| `status.quiet` | No news for {duration}. | instead of `status.working`, when the current session has sent no event for ten minutes: Esc may have stopped its turn, which no hook tells, or one step runs long; `duration` says for how long. Such a session among the others is not counted as working |
| `status.step` | Last step: {step}. | after that, the words of the step it took last, when they are known |
| `status.waiting` | Waiting for you. | something waits for the user in the current session; the line of what waits follows |
| `status.done` | Done. | the current session's turn ended, and nothing waits |
| `status.idle` | Nothing is running. | there is nothing to say of any session |
| `status.one_working` | One other session is working. | the turn of one other session runs |
| `status.more_working` | {count} other sessions are working. | the turns of several run; `count` is a number in words |
| `status.one_waits` | {name} waits for you. | something waits for the user in one other session; `name` is its name. The line of what waits follows, as it does after `ping.waits` |
| `status.more_wait` | {names} wait for you. | the same in several; `names` are their names, joined by `status.and`, each name once: several sessions of one name are counted with `status.same_name` |
| `status.same_name` | {count} {name} sessions | several waiting sessions of one name, as one of `names`; `count` is a number in words, and `name` is the name they share |
| `status.and` | {names} and {last} | how names are joined: `names` holds all but the last, with commas between them, and `last` is the last. A ping joins the items of a list it says the same way |
| `status.less_than_a_minute` | less than a minute | the `duration` of a turn that has run less than a minute |
| `status.minute` | about one minute | the same, about a minute |
| `status.minutes` | about {count} minutes | the same, several minutes; `count` is a number in words |
| `status.hour` | about one hour | the same, about an hour |
| `status.hours` | about {count} hours | the same, several hours; `count` is a number in words |

## Brief

In Brief mode a front end asks the agent, once at the end of a turn, for a spoken
version of its reply, and the agent hands it to the speak tool, which reads it as a
final reply. The request itself is not here: it is not said, it names the tool the
way one harness shows it, and a theme must never change what the agent is asked. It
is the front end's own text.

| Key | Line | When it is said |
|---|---|---|
| `brief.unavailable` | Brief mode is not working in this session, so replies are read as written. Start a new session to use it. | once, before the reply, in a session where the agent gave no spoken version when it was asked; the session then reads its replies as Read mode does. Most often it started before the speak tool was installed |

## Other lines, and the words of Confirm

| Key | Line | When it is said |
|---|---|---|
| `test.sound` | Voice Companion test. If you can hear this, speech works. | `vc test` with no words of its own |
| `first_run` | Voice Companion reads replies aloud. Press play or pause twice quickly to stop a reading, and type slash V C to change what is read. | the first time Voice Companion runs, on a Mac where the media keys work (one press only pauses, so the line says twice) |
| `first_run.no_keys` | Voice Companion reads replies aloud. Type slash V C stop to stop a reading, and slash V C to change what is read. | the same, on a Mac without the media keys (no PyObjC, or the keys are off), where the play key does nothing |
| `confirm.confirm_words` | yes, y, go ahead, do it, go on, correct, right, you're right, you are right, you're correct, you are correct | not said: the replies that confirm a restated request at once, with commas between them |
| `confirm.decline_words` | cancel, no, never mind | not said: the replies that drop it at once, the same way |
| `confirm.and` | and | not said: the word that may join two replies of one list, as in "yes and go ahead" |

The words of Confirm are matched, never said. The front end compares the user's reply
with them: a reply made only of the phrases of one list, in any order, repeated, and
with `confirm.and` or the marks of dictation between them, settles the request at
once; any other reply is the agent's to judge. Capitals and the marks that dictation
adds (a full stop, a comma, a question mark) do not count, and a phrase is matched as
whole words: "yesterday" is no "yes". An apostrophe is a mark too, so it splits a
word, in a reply and in a list alike: "you're" is "you re", and "youre" is another
word. The two lists are the defaults of the front end's settings `confirm_words` and
`decline_words` (`vc config confirm-words "yes, go ahead"`), so a theme or another
language writes its own lists here. The phrases of a list are separated by commas:
the comma, or the one of the language, such as 、 and ， in Japanese and Chinese or ،
in Arabic. A theme writes them as plain words; a phrase of nothing but marks is never
matched.
