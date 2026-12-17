#!/usr/bin/env python3
"""Kinds and priorities while the list plays: a replay, a run, a hold, a double press, and hush.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from priorities_support import CUT, PriorityCase  # noqa: E402
from playback_support import wait_for, wait_until  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()

if sys.platform == "win32":  # skipped on Windows, for the reason given
    import unittest as _win_unittest
    _win_skip = _win_unittest.skip("needs a POSIX shell (the voice stand-ins are /bin/sh scripts) and POSIX signals")
    for _win_name, _win_value in list(globals().items()):
        if (isinstance(_win_value, type) and issubclass(_win_value, _win_unittest.TestCase)
                and _win_value is not _win_unittest.TestCase):
            globals()[_win_name] = _win_skip(_win_value)
