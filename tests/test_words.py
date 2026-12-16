#!/usr/bin/env python3
"""The word list: every line loads and fills, the renderer and the cues say what they said before, a theme can replace it."""
import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from voice_companion import cues  # noqa: E402
from voice_companion import render  # noqa: E402
from voice_companion import words  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the
# words' file and their page.
REACHES = ["voice_companion/themes/default/en.json", "docs/words.md"]

LIST = os.path.join(ROOT, "voice_companion", "themes", "default", "en.json")

# The fields each line takes. A line not named here takes none.
FIELDS = {
    "duration.more": ["count"],
    "prompt.approval": ["action"],
    "prompt.action_server_tool": ["tool"],
    "prompt.question": ["question"],
    "prompt.choices": ["choices", "last"],
    "ping.replied": ["session", "sentence"],
    "ping.finished": ["session"],
    "ping.waits": ["session"],
    "ping.failed": ["session"],
    "ping.more": ["count"],
    "status.working": ["duration"],
    "status.quiet": ["duration"],
    "status.step": ["step"],
    "status.more_working": ["count"],
    "status.one_waits": ["name"],
    "status.more_wait": ["names"],
    "status.same_name": ["count", "name"],
    "status.and": ["names", "last"],
    "status.minutes": ["count"],
    "status.hours": ["count"],
    "step.web_search": ["query"],
    "step.helper_starts": ["task"],
    "step.command": ["action"],
    "step.task": ["task"],
}

# What the renderer said itself in English before its words moved to the list, as it was.
RENDERER_BEFORE = {
    "code": "Here's some code.", "table": "Here's a table.", "diagram": "Here's a diagram.",
    "formula_block": "Here's a formula.", "formula": "a formula", "minus": "minus",
    "done": "Done:", "todo": "To do:", "comma": ", ", "stop": ".",
    "this": "this", "these": "these", "warning": "Warning", "negative": "negative",
    "about": "about",
}


def sample(key):
    return {name: "some %s" % name for name in words.fields(key)}


class ListTest(unittest.TestCase):
    def test_the_file_is_one_flat_object_of_lines(self):
        with open(LIST, encoding="utf-8") as handle:
            found = json.load(handle)
        self.assertIsInstance(found, dict)
        for key, line in found.items():
            self.assertRegex(key, r"^[a-z_]+(?:\.[a-z0-9_]+)?$", key)
            self.assertIsInstance(line, str, key)
            self.assertEqual(line, line.strip(), key)
            self.assertTrue(line, key)
        self.assertEqual(words.keys(), sorted(found))

    def test_every_line_loads_and_fills(self):
        for key in words.keys():
            self.assertEqual(words.fields(key), FIELDS.get(key, []), key)
            said = words.say(key, **sample(key))
            self.assertNotRegex(said, r"[{}]", key)
            for value in sample(key).values():
                self.assertIn(value, said.lower(), key)

    def test_a_field_that_is_not_given_is_an_error_and_so_is_a_key_that_is_not_there(self):
        with self.assertRaises(KeyError):
            words.say("prompt.approval")
        with self.assertRaises(KeyError):
            words.say("no.such.line")

    def test_no_line_carries_a_control_sequence(self):
        for key in words.keys():
            said = words.say(key, **sample(key))
            self.assertNotIn("[[", said, key)
            self.assertNotRegex(said, "[\x00-\x1f\x7f-\x9f]", key)

    def test_every_key_is_documented_and_every_documented_key_is_there(self):
        with open(os.path.join(ROOT, "docs", "words.md"), encoding="utf-8") as handle:
            page = handle.read()
        named = set()
        for row in re.findall(r"^\|(.*)$", page, re.M):
            first = row.split("|")[0]
            named.update(re.findall(r"`([a-z_]+(?:\.[a-z0-9_]+)?)`", first))
        named.discard("Key")
        self.assertEqual(sorted(named), words.keys())

    def test_the_lines_the_plan_asks_for(self):
        self.assertEqual(words.say("prompt.approval", action="stop the old controller"),
                         "Approval needed: stop the old controller.")
        self.assertEqual(words.say("prompt.question", question="Push it now?"), "Question: Push it now?")
        # The answers offered as buttons under a question, after it: the last one after "or". A front end hands each
        # without a comma of its own, since the commas tell the answers apart.
        self.assertEqual(words.say("prompt.choices", choices="yes read them", last="not now"),
                         "Choices: yes read them, or not now.")
        self.assertEqual(words.say("prompt.choices", choices="keep it, rename it", last="not now"),
                         "Choices: keep it, rename it, or not now.")
        self.assertEqual(words.say("prompt.plan"), "A plan waits for approval.")
        self.assertEqual(words.say("ping.replied", session="voice companion engine",
                                   sentence="the stream bug is fixed."),
                         "Voice companion engine replied: the stream bug is fixed.")
        self.assertEqual(words.say("ping.another_session"), "Another session")
        self.assertEqual(words.say("ping.more", count=words.number(2)), "Two more sessions finished.")
        self.assertEqual(words.say("ping.one_more"), "One more session finished.")
        self.assertEqual(words.say("step.web_search", query="python asyncio timeout"),
                         "Searching the web for python asyncio timeout.")
        self.assertEqual(words.say("step.helper_starts", task="explore the auth module"),
                         "A helper starts: explore the auth module.")
        # A step in the agent's own words begins as a sentence and ends with one stop.
        self.assertEqual(words.say("step.command", action="running the tests"), "Running the tests.")
        self.assertEqual(words.say("step.task", task="Checking the queue rules."), "Checking the queue rules.")
        self.assertEqual((words.say("step.command_plain"), words.say("step.web_search_plain"),
                          words.say("step.helper_starts_plain"), words.say("step.still_working")),
                         ("Running a command.", "Searching the web.", "A helper starts.", "Still working."))
        # The replies that settle a restated request at once, as lists with commas between them, which a front
        # end's settings replace (confirm_words, decline_words), and the word that may join two of them.
        self.assertEqual(words.say("confirm.confirm_words"),
                         "yes, y, go ahead, do it, go on, correct, right, you're right, you are right, you're correct, "
                         "you are correct")
        self.assertEqual(words.say("confirm.decline_words"), "cancel, no, never mind")
        self.assertEqual(words.say("confirm.and"), "and")
        for gone in ("confirm.go_ahead", "confirm.yes", "confirm.yes_word", "confirm.cancel", "confirm.skip"):
            self.assertNotIn(gone, words.keys())  # the fixed replies and the skip phrase are gone
        self.assertTrue(words.say("first_run").startswith("Voice Companion reads replies aloud."))

    def test_the_lines_of_a_turn_that_failed_a_home_folder_and_a_quiet_session(self):
        self.assertEqual(words.say("ping.failed", session="voice companion engine"),
                         "Voice companion engine stopped on an error.")
        # The home folder's own name is the login name, which sounds like a person: it is said as what it is.
        self.assertEqual(words.say("ping.replied", session=words.say("ping.home_folder"), sentence="Done."),
                         "Home folder replied: Done.")
        self.assertEqual(words.say("status.quiet", duration="about 40 minutes"), "No news for about 40 minutes.")

    def test_the_line_of_brief_says_what_happens_and_what_to_do(self):
        # Said once in a session where the agent gave no spoken version, before its reply is read as written.
        self.assertEqual(words.say("brief.unavailable"),
                         "Brief mode is not working in this session, so replies are read as written. "
                         "Start a new session to use it.")
        # The request to the agent is the front end's own text: it is not said, and no theme may change it.
        self.assertNotIn("brief.request", words.keys())

    def test_the_words_of_an_approval_line_name_the_kind_of_work(self):
        # The action of an approval line is the agent's own description of a shell command. Where there is
        # none, and for any other tool, the front end says the kind of work, in these words, and never a
        # path or a command.
        kinds = {"prompt.action_command": "run a command", "prompt.action_edit": "edit a file",
                 "prompt.action_write": "write a file", "prompt.action_web": "open a web page",
                 "prompt.action_network": "connect to the network", "prompt.action_tool": "use a tool"}
        for key, action in kinds.items():
            self.assertEqual(words.fields(key), [], key)
            self.assertEqual(words.say(key), action)
            self.assertEqual(words.say("prompt.approval", action=words.say(key)), "Approval needed: %s." % action)
        self.assertEqual(words.say("prompt.page"), "A tool asks you to open a web page.")
        self.assertEqual(words.say("prompt.form"), "A tool asks you to fill in a form.")

    def test_the_tools_a_listener_meets_most_are_named_by_their_work_and_a_wait_that_names_nothing_is_plain(self):
        # "use a tool" told a listener who is not looking nothing of what to approve (the review of the night
        # build): reading outside the folder, a search, a web search, plan mode, a skill and a tool server's
        # tool have words of their own. A notice of the host that names no tool is the plain line.
        kinds = {"prompt.action_read": "read a file", "prompt.action_search": "search the files",
                 "prompt.action_web_search": "search the web", "prompt.action_plan": "start planning",
                 "prompt.action_skill": "use a skill"}
        for key, action in kinds.items():
            self.assertEqual(words.fields(key), [], key)
            self.assertEqual(words.say("prompt.approval", action=words.say(key)), "Approval needed: %s." % action)
        self.assertEqual(words.say("prompt.approval", action=words.say("prompt.action_server_tool", tool="create issue")),
                         "Approval needed: use create issue.")
        self.assertEqual(words.say("prompt.approval_plain"), "Approval needed.")


class FillTest(unittest.TestCase):
    def test_a_line_that_begins_with_a_field_begins_with_a_capital(self):
        self.assertEqual(words.say("ping.replied", session="another session", sentence="done."),
                         "Another session replied: done.")
        self.assertEqual(words.say("ping.more", count="three"), "Three more sessions finished.")

    def test_a_name_with_a_capital_inside_keeps_its_form(self):
        for name in ("iOS tools", "macOS app", "iPhone notes", "eBay scraper"):
            self.assertEqual(words.say("ping.replied", session=name, sentence="done."), name + " replied: done.")
        self.assertEqual(words.say("ping.replied", session="x", sentence="done."), "X replied: done.")

    def test_a_field_that_ends_a_sentence_takes_the_place_of_the_stop_after_it(self):
        for given, said in (("push it now?", "Approval needed: push it now?"),
                            ("push it now!", "Approval needed: push it now!"),
                            ("push it.", "Approval needed: push it."),
                            ("push it", "Approval needed: push it.")):
            self.assertEqual(words.say("prompt.approval", action=given), said, given)

    def test_the_spaces_and_line_breaks_of_a_field_are_folded(self):
        self.assertEqual(words.say("prompt.approval", action="  stop\n the   old\tcontroller "),
                         "Approval needed: stop the old controller.")

    def test_a_count_is_said_in_words_up_to_ten_and_in_figures_after(self):
        self.assertEqual([words.number(count) for count in (1, 2, 10, 11, 12)], ["one", "two", "ten", "11", "12"])


class SameEnglishTest(unittest.TestCase):
    """The words moved to the list: what the renderer and the cues say is what they said before."""

    def test_the_renderer_says_its_words_as_before(self):
        self.assertEqual(render._english_words(), RENDERER_BEFORE)

    def test_the_renderer_uses_its_words(self):
        cases = {
            "Use `src/auth/session.py` now.": "this",
            "- [x] write tests\n- [ ] ship": "Done, [[slnc 250]] write tests. [[slnc 200]] To do, [[slnc 250]] ship.",
            "```python\nprint(1)\nprint(2)\n```": "Here's some code.",
            "The change was (-6.4%) this week.": "minus",
            "We lost $(120) on it.": "negative",
            "⚠ Check the backup first.": "Warning",
            "The energy is $E = mc^2$ here.": "a formula",
        }
        for text, needle in cases.items():
            self.assertIn(needle, render.render(text, "en", "en"), text)

    def test_the_cues_say_their_words_as_before(self):
        self.assertEqual([cues.label(name, "en") for name in cues.LABELS],
                         ["Table on screen.", "Code on screen.", "Diagram on screen.", "Formula on screen."])
        self.assertEqual([cues.hint(name, "en") for name in cues.HINTS],
                         ["Press next twice to skip.", "Pause if you want to look."])
        self.assertEqual([cues.duration("en", seconds) for seconds in (59, 60, 130, 600, 720)],
                         ["", ", about one minute", ", about two minutes", ", about ten minutes", ", about 12 minutes"])
        self.assertEqual(cues.join("Table on screen.", "Pause if you want to look.", "en"),
                         "Table on screen. Pause if you want to look.")


class LanguageListTest(unittest.TestCase):
    """Japanese, Chinese and Spanish have a word list of their own: the same keys as English, the same fields."""

    def test_each_language_holds_every_key_with_the_same_fields(self):
        english = words.keys()
        for language in ("ja", "zh", "es"):
            self.assertEqual(words.keys(language), english, language)
            for key in english:
                line = words.lines(language=language)[key]
                self.assertEqual(words.fields(key, language), words.fields(key), (language, key))
                self.assertNotIn("[[", line, (language, key))
                self.assertNotRegex(line, r"[\x00-\x1f\x7f-\x9f]", (language, key))

    def test_each_line_fills_with_its_fields(self):
        for language in ("ja", "zh", "es"):
            for key in words.keys():
                said = words._fill(words.lines(language=language)[key], sample(key))
                self.assertNotRegex(said, r"[{}]", (language, key))
                for value in sample(key).values():
                    self.assertIn(value, said.lower(), (language, key))


class ThemeTest(unittest.TestCase):
    """A theme is a file of its own that holds the lines it changes; the rest is the default's."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.themes = os.path.join(self.tmp.name, "themes")
        os.makedirs(os.path.join(self.themes, "default"))
        shutil.copy(LIST, os.path.join(self.themes, "default", "en.json"))
        for patch in (mock.patch.object(words, "THEMES", self.themes), mock.patch.object(words, "THEME", "movie")):
            patch.start()
            self.addCleanup(patch.stop)
        words.reload()
        self.addCleanup(words.reload)

    def theme(self, content):
        os.makedirs(os.path.join(self.themes, "movie"), exist_ok=True)
        with open(os.path.join(self.themes, "movie", "en.json"), "w", encoding="utf-8") as handle:
            handle.write(content if isinstance(content, str) else json.dumps(content))
        words.reload()

    def test_a_line_the_theme_changes_is_heard_and_the_others_are_the_defaults(self):
        self.theme({"prompt.plan": "Houston, we have a plan.", "ping.more": "And {count} more!"})
        self.assertEqual(words.say("prompt.plan"), "Houston, we have a plan.")
        self.assertEqual(words.say("ping.more", count=words.number(2)), "And two more!")
        self.assertEqual(words.say("step.reading"), "Reading.")

    def test_a_line_that_does_not_fit_is_the_defaults(self):
        self.theme({"prompt.approval": "May I {verb}?", "prompt.plan": "A brace { out of place."})
        self.assertEqual(words.say("prompt.approval", action="push"), "Approval needed: push.")
        self.assertEqual(words.say("prompt.plan"), "A plan waits for approval.")

    def test_a_theme_cannot_add_a_key(self):
        self.theme({"made.up": "Hello."})
        with self.assertRaises(KeyError):
            words.say("made.up")
        self.assertNotIn("made.up", words.lines())

    def test_a_broken_theme_is_the_default_theme(self):
        for content in ("not json", "[1, 2]", json.dumps({"prompt.plan": 7})):
            self.theme(content)
            self.assertEqual(words.say("prompt.plan"), "A plan waits for approval.", content)

    def test_the_renderer_says_the_words_of_the_theme(self):
        self.theme({"rulebook.this": "that one", "rulebook.code": "Some code is shown."})
        self.assertIn("Use that one [[slnc", render.render("Use `src/auth/session.py` now.", "en", "en"))
        self.assertEqual(render.render("Shift a << 2 places.", "en", "en"), "Shift a that one 2 places.")
        self.assertEqual(render.render("```python\nprint(1)\n```", "en", "en"), "Some code is shown.")
        words.reload()
        with mock.patch.object(words, "THEME", words.DEFAULT):
            self.assertEqual(render.render("Shift a << 2 places.", "en", "en"), "Shift a this 2 places.")

    def test_the_sound_test_says_the_line_of_the_theme(self):
        self.theme({"test.sound": "Testing the voice."})
        from voice_companion import cli
        sent = []

        def enqueue(session, text, *args, **kwargs):
            sent.append(text)
            return {"ok": True, "added": True}

        with mock.patch.object(cli.vc_state, "is_disabled", return_value=False), \
                mock.patch.object(cli.vc_state, "load_config", return_value={}), \
                mock.patch.object(cli.client, "enqueue", side_effect=enqueue), \
                mock.patch.object(cli.client, "command", return_value={"history": [{"status": "played"}]}), \
                mock.patch.object(cli.voices, "resolve_voice", return_value="Voice"), \
                mock.patch.object(cli.voices, "label", return_value="Voice"), \
                mock.patch.object(cli.time, "sleep"), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.test_voice(types.SimpleNamespace(text=[])), 0)
        self.assertEqual(sent, ["Testing the voice."])

    def test_a_broken_default_list_is_raised_never_hidden(self):
        with open(os.path.join(self.themes, "default", "en.json"), "w", encoding="utf-8") as handle:
            handle.write("{broken")
        words.reload()
        with self.assertRaises(ValueError):
            words.say("prompt.plan")


class AnotherLanguageTest(unittest.TestCase):
    def test_a_language_with_a_file_says_its_lines(self):
        from voice_companion import words
        self.assertEqual(words.say("prompt.question", language="ja", question="名前は？"), "質問です。名前は？")
        self.assertEqual(words.say("prompt.question", language="es", question="¿Nombre?"), "Pregunta: ¿Nombre?")
        self.assertEqual(words.number(3, language="ja"), "3")

    def test_a_language_without_a_file_says_english(self):
        from voice_companion import words
        self.assertEqual(words.say("prompt.question", language="ru", question="Name?"),
                         words.say("prompt.question", question="Name?"))

    def test_the_module_language_switches_every_line(self):
        from voice_companion import words
        try:
            words.LANGUAGE = "zh"
            self.assertEqual(words.say("prompt.question", question="名字？"), "问题：名字？")
        finally:
            words.LANGUAGE = "en"


if __name__ == "__main__":
    unittest.main()
