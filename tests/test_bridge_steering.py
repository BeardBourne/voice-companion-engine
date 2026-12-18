#!/usr/bin/env python3
"""`vc bridge` steered: what the front end asks, the title, the state it is told, the focus, a stop,
and the session that has the voice.
"""
import json
import os
import queue
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bridge_support import (  # noqa: E402
    BridgeCase, CLI, FINISHED, HELLO, SESSION, TEXTS,
    append, read, sentence, spoke, stopped,
)
import support  # noqa: E402
from voice_companion import bridge  # noqa: E402
from voice_companion import protocol  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the `vc` command.
REACHES = ["voice_companion/cli.py"]


class SteeringTest(BridgeCase):
    """The controls of a front end of its own: pause, back, forward and speed, sent through the bridge."""

    SLEEP = "30"  # a sentence lasts until something moves the voice

    def rates(self):
        """The speed of every sentence the stand-in was given, in order."""
        try:
            lines = support.read(os.path.join(self.dir, "say.log")).splitlines()
        except OSError:
            return []
        return [int(lines[n + 1]) for n, line in enumerate(lines[:-1]) if line == "-r" and lines[n + 1].isdigit()]

    def test_the_hello_lists_what_the_bridge_takes(self):
        self.assertEqual(bridge.COMMANDS, ("hello", "read", "append", "pause", "resume", "toggle", "back",
                                           "forward", "rate", "pass", "key", "cue", "state", "stop", "quit"))
        self.assertEqual(bridge.CUES, ("nothing", "end"))  # the sounds a front end may ask for, listed in the hello
        self.assertEqual(bridge.LABELS, ("table", "code", "diagram", "formula"))  # the blocks it names, listed too
        # the number of the hello: 7 with one voice at a time, 8 with `cue end`, 9 with a label that carries its id,
        # 10 with a Play that no front end is asked about and the paragraph mark, 11 with the voice list of the menus
        # (the user's voices only, the other sessions' voice per language, the engines' sample pages), 12 with a
        # reader's reading that leaves the list when it ends (its fate is in `ended` of the history's answer)
        self.assertEqual(protocol.CONTROL, 12)

    def test_pause_resume_and_toggle_steer_the_voice_and_come_back_as_events(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        front.send({"cmd": "pause"})
        front.expect({"event": "paused"})
        front.send({"cmd": "resume"})
        front.expect({"event": "resumed"})
        front.send({"cmd": "toggle"})
        front.expect({"event": "paused"})
        front.send({"cmd": "toggle"})
        front.expect({"event": "resumed"})
        front.quiet(0.6)

    def test_back_and_forward_move_a_sentence_as_the_keys_do(self):
        front = self.start()
        front.send(read(1, 0, 1, 2))
        front.expect(spoke(0))
        front.send({"cmd": "forward"})
        front.expect(spoke(1))
        front.send({"cmd": "forward"})
        front.expect(spoke(2))
        front.send({"cmd": "back"})  # just after its start: the one before
        front.expect(spoke(1))
        front.quiet(0.5)

    def test_back_at_the_first_sentence_says_it_again_and_never_goes_into_the_reply_before_it(self):
        self.first_reading_of_another_front_end(SESSION, "reply", "A reply that came first.")
        front = self.start()
        front.send(read(1, 0, 1))  # takes the voice from the reply, which stays in the list before it
        front.expect(spoke(0))
        self.wait_spoken(TEXTS[0])
        self.assertEqual(list(self.statuses())[:1], ["reply"])
        front.send({"cmd": "back"})  # just after its start: the key would go into the reply
        self.assertTrue(support.wait_until(lambda: self.spoken().count(TEXTS[0]) == 2, 5), self.spoken())
        front.quiet(0.8)  # the reading goes on: no end, and the same sentence is not told twice
        self.assertEqual(self.spoken().count("A reply that came first."), 1)

    def test_forward_at_the_last_sentence_handed_over_goes_nowhere_and_then_into_what_is_appended(self):
        front = self.start()
        front.send(read(1, 0))
        front.expect(spoke(0))
        front.send({"cmd": "forward"})
        front.quiet(0.8)  # still reading: no end, and no other sentence
        front.send(append(2, 1))
        front.send({"cmd": "forward"})
        front.expect(spoke(1))

    def test_a_new_speed_is_taken_at_once_and_by_what_is_appended(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        self.wait_spoken(TEXTS[0])
        front.send({"cmd": "rate", "rate": 300})
        front.expect({"event": "rate", "rate": 300})
        self.assertTrue(support.wait_until(lambda: self.rates() == [204, 300], 5), self.rates())  # the sentence again
        front.send(append(2, 2))
        front.send({"cmd": "forward"})
        front.expect(spoke(1))
        self.wait_spoken(TEXTS[1])  # before the next step, which would cut it before the stand-in writes it
        front.send({"cmd": "forward"})
        front.expect(spoke(2))
        self.assertTrue(support.wait_until(lambda: self.rates() == [204, 300, 300, 300], 5),
                        support.read(os.path.join(self.dir, "say.log")))

    def test_the_speed_of_the_setting_is_the_normal_speed_times_the_multiple(self):
        # `vc speed 1.5x`: the hello keeps `rate`, the normal speed, and gains `speed`, the multiple. A read that names
        # no speed, and a `rate` of null, are said at the two together; a speed of its own is kept as it was given.
        support.write_config(self.dir, rate=200, speed=1.5)
        front = self.start()
        front.send({"cmd": "hello", "client": "reader-mac", "version": "0.1"})
        front.expect(dict(HELLO, rate=200, speed=1.5))
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        self.assertTrue(support.wait_until(lambda: self.rates() == [300], 5), self.rates())
        front.send({"cmd": "rate", "rate": 250})
        front.expect({"event": "rate", "rate": 250})
        front.send({"cmd": "rate", "rate": None})
        front.expect({"event": "rate", "rate": 300})
        # Held to the range, however the two come together.
        support.write_config(self.dir, rate=300, speed=2)
        front.send(read(2, 0, 1))
        front.expect({"event": "stopped", "reason": "replaced"}, spoke(0))
        self.assertTrue(support.wait_until(lambda: self.rates()[-1:] == [400], 5), self.rates())

    def test_a_read_may_carry_a_speed_of_its_own_held_to_the_range(self):
        front = self.start()
        front.send(read(1, 0, rate=1000))
        front.expect(spoke(0))
        self.assertTrue(support.wait_until(lambda: self.rates() == [400], 5), self.rates())
        front.send({"cmd": "rate", "rate": 10})
        front.expect({"event": "rate", "rate": 90})
        front.send({"cmd": "rate", "rate": None})  # back to the speed of the setting
        front.expect({"event": "rate", "rate": 204})

    def test_steering_with_nothing_being_read_is_an_error_and_a_bad_speed_is_refused(self):
        front = self.start()
        for name in ("pause", "resume", "toggle", "back", "forward", "rate"):
            front.send({"cmd": name, "rate": 250})
            event = front.get()
            self.assertEqual((event["event"], event.get("cmd")), ("error", name))
        front.send(read(1, 0, rate="fast"))
        event = front.get()
        self.assertEqual((event["event"], event.get("cmd")), ("error", "read"))
        front.quiet(0.5)  # nothing was started
        self.assertFalse(os.path.exists(os.path.join(self.dir, "say.log")))
        front.send(read(2, 0))
        front.expect(spoke(0))
        front.send({"cmd": "rate", "rate": True})
        event = front.get()
        self.assertEqual((event["event"], event.get("cmd")), ("error", "rate"))


class TitleTest(BridgeCase):
    """A `read` may say what is being read, in the front end's words: it is kept with the reading for the state."""

    SLEEP = "30"

    def record(self, session=SESSION):
        with open(os.path.join(self.home, "control", session + ".media.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def test_the_title_is_kept_with_the_reading_and_with_what_is_appended_to_it(self):
        front = self.start()
        front.send(read(1, 0, title="  Slack \n"))
        front.expect(spoke(0))
        self.assertEqual((self.record()["by"], self.record()["label"]), ("reader", "Slack"))
        front.send(append(2, 1))
        front.send({"cmd": "forward"})
        front.expect(spoke(1))
        self.assertEqual((self.record()["by"], self.record()["label"]), ("reader", "Slack"))
        front.send(read(3, 2))  # the next reading comes without one
        front.expect(stopped("replaced"), spoke(2))
        self.assertEqual((self.record()["by"], self.record()["label"]), ("reader", None))

    def test_a_title_that_is_no_text_is_refused_and_the_reading_going_on_is_left_alone(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        front.send(read(2, 2, title=7))
        error = front.get()
        self.assertEqual((error["event"], error["cmd"], error["batch"]), ("error", "read", 2))
        self.assertIn("title", error["message"])
        front.quiet(0.6)
        self.assertEqual(self.control({"cmd": "status"})["where"]["source"], 10)  # still in its first sentence


class StateTest(BridgeCase):
    """`state`: what the voice is doing now, as one object; and from then on every change of it."""

    SLEEP = "30"

    def states_until(self, front, sentence, timeout=10.0):
        """Read events until a `state` with this sentence comes. Return the sentences of the `state` events on the way."""
        seen, deadline = [], time.time() + timeout
        while time.time() < deadline:
            event = front.get(timeout=max(0.1, deadline - time.time()))
            if event is None:
                break
            if event.get("event") == "state":
                seen.append(event["sentence"])
                if event["sentence"] == sentence:
                    return seen
        self.fail("no state %r; seen: %s" % (sentence, front.seen))

    def test_it_is_answered_at_once_with_the_object_that_vc_state_prints_and_starts_nothing(self):
        front = self.start()
        front.send({"cmd": "state"})
        event = front.get()
        self.assertEqual(event, {"event": "state", "voice": "on", "sounding": None, "waiting": [], "speed": 1,
                                 "rate": 204, "sentence": "Ready."})
        printed = subprocess.run([sys.executable, CLI, "state", "--json"], env=self.env, capture_output=True,
                                 text=True, timeout=30)
        self.assertEqual(dict(json.loads(printed.stdout), event="state"), event)
        front.quiet(2.2)  # nothing changes, so nothing more is told
        control = os.path.join(self.home, "control")
        self.assertEqual(os.listdir(control) if os.path.isdir(control) else [], [])

    def test_a_front_end_that_asked_is_told_whenever_the_sentence_changes(self):
        front = self.start()
        front.send({"cmd": "state"})
        self.assertEqual(front.get()["sentence"], "Ready.")
        front.send(read(1, 0, 1, title="Slack", session="vc-say"))
        self.assertEqual(self.states_until(front, "Reading Slack."), ["Reading Slack."])
        front.send({"cmd": "pause"})
        self.assertEqual(self.states_until(front, "Paused: Slack."), ["Paused: Slack."])
        front.send({"cmd": "stop"})
        self.assertEqual(self.states_until(front, "Ready."), ["Ready."])
        self.assertEqual([event for event in front.seen if event["event"] == "state"][1]["sounding"],
                         {"session": "vc-say", "title": "Slack", "paused": False, "by": "reader"})

    def test_it_is_told_of_a_change_that_leaves_the_sentence_as_it_is(self):
        front = self.start()
        front.send({"cmd": "state"})
        self.assertEqual(front.get()["sentence"], "Ready.")
        front.send(read(1, 0, 1, title="Slack", session="vc-say"))
        self.states_until(front, "Reading Slack.")
        # A reply comes for another session and waits behind the reading: the sentence still names what sounds.
        done = subprocess.run(support.python(
            "from voice_companion import client",
            "client.enqueue('s-one', 'A reply that waits.', 'w1', %r, 204)" % support.VOICE),
            env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        deadline = time.time() + 10
        while time.time() < deadline:
            event = front.get(timeout=max(0.1, deadline - time.time()))
            if event is not None and event.get("event") == "state":
                break
        else:
            self.fail("no state after a reply came to wait; seen: %s" % front.seen)
        self.assertEqual(event["sentence"], "Reading Slack.")
        self.assertEqual([(row["session"], row["count"]) for row in event["waiting"]], [("s-one", 1)])

    def test_it_is_told_of_what_other_front_ends_read_too(self):
        done = subprocess.run(support.python("from voice_companion import standing",
                                             "standing.update('s-one', name='Alpha', state='working')"),
                              env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        front = self.start()
        front.send({"cmd": "state"})
        self.assertEqual(front.get()["sentence"], "Ready.")
        self.first_reading_of_another_front_end("s-one", "r1", "A reply of an agent. It goes on.", owner=True,
                                                first="A reply of an agent.")
        self.assertEqual(self.states_until(front, "Reading Alpha."), ["Reading Alpha."])
        self.assertEqual(front.seen[-1]["sounding"], {"session": "s-one", "title": "Alpha", "paused": False,
                                                      "by": "agent"})
        self.control({"cmd": "interrupt"}, "s-one")
        self.assertEqual(self.states_until(front, "Ready."), ["Ready."])
        self.assertEqual([event["event"] for event in front.seen], ["state"] * 3)  # and nothing else: not its reading

    def test_a_front_end_that_never_asks_is_never_told(self):
        front = self.start()
        front.send({"cmd": "hello", "client": "an-older-one", "version": "0.1"})
        front.expect(HELLO)
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        front.send({"cmd": "stop"})
        front.expect(stopped("stop"))
        front.quiet(2.5)

    def test_changes_are_told_at_most_about_once_a_second(self):
        front = self.start()
        front.send({"cmd": "state"})
        front.get()
        front.send(read(1, 0, 1, session="vc-say"))
        self.states_until(front, "Reading a selection.")
        # A change is told at the next look: pause, and wait for the state that says so. (Pressing five times a
        # second from here could leave the state at every look the same as the one told last, an even number of
        # presses later: the bridge tells only what differs, so nothing would be told in the whole window.)
        front.send({"cmd": "toggle"})
        self.assertEqual(self.states_until(front, "Paused: a selection."), ["Paused: a selection."])
        told, ended = [time.time()], time.time() + 4.0
        pressed = 0
        while time.time() < ended:
            if pressed < 12 and time.time() >= told[0] + 0.2 * pressed:
                front.send({"cmd": "toggle"})  # the listener pauses and plays five times a second
                pressed += 1
            try:
                event = front.events.get(timeout=0.05)
            except queue.Empty:
                continue
            if event is not None and event.get("event") == "state":
                told.append(time.time())
        self.assertGreaterEqual(len(told), 2, "no change was told")
        # Counted, not timed: the bridge looks at most once a second by its own clock, so of twelve changes at
        # most four can be told in these four seconds (five allows for one at the edge). The time between two
        # tellings as this process received them proved nothing on a busy machine, where one came late and the
        # next on time (a gap under 0.8 s, found 2026-12-17 beside another run).
        after = [round(at - told[0], 2) for at in told[1:]]
        self.assertLessEqual(len(after), 5, "twelve changes in 2.4 s were told more often than once a second: %s" % after)


class FocusTest(BridgeCase):
    """A front end that names its own session reads there, and the takeover is not announced."""

    SLEEP = "0.1"

    def test_a_read_goes_to_the_front_ends_own_session_and_nothing_announces_it(self):
        self.first_reading_of_another_front_end("other", "first", "A first reply.")
        front = self.start()
        front.send({"cmd": "hello", "client": "test"})
        front.get()
        command = read(1, 0, 1)
        command["session"] = "vc-say"
        front.send(command)
        front.expect(spoke(0))
        self.assertEqual(self.control({"cmd": "status"}, "vc-say")["current"]["id"][:7], "bridge-")  # where it reads
        front.expect(spoke(1), FINISHED)
        self.assertFalse([t for t in self.spoken() if "VC focused" in t or "フォーカス" in t],
                         "the takeover was announced: %s" % self.spoken())
        history = support.request(self.dir, "vc-say", {"cmd": "history"})
        self.assertEqual(history["history"], [])  # it played, and left the list: a reader's reading is one-time


class StopTest(BridgeCase):
    SLEEP = "30"

    def test_stop_ends_its_own_reading_at_once_and_leaves_the_readings_of_others_alone(self):
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        self.other_reading("reply", "A reply that waits.")
        front.send({"cmd": "stop"})
        front.expect(stopped("stop"), timeout=2.0)
        self.wait_spoken("A reply that waits.")  # it goes on at once
        self.assertEqual(self.control({"cmd": "status"})["current"]["id"], "reply")
        self.assertNotIn(TEXTS[1], self.spoken())
        self.assertEqual(sorted(self.statuses().values()), ["playing"])  # the reader's reading left the list
        # A second stop has nothing to end, and so says nothing: every read has one end.
        front.send({"cmd": "stop"})
        front.quiet(0.6)
        self.assertEqual(front.ends(), 1)

    def test_nothing_is_told_after_the_end_even_when_the_voice_had_moved_just_before_it(self):
        front = self.start()
        front.send(read(1, 0, 1, 2))
        front.expect(spoke(0))
        now = time.time()
        self.control({"cmd": "next", "at": now})  # two sentences the voice started and the bridge may not have looked at
        self.control({"cmd": "next", "at": now + 1})
        front.send({"cmd": "stop"})
        told = []
        while not told or told[-1].get("event") != "stopped":
            told.append(front.get())
        self.assertEqual(told[-1], stopped("stop"))
        self.assertTrue(all(event["event"] == "sentence" for event in told[:-1]), told)  # at most those two, before it
        front.quiet(0.8)

    def test_stop_ends_what_was_appended_and_still_waits_too(self):
        front = self.start()
        front.send(read(1, 0))
        front.expect(spoke(0))
        front.send(append(2, 1))
        self.other_reading("reply", "A reply that waits.")
        self.assertTrue(support.wait_until(lambda: self.control({"cmd": "status"})["queue"] == 2, 3))
        front.send({"cmd": "stop"})
        front.expect(stopped("stop"), timeout=2.0)
        self.wait_spoken("A reply that waits.")
        self.assertNotIn(TEXTS[1], self.spoken())  # the batch that was appended did not start, and never will
        self.assertEqual(sorted(self.statuses().values()), ["playing"])  # the reader's readings left the list

    def test_a_read_takes_the_voice_from_another_front_end_as_vc_say_now_does(self):
        self.first_reading_of_another_front_end(SESSION, "busy", "Somebody else is speaking.")
        front = self.start()
        front.send(read(1, 0))
        front.expect(spoke(0))
        self.assertEqual(self.statuses()["busy"], "interrupted")


class OwnerTest(BridgeCase):
    """A session that has the voice, such as a coding agent's, is not where the bridge reads: a reader's
    reading plays in its own session, and the reply of the agent's session waits in its own."""

    # A reply with "interminably" in it lasts until it is cut off; any other text takes VC_SAY_SLEEP seconds.
    STUB = ("#!/bin/sh\nprintf '%s\\n' \"$@\" >> \"$VC_SAY_LOG\"\ntext=$(cat)\nprintf '%s\\n' \"$text\" >> \"$VC_SAY_LOG\"\n"
            "case \"$text\" in *interminably*) sleep 30 ;; *) sleep \"${VC_SAY_SLEEP:-0.1}\" ;; esac\n")

    def setUp(self):
        super().setUp()
        support.write_executable(os.path.join(self.dir, "say-stub"), self.STUB)

    def test_the_bridge_reads_in_its_own_session_and_a_reply_of_the_agent_s_waits_its_turn(self):
        self.first_reading_of_another_front_end("s-one", "r1", "A reply that is being read interminably.", owner=True)
        front = self.start()
        front.send(read(1, 0, 1))
        front.expect(spoke(0))
        # The bridge reads in a controller of its own, taking the voice as `vc say --now` does.
        self.assertTrue(os.path.exists(os.path.join(self.home, "control", SESSION + ".pid")))
        self.assertIsNone(self.control({"cmd": "status"}, "s-one")["where"])
        self.assertEqual(self.statuses("s-one")["r1"], "interrupted")
        # The agent's next reply waits for the voice in the controller of its own session. The rest of the
        # text the bridge hands over goes on in the bridge's session first, and the reply is said after it.
        self.other_reading("r2", "The next reply of the agent.", session="s-one")
        front.send(append(2, 2))
        front.expect(spoke(1), spoke(2), FINISHED)
        self.wait_spoken("The next reply of the agent.")
        self.assertEqual(self.spoken()[-4:], [TEXTS[0], TEXTS[1], TEXTS[2], "The next reply of the agent."])
        front.quiet(0.8)

    def test_the_bridge_ends_the_reading_that_sounds_and_starts_no_controller_of_the_session_that_took_the_voice(self):
        # While nobody had the voice, `vc say` read in a controller of its own. A session that starts takes a free
        # voice without stopping anything. The bridge's own `read` ends what sounds, wherever it sounds, and
        # reads in its own session: it starts no controller of the session that has the voice.
        self.first_reading_of_another_front_end(SESSION, "v1", "An article that is read interminably.")
        done = subprocess.run(support.python("from voice_companion import ownership",
                                             "ownership.is_owner('s-one', '/work/alpha')"),
                              env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        front = self.start()
        front.send(read(1, 0))
        front.expect(spoke(0), FINISHED)
        self.assertEqual(self.spoken(), ["An article that is read interminably.", TEXTS[0]])
        self.assertFalse(os.path.exists(os.path.join(self.home, "control", "s-one.pid")))
        self.assertTrue(os.path.exists(os.path.join(self.home, "control", SESSION + ".pid")))


if __name__ == "__main__":
    unittest.main()

if sys.platform == "win32":  # skipped on Windows, for the reason given
    import unittest as _win_unittest
    _win_skip = _win_unittest.skip("needs a POSIX shell (the voice stand-ins are /bin/sh scripts) and POSIX signals")
    for _win_name, _win_value in list(globals().items()):
        if (isinstance(_win_value, type) and issubclass(_win_value, _win_unittest.TestCase)
                and _win_value is not _win_unittest.TestCase):
            globals()[_win_name] = _win_skip(_win_value)
