#!/usr/bin/env python3
"""Watch main and the merge queue: say so when main is red, and start what did not start.

Run by .github/workflows/automerge.yml after the merge step, every ten
minutes, from a checkout of main with GITHUB_TOKEN in GH_TOKEN. It works
whether or not auto-merge is switched on. Three things:

1. main's tip has a gate run. A merge that GITHUB_TOKEN asked for starts no
   push run, so a tip that has had none for five minutes gets one dispatched.
2. A red main is one open issue, "main is red", naming the last green commit,
   the first red one and the jobs that failed. The failed jobs are started
   once more, one time: when they pass, the failure was a flaky test, and the
   issue is closed and a second issue names the flaky jobs, so the flake is
   on record and not forgotten. When they fail again it is a real failure and
   the issue stays open until a run of main passes. Nothing is reverted by
   itself: with the merge queue a red main is a flaky test or a change outside
   the repository, and a person decides.
3. A pull request in the merge queue whose checks never started gets them
   dispatched on the queue's branch.

Usage: main_watch.py
Environment: GH_REPO (owner/name), DRY_RUN (`true` to only report).
"""
import datetime as dt
import os
import subprocess
import sys

import automerge_bot as B

REPO = B.REPO
RED = "main is red"
FLAKY = "Flaky on main: "
QUIET = 5 * 60  # seconds a new tip, or a new queue entry, is left to start its own run
FAILED = ("failure", "timed_out", "startup_failure")
ENTRIES = """query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) { mergeQueue(branch: "main") { entries(first: 100) { nodes {
    state enqueuedAt headCommit { oid } pullRequest { number } } } } } }"""


def acting():
    return os.environ.get("DRY_RUN") != "true"


def of_main(run, repo):
    """A gate run of main itself: a push, or the bot's own dispatch."""
    return (run.get("event") in ("push", "workflow_dispatch") and run.get("head_branch") == "main"
            and (run.get("head_repository") or {}).get("full_name") == repo)


def state(runs):
    """("green" | "red" | "again" | "unknown", run) from main's gate runs, newest first.

    A cancelled run says nothing, nor does a first attempt that still runs:
    the newest run that has ended decides. A later attempt that still runs
    is a failed run started once more: "again", and nothing is decided yet.
    """
    for run in runs:
        if run.get("status") != "completed":
            if run.get("run_attempt", 1) > 1:
                return "again", run
            continue
        if run.get("conclusion") in ("cancelled", "skipped"):
            continue
        return ("green" if run.get("conclusion") == "success" else "red"), run
    return "unknown", None


def span(runs, red):
    """(last green run or None, first red run): where main turned red, from the runs newest first."""
    first, seen = red, False
    for run in runs:
        seen = seen or run["id"] == red["id"]
        if not seen or run.get("status") != "completed" or run.get("conclusion") in ("cancelled", "skipped"):
            continue
        if run.get("conclusion") == "success":
            return run, first
        first = run
    return None, first


def red_text(red, green, first, failed, again):
    """The body of the "main is red" issue."""
    lines = [f"The gate run of `main` failed: {red['html_url']} (commit {red['head_sha'][:9]}, attempt "
             f"{red.get('run_attempt', 1)}).", ""]
    if green:
        lines += [f"Last green commit: {green['head_sha'][:9]}. First red commit: {first['head_sha'][:9]}. "
                  f"What landed between them: https://github.com/{REPO}/compare/{green['head_sha']}..."
                  f"{first['head_sha']}", ""]
    lines += ["Jobs that failed:", ""] + [f"- [{j['name']}]({j.get('html_url', red['html_url'])})" for j in failed]
    lines += ["", again, "",
              "Auto-merge goes on: with the merge queue every change is tested merged with main before it "
              "lands, so what is still broken fails there. Fix or revert with a pull request like any other. "
              "This issue closes itself when a run of main passes."]
    return "\n".join(lines)


def unstarted(entries, started, now):
    """The queue entries that wait for checks, are older than QUIET and have no run at all."""
    out = []
    for e in entries:
        sha = (e.get("headCommit") or {}).get("oid")
        if e.get("state") != "AWAITING_CHECKS" or not sha or started(sha):
            continue
        if (now - B.parse_time(e["enqueuedAt"])).total_seconds() > QUIET:
            out.append((e["pullRequest"]["number"], sha))
    return out


# ---------- acting on GitHub ----------

def issues(prefix):
    """The bot's own open issues whose title starts with prefix."""
    found = B.gh_pages(f"repos/{REPO}/issues?state=open&creator=github-actions%5Bbot%5D&per_page=100")
    return [i for i in found if "pull_request" not in i and i["title"].startswith(prefix)]


def post(path, method="POST", **data):
    if not acting():
        B.log(f"watch: would {method} {path}")
        return None
    return B.gh(f"repos/{REPO}/{path}", "-X", method, "--input", "-", data=data)


def failed_jobs(run, attempt=None):
    path = f"actions/runs/{run['id']}/jobs?per_page=100" if attempt is None else \
        f"actions/runs/{run['id']}/attempts/{attempt}/jobs?per_page=100"
    return [j for j in (B.gh(f"repos/{REPO}/{path}") or {}).get("jobs", []) if j.get("conclusion") in FAILED]


def main_runs():
    """main's gate runs, newest first: pages are read until one run has ended with a verdict."""
    runs = []
    for page in (1, 2, 3):
        got = (B.gh(f"repos/{REPO}/actions/workflows/antt.yml/runs?branch=main&per_page=100&page={page}")
               or {}).get("workflow_runs", [])
        runs += [r for r in got if of_main(r, REPO)]
        if len(got) < 100 or state(runs)[0] != "unknown":
            break
    return runs


def ensure_run(runs):
    """Start main's gates when its tip has had no run for QUIET seconds."""
    tip = B.git("rev-parse", "origin/main").stdout.strip()
    if any(r["head_sha"] == tip for r in runs):
        return
    last = B.gh(f"repos/{REPO}/activity?ref=refs/heads/main&per_page=1") or []
    if not last or last[0].get("after") != tip \
            or (B.now() - dt.datetime.fromisoformat(last[0]["timestamp"].replace("Z", "+00:00"))).total_seconds() < QUIET:
        return
    since = runs[0]["head_sha"] if runs else tip
    diff = B.git("diff", "--name-only", since, tip, check=False)
    paths = diff.stdout.split("\n") if diff.returncode == 0 else ["antt/", "stack/"]
    B.log(f"watch: main's tip {tip[:9]} has no gate run; starting one")
    if acting():
        B.dispatch_main_gates(paths)


def health(runs):
    now, run = state(runs)
    B.log(f"watch: main is {now}" + (f" at {run['head_sha'][:9]} ({run['html_url']})" if run else ""))
    if now in ("again", "unknown"):
        return
    open_red = issues(RED)
    if now == "green":
        flaky = [j["name"] for j in failed_jobs(run, 1)] if open_red and run.get("run_attempt", 1) > 1 else []
        for issue in open_red:
            why = (f"The failed jobs passed when started once more ({run['html_url']}), so they are flaky: "
                   + ", ".join(flaky) + ". A second issue keeps that on record.") if flaky else \
                f"A run of main passed: {run['html_url']}"
            post(f"issues/{issue['number']}/comments", body=why)
            post(f"issues/{issue['number']}", "PATCH", state="closed")
        if flaky and not issues(FLAKY + ", ".join(flaky)):
            post("issues", title=FLAKY + ", ".join(flaky),
                 body=f"These jobs failed on main at {run['head_sha'][:9]} and passed when started once more, with "
                      f"no change: {run['html_url']}\n\nA flaky test is a defect: make it deterministic, "
                      "then close this issue (MISTAKES.yaml, red-main-nobody-told).")
        return
    green, first = span(runs, run)
    failed = failed_jobs(run)
    if run.get("run_attempt", 1) == 1:
        again = "The failed jobs are started once more, one time, to tell a flaky test from a real failure."
        if acting():
            try:
                B.gh(f"repos/{REPO}/actions/runs/{run['id']}/rerun-failed-jobs", "-X", "POST")
            except subprocess.CalledProcessError as e:
                again = f"The failed jobs could not be started once more: {(e.stderr or '').strip()[:200]}"
    else:
        again = "They failed again when started once more: this is a real failure, not a flaky test."
    body = red_text(run, green, first, failed, again)
    if not open_red:
        post("issues", title=RED, body=body)
    elif open_red[0].get("body") != body:
        post(f"issues/{open_red[0]['number']}", "PATCH", body=body)


def nudge_queue():
    """Dispatch the checks of a queued pull request that never started.

    The merge queue starts them with a merge_group event; should GitHub start
    none for a pull request that GITHUB_TOKEN added, they are dispatched on
    the queue's own branch, where they report on the same commit.
    """
    owner, name = REPO.split("/")
    data = B.gh("graphql", "-f", f"query={ENTRIES}", "-f", f"owner={owner}", "-f", f"name={name}")
    queue = (data["data"]["repository"].get("mergeQueue") or {}).get("entries", {}).get("nodes", [])
    waiting = unstarted(queue, lambda sha: (B.gh(f"repos/{REPO}/actions/runs?head_sha={sha}&per_page=1")
                                            or {}).get("total_count", 0) > 0, B.now())
    for number, sha in waiting:
        refs = B.gh(f"repos/{REPO}/git/matching-refs/heads/gh-readonly-queue/main/pr-{number}-") or []
        branch = next((r["ref"][len("refs/heads/"):] for r in refs if r["object"]["sha"] == sha), None)
        B.log(f"watch: #{number} waits in the queue at {sha[:9]} with no run; starting its checks on {branch}")
        if branch and acting():
            subprocess.run(["gh", "workflow", "run", "antt.yml", "--ref", branch], check=True)
            subprocess.run(["gh", "workflow", "run", "trusted-base.yml", "--ref", branch,
                            "-f", f"pr={number}"], check=True)


def main():
    B.git("fetch", "--quiet", "origin", "main")
    failed = 0
    runs = []
    for step in (lambda: runs.extend(main_runs()), lambda: ensure_run(runs), lambda: health(runs), nudge_queue):
        try:
            step()
        except (subprocess.CalledProcessError, KeyError, TypeError, ValueError) as e:
            # One step that GitHub did not answer must not stop the others.
            failed = 1
            B.log(f"watch: a step failed: {getattr(e, 'stderr', None) or e!r}"[:400])
    return failed


if __name__ == "__main__":
    if not REPO:
        sys.exit("GH_REPO is not set")
    sys.exit(main())
