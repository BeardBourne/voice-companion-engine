#!/usr/bin/env python3
"""Run the test modules in parallel: every module in its own process, the longest first.

Each test isolates itself (a temporary home, its own socket), so modules do not
see each other and can run at once. A pool of processes takes the modules one
after another, the longest first by the times saved in test_durations.json (a
new module by its size), so that a long module does not start last. The output
is merged into one summary; a failing module is shown whole.

  scripts/dev/run_tests.py                  every test module, parallel
  scripts/dev/run_tests.py tests.test_cues  only these modules (during work)
  scripts/dev/run_tests.py --jobs 4         fewer processes
  scripts/dev/run_tests.py --durations      how long each module took, the slowest first
  scripts/dev/run_tests.py tests.test_cues --slowest 10   the slowest tests of a module
  scripts/dev/run_tests.py --save-durations keep the module times, the order of the next runs
  scripts/dev/run_tests.py --serial         the old way, one process, for a flaky day

A module that takes much longer than the others sets the time of the whole run:
split it, and save the times again after a full run.

During work, run the modules a change touches; before a pin or a release, run
everything.

The times are measured here, not by unittest, so that they work with the
system's Python 3.9 as well (unittest's own --durations needs 3.12).
"""
import argparse
import concurrent.futures
import glob
import json
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The seconds each module took when last measured: the order the modules start in, the longest first.
DURATIONS = os.path.join(ROOT, "scripts", "dev", "test_durations.json")


def modules():
    """Every test module, the longest first."""
    return longest_first(["tests." + os.path.basename(path)[:-3]
                          for path in glob.glob(os.path.join(ROOT, "tests", "test_*.py"))])


def known_durations():
    """The seconds each module took when they were last saved (--save-durations)."""
    try:
        with open(DURATIONS, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def longest_first(names):
    """The modules by their saved times, the longest first. A module with no time yet is guessed from its
    size, at the seconds a byte the others take."""
    known = known_durations()
    size = {name: os.path.getsize(os.path.join(ROOT, name.replace(".", os.sep) + ".py")) for name in names}
    timed = [name for name in names if name in known]
    rate = sum(known[name] for name in timed) / max(1, sum(size[name] for name in timed)) if timed else 1.0
    return sorted(names, key=lambda name: (-known.get(name, size[name] * rate), name))


def save_durations(results):
    """Keep the times of the modules that passed in this run, with the saved times of the others."""
    known = known_durations()
    for name, returncode, _out, seconds, _times in results:
        if returncode == 0:
            known[name] = round(seconds, 1)
    there = {"tests." + os.path.basename(path)[:-3] for path in glob.glob(os.path.join(ROOT, "tests", "test_*.py"))}
    with open(DURATIONS, "w", encoding="utf-8") as handle:
        json.dump({name: seconds for name, seconds in known.items() if name in there}, handle, indent=0,
                  sort_keys=True)
        handle.write("\n")
    print("Saved the times of the modules that passed in %s" % os.path.relpath(DURATIONS, ROOT))


def command(names, record):
    """The command that runs these modules in one process and writes each test's time into `record`."""
    return [sys.executable, "-W", "error::ResourceWarning", os.path.abspath(__file__),
            "--child", record, *names]


def child(record, names):
    """Run the modules as `python -m unittest NAMES` would, and keep how long each test took."""
    sys.path[0] = ROOT  # where `python -m unittest` run from the checkout looks first
    import unittest

    times = []

    class TimedResult(unittest.TextTestResult):
        def startTest(self, test):
            self._vc_started = time.perf_counter()
            super().startTest(test)

        def stopTest(self, test):
            super().stopTest(test)
            times.append((test.id(), time.perf_counter() - self._vc_started))

    program = unittest.main(module=None, argv=["python -m unittest", *names], exit=False,
                            testRunner=unittest.TextTestRunner(resultclass=TimedResult))
    with open(record, "w", encoding="utf-8") as handle:
        json.dump(times, handle)
    sys.exit(not program.result.wasSuccessful())


def run_one(name, env):
    """Run one module in its own process: (name, return code, output, seconds, test times)."""
    handle, record = tempfile.mkstemp(prefix="vc-test-times-", suffix=".json")
    os.close(handle)
    try:
        started = time.time()
        done = subprocess.run(command([name], record), cwd=ROOT, env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        seconds = time.time() - started
        try:
            with open(record, encoding="utf-8") as stream:
                times = json.load(stream)
        except (OSError, ValueError):
            times = []
    finally:
        os.unlink(record)
    return name, done.returncode, done.stdout, seconds, times


def ran(out):
    """How many tests a unittest output says it ran."""
    for line in out.splitlines():
        if line.startswith("Ran "):
            return int(line.split()[1])
    return 0


def print_durations(results, wall, jobs):
    print("\nModule times, the slowest first:")
    for name, _code, out, seconds, _times in sorted(results, key=lambda result: -result[3]):
        print("  %7.1f s  %4d tests  %s" % (seconds, ran(out), name))
    total = sum(result[3] for result in results)
    longest = max(result[3] for result in results)
    print("  %7.1f s  in all; %.1f s by the clock with %d processes, at best %.1f s "
          "(the longest module, or all of it spread evenly)" % (total, wall, jobs, max(longest, total / jobs)))


def print_slowest(results, count):
    tests = sorted(((seconds, test) for result in results for test, seconds in result[4]), reverse=True)
    print("\nThe %d slowest tests:" % min(count, len(tests)))
    for seconds, test in tests[:count]:
        print("  %6.2f s  %s" % (seconds, test))


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--child":
        child(sys.argv[2], sys.argv[3:])
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("only", nargs="*", help="test modules, e.g. tests.test_cues")
    parser.add_argument("--jobs", type=int, default=0, help="processes at once (default: cores, at most 8)")
    parser.add_argument("--serial", action="store_true", help="one process, the plain way")
    parser.add_argument("--durations", action="store_true", help="how long each module took, the slowest first")
    parser.add_argument("--slowest", type=int, default=0, metavar="N", help="the N slowest tests")
    parser.add_argument("--save-durations", action="store_true",
                        help="keep the module times of this run in %s, the order of the next runs"
                        % os.path.relpath(DURATIONS, ROOT))
    args = parser.parse_args()

    names = longest_first(args.only) if args.only else modules()
    env = dict(os.environ, PYTHONNOUSERSITE="1")
    started = time.time()
    if args.serial:
        code = subprocess.run([sys.executable, "-W", "error::ResourceWarning", "-m", "unittest", *names],
                              cwd=ROOT, env=env).returncode
        sys.exit(code)
    jobs = max(1, min(len(names), args.jobs or min(8, (os.cpu_count() or 2) - 1)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        results = list(pool.map(lambda name: run_one(name, env), names))
    seconds = time.time() - started
    code = 0
    for name, returncode, out, _seconds, _times in results:
        if returncode:
            code = 1
        if returncode or "FAILED" in out or "OK" not in out:
            print(out)
    if args.durations:
        print_durations(results, seconds, jobs)
    if args.slowest:
        print_slowest(results, args.slowest)
    if args.save_durations:
        save_durations(results)
    failed = [result[0] for result in results if result[1]]
    print("Ran %d tests in %d modules, %d processes at once, %.1f s%s"
          % (sum(ran(result[2]) for result in results), len(results), jobs, seconds,
             "; failed: " + " ".join(failed) if failed else ""))
    sys.exit(code)


if __name__ == "__main__":
    main()
