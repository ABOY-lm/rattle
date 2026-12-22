#!/usr/bin/env python3
"""Tests for ci_slots.py: the free runners are shared fairly and every
workflow keeps to .github/ci-budget.yaml.

Run: python3 -m unittest discover -s .github/scripts -p 'test_ci_slots.py'
"""
import contextlib
import datetime as dt
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import automerge_gate as G  # noqa: E402
import ci_slots as S  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
WF = ROOT / ".github" / "workflows"
LIMITS, KINDS = S.load_budget(S.BUDGET.read_text(encoding="utf-8"))
L = dict(LIMITS, pr_runs=3, contributor_runs=1, author_runs=2, long_jobs=1, long_jobs_idle=2,
         max_attempts=5, max_starts=6, enforce_after_minutes=10, stall_hours=6)
NOW = dt.datetime(2026, 12, 22, 12, 0, tzinfo=dt.timezone.utc)


class Quiet(unittest.TestCase):
    """What the commands print goes to a run's log, not to the test output."""

    def setUp(self):
        out = contextlib.redirect_stdout(io.StringIO())
        out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)


def ago(minutes):
    return (NOW - dt.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def run(id, who="ann", status="in_progress", conclusion=None, sha=None, by=None, attempt=1, age=30,
        event="pull_request"):
    return {"id": id, "status": status, "conclusion": conclusion, "head_sha": sha or f"sha{id}",
            "event": event, "actor": {"login": who}, "triggering_actor": {"login": by or who},
            "run_attempt": attempt, "created_at": ago(age), "updated_at": ago(age), "name": "antt",
            "head_branch": f"b{id}"}


def done(id, conclusion, **kw):
    return run(id, status="completed", conclusion=conclusion, **kw)


def pr(number, sha, assoc="CONTRIBUTOR", draft=False, labels=()):
    return {"number": number, "head": {"sha": sha}, "author_association": assoc, "draft": draft,
            "labels": [{"name": x} for x in labels]}


DEFERRED = [{"name": "does this touch antt", "conclusion": "failure", "runner_name": "r",
             "steps": [{"name": S.ADMIT_STEP, "conclusion": "failure"}]},
            {"name": "ci-ok", "conclusion": "failure", "runner_name": "r", "steps": [{}]}]
FAILED = [{"name": "does this touch antt", "conclusion": "success", "runner_name": "r",
           "steps": [{"name": S.ADMIT_STEP, "conclusion": "success"}]},
          {"name": "repo checks", "conclusion": "failure", "runner_name": "r", "steps": [{}]},
          {"name": "ci-ok", "conclusion": "failure", "runner_name": "r", "steps": [{}]}]
NO_MACHINE = [{"name": "release build (macOS arm64)", "conclusion": "cancelled", "runner_name": "", "steps": []},
              {"name": "ci-ok", "conclusion": "failure", "runner_name": "r", "steps": [{}]}]


class Admit(unittest.TestCase):
    def test_a_free_slot_lets_the_run_in(self):
        self.assertTrue(S.admit(9, "ann", False, [], L)[0])
        self.assertTrue(S.admit(9, "ann", False, [run(1, "bob"), run(2, "cy")], L)[0])

    def test_no_more_runs_than_the_budget(self):
        going = [run(1, "bob"), run(2, "cy"), run(3, "dee")]
        ok, why = S.admit(9, "ann", False, going, L)
        self.assertFalse(ok)
        self.assertIn("3 test run(s) are waiting or running", why)

    def test_one_pusher_starts_no_more_than_their_share(self):
        ok, why = S.admit(9, "ann", False, [run(1, "ann"), run(2, "ann", status="queued")], L)
        self.assertFalse(ok)
        self.assertIn("ann has 2", why)
        self.assertTrue(S.admit(9, "ann", False, [run(1, "ann"), run(2, "bob")], L)[0])

    def test_maintainers_leave_a_slot_for_everyone_else(self):
        going = [run(1, "bob"), run(2, "cy")]
        self.assertFalse(S.admit(9, "owner", True, going, L)[0])
        self.assertTrue(S.admit(9, "ann", False, going, L)[0])
        self.assertTrue(S.admit(9, "owner", True, going[:1], L)[0])

    def test_only_the_runs_ahead_count(self):
        # Three pushes at the same moment: each sees the others in the list.
        later = [run(10, "bob", status="queued"), run(11, "cy", status="queued"), run(12, "dee", status="queued")]
        self.assertTrue(S.admit(9, "ann", False, later, L)[0])
        # A run the pump started is ahead whatever its number, and finished runs never count.
        self.assertFalse(S.admit(9, "ann", False, [run(n, "bob", by=S.BOT) for n in (10, 11, 12)], L)[0])
        self.assertTrue(S.admit(9, "ann", False, [done(n, "success") for n in (1, 2, 3)], L)[0])
        self.assertTrue(S.admit(9, "ann", False, [run(9, "ann")] * 3, L)[0])


class AdmitStep(Quiet):
    def env(self, tmp, **kw):
        event = Path(tmp) / "event.json"
        event.write_text(json.dumps({"pull_request": {"author_association": "CONTRIBUTOR"}}))
        return dict({"GITHUB_EVENT_NAME": "pull_request", "GITHUB_EVENT_PATH": str(event), "GH_REPO": "o/r",
                     "GITHUB_RUN_ID": "9", "GITHUB_ACTOR": "ann", "GITHUB_TRIGGERING_ACTOR": "ann"}, **kw)

    def full(self, path, *a, **k):
        return {"workflow_runs": [run(n, "bob") for n in range(1, 1 + LIMITS["pr_runs"])]}

    def test_a_full_line_fails_the_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(S.admit_main(self.env(tmp), self.full), 1)
            self.assertEqual(S.admit_main(self.env(tmp), lambda *a, **k: {"workflow_runs": []}), 0)

    def test_a_run_the_pump_started_is_let_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(S.admit_main(self.env(tmp, GITHUB_TRIGGERING_ACTOR=S.BOT), self.full), 0)

    def test_only_pull_requests_ask(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(S.admit_main(self.env(tmp, GITHUB_EVENT_NAME="push"), self.full), 0)

    def test_a_count_that_cannot_be_read_never_blocks(self):
        def broken(*a, **k):
            raise RuntimeError("HTTP 502")
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(S.admit_main(self.env(tmp), broken), 0)


class Pump(unittest.TestCase):
    def fair(self, cands, runs, core=(), confirm=lambda r: True, reads=9):
        return [c["pr"] for c in S.fair(cands, runs, set(core), L, confirm, reads)]

    def test_a_pusher_over_their_share_is_cancelled(self):
        # A pull request that took the admit step out of its own antt.yml.
        runs = [run(n, "greedy", age=30) for n in (1, 2, 3, 4)] + [run(5, "bob")]
        self.assertEqual(S.over_share(runs, NOW, L), [3, 4])
        # Not the runs the pump started, and not a push of a moment ago.
        runs = [run(1, "ann"), run(2, "ann", by=S.BOT), run(3, "ann", by=S.BOT), run(4, "ann"), run(5, "ann", age=2)]
        self.assertEqual(S.over_share(runs, NOW, L), [])
        self.assertEqual(S.over_share([done(n, "success", who="ann") for n in range(9)], NOW, L), [])

    def test_a_run_that_waits_is_told_from_one_that_failed(self):
        self.assertEqual(S.why_stopped(DEFERRED), "deferred")
        self.assertEqual(S.why_stopped(FAILED), "real")
        self.assertEqual(S.why_stopped(NO_MACHINE), "no-machine")
        timed_out = [dict(NO_MACHINE[0], runner_name="r", steps=[{}]), NO_MACHINE[1]]
        self.assertEqual(S.why_stopped(timed_out), "real")
        self.assertEqual(S.why_stopped(NO_MACHINE + FAILED), "real")

    def test_the_waiting_runs_are_the_newest_at_each_open_head(self):
        runs = [done(1, "failure", sha="a"), done(2, "cancelled", sha="b"), done(3, "success", sha="c"),
                run(4, sha="d"), done(5, "failure", sha="e"), done(6, "failure", sha="a2"),
                done(7, "failure", sha="g", attempt=5), done(8, "failure", sha="h"), done(9, "failure", sha="i")]
        prs = [pr(1, "a"), pr(2, "b"), pr(3, "c"), pr(4, "d"), pr(6, "new-head"), pr(7, "g"),
               pr(8, "h", draft=True), pr(9, "i", labels=["Hold"])]
        self.assertEqual([c["pr"] for c in S.waiting(prs, runs, L)], [1, 2])

    def test_people_who_are_not_maintainers_go_first(self):
        cands = S.waiting([pr(1, "a", "OWNER"), pr(2, "b", "MEMBER"), pr(3, "c"), pr(4, "d", "NONE")],
                          [done(1, "cancelled", who="us", sha="a", age=90), done(2, "cancelled", who="us2", sha="b", age=80),
                           done(3, "cancelled", who="ann", sha="c", age=10), done(4, "cancelled", who="bob", sha="d", age=20)], L)
        self.assertEqual(self.fair(cands, [], core={"a", "b"}), [4, 3, 1])

    def test_maintainers_never_take_the_last_slot(self):
        prs = [pr(n, f"s{n}", "OWNER") for n in (1, 2, 3)]
        runs = [done(n, "cancelled", who="us", sha=f"s{n}", age=90 - n) for n in (1, 2, 3)]
        self.assertEqual(self.fair(S.waiting(prs, runs, L), [], core={"s1", "s2", "s3"}), [1, 2])
        # Our runs that are already going count too.
        going = [run(7, "us", sha="x"), run(8, "us", sha="y")]
        self.assertEqual(self.fair(S.waiting(prs, runs, L), going, core={"s1", "s2", "s3", "x", "y"}), [])

    def test_the_pusher_with_the_fewest_runs_goes_first(self):
        prs = [pr(1, "a"), pr(2, "b"), pr(3, "c"), pr(4, "d")]
        runs = [done(1, "cancelled", who="ann", sha="a", age=90), done(2, "cancelled", who="ann", sha="b", age=80),
                done(3, "cancelled", who="ann", sha="c", age=70), done(4, "cancelled", who="bob", sha="d", age=5)]
        self.assertEqual(self.fair(S.waiting(prs, runs, L), []), [1, 4, 2])
        # A pusher goes over their share only when nobody else waits: no slot stays empty.
        self.assertEqual(self.fair(S.waiting(prs[:3], runs[:3], L), []), [1, 2, 3])
        # No free slot, nothing starts.
        self.assertEqual(self.fair(S.waiting(prs, runs, L), [run(n, "cy") for n in (7, 8, 9)]), [])

    def test_a_run_whose_tests_failed_is_not_started_again(self):
        prs = [pr(1, "a"), pr(2, "b"), pr(3, "c")]
        runs = [done(1, "failure", who="ann", sha="a", age=90), done(2, "failure", who="bob", sha="b", age=80),
                done(3, "failure", who="cy", sha="c", age=70)]
        jobs = {1: FAILED, 2: DEFERRED, 3: NO_MACHINE}
        confirm = lambda r: S.why_stopped(jobs[r["id"]]) != "real"  # noqa: E731
        self.assertEqual(self.fair(S.waiting(prs, runs, L), [], confirm=confirm), [2, 3])
        # No more job lists are read than the budget allows.
        self.assertEqual(self.fair(S.waiting(prs, runs, L), [], confirm=confirm, reads=2), [2])

    def lanes(self, prs, tests, long_runs, tests_wait=False):
        return [c["pr"] for c in S.lanes(prs, tests, long_runs, tests_wait, L)]

    def test_a_long_job_starts_only_after_the_tests_passed(self):
        prs = [pr(1, "a"), pr(2, "b"), pr(3, "c"), pr(4, "d", draft=True)]
        tests = [done(1, "success", sha="a"), done(2, "failure", sha="b"), run(3, sha="c"), done(4, "success", sha="d")]
        long_runs = [done(11, "skipped", sha="a"), done(12, "skipped", sha="b"), done(13, "skipped", sha="c"),
                     done(14, "skipped", sha="d")]
        self.assertEqual(self.lanes(prs, tests, long_runs), [1])
        # One that already ran is not run again, whatever it said.
        for said in ("success", "failure"):
            self.assertEqual(self.lanes(prs, tests, [done(11, said, sha="a")]), [])

    def test_one_long_job_while_tests_wait(self):
        prs = [pr(n, f"s{n}") for n in (1, 2, 3)]
        tests = [done(n, "success", sha=f"s{n}") for n in (1, 2, 3)]
        long_runs = [done(10 + n, "skipped", sha=f"s{n}", age=90 - n) for n in (1, 2, 3)]
        self.assertEqual(self.lanes(prs, tests, long_runs, tests_wait=True), [1])
        self.assertEqual(self.lanes(prs, tests, long_runs, tests_wait=False), [1, 2])
        going = [run(20, sha="z")]
        self.assertEqual(self.lanes(prs, tests, long_runs + going, tests_wait=True), [])
        self.assertEqual(self.lanes(prs, tests, long_runs + going, tests_wait=False), [1])

    def main_run(self, id, conclusion, sha="tip", status="completed", event="push"):
        return dict(run(id, status=status, conclusion=conclusion, sha=sha, event=event),
                    head_branch="main", head_repository={"full_name": "o/r"})

    def test_main_gets_a_run_when_its_newest_commit_has_no_verdict(self):
        jobs = {5: NO_MACHINE, 6: FAILED}
        need = lambda runs: S.main_needs_run(runs, "tip", "o/r", lambda i: jobs[i], 5)  # noqa: E731
        self.assertIsNone(need([self.main_run(1, "success")]))
        self.assertIsNone(need([self.main_run(1, "success", event="workflow_dispatch")]))
        which = lambda runs: (need(runs) or ("", "no run needed"))[1]  # noqa: E731
        self.assertIsNone(which([]))
        self.assertIsNone(which([self.main_run(1, "success", sha="older")]))
        self.assertIsNone(which([self.main_run(1, "cancelled")]))
        # No machine came: that run is finished. A real failure: none, a fix must come first.
        self.assertEqual(which([self.main_run(5, "failure")]), 5)
        self.assertIsNone(need([self.main_run(6, "failure")]))
        # A machine that never comes is not asked for without end.
        self.assertIsNone(need([dict(self.main_run(5, "failure"), run_attempt=5)]))
        # One run of main at a time.
        self.assertIsNone(need([self.main_run(2, None, status="queued"), self.main_run(1, "cancelled")]))


class Alarm(Quiet):
    def test_green_pull_requests_and_no_merge_is_a_stall(self):
        prs = [pr(1, "a"), pr(2, "b"), pr(3, "c"), pr(4, "d", draft=True), pr(5, "e", labels=["hold"])]
        tests = [done(1, "success", sha="a", age=7 * 60), done(2, "success", sha="b", age=60),
                 done(3, "failure", sha="c", age=7 * 60), done(4, "success", sha="d", age=7 * 60),
                 done(5, "success", sha="e", age=7 * 60)]
        old, new = NOW - dt.timedelta(hours=7), NOW - dt.timedelta(hours=1)
        self.assertEqual(S.stalled(prs, tests, old, NOW, L), [1])
        # Something merged an hour ago, or nothing green waits: no alarm.
        self.assertEqual(S.stalled(prs, tests, new, NOW, L), [])
        self.assertEqual(S.stalled(prs[1:], tests, old, NOW, L), [])

    def test_the_alarm_is_one_issue_that_opens_and_closes(self):
        calls = []

        def api(path, *args, check=True):
            calls.append((path, args))
            if path.startswith("repos/o/r/commits/main"):
                return {"sha": "0123456789abcdef", "commit": {"committer": {"date": ago(self.merged)}}}
            if "/actions/workflows/" in path:
                return {"workflow_runs": [done(1, "success", sha="a", age=8 * 60)]}
            if path.startswith("repos/o/r/pulls"):
                return [pr(1, "a")]
            if path.startswith("repos/o/r/issues?"):
                return self.issues
            return {}
        self.merged, self.issues = 8 * 60, []
        S.watch("o/r", False, NOW, api)
        made = [a for p, a in calls if p == "repos/o/r/issues"]
        self.assertEqual(len(made), 1)
        self.assertIn(f"title={S.STALL_TITLE}", made[0])
        self.assertIn("- #1", " ".join(made[0]))
        # It is rewritten, never opened twice; a pull request with the same title is not it.
        calls.clear()
        self.issues = [{"number": 70, "title": S.STALL_TITLE, "pull_request": {}}, {"number": 77, "title": S.STALL_TITLE}]
        S.watch("o/r", False, NOW, api)
        self.assertEqual([p for p, a in calls if "-X" in a], ["repos/o/r/issues/77"])
        # A merge closes it.
        calls.clear()
        self.merged = 5
        S.watch("o/r", False, NOW, api)
        self.assertIn(("repos/o/r/issues/77", ("-X", "PATCH", "-f", "state=closed")), calls)
        # A dry run writes nothing.
        calls.clear()
        self.merged = 8 * 60
        S.watch("o/r", True, NOW, api)
        self.assertEqual([p for p, a in calls if "-X" in a], [])


class Report(unittest.TestCase):
    def test_minutes_are_counted_by_pusher_and_job(self):
        def job(name, start, end, runner="r", conclusion="success"):
            return {"name": name, "created_at": ago(100), "started_at": ago(start), "completed_at": ago(end),
                    "runner_name": runner, "steps": [{}] if runner else [], "conclusion": conclusion}
        rows = [(run(1, "ann"), [job("stack library tests (part 1)", 60, 40), job("stack library tests (part 2)", 50, 40),
                                 job("ci-ok", 40, 39)]),
                (run(2, "bob"), [job("release build (macOS arm64)", 100, 40, runner="", conclusion="cancelled"),
                                 job("skipped", 50, 50, conclusion="skipped")])]
        text = S.usage(rows, L, 5)
        self.assertIn("31 job-minutes in 2 run(s) (read 2 of 5", text)
        self.assertIn("| ann | 31 |", text)
        self.assertIn("| bob | 0 |", text)
        self.assertIn("| antt: stack library tests (part N) | 30 | 2 | 50.0 |", text)
        # It never had a machine: an hour of waiting, no minute of use.
        self.assertIn("| antt: release build (macOS arm64) | 0 | 1 | 60.0 |", text)


GOOD_TESTS = f"""name: t
on:
  pull_request:
jobs:
  changes:
    timeout-minutes: 10
    steps:
      - name: {S.ADMIT_STEP}
        run: python3 -B "$RUNNER_TEMP/slots/scripts/ci_slots.py" admit
      - uses: actions/checkout@v7
  stack:
    needs: changes
    timeout-minutes: 25
    strategy:
      max-parallel: 2
      matrix:
        part: [1, 2, 3]
  ci-ok:
    needs: [changes, stack]
    timeout-minutes: 5
"""
GOOD_LONG = f"""name: l
on:
  push:
  pull_request:
    paths: ["antt/**"]
jobs:
  landing:
    if: {S.LANE_IF}
    timeout-minutes: 350
"""
LIGHT = "name: s\non:\n  pull_request:\njobs:\n  a:\n    timeout-minutes: 20\n"


class Budget(unittest.TestCase):
    def problems(self, text, kind, name="x.yml"):
        return S.workflow_problems(name, text, kind, LIMITS)

    def test_the_tree_keeps_to_its_budget(self):
        self.assertEqual(S.check(), [])

    def test_the_budget_fits_the_machines(self):
        # Test runs at their widest, and one long job, leave no short job waiting behind them.
        self.assertLessEqual(LIMITS["pr_runs"] * LIMITS["matrix_parallel"] + LIMITS["long_jobs"], LIMITS["slots"])
        self.assertLess(LIMITS["contributor_runs"], LIMITS["pr_runs"])
        self.assertGreaterEqual(LIMITS["contributor_runs"], 1)
        self.assertLess(LIMITS["author_runs"], LIMITS["pr_runs"])
        with tempfile.TemporaryDirectory() as tmp:
            budget = Path(tmp) / "ci-budget.yaml"
            budget.write_text(S.BUDGET.read_text().replace(f"pr_runs: {LIMITS['pr_runs']}\n", "pr_runs: 9\n"))
            self.assertTrue(any("more than slots" in p for p in S.check(WF, budget)))

    def test_a_workflow_that_is_not_in_the_budget_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            for path in WF.glob("*.yml"):
                (Path(tmp) / path.name).write_text(path.read_text())
            # What else the tree gets wrong is test_the_tree_keeps_to_its_budget's to say.
            new = "new.yml: not listed under `workflows:` in .github/ci-budget.yaml; every workflow says how it takes machines"
            gone = "ci-budget.yaml: lists landing.yml, which is not a workflow"
            before = S.check(Path(tmp))
            self.assertNotIn(new, before)
            self.assertNotIn(gone, before)
            (Path(tmp) / "new.yml").write_text(LIGHT)
            self.assertEqual([p for p in S.check(Path(tmp)) if p not in before], [new])
            (Path(tmp) / "new.yml").unlink()
            (Path(tmp) / "landing.yml").unlink()
            self.assertIn(gone, S.check(Path(tmp)))

    def test_a_budget_that_cannot_be_read_is_refused(self):
        for bad in ("slots: seven\n", "slots: 7\n", "workflows:\n  a.yml: light\n"):
            with self.assertRaises(ValueError):
                S.load_budget(bad)
        self.assertEqual(self.problems(LIGHT, "cheap"), [
            "x.yml: unknown kind `cheap` in ci-budget.yaml (one of " + ", ".join(S.KINDS) + ")"])

    def test_the_tests_ask_for_a_slot_before_anything_starts(self):
        self.assertEqual(self.problems(GOOD_TESTS, "tests"), [])
        gone = GOOD_TESTS.replace(f"      - name: {S.ADMIT_STEP}\n        run: python3 -B \"$RUNNER_TEMP/slots/scripts/ci_slots.py\" admit\n", "")
        self.assertEqual(self.problems(gone, "tests"), [
            f"x.yml: exactly one job must ask for a slot (the step `{S.ADMIT_STEP}`)"])
        late = GOOD_TESTS.replace("    steps:\n", "    steps:\n      - uses: actions/checkout@v7\n", 1)
        self.assertEqual(self.problems(late, "tests"), [
            "x.yml: the slot step must be the first step of `changes`, before any checkout"])

    def test_no_job_of_the_tests_starts_beside_the_slot_step(self):
        loose = GOOD_TESTS + "  repo:\n    timeout-minutes: 10\n"
        self.assertEqual(self.problems(loose, "tests"), [
            "x.yml: job `repo` does not need `changes`, so it starts before a slot is free"])

    def test_a_matrix_takes_two_machines_at_once(self):
        for worse in ("", "      max-parallel: 6\n"):
            wide = GOOD_TESTS.replace("      max-parallel: 2\n", worse)
            self.assertEqual(self.problems(wide, "tests"), [
                "x.yml: the matrix of job `stack` needs `max-parallel` of at most 2, or one push takes "
                "a machine for every part at once"])

    def test_a_long_job_cannot_hide_in_the_tests(self):
        long = GOOD_TESTS + "  landing:\n    needs: changes\n    timeout-minutes: 350\n"
        self.assertEqual(self.problems(long, "tests"), [
            "x.yml: job `landing` may run over 120 minutes; a long job goes in a workflow of kind `long`"])
        none = GOOD_TESTS + "  landing:\n    needs: changes\n"
        self.assertEqual(len(self.problems(none, "tests")), 1)

    def test_a_long_job_is_started_by_the_pump_only(self):
        self.assertEqual(self.problems(GOOD_LONG, "long"), [])
        for worse in ("", "    if: github.event_name != 'pull_request'\n", "    if: always()\n"):
            bad = GOOD_LONG.replace(f"    if: {S.LANE_IF}\n", worse)
            self.assertEqual(self.problems(bad, "long"), [
                f"x.yml: long job `landing` must say `if: {S.LANE_IF}`, so a push starts it on no machine"])
        # A short job beside it (a gate) is free to run.
        self.assertEqual(self.problems(GOOD_LONG + "  ready:\n    timeout-minutes: 5\n", "long"), [])

    def test_every_other_kind_keeps_its_promise(self):
        self.assertEqual(self.problems(LIGHT, "light"), [])
        self.assertEqual(self.problems(LIGHT.replace("20", "45"), "light"), [
            "x.yml: job `a` may run over 30 minutes; a light workflow's jobs are short"])
        self.assertEqual(self.problems(LIGHT, "no-pr"), [
            "x.yml: listed as no-pr but runs on pull_request; give it a kind that has a budget"])
        self.assertEqual(self.problems(LIGHT.replace("pull_request", "schedule"), "no-pr"), [])
        own = "name: w\non:\n  pull_request:\n    paths: [\".github/workflows/x.yml\"]\njobs:\n  a:\n    timeout-minutes: 240\n"
        self.assertEqual(self.problems(own, "own-file"), [])
        self.assertEqual(len(self.problems(own.replace("x.yml", "x.yml\", \"antt/**"), "own-file")), 1)
        self.assertEqual(len(self.problems(LIGHT, "own-file")), 1)
        paths = "name: k\non:\n  pull_request:\n    paths:\n      - \"antt/kernels/**\"\n      - 'antt/lib/**'\njobs:\n  a:\n    timeout-minutes: 60\n"
        self.assertEqual(S.pull_paths(paths), ["antt/kernels/**", "antt/lib/**"])
        self.assertEqual(self.problems(paths, "paths"), [])
        self.assertEqual(len(self.problems(paths.replace("antt/kernels/**", "**"), "paths")), 1)
        self.assertEqual(len(self.problems(LIGHT, "paths")), 1)
        self.assertEqual(len(self.problems(paths.replace("60", "180"), "paths")), 1)
        gated = "name: p\non:\n  pull_request:\njobs:\n  gate:\n    timeout-minutes: 5\n  build:\n    needs: gate\n    if: needs.gate.outputs.build == 'true'\n    timeout-minutes: 150\n"
        self.assertEqual(self.problems(gated, "gated"), [])
        self.assertEqual(len(self.problems(gated.replace("    needs: gate\n", ""), "gated")), 1)
        self.assertEqual(len(self.problems(gated.replace("    if: needs.gate.outputs.build == 'true'\n", ""), "gated")), 1)


class Wiring(unittest.TestCase):
    """The real workflows call what the tests above test."""

    def job(self, workflow, job):
        return S.job_blocks((WF / workflow).read_text(encoding="utf-8"))[job]

    def test_the_tests_run_the_bases_copy_of_the_slot_step(self):
        changes = self.job("antt.yml", "changes")
        self.assertIn(f"      - name: {S.ADMIT_STEP}\n", changes)
        self.assertIn("contents/.github/$f?ref=$BASE", changes)
        self.assertIn("BASE: ${{ github.event.pull_request.base.sha }}", changes)
        self.assertIn('python3 -B "$RUNNER_TEMP/slots/scripts/ci_slots.py" admit', changes)
        self.assertIn("      actions: read", changes)
        self.assertEqual(KINDS["antt.yml"], "tests")

    def test_the_required_check_reports_a_run_that_waits_as_not_passed(self):
        # `changes` failed and the rest skipped: ci-ok must still run and fail,
        # never skip (a skipped required check reads as passed).
        ci_ok = self.job("antt.yml", "ci-ok")
        self.assertIn("    if: always()\n", ci_ok)
        self.assertIn("changes", S.job_needs(ci_ok))
        self.assertIn("""grep -qE '"(failure|cancelled)"'""", ci_ok)

    def test_the_landing_gate_is_the_long_job_the_bot_waits_for(self):
        landing = self.job("landing.yml", "landing")
        self.assertIn(f"    name: {G.LANDING}\n", landing)
        self.assertIn(f"    if: {S.LANE_IF}\n", landing)
        self.assertEqual((KINDS["landing.yml"], S.LANE), ("long", "landing.yml"))
        self.assertNotIn("landing", S.job_blocks((WF / "antt.yml").read_text(encoding="utf-8")))
        # Still not a job ci-ok waits for, and still what antt code needs to merge.
        self.assertIn(G.LANDING, G.ADVISORY)
        self.assertTrue(G.untested([{"path": "antt/src/a.rs"}], [{"name": G.LANDING, "app": "github-actions", "conclusion": "skipped"}]))

    def test_the_sweep_pumps_and_watches_from_main(self):
        sweep = self.job("ci-sweep.yml", "sweep")
        self.assertIn("python3 -B .github/scripts/ci_slots.py pump\n", sweep)
        self.assertIn("python3 -B .github/scripts/ci_slots.py watch", sweep)
        self.assertIn("          ref: main\n", sweep)
        self.assertIn("      issues: write", sweep)
        text = (WF / "ci-sweep.yml").read_text(encoding="utf-8")
        self.assertIn("    workflows: [pr-closed, antt]\n", text)
        self.assertNotIn("pull_request", S.events(text))

    def test_the_repo_checks_run_the_budget_check(self):
        self.assertIn("python3 -B .github/scripts/ci_slots.py check\n", self.job("antt.yml", "repo"))

    def test_the_report_is_written_daily_from_main(self):
        text = (WF / "ci-report.yml").read_text(encoding="utf-8")
        self.assertEqual(S.events(text), {"schedule", "workflow_dispatch"})
        report = S.job_blocks(text)["report"]
        self.assertIn("python3 -B .github/scripts/ci_slots.py report", report)
        self.assertIn("          ref: main\n", report)

    def test_only_a_passed_gate_run_starts_the_merge_bot(self):
        bot = self.job("automerge.yml", "bot")
        self.assertIn("    if: github.event_name != 'workflow_run' || github.event.workflow_run.conclusion == 'success'\n", bot)
        self.assertIn("    concurrency:\n      group: automerge\n      cancel-in-progress: false\n", bot)


if __name__ == "__main__":
    unittest.main()
