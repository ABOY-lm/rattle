"""main_watch.py: a red main is said out loud, a flaky job is told from a real failure, and nothing waits unseen."""
import datetime as dt
import unittest

import main_watch as W


def run(id, conclusion="success", status="completed", attempt=1, event="push", branch="main", repo="o/r"):
    return {"id": id, "conclusion": conclusion, "status": status, "run_attempt": attempt, "event": event,
            "head_branch": branch, "head_repository": {"full_name": repo}, "head_sha": f"{id:040x}",
            "html_url": f"https://example.org/runs/{id}"}


class State(unittest.TestCase):
    def test_the_newest_ended_run_decides(self):
        self.assertEqual(W.state([run(3), run(2, "failure")])[0], "green")
        self.assertEqual(W.state([run(3, "failure"), run(2)]), ("red", run(3, "failure")))
        self.assertEqual(W.state([run(3, "timed_out"), run(2)])[0], "red")

    def test_cancelled_and_waiting_runs_say_nothing(self):
        """One old red result held every auto-merge for hours while newer runs waited or were replaced."""
        runs = [run(5, None, "queued"), run(4, "cancelled"), run(3, None, "in_progress"), run(2)]
        self.assertEqual(W.state(runs), ("green", run(2)))
        self.assertEqual(W.state([run(4, "cancelled"), run(3, None, "queued")]), ("unknown", None))
        self.assertEqual(W.state([]), ("unknown", None))

    def test_a_failed_run_started_once_more_is_not_judged_until_it_ends(self):
        # Else the older green run behind it would close the alarm while the failure is being rechecked.
        again = run(3, None, "in_progress", attempt=2)
        self.assertEqual(W.state([again, run(2)]), ("again", again))

    def test_only_runs_of_main_itself_count(self):
        for other in (run(1, event="schedule"), run(1, branch="topic"), run(1, repo="fork/r"), run(1, event="merge_group")):
            self.assertFalse(W.of_main(other, "o/r"), other)
        self.assertTrue(W.of_main(run(1), "o/r"))
        self.assertTrue(W.of_main(run(1, event="workflow_dispatch"), "o/r"))   # the bot's own start

    def test_where_main_turned_red(self):
        runs = [run(6, "failure"), run(5, "cancelled"), run(4, "failure"), run(3, None, "queued"), run(2), run(1, "failure")]
        self.assertEqual(W.span(runs, runs[0]), (run(2), run(4, "failure")))
        self.assertEqual(W.span(runs[:3], runs[0]), (None, run(4, "failure")))


class Text(unittest.TestCase):
    def test_the_alarm_names_the_commits_and_the_failed_jobs(self):
        text = W.red_text(run(6, "failure"), run(2), run(4, "failure"),
                          [{"name": "repo checks", "html_url": "https://example.org/job/1"}], "Started once more.")
        for part in ("https://example.org/runs/6", f"{2:040x}"[:9], f"{4:040x}"[:9], f"compare/{2:040x}...{4:040x}",
                     "[repo checks](https://example.org/job/1)", "Started once more.", "Auto-merge goes on"):
            self.assertIn(part, text)


class Health(unittest.TestCase):
    """health() against a GitHub that records what is asked of it."""

    def setUp(self):
        self.saved = W.issues, W.post, W.failed_jobs, W.B.gh, W.acting
        self.addCleanup(lambda: [setattr(W, n, v) for n, v in zip(("issues", "post", "failed_jobs"), self.saved)]
                        and setattr(W.B, "gh", self.saved[3]) or setattr(W, "acting", self.saved[4]))
        self.open, self.posts, self.asked = [], [], []
        W.issues = lambda prefix: [i for i in self.open if i["title"].startswith(prefix)]
        W.post = lambda path, method="POST", **data: self.posts.append((method, path, data))
        W.failed_jobs = lambda r, attempt=None: [{"name": "stack library tests (part 2)"}]
        W.B.gh = lambda *a, **kw: self.asked.append(a)
        W.acting = lambda: True

    def test_a_red_main_opens_one_issue_and_starts_the_failed_jobs_once(self):
        W.health([run(3, "failure"), run(2)])
        self.assertEqual([(m, p, d["title"]) for m, p, d in self.posts], [("POST", "issues", W.RED)])
        self.assertIn("stack library tests (part 2)", self.posts[0][2]["body"])
        self.assertEqual([a for a in self.asked if "rerun-failed-jobs" in a[0]],
                         [("repos//actions/runs/3/rerun-failed-jobs", "-X", "POST")])

    def test_a_second_failure_is_a_real_one_and_is_not_started_again(self):
        self.open = [{"number": 9, "title": W.RED, "body": "old"}]
        W.health([run(3, "failure", attempt=2), run(2)])
        self.assertEqual(self.asked, [])
        self.assertEqual([(m, p) for m, p, _ in self.posts], [("PATCH", "issues/9")])
        self.assertIn("real failure", self.posts[0][2]["body"])

    def test_an_unchanged_alarm_is_not_written_again(self):
        W.health([run(3, "failure", attempt=2), run(2)])
        self.open = [{"number": 9, "title": W.RED, "body": self.posts[0][2]["body"]}]
        self.posts.clear()
        W.health([run(3, "failure", attempt=2), run(2)])
        self.assertEqual(self.posts, [])

    def test_a_flaky_failure_closes_the_alarm_and_stays_on_record(self):
        self.open = [{"number": 9, "title": W.RED, "body": "old"}]
        W.health([run(3, attempt=2), run(2)])
        kinds = [(m, p) for m, p, _ in self.posts]
        self.assertEqual(kinds, [("POST", "issues/9/comments"), ("PATCH", "issues/9"), ("POST", "issues")])
        self.assertEqual(self.posts[1][2], {"state": "closed"})
        self.assertEqual(self.posts[2][2]["title"], W.FLAKY + "stack library tests (part 2)")

    def test_a_green_main_with_no_alarm_writes_nothing(self):
        W.health([run(3)])
        self.assertEqual(self.posts, [])

    def test_nothing_is_decided_while_a_failure_is_rechecked(self):
        self.open = [{"number": 9, "title": W.RED, "body": "old"}]
        W.health([run(3, None, "in_progress", attempt=2), run(2)])
        self.assertEqual(self.posts, [])


class Queue(unittest.TestCase):
    def test_only_an_old_entry_with_no_run_at_all_is_started(self):
        now = dt.datetime(2026, 12, 22, 12, 0, tzinfo=dt.timezone.utc)

        def entry(number, minutes, state="AWAITING_CHECKS", sha=None):
            return {"state": state, "enqueuedAt": (now - dt.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "headCommit": {"oid": sha or f"{number:040x}"}, "pullRequest": {"number": number}}
        entries = [entry(1, 30), entry(2, 2), entry(3, 30, "MERGEABLE"), entry(4, 30), entry(5, 30, sha="")]
        entries[4]["headCommit"] = None
        self.assertEqual(W.unstarted(entries, lambda sha: sha == f"{4:040x}", now), [(1, f"{1:040x}")])


if __name__ == "__main__":
    unittest.main()
