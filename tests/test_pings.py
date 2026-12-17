#!/usr/bin/env python3
"""Pings end to end, Play after a ping, and Next with nothing newer.

  * A ping may carry the reply it announces. Play, with nothing playing, paused or waiting,
    reads the reply the last ping said announced, and it goes into the list as a final reply.
  * Pings that pile up are said in turn; past three, the rest merge into one line, which
    announces the reply of the newest one it took in.
  * Next, with nothing playing, nothing waiting and nothing newer in the list, says where
    things stand: one line made by rules from the records of standing.py, said as a prompt
    line and kept out of the list.

The controller runs with the gated stand-in for `say` of test_priorities: nothing is heard.
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from playback_support import wait_for, wait_until  # noqa: E402
from priorities_support import PriorityCase  # noqa: E402
from voice_companion import controller as vc_controller  # noqa: E402
from voice_companion import prepare  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the `vc` command.
REACHES = ["voice_companion/cli.py"]


class PingCase(PriorityCase):
    def setUp(self):
        super().setUp()
        # The voice of the lines the controller makes itself (the status line) is the setting's.
        with open(os.path.join(self.home_dir, "config.json"), "w", encoding="utf-8") as handle:
            json.dump({"voice": "Test Voice", "rate": 200}, handle)

    def ping(self, reading_id, text, reply=None, sender=None):
        payload = {"cmd": "enqueue", "text": text, "reading_id": reading_id, "voice": "Test Voice",
                   "rate": 200, "kind": "ping"}
        if sender is not None:
            payload["sender"] = sender
        if reply is not None:
            payload["reply"] = {"reading_id": "reply-" + reading_id, "text": reply, "language": "en"}
        return self.request(payload)

    def press(self, key):
        return self.request({"cmd": key, "at": time.time()})

    def record(self, session, **fields):
        folder = os.path.join(self.home_dir, "status")
        os.makedirs(folder, exist_ok=True)
        fields.setdefault("at", time.time())
        with open(os.path.join(folder, session + ".json"), "w", encoding="utf-8") as handle:
            json.dump(fields, handle)

    def listed(self):
        return [entry["id"] for entry in self.request({"cmd": "history"})["history"]]


class PlayAfterPingTest(PingCase):
    def test_play_reads_the_reply_the_last_ping_announced_live(self):
        self.ping("g", "Engine replied: the bug is fixed.", reply="The bug is fixed. The tests pass.")
        self.quiet()
        self.assertEqual(self.listed(), [])  # a ping plays live only
        self.request({"cmd": "resume"})
        self.quiet()
        self.assertEqual(self.said(), ["Engine replied: the bug is fixed.", "The bug is fixed.", "The tests pass."])
        self.assertEqual(self.listed(), [])  # the reply belongs to the list of its own session
        self.request({"cmd": "toggle"})  # Play again reads it again
        self.quiet()
        self.assertEqual(self.said()[3:], ["The bug is fixed.", "The tests pass."])

    def test_the_newest_ping_said_wins(self):
        self.ping("g1", "Alpha replied: one.", reply="Alpha's reply.")
        self.ping("g2", "Beta replied: two.", reply="Beta's reply.")
        self.quiet()
        self.request({"cmd": "resume"})
        self.quiet()
        self.assertEqual(self.said()[-1], "Beta's reply.")

    def test_a_ping_dropped_before_it_was_said_announced_nothing(self):
        self.add("f", "A final reply. It goes on.")
        wait_for(self.say_log, "A final reply.")
        self.ping("g", "Engine replied: done.", reply="The whole reply.")  # it waits for the pause
        self.request({"cmd": "interrupt"})  # the double press drops it
        self.request({"cmd": "resume"})
        self.quiet()
        self.assertNotIn("The whole reply.", self.said())

    def test_a_ping_without_a_reply_leaves_play_as_it_was(self):
        self.ping("g", "Engine replied: done.")
        self.quiet()
        self.request({"cmd": "resume"})
        self.quiet()
        self.assertEqual(self.said(), ["Engine replied: done."])

    def test_play_with_a_reading_paused_takes_that_reading_up_and_not_the_reply(self):
        self.ping("g", "Engine replied: done.", reply="The whole reply.")
        self.quiet()
        self.add("f", "Mine first. Mine second.")
        wait_for(self.say_log, "Mine first.")
        self.request({"cmd": "pause"})
        self.request({"cmd": "resume"})
        self.quiet()
        self.assertNotIn("The whole reply.", self.said())


class MergeTest(PingCase):
    def test_pings_past_three_merge_into_one_line_that_announces_the_newest_reply(self):
        self.add("f", "A final reply.")
        wait_for(self.say_log, "A final reply.")
        for number in range(1, 6):
            answer = self.ping("g%d" % number, "Session %d replied: done." % number, reply="Reply %d." % number)
            self.assertEqual(answer.get("merged", False), number > 3, number)
        self.assertEqual(self.request({"cmd": "status"})["queue"], 4)
        self.quiet()
        self.assertEqual(self.said(), ["A final reply.", "Session 1 replied: done.", "Session 2 replied: done.",
                                       "Session 3 replied: done.", "Two more sessions finished."])
        self.request({"cmd": "resume"})
        self.quiet()
        self.assertEqual(self.said()[-1], "Reply 5.")

    def test_one_past_three_is_one_more(self):
        self.add("f", "A final reply.")
        wait_for(self.say_log, "A final reply.")
        for number in range(1, 5):
            self.ping("g%d" % number, "Session %d replied: done." % number)
        self.quiet()
        self.assertEqual(self.said()[-1], "One more session finished.")


class ReplaceTest(PingCase):
    def test_a_newer_ping_of_a_session_takes_the_place_of_its_ping_that_waits(self):
        self.add("f", "A final reply.")
        wait_for(self.say_log, "A final reply.")
        self.ping("a1", "Alpha replied: one.", reply="Alpha's first reply.", sender="alpha")
        self.ping("b", "Beta replied: done.", reply="Beta's reply.", sender="beta")
        answer = self.ping("a2", "Alpha replied: two.", reply="Alpha's second reply.", sender="alpha")
        self.assertTrue(answer.get("replaced"))
        self.assertEqual(self.request({"cmd": "status"})["queue"], 2)
        self.quiet()
        self.assertEqual(self.said(), ["A final reply.", "Alpha replied: two.", "Beta replied: done."])

    def test_a_session_the_merged_line_stands_for_is_counted_once_with_its_newest_reply(self):
        self.add("f", "A final reply.")
        wait_for(self.say_log, "A final reply.")
        for name in ("alpha", "beta", "gamma", "delta"):
            self.ping(name, "%s replied: done." % name.title(), reply="%s's reply." % name.title(), sender=name)
        answer = self.ping("delta2", "Delta replied: again.", reply="Delta's newer reply.", sender="delta")
        self.assertTrue(answer.get("replaced"))
        self.quiet()
        self.assertEqual(self.said()[-1], "One more session finished.")
        self.request({"cmd": "resume"})
        self.quiet()
        self.assertEqual(self.said()[-1], "Delta's newer reply.")

    def test_a_ping_that_names_no_session_takes_no_place(self):
        self.add("f", "A final reply.")
        wait_for(self.say_log, "A final reply.")
        self.ping("g1", "Engine replied: one.", sender="engine")
        self.assertFalse(self.ping("g2", "Engine replied: two.").get("replaced", False))
        self.quiet()
        self.assertEqual(self.said(), ["A final reply.", "Engine replied: one.", "Engine replied: two."])


class CutTest(PingCase):
    def test_a_final_reply_cuts_a_ping_after_its_sentence_and_play_still_reads_its_reply(self):
        self.ping("g", "Engine replied: one. It goes on.", reply="The engine's whole reply.", sender="engine")
        wait_for(self.say_log, "Engine replied: one.")
        self.add("f", "My reply.")
        self.quiet()
        self.assertEqual(self.said(), ["Engine replied: one.", "[[slnc 300]] My reply."])
        self.request({"cmd": "resume"})
        self.quiet()
        self.assertEqual(self.said()[-1], "The engine's whole reply.")


class ListTest(PingCase):
    def test_the_list_becomes_the_replies_given_unheard_and_previous_reads_the_newest(self):
        self.add("f", "A reply read while the voice was here before.")
        self.quiet()
        answer = self.request({"cmd": "list", "readings": [{"reading_id": "r1", "text": "First reply."},
                                                           {"reading_id": "r2", "text": "Second reply."}]})
        self.assertEqual(answer.get("listed"), 2)
        self.assertEqual(self.listed(), ["r1", "r2"])
        self.press("previous")
        self.quiet()
        self.assertEqual(self.said()[-1], "Second reply.")

    def test_the_list_stays_while_a_reply_of_it_is_read(self):
        self.add("f", "One. Two.")
        wait_for(self.say_log, "One.")
        answer = self.request({"cmd": "list", "readings": [{"reading_id": "r1", "text": "First reply."}]})
        self.assertEqual(answer.get("why"), "busy")
        self.quiet()
        self.assertEqual(self.listed(), ["f"])


class StandingTest(PingCase):
    def test_next_with_nothing_newer_says_where_things_stand_and_keeps_it_out_of_the_list(self):
        self.add("f", "A final reply.")
        self.quiet()
        self.record("test", state="working", since=time.time() - 185, step="Running the tests.")
        self.record("other", state="waiting", name="voice companion engine", waits="Question: push it?")
        answer = self.press("next")
        line = ("Working for about three minutes. Last step: Running the tests. "
                "Voice companion engine waits for you. Question: push it?")
        self.assertEqual(answer["standing"], line)
        self.quiet()
        # Said through the rulebook, as any line is, sentence by sentence.
        spoken = vc_controller._chunks(prepare.prepare(line, "en", "en", {}), "en")
        self.assertEqual(self.said(), ["A final reply."] + spoken)
        self.assertIn("Running the tests", spoken[1])
        self.assertEqual(self.listed(), ["f"])
        # Said again on the next press: the list did not move. (A press soon after the first is a double press.)
        time.sleep(0.5)
        self.assertEqual(self.press("next")["standing"], line)

    def test_next_with_an_empty_list_says_where_things_stand(self):
        answer = self.press("next")
        self.assertEqual(answer["standing"], "Nothing is running.")
        self.quiet()
        self.assertEqual(self.said(), ["Nothing is running."])
        self.assertEqual(self.listed(), [])

    def test_the_session_that_owns_the_voice_is_the_current_one(self):
        with open(os.path.join(self.home_dir, "owner.json"), "w", encoding="utf-8") as handle:
            json.dump({"session": "mine", "since": time.time()}, handle)
        self.record("mine", state="done", name="Mine")
        self.record("test", state="working", since=time.time(), name="Test")
        self.assertEqual(self.press("next")["standing"], "Done. One other session is working.")

    def test_next_while_a_reading_plays_moves_on_and_says_nothing_of_where_things_stand(self):
        self.add("f", "First sentence. Second sentence.")
        wait_for(self.say_log, "First sentence.")
        answer = self.press("next")
        self.assertNotIn("standing", answer)
        self.quiet()
        self.assertEqual(self.said(), ["First sentence.", "Second sentence."])

    def test_next_with_something_newer_in_the_list_goes_there(self):
        self.add("f1", "First reply.")
        self.add("f2", "Second reply.")
        self.quiet()
        self.assertTrue(self.request({"cmd": "replay", "index": 0})["ok"])
        self.request({"cmd": "interrupt"})
        answer = self.press("next")
        self.assertNotIn("standing", answer)
        self.quiet()
        self.assertEqual(self.said()[-1], "Second reply.")

    def test_next_skips_a_ping_that_plays_with_nothing_in_the_list(self):
        self.ping("g", "Engine replied: one. And two.")
        wait_for(self.say_log, "Engine replied: one.")
        answer = self.press("next")
        self.assertNotIn("standing", answer)
        self.quiet()
        self.assertEqual(self.said(), ["Engine replied: one."])

    def test_nothing_is_said_while_the_voice_is_off(self):
        open(os.path.join(self.home_dir, "disabled"), "w").close()
        self.assertFalse(self.press("next")["ok"])
        time.sleep(0.3)
        self.assertEqual(self.said(), [])


class ClientTest(PingCase):
    """What a front end calls: the client hands the reply over with the ping, and starts a controller without waiting."""

    def tearDown(self):
        support.stop_controllers(self.dir)  # the one `start` made, should the test have failed before it left
        super().tearDown()

    def client(self, code):
        script = "import json, sys\nsys.path.insert(0, %r)\nfrom voice_companion import client\n" % ROOT + code
        done = subprocess.run([sys.executable, "-c", script], env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_a_ping_hands_its_reply_over(self):
        answer = self.client("print(json.dumps(client.enqueue('test', 'Engine replied: done.', 'g', 'Test Voice', 200,"
                             " kind='ping', reply={'reading_id': 'reply-g', 'text': 'All of it.'})))")
        self.assertTrue(answer["added"])
        self.quiet()
        self.request({"cmd": "resume"})
        self.quiet()
        self.assertEqual(self.said(), ["Engine replied: done.", "All of it."])

    def test_start_starts_a_controller_only_where_none_answers(self):
        out = self.client("import time\n"
                          "first = client.start('fresh', 'Test Voice', 200)\n"
                          "deadline = time.time() + 10\n"
                          "while time.time() < deadline and not client.is_available('fresh'):\n"
                          "    time.sleep(0.05)\n"
                          "found = client.is_available('fresh')\n"
                          "again = client.start('fresh')\n"
                          "client.request('fresh', {'cmd': 'shutdown'}, timeout=2)\n"
                          "print(json.dumps([first, found, again, client.start('test')]))")
        self.assertEqual(out, [True, True, False, False])


class CommandTest(PingCase):
    """`vc next` is the key: with nothing newer it prints the line it has the voice say."""

    def tearDown(self):
        support.stop_controllers(self.dir)
        super().tearDown()

    def vc(self, *args):
        cli = os.path.join(ROOT, "voice_companion", "cli.py")
        return subprocess.run([sys.executable, cli, *args], env=self.env, capture_output=True, text=True, timeout=30)

    def own(self, session):
        with open(os.path.join(self.home_dir, "owner.json"), "w", encoding="utf-8") as handle:
            json.dump({"session": session, "since": time.time()}, handle)

    def test_next_prints_where_things_stand(self):
        self.own("test")
        self.record("test", state="done")
        done = self.vc("next")
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "Done."))

    def test_next_starts_a_controller_for_the_session_with_the_voice_when_none_runs(self):
        self.own("fresh")
        done = self.vc("next")
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "Nothing is running."))


class HoldTest(PingCase):
    EXTRA_ENV = {"VC_MIC_FIRST_LOOK": "0"}  # a microphone in use is found at once

    def test_play_wins_over_a_microphone_hold_to_read_the_reply_a_ping_announced(self):
        self.ping("g", "Engine replied: done.", reply="The whole reply.")
        self.quiet()
        with open(self.mic_file, "w", encoding="utf-8") as handle:
            handle.write("input running\n")
        self.add("x", "Held back.", "prompt")  # a look at the microphone: it is in use
        self.assertTrue(wait_until(lambda: self.request({"cmd": "status"})["held"], timeout=5))
        self.request({"cmd": "resume"})
        wait_for(self.say_log, "The whole reply.")
        os.unlink(self.mic_file)
        self.quiet()


class ReaderKeyCase(PingCase):
    """Play with nothing to read goes to a reader front end that takes the key (readers.py).

    The test plays the bridge: it leaves an entry in readers/ and listens on the socket the entry names.
    """

    def setUp(self):
        super().setUp()
        self.folder = os.path.join(self.home_dir, "readers")
        os.makedirs(self.folder, mode=0o700, exist_ok=True)
        self.socket_path = os.path.join(self.folder, "%d.sock" % os.getpid())
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.listener.bind(self.socket_path)
        self.listener.settimeout(3)
        self.entry = os.path.join(self.folder, "%d.json" % os.getpid())
        self.register(os.getpid(), self.socket_path, ["play"])

    def tearDown(self):
        self.listener.close()
        super().tearDown()

    def register(self, pid, path, keys, at=None):
        with open(os.path.join(self.folder, "%d.json" % pid), "w", encoding="utf-8") as handle:
            json.dump({"pid": pid, "socket": path, "keys": keys, "at": at or time.time()}, handle)

    def handed(self):
        """The key a controller handed over, as the bridge would read it."""
        return json.loads(self.listener.recv(4096).decode("utf-8"))


class ReaderKeyTest(ReaderKeyCase):
    def test_play_with_nothing_to_read_goes_to_the_reader_and_nothing_else_plays(self):
        self.ping("g", "Engine replied: done.", reply="The whole reply.")
        self.quiet()
        self.request({"cmd": "resume"})
        self.assertEqual(self.handed(), {"key": "play", "session": "test"})
        self.quiet()
        self.assertEqual(self.said(), ["Engine replied: done."])  # the reply the ping announced is not read
        self.request({"cmd": "toggle"})  # the key as most keyboards send it
        self.assertEqual(self.handed()["key"], "play")

    def test_passed_reads_the_reply_the_ping_announced(self):
        self.ping("g", "Engine replied: done.", reply="The whole reply.")
        self.quiet()
        self.request({"cmd": "resume"})
        self.handed()
        self.request({"cmd": "passed", "key": "play"})
        self.quiet()
        self.assertEqual(self.said(), ["Engine replied: done.", "The whole reply."])

    def test_passed_leaves_what_started_in_the_meantime_alone(self):
        self.ping("g", "Engine replied: done.", reply="The whole reply.")
        self.quiet()
        self.request({"cmd": "resume"})
        self.handed()
        self.add("f", "A reply that came first.")
        wait_for(self.say_log, "A reply that came first.")
        self.request({"cmd": "passed", "key": "play"})
        self.quiet()
        self.assertNotIn("The whole reply.", self.said())

    def test_play_during_a_reading_asks_the_reader_first_and_pauses_on_pass(self):
        self.add("f", "One sentence. Two sentences.")
        wait_for(self.say_log, "One sentence.")
        self.request({"cmd": "toggle"})
        self.assertEqual(self.handed()["key"], "play")     # asked before pausing
        self.request({"cmd": "passed", "key": "play"})     # nothing selected
        self.assertTrue(wait_until(lambda: self.request({"cmd": "status"})["paused"], timeout=5))
        self.quiet()

    def test_taken_leaves_the_reading_alone(self):
        self.add("f", "One sentence. Two sentences.")
        wait_for(self.say_log, "One sentence.")
        self.request({"cmd": "toggle"})
        self.handed()
        self.request({"cmd": "passed", "key": "play", "taken": True})
        time.sleep(0.6)
        self.assertFalse(self.request({"cmd": "status"})["paused"])   # the app reads its selection instead
        self.quiet()

    def test_no_answer_pauses_after_the_deadline(self):
        self.add("f", "One sentence. Two sentences.")
        wait_for(self.say_log, "One sentence.")
        self.request({"cmd": "toggle"})
        self.handed()                                       # the app never answers
        self.assertTrue(wait_until(lambda: self.request({"cmd": "status"})["paused"], timeout=5))
        self.quiet()

    def test_play_with_something_paused_asks_too_and_resumes_on_pass(self):
        # A selection + Play is a user action whatever is paused: ask first; on pass, continue.
        self.add("f", "One sentence. Two sentences.")
        wait_for(self.say_log, "One sentence.")
        self.request({"cmd": "pause"})
        self.request({"cmd": "resume"})
        self.assertEqual(self.handed()["key"], "play")
        self.request({"cmd": "passed", "key": "play"})
        self.assertTrue(wait_until(lambda: not self.request({"cmd": "status"})["paused"], timeout=5))
        self.quiet()

    def test_a_reader_that_is_gone_is_forgotten_and_play_does_what_it_did(self):
        self.listener.close()
        os.unlink(self.socket_path)  # nobody listens there any more
        self.ping("g", "Engine replied: done.", reply="The whole reply.")
        self.quiet()
        self.request({"cmd": "resume"})
        self.quiet()
        self.assertEqual(self.said(), ["Engine replied: done.", "The whole reply."])
        self.assertFalse(os.path.exists(self.entry))

    def test_the_entry_of_a_process_that_ended_is_removed(self):
        os.unlink(self.entry)
        gone = os.path.join(self.folder, "999999.json")
        self.register(999999, self.socket_path, ["play"])  # no such process
        self.ping("g", "Engine replied: done.", reply="The whole reply.")
        self.quiet()
        self.request({"cmd": "resume"})
        self.quiet()
        self.assertIn("The whole reply.", self.said())
        self.assertFalse(os.path.exists(gone))

    def test_the_newest_reader_is_asked(self):
        older = os.path.join(self.dir, "older.sock")
        other = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        other.bind(older)
        other.settimeout(0.5)
        try:
            self.register(os.getppid(), older, ["play"], at=time.time() - 60)
            self.request({"cmd": "resume"})
            self.assertEqual(self.handed()["key"], "play")
            with self.assertRaises(socket.timeout):
                other.recv(4096)
        finally:
            other.close()

    def test_the_switch_off_asks_nobody(self):
        # Off says "VC off." and goes off when that line is said; then Play asks nobody.
        self.request({"cmd": "off"})
        self.quiet()                                       # lets "VC off." be said (the gate)
        self.assertTrue(wait_until(lambda: os.path.exists(os.path.join(self.home_dir, "disabled")), timeout=10))
        self.request({"cmd": "resume"})
        self.listener.settimeout(0.5)
        with self.assertRaises(socket.timeout):
            self.listener.recv(4096)


class ReaderKeyHoldTest(ReaderKeyCase):
    EXTRA_ENV = {"VC_MIC_FIRST_LOOK": "0"}  # a microphone in use is found at once

    def test_play_wins_over_a_microphone_hold_when_a_reader_takes_it(self):
        with open(self.mic_file, "w", encoding="utf-8") as handle:
            handle.write("input running\n")
        self.add("x", "Held back.", "prompt")  # a look at the microphone: it is in use
        self.assertTrue(wait_until(lambda: self.request({"cmd": "status"})["held"], timeout=5))
        self.request({"cmd": "resume"})
        self.assertEqual(self.handed()["key"], "play")
        self.assertFalse(self.request({"cmd": "status"})["held"])
        os.unlink(self.mic_file)
        self.quiet()


class PointerTest(PingCase):
    """A controller that starts a reading marks its session current, for the media keys (the review's finding)."""

    def test_a_pointer_that_cannot_be_written_loses_no_reading(self):
        os.mkdir(os.path.join(self.home_dir, "current"))  # the pointer cannot be replaced
        self.assertTrue(self.add("f", "The reply is read all the same.")["added"])
        self.quiet()
        self.assertEqual(self.said(), ["The reply is read all the same."])
        # A replay marks the session too, and goes on as well.
        self.assertTrue(self.request({"cmd": "replay", "index": 0})["ok"])
        self.quiet()
        self.assertEqual(self.said(), ["The reply is read all the same."] * 2)


class OthersVoiceTest(PingCase):
    """The lines of other sessions in the voice chosen for them in their language, `others_voices`.

    The controller's own session is "test". A line that names another session in `sender` is read in that
    voice: a ping, the reply Play reads after it, and the line of what waits there. A line of this session,
    and one that names none, keeps the voice of all.
    """

    def setUp(self):
        super().setUp()
        self.configure(others_voices={"en": "Other Voice"})

    def configure(self, **fields):
        with open(os.path.join(self.home_dir, "config.json"), "w", encoding="utf-8") as handle:
            json.dump(dict({"voice": "Test Voice", "rate": 200}, **fields), handle)

    def voice_of(self, text):
        """The voice a sentence was handed to: the stand-in for `say` writes `-v VOICE -r RATE`, then the text."""
        lines = support.read(self.say_log).split("\n")
        return lines[lines.index(text) - 3]

    def line(self, reading_id, text, kind, sender=None):
        payload = {"cmd": "enqueue", "text": text, "reading_id": reading_id, "voice": "Test Voice",
                   "rate": 200, "kind": kind}
        if sender is not None:
            payload["sender"] = sender
        return self.request(payload)

    def test_a_ping_of_another_session_and_the_reply_play_reads_after_it_have_the_voice_of_other_sessions(self):
        self.ping("g", "Engine replied: the bug is fixed.", reply="The bug is fixed.", sender="elsewhere")
        self.quiet()
        self.request({"cmd": "resume"})  # Play reads the reply the ping announced
        self.quiet()
        self.assertEqual(self.said(), ["Engine replied: the bug is fixed.", "The bug is fixed."])
        self.assertEqual(self.voice_of("Engine replied: the bug is fixed."), "Other Voice")
        self.assertEqual(self.voice_of("The bug is fixed."), "Other Voice")

    def test_a_line_of_what_waits_in_another_session_has_it_too(self):
        self.line("p", "Beta waits for you.", "prompt", sender="elsewhere")
        self.quiet()
        self.assertEqual(self.voice_of("Beta waits for you."), "Other Voice")

    def test_a_line_of_this_session_and_one_that_names_none_keep_the_voice_of_all(self):
        self.ping("g", "This session replied: done.", sender="test")
        self.quiet()
        self.add("f", "A reply of this session.")
        self.quiet()
        self.assertEqual(self.voice_of("This session replied: done."), "Test Voice")
        self.assertEqual(self.voice_of("A reply of this session."), "Test Voice")

    def test_auto_gives_other_sessions_the_same_voice(self):
        self.configure()  # the setting at its default
        self.ping("g", "Engine replied: done.", sender="elsewhere")
        self.quiet()
        self.assertEqual(self.voice_of("Engine replied: done."), "Test Voice")

    def test_a_line_handed_over_keeps_the_session_it_speaks_for(self):
        # The voice moved to another session: the controller there tells the lines of other sessions apart too.
        self.add("f", "A reply. With more to say.")
        support.wait_for(self.say_log, "A reply.")
        self.line("p", "Beta waits for you.", "prompt", sender="elsewhere")
        status = self.request({"cmd": "interrupt", "keep": ["prompt"], "hand_over": True})
        self.assertEqual([(line["reading_id"], line.get("sender")) for line in status["handed"]], [("p", "elsewhere")])
        self.assertEqual(status["handed"][0]["voice"], "Test Voice")  # the voice of all: the sender decides there


# A stand-in for the player of a short sound: writes the name of the sound it was asked for into VC_SOUND_LOG.
SOUND_STUB = """#!/bin/sh
for last; do :; done
name=$(basename "$last")
printf '%s\\n' "${name%.*}" >> "$VC_SOUND_LOG"
"""


class DuringAFinalTest(PingCase):
    """A ping that arrives while a final reply plays in the same controller.

    Nothing sounds at once: it waits in the queue of its own controller, not for the voice of another one.
    It is said after the reply, in the pause between two readings. A newer arrival takes the place of an
    older one that waits: a ping of the same session, or another update.
    """

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.sound_log = os.path.join(folder.name, "sound.log")
        support.write_executable(os.path.join(folder.name, "sound-stub"), SOUND_STUB)
        self.EXTRA_ENV = dict(self.EXTRA_ENV, VC_SOUND=os.path.join(folder.name, "sound-stub"),
                              VC_SOUND_LOG=self.sound_log)
        super().setUp()

    def heard(self):
        try:
            return [line for line in support.read(self.sound_log).split("\n") if line]
        except OSError:
            return []

    def test_a_ping_that_waits_behind_a_final_in_the_same_controller_gives_no_arrival_sound(self):
        self.add("f", "A final reply. It goes on.")
        wait_for(self.say_log, "A final reply.")
        self.ping("g", "Alpha replied: done.", sender="alpha")
        time.sleep(0.4)
        self.assertEqual(self.heard(), [])  # it waits for its own controller: no sound
        self.assertEqual(self.request({"cmd": "status"})["queue"], 1)
        self.quiet()
        self.assertEqual(self.said(), ["A final reply.", "It goes on.", "Alpha replied: done."])
        self.assertEqual(self.heard(), [])

    def test_a_newer_arrival_takes_the_place_of_the_one_that_waits(self):
        self.add("f", "A final reply. It goes on.")
        wait_for(self.say_log, "A final reply.")
        self.ping("a1", "Alpha replied: one.", sender="alpha")
        self.add("u1", "First update.", "update")
        self.ping("a2", "Alpha replied: two.", sender="alpha")  # takes the place of the ping of alpha
        self.add("u2", "Second update.", "update")  # takes the place of the update that waited
        self.quiet()
        self.assertEqual(self.said(), ["A final reply.", "It goes on.", "Alpha replied: two.", "Second update."])
        self.assertEqual(self.heard(), [])


if __name__ == "__main__":
    unittest.main()

if sys.platform == "win32":  # skipped on Windows, for the reason given
    import unittest as _win_unittest
    _win_skip = _win_unittest.skip("needs a POSIX shell (the voice stand-ins are /bin/sh scripts) and POSIX signals")
    for _win_name, _win_value in list(globals().items()):
        if (isinstance(_win_value, type) and issubclass(_win_value, _win_unittest.TestCase)
                and _win_value is not _win_unittest.TestCase):
            globals()[_win_name] = _win_skip(_win_value)
