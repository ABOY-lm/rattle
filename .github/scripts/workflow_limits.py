#!/usr/bin/env python3
"""Check that every workflow job has a time limit and every workflow a
concurrency group.

A job without `timeout-minutes` runs for GitHub's default of six hours when
it hangs, holding a runner the whole time. A workflow without a
`concurrency` group, at the top or on every job, can run twice at once and
race itself. A job that calls a reusable workflow (`uses:`) takes its limit
from that workflow, so it is skipped.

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
    return out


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
