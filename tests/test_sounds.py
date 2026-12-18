#!/usr/bin/env python3
"""The three short sounds of the engine: each is asked for exactly when it should be, and never otherwise.

  arrived  something came for the listener, and waits because another controller has the voice
  end      the text that a reader front end handed over through the bridge has ended; the front end asks for it
  nothing  Play was pressed, and there is nothing to read

The controllers play them through the player of the chime (controller.SOUND_PLAYER). Here that
player is a stand-in that writes down the name of the sound it was asked for, and plays nothing:
no test makes a sound. Where it matters what came before and after a sound, the stand-in writes
the name into the log of the stand-in voice too, in brackets.
"""
import importlib.util
import json
import os
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from bridge_support import FINISHED, TEXTS, append, read as read_batch, spoke, stopped  # noqa: E402
from voices_support import BridgeVoiceCase, VOICE, VoicesCase, read, wait_until  # noqa: E402
from test_pings import PingCase, ReaderKeyCase  # noqa: E402
from playback_support import wait_for  # noqa: E402
from voice_companion import controller as vc_controller  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the script
# that makes the sounds, and the sounds.
REACHES = ["scripts/make_sounds.py", "voice_companion/sounds"]

# A stand-in for the player of a short sound. Its last word is the file it was asked to play: the name of
# that file, without its ending, goes into VC_SOUND_LOG, and with VC_SOUND_SAID into the log of the voice.
SOUND_STUB = """#!/bin/sh
for last; do :; done
name=$(basename "$last")
name=${name%.*}
printf '%s\\n' "$name" >> "$VC_SOUND_LOG"
if [ -n "$VC_SOUND_SAID" ]; then
    printf '(%s)\\n' "$name" >> "$VC_SAY_LOG"
fi
"""


def sounds(path):
    """The names of the sounds a stand-in player was asked for, in order."""
    return [line for line in read(path).split("\n") if line]


class SoundsOfControllers:
    """For a ControllerCase: its controller plays through the stand-in. Mixed in before the case."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.sound_log = os.path.join(folder.name, "sound.log")
        support.write_executable(os.path.join(folder.name, "sound-stub"), SOUND_STUB)
        self.EXTRA_ENV = dict(type(self).EXTRA_ENV, VC_SOUND=os.path.join(folder.name, "sound-stub"),
                              VC_SOUND_LOG=self.sound_log)
        super().setUp()

    def heard(self):
        return sounds(self.sound_log)

    def assert_heard(self, *names, within=5.0):
        """These sounds were asked for, in this order, and after a moment still no other."""
        wanted = list(names)
        self.assertTrue(wait_until(lambda: self.heard() == wanted, within), "heard %s, not %s" % (self.heard(), wanted))
        time.sleep(0.4)
        self.assertEqual(self.heard(), wanted)


class HeardCase(VoicesCase):
    """Controllers that share a home, with the stand-in player: what they say and what they sound is one list."""

    def more_env(self):
        self.sound_log = os.path.join(self.dir, "sound.log")
        support.write_executable(os.path.join(self.dir, "sound-stub"), SOUND_STUB)
        return {"VC_SOUND": os.path.join(self.dir, "sound-stub"), "VC_SOUND_LOG": self.sound_log, "VC_SOUND_SAID": "1"}

    def heard(self):
        return sounds(self.sound_log)


class ArrivedTest(HeardCase):
    """Something came for the listener and must wait, because another controller has the voice."""

    def reading(self):
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")

    def test_a_ping_that_must_wait_gives_the_sound_at_once_and_its_words_when_the_reading_ends(self):
        self.reading()
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.wait_said("The app reads this.", "(arrived)")
        time.sleep(0.8)  # it waits, and asks for the voice again and again: the sound is not given again
        self.assertEqual(self.heard(), ["arrived"])
        self.quiet()
        self.assertEqual(self.said(), ["The app reads this.", "(arrived)", "It goes on.", "Alpha replied: done."])

    def test_its_words_come_when_the_reading_is_paused(self):
        self.reading()
        self.add("two", "g", "Alpha replied: done.", "ping")
        self.wait_said("The app reads this.", "(arrived)")
        self.request("one", {"cmd": "pause"})
        self.wait_said("The app reads this.", "(arrived)", "Alpha replied: done.")
        self.assertEqual(self.heard(), ["arrived"])

    def test_each_reading_that_comes_to_wait_gives_it_and_one_that_takes_the_place_of_another_gives_none(self):
        self.reading()
        self.add("two", "a1", "Alpha replied: one.", "ping", sender="alpha")
        self.assertTrue(wait_until(lambda: self.heard() == ["arrived"], 5))
        time.sleep(0.2)  # a sound is never given while another one still plays
        self.add("two", "a2", "Alpha replied: two.", "ping", sender="alpha")  # in the place of its first ping
        self.add("two", "u1", "A first update.", "update")
        self.assertTrue(wait_until(lambda: self.heard() == ["arrived", "arrived"], 5), self.heard())
        time.sleep(0.2)
        self.add("two", "u2", "A newer update.", "update")  # in the place of the update that waited
        time.sleep(0.2)
        self.add("two", "b", "Beta replied: done.", "ping", sender="beta")
        self.assertTrue(wait_until(lambda: self.heard() == ["arrived"] * 3, 5), self.heard())
        time.sleep(0.5)
        self.assertEqual(self.heard(), ["arrived"] * 3)
        self.assertEqual(self.status("two")["queue"], 3)

    def test_what_can_start_or_waits_for_a_reading_of_its_own_controller_gives_none(self):
        self.add("two", "g", "Alpha replied: done.", "ping")  # nothing sounds anywhere: it is said at once
        self.wait_said("Alpha replied: done.")
        self.add("two", "f", "A reply behind it.")  # it waits for its own controller, as it always did
        self.request("two", {"cmd": "pause"})
        self.add("two", "p", "A prompt line.", "prompt")  # paused here: it waits for the listener, not for a voice
        time.sleep(0.6)
        self.assertEqual(self.heard(), [])

    def test_what_the_listener_asked_for_gives_none(self):
        self.reading()
        self.add("two", "now", "Read this now.", take=True)
        self.wait_said("The app reads this.", "Read this now.")
        time.sleep(0.5)
        self.assertEqual(self.heard(), [])

    def test_a_step_that_is_turned_away_gives_none(self):
        self.reading()
        self.assertFalse(self.add("two", "s", "Running the tests.", "step")["added"])
        time.sleep(0.5)
        self.assertEqual(self.heard(), [])


class ArrivedBeatTest(HeardCase):
    EXTRA_ENV = {"VC_VOICE_BEAT": "1.0"}  # the beat between two voices, long enough to come in

    def test_what_comes_in_the_beat_after_the_voice_was_let_go_gives_none(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        self.add("two", "a", "Alpha replied: done.", "ping", sender="alpha")
        self.wait_said("The app reads this.", "(arrived)")
        self.request("one", {"cmd": "interrupt"})
        time.sleep(0.4)  # nobody has the voice now: what waited starts in a moment
        answer = self.add("two", "b", "Beta replied: done.", "ping", sender="beta")
        self.assertEqual(answer["queued"], 2)
        self.wait_said("The app reads this.", "(arrived)", "Alpha replied: done.")
        self.quiet()
        self.assertEqual(self.said(), ["The app reads this.", "(arrived)", "Alpha replied: done.", "Beta replied: done."])
        self.assertEqual(self.heard(), ["arrived"])

    def test_what_comes_after_a_wait_that_was_dropped_gives_none(self):
        self.add("one", "r", "The app reads this.")
        self.wait_said("The app reads this.")
        self.add("two", "a", "Alpha replied: done.", "ping", sender="alpha")
        self.wait_said("The app reads this.", "(arrived)")
        self.request("two", {"cmd": "interrupt"})  # what waited is dropped
        self.quiet()
        self.add("two", "b", "Beta replied: done.", "ping", sender="beta")  # the voice is free: it is said at once
        self.wait_said("The app reads this.", "(arrived)", "Beta replied: done.", timeout=0.8)
        self.assertEqual(self.heard(), ["arrived"])


class ArrivedMicTest(HeardCase):
    EXTRA_ENV = {"VC_MIC_FIRST_LOOK": "0"}  # a microphone in use is found at once

    def test_nothing_is_taken_and_no_sound_is_given_while_a_microphone_is_in_use(self):
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        with open(os.path.join(self.dir, "mic.txt"), "w", encoding="utf-8") as handle:
            handle.write("input running\n")
        answer = self.add("two", "g", "Alpha replied: done.", "ping")
        self.assertEqual((answer["added"], answer.get("why")), (False, "held"))
        time.sleep(0.5)
        self.assertEqual(self.heard(), [])


class ArrivedOffTest(HeardCase):
    def test_no_sound_while_the_voice_is_off(self):
        self.add("one", "r", "The app reads this. It goes on.")
        self.wait_said("The app reads this.")
        with open(os.path.join(self.home, "disabled"), "w", encoding="utf-8"):
            pass
        self.assertFalse(self.add("two", "g", "Alpha replied: done.", "ping")["ok"])
        time.sleep(0.5)
        self.assertEqual(self.heard(), [])


class ArrivedForReadersReadingTest(HeardCase):
    """A reply of the owner's session, an update or a ping that arrives while a reader's reading sounds waits
    for the voice in its own controller and gives the arrival sound, once for each reading that comes."""

    def setUp(self):
        super().setUp()
        self.start("vc-say")

    def page(self):
        self.python("from voice_companion import ownership", "ownership.is_owner('one', '/work/alpha')")
        self.add("vc-say", "r", "The page reads this. It goes on.", by="reader")
        self.wait_said("The page reads this.")

    def test_a_reply_of_the_owner_s_waits_for_the_reading_sounds_arrived_and_is_said_when_it_ends(self):
        self.page()
        answer = self.add("one", "f", "A reply of the owner.")
        self.assertEqual(answer.get("voice"), "elsewhere")
        self.wait_said("The page reads this.", "(arrived)")  # the sound, at once, from the owner's controller
        self.quiet(sessions=("one", "vc-say"))
        self.assertEqual(self.said(), ["The page reads this.", "(arrived)", "It goes on.", "A reply of the owner."])
        self.assertEqual(self.heard(), ["arrived"])
        # It is in its own session's list, where Previous reaches it.
        self.request("one", {"cmd": "previous"})
        self.wait_said("The page reads this.", "(arrived)", "It goes on.", "A reply of the owner.",
                       "A reply of the owner.")

    def said_when(self, way):
        self.page()
        answer = self.add("one", "f", "A reply of the owner.")
        self.assertEqual(answer.get("voice"), "elsewhere")
        self.wait_said("The page reads this.", "(arrived)")
        self.request("vc-say", {"cmd": way})
        self.quiet(sessions=("one", "vc-say"))
        self.assertEqual(self.said(), ["The page reads this.", "(arrived)", "A reply of the owner."])

    def test_it_is_said_when_the_reading_is_paused(self):
        self.said_when("pause")

    def test_it_is_said_when_the_reading_is_stopped(self):
        self.said_when("interrupt")

    def test_each_arrival_that_waits_gives_the_sound_and_a_newer_one_takes_the_place_of_the_older(self):
        self.page()
        self.add("one", "g1", "Alpha replied: one.", "ping", sender="alpha")
        self.assertTrue(wait_until(lambda: self.heard() == ["arrived"], 5), self.heard())
        time.sleep(0.2)
        self.add("one", "g2", "Alpha replied: two.", "ping", sender="alpha")  # takes the place of g1: no sound
        self.add("one", "u1", "A first update.", "update")
        self.assertTrue(wait_until(lambda: self.heard() == ["arrived", "arrived"], 5), self.heard())
        time.sleep(0.2)
        self.add("one", "u2", "A newer update.", "update")  # takes the place of u1: no sound
        self.quiet(sessions=("one", "vc-say"))
        self.assertEqual(self.said(), ["The page reads this.", "(arrived)", "(arrived)", "It goes on.",
                                       "Alpha replied: two.", "A newer update."])
        self.assertEqual(self.heard(), ["arrived", "arrived"])


class ArrivedOwnerControllerStartsTest(HeardCase):
    """The owner's controller is not running when the reply arrives. The arrival starts it, it finds the
    voice with the reader's reading in another controller, and it gives the arrival sound."""

    SESSIONS = ("vc-say",)

    def test_a_reply_that_starts_the_owners_controller_waits_and_gives_the_sound(self):
        self.python("from voice_companion import ownership", "ownership.is_owner('one', '/work/alpha')")
        self.add("vc-say", "r", "The page reads this. It goes on.", by="reader")
        self.wait_said("The page reads this.")
        answer = self.python("from voice_companion import client",
                             "print(client.enqueue('one', 'A reply of the owner.', 'f', 'Samantha (English (US))', 204)"
                             ".get('voice'))")
        self.assertEqual(answer.stdout.strip(), "elsewhere")
        self.wait_said("The page reads this.", "(arrived)")
        self.assertTrue(os.path.exists(os.path.join(self.home, "control", "one.pid")))
        self.quiet(sessions=("vc-say", "one"))
        self.assertEqual(self.said(), ["The page reads this.", "(arrived)", "It goes on.", "A reply of the owner."])


class EndCase(BridgeVoiceCase):
    """The bridge beside other controllers, with the stand-in player."""

    def setUp(self):
        super().setUp()
        self.sound_log = os.path.join(self.dir, "sound.log")
        support.write_executable(os.path.join(self.dir, "sound-stub"), SOUND_STUB)
        # The voice is kept long for a batch that may still come: the sound of the end is what lets it go.
        self.env.update({"VC_SOUND": os.path.join(self.dir, "sound-stub"), "VC_SOUND_LOG": self.sound_log,
                         "VC_SOUND_SAID": "1", "VC_VOICE_KEEP": "3"})

    def heard(self):
        return sounds(self.sound_log)


class EndTest(EndCase):
    """The text that a reader front end handed over has ended: the front end asks for the sound, and the bridge never does."""

    SLEEP = "0.3"

    def test_a_reading_that_reaches_its_end_gives_no_sound_until_the_front_end_asks_for_it(self):
        front = self.start()
        front.send(read_batch(1, 0, 1, session="vc-say"))
        front.expect(spoke(0), spoke(1), FINISHED)
        front.quiet(1.0)
        self.assertEqual(self.heard(), [])  # the bridge cannot know that the text does not go on
        front.send({"cmd": "cue", "name": "end"})
        self.assertTrue(support.wait_until(lambda: self.heard() == ["end"], 5), self.heard())
        front.quiet(1.0)
        self.assertEqual(self.heard(), ["end"])
        self.assertEqual(self.spoken(), [TEXTS[0], TEXTS[1], "(end)"])

    def test_a_text_that_goes_on_with_a_read_right_after_finished_hears_no_sound_between_its_batches(self):
        front = self.start()
        front.send(read_batch(1, 0, session="vc-say"))
        front.expect(spoke(0), FINISHED)
        front.send(read_batch(2, 1, session="vc-say"))  # the voice outran the next batch
        front.expect(spoke(1), FINISHED)
        front.quiet(1.0)
        self.assertEqual(self.heard(), [])
        self.assertEqual(self.spoken(), [TEXTS[0], TEXTS[1]])

    def test_what_waited_in_another_controller_is_said_after_the_sound(self):
        self.session_with_a_reply_read()
        front = self.start()
        front.send(read_batch(1, 0, session="vc-say"))
        front.expect(spoke(0))
        # The controller says a sentence has begun when it starts the voice; the stand-in voice writes its
        # line a moment later, and on a slow machine the stand-in sound would write its own line first.
        self.wait_spoken(TEXTS[0])
        self.other_reading("g", "Alpha replied: done.", kind="ping", session="s-one")
        front.send(append(2, 1))
        front.expect(spoke(1), FINISHED)
        front.send({"cmd": "cue", "name": "end"})
        self.wait_spoken("Alpha replied: done.")
        self.assertEqual(self.spoken(), ["A first reply.", TEXTS[0], "(arrived)", TEXTS[1], "(end)",
                                         "Alpha replied: done."])

    def test_a_reading_that_ended_is_not_brought_back_and_its_end_is_asked_for_once(self):
        front = self.start()
        front.send(read_batch(1, 0, 1, session="vc-say"))
        front.expect(spoke(0), spoke(1), FINISHED)
        front.send({"cmd": "cue", "name": "end"})
        self.assertTrue(support.wait_until(lambda: self.heard() == ["end"], 5), self.heard())
        self.control({"cmd": "previous", "at": time.time()})  # it left the list: nothing comes back
        front.quiet(0.8)
        self.assertEqual(self.spoken(), [TEXTS[0], TEXTS[1], "(end)"])
        self.assertEqual(self.heard(), ["end"])

    def test_no_sound_over_a_reading_that_has_begun_in_the_same_controller(self):
        # A front end that names no session of its own reads where the replies are read: one of them was
        # waiting, and begins as the reading ends. The sound would be over its first words.
        front = self.start()
        front.send(read_batch(1, 0))
        front.expect(spoke(0))
        self.other_reading("reply", "A reply that waits. It is long. It goes on. And on. And on. To its end.")
        front.expect(FINISHED)
        front.send({"cmd": "cue", "name": "end"})
        front.quiet(1.0)
        self.assertEqual(self.heard(), [])

    def test_a_read_with_nothing_to_say_gives_none(self):
        front = self.start()
        front.send({"cmd": "read", "batch": 1, "language": None, "sentences": [{"id": 1, "text": "---"}]})
        front.expect(FINISHED)
        front.quiet(0.8)
        self.assertEqual(self.heard(), [])


class BridgeNothingTest(EndCase):
    """The front end found nothing to read, or Play was pressed on its buttons with nothing to read."""

    SLEEP = "0.1"

    def controllers(self):
        control = os.path.join(self.home, "control")
        return [name for name in os.listdir(control) if name.endswith(".pid")] if os.path.isdir(control) else []

    def test_the_front_end_asks_for_the_sound_and_a_controller_is_started_to_play_it(self):
        front = self.start()
        front.send({"cmd": "cue", "name": "nothing"})
        self.assertTrue(support.wait_until(lambda: self.heard() == ["nothing"], 10), self.heard())
        front.quiet(0.6)  # a sound is no reading: there is nothing to tell
        self.assertEqual(self.controllers(), ["vc-say.pid"])
        front.send({"cmd": "cue", "name": "nothing"})  # and the one that runs now plays the next
        self.assertTrue(support.wait_until(lambda: self.heard() == ["nothing", "nothing"], 10), self.heard())

    def test_the_front_end_may_ask_for_the_end_sound_though_it_read_nothing_through_the_bridge(self):
        front = self.start()
        front.send({"cmd": "cue", "name": "end"})
        self.assertTrue(support.wait_until(lambda: self.heard() == ["end"], 10), self.heard())
        front.quiet(0.6)
        self.assertEqual(self.controllers(), ["vc-say.pid"])

    def test_no_other_sound_can_be_asked_for(self):
        front = self.start()
        for name in ("arrived", "tink", None):
            front.send({"cmd": "cue", "name": name})
            error = front.get()
            self.assertEqual((error["event"], error["cmd"]), ("error", "cue"), name)
        front.quiet(0.6)
        self.assertEqual((self.heard(), self.controllers()), ([], []))

    def test_no_sound_and_no_error_while_the_voice_is_off(self):
        os.makedirs(self.home, exist_ok=True)
        with open(os.path.join(self.home, "disabled"), "w", encoding="utf-8"):
            pass
        front = self.start()
        for name in ("nothing", "end"):
            front.send({"cmd": "cue", "name": name})
        front.quiet(0.8)
        self.assertEqual((self.heard(), self.controllers()), ([], []))

    def test_the_play_button_with_nothing_to_read_gives_the_sound(self):
        front = self.start()
        front.send({"cmd": "key", "name": "play"})
        self.assertTrue(support.wait_until(lambda: self.heard() == ["nothing"], 10), self.heard())
        front.quiet(0.5)

    def test_a_front_end_that_takes_play_is_asked_by_the_media_key_and_the_sound_comes_when_it_passes(self):
        front = self.start()
        front.send({"cmd": "hello", "client": "test", "keys": ["play"]})
        front.get()
        # Its own button is not handed back to it (protocol 10): it pressed it, so the sound comes at once.
        front.send({"cmd": "key", "name": "play"})
        self.assertTrue(support.wait_until(lambda: self.heard() == ["nothing"], 10), self.heard())
        front.quiet(0.5)  # no `play`
        self.control({"cmd": "toggle"})  # the media key asks it first
        front.expect({"event": "play"})
        self.assertEqual(self.heard(), ["nothing"])
        front.send({"cmd": "pass", "taken": False})  # nothing is selected
        self.assertTrue(support.wait_until(lambda: self.heard() == ["nothing", "nothing"], 10), self.heard())
        self.control({"cmd": "toggle"})
        front.expect({"event": "play"})
        front.send({"cmd": "pass", "taken": True})  # this time it reads its selection
        front.send(read_batch(1, 0, session="vc-say"))
        front.expect(spoke(0), FINISHED)
        front.quiet(0.6)
        # its text has ended, but the bridge does not say so by itself
        self.assertEqual(self.heard(), ["nothing", "nothing"])


class NoEndTest(EndCase):
    """Not after a stop, an interruption or a pause."""

    SLEEP = "30"  # a sentence lasts until something ends it

    def test_no_sound_after_a_stop_an_interruption_or_a_pause_or_when_another_reading_takes_the_voice(self):
        front = self.start()
        front.send(read_batch(1, 0, 1, session="vc-say"))
        front.expect(spoke(0))
        front.send({"cmd": "pause"})
        front.expect({"event": "paused"})
        front.quiet(1.0)
        front.send({"cmd": "stop"})
        front.expect(stopped("stop"))
        front.send(read_batch(2, 0, 1, session="vc-say"))
        front.expect(spoke(0))
        self.control({"cmd": "interrupt"})  # the listener's Stop key
        front.expect(stopped("interrupted"))
        front.send(read_batch(3, 0, 1, session="vc-say"))
        front.expect(spoke(0))
        done = subprocess.run(support.python(
            "from voice_companion import client",
            "client.enqueue('s-two', 'Someone else speaks now.', 'x', %r, 204, take=True)" % support.VOICE),
            env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        front.expect(stopped("replaced"))
        front.quiet(1.0)
        self.assertEqual(self.heard(), [])


class AgentEndTest(HeardCase):
    def test_a_reply_of_an_agent_that_ends_gives_no_sound(self):
        self.add("one", "f", "A reply of an agent. It ends by itself.")
        self.quiet()
        time.sleep(0.5)
        self.assertEqual(self.heard(), [])


class NothingTest(SoundsOfControllers, PingCase):
    """Play was pressed, and there is nothing to read."""

    def test_play_with_nothing_to_read_gives_the_sound(self):
        for number, key in enumerate(("resume", "toggle"), 1):
            self.request({"cmd": key})
            self.assert_heard(*["nothing"] * number)
            time.sleep(0.3)  # a sound is never given while another one still plays
        self.assertEqual(self.said(), [])

    def test_play_that_reads_the_reply_a_ping_announced_gives_none(self):
        self.ping("g", "Engine replied: done.", reply="The whole reply.")
        self.quiet()
        self.request({"cmd": "resume"})
        self.quiet()
        self.assertEqual(self.said(), ["Engine replied: done.", "The whole reply."])
        self.assert_heard()

    def test_play_that_pauses_or_continues_a_reading_gives_none(self):
        self.add("f", "One sentence. Two sentences.")
        wait_for(self.say_log, "One sentence.")
        self.request({"cmd": "resume"})  # it plays already
        self.request({"cmd": "toggle"})  # a pause
        self.assertTrue(self.request({"cmd": "status"})["paused"])
        self.request({"cmd": "toggle"})  # and on
        self.quiet()
        self.assert_heard()

    def test_a_front_end_may_ask_for_a_sound_by_name_and_for_no_other(self):
        self.assertEqual(self.request({"cmd": "cue", "name": "nothing"}), {"ok": True, "played": True})
        self.assert_heard("nothing")
        for name in ("tink", "", None, "../nothing"):
            self.assertFalse(self.request({"cmd": "cue", "name": name})["ok"], name)
        self.assert_heard("nothing")

    def test_no_sound_while_the_voice_is_off(self):
        with open(os.path.join(self.home_dir, "disabled"), "w", encoding="utf-8"):
            pass
        self.request({"cmd": "resume"})
        self.assertEqual(self.request({"cmd": "cue", "name": "nothing"}), {"ok": True, "played": False})
        self.assert_heard()


class NothingMicTest(SoundsOfControllers, PingCase):
    EXTRA_ENV = dict(PingCase.EXTRA_ENV, VC_MIC_FIRST_LOOK="0")

    def test_no_sound_while_a_microphone_is_in_use(self):
        with open(self.mic_file, "w", encoding="utf-8") as handle:
            handle.write("input running\n")
        self.request({"cmd": "resume"})
        self.assertEqual(self.request({"cmd": "cue", "name": "nothing"}), {"ok": True, "played": False})
        self.assertTrue(self.request({"cmd": "status"})["held"])
        self.assert_heard()
        os.unlink(self.mic_file)
        self.assertTrue(wait_until(lambda: not self.request({"cmd": "status"})["held"], 5))
        self.request({"cmd": "resume"})
        self.assert_heard("nothing")


class NothingReaderTest(SoundsOfControllers, ReaderKeyCase):
    """A reader front end that takes the Play key is asked first: the sound is for a key that it handed back."""

    def test_a_reader_that_passes_gives_the_sound_and_one_that_reads_gives_none(self):
        self.request({"cmd": "resume"})
        self.assertEqual(self.handed()["key"], "play")
        self.request({"cmd": "passed", "key": "play", "taken": True})  # it reads its selection
        self.assert_heard()
        self.request({"cmd": "toggle"})
        self.handed()
        self.request({"cmd": "passed", "key": "play"})  # nothing is selected
        self.assert_heard("nothing")

    def test_a_reader_that_does_not_answer_loses_the_press_and_the_sound_is_given_once(self):
        self.request({"cmd": "resume"})
        self.handed()
        self.assert_heard("nothing")  # after the short wait for its answer
        self.request({"cmd": "passed", "key": "play"})  # an answer that comes late adds nothing
        self.assert_heard("nothing")


class FilesTest(unittest.TestCase):
    """The three sounds are files of the package, made by scripts/make_sounds.py."""

    def script(self):
        spec = importlib.util.spec_from_file_location("make_sounds", os.path.join(ROOT, "scripts", "make_sounds.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def samples(self, path):
        with wave.open(path, "rb") as handle:
            self.assertEqual((handle.getnchannels(), handle.getsampwidth()), (1, 2), path)
            count, rate = handle.getnframes(), handle.getframerate()
            return list(struct.unpack("<%dh" % count, handle.readframes(count))), rate

    def test_each_sound_is_a_short_soft_file_of_the_package(self):
        self.assertEqual(vc_controller.SOUNDS, ("arrived", "end", "nothing"))
        found = {}
        for name in vc_controller.SOUNDS:
            values, rate = self.samples(os.path.join(vc_controller.SOUND_FOLDER, name + ".wav"))
            seconds = len(values) / float(rate)
            self.assertLess(seconds, 1.0, name)
            self.assertLessEqual(seconds, vc_controller.SOUND_SECONDS, name)  # as long as the voice is kept for it
            self.assertGreater(seconds, 0.1, name)
            peak = max(abs(value) for value in values) / 32767.0
            self.assertLess(peak, 0.3, name)  # soft
            self.assertGreater(peak, 0.05, name)  # and to be heard
            self.assertEqual((values[0], values[-1]), (0, 0), name)  # it comes in and goes out without a click
            found[name] = values
        self.assertEqual(len({tuple(values) for values in found.values()}), 3)  # one meaning each

    def test_the_script_makes_the_files_the_package_holds(self):
        script = self.script()
        self.assertEqual(sorted(script.SOUNDS), sorted(vc_controller.SOUNDS))
        with tempfile.TemporaryDirectory() as folder:
            for path in script.write(folder):
                made, rate = self.samples(path)
                kept, kept_rate = self.samples(os.path.join(vc_controller.SOUND_FOLDER, os.path.basename(path)))
                self.assertEqual((len(made), rate), (len(kept), kept_rate), path)
                # A sine may round the other way on another machine: never by more than one step.
                self.assertLessEqual(max(abs(a - b) for a, b in zip(made, kept)), 1, path)

    def test_a_copy_of_the_engine_takes_the_sounds_with_it(self):
        # install.sh and a plugin's pinned copy take the whole package folder: the files must be in it, and committed.
        listed = subprocess.run(["git", "-C", ROOT, "ls-files", "voice_companion/sounds"], capture_output=True, text=True)
        if listed.returncode != 0:
            self.skipTest("not a git checkout")
        self.assertEqual(sorted(listed.stdout.split()), ["voice_companion/sounds/%s.wav" % name
                                                         for name in sorted(vc_controller.SOUNDS)])


if __name__ == "__main__":
    unittest.main()

if sys.platform == "win32":  # skipped on Windows, for the reason given
    import unittest as _win_unittest
    _win_skip = _win_unittest.skip("needs a POSIX shell (the voice stand-ins are /bin/sh scripts) and POSIX signals")
    for _win_name, _win_value in list(globals().items()):
        if (isinstance(_win_value, type) and issubclass(_win_value, _win_unittest.TestCase)
                and _win_value is not _win_unittest.TestCase):
            globals()[_win_name] = _win_skip(_win_value)
