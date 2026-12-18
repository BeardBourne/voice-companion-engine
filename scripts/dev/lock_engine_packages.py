#!/usr/bin/env python3
"""Add the SHA-256 of every wheel to an engine's package list.

Usage: lock_engine_packages.py [path/to/requirements.txt]
                               [--platform macos-arm64|linux|windows] [--output PATH]

The list names exact versions. This asks PyPI which files each of those
versions has, keeps the wheels for the chosen platform with Python 3.12, and
writes their SHA-256 next to the version. Setup then installs with pip's
--require-hashes: a file that is not one of these is refused. `linux` keeps
the manylinux wheels of both x86_64 and aarch64, so one list serves either.
`windows` keeps the 64-bit x86 wheels (win_amd64).

Run it after changing a version, and look at the diff before committing: a
hash that changes for a version that did not is a reason to stop and ask.
"""
import argparse
import json
import os
import re
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT = os.path.join(ROOT, "voice_companion", "engines", "kokoro-requirements.txt")
PYTHON_TAGS = ("cp312", "abi3", "py3", "py2.py3")
PIN = re.compile(r"^([A-Za-z0-9_.-]+)==([^\s\\]+)")


PLATFORMS = ("macos-arm64", "linux", "windows")


def fits(filename, target="macos-arm64"):
    """True for a wheel that Python 3.12 on `target` could install."""
    if not filename.endswith(".whl"):
        return False
    parts = filename[:-4].split("-")
    if len(parts) < 5:
        return False
    python, abi, platform = parts[-3], parts[-2], parts[-1]
    if abi == "abi3":
        # An abi3 wheel names the oldest CPython it works with: cp39 is fine
        # for 3.12, cp313 is not.
        if not python.startswith("cp3") or int(python[3:] or 0) > 12:
            return False
    elif not any(tag in python.split(".") for tag in PYTHON_TAGS):
        return False
    if abi not in ("none", "abi3", "cp312"):
        return False
    if platform == "any":
        return True
    if target == "linux":
        if "musllinux" in platform:
            return False
        return ("manylinux" in platform or platform.startswith("linux")) and (
            "x86_64" in platform or "aarch64" in platform)
    if target == "windows":
        return platform.startswith("win_amd64")
    return "macosx" in platform and ("arm64" in platform or "universal2" in platform)


def hashes(name, version, target="macos-arm64"):
    url = "https://pypi.org/pypi/%s/%s/json" % (name, version)
    request = urllib.request.Request(url, headers={"User-Agent": "voice-companion-dev"})
    with urllib.request.urlopen(request, timeout=60) as response:
        data = json.load(response)
    found = sorted({entry["digests"]["sha256"] for entry in data.get("urls", [])
                    if fits(entry["filename"], target)})
    if not found:
        raise SystemExit("%s==%s has no wheel for Python 3.12 on %s" % (name, version, target))
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", default=DEFAULT)
    parser.add_argument("--platform", choices=PLATFORMS, default="macos-arm64")
    parser.add_argument("--output")
    args = parser.parse_args()
    path = args.path
    with open(path, "r", encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    out = []
    count = 0
    for line in lines:
        if line.lstrip().startswith("--hash="):
            continue  # written anew below
        match = PIN.match(line)
        if not match:
            out.append(line)
            continue
        name, version = match.group(1), match.group(2)
        found = hashes(name, version, args.platform)
        count += 1
        print("%-28s %-14s %d file(s)" % (name, version, len(found)))
        out.append("%s==%s \\" % (name, version))
        for index, digest in enumerate(found):
            out.append("    --hash=sha256:%s%s" % (digest, " \\" if index < len(found) - 1 else ""))
    target = args.output or path
    with open(target, "w", encoding="utf-8") as handle:
        handle.write("\n".join(out) + "\n")
    print("%d packages locked in %s for %s" % (count, target, args.platform))


if __name__ == "__main__":
    main()
