#!/usr/bin/env python3
# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""chrome.py lets Chrome end by itself, and kills it only if it doesn't. Run: python3 -B stack/test_chrome.py

A small program takes the place of Chrome: asked to end, it says so in a file, or takes no notice."""

import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from chrome import stop  # noqa: E402

STAND_IN = """
import pathlib, signal, sys, time
def end(*_):
    if sys.argv[2] == "ends":
        time.sleep(0.2)
        pathlib.Path(sys.argv[1]).write_text("ended")
        sys.exit(0)
signal.signal(signal.SIGTERM, end)
print("ready", flush=True)
for _ in range(200):
    time.sleep(0.05)
"""


@unittest.skipIf(sys.platform == "win32", "Windows has no SIGTERM to answer")
class Stop(unittest.TestCase):
    def stop(self, how, timeout):
        """How the program ended, and what it wrote."""
        with tempfile.TemporaryDirectory() as folder:
            note = Path(folder, "note")
            with subprocess.Popen([sys.executable, "-c", STAND_IN, note, how], stdout=subprocess.PIPE) as process:
                self.addCleanup(process.kill)
                self.assertEqual(process.stdout.readline(), b"ready\n")
                stop(process, timeout)
                return process.returncode, note.read_text() if note.exists() else None

    def test_it_ends_by_itself(self):
        self.assertEqual(self.stop("ends", 30), (0, "ended"))

    def test_it_is_killed_if_it_does_not(self):
        self.assertEqual(self.stop("stays", 0.5), (-signal.SIGKILL, None))


if __name__ == "__main__":
    unittest.main()
