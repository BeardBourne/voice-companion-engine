#!/usr/bin/env python3
"""The clean-up that the tests share waits for a controller to be gone, and not only for its socket.

A controller takes its socket and its pid file away at once and goes on cleaning up. A test that
removed its temporary folder as soon as the socket was gone could find it "not empty": the controller
wrote in it once more. This is checked with a stand-in that does exactly that, slowly.
"""
import os
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: nothing but the helpers of support.py,
# with stand-ins.
REACHES = []

# A controller that leaves slowly: its socket and its pid file are gone as soon as it is asked to shut
# down, and a second later it writes in its folder once more, as a real one did in its second clean-up.
SLOW_CONTROLLER = r'''
import os, socket, sys, time
control = sys.argv[1]
os.makedirs(control, exist_ok=True)
name = os.path.join(control, "slow")
server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
server.bind(name + ".sock")
server.listen(1)
with open(name + ".pid", "w") as handle:
    handle.write(str(os.getpid()))
connection, _ = server.accept()
connection.recv(4096)
os.unlink(name + ".sock")
os.unlink(name + ".pid")
connection.close()
time.sleep(1.0)
with open(name + ".media.json", "w") as handle:
    handle.write("{}")
'''


class StopControllersTest(unittest.TestCase):
    def test_it_waits_for_the_process_to_end_and_not_only_for_the_socket_to_go(self):
        with tempfile.TemporaryDirectory() as tmp:
            control = os.path.join(tmp, "home", "control")
            proc = subprocess.Popen([sys.executable, "-c", SLOW_CONTROLLER, control], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                self.assertTrue(support.wait_until(lambda: os.path.exists(os.path.join(control, "slow.pid"))))
                started = time.time()
                support.stop_controllers(tmp)
                self.assertGreaterEqual(time.time() - started, 0.9)  # it was there for the last write
                self.assertIsNotNone(proc.poll())
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=5)
        # and the folder went with the temporary directory, which would have raised if it had not

    def test_a_pid_file_of_a_process_that_is_gone_is_no_reason_to_wait(self):
        with tempfile.TemporaryDirectory() as tmp:
            control = os.path.join(tmp, "home", "control")
            os.makedirs(control)
            gone = subprocess.Popen([sys.executable, "-c", "pass"])
            gone.wait(timeout=10)
            with open(os.path.join(control, "old.pid"), "w", encoding="utf-8") as handle:
                handle.write(str(gone.pid))
            started = time.time()
            support.stop_controllers(tmp)
            self.assertLess(time.time() - started, 2.0)

    def test_there_is_nothing_to_wait_for_where_no_controller_ever_ran(self):
        with tempfile.TemporaryDirectory() as tmp:
            started = time.time()
            support.stop_controllers(tmp)
            support.stop_controllers(os.path.join(tmp, "no-such-folder"))
            self.assertLess(time.time() - started, 1.0)


if __name__ == "__main__":
    unittest.main()

if sys.platform == "win32":  # skipped on Windows, for the reason given
    import unittest as _win_unittest
    _win_skip = _win_unittest.skip("its stand-in controller listens on a Unix socket")
    for _win_name, _win_value in list(globals().items()):
        if (isinstance(_win_value, type) and issubclass(_win_value, _win_unittest.TestCase)
                and _win_value is not _win_unittest.TestCase):
            globals()[_win_name] = _win_skip(_win_value)
