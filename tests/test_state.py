#!/usr/bin/env python3
"""The state: what the voice is doing now, as one object and one sentence from one place (sounding.now).

`vc state` prints the sentence and `vc state --json` the object; the reader bridge gives the same
object to its front end. Nothing new is written for it. It is read from what is there already: the
master switch, the record every controller keeps of its own session (control/KEY.media.json), the
names in the records of the sessions, and the settings.

The first tests write such a home by hand and read the state from it. The last ones run real
controllers that share a home, with stand-in voices: no test makes a sound.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "voice_companion", "cli.py")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from voices_support import VoicesCase, wait_until  # noqa: E402
from voice_companion import sounding  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the `vc` command.
REACHES = ["voice_companion/cli.py"]


class HomeCase(unittest.TestCase):
    """A home folder written by hand: what controllers and front ends would have left in it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(os.path.join(self.home, "control"))
        os.makedirs(os.path.join(self.home, "status"))
        self.env = support.env_for(self.tmp.name)
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait(timeout=30)
        self.dead = gone.pid  # the number of a process that has ended

    def write(self, name, value):
        with open(os.path.join(self.home, name), "w", encoding="utf-8") as handle:
            handle.write(value if isinstance(value, str) else json.dumps(value))

    def controller(self, key, state="stopped", waiting=0, alive=True, **fields):
        """The record a controller keeps of its session, and the file with its process number."""
        record = {"state": state, "title": None, "session": key, "updated": time.time(), "waiting": waiting,
                  "by": None, "label": None, "sender": None}
        record.update(fields)
        self.write("control/%s.media.json" % key, record)
        self.write("control/%s.pid" % key, str(os.getpid() if alive else self.dead))

    def named(self, key, name):
        """The record a front end keeps of a session: its name."""
        self.write("status/%s.json" % key, {"name": name, "state": "done", "at": time.time()})

    def voice(self, key):
        """The lock file says that this session's controller has the voice."""
        self.write("voice.lock", {"session": key, "pid": os.getpid(), "since": time.time()})

    def now(self):
        done = subprocess.run(support.python("import json", "from voice_companion import sounding",
                                             "print(json.dumps(sounding.now()))"),
                              env=self.env, capture_output=True, encoding="utf-8", text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def vc(self, *words):
        return subprocess.run([sys.executable, CLI, *words], env=self.env, capture_output=True, encoding="utf-8", text=True, timeout=60)


class SentenceTest(HomeCase):
    def test_with_nothing_going_on_it_is_ready(self):
        self.assertEqual(self.now(), {"voice": "on", "sounding": None, "waiting": [], "speed": 1, "rate": 204,
                                      "sentence": "Ready."})

    def test_the_switch_comes_first(self):
        self.controller("vc-say", "playing", by="reader", label="Slack")
        self.voice("vc-say")
        self.write("disabled", "1")
        found = self.now()
        self.assertEqual((found["voice"], found["sentence"]), ("off", "Voice off."))

    def test_a_reading_of_a_reader_front_end_is_named_by_its_title_or_as_a_selection(self):
        self.controller("vc-say", "playing", by="reader", label="Slack")
        self.voice("vc-say")
        found = self.now()
        self.assertEqual(found["sounding"], {"session": "vc-say", "title": "Slack", "paused": False, "by": "reader"})
        self.assertEqual(found["sentence"], "Reading Slack.")
        self.controller("vc-say", "playing", by="reader")
        self.assertEqual(self.now()["sentence"], "Reading a selection.")

    def test_a_paused_reading_says_so(self):
        self.controller("vc-say", "paused", by="reader", label="Slack")
        self.write("current", "vc-say")  # it read last, and nothing has taken the voice since
        found = self.now()
        self.assertEqual(found["sounding"], {"session": "vc-say", "title": "Slack", "paused": True, "by": "reader"})
        self.assertEqual(found["sentence"], "Paused: Slack.")

    def test_a_reading_of_an_agent_is_named_by_its_session_or_as_a_reply(self):
        self.controller("s-one", "playing", by="agent")
        self.voice("s-one")
        self.assertEqual(self.now()["sentence"], "Reading a reply.")  # a session nobody has named
        self.named("s-one", "Voice companion engine")
        found = self.now()
        self.assertEqual(found["sounding"], {"session": "s-one", "title": "Voice companion engine", "paused": False,
                                             "by": "agent"})
        self.assertEqual(found["sentence"], "Reading Voice companion engine.")

    def test_a_line_of_another_session_is_named_by_the_session_it_speaks_for(self):
        self.named("s-one", "Alpha")
        self.named("s-two", "Beta")
        self.controller("s-one", "playing", by="agent", sender="s-two")  # a ping of Beta, said where the voice is
        self.voice("s-one")
        found = self.now()
        self.assertEqual((found["sounding"]["session"], found["sentence"]), ("s-one", "Reading Beta."))

    def test_a_record_from_before_the_fields_is_an_agents(self):
        self.controller("s-one", "playing")
        self.voice("s-one")
        self.assertEqual((self.now()["sounding"]["by"], self.now()["sentence"]), ("agent", "Reading a reply."))

    def test_replies_that_wait_are_counted_by_session_and_the_first_session_is_named(self):
        self.named("s-one", "Alpha")
        self.named("s-two", "Beta")
        self.controller("s-two", waiting=1)
        found = self.now()
        self.assertEqual(found["waiting"], [{"session": "s-two", "name": "Beta", "count": 1}])
        self.assertEqual(found["sentence"], "Beta has a reply waiting.")
        self.controller("s-one", waiting=3)
        self.controller("s-three", waiting=2)  # no name: its key
        found = self.now()
        self.assertEqual(found["waiting"], [{"session": "s-one", "name": "Alpha", "count": 3},
                                            {"session": "s-two", "name": "Beta", "count": 1},
                                            {"session": "s-three", "name": "s-three", "count": 2}])
        self.assertEqual(found["sentence"], "Alpha has 3 replies waiting.")
        self.write("owner.json", {"session": "s-two", "since": time.time()})  # the session with the voice goes first
        found = self.now()
        self.assertEqual([row["session"] for row in found["waiting"]], ["s-two", "s-one", "s-three"])
        self.assertEqual(found["sentence"], "Beta has a reply waiting.")

    def test_what_waits_is_counted_for_the_session_it_speaks_for_wherever_it_waits(self):
        self.named("s-one", "Alpha")
        self.named("s-two", "Beta")
        # Two readings wait where the voice is: a reply of that session, and a ping of Beta.
        self.controller("s-one", waiting=2, waiting_by={"s-one": 1, "s-two": 1})
        self.controller("s-two", waiting=1, waiting_by={"s-two": 1})  # and a reply of Beta in its own controller
        found = self.now()
        self.assertEqual(found["waiting"], [{"session": "s-one", "name": "Alpha", "count": 1},
                                            {"session": "s-two", "name": "Beta", "count": 2}])
        self.assertEqual(found["sentence"], "Alpha has a reply waiting.")
        self.controller("s-one", waiting=1, waiting_by={"s-two": 1})
        self.assertEqual(self.now()["sentence"], "Beta has 2 replies waiting.")
        # What is no count is left out, and a record that says nothing of sessions means its own.
        self.controller("s-one", waiting=1, waiting_by={"s-two": True, "s-three": "many", "s-four": 0})
        self.controller("s-two", waiting=3)
        self.assertEqual(self.now()["waiting"], [{"session": "s-two", "name": "Beta", "count": 3}])

    def test_a_reading_that_sounds_or_is_paused_comes_before_what_waits(self):
        self.named("s-one", "Alpha")
        self.controller("s-one", waiting=2)
        self.controller("vc-say", "playing", by="reader", label="Slack")
        self.voice("vc-say")
        found = self.now()
        self.assertEqual((found["sentence"], found["waiting"]),
                         ("Reading Slack.", [{"session": "s-one", "name": "Alpha", "count": 2}]))
        self.controller("vc-say", "paused", waiting=1, by="reader", label="Slack")
        os.unlink(os.path.join(self.home, "voice.lock"))
        self.write("current", "vc-say")
        self.assertEqual(self.now()["sentence"], "Paused: Slack.")

    def test_the_record_of_a_controller_that_is_gone_counts_for_nothing(self):
        self.controller("s-one", "playing", waiting=4, alive=False, by="agent")
        self.write("current", "s-one")
        self.write("voice.lock", {"session": "s-one", "pid": self.dead, "since": time.time()})
        self.assertEqual(self.now()["sentence"], "Ready.")

    def test_of_several_paused_readings_the_one_paused_last_is_meant(self):
        self.controller("vc-say", "paused", by="reader", label="Slack", paused_since=time.time() - 60)
        self.controller("s-one", "paused", by="agent", paused_since=time.time() - 5)
        self.named("s-one", "Alpha")
        self.assertEqual(self.now()["sentence"], "Paused: Alpha.")  # whichever session read last, or none
        self.write("current", "vc-say")
        self.assertEqual(self.now()["sentence"], "Paused: Alpha.")
        self.write("current", "s-three")  # another session spoke since, and its reading is over
        self.assertEqual(self.now()["sentence"], "Paused: Alpha.")  # the paused reading is still within reach
        self.write("keys-session", "vc-say")  # a pin is for when nothing is paused: the reading paused last comes first
        self.assertEqual(self.now()["sentence"], "Paused: Alpha.")
        self.controller("s-one", "stopped")  # that reading is over: the other paused one is meant
        self.assertEqual(self.now()["sentence"], "Paused: Slack.")

    def test_a_controller_from_before_says_only_when_it_wrote_its_record_last(self):
        self.controller("vc-say", "paused", by="reader", label="Slack", updated=time.time() - 60)
        self.controller("s-one", "paused", by="agent", updated=time.time() - 5)
        self.named("s-one", "Alpha")
        self.assertEqual(self.now()["sentence"], "Paused: Alpha.")

    def test_the_reading_that_sounds_is_meant_whatever_is_paused_or_pinned(self):
        self.controller("vc-say", "paused", by="reader", label="Slack")
        self.write("keys-session", "vc-say")
        self.controller("s-one", "playing", by="agent")
        self.named("s-one", "Alpha")
        self.voice("s-one")
        self.write("current", "s-one")
        self.assertEqual(self.now()["sentence"], "Reading Alpha.")

    def test_the_speed_is_the_settings(self):
        self.write("config.json", {"rate": 180, "speed": 1.5})
        found = self.now()
        self.assertEqual((found["speed"], found["rate"]), (1.5, 180))

    def test_a_title_is_shown_on_one_line_and_not_too_long(self):
        self.controller("vc-say", "playing", by="reader", label="  A\tlong\ntitle \x1b[31m" + "x" * 200)
        self.voice("vc-say")
        shown = self.now()["sounding"]["title"]
        self.assertTrue(shown.startswith("A long title [31m" + "x" * 10), shown)
        self.assertEqual(len(shown), sounding.TITLE_LENGTH)
        self.controller("vc-say", "playing", by="reader", label="Yahoo!")
        self.assertEqual(self.now()["sentence"], "Reading Yahoo!")  # a title that ends a sentence needs no full stop
        self.controller("vc-say", "playing", by="reader", label=7)
        self.assertEqual(self.now()["sentence"], "Reading a selection.")


class KeySessionTest(HomeCase):
    """Which session a key acts on (sounding.key_session): what the state names is what the keys steer."""

    def key_session(self):
        done = subprocess.run(support.python("from voice_companion import sounding", "print(sounding.key_session())"),
                              env=self.env, capture_output=True, encoding="utf-8", text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return None if done.stdout.strip() == "None" else done.stdout.strip()

    def test_the_session_that_sounds_then_a_paused_last_one_then_the_pin_then_the_last(self):
        self.assertIsNone(self.key_session())
        self.controller("s-one")
        self.write("current", "s-one")
        self.assertEqual(self.key_session(), "s-one")  # the last reading
        self.write("keys-session", "s-two")
        self.assertEqual(self.key_session(), "s-two")  # the pin is the default
        self.controller("s-one", "paused")
        self.assertEqual(self.key_session(), "s-one")  # a reading paused in the session that read last
        self.controller("vc-say", "playing")
        self.voice("vc-say")
        self.assertEqual(self.key_session(), "vc-say")  # what sounds, whichever session it is in
        self.controller("vc-say", "stopped")  # it has the voice for a moment more, and nothing sounds
        self.assertEqual(self.key_session(), "s-one")

    def test_a_controller_that_could_take_no_lock_is_followed_while_it_is_the_last(self):
        self.controller("s-one", "playing")
        self.write("current", "s-one")
        self.write("keys-session", "s-two")
        self.assertEqual(self.key_session(), "s-one")


class CommandTest(HomeCase):
    def test_vc_state_prints_the_sentence_and_with_json_the_object(self):
        self.named("s-one", "Alpha")
        self.controller("s-one", waiting=2)
        self.controller("vc-say", "playing", by="reader", label="Slack")
        self.voice("vc-say")
        plain = self.vc("state")
        self.assertEqual((plain.returncode, plain.stdout), (0, "Reading Slack.\n"))
        whole = self.vc("state", "--json")
        self.assertEqual(whole.returncode, 0, whole.stderr)
        self.assertEqual(json.loads(whole.stdout), {
            "voice": "on", "sounding": {"session": "vc-say", "title": "Slack", "paused": False, "by": "reader"},
            "waiting": [{"session": "s-one", "name": "Alpha", "count": 2}], "speed": 1, "rate": 204,
            "sentence": "Reading Slack."})
        self.assertEqual(len(whole.stdout.splitlines()), 1)  # one object on one line

    def test_it_says_nothing_aloud_and_starts_nothing(self):
        self.assertEqual(self.vc("state").stdout, "Ready.\n")
        self.assertEqual(os.listdir(os.path.join(self.home, "control")), [])
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "say.log")))
        self.write("disabled", "1")
        self.assertEqual(self.vc("state").stdout, "Voice off.\n")

    def test_vc_alone_shows_the_same_sentence(self):
        self.controller("vc-say", "paused", by="reader", label="Slack")
        self.write("current", "vc-say")
        self.assertIn("Paused: Slack.", self.vc().stdout.splitlines())

    def test_it_is_a_command_for_programs_and_not_in_the_help(self):
        self.assertNotIn("vc state", self.vc("help").stdout)
        refused = self.vc("state", "now")
        self.assertEqual((refused.returncode, refused.stdout.strip()),
                         (1, "`state` does not take `now`. Type `vc help` for the commands."))


class LiveTest(VoicesCase):
    """Real controllers write the records the state is read from."""

    def now(self):
        return json.loads(self.vc("state", "--json").stdout)

    def record(self, session):
        with open(os.path.join(self.home, "control", session + ".media.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def test_the_sentence_follows_a_reading_from_its_start_through_a_pause_to_its_end(self):
        self.assertEqual(self.vc("state").stdout, "Ready.\n")
        self.add("one", "r", "The app reads this. It goes on.", by="reader", label="Slack")
        self.wait_said("The app reads this.")
        self.assertEqual(self.now()["sounding"], {"session": "one", "title": "Slack", "paused": False, "by": "reader"})
        self.assertEqual(self.vc("state").stdout, "Reading Slack.\n")
        self.request("one", {"cmd": "pause"})
        self.assertEqual(self.vc("state").stdout, "Paused: Slack.\n")
        self.request("one", {"cmd": "resume"})
        self.assertEqual(self.vc("state").stdout, "Reading Slack.\n")
        self.quiet()
        self.assertEqual(self.vc("state").stdout, "Ready.\n")

    def test_what_waits_in_another_controller_is_counted_while_a_reading_sounds(self):
        self.python("from voice_companion import standing",
                    "standing.update('two', name='Alpha', state='done')",
                    "standing.update('s-beta', name='Beta', state='done')")
        self.add("one", "r", "The app reads this.", by="reader")
        self.wait_said("The app reads this.")
        self.add("two", "g", "Beta replied: done.", "ping", sender="s-beta")
        self.add("two", "f", "A reply of Alpha.")
        found = self.now()
        self.assertEqual(found["sentence"], "Reading a selection.")
        # Both wait in the controller of Alpha, where the voice of the agents is: the ping speaks for Beta.
        self.assertEqual(found["waiting"], [{"session": "two", "name": "Alpha", "count": 1},
                                            {"session": "s-beta", "name": "Beta", "count": 1}])
        self.assertEqual(self.record("two")["waiting"], 2)
        self.request("one", {"cmd": "interrupt"})
        # What waited is said by the rules of its controller: the reply of the session itself, then the ping.
        self.wait_said("The app reads this.", "A reply of Alpha.")
        found = self.now()
        self.assertEqual((found["sentence"], found["sounding"]["by"]), ("Reading Alpha.", "agent"))
        self.assertEqual(found["waiting"], [{"session": "s-beta", "name": "Beta", "count": 1}])

    def test_the_line_that_stands_for_several_pings_counts_for_each_session_it_stands_for(self):
        self.add("one", "r", "The app reads this.", by="reader")
        self.wait_said("The app reads this.")
        for number in range(5):  # three wait one by one, and the rest are folded into one line
            self.add("two", "g%d" % number, "Session %d replied." % number, "ping", sender="s-%d" % number)
        self.add("two", "g5", "Somebody replied.", "ping")  # a ping that names no session: the controller's own
        record = self.record("two")
        self.assertEqual(record["waiting"], 4)
        self.assertEqual(record["waiting_by"], {"s-0": 1, "s-1": 1, "s-2": 1, "s-3": 1, "s-4": 1, "two": 1})
        self.assertEqual(sum(row["count"] for row in self.now()["waiting"]), 6)

    def test_the_record_says_who_started_the_reading_and_nothing_of_its_text(self):
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as handle:
            json.dump({"now_playing_title": False}, handle)  # the one place a first sentence may be shown
        self.add("one", "r", "A sentence nobody may write down. Nor this one.", by="reader", label="Slack")
        self.wait_said("A sentence nobody may write down.")
        record = self.record("one")
        self.assertEqual((record["state"], record["by"], record["label"], record["sender"], record["title"]),
                         ("playing", "reader", "Slack", None, None))
        self.add("two", "g", "Beta replied: nor that.", "ping", sender="s-beta")
        looked = 0
        for folder, _dirs, names in os.walk(self.home):
            for name in names:
                if not os.path.isfile(os.path.join(folder, name)):
                    continue  # a socket
                try:
                    with open(os.path.join(folder, name), "rb") as handle:
                        try:
                            written = handle.read()
                        except PermissionError:
                            # Windows: the byte a holder locks (voice.lock's first) cannot be read by another
                            # handle; no text of a reading is ever in it, and the rest is read from byte 1 on.
                            handle.seek(1)
                            written = handle.read()
                except OSError:
                    continue  # a file that went meanwhile
                written = written.decode("utf-8", "replace")
                looked += 1
                for text in ("nobody may write", "Nor this", "nor that"):
                    self.assertNotIn(text, written, os.path.join(folder, name))
        self.assertGreaterEqual(looked, 5)  # the records of both controllers, the lock, the pointers
        self.request("one", {"cmd": "interrupt"})
        self.wait_said("A sentence nobody may write down.", "Beta replied: nor that.")
        record = self.record("two")
        self.assertEqual((record["by"], record["label"], record["sender"]), ("agent", None, "s-beta"))
        self.quiet()
        record = self.record("two")
        self.assertEqual((record["state"], record["by"], record["label"], record["sender"]), ("stopped", None, None, None))

    def test_a_batch_that_goes_on_with_a_reading_is_not_a_reply_that_waits(self):
        self.add("one", "b1", "Batch one.", by="reader", reads_on=True)
        self.wait_said("Batch one.")
        self.add("one", "b2", "Batch two.", by="reader", reads_on=True, continues="b1")
        self.assertEqual((self.status("one")["queue"], self.record("one")["waiting"]), (1, 0))
        self.add("one", "f", "A reply that waits.")
        self.assertEqual(self.record("one")["waiting"], 1)
        self.assertEqual(self.now()["waiting"], [{"session": "one", "name": "one", "count": 1}])

    def test_play_and_stop_typed_as_commands_act_on_the_reading_the_state_names(self):
        self.python("from voice_companion import ownership", "ownership.is_owner('one', '/work/alpha')")
        self.add("two", "r", "The app reads this. It goes on.", by="reader", label="Slack")  # not the session with the voice
        self.wait_said("The app reads this.")
        self.assertEqual(self.vc("pause").stdout.strip(), "Paused.")
        self.assertEqual(self.vc("state").stdout, "Paused: Slack.\n")
        self.assertEqual(self.vc("play").stdout.strip(), "Playing.")
        self.wait_said("The app reads this.", "The app reads this.")
        self.vc("pause")
        self.assertEqual(self.vc("stop").stdout.strip(), "Stopped. What comes next will play.")
        self.assertEqual(self.statuses("two"), {})  # stopped, and gone from the list: a reader's reading is one-time
        self.assertEqual(self.vc("state").stdout, "Ready.\n")


if __name__ == "__main__":
    unittest.main()
