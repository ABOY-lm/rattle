#!/usr/bin/env python3
"""Negative controls for the CI automation: plant a bug, require its one test to fail.

    python3 -B .github/scripts/ci_controls.py           # run every control
    python3 -B .github/scripts/ci_controls.py --list    # name them

Each control is (file under .github/, exact text, replacement, test module,
the one test that must fail, or a tuple of the tests that must all fail when
one bug breaks a rule several tests guard). The text must occur exactly once, so a control
whose context moved is an error, never a silent pass. The bug is planted in a
copy of .github/ in a temporary folder; the test module runs there, and the
control is caught only when exactly the named tests fail and nothing errors.
Any other result (no failure, another test failing, an import error, a crash)
fails this script. Each bug is a plausible regression, never a raise or a
deleted body.

This is the negative-control harness of the REDTEST-CHECKLIST.yaml check
`ci-queue`; the repo checks job runs it.
"""

import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]

Q = "scripts/ci_queue.py"
G = "scripts/automerge_gate.py"
ANTT = "workflows/antt.yml"
CLOSED = "workflows/pr-closed.yml"
SWEEP = "workflows/ci-sweep.yml"
S = "scripts/ci_slots.py"

CONTROLS = [
    # Executables pass up to the huge-file limit, so a 56 MB build output slips in.
    ("scripts/tracked_binaries.py", "if what and size > EXECUTABLE:", "if what and size > LARGEST:",
     "test_tracked_binaries", ("test_a_large_executable_is_refused", "test_a_staged_build_output_fails_and_is_named",
                                "test_one_git_process_reads_every_large_file")),
    # Only direct dependents count, so a change two crates down skips controls it can break.
    ("scripts/stack_scope.py", "if folder not in reach and deps & reach:", "if folder not in reach and deps & changed:",
     "test_stack_scope", ("test_a_crate_change_reaches_every_crate_built_on_it", "test_parts_follow_the_number_of_controls")),
    # A cfg(windows) change no longer counts, so a pull request that can break Windows skips the lane.
    ("scripts/platform_lanes.py", "(windows|unix|target_os", "(unix|target_os",
     "test_platform_lanes", "test_a_changed_line_that_names_a_platform_builds"),
    # A rule with no check slips through: only refs that are listed get looked at.
    ("scripts/floor_docs.py", "        for k in sorted(body - set(enforcement)):\n", "        for k in sorted(set()):\n",
     "test_floor_docs", "test_a_rule_with_no_check_is_refused"),
    # A required document that is missing passes.
    ("scripts/floor_docs.py", "            problems.append(f\"{name}.yaml: missing, and every checkout holds it\")\n",
     "            pass\n",
     "test_floor_docs", "test_a_missing_required_document_is_refused"),
    # Any `document:` line passes, even one naming another document.
    ("scripts/floor_docs.py", 'rf"^document: {re.escape(name)}$"', 'r"^document: "',
     "test_floor_docs", "test_a_required_document_that_names_another_is_refused"),
    # A ref that names a missing file is taken on trust.
    ("scripts/floor_docs.py", "                p = resolve(r, root)\n", "                p = None if r else resolve(r, root)\n",
     "test_floor_docs", "test_a_ref_that_does_not_resolve_is_refused"),
    ("scripts/floor_docs.py", 'for n in sorted(real - listed)]', 'for n in sorted(set())]',
     "test_floor_docs", "test_a_check_script_missing_from_the_list_is_refused"),
    ("scripts/floor_docs.py", "for n in sorted(listed - real)]", "for n in sorted(set())]",
     "test_floor_docs", "test_a_listed_script_that_is_gone_is_refused"),
    # A not-planned cell shows a count, as if the work were coming.
    ("scripts/support_matrix.py", "cells.append([status, note, issue, NOT_PLANNED])", 'cells.append([status, note, issue, "0 of 0 features"])',
     "test_support_matrix", "test_a_not_planned_cell_says_so_and_counts_nothing"),
    # A run whose commit is an open pull request's head is cancelled anyway
    # when that commit also headed a pull request that closed.
    (Q, "            if sha in heads:\n                continue\n",
        "            if sha in heads and sha not in closed:\n                continue\n",
     "test_ci_queue", "test_an_open_pull_requests_head_is_never_cancelled"),
    # A closed pull request's run is cancelled even when it was made after the close.
    (Q, "if sha in closed and made <= closed[sha]:", "if sha in closed:",
     "test_ci_queue", "test_a_run_made_after_the_close_is_not_taken_for_the_closed_one"),
    # A job that finished counts as not started, so a half-done run looks idle.
    (Q, '        if job.get("status") == "completed" and job.get("conclusion") not in ("skipped", "cancelled"):\n            return True\n',
        '',
     "test_ci_queue", "test_queued_does_not_mean_not_started"),
    # The sweep trusts the job read alone and cancels a run of main that is in progress.
    (Q, 'if newest[run.get("workflow_id")] is run or run.get("status") == "in_progress":',
        'if newest[run.get("workflow_id")] is run:',
     "test_ci_queue", "test_a_started_run_on_main_is_never_cancelled"),
    # The merge bot's dispatched run on main is treated as a push.
    (Q, 'return None if event == "workflow_dispatch" else "main"', 'return "main"',
     "test_ci_queue", "test_other_runs_on_main_are_left_alone"),
    # A branch run is cancelled with no grace period.
    (Q, "if run[\"head_branch\"] not in branches and now - made > BRANCH_GRACE:",
        "if run[\"head_branch\"] not in branches:",
     "test_ci_queue", "test_a_branch_without_an_open_pull_request_runs_nothing"),
    # A cancelled run of main counts as the newest verdict.
    (Q, 'if not on_main(run, repo) or run.get("conclusion") in ("cancelled", "skipped"):',
        'if not on_main(run, repo):',
     "test_ci_queue", "test_cancelled_runs_tested_nothing"),
    # The sweep force-cancels every run it cancelled, runs of main included.
    (Q, "forced = {run_id for run_id, _, force in todo if force is True}",
        "forced = {run_id for run_id, _, _ in todo}",
     "test_ci_queue", "test_a_run_on_main_is_never_force_cancelled"),
    # The merge bot inlines its run filter and forgets that a cancelled run
    # tested nothing, so a cancelled run decides whether main is red.
    (G, "    for run in runs:\n        if not says_something(run, repo):\n",
        "    for run in runs:\n        if run.get(\"event\") != \"push\" or run.get(\"head_branch\") != \"main\" "
        "or (run.get(\"head_repository\") or {}).get(\"full_name\") != repo:\n",
     "test_automerge_gate", ("test_cancelled_runs_are_skipped", "test_only_cancelled_or_no_runs_is_red",
                             "test_a_page_of_cancelled_runs_is_read_past", "test_a_dispatched_run_of_main_counts")),
    # A job no machine ever took turns main red again and stops every merge
    # (MISTAKES.yaml missing-machine-turns-main-red).
    (G, "            no_machine = True\n", "            return \"red\"\n",
     "test_automerge_gate", ("test_a_job_that_got_no_machine_says_nothing", "test_an_advisory_job_never_makes_main_red")),
    # A job cut off by its own time limit passes for one that got no machine.
    (G, "            if j.get(\"runner_name\") or j.get(\"steps\"):\n                return \"red\"\n",
        "            if j.get(\"runner_name\") and not j.get(\"steps\"):\n                return \"red\"\n",
     "test_automerge_gate", "test_a_job_cut_off_by_its_time_limit_is_red"),
    # One pusher may fill every slot (MISTAKES.yaml own-pushes-crowd-out-contributors).
    (S, 'if own >= limits["author_runs"]:', 'if own > limits["pr_runs"]:',
     "test_ci_slots", "test_one_pusher_starts_no_more_than_their_share"),
    # Maintainers' pushes take the slot kept for everyone else.
    (S, 'room = limits["pr_runs"] - (limits["contributor_runs"] if core else 0)', 'room = limits["pr_runs"]',
     "test_ci_slots", "test_maintainers_leave_a_slot_for_everyone_else"),
    # The pump gives maintainers' waiting runs the last slot too.
    (S, 'core_going >= limits["pr_runs"] - limits["contributor_runs"])]', 'core_going >= limits["pr_runs"])]',
     "test_ci_slots", "test_maintainers_never_take_the_last_slot"),
    # The pump starts the longest wait first, whoever it is.
    (S, 'c["core"],\n                                      count[c["who"]], c["since"]', 'count[c["who"]], c["since"]',
     "test_ci_slots", "test_people_who_are_not_maintainers_go_first"),
    # A run over its pusher's share is cancelled only past the whole budget.
    (S, 'if seen[pusher(run)] > limits["author_runs"] and', 'if seen[pusher(run)] > limits["slots"] and',
     "test_ci_slots", "test_a_pusher_over_their_share_is_cancelled"),
    # A cancelled job beside a failed one makes the pump start failed tests again, for ever.
    (S, 'return "no-machine" if cancelled and not failed else "real"', 'return "no-machine" if cancelled else "real"',
     "test_ci_slots", "test_a_run_that_waits_is_told_from_one_that_failed"),
    # The hour-long landing gate starts before the tests passed (MISTAKES.yaml long-job-holds-ci-slots).
    (S, 'if run is None or held(pr) or pr["head"]["sha"] not in passed or run.get("status") != "completed":',
        'if run is None or held(pr) or run.get("status") != "completed":',
     "test_ci_slots", "test_a_long_job_starts_only_after_the_tests_passed"),
    # Two long jobs run while test runs wait for a machine.
    (S, '(limits["long_jobs"] if tests_wait else limits["long_jobs_idle"])', 'limits["long_jobs_idle"]',
     "test_ci_slots", "test_one_long_job_while_tests_wait"),
    # A run of main that got no machine is taken for a verdict, so main waits for the next merge.
    (S, 'verdict(jobs_of(newest["id"])) is not None or', 'verdict(jobs_of(newest["id"])) is None or',
     "test_ci_slots", "test_main_gets_a_run_when_its_newest_commit_has_no_verdict"),
    # The alarm forgets to look at when main last moved (MISTAKES.yaml stalled-merging-unnoticed).
    (S, "    if now - last_merge < limit:\n        return []\n", "    if not prs:\n        return []\n",
     "test_ci_slots", ("test_green_pull_requests_and_no_merge_is_a_stall", "test_the_alarm_is_one_issue_that_opens_and_closes")),
    # A matrix takes a machine for every part at once again.
    (ANTT, "      max-parallel: 2\n", "",
     "test_ci_slots", "test_the_tree_keeps_to_its_budget"),
    # The repo checks start beside the slot step, on a run that is sent back.
    (ANTT, "    needs: changes\n    if: ${{ !cancelled() && (github.event_name != 'pull_request' || needs.changes.result == 'success') }}\n", "",
     "test_ci_slots", "test_the_tree_keeps_to_its_budget"),
    # Every push starts the landing gate again.
    ("workflows/landing.yml", "    if: github.event_name != 'pull_request' || github.triggering_actor == 'github-actions[bot]'\n", "",
     "test_ci_slots", ("test_the_tree_keeps_to_its_budget", "test_the_landing_gate_is_the_long_job_the_bot_waits_for")),
    # A job of a pull request workflow gets three hours.
    ("workflows/slow-kernel.yml", "    timeout-minutes: 60\n", "    timeout-minutes: 180\n",
     "test_ci_slots", "test_the_tree_keeps_to_its_budget"),
    # A workflow is in no budget.
    ("ci-budget.yaml", "  stack-cloud.yml: light\n", "",
     "test_ci_slots", "test_the_tree_keeps_to_its_budget"),
    # The sweep stops starting the runs that wait.
    (SWEEP, "ci_slots.py pump\n", "ci_slots.py check\n",
     "test_ci_slots", "test_the_sweep_pumps_and_watches_from_main"),
    # Pushes to main cancel the run in progress.
    (ANTT, "  cancel-in-progress: ${{ github.event_name == 'pull_request' }}\n",
        "  cancel-in-progress: true\n",
     "test_ci_queue", "test_main_pushes_share_one_group_and_are_never_cancelled"),
    # The closed event's group is named by the ref, which is the base branch
    # on a merge, so it never reaches the pull request's run.
    (CLOSED, "  group: antt-pr-${{ github.event.pull_request.number }}\n",
        "  group: antt-${{ github.ref }}\n",
     "test_pr_closed", "test_each_group_is_stopped"),
    # ci-ok stops reporting on a cancelled or failed run.
    (ANTT, "    name: ci-ok\n    if: always()\n", "    name: ci-ok\n",
     "test_ci_queue", "test_the_required_checks_always_report"),
]


def apply(base, rel, old, new):
    path = base / ".github" / rel
    text = path.read_text()
    if text.count(old) != 1:
        raise SystemExit(f"ci-controls: the text of a control on {rel} occurs {text.count(old)} times, not once; repair the control")
    path.write_text(text.replace(old, new, 1))


RESULT = re.compile(r"^(FAIL|ERROR): (\w+) \(", re.M)


def run(control):
    rel, old, new, module, test = control
    with tempfile.TemporaryDirectory(prefix="ci-controls-") as tmp:
        base = pathlib.Path(tmp)
        shutil.copytree(ROOT / ".github", base / ".github",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(ROOT / "GC.yaml", base / "GC.yaml")  # ci_queue.py reads its limits there
        (base / "stack").mkdir()
        for name in ("test.sh", "controls.py"):  # stack_scope.py reads both
            shutil.copy2(ROOT / "stack" / name, base / "stack" / name)
        apply(base, rel, old, new)
        out = subprocess.run(
            [sys.executable, "-B", "-m", "unittest", module],
            cwd=base / ".github" / "scripts", capture_output=True, text=True, timeout=600,
        )
    found = RESULT.findall(out.stderr)
    fails = {name for what, name in found if what == "FAIL"}
    errors = {name for what, name in found if what == "ERROR"}
    if out.returncode != 0 and not found:
        errors = {"(the module did not run: " + (out.stderr.strip().splitlines() or ["?"])[-1] + ")"}
    return fails, errors


def names(test):
    return "+".join(test) if isinstance(test, tuple) else test


def main(argv):
    if "--list" in argv:
        for rel, _, _, module, test in CONTROLS:
            print(f"{rel}: {module}.{names(test)}")
        return 0
    bad = 0
    for control in CONTROLS:
        rel, _, _, module, test = control
        fails, errors = run(control)
        want = set(test) if isinstance(test, tuple) else {test}
        if fails == want and not errors:
            print(f"caught  {module}.{names(test)}")
            continue
        bad += 1
        why = "no test failed" if not fails and not errors else \
            f"failed {sorted(fails)}, errored {sorted(errors)}"
        print(f"MISSED  {module}.{names(test)} ({rel}): {why}")
    print(f"ci-controls: {len(CONTROLS) - bad} of {len(CONTROLS)} caught")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
