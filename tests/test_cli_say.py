#!/usr/bin/env python3
"""The vc command line: `vc say`, and how it reads a text."""
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
import cli_support  # noqa: E402
from cli_support import CLI  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the `vc` command.
REACHES = ["voice_companion/cli.py"]


class SayCommandTest(cli_support.CliCase):
    """`vc say`: what it reads, in which session, and what it does to what plays or waits."""

    @unittest.skipUnless(sys.platform == "linux", "the selection is read through wl-paste or xclip on Linux")
    def test_say_reads_the_primary_selection(self):
        tools = os.path.join(self.dir, "tools")
        os.makedirs(tools)
        stub = os.path.join(tools, "xclip")
        with open(stub, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\nprintf 'Selected words.'\n")
        os.chmod(stub, 0o755)
        self.env["PATH"] = tools + os.pathsep + self.env.get("PATH", "")
        self.env.pop("WAYLAND_DISPLAY", None)
        out = self.vc("say", "--selection", "--now")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        support.wait_for(os.path.join(self.dir, "say.log"), "Selected words.")

    def test_say_reads_any_text_through_the_rules(self):
        self.use_stub_voice()
        out = self.vc("say", "Run `make test` in `src/auth/session.py`.")
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertIn("Reading 41 characters", out.stdout)
        log = self.wait_log("make test")
        self.assertIn("in this.", log)
        self.assertNotIn("session.py", log)
        # Piped in, the same.
        piped = subprocess.run([sys.executable, CLI, "say"], input="Piped text is read too.", encoding="utf-8", text=True,
                               capture_output=True, env=self.env, timeout=20)
        self.assertEqual(piped.returncode, 0, piped.stdout)
        self.wait_log("Piped text is read too.")
        nothing = subprocess.run([sys.executable, CLI, "say"], input="   ", encoding="utf-8", text=True, capture_output=True,
                                 env=self.env, timeout=20)
        self.assertEqual(nothing.returncode, 1)
        self.assertIn("nothing to read", nothing.stdout)
        self.vc("--session", "vc-say", "stop")

    def test_say_labels_a_block_after_its_sentence_and_hints_three_times(self):
        self.use_stub_voice()
        text = "The table is below.\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\nThat is all."
        for number in range(4):
            self.assertEqual(self.vc("say", "--now", text).returncode, 0)
            log = self.wait_count("That is all.", number + 1)
        labels = [call for call in self.calls(log) if "Table on screen." in call[1]]
        self.assertEqual(len(labels), 4)
        # At the text's own rate (204 is the default), with the silence of 1200 ms after it.
        self.assertEqual({rate for rate, _text in labels}, {204})
        self.assertEqual([("Pause if you want to look." in words) for _rate, words in labels],
                         [True, True, True, False])
        self.assertIn("[[slnc 1200]] That is all.", log)
        # The sentence and the rest are read at the rate that was set, and nothing describes the table.
        self.assertEqual({rate for rate, words in self.calls(log) if "screen" not in words}, {204})
        for word in ("rows", "columns", "Here's a table"):
            self.assertNotIn(word, log)
        with open(os.path.join(self.home, "hints.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["pause"]["count"], 3)

    def test_say_says_no_label_when_no_sentence_came_before(self):
        self.use_stub_voice()
        self.assertEqual(self.vc("say", "--now", "## Results\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\nEnd of it.").returncode, 0)
        log = self.wait_count("End of it.", 1)
        self.assertNotIn("on screen", log)
        self.assertFalse(os.path.exists(os.path.join(self.home, "hints.json")))

    def test_say_now_reads_in_a_session_of_its_own_and_leaves_the_agents_list_alone(self):
        # A reading a reader front end starts is one-time and has a session of its own: what plays in the
        # session with the voice is ended, and that session's list holds nothing of the reading.
        self.use_stub_voice()
        self.env["VC_SAY_SLEEP"] = "3"  # long enough to still be reading
        self.seed("ownership.is_owner('s-one', '/work/alpha')\n"
                  "from voice_companion import client\n"
                  "client.enqueue('s-one', 'A reply that is being read. It has two sentences.', 'r1', "
                  "'Samantha (English (US))', 204)\n")
        self.wait_log("A reply that is being read.")
        self.assertEqual(self.vc("say", "--now", "Read this instead.").returncode, 0)
        self.wait_log("Read this instead.")
        history = self.history("s-one")
        self.assertEqual([entry["status"] for entry in history][:1], ["interrupted"])
        self.assertNotIn("Read this instead.", [entry["title"] for entry in history])
        # The reading has a controller of its own, apart from the agent session's.
        self.assertTrue(os.path.exists(os.path.join(self.home, "control", "vc-say.pid")))
        self.assertIn("Read this instead.", [entry["title"] for entry in self.history("vc-say")])

    def test_say_reads_in_its_own_session_without_starting_the_agents_controller(self):
        # An agent session has the voice, and its controller left after an idle hour. `vc say` reads in its
        # own session and starts nothing there: the next ping or reply of that session starts its own.
        self.use_stub_voice()
        self.env["VC_SAY_SLEEP"] = "3"
        self.seed("ownership.is_owner('s-one', '/work/alpha')\n")
        self.assertEqual(self.vc("say", "Read in a session of its own.").returncode, 0)
        self.wait_log("Read in a session of its own.")
        self.assertIn("Read in a session of its own.", [entry["title"] for entry in self.history("vc-say")])
        self.assertFalse(os.path.exists(os.path.join(self.home, "control", "s-one.pid")))

    def test_what_say_reads_is_one_time_and_leaves_the_list_when_it_ends(self):
        # The Quick Action runs `vc say --now` (see the test of its workflow below), so it reads the same way.
        # A reading of a reader front end is thrown away when it ends: previous finds nothing, as on an empty list,
        # and a second say of the same text is a new reading.
        self.use_stub_voice()
        self.assertEqual(self.vc("say", "--now", "First one. Second one.").returncode, 0)
        self.wait_count("Second one.", 1)
        self.wait_quiet(session="vc-say")
        self.assertEqual(support.request(self.dir, "vc-say", {"cmd": "history"})["history"], [])
        self.assertEqual(support.request(self.dir, "vc-say", {"cmd": "previous"})["error"], "no history")
        self.assertEqual(self.vc("say", "--now", "First one. Second one.").returncode, 0)
        self.wait_count("Second one.", 2)
        self.wait_quiet(session="vc-say")
        self.assertEqual(support.request(self.dir, "vc-say", {"cmd": "history"})["history"], [])

    def test_say_now_stops_what_sounds_and_reads_in_its_own_session(self):
        # The Quick Action (`vc say --now`) ends what is being read and reads the selection in the reader's own
        # session. An agent session that claimed the voice meanwhile is not disturbed, and starts no controller.
        self.article_left_in_its_own_session()
        self.assertEqual(self.vc("say", "--now", "New selection here.").returncode, 0)
        self.wait_log("New selection here.")
        self.assertFalse(os.path.exists(os.path.join(self.home, "control", "s-one.pid")))
        self.let_go()
        self.wait_quiet(session="vc-say")
        self.assertNotIn("Article two.", self.wait_log("New selection here."))

    def test_stop_speaking_stops_a_reading_left_in_its_own_session_too(self):
        # The speak tool's stop_speaking stopped only the session that has the voice, and the article went on.
        self.article_left_in_its_own_session()
        done = subprocess.run([sys.executable, "-c", (
            "import sys; sys.path.insert(0, %r)\n"
            "from voice_companion import mcp_server\n"
            "print(mcp_server.call_tool('stop_speaking', {})['content'][0]['text'])" % ROOT)],
            capture_output=True, encoding="utf-8", text=True, env=self.env, timeout=20)
        self.assertEqual(done.stdout.strip(), "Stopped.", done.stderr)
        status = support.request(self.dir, "vc-say", {"cmd": "status"})
        self.assertEqual((status["playing"], status["paused"], status["current"]), (False, False, None))
        self.assertFalse(os.path.exists(os.path.join(self.home, "control", "s-one.pid")))  # nothing started there

    def test_say_waits_behind_a_reading_left_in_its_own_session_instead_of_reading_beside_it(self):
        # Without --now nothing is stopped, so the text waits its turn where the article is read. The controller
        # of the session that took the voice, started for it, read it at once over the article.
        self.article_left_in_its_own_session()
        self.assertEqual(self.vc("say", "Read after the article.").returncode, 0)
        self.assertEqual(support.request(self.dir, "vc-say", {"cmd": "status"})["queue"], 1)
        self.assertFalse(os.path.exists(os.path.join(self.home, "control", "s-one.pid")))
        self.let_go()
        log = self.wait_log("Read after the article.")
        self.assertLess(log.index("Article three."), log.index("Read after the article."))

    def test_say_without_now_waits_for_the_voice_and_is_said_after_the_agent_s_readings(self):
        # Known edge: it used to wait behind that reading in one queue; now it waits for the voice in its own
        # session. The controller that has the voice says its own queue first (a reply that came after the text),
        # and the waiting text is said when the voice is free.
        self.use_stub_voice()
        self.hold_voice()
        self.seed("ownership.is_owner('s-one', '/work/alpha')\n"
                  "from voice_companion import client\n"
                  "client.enqueue('s-one', 'A reply that is read. It goes on.', 'r1', 'Samantha (English (US))', 204)\n")
        self.wait_log("A reply that is read.")
        waits = self.vc("say", "A text for later.")
        self.assertIn("Waiting for the voice", waits.stdout)
        self.seed("from voice_companion import client\n"
                  "client.enqueue('s-one', 'A reply that came later.', 'r2', 'Samantha (English (US))', 204)\n")
        self.let_go()
        log = self.wait_log("A text for later.")
        self.assertLess(log.index("It goes on."), log.index("A reply that came later."))
        self.assertLess(log.index("A reply that came later."), log.index("A text for later."))

    def test_what_say_reads_cuts_an_update_that_plays_after_its_sentence(self):
        # Read as a final reply, it cuts an update after the sentence being said, as a reply does.
        self.use_stub_voice()
        self.hold_voice()
        self.seed("from voice_companion import client\n"
                  "client.enqueue('vc-say', 'Update one. Update two.', 'u', 'Samantha (English (US))', 204, "
                  "kind='update')\n")
        self.wait_log("Update one.")
        self.assertEqual(self.vc("say", "Read this instead.").returncode, 0)
        self.let_go()
        self.wait_log("Read this instead.")
        self.wait_quiet()
        log = self.wait_log("Update one.")
        self.assertLess(log.index("Update one."), log.index("Read this instead."))
        self.assertNotIn("Update two.", log)

    def test_what_say_reads_drops_the_updates_that_wait_as_a_reply_does(self):
        self.use_stub_voice()
        self.hold_voice()
        self.seed("from voice_companion import client\n"
                  "client.enqueue('vc-say', 'A reply is being read.', 'f', 'Samantha (English (US))', 204)\n")
        self.wait_log("A reply is being read.")
        self.seed("from voice_companion import client\n"
                  "client.enqueue('vc-say', 'An update that waits.', 'u', 'Samantha (English (US))', 204, "
                  "kind='update')\n")
        self.assertEqual(self.vc("say", "Read this too.").returncode, 0)
        self.let_go()
        self.wait_log("Read this too.")
        self.wait_quiet()
        log = self.wait_log("A reply is being read.")
        self.assertLess(log.index("A reply is being read."), log.index("Read this too."))
        self.assertNotIn("An update that waits.", log)

    def test_what_say_is_given_while_a_microphone_is_in_use_is_not_read_and_is_listed_for_previous(self):
        # Read as a final reply, it is not read while a microphone is in use, and listed unheard, as a reply is.
        # That counts as taken (say.read_aloud): the Quick Action, which runs `vc say --now`, shows no error.
        self.use_stub_voice()
        mic = os.path.join(self.dir, "mic.txt")
        self.env.update({"VC_MIC": mic, "VC_MIC_FIRST_LOOK": "0"})  # a microphone in use is found at once
        with open(mic, "w", encoding="utf-8") as handle:
            handle.write("input running\n")
        said = self.vc("say", "Said during a call.")
        self.assertEqual(said.returncode, 0)
        self.assertIn("Kept in the list, where Previous reaches it: a microphone is in use, and nothing is read "
                      "while it is.", said.stdout)
        history = support.request(self.dir, "vc-say", {"cmd": "history"})["history"]
        self.assertEqual([(entry["kind"], entry["status"]) for entry in history], [("final", "dropped")])
        self.assertFalse(os.path.exists(os.path.join(self.dir, "say.log")))  # nothing was said
        # The listener wins over the hold. This is the controller's first reading, which lists the voices before
        # it starts ("say -v ?", seconds on a busy machine), so it is given the patience the client gives one.
        support.request(self.dir, "vc-say", {"cmd": "previous"}, timeout=10)
        self.wait_log("Said during a call.")


class SayTest(unittest.TestCase):
    """`vc say` hands its reading over as a final reply, and believes only an answer that took it."""

    def read_aloud(self, answer, available=True):
        """say.read_aloud on a short text, with `answer` from the controller. Return (its result, what was sent)."""
        from voice_companion import say
        sent = []

        def enqueue(*args, **kwargs):
            sent.append(kwargs)
            return dict(answer)

        with mock.patch.object(say.state, "is_disabled", return_value=False), \
                mock.patch.object(say.state, "load_config", return_value={}), \
                mock.patch.object(say, "target_session", return_value="s"), \
                mock.patch.object(say.client, "enqueue", side_effect=enqueue), \
                mock.patch.object(say.client, "is_available", return_value=available), \
                mock.patch.object(say.voices, "resolve_voice", return_value="Voice"), \
                mock.patch.object(say.voices, "label", return_value="Voice"):
            return say.read_aloud("Hello there."), sent

    def test_a_reader_reading_plays_in_its_own_session_and_an_agents_reading_where_the_voice_is(self):
        # A reading a reader front end starts (`by` "reader": `vc say`, the Quick Action, the bridge) always has
        # a session of its own. An agent's own reading (the speak tool, `by` "agent") keeps the session that has
        # the voice, whether or not its controller runs (`client.enqueue` starts it).
        from voice_companion import say
        with mock.patch.object(say.ownership, "owner", return_value="s-one"), \
                mock.patch.object(say.client, "is_available", return_value=False):
            self.assertEqual(say.target_session(), say.SESSION)
            self.assertEqual(say.target_session("reader"), say.SESSION)
            self.assertEqual(say.target_session("agent"), "s-one")
        with mock.patch.object(say.ownership, "owner", return_value=None), \
                mock.patch.object(say.client, "is_available", return_value=False):
            self.assertEqual(say.target_session(), say.SESSION)
            self.assertEqual(say.target_session("agent"), say.SESSION)

    def test_read_aloud_chooses_the_session_by_who_started_the_reading(self):
        from voice_companion import say
        sent = []

        def enqueue(session, *args, **kwargs):
            sent.append((session, kwargs.get("by")))
            return {"ok": True, "added": True}

        with mock.patch.object(say.state, "is_disabled", return_value=False), \
                mock.patch.object(say.state, "load_config", return_value={}), \
                mock.patch.object(say.ownership, "owner", return_value="s-one"), \
                mock.patch.object(say.client, "is_available", return_value=True), \
                mock.patch.object(say.client, "enqueue", side_effect=enqueue), \
                mock.patch.object(say.voices, "resolve_voice", return_value="Voice"), \
                mock.patch.object(say.voices, "label", return_value="Voice"):
            self.assertTrue(say.read_aloud("Hello there.")[0])
            self.assertTrue(say.read_aloud("Hello there.", by="agent")[0])
        self.assertEqual(sent, [(say.SESSION, "reader"), ("s-one", "agent")])

    def test_an_agents_reading_still_going_in_its_own_session_keeps_the_text_there_while_the_owner_has_no_controller(self):
        # An agent's reading begun in SESSION while nobody had the voice. Starting the owner's controller would
        # read beside it. A reader's reading does not go there at all.
        from voice_companion import say
        for status, where in (({"ok": True, "current": {"id": "a"}, "queue": 0}, say.SESSION),  # plays or is paused
                              ({"ok": True, "current": None, "queue": 1}, say.SESSION),  # waits
                              ({"ok": True, "current": None, "queue": 0}, "s-one")):  # over
            with mock.patch.object(say.ownership, "owner", return_value="s-one"), \
                    mock.patch.object(say.client, "is_available", side_effect=lambda name: name == say.SESSION), \
                    mock.patch.object(say.client, "command", return_value=status):
                self.assertEqual(say.target_session("agent"), where, status)
                self.assertEqual(say.target_session(), say.SESSION)
        with mock.patch.object(say.ownership, "owner", return_value="s-one"), \
                mock.patch.object(say.client, "is_available", return_value=True), \
                mock.patch.object(say.client, "command", return_value={"ok": True, "current": {"id": "a"}}) as command:
            self.assertEqual(say.target_session("agent"), "s-one")  # the owner's controller runs: it reads, as ever
        command.assert_not_called()

    def test_stop_ends_what_plays_in_its_own_session_as_well_as_in_the_session_that_has_the_voice(self):
        # And in the session whose controller is sounding, whichever it is: one voice at a time (sounding.py).
        from voice_companion import say
        for owner, sounds, told in (
                ("s-one", None, [("s-one", "interrupt"), (say.SESSION, "interrupt")]),
                (None, None, [(say.SESSION, "interrupt")]),
                ("s-one", "s-three", [("s-one", "interrupt"), (say.SESSION, "interrupt"), ("s-three", "interrupt")]),
                ("s-one", "s-one", [("s-one", "interrupt"), (say.SESSION, "interrupt")]),
                (None, "s-three", [(say.SESSION, "interrupt"), ("s-three", "interrupt")])):
            sent = []
            fields = []
            with mock.patch.object(say.ownership, "owner", return_value=owner), \
                    mock.patch.object(say.sounding, "holder", return_value=sounds), \
                    mock.patch.object(say.client, "is_available", return_value=True), \
                    mock.patch.object(say.client, "command",
                                      side_effect=lambda *args, **more: sent.append(args) or fields.append(more) or {}):
                self.assertTrue(say.stop())
            self.assertEqual(sent, told, (owner, sounds))
            # What only waits for the voice there was not being read: it is left to be said later.
            self.assertEqual(fields, [{"unless_waiting": True}] * len(told))
        with mock.patch.object(say.client, "is_available", return_value=False), \
                mock.patch.object(say.sounding, "holder", return_value=None):
            self.assertFalse(say.stop("s-two"))

    def test_now_stops_first_and_then_chooses_where_to_read(self):
        # Once what played in a session of its own is stopped, nothing keeps the text there (target_session).
        from voice_companion import say
        order = []
        with mock.patch.object(say.state, "is_disabled", return_value=False), \
                mock.patch.object(say.state, "load_config", return_value={}), \
                mock.patch.object(say, "stop", side_effect=lambda *args: order.append("stop")), \
                mock.patch.object(say, "target_session", side_effect=lambda *by: order.append("choose") or "s"), \
                mock.patch.object(say.client, "enqueue", return_value={"ok": True, "added": True}) as enqueue, \
                mock.patch.object(say.voices, "resolve_voice", return_value="Voice"), \
                mock.patch.object(say.voices, "label", return_value="Voice"):
            self.assertTrue(say.read_aloud("Hello there.", now=True)[0])
        self.assertEqual(order, ["stop", "choose"])
        self.assertIs(enqueue.call_args[1]["take"], True)  # and the reading takes the voice, wherever it is

    def test_a_reading_the_user_asked_for_is_a_final_reply(self):
        # In the list that Previous and Next go through, and it cuts an update or a step that plays and
        # drops the ones that wait, as a reply does (see controller.KINDS). It is no prompt line: those
        # are kept out of the list. The Quick Action runs `vc say --now`, so it reads the same way.
        result, sent = self.read_aloud({"ok": True, "added": True})
        self.assertEqual(result, (True, "Reading 12 characters with Voice."))
        self.assertEqual((sent[0]["kind"], sent[0]["take"]), ("final", False))  # it waits its turn

    def test_a_reading_that_waits_for_the_voice_was_taken_and_says_that_it_waits(self):
        # One voice at a time: the controller of another session is sounding, and the text is read after it.
        result, _sent = self.read_aloud({"ok": True, "added": True, "voice": "elsewhere"})
        self.assertEqual(result, (True, "Waiting for the voice: another reading has it. 12 characters with Voice."))

    def test_a_controller_that_answered_no_did_not_take_the_reading(self):
        # Switched off between the check here and the controller's own: it was reported as read.
        result, _sent = self.read_aloud({"ok": False, "error": "disabled", "added": False})
        self.assertEqual(result, (False, "Could not start playback: disabled"))

    def test_a_reading_turned_away_while_a_microphone_is_in_use_is_reported(self):
        result, _sent = self.read_aloud({"ok": True, "added": False, "why": "held"})
        self.assertEqual(result, (False, "Not read: a microphone is in use, and nothing is read while it is."))

    def test_a_final_reply_kept_in_the_list_while_a_microphone_is_in_use_was_taken(self):
        # The speak tool reads as a final reply: during a hold it goes into the list unheard, and the agent
        # that called the tool is told so, with no error to retry or to explain.
        result, _sent = self.read_aloud({"ok": True, "added": False, "why": "held", "listed": True})
        self.assertEqual(result, (True, "Kept in the list, where Previous reaches it: a microphone is in use, "
                                        "and nothing is read while it is."))

    def test_a_controller_that_is_alive_but_slow_to_answer_has_the_reading(self):
        slow = {"ok": False, "error": "timed out", "unanswered": True, "added": False}
        self.assertTrue(self.read_aloud(slow)[0][0])
        self.assertEqual(self.read_aloud(slow, available=False)[0], (False, "Could not start playback: timed out"))


class ShimSayTest(cli_support.CliCase):
    """`vc say` through the shared Windows shim: the text reaches the voice whole, and no command runs."""

    @unittest.skipUnless(sys.platform == "win32", "the shared command is a batch file over cmd on Windows")
    def test_say_through_the_shim_keeps_hostile_text_whole_and_runs_no_command(self):
        self.use_stub_voice()
        setup = subprocess.run(
            [sys.executable, "-c",
             "import sys; sys.path.insert(0, %r)\n"
             "from voice_companion import state\n"
             "state.record_plugin_root(%r)\n"
             "state.ensure_cli_shim()" % (ROOT, ROOT)],
            env=self.env, capture_output=True, encoding="utf-8", text=True, timeout=30)
        self.assertEqual(setup.returncode, 0, setup.stderr)
        shim = os.path.join(self.home, "bin", "vc.cmd")
        self.assertTrue(os.path.isfile(shim), shim)
        text = 'Say "hello" & echo PWNED>pwned.txt | findstr PWNED % 50% ^ bang! 日本語'
        work = os.path.join(self.dir, "work")
        os.makedirs(work)
        done = subprocess.run([shim, "say", "--now", text], env=self.env, cwd=work, capture_output=True,
                              encoding="utf-8", text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Reading", done.stdout)
        self.wait_quiet()
        self.assertNotIn("PWNED", done.stdout, "a command in the text ran")
        self.assertFalse(os.path.exists(os.path.join(work, "pwned.txt")), "a command in the text ran")
        log_path = os.path.join(self.dir, "say.log")
        with open(log_path, encoding="utf-8") as handle:
            through_shim = self.calls(handle.read())
        self.assertTrue(through_shim)
        # The same text sent straight to the command line, with no cmd hop, reaches the voice the same way.
        support.stop_controllers(self.dir)
        os.remove(log_path)
        direct = self.vc("say", "--now", text)
        self.assertEqual(direct.returncode, 0, direct.stdout + direct.stderr)
        self.wait_quiet()
        with open(log_path, encoding="utf-8") as handle:
            through_cli = self.calls(handle.read())
        self.assertEqual(through_shim, through_cli)


if __name__ == "__main__":
    unittest.main()
