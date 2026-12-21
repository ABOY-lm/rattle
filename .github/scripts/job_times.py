#!/usr/bin/env python3
"""Fail when a job's slowest green run comes near its time limit.

A limit set to the usual run time cuts the job on the first slow runner,
and the required check goes red with nothing wrong (MISTAKES:
time-limit-at-observed-time). This reads the green runs of the gating
workflows on main from the last seven days and fails when a job's slowest
one took more than half its `timeout-minutes`.

Run daily by .github/workflows/job-times.yml from a checkout of main, with
GITHUB_TOKEN in GH_TOKEN and the repository in GH_REPO. It reads the
workflow files of main and run data from the API, nothing else.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import workflow_limits

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ("antt.yml", "trusted-base.yml", "landing.yml")
DAYS = 7
MAX_RUNS = 20


def limits(text):
    """(pattern for the job's shown name, minutes) for each job of a workflow."""
    out = []
    for job, body in workflow_limits.bodies(text).items():
        raw = workflow_limits.value(body, "timeout-minutes")
        if not raw or not raw.isdigit():
            continue
        shown = workflow_limits.value(body, "name") or job
        parts = re.split(r"\$\{\{.*?\}\}", shown)
        out.append((re.compile("^" + ".*".join(map(re.escape, parts)) + "$"), int(raw), shown))
    return out


def minutes(job):
    """From the first step's start to the last step's end: the job's own
    completed_at can trail its last step by minutes of GitHub bookkeeping."""
    steps = [s for s in job.get("steps") or [] if s.get("started_at") and s.get("completed_at")]
    if steps:
        start, end = min(s["started_at"] for s in steps), max(s["completed_at"] for s in steps)
    else:
        start, end = job.get("started_at"), job.get("completed_at")
    if not start or not end:
        return None
    parse = lambda s: dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    return (parse(end) - parse(start)).total_seconds() / 60


def too_slow(rules, jobs):
    """The jobs whose slowest green run took over half their limit."""
    slowest = {}
    for job in jobs:
        if job.get("conclusion") != "success":
            continue
        took = minutes(job)
        for pattern, limit, shown in rules:
            if took is not None and pattern.match(job.get("name", "")):
                if took > slowest.get(shown, (0, limit))[0]:
                    slowest[shown] = (took, limit)
                break
    return [f"`{shown}` took {took:.1f} min of its {limit}; give it at least {int(took * 2 + 1)}"
            for shown, (took, limit) in sorted(slowest.items()) if took > limit / 2]


def gh(path):
    out = subprocess.run(["gh", "api", path], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def main():
    repo = os.environ["GH_REPO"]
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=DAYS)).strftime("%Y-%m-%d")
    problems = []
    for name in WORKFLOWS:
        rules = limits((ROOT / ".github" / "workflows" / name).read_text())
        runs = gh(f"repos/{repo}/actions/workflows/{name}/runs?branch=main&status=success"
                  f"&created=>={since}&per_page={MAX_RUNS}").get("workflow_runs", [])
        jobs = []
        for run in runs:
            jobs += gh(f"repos/{repo}/actions/runs/{run['id']}/jobs?per_page=100").get("jobs", [])
        problems += [f"{name}: {p}" for p in too_slow(rules, jobs)]
    for p in problems:
        print(p, file=sys.stderr)
    if not problems:
        print(f"job-times: every gating job's slowest green run in {DAYS} days is within half its limit")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
