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


class Boxes(unittest.TestCase):
    """boxes(): a PR without the tools/check.py line is sent back; one that has it now gets its runs."""

    def go(self, body, step="failure", minutes=5, files=(), started_by=(), **run):
        sha = "0123456789ab" + "c" * 28
        pr = {"number": 7, "head": {"sha": sha}, "body": body, "created_at": "2026-12-24T00:00:00Z",
              "user": {"type": "User", "login": "someone"}, "commits": [sha], "files": list(files),
              "started_by": list(started_by)}
        run = {"id": 1, "name": "antt", "head_sha": sha, "run_attempt": 1, "run_started_at": "2026-12-24T00:00:00Z",
               "updated_at": f"2026-12-24T{minutes // 60:02}:{minutes % 60:02}:00Z", **run}
        posts, said = [], []

        def gh(path, *args, data=None):
            if "-X" in args:
                return posts.append(path)
            return {"jobs": [{"steps": [{"name": bot.BOX_STEP, "conclusion": step}]}, {"steps": None}]}
        with mock.patch.object(bot, "gh", gh), mock.patch.object(bot, "acting", lambda: True), \
                mock.patch.object(bot, "open_prs", lambda: [pr]), mock.patch.object(bot, "log"), \
                mock.patch.object(bot, "gh_pages", lambda path: [run]), \
                mock.patch.object(bot.pr_box, "read", lambda repo, number: pr), \
                mock.patch.object(bot, "say", lambda number, text, mark: said.append(text)):
            bot.boxes()
        return posts, said

    def test_a_pr_nobody_ran_the_checks_on_is_sent_back_and_starts_nothing(self):
        posts, said = self.go("no line")
        self.assertEqual(posts, [])
        self.assertIn("python3 tools/check.py", said[0])

    def test_the_held_run_starts_once_the_line_is_there(self):
        posts, said = self.go(bot.pr_box.receipt("0123456789ab"))
        self.assertEqual([p.rsplit("/", 1)[1] for p in posts], ["rerun-failed-jobs"])
        self.assertEqual(said, [])

    def test_protected_files_wait_until_a_core_maintainer_starts_them(self):
        line, files = bot.pr_box.receipt("0123456789ab"), ["tools/x.sh"]
        posts, said = self.go(line, files=files)
        self.assertEqual(posts, [])
        self.assertIn("/ci", said[0])
        posts, said = self.go(line, files=files, started_by=["DavidNiessen"])
        self.assertEqual((len(posts), said), (1, []))

    def test_a_run_that_failed_for_another_reason_is_left_alone(self):
        for change in ({"step": "success"}, {"minutes": 200}, {"run_attempt": 9}, {"name": "trusted-base"}):
            self.assertEqual(self.go(bot.pr_box.receipt("0123456789ab"), **change), ([], []), change)


if __name__ == "__main__":
    unittest.main()
