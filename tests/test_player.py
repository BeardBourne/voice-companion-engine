#!/usr/bin/env python3
"""The device player: sound is queued, fed to PortAudio from its own code, and heard.

A stand-in for sounddevice records what was written and can say when the
device's buffer ran dry, so a hole inside a piece is told from the silence
between pieces. A second one plays PortAudio's blocking stream on macOS in
miniature: a ring sized as PortAudio sizes it, and a device that takes one
bite from it at a time. Nothing here makes sound.
"""
import os
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from voice_companion.engines import server  # noqa: E402

RATE = 22050
BLOCK = int(RATE * server.BLOCK_SECONDS)  # frames in one write() block


class FakeStream:
    """Stands in for sounddevice's blocking stream: records frames, plays nothing."""

    DEVICE_SECONDS = 0.05  # what the device itself holds, past the ring

    def __init__(self, samplerate, channels, dtype, blocksize, ring=4096, **options):
        self.kwargs = dict(options, samplerate=samplerate, blocksize=blocksize)
        self.sample_rate = samplerate
        self.ring = int(ring)  # PortAudio sizes its ring itself, whatever the blocksize
        self.latency = self.ring / float(samplerate) + self.DEVICE_SECONDS
        self.buffered = 0
        self.calls = 0
        self.dry_on = set()  # write call numbers whose write reports an empty buffer
        self.frames = []  # the frames of each write, in order
        self.started = self.stopped = self.closed = self.aborted = 0
        self.hold = threading.Event()  # clear it and the device stops taking frames
        self.hold.set()

    @property
    def write_available(self):
        return self.ring - self.buffered

    def write(self, chunk):
        self.hold.wait(5.0)
        self.calls += 1
        frames = len(chunk)
        self.frames.append(frames)
        self.buffered += frames
        # The device takes what fits at once, unless a test says it is holding.
        taken = max(0, self.buffered - self.ring)
        self.buffered -= taken
        return self.calls in self.dry_on

    def start(self):
        self.started += 1

    def stop(self):
        self.stopped += 1

    def abort(self):
        self.aborted += 1
        self.buffered = 0

    def close(self):
        self.closed += 1


class FakeModule:
    def __init__(self, stream=FakeStream, **device):
        self.stream = stream
        self.device = device  # what the stand-in device is like
        self.streams = []

    def OutputStream(self, **kwargs):
        stream = self.stream(**dict(kwargs, **self.device))
        self.streams.append(stream)
        return stream


SPEAKERS_HIGH_LATENCY = 0.0403  # sounddevice's default latency on a MacBook's speakers


def portaudio_mac_sizes(rate, blocksize, latency, device_max, fixed=0, device_min=14):
    """The device buffer and the ring, in frames, that PortAudio 19.7 gives a
    blocking output stream on macOS: CalculateOptimalBufferSize,
    setBestFramesPerBuffer and computeRingBufferSize in its CoreAudio code.

    `device_max` and `device_min` bound the device's own buffer, and `fixed` is
    its latency in frames. With the speakers' default latency, a half-second
    blocksize and a 4096-frame device buffer this gives the 16384-frame ring the
    speakers have; a quiet probe that wrote only zeros measured them.
    """
    latency = SPEAKERS_HIGH_LATENCY if latency is None else latency
    host = max(int(latency * rate) - fixed, 1)
    if blocksize:
        host = -(-host // blocksize) * blocksize  # the next multiple of the blocksize
    host = max(device_min, min(device_max, host))
    ring = max(int(latency * rate * 2 + 0.5), 3 * host, 4)
    return host, 1 << (ring - 1).bit_length()  # rounded up to a power of two


class RingStream:
    """PortAudio's blocking stream on macOS in miniature, playing nothing.

    What is written goes into a ring, sized as PortAudio sizes it and full of
    silence at the start, as PortAudio's is. The device takes one bite at each
    tick(): the blocksize when the stream has one, else one device buffer. A bite
    the ring cannot fill is made up with silence and raises the underflow flag,
    which the next write reports.
    """

    def __init__(self, samplerate, channels, dtype, blocksize, latency=None, device_max=2048):
        self.host, self.ring = portaudio_mac_sizes(samplerate, blocksize, latency, device_max)
        self.bite = blocksize or self.host
        self.latency = (self.host + self.ring) / float(samplerate)
        self.content = self.ring
        self.flag = False
        self.running = True
        self.cond = threading.Condition()

    @property
    def write_available(self):
        with self.cond:
            return self.ring - self.content

    def write(self, chunk):
        left = len(chunk)
        with self.cond:
            while left:
                while self.running and self.content >= self.ring:
                    self.cond.wait(0.05)
                if not self.running:
                    raise RuntimeError("the stream was stopped")
                put = min(left, self.ring - self.content)
                self.content += put
                left -= put
            flag, self.flag = self.flag, False
        return flag

    def tick(self):
        with self.cond:
            if self.content < self.bite:
                self.flag = True
            self.content -= min(self.content, self.bite)
            self.cond.notify_all()

    def start(self):
        with self.cond:
            self.running = True

    def stop(self):
        with self.cond:
            self.running = False
            self.cond.notify_all()

    abort = close = stop


def pcm(blocks):
    """Silence for a piece of `blocks` write-blocks, as 32-bit floats."""
    return b"\x00" * (blocks * BLOCK * server.BYTES_PER_SAMPLE)


class PlayerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # The underflow log goes where the whole state goes; the module read
        # VC_HOME when it loaded, so the test points it at its own folder.
        patcher = mock.patch.object(server.state, "VC_HOME", self.tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.module = FakeModule()
        # The Mac's default output is the stand-in's, so no test reads the
        # hardware, and a move is told by patching it for a moment.
        uid = mock.patch.object(server, "_default_output_uid", return_value="uid-test")
        uid.start()
        self.addCleanup(uid.stop)

    def player(self, settings=(0, server.MAC_LATENCY_SECONDS), module=None, rate=RATE):
        """A player opened with these stream settings; the Mac's unless a test says otherwise."""
        with mock.patch.object(server, "_stream_settings", return_value=settings):
            player = server._DevicePlayer(module or self.module, rate)
        self.addCleanup(player.close)
        return player

    def log(self):
        path = os.path.join(self.tmp.name, "engine-underruns.log")
        if not os.path.exists(path):
            return []
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read().splitlines()


class FeedingTest(PlayerCase):
    def test_pieces_reach_the_stream_in_order(self):
        player = self.player()
        stream = self.module.streams[0]
        self.assertTrue(player.write(pcm(2), lambda: False))
        self.assertTrue(player.write(pcm(3), lambda: False))
        self.assertTrue(support.wait_until(lambda: stream.calls == 5))
        self.assertEqual(stream.frames, [BLOCK] * 5)
        self.assertEqual(stream.started, 1)

    def test_a_stop_between_blocks_leaves_the_rest_out(self):
        player = self.player()
        stream = self.module.streams[0]
        asked = []

        def stopped():
            asked.append(time.monotonic())
            return len(asked) >= 3  # two blocks are queued, the third answer stops the piece

        self.assertFalse(player.write(pcm(4), stopped))
        self.assertTrue(support.wait_until(lambda: stream.calls == 2))
        time.sleep(0.1)
        self.assertEqual(stream.calls, 2)

    def test_finish_waits_until_the_buffered_sound_has_been_heard(self):
        player = self.player()
        stream = self.module.streams[0]
        player.write(pcm(2), lambda: False)
        support.wait_until(lambda: stream.calls == 2)
        # Two blocks wait in the buffer, and the device holds its own moment after them.
        heard = 2 * BLOCK / float(RATE) + FakeStream.DEVICE_SECONDS
        started = time.monotonic()
        self.assertTrue(player.finish())
        took = time.monotonic() - started
        self.assertGreaterEqual(took, heard - 0.01)
        self.assertLess(took, heard + 0.25)  # a loaded machine may wake the wait late

    def test_finish_counts_a_write_still_under_way(self):
        player = self.player()
        stream = self.module.streams[0]
        player.write(pcm(1), lambda: False)
        support.wait_until(lambda: stream.calls == 1)
        stream.hold.clear()  # the next write waits inside PortAudio
        self.addCleanup(stream.hold.set)
        player.write(pcm(1), lambda: False)
        self.assertTrue(support.wait_until(lambda: player.in_flight == BLOCK))
        heard = 2 * BLOCK / float(RATE) + FakeStream.DEVICE_SECONDS
        started = time.monotonic()
        self.assertTrue(player.finish())
        self.assertGreaterEqual(time.monotonic() - started, heard - 0.01)
        stream.hold.set()

    def test_finish_ends_soon_once_the_device_has_taken_everything(self):
        # A ring of a whole second, so that a wait for the ring's own drain
        # would be easy to tell from the device's last moment.
        module = FakeModule(stream=FakeStream, ring=RATE)
        player = self.player(module=module)
        stream = module.streams[0]
        player.write(pcm(2), lambda: False)
        support.wait_until(lambda: stream.calls == 2)
        stream.buffered = 0  # the device took it all a while ago
        self.assertGreater(player.ahead, 1.0)
        started = time.monotonic()
        self.assertTrue(player.finish())
        self.assertLess(time.monotonic() - started, 0.4)  # not the second the ring would take

    def test_finish_stops_waiting_when_the_reading_is_stopped(self):
        player = self.player()
        stream = self.module.streams[0]
        player.write(pcm(2), lambda: False)
        support.wait_until(lambda: stream.calls == 2)
        stream.hold.clear()
        self.assertFalse(player.finish(lambda: True))
        stream.hold.set()


class UnderflowTest(PlayerCase):
    def test_an_empty_buffer_inside_a_piece_is_counted_once(self):
        player = self.player()
        stream = self.module.streams[0]
        # piece one: calls 1 and 2; piece two: calls 3 and 4.
        # A dry buffer on call 1 is the natural pause before a piece; on 2 it is a hole.
        stream.dry_on = {2, 3}
        player.write(pcm(2), lambda: False)
        player.write(pcm(2), lambda: False)
        support.wait_until(lambda: stream.calls == 4)
        time.sleep(0.1)
        self.assertEqual(player.underflows, 1)
        self.assertEqual(len(self.log()), 1)
        self.assertIn("inside a piece", self.log()[0])

    def test_a_pause_between_pieces_is_not_a_hole(self):
        player = self.player()
        stream = self.module.streams[0]
        stream.dry_on = {1, 3}  # only first blocks find the buffer empty
        player.write(pcm(2), lambda: False)
        player.write(pcm(2), lambda: False)
        support.wait_until(lambda: stream.calls == 4)
        time.sleep(0.1)
        self.assertEqual(player.underflows, 0)
        self.assertEqual(self.log(), [])


class LifecycleTest(PlayerCase):
    def test_abort_drops_the_rest_and_discards_the_device_buffer(self):
        player = self.player()
        stream = self.module.streams[0]
        stream.hold.clear()  # the first block is in flight, the rest stay queued
        player.write(pcm(6), lambda: False)
        support.wait_until(lambda: stream.calls == 1)
        player.abort()
        self.assertEqual(player.frames_pending, 0)
        self.assertEqual(stream.aborted, 1)
        self.assertEqual(stream.started, 2)  # started again for the next sentence
        stream.hold.set()

    def test_close_stops_the_feeding_thread_and_the_stream(self):
        player = self.player()
        stream = self.module.streams[0]
        player.close()
        self.assertFalse(player.writer.is_alive())
        self.assertEqual((stream.stopped, stream.closed), (1, 1))


class SettingsTest(unittest.TestCase):
    """What the stream asks for, held against PortAudio's own sizing on macOS."""

    def test_on_a_mac_the_device_chooses_the_bite_and_the_latency_sets_the_ring(self):
        for rate in (22050, 24000):
            self.assertEqual(server._stream_settings(rate, "darwin"), (0, server.MAC_LATENCY_SECONDS))

    def test_elsewhere_the_settings_stay_as_they_were(self):
        self.assertEqual(server._stream_settings(22050, "linux"), (11025, None))

    def test_every_bite_fits_the_ring_with_room_to_spare(self):
        # The voices' rates (Piper and eSpeak 22050, Kokoro 24000), device buffers
        # from small to large, and device latencies from none to a headset's.
        for rate in (22050, 24000):
            blocksize, latency = server._stream_settings(rate, "darwin")
            for device_max in (512, 1024, 2048, 4096, 8192):
                for fixed in (0, 300, 2000, 8000):
                    host, ring = portaudio_mac_sizes(rate, blocksize, latency, device_max, fixed)
                    case = (rate, device_max, fixed, host, ring)
                    self.assertLessEqual(3 * (blocksize or host), ring, case)
                    # Making a long sentence keeps the feeding thread waiting for
                    # 20 ms at worst (measured with Piper and Kokoro): the ring
                    # outlasts that many times over, and the voice still starts soon.
                    self.assertGreaterEqual(ring / float(rate), 0.3, case)
                    self.assertLessEqual(ring / float(rate), 0.75, case)

    def test_a_half_second_bite_outgrew_the_ring_of_a_small_device_buffer(self):
        # Bluetooth headphones: the log showed a ring of 8192 frames, emptied by
        # one bite every half second. The speakers' 4096-frame buffer gave twice that.
        _host, ring = portaudio_mac_sizes(22050, 11025, None, device_max=2048)
        self.assertEqual(ring, 8192)
        self.assertGreater(11025, ring)
        _host, ring = portaudio_mac_sizes(22050, 11025, None, device_max=4096)
        self.assertEqual(ring, 16384)


class OpeningTest(PlayerCase):
    def test_a_mac_stream_counts_the_latency_portaudio_reports(self):
        player = self.player()
        stream = self.module.streams[0]
        self.assertEqual(stream.kwargs["blocksize"], 0)
        self.assertEqual(stream.kwargs["latency"], server.MAC_LATENCY_SECONDS)
        self.assertEqual(player.ahead, stream.latency)

    def test_elsewhere_the_stream_is_opened_as_before(self):
        player = self.player(settings=(11025, None))
        stream = self.module.streams[0]
        self.assertEqual(stream.kwargs["blocksize"], 11025)
        self.assertNotIn("latency", stream.kwargs)
        # The buffer, the block the device took last, and a moment.
        self.assertAlmostEqual(player.ahead, (stream.ring + 11025) / float(RATE) + 0.05)


class WindowsSettingsTest(PlayerCase):
    """On Windows the stream asks WASAPI to convert the voice's rate to the device's. A default device of
    another host API refuses those settings, and is opened without them: a reading must start."""

    class Settings:
        def __init__(self, auto_convert=False):
            self.auto_convert = auto_convert

    def test_the_settings_are_asked_for_where_the_device_takes_them(self):
        module = FakeModule()
        module.WasapiSettings = self.Settings
        with mock.patch.object(sys, "platform", "win32"):
            self.player(settings=(0, None), module=module)
        self.assertEqual(len(module.streams), 1)
        self.assertTrue(module.streams[0].kwargs["extra_settings"].auto_convert)

    def test_a_device_that_refuses_the_settings_is_opened_without_them(self):
        class Refusing(FakeModule):
            WasapiSettings = self.Settings
            refused = 0

            def OutputStream(self, **kwargs):
                if "extra_settings" in kwargs:
                    self.refused += 1
                    raise RuntimeError("Incompatible host API specific stream info")
                return super().OutputStream(**kwargs)

        module = Refusing()
        with mock.patch.object(sys, "platform", "win32"):
            self.player(settings=(0, None), module=module)
        self.assertEqual(module.refused, 1)
        self.assertEqual(len(module.streams), 1)
        self.assertNotIn("extra_settings", module.streams[0].kwargs)

    def test_a_device_that_cannot_be_opened_at_all_still_says_so(self):
        class Broken(FakeModule):
            def OutputStream(self, **kwargs):
                raise RuntimeError("no device")

        with self.assertRaises(RuntimeError):
            server._DevicePlayer(Broken(), RATE)


class MovedOutputTest(PlayerCase):
    def test_the_player_remembers_the_output_it_opened_on(self):
        player = self.player()
        self.assertFalse(player.moved())  # the default is the one it opened on
        with mock.patch.object(server, "_default_output_uid", return_value="uid-headphones"):
            self.assertTrue(player.moved())  # the user has picked another output

    def test_a_mac_that_cannot_say_never_moves_a_reading(self):
        with mock.patch.object(server, "_default_output_uid", return_value=None):
            player = self.player()
            self.assertFalse(player.moved())


class _MovablePlayer(server._NullPlayer):
    """A stand-in output that says when the user changed the default device."""

    def __init__(self, rate):
        super().__init__(rate)
        self.changed = False
        self.closed = 0

    def moved(self):
        return self.changed

    def close(self):
        self.closed += 1


class _FollowingSink:
    def __init__(self):
        self.opens = []  # (rate, refresh) of each output opened
        self.players = []

    def open(self, rate, refresh=False):
        player = _MovablePlayer(rate)
        self.opens.append((rate, refresh))
        self.players.append(player)
        return player


class FollowingTest(PlayerCase):
    def test_a_changed_default_is_replaced_before_the_next_piece(self):
        sink = _FollowingSink()
        engine = server.Server("fake", server.FakeBackend(), sink)
        first = engine._player(RATE)
        self.assertIs(engine._player(RATE), first)  # kept while the default stays
        first.changed = True
        second = engine._player(RATE)
        self.assertIsNot(second, first)
        self.assertEqual(first.closed, 1)
        # The device list is read again for the new output, so a headset that
        # has just been connected is known to PortAudio.
        self.assertEqual(sink.opens, [(RATE, False), (RATE, True)])
        engine._drop_player()
        self.assertEqual(second.closed, 1)


class DeviceSinkTest(PlayerCase):
    def test_a_changed_default_reads_the_device_list_again_at_once(self):
        module = mock.Mock()
        module.OutputStream.side_effect = lambda **kwargs: FakeStream(**kwargs)
        with mock.patch.dict(sys.modules, {"sounddevice": module}):
            sink = server.DeviceSink()
        first = sink.open(RATE)
        self.assertEqual(module._terminate.call_count, 0)  # the list was read a moment ago
        first.close()
        second = sink.open(RATE, refresh=True)  # the player it replaces found the default moved
        self.assertEqual((module._terminate.call_count, module._initialize.call_count), (1, 1))
        second.close()


class _DeviceListModule(FakeModule):
    """sounddevice with a stand-in list whose default the test can move."""

    def __init__(self, outputs=None, hostapis=None):
        super().__init__()
        self.outputs = outputs or [{"name": "Speakers", "hostapi": 0}, {"name": "Headphones", "hostapi": 1}]
        self.hostapis = hostapis or [{"name": "Windows WASAPI"}, {"name": "MME"}]
        self.default = SimpleNamespace(device=(0, 0))
        self.terminated = self.initialized = 0

    def query_devices(self, index=None):
        if index is None:
            return list(self.outputs)
        return self.outputs[index]

    def query_hostapis(self, index=None):
        if index is None:
            return list(self.hostapis)
        return self.hostapis[index]

    def _terminate(self):
        self.terminated += 1

    def _initialize(self):
        self.initialized += 1


class WindowsOutputTest(unittest.TestCase):
    def test_a_stand_in_device_list_names_the_output_by_host_api_and_name_not_index(self):
        module = _DeviceListModule()
        self.assertEqual(server._sounddevice_output_id(module), "win-device:Windows WASAPI:Speakers")
        module.default.device = (0, 1)
        self.assertEqual(server._sounddevice_output_id(module), "win-device:MME:Headphones")
        module.outputs.reverse()  # indices change when a list is read again; the hardware name does not
        module.default.device = (0, 0)
        self.assertEqual(server._sounddevice_output_id(module), "win-device:MME:Headphones")
        module.outputs[0] = {"name": "Headphones", "hostapi": 0}
        self.assertEqual(server._sounddevice_output_id(module), "win-device:Windows WASAPI:Headphones")
        module.default.device = (0, -1)
        self.assertIsNone(server._sounddevice_output_id(module))
        self.assertIsNone(server._sounddevice_output_id(None))

    @unittest.skipUnless(sys.platform == "win32", "the default Windows playback endpoint")
    def test_core_audio_names_the_default_output_without_adding_a_dependency(self):
        from voice_companion import output_windows
        first = output_windows.default_output_id()
        if first is None:
            self.skipTest("this runner has no default playback endpoint")
        self.assertEqual(first, output_windows.default_output_id())
        self.assertIn("}.{", first)

    @unittest.skipUnless(sys.platform == "win32", "the Windows watcher and PortAudio device list")
    def test_a_moved_default_reopens_the_stream_and_reads_the_device_list_again(self):
        from voice_companion import output_windows
        module = _DeviceListModule()
        with mock.patch.object(output_windows, "default_output_id", return_value=None):
            sink = server.DeviceSink(module=module)
            engine = server.Server("fake", server.FakeBackend(), sink)
            first = engine._player(RATE)
            self.assertEqual(first.device, "win-device:Windows WASAPI:Speakers")
            first_stream = module.streams[0]
            self.assertFalse(first.moved())
            module.default.device = (0, 1)  # the user chooses the headphones while the speakers stream is open
            self.assertTrue(support.wait_until(first.changed.is_set, timeout=2.0))
            second = engine._player(RATE)
            self.assertIsNot(second, first)
            self.assertEqual(first_stream.closed, 1)
            self.assertEqual((module.terminated, module.initialized), (1, 1))
            self.assertEqual(len(module.streams), 2)
            self.assertEqual(second.device, "win-device:MME:Headphones")
            engine._drop_player()
            self.assertEqual(module.streams[1].closed, 1)


class RingTest(PlayerCase):
    """A two-second piece through the miniature of PortAudio's ring, one bite at a time."""

    def play(self, settings, device_max, rate=RATE):
        module = FakeModule(stream=RingStream, device_max=device_max)
        player = self.player(settings=settings, module=module, rate=rate)
        device = module.streams[0]
        self.assertTrue(player.write(pcm(40), lambda: False))

        def state():
            with player.cond:
                idle = player.frames_pending == 0 and not player.in_flight
            return idle, idle or device.write_available == 0

        bites = 0
        while True:
            # Before each bite the feeding thread fills the ring, or has nothing left to give.
            deadline = time.monotonic() + 5.0
            while not state()[1]:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.001)
            if state()[0] and device.content == 0:
                return player, bites
            device.tick()
            bites += 1

    def test_a_bite_larger_than_the_ring_leaves_a_hole_every_bite(self):
        # The old settings, on headphones whose own buffer is at most 2048 frames.
        player, bites = self.play((int(RATE * 0.5), None), device_max=2048)
        self.assertGreaterEqual(player.underflows, 3)
        self.assertGreaterEqual(player.underflows, bites - 2)  # all but the first and the last
        self.assertEqual(len(self.log()), player.underflows)

    def test_with_the_mac_settings_no_bite_finds_the_ring_short(self):
        for rate in (22050, 24000):
            for device_max in (512, 2048, 4096):
                player, bites = self.play(server._stream_settings(rate, "darwin"), device_max, rate)
                self.assertGreater(bites, 5)
                self.assertEqual(player.underflows, 0, (rate, device_max))
        self.assertEqual(self.log(), [])


if __name__ == "__main__":
    unittest.main()
