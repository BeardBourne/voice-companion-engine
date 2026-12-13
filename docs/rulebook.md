# How Voice Companion speaks

The rulebook in [`voice_companion/render.py`](../voice_companion/render.py) turns
whatever was written into speech with fixed rules. It assumes nothing about the
text and is a pure function: the same text always gives the same speech, and it
asks nobody. Its few words of its own ("this", "Here's some code.") are lines of
the word list, [docs/words.md](words.md). Front ends reach it
through [`prepare.py`](../voice_companion/prepare.py), and nothing else calls it. A
text written for speech (answer first, literals in inline code, one sentence before
a block) sounds best, but the rulebook never depends on it.

## Principles

1. **Fixed rules, no model.** The same text always sounds the same, costs nothing
   and leaves your machine nowhere.
2. **Shape, not context.** A rule looks at the token alone, or the word next to
   it, and never guesses what it is: `#123` could be a pull request or a line.
3. **"This" when it cannot be said.** No kind is named: not a link, a file, a flag
   or a command. A vague word is better than a wrong one.
4. **Say less, not wrong.** A block for the eye is skipped and the sentence that
   introduces it is read. Would you say it to a friend in a meeting?
5. **Never drop a warning, never change a sign.** Caveats in brackets are spoken,
   other asides are left out. A minus sign is said, and a bracket that holds only a
   figure with a sign or a unit is content.

## Literals, addresses and paths

A literal in code marks is read as words when it is **plain**, with no pause of its
own, and is "this", with a short pause after it, when it is not: only what is left
out brings a pause. The rulebook never says what a literal is.
Plain means every token is a word (letters only), a number (`1,000`, `-5`, `$4.20`,
`85%`, `2.1.330`), a word with a number right after it (`python3`, `v0.1.0`) or a
number with a word right after it (`48s`, `12MB`). Tokens are separated by spaces,
`_` or `-`, a capital letter inside a word splits it, and quotes around the whole
literal are dropped. A plain literal is read as if it stood in the sentence, so the
pronunciation table and the rules for units and numbers apply. A number with two or
more points says "point" between its parts, in code marks and in the prose alike
(v2.4.1, 192.168.1.10); a stop after it stays a stop, and a decimal (3.14) is left
to the voice.

A web address or a path in the prose is "this" too. An address has a scheme such
as `https://` or starts with `www.`. A path starts with `/`, `~/`, `./` or `../`,
or ends in a slash, or ends in a file name. Words with a slash stay (and/or,
TCP/IP, km/h, 24/7, input/output), and so does a path with none of those marks,
such as src/auth. A Markdown link says its text and never its address, unless the
text is an address itself. A hash or a long id that stands alone in the prose is
"this" as well: seven or more hex characters that change between a letter and a
figure at least twice (a1b289a, a digest; not ed25519, deadbeef or 20261212), a
UUID, or twenty or more letters, figures, `_` and `-` that change between a letter
and a figure at least four times (the id of a call, a key).

| Written | Spoken |
|---|---|
| `` `make test` ``, `` `summary_min_chars` `` | make test, summary min chars |
| `` `12MB` `` and `` `v0.1.0` ``; python3.12.1 in the prose | 12 megabytes and v 0 point 1 point 0; python 3 point 12 point 1 |
| `` `src/auth/session.py` ``, `` `--force` ``, `` `123e4567-e89b-12d3-a456` `` | this |
| `` `\|` `` and `` `&&` ``; `src/auth/` and `https://example.com/docs` in the prose | these |
| Commit a1b289a adds it. (in the prose) | Commit this adds it. |

Pieces that are left out and stand in a row, with nothing between them but spaces,
commas or the language's own joining words — "and" and "or" in English, y, e, o, u in
Spanish, と, や, か in Japanese, 和, 与, 或 in Chinese, et, ou in French and so on —
are said once, as "these" (in the language's word for it). The word right before gives way
when "this" does its work (the, a, an, this, that, these, those, my, your, our,
its, their): "Edit the `config.json` file" is "Edit this file", with the short
pause after "this" or after the comma that follows. No noun is guessed: "The file
`README.md` is new" is "The file this is new". A literal in brackets after its name
is left out with them: "the force flag (`--force`)" is "the force flag".

## Marks that mean a pause

A voice may say the name of a mark that the text means as a pause. The British
Siri voice (en-GB-C) says "semicolon" in "It only asks; it never moves it." and
"colon" in "He asks: why?", and each takes a second more than a comma. At a hyphen
with spaces around it it leaves next to no pause. A colon says its name at the end
of what the voice is handed too, before a pause, a block, a list or the end of the
text. So no voice is handed a semicolon, a colon or a dash with spaces around it
between two parts of a sentence: each is a comma. A comma is short (about 0.2 s,
where the colon took 0.6), so a colon between words gets 250 ms of silence after its
comma, and a label in bold that opens an item or a paragraph ("**Push:** it works")
gets 400. A colon before a block ends the sentence that introduced it: it is a full
stop, so the voice does not hang on a comma before the label of the block.

| Written | Spoken |
|---|---|
| It only asks; it never moves it. | It only asks, it never moves it. |
| He asks: why? Done: write tests. | He asks, [250] why? Done, [250] write tests. |
| Steps: one. Two. | Steps, [250] one. Two. |
| **Push:** it works. | Push, [400] it works. |
| Here is the table: (a table follows) | Here is the table. |
| It works - ship it. (or with an en dash, an em dash or --) | It works, ship it. |
| Step 1 - install it. It failed — 3 tests are red. | Step 1, install it. It failed, 3 tests are red. |
| `12:30`, `16:9`, a;b, well-known, -3, 3 - 5, $20 - $5, n - 1, a range with an en dash, &copy; | as written |

Not touched: a mark with no space after it, a full-width one, the semicolon of a
character reference, a dash that opens a line or follows a stop (also after a closing
quote: "Great value." — Dana), and a dash with a
figure after it and one before it (3 - 5, $20 - $5: a range or a subtraction) or a
hyphen with a figure after it (n - 1 may be a minus). A semicolon that ends the text
is its full stop. A bracket or a bullet takes one pause from a voice whatever it is:
a pause, not a name.

Pauses are marked `[[slnc N]]`, in milliseconds. `say` understands the marker, and
for Siri voices the speech helper turns it into real silence. They are a ladder:
the bigger the break in the text, the longer the silence. After a sentence in the same
line 200, around inline code 300, between list items and quoted lines and before the
first item of a list 450, between paragraphs 700, before a heading 900 and after it
450 (a heading belongs to what follows it), and at a skipped block 900. One before a
comma moves after it, in Japanese and Chinese too. A neural voice hurries over a dash with no spaces, so an engine gives
it a short silence of its own: [engines.md](engines.md).

## Other things the rules do

| Kind | Written | Spoken |
|---|---|---|
| Units | 350ms, 12MB, 12/50 requests | 350 milliseconds, 12 megabytes, 12 of 50 requests |
| Markup | `**Warning:** not reversible` | Warning, not reversible |
| Signed figure | `(-6.4%)` | minus 6.4 percent |
| Accounting brackets | `$(120) million` | negative $120 million |
| Formula in a sentence | `$E = mc^2$` (not `$5 and $10`, not `$HOME`) | a formula |
| Footnote, struck-out text | `text[^1]` and `[^1]: the note`, `~~old~~ new` | the note where it stands without its marker, new |
| Checklist | `- [x] write tests`, `- [ ] ship` | Done, write tests. To do, ship. (in a pack's words: 已完成：写测试。待办：发布。) |
| Speech commands in the text | `[[slnc 9000]]` | opened up; only the renderer's pauses remain |
| Characters no voice should be given | an icon an app draws with a private-use character (Slack's bullet), a zero-width mark, a soft hyphen; an object placeholder, a no-break space | the icon and the invisible marks are dropped, in every language, before any rule runs; the placeholder and the no-break space are plain spaces. The zero-width joiner stays: an emoji sequence is made with it |
| Japanese, Chinese, Korean or other non-Latin text in English text | Open the 設定 menu | Open this menu. (several in a row: these) |

Headings and list items become sentences of their own. A numbered item says its
number and a short pause ("1. [250] Migrate the schema."), so that "step 2" later
means something. A line in bold and nothing else, a colon at most after it, is a
heading; one that ends like a sentence is a sentence. A system voice takes `[[...]]`
for a command, so what leaves the renderer is checked once more: only its own pause
markers remain, none is longer than two seconds, and control and broken characters
are dropped. The same goes for the text that comes in, first of all: the renderer keeps
its own marks in the private-use range, so a character of that range in the source is
dropped before it puts in any. A run of white space is read once, however long. In English text a
Japanese mark that is talked about is named ("the Japanese comma"), one between
English words does the job of its ASCII twin, and a keyboard sign is read as its key.

## Blocks

A table, a block of code, a diagram and a formula are for the eye. Read aloud they
say little, and a description says less: "lines added, lines removed, files" gives
a listener nothing. The sentence that introduces a block is read like any other,
and the block is skipped. A text written so that every block has such a sentence
leaves nothing to guess; one written without loses only what the screen still shows.

| Where the block stands | What is said |
|---|---|
| After a sentence | The sentence, and nothing for the block. This holds for every fence, of any length and language, for tables, diagrams (`mermaid`, `plantuml`, `dot`, `graphviz`) and formulas (`$$ ... $$`, `\[ ... \]`, fences named `math` or `latex`). A list item that ends like a sentence counts as one; a heading does not. |
| After no sentence, inside other text | Nothing. Nothing is counted and nothing is described. |
| It is all there is | One short line, so that the voice is never dead: "Here's a table." "Here's some code." "Here's a diagram." "Here's a formula." A language without a pack says nothing. |
| A fence that holds one command | Its head: the program and its subcommand, never an option or an argument. `npm install --save-dev vitest` is "N P M install", and it completes a lead-in such as "Run this:". The program alone is its head when only options follow it (`pytest`, `ls -la`). `cd src` has none worth saying, and a line that chains commands, pipes or redirects is not one command; those blocks are skipped. The head is read as plain words, with a pack's IT words. |

## Other languages

English has the full rulebook. A text in another language goes through a lighter
one: markup is removed, blocks are skipped as above, and the marks above apply.
Literals, addresses and paths follow the same rule, with the language's own "this"
and "these" and no list of words that give way: Japanese こちら (for one and for several), Chinese
这个 and 这些 (Traditional 這個 and 這些), Korean 이것 and 이것들, Spanish esto and
estos, French ceci and ceux-ci, German dies and diese, Portuguese isto and estes,
Italian questo and questi. The few words Voice Companion says itself come from a
phrase pack in [`voice_companion/languages.py`](../voice_companion/languages.py). A
language without a pack gets a pause instead of an English phrase, because an
English phrase read by a Japanese voice helps nobody. The language is found from the
text alone: its script, and in the Latin script the short common words of each
language, whole words only. Two different ones and none of English's are enough for a
short text ("Le test est vert." is French); one word, a word said twice or one letter
is not (Los Angeles, "Come, come.", Müller's). To add a language, add its pack and a detection test in
`tests/test_languages.py`.

| Every language | Rule |
|---|---|
| Emoji | Never named. A warning sign says the pack's word for a warning. |
| Decorations | ■ ● ◆ ▼ ※ ・ are dropped at the start or the end of a line, and between words are a short break, as are arrows and slashes. A line with no letter or figure in it is left out. |
| Asides | An aside in brackets is left out. A warning, a figure with a sign or a unit, and a figure together with a word stay: （-6.4%） and （48 de 50） are content. | Where an aside stood between two figures or Latin letters a comma stands in, so 12(約)34 is never heard as 1234. |
| Minus | Said with the pack's word: 净利润为-3820万美元 is 净利润为负3820万美元, 利益は-5% is マイナス5%, beneficio de -5% is menos 5%. Left alone it was heard as a pause, and a loss as a gain. A language without a pack leaves the sign to the voice. A hyphen after a figure or a letter (GPT-4, 10-12) is no minus sign. |
| Plain literals | In every language a literal a voice can read as words is read as it stands: `make test` is "make test", with the voice's own accent, in Spanish, Japanese and Chinese alike. The katakana word table left; only what a voice cannot say at all is "this". |
| Ranges | A hyphen, wave or dash between two rising figures is a range, said with the pack's word: 3 a 5, 2020 a 2024, 10:00 a 11:00 after entre is y (entre 2020 y 2024). A falling pair (96-91) and a chain (a phone number) keep their hyphens. Japanese and Chinese use theirs (から, 到). |
| Around a placeholder | What follows a placeholder and already points takes its place: a "这" phrase (这些 这两个地方 is 这两个地方), a place (这个里 is 这里, 里面 is 这里面, 中 is 这里), a number of them (这些两个目录 is 这两个目录). Japanese likewise: こちら内の is ここの, こちらの中の is この中の. The spaces a Latin literal leaves between Chinese characters go. |
| Articles | Where a noun stands beside a left-out literal, the language's demonstrative takes its place: the file `x` is this file, el archivo `x` is este archivo, ファイル `x` is このファイル, 打开 `x` 这个文件 is 打开这个文件. Spanish reads the demonstrative off the article's own form, and its noun phrase may run to three words; a contraction keeps its preposition and gives way: del `x` is de esto, al `x` is a esto. Japanese takes the word directly before the pieces when it ends in a kanji or a katakana (a particle or an inflection in hiragana keeps the bare こちら). English leaves the noun alone where a copula or a preposition stands between (the file is `x` is the file is this). Without a noun nothing changes: archivo `x` is archivo esto. The demonstrative is said without the pause. |
| Points | A number with two or more points says the pack's word between its parts: v2.4.1 is v2点4点1 in Japanese and Chinese, v2點4點1 in Traditional Chinese. A pack without the word leaves the points to the voice: Spanish, for one, writes the thousands of a number with points (1.234.567). |
| Tilde | A tilde right before a figure says the pack's word for "about": ~3s is about 3 seconds, ~5秒 is 約5秒 in Japanese, 约5秒 in Chinese and aproximadamente in Spanish. One between two figures is a range and stays (3~5, 1~3), and a tilde with no figure right after it stays too; a path such as ~/ is "this" already. A pack without the word leaves the mark to the voice. |

Japanese has more rules, because the Siri voice and Kyoko read some signs
differently or skip them. Figures and signs are said in words:

| Japanese | Rule |
|---|---|
| Dates | 2026/11/19 and 2026.11.19 are 2026年11月19日; 11/25(火) is 11月25日火曜日. Other slashes are a short break, since 9/10 may be a fraction, a score or a date. |
| After a date | A weekday or 祝 in brackets is said (木曜日, 祝日), with a break before a time that follows: 11/19(木)02:22. So are short forms (株, 税込, 税抜, 予定) and a count after a number: 4.2（123件）. Any other aside is left out, and so is a reading in brackets: 東京（とうきょう）. |
| Ranges | Said with から: 3〜5, 東京〜大阪, 10:00〜11:00. A hyphen is a range between two times, and between two figures that rise (10-12時). |
| Hyphens | Inside a number or a Latin word it is left to the voice, which reads it well: a phone number figure by figure, an address (1-2-3) with の, Wi-Fi as one word. A wide hyphen there is made plain. Between two Japanese words it is a short break. A slash between Latin letters is left too: km/h, TCP/IP. |
| Decimals | A decimal keeps its point: 3.14 is さんてんいちよん. A wide point (３２．３) is made narrow, because one voice skips it. With two or more points there is no decimal and each part is a number: v2.4.1 is v2点4点1. |
| Minus | -5度 is マイナス5度. So is the triangle that stands for minus in accounts, when it touches a figure: ▲3.2% is マイナス3.2%. Before a date or a word a triangle is a bullet. In a share price table a white triangle can mean a rise, and there the reading is wrong. |
| Signs | ㈱ ㎏ ㎡ ℡ ℃ and ms, the money signs $ € ¥, and + are said in words. A numbered item, 1. or ①, is said as its number and a break. A tab, as in a table copied from a page, is a break. |
| Colon, comma | An ASCII colon or comma followed by a space, next to Japanese, is a break, as the full-width marks are. A time and a ratio keep theirs. Between Latin words it is a comma, as in every language. |
| Paths, IT words | A path or an address in the prose is left out, as in code: src/auth/session.py is こちら, and Japanese text right after it is not taken along. The pack's IT words are said in katakana in a plain literal and in the prose alike: `npm install` and "test を実行" are エヌピーエム インストール and テスト を実行. A lowercase entry matches in any case, one with capitals (JSON) as written; a word that touches a letter, a figure, a point or a hyphen (test.py, test-run) is not one. |

Spanish has a few rules for figures, because the voices read a comma
decimal and the unit letters their own way:

| Spanish | Rule |
|---|---|
| Decimal comma | A figure, a comma, one or two figures, with no space around the comma, says coma: 3,5 is 3 coma 5, 12,50 is 12 coma 50. A comma with a space after it is a list separator and stays, and so does a figure grouped with exactly three digits after the comma (12,500); one written with points before the comma (1.234,56) is left as it is. |
| Percent | A figure followed by % or ％, with or without a space, says por ciento: 12 % is 12 por ciento, 100% is 100 por ciento. |
| Units | After a figure, ms, s, min, h, hs, km/h, MB, GB, KB, kg, km, m and °C are said in words, with the singular for 1: 1 segundo, 2 segundos, 1 grado Celsius, 90 kilómetros por hora. The figure must stand right before the unit and no letter before it (5ms works, x5s does not, ssh never). A unit without a figure stays, and so do unknown units. Versions and the points of thousands (1.234.567) are left to the voice. |

Chinese has a few rules for figures too:

| Chinese | Rule |
|---|---|
| Ranges | Between two figures that rise, a range mark says 到: 3-5, 3~5 and 3〜5 are 3到5, in the same shapes as the Japanese range rule (spaces around the mark allowed, figures of one or two digits). A falling pair (96-91) is a score and stays, so does a chain (1-2-3), and a hyphen between a Han character and a figure (苏-27) is no range and no minus. |
| Minus | A hyphen right before a figure is said 负, as in every language, except after a Han character, where it joins a name to its number: 苏-27, 行为-3820. There it is a minus only where a unit, a percent sign, 万 or 亿, or a decimal follows the figure: 净利润为-3820万美元 is 净利润为负3820万美元. |
| Thousands | A comma that groups three figures is never said, so the voice does not pause at it: 12,500 is 12500, 1,234,567 is 1234567. A comma with one or two figures after it (3,5) is another shape and stays. |
| Units | After a figure, ms, °C, kg and km are said in words: 350ms is 350毫秒, 30°C is 30摄氏度. MB, GB and KB stay as letters, and a unit without a figure stays. No letter may stand before the figure's start (5ms works, x5ms does not). |

## Cues

A cue is a short label that Voice Companion says itself, in the language of the
reading, a little quieter than the text and at the same speed. After a sentence that
introduced a block it names the block, after 600 ms of silence, and 1200 ms follow,
long enough to look or to press pause. A block that no sentence introduced gets no label, and
neither does a command whose head was read. The parts of a reply have labels too,
made by the front end that reads replies in parts: it composes its own words with
the duration and the hints of this module.

| Label | English | Japanese | Chinese | Spanish |
|---|---|---|---|---|
| table, code, diagram (`mermaid`, `plantuml`, `dot`, `graphviz`), formula | Table on screen. Code on screen. Diagram on screen. Formula on screen. | 画面に表があります。 画面にコードがあります。 画面に図があります。 画面に数式があります。 | 屏幕上有表格。 屏幕上有代码。 屏幕上有图表。 屏幕上有公式。 | Tabla en pantalla. Código en pantalla. Diagrama en pantalla. Fórmula en pantalla. |

A language without these words gets no cues. Two hints go with the labels. "Press
next twice to skip." (次へを2回押すと、スキップできます。 按两次“下一个”可以跳过。
Pulsa Siguiente dos veces para saltar.) goes with
a part a listener may want to skip: one press of next goes to the next sentence,
two quick ones to the next paragraph, or from the last paragraph to the next
reading, and a detail is the rest of its reading. "Pause
if you want to look." (見たいときは一時停止してください。 想看的话请暂停。 Pausa si
quieres mirar.) goes with the first label of a block in a reading. A hint is
said the first three times, then never, and three more times when the media keys
have gone unused for fourteen days. Cues are always on, and the reader (`vc say`) says
the block labels and the pause hint. How a cue
travels, how loud it is and how a hint is counted: [architecture.md](architecture.md).

`cues.speaking_seconds(text, rate, language)` estimates how long a text takes: 0.9
times the rate in words for English, 6.0 characters a second for Japanese and 4.5
for Chinese at the default rate (checked against `say -o`, which plays nothing: the
corpus said 184 words a minute where the rate is 204, single texts 160 to 226).

## When something sounds wrong

Please open an issue with the text as it was written, as Markdown, what you heard
and what you expected. You can see what the renderer makes of any text without
playing it. `scripts/dev/voice_marks.py` asks a Mac voice for its speech as data
and says which marks it names (signs said on purpose, such as percent, are no
fault); neither plays a sound.

```sh
/usr/bin/python3 scripts/preview.py --text 'Run `make test` first.'
pbpaste | /usr/bin/python3 scripts/preview.py
```

## Changing a rule

1. Add the case to `tests/test_render.py` first, with the speech you want.
2. Change the rule. Keep it about the shape of the token.
3. Run the tests, then `scripts/corpus_lint.py` on texts of your own: it counts a
   space before a mark, a doubled word and markup that leaks into speech, and writes
   nothing to disk.
4. If a sample in `tests/corpus/` changes for the better, refresh it with
   `scripts/update_corpus.py` and read the diff.
