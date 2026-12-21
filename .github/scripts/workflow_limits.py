#!/usr/bin/env python3
"""Check that every workflow job has a bounded time limit and every workflow a
concurrency group.

A job without `timeout-minutes` runs for GitHub's default of six hours when
it hangs, holding a runner the whole time. A workflow without a
`concurrency` group, at the top or on every job, can run twice at once and
race itself. A job that calls a reusable workflow (`uses:`) takes its limit
from that workflow, so it is skipped.

A limit over an hour needs a row in LONG_JOBS giving the job's slowest green
run (MISTAKES: limit-present-but-unbounded). A workflow with a ci-ok job
holds no long job, so its run ends when the verdict does
(long-job-holds-gating-run); each job ci-ok needs runs on ubuntu, the one
free runner class GitHub always has (required-check-on-scarce-runner). A long
job runs on a pull request only with a label, a named reason, or behind a
gate job that runs platform_lanes.py (advisory-lane-on-every-push), and a trigger on a finished workflow_run
filters on that run's conclusion (trigger-on-every-completion). In a job
sharded by strategy.job-index, every run step uses its shard or runs in one
part only (same-suite-in-every-shard).

Reads the workflow files as text, by indentation, so it needs no YAML
library: jobs sit at two spaces under `jobs:`, their keys at four.
"""
import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOP_KEY = re.compile(r"([A-Za-z0-9_-]+):")
JOB = re.compile(r"  ([A-Za-z0-9_-]+):\s*(?:#.*)?")
JOB_KEY = re.compile(r"    ([A-Za-z0-9_-]+):")
HOUR = 60
# (workflow, job) -> (most minutes, may run on any pull request, why).
LONG_JOBS = {
    ("landing.yml", "landing"): (350, True,
        "devloop --landing, slowest green 5 h 40; the bot merges antt code only after it"),
    ("platforms.yml", "build"): (150, False, "Windows lanes build antt cold, slowest green 2 h"),
    ("slow-kernel.yml", "recheck"): (180, True,
        "the proved kernel rechecks std, slowest green 2 h 20; only PRs to the kernels"),
    ("windows-tests.yml", "test"): (240, True,
        "the whole Windows suite, slowest green 3 h; a PR runs it only when it edits this file"),
    ("macos.yml", "macos"): (120, False, "Stage 0 build on Apple Silicon, slowest green 70 min"),
    ("codeql.yml", "analyze"): (120, False,
        "code scanning on main and weekly, never on a PR; one scan at a time"),
}


def jobs(text):
    """Map each job name to the set of its own keys."""
    found = {}
    current = None
    in_jobs = False
    for line in text.splitlines():
        top = TOP_KEY.match(line)
        if top:
            in_jobs = top.group(1) == "jobs"
            current = None
            continue
        if not in_jobs:
            continue
        job = JOB.fullmatch(line)
        if job:
            current = found.setdefault(job.group(1), set())
            continue
        key = JOB_KEY.match(line)
        if key and current is not None:
            current.add(key.group(1))
    return found


def bodies(text):
    """Map each job name to its text."""
    found, current, in_jobs = {}, None, False
    for line in text.splitlines():
        top = TOP_KEY.match(line)
        if top:
            in_jobs = top.group(1) == "jobs"
            current = None
            continue
        if not in_jobs:
            continue
        job = JOB.fullmatch(line)
        if job:
            current = job.group(1)
            found[current] = ""
        elif current is not None:
            found[current] += line + "\n"
    return found


def triggers(text):
    """The event names under the workflow's top-level `on:`."""
    found, inside = set(), False
    for line in text.splitlines():
        top = TOP_KEY.match(line)
        if top:
            inside = top.group(1) == "on"
            continue
        if inside and (m := re.match(r"  ([A-Za-z_]+):", line)):
            found.add(m.group(1))
    return found


def value(body, key):
    m = re.search(rf"^    {key}: (.+?)\s*(?:#.*)?$", body, re.M)
    return m.group(1) if m else None


def limit_problems(name, text):
    out = []
    jobs_text = bodies(text)
    events = triggers(text)
    gated = "ci-ok" in jobs_text
    # platform_lanes.py builds a pull request's lanes only for a platform change or the label.
    lanes_gate = "platform_lanes.py" in jobs_text.get("gate", "")
    for job, body in jobs_text.items():
        raw = value(body, "timeout-minutes")
        minutes = int(raw) if raw and raw.isdigit() else None
        if minutes is None or minutes <= HOUR:
            continue
        row = LONG_JOBS.get((name, job))
        if gated:
            out.append(f"{name}: job `{job}` runs {minutes} min beside ci-ok; give it a workflow of its own")
        elif row is None:
            out.append(f"{name}: job `{job}` runs {minutes} min; over an hour needs a LONG_JOBS row")
        elif minutes > row[0]:
            out.append(f"{name}: job `{job}` runs {minutes} min; LONG_JOBS allows {row[0]}")
        elif "pull_request" in events and not (row and row[1]) and "labels" not in (value(body, "if") or "") \
                and not (lanes_gate and "needs.gate.outputs." in (value(body, "if") or "")):
            out.append(f"{name}: job `{job}` runs {minutes} min on every pull request; ask for a label in its if:")
    for job, body in jobs_text.items():
        if "strategy.job-index" not in body:
            continue
        for step in re.split(r"^      - ", body, flags=re.M)[1:]:
            if "run:" in step and "matrix." not in step and "strategy.job-" not in step:
                title = re.search(r"name: (.+)", step)
                out.append(f"{name}: sharded job `{job}` repeats step "
                           f"`{title[1] if title else step.splitlines()[0]}` in every part; "
                           "give it `if: matrix.part == 1` or a shard")
    if gated:
        needs = value(jobs_text["ci-ok"], "needs") or ""
        for job in re.findall(r"[A-Za-z0-9_-]+", needs):
            runs_on = value(jobs_text.get(job, ""), "runs-on") or ""
            if not runs_on.startswith("ubuntu-"):
                out.append(f"{name}: ci-ok needs `{job}`, which runs on {runs_on or 'nothing'}; required jobs run on ubuntu")
    on_completion = re.search(r"^  workflow_run:\n(?:    .*\n)*?    types: \[[^\]]*completed", text, re.M)
    if on_completion and "github.event.workflow_run.conclusion" not in text:
        out.append(f"{name}: starts on workflow_run without filtering on github.event.workflow_run.conclusion")
    return out


def top_keys(text):
    return {m.group(1) for line in text.splitlines() if (m := TOP_KEY.match(line))}


def problems(name, text):
    out = []
    found = jobs(text)
    if not found:
        out.append(f"{name}: no jobs found under `jobs:`")
    for job, keys in found.items():
        if "uses" not in keys and "timeout-minutes" not in keys:
            out.append(f"{name}: job `{job}` has no timeout-minutes")
    if "concurrency" not in top_keys(text) and not all(
        "concurrency" in keys for keys in found.values()
    ):
        out.append(f"{name}: no concurrency group, at the top or on every job")
    return out + limit_problems(name, text)


def codeql_problems(root):
    """Code scanning lives in the repo, never in GitHub's default setup.

    Default setup scanned every pull request ref in eight languages and
    queued runs no API could cancel. codeql.yml must exist, run on main
    and a schedule, and never on a pull request.
    """
    path = root / ".github" / "workflows" / "codeql.yml"
    if not path.exists():
        return ["codeql.yml: missing; code scanning must be a workflow in the repo"]
    events = triggers(path.read_text())
    out = []
    for event in ("pull_request", "pull_request_target"):
        if event in events:
            out.append(f"codeql.yml: runs on {event}; scan main and a schedule only")
    if not {"push", "schedule"} <= events:
        out.append("codeql.yml: must run on push to main and on a schedule")
    return out


def check(root):
    out = codeql_problems(root)
    for path in sorted((root / ".github" / "workflows").glob("*.y*ml")):
        out += problems(path.name, path.read_text())
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 on any problem")
    ap.parse_args()
    out = check(ROOT)
    for line in out:
        print(line, file=sys.stderr)
    if out:
        return 1
    print("workflow limits: every job has a time limit, every workflow a concurrency group")
    return 0


if __name__ == "__main__":
    sys.exit(main())
