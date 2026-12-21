#!/usr/bin/env python3
"""Keep the queue of workflow runs short: cancel the runs nobody waits for.

All pull requests and main share 20 free runners. A run nobody needs still
stands in the queue, and enough of them stop every pull request (#793).
Concurrency groups cancel what they can the moment it happens; this script
is the sweep for everything a group cannot reach: runs of workflows that
live outside this repository's files (code scanning), runs whose pull
request closed while they waited, and the `always()` job a cancelled run
still waits to start.

  sweep        cancel, among the runs that are waiting or running:
               1. runs of a pull request that is closed, or whose commit is
                  no longer the head of an open one;
               2. on main, each run that has not started while a newer run
                  of the same workflow waits (a started run is never touched:
                  the merge bot needs finished runs of main);
               3. runs on a branch of this repository with no open pull
                  request;
               4. runs of code scanning's default setup, which is off
                  (force-cancelled at once);
               5. runs that wait for a maintainer's approval though their
                  commit is no longer the head of an open pull request
                  (deleted: they never started and cannot be cancelled);
               6. the other runs of an open pull request's head once its
                  ci-ok run (antt.yml) has failed: it cannot merge, and the
                  fix is a new push that starts them again;
               and deletes the Actions caches of pull requests that are no
               longer open. GC.yaml lists these rules and sets the limits.
  passed-base WORKFLOW
               print the commit of the newest run of WORKFLOW on main
               whose ci-ok has a verdict if it passed, or exit 1. A push to main is
               judged by what it changes from that commit, so a push that
               leaves antt/ and stack/ alone starts none of their jobs.

Run by .github/workflows/ci-sweep.yml and antt.yml from a checkout of main,
with GITHUB_TOKEN in GH_TOKEN. It reads runs and pull requests as API data
and never checks out or runs a file from a pull request.

Environment: GH_REPO (owner/name), DRY_RUN (`true` to only report),
GITHUB_RUN_ID (this run, never cancelled), GITHUB_STEP_SUMMARY (optional).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

# A run is "active" in any of these states. `queued` does not mean "not
# started": a run goes back to queued each time its next job waits for a
# runner, so only its jobs tell (see started()).
ACTIVE = ("queued", "in_progress", "pending", "requested", "waiting")
# A first-time contributor's run waits for a maintainer's approval in this
# state. GitHub lists it as completed, with this as its conclusion.
APPROVAL = "action_required"
PULL_REF = re.compile(r"^refs/pull/\d+/(head|merge)$")
GC_YAML = Path(__file__).resolve().parents[2] / "GC.yaml"


def gc_limits(text: str) -> dict[str, int]:
    """The integers under `limits:` in GC.yaml."""
    block = re.search(r"^limits:\n((?:(?:  .*)?\n)+)", text, re.M)
    return {m[1]: int(m[2]) for m in re.finditer(r"^  ([a-z_]+): (\d+)\s*$", block[1] if block else "", re.M)}


LIMITS = gc_limits(GC_YAML.read_text(encoding="utf-8"))
# How old a run must be before the absence of an open pull request counts
# against it, and the share of the API budget one sweep may spend: GC.yaml.
PULL_GRACE = dt.timedelta(minutes=LIMITS["pull_grace_minutes"])
BRANCH_GRACE = dt.timedelta(minutes=LIMITS["branch_grace_minutes"])
GHOST_AFTER = dt.timedelta(hours=LIMITS["ghost_after_hours"])
STUCK_AFTER = dt.timedelta(hours=LIMITS["stuck_after_hours"])
MAX_CANCELS = LIMITS["max_cancels"]
MAX_JOB_READS = LIMITS["max_job_reads"]
MAX_CACHE_DELETES = LIMITS["max_cache_deletes"]
SETTLE_SECONDS = LIMITS["settle_seconds"]
DEFAULT_SCAN = "dynamic/github-code-scanning/"

def when(stamp: str) -> dt.datetime:
    return dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))


MERGE_QUEUE = "gh-readonly-queue/"


def kind(run: dict, repo: str) -> str | None:
    """`pull`, `main`, `branch`, or None for a run the sweep leaves alone.

    Scheduled runs, runs started by another run, and runs for issues and
    comments are never swept: each has a group of its own or is one small job.
    """
    event = run.get("event")
    branch = run.get("head_branch") or ""
    if event == "dynamic" and (run.get("path") or "").startswith(DEFAULT_SCAN):
        return "scan"
    if event in ("pull_request", "pull_request_target"):
        return "pull"
    # A workflow from outside the repository's files (code scanning) runs for
    # a pull request on refs/pull/N/head and for main on `main`.
    if event == "dynamic" and PULL_REF.match(branch):
        return "pull"
    if event not in ("push", "dynamic", "workflow_dispatch"):
        return None
    if (run.get("head_repository") or {}).get("full_name") != repo or not branch:
        return None
    if branch.startswith(MERGE_QUEUE):
        # The merge queue's own branch: its run is what lets the pull request
        # merge, and the queue removes the branch itself.
        return None
    if branch == "main":
        # A dispatched run on main is the merge bot's own gate run.
        return None if event == "workflow_dispatch" else "main"
    return "branch"


def approval(run: dict) -> bool:
    """True for a run that never started: it asks a maintainer for approval."""
    return run.get("conclusion") == APPROVAL


def started(jobs: list[dict]) -> bool:
    """True once any job of a run got a runner (or finished with a verdict)."""
    for job in jobs:
        if job.get("status") == "in_progress":
            return True
        if job.get("status") == "completed" and job.get("conclusion") not in ("skipped", "cancelled"):
            return True
    return False


def failed_heads(gate_runs):
    """The commits whose newest antt.yml run ended red. gate_runs: newest first."""
    newest = {}
    for run in gate_runs:
        newest.setdefault(run["head_sha"], run)
    return {sha for sha, run in newest.items()
            if run.get("status") == "completed" and run.get("conclusion") == "failure"}


def plan(runs, open_prs, closed_prs, repo, now, has_started, own=None, failed=(), past_gate=lambda run: False):
    """The runs to cancel: a list of (run id, reason, force).

    Oldest first, but a run that has waited past STUCK_AFTER comes after all
    the others: many sweeps have cancelled it and it is still there, and a
    capped sweep that began with those would never reach the rest.

    runs: active workflow runs; open_prs: every open pull request;
    closed_prs: the pull requests closed most recently; has_started(run) says
    whether any job of a run has started; own: the id of the run doing the
    sweep; failed: the commits whose required run ended red; past_gate(run)
    says whether a job of it has passed. A run pr_box.py stopped, or is about
    to, has none and is left alone: it ends by itself in a minute, and the
    merge bot starts it again only if it ended as failed. `force` marks a run that may be force-cancelled if it still waits
    after a plain cancel (only runs no open pull request needs); `now`
    marks one a plain cancel does nothing to, `delete` one that is over in
    GitHub's eyes though it still asks for an approval.
    """
    heads = {p["head"]["sha"] for p in open_prs}
    branches = {p["head"]["ref"] for p in open_prs
                if (p["head"].get("repo") or {}).get("full_name") == repo}
    closed: dict[str, dt.datetime] = {}
    for p in closed_prs:
        if p.get("closed_at"):
            sha, at = p["head"]["sha"], when(p["closed_at"])
            closed[sha] = max(at, closed.get(sha, at))
    live = [r for r in runs if (r.get("status") != "completed" or approval(r)) and r["id"] != own]
    live.sort(key=lambda r: (r["created_at"], r["id"]))
    newest: dict[object, dict] = {}
    for run in live:
        if kind(run, repo) == "main":
            newest[run.get("workflow_id")] = run
    out = []
    for run in live:
        what = kind(run, repo)
        made = when(run["created_at"])
        if approval(run) and what != "pull":
            continue
        if what == "scan":
            # Default setup is off; code scanning is codeql.yml. An old one
            # is a run GitHub never queued and will not cancel.
            if now - made <= GHOST_AFTER:
                out.append((run["id"], "code scanning's default setup is off", "now"))
        elif what == "pull":
            sha = run.get("head_sha")
            if sha in heads:
                if sha in failed and past_gate(run):
                    out.append((run["id"], "ci-ok failed on this commit, so it cannot merge", False))
                continue
            force = "delete" if approval(run) else True
            # A run made after the pull request closed belongs to another
            # one with the same commit, perhaps opened a moment ago.
            if sha in closed and made <= closed[sha]:
                out.append((run["id"], "its pull request is closed", force))
            elif now - made > PULL_GRACE:
                out.append((run["id"], "no open pull request has this commit as its head", force))
        elif what == "branch":
            if run["head_branch"] not in branches and now - made > BRANCH_GRACE:
                out.append((run["id"], "its branch has no open pull request", False))
        elif what == "main":
            if newest[run.get("workflow_id")] is run or run.get("status") == "in_progress":
                continue
            if not has_started(run):
                out.append((run["id"], "a newer run of this workflow waits on main", False))
    made_at = {r["id"]: when(r["created_at"]) for r in live}
    return sorted(out, key=lambda item: now - made_at[item[0]] > STUCK_AFTER)   # stable: oldest first in each half


def passed_base(runs, repo, jobs_of):
    """The head of main's newest run with a verdict, if its ci-ok passed; else None.

    The verdict is the merge bot's own (automerge_gate.main_verdict), so the
    two never disagree about whether main is green: after a red run the next
    push runs every job again.
    """
    # Imported here: a maintainer's desktop fetches this file alone to sweep (tools/gc/gc.py).
    from automerge_gate import main_verdict
    run, passed = main_verdict(runs, repo, jobs_of)
    return run["head_sha"] if passed else None


# ---------- the API ----------

def gh(*args, check=True):
    done = subprocess.run(["gh", "api", "-H", "Accept: application/vnd.github+json", *args],
                          check=check, capture_output=True, text=True)
    if done.returncode != 0:
        return None
    return json.loads(done.stdout) if done.stdout.strip() else {}


def gh_pages(path):
    out = subprocess.run(["gh", "api", "--paginate", "--slurp", path], check=True,
                         capture_output=True, text=True).stdout
    items = []
    for page in json.loads(out):
        items.extend(page if isinstance(page, list)
                     else page.get("workflow_runs", page.get("actions_caches", [])))
    return items


def log(msg):
    print(msg, flush=True)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(msg + "\n")


def active_runs(repo, pages=gh_pages):
    runs = {}
    for status in (*ACTIVE, APPROVAL):
        for run in pages(f"repos/{repo}/actions/runs?status={status}&per_page=100"):
            runs[run["id"]] = run
    return list(runs.values())


def stale_caches(caches, open_prs):
    """The caches of pull requests that are no longer open, oldest first."""
    live = {f"refs/pull/{p['number']}/merge" for p in open_prs} | {f"refs/pull/{p['number']}/head" for p in open_prs}
    old = [c for c in caches if re.match(r"^refs/pull/\d+/(merge|head)$", c.get("ref") or "")
           and c["ref"] not in live]
    return sorted(old, key=lambda c: (c.get("last_accessed_at") or "", c["id"]))


def sweep(repo, dry_run, own=None, now=None, api=gh, pages=gh_pages, sleep=time.sleep):
    # The runs are read before the pull requests: every run in the list was
    # made before the pull requests were read, so its pull request is in them.
    runs = active_runs(repo, pages)
    open_prs = pages(f"repos/{repo}/pulls?state=open&per_page=100")
    closed_prs = api(f"repos/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=100") or []
    gate = api(f"repos/{repo}/actions/workflows/antt.yml/runs?event=pull_request&per_page=100", check=False) or {}
    reads = 0

    def jobs_of(run):
        """The run's jobs, or None when they are not known."""
        nonlocal reads
        if reads >= MAX_JOB_READS:
            return None
        reads += 1
        jobs = api(f"repos/{repo}/actions/runs/{run['id']}/jobs?per_page=100", check=False)
        return None if jobs is None else jobs.get("jobs", [])

    def has_started(run):
        if run.get("status") == "pending":   # held by its concurrency group
            return False
        jobs = jobs_of(run)
        return True if jobs is None else started(jobs)   # not known, so not cancelled

    def past_gate(run):
        return any(job.get("conclusion") == "success" for job in jobs_of(run) or [])

    todo = plan(runs, open_prs, closed_prs, repo, now or dt.datetime.now(dt.timezone.utc), has_started, own,
                failed_heads(gate.get("workflow_runs", [])), past_gate)
    by_id = {r["id"]: r for r in runs}
    log(f"sweep: {len(runs)} run(s) waiting or running, {len(todo)} nobody waits for"
        + (f"; cancelling the first {MAX_CANCELS}" if len(todo) > MAX_CANCELS else ""))
    todo = todo[:MAX_CANCELS]
    if todo:
        log("| run | workflow | branch | why |\n|---|---|---|---|")
    for run_id, why, force in todo:
        run = by_id[run_id]
        log(f"| {run_id} | {run.get('name')} | {run.get('head_branch')} | {why} |")
        if dry_run:
            continue
        if force == "delete":
            api(f"repos/{repo}/actions/runs/{run_id}", "-X", "DELETE", check=False)
        else:
            how = "force-cancel" if force == "now" else "cancel"
            api(f"repos/{repo}/actions/runs/{run_id}/{how}", "-X", "POST", check=False)
    caches = stale_caches(pages(f"repos/{repo}/actions/caches?per_page=100"), open_prs)[:MAX_CACHE_DELETES]
    if caches:
        log(f"sweep: deleting {len(caches)} cache(s) of pull requests no longer open")
    for cache in caches:
        if not dry_run:
            api(f"repos/{repo}/actions/caches/{cache['id']}", "-X", "DELETE", check=False)
    forced = {run_id for run_id, _, force in todo if force is True}
    if dry_run or not forced:
        return 0
    # A cancelled run still waits for a runner when a job of it says
    # `if: always()` (ci-ok does, so a cancelled run reports as failed, not
    # as skipped). For a run no open pull request needs, that wait is waste.
    sleep(SETTLE_SECONDS)
    for run in active_runs(repo, pages):
        if run["id"] in forced:
            log(f"sweep: {run['id']} still waits after the cancel; force-cancelling")
            api(f"repos/{repo}/actions/runs/{run['id']}/force-cancel", "-X", "POST", check=False)
    return 0


def main(argv):
    repo = os.environ.get("GH_REPO", "")
    if not repo:
        sys.exit("GH_REPO is not set")
    if argv[1:] == ["sweep"]:
        own = os.environ.get("GITHUB_RUN_ID", "")
        return sweep(repo, os.environ.get("DRY_RUN") == "true", int(own) if own.isdigit() else None)
    if len(argv) == 3 and argv[1] == "passed-base":
        # Most runs of main are ones a newer push replaced while they
        # waited; main_runs reads on until a run that says something.
        from automerge_gate import main_runs
        runs = main_runs(lambda page: (gh(
            f"repos/{repo}/actions/workflows/{argv[2]}/runs?branch=main&per_page=100&page={page}",
            check=False) or {}).get("workflow_runs", []), repo)
        sha = passed_base(runs, repo, lambda run_id: (gh(
            f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100", check=False) or {}).get("jobs", []))
        if not sha:
            return 1
        print(sha)
        return 0
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
