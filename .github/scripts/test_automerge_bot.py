"""automerge_bot.py: a moment of trouble at GitHub does not end the run, and the merge queue is used with care."""
import subprocess
import unittest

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


if __name__ == "__main__":
    unittest.main()
