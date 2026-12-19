#!/usr/bin/env python3
"""Windows's own voices (OneCore, through Windows.Media.SpeechSynthesis).

The pure parts run everywhere; the voices themselves are on Windows, where the runner lists them,
`says` with one through the command line, and writes a sentence in each language it has to a WAV
file whose length is read back.
"""
import json
import io
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from voice_companion import windows_voices  # noqa: E402
from voice_companion import controller as vc_controller  # noqa: E402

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


def write_tone(path, milliseconds):
    """Write a little 16 kHz 16-bit mono sound to `path`, long `milliseconds`."""
    with wave.open(path, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(b"\x01\x00" * (16 * milliseconds))


class StandInWorker:
    """A worker in miniature: writes a tone for each text, says when it was made, notes how it ended."""

    def __init__(self, log, made=None, fail_on=None, hold=None):
        self.log = log
        self.made = made if made is not None else {}
        self.fail_on = fail_on
        self.hold = hold
        self.closed = []

    def ready(self):
        self.log.append(("ready",))

    def synthesize(self, text, path, rate=204, volume=1.0):
        self.log.append(("synthesize", text, round(float(rate), 4), float(volume)))
        if self.hold is not None:
            self.hold.wait(5)
        if text == self.fail_on:
            raise RuntimeError("this voice cannot say %s" % text)
        write_tone(path, 100)
        self.log.append(("made", text))
        if text in self.made:
            self.made[text].set()
        return path

    def close(self, abort=False):
        self.closed.append(bool(abort))
        self.log.append(("close", bool(abort)))


class StreamTest(unittest.TestCase):
    """The --stream helper with a worker in miniature: nothing is played; every chunk is a WAV file."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.log = []
        self.workers = []
        self.made = {}
        self.plays = []
        self.folders = []

    def factory(self, **options):
        def make(voice):
            worker = StandInWorker(self.log, made=self.made, **options)
            self.workers.append(worker)
            return worker
        return make

    def play(self, wav):
        self.plays.append(wav)
        self.folders.append(os.path.dirname(wav))

    def feed(self, *chunks, end=True):
        lines = "".join(json.dumps(chunk) + "\n" for chunk in chunks)
        if end:
            lines += '{"end": true}\n'
        return io.BytesIO(lines.encode("utf-8"))

    def run_stream(self, source, output=None, play=None, worker_factory=None, seconds=10):
        output = output if output is not None else io.StringIO()
        error = []

        def run():
            try:
                windows_voices.stream("Microsoft Test", 204.0, 1.0, source=source, output=output,
                                      play=play or self.play,
                                      worker_factory=worker_factory or self.factory())
            except Exception as exception:  # handed to the test thread
                error.append(exception)

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        thread.join(seconds)
        self.assertFalse(thread.is_alive(), "the stream helper did not end")
        if error:
            raise error[0]
        return output, error

    def texts(self):
        return [entry[1] for entry in self.log if entry[0] == "synthesize"]

    def test_chunks_are_begun_and_reported_in_order_through_one_worker(self):
        chunks = [{"text": "One.", "rate": 240, "volume": 1.0},
                  {"text": "Two.", "rate": 204, "volume": 0.6},
                  {"text": "Reading.", "rate": 180, "volume": 0.1}]
        output, error = self.run_stream(self.feed(*chunks))
        self.assertEqual(error, [])
        self.assertEqual(output.getvalue().split(), ["began", "spoke"] * 3)
        self.assertEqual(len(self.workers), 1)  # one worker keeps the voice for the whole reading
        self.assertEqual(self.texts(), ["One.", "Two.", "Reading."])
        self.assertEqual(self.log[0], ("ready",))
        tunes = [entry for entry in self.log if entry[0] == "synthesize"]
        # The helper hands on the words a minute it was given: Worker makes of them WinRT's speaking rate.
        self.assertEqual(tunes[0][2], 240.0)
        self.assertEqual(tunes[1][2], 204.0)
        self.assertEqual(tunes[1][3], 0.6)
        self.assertEqual(tunes[2][3], 0.1)
        self.assertEqual(len(self.plays), 3)
        self.assertEqual(self.workers[0].closed, [False])  # all said: the worker ends politely
        for folder in self.folders:
            self.assertFalse(os.path.exists(folder), "the stream's sound folder is gone after it ends")

    def test_a_live_stream_keeps_its_prefetched_folder_fresh_for_a_long_reading(self):
        future = time.time() + windows_voices.STALE_SECONDS + 2
        kept = []

        def play(wav):
            folder = os.path.dirname(wav)
            self.plays.append(wav)
            # The prefetcher may create the next sentence while this one begins. That moves the
            # directory's own mtime to the real clock, behind the mocked future clock.
            with open(os.path.join(folder, "prefetching-next.wav"), "wb") as handle:
                handle.write(b"next")
            # As if another helper began ten minutes after this reading's sound had all been made.
            windows_voices.clean_stale(os.path.dirname(folder))
            kept.append(os.path.isdir(folder))

        with mock.patch.object(windows_voices.time, "time", return_value=future):
            output, error = self.run_stream(self.feed({"text": "One."}, {"text": "Two."}), play=play)
        self.assertEqual(error, [])
        self.assertEqual(kept, [True, True], "clean_stale swept a folder the stream was still using")
        self.assertEqual(output.getvalue().split(), ["began", "spoke"] * 2)
        self.assertEqual(len(self.plays), 2)

    def test_the_next_sentence_is_made_while_the_one_before_it_plays(self):
        self.made["Two."] = threading.Event()
        saw_next = []

        def play(wav):
            self.plays.append(wav)
            if len(self.plays) == 1:
                # While the first chunk is playing, the maker must already have made the second.
                saw_next.append(self.made["Two."].wait(5))

        output, error = self.run_stream(self.feed({"text": "One."}, {"text": "Two."}), play=play)
        self.assertEqual(error, [])
        self.assertEqual(saw_next, [True])
        self.assertEqual(output.getvalue().split(), ["began", "spoke"] * 2)
        self.assertEqual(self.texts(), ["One.", "Two."])

    def test_asked_to_stop_during_a_chunk_finishes_it_and_says_no_more(self):
        read_fd, write_fd = os.pipe()
        source = os.fdopen(read_fd, "rb")
        self.addCleanup(source.close)
        self.addCleanup(os.close, write_fd)
        playing, release = threading.Event(), threading.Event()
        plays = []

        def play(wav):
            plays.append(wav)
            if len(plays) == 1:
                playing.set()
                release.wait(5)

        output = io.StringIO()
        thread = threading.Thread(
            target=lambda: windows_voices.stream("Microsoft Test", 204.0, 1.0, source=source, output=output,
                                                 play=play, worker_factory=self.factory()), daemon=True)
        thread.start()
        try:
            for text in ("One.", "Two.", "Three."):
                os.write(write_fd, (json.dumps({"text": text}) + "\n").encode("utf-8"))
            os.write(write_fd, b'{"end": true}\n')
            self.assertTrue(playing.wait(5), "the first chunk did not begin")
            os.write(write_fd, b'{"stop": true}\n')
            # Give the helper time to read the ask while the first chunk is still playing.
            time.sleep(0.3)
            release.set()
            thread.join(10)
            self.assertFalse(thread.is_alive(), "the stream did not end after the ask to stop")
        finally:
            release.set()
        self.assertEqual(output.getvalue().split(), ["began", "spoke"])  # "Two." neither begun nor reported
        self.assertEqual(len(plays), 1)
        self.assertEqual(self.workers[0].closed, [True])  # stopped after the sentence: the worker ends at once

    def test_asked_to_stop_in_the_silence_before_a_chunk_says_nothing_of_it(self):
        read_fd, write_fd = os.pipe()
        source = os.fdopen(read_fd, "rb")
        self.addCleanup(source.close)
        self.addCleanup(os.close, write_fd)
        made = threading.Event()
        self.made["One."] = made
        output = io.StringIO()
        began = time.monotonic()
        thread = threading.Thread(
            target=lambda: windows_voices.stream("Microsoft Test", 204.0, 1.0, source=source, output=output,
                                                 play=self.play, worker_factory=self.factory()), daemon=True)
        thread.start()
        os.write(write_fd, (json.dumps({"text": "[[slnc 5000]] One."}) + "\n").encode("utf-8"))
        os.write(write_fd, (json.dumps({"text": "Two."}) + "\n").encode("utf-8"))
        os.write(write_fd, b'{"end": true}\n')
        self.assertTrue(made.wait(5), "the first chunk was not made")
        os.write(write_fd, b'{"stop": true}\n')
        thread.join(5)
        self.assertFalse(thread.is_alive(), "the stream did not end after the ask to stop")
        self.assertLess(time.monotonic() - began, 2.5)  # the five seconds of silence were cut short
        self.assertEqual(output.getvalue(), "")  # the chunk was not begun and not reported
        self.assertEqual(self.plays, [])
        self.assertEqual(self.workers[0].closed, [True])

    def test_a_pause_only_chunk_is_silence_reported_spoke_without_began(self):
        output, error = self.run_stream(self.feed({"text": "[[slnc 120]]"}, {"text": "One."}))
        self.assertEqual(error, [])
        self.assertEqual(output.getvalue().split(), ["spoke", "began", "spoke"])
        self.assertEqual(self.texts(), ["One."])  # silence is waited out here, not made by the voice
        self.assertEqual(len(self.plays), 1)
        self.assertEqual(len(self.workers), 1)

    def test_the_silence_after_the_first_words_is_part_of_the_sound(self):
        durations = []

        def play(wav):
            with wave.open(wav, "rb") as made:
                durations.append(made.getnframes() / float(made.getframerate()))

        output, error = self.run_stream(self.feed({"text": "One.[[slnc 500]] Two."}), play=play)
        self.assertEqual(error, [])
        self.assertEqual(output.getvalue().split(), ["began", "spoke"])
        self.assertEqual(self.texts(), ["One.", "Two."])
        self.assertAlmostEqual(durations[0], 0.7, places=2)  # 100 ms + 500 ms silence + 100 ms

    def test_the_end_of_the_input_ends_the_stream_like_end(self):
        output, error = self.run_stream(self.feed({"text": "One."}, {"text": "Two."}, end=False))
        self.assertEqual(error, [])
        self.assertEqual(output.getvalue().split(), ["began", "spoke"] * 2)
        self.assertEqual(self.workers[0].closed, [False])

    def test_a_chunk_the_worker_cannot_make_fails_the_stream_after_the_one_before_it(self):
        output = io.StringIO()
        with self.assertRaises(RuntimeError) as caught:
            self.run_stream(self.feed({"text": "One."}, {"text": "Two."}, {"text": "Three."}),
                            output=output, worker_factory=self.factory(fail_on="Two."))
        self.assertIn("this voice cannot say Two.", str(caught.exception))
        self.assertEqual(output.getvalue().split(), ["began", "spoke"])
        self.assertEqual(self.workers[0].closed, [True])

    def test_broken_lines_are_skipped_and_a_missing_text_is_not_a_chunk(self):
        lines = "not json\n[1, 2]\n" + json.dumps({"text": 5}) + "\n" + json.dumps({"text": "One."}) + "\n"
        output, error = self.run_stream(io.BytesIO(lines.encode("utf-8")))
        self.assertEqual(error, [])
        self.assertEqual(output.getvalue().split(), ["began", "spoke"])
        self.assertEqual(self.texts(), ["One."])


class StreamableVoiceTest(unittest.TestCase):
    """Windows's own voice is streamed on Windows, and VC_SPEECH_STREAM=0 keeps the sentence-per-process path."""

    def test_a_windows_voice_is_streamable_only_on_windows_and_not_when_switched_off(self):
        command = [sys.executable, os.path.join("voice_companion", "windows_voices.py")]
        with mock.patch.object(vc_controller.voices, "speech_command", return_value=command):
            with mock.patch.object(vc_controller.sys, "platform", "win32"), \
                    mock.patch.object(vc_controller, "STREAM_ENABLED", True):
                self.assertTrue(vc_controller._streamable("Microsoft Hazel"))
            with mock.patch.object(vc_controller.sys, "platform", "win32"), \
                    mock.patch.object(vc_controller, "STREAM_ENABLED", False):
                self.assertFalse(vc_controller._streamable("Microsoft Hazel"))
            with mock.patch.object(vc_controller.sys, "platform", "linux"), \
                    mock.patch.object(vc_controller, "STREAM_ENABLED", True):
                self.assertFalse(vc_controller._streamable("Microsoft Hazel"))


# A stand-in for windows_voices.py --stream: JSON lines on stdin, began/spoke on stdout, a file per said
# chunk, and the control lines `end` and `stop` the controller sends Windows's own helper. A sentence is
# held until the gate file "open" or its number (from one) is there, so a test can act while it is said.
WINDOWS_FAKE_STREAM = """import json
import os
import sys
import threading
import time

log, gate, controls = sys.argv[1], sys.argv[2], sys.argv[3]
state = {"stop": False, "end": False, "chunks": []}
ready = threading.Condition()


def reader():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        with ready:
            if item.get("stop"):
                state["stop"] = True
                with open(controls, "a", encoding="utf-8") as handle:
                    handle.write("stop\\n")
            elif item.get("end"):
                state["end"] = True
                with open(controls, "a", encoding="utf-8") as handle:
                    handle.write("end\\n")
            elif isinstance(item.get("text"), str):
                state["chunks"].append(item)
            ready.notify_all()
    with ready:
        state["end"] = True
        ready.notify_all()


threading.Thread(target=reader, daemon=True).start()
index = 0
while True:
    with ready:
        while index >= len(state["chunks"]) and not state["end"] and not state["stop"]:
            ready.wait(0.05)
        if state["stop"] or index >= len(state["chunks"]):
            break
        chunk = state["chunks"][index]
    text = chunk.get("text", "")
    stopped = False
    while text.startswith("[[slnc "):
        end = text.find("]]")
        milliseconds = int(text[9:end])
        deadline = time.time() + milliseconds / 1000.0
        while time.time() < deadline:
            with ready:
                if state["stop"]:
                    stopped = True
                    break
            time.sleep(0.01)
        if stopped:
            break
        text = text[end + 2:].lstrip()
    if stopped:
        break
    print("began", flush=True)
    with open(log, "a", encoding="utf-8") as handle:
        handle.write(text + "\\n")
    held = time.time()
    while not any(os.path.exists(os.path.join(gate, name)) for name in (str(index + 1), "open")):
        if time.time() - held > 30:
            break
        time.sleep(0.01)
    print("spoke", flush=True)
    index += 1
"""


class WindowsStreamControlTest(unittest.TestCase):
    """The controller's side of Windows's stream: the end and stop lines, and the cut, pause and resume rules."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        helper = os.path.join(self.tmp.name, "windows_voices.py")  # the name that makes the helper Windows's
        self.log = os.path.join(self.tmp.name, "spoken.log")
        self.controls = os.path.join(self.tmp.name, "controls.log")
        self.gate = os.path.join(self.tmp.name, "gate")
        os.mkdir(self.gate)
        support.write_executable(helper, WINDOWS_FAKE_STREAM)
        self.controller = vc_controller.Controller("unit")
        self.spawned = []
        real_popen = vc_controller.subprocess.Popen

        def popen(*args, **kwargs):
            self.spawned.append(real_popen(*args, **kwargs))
            return self.spawned[-1]

        patches = [
            mock.patch.object(vc_controller.sys, "platform", "win32"),  # the controller takes the Windows route
            mock.patch.object(vc_controller.voices, "speech_command",
                              return_value=[sys.executable, helper, self.log, self.gate, self.controls]),
            mock.patch.object(vc_controller.subprocess, "Popen", side_effect=popen),
            mock.patch.object(vc_controller, "STREAM_ENABLED", True),
            mock.patch.object(vc_controller, "RESUME_MODE", "restart"),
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
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            if proc.stdout is not None:
                proc.stdout.close()
            if proc.stdin is not None and not proc.stdin.closed:
                try:
                    proc.stdin.close()
                except OSError:
                    pass

    def add(self, reading_id, text, kind):
        return self.controller.enqueue({"text": text, "reading_id": reading_id, "voice": "Microsoft Test",
                                        "rate": 200, "kind": kind})

    def read(self, path):
        try:
            with open(path, encoding="utf-8") as handle:
                return handle.read()
        except OSError:
            return ""

    def said(self):
        return [line for line in self.read(self.log).split("\n") if line]

    def run_until(self, done, timeout=10.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            self.controller._move_on()
            if done():
                return
            time.sleep(0.02)
        self.fail("the controller did not get there: %s" % self.said())

    def idle(self):
        return (self.controller.current is None and self.controller.replay_reading is None
                and not self.controller.queue)

    def let_go(self):
        with open(os.path.join(self.gate, "open"), "w", encoding="utf-8"):
            pass

    def test_a_cut_stops_the_windows_stream_with_the_stop_line_and_never_begins_the_next_sentence(self):
        self.add("u", "One. Two. Three.", "update")
        self.run_until(lambda: self.said() == ["One."])  # held while it is being said
        update = self.controller.current
        self.add("f", "The final reply.", "final")  # a cut: the controller writes {"stop": true}
        self.let_go()
        self.run_until(self.idle)
        said = self.said()
        self.assertEqual(len(said), 2, said)
        self.assertEqual(said[0], "One.")
        self.assertTrue(said[1].endswith("The final reply."), said)
        self.assertNotIn("Two.", said)
        self.assertEqual(self.controller.moves, 2)  # "One." and the final reply; not "Two."
        self.assertEqual(update.status, "cut")
        self.assertEqual([reading.status for reading in self.controller.history], ["played"])
        self.assertEqual(len(self.spawned), 2)  # one stream for each reading; the cut one was not started again
        controls = self.read(self.controls).split()
        self.assertIn("end", controls)  # the input was ended with the line, not only closed
        self.assertIn("stop", controls)

    def test_a_pause_ends_the_windows_stream_and_resume_starts_its_sentence_again(self):
        self.add("f", "One. Two.", "final")
        self.run_until(lambda: self.said() == ["One."])  # held while it is being said
        self.assertTrue(self.controller.pause()["paused"])
        self.assertEqual(self.controller.live_chunk, 0)
        self.assertIsNotNone(self.spawned[0].poll())  # the paused stream's process has ended
        self.let_go()
        self.assertTrue(self.controller.resume()["playing"])  # the sentence it was in, again
        self.run_until(self.idle)
        self.assertEqual(self.said(), ["One.", "One.", "Two."])
        self.assertEqual(len(self.spawned), 2)  # one stream before the pause, one after it
        self.assertEqual(self.controller.history[0].status, "played")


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

    def test_a_stream_writes_three_sentences_to_wav_files_through_one_voice_worker(self):
        # No sound: `play` keeps each chunk's WAV instead of playing it, and the real voice is asked
        # through windows_voices.stream, one PowerShell worker for the reading.
        rows, default = windows_voices.list_voices()
        voice = default or rows[0]["name"]
        kept = os.path.join(self.dir, "streamed")
        os.makedirs(kept)
        played = []

        def keep(wav):
            target = os.path.join(kept, "%02d.wav" % len(played))
            shutil.copyfile(wav, target)
            played.append(target)

        sentences = ["One sentence is said here.", "A second sentence follows.", "And the third ends the reading."]
        lines = "".join(json.dumps({"text": text, "rate": 204, "volume": 1.0}) + "\n" for text in sentences)
        lines += '{"end": true}\n'
        output = io.StringIO()
        windows_voices.stream(voice, 204.0, 1.0, source=io.BytesIO(lines.encode("utf-8")), output=output, play=keep)
        self.assertEqual(output.getvalue().split(), ["began", "spoke"] * 3)
        self.assertEqual(len(played), 3)
        seconds = []
        for path in played:
            with wave.open(path, "rb") as wav:
                seconds.append(wav.getnframes() / float(wav.getframerate()))
        for length in seconds:
            self.assertGreater(length, 0.3, (voice, seconds))
        self.assertGreater(sum(seconds), 2.0)


if __name__ == "__main__":
    unittest.main()
