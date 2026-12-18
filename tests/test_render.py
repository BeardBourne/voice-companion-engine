#!/usr/bin/env python3
"""Tests for the pure renderer, including the owner's voice feedback."""
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from voice_companion import render  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: nothing but the code it hands to a new
# Python, whose imports count.
REACHES = []


def plain(text):
    return re.sub(r"\s+", " ", re.sub(r"\[\[slnc \d+\]\]", " ", text)).strip()


def no_pause_before_punct(text):
    return not re.search(r"\s+[.,;:!?]", plain(text))


class RendererTest(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(render.render(""), "")

    def test_no_pause_or_space_before_punctuation(self):
        cases = [
            "It runs `npm run dev`. The file is here.",
            "Deploy with `aws s3 ls` now.",
            "Open the `settings.json` file.",
            "Run `python3 speak-reply.py` with `--force-with-lease`.",
            "See <https://name.awsapps.com>.",
            "The `the clear` folder.",
            "Edit `src/auth/session.py`, then run `make test`; see `--force`, `a.b`.",
        ]
        for case in cases:
            out = render.render(case)
            self.assertTrue(no_pause_before_punct(out), (case, out))

    def test_a_command_is_read_as_words_when_it_is_plain_and_has_no_article(self):
        cases = {
            "Deploy with `aws s3 ls` now.": "Deploy with A W S S 3 ls now.",
            "It runs `npm run dev`.": "It runs N P M run dev.",
            "It runs `npx foo`.": "It runs N P X foo.",
            "Use `ssh host`.": "Use S S H host.",
            "Use `scp file host:`.": "Use this.",
            "Use `git push --force-with-lease origin main`.": "Use this.",
        }
        for case, expected in cases.items():
            out = plain(render.render(case))
            self.assertEqual(out, expected, case)
            self.assertNotIn("command", out)

    def test_a_literal_that_is_not_plain_is_this_whatever_it_is(self):
        for literal in (
            ".gitignore", ".env.local", "docs/sessions/2026-11-20.md", "*.ts", "$HOME", "GET /api/session", "0x1F",
            "AWS_PROFILE=duo-development", "VOICE = \"Kate (Enhanced)\"", "008c05f46d..6cbe2cca5a", "@user[bot]",
            "{\"matcher\":\"*\"}", "feature/#13159DuoDev", "Serena (Premium)", "--dry-run", "git push --force origin main",
            "https://example.com/guide", "127.0.0.1:8080", "a1b2c3d", "#123", "x => x * 2", "a, b", "k8s", "5\u20ac",
        ):
            self.assertEqual(plain(render.render("` %s `" % literal)), "this.", literal)

    def test_a_plain_literal_is_read_as_words_whatever_it_is(self):
        cases = {
            "` v1.2.3 `": "v 1 point 2 point 3.",
            "` 1_000_000 `": "1 000 000.",
            "` summary_min_chars `": "summary min chars.",
            "` enqueueIfIdle `": "enqueue If Idle.",
            "` full `": "full.",
            "` \"auto\" `": "auto.",
            "` 'auto' `": "auto.",
            "` python3 `": "python3.",
            "` HTTP 404 `": "H T T P 404.",
            "` agent-voice `": "agent-voice.",
        }
        for case, expected in cases.items():
            self.assertEqual(plain(render.render(case)), expected, case)

    def test_control_tokens_are_not_data(self):
        for token in ("[[slnc]]", "[[slnc 450]]", "[[volm]]"):
            out = render.render(f"`{token}`")
            self.assertEqual(plain(out), "this.")
            self.assertNotIn("slnc 450", out)
            self.assertNotIn("volm", out)

    def test_pronunciation_lexicon(self):
        cases = {
            "The API is down.": "The A P I is down.",
            "JSON and YAML.": "jason and yam el.",
            "The SQL query.": "The sequel query.",
            "kubectl and k8s and nginx and mise.": "kube control and kubernetes and engine x and meez.",
            "stdout and stderr and stdin.": "standard out and standard error and standard in.",
            "The UUID and the ID and the OS.": "The U U I D and the I D and the O S.",
            "The URL and the HTTP request.": "The U R L and the H T T P request.",
            "The AWS SDK.": "The A W S S D K.",
        }
        for case, expected in cases.items():
            self.assertEqual(plain(render.render(case)), expected)

    def test_parentheticals_omitted(self):
        self.assertEqual(plain(render.render("The voice (Stephanie) is live.")), "The voice is live.")
        self.assertEqual(plain(render.render("`Serena (Premium)`")), "this.")
        self.assertEqual(plain(render.render("`VOICE = \"Kate (Enhanced)\"`")), "this.")
        self.assertNotIn("テスト", plain(render.render("これは（テスト）です")))
        self.assertNotIn("(", plain(render.render("Use (this) and (that) now.")))

    def test_blockquote_list_heading_pauses(self):
        blockquote = render.render("> rate 204\n> live hook at")
        self.assertIn("[[slnc 450]]", blockquote)
        self.assertEqual(plain(blockquote), "rate 204. live hook at.")
        bullet = render.render("- rate 204\n- live hook at")
        self.assertIn("[[slnc 450]]", bullet)
        self.assertEqual(plain(bullet), "rate 204. live hook at.")
        heading = render.render("## Rate 204\n## Live hook")
        self.assertIn("[[slnc %d]]" % render.PAUSE_HEADING, heading)
        self.assertIn("Rate 204", plain(heading))
        self.assertIn("Live hook", plain(heading))

    def test_heading_gets_a_longer_pause(self):
        out = render.render("Intro.\n\n## Current state\n\n37 tests pass.")
        self.assertEqual(out, "Intro. [[slnc %d]] Current state [[slnc %d]] 37 tests pass."
                         % (render.PAUSE_HEADING, render.PAUSE_AFTER_HEADING))
        self.assertIn("Current state", plain(out))
        self.assertIn("37 tests pass", plain(out))

    def test_units(self):
        cases = {
            "It takes 204 ms.": "It takes 204 milliseconds.",
            "It takes 1 ms.": "It takes 1 millisecond.",
            "2.5s and 5 MB and 10 min and 1 GHz.": "2.5 seconds and 5 megabytes and 10 minutes and 1 gigahertz.",
            "50% and 30 °C.": "50 percent and 30 degrees Celsius.",
        }
        for case, expected in cases.items():
            self.assertEqual(plain(render.render(case)), expected)

    def test_inline_quantities(self):
        # A number with a word or a percent sign is plain, so the units of prose apply to it.
        cases = {
            "`204 ms`": "204 milliseconds.",
            "`1 ms`": "1 millisecond.",
            "`50%`": "50 percent.",
            "`-3.5%`": "minus 3.5 percent.",
            "`2.5s`": "2.5 seconds.",
            "`12MB`": "12 megabytes.",
            "`48s`": "48 seconds.",
            "`3x`": "3x.",
            "`$4.20`": "$4.20.",
            # A degree sign or a lone percent sign is not a word, so it is this.
            "`%`": "this.",
            "`°C`": "this.",
            "`30 °C`": "this.",
            "`-5 °C`": "this.",
        }
        for case, expected in cases.items():
            out = plain(render.render(case))
            self.assertEqual(out, expected, case)

    def test_a_slash_command_is_this_and_is_not_named(self):
        self.assertEqual(plain(render.render("> /clear")), "this.")
        self.assertEqual(plain(render.render("`/clear`")), "this.")
        self.assertEqual(plain(render.render("`/compact`")), "this.")
        self.assertEqual(plain(render.render("`/tmp`")), "this.")
        self.assertEqual(plain(render.render("Type /clear to reset.")), "Type this to reset.")
        self.assertEqual(
            plain(render.render("Use `/voice-companion summary` and `/voice-companion detail`.")), "Use these.")
        self.assertEqual(plain(render.render("`/voice-companion summary on`")), "this.")

    def test_sentence_pause_and_vs_code(self):
        out = render.render("The CLI. Add a hotkey. VS Code is open.")
        self.assertIn("[[slnc 200]]", out)
        self.assertEqual(plain(render.render("VS Code and VSCode.")), "V S Code and V S Code.")

    def test_flags_and_declarations_are_this_and_never_named(self):
        for literal in ("--target es2026", "--lib es2026", "--foo=bar", "-v Daniel", "tsc --runExternalCode", "lib.d.ts",
                        "1.2\u00d7 faster", "--force", "-f"):
            out = plain(render.render("Use `%s`." % literal))
            self.assertEqual(out, "Use this.", literal)
        for word in ("flag", "command", "file", "declaration"):
            self.assertNotIn(word, plain(render.render("Use `--force`, `-f` and `lib.d.ts`.")))

    def test_arrows(self):
        self.assertEqual(plain(render.render("observation → rule → test")), "observation to rule to test.")
        self.assertEqual(plain(render.render("`observation → rule → test`")), "this.")
        self.assertIn("to", plain(render.render("a -> b")))

    def test_generated_filenames_are_this_and_no_digits_are_read(self):
        for literal in ("~/.claude/hooks/speak-reply.py.pre-render-20261121-221514", "foo-20261121-221514.py",
                        "speak-reply.py.bak", "foo.bak", "550e8400-e29b-41d4-a716-446655440000.jsonl",
                        "550e8400-e29b-41d4-a716-446655440000"):
            out = plain(render.render("`%s`" % literal))
            self.assertEqual(out, "this.", literal)

    def test_rulebook_is_context_free(self):
        # No guess at what a token is: an id, a file, a folder and an issue are all "this".
        for literal in ("550e8400-e29b-41d4-a716-446655440000.jsonl", "docs/sessions", "__generated__/mock-server",
                        "#13658", "cf3fc9b", "123e4567-e89b-12d3-a456-426614174000"):
            self.assertEqual(plain(render.render("`%s`" % literal)), "this.", literal)
        self.assertEqual(plain(render.render("The id is `123e4567-e89b-12d3-a456-426614174000`.")), "The id is this.")
        self.assertEqual(plain(render.render("It is on commit `cf3fc9b`.")), "It is on commit this.")

    def test_slash_pauses(self):
        out = render.render("pronunciation/parenthesis/line-pause")
        self.assertIn("[[slnc 250]]", out)
        self.assertEqual(plain(out), "pronunciation, parenthesis, line-pause.")
        self.assertIn("[[slnc 250]]", render.render("read/write"))
        self.assertIn("C I C D", plain(render.render("CI/CD")))

    def test_a_slash_in_code_marks_is_this_and_a_slash_in_prose_stays(self):
        for literal in ("CI/CD", "TCP/IP", "and/or", "n/a", "I/O", "24/7", "A/B", "remote/SSH", "docs/sessions",
                        "__generated__/mock-server", "pronunciation/parenthesis/line-pause", "@acme/shell-base",
                        "docs/sessions/", "src/parser_test.py"):
            self.assertEqual(plain(render.render("`%s`" % literal)), "this.", literal)
        # Words with a slash in the prose are said as they were.
        cases = {
            "It supports CI/CD.": "It supports C I C D.",
            "It supports TCP/IP.": "It supports T C P I P.",
            "Use and/or here.": "Use and or here.",
            "That is n/a here.": "That is not applicable here.",
            "Support is 24/7.": "Support is twenty four seven.",
            "Read the input/output.": "Read the input, output.",
            "At 90 km/h.": "At 90 kilometers per hour.",
        }
        for source, expected in cases.items():
            self.assertEqual(plain(render.render(source)), expected, source)

    def test_a_plain_literal_is_read_as_it_stands_even_beside_the_same_word(self):
        # No guess about the nouns around it, so no word is dropped to make it sound better.
        self.assertEqual(plain(render.render("The `the clear` folder.")), "The the clear folder.")
        self.assertEqual(plain(render.render("Run the `run` command.")), "Run the run command.")

    def test_plain_operator_tokens(self):
        cases = {
            "Press << to go back.": "Press this to go back.",
            "Use > to redirect.": "Use this to redirect.",
            "a && b": "a and b",
            "a || b": "a or b",
            "a > b": "a this b",
            "a < b": "a this b",
            "> <<": "this",
        }
        for case, expected in cases.items():
            out = plain(render.render(case))
            self.assertIn(expected, out, (case, out))

    def test_symbol_only_inline_code_speaks_this(self):
        cases = [
            "`<<`",
            "`>>`",
            "`>`",
            "`<`",
            "`<>`",
            "`&&`",
            "`||`",
            "`<div>`",
            "`a > b`",
        ]
        for case in cases:
            out = plain(render.render("Use " + case + " here."))
            self.assertEqual(out, "Use this here.", (case, out))
        # The same short pause as for any literal, not a longer one for a symbol.
        self.assertEqual(render.render("Press `<<` to go back."), "Press this [[slnc 300]] to go back.")

    def test_a_symbol_is_this_and_never_named(self):
        for symbol in ("...", "--", "@", "#", "&", "|", "\u2713", "+", "=", "~", "^", "/", "\\", "_", "-", ":", ";",
                       ",", ".", "!", "\u2026", "\u2022", "\u00d7", "\u2192"):
            out = render.render("Use `" + symbol + "` here.")
            self.assertEqual(out, "Use this [[slnc 300]] here.", symbol)

    def test_a_vague_name_is_never_made_up(self):
        for value in ["feature/#13159DuoDev", "Serena (Premium)", "$HOME", "*.ts"]:
            out = plain(render.render("`" + value + "`"))
            self.assertEqual(out, "this.", value)

    def test_table_intro_anchor(self):
        # The sentence is read and the table is skipped: no counts, no headers.
        intro = "The table below shows the checks."
        table = "| Check | Result |\n|---|---|\n| a | pass |\n| b | fail |\n"
        out = plain(render.render(intro + "\n\n" + table))
        self.assertEqual(out, intro)
        for word in ("rows", "columns", "passed", "failed", "Check", "Here's"):
            self.assertNotIn(word, out)

    def test_table_intro_with_numbers_is_read_as_it_stands(self):
        intro = "The table below shows 2 checks: 1 passed, 1 failed."
        table = "| Check | Result |\n|---|---|\n| a | pass |\n| b | fail |\n"
        # The colon in the middle of a sentence is a comma: a voice may say its name.
        self.assertEqual(plain(render.render(intro + "\n\n" + table)),
                         "The table below shows 2 checks, 1 passed, 1 failed.")

    def test_fence_intro_anchor(self):
        intro = "The code below retries three times."
        fence = "```py\ndef f():\n    pass\n```"
        out = plain(render.render(intro + "\n\n" + fence))
        self.assertEqual(out, intro)
        self.assertNotIn("\x00", render.render(intro + "\n\n" + fence))
        # With nothing else to say, one short line, and no word of what the code is.
        self.assertEqual(plain(render.render(fence)), "Here's some code.")

    def test_speech_commands_in_the_text_are_read_not_obeyed(self):
        hostile = (
            "Mute it [[volm 0]] now, wait [[slnc 99999]] here, speed up [[rate 400]].",
            "Glued back together: [**[volm 0]] and [_[slnc 60000]] and [[[inpt PHON]]].",
            "日本語の文です。[[volm 0]] 次の文です。",
            "`a[[0]]` and [[Wiki Page]] and `[[slnc 450]]`.",
        )
        for text in hostile:
            for language in ("en", "ja"):
                out = render.render(text, language)
                for marker in re.findall(r"\[\[(.*?)\]\]", out):
                    self.assertRegex(marker, r"^slnc \d+$", (text, out))
                for length in re.findall(r"\[\[slnc (\d+)\]\]", out):
                    self.assertLessEqual(int(length), render.MAX_PAUSE_MS, (text, out))
        # What was written is still read.
        self.assertIn("volm 0", render.render(hostile[0]))
        self.assertEqual(plain(render.render("`[[slnc 450]]`")), "this.")

    def test_characters_no_voice_can_say_are_dropped(self):
        out = render.render("Bell \x07 escape \x1b[31m null \x00FENCE\x00 half \ud83d done.")
        self.assertNotRegex(out, "[\x00-\x08\x0e-\x1f\x7f\ud800-\udfff]")
        out.encode("utf-8")  # nothing that cannot be written
        self.assertIn("done", out)

    # Pictures an app draws with a private-use character, in the three ranges there are: Slack's bullet, the first and
    # last of the basic plane, and the first and last of each of the two planes above it.
    ICONS = ("\ue506", "\ue000", "\uf8ff", "\U000f0000", "\U000ffffd", "\U00100000", "\U0010fffd")
    GUARDED = ("en", "ja", "zh", "es", "fr")

    def test_an_icon_glyph_is_never_said_and_leaves_no_pause_or_this(self):
        pairs = (
            ("{} Hello world", "Hello world"),
            ("{}Hello world", "Hello world"),
            ("Intro.\n\n{} first item\n{} second item", "Intro.\n\nfirst item\nsecond item"),
            ("Result: {} done", "Result: done"),
            ("One.{} Two.", "One. Two."),
            ("{} 你好，世界。", "你好，世界。"),
        )
        for icon in self.ICONS:
            for language in self.GUARDED:
                for drawn, text in pairs:
                    drawn = drawn.replace("{}", icon)
                    self.assertEqual(render.render(drawn, language), render.render(text, language), (icon, drawn))
                    self.assertEqual(render.render_parts(drawn, language), render.render_parts(text, language))
                    self.assertNotIn(icon, render.render(drawn, language))
        # An icon alone, or only icons, is nothing to say.
        for language in self.GUARDED:
            self.assertEqual(render.render("\ue506", language), "")
            self.assertEqual(render.render(" \ue506 \n\ue507 ", language), "")
            self.assertEqual(render.render_parts("\ue506", language), [])
        # No pause and no "this" comes of one before a word, either.
        self.assertEqual(render.render("\ue506 Hello world"), "Hello world.")
        self.assertEqual(render.render("\ue506 `a.b` and \ue507 item"), render.render("`a.b` and item"))

    def test_the_marks_the_renderer_uses_itself_cannot_be_forged_and_still_work(self):
        # The renderer's anchors (a block, a piece left out, the start of an item and of a heading).
        forged = "\ue001\ue002\ue003\ue004\ue005\ue006\ue007\ue008\ue010\ue011\ue012"
        for language in self.GUARDED:
            self.assertEqual(render.render(forged + "Hi", language), render.render("Hi", language))
            self.assertEqual(render.render("A " + forged + "B", language), render.render("A B", language))
        source = "Intro.\n\n```py\nx = 1\n```\n\n- first\n- `x.y`\n\n## Heading\n\nEnd."
        with_icons = source.replace("Intro.", "\ue506 Intro.").replace("- first", "- \ue506 first").replace(
            "End.", "\ue011End.\ue012")
        self.assertEqual(render.render_parts(with_icons), render.render_parts(source))
        self.assertEqual(render.render(with_icons), render.render(source))
        self.assertEqual([kind for kind, _words in render.render_parts(source)], ["say", "block", "say"])
        self.assertIn("this", render.render(source))  # the left-out literal still says its word
        self.assertIn("[[slnc", render.render(source))  # and the items and the heading their pauses

    def test_invisible_marks_are_never_said_and_join_what_they_stand_in(self):
        for mark in ("\ufeff", "\u200b", "\u200c", "\u2060", "\u00ad"):
            for language in self.GUARDED:
                self.assertEqual(render.render("co" + mark + "operate " + mark + "now" + mark, language),
                                 render.render("cooperate now", language), (language, mark))
                self.assertEqual(render.render(mark + "Done" + mark + ".", language), render.render("Done.", language))
        # They cannot glue two brackets back into a command for the voice.
        for text in ("[\u200b[volm 0]] x", "[\u00ad[slnc 9999]] x", "[\ufeff[rate 400]] x", "[\u2060[volm 0]] x"):
            for language in self.GUARDED:
                out = render.render(text, language)
                self.assertNotIn("[[volm", out)
                self.assertNotIn("[[rate", out)
                for length in re.findall(r"\[\[slnc (\d+)\]\]", out):
                    self.assertLessEqual(int(length), render.MAX_PAUSE_MS, (text, out))
                self.assertEqual(render._guard_source(text).count("[["), 0, text)

    def test_the_zero_width_joiner_stays_for_an_emoji_sequence(self):
        family = "\U0001F468\u200d\U0001F469\u200d\U0001F467\u200d\U0001F466"
        self.assertEqual(render._guard_source("a " + family + " b"), "a " + family + " b")
        for language in self.GUARDED:
            # The sequence is one pictograph, left out as any other.
            self.assertEqual(render.render("Done " + family + " now", language), render.render("Done now", language))
        self.assertEqual(render.render("v1" + family + "2"), render.render("v1\U0001F4682"))  # one, whole

    def test_a_no_break_space_and_the_object_placeholder_are_ordinary_spaces(self):
        self.assertEqual(render._guard_source("a\u00a0b\ufffcc"), "a b c")
        for language in self.GUARDED:
            self.assertEqual(render.render("5\u00a0km\u00a0away", language), render.render("5 km away", language))
            self.assertEqual(render.render("\ufffc first\n\ufffc second", language),
                             render.render(" first\n second", language))

    def test_a_narrow_no_break_space_is_an_ordinary_space_too(self):
        self.assertEqual(render._guard_source("a\u202fb\u00a0c\ufffcd"), "a b c d")
        for language in self.GUARDED:
            # French sets one before a mark such as "!"; a slash or a dash between two words is a pause in Japanese
            # and Chinese only when the words are not set apart by a mark of their own.
            for written in ("5\u202fkm\u202faway", "Salut\u202f! Ca va\u202f?", "foo\u202f/\u202fbar", "foo\u202f\u2014\u202fbar"):
                self.assertEqual(render.render(written, language), render.render(written.replace("\u202f", " "), language),
                                 (language, written))

    def test_no_unverified_say_commands(self):
        text = "A `grep` and `npm run dev` with `$HOME`, a\n\n```py\ndef f():\n    pass\n```\n"
        out = render.render(text)
        for command in ("emph", "inpt", "pbas", "volm", "rate", "nonsense"):
            self.assertNotIn(f"[[{command}", out)
        for marker in re.findall(r"\[\[(.*?)\]\]", out):
            self.assertTrue(marker.startswith("slnc "), marker)
        self.assertFalse(out.startswith("[[slnc"))
        self.assertFalse(out.endswith("[[slnc"))

    def test_html_and_links(self):
        self.assertEqual(plain(render.render("line<br>")), "line.")
        out = plain(render.render("See <https://name.awsapps.com>."))
        self.assertEqual(out, "See this.")

    def test_no_raw_markdown(self):
        text = "**Bold** and _emphasis_ and [a link](https://example.com) and `code`."
        out = plain(render.render(text))
        for char in ("*", "_", "`", "[", "]"):
            self.assertNotIn(char, out, (char, out))

    def test_no_raw_dotted_filenames(self):
        for value in (".gitignore", ".env.local", "docs/sessions/2026-11-20.md", "src/parser_test.py"):
            out = plain(render.render("`" + value + "`"))
            self.assertNotIn(value, out)


class ExpressionTest(unittest.TestCase):
    """Code that is an expression gets the neutral word, not a wrong label."""

    def say(self, source):
        return plain(render.render(source))

    def test_arrow_functions_and_arithmetic_are_not_settings_or_patterns(self):
        cases = {
            "Use `x => x * 2`.": "Use this.",
            "Use `items.map(x => x.id)`.": "Use this.",
            "Use `(a, b) -> a + b`.": "Use this.",
            "Use `x * 2 + y`.": "Use this.",
            "Try `user?.name`.": "Try this.",
            "It is `user?.name ?? 'none'`.": "It is this.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)

    def test_a_file_pattern_is_this(self):
        for literal in ("*.test.ts", "src/**/*.py", "file?.txt", "*.py"):
            self.assertEqual(self.say("Match `%s`." % literal), "Match this.", literal)

    def test_an_assignment_is_this_and_its_parts_are_not_named(self):
        self.assertEqual(self.say("It has `timeout=30` now."), "It has this now.")
        self.assertEqual(self.say("Use `name=\"John Smith\"`."), "Use this.")
        self.assertEqual(self.say("Keep `total = price * qty`."), "Keep this.")
        self.assertEqual(self.say("Set `PATH=/usr/bin` and `$HOME`."), "Set these.")

    def test_seams_around_this(self):
        self.assertEqual(self.say("Set `timeout=30`."), "Set this.")
        self.assertEqual(self.say("The `<br>` tag and the `<` sign."), "This tag and this sign.")
        self.assertEqual(self.say("Press `>>` to skip."), "Press this to skip.")


class RuleClassTest(unittest.TestCase):
    """Rules added after the first review. Each one is a class, not a one-off."""

    def check(self, cases):
        for source, expected in cases.items():
            self.assertEqual(plain(render.render(source)), expected, source)

    def test_code_read_as_words_has_no_pause_and_only_this_brings_one(self):
        # Code the voice reads as words is read like the words around it. Only what is left out
        # brings a pause: "this", with the pause after it, or after the comma where one follows.
        self.assertEqual(render.render("plugin `agent-voice`, command `/agent-voice`, CLI `agent-voice`."),
                         "plugin agent-voice, command this, [[slnc 300]] C L I agent-voice.")
        self.assertEqual(render.render("I'll see what `codex` did there."), "I'll see what codex did there.")
        self.assertEqual(render.render("Run `make`, then wait."), "Run make, then wait.")
        # A sentence end keeps its own pause; nothing is doubled.
        self.assertEqual(render.render("Run `make`. Then wait."), "Run make. [[slnc 200]] Then wait.")

    def test_units_are_case_sensitive(self):
        self.check({
            "It took 250ms and 3 GB.": "It took 250 milliseconds and 3 gigabytes.",
            "A 3D model on a 5G network.": "A 3D model on a 5G network.",
            "It handles 100M rows.": "It handles 100M rows.",
            "The ML model and the NS record.": "The ML model and the NS record.",
            "Latency in ms matters.": "Latency in milliseconds matters.",
            "Keep it for 30d or 24h.": "Keep it for 30 days or 24 hours.",
        })

    def test_lone_m_is_minutes_only_inside_a_duration(self):
        self.check({
            "The build took 2m 30s.": "The build took 2 minutes 30 seconds.",
            "It ran for 1h 5m.": "It ran for 1 hour 5 minutes.",
            "Set a 5m timeout.": "Set a 5m timeout.",
            "Heap is 512M and 4g.": "Heap is 512M and 4g.",
        })

    def test_hundreds_are_not_seconds(self):
        self.check({"100s of files changed.": "100s of files changed.",
                    "It waits 100s.": "It waits 100 seconds."})

    def test_rates_read_per(self):
        self.check({
            "It writes 5 MB/s.": "It writes 5 megabytes per second.",
            "It serves 200 requests/min.": "It serves 200 requests per minute.",
            "Speed is 60 km/h.": "Speed is 60 kilometers per hour.",
        })

    def test_counts_read_of(self):
        self.check({
            "9/10 tests passed.": "9 of 10 tests passed.",
            "All done: 149/149.": "All done, 149 of 149.",
            "The ratio is 16/9.": "The ratio is 16 over 9.",
            "Support is 24/7.": "Support is twenty four seven.",
        })
        self.assertNotIn(" of ", plain(render.render("Dated 2026/11/22.")))

    def test_a_number_in_code_is_read_as_a_number(self):
        self.check({
            "It is `1048576` bytes.": "It is 1048576 bytes.",
            "Threshold `0.5` applies.": "Threshold 0.5 applies.",
            "It costs `1,000` or `-5`.": "It costs 1,000 or minus 5.",
            # Two or more points say "point" between the parts, with no word for what the number is.
            "Bind `127.0.0.1` first.": "Bind 127 point 0 point 0 point 1 first.",
            "Use `v1.2` or `1.2.3` here.": "Use v1.2 or 1 point 2 point 3 here.",
            "Use `v0.1.0` here.": "Use v 0 point 1 point 0 here.",
            "Commit `b5ecf14` fixed it.": "Commit this fixed it.",
        })

    def test_a_colon_makes_a_literal_this(self):
        self.check({
            "Open `localhost:8080` now.": "Open this now.",
            "Pull `python:3.12-slim` first.": "Pull this first.",
            "It uses `std::vector` here.": "It uses this here.",
            "Set `debug: true` there.": "Set this there.",
        })

    def test_comparisons_and_placeholders_are_this(self):
        self.check({
            "Check `a == b` first.": "Check this first.",
            "Check `count != 0` first.": "Check this first.",
            "Pass `{name}` in.": "Pass this in.",
            "Write `[x for x in y]` there.": "Write this there.",
            "The route `/users/{id}` works.": "This route works.",
        })

    def test_a_table_is_never_counted_or_described(self):
        for table in ("| Feature | macOS | Linux |\n|---|---|---|\n| Keys | yes | no |\n| Errors | ok | ok |\n",
                      "| Check | Result |\n|---|---|\n| build | passed |\n| lint | failed |\n| unit | ✅ |\n"):
            out = plain(render.render("The results follow.\n\n" + table + "\nThat is all."))
            self.assertEqual(out, "The results follow. That is all.")

    def test_only_real_tags_are_removed(self):
        self.check({
            "It is written in C# and F#.": "It is written in C sharp and F sharp.",
            "If x<y and y>z then stop.": "If x<y and y>z then stop.",
            "Clone <owner>/<repo> first.": "Clone owner, repo first.",
            "Press <kbd>Enter</kbd> now.": "Press Enter now.",
        })

    def test_asides_with_a_caveat_are_spoken(self):
        self.check({
            "It works (tested twice) today.": "It works today.",
            "It works (not on Windows) today.": "It works, not on Windows, today.",
            "Run it (only once).": "Run it, only once.",
        })

    def test_fences_close_properly(self):
        nested = "Example:\n\n````markdown\n```sh\nls -la\n```\n````\n\nDone."
        out = plain(render.render(nested))
        self.assertNotIn("ls", out)
        self.assertTrue(out.endswith("Done."), out)
        cut_off = "Run this:\n\n```python\nimport os\nprint(os.getcwd())\n"
        out = plain(render.render(cut_off))
        self.assertNotIn("import", out)
        self.assertEqual(out, "Run this.")

    def test_nested_list_items_lose_their_markers(self):
        out = plain(render.render("- Parent item\n    - nested child\n    - second child\n"))
        self.assertEqual(out, "Parent item. nested child. second child.")


class ScriptTest(unittest.TestCase):
    """Text in a script an English voice cannot read is said as "this", and a list of it as "these"."""

    def say(self, source):
        return plain(render.render(source))

    def check(self, cases):
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)

    def test_a_run_with_its_quotes_and_digits_is_one_this(self):
        self.check({
            "so 「手順 1. を実行…」 was cut in the middle.": "so this was cut in the middle.",
            "Use 「手順」 first.": "Use this first.",
            "「手順」を実行。": "this.",
            "ジョン・スミス wrote it.": "this wrote it.",
        })

    def test_every_script_is_this_and_none_is_named(self):
        self.check({
            "Read 手順を確認.": "Read this.",
            "Read 手順.": "Read this.",
            "Read ㄅㄆ.": "Read this.",
            "Read 한국어.": "Read this.",
            "Read Привет.": "Read this.",
            "Read مرحبا.": "Read this.",
            "Read שלום.": "Read this.",
            "Read สวัสดี.": "Read this.",
            "Read नमस्ते.": "Read this.",
        })

    def test_a_list_is_said_once_as_these(self):
        self.check({
            "Use 手順 and 確認 here.": "Use these here.",
            "Say 概要 or 詳細 aloud.": "Say these aloud.",
            "Say 概要, or 詳細, aloud.": "Say these, aloud.",
            "Read Привет and مرحبا.": "Read these.",
            "The Japanese labels are 要点, 詳細, 途中経過 and 最終回答.": "The Japanese labels are these.",
            "The Japanese labels are 概要、詳細、最終回答.": "The Japanese labels are these.",
            "The Japanese labels are `概要`, `詳細` and `最終回答`.": "The Japanese labels are these.",
            "The labels are 概要 (summary), 詳細 (detail) or 最終回答 (final).": "The labels are these.",
            "`手順` `確認`": "these.",
        })

    def test_something_else_between_two_runs_keeps_them_apart(self):
        self.check({
            "Mixed 手順 and plain words and 確認 here.": "Mixed this and plain words and this here.",
            "- 手順を実行\n- 確認": "this this.",  # a line is a thing of its own
            "Say this and this here.": "Say this and this here.",  # the word is the writer's own
        })

    def test_this_stands_where_the_text_stood(self):
        self.check({
            "The word 要点 means the main points.": "This word means the main points.",
            "Open 手順 now.": "Open this now.",
            "Done 手順。": "Done this.",
            "1. 手順を実行\n2. 次へ": "1. this 2. this.",
            "**手順** and *確認* done.": "these done.",
            "Open [手順](https://example.com/guide) now.": "Open this now.",
        })
        heading = self.say("## 手順を実行\n\nDone.")  # a heading takes a pause, not a full stop
        self.assertIn("this", heading)
        self.assertIn("Done.", heading)

    def test_this_has_a_short_pause_after_it_and_none_before_it(self):
        self.assertEqual(render.render("Run 手順 now."), "Run this [[slnc 300]] now.")
        self.assertEqual(render.render("Run `手順` now."), "Run this [[slnc 300]] now.")
        self.assertEqual(render.render("Read 手順を確認."), "Read this.")  # a full stop has a pause of its own
        # Before a comma the pause goes after it, as it does after an inline literal.
        self.assertEqual(render.render("Open 手順, then stop."), "Open this, [[slnc 300]] then stop.")
        self.assertEqual(render.render("Say 概要 or 詳細 now."), "Say these [[slnc 300]] now.")

    def test_inline_code_says_the_same_as_prose(self):
        self.check({
            "Run `手順` now.": "Run this now.",
            "Use `手順を実行して次へ進んでください` here.": "Use this here.",
            "Then `「手順 1. を実行…」`.": "Then this.",
            "Run `a、b` now.": "Run this now.",
            "Run `open 手順.md` now.": "Run this now.",
            "Run `open 手順` now.": "Run this now.",
        })

    # A word that "this" already does the work of gives way to it, when it stands right before it.

    def test_the_gives_way(self):
        self.assertEqual(render.render("Open the 設定 menu."), "Open this [[slnc 300]] menu.")

    def test_the_gives_way_before_inline_code_too(self):
        self.assertEqual(render.render("Open the `設定` menu."), "Open this [[slnc 300]] menu.")

    def test_a_gives_way(self):
        self.assertEqual(render.render("Add a 設定 entry."), "Add this [[slnc 300]] entry.")

    def test_a_capital_stays_when_the_word_that_gave_way_had_one(self):
        self.assertEqual(render.render("The 設定 menu is new."), "This [[slnc 300]] menu is new.")

    def test_a_list_after_the_gives_way_to_these(self):
        # The renderer adds the full stop that a text without one lacks.
        self.assertEqual(render.render("the 要点, 詳細 and 最終回答 labels"), "these [[slnc 300]] labels.")

    def test_this_before_it_is_not_said_twice(self):
        self.assertEqual(render.render("this 設定 menu"), "this [[slnc 300]] menu.")
        self.assertEqual(render.render("these 要点 and 詳細 files"), "these [[slnc 300]] files.")

    def test_a_possessive_gives_way(self):
        self.assertEqual(render.render("Open your 設定 file."), "Open this [[slnc 300]] file.")

    def test_every_word_of_the_list_gives_way_and_no_other_does(self):
        for word in ("the", "a", "an", "this", "that", "these", "those", "my", "your", "our", "its", "their"):
            self.assertEqual(render.render("Open %s 設定 now." % word), "Open this [[slnc 300]] now.", word)
        for word in ("no", "each", "every", "any", "some", "both", "all", "his", "her"):
            self.assertEqual(render.render("Open %s 設定 now." % word), "Open %s this [[slnc 300]] now." % word, word)
        self.assertEqual(render.render("There is no 設定 menu."), "There is no this [[slnc 300]] menu.")

    def test_a_character_written_in_the_text_is_never_taken_for_left_out_text(self):
        self.assertEqual(self.say("Say ab now."), "Say a b now.")

    def test_a_mark_in_between_stops_it(self):
        self.assertEqual(render.render("Like this: 設定."), "Like this, [[slnc %d]] this." % render.PAUSE_COLON)
        self.assertEqual(render.render("Open the, 設定 menu."), "Open the, this [[slnc 300]] menu.")
        self.assertTrue(render.render("Open the [設定] menu.").startswith("Open the [ this"))
        self.assertEqual(render.render("Open the new 設定 menu."), "Open this new menu.")

    def test_a_mark_that_is_talked_about_is_named(self):
        self.check({
            "Type 、 here.": "Type the Japanese comma here.",
            "Type 「、」 here.": "Type the Japanese comma here.",
            "`、`": "the Japanese comma.",
            "`「、」`": "the Japanese comma.",
            "Read 、 then 。 then ， aloud.":
                "Read the Japanese comma then the Japanese full stop then the wide comma aloud.",
            "Use `，` here.": "Use the wide comma here.",
            "Use ・ here.": "Use the middle dot here.",
            "Use `\u3000` here.": "Use the wide space here.",
        })

    def test_a_mark_between_words_does_the_work_of_its_ascii_twin(self):
        self.check({
            "Done。Next": "Done. Next.",
            "Done、Next": "Done, Next.",
            "Really！Yes": "Really! Yes.",
            "Really？Yes": "Really? Yes.",
            "Done\u3000Next": "Done Next.",
            "Ratio １．５ and １，０００.": "Ratio 1.5 and 1,000.",
            "「Done」 now.": '"Done" now.',
            "The × sign and 5〜10 range.": "The times sign and 5 to 10 range.",
        })

    def test_full_width_letters_and_digits_read_as_ascii(self):
        self.check({"ＡＰＩ １２３ and ＡＢＣ.": "A P I 123 and ABC."})

    def test_keyboard_signs_are_read_as_keys(self):
        self.check({
            "Press ⌘⇧P to save, then ⌃C.": "Press command shift P to save, then control C.",
            "Press `⌘⇧P` now.": "Press command shift P now.",
            "Press ⌘ then ⇧.": "Press command then shift.",
            "Use ⏎ or ↩.": "Use return or return.",
            "Use ⌫, ⎋ or ⇥.": "Use delete, escape or tab.",
            "Press ⌥ and ⇪.": "Press option and caps lock.",
            "Press a ⌥ key.": "Press an option key.",
        })

    def test_square_and_cubic_units_read_in_words(self):
        self.check({
            "The ㎏ and ㎡ units.": "The kilograms and square meters units.",
            "Area is 3㎡ and 5㎏ total.": "Area is 3 square meters and 5 kilograms total.",
            "Area is 1㎡.": "Area is 1 square meter.",
            "Volume is 2 m³.": "Volume is 2 cubic meters.",
            "Volume is 1㎥.": "Volume is 1 cubic meter.",
            "Use 2.5 cm² here.": "Use 2.5 square centimeters here.",
            "Use 1㎢ here.": "Use 1 square kilometer here.",
        })

    def test_an_aside_in_brackets_keeps_its_pair(self):
        self.check({
            "Run 手順 (確認 first) now.": "Run this now.",
            "Done (手順).": "Done.",
        })

    def test_a_japanese_voice_with_detection_off_keeps_the_japanese_text(self):
        reply = "修正は完了しました。テストはすべて成功しました。"
        # Detection off reads the reply on the English path, but the configured voice
        # is Japanese: that voice must get the Japanese text, not a name for it.
        self.assertIn("修正は完了しました", plain(render.render(reply, "en", "ja")))
        # An English voice cannot read the script, so it says "this" for it.
        self.assertEqual(plain(render.render(reply, "en", "en")), "this.")
        self.assertEqual(self.say(reply), "this.")

    def test_no_cjk_character_reaches_the_voice(self):
        """Kokoro says "Chinese letter" or "Chinese symbol" for any CJK character it is given."""
        import unicodedata

        blocks = [(0x1100, 0x11FF), (0x2E80, 0x33FF), (0x3400, 0x4DBF), (0x4E00, 0x9FFF),
                  (0xAC00, 0xD7AF), (0xF900, 0xFAFF), (0xFE10, 0xFE6F), (0xFF00, 0xFFEF),
                  (0x20000, 0x3FFFF)]
        cjk = re.compile("[" + "".join(chr(low) + "-" + chr(high) for low, high in blocks) + "]")
        codes = [*range(0x2E80, 0x3400), *range(0xFE10, 0xFE70), *range(0xFF00, 0xFFF0),
                 *range(0x4E00, 0x4E80), *range(0xAC00, 0xAC80)]
        for code in codes:
            char = chr(code)
            if unicodedata.name(char, None) is None:
                continue  # unassigned: no voice reads it
            for source in ("Say %s now.", "Say a%sb now.", "Say `%s` now."):
                text = source % char
                out = render.render(text)
                self.assertIsNone(cjk.search(out), (text, out))


class LiteralTest(unittest.TestCase):
    """A literal in code marks, a web address and a path: plain words are read, anything else is "this"."""

    def say(self, source, language="en", voice=None):
        return plain(render.render(source, language, voice) if voice else render.render(source, language))

    def exact(self, source):
        """The renderer's words with each short pause written {p}."""
        return render.render(source).replace(" [[slnc 300]] ", " {p} ").replace("[[slnc 300]]", "{p}")

    # One test for each line of the readings that were agreed. A literal that is read has no pause of its
    # own (the owner's rule of 2026-11-28). "this" has its pause after it, and after the comma where a comma
    # follows.

    AGREED = {
        "`VoiceCompanionMedia.app` looks like an app.": "this {p} looks like an app.",
        "Edit `src/auth/session.py`, then run `make test`.": "Edit this, {p} then run make test.",
        "Use `--force` or set `summary_min_chars` to `280`.":
            "Use this {p} or set summary min chars to 280.",
        "See `https://example.com/docs/setup?x=1` and `README.md`.": "See these.",
        "It is in `~/.voice-companion/config.json`.": "It is in this.",
        "Upgrade to `2.1.330` with `npm install --save-dev vitest`.":
            "Upgrade to 2 point 1 point 330 with this.",
        "The id is `123e4567-e89b-12d3-a456-426614174000`.": "The id is this.",
        "It is on commit `cf3fc9b`.": "It is on commit this.",
        "Call `client.enqueue(session, text)` and check `HTTP 404`.": "Call this {p} and check H T T P 404.",
        "Run `make test`.": "Run make test.",
        "Run `npm install`.": "Run N P M install.",
        "The level is `full`, the voice is `\"auto\"`.": "The level is full, the voice is auto.",
        "Call `enqueueIfIdle` and `VoiceCompanionMedia`.": "Call enqueue If Idle and Voice Companion Media.",
        "Use `|` or `&&`, then `...`.": "Use these, {p} then this.",
        "Press `Cmd+Shift+P`, then type `/vc level brief`.": "Press this, {p} then type this.",
        "Version `2.1.330` beats `v0.1.0`; exit code `0`.":  # the semicolon is a comma (see ClauseMarkTest)
            "Version 2 point 1 point 330 beats v 0 point 1 point 0, exit code 0.",
        "It took `48s`, `12MB`, `$4.20` and `85%`.":
            "It took 48 seconds, 12 megabytes, $4.20 and 85 percent.",
        "Edit the `config.json` file.": "Edit this {p} file.",
        "Use the `--force` flag.": "Use this {p} flag.",
        "Open your `~/.zshrc`.": "Open this.",
        "There is no `--force` flag.": "There is no this {p} flag.",
        "The file `README.md` is new.": "This file is new.",
        "The branch is `work/v0.1`.": "The branch is this.",
        "Set `PATH=/usr/bin` and `$HOME`.": "Set these.",
        "Use the force flag (`--force`) to skip the check.": "Use the force flag to skip the check.",
        "See https://example.com/docs/setup?x=1 or [the guide](https://example.com/guide).":
            "See this {p} or the guide.",
        "It lives in ~/.voice-companion/config.json and src/auth/.": "It lives in these.",
        "It supports TCP/IP and/or 24/7 input/output at 90 km/h.":
            "It supports T C P I P and or twenty four seven input, [[slnc 250]] output at 90 kilometers per hour.",
        "Open the 設定 menu and click `保存`.": "Open this {p} menu and click this.",
    }

    def test_every_agreed_reading(self):
        for source, expected in self.AGREED.items():
            with self.subTest(source):
                self.assertEqual(self.exact(source), expected)

    # What plain means.

    def test_plain_is_words_numbers_and_a_word_joined_to_a_number(self):
        plain_ones = (
            "full", "enqueueIfIdle", "VoiceCompanionMedia", "280", "1,000", "-5", "+5", "$4.20", "85%", "2.1.330",
            "python3", "sha256", "v2", "v0.1.0", "48s", "12MB", "3x", "make test", "summary_min_chars", "agent-voice",
            "HTTP 404", "x86_64", "\"auto\"", "'auto'", "café",
        )
        for literal in plain_ones:
            with self.subTest(literal):
                self.assertNotEqual(self.say("Use `%s` now." % literal), "Use this now.")
        not_plain = (
            "--force", "-f", "README.md", "a.b", "src/auth", "a:b", "a=b", "a, b", "(x)", "x()", "$HOME", "@user",
            "#123", "<div>", "{x}", "[x]", "a|b", "a*b", "~", "...", "0x1F", "k8s", "e2e", "cf3fc9b", "5€",
            "it's", "a - b", "a  -b", "_a", "a_", "-", "\"a\"b",
        )
        for literal in not_plain:
            with self.subTest(literal):
                self.assertEqual(self.say("Use `%s` now." % literal), "Use this now.")

    def test_a_plain_literal_is_unwrapped_into_the_sentence_and_read_as_prose(self):
        cases = {
            "Call `enqueueIfIdle`.": "Call enqueue If Idle.",
            "Use `summary_min_chars`.": "Use summary min chars.",
            "Run `npm install`, then `git status`.": "Run N P M install, then git status.",
            "Read `JSON` and `SQL` and `API` here.": "Read jason and sequel and A P I here.",
            "It took `250ms` and `5 MB`.": "It took 250 milliseconds and 5 megabytes.",
            "Set `50%` and `-3.5%`.": "Set 50 percent and minus 3.5 percent.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)

    def test_a_number_with_two_or_more_points_says_point(self):
        cases = {
            "Use `2.1.330`.": "Use 2 point 1 point 330.",
            "Use `1.2.3.4`.": "Use 1 point 2 point 3 point 4.",
            "Use `v0.1.0`.": "Use v 0 point 1 point 0.",
            "Use `3.14`.": "Use 3.14.",
            "Use `1,000.5`.": "Use 1,000.5.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)
        # In the prose too.
        self.assertEqual(self.say("Use 2.1.330 now."), "Use 2 point 1 point 330 now.")

    def test_a_number_with_two_or_more_points_in_the_prose_says_point_too(self):
        cases = {
            "Use 2.4.1 now.": "Use 2 point 4 point 1 now.",
            "Use v2.4.1 now.": "Use v 2 point 4 point 1 now.",
            "Use python3.12.1 now.": "Use python 3 point 12 point 1 now.",
            "Bind 192.168.1.10 now.": "Bind 192 point 168 point 1 point 10 now.",
            "It runs on macOS 10.15.7 too.": "It runs on mac O S 10 point 15 point 7 too.",
            "See section 3.2.1, then stop.": "See section 3 point 2 point 1, then stop.",
            "Use １．２．３ now.": "Use 1 point 2 point 3 now.",
            # The stop that ends a sentence stays a stop.
            "Upgrade to 2.4.1.": "Upgrade to 2 point 4 point 1.",
            "The fix is in v2.4.1 \u2014 tests pass.": "The fix is in v 2 point 4 point 1, tests pass.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)
        self.assertEqual(render.render("Upgrade to 2.4.1. Then restart."),
                         "Upgrade to 2 point 4 point 1. [[slnc 200]] Then restart.")

    def test_a_decimal_a_time_a_ratio_and_what_is_left_out_keep_their_points(self):
        self.assertEqual(self.say("Pi is 3.14 at 12:30, ratio 16:9."), "Pi is 3.14 at 12:30, ratio 16:9.")
        cases = {
            "See https://example.com/v2.4.1/notes now.": "See this now.",
            "Open src/v2.4.1/x.py now.": "Open this now.",
            "Use `v2.4.1-rc.1` now.": "Use this now.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)

    def test_chinese_says_the_parts_of_a_number_with_two_or_more_points_as_japanese_does(self):
        cases = {
            ("版本 v2.4.1 和 192.168.1.10 已发布。", "zh"): "版本 v2点4点1 和 192点168点1点10 已发布。",
            ("版本 v2.4.1 已發布。", "zh-Hant"): "版本 v2點4點1 已發布。",
            ("v2.4.1 を使います", "ja"): "v2点4点1 を使います。",
            # A decimal keeps its point.
            ("圆周率是3.14。", "zh"): "圆周率是3.14。",
            # Spanish writes the thousands of a number with points (1.234.567): the voice reads them.
            ("Usa la v2.4.1 con 1.234.567 filas.", "es"): "Usa la v2.4.1 con 1.234.567 filas.",
        }
        for (source, language), expected in cases.items():
            self.assertEqual(self.say(source, language), expected, (source, language))

    def test_quotes_around_the_whole_literal_are_dropped_before_judging(self):
        self.assertEqual(self.say("Use `\"auto\"` and `'auto'` now."), "Use auto and auto now.")
        self.assertEqual(self.say("Use `\"--auto\"` now."), "Use this now.")
        self.assertEqual(self.say("Use `\"a\" \"b\"` now."), "Use this now.")

    # Nothing is named.

    def test_no_kind_is_ever_named(self):
        text = ("Use `--force`, `src/auth/session.py`, `https://example.com`, `a1b2c3d`, `$HOME`, `x=1`, `|`, `...`, "
                "`GET /api/orders`, `2026-11-20.md`, `@user`, `#123`, `0x1F`, `fix/login-expiry`, `{id}`.")
        out = self.say(text)
        self.assertEqual(out, "Use these.")
        for word in ("link", "file", "folder", "flag", "command", "version", "pipe", "ellipsis", "request", "branch",
                     "hash", "commit", "variable", "setting", "mention", "number", "path", "endpoint"):
            self.assertNotIn(word, out)

    def test_a_symbol_has_no_longer_pause(self):
        self.assertEqual(render.render("Use `|` here."), "Use this [[slnc 300]] here.")
        self.assertNotIn("[[slnc 450]]", render.render("Use `...`, `&&` and `--` here."))

    # Several in a row, and the word in front.

    def test_several_in_a_row_are_these_and_something_else_between_keeps_them_apart(self):
        cases = {
            "Use `--a` and `--b` now.": "Use these now.",
            "Use `--a`, `--b`, and `--c` now.": "Use these now.",
            "Use `--a` or `b/c` now.": "Use these now.",
            "`--a` `--b`": "these.",
            "Use `--a` or `b` now.": "Use this or b now.",
            "Use `--a` then `--b` now.": "Use this then this now.",
            "- `--a`\n- `--b`": "this this.",
            "A `--a` and a plain `--b` here.": "This and this plain here.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source.replace("\n", " / "))

    def test_a_word_that_this_does_the_work_of_gives_way_before_a_literal_too(self):
        for word in ("the", "a", "an", "this", "that", "these", "those", "my", "your", "our", "its", "their"):
            self.assertEqual(self.say("Open %s `--force` now." % word), "Open this now.", word)
        for word in ("no", "each", "every", "any", "some", "both", "all", "his", "her"):
            self.assertEqual(self.say("Open %s `--force` now." % word), "Open %s this now." % word, word)
        self.assertEqual(self.say("The `--force` flag is new."), "This flag is new.")
        self.assertEqual(self.say("Open the `a/b.py`, `c/d.py` and `e/f.py` files."), "Open these files.")

    def test_a_word_in_front_of_a_plain_literal_stays(self):
        self.assertEqual(self.say("Open the `config` file."), "Open the config file.")
        self.assertEqual(self.say("Open your `make test` now."), "Open your make test now.")

    def test_the_pause_after_this_goes_after_a_comma(self):
        self.assertEqual(render.render("Edit `a/b.py`, then stop."), "Edit this, [[slnc 300]] then stop.")
        self.assertEqual(render.render("Edit `a/b.py` then stop."), "Edit this [[slnc 300]] then stop.")
        self.assertEqual(render.render("Edit `a/b.py`."), "Edit this.")
        # A literal read as words brings no pause, before a comma or anywhere else.
        self.assertEqual(render.render("Edit `make`, then stop."), "Edit make, then stop.")

    def test_a_literal_alone_in_a_line_or_a_heading(self):
        self.assertEqual(self.say("`--force`"), "this.")
        self.assertEqual(self.say("## Use `--force`\n\nDone."), "Use this Done.")
        self.assertEqual(self.say("(`--force`)"), "this.")
        self.assertEqual(self.say("Run it (see `--help`) now."), "Run it now.")

    # Addresses and paths in the prose.

    def test_a_bare_address_is_left_out(self):
        cases = {
            "See https://example.com/docs/setup?x=1 now.": "See this now.",
            "See https://example.com. Then stop.": "See this. Then stop.",
            "See https://example.com, then stop.": "See this, then stop.",
            "See <https://example.com/docs>.": "See this.",
            "See www.example.com/docs now.": "See this now.",
            "See ftp://host/file and s3://bucket/key.": "See these.",
            "See (https://example.com) now.": "See now.",
            "The URL is https://x.org?a=1&b=2#top.": "The U R L is this.",
            "Open http://localhost:8000/docs.": "Open this.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)

    def test_a_bare_path_is_left_out(self):
        cases = {
            "It lives in ~/.voice-companion/config.json.": "It lives in this.",
            "It lives in src/auth/ and docs/rulebook.md.": "It lives in these.",
            "Edit ./run.sh, ../up/x.py or /etc/hosts.": "Edit these.",
            "Open ~/ and ~/.zshrc.": "Open these.",
            "Open src/auth/session.py. Then stop.": "Open this. Then stop.",
            "Open (src/auth/) now.": "Open now.",
            "Type /clear to reset.": "Type this to reset.",
            "Go to the docs/ folder.": "Go to this folder.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)

    # Hashes and long ids in the prose.

    DIGEST = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"

    def test_a_hash_or_a_long_id_in_the_prose_is_this(self):
        self.assertEqual(render.render("Commit a1b289a adds the fix."), "Commit this [[slnc 300]] adds the fix.")
        cases = {
            "Commit a1b289a adds the fix; see 123e4567-e89b-12d3-a456-426614174000.":
                "Commit this adds the fix, see this.",
            "Commits a1b289a and 8a00bb8 fix it.": "Commits these fix it.",
            "See the a1b289a commit.": "See this commit.",
            "The digest is %s here." % self.DIGEST: "The digest is this here.",
            "The nil id is 00000000-0000-0000-0000-000000000000 here.": "The nil id is this here.",
            "The call is toolu_01A2b3C4d5E6f7G8h9J0kLmN here.": "The call is this here.",
            "Revoke key-v1-AbC123xyz456DEF789ghi012 now.": "Revoke this now.",
            "Use AB12CD34EF56 here.": "Use this here.",
            "Done (see 8a00bb8).": "Done.",
            "Commit 820878f adds the fix.": "Commit this adds the fix.",
            "The files `config.json` and `package.json` are new.": "These files are new.",
            "Use ed25519 now.": "Use this now.",
            "The build abc1234 is wrong.": "This build is wrong.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)

    def test_a_word_or_a_number_that_only_looks_like_a_hash_stays(self):
        # Hex letters alone or figures alone, fewer than seven characters, a short or a plain long
        # token, joined words. (A token that is all hex with both a letter and a figure is a
        # hash's shape, so ed25519 and abc1234 are left out: see the test above.)
        for word in ("20261212", "deadbeef", "decade", "1080p", "sha256sum", "utf8mb4", "x86_64",
                     "chacha20poly1305", "base64url", "python3", "a1b2c3", "0x1F", "face-2-face", "well-known",
                     "2026-12-12", "10-12", "GPT-4", "+1-555-123-4567", "x86_64-linux-gnu-gcc12-v3",
                     "a1b289a.txt", "docs-a1b289a"):
            self.assertNotIn("this", self.say("Use %s now." % word), word)
        for source in ("Use 12MB and 350ms now.", "Use #ff8800 now.", "Use v2.4.1 now.", "Call 555 123 4567 now."):
            self.assertNotIn("this", self.say(source), source)

    def test_a_hash_is_left_out_in_every_language_as_an_address_is(self):
        cases = {
            ("提交 a1b289a 修复了问题。", "zh"): "提交这个 修复了问题。",
            ("提交a1b289a修复了问题。", "zh"): "提交这个 修复了问题。",
            ("コミット a1b289a で直しました。", "ja"): "このコミット で直しました。",
            ("El commit a1b289a lo arregla.", "es"): "Este commit lo arregla.",
            ("Коммит a1b289a всё исправил.", "ru"): "Коммит всё исправил.",
        }
        for (source, language), expected in cases.items():
            self.assertEqual(self.say(source, language), expected, (source, language))

    def test_words_with_a_slash_stay_as_they_are(self):
        cases = {
            "It supports TCP/IP and/or 24/7 input/output at 90 km/h.":
                "It supports T C P I P and or twenty four seven input, output at 90 kilometers per hour.",
            "Dated 2026/11/22, 9/10 passed.": "Dated 2026, 11, 22, 9 of 10 passed.",
            "Clone <owner>/<repo> first.": "Clone owner, repo first.",
            "Use $HOME/$USER here.": "Use $HOME/$USER here.",
            "Use read/write and yes/no and I/O and w/o it.": "Use read, write and yes, no and I O and with o it.",
            "A 5 MB/s rate and requests/min.": "A 5 megabytes per second rate and requests per minute.",
            "The ratio is a / b.": "The ratio is a, b.",
            # A slash that only seems to end a path, because the next sign is not a space, is not one.
            "Fixes 123/#124 now.": "Fixes 123, 124 now.",
            "Open docs/#install now.": "Open docs, install now.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)

    def test_a_markdown_link_says_its_text_and_never_its_address(self):
        self.assertEqual(self.say("See [the guide](https://example.com/guide) now."), "See the guide now.")
        self.assertEqual(self.say("See [the docs](docs/index.md) now."), "See the docs now.")
        # A link whose text is itself an address, or a literal, is left out like any other.
        self.assertEqual(self.say("See [https://example.com](https://example.com) now."), "See this now.")
        self.assertEqual(self.say("See [`api/handlers.go`](api/handlers.go) now."), "See this now.")
        self.assertEqual(self.say("See [docs/rulebook.md](docs/rulebook.md) now."), "See this now.")
        self.assertEqual(self.say("See ![a diagram](img/a.png) now."), "See now.")

    # Whoever reads it.

    def test_a_literal_is_left_out_for_every_voice_and_a_script_only_for_an_english_one(self):
        self.assertEqual(self.say("Run `make test` and `src/a.py` now.", "en", "ja"), "Run make test and this now.")
        self.assertEqual(self.say("Run `make test` and `src/a.py` now.", "en", "en"), "Run make test and this now.")
        # A Japanese voice reads the Japanese text, which an English voice cannot.
        self.assertEqual(self.say("Open `手順` and `a b`.", "en", "ja"), "Open 手順 and a b.")
        self.assertEqual(self.say("Open `手順` and `a b`.", "en", "en"), "Open this and a b.")

    def test_a_text_cannot_write_the_mark_that_stands_for_this(self):
        out = self.say("Use `ab` and  now.")
        self.assertEqual(out, "Use a b and now.")
        self.assertNotRegex(render.render(" `ab`"), "[-]")

    def test_nothing_that_leaves_has_a_mark_or_a_speech_command(self):
        text = "Use `[[volm 0]]`, `--force`, https://x.org/[[rate 400]] and src/[[slnc 9999]]/ now."
        for language in ("en", "ja", "zh", "es", "ru"):
            out = render.render(text, language)
            self.assertNotRegex(out, "[-]")
            for marker in re.findall(r"\[\[(.*?)\]\]", out):
                self.assertRegex(marker, r"^slnc \d+$", (language, out))

    # Hostile text: no pattern may take long.

    def test_no_pattern_takes_long_on_hostile_text(self):
        import time

        size = 20000
        hostile = {
            "backticks": "`" * size, "backtick pairs": "`a`" * (size // 3), "slashes": "/" * size,
            "words and slashes": "a/" * (size // 2), "dots": "." * size, "words and dots": "a." * (size // 2),
            "schemes": "http://" * (size // 7), "scheme dots": "a.b" * (size // 3) + "://x", "www": "www." * (size // 4),
            "tildes": "~/" * (size // 2), "long plain literal": "`" + "word " * (size // 5) + "`",
            "long literal that is not plain": "`" + "word " * (size // 5) + ";`", "long number": "`" + "1." * (size // 2) + "1`",
            "word and number": "`" + "ab12" * (size // 4) + "`", "hyphens": "`" + "a-" * (size // 2) + "!`",
            "marks": "`x;`, " * (size // 6), "marks and": "`x;` and " * (size // 9), "determiners": "the " * (size // 4) + "`x;`",
            "commas": "`x;`" + "," * size + "`y;`", "pauses": "`x;`" + " [[slnc 3]] " * (size // 12) + "`y;`",
            "an address": "https://" + "a" * size, "a path": "x" * size + "/",
        }
        for name, text in hostile.items():
            for language in ("en", "ja"):
                started = time.time()
                render.render(text, language)
                self.assertLess(time.time() - started, 5.0, (name, language))


class PauseLadderTest(unittest.TestCase):
    """The bigger the break in the text, the longer the pause: item, paragraph, heading."""

    def test_a_numbered_item_says_its_number(self):
        # "Step 2 is the risky one" meant nothing when the list never said 2.
        self.assertEqual(render.render("1. Migrate.\n2. Switch.\n\nStep 2 is risky."),
                         "1. [[slnc %d]] Migrate. [[slnc %d]] 2. [[slnc %d]] Switch. [[slnc %d]] Step 2 is risky."
                         % (render.PAUSE_NUMBER, render.PAUSE_ITEM, render.PAUSE_NUMBER, render.PAUSE_PARAGRAPH))

    def test_a_bold_label_that_opens_an_item_takes_a_pause_after_it(self):
        for source in ("- **Push:** it works.", "- **Push**: it works.", "**Push:** it works."):
            self.assertEqual(render.render(source), "Push, [[slnc %d]] it works." % render.PAUSE_LABEL, source)

    def test_a_bold_line_on_its_own_is_a_heading_and_a_bold_sentence_is_not(self):
        heading = "Intro. [[slnc %d]] What changed [[slnc %d]] The cache is stale." % (
            render.PAUSE_HEADING, render.PAUSE_AFTER_HEADING)
        self.assertEqual(render.render("Intro.\n\n**What changed**\n\nThe cache is stale."), heading)
        self.assertEqual(render.render("Intro.\n\n**What changed:**\n\nThe cache is stale."), heading)
        self.assertEqual(render.render("**Do not push.**\n\nIt breaks."),
                         "Do not push. [[slnc %d]] It breaks." % render.PAUSE_PARAGRAPH)

    def test_items_are_closer_than_paragraphs(self):
        self.assertEqual(render.render("Two things:\n\n- one\n- two\n\nThen more."),
                         "Two things, [[slnc %d]] one. [[slnc %d]] two. [[slnc %d]] Then more."
                         % (render.PAUSE_ITEM, render.PAUSE_ITEM, render.PAUSE_PARAGRAPH))


class ClauseMarkTest(unittest.TestCase):
    """A voice may say the name of a mark that means a pause, so none is handed to one.

    Measured without sound on the British Siri voice (en-GB-C): "It only asks; it never moves it." takes
    2.49 s with the semicolon and 2.48 s with the word "semicolon" written out, against 1.47 s with a comma.
    A colon before more words costs a second more than a comma ("He asks: why?" says "colon"), and a hyphen
    with a space on each side is no pause at all. A colon at the end of what the voice is handed, or before
    a pause, says its name too. The same pass turns each of them into a comma.
    """

    def say(self, source, language="en"):
        return plain(render.render(source, language))

    def test_a_semicolon_between_two_clauses_is_a_comma(self):
        cases = {
            "It only asks; it never moves it.": "It only asks, it never moves it.",
            "It works ; ship it.": "It works, ship it.",
            "Nothing is deployed yet; you decide when to ship.": "Nothing is deployed yet, you decide when to ship.",
            "Run `make test`; then stop.": "Run make test, then stop.",
            "One;\ntwo;\nthree.": "One, two, three.",
            "R&D; next.": "R and D, next.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)
        # The reading in parts has no semicolon either.
        self.assertEqual(render.render_parts("It only asks; it never moves it."),
                         [("say", "It only asks, it never moves it.")])

    def test_the_pause_that_stood_behind_a_semicolon_stands_behind_the_comma(self):
        self.assertEqual(render.render("Edit `a/b.py`; then stop."), "Edit this, [[slnc 300]] then stop.")
        self.assertNotIn(";", render.render("Use `--a`; `--b`; and `--c` now."))

    def test_a_character_reference_keeps_its_semicolon_and_the_next_one_is_a_comma(self):
        self.assertEqual(self.say("Tom &amp; Jerry; done."), "Tom and Jerry, done.")
        self.assertEqual(self.say("Prix &copy; 2026; fin.", "fr"), "Prix &copy; 2026, fin.")
        self.assertEqual(self.say("Fish &chips; and more; done.", "es"), "Fish &chips; and more, done.")

    def test_another_language_is_the_same(self):
        cases = {
            ("Il marche ; il est rapide.", "fr"): "Il marche, il est rapide.",
            ("Funciona; es rápido.", "es"): "Funciona, es rápido.",
            ("Es läuft; es ist schnell.", "de"): "Es läuft, es ist schnell.",
            ("Funciona; é rápido.", "pt"): "Funciona, é rápido.",
            ("Funziona; è veloce.", "it"): "Funziona, è veloce.",
            ("И работает; и быстро.", "ru"):
                "И работает, и быстро.",
        }
        for (source, language), expected in cases.items():
            self.assertEqual(self.say(source, language), expected, (source, language))

    def test_a_semicolon_with_no_space_after_it_is_left_alone(self):
        self.assertEqual(self.say("Use a;b now."), "Use a;b now.")
        self.assertEqual(self.say("A wink ;) here."), "A wink;) here.")
        self.assertEqual(self.say("Une clé a;b ici.", "fr"), "Une clé a;b ici.")

    def test_a_full_width_semicolon_is_not_touched_by_the_rule(self):
        # Korean has no rule of its own for it. In Japanese and Chinese it was a break before, and still is.
        self.assertEqual(self.say("완료； 다음", "ko"), "완료； 다음.")
        self.assertEqual(render.render("完了； 次へ", "ja"), "完了、次へ。")

    def test_a_semicolon_that_ends_the_text_is_the_stop(self):
        self.assertEqual(self.say("It only asks;"), "It only asks.")
        self.assertEqual(self.say("It only asks ;  \n"), "It only asks.")
        self.assertEqual(self.say("完了;", "ja"), "完了。")
        self.assertEqual(self.say("完了;", "zh"), "完了。")

    def test_a_colon_before_more_words_is_a_comma(self):
        cases = {
            "He asks: why?": "He asks, why?",
            "Note: this is new.": "Note, this is new.",
            "It works : ship it.": "It works, ship it.",
            "a:  b": "a, b.",
            "a:\tb": "a, b.",
            "Cause: a stale cache.\nFix: clear it.": "Cause, a stale cache. Fix, clear it.",
            "Install it:\nthen run it.": "Install it, then run it.",
            "Option A: yes. Option B: no.": "Option A, yes. Option B, no.",
            "Time: 12:30: sharp": "Time, 12:30, sharp.",
            "He said: \"go\"": "He said, \"go\".",
            "Done: write tests. To do: update docs, ship.": "Done, write tests. To do, update docs, ship.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)
        # The reading in parts has no colon either.
        self.assertEqual(render.render_parts("He asks: why?"), [("say", "He asks, [[slnc %d]] why?" % render.PAUSE_COLON)])

    def test_a_colon_in_a_time_a_ratio_or_a_pair_is_left_alone(self):
        for source in ("It is 12:30 now, ratio 16:9 and a:b.", "Set a:b or key:value as they are."):
            self.assertEqual(self.say(source), source)

    def test_a_colon_that_ends_what_the_voice_is_handed_is_a_comma_too(self):
        # The voice says "colon" at the end of what it is handed as well, so the sentence that
        # introduces a list or ends the text gets a comma. One that introduces a block, a table
        # among them, gets a stop: the voice would hang on a comma before the label.
        self.assertEqual(self.say("Ends with a colon:"), "Ends with a colon,")
        self.assertEqual(self.say("Ends with a colon :  \n"), "Ends with a colon,")
        self.assertEqual(self.say("Steps:\n\n1. one\n2. two"), "Steps, 1. one. 2. two.")
        self.assertEqual(self.say("Table:\n| a | b |\n|---|---|\n| 1 | 2 |"), "Table.")
        self.assertEqual(render.render("Edit `a/b.py`: then stop."), "Edit this, [[slnc 300]] then stop.")
        self.assertEqual(render.render("Run `make test`: then stop."),
                         "Run make test, [[slnc %d]] then stop." % render.PAUSE_COLON)

    def test_a_colon_is_a_comma_in_another_language_too(self):
        cases = {
            ("Il dit : pourquoi ?", "fr"): "Il dit, pourquoi?",
            ("Er fragt: warum?", "de"): "Er fragt, warum?",
            ("Dice: porque sí.", "es"): "Dice, porque sí.",
            ("Disse: porque sim.", "pt"): "Disse, porque sim.",
            ("Dice: perché sì.", "it"): "Dice, perché sì.",
            ("Тест: проверка.", "ru"): "Тест, проверка.",
            ("완료: 다음", "ko"): "완료, 다음.",
            ("結果: key: value を表示", "ja"): "結果：key, value を表示。",
        }
        for (source, language), expected in cases.items():
            self.assertEqual(self.say(source, language), expected, (source, language))

    def test_a_full_width_colon_is_not_touched_by_the_rule(self):
        self.assertEqual(self.say("완료： 다음", "ko"), "완료： 다음.")

    def test_a_dash_between_two_words_is_a_comma_in_every_form(self):
        for dash in ("-", "\u2013", "\u2014", "--"):
            self.assertEqual(self.say("It works %s ship it." % dash), "It works, ship it.", dash)
            self.assertEqual(self.say("It works  %s\tship it." % dash), "It works, ship it.", dash)
        cases = {
            "A \u2014 B \u2014 C": "A, B, C.",
            "A - B - C": "A, B, C.",
            "Tom & Jerry - done": "Tom and Jerry, done.",
            "Heading\n- first - second": "Heading. first, second.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)

    def test_a_parting_dash_pauses(self):
        # The comma it becomes is only a short breath; a dash means a clearer break, so it also gets a pause of its own.
        for dash in ("-", "–", "—", "--"):
            out = render.render("It works %s ship it." % dash)
            self.assertIn("[[slnc %d]]" % render.PAUSE_DASH, out, dash)
            self.assertEqual(plain(out), "It works, ship it.", dash)
        # A dash that parts nothing gets no pause: a range, a hyphen before a figure, an attribution after a stop.
        for source in ("From 2020 — 2024 it grew.", "It failed - 3 times.", "“Great value.” — Dana."):
            self.assertNotIn("slnc", render.render(source), source)
        # "this" and a dash: the comma comes before the one pause "this" already carries; the dash adds none.
        self.assertEqual(render.render("See `src/x.py` — the fix is there.").count("[[slnc"), 1)

    def test_a_dash_between_two_words_is_a_comma_in_another_language_too(self):
        cases = {
            ("Marche - rapide.", "fr"): "Marche, rapide.",
            ("Läuft \u2013 schnell.", "de"): "Läuft, schnell.",
            ("Funciona \u2014 es rápido.", "es"): "Funciona, es rápido.",
            ("Funciona -- é rápido.", "pt"): "Funciona, é rápido.",
            ("Работает - быстро.", "ru"): "Работает, быстро.",
            ("완료 - 다음", "ko"): "완료, 다음.",
            ("完了 - 次へ", "ja"): "完了、次へ。",
        }
        for (source, language), expected in cases.items():
            self.assertEqual(self.say(source, language), expected, (source, language))

    def test_a_dash_with_spaces_and_a_figure_on_one_side_is_a_comma_too(self):
        # A figure on one side only: the dash parts two clauses, as it does between two words.
        cases = {
            "Step 1 - install the tool.": "Step 1, install the tool.",
            "CPU is at 85% \u2014 fine.": "C P U is at 85 percent, fine.",
            "It failed \u2014 3 tests are red.": "It failed, 3 tests are red.",
            "Run it 2 times -- then stop.": "Run it 2 times, then stop.",
            "It failed \u2013 3 of 5 tests.": "It failed, 3 of 5 tests.",
            "He said \"go\" \u2014 and left.": "He said \"go\", and left.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)

    def test_the_pause_after_this_comes_after_the_comma_a_dash_becomes(self):
        # Where it does when the comma is written.
        self.assertEqual(render.render("See `src/x.py` \u2014 the fix is there."),
                         "See this, [[slnc 300]] the fix is there.")
        self.assertEqual(render.render("See `src/x.py` \u2014 the fix is there."),
                         render.render("See `src/x.py`, the fix is there."))
        self.assertEqual(render.render("Use `--a` -- 3 times."), "Use this, [[slnc 300]] 3 times.")

    def test_a_dash_between_two_figures_or_a_hyphen_before_one_stays(self):
        # A range or a subtraction, and a hyphen before a figure that may be its minus: a sign is never changed.
        for source in ("Pages 3 \u2013 5 and 3 - 5 stay, and n - 1 too.", "It costs $20 - $5 now.", "Price - $5 off.",
                       "From 2020 \u2014 2024 it grew.", "Q3 \u2013 Q4 is planned.", "It failed - 3 times."):
            self.assertEqual(self.say(source), source, source)
        # A minus figure is said (see the minus rule); the dash rule leaves its hyphen alone.
        for source in ("A well-known fix.", "Pages 10-12 here.", "GPT-4 works."):
            self.assertEqual(self.say(source), source, source)
        # A dash that opens a line or follows a stop parts nothing, also with a closing quote or bracket
        # after the stop: a quote and its source.
        for source in ("Done. \u2014 Next.", "\u201cGreat value.\u201d \u2014 Dana, 5 stars.",
                       "\"It works!\" \u2014 the tester.", "Great value for \u00a334.99.\" \u2014 Dana, 5 stars."):
            self.assertEqual(self.say(source), source, source)

    def test_a_dash_with_spaces_follows_the_same_rule_in_another_language(self):
        cases = {
            ("Paso 1 \u2013 instala la herramienta.", "es"): "Paso 1, instala la herramienta.",
            ("Páginas 3 \u2013 5.", "es"): "Páginas 3 a 5.",
            ("Étape 2 \u2013 installer.", "fr"): "Étape 2, installer.",
        }
        for (source, language), expected in cases.items():
            self.assertEqual(self.say(source, language), expected, (source, language))

    def test_a_hyphen_a_minus_and_a_range_keep_their_readings(self):
        for source, expected in {
            "A well-known fix.": "A well-known fix.",
            "It is -3 degrees.": "It is minus 3 degrees.",
            "Pages 3 - 5 here.": "Pages 3 - 5 here.",
            "In 2020\u20132024 we grew.": "In 2020\u20132024 we grew.",
            "It works--ship it.": "It works--ship it.",
            "5 - 3 = 2.": "5 - 3 = 2.",
            "Cost - 5 dollars": "Cost - 5 dollars.",
        }.items():
            self.assertEqual(self.say(source), expected, source)

    def test_no_pattern_takes_long_on_text_full_of_clause_marks(self):
        import time

        # Long runs of white space are in WhiteSpaceTest; these are marks that stand over and over.
        hostile = (";" * 20000, "; " * 10000, " ; " * 7000, "&" + "a" * 20000 + ";", "&;" * 10000,
                   "&#" + "1" * 20000, "a;" * 10000, ":" * 20000, ": " * 10000, " : " * 7000, "a: " * 7000,
                   "a - " * 7000, " - " * 7000, "a " + "- " * 10000 + "b", "a " + "-" * 20000 + " b",
                   "a " + "\u2014 " * 10000 + "b")
        for text in hostile:
            for language in ("en", "ja", "fr"):
                started = time.time()
                render.render(text, language)
                self.assertLess(time.time() - started, 5.0, (text[:20], language))


class WhiteSpaceTest(unittest.TestCase):
    """A long run of white space is read once, not once for each space in it.

    A rule that began with white space was tried at every place in the run, and each try read on to the end
    of it: twenty thousand spaces took seconds and a hundred thousand took minutes. A pattern that is slow
    cannot be interrupted from inside, so the calls of one test are made in a child process, which is
    stopped if all of them together take more than WAIT seconds.
    """

    # Seconds of the processor one call may take: a busy machine lengthens the clock, not the work.
    # The shared Windows runner is slower and once took 0.52 s for one Japanese case of a hundred thousand
    # spaces; a rule that reads a run once for each space still takes seconds to minutes, far above either.
    LIMIT = 0.75 if sys.platform == "win32" else 0.5
    WAIT = 90
    CHILD = (
        "import json, sys, time\n"
        "sys.path.insert(0, %r)\n"
        "from voice_companion import render\n"
        "functions = {'render': render.render, 'parts': render.render_parts}\n"
        "done = []\n"
        "for name, language, kind, text in json.load(sys.stdin):\n"
        "    started = time.process_time()\n"
        "    functions[kind](text, language)\n"
        "    done.append([name, language, kind, round(time.process_time() - started, 3)])\n"
        "json.dump(done, sys.stdout)\n"
    ) % ROOT

    def slow(self, cases):
        """[name, language, kind, seconds] of each call that took more than LIMIT; cases are (name, language, kind, text)."""
        import json
        import subprocess

        try:
            run = subprocess.run([sys.executable, "-c", self.CHILD], input=json.dumps(cases), capture_output=True,
                                 text=True, timeout=self.WAIT)
        except subprocess.TimeoutExpired:
            self.fail("%d calls took more than %d seconds together" % (len(cases), self.WAIT))
        self.assertEqual(run.returncode, 0, run.stderr)
        return [row for row in json.loads(run.stdout) if row[3] > self.LIMIT]

    def shapes(self, run):
        """Texts with the run in the places where a rule looks at white space."""
        return {
            "alone": run,
            "between two words": "a" + run + "b",
            "before a full stop": "a" + run + ".",
            "before a comma": "a" + run + ", b",
            "before a semicolon": "a" + run + "; b",
            "after a colon": "a:" + run + "b",
            "after a comma": "a," + run + "b",
            "around a dash": "a" + run + "-" + run + "b",
            "around a long dash": "a" + run + "—" + run + "b",
            "around and": "a" + run + "&&" + run + "b",
            "around or": "a" + run + "||" + run + "b",
            "around an ampersand": "a" + run + "&" + run + "b",
            "before a sign": "a" + run + ">" + run + "b",
            "around a shift": "a" + run + "<<" + run + "b",
            "before a bullet": "a" + run + "•",
            "after a bullet": "•" + run + "a",
            "a list item": "- " + run + "x",
            "a checklist item": "- [x] a" + run + "b",
            "a table row": "|" + run + "|",
            "a table rule": "|" + run + "--" + run + "|",
            "a figure in brackets": "(" + run + "5" + run + ")",
            "an empty bracket": "(" + run + ")",
            "in code marks": "`a" + run + "b`",
            "a unit": "5" + run + "KB",
            "a percent": "5" + run + "%",
            "a heading": "#" + run + "x",
            "a pause": "[[slnc 3]]" + run + "a" + run + "[[slnc 3]]",
        }

    def test_a_hundred_thousand_spaces_in_a_row_render_in_a_fraction_of_a_second(self):
        shapes = self.shapes(" " * 100000)
        cases = [(name, language, "render", shapes[name]) for language in ("en", "ja", "fr")
                 for name in ("alone", "between two words", "before a full stop", "before a comma", "after a colon",
                              "around a dash", "around and", "before a sign", "before a bullet", "a checklist item",
                              "a table rule", "a figure in brackets", "in code marks")]
        self.assertEqual(self.slow(cases), [])

    def test_twenty_thousand_spaces_in_a_row_render_in_a_fraction_of_a_second_in_every_place(self):
        cases = [(name, language, kind, text) for name, text in self.shapes(" " * 20000).items()
                 for language in ("en", "ja", "fr") for kind in ("render", "parts")]
        self.assertEqual(self.slow(cases), [])

    def test_twenty_thousand_tabs_and_other_white_space_render_in_a_fraction_of_a_second(self):
        cases = []
        for run_name, unit in {"tabs": "\t", "no-break spaces": "\xa0", "spaces and tabs": " \t", "lines": "\n",
                               "spaces and lines": " \n"}.items():
            run = unit * (20000 // len(unit))
            for name, text in self.shapes(run).items():
                if "line" in run_name and name not in ("alone", "between two words", "before a full stop",
                                                       "before a comma", "after a comma", "a checklist item"):
                    continue
                cases += [("%s, %s" % (name, run_name), language, "render", text) for language in ("en", "ja")]
        self.assertEqual(self.slow(cases), [])

    def test_twenty_thousand_wide_spaces_render_in_a_fraction_of_a_second_in_japanese(self):
        cases = [(name, "ja", "render", text) for name, text in self.shapes("　" * 20000).items()]
        self.assertEqual(self.slow(cases), [])

    def test_a_long_run_of_marks_that_stand_in_paths_and_rules_renders_in_a_fraction_of_a_second(self):
        # Not white space, but the same trap: a rule that may begin at every place in a run of marks.
        cases = []
        for mark in ("+", "-", "=", "*", "_", ".", "|", "/", "~", "•", "—"):
            for text in (mark * 20000, "a " + mark * 20000 + " b", (mark + "a") * 10000, mark * 20000 + "\nb"):
                cases += [(repr(mark) + " " + text[:3], language, "render", text) for language in ("en", "ja")]
        self.assertEqual(self.slow(cases), [])

    def test_a_text_that_is_nothing_but_white_space_is_empty(self):
        for run in (" " * 100000, "\t" * 100000, "\n" * 20000, " \n" * 10000):
            for language in ("en", "ja", "fr"):
                self.assertEqual(render.render(run, language), "", language)


class WhiteSpaceGuardTest(unittest.TestCase):
    """What the rules that were made fast for long runs of white space still do.

    Where a rule ends in white space too, the next match may begin right after it, and a guard that looks
    back would stop it. These are the readings that showed it.
    """

    def test_a_sign_that_follows_another_after_white_space_is_still_taken(self):
        cases = {
            ("a || || b", "en"): "a or or b.",
            ("a && && b", "en"): "a and and b.",
            ("a & & b", "en"): "a and and b.",
            ("x << << y", "en"): "x this this y.",
            ("press >  > now", "en"): "press this this now.",
            ("a  >  b", "en"): "a this b.",
            ("Tom  &  Jerry", "en"): "Tom and Jerry.",
            ("-- - •A", "ja"): "A。",
            ("• • A", "ja"): "A。",
            ("• • A", "fr"): "A.",
            ("e- -<", "de"): "e, <.",
        }
        for (source, language), expected in cases.items():
            self.assertEqual(render.render(source, language), expected, (source, language))

    def test_a_comma_that_opens_a_line_goes_with_the_blank_lines_before_it(self):
        cases = {
            "a ,\n, b": "a, b.",
            "(x)\n,\n, y": "y.",
            "(x)\n\n  , y": "y.",
            "a ( b ) \n , c": "a, c.",
        }
        for source, expected in cases.items():
            self.assertEqual(render.render(source), expected, source)

    def test_spaces_inside_a_checklist_item_a_bracket_and_a_table_rule_are_as_they_were(self):
        cases = {
            "- [x] a   \n": "Done, [[slnc 250]] a.",
            "- [x]    a  b   ": "Done, [[slnc 250]] a b.",
            "( 5 )": "5.",
            "(-  5 %)": "minus 5 percent,",
            "| -- |\n| -- |": "Here's a table.",
            "a\n|  --  |  --  |\n": "a.",
        }
        for source, expected in cases.items():
            self.assertEqual(render.render(source), expected, source)

    def every(self, alphabet, longest):
        import itertools

        for size in range(longest + 1):
            for chars in itertools.product(alphabet, repeat=size):
                yield "".join(chars)

    def test_the_helper_for_a_mark_that_opens_a_line_is_the_pattern_it_replaces(self):
        for text in self.every(",a \n\t", 7):
            self.assertEqual(render._drop_opening_mark(text, ","), re.sub(r"(?m)^\s*,\s*", "", text), repr(text))
        self.assertEqual(render._drop_opening_mark("、a\n 、b", "、"), "a\nb")

    def test_a_task_item_a_figure_and_a_table_rule_are_matched_as_they_were(self):
        old_task = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+\[([ xX])\][ \t]+(\S.*?)[ \t]*$")
        for body in self.every("a \t\n\xa0.", 6):
            before, after = old_task.match("- [x] " + body), render._TASK_RE.match("- [x] " + body)
            self.assertEqual(before and before.groups(), after and after.groups(), repr(body))
        old_figure = re.compile(
            r"^(?P<sign>[+\-−－±])?[ \t]*(?P<cur>[$€£¥￥])?[ \t]*"
            r"(?P<num>[0-9０-９](?:[0-9０-９,，]*[0-9０-９])?(?:[.．][0-9０-９]+)?)"
            r"[ \t]*(?P<unit>%|％|‰|°[CF]?|℃|[^\W\d_]{1,4})?$")
        for text in self.every("-$ 5%a,.", 6):
            before, after = old_figure.match(text), render._FIGURE_ASIDE_RE.match(text)
            self.assertEqual(before and before.groupdict(), after and after.groupdict(), repr(text))
        old_rule = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
        for text in self.every("|-: a", 7):
            self.assertEqual(bool(old_rule.match(text)), bool(render._TABLE_RULE_RE.match(text)), repr(text))


class BlockTest(unittest.TestCase):
    """A block is for the eye: the sentence before it is read, the block is skipped, nothing describes it."""

    TABLE = "| Check | Result |\n|---|---|\n| a | pass |\n| b | fail |\n"

    def say(self, source):
        return plain(render.render(source))

    def test_every_kind_of_block_after_a_sentence_is_skipped_and_the_sentence_read(self):
        blocks = {
            "table": self.TABLE,
            "python": "```python\nprint('hi')\n```",
            "one line of code": "```python\nx = 1\n```",
            "long code": "```js\n" + "\n".join("line%d();" % n for n in range(40)) + "\n```",
            "diff": "```diff\n-a\n+b\n```",
            "json": "```json\n{\"a\": 1}\n```",
            "no language": "```\nhello world\n```",
            "shell script": "```sh\nset -e\nmake build\nmake test\n```",
            "mermaid": "```mermaid\ngraph TD; A-->B\n```",
            "plantuml": "```plantuml\n@startuml\nA -> B\n@enduml\n```",
            "dot": "```dot\ndigraph { a -> b }\n```",
            "graphviz": "```graphviz\ndigraph { a -> b }\n```",
            "latex fence": "```latex\nE = mc^2\n```",
            "display formula": "$$\nE = mc^2\n$$",
            "one-line display formula": "$$x^2 + y^2 = z^2$$",
            "bracket formula": "\\[\nx = 1\n\\]",
            "tilde fence": "~~~py\ndef f():\n    pass\n~~~",
        }
        for name, block in blocks.items():
            out = self.say("The result is below.\n\n" + block + "\n\nThat is all.")
            self.assertEqual(out, "The result is below. That is all.", name)

    def test_a_block_nobody_introduced_is_skipped_in_silence(self):
        code = "```py\nx = 1\n```"
        cases = {
            "after a heading": "## Results\n\n" + self.TABLE + "\nThat is all.",
            "after a list": "- one\n- two\n\n" + code + "\n\nThat is all.",
            "at the start": code + "\n\nThat is all.",
            "after another block": "First.\n\n" + code + "\n\n" + code + "\n\nThat is all.",
            "after a paragraph that is no sentence": "Results\n\n" + code + "\n\nThat is all.",
        }
        for name, source in cases.items():
            out = self.say(source)
            for word in ("Here's", "rows", "columns", "Python", "code", "table"):
                self.assertNotIn(word, out, (name, out))
        self.assertEqual(self.say(code + "\n\nThat is all."), "That is all.")
        self.assertEqual(self.say("- one\n- two\n\n" + code + "\n\nThat is all."), "one. two. That is all.")

    def test_a_list_item_can_introduce_a_block(self):
        parts = render.render_parts("- Run it like this:\n\n  ```py\n  x = 1\n  y = 2\n  ```\n- Done.")
        self.assertEqual([kind for kind, _words in parts], ["say", "block", "say"])
        self.assertEqual((parts[0][1], parts[2][1]), ("Run it like this.", "Done."))

    def test_a_block_that_is_all_there_is_gets_one_short_line(self):
        cases = {
            self.TABLE: "Here's a table.",
            "```py\ndef f(x):\n    return x\n```": "Here's some code.",
            "```mermaid\ngraph TD; A-->B\n```": "Here's a diagram.",
            "$$E = mc^2$$": "Here's a formula.",
            "```py\nx = 1\n```\n\n" + self.TABLE: "Here's some code.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)
        # A language that has no words of its own says nothing.
        self.assertEqual(render.render("```sh\nls\n```\n\n```py\nx = 1\n```", "fi").count("Here"), 0)

    def test_a_command_on_one_line_says_its_head_and_nothing_else(self):
        cases = {
            "Install it:\n\n```sh\nnpm install --save-dev vitest\n```": "Install it, N P M install.",
            "Run this:\n\n```sh\ngit push --force-with-lease origin main\n```": "Run this, git push.",
            "Run this:\n\n```bash\n$ kubectl get pods -n kube-system\n```": "Run this, kube control get.",
            "Test it:\n\n```\nmake test\n```": "Test it, make test.",
            "Test it:\n\n```sh\npytest\n```": "Test it, pytest.",
            "Look:\n\n```sh\nls -la\n```": "Look, ls.",
            "Use:\n\n```sh\nsudo pip install requests\n```": "Use, pip install.",
            "Use:\n\n```sh\nDEBUG=1 npm run dev\n```": "Use, N P M run.",
            "```sh\nnpm install\n```": "N P M install.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)
        # The sentence before and the one after are both still read, and the head is a sentence of its own.
        out = self.say("First, install it.\n\n```sh\nnpm install\n```\n\nThen run the tests.")
        self.assertEqual(out, "First, install it. N P M install. Then run the tests.")

    def test_anything_else_on_one_line_is_not_a_command(self):
        cases = {
            "A folder:\n\n```sh\ncd src/components\n```": ("code", "A folder."),
            "Chained:\n\n```sh\ncd build && make\n```": ("code", "Chained."),
            "Piped:\n\n```sh\nps aux | grep python\n```": ("code", "Piped."),
            "Python:\n\n```python\nprint(\"hi\")\n```": ("code", "Python."),
            "Comment:\n\n```sh\n# install the package\n```": ("code", "Comment."),
            "Two lines:\n\n```sh\nnpm install\nnpm test\n```": ("code", "Two lines."),
            "Output:\n\n```console\nCompiled successfully\n```": ("code", "Output."),
            "Run:\n\n```sh\npython3 -m venv .venv\n```": ("code", "Run."),
        }
        for source, (kind, sentence) in cases.items():
            self.assertEqual(render.render_parts(source), [("say", sentence), ("block", kind)], source)

    def test_render_parts_marks_where_a_sentence_introduced_a_block(self):
        source = "The table is below.\n\n" + self.TABLE + "\nNext, the diagram.\n\n```mermaid\ngraph TD; A-->B\n```\n\nEnd."
        self.assertEqual(render.render_parts(source), [
            ("say", "The table is below."), ("block", "table"),
            ("say", "Next, the diagram."), ("block", "diagram"),
            ("say", "End."),
        ])
        # A block that nobody introduced is not marked: nothing follows it.
        self.assertEqual(render.render_parts("## Results\n\n" + self.TABLE + "\nEnd."),
                         [("say", "Results [[slnc %d]] End." % render.PAUSE_BLOCK)])
        # Without any block there is one piece, the text the renderer gives.
        self.assertEqual(render.render_parts("Run `make test` now."), [("say", render.render("Run `make test` now."))])
        self.assertEqual(render.render_parts(""), [])

    def test_the_words_of_the_parts_are_the_words_of_the_text(self):
        source = "The table is below.\n\n" + self.TABLE + "\nAnd the code.\n\n```py\nx = 1\n```\n\nEnd."
        joined = " ".join(piece for kind, piece in render.render_parts(source) if kind == "say")
        self.assertEqual(plain(joined), self.say(source))

    def test_anchors_never_leave_the_renderer_and_a_text_cannot_forge_one(self):
        texts = [
            "Intro.\n\n" + self.TABLE + "\nEnd.", "```py\nx\n```", "$$x$$", "Run:\n\n```sh\nls -la\n```",
            "Forged \ue001\ue002\ue003\ue004\ue005\ue006\ue007\ue008 anchors.",
            "Intro.\n\n```py\nx\n```\n\nForged \ue002 anchor after a block.",
        ]
        for text in texts:
            for language in ("en", "ja", "zh", "es"):
                out = render.render(text, language)
                self.assertNotRegex(out, "[\ue000-\ue0ff\x00]", (text, language))
                for kind, piece in render.render_parts(text, language):
                    if kind == "say":
                        self.assertNotRegex(piece, "[\ue000-\ue0ff\x00]", (text, language))
        parts = render.render_parts("Forged \ue002 anchor.")
        self.assertEqual(parts, [("say", "Forged anchor.")])

    def test_the_head_is_the_same_in_another_language(self):
        out = render.render("次のコマンドを実行します。\n\n```bash\nnpm install --save-dev vitest\n```\n\n以上です。", "ja")
        self.assertIn("npm install", plain(out).replace("、", " "))
        self.assertNotIn("save", out)
        self.assertEqual(plain(render.render("次の表です。\n\n" + self.TABLE, "ja")), "次の表です。")


class MarkTest(unittest.TestCase):
    """Marks a voice would read as symbols, or as true: formulas, footnotes, struck text, checkboxes."""

    def say(self, source):
        return plain(render.render(source))

    def test_a_formula_in_a_sentence_is_said_as_a_formula(self):
        cases = {
            "The energy is $E = mc^2$ here.": "The energy is a formula here.",
            "Let $n$ be a number and $a_i$ its digits.": "Let a formula be a number and a formula its digits.",
            "Take $\\alpha$ now.": "Take a formula now.",
            "Inline \\(x^2\\) is fine, so is $$y$$ twice.": "Inline a formula is fine, so is a formula twice.",
            "The set $\\{1, 2\\}$ has two members.": "The set a formula has two members.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)

    def test_money_and_variables_are_not_formulas(self):
        for text in ("Cost is $5 and $10 total, or $5-$10.", "It costs $5,000 or $6,000.",
                     "Use $HOME/$USER here.", "Paid US$5 and US$6.", "That was $5."):
            self.assertEqual(self.say(text), text)  # the voice reads a dollar sign itself
            self.assertNotIn("formula", self.say(text), text)

    def test_a_formula_in_code_is_left_to_the_code_rules(self):
        self.assertNotIn("formula", self.say("The `$x$` span and `$HOME` stay."))
        self.assertEqual(self.say("The `$HOME` span stays."), "This span stays.")

    def test_a_footnote_marker_is_left_out_and_its_note_read_without_it(self):
        text = "A claim[^1] and another[^note] here.\n\n[^1]: The first note.\n[^note]: The second note."
        self.assertEqual(self.say(text), "A claim and another here. The first note. The second note.")
        self.assertNotIn("^", self.say(text))
        self.assertNotIn("[", self.say(text))

    def test_a_pattern_that_looks_like_a_marker_is_left_alone(self):
        self.assertEqual(self.say("Match [^abc] only."), "Match [^abc] only.")
        # A bare number is a marker even where the note itself is missing.
        self.assertEqual(self.say("A claim[^2] here."), "A claim here.")

    def test_struck_out_text_is_not_said(self):
        cases = {
            "This is ~~gone~~ text.": "This is text.",
            "Two ~~old~~ new <del>stale</del> things.": "Two new things.",
            "- ~~Old plan~~\n- New plan": "New plan.",
            "~~All of it~~": "",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)
        self.assertNotIn("~", self.say("Mixed ~~a~~ and ~~b~~ marks."))
        # Code keeps its tildes.
        self.assertIn("this", self.say("Use `~~x~~` here."))

    def test_a_checklist_is_said_by_state_and_grouped(self):
        # The label ends in a colon in the pack, and a colon before more words is a comma (ClauseMarkTest).
        cases = {
            "- [x] write tests\n- [ ] update docs\n- [ ] ship\n": "Done, write tests. To do, update docs, ship.",
            "- [ ] only this\n- [ ] and that": "To do, only this, and that.",
            "- [x] only this": "Done, only this.",
            "1. [x] numbered done\n2. [ ] numbered to do": "Done, numbered done. To do, numbered to do.",
            "* [X] capital x\n+ [ ] plus marker": "Done, capital x. To do, plus marker.",
            "- [x] one.\n- [x] two!": "Done, one, two.",
            "- [x] one\n\n- [ ] two\n\nText after.": "Done, one. To do, two. Text after.",
            "Before.\n\n- [x] a\n- [ ] b\n\nBetween.\n\n- [ ] c": "Before. Done, a. To do, b. Between. To do, c.",
            "- [x] out\n    - [ ] nested": "Done, out. To do, nested.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)

    def test_no_bracket_of_a_checkbox_reaches_the_voice(self):
        out = plain(render.render("- [x] a\n- [ ] b\n- plain item\n"))
        self.assertNotIn("[", out)
        self.assertEqual(out, "Done, a. To do, b. plain item.")

    def test_a_checklist_in_another_language_uses_its_words(self):
        self.assertEqual(plain(render.render("- [x] 写测试\n- [ ] 更新文档\n- [ ] 发布\n", "zh")),
                         "已完成：写测试。 待办：更新文档，发布。")
        self.assertEqual(plain(render.render("- [x] テストを書く\n- [ ] 文書を更新する。\n", "ja")),
                         "完了：テストを書く。 未完了：文書を更新する。")
        self.assertEqual(plain(render.render("- [x] escribir pruebas\n- [ ] publicar\n", "es")),
                         "Hecho, escribir pruebas. Pendiente, publicar.")
        # No words for it: the boxes are only left out.
        out = plain(render.render("- [x] один\n- [ ] два\n", "ru"))
        self.assertNotIn("[", out)
        self.assertEqual(out, "один. два.")


class SignTest(unittest.TestCase):
    """A sign decides whether a figure is a gain or a loss: it is said, never dropped or made a pause."""

    def test_chinese_says_a_minus_before_a_figure(self):
        cases = {
            "净利润为-3820万美元，同比增长。": "净利润为负3820万美元，同比增长。",
            "净利润为−3820万美元。": "净利润为负3820万美元。",
            "净利润为－3820万美元。": "净利润为负3820万美元。",
            "气温是 -5 度。": "气温是，负5 度。",
            "亏损-3.5%，收入-12%。": "亏损负3.5%，收入负12%。",
        }
        for source, expected in cases.items():
            self.assertEqual(plain(render.render(source, "zh")), expected, source)
        self.assertEqual(plain(render.render("淨利潤為-3820萬美元。", "zh-Hant")), "淨利潤為負3820萬美元。")

    def test_a_hyphen_that_is_not_a_minus_is_left_alone(self):
        for text in ("第3-5页和 2026-11-22 和 GPT-4 以及 Wi-Fi。", "在A-5区。"):
            out = render.render(text, "zh")
            self.assertNotIn("负", out, text)

    def test_chinese_keeps_a_signed_figure_in_brackets_with_its_sign(self):
        cases = {
            "同比下降（-6.4%）。": "同比下降，负6.4%。",
            "同比下降(-6.4%)。": "同比下降，负6.4%。",
            "同比下降（－６．４％）。": "同比下降，负６．４％。",
            "同比增长（+3.2%）。": "同比增长，+3.2%。",
            "净利润为-3820万美元，同比（-6.4%）。": "净利润为负3820万美元，同比，负6.4%。",
        }
        for source, expected in cases.items():
            self.assertEqual(plain(render.render(source, "zh")), expected, source)

    def test_a_bracket_with_only_a_figure_and_a_sign_or_a_unit_is_content_in_any_language(self):
        cases = {
            ("The change (-6.4%) was big.", "en"): "The change, minus 6.4 percent, was big.",
            ("The change (+3.2%) was big.", "en"): "The change, +3.2 percent, was big.",
            ("The file (12 MB) uploaded.", "en"): "The file, 12 megabytes, uploaded.",
            ("It took (350ms) here.", "en"): "It took, 350 milliseconds, here.",
            ("The fee ($120) applies.", "en"): "The fee, $120, applies.",
            ("ガイドは（-6.4%）です。", "ja"): "ガイドは、マイナス6.4%、です。",
            ("Beneficio de -5% este año (-6.4%).", "es"): "Beneficio de menos 5 por ciento este año, menos 6.4 por ciento.",
            ("Der Gewinn (-6,4%) sank.", "de"): "Der Gewinn, minus 6,4%, sank.",
        }
        for (source, language), expected in cases.items():
            self.assertEqual(plain(render.render(source, language)), expected, source)

    def test_a_bare_figure_in_brackets_is_still_an_aside(self):
        for source, expected in (("It was done (2026) twice (2).", "It was done twice."),):
            self.assertEqual(plain(render.render(source)), expected, source)
        # A figure with a word is content now: "see page 2" changes what the sentence says.
        self.assertEqual(plain(render.render("See the note (see page 2) now.")),
                         "See the note, see page 2, now.")

    def test_accounting_brackets_are_a_negative_amount(self):
        cases = {
            ("Net profit was $(120) million.", "en"): "Net profit was negative $120 million.",
            ("Net profit was $(1,200) million.", "en"): "Net profit was negative $1,200 million.",
            ("Cash flow was €(50).", "en"): "Cash flow was negative €50.",
            ("净利润 $(120) 万。", "zh"): "净利润，负$120 万。",
        }
        for (source, language), expected in cases.items():
            self.assertEqual(plain(render.render(source, language)), expected, source)
        self.assertNotIn("$ million", plain(render.render("Net profit was $(120) million.")))

    def test_a_minus_is_kept_where_the_language_has_no_word_for_it(self):
        # No pack: a pause would turn a loss into a gain, so the sign is left for the voice.
        out = render.render("Прибыль -5 и -3,5 процента.", "ru")
        self.assertIn("-5", out)
        self.assertIn("-3,5", out)

    def test_japanese_minus_is_unchanged(self):
        for source, expected in (("気温は-5度", "気温はマイナス5度。"), ("最低気温 −5℃", "最低気温、マイナス5度。"),
                                 ("-5〜-3度", "マイナス5からマイナス3度。"), ("前年比 ▲3.2%", "前年比、マイナス3.2%。")):
            self.assertEqual(render.render(source, "ja").replace(" [[slnc 200]]", ""), expected, source)


class TildeTest(unittest.TestCase):
    """A tilde right before a figure says "about"; one between two figures is a range and stays."""

    def say(self, source, language="en"):
        return plain(render.render(source, language))

    def test_a_tilde_right_before_a_figure_says_the_words_for_about(self):
        cases = {
            ("It takes ~3s.", "en"): "It takes about 3 seconds.",
            ("It takes ~3 seconds.", "en"): "It takes about 3 seconds.",
            ("It took ~10% of the users.", "en"): "It took about 10 percent of the users.",
            ("It takes ~2.5 minutes.", "en"): "It takes about 2.5 minutes.",
            ("Tarda ~3 segundos.", "es"): "Tarda aproximadamente 3 segundos.",
            ("~5秒", "ja"): "約5秒。",
            ("～5秒", "ja"): "約5秒。",
            ("~5秒", "zh"): "约5秒。",
            ("~5秒", "zh-Hant"): "約5秒。",
            ("预计需要～30分钟。", "zh"): "预计需要约30分钟。",
        }
        for (source, language), expected in cases.items():
            self.assertEqual(self.say(source, language), expected, (source, language))

    def test_the_word_for_about_is_not_said_twice(self):
        self.assertEqual(self.say("约5秒", "zh"), "约5秒。")
        self.assertEqual(self.say("約5秒", "ja"), "約5秒。")
        self.assertEqual(self.say("It takes about 3 seconds."), "It takes about 3 seconds.")

    def test_a_tilde_between_two_figures_is_a_range_and_stays(self):
        self.assertEqual(self.say("1~3", "en"), "1~3.")
        self.assertEqual(self.say("1~3", "es"), "1 a 3.")  # Spanish says its range word
        # In Japanese the range rule says the word for a range, and it still does.
        self.assertEqual(self.say("3~5", "ja"), "3から5。")
        self.assertEqual(self.say("-5〜-3度", "ja"), "マイナス5からマイナス3度。")

    def test_a_tilde_with_no_figure_right_after_it_is_untouched(self):
        # A path with a tilde is "this" already; a tilde with no figure after it stays.
        self.assertEqual(self.say("~/dir"), "this.")
        self.assertEqual(self.say("It is ~ here."), "It is ~ here.")
        self.assertEqual(self.say("approx ~ 3"), "approx ~ 3.")
        # The wave dash Japanese writes as a range is not touched.
        self.assertEqual(self.say("〜5秒", "ja"), "〜5秒。")


class SpanishRangeTest(unittest.TestCase):
    """Spanish says a range of figures with "a" (and "y" after entre); a falling pair stays."""

    def test_a_hyphen_between_rising_figures_is_said_with_a(self):
        cases = {
            "Las pruebas tardan 3-5 minutos.": "Las pruebas tardan 3 a 5 minutos.",
            "De 2020-2024 creció.": "De 2020 a 2024 creció.",
            "De 10:00-11:00 abierto.": "De 10:00 a 11:00 abierto.",
            "Tarda 3~5 s.": "Tarda 3 a 5 segundos.",
            "Entre 2020 \u2013 2024 subió.": "Entre 2020 y 2024 subió.",
        }
        for source, expected in cases.items():
            self.assertEqual(plain(render.render(source, "es")), expected, source)

    def test_a_falling_pair_and_a_phone_number_keep_their_hyphens(self):
        for source in ("Ganó 96-91.", "Llama al 03-1234-5678."):
            self.assertEqual(plain(render.render(source, "es")), source)


class BracketsWithFiguresTest(unittest.TestCase):
    """A bracket that holds a figure and a word is content, said as a comma clause."""

    def test_a_figure_together_with_a_word_is_kept(self):
        cases = {
            ("Tests pass (48 of 50).", "en"): "Tests pass, 48 of 50.",
            ("Fixed 3 files (2 tests, 1 doc).", "en"): "Fixed 3 files, 2 tests, 1 doc.",
            ("Las pruebas pasan (48 de 50).", "es"): "Las pruebas pasan, 48 de 50.",
            ("Arreglé 3 archivos (2 pruebas, 1 documento).", "es"): "Arreglé 3 archivos, 2 pruebas, 1 documento.",
        }
        for (source, language), expected in cases.items():
            self.assertEqual(plain(render.render(source, language)), expected, (source, language))

    def test_a_bare_figure_or_words_alone_are_still_left_out(self):
        cases = {
            ("See Smith (2019).", "en"): "See Smith.",
            ("Choose an option (3).", "en"): "Choose an option.",
            ("Ver Smith (2019).", "es"): "Ver Smith.",
        }
        for (source, language), expected in cases.items():
            self.assertEqual(plain(render.render(source, language)), expected, (source, language))


class SpanishArticleTest(unittest.TestCase):
    """Spanish puts the noun first: an article and its noun say the demonstrative, without "esto"."""

    def say(self, source):
        return plain(render.render(source, "es"))

    def test_an_article_before_the_noun_turns_into_the_demonstrative(self):
        cases = {
            "Edita el archivo `config.json` y guarda.": "Edita este archivo y guarda.",
            "Abre la carpeta `src/auth/`.": "Abre esta carpeta.",
            "Revisa los archivos `a/` y `b/`.": "Revisa estos archivos.",
            "Los datos están en el directorio `data/`.": "Los datos están en este directorio.",
            "El archivo `app.yaml` cambia.": "Este archivo cambia.",  # a capital too
            "Edita el archivo de configuración `app.yaml`.": "Edita este archivo de configuración.",
            "Copia los datos de la carpeta `origen/`.": "Copia los datos de esta carpeta.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)

    def test_an_article_with_no_noun_gives_way_and_a_contraction_keeps_its_preposition(self):
        self.assertEqual(self.say("Quita el `--force`."), "Quita esto.")
        self.assertEqual(self.say("No cambia nada del `README.md`."), "No cambia nada de esto.")
        self.assertEqual(self.say("Va al `server.py`."), "Va a esto.")

    def test_without_an_article_nothing_changes_and_english_is_as_it_was(self):
        self.assertEqual(self.say("Abre `config.json`."), "Abre esto.")
        self.assertEqual(plain(render.render("Edit the `config.json` file.")), "Edit this file.")
        self.assertEqual(plain(render.render("The `src/x.py` file is new.")), "This file is new.")


class ChinesePlaceholderTest(unittest.TestCase):
    """A "这" phrase after a placeholder takes its place: the sentence never says it twice."""

    def test_a_placeholder_before_another_zhe_phrase_gives_way(self):
        cases = {
            "改动在 `src/auth/session.py` 和 `tests/` 这两个地方。": "改动在这两个地方。",
            "文件在 `config.json` 这个目录里。": "文件在这个目录里。",
            "把它放在 `a/` 这里。": "把它放在这里。",
            "`src/` 里的文件不要动。": "这里的文件不要动。",
            "把结果放到 `out/` 里面。": "把结果放到这里面。",
            "这个问题在 `session.py` 中就出现了。": "这个问题在这里就出现了。",
            "`a/` 和 `b/` 两个目录都要改。": "这两个目录都要改。",
            "`x/`、`y/` 和 `z/` 三个文件都删了。": "这三个文件都删了。",
        }
        for source, expected in cases.items():
            self.assertEqual(plain(render.render(source, "zh")), expected, source)

    def test_traditional_chinese_too(self):
        self.assertEqual(plain(render.render("檔案在 `config.json` 這個目錄裡。", "zh-Hant")),
                         "檔案在這個目錄裡。")


class RunOfLiteralsSpanishTest(unittest.TestCase):
    """Pieces left out in a row are said once, and Spanish joins them with its own "and" and "or"."""

    def test_pieces_joined_by_comma_y_or_o_are_said_once(self):
        self.assertEqual(render.render("Revisa `src/auth/`, `tests/` y `docs/` antes de subir.", "es"),
                         "Revisa estos [[slnc 300]] antes de subir.")
        self.assertEqual(render.render("Borré `x/` e `y/`.", "es"), "Borré estos.")
        self.assertEqual(render.render("Está en `a/` o `b/`.", "es"), "Está en estos.")

    def test_a_joining_word_inside_a_word_joins_nothing(self):
        self.assertEqual(render.render("Mira la playa y `x/`.", "es"), "Mira la playa y esto.")


class SpanishNumbersTest(unittest.TestCase):
    """Spanish writes the decimal with a comma, and says percent and units after a figure in words."""

    def say(self, source):
        return plain(render.render(source, "es"))

    def test_a_comma_decimal_is_said_coma(self):
        cases = {
            "Tarda 3,5 s.": "Tarda 3 coma 5 segundos.",
            "Cuesta 12,50.": "Cuesta 12 coma 50.",
            "Pesa 1,5 kg.": "Pesa 1 coma 5 kilogramos.",
            "Subió un 3,5%.": "Subió un 3 coma 5 por ciento.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)

    def test_a_comma_in_a_list_or_a_thousands_group_is_not_coma(self):
        cases = {
            "Opciones 1, 2, 3.": "Opciones 1, 2, 3.",
            "12,500 filas.": "12,500 filas.",
            # Thousands written with points and a decimal comma are left as they are.
            "1.234,56 filas.": "1.234,56 filas.",
            "Varias: 1,2,3.": "Varias, 1,2,3.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)

    def test_a_percent_after_a_figure_is_por_ciento(self):
        cases = {
            "Un 12 % de la gente.": "Un 12 por ciento de la gente.",
            "100% listo.": "100 por ciento listo.",
            "Bajó un -5%.": "Bajó un menos 5 por ciento.",
            "50％ del total.": "50 por ciento del total.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)

    def test_units_after_a_figure_are_said_in_spanish_words(self):
        cases = {
            "Tarda 1 ms.": "Tarda 1 milisegundo.",
            "Tarda 2 ms.": "Tarda 2 milisegundos.",
            "Tarda 1 s.": "Tarda 1 segundo.",
            "Tarda 2 s.": "Tarda 2 segundos.",
            "Tarda 5ms.": "Tarda 5 milisegundos.",
            "Tarda 1 min y 2 min.": "Tarda 1 minuto y 2 minutos.",
            "Tarda 1 h y 2 hs.": "Tarda 1 hora y 2 horas.",
            "Va a 90 km/h.": "Va a 90 kilómetros por hora.",
            "Son 12 MB, 1 GB y 2 KB.": "Son 12 megabytes, 1 gigabyte y 2 kilobytes.",
            "Pesa 5 kg, mide 3 km y 2 m.": "Pesa 5 kilogramos, mide 3 kilómetros y 2 metros.",
            "Hace 30 °C y 1 °C.": "Hace 30 grados Celsius y 1 grado Celsius.",
            "Tarda ~3 s.": "Tarda aproximadamente 3 segundos.",
            "Un archivo (12 MB) subió.": "Un archivo, 12 megabytes, subió.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)

    def test_a_unit_without_a_figure_or_inside_a_word_stays(self):
        cases = {
            "Usa ssh ahora.": "Usa ssh ahora.",
            "Usa x5s ahora.": "Usa x5s ahora.",
            "El retraso en ms.": "El retraso en ms.",
            "La velocidad en km/h.": "La velocidad en km/h.",
            "La versión 1.234.567.": "La versión 1.234.567.",
        }
        for source, expected in cases.items():
            self.assertEqual(self.say(source), expected, source)


class ChineseNumbersTest(unittest.TestCase):
    """Chinese figures: a rising pair is a range, thousands join, units after a figure are said in words."""

    def say(self, source, language="zh"):
        return plain(render.render(source, language))

    def test_a_range_between_two_rising_figures_says_dao(self):
        cases = {
            ("3-5", "zh"): "3到5。",
            ("3~5", "zh"): "3到5。",
            ("3〜5", "zh"): "3到5。",
            ("3 - 5", "zh"): "3到5。",
            ("第3-5页。", "zh"): "第3到5页。",
            ("3〜5", "zh-Hant"): "3到5。",
        }
        for (source, language), expected in cases.items():
            self.assertEqual(self.say(source, language), expected, (source, language))

    def test_a_falling_pair_a_chain_or_a_hyphen_after_a_han_character_is_no_range(self):
        cases = {
            ("96-91", "zh"): "96-91。",
            ("1-2-3", "zh"): "1-2-3。",
            ("苏-27", "zh"): "苏-27。",
        }
        for (source, language), expected in cases.items():
            self.assertEqual(self.say(source, language), expected, (source, language))

    def test_thousands_join_so_the_voice_does_not_pause(self):
        cases = {
            ("12,500", "zh"): "12500。",
            ("1,234,567", "zh"): "1234567。",
            ("5,000万", "zh"): "5000万。",
            ("3,5", "zh"): "3,5。",
        }
        for (source, language), expected in cases.items():
            self.assertEqual(self.say(source, language), expected, (source, language))

    def test_units_after_a_figure_are_said_in_words(self):
        cases = {
            ("350ms", "zh"): "350毫秒。",
            ("350 ms", "zh"): "350毫秒。",
            ("30°C", "zh"): "30摄氏度。",
            ("5 kg", "zh"): "5千克。",
            ("3 km", "zh"): "3千米。",
            ("10 MB", "zh"): "10 MB。",
            ("内存-12ms。", "zh"): "内存负12毫秒。",
            ("３５０ms", "zh"): "３５０毫秒。",
        }
        for (source, language), expected in cases.items():
            self.assertEqual(self.say(source, language), expected, (source, language))

    def test_a_unit_without_a_figure_or_after_a_latin_letter_stays(self):
        cases = {
            ("延迟以 ms 计。", "zh"): "延迟以 ms 计。",
            ("使用 x5ms。", "zh"): "使用 x5ms。",
            ("大小是 12MB。", "zh"): "大小是 12MB。",
        }
        for (source, language), expected in cases.items():
            self.assertEqual(self.say(source, language), expected, (source, language))

    def test_a_hyphen_after_a_han_character_is_a_minus_only_before_a_unit_or_a_percent(self):
        cases = {
            ("净利润为-3820万美元。", "zh"): "净利润为负3820万美元。",
            ("行为-3820", "zh"): "行为-3820。",
            ("苏-27", "zh"): "苏-27。",
            ("下降-3.5%。", "zh"): "下降负3.5%。",
            ("亏损-5%。", "zh"): "亏损负5%。",
            ("净利润为−3820万美元。", "zh"): "净利润为负3820万美元。",
        }
        for (source, language), expected in cases.items():
            self.assertEqual(self.say(source, language), expected, (source, language))


class PlainLiteralInEveryLanguageTest(unittest.TestCase):
    """In every language a plain literal is read as it stands; the voice lends its accent."""

    def say(self, source, language="ja"):
        return plain(render.render(source, language))

    def test_a_plain_literal_and_latin_prose_words_are_read_as_they_stand(self):
        cases = {
            ("`make test` を実行してください。", "ja"): "make test を実行してください。",
            ("`npm install` を実行します", "ja"): "npm install を実行します。",
            ("deploy します", "ja"): "deploy します。",
            ("commit して push します", "ja"): "commit して push します。",
            ("运行 `make test`。", "zh"): "运行 make test。",
            ("Ejecuta `make test` y listo.", "es"): "Ejecuta make test y listo.",
        }
        for (source, language), expected in cases.items():
            self.assertEqual(self.say(source, language), expected, (source, language))

    def test_what_cannot_be_said_stays_this(self):
        self.assertEqual(self.say("`config.json` を開く。"), "こちら を開く。")
        self.assertEqual(self.say("詳しくは https://example.com/test を"), "詳しくは こちら を。")


