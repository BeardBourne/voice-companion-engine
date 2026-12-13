#!/usr/bin/env python3
"""Kinds and priorities: what each kind of reading cuts, drops and waits for, and how a cut sounds.

The rules:
  final > update > step. A prompt line is said at once and in full: it cuts an update or a
  step, never a final reply, which it follows. A final reply and an update drop the updates
  and steps that wait. A final reply cuts an update or a step that plays; an update cuts only
  a step, and waits for the update that plays. A step is said at once or never, the newest
  wins, and the same words twice in a row are said once. A ping waits for the pause between
  two readings, never cuts one, goes after the final replies that wait and before the updates,
  and past three the pings that wait merge. A final reply cuts a ping that plays.
  Every cut is gentle: the sentence being said finishes, a short pause, then the new reading.

The controller runs with a stand-in for `say`, one process a sentence, that holds every
sentence until the test lets the voice go on: what is cut and what follows never depends on how
fast the test is. A voice spoken through one stream is tested in StreamCutTest with a stand-in
stream that holds its sentences the same way.
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_playback import ControllerCase, read, wait_for, wait_until, write_executable  # noqa: E402
from voice_companion import controller as vc_controller  # noqa: E402
from voice_companion import speak  # noqa: E402


# The silence between a reading that was cut and the reading that cut it. The plan asks for a short
# pause; 300 ms is the length docs/architecture.md gives, written out so that a change of it is seen.
CUT = "[[slnc 300]] "

# A stand-in for `say` that writes down what it was given, as the one of test_playback does, and
# then holds the sentence until the file "open" is next to its log (PriorityCase.quiet). It gives up
# holding after half a minute, so that nothing is left behind.
GATED_SAY = """#!/bin/sh
echo "$$" >> "$VC_SAY_PID_LOG"
printf '%s\\n' "$@" >> "$VC_SAY_LOG"
text=$(cat)
printf '%s\\n' "$text" >> "$VC_SAY_LOG"
gate="$(dirname "$VC_SAY_LOG")/open"
held=0
while [ ! -e "$gate" ] && [ "$held" -lt 600 ]; do
    sleep 0.05
    held=$((held + 1))
done
"""


class PriorityCase(ControllerCase):
    """Every sentence is held until the test lets the voice go on, so that what is cut and what follows can be watched."""

    SAY_STUB = GATED_SAY

    def add(self, reading_id, text, kind="final"):
        return self.request({"cmd": "enqueue", "text": text, "reading_id": reading_id,
                             "voice": "Test Voice", "rate": 200, "kind": kind})

    def said(self):
        """The texts the voice was handed, in order: the last line of what each process was given."""
        lines = read(self.say_log).split("\n")
        return [line for number, line in enumerate(lines) if line and number >= 4 and lines[number - 4] == "-v"]

    def rate_of(self, text):
        """The rate a text was said at."""
        lines = read(self.say_log).split("\n")
        return lines[lines.index(text) - 1]

    def quiet(self):
        """Let the voice go on until nothing plays or waits; then every sentence that starts is held again."""
        gate = os.path.join(self.dir, "open")
        with open(gate, "w", encoding="utf-8"):
            pass
        try:
            self.assertTrue(wait_until(self.idle, timeout=20))
        finally:
            os.unlink(gate)

    def idle(self):
        status = self.request({"cmd": "status"})
        return not status["playing"] and not status["queue"]


class CutTest(PriorityCase):
    def test_a_final_reply_cuts_an_update_after_its_sentence_and_a_short_pause(self):
        self.add("u", "Update one. Update two. Update three.", "update")
        wait_for(self.say_log, "Update one.")
        self.assertTrue(self.add("f", "The final reply.")["added"])
        self.quiet()
        self.assertEqual(self.said(), ["Update one.", CUT + "The final reply."])
        self.assertEqual(self.statuses(), {"f": "played"})  # an update plays live only

    def test_an_update_waits_for_the_update_that_plays_and_drops_the_one_that_waits(self):
        self.add("u1", "First one. First two.", "update")
        wait_for(self.say_log, "First one.")
        self.add("u2", "Second update.", "update")
        self.add("u3", "Third update.", "update")
        self.quiet()
        self.assertEqual(self.said(), ["First one.", "First two.", "Third update."])
        self.assertEqual(self.statuses(), {})

    def test_a_final_reply_drops_the_updates_that_wait(self):
        self.add("f1", "A final reply.")
        wait_for(self.say_log, "A final reply.")
        self.add("u", "An update.", "update")
        self.add("f2", "The next final reply.")
        self.quiet()
        self.assertEqual(self.said(), ["A final reply.", "The next final reply."])
        self.assertEqual(self.statuses(), {"f1": "played", "f2": "played"})

    def test_a_final_reply_is_never_cut(self):
        self.add("f1", "Final one. Final two.")
        wait_for(self.say_log, "Final one.")
        for reading_id, kind in (("u", "update"), ("f2", "final"), ("p", "prompt"), ("g", "ping")):
            self.add(reading_id, "Then the %s." % kind, kind)
        self.quiet()
        # It is said through; then what waits, by rank: the prompt line, the final reply, the ping.
        # The update was dropped by the final reply that came after it.
        self.assertEqual(self.said(), ["Final one.", "Final two.", "Then the prompt.", "Then the final.",
                                       "Then the ping."])
        self.assertEqual(self.statuses(), {"f1": "played", "f2": "played"})  # a prompt line plays live only

    def test_a_ping_goes_before_an_update_that_waits(self):
        # A long turn sends update after update: behind them, a ping would wait for its end.
        self.add("f", "A final reply.")
        wait_for(self.say_log, "A final reply.")
        self.add("u", "An update.", "update")
        self.add("g", "Engine replied: done.", "ping")
        self.quiet()
        self.assertEqual(self.said(), ["A final reply.", "Engine replied: done.", "An update."])

    def test_a_reading_that_ends_on_the_sentence_it_was_cut_after_is_played_and_needs_no_pause(self):
        self.add("u", "Only one sentence.", "update")
        wait_for(self.say_log, "Only one sentence.")
        self.add("f", "The final reply.")
        self.quiet()
        self.assertEqual(self.said(), ["Only one sentence.", "The final reply."])
        self.assertEqual(self.statuses(), {"f": "played"})

    def test_an_update_is_never_in_the_list_so_no_key_comes_back_to_it(self):
        # The plan, "Keys": the list holds final replies; updates and steps play live and never come
        # back under Previous or Next. Listed, the update the final reply dropped was said after it.
        self.add("u1", "Update one. Update two.", "update")
        wait_for(self.say_log, "Update one.")
        self.add("u2", "Second update.", "update")
        self.add("f", "The final reply.")  # it drops the update that waits and cuts the one that plays
        self.quiet()
        self.assertEqual([entry["id"] for entry in self.request({"cmd": "history"})["history"]], ["f"])
        self.assertTrue(self.request({"cmd": "back"})["ok"])  # the reading before the last one heard
        self.quiet()
        self.assertEqual(self.said(), ["Update one.", CUT + "The final reply.", "The final reply."])
        self.assertTrue(self.add("u1", "Update one, sent again.", "update")["duplicate"])  # its id is remembered

    def test_a_reading_sent_again_with_the_same_id_is_not_read_twice(self):
        # A front end that sends again after a timeout or a reconnect: a final reply is known by the
        # history, a prompt line and an update by the ids kept of what plays live only.
        sent = (("f", "final"), ("p", "prompt"), ("u", "update"))
        for reading_id, kind in sent:
            self.assertTrue(self.add(reading_id, "Once: %s." % kind, kind)["added"])
        self.quiet()
        for reading_id, kind in sent:
            answer = self.add(reading_id, "Once: %s." % kind, kind)
            self.assertEqual((answer["ok"], answer["added"], answer.get("duplicate")), (True, False, True), kind)
        self.quiet()
        self.assertEqual(sorted(self.said()), ["Once: final.", "Once: prompt.", "Once: update."])

    def test_a_kind_that_is_not_one_of_ours_is_refused(self):
        answer = self.add("m", "An old update.", "mid")
        self.assertEqual((answer["ok"], answer["added"], answer["error"]), (False, False, "unknown kind: mid"))
        self.assertEqual(self.request({"cmd": "status"})["history"], 0)


class SpeedPerLanguageTest(PriorityCase):
    def test_a_reading_said_at_the_setting_takes_its_languages_speed(self):
        # `vc config rate.es 140`: Spanish is said at 140 while the setting is 204. A reading a
        # front end gives a speed of its own keeps it.
        with open(os.path.join(self.home_dir, "config.json"), "w", encoding="utf-8") as handle:
            json.dump({"rate": 204, "rates": {"es": 120}}, handle)
        self.request({"cmd": "enqueue", "text": "Hola.", "reading_id": "es-1", "voice": "Test Voice",
                      "rate": 204, "kind": "final", "language": "es"})
        self.request({"cmd": "enqueue", "text": "Hola otra vez.", "reading_id": "es-2", "voice": "Test Voice",
                      "rate": 150, "kind": "final", "language": "es"})
        self.quiet()
        self.assertEqual(self.rate_of("Hola."), "120")
        self.assertEqual(self.rate_of("Hola otra vez."), "150")

    def test_a_reading_at_the_speed_of_the_setting_takes_its_languages_speed_times_the_multiple(self):
        # `vc speed 1.5x` with `rate.es` 120: the setting's speed is 204 times 1.5, and Spanish is said at 120
        # times 1.5. A speed a front end gave of its own, even the normal speed itself, is kept.
        with open(os.path.join(self.home_dir, "config.json"), "w", encoding="utf-8") as handle:
            json.dump({"rate": 204, "speed": 1.5, "rates": {"es": 120}}, handle)
        for reading_id, text, rate, language in (("m-1", "Hola otra.", 306, "es"), ("m-2", "Hola propia.", 204, "es"),
                                                 ("m-3", "Hello again.", 306, "en")):
            self.request({"cmd": "enqueue", "text": text, "reading_id": reading_id, "voice": "Test Voice",
                          "rate": rate, "kind": "final", "language": language})
        self.quiet()
        self.assertEqual(self.rate_of("Hola otra."), "180")
        self.assertEqual(self.rate_of("Hola propia."), "204")
        self.assertEqual(self.rate_of("Hello again."), "306")


class PromptTest(PriorityCase):
    def test_a_prompt_line_cuts_an_update(self):
        self.add("u", "Update one. Update two.", "update")
        wait_for(self.say_log, "Update one.")
        self.add("p", "Approval needed: push it.", "prompt")
        self.quiet()
        self.assertEqual(self.said(), ["Update one.", CUT + "Approval needed: push it."])
        self.assertEqual(self.statuses(), {})  # a prompt line plays live only

    def test_a_prompt_line_follows_a_final_reply_and_goes_before_what_else_waits(self):
        self.add("f1", "Final one. Final two.")
        wait_for(self.say_log, "Final one.")
        self.add("f2", "The next final reply.")
        self.add("p", "Approval needed: push it.", "prompt")
        self.quiet()
        self.assertEqual(self.said(), ["Final one.", "Final two.", "Approval needed: push it.", "The next final reply."])

    def test_a_prompt_line_is_said_in_full_whatever_comes(self):
        self.add("p", "Question: which one? The first or the second?", "prompt")
        wait_for(self.say_log, "Question: which one?")
        self.add("f", "A final reply.")
        self.add("u", "An update.", "update")
        self.quiet()
        self.assertEqual(self.said()[:2], ["Question: which one?", "The first or the second?"])
        self.assertEqual(self.statuses(), {"f": "played"})  # the prompt line was said in full, and is not listed

    def test_a_prompt_line_is_not_in_the_list_and_no_key_comes_back_to_it(self):
        # The list holds final replies: a prompt line plays live only, as an update does, so the keys
        # stay with the reply that was heard before it.
        self.add("f", "A final reply.")
        self.quiet()
        self.add("p", "Approval needed: push it.", "prompt")
        self.quiet()
        self.assertEqual([entry["id"] for entry in self.request({"cmd": "history"})["history"]], ["f"])
        self.assertTrue(self.request({"cmd": "previous"})["ok"])
        self.quiet()
        self.assertEqual(self.said(), ["A final reply.", "Approval needed: push it.", "A final reply."])
        self.assertTrue(self.add("p", "Approval needed: push it, sent again.", "prompt")["duplicate"])  # its id is kept


class FollowTest(PriorityCase):
    """A final reply that names the reading it `follows` is heard with it: right after it, with nothing between them.

    The plugin's Brief mode says the line of a question's choices after the agent's spoken version, as a reading of
    its own: a prompt line or a ping that came while the spoken version played was said between the two, and the
    choices sounded like the answers to the other session's question.
    """

    LINE = "Choices: yes read them, or not now."

    def follow(self, reading_id, follows, text=LINE):
        return self.request({"cmd": "enqueue", "text": text, "reading_id": reading_id, "voice": "Test Voice",
                             "rate": 200, "kind": "final", "follows": follows})

    def test_it_goes_before_the_prompt_line_and_the_ping_that_wait_behind_the_reading_it_follows(self):
        self.add("f", "Spoken one. Spoken two.")
        wait_for(self.say_log, "Spoken one.")
        self.add("g", "Docs session replied. Question: push them?", "ping")
        self.add("p", "Approval needed: run the tests.", "prompt")
        self.assertTrue(self.follow("c", "f")["added"])
        self.quiet()
        self.assertEqual(self.said(), ["Spoken one.", "Spoken two.", self.LINE, "Approval needed: run the tests.",
                                       "Docs session replied.", "Question: push them?"])
        self.assertEqual(self.statuses(), {"f": "played", "c": "played"})

    def test_nothing_that_comes_after_it_goes_between_them(self):
        self.add("f", "Spoken one. Spoken two.")
        wait_for(self.say_log, "Spoken one.")
        self.assertTrue(self.follow("c", "f")["added"])
        self.add("p", "Approval needed: run the tests.", "prompt")
        self.add("g", "Docs session replied.", "ping")
        self.add("f2", "The next reply.")
        self.quiet()
        self.assertEqual(self.said(), ["Spoken one.", "Spoken two.", self.LINE, "Approval needed: run the tests.",
                                       "The next reply.", "Docs session replied."])

    def test_it_waits_right_behind_a_reading_that_waits(self):
        # The spoken version waits behind a reply that plays, and another reply came after it: the line goes between
        # the two replies, right behind the one it follows, and a ping that comes later is said after them all.
        self.add("f1", "First reply. With more.")
        wait_for(self.say_log, "First reply.")
        self.add("f", "Spoken version.")
        self.add("f3", "A later reply.")
        self.assertTrue(self.follow("c", "f")["added"])
        self.add("g", "Docs session replied.", "ping")
        self.quiet()
        self.assertEqual(self.said(), ["First reply.", "With more.", "Spoken version.", self.LINE, "A later reply.",
                                       "Docs session replied."])

    def test_it_is_said_at_once_when_the_reading_it_follows_was_the_last_one_said(self):
        self.add("f", "Spoken version.")
        self.quiet()
        self.assertTrue(self.follow("c", "f")["added"])
        self.quiet()
        self.assertEqual(self.said(), ["Spoken version.", self.LINE])

    def test_it_is_not_said_when_something_else_was_said_after_the_reading_it_follows(self):
        # Heard then, the choices would seem to answer what was heard last. The line is in the list all the same,
        # after the reading it follows.
        self.add("f", "Spoken version.")
        self.quiet()
        self.add("g", "Docs session replied.", "ping")
        self.quiet()
        answer = self.follow("c", "f")
        self.assertEqual((answer["ok"], answer["added"], answer["why"], answer["listed"]), (True, False, "late", True))
        self.assertEqual(self.follow("d", "nothing-known")["why"], "late")  # a reading never heard is followed by none
        self.quiet()
        self.assertEqual(self.said(), ["Spoken version.", "Docs session replied."])
        self.assertEqual(self.statuses(), {"f": "played", "c": "dropped", "d": "dropped"})


class ListKindsTest(unittest.TestCase):
    def test_only_a_final_reply_is_in_the_list(self):
        # What the user asks to have read (vc say, the Quick Action, the reader bridge) is read as a final
        # reply, so the list holds that kind and no other: the rest plays live and is gone. A new kind has
        # to be placed on one side or the other, and this says where the plan has it.
        self.assertEqual(set(vc_controller.KINDS) - set(vc_controller.LIVE_ONLY), {"final"})


class StepTest(PriorityCase):
    def step(self, reading_id, text):
        return self.add(reading_id, text, "step")

    def test_a_step_is_said_at_once_at_the_reading_s_rate_and_kept_out_of_the_history(self):
        self.assertTrue(self.step("s", "Reading.")["added"])
        wait_for(self.say_log, "Reading.")
        self.assertEqual(self.rate_of("Reading."), "200")  # the reading's own rate (the owner, 2026-11-29)
        self.assertEqual(self.request({"cmd": "history"})["history"], [])

    def test_the_newest_step_wins_and_a_step_never_waits(self):
        self.assertTrue(self.step("s1", "Running the tests. Then the linter.")["added"])
        wait_for(self.say_log, "Running the tests.")
        self.assertTrue(self.step("s2", "Reading.")["added"])
        self.assertTrue(self.step("s3", "Editing.")["added"])
        self.assertEqual(self.request({"cmd": "status"})["queue"], 1)  # only the newest waits for the cut
        self.quiet()
        self.assertEqual(self.said(), ["Running the tests.", CUT + "Editing."])

    def test_a_step_that_cannot_be_said_at_once_is_dropped(self):
        self.add("u", "An update that plays.", "update")
        wait_for(self.say_log, "An update that plays.")
        answer = self.step("s", "Reading.")
        self.assertEqual((answer["added"], answer["why"]), (False, "playing"))
        self.quiet()
        self.assertNotIn("Reading.", self.said())

    def test_any_other_reading_drops_a_step_that_waits_and_cuts_the_one_that_plays(self):
        self.step("s1", "Step one. Step two.")
        wait_for(self.say_log, "Step one.")
        self.step("s2", "Reading.")
        self.add("u", "An update.", "update")
        self.quiet()
        self.assertEqual(self.said(), ["Step one.", CUT + "An update."])

    def test_a_final_reply_cuts_a_step_and_drops_the_one_that_waits(self):
        self.step("s1", "Step one. Step two.")
        wait_for(self.say_log, "Step one.")
        self.assertTrue(self.step("s2", "Reading.")["added"])  # it waits for the cut of the step that plays
        self.add("f", "The final reply.")
        self.quiet()
        self.assertEqual(self.said(), ["Step one.", CUT + "The final reply."])

    def test_a_prompt_line_cuts_a_step_and_drops_the_one_that_waits(self):
        self.step("s1", "Step one. Step two.")
        wait_for(self.say_log, "Step one.")
        self.assertTrue(self.step("s2", "Reading.")["added"])
        self.add("p", "Approval needed: push it.", "prompt")
        self.quiet()
        self.assertEqual(self.said(), ["Step one.", CUT + "Approval needed: push it."])

    def test_a_ping_never_cuts_a_step_and_drops_the_one_that_waits(self):
        self.step("s1", "Step one. Step two.")
        wait_for(self.say_log, "Step one.")
        self.assertTrue(self.step("s2", "Reading.")["added"])
        self.add("g", "Another session replied: done.", "ping")  # with the newer step gone, nothing cuts the first
        self.quiet()
        self.assertEqual(self.said(), ["Step one.", "Step two.", "Another session replied: done."])

    def test_the_same_step_twice_in_a_row_is_said_once_until_something_else_is_said(self):
        self.assertTrue(self.step("s1", "Reading.")["added"])
        wait_for(self.say_log, "Reading.")
        self.assertEqual(self.step("s2", "Reading.")["why"], "repeat")  # while it plays
        self.quiet()
        self.assertEqual(self.step("s3", "reading. ")["why"], "repeat")  # and after, nothing else said since
        self.assertTrue(self.step("s4", "Editing.")["added"])
        self.quiet()
        self.assertTrue(self.step("s5", "Reading.")["added"])
        self.quiet()
        self.assertEqual(self.said(), ["Reading.", "Editing.", "Reading."])

    def test_a_step_does_not_resume_after_a_replay(self):
        self.add("f", "A final reply.")
        self.quiet()
        self.step("s", "Running the tests. Then the linter.")
        wait_for(self.say_log, "Running the tests.")
        self.request({"cmd": "replay", "index": 0})
        self.quiet()
        self.assertEqual(self.said(), ["A final reply.", "Running the tests.", "A final reply."])

    def test_a_step_the_listener_paused_is_ended_by_a_replay_and_play_does_not_take_it_up(self):
        self.add("f", "A final reply.")
        self.quiet()
        self.step("s", "Running the tests. Then the linter.")
        wait_for(self.say_log, "Running the tests.")
        self.request({"cmd": "pause"})
        self.assertTrue(self.request({"cmd": "replay", "index": 0})["ok"])
        self.quiet()
        self.request({"cmd": "resume"})  # nothing is paused any more
        self.quiet()
        self.assertEqual(self.said(), ["A final reply.", "Running the tests.", "A final reply."])

    def test_a_replay_drops_a_step_that_waits(self):
        self.add("f", "A final reply.")
        self.quiet()
        self.step("s1", "Running the tests. Then the linter.")
        wait_for(self.say_log, "Running the tests.")
        self.assertTrue(self.step("s2", "Reading.")["added"])  # it waits for the cut of the step that plays
        self.request({"cmd": "replay", "index": 0})
        self.quiet()
        self.assertEqual(self.said(), ["A final reply.", "Running the tests.", "A final reply."])

    def test_a_step_that_waits_is_dropped_when_the_listener_pauses(self):
        self.step("s1", "Running the tests. Then the linter.")
        wait_for(self.say_log, "Running the tests.")
        self.assertTrue(self.step("s2", "Reading.")["added"])
        self.request({"cmd": "pause"})
        self.assertEqual(self.request({"cmd": "status"})["queue"], 0)
        self.request({"cmd": "resume"})  # the listener's step goes on from its sentence; the newer one is gone
        self.quiet()
        self.assertEqual(self.said(), ["Running the tests.", "Running the tests.", "Then the linter."])


# A new reading of each kind, as it comes while a replay plays.
NEW_READINGS = {"final": "A new final reply.", "update": "A new update.", "prompt": "Approval needed: push it.",
                "step": "Reading.", "ping": "Another session replied: done."}


class ReplayTest(PriorityCase):
    """The list is a plain playlist, and a replay gives way to anything new (the owner).

    A key that moves to a reading in the list plays it, and the readings after it follow in order
    to the end of the list. Nothing remembers where the voice was before: what played or was
    paused when the key was pressed ends, and a final reply is read from its start when the list
    comes to it. A reading of any kind that comes while a replay plays cuts it gently: the replayed
    sentence finishes, the short pause, then the new reading, and neither the replay nor the list
    it would have gone on with is taken up again. The tests for each kind are made below the class.
    """

    def said_count(self, count):
        self.assertTrue(wait_until(lambda: len(self.said()) >= count, timeout=10), self.said())

    def check_gives_way(self, kind):
        text = NEW_READINGS[kind]
        self.add("f1", "First reply. It has two sentences.")
        self.add("f2", "Second reply.")
        self.quiet()
        self.assertTrue(self.request({"cmd": "replay", "index": 0})["ok"])
        self.said_count(4)  # the replay's first sentence, held
        self.assertTrue(self.add("new", text, kind)["added"])
        self.quiet()
        # Not "It has two sentences.", and not the list after it: "Second reply." is not said again.
        self.assertEqual(self.said(), ["First reply.", "It has two sentences.", "Second reply.", "First reply.",
                                       CUT + text])
        self.assertEqual(self.statuses()["f1"], "cut")

    def check_takes_nothing_up_again(self, kind):
        text = NEW_READINGS[kind]
        self.add("f1", "First reply.")
        self.quiet()
        self.add("f2", "Second reply. With more to say.")
        self.said_count(2)
        self.assertTrue(self.request({"cmd": "replay", "index": 0})["ok"])  # the second reply ends here
        self.said_count(3)
        self.assertTrue(self.add("new", text, kind)["added"])
        self.quiet()
        # The list would have gone on to the second reply; the new reading ended the run. The replay
        # ended on its last sentence, so no pause comes before the new reading.
        self.assertEqual(self.said(), ["First reply.", "Second reply.", "First reply.", text])
        self.assertEqual(self.statuses()["f2"], "interrupted")  # and the keys bring it back

    def test_with_nothing_new_a_replay_plays_through_and_the_list_goes_on_to_its_end(self):
        self.add("f1", "First reply. It has two sentences.")
        self.add("f2", "Second reply.")
        self.add("f3", "Third reply.")
        self.quiet()
        self.assertTrue(self.request({"cmd": "replay", "index": 0})["ok"])
        self.quiet()
        # The reading the key moved to, then the next in the list, then the next, and no further.
        self.assertEqual(self.said()[4:], ["First reply.", "It has two sentences.", "Second reply.", "Third reply."])
        self.assertEqual(self.statuses(), {"f1": "played", "f2": "played", "f3": "played"})
        self.assertEqual(self.request({"cmd": "status"})["cursor"], 2)

    def test_the_reading_that_played_is_not_resumed_and_the_list_reads_it_from_its_start(self):
        self.add("f1", "First reply.")
        self.quiet()
        self.add("f2", "Second reply. With more to say.")
        self.said_count(2)
        self.request({"cmd": "sentence_forward"})  # the second reply, at its second sentence
        self.said_count(3)
        self.assertTrue(self.request({"cmd": "replay", "index": 0})["ok"])
        self.assertEqual(self.statuses()["f2"], "interrupted")  # it ends here: nothing remembers where it was
        self.quiet()
        # From the first reply the list plays to its end: the second reply from its start, not from
        # the sentence it was in.
        self.assertEqual(self.said(), ["First reply.", "Second reply.", "With more to say.", "First reply.",
                                       "Second reply.", "With more to say."])
        self.assertEqual(self.statuses(), {"f1": "played", "f2": "played"})

    def test_a_reading_the_listener_paused_ends_too_and_the_list_reads_it_in_its_turn(self):
        self.add("f1", "First reply.")
        self.quiet()
        self.add("f2", "Second reply. With more to say.")
        self.said_count(2)
        self.request({"cmd": "pause"})
        self.assertTrue(self.request({"cmd": "replay", "index": 0})["ok"])
        status = self.request({"cmd": "status"})
        self.assertEqual((status["paused"], status["replaying"]), (False, True))  # nothing stays paused beside it
        self.quiet()
        self.assertEqual(self.said(), ["First reply.", "Second reply.", "First reply.", "Second reply.",
                                       "With more to say."])
        self.assertEqual(self.statuses(), {"f1": "played", "f2": "played"})
        self.request({"cmd": "resume"})  # nothing is paused, so Play has nothing to take up
        self.quiet()
        self.assertEqual(len(self.said()), 5)

    def test_an_update_that_plays_when_a_key_goes_back_ends_and_is_not_taken_up_again(self):
        self.add("f0", "An earlier reply.")
        self.quiet()
        self.add("u", "Update one. Update two.", "update")
        wait_for(self.say_log, "Update one.")
        self.assertTrue(self.request({"cmd": "replay", "index": 0})["ok"])
        self.quiet()
        # An update is not in the list: when the list has played to its end, the voice stops.
        self.assertEqual(self.said(), ["An earlier reply.", "Update one.", "An earlier reply."])
        self.assertEqual(self.statuses(), {"f0": "played"})

    def check_what_waited_does_not_end_the_run(self, kind):
        text = NEW_READINGS[kind]
        self.add("f1", "First reply. It has two sentences.")
        self.quiet()
        self.add("f2", "Second reply. With more to say.")
        self.said_count(3)
        self.add("w", text, kind)  # it waits for the final reply that plays
        self.assertTrue(self.request({"cmd": "replay", "index": 0})["ok"])  # the second reply ends here
        self.quiet()
        # It is not new to the run, so it neither cuts the replay nor ends the run: the list plays from
        # the first reply to its end, the second reply from its start, and then what waited is said.
        self.assertEqual(self.said(), ["First reply.", "It has two sentences.", "Second reply.", "First reply.",
                                       "It has two sentences.", "Second reply.", "With more to say.", text])
        self.assertEqual(self.statuses(), {"f1": "played", "f2": "played"})


for _kind in NEW_READINGS:
    setattr(ReplayTest, "test_a_replay_gives_way_to_a_new_%s" % _kind,
            lambda self, kind=_kind: self.check_gives_way(kind))
    setattr(ReplayTest, "test_after_a_new_%s_neither_the_list_nor_what_played_before_is_taken_up" % _kind,
            lambda self, kind=_kind: self.check_takes_nothing_up_again(kind))
for _kind in ("prompt", "ping"):
    setattr(ReplayTest, "test_a_%s_that_waited_before_the_run_is_said_when_the_list_has_played_to_its_end" % _kind,
            lambda self, kind=_kind: self.check_what_waited_does_not_end_the_run(kind))


# A stand-in for `say` that holds sentence n (the n-th process it is started as) until the file "allow"
# next to its log holds a number of n or more (RunTest.allow): a test lets the voice go on sentence by
# sentence. It gives up holding after half a minute, so that nothing is left behind.
COUNTING_SAY = """#!/bin/sh
echo "$$" >> "$VC_SAY_PID_LOG"
n=$(wc -l < "$VC_SAY_PID_LOG" | tr -d ' ')
printf '%s\\n' "$@" >> "$VC_SAY_LOG"
text=$(cat)
printf '%s\\n' "$text" >> "$VC_SAY_LOG"
allow="$(dirname "$VC_SAY_LOG")/allow"
held=0
while [ "$held" -lt 600 ]; do
    k=$(cat "$allow" 2>/dev/null)
    [ "${k:-0}" -ge "$n" ] && exit 0
    sleep 0.05
    held=$((held + 1))
done
"""


class RunTest(PriorityCase):
    """The run of the list after a key, sentence by sentence.

    From the reading a key moves to, the list plays to its end, the reading that was playing
    included, from its start. Anything new ends the run, but the rest of the text a reading
    goes on with (the reader bridge's next batch, which names it in `continues`) is not new to
    it. A reading of the list that still waits to be read has never been heard: the list does
    not replay it, and the queue reads it live, in its turn.
    """

    SAY_STUB = COUNTING_SAY

    def allow(self, count):
        """Let the voice end its sentences up to the count-th process."""
        with open(os.path.join(self.dir, "allow"), "w", encoding="utf-8") as handle:
            handle.write(str(count))

    def started(self, count):
        """Wait until the voice has been handed `count` sentences in all."""
        self.assertTrue(wait_until(lambda: len(self.said()) >= count, timeout=10), self.said())

    def done(self):
        self.allow(1000)
        self.assertTrue(wait_until(self.idle, timeout=20), self.said())

    def back_to_the_list(self):
        """z was read; r1 plays when a key goes back to z; the list comes back to r1 and says "R two."."""
        self.add("z", "Zed one.")
        self.started(1)
        self.allow(1)
        self.add("r1", "R one. R two. R three.")
        self.started(2)  # "R one.", live and held
        self.assertTrue(self.request({"cmd": "replay", "index": 0})["ok"])  # r1 ends here
        self.started(3)  # "Zed one." again, held
        self.allow(3)
        self.started(4)  # the list goes on to r1, from its start
        self.allow(4)
        self.started(5)  # "R two.", held
        self.assertTrue(self.request({"cmd": "status"})["replaying"])

    def test_the_rest_of_its_text_does_not_cut_the_reading_the_list_came_back_to(self):
        # The reader bridge adds its next batch as the voice nears the end of the last one. A replay
        # gave way to it as to anything new, and the sentences left of the batch were never read.
        self.back_to_the_list()
        answer = self.request({"cmd": "enqueue", "text": "S one.", "reading_id": "r2", "voice": "Test Voice",
                               "rate": 200, "kind": "final", "continues": "r1"})
        self.assertTrue(answer["added"])
        self.done()
        self.assertEqual(self.said(), ["Zed one.", "R one.", "Zed one.", "R one.", "R two.", "R three.", "S one."])
        self.assertEqual(self.statuses(), {"z": "played", "r1": "played", "r2": "played"})

    def test_a_line_that_follows_the_replayed_reading_does_not_cut_it(self):
        # The line of choices that follows a spoken version is its rest, as a batch that `continues` it is.
        self.add("f", "Spoken one. Spoken two.")
        self.allow(2)
        self.started(2)
        self.assertTrue(wait_until(self.idle, timeout=10))
        self.assertTrue(self.request({"cmd": "replay", "index": 0})["ok"])
        self.started(3)  # "Spoken one." again, held
        answer = self.request({"cmd": "enqueue", "text": "Choices: yes, or no.", "reading_id": "c",
                               "voice": "Test Voice", "rate": 200, "kind": "final", "follows": "f"})
        self.assertTrue(answer["added"])
        self.done()
        self.assertEqual(self.said(), ["Spoken one.", "Spoken two.", "Spoken one.", "Spoken two.",
                                       "Choices: yes, or no."])
        self.assertEqual(self.statuses(), {"f": "played", "c": "played"})

    def test_a_new_reply_still_ends_the_run_in_the_reading_it_came_back_to(self):
        # Anything new plays at once and ends the run (decisions 11 and 18), in the reading that was
        # playing when the key was pressed as anywhere else in the list.
        self.back_to_the_list()
        self.assertTrue(self.add("f", "S one.")["added"])
        self.done()
        self.assertEqual(self.said(), ["Zed one.", "R one.", "Zed one.", "R one.", "R two.", CUT + "S one."])
        self.assertEqual(self.statuses(), {"z": "played", "r1": "cut", "f": "played"})

    def test_a_reading_that_still_waits_when_the_list_comes_to_it_is_read_live_in_its_turn(self):
        self.add("f1", "First reply.")
        self.started(1)
        self.allow(1)
        self.add("f2", "Second reply. With more to say.")
        self.started(2)  # "Second reply.", live and held
        self.add("f3", "Third reply. It goes on.")  # it waits for the reply that plays
        self.add("p", "Approval needed: push it.", "prompt")  # and so does this, ahead of it
        self.assertTrue(self.request({"cmd": "replay", "index": 0})["ok"])  # f2 ends here
        self.started(3)
        self.allow(5)  # "First reply." again, then f2 from its start
        self.started(6)  # the list came to f3, which waits: the run ends, and the prompt line is first
        self.allow(6)
        self.started(7)  # "Third reply.", held
        status = self.request({"cmd": "status"})
        self.assertEqual((status["current"]["id"], status["current"]["status"], status["replaying"]),
                         ("f3", "playing", False))
        # Read live, as it would have been: a new reply waits for its end, and does not cut it.
        self.assertTrue(self.add("f4", "Fourth reply.")["added"])
        self.done()
        self.assertEqual(self.said(), ["First reply.", "Second reply.", "First reply.", "Second reply.",
                                       "With more to say.", "Approval needed: push it.", "Third reply.",
                                       "It goes on.", "Fourth reply."])
        self.assertEqual(self.statuses(), {"f1": "played", "f2": "played", "f3": "played", "f4": "played"})


class HoldTest(PriorityCase):
    """A microphone in use (the owner's rule): what plays or is paused ends at once, a replay included, what
    waits is dropped, and nothing new is taken until it is free, so nothing plays after. See test_playback's
    MicTest."""

    EXTRA_ENV = {"VC_MIC_FIRST_LOOK": "0"}  # a microphone in use is found at once

    def mic(self, in_use):
        if in_use:
            with open(self.mic_file, "w", encoding="utf-8") as handle:
                handle.write("input running\n")
        else:
            os.unlink(self.mic_file)

    def held(self):
        return self.request({"cmd": "status"})["held"]

    def hold_and_free(self):
        self.mic(True)
        self.assertTrue(wait_until(self.held, timeout=5))
        status = self.request({"cmd": "status"})
        self.assertEqual((status["playing"], status["queue"]), (False, 0))
        self.mic(False)
        self.assertTrue(wait_until(lambda: not self.held(), timeout=5))
        self.quiet()

    def test_what_plays_ends_and_what_waits_is_dropped_whatever_its_kind(self):
        self.add("a", "A long reading. It has a second sentence.")
        wait_for(self.say_log, "A long reading.")
        self.add("f", "The final reply here.")
        self.add("u", "An update here.", "update")  # after the final reply, so nothing else drops it
        self.add("x", "This needs you now.", "prompt")
        self.add("g", "Another session replied: done.", "ping")
        self.assertEqual(self.request({"cmd": "status"})["queue"], 4)
        self.hold_and_free()
        self.assertEqual(self.said(), ["A long reading."])
        self.assertEqual(self.statuses(), {"a": "interrupted", "f": "dropped"})  # the prompt line was never listed

    def test_a_step_that_plays_ends_and_the_one_that_waits_is_dropped(self):
        self.add("s1", "Step one. Step two.", "step")
        wait_for(self.say_log, "Step one.")
        self.assertTrue(self.add("s2", "Reading now.", "step")["added"])  # it waits for the cut
        self.hold_and_free()
        self.assertEqual(self.said(), ["Step one."])

    def test_a_replay_ends_and_the_list_does_not_go_on_after_it(self):
        self.add("f1", "First reply.")
        self.quiet()
        self.add("f2", "Second reply. With more to say.")
        wait_for(self.say_log, "Second reply.")
        self.assertTrue(self.request({"cmd": "replay", "index": 0})["ok"])  # the second reply ends here
        self.assertTrue(wait_until(lambda: len(self.said()) == 3, timeout=10), self.said())
        self.hold_and_free()
        self.assertEqual(self.said(), ["First reply.", "Second reply.", "First reply."])
        self.assertEqual(self.statuses(), {"f1": "interrupted", "f2": "interrupted"})

    def test_a_reading_the_listener_paused_ends_too(self):
        # The owner: "the microphone interrupts anything". A pause is no shelter: the user is speaking, and
        # what was paused would be stale when they have finished. Play has nothing to take up after it.
        self.add("a", "A long reading. It has a second sentence.")
        wait_for(self.say_log, "A long reading.")
        self.request({"cmd": "pause"})
        self.add("f", "The final reply here.")  # it waits behind the pause
        self.hold_and_free()
        status = self.request({"cmd": "status"})
        self.assertEqual((status["paused"], status["playing"], status["current"], status["queue"]),
                         (False, False, None, 0))
        self.assertEqual(self.statuses(), {"a": "interrupted", "f": "dropped"})
        self.request({"cmd": "resume"})  # nothing is paused any more, and nothing was kept
        self.request({"cmd": "toggle"})
        self.quiet()
        self.assertEqual(self.said(), ["A long reading."])
        step = self.add("s", "Searching.", "step")  # nothing is paused any more, so a step is taken
        self.assertEqual((step["added"], step.get("why")), (True, None))
        self.quiet()
        self.assertEqual(self.said(), ["A long reading.", "Searching."])

    def test_a_replay_the_listener_paused_ends_too(self):
        self.add("f1", "First reply.")
        self.quiet()
        self.add("f2", "Second reply. With more to say.")
        wait_for(self.say_log, "Second reply.")
        self.assertTrue(self.request({"cmd": "replay", "index": 0})["ok"])  # the second reply ends here
        self.assertTrue(wait_until(lambda: len(self.said()) == 3, timeout=10), self.said())
        self.request({"cmd": "pause"})  # the replay is paused
        self.assertTrue(self.request({"cmd": "status"})["paused"])
        self.hold_and_free()
        status = self.request({"cmd": "status"})
        self.assertEqual((status["paused"], status["replaying"], status["current"]), (False, False, None))
        self.assertEqual(self.statuses(), {"f1": "interrupted", "f2": "interrupted"})
        self.request({"cmd": "resume"})
        self.quiet()
        self.assertEqual(self.said(), ["First reply.", "Second reply.", "First reply."])
        step = self.add("s", "Searching.", "step")  # nothing is paused any more, so a step is taken
        self.assertEqual((step["added"], step.get("why")), (True, None))
        self.quiet()
        self.assertEqual(self.said(), ["First reply.", "Second reply.", "First reply.", "Searching."])

class DoublePressTest(PriorityCase):
    """Play/pause pressed twice quickly (media.py sends toggle, then interrupt; `vc stop` sends interrupt).

    The owner's rule: it ends whatever plays, a replay included, and drops what waits; what comes
    after it plays as usual.
    """

    def test_a_double_press_ends_whatever_plays_and_drops_what_waits_and_what_comes_after_plays(self):
        self.add("f1", "First reply.")
        self.quiet()
        self.add("f2", "Second reply. With more to say.")
        wait_for(self.say_log, "Second reply.")
        self.add("p", "Approval needed: push it.", "prompt")  # it waits for the final reply that plays
        self.assertTrue(self.request({"cmd": "replay", "index": 0})["ok"])  # a replay: the second reply ends here
        self.assertTrue(wait_until(lambda: len(self.said()) == 3, timeout=10), self.said())
        self.request({"cmd": "toggle"})
        status = self.request({"cmd": "interrupt"})
        self.assertEqual((status["playing"], status["paused"], status["replaying"], status["queue"], status["current"]),
                         (False, False, False, 0, None))
        self.assertEqual(self.statuses(), {"f1": "interrupted", "f2": "interrupted"})  # the prompt line was dropped
        self.assertTrue(self.add("f3", "A new reply.")["added"])
        self.quiet()
        self.assertEqual(self.said(), ["First reply.", "Second reply.", "First reply.", "A new reply."])


class HushTest(PriorityCase):
    """A new message hushes the reading: `interrupt` with `keep`, a list of kinds that are kept.

    The prompt line of another session waits behind the owner's final reply, since it never cuts one,
    and that session's agent is blocked until the user answers. The hush of the user's next message ends
    the reply and keeps the line, which is said at once (decision 21); a line that is being said is said to
    its end. The double press keeps nothing. When the voice moves to another session, `hand_over` gives the
    kept lines to the front end for that session's controller, and nothing more is said here.
    """

    def test_a_hush_ends_the_reply_and_says_the_prompt_line_that_waited_behind_it(self):
        self.add("f1", "First reply. With more to say.")
        wait_for(self.say_log, "First reply.")
        self.add("p", "Approval needed: push it.", "prompt")  # it waits for the final reply that plays
        self.add("g", "Beta finished.", "ping")
        self.add("f2", "Second reply.")
        self.request({"cmd": "interrupt", "keep": ["prompt"]})
        self.quiet()
        self.assertEqual(self.said(), ["First reply.", "Approval needed: push it."])
        self.assertEqual(self.statuses(), {"f1": "interrupted", "f2": "dropped"})  # a prompt line is never listed

    def test_a_keep_that_names_no_kind_keeps_nothing(self):
        for number, keep in enumerate(("prompt", ["nonsense"], [7], None, {"prompt": True})):
            first = "Reply %d. With more to say." % number
            self.add("f%d" % number, first)
            wait_for(self.say_log, "Reply %d." % number)
            self.add("p%d" % number, "Approval needed: number %d." % number, "prompt")
            status = self.request({"cmd": "interrupt", "keep": keep})
            self.assertEqual((status["playing"], status["queue"]), (False, 0), keep)
            self.quiet()
        self.assertEqual(self.said(), ["Reply %d." % number for number in range(5)])

    DELTA = "Delta waits for you. Approval needed: run the build."
    GAMMA = "Gamma waits for you. Approval needed: edit a file."

    def test_a_prompt_line_that_is_being_said_at_the_hush_is_said_to_its_end(self):
        # A prompt line is said in full: the hush lets it end, and the line it keeps waiting follows it.
        self.add("p1", self.DELTA, "prompt")
        wait_for(self.say_log, "Delta waits for you.")
        self.add("p2", self.GAMMA, "prompt")
        self.add("u", "An update.", "update")
        status = self.request({"cmd": "interrupt", "keep": ["prompt"]})
        self.assertEqual((status["playing"], status["queue"], status["current"]["id"]), (True, 1, "p1"))
        self.quiet()
        self.assertEqual(self.said(), ["Delta waits for you.", "Approval needed: run the build.",
                                       "Gamma waits for you.", "Approval needed: edit a file."])

    def test_a_hush_that_keeps_nothing_ends_a_prompt_line_that_is_being_said(self):
        self.add("p1", self.DELTA, "prompt")
        wait_for(self.say_log, "Delta waits for you.")
        status = self.request({"cmd": "interrupt"})  # a double press, `vc stop`
        self.assertEqual((status["playing"], status["current"]), (False, None))
        self.quiet()
        self.assertEqual(self.said(), ["Delta waits for you."])

    def test_a_prompt_line_the_listener_paused_ends_at_the_hush(self):
        # Kept paused, it would hold back every reading after it, the reply to the new message too.
        self.add("p1", self.DELTA, "prompt")
        wait_for(self.say_log, "Delta waits for you.")
        self.request({"cmd": "pause"})
        status = self.request({"cmd": "interrupt", "keep": ["prompt"]})
        self.assertEqual((status["playing"], status["paused"], status["current"]), (False, False, None))
        self.add("f", "A new reply.")
        self.quiet()
        self.assertEqual(self.said(), ["Delta waits for you.", "A new reply."])

    def test_a_hand_over_gives_the_kept_lines_to_the_front_end_and_says_nothing_more_here(self):
        # The voice moved to another session: the line goes to that session's controller, so that one voice speaks
        # and the keys stay there.
        self.add("f1", "First reply. With more to say.")
        wait_for(self.say_log, "First reply.")
        self.add("p", "Beta waits for you. Approval needed: push it.", "prompt")  # it waits for the final reply
        self.add("g", "Gamma replied: done.", "ping")
        status = self.request({"cmd": "interrupt", "keep": ["prompt"], "hand_over": True})
        self.assertEqual((status["playing"], status["queue"], status["current"]), (False, 0, None))
        self.assertEqual(status["handed"], [{"reading_id": "p", "text": "Beta waits for you. Approval needed: push it.",
                                             "kind": "prompt", "language": "en", "voice": "Test Voice", "rate": 200}])
        self.quiet()
        self.assertEqual(self.said(), ["First reply."])
        self.assertEqual(self.statuses(), {"f1": "interrupted"})
        # Sent here again, the line is the one that left: it is not said twice.
        self.assertTrue(self.add("p", "Beta waits for you. Approval needed: push it.", "prompt")["duplicate"])

    def test_a_prompt_line_that_is_being_said_is_handed_over_whole_before_those_that_wait(self):
        self.add("p1", self.DELTA, "prompt")
        wait_for(self.say_log, "Delta waits for you.")
        self.add("p2", self.GAMMA, "prompt")
        status = self.request({"cmd": "interrupt", "keep": ["prompt"], "hand_over": True})
        self.assertEqual([(line["reading_id"], line["text"]) for line in status["handed"]],
                         [("p1", self.DELTA), ("p2", self.GAMMA)])
        self.assertEqual((status["playing"], status["queue"], status["current"]), (False, 0, None))
        self.quiet()
        self.assertEqual(self.said(), ["Delta waits for you."])
        # A hand-over that keeps nothing hands nothing over: it is the hush of before.
        self.add("p3", "Epsilon waits for you. Approval needed: push it.", "prompt")
        wait_for(self.say_log, "Epsilon waits for you.")
        self.assertEqual(self.request({"cmd": "interrupt", "hand_over": True})["handed"], [])
        self.quiet()
        self.assertEqual(self.said(), ["Delta waits for you.", "Epsilon waits for you."])


FAKE_STREAM = """import json
import json
import os
import signal
import sys
import time

# A stand-in for speak.py --stream: it listens for the ask to stop as speak.py does, says that it
# began each chunk, says it by writing it down, holds it until the file "open" is next to its log,
# and reports it.
log = sys.argv[1]
gate = os.path.join(os.path.dirname(log), "open")
stop = []
signal.signal(signal.SIGINFO, lambda number, frame: stop.append(True))
for line in sys.stdin:
    if stop:
        break
    chunk = json.loads(line)
    print("began", flush=True)
    with open(log, "a", encoding="utf-8") as handle:
        handle.write("said %s\\nwith %s %s\\n" % (chunk.get("text", ""), chunk.get("rate"), chunk.get("volume")))
    held = time.time()
    while not os.path.exists(gate) and time.time() - held < 30:
        time.sleep(0.01)
    print("spoke", flush=True)
"""


@unittest.skipUnless(sys.platform == "darwin", "the one-process stream is AVFoundation's")
class StreamCutTest(unittest.TestCase):
    """A voice spoken through one stream is asked to stop after the sentence it is saying."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        helper = os.path.join(self.tmp.name, "speak.py")  # the name that makes a voice streamable
        self.log = os.path.join(self.tmp.name, "spoken.log")
        write_executable(helper, FAKE_STREAM)
        self.controller = vc_controller.Controller("unit")
        self.spawned = []
        real_popen = vc_controller.subprocess.Popen

        def popen(*args, **kwargs):
            self.spawned.append(real_popen(*args, **kwargs))
            return self.spawned[-1]

        patches = [
            mock.patch.object(vc_controller.voices, "speech_command",
                              return_value=[sys.executable, helper, self.log]),
            mock.patch.object(vc_controller.subprocess, "Popen", side_effect=popen),
            mock.patch.object(vc_controller, "STREAM_ENABLED", True),
            mock.patch.object(vc_controller.state, "is_disabled", return_value=False),
            mock.patch.object(vc_controller.state, "load_config", return_value={}),
            mock.patch.object(vc_controller.state, "set_current"),
            mock.patch.object(vc_controller.state, "log"),
            mock.patch.object(self.controller, "_spawn_media"),
            mock.patch.object(self.controller, "_sync_media"),
            mock.patch.object(self.controller, "_mic_tick"),
            mock.patch.object(self.controller, "_error_path",
                              side_effect=lambda stream: os.path.join(self.tmp.name, stream + ".err")),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.close)

    def close(self):
        for proc in self.spawned:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=5)
            if proc.stdout is not None:
                proc.stdout.close()

    def add(self, reading_id, text, kind):
        return self.controller.enqueue({"text": text, "reading_id": reading_id, "voice": "Voice", "rate": 200,
                                        "kind": kind})

    def run_until(self, done, timeout=10.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            self.controller._move_on()
            if done():
                return
            time.sleep(0.02)
        self.fail("the controller did not get there: %s" % read(self.log))

    def said(self):
        return [line[len("said "):] for line in read(self.log).split("\n") if line.startswith("said ")]

    def let_go(self):
        """From now on every sentence the stand-in stream says ends at once."""
        with open(os.path.join(self.tmp.name, "open"), "w", encoding="utf-8"):
            pass

    def test_a_final_reply_stops_the_stream_after_its_sentence_and_follows_it(self):
        self.add("u", "One. Two. Three.", "update")
        self.run_until(lambda: self.said() == ["One."])  # and it is held there
        self.add("f", "The final reply.", "final")
        self.let_go()
        self.run_until(lambda: self.controller.current is None and not self.controller.queue)
        self.assertEqual(self.said(), ["One.", CUT + "The final reply."])
        self.assertEqual([reading.status for reading in self.controller.history], ["played"])
        self.assertEqual(len(self.spawned), 2)  # one stream for each reading: the cut one was not started again

    def test_a_cut_stream_tells_a_front_end_of_no_sentence_it_did_not_begin(self):
        # Told of a chunk's start when the one before it ended, a front end that follows the voice
        # heard of "Two." although the stream stopped after "One.".
        self.controller.enqueue({"text": "One. Two. Three.", "reading_id": "u", "voice": "Voice", "rate": 200,
                                 "kind": "update", "segments": [{"text": "One. Two. Three.", "source": 5}]})
        self.run_until(lambda: self.said() == ["One."] and self.controller.moves == 1)
        self.add("f", "The final reply.", "final")
        self.let_go()
        self.run_until(lambda: self.controller.current is None and not self.controller.queue)
        self.assertEqual(self.said(), ["One.", CUT + "The final reply."])
        self.assertEqual(self.controller.moves, 2)  # "One." and the final reply's sentence
        self.assertEqual(list(self.controller.trail), [(1, "u", 5)])

    def test_a_cut_that_stands_when_a_stream_starts_feeds_it_one_sentence(self):
        update = vc_controller.Reading("u", "One. Two. Three.", "Voice", 200, "update")
        final = vc_controller.Reading("f", "The final reply.", "Voice", 200, "final")
        self.controller.history = [update, final]
        self.controller.queue = [final]  # as after a pause, or a key that said a sentence of the update again
        self.assertTrue(self.controller._spawn_live_chunk(update, 1, follows=True))
        self.let_go()
        self.run_until(lambda: self.controller.current is None and not self.controller.queue)
        self.assertEqual(self.said(), ["Two.", CUT + "The final reply."])
        self.assertEqual(update.status, "cut")

    def idle(self):
        return (self.controller.current is None and self.controller.replay_reading is None
                and not self.controller.queue)

    def test_a_replay_is_said_through_one_stream_and_the_list_goes_on_through_another(self):
        # A replay was said one process a sentence, and a Siri voice ticked at every sentence end.
        self.let_go()
        self.add("f1", "One. Two.", "final")
        self.add("f2", "Three.", "final")
        self.run_until(self.idle)
        self.assertEqual(len(self.spawned), 2)
        self.assertTrue(self.controller.replay(0)["ok"])
        self.run_until(self.idle)
        self.assertEqual(self.said(), ["One.", "Two.", "Three.", "One.", "Two.", "Three."])
        self.assertEqual(len(self.spawned), 4)  # one stream for each reading, the replayed ones too
        self.assertEqual([reading.status for reading in self.controller.history], ["played", "played"])
        self.assertEqual(self.controller.cursor, 1)

    def test_a_replay_stream_gives_way_to_something_new_after_its_sentence(self):
        self.let_go()
        self.add("f1", "One. Two. Three.", "final")
        self.run_until(self.idle)
        os.unlink(os.path.join(self.tmp.name, "open"))  # every sentence is held again
        self.assertTrue(self.controller.replay(0)["ok"])
        self.run_until(lambda: len(self.said()) == 4)  # "One." again, held
        self.add("new", "Something new.", "final")
        self.let_go()
        self.run_until(self.idle)
        self.assertEqual(self.said(), ["One.", "Two.", "Three.", "One.", CUT + "Something new."])
        self.assertEqual([reading.status for reading in self.controller.history], ["cut", "played"])
        self.assertEqual(len(self.spawned), 3)  # the cut replay was not started again

    def test_a_step_is_said_a_little_quieter_through_the_stream(self):
        self.let_go()
        self.add("f", "A final reply.", "final")
        self.run_until(lambda: self.controller.current is None)
        self.add("s", "Reading.", "step")
        self.run_until(lambda: self.controller.current is None)
        self.assertEqual(self.said(), ["A final reply.", "Reading."])
        # A reply at its rate and at full level; a step at the same rate and at 0.6 of the level, about 4 dB down.
        self.assertIn("said A final reply.\nwith 200 1.0\n", read(self.log))
        self.assertIn("said Reading.\nwith 200 0.6\n", read(self.log))


class StopSignalTest(unittest.TestCase):
    """The ask to stop is a signal macOS ignores by default, so an early ask never ends a stream."""

    def run_py(self, code):
        done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def test_the_controller_and_the_stream_agree_on_the_signal(self):
        self.assertEqual(vc_controller.CUT_SIGNAL, speak.STOP_SIGNAL)
        # SIGINFO where there is one; SIGWINCH, ignored by default, where not.
        self.assertEqual(vc_controller.CUT_SIGNAL, getattr(signal, "SIGINFO", signal.SIGWINCH))

    def test_a_stream_that_listens_is_asked_and_one_that_does_not_yet_goes_on(self):
        out = self.run_py(
            "import os, signal, time\n"
            "from voice_companion import speak\n"
            "os.kill(os.getpid(), speak.STOP_SIGNAL)\n"  # before it listens: ignored, and lost
            "time.sleep(0.1)\n"
            "print(bool(speak._stop))\n"
            "speak.listen_for_stop()\n"
            "os.kill(os.getpid(), speak.STOP_SIGNAL)\n"
            "time.sleep(0.1)\n"
            "print(bool(speak._stop))\n")
        self.assertEqual(out.split(), ["False", "True"])


class SwitchAnnounceTest(PriorityCase):
    """The switch says which way it went: "VC off." before the master switch goes off, "VC on." after."""

    def disabled_path(self):
        return os.path.join(self.dir, "home", "disabled")

    def test_off_says_voice_off_and_the_switch_goes_off_only_after_it(self):
        self.add("f", "One sentence.")
        wait_for(self.say_log, "One sentence.")
        self.request({"cmd": "off"})
        self.quiet()
        self.assertTrue(wait_until(lambda: os.path.exists(self.disabled_path()), timeout=5))
        self.assertIn("VC off.", self.said())

    def test_on_says_voice_on(self):
        os.makedirs(os.path.dirname(self.disabled_path()), exist_ok=True)
        open(self.disabled_path(), "w").close()
        self.request({"cmd": "on"})
        self.quiet()
        self.assertIn("VC on.", self.said())
        self.assertFalse(os.path.exists(self.disabled_path()))


if __name__ == "__main__":
    unittest.main()
