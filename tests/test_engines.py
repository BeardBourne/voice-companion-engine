#!/usr/bin/env python3
"""Optional speech engines: the voice table, the server and client, the installer.

A silent stand-in engine takes the place of a real model, so these tests need
no download and make no sound.
"""
import array
import hashlib
import importlib.util
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
import time
import unittest
import wave
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import standins  # noqa: E402
import support  # noqa: E402
from voice_companion import engines  # noqa: E402
from voice_companion.engines import install  # noqa: E402
from voice_companion.engines import server  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the engines' programs
# and their page.
REACHES = ["voice_companion", "docs/engines.md"]

PRELUDE = "import json, os, sys, time; sys.path.insert(0, %r)\nfrom voice_companion import engines, voices\n" % ROOT


class TableTest(unittest.TestCase):
    def test_ids(self):
        self.assertEqual(engines.split("kokoro:bf_emma"), ("kokoro", "bf_emma"))
        self.assertEqual(engines.split("Samantha (English (US))"), (None, "Samantha (English (US))"))
        self.assertEqual(engines.split("com.apple.siri.natural.en-GB-C")[0], None)
        self.assertEqual(engines.split("nosuch:voice")[0], None)

    def test_kokoro_voices(self):
        emma = engines.find("kokoro:bf_emma")
        self.assertEqual((emma["name"], emma["language"], emma["gender"]), ("Emma", "en-GB", "female"))
        self.assertEqual(engines.label("kokoro:bf_emma"), "Kokoro Emma (en-GB)")
        self.assertEqual(engines.language_of("kokoro:ef_dora"), "es-ES")
        self.assertEqual(engines.default_voice("kokoro", "en"), "kokoro:bf_emma")
        self.assertIsNone(engines.default_voice("kokoro", "ja"))
        offered = {row["id"] for row in engines.voices("kokoro")}
        self.assertIn("kokoro:af_heart", offered)
        # Japanese and Chinese voices exist but cannot be pronounced yet.
        self.assertNotIn("kokoro:jf_alpha", offered)
        self.assertEqual({row["language"] for row in engines.voices("kokoro", "en")}, {"en-US", "en-GB"})

    def test_every_listed_voice_has_a_pinned_file(self):
        files = install.kokoro_files()["files"]
        for voice in engines.KOKORO_VOICES:
            entry = files["voices/%s.bin" % voice]
            self.assertEqual(entry["size"], 522240, voice)
            self.assertRegex(entry["sha256"], r"^[0-9a-f]{64}$")
        self.assertRegex(files["onnx/model.onnx"]["sha256"], r"^[0-9a-f]{64}$")
        self.assertRegex(install.kokoro_files()["revision"], r"^[0-9a-f]{40}$")

    def test_check_explains_itself(self):
        ok, problem = engines.check("kokoro:bf_emmma")
        self.assertFalse(ok)
        self.assertIn("kokoro:bf_emma", problem)
        ok, problem = engines.check("kokoro:jf_alpha")
        self.assertFalse(ok)
        self.assertIn("cannot speak ja-JP yet", problem)

    def test_speed_follows_the_rate_setting(self):
        self.assertEqual(engines.speed("kokoro", 175), 1.0)
        self.assertAlmostEqual(engines.speed("kokoro", 204), 1.166, places=3)
        self.assertEqual(engines.speed("kokoro", 90), 0.6)
        self.assertEqual(engines.speed("kokoro", 400), 1.8)
        self.assertAlmostEqual(engines.speed("kokoro", "fast"), 1.166, places=3)


class ChunkTest(unittest.TestCase):
    """Parts are made quick to hear; how long a part may be is the engine's own measure."""

    CLAUSE = "the session check compared it again"

    def clause(self, count):
        return ", ".join([self.CLAUSE] * count) + "."

    def test_a_longer_limit_makes_fewer_parts(self):
        sentence = self.clause(12)
        with_default = server._parts(sentence)
        with_piper = server._parts(sentence, 400)
        self.assertGreater(len(with_default), len(with_piper))

    def test_a_tiny_part_rides_with_its_neighbour(self):
        # Past the limit, the last clause is a fragment of two words: it is made with the
        # clause before it instead of on its own.
        sentence = self.clause(9) + " ok."
        parts = server._parts(sentence)
        self.assertTrue(parts[-1].endswith("ok."), parts)
        self.assertGreater(server._spoken_length(parts[-1].rsplit(", the", 1)[0]), 0)
        # A first fragment joins the part after it.
        sentence = "ok, " + self.clause(9)
        parts = server._parts(sentence)
        self.assertTrue(parts[0].startswith("ok,"), parts)

    def test_each_engine_says_how_long_a_part_may_be(self):
        from voice_companion.engines import espeak, kokoro, piper_engine
        self.assertEqual(piper_engine.Piper.phrase_chars, 400)
        self.assertEqual(espeak.ESpeak.phrase_chars, 400)
        self.assertEqual(kokoro.Kokoro.phrase_chars, 220)


class PlanTest(unittest.TestCase):
    def test_a_short_pause_is_a_comma_and_a_long_one_splits_the_phrase(self):
        # A neural voice is never cut at a short pause (it sounds chopped): a comma stands there
        # and the voice breaks of its own accord. 450 ms and up stays real silence.
        text = ("[[slnc 200]] The check in [[slnc 300]] the session file [[slnc 300]] compared it. "
                "[[slnc 450]] The table shows 3 checks. [[slnc 600]]")
        self.assertEqual(server.plan(text), [
            ("say", "The check in, the session file, compared it."),
            ("pause", 450),
            ("say", "The table shows 3 checks."),
        ])

    def test_a_short_pause_beside_a_mark_needs_no_comma(self):
        # Where a comma, a stop or a colon already stands, the voice pauses already.
        self.assertEqual(server.plan("It works. [[slnc 200]] Next one."),
                         [("say", "It works. Next one.")])
        self.assertEqual(server.plan("Steps, [[slnc 250]] one. [[slnc 200]] Two."),
                         [("say", "Steps, one. Two.")])
        self.assertEqual(server.plan("1. [[slnc 250]] Migrate."), [("say", "1. Migrate.")])
        self.assertEqual(server.plan("Edit this [[slnc 300]] file."), [("say", "Edit this, file.")])

    def test_leading_pause_stays_and_nothing_is_said_for_nothing(self):
        self.assertEqual(server.plan("[[slnc 600]] Run it."), [("pause", 600), ("say", "Run it.")])
        self.assertEqual(server.plan(""), [])
        self.assertEqual(server.plan(" ... [[slnc 500]] "), [])

    def test_a_dash_between_two_figures_is_no_break(self):
        # A range or a subtraction is one phrase, as the renderer leaves it: it is not cut in two.
        for text in ("Pages 3 \u2013 5 of the book.", "From 2020 -- 2024 it grew.", "Q3 \u2014 Q4 is planned."):
            self.assertEqual(server.plan(text), [("say", text)], text)
        # A figure on one side only is a break, as a word is.
        self.assertEqual(server.plan("It works \u2014 3 tests pass."), [
            ("say", "It works,"), ("pause", server.DASH_PAUSE_MS), ("say", "3 tests pass.")])

    CHINESE_CLAUSE = "这个句子说了很多但是没有说出什么重要的事情"

    def test_a_long_chinese_or_japanese_sentence_is_cut_at_its_full_width_commas(self):
        # A wide character counts three against the limit, about the time it takes to say, and a
        # full-width comma ends a clause with no space after it. The pieces are the sentence as written.
        chinese = "\uff0c".join([self.CHINESE_CLAUSE] * 8) + "\u3002"
        japanese = "\u3001".join(["この文はかなり長く続きますがあまり多くを言いません"] * 8) + "\u3002"
        for sentence in (chinese, japanese):
            steps = server.plan(sentence)
            self.assertGreater(len(steps), 1, sentence)
            for kind, text in steps:
                self.assertEqual(kind, "say")
                self.assertLessEqual(3 * len(text), server.LONG_PHRASE, text)
            self.assertEqual("".join(text for _kind, text in steps), sentence)
        for short in ("这个句子很短，但是有逗号。", "短い文、ですが読点があります。"):
            self.assertEqual(server.plan(short), [("say", short)])

    def test_a_full_width_semicolon_or_colon_ends_a_clause_and_a_cut_adds_no_space(self):
        clause = self.CHINESE_CLAUSE
        sentence = clause + "\uff1b" + clause + "\uff1a" + clause + "\uff0c " + clause + "\u3002"
        self.assertEqual([text for _kind, text in server.plan(sentence)],
                         [clause + "\uff1b" + clause + "\uff1a" + clause + "\uff0c", clause + "\u3002"])

    def test_a_comma_inside_a_number_cuts_nothing(self):
        clause = "this clause goes on for a good while and says rather little"
        sentence = ", ".join([clause] * 3) + ", with 12,500 rows at 3,5 each and " + clause + "."
        pieces = [text for _kind, text in server.plan(sentence)]
        self.assertGreater(len(pieces), 1)
        self.assertEqual(" ".join(pieces), sentence)
        self.assertTrue(any("with 12,500 rows at 3,5 each" in piece for piece in pieces), pieces)


class ScaleTest(unittest.TestCase):
    def test_the_sound_of_a_quiet_request_is_scaled_sample_by_sample(self):
        import array
        pcm = array.array("f", [0.5, -0.5, 1.0, 0.0, -1.0]).tobytes()
        quiet = array.array("f")
        quiet.frombytes(server.scaled(pcm, 0.6))
        self.assertEqual([round(value, 4) for value in quiet], [0.3, -0.3, 0.6, 0.0, -0.6])
        self.assertEqual(server.scaled(pcm, 1.0), pcm)
        self.assertEqual(server.scaled(pcm, 2.0), pcm)  # never louder than the voice made it
        self.assertEqual(set(server.scaled(pcm, 0.0)), {0})
        self.assertEqual(server.scaled(b"", 0.5), b"")
        # A half sample at the end is dropped, not read as a number.
        self.assertEqual(len(server.scaled(pcm + b"\x01\x02", 0.5)), len(pcm))

    def test_the_command_of_an_engine_voice_carries_the_volume_only_when_asked(self):
        loud = engines.command("kokoro:bf_emma", 204, "en")
        self.assertNotIn("--volume", loud)
        quiet = engines.command("kokoro:bf_emma", 204, "en", 0.6)
        self.assertEqual(quiet[-2:], ["--volume", "0.60"])


class EngineCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.home = os.path.join(self.dir, "home")
        support.write_say(os.path.join(self.dir, support.SAY))
        self.env = support.env_for(self.dir)
        self.env.update({"VC_FAKE_ENGINE": "1", "VC_FAKE_ENGINE_CPS": "0.02", "VC_ENGINE_IDLE": "30",
                         "VC_ENGINE_RETIRE_QUIET": "0.6"})

    def tearDown(self):
        self.py(support.STOP_ENGINES)
        support.wait_unlinked(os.path.join(self.dir, "home", "engines"))
        support.stop_controllers(self.dir)
        self.tmp.cleanup()

    def py(self, code):
        done = subprocess.run([sys.executable, "-c", PRELUDE + code], capture_output=True, text=True,
                              env=self.env, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def speak(self, text, voice="fake:en", wait=True, volume=None):
        argv = json.loads(self.py("print(json.dumps(engines.command(%r, 204, 'en', %r)))" % (voice, volume)))
        proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                env=self.env)
        if wait:
            _out, errors = proc.communicate(text.encode("utf-8"), timeout=60)
            return proc.returncode, errors.decode("utf-8")
        proc.stdin.write(text.encode("utf-8"))
        proc.stdin.close()
        self.addCleanup(proc.stderr.close)
        return proc

    def status(self):
        return json.loads(self.py("print(json.dumps(engines.request('fake', {'cmd': 'status'})))"))


class PlayerReuseTest(unittest.TestCase):
    class _Sink:
        """Counts the outputs opened, so a test can see one serve a reading."""

        def __init__(self):
            self.opens = []
            self.closed = 0

        def open(self, rate, refresh=False):
            self.opens.append(rate)
            sink = self

            class Player(server._NullPlayer):
                def close(inner):
                    sink.closed += 1

            return Player(rate)

    def test_one_output_serves_a_reading_until_its_rate_changes(self):
        sink = self._Sink()
        engine = server.Server("fake", None, sink)
        first = engine._player(22050)
        first.finish()  # heard, not closed: the sentence after it follows
        self.assertIs(engine._player(22050), first)
        self.assertEqual(sink.opens, [22050])
        self.assertEqual(sink.closed, 0)
        self.assertIsNot(engine._player(24000), first)  # another rate needs its own
        self.assertEqual((sink.opens, sink.closed), ([22050, 24000], 1))
        engine._drop_player()
        self.assertEqual(sink.closed, 2)


class ServerTest(EngineCase):
    def test_speaks_and_prepares_the_next_sentence(self):
        code, errors = self.speak("First sentence here.\x1eThe sentence after it.")
        self.assertEqual((code, errors), (0, ""))
        self.assertEqual(self.status()["counts"]["synthesized"], 2)
        began = time.time()
        self.assertEqual(self.speak("The sentence after it.")[0], 0)
        counts = self.status()["counts"]
        self.assertEqual((counts["spoken"], counts["synthesized"], counts["from_cache"]), (2, 2, 1))
        self.assertLess(time.time() - began, 5)

    def test_ending_the_client_stops_the_sound(self):
        proc = self.speak("A long sentence that would take quite a while if it were allowed to play to the end. " * 3,
                          wait=False)
        self.assertTrue(support.wait_until(lambda: self.status()["speaking"]))
        proc.terminate()
        proc.wait(timeout=10)
        self.assertTrue(support.wait_until(lambda: not self.status()["speaking"]))
        self.assertEqual(self.status()["counts"]["stopped"], 1)

    def test_a_quiet_request_reaches_the_sound_output_at_a_lower_level(self):
        # The fake engine makes a steady tone at half scale and its sink says how loud it got.
        self.assertEqual(self.speak("A sentence at the usual level.")[0], 0)
        self.assertAlmostEqual(self.status()["level"], 0.5, places=3)
        self.assertEqual(self.speak("A cue, a little quieter.", volume=0.6)[0], 0)
        self.assertAlmostEqual(self.status()["level"], 0.3, places=3)
        self.assertEqual(self.speak("Back to the usual level.")[0], 0)
        self.assertAlmostEqual(self.status()["level"], 0.5, places=3)
        self.assertEqual(self.status()["counts"]["synthesized"], 3)

    def test_a_newer_request_takes_over(self):
        first = self.speak("A long sentence that would take quite a while if it were allowed to play. " * 3, wait=False)
        self.assertTrue(support.wait_until(lambda: self.status()["speaking"]))
        self.assertEqual(self.speak("Short one.")[0], 0)
        self.assertEqual(first.wait(timeout=10), 0)  # taken over, not failed
        self.assertEqual(self.status()["counts"]["stopped"], 1)

    def test_failure_is_reported_with_a_reason(self):
        code, errors = self.speak("BROKENENGINE sentence.")
        self.assertEqual(code, 4)
        self.assertIn("the test engine was asked to fail", errors)
        # The server lives on and the next sentence is spoken.
        self.assertEqual(self.speak("A healthy sentence.")[0], 0)

    def test_an_engine_that_is_not_installed_says_how_to_get_it(self):
        code, errors = self.speak("Hello.", voice="kokoro:bf_emma")
        self.assertEqual(code, 2)
        self.assertIn("vc setup kokoro", errors)

    def test_a_silent_connection_does_not_hold_the_server(self):
        out = self.py('''
import json, os, time
from voice_companion import engines, platforms
assert engines.start_server("fake")
sock, token = platforms.connect(engines.socket_path("fake"), timeout=2.0)
try:
    time.sleep(0.05)
    began = time.monotonic()
    answer = engines.request("fake", {"cmd": "status"}, timeout=3.0)
    elapsed = time.monotonic() - began
    silent_began = time.monotonic()
    sock.settimeout(2.0)
    while sock.recv(4096):
        pass
    released = time.monotonic() - silent_began
finally:
    sock.close()
print(json.dumps({"ok": answer.get("ok"), "elapsed": elapsed, "released": released}))
''')
        answer = json.loads(out)
        self.assertTrue(answer["ok"], answer)
        self.assertLess(answer["elapsed"], 0.3)
        self.assertLess(answer["released"], 0.5)

    def test_warm_starts_the_server_and_loads_the_model_without_waiting(self):
        began = time.time()
        self.assertEqual(self.py("print(engines.warm('fake:en'))"), "True")
        self.assertLess(time.time() - began, 3)
        self.assertTrue(support.wait_until(lambda: self.status()["loaded"]))
        # Warming a running server is a quick request, not a second server.
        pid = self.status()["pid"]
        self.assertEqual(self.py("print(engines.warm('fake:en'))"), "True")
        self.assertEqual(self.status()["pid"], pid)
        self.assertEqual(self.py("print(engines.warm('Samantha'), engines.warm('kokoro:bf_emma'))"), "False False")

    def test_retire_lets_the_server_leave(self):
        self.speak("Hello there.")
        self.py("engines.stop_all('retire')")
        # Asking whether it is still there must not keep it there.
        self.assertTrue(support.wait_until(lambda: self.py("print(engines.running('fake'))") == "False"))

    def test_a_retiring_server_finishes_the_reading_first(self):
        self.speak("The first sentence of a reading.")
        pid = self.status()["pid"]
        # The next sentence of the same reading follows at once, as the playback controller sends it: the same
        # server must read it. One process sends `retire` and then the two sentences, each as soon as the one
        # before it has been spoken: started as programs of their own (two for each sentence, the command and
        # its client) their start could outlast the quiet a retiring server waits for here (0.6 s), and the
        # server would leave between two sentences. Forced with a pause after `retire`: a new server, a new pid.
        out = self.py('''
def speak(text):
    answer = engines.request("fake", {"cmd": "speak", "text": text, "next": "", "voice": "en",
                                      "speed": engines.speed("fake", 204), "language": "en", "volume": 1.0},
                             timeout=60.0)
    return answer.get("ok"), engines.request("fake", {"cmd": "status"})["pid"]
engines.request("fake", {"cmd": "retire"})
pids = [speak("The second sentence."), speak("And the third one.")]
print(json.dumps({"pids": pids, "spoken": engines.request("fake", {"cmd": "status"})["counts"]["spoken"]}))
''')
        self.assertEqual(json.loads(out), {"pids": [[True, pid], [True, pid]], "spoken": 3})
        self.assertTrue(support.wait_until(lambda: self.py("print(engines.running('fake'))") == "False"))

    def test_phrases_of_one_sentence_are_made_in_the_order_they_are_heard(self):
        # Three phrases, each slow to make. The first must be made first:
        # nothing can be heard before it exists.
        self.env["VC_FAKE_ENGINE_DELAY"] = "0.25"
        self.env["VC_FAKE_ENGINE_CPS"] = "0.001"
        code, errors = self.speak("Alpha phrase. [[slnc 500]] Bravo phrase. [[slnc 500]] Charlie phrase.")
        self.assertEqual((code, errors), (0, ""))
        order = self.py("print(open(os.path.join(os.environ['VC_HOME'], 'engines', 'fake.made')).read())")
        self.assertEqual(order.split("|"), ["Alpha phrase.", "Bravo phrase.", "Charlie phrase."])

    def test_a_dash_between_two_parts_becomes_a_real_pause(self):
        self.assertEqual(server.plan("Noted \u2014 saving that to memory now."), [
            ("say", "Noted,"), ("pause", server.DASH_PAUSE_MS), ("say", "saving that to memory now.")])
        self.assertEqual(server.plan("It works -- mostly. Wait\u2014what?"), [
            ("say", "It works,"), ("pause", server.DASH_PAUSE_MS), ("say", "mostly. Wait,"),
            ("pause", server.DASH_PAUSE_MS), ("say", "what?")])
        # A range of numbers is not a break, and neither is a hyphen.
        self.assertEqual(server.plan("Pages 5\u201310 of the well-known book."),
                         [("say", "Pages 5\u201310 of the well-known book.")])

    def test_a_long_sentence_is_made_part_by_part(self):
        clause = "this clause goes on for a good while and says rather little"
        sentence = ", ".join([clause] * 6) + "."
        steps = server.plan(sentence)
        self.assertGreater(len(steps), 1)
        self.assertTrue(all(kind == "say" and len(text) <= server.LONG_PHRASE for kind, text in steps))
        self.assertEqual(" ".join(text for _kind, text in steps), sentence)

    def test_a_stopped_request_leaves_no_work_behind(self):
        self.env["VC_FAKE_ENGINE_DELAY"] = "0.4"
        long_text = " [[slnc 500]] ".join("Phrase number %d of many." % index for index in range(8))
        proc = self.speak(long_text, wait=False)
        time.sleep(0.3)
        proc.kill()
        proc.wait(timeout=5)
        self.assertTrue(support.wait_until(lambda: self.status()["queued"] == 0, timeout=3.0))
        # What was in the worker's hands may finish; the six others are never made.
        time.sleep(0.6)
        self.assertLessEqual(self.status()["counts"]["synthesized"], 2)

    def test_many_phrases_in_one_sentence_all_get_played(self):
        self.env["VC_FAKE_ENGINE_CPS"] = "0.0005"
        text = " [[slnc 400]] ".join("Item %d." % index for index in range(40))
        code, errors = self.speak(text)
        self.assertEqual((code, errors), (0, ""))


class VoiceChoiceTest(EngineCase):
    def test_an_engine_voice_may_be_the_voice_of_other_sessions(self):
        # Piper, Kokoro and eSpeak voices are chosen the same way: by their engine's name and the voice's own.
        out = self.py(
            "print(voices.for_others({}, 'fake:en', 'en'))\n"
            "print(voices.for_others({'es': 'fake:es'}, 'fake:en', 'es'))\n"
            "print(voices.resolve_voice('Test Voice', 'en', voices.for_others(None, 'fake:en', 'en')))\n"
            "print(voices.for_others(None, 'kokoro:bf_emma', 'en'))\n"  # an engine that is not installed
        ).splitlines()
        self.assertEqual(out, ["{'en': 'fake:en'}", "{'es': 'fake:es'}", "fake:en", "None"])

    def test_engine_voice_is_used_for_its_language_only(self):
        out = self.py(
            "print(voices.resolve_voice('fake:en', 'en'))\n"
            "print(voices.resolve_voice('fake:en', 'es') == 'fake:en')\n"
            "print(voices.resolve_voice('auto', 'es', {'es': 'fake:es'}))\n"
            "print(voices.label('fake:en'))\n"
            "print(voices.takes_lookahead(voices.speech_command('fake:en', 204, 'en')))\n"
            "print(voices.takes_lookahead(voices.speech_command('Test Voice', 204, 'en')))\n"
        ).splitlines()
        self.assertEqual(out, ["fake:en", "False", "fake:es", "Fake Test (en-US)", "True", "False"])

    def test_a_voice_whose_engine_is_gone_is_skipped(self):
        # Kokoro is not installed in this home: the setting must not break speech.
        out = self.py(
            "print(voices.resolve_voice('kokoro:bf_emma', 'en').startswith('kokoro:'))\n"
            "print(voices.check_voice('kokoro:bf_emma'))\n"
            "print(voices.check_voice('fake:en'))\n"
        ).splitlines()
        self.assertEqual(out[0], "False")
        self.assertIn("vc voice add kokoro:bf_emma", out[1])
        self.assertEqual(out[2], "(True, '')")


class ControllerTest(EngineCase):
    """The playback controller treats an engine voice like any other voice."""

    def enqueue(self, reading_id, text, voice="fake:en"):
        return self.py(
            "from voice_companion import client\n"
            "print(json.dumps(client.enqueue('s-engine', %r, %r, %r, 204)))" % (text, reading_id, voice))

    def history(self):
        rows = json.loads(self.py(
            "from voice_companion import client\n"
            "print(json.dumps(client.command('s-engine', 'history')))"))["history"]
        return {row["id"]: row["status"] for row in rows}

    def test_reading_is_played_sentence_by_sentence_with_lookahead(self):
        self.enqueue("a", "One sentence. Two sentences. Three sentences.")
        self.assertTrue(support.wait_until(lambda: self.history().get("a") == "played", timeout=15))
        counts = self.status()["counts"]
        self.assertEqual(counts["spoken"], 3)
        self.assertEqual(counts["synthesized"], 3)
        self.assertGreaterEqual(counts["from_cache"], 1)
        self.assertEqual(support.spoken(self.dir), [])  # no system voice was needed

    def test_interrupt_stops_the_engine(self):
        self.enqueue("a", "A long sentence that keeps going for quite a while so that it can be interrupted. " * 3)
        self.assertTrue(support.wait_until(lambda: self.status()["speaking"]))
        self.py("from voice_companion import client\nclient.command('s-engine', 'interrupt')")
        self.assertTrue(support.wait_until(lambda: not self.status()["speaking"]))
        self.assertEqual(self.history()["a"], "interrupted")

    def test_engine_failure_falls_back_to_a_system_voice(self):
        self.enqueue("bad", "BROKENENGINE sentence.")
        log = support.wait_for(os.path.join(self.dir, "say.log"), "BROKENENGINE sentence.")
        self.assertIn("Samantha", log)
        self.assertTrue(support.wait_until(lambda: self.history().get("bad") == "played"))


def archive_of(path, entries):
    """Write a tar.gz from (name, kind, link target or content) rows."""
    with tarfile.open(path, "w:gz") as tar:
        for name, kind, value in entries:
            info = tarfile.TarInfo(name)
            if kind == "file":
                info.size = len(value)
                tar.addfile(info, io.BytesIO(value))
            else:
                info.type = {"dir": tarfile.DIRTYPE, "symlink": tarfile.SYMTYPE, "hardlink": tarfile.LNKTYPE,
                             "fifo": tarfile.FIFOTYPE}[kind]
                info.mode = 0o755
                info.linkname = value or ""
                tar.addfile(info)
    return path


class InstallerTest(unittest.TestCase):
    def test_no_link_in_an_archive_leads_out_of_the_folder(self):
        tricks = {
            "a link chain that climbs out": [
                ("s1", "symlink", "."), ("s1/s2", "symlink", ".."), ("s1/s2/pwned.txt", "file", b"x")],
            "a hard link to a file outside": [
                ("a", "dir", None), ("a/b", "dir", None), ("a/b/h", "hardlink", "../../victim.txt"),
                ("a/b/h", "file", b"overwritten")],
            "a link to an absolute path": [("etc", "symlink", "/etc"), ("etc/hosts", "file", b"x")],
            "a link that points up": [("up", "symlink", "../outside")],
            "a device or pipe": [("pipe", "fifo", None)],
            "an absolute name": [("/tmp/abs.txt", "file", b"x")],
        }
        for what, entries in tricks.items():
            with tempfile.TemporaryDirectory() as tmp:
                victim = os.path.join(tmp, "victim.txt")
                with open(victim, "w") as handle:
                    handle.write("untouched")
                folder = os.path.join(tmp, "into")
                os.makedirs(folder)
                with self.assertRaises(install.SetupError, msg=what):
                    install._extract(archive_of(os.path.join(tmp, "t.tar.gz"), entries), folder)
                self.assertEqual(os.listdir(folder), [], what)
                self.assertEqual(os.listdir(tmp).count("pwned.txt"), 0, what)
                self.assertEqual(support.read(victim), "untouched", what)

    def test_an_honest_archive_with_links_unpacks(self):
        with tempfile.TemporaryDirectory() as tmp:
            entries = [("python", "dir", None), ("python/bin", "dir", None),
                       ("python/bin/python3.12", "file", b"#!binary"),
                       ("python/bin/python3", "symlink", "python3.12"),
                       ("python/lib", "dir", None), ("python/lib/libpython.dylib", "file", b"lib"),
                       ("python/bin/libpython.dylib", "symlink", "../lib/libpython.dylib"),
                       ("python/lib/same.dylib", "hardlink", "python/lib/libpython.dylib")]
            folder = os.path.join(tmp, "into")
            os.makedirs(folder)
            install._extract(archive_of(os.path.join(tmp, "t.tar.gz"), entries), folder)
            self.assertEqual(support.read(os.path.join(folder, "python", "bin", "python3")), "#!binary")
            self.assertEqual(support.read(os.path.join(folder, "python", "bin", "libpython.dylib")), "lib")
            self.assertEqual(support.read(os.path.join(folder, "python", "lib", "same.dylib")), "lib")

    def test_a_failed_reinstall_gives_the_old_engine_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "engines", "kokoro")
            os.makedirs(home)
            with open(os.path.join(home, "installed.json"), "w") as handle:
                handle.write("{}")
            with open(os.path.join(home, "marker"), "w") as handle:
                handle.write("the engine that works")

            def offline(*_args, **_kwargs):
                raise install.SetupError("Could not download: no network")

            patches = [mock.patch.object(engines, "ENGINES_DIR", os.path.join(tmp, "engines")),
                       mock.patch.object(engines, "installed", side_effect=lambda name: os.path.exists(
                           os.path.join(home, "installed.json"))),
                       mock.patch.object(engines, "stop_all"), mock.patch.object(install, "kokoro_supported"),
                       mock.patch.object(install, "_sound_ready"),  # a runner has no sound output; this is not its test
                       mock.patch.object(install, "fetch", side_effect=offline)]
            for patch in patches:
                patch.start()
                self.addCleanup(patch.stop)
            with self.assertRaises(install.SetupError) as raised:
                install.install_kokoro(say=lambda _line: None)
            self.assertIn("back in place", str(raised.exception))
            self.assertEqual(support.read(os.path.join(home, "marker")), "the engine that works")
            self.assertFalse(os.path.exists(home + ".before"))

    def test_remove_follows_a_link_to_another_disk(self):
        support.skip_without_links(self)
        with tempfile.TemporaryDirectory() as tmp:
            elsewhere = os.path.join(tmp, "other-disk", "kokoro")
            os.makedirs(elsewhere)
            with open(os.path.join(elsewhere, "model.onnx"), "w") as handle:
                handle.write("big")
            with open(os.path.join(elsewhere, "installed.json"), "w") as handle:
                handle.write('{"engine": "kokoro"}')  # recognisably the engine's own: followed
            os.makedirs(os.path.join(tmp, "engines"))
            home = os.path.join(tmp, "engines", "kokoro")
            os.symlink(elsewhere, home)
            lines = []
            with mock.patch.object(engines, "ENGINES_DIR", os.path.join(tmp, "engines")), \
                    mock.patch.object(engines, "stop_all"), \
                    mock.patch.object(install.state, "load_config", return_value={"voice": "auto", "voices": {}}):
                self.assertEqual(install.remove("kokoro", say=lines.append), 0)
            self.assertFalse(os.path.lexists(home))
            self.assertFalse(os.path.exists(elsewhere))
            self.assertIn("Removed", lines[-1])

    def test_plan_names_sources_and_sizes(self):
        lines = []
        self.assertEqual(install.install_kokoro(say=lines.append, dry_run=True), 0)
        text = "\n".join(lines)
        for word in ("github.com", "pypi.org", "huggingface.co", "Python 3.12", "the voice Emma"):
            self.assertIn(word, text)
        self.assertRegex(text, r"downloads about \d{3} MB")

    def test_packages_are_pinned_exactly(self):
        with open(install.KOKORO_REQUIREMENTS, encoding="utf-8") as handle:
            text = handle.read().replace("\\\n", " ")  # a package and its hashes are one entry
        rows = [row.strip() for row in text.splitlines() if row.strip() and not row.startswith("#")]
        self.assertGreater(len(rows), 50)
        for row in rows:
            self.assertTrue("==" in row or "#sha256=" in row, row)
            # pip refuses any file whose hash is not written here.
            self.assertRegex(row, r"(--hash=sha256:|#sha256=)[0-9a-f]{64}", row)
        joined = "\n".join(rows)
        for name in ("onnxruntime==", "misaki==", "spacy==", "sounddevice==", "numpy=="):
            self.assertIn(name, joined)
        self.assertNotIn("torch==", joined)  # a gigabyte nobody needs

    def test_download_is_kept_only_when_the_checksum_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source.bin")
            with open(source, "wb") as handle:
                handle.write(b"voice data")
            good = hashlib.sha256(b"voice data").hexdigest()
            target = os.path.join(tmp, "out", "file.bin")
            uri = pathlib.Path(source).as_uri()  # a file URL that names a Windows drive letter too
            self.assertEqual(install.fetch(uri, target, good), target)
            with open(target, "rb") as handle:
                self.assertEqual(handle.read(), b"voice data")
            other = os.path.join(tmp, "out", "other.bin")
            with self.assertRaises(install.SetupError) as raised:
                install.fetch(uri, other, "0" * 64)
            self.assertIn("not the expected file", str(raised.exception))
            self.assertFalse(os.path.exists(other))
            self.assertFalse(os.path.exists(other + ".part"))
            with self.assertRaises(install.SetupError):
                install.fetch(pathlib.Path(source + ".missing").as_uri(), other, good)

    def test_archive_cannot_write_outside_its_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = os.path.join(tmp, "evil.tar.gz")
            with tarfile.open(archive, "w:gz") as tar:
                info = tarfile.TarInfo("../escaped.txt")
                info.size = 4
                tar.addfile(info, io.BytesIO(b"oops"))
            folder = os.path.join(tmp, "into")
            os.makedirs(folder)
            with self.assertRaises(install.SetupError):
                install._extract(archive, folder)
            self.assertFalse(os.path.exists(os.path.join(tmp, "escaped.txt")))

    def test_unsupported_machine_gets_a_reason(self):
        answer = mock.Mock(stdout="0\n")
        with mock.patch.object(install.platform, "machine", return_value="x86_64"), \
                mock.patch.object(install.sys, "platform", "darwin"), \
                mock.patch.object(install.subprocess, "run", return_value=answer):
            with self.assertRaises(install.SetupError) as raised:
                install.kokoro_supported()
        self.assertIn("Apple silicon", str(raised.exception))

    def test_a_translated_terminal_on_apple_silicon_is_supported(self):
        # A terminal opened "using Rosetta" says it is an Intel machine.
        answer = mock.Mock(stdout="1\n")
        with mock.patch.object(install.platform, "machine", return_value="x86_64"), \
                mock.patch.object(install.platform, "mac_ver", return_value=("15.1", ("", "", ""), "x86_64")), \
                mock.patch.object(install.sys, "platform", "darwin"), \
                mock.patch.object(install.subprocess, "run", return_value=answer):
            install.kokoro_supported()


class RemoveTest(unittest.TestCase):
    """`vc setup NAME --remove`: the engine's files, its server alone, a reading in its voice and the settings that
    name its voices. Everything is in a temporary folder; the server, the controllers and the settings file are
    stand-ins, so nothing that runs is stopped and no real setting is written."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.engines_dir = os.path.join(tmp.name, "engines")
        self.home = os.path.join(self.engines_dir, "kokoro")
        for path, size in (("installed.json", 2), ("venv/bin/python3", 10), ("model/model.onnx", 3_000_000),
                           ("python/lib/libpython.dylib", 1000)):
            os.makedirs(os.path.dirname(os.path.join(self.home, path)), exist_ok=True)
            with open(os.path.join(self.home, path), "wb") as handle:
                handle.write(b"x" * size)
        os.makedirs(self.home + ".before")
        os.makedirs(os.path.join(self.engines_dir, "downloads"))
        os.makedirs(os.path.join(self.engines_dir, "piper", "voices"))  # the other engine, which stays
        with open(os.path.join(self.engines_dir, "kokoro.log"), "w") as handle:
            handle.write("ENGINE kokoro started")
        self.config = {"voice": "kokoro:bf_emma", "others_voices": {"en": "kokoro:am_adam"}, "rate": 204,
                       "voices": {"es": "kokoro:ef_dora", "en": "Samantha", "fr": "piper:x"}}
        self.saved = []
        self.lines = []
        self.events = []
        manifest = os.path.join(self.home, "installed.json")

        def stop(name, wait=engines.STOP_PATIENCE):
            self.events.append(("stop", name, os.path.exists(manifest)))
            return True

        def end(name):
            self.events.append(("end", name, os.path.exists(manifest)))
            return 1

        for patch in (mock.patch.object(engines, "ENGINES_DIR", self.engines_dir),
                      mock.patch.object(engines, "stop", side_effect=stop),
                      mock.patch.object(engines, "stop_all"),
                      mock.patch.object(install, "_end_its_reading", side_effect=end),
                      mock.patch.object(install.state, "load_config", side_effect=lambda: dict(self.config)),
                      mock.patch.object(install.state, "save_config", side_effect=self.saved.append)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_it_removes_that_engine_alone_and_says_what_it_freed(self):
        self.assertEqual(install.remove("kokoro", say=self.lines.append), 0)
        for gone in (self.home, self.home + ".before", os.path.join(self.engines_dir, "downloads"),
                     os.path.join(self.engines_dir, "kokoro.log")):
            self.assertFalse(os.path.lexists(gone), gone)
        self.assertTrue(os.path.isdir(os.path.join(self.engines_dir, "piper", "voices")))
        engines.stop_all.assert_not_called()  # the server of every other engine goes on
        # The record that it is installed went first: no sentence starts it again while the rest goes.
        self.assertEqual(self.events, [("end", "kokoro", False), ("stop", "kokoro", False)])
        text = "\n".join(self.lines)
        self.assertIn("The reading in a Kokoro voice ended.", text)
        self.assertIn("Stopped the Kokoro server.", text)
        self.assertRegex(text, r"Removed Kokoro and freed \d MB: deleted .*kokoro, .*kokoro\.before, .*downloads "
                               r"and .*kokoro\.log\.")

    def test_every_setting_that_names_one_of_its_voices_goes_back_to_auto(self):
        install.remove("kokoro", say=self.lines.append)
        self.assertEqual(self.saved, [{"voice": "auto", "others_voices": {},
                                       "voices": {"en": "Samantha", "fr": "piper:x"}}])
        self.assertEqual(self.lines[-1], "These settings named its voices and are auto again: voice, voice.es, "
                                         "others_voice.en.")

    def test_what_cannot_be_deleted_is_said_with_what_to_do(self):
        with mock.patch.object(install, "_remove_tree", return_value=False):
            self.assertEqual(install.remove("kokoro", say=self.lines.append), 1)
        self.assertIn("Kokoro could not be removed completely: %s is still there. Delete it by hand, then run "
                      "`vc setup kokoro --remove` again." % self.home, self.lines)

    def test_an_engine_that_is_not_there_still_takes_its_voices_out_of_the_settings(self):
        install._remove_tree(self.home)
        self.assertEqual(install.remove("kokoro", say=self.lines.append), 0)
        self.assertEqual(self.events, [])  # nothing to stop
        self.assertEqual(self.lines[0], "Kokoro is not installed.")
        self.assertIn("Deleted what a setup of it had left", self.lines[1])
        self.assertEqual(self.saved[0]["voice"], "auto")

    def test_a_dry_run_changes_nothing(self):
        self.assertEqual(install.remove("kokoro", say=self.lines.append, dry_run=True), 0)
        self.assertTrue(os.path.exists(os.path.join(self.home, "installed.json")))
        self.assertEqual((self.events, self.saved), ([], []))
        self.assertTrue(self.lines[0].startswith("Would stop the Kokoro server, delete %s" % self.home), self.lines)

    def test_disk_is_counted_once_for_a_file_with_two_names(self):
        model = os.path.join(self.home, "model", "model.onnx")
        os.link(model, os.path.join(self.home, "model", "again.onnx"))
        alone = install.disk_bytes(model)
        self.assertGreaterEqual(alone, 3_000_000)
        self.assertLess(install.disk_bytes(self.home), 2 * alone)
        self.assertEqual(install.disk_bytes(os.path.join(self.home, "nothing")), 0)
        self.assertEqual((install.space(1_234_000_000), install.space(431_218_227), install.space(4096)),
                         ("1.2 GB", "431 MB", "less than 1 MB"))


class RemoveLinkTest(unittest.TestCase):
    """A removal deletes through a link only the engine's own folder; any other link goes alone, and what it leads to
    stays. Temporary folders only; the server, the controllers and the settings are stand-ins."""

    def setUp(self):
        support.skip_without_links(self)  # every test here makes links
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)  # the paths a link leads to are said in full
        self.engines_dir = os.path.join(self.root, "engines")
        os.makedirs(self.engines_dir)
        self.home = os.path.join(self.engines_dir, "kokoro")
        self.lines, self.saved = [], []
        for patch in (mock.patch.object(engines, "ENGINES_DIR", self.engines_dir),
                      mock.patch.object(engines, "stop", return_value=None),
                      mock.patch.object(install, "_end_its_reading", return_value=0),
                      mock.patch.object(install.state, "load_config", return_value={"voice": "auto", "voices": {}}),
                      mock.patch.object(install.state, "save_config", side_effect=self.saved.append)):
            patch.start()
            self.addCleanup(patch.stop)

    def folder(self, name, files):
        path = os.path.join(self.root, *name.split("/"))  # a path of this system, not a typed one
        os.makedirs(path, exist_ok=True)
        for relative, content in files.items():
            os.makedirs(os.path.dirname(os.path.join(path, relative)), exist_ok=True)
            with open(os.path.join(path, relative), "w") as handle:
                handle.write(content)
        return path

    def test_a_link_to_the_engines_own_folder_goes_with_it_even_where_only_its_record_said_so(self):
        # An engine moved to another disk, with nothing but its record to show it (as eSpeak's folder has): judged
        # before the record is deleted.
        target = self.folder("other-disk/kokoro", {"installed.json": '{"engine": "kokoro"}',
                                                   "model/model.onnx": "x" * 2_000_000})
        os.symlink(target, self.home)
        self.assertGreaterEqual(install.removal_bytes("kokoro"), 2_000_000)
        self.assertEqual(install.remove("kokoro", say=self.lines.append), 0)
        self.assertFalse(os.path.lexists(self.home))
        self.assertFalse(os.path.exists(target))
        self.assertIn("deleted %s and the folder it led to, %s." % (self.home, target), self.lines[-1])

    def test_a_link_to_a_folder_with_the_installers_runtime_goes_with_it(self):
        target = self.folder("elsewhere/kokoro", {"python/bin/python3": "", "model/model.onnx": "x"})
        os.symlink(target, self.home)
        self.assertEqual(install.remove("kokoro", say=self.lines.append), 0)
        self.assertFalse(os.path.exists(target))

    def test_a_link_to_any_other_folder_goes_alone_and_the_folder_and_its_files_stay(self):
        cases = ({"keep.txt": "mine"},                                         # a folder of the user's
                 {"keep.txt": "mine", "installed.json": '{"engine": "piper"}'},  # another engine's
                 {"keep.txt": "mine", "venv/bin/python3": ""})                   # a project with an environment
        for number, files in enumerate(cases):
            with self.subTest(files=sorted(files)):
                target = self.folder("mine-%d" % number, files)
                os.symlink(target, self.home)
                self.assertEqual(install.removal_bytes("kokoro"), 0)  # what stays is not counted as freed
                self.lines.clear()
                self.assertEqual(install.remove("kokoro", say=self.lines.append), 0)
                self.assertFalse(os.path.lexists(self.home))
                self.assertEqual(support.read(os.path.join(target, "keep.txt")), "mine")
                if "installed.json" in files:
                    self.assertTrue(os.path.exists(os.path.join(target, "installed.json")))  # nor is its record deleted
                self.assertEqual(self.lines[0], "Removed Kokoro.")
                self.assertIn("Took away the link %s. The folder it led to, %s, is not recognisably Kokoro's own, so "
                              "it stays: delete it yourself if you no longer need it." % (self.home, target), self.lines)

    def test_a_link_in_place_of_downloads_the_engine_set_aside_or_the_log_goes_alone(self):
        self.folder("engines/kokoro", {"installed.json": '{"engine": "kokoro"}', "model/model.onnx": "x"})
        downloads = self.folder("Downloads", {"keep.txt": "mine"})
        before = self.folder("old", {"installed.json": '{"engine": "kokoro"}', "keep.txt": "mine"})  # even an engine's
        log = os.path.join(self.root, "my.log")
        with open(log, "w") as handle:
            handle.write("mine")
        links = {os.path.join(self.engines_dir, "downloads"): downloads, self.home + ".before": before,
                 os.path.join(self.engines_dir, "kokoro.log"): log}
        for link, target in links.items():
            os.symlink(target, link)
        self.assertLess(install.removal_bytes("kokoro"), 1_000_000)  # nothing behind the links is counted
        self.assertEqual(install.remove("kokoro", say=self.lines.append), 0)
        self.assertFalse(os.path.exists(self.home))
        for link, target in links.items():
            self.assertFalse(os.path.lexists(link), link)
            self.assertIn("Took away the link %s; what it led to, %s, stays." % (link, target), self.lines)
        for kept in (os.path.join(downloads, "keep.txt"), os.path.join(before, "keep.txt"), log):
            self.assertEqual(support.read(kept), "mine")
        self.assertTrue(os.path.exists(os.path.join(before, "installed.json")))

    def test_a_dry_run_names_the_link_it_would_take_away_and_counts_nothing_behind_it(self):
        target = self.folder("mine", {"keep.txt": "x" * 3_000_000})
        os.symlink(target, self.home)
        self.assertEqual(install.remove("kokoro", say=self.lines.append, dry_run=True), 0)
        self.assertEqual(self.lines, ["Would stop the Kokoro server and set back to auto the settings that name its voices.",
                                      "Would take away the link %s, and keep what it leads to, %s." % (self.home, target)])
        self.assertTrue(os.path.islink(self.home))

    def test_disk_follows_a_link_only_when_asked_and_the_installer_deletes_through_one_only_an_engines_folder(self):
        target = self.folder("mine", {"keep.txt": "x" * 2_000_000})
        link = os.path.join(self.root, "link")
        os.symlink(target, link)
        self.assertEqual(install.disk_bytes(link), 0)
        self.assertGreaterEqual(install.disk_bytes(link, follow=True), 2_000_000)
        self.assertTrue(install._remove_tree(link))  # as the installer calls it: judged now
        self.assertTrue(os.path.exists(os.path.join(target, "keep.txt")))
        engine = self.folder("engine", {"python/bin/python3": ""})
        os.symlink(engine, link)
        self.assertTrue(install._remove_tree(link))
        self.assertFalse(os.path.exists(engine))


class EndItsReadingTest(unittest.TestCase):
    """A reading that sounds in the engine being removed ends as a front end ends its own (controller.end)."""

    def test_the_controller_that_plays_ends_that_reading_and_no_other(self):
        from voice_companion import client
        sent = []

        def command(key, cmd, **kwargs):
            sent.append((key, cmd, kwargs))
            if cmd == "status":
                return {"ok": True, "playing": key == "a", "current": {"id": "r-" + key}}
            return {"ok": True}

        with mock.patch.object(engines, "request", return_value={"ok": True, "speaking": True}), \
                mock.patch.object(client, "live_sessions", return_value=["a", "b"]), \
                mock.patch.object(client, "command", side_effect=command):
            self.assertEqual(install._end_its_reading("kokoro"), 1)
        self.assertIn(("a", "end", {"readings": ["r-a"]}), sent)
        self.assertNotIn("end", [cmd for key, cmd, _kwargs in sent if key == "b"])

    def test_an_engine_that_is_not_speaking_ends_nothing(self):
        from voice_companion import client
        with mock.patch.object(engines, "request", return_value={"ok": True, "speaking": False}), \
                mock.patch.object(client, "live_sessions") as asked:
            self.assertEqual(install._end_its_reading("kokoro"), 0)
        asked.assert_not_called()
        with mock.patch.object(engines, "request", side_effect=OSError("no server")):
            self.assertEqual(install._end_its_reading("kokoro"), 0)


class TermsTest(unittest.TestCase):
    """What a setup downloads, from where and under which licence: one table, said before a download."""

    def test_each_part_names_its_source_and_a_licence_or_the_page_to_read_it(self):
        for name in ("kokoro", "piper"):
            parts = engines.terms(name)
            self.assertGreaterEqual(len(parts), 4)
            for part in parts:
                self.assertTrue(part["license"] or part["page"], part)
                self.assertTrue(part["line"].endswith("."), part)
                self.assertIn(", from %s: " % part["from"], part["line"])
                if not part["license"]:
                    self.assertIn("see " + part["page"], part["line"])
        lines = [part["line"] for part in engines.terms("piper")]
        self.assertEqual(lines[:2], ["Piper, the program piper-tts, with eSpeak NG inside, from PyPI: GPL-3.0-or-later.",
                                     "The voice Alba, from Hugging Face: CC BY 4.0."])  # the one voice a setup brings
        self.assertEqual(engines.terms("kokoro")[0]["line"],
                         "The Kokoro-82M model and its voices, from Hugging Face: Apache-2.0.")
        self.assertEqual(engines.terms("espeak"), [])

    def test_each_engine_voice_has_its_licence_and_page(self):
        self.assertEqual(engines.voice_terms("kokoro:bf_emma"),
                         ("Apache-2.0", "https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX"))
        self.assertEqual(engines.voice_terms("piper:es_ES-davefx-medium")[0], "CC0")
        self.assertTrue(engines.voice_terms("piper:en_GB-cori-medium")[1].endswith("/en/en_GB/cori/medium/MODEL_CARD"))
        self.assertEqual(engines.voice_terms("piper:en_US-lessac-medium")[0], "for research use only (Blizzard 2013 licence)")
        self.assertEqual(engines.voice_terms("Samantha"), (None, None))

    def test_the_address_of_the_full_list_is_a_heading_of_the_docs(self):
        with open(os.path.join(ROOT, "docs", "engines.md"), encoding="utf-8") as handle:
            self.assertIn("\n## Licenses of what is installed\n", handle.read())
        self.assertTrue(engines.LICENSES_URL.endswith("/docs/engines.md#licenses-of-what-is-installed"))

    def test_setup_says_them_before_it_downloads_anything(self):
        with tempfile.TemporaryDirectory() as tmp:
            said = []

            def offline(*_args, **_kwargs):
                said.append("DOWNLOAD")
                raise install.SetupError("Could not download: no network")

            with mock.patch.object(engines, "ENGINES_DIR", os.path.join(tmp, "engines")), \
                    mock.patch.object(engines, "stop_all"), mock.patch.object(install, "piper_supported"), \
                    mock.patch.object(install, "_sound_ready"), \
                    mock.patch.object(install, "_free_bytes", return_value=10 ** 12), \
                    mock.patch.object(install, "fetch", side_effect=offline):
                with self.assertRaises(install.SetupError):
                    install.install_piper(say=said.append)
        self.assertIn("Piper is not part of Voice Companion: you download it and use it under its own licences.", said)
        self.assertLess(said.index("  The voice Alba, from Hugging Face: CC BY 4.0."), said.index("DOWNLOAD"))
        self.assertLess(said.index("All the licences: " + engines.LICENSES_URL), said.index("DOWNLOAD"))


class StopOneServerTest(unittest.TestCase):
    """engines.stop: one engine's server, through its own socket, and no other process."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = support.env_for(self.tmp.name)
        self.env.update({"VC_FAKE_ENGINE": "1", "VC_ENGINE_IDLE": "30"})

    def py(self, code):
        done = subprocess.run([sys.executable, "-c", PRELUDE + code], capture_output=True, text=True,
                              env=self.env, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def test_it_stops_the_server_that_runs_and_says_none_ran_after(self):
        self.addCleanup(self.py, support.STOP_ENGINES)
        self.assertEqual(self.py("print(engines.start_server('fake'))"), "True")
        self.assertEqual(self.py("print(engines.stop('fake'), engines.running('fake'))"), "True False")
        self.assertEqual(self.py("print(engines.stop('fake'))"), "None")


class LongPathTest(unittest.TestCase):
    def test_a_long_home_folder_still_gets_a_socket_path(self):
        from voice_companion import platforms, state
        short = os.path.join("/Users/someone/.voice-companion/control", "s" * 36 + ".sock")
        self.assertEqual(state.socket_file(short), short)
        long_path = os.path.join("/Users", "x" * 90, ".voice-companion/control", "s" * 36 + ".sock")
        moved = state.socket_file(long_path)
        if platforms.IS_WINDOWS:
            # Windows has no 104-character limit on a socket's path: the endpoint is a file that names a port.
            self.assertEqual(moved, long_path)
            return
        self.assertNotEqual(moved, long_path)
        self.assertLessEqual(len(moved.encode("utf-8")), state.MAX_SOCKET_PATH)
        self.assertEqual(moved, state.socket_file(long_path))  # stable for the same place
        self.assertNotEqual(moved, state.socket_file(long_path.replace("s" * 36, "t" * 36)))


class NewEngineTableTest(unittest.TestCase):
    def test_piper_voices_and_default(self):
        self.assertEqual(engines.default_voice("piper", "en"), "piper:en_GB-alba-medium")
        self.assertEqual(engines.label("piper:en_GB-alba-medium"), "Piper Alba (en-GB)")
        self.assertEqual(engines.language_of("piper:en_GB-alba-medium"), "en-GB")
        self.assertEqual(engines.label("piper:en_GB-cori-medium"), "Piper Cori (en-GB)")
        self.assertEqual({row["language"] for row in engines.voices("piper", "en")}, {"en-GB"})
        self.assertEqual(engines.default_voice("piper", "es"), "piper:es_ES-davefx-medium")
        self.assertEqual(engines.label("piper:es_ES-davefx-medium"), "Piper Davefx (es-ES)")
        self.assertEqual({row["language"] for row in engines.voices("piper", "es")}, {"es-ES"})
        self.assertEqual({row["name"]: row["gender"] for row in engines.voices("piper")},
                         {"Alba": "female", "Cori": "female", "Davefx": "male"})
        self.assertIsNone(engines.default_voice("piper", "ja"))

    def test_espeak_voices_and_default(self):
        self.assertEqual(engines.default_voice("espeak", "en"), "espeak:en-us")
        self.assertEqual(engines.default_voice("espeak", "ja"), "espeak:ja")
        self.assertEqual(engines.label("espeak:fr"), "eSpeak NG French (fr-FR)")
        self.assertEqual(engines.language_of("espeak:pt-br"), "pt-BR")
        self.assertEqual(len(engines.voices("espeak")), len(engines.ESPEAK_VOICES))

    def test_speed_is_each_engines_own_unit(self):
        self.assertAlmostEqual(engines.speed("piper", 200), 1.0, places=3)
        self.assertAlmostEqual(engines.speed("piper", 400), 0.5, places=3)
        self.assertAlmostEqual(engines.speed("piper", 204), 0.98, places=3)
        self.assertEqual(engines.speed("espeak", 204), 204)
        self.assertEqual(engines.speed("espeak", 10), 80)  # never slower than eSpeak's floor

    def test_espeak_counts_as_installed_only_with_the_program(self):
        with mock.patch.object(engines, "manifest", return_value={"engine": "espeak"}), \
                mock.patch.object(engines, "espeak_binary", return_value="/usr/bin/espeak-ng"):
            self.assertTrue(engines.installed("espeak"))
        with mock.patch.object(engines, "manifest", return_value={"engine": "espeak"}), \
                mock.patch.object(engines, "espeak_binary", return_value=None):
            self.assertFalse(engines.installed("espeak"))


class PlatformSupportTest(unittest.TestCase):
    def test_kokoro_accepts_linux(self):
        with mock.patch.object(install.sys, "platform", "linux"), \
                mock.patch.object(install.platform, "machine", return_value="x86_64"), \
                mock.patch.object(install, "_glibc_version", return_value=(2, 39)):
            install.kokoro_supported()
        with mock.patch.object(install.sys, "platform", "linux"), \
                mock.patch.object(install.platform, "machine", return_value="aarch64"), \
                mock.patch.object(install, "_glibc_version", return_value=(2, 39)):
            install.kokoro_supported()

    def test_kokoro_refuses_an_unknown_linux_arch_and_says_so(self):
        with mock.patch.object(install.sys, "platform", "linux"), \
                mock.patch.object(install.platform, "machine", return_value="riscv64"):
            with self.assertRaises(install.SetupError) as raised:
                install.kokoro_supported()
        self.assertIn("x86_64 and arm64", str(raised.exception))

    def test_kokoro_refuses_an_old_glibc(self):
        with mock.patch.object(install.sys, "platform", "linux"), \
                mock.patch.object(install.platform, "machine", return_value="x86_64"), \
                mock.patch.object(install, "_glibc_version", return_value=(2, 17)):
            with self.assertRaises(install.SetupError) as raised:
                install.kokoro_supported()
        self.assertIn("glibc 2.28", str(raised.exception))

    def test_the_runtime_follows_the_platform(self):
        with mock.patch.object(install.sys, "platform", "linux"), \
                mock.patch.object(install.platform, "machine", return_value="x86_64"):
            self.assertIn("x86_64-unknown-linux-gnu", install._runtime()["file"])
        with mock.patch.object(install.sys, "platform", "linux"), \
                mock.patch.object(install.platform, "machine", return_value="aarch64"):
            self.assertIn("aarch64-unknown-linux-gnu", install._runtime()["file"])
        with mock.patch.object(install.sys, "platform", "darwin"), \
                mock.patch.object(install.platform, "machine", return_value="arm64"):
            self.assertIn("aarch64-apple-darwin", install._runtime()["file"])
        with mock.patch.object(install.sys, "platform", "win32"), \
                mock.patch.object(install.platform, "machine", return_value="AMD64"):
            self.assertIn("x86_64-pc-windows-msvc", install._runtime()["file"])

    def test_the_unpacked_runtime_python_is_the_platforms(self):
        with mock.patch.object(install.sys, "platform", "win32"):
            self.assertEqual(install._runtime_python("h"), os.path.join("h", "python", "python.exe"))
        with mock.patch.object(install.sys, "platform", "linux"):
            self.assertEqual(install._runtime_python("h"), os.path.join("h", "python", "bin", "python3"))

    def test_piper_accepts_64_bit_windows_and_its_packages_are_the_windows_list(self):
        with mock.patch.object(install.sys, "platform", "win32"), \
                mock.patch.object(install.platform, "machine", return_value="AMD64"):
            install.piper_supported()
            self.assertEqual(install._piper_requirements(), install.PIPER_REQUIREMENTS_WINDOWS)
        with mock.patch.object(install.sys, "platform", "win32"), \
                mock.patch.object(install.platform, "machine", return_value="ARM64"):
            with self.assertRaises(install.SetupError) as raised:
                install.piper_supported()
        self.assertIn("64-bit x86 Windows", str(raised.exception))

    def test_kokoro_accepts_64_bit_windows_and_its_packages_are_the_windows_list(self):
        with mock.patch.object(install.sys, "platform", "win32"), \
                mock.patch.object(install.platform, "machine", return_value="AMD64"):
            install.kokoro_supported()
            self.assertEqual(install._requirements(), install.KOKORO_REQUIREMENTS_WINDOWS)
            self.assertGreater(install.KOKORO_PACKAGES_BYTES_WINDOWS, 80_000_000)
        with mock.patch.object(install.sys, "platform", "win32"), \
                mock.patch.object(install.platform, "machine", return_value="ARM64"):
            with self.assertRaises(install.SetupError) as raised:
                install.kokoro_supported()
        self.assertIn("64-bit x86 Windows", str(raised.exception))

    @unittest.skipIf(hasattr(os, "getuid"), "Windows has no os.getuid; the other systems keep their uid path")
    def test_kokoro_makes_a_short_espeak_data_path_without_os_getuid_on_windows(self):
        from voice_companion.engines import kokoro
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "home")
            source = os.path.join(home, "espeak-ng-data")
            os.makedirs(source)
            with open(os.path.join(source, "phontab"), "w", encoding="utf-8") as handle:
                handle.write("data")
            cache = os.path.join(tmp, "cache")
            os.makedirs(cache)
            engine = kokoro.Kokoro(home)
            with mock.patch.object(kokoro, "MAX_DATA_PATH", 0), \
                    mock.patch.object(kokoro.tempfile, "gettempdir", return_value=cache):
                short = engine._espeak_data()
            owner = re.sub(r"[^A-Za-z0-9_.-]", "_", os.environ.get("USERNAME") or "user")
            self.assertEqual(short, os.path.join(cache, "vc-espeak-" + owner, "espeak-ng-data"))
            self.assertTrue(os.path.isfile(os.path.join(short, "phontab")))

    def test_piper_accepts_linux_and_apple_silicon(self):
        with mock.patch.object(install.sys, "platform", "linux"), \
                mock.patch.object(install.platform, "machine", return_value="x86_64"), \
                mock.patch.object(install, "_glibc_version", return_value=(2, 39)):
            install.piper_supported()
        with mock.patch.object(install.sys, "platform", "darwin"), \
                mock.patch.object(install, "_apple_silicon", return_value=True), \
                mock.patch.object(install.platform, "mac_ver", return_value=("14.5", ("", "", ""), "arm64")):
            install.piper_supported()

    def test_piper_refuses_an_intel_mac(self):
        with mock.patch.object(install.sys, "platform", "darwin"), \
                mock.patch.object(install, "_apple_silicon", return_value=False):
            with self.assertRaises(install.SetupError):
                install.piper_supported()

    def test_espeak_needs_the_program(self):
        with mock.patch.object(install.sys, "platform", "linux"), \
                mock.patch.object(engines, "espeak_binary", return_value=None):
            with self.assertRaises(install.SetupError) as raised:
                install.espeak_supported()
        self.assertIn("espeak-ng", str(raised.exception))
        with mock.patch.object(install.sys, "platform", "linux"), \
                mock.patch.object(engines, "espeak_binary", return_value="/usr/bin/espeak-ng"):
            install.espeak_supported()  # no raise

    def test_espeak_is_offered_on_linux_only(self):
        with mock.patch.object(install.sys, "platform", "darwin"), \
                mock.patch.object(engines, "espeak_binary", return_value="/usr/bin/espeak-ng"):
            with self.assertRaises(install.SetupError) as raised:
                install.espeak_supported()
        self.assertIn("Linux", str(raised.exception))


class PiperVoiceOfferedNoMoreTest(unittest.TestCase):
    """Lessac and Claude are not pinned and no default: they are downloaded only when the user adds them, after their
    terms; where one is kept and chosen it reads on."""

    RETIRED = {"piper:en_US-lessac-medium": "Piper Lessac (en-US)", "piper:es_MX-claude-high": "Piper Claude, High (es-MX)"}

    def test_it_is_neither_listed_nor_downloaded_nor_a_default(self):
        listed = [row["id"] for row in engines.voices("piper")]
        pinned = " ".join(install.piper_files()["files"])
        for voice in self.RETIRED:
            voice_id = voice.split(":", 1)[1]
            self.assertNotIn(voice, listed)
            self.assertNotIn(voice_id, engines.PIPER_DEFAULTS.values())
            self.assertNotIn(voice_id, pinned)
            self.assertNotEqual(engines.terms_kind(voice), "open")

    def test_where_its_files_are_it_reads_on_when_chosen(self):
        for voice, label in self.RETIRED.items():
            with mock.patch.object(engines, "downloaded", return_value=False):
                self.assertIsNone(engines.find(voice))
            with mock.patch.object(engines, "downloaded", return_value=True), \
                    mock.patch.object(engines, "installed", return_value=True):
                self.assertEqual(engines.label(voice), label)
                self.assertTrue(engines.usable(voice))

    def test_setting_piper_up_again_keeps_a_voice_it_does_not_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            kept, home = os.path.join(tmp, "piper.before"), os.path.join(tmp, "piper")
            for folder, name, text in ((kept, "en_US-lessac-medium.onnx", "old"),
                                       (kept, "en_GB-alba-medium.onnx", "old"),
                                       (home, "en_GB-alba-medium.onnx", "new")):
                os.makedirs(os.path.join(folder, "voices"), exist_ok=True)
                with open(os.path.join(folder, "voices", name), "w", encoding="utf-8") as handle:
                    handle.write(text)
            install._keep_voices(kept, home)
            self.assertEqual(sorted(os.listdir(os.path.join(home, "voices"))),
                             ["en_GB-alba-medium.onnx", "en_US-lessac-medium.onnx"])
            with open(os.path.join(home, "voices", "en_GB-alba-medium.onnx"), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "new")
            install._keep_voices(os.path.join(tmp, "none"), home)  # no engine before: nothing to keep


class PiperFilesTest(unittest.TestCase):
    def test_every_voice_has_a_pinned_model_and_config(self):
        files = install.piper_files()
        self.assertRegex(files["revision"], r"^[0-9a-f]{40}$")
        for voice in engines.PIPER_VOICES:
            for suffix in (".onnx", ".onnx.json"):
                path = [key for key in files["files"] if key.endswith(voice + suffix)]
                self.assertEqual(len(path), 1, voice + suffix)
                entry = files["files"][path[0]]
                self.assertRegex(entry["sha256"], r"^[0-9a-f]{64}$")
                self.assertGreater(entry["size"], 0)

    def test_the_plan_names_the_runtime_the_packages_and_the_voices(self):
        with mock.patch.object(install, "_runtime", return_value={"size": 1000}):
            plan = install.piper_plan()
        self.assertEqual(len(plan), 3)
        self.assertIn("Python", plan[0][0])
        self.assertIn("the voice Alba", plan[2][0])

    def test_every_voice_has_a_measured_gain(self):
        from voice_companion.engines import piper_engine
        self.assertEqual(set(piper_engine.VOICE_GAIN_DB), set(engines.PIPER_VOICES) | {"en_US-lessac-medium", "es_MX-claude-high"})
        self.assertEqual(piper_engine.VOICE_GAIN_DB["en_GB-cori-medium"], 3.5)
        self.assertEqual(piper_engine.VOICE_GAIN_DB["es_ES-davefx-medium"], -3.0)
        self.assertEqual(piper_engine.VOICE_GAIN_DB["es_MX-claude-high"], 0.0)


class PiperVoicesAddedTest(unittest.TestCase):
    """A voice whose files are not here is not used until `vc voice add` adds it (tests/test_voice_add.py)."""

    CORI = ["en/en_GB/cori/medium/en_GB-cori-medium.onnx", "en/en_GB/cori/medium/en_GB-cori-medium.onnx.json"]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.join(self.tmp.name, "piper")
        self.voices = os.path.join(self.home, "voices")
        os.makedirs(self.voices)
        self.files = {"repository": "rhasspy/piper-voices", "revision": "a" * 40, "files": {
            "en/en_GB/alba/medium/en_GB-alba-medium.onnx": {"size": 5, "sha256": "1" * 64},
            "en/en_GB/alba/medium/en_GB-alba-medium.onnx.json": {"size": 2, "sha256": "2" * 64},
            self.CORI[0]: {"size": 4, "sha256": "3" * 64},
            self.CORI[1]: {"size": 2, "sha256": "4" * 64}}}
        self.write("en_GB-alba-medium.onnx", b"alba!")
        self.write("en_GB-alba-medium.onnx.json", b"{}")
        for patch in (mock.patch.object(engines, "home", return_value=self.home),
                      mock.patch.object(engines, "installed", return_value=True),
                      mock.patch.object(engines, "ENGINES_DIR", self.tmp.name),
                      mock.patch.object(install, "piper_files", return_value=self.files)):
            patch.start()
            self.addCleanup(patch.stop)

    def write(self, name, content):
        with open(os.path.join(self.voices, name), "wb") as handle:
            handle.write(content)

    @staticmethod
    def fetch(url, target, sha256, size=None, say=None):
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as handle:
            handle.write(b"x" * size)
        return target

    def test_a_voice_that_is_not_downloaded_is_not_used_and_setup_is_named(self):
        self.assertTrue(engines.usable("piper:en_GB-alba-medium"))
        self.assertFalse(engines.usable("piper:en_GB-cori-medium"))
        ok, problem = engines.check("piper:en_GB-cori-medium")
        self.assertFalse(ok)
        self.assertIn("Piper Cori (en-GB) is not on this machine yet", problem)
        self.assertIn("vc voice add piper:en_GB-cori-medium", problem)


class LinuxVoiceTest(unittest.TestCase):
    def _resolve(self, installed_names):
        from voice_companion import voices

        def default_voice(name, language="en"):
            return {"piper": "piper:en_GB-alba-medium", "kokoro": "kokoro:bf_emma",
                    "espeak": "espeak:en-us"}.get(name)

        with mock.patch.object(voices.sys, "platform", "linux"), \
                mock.patch.object(voices, "STUBBED", False), \
                mock.patch.object(voices, "ladder", return_value=[]), \
                mock.patch.object(engines, "installed", side_effect=lambda name: name in installed_names), \
                mock.patch.object(engines, "downloaded", return_value=True), \
                mock.patch.object(engines, "default_voice", side_effect=default_voice):
            return voices.resolve_voice("auto", "en")

    def test_auto_picks_the_first_installed_engine(self):
        self.assertEqual(self._resolve({"piper", "espeak"}), "piper:en_GB-alba-medium")
        self.assertEqual(self._resolve({"kokoro"}), "kokoro:bf_emma")

    def test_with_no_engine_the_failure_names_espeak(self):
        self.assertEqual(self._resolve(set()), "espeak:en-us")


class ESpeakBackendTest(unittest.TestCase):
    def _stub(self, tmp, rate=22050, frames=100, value=1000):
        wav = os.path.join(tmp, "made.wav")
        with wave.open(wav, "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(rate)
            handle.writeframes(value.to_bytes(2, "little", signed=True) * frames)
        log = os.path.join(tmp, "text.log")
        binary = standins.write(os.path.join(tmp, "espeak-stub.py"), "espeak", log=log, wav=wav)  # see standins.py
        return binary, log, frames

    def test_reads_the_wav_the_program_writes_and_keeps_the_text_off_the_command_line(self):
        from voice_companion.engines import espeak
        with tempfile.TemporaryDirectory() as tmp:
            binary, log, frames = self._stub(tmp)
            backend = espeak.ESpeak(tmp)
            with mock.patch.dict(os.environ, {"VC_ESPEAK": binary}):
                backend.load()
                sound = backend.synthesize("- not an option", "en-us", 204, "en-US")
            self.assertEqual(len(sound), frames * 4)
            first = array.array("f")
            first.frombytes(sound[:4])
            self.assertAlmostEqual(first[0], 1000 / 32768.0, places=5)
            self.assertEqual(support.read(log).strip(), "- not an option")

    def test_a_voice_of_another_rate_is_refused(self):
        from voice_companion.engines import espeak
        with tempfile.TemporaryDirectory() as tmp:
            binary, _log, _frames = self._stub(tmp, rate=16000)
            backend = espeak.ESpeak(tmp)
            with mock.patch.dict(os.environ, {"VC_ESPEAK": binary}):
                backend.load()
                with self.assertRaises(RuntimeError) as raised:
                    backend.synthesize("Hello.", "en-us", 204, "en-US")
        self.assertIn("16000", str(raised.exception))


class PiperBackendTest(unittest.TestCase):
    def test_an_unknown_voice_is_refused_without_needing_the_model_library(self):
        from voice_companion.engines import piper_engine
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                piper_engine.Piper(tmp).synthesize("Hello.", "../escape", 1.0, "en")

    def test_synthesize_turns_chunks_into_float_samples(self):
        from voice_companion.engines import piper_engine

        class Chunk:
            def __init__(self, sound):
                self.audio_float_array = sound

        class Voice:
            class config:
                sample_rate = 22050

            def synthesize(self, text, syn_config=None):
                return iter([Chunk([0.25, -0.25])])

        class Blob(list):
            def tobytes(self):
                return b"\x00" * (4 * len(self))

        fake_piper = mock.MagicMock()
        fake_piper.PiperVoice.load.return_value = Voice()
        fake_numpy = mock.MagicMock()
        fake_numpy.concatenate.side_effect = lambda chunks: [value for chunk in chunks for value in chunk]
        fake_numpy.multiply.side_effect = lambda sound, gain: [value * gain for value in sound]
        fake_numpy.clip.side_effect = lambda sound, low, high: sound
        fake_numpy.ascontiguousarray.side_effect = lambda sound, dtype=None: Blob(sound)

        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "voices"))
            for suffix in (".onnx", ".onnx.json"):
                with open(os.path.join(tmp, "voices", "en_US-lessac-medium" + suffix), "wb"):
                    pass
            with mock.patch.dict(sys.modules, {"piper": fake_piper, "numpy": fake_numpy}):
                backend = piper_engine.Piper(tmp)
                sound = backend.synthesize("Hello.", "en_US-lessac-medium", 0.98, "en-US")
            self.assertEqual(sound, b"\x00" * 8)
            fake_piper.SynthesisConfig.assert_called_once_with(length_scale=0.98, normalize_audio=False)
            self.assertEqual(fake_numpy.multiply.call_args[0][1], 1.0)  # Lessac's measured gain: kept, it reads on


class PipePlayerTest(unittest.TestCase):
    def test_float_samples_become_little_endian_sixteen_bit_pcm(self):
        with mock.patch.object(server.subprocess, "Popen", return_value=mock.MagicMock()):
            player = server._PipePlayer(["false"], 24000)
        pcm = array.array("f", [0.5, -0.5, 1.0]).tobytes()
        self.assertEqual(list(array.array("h", player._int16(pcm))), [16383, -16383, 32767])
        self.assertEqual(player._int16(b""), b"")


# Put on a program's path as sitecustomize.py, this tells at the program's end where Python would look for each
# name of VC_TEST_NAMES, and what its path was: into the file VC_TEST_TELL names.
TELL = """import atexit
import importlib.util
import json
import os
import sys


def tell():
    found = {}
    for name in json.loads(os.environ["VC_TEST_NAMES"]):
        try:
            spec = importlib.util.find_spec(name)
        except (ImportError, ValueError):
            spec = None
        found[name] = getattr(spec, "origin", None)
    with open(os.environ["VC_TEST_TELL"], "w", encoding="utf-8") as handle:
        json.dump({"found": found, "path": [entry for entry in sys.path if isinstance(entry, str)]}, handle)


atexit.register(tell)
"""


def module_names(folder):
    """The modules of a folder, by the names a bare import would ask for."""
    return sorted(name[:-3] for name in os.listdir(folder) if name.endswith(".py") and name != "__init__.py")


class RunAsFileTest(unittest.TestCase):
    """The server and the client run as files. Python then puts their folder first on its path, ahead of the packages
    a model needs, and catalogue.py was taken for the `catalogue` that spaCy asks for, which Kokoro's English needs:
    no Kokoro voice loaded. So the folder leaves the path, and no module in it answers to its bare name."""

    FOLDER = os.path.dirname(engines.SERVER)

    def told(self, script):
        """Run a program of the engines' folder as the engine does, beside a package named `catalogue` as a model
        brings one. Return what Python would have found for each module name of the folder, its path, and the
        folder of the packages."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        packages = os.path.join(tmp.name, "packages")
        os.makedirs(os.path.join(packages, "catalogue"))
        with open(os.path.join(packages, "catalogue", "__init__.py"), "w", encoding="utf-8") as handle:
            handle.write("def create(*names, **more):\n    return names\n")
        with open(os.path.join(packages, "sitecustomize.py"), "w", encoding="utf-8") as handle:
            handle.write(TELL)
        told = os.path.join(tmp.name, "told.json")
        env = support.env_for(tmp.name)
        env.update({"PYTHONPATH": packages, "PYTHONDONTWRITEBYTECODE": "1", "VC_TEST_TELL": told,
                    "VC_TEST_NAMES": json.dumps(module_names(self.FOLDER))})
        done = subprocess.run([sys.executable, script, "--help"], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(told, encoding="utf-8") as handle:
            said = json.load(handle)
        return said["found"], said["path"], os.path.realpath(packages)

    def test_a_program_run_as_a_file_finds_no_module_in_its_own_folder(self):
        folder = os.path.realpath(self.FOLDER)
        self.assertIn("catalogue", module_names(self.FOLDER))  # the name that was taken for spaCy's package
        for script in (engines.SERVER, engines.CLIENT):
            with self.subTest(script=os.path.basename(script)):
                found, path, packages = self.told(script)
                self.assertNotIn(folder, [os.path.realpath(entry or os.curdir) for entry in path])
                self.assertIn(ROOT, path)
                here = {name: origin for name, origin in found.items()
                        if origin and os.path.realpath(origin).startswith(folder + os.sep)}
                self.assertEqual(here, {})
                # A package a model brings is the one that is found.
                self.assertTrue(os.path.realpath(found["catalogue"] or "").startswith(packages + os.sep),
                                found["catalogue"])

    def test_no_module_is_named_like_one_of_pythons_own(self):
        """The programs of the package's own folder run as files too (the controller, `vc`, the key helpers), with
        nothing but Python's own modules beside them: a module named like one of those would be taken for it."""
        own = getattr(sys, "stdlib_module_names", frozenset()) | frozenset(sys.builtin_module_names)
        library = os.path.realpath(sysconfig.get_paths()["stdlib"]) + os.sep
        taken = []
        for folder in (os.path.dirname(self.FOLDER), self.FOLDER):
            for name in module_names(folder):
                try:
                    spec = importlib.util.find_spec(name)
                except (ImportError, ValueError):
                    spec = None
                origin = getattr(spec, "origin", None) or ""
                pythons = origin in ("built-in", "frozen") or (
                    os.path.realpath(origin).startswith(library) and "-packages" not in origin)
                if name in own or (origin and pythons):
                    taken.append(os.path.join(os.path.basename(folder), name + ".py"))
        self.assertEqual(taken, [])


if __name__ == "__main__":
    unittest.main()
