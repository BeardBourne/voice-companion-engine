#!/usr/bin/env python3
"""Windows's own voices (OneCore, through Windows.Media.SpeechSynthesis).

The pure parts run everywhere; the voices themselves are on Windows, where the runner lists them,
`says` with one through the command line, and writes a sentence in each language it has to a WAV
file whose length is read back.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import wave
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from voice_companion import windows_voices  # noqa: E402

REACHES = ["voice_companion/windows_voices.py", "voice_companion/windows_voices.ps1",
           "voice_companion/voices.py", "voice_companion/cli.py"]

CLI = os.path.join(ROOT, "voice_companion", "cli.py")
SENTENCES = {
    "en": "The Windows voice speaks on the runner.",
    "ja": "Windows の声が読み上げます。",
    "es": "La voz de Windows habla en el runner.",
    "fr": "La voix de Windows parle sur le runner.",
    "de": "Die Windows-Stimme spricht auf dem Runner.",
    "it": "La voce di Windows parla sul runner.",
    "pt": "A voz do Windows fala no runner.",
    "zh": "Windows 的声音在朗读。",
    "ko": "Windows의 목소리가 읽습니다.",
}


class WindowsVoicesParseTest(unittest.TestCase):
    def test_listing_lines_are_read(self):
        rows, default = windows_voices.parse_listing(
            "VOICE|Microsoft David|en-US|Male\nVOICE|Microsoft Zira|en-US|Female\nDEFAULT|Microsoft David|en-US\n")
        self.assertEqual(rows, [
            {"name": "Microsoft David", "language": "en-US", "gender": "Male"},
            {"name": "Microsoft Zira", "language": "en-US", "gender": "Female"},
        ])
        self.assertEqual(default, "Microsoft David")
        self.assertEqual(windows_voices.parse_listing(""), ([], None))

    def test_speaking_rate_is_linear_and_clamped(self):
        self.assertAlmostEqual(windows_voices.speaking_rate(192), 1.0)
        self.assertAlmostEqual(windows_voices.speaking_rate(204), 204 / 192.0)
        self.assertEqual(windows_voices.speaking_rate(10), 0.5)
        self.assertEqual(windows_voices.speaking_rate(10000), 6.0)

    def test_pause_markers_are_silences(self):
        self.assertEqual(list(windows_voices.segments("One. [[slnc 200]] Two.")),
                         [("text", "One. "), ("pause", 200), ("text", " Two.")])
        self.assertEqual(list(windows_voices.segments("One. [[slnc 9000]] Two.")),
                         [("text", "One. "), ("pause", 5000), ("text", " Two.")])


def fake_powershell(calls):
    """A stand-in for the PowerShell run: every NAME.txt of the folder becomes NAME.wav, a tenth of a second of
    sound (16 kHz, 16-bit mono) for each character of its text."""
    def run(arguments, timeout=60):
        calls.append(list(arguments))
        folder = arguments[arguments.index("-Folder") + 1]
        for name in sorted(os.listdir(folder)):
            if name.endswith(".txt"):
                with open(os.path.join(folder, name), encoding="utf-8") as handle:
                    characters = len(handle.read())
                with wave.open(os.path.join(folder, name[:-4] + ".wav"), "wb") as out:
                    out.setnchannels(1)
                    out.setsampwidth(2)
                    out.setframerate(16000)
                    out.writeframes(b"\x01\x00" * (1600 * characters))
        return subprocess.CompletedProcess(arguments, 0, b"", b"")
    return run


class SentenceAsOneSoundTest(unittest.TestCase):
    """A sentence's words are made in one PowerShell run, and it plays as one sound with its pauses in it."""

    def test_the_words_are_made_in_one_run_and_the_pauses_are_silence_between_them(self):
        calls = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(windows_voices.sys, "platform", "win32"), \
                mock.patch.object(windows_voices, "_run", fake_powershell(calls)):
            path = os.path.join(tmp, "sentence.wav")
            seconds = windows_voices.render("Microsoft David", "One.[[slnc 500]] Two, three.[[slnc 250]]", path)
            self.assertEqual(len(calls), 1, calls)  # PowerShell starts once for the sentence, not once a part
            self.assertAlmostEqual(seconds, 0.4 + 0.5 + 1.1 + 0.25, places=3)  # "One." and "Two, three."
            with wave.open(path, "rb") as made:
                self.assertEqual((made.getnchannels(), made.getsampwidth(), made.getframerate()), (1, 2, 16000))
                frames = made.readframes(made.getnframes())
            words, pause = 1600 * 4 * 2, 8000 * 2  # bytes of "One." and of the half second after it
            self.assertEqual(frames[:words], b"\x01\x00" * (words // 2))
            self.assertEqual(frames[words:words + pause], b"\x00" * pause)
            self.assertEqual(frames[words + pause:words + pause + 2], b"\x01\x00")
            self.assertIsNone(windows_voices.render("Microsoft David", " [[slnc 300]] ", path))
            self.assertEqual(len(calls), 1)  # nothing to say: PowerShell is not started

    def test_folders_left_by_a_helper_ended_mid_sentence_are_removed_once_old(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new, other = (os.path.join(tmp, name) for name in (
                windows_voices.FOLDER_PREFIX + "old", windows_voices.FOLDER_PREFIX + "new", "vc-other-old"))
            for folder in (old, new, other):
                os.makedirs(folder)
                with open(os.path.join(folder, "sentence.wav"), "wb") as handle:
                    handle.write(b"RIFF")
            past = time.time() - windows_voices.STALE_SECONDS - 60
            for folder in (old, other):
                os.utime(folder, (past, past))
            windows_voices.clean_stale(folder=tmp)
            self.assertFalse(os.path.exists(old))
            self.assertTrue(os.path.exists(new))  # a helper may be saying it now
            self.assertTrue(os.path.exists(other))  # not a helper's


@unittest.skipUnless(sys.platform == "win32", "Windows's own voices are Windows's")
class WindowsVoicesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name
        self.home = os.path.join(self.dir, "home")
        os.makedirs(self.home)

    def env(self, say_stub=False):
        env = support.env_for(self.dir)
        env["VC_SYSTEM_VOICES"] = os.path.join(self.dir, "system-voices.json")
        for name in ("VC_SAY", "VC_SAY_LOG"):
            env.pop(name, None)
        if say_stub:
            stub = os.path.join(self.dir, support.SAY)
            support.write_say(stub, sleep="0")
            env.update({"VC_SAY": stub, "VC_SAY_LOG": os.path.join(self.dir, "say.log")})
        return env

    def vc(self, env, *args):
        return subprocess.run([sys.executable, CLI, *args], capture_output=True, encoding="utf-8", text=True,
                              env=env, timeout=90)

    def config(self):
        with open(os.path.join(self.home, "config.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def test_the_voices_are_listed_and_the_cli_chooses_one(self):
        rows, default = windows_voices.list_voices()
        self.assertTrue(rows, "the runner has no Windows voices")
        names = [row["name"] for row in rows]
        env = self.env()
        listed = self.vc(env, "voice")
        self.assertEqual(listed.returncode, 0, listed.stdout + listed.stderr)
        if default:
            self.assertIn(default, listed.stdout)
        self.assertIn("best installed Windows voice", listed.stdout)
        for language in sorted({row["language"].split("-")[0] for row in rows}):
            output = self.vc(env, "voice", language)
            self.assertEqual(output.returncode, 0, output.stdout + output.stderr)
            for row in rows:
                if row["language"].split("-")[0] == language:
                    self.assertIn(row["name"], output.stdout)
        chosen = names[0]
        done = self.vc(env, "voice", *chosen.split())
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("The voice is now", done.stdout)
        self.assertEqual(self.config()["voice"], chosen)
        other = names[-1]
        done = self.vc(env, "voice", "others", *other.split())
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn(other, self.config()["others_voices"].values())

    def test_a_sentence_in_each_language_the_runner_has_is_written_to_a_wav_file(self):
        rows, _default = windows_voices.list_voices()
        self.assertTrue(rows, "the runner has no Windows voices")
        by_language = {}
        for row in rows:
            by_language.setdefault(row["language"].split("-")[0], row["name"])
        self.assertIn("en", by_language)
        for language, voice in sorted(by_language.items()):
            sentence = SENTENCES.get(language, "This Windows voice speaks.")
            path = os.path.join(self.dir, "sentence-%s.wav" % language)
            windows_voices.synthesize(voice, sentence, path, rate=204)
            with wave.open(path, "rb") as wav:
                seconds = wav.getnframes() / float(wav.getframerate())
            self.assertGreater(seconds, 0.3, (language, voice, seconds))
            self.assertGreater(os.path.getsize(path), 1000, (language, voice))

    def test_a_pause_marker_is_a_silence_of_its_length_in_the_one_sound(self):
        rows, default = windows_voices.list_voices()
        voice = default or rows[0]["name"]
        plain, paused = (os.path.join(self.dir, name) for name in ("plain.wav", "paused.wav"))
        without = windows_voices.render(voice, "One. Two.", plain)
        with_pause = windows_voices.render(voice, "One.[[slnc 800]] Two.", paused)
        self.assertGreater(with_pause - without, 0.6, (without, with_pause))
        self.assertLess(with_pause - without, 1.2, (without, with_pause))

    def test_a_faster_rate_makes_a_shorter_sentence(self):
        rows, _default = windows_voices.list_voices()
        voice = rows[0]["name"]
        sentence = "The quick brown fox jumps over the lazy dog."
        lengths = {}
        for rate in (120, 360):
            path = os.path.join(self.dir, "rate-%d.wav" % rate)
            windows_voices.synthesize(voice, sentence, path, rate=rate)
            with wave.open(path, "rb") as wav:
                lengths[rate] = wav.getnframes() / float(wav.getframerate())
        self.assertGreater(lengths[120], lengths[360] * 1.5, lengths)

    def test_vc_test_speaks_with_a_windows_voice_through_the_stand_in(self):
        env = self.env(say_stub=True)
        done = self.vc(env, "test", "The voice on Windows.")
        try:
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn("Test sentence played.", done.stdout)
            self.assertRegex(done.stdout, r"voice: Microsoft ")
            with open(os.path.join(self.dir, "say.log"), encoding="utf-8") as handle:
                log = handle.read()
            self.assertIn("The voice on Windows.", log)
        finally:
            support.stop_controllers(self.dir)


if __name__ == "__main__":
    unittest.main()
