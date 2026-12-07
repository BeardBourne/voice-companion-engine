#!/usr/bin/env python3
"""The device player: sound is queued, fed to PortAudio from its own code, and heard.

A stand-in for sounddevice records what was written and can say when the
device's buffer ran dry, so a hole inside a piece is told from the silence
between pieces. Nothing here makes sound.
"""
import os
import sys
import tempfile
import threading
import time
import unittest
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

    def __init__(self, samplerate, channels, dtype, blocksize):
        self.sample_rate = samplerate
        self.ring = int(blocksize)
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
    def __init__(self):
        self.streams = []

    def OutputStream(self, **kwargs):
        stream = FakeStream(**kwargs)
        self.streams.append(stream)
        return stream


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

    def player(self):
        player = server._DevicePlayer(self.module, RATE)
        player.blocksize = 441  # the tail wait of finish(), shortened for the test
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

    def test_finish_waits_until_the_device_has_taken_the_sound(self):
        player = self.player()
        stream = self.module.streams[0]
        player.write(pcm(2), lambda: False)
        support.wait_until(lambda: stream.calls == 2)
        stream.hold.clear()  # the device is not taking frames

        def release():
            time.sleep(0.15)
            stream.hold.set()

        threading.Thread(target=release, daemon=True).start()
        started = time.monotonic()
        self.assertTrue(player.finish())
        self.assertGreaterEqual(time.monotonic() - started, 0.1)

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


if __name__ == "__main__":
    unittest.main()
