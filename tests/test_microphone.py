#!/usr/bin/env python3
"""A microphone in use holds speech back: what counts as one, and what is never taken for one.

Every value here is injected. Nothing opens a microphone, the real reader is only asked to
read properties, and no test makes a sound.
"""
import os
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from voice_companion import microphone  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: nothing; subprocess is a stand-in here.
REACHES = []

CORESPEECH = "com.apple.CoreSpeech"
DEVICE = ("device", "a program that records", 0)
DICTATION = ("dictation", "dictation", 826)


class ScriptedReader:
    """Gives, one look after another, the snapshots a test wrote down."""

    def __init__(self, *snapshots):
        self.snapshots = list(snapshots)

    def snapshot(self, want_programs=False):
        return self.snapshots.pop(0) if len(self.snapshots) > 1 else self.snapshots[0]

    def programs(self):
        return [(1234, "com.example.Recorder")]


class Headset:
    """One device for input and output, and the built-in dictation at work (half a core) while `busy`."""

    def __init__(self, clock):
        self.clock, self.busy, self.cpu, self.at = clock, False, 50.0, None

    def snapshot(self, want_programs=False):
        if self.at is not None and self.busy:
            self.cpu += (self.clock.now - self.at) * 0.5
        self.at = self.clock.now
        return snap(input_running=True, same_device=True, programs=((826, CORESPEECH),), flag=True, pid=826,
                    cpu=self.cpu)

    def programs(self):
        return [(826, CORESPEECH)]


def snap(input_running=False, same_device=False, programs=None, flag=False, pid=None, cpu=None):
    return microphone.Snapshot(input_running, same_device, programs, flag, pid, cpu)


class Clock:
    def __init__(self, start=1000.0, step=0.2):
        self.now, self.step = start, step

    def __call__(self):
        self.now += self.step
        return self.now


class DictationTest(unittest.TestCase):
    """In progress when the input flag of Apple's speech service is on and its process is busy, twice running."""

    def run_polls(self, plan, every=0.2):
        """plan: (input flag, busy) per poll. Returns what the detector said at each poll."""
        detector, now, cpu, said = microphone.Dictation(), 1000.0, 50.0, []
        for flag, busy in plan:
            now += every
            if busy:
                cpu += every * 0.5  # half a core
            said.append(detector.update(flag, 826, cpu if flag else None, now))
        return said

    def test_the_flag_on_and_the_process_idle_is_nothing(self):
        self.assertFalse(any(self.run_polls([(True, False)] * 60)))

    def test_the_flag_on_and_the_process_busy_for_two_readings_is_a_dictation(self):
        said = self.run_polls([(True, True)] * 20)
        self.assertEqual(said[:5], [False] * 5)  # the readings are half a second apart or more
        self.assertTrue(all(said[8:]))
        self.assertTrue(any(said))

    def test_one_burst_of_work_is_not_a_dictation(self):
        plan = [(True, False)] * 5 + [(True, True)] + [(True, False)] * 30
        self.assertFalse(any(self.run_polls(plan)))

    def test_without_the_flag_no_amount_of_work_counts(self):
        self.assertFalse(any(self.run_polls([(False, True)] * 40)))

    def test_when_the_work_stops_the_detector_says_so_within_a_reading_or_two(self):
        said = self.run_polls([(True, True)] * 20 + [(True, False)] * 12)
        self.assertTrue(said[19])
        self.assertFalse(said[-1])
        self.assertFalse(said[19 + 5])  # within about a second of the last of the work

    def test_a_process_that_cannot_be_read_is_no_signal(self):
        detector = microphone.Dictation()
        for number in range(30):
            self.assertFalse(detector.update(True, 826, None, 1000.0 + number * 0.2))
        self.assertFalse(detector.update(True, None, 50.0, 1100.0))

    def test_a_process_that_changes_starts_the_count_again(self):
        detector, now, cpu = microphone.Dictation(), 1000.0, 50.0
        for _ in range(20):
            now, cpu = now + 0.2, cpu + 0.1
            detector.update(True, 826, cpu, now)
        self.assertTrue(detector.update(True, 826, cpu + 0.1, now + 0.2))
        self.assertFalse(detector.update(True, 900, 7.0, now + 0.4))


class LookTest(unittest.TestCase):
    """What the signals together make of a look."""

    def looks(self, snapshots, own=()):
        mic = microphone.Microphone(ScriptedReader(*snapshots), Clock())
        return [mic.look(own) for _ in snapshots], mic

    def test_the_input_flag_of_apples_speech_service_alone_is_not_a_microphone(self):
        # The trap: it is on for the whole of every reading by a voice of ours.
        trap = snap(programs=((826, CORESPEECH),), flag=True, pid=826, cpu=50.0)
        found, _mic = self.looks([trap] * 30)
        self.assertEqual(set().union(*found), set())

    def test_the_default_input_device_running_is_a_program_that_records(self):
        found, _mic = self.looks([snap(input_running=True)])
        self.assertEqual(found[0], {DEVICE})

    def test_with_one_device_for_both_the_device_means_nothing(self):
        # A headset: the device runs whenever we speak. Only programs that record count.
        ours = snap(input_running=True, same_device=True, programs=((826, CORESPEECH), (4242, "our.own.python")))
        found, _mic = self.looks([ours], own={4242})
        self.assertEqual(found[0], set())

    def test_with_one_device_for_both_a_program_that_records_is_named(self):
        shared = snap(input_running=True, same_device=True,
                      programs=((826, CORESPEECH), (4242, "our.own.python"), (900, "com.example.Call")))
        found, _mic = self.looks([shared], own=lambda: {4242})
        self.assertEqual(found[0], {("program", "com.example.Call", 900)})

    def test_a_flag_with_no_work_behind_it_is_not_a_dictation_even_with_other_signals_quiet(self):
        found, _mic = self.looks([snap(flag=True, pid=826, cpu=50.0)] * 40)
        self.assertEqual(set().union(*found), set())

    def test_a_dictation_is_found_when_the_process_works(self):
        plan = [snap(flag=True, pid=826, cpu=50.0 + 0.1 * number) for number in range(30)]
        found, mic = self.looks(plan)
        self.assertEqual(found[0], set())
        self.assertEqual(found[-1], {DICTATION})
        self.assertIn("dictation", mic.reason(found[-1]))
        self.assertIn(CORESPEECH, mic.reason(found[-1]))

    def test_a_look_that_finds_nothing_to_read_is_a_quiet_microphone(self):
        mic = microphone.Microphone(ScriptedReader(None), Clock())
        self.assertEqual(mic.look(), frozenset())

    def test_names_say_who_has_the_microphone(self):
        mic = microphone.Microphone(ScriptedReader(snap()), Clock())
        self.assertEqual(mic.names({DICTATION}), ["the Mac's built-in dictation"])
        self.assertEqual(mic.names({DEVICE}), ["com.example.Recorder (process 1234)"])
        self.assertEqual(mic.names({("program", "com.example.Call", 900)}), ["com.example.Call (process 900)"])

    def test_the_names_of_a_device_leave_out_the_speech_service_and_what_is_ours(self):
        class Reader(ScriptedReader):
            def programs(self):
                return [(826, CORESPEECH), (4242, "our.own.python")]

        mic = microphone.Microphone(Reader(snap()), Clock())
        self.assertEqual(mic.names({DEVICE}, own={4242}), ["a program (macOS does not say which)"])


class WatchTest(unittest.TestCase):
    """Holds, releases, what was there at the first look, and the ceiling."""

    def feed(self, plan, every=0.2, start=1000.0, ceiling=600.0):
        """plan: a set of keys for each look. Returns [(seconds since the start, event)]."""
        watch, events = microphone.Watch(ceiling=ceiling), []
        for number, users in enumerate(plan):
            now = start + number * every
            event = watch.update(users, now)
            if event:
                events.append((round(now - start, 1), event))
        return events

    def test_speech_is_held_at_once_and_released_a_second_after_the_microphone_is_free(self):
        quiet, busy = set(), {DEVICE}
        events = self.feed([quiet] * 12 + [busy] * 10 + [quiet] * 15)
        self.assertEqual(events[0], (2.4, "hold"))
        self.assertEqual(events[1][1], "free")
        self.assertAlmostEqual(events[1][0] - 4.2, 1.0, delta=0.21)  # 1.0 s after the last look that saw it

    def test_a_flicker_is_not_a_release(self):
        busy, quiet = {DEVICE}, set()
        plan = [quiet] * 12 + [busy] * 5 + [quiet] * 2 + [busy] * 5 + [quiet] * 2 + [busy] * 5 + [quiet] * 10
        events = self.feed(plan)
        self.assertEqual([event for _at, event in events], ["hold", "free"])

    def test_the_built_in_dictation_is_over_only_after_a_second_and_a_half(self):
        plan = [set()] * 12 + [{DICTATION}] * 10 + [set()] * 15
        events = self.feed(plan)
        self.assertEqual([event for _at, event in events], ["hold", "free"])
        self.assertAlmostEqual(events[1][0] - 4.2, 1.5, delta=0.21)

    def test_whatever_is_there_at_the_first_look_is_background_until_it_stops_once(self):
        busy, quiet = {DEVICE}, set()
        # In use from the first look and never idle: never held.
        self.assertEqual(self.feed([busy] * 200), [])
        # Idle once, then in use again: that is a person.
        events = self.feed([busy] * 20 + [quiet] * 3 + [busy] * 10 + [quiet] * 10)
        self.assertEqual([event for _at, event in events], ["hold", "free"])

    def test_a_dictation_busy_from_the_first_look_and_never_idle_is_ignored(self):
        self.assertEqual(self.feed([{DICTATION}] * 300), [])

    def test_a_new_use_beside_an_ignored_one_counts(self):
        background, call = ("program", "com.example.Filter", 7), ("program", "com.example.Call", 9)
        plan = [{background}] * 15 + [{background, call}] * 10 + [{background}] * 10
        events = self.feed(plan)
        self.assertEqual([event for _at, event in events], ["hold", "free"])

    def test_a_hold_that_nothing_changes_for_the_ceiling_is_released_and_the_program_ignored(self):
        plan = [set()] * 12 + [{DEVICE}] * 40
        events = self.feed(plan, ceiling=5.0)
        self.assertEqual([event for _at, event in events], ["hold", "ceiling"])
        self.assertAlmostEqual(events[1][0] - events[0][0], 5.0, delta=0.21)
        # And it does not hold again while it goes on.
        self.assertEqual(self.feed([set()] * 12 + [{DEVICE}] * 200 + [set()] * 10, ceiling=5.0)[-1][1], "ceiling")

    def test_a_change_of_program_starts_the_ceiling_again(self):
        first, second = ("program", "a.b", 1), ("program", "c.d", 2)
        plan = [set()] * 12 + [{first}] * 20 + [{second}] * 20 + [{first}] * 20
        events = self.feed(plan, ceiling=5.0)
        self.assertEqual([event for _at, event in events], ["hold"])

    def test_a_controller_that_stood_still_in_the_first_look_has_not_used_it_up(self):
        # It prepared its first reading for three seconds on a busy machine, with nothing looked at meanwhile: that
        # time used the first look up, and a dictation in use from the first look was found only after it.
        watch = microphone.Watch(ceiling=600.0)
        self.assertIsNone(watch.update(set(), 1000.0))
        for number in range(15):  # in use since the first look, and never stopped: background
            self.assertIsNone(watch.update({DEVICE}, 1003.0 + number * 0.2, stood_still=True))
        # A pause with nothing to look at is no standing still: it counts whole, as before.
        idle = microphone.Watch(ceiling=600.0)
        self.assertIsNone(idle.update(set(), 1000.0))
        self.assertEqual(idle.update({DEVICE}, 1003.0), "hold")

    def test_after_a_gap_nothing_seen_before_counts(self):
        watch = microphone.Watch(ceiling=600.0)
        for number in range(12):
            watch.update(set(), 1000.0 + number * 0.2)
        self.assertEqual(watch.update({DEVICE}, 1003.0), "hold")
        # Nobody looked for a minute; the microphone is in use as before. It is held again, from this look.
        self.assertEqual(watch.update({DEVICE}, 1063.0), "hold")

    def held_then_a_gap(self):
        """A Watch that held speech for a device, and then nobody looked for a minute. Return it."""
        watch = microphone.Watch(ceiling=600.0)
        for number in range(12):
            watch.update(set(), 1000.0 + number * 0.2)
        self.assertEqual(watch.update({DEVICE}, 1003.0), "hold")
        return watch

    @staticmethod
    def looks(watch, plan, start, every=0.2):
        """A look for each set of keys in `plan`, from `start` on. Return [(seconds after `start`, event)]."""
        events = []
        for number, users in enumerate(plan):
            event = watch.update(users, start + number * every)
            if event:
                events.append((round(number * every, 1), event))
        return events

    def test_a_hold_that_a_gap_outlived_is_over_when_nothing_is_in_use_after_it(self):
        # The Mac slept while speech was held, and the microphone was set free meanwhile. The hold was forgotten
        # with the rest, and nothing said it had ended. It ends once nothing has been found for two seconds and
        # a half from the first look after the gap: the built-in dictation needs a second to be found again, and
        # then counts for a second and a half after it was last seen, as ever.
        self.assertEqual(microphone.LAPSED_SECONDS, 2.5)
        watch = self.held_then_a_gap()
        events = self.looks(watch, [set()] * 20, 1063.0)
        self.assertEqual([event for _after, event in events], ["free"])
        self.assertAlmostEqual(events[0][0], microphone.LAPSED_SECONDS, delta=0.21)
        self.assertFalse(watch.holding)

    def test_a_microphone_found_in_use_after_the_gap_holds_again_and_is_free_as_ever(self):
        watch = self.held_then_a_gap()
        events = self.looks(watch, [set()] * 3 + [{DEVICE}] * 5 + [set()] * 15, 1063.0)
        self.assertEqual([event for _after, event in events], ["hold", "free"])
        self.assertEqual(events[0][0], 0.6)
        self.assertAlmostEqual(events[1][0] - 1.4, 1.0, delta=0.21)  # a second after the last look that saw it

    def test_a_second_gap_before_the_hold_is_over_starts_the_wait_again(self):
        # The controller stood still twice in a row, and the dictation's readings start again after each gap.
        watch = self.held_then_a_gap()
        self.assertIsNone(watch.update(set(), 1063.0))
        self.assertIsNone(watch.update(set(), 1070.0))
        self.assertIsNone(watch.update(set(), 1072.4))
        self.assertEqual(watch.update(set(), 1072.6), "free")

    def test_a_dictation_that_goes_on_through_a_gap_keeps_the_hold(self):
        # On a headset (one device for input and output) the built-in dictation is the only signal, and its
        # readings of the CPU start again after a gap, so it is found again only after a second of looks.
        # The first look after the gap let the hold go, and a reply was read over the user's dictation.
        clock = types.SimpleNamespace(now=1000.0)
        reader = Headset(clock)
        mic = microphone.Microphone(reader, lambda: clock.now)
        watch = microphone.Watch(ceiling=600.0)

        def looks(seconds, busy):
            reader.busy, events = busy, []
            for _ in range(int(round(seconds / 0.2))):
                clock.now = round(clock.now + 0.2, 1)
                event = watch.update(mic.look(()), clock.now)
                if event:
                    events.append(event)
            return events

        self.assertEqual(looks(3.0, False), [])
        self.assertEqual(looks(2.0, True), ["hold"])
        clock.now += microphone.GAP_SECONDS + 0.5  # the controller stood still; the user went on dictating
        self.assertEqual(looks(3.0, True), ["hold"])  # found again before the wait was over: never let go
        self.assertEqual(looks(4.0, False), ["free"])  # the dictation stopped: over as ever


class ReaderTest(unittest.TestCase):
    def test_the_real_reader_reads_this_mac_without_error(self):
        # Reads properties of CoreAudio and libproc. It never opens a microphone, and nothing is recorded.
        reader = microphone.CoreAudioReader()
        began = time.time()
        found = reader.snapshot(want_programs=True)
        self.assertLess(time.time() - began, 3.0)
        if found is None:
            self.skipTest("this machine has no audio system to ask")
        self.assertIsInstance(found.input_running, bool)
        self.assertIsInstance(found.same_device, bool)
        self.assertIsInstance(found.programs, tuple)
        for pid, bundle in found.programs:
            self.assertIsInstance(pid, int)
            self.assertIsInstance(bundle, str)
        self.assertIn(found.dictation_cpu is None, (True, False))
        self.assertIsInstance(reader.programs(), list)
        # A few looks in a row are as cheap as they must be to be made five times a second.
        began = time.time()
        for _ in range(20):
            reader.snapshot()
        self.assertLess((time.time() - began) / 20, 0.05)
        # A process of another user, or one that is gone, has no CPU to read.
        self.assertIsNone(reader.cpu_seconds(2 ** 22 + 12345))
        self.assertGreater(reader.cpu_seconds(os.getpid()), 0.0)

    def test_the_cpu_of_a_process_can_be_asked_first_and_a_bad_question_is_no_signal(self):
        reader = microphone.CoreAudioReader()  # nothing has been loaded yet
        seconds = reader.cpu_seconds(os.getpid())
        if seconds is None:
            self.skipTest("this machine has no libproc to ask")
        self.assertGreater(seconds, 0.0)
        for bad in (None, "no", -1, 0):
            self.assertIsNone(reader.cpu_seconds(bad), bad)

    def test_the_stand_in_is_read_from_a_file_and_a_missing_file_is_a_quiet_mac(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "mic.txt")
            reader = microphone.StandInReader(path)
            quiet = reader.snapshot()
            self.assertEqual((quiet.input_running, quiet.same_device, quiet.dictation_flag), (False, False, False))
            self.assertEqual(reader.programs(), [])
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("input running  # a call\nsame device\nprogram 900 com.example.Call\n"
                             "dictation flag\n")
            found = reader.snapshot()
            self.assertTrue(found.input_running)
            self.assertTrue(found.same_device)
            self.assertEqual(found.programs, ((900, "com.example.Call"),))
            self.assertTrue(found.dictation_flag)
            self.assertEqual((found.dictation_pid, found.dictation_cpu), (826, 100.0))
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("dictation busy\n")
            time.sleep(0.2)
            self.assertGreater(reader.snapshot().dictation_cpu, 100.05)  # the work shows as CPU, as the real one does

    def test_the_default_reader_is_never_the_real_microphone_under_a_stand_in_voice(self):
        saved = {name: os.environ.get(name) for name in ("VC_SAY", "VC_MIC")}
        try:
            os.environ["VC_SAY"] = "/bin/true"
            os.environ.pop("VC_MIC", None)
            self.assertIsInstance(microphone.default_reader(), microphone.NullReader)
            os.environ["VC_MIC"] = "/nonexistent"
            self.assertIsInstance(microphone.default_reader(), microphone.StandInReader)
            os.environ.pop("VC_SAY")
            os.environ.pop("VC_MIC")
            # The real reader is CoreAudio's, so it is asked for as macOS asks.
            with mock.patch.object(microphone.sys, "platform", "darwin"):
                self.assertIsInstance(microphone.default_reader(), microphone.CoreAudioReader)
        finally:
            for name, value in saved.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value


def _pipewire_block(number, source, name, process=None, extra=()):
    """One block of `pactl list source-outputs` as PipeWire 1.6.2's pulse server prints it (seen in a container with
    a null sink and a virtual source; the program names are made up, and the lines that name the machine are left out)."""
    lines = ["Source Output #%d" % number, "\tDriver: PipeWire", "\tOwner Module: n/a", "\tClient: %d" % (number - 3),
             "\tSource: %d" % source, "\tSample Specification: s16le 2ch 44100Hz",
             "\tChannel Map: front-left,front-right",
             '\tFormat: pcm, format.sample_format = "\\"s16le\\""  format.rate = "44100"  format.channels = "2"',
             "\tCorked: no", "\tMute: no",
             "\tVolume: front-left: 65536 / 100% / 0.00 dB,   front-right: 65536 / 100% / 0.00 dB",
             "\t        balance 0.00", "\tBuffer Latency: 0 usec", "\tSource Latency: 0 usec",
             "\tResample method: PipeWire", "\tProperties:",
             '\t\tapplication.name = "%s"' % name, '\t\tmedia.name = "%s"' % name]
    if process:
        lines += ['\t\tapplication.process.id = "%d"' % process[0], '\t\tapplication.process.binary = "%s"' % process[1]]
    lines += ["\t\t" + line for line in extra]
    lines += ['\t\tmedia.class = "Stream/Input/Audio"', '\t\tnode.driver-id = "49"']
    return "\n".join(lines) + "\n"


class PulseReaderTest(unittest.TestCase):
    PACTL = """Source Output #12
\tState: RUNNING
\tSource: 3
\tProperties:
\t\tapplication.name = "Discord"
\t\tapplication.process.id = "900"

Source Output #13
\tState: CORKED
\tSource: 3
\tProperties:
\t\tapplication.name = "A music player"
\t\tapplication.process.id = "901"
"""
    # Recorders as they were seen: one on an input (a virtual source), one on the monitor of the default sink
    # (parec --device=@DEFAULT_MONITOR@ and --device=NAME.monitor print the same), one on the default source when
    # that is the monitor (no stream.capture.sink then), and a PipeWire program that records the sink itself.
    OUTPUTS = "\n".join([
        _pipewire_block(72, 60, "Dictation Pad", (70, "dictation-pad"), ['target.object = "test_mic"']),
        _pipewire_block(73, 52, "Screen Recorder", (68, "screen-recorder"),
                        ['target.object = "test_out"', 'stream.capture.sink = "true"']),
        _pipewire_block(75, 52, "Tape Deck", (71, "tape-deck")),
        _pipewire_block(77, 52, "Loop Catcher", None, ['stream.capture.sink = "true"', 'target.object = "test_out"']),
    ])
    SOURCES = ("52\ttest_out.monitor\tPipeWire\tfloat32le 2ch 48000Hz\tIDLE\n"
               "60\ttest_mic\tPipeWire\tfloat32le 2ch 48000Hz\tRUNNING\n")

    def pactl(self, outputs, sources=None):
        """A stand-in for subprocess.run that answers the two questions; `sources` None fails the second.
        The questions asked are kept in self.asked."""
        self.asked = []

        def run(args, **kwargs):
            self.asked.append(" ".join(args[1:]))
            if args[1:] == ["list", "source-outputs"]:
                return types.SimpleNamespace(returncode=0, stdout=outputs)
            if args[1:] == ["list", "short", "sources"] and sources is not None:
                return types.SimpleNamespace(returncode=0, stdout=sources)
            return types.SimpleNamespace(returncode=1, stdout="")
        return mock.patch.object(microphone.subprocess, "run", side_effect=run)

    def test_only_a_running_source_output_counts(self):
        self.assertEqual(microphone._parse_source_outputs(self.PACTL), [(900, "Discord", 3)])

    def test_a_corked_output_is_not_a_microphone_in_use(self):
        self.assertEqual(microphone._parse_source_outputs("Source Output #13\n\tState: CORKED\n"), [])

    def test_pipewires_pactl_says_corked_instead_of_state(self):
        text = ("Source Output #474\n\tCorked: no\n\tProperties:\n"
                '\t\tapplication.name = "parec"\n\t\tapplication.process.id = "29408"\n')
        self.assertEqual(microphone._parse_source_outputs(text), [(29408, "parec", None)])
        paused = text.replace("Corked: no", "Corked: yes")
        self.assertEqual(microphone._parse_source_outputs(paused), [])

    def test_each_recording_names_the_source_it_records_from(self):
        self.assertEqual(microphone._parse_source_outputs(self.OUTPUTS),
                         [(70, "Dictation Pad", 60), (68, "Screen Recorder", 52), (71, "Tape Deck", 52),
                          (0, "Loop Catcher", 52)])
        self.assertEqual(microphone._parse_monitors(self.SOURCES), {52})
        self.assertEqual(microphone._parse_monitors(""), set())

    def test_a_recording_of_what_plays_is_no_microphone_and_one_of_an_input_is(self):
        reader = microphone.PulseReader("/usr/bin/pactl")
        with self.pactl(self.OUTPUTS, self.SOURCES):
            snapshot = reader.snapshot(want_programs=True)
            self.assertTrue(snapshot.input_running)
            self.assertEqual(snapshot.programs, ((70, "Dictation Pad"),))
            self.assertEqual(reader.programs(), [(70, "Dictation Pad")])
        monitors_only = "\n".join(self.OUTPUTS.split("\n\n")[1:])     # the three on the monitor, none on the input
        with self.pactl(monitors_only, self.SOURCES):
            self.assertFalse(reader.snapshot().input_running)
            self.assertEqual(reader.programs(), [])
            self.assertEqual(microphone.Microphone(reader).look(), frozenset())
        with self.pactl(self.OUTPUTS, self.SOURCES):
            self.assertEqual(microphone.Microphone(reader).look(), frozenset({DEVICE}))

    def test_a_source_the_list_does_not_name_is_still_a_microphone(self):
        """A recording whose source is not in the list (it went between the two calls, or the block names none)
        counts, as every recording did before monitors were told apart."""
        reader = microphone.PulseReader("/usr/bin/pactl")
        with self.pactl(self.OUTPUTS.replace("Source: 60", "Source: 61"), self.SOURCES):
            self.assertEqual(reader.programs(), [(70, "Dictation Pad")])
        with self.pactl(self.PACTL.replace("\tSource: 3\n", ""), self.SOURCES):
            self.assertEqual(reader.programs(), [(900, "Discord")])

    def test_the_sources_are_asked_only_while_something_records(self):
        reader = microphone.PulseReader("/usr/bin/pactl")
        with self.pactl("", self.SOURCES):
            self.assertIs(reader.snapshot().input_running, False)
        self.assertEqual(self.asked, ["list source-outputs"])
        with self.pactl(self.PACTL.split("\n\n")[1], self.SOURCES):    # a corked one only
            self.assertIs(reader.snapshot().input_running, False)
        self.assertEqual(self.asked, ["list source-outputs"])
        with self.pactl(self.OUTPUTS, self.SOURCES):
            reader.snapshot()
        self.assertEqual(self.asked, ["list source-outputs", "list short sources"])

    def test_snapshot_reports_the_programs_and_what_it_could_not_read(self):
        reader = microphone.PulseReader("/usr/bin/pactl")
        with self.pactl(self.PACTL, ""):
            snapshot = reader.snapshot(want_programs=True)
            self.assertTrue(snapshot.input_running)
            self.assertEqual(snapshot.programs, ((900, "Discord"),))
            self.assertEqual(reader.programs(), [(900, "Discord")])
        with mock.patch.object(microphone.subprocess, "run", side_effect=OSError("no pactl")):
            self.assertIs(reader.snapshot(), microphone.EMPTY)
        with self.pactl(self.OUTPUTS, None):                       # the second call fails: cannot tell
            self.assertIs(reader.snapshot(want_programs=True), microphone.EMPTY)
            self.assertEqual(reader.programs(), [])


if __name__ == "__main__":
    unittest.main()

if sys.platform == "win32":  # skipped on Windows, for the reason given
    import unittest as _win_unittest
    _win_skip = _win_unittest.skip("reads CoreAudio on the Mac and pactl on Linux")
    for _win_name, _win_value in list(globals().items()):
        if (isinstance(_win_value, type) and issubclass(_win_value, _win_unittest.TestCase)
                and _win_value is not _win_unittest.TestCase):
            globals()[_win_name] = _win_skip(_win_value)
