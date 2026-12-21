"""automerge_bot.py: a moment of trouble at GitHub does not end the run, and the merge queue is used with care."""
import subprocess
import unittest
from unittest import mock

import automerge_bot as B
import automerge_gate as G


def failing(times, stderr, then="[]"):
    """A stand-in for subprocess.run that fails `times` times and then answers."""
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        if len(calls) <= times:
            raise subprocess.CalledProcessError(1, cmd, "", stderr)
        return subprocess.CompletedProcess(cmd, 0, then, "")
    return run, calls


class Retry(unittest.TestCase):
    def test_a_503_on_a_read_is_asked_again(self):
        """Run 50904669029 ended on one 503 while reading a pull request's comments."""
        for trouble in ("gh: Service Unavailable (HTTP 503)", "HTTP 502: Bad Gateway", "HTTP 500", "HTTP 429",
                        "net/http: TLS handshake timeout", "read: connection reset by peer", "unexpected EOF"):
            run, calls = failing(2, trouble)
            waits = []
            try:
                out = B.run_gh(["gh", "api", "x"], run=run, sleep=waits.append)
            except subprocess.CalledProcessError:
                self.fail(f"one passing trouble ended the run: {trouble}")
            self.assertEqual(out, "[]", trouble)
            self.assertEqual((len(calls), waits), (3, [5, 20]), trouble)

    def test_it_gives_up_after_three_more_tries(self):
        run, calls = failing(99, "HTTP 503")
        with self.assertRaises(subprocess.CalledProcessError):
            B.run_gh(["gh", "api", "x"], run=run, sleep=lambda _: None)
        self.assertEqual(len(calls), 4)

    def test_a_refusal_is_not_asked_again(self):
        for refusal in ("HTTP 404: Not Found", "HTTP 422: Validation Failed", "HTTP 403: Resource not accessible"):
            run, calls = failing(99, refusal)
            with self.assertRaises(subprocess.CalledProcessError):
                B.run_gh(["gh", "api", "x"], run=run, sleep=lambda _: None)
            self.assertEqual(len(calls), 1, refusal)

    def test_a_write_is_never_sent_twice(self):
        saved, seen = B.run_gh, []
        B.run_gh = lambda cmd, data=None, retry=True: seen.append(retry) or ""
        try:
            B.gh("repos/o/r/pulls")
            B.gh("repos/o/r/issues/1/comments", "-X", "POST", "--input", "-", data={})
            B.gh("graphql", "-f", "query=mutation", retry=False)
        finally:
            B.run_gh = saved
        self.assertEqual(seen, [True, False, False])


class Comments(unittest.TestCase):
    def setUp(self):
        self.saved = B.bot_comments, B.gh, B.acting
        self.addCleanup(lambda: setattr(B, "bot_comments", self.saved[0]) or setattr(B, "gh", self.saved[1])
                        or setattr(B, "acting", self.saved[2]))
        B.acting = lambda: True

    def test_a_comment_github_does_not_take_never_ends_the_run(self):
        def down(*a, **kw):
            raise subprocess.CalledProcessError(1, "gh", "", "HTTP 503")
        B.bot_comments = down
        B.say(7, "text")
        B.clear(7)

    def test_the_tries_are_read_from_the_bots_own_comment_for_this_head(self):
        sha = "a" * 40
        B.bot_comments = lambda n: [{"body": "hello"}, {"body": f"{B.MERGED_MARK}\n<!-- automerge-queued: {sha} 2 -->\nAdded"}]
        self.assertEqual(B.queue_tries(7, sha), 2)
        self.assertEqual(B.queue_tries(7, "b" * 40), 0)   # a new push starts again
        self.assertEqual(G.QUEUE_TRIES, 2)
        self.assertNotIn("queue", G.TRANSIENT)             # the author is told
        self.assertIn("queue", G.REASONS)

    def test_the_queue_is_seen_from_the_rules_of_main(self):
        B.gh = lambda path, *a, **kw: [{"type": "pull_request"}, {"type": "merge_queue"}]
        self.assertTrue(B.queue_on())
        B.gh = lambda path, *a, **kw: [{"type": "required_status_checks"}]
        self.assertFalse(B.queue_on())

    def test_a_refused_enqueue_is_reported_and_not_sent_again(self):
        sent = []

        def refuse(*args, **kw):
            sent.append((args, kw))
            raise subprocess.CalledProcessError(1, "gh", "", "HTTP 503: pull request is not mergeable")
        B.gh = refuse
        self.assertIn("not mergeable", B.enqueue({"node_id": "PR_x", "head_sha": "a" * 40}))
        self.assertEqual(len(sent), 1)
        self.assertIs(sent[0][1]["retry"], False)
        self.assertIn("head=" + "a" * 40, sent[0][0])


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
            return {"jobs": [{"steps": [{"name": B.BOX_STEP, "conclusion": step}]}, {"steps": None}]}
        with mock.patch.object(B, "gh", gh), mock.patch.object(B, "acting", lambda: True), \
                mock.patch.object(B, "open_prs", lambda: [pr]), mock.patch.object(B, "log"), \
                mock.patch.object(B, "gh_pages", lambda path: [run]), \
                mock.patch.object(B.pr_box, "read", lambda repo, number: pr), \
                mock.patch.object(B, "say", lambda number, text, mark: said.append(text)):
            B.boxes()
        return posts, said

    def test_a_pr_nobody_ran_the_checks_on_is_sent_back_and_starts_nothing(self):
        posts, said = self.go("no line")
        self.assertEqual(posts, [])
        self.assertIn("python3 tools/check.py", said[0])

    def test_the_held_run_starts_once_the_line_is_there(self):
        posts, said = self.go(B.pr_box.receipt("0123456789ab"))
        self.assertEqual([p.rsplit("/", 1)[1] for p in posts], ["rerun-failed-jobs"])
        self.assertEqual(said, [])

    def test_protected_files_wait_until_a_core_maintainer_starts_them(self):
        line, files = B.pr_box.receipt("0123456789ab"), ["tools/x.sh"]
        posts, said = self.go(line, files=files)
        self.assertEqual(posts, [])
        self.assertIn("/ci", said[0])
        posts, said = self.go(line, files=files, started_by=["DavidNiessen"])
        self.assertEqual((len(posts), said), (1, []))

    def test_a_run_that_failed_for_another_reason_is_left_alone(self):
        for change in ({"step": "success"}, {"minutes": 200}, {"run_attempt": 9}, {"name": "trusted-base"}):
            self.assertEqual(self.go(B.pr_box.receipt("0123456789ab"), **change), ([], []), change)


if __name__ == "__main__":
    unittest.main()
