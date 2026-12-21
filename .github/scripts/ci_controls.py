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
W = "scripts/workflow_limits.py"
J = "scripts/job_times.py"
T = "scripts/trusted_base.py"
B = "scripts/automerge_bot.py"
M = "scripts/main_watch.py"
A = "scripts/merge_audit.py"
LAND = "../tools/maintainer/land-pr.sh"

CONTROLS = [
    # A workflow ref only needs the file, so the step that enforces a rule can be deleted unseen.
    ("scripts/mistakes.py", "return None if name in names else", "return None if name else",
     "test_mistakes", "test_a_workflow_ref_to_a_missing_step_fails"),
    # A core maintainer's PR on a proof kernel or a cipher is called ready like any other.
    (G, "            and not path.startswith(SOUNDNESS))", "            and True)",
     "test_automerge_gate", "test_a_core_author_on_a_soundness_path_is_owned"),
    # Any owner counts as the core team, so .github/ and tools/ look mergeable to it.
    (G, "trusted_base.CORE_TEAM in trusted_base.owners(path, ctx[\"codeowners\"])", "trusted_base.owners(path, ctx[\"codeowners\"])",
     "test_automerge_gate", "test_a_core_author_on_github_dir_is_owned"),
    # A ready PR falls through to the merge, though its paths have an owner.
    (B, "            say(number, READY)\n            continue\n", "            say(number, READY)\n            verdict = \"auto\"\n",
     "test_automerge_merge", "test_a_ready_pr_is_told_and_not_merged"),
    # A refused checklist PR is only logged, so a wrong repo setting stays unseen for days.
    (B, '        git("checkout", "--quiet", "--detach", "origin/main", check=False)\n        return 1\n',
     '        git("checkout", "--quiet", "--detach", "origin/main", check=False)\n        return 0\n',
     "test_automerge_merge", "test_a_refused_reconcile_fails_the_run_after_merging"),
    # The merged tree is not checked, so two changes that pass alone turn main red together.
    (B, 'broken = None if reconcile_case or queued else merge_breaks(facts["head_sha"])', "broken = None",
     "test_automerge_merge", "test_a_pr_that_breaks_main_once_merged_is_not_merged"),
    # The PR's head is checked instead of what merging it makes.
    (B, '"-u", G.merge_result(base, head, cwd)]', '"-u", head]',
     "test_automerge_merge", "test_a_merge_result_with_a_broken_link_is_held"),
    # The checks run from the PR's own .github/, which it can rewrite.
    (B, '["git", "checkout", "--quiet", base, "--", ".github"]', '["git", "checkout", "--quiet", head, "--", ".github"]',
     "test_automerge_merge", "test_the_checks_are_mains_own"),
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
    (Q, "            if sha in heads:\n", "            if sha in heads and sha not in closed:\n",
     "test_ci_queue", "test_an_open_pull_requests_head_is_never_cancelled"),
    # The hours-long runs of a pull request that already failed keep their runners.
    (Q, "if sha in failed and past_gate(run):", "if False:",
     "test_ci_queue", "test_a_failed_pull_requests_other_runs_are_cancelled"),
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
    # The collector answers "did main pass" on its own terms again: it takes
    # any run of main for a green one (Mythos F-22).
    (Q, '    return run["head_sha"] if passed else None\n', '    return run["head_sha"] if run else None\n',
     "test_ci_queue", ("test_the_newest_finished_run_decides", "test_only_runs_of_main_in_this_repo_count",
                       "test_passed_base_and_main_red_agree")),
    # The sweep reads every waiting state but the one that asks for an approval (Mythos F-21).
    (Q, "    for status in (*ACTIVE, APPROVAL):\n", "    for status in ACTIVE:\n",
     "test_ci_queue", "test_an_approval_wait_for_a_stale_head_is_swept"),
    # The sweep starts with the runs no cancel removes, and its cap ends there (Mythos F-08).
    (Q, "key=lambda item: now - made_at[item[0]] > STUCK_AFTER)", "key=lambda item: 0)",
     "test_ci_queue", "test_stuck_runs_do_not_use_up_the_cancel_budget"),
    # The sweep imports a script a maintainer's desktop does not fetch.
    (Q, "import datetime as dt\n", "import datetime as dt\n\nimport automerge_gate\n",
     "test_ci_queue", "test_the_sweep_needs_no_other_script"),
    # The sweep force-cancels every run it cancelled, runs of main included.
    (Q, "forced = {run_id for run_id, _, force in todo if force is True}",
        "forced = {run_id for run_id, _, _ in todo}",
     "test_ci_queue", "test_a_run_on_main_is_never_force_cancelled"),
    # The merge bot inlines its run filter and forgets that a cancelled run
    # tested nothing, so a cancelled run decides whether main is red.
    (G, "    for run in runs:\n        if not says_something(run, repo):\n",
        "    for run in runs:\n        if run.get(\"event\") not in (\"push\", \"workflow_dispatch\") "
        "or run.get(\"head_branch\") != \"main\" "
        "or (run.get(\"head_repository\") or {}).get(\"full_name\") != repo:\n",
     "test_automerge_gate", ("test_cancelled_runs_are_skipped", "test_only_cancelled_or_no_runs_is_red",
                             "test_a_page_of_cancelled_runs_is_read_past")),
    # The bot waits for the whole run, which lags ci-ok by hours (Mythos F-04).
    (G, '        if gate and gate[0].get("status", "completed") == "completed":\n',
        '        if gate:\n',
     "test_automerge_gate", "test_a_running_run_with_ci_ok_done_decides_main"),
    # Red main with no run for its tip is never re-tested (Mythos F-05).
    (G, '    return not any(r.get("conclusion") != "cancelled" for r in tip_runs)\n',
        '    return False\n',
     "test_automerge_gate", "test_red_main_with_no_run_for_tip_dispatches_one"),
    # A replaced check run still counts (Mythos F-12).
    (G, '    for r in sorted(runs, key=lambda r: r["id"]):\n', '    for r in runs:\n',
     "test_automerge_gate", "test_an_older_cancelled_run_of_a_check_is_superseded"),
    # GitHub's lazy mergeable flag holds the PR (Mythos F-14).
    (G, '            or pr.get("mergeable") is False:\n', '            or pr.get("mergeable") is not True:\n',
     "test_automerge_gate", "test_an_unknown_mergeable_flag_is_not_a_hold"),
    # A commit with no account passes as the author's (Mythos F-15).
    (G, '        if cid not in allowed and not (', '        if cid is not None and cid not in allowed and not (',
     "test_automerge_gate", ("test_a_commit_with_no_account_is_held",
                             "test_a_core_authors_commit_by_a_stranger_or_nobody_is_held")),
    # The sorry rule runs on every file type (Mythos F-16).
    (G, 'or (path.endswith(".lean") and SORRY.search(line))):\n', 'or SORRY.search(line)):\n',
     "test_automerge_gate", "test_sorry_in_a_python_comment_is_not_an_axiom"),
    # The axiom rule skips scripts that are not proof sources (review of #1118).
    (G, "        if not is_md and (AXIOM.search(line)",
        '        if not path.endswith((".md", ".py", ".ps1")) and (AXIOM.search(line)',
     "test_automerge_gate", "test_an_unproved_switch_in_any_script_is_held"),
    # Any commit will do, so one line can be copied from pull request to pull request.
    ("scripts/pr_box.py", "if len(commits) < LISTED and not any(", "if not commits and not any(",
     "test_pr_box", "test_a_commit_of_another_pull_request_is_sent_back"),
    # The box alone counts, so a tick with no run behind it starts CI.
    ("scripts/pr_box.py", "return LINE.findall(shown(body))", 'return LINE.findall(shown(body)) or ["0123456789ab"] * ("passed at `COMMIT`" in shown(body))',
     "test_pr_box", ("test_a_tick_without_a_commit_is_sent_back", "test_the_template_asks_for_the_line_and_does_not_pass_as_it_stands")),
    # An author who answers red is let through like one who answers green.
    ("scripts/pr_box.py", r"(?![^\n]*\b(?:red|not|failed|fails)\b)", "",
     "test_pr_box", "test_who_says_the_checks_are_red_is_told_to_make_them_green_first"),
    # Anyone's /ci starts the CI of a pull request that changes protected files.
    ("scripts/pr_box.py", '*pr["started_by"]]} & may:', '*pr["started_by"]]} & may or pr["started_by"]:',
     "test_pr_box", "test_a_word_from_anyone_else_starts_nothing"),
    # A workflow's long job starts on a pull request nobody ran the checks on.
    ("workflows/windows-tests.yml", "    needs: ready\n", "",
     "test_pr_box", "test_no_job_of_a_pull_request_starts_before_the_box"),
    # A long job starts though a quick check already failed.
    (ANTT, "needs.changes.outputs.antt == 'true' && (github.event_name != 'pull_request' || needs.repo.result == 'success')",
     "needs.changes.outputs.antt == 'true'",
     "test_pr_box", "test_the_long_jobs_of_a_pull_request_wait_for_the_quick_checks"),
    # The bot starts any failed run again, whatever failed in it.
    (B, 's["name"] == BOX_STEP and s["conclusion"] == "failure"', 's["name"] == BOX_STEP',
     "test_automerge_bot", "test_a_run_that_failed_for_another_reason_is_left_alone"),
    # Pushes to main cancel the run in progress, and so do the merge queue's runs.
    (ANTT, "  cancel-in-progress: ${{ github.event_name == 'pull_request' }}\n",
        "  cancel-in-progress: true\n",
     "test_ci_queue", ("test_main_pushes_share_one_group_and_are_never_cancelled",
                       "test_the_required_checks_report_in_the_merge_queue")),
    # The closed event's group is named by the ref, which is the base branch
    # on a merge, so it never reaches the pull request's run.
    (CLOSED, "  group: antt-pr-${{ github.event.pull_request.number }}\n",
        "  group: antt-${{ github.ref }}\n",
     "test_pr_closed", "test_each_group_is_stopped"),
    # ci-ok stops reporting on a cancelled or failed run.
    (ANTT, "    name: ci-ok\n    if: always()\n", "    name: ci-ok\n",
     "test_ci_queue", "test_the_required_checks_always_report"),
    # A long job is let stay beside ci-ok when it is listed.
    (W, "        if gated:\n            out.append(", "        if gated and row is None:\n            out.append(",
     "test_workflow_limits", "test_a_long_job_beside_the_gate_is_refused"),
    # A listed job may run to twice its listed ceiling.
    (W, "elif minutes > row[0]:", "elif minutes > row[0] * 2:",
     "test_workflow_limits", "test_a_listed_job_over_its_listed_limit_is_refused"),
    # Any runner counts for a required job.
    (W, 'if not runs_on.startswith("ubuntu-"):', "if not runs_on:",
     "test_workflow_limits", "test_a_required_job_on_macos_is_refused"),
    # A listed long lane runs on every pull request whether pr_ok says so or not.
    (W, 'not (row and row[1]) and "labels"', 'not row and "labels"',
     "test_workflow_limits", "test_a_long_advisory_lane_on_every_pull_request_is_refused"),
    # The shard test reads the job, not the step, so every step passes.
    (W, 'and "strategy.job-" not in step:', 'and "strategy.job-" not in body:',
     "test_workflow_limits", "test_an_unsharded_step_in_a_sharded_job_is_refused"),
    # The trigger rule looks at the wrong workflow_run type.
    (W, r"types: \[[^\]]*completed", r"types: \[[^\]]*requested",
     "test_workflow_limits", ("test_workflow_run_without_a_conclusion_filter_is_refused",
                              "test_the_repository_follows_the_rule")),
    # job-times waits for the limit itself instead of half of it.
    (J, "if took > limit / 2]", "if took > limit]",
     "test_job_times", "test_a_job_over_half_its_limit_is_reported"),
    # job-times counts GitHub's bookkeeping after the last step.
    (J, 'max(s["completed_at"] for s in steps)', 'job["completed_at"]',
     "test_job_times", "test_bookkeeping_after_the_last_step_is_not_counted"),
    # Anybody's `owner-approved` status passes the owner's paths, a workflow's token included.
    (T, "if s.get(\"context\") == APPROVAL and (s.get(\"creator\") or {}).get(\"id\") == owner:",
        "if s.get(\"context\") == APPROVAL:",
     "test_trusted_base", ("test_an_approval_by_anyone_but_the_owner_counts_for_nothing",
                           "test_the_owner_takes_an_approval_back_with_a_newer_status")),
    # The owner's paths pass with no approval at all.
    (T, "if not approved(statuses(head)):", "if False:",
     "test_trusted_base", ("test_the_owners_paths_fail_whoever_wrote_the_pr",
                           "test_an_approval_by_anyone_but_the_owner_counts_for_nothing",
                           "test_the_owner_takes_an_approval_back_with_a_newer_status")),
    # land-pr.sh merges with administrator rights again, which pass over every required check.
    (LAND, 'gh api -X PUT "repos/$repo/pulls/$pr/merge" -f sha="$head" -f merge_method=merge >/dev/null',
           'gh pr merge "$pr" -R "$repo" --merge --admin --match-head-commit "$head"',
     "test_land_pr", ("test_no_landing_merges_with_administrator_rights", "test_a_green_commit_is_merged_at_that_commit",
                      "test_a_green_reviewed_commit_lands_without_a_new_push")),
    # land-pr.sh no longer waits for trusted-base.
    (LAND, ' || ! python3 -B "$ci_ok" "$head" --check trusted-base --rerun --wait; then', '; then',
     "test_land_pr", "test_a_red_trusted_base_is_started_once_more_and_never_merged"),
    # The bot sends a write again after a 5xx, though GitHub may have done it.
    (B, 'retry=("-X" not in args) if retry is None else retry', "retry=True",
     "test_automerge_bot", "test_a_write_is_never_sent_twice"),
    # A 5xx ends the bot's run again.
    (B, 'PASSING_TROUBLE = re.compile(r"HTTP 5\\d\\d|HTTP 429|', 'PASSING_TROUBLE = re.compile(r"HTTP 429|',
     "test_automerge_bot", ("test_a_503_on_a_read_is_asked_again", "test_it_gives_up_after_three_more_tries")),
    # An older green run closes the alarm while the failed run is being rechecked.
    (M, '            if run.get("run_attempt", 1) > 1:\n                return "again", run\n', "",
     "test_main_watch", ("test_a_failed_run_started_once_more_is_not_judged_until_it_ends",
                         "test_nothing_is_decided_while_a_failure_is_rechecked")),
    # A cancelled run of main reads as a red one.
    (M, '        if run.get("conclusion") in ("cancelled", "skipped"):\n            continue\n        return (',
        "        return (",
     "test_main_watch", "test_cancelled_and_waiting_runs_say_nothing"),
    # The audit lets a commit pass that the queue never tested.
    (A, "        if sha not in tested:\n", "        if False:\n",
     "test_merge_audit", ("test_a_commit_merged_past_the_queue_is_found",
                          "test_the_queue_switched_off_is_found_with_what_landed_meanwhile",
                          "test_an_excused_commit_is_passed_over_and_no_other")),
    # Any passed dispatched run counts as the queue's, so a run on main excuses a direct push.
    (A, ' and (r.get("head_branch") or "").startswith(QUEUE_BRANCH)', "",
     "test_merge_audit", "test_only_a_passed_run_on_the_queues_own_branch_counts"),
    # The sweep cancels the merge queue's runs: their branch has no open pull request.
    (Q, "    if branch.startswith(MERGE_QUEUE):", "    if False:",
     "test_ci_queue", "test_the_merge_queues_runs_are_never_swept"),
    # ci-ok never reports in the merge queue, so nothing can merge.
    (ANTT, "  merge_group:\n  workflow_dispatch:\n", "  workflow_dispatch:\n",
     "test_ci_queue", "test_the_required_checks_report_in_the_merge_queue"),
    # Every queued pull request shares one trusted-base group and cancels the one ahead.
    ("workflows/trusted-base.yml", "github.event_name == 'merge_group' && github.ref || inputs.pr", "inputs.pr",
     "test_ci_queue", "test_the_required_checks_report_in_the_merge_queue"),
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
        shutil.copy2(ROOT / "MAINTAINERS", base / "MAINTAINERS")  # trusted_base.py reads the core list there
        # test_land_pr.py runs land-pr.sh and ci_ok.py from here.
        shutil.copytree(ROOT / "tools" / "maintainer", base / "tools" / "maintainer",
                        ignore=shutil.ignore_patterns("__pycache__"))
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
