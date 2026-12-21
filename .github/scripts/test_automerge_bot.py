"""Tests for automerge_bot.py's calls to GitHub. Nothing here reaches GitHub.

python3 -B .github/scripts/test_automerge_bot.py
"""

import subprocess
import unittest
from unittest import mock

import automerge_bot as bot


def answers(*items):
    """subprocess.run that gives each item in turn: text to print, or stderr to fail with."""
    items = list(items)

    def run(cmd, **kwargs):
        kind, text = items.pop(0)
        if kind == "fail":
            raise subprocess.CalledProcessError(1, cmd, stderr=text)
        return subprocess.CompletedProcess(cmd, 0, stdout=text, stderr="")
    return mock.Mock(side_effect=run)


class Calls(unittest.TestCase):
    def call(self, run, f, *args, **kwargs):
        with mock.patch.object(bot.subprocess, "run", run), mock.patch.object(bot.time, "sleep"):
            return f(*args, **kwargs)

    def test_a_read_is_tried_again_after_a_server_error(self):
        run = answers(("fail", "gh: HTTP 503"), ("fail", "gh: HTTP 502"), ("ok", '[[{"id": 1}]]'))
        try:
            got = self.call(run, bot.gh_pages, "x")
        except subprocess.CalledProcessError as e:
            self.fail(f"gave up at the first {e.stderr}")
        self.assertEqual(got, [{"id": 1}])

    def test_a_read_gives_up_in_the_end(self):
        run = answers(*[("fail", "gh: HTTP 503")] * 9)
        with self.assertRaises(subprocess.CalledProcessError):
            self.call(run, bot.gh, "x")
        self.assertEqual(run.call_count, len(bot.WAITS) + 1)

    def test_a_refusal_is_not_tried_again(self):
        run = answers(("fail", "gh: Not Found (HTTP 404)"))
        with self.assertRaises(subprocess.CalledProcessError):
            self.call(run, bot.gh, "x")

    def test_a_write_is_never_sent_twice(self):
        run = answers(("fail", "gh: HTTP 503"))
        with self.assertRaises(subprocess.CalledProcessError):
            self.call(run, bot.gh, "x", "-X", "POST", "--input", "-", data={"body": "b"})
        self.assertEqual(run.call_count, 1)


if __name__ == "__main__":
    unittest.main()
