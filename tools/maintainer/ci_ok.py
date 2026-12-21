#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Has a required check passed on exactly this commit? land-pr.sh asks before it merges.

    python3 -B tools/maintainer/ci_ok.py SHA           # what is known now
    python3 -B tools/maintainer/ci_ok.py SHA --wait    # until there is a verdict
    python3 -B tools/maintainer/ci_ok.py SHA --check trusted-base --rerun --wait

GitHub itself refuses a merge without the required checks, for the owner as
for everyone; this asks first, so a landing waits instead of being refused.
--rerun starts a failed check once more, one time: trusted-base fails on the
owner's paths until the owner's approval is on the commit, and nothing starts
it again when that approval arrives.

Exit 0: the check, reported by GitHub Actions, passed on SHA. 1: it ended any
other way. 2: no verdict yet, or GitHub could not be asked.
"""
import json
import os
import subprocess
import sys
import time

REPO = "openrattleorg/rattle"
CHECK = "ci-ok"
ACTIONS = 15368  # the GitHub Actions app; a check of this name from another app counts for nothing
EVERY = int(os.environ.get("CI_OK_EVERY", "60"))  # seconds between two questions
LONGEST = 6 * 3600


def newest(runs, check=CHECK, after=0):
    """The newest run of the check by GitHub Actions with an id above `after`, or None."""
    ours = [r for r in runs if r["name"] == check and r["app"]["id"] == ACTIONS and r["id"] > after]
    return max(ours, key=lambda r: r["id"]) if ours else None


def verdict(runs, check=CHECK, after=0):
    """"passed", "failed" or "pending", from the check runs of one commit."""
    run = newest(runs, check, after)
    if run is None or run["status"] != "completed":
        return "pending"
    return "passed" if run["conclusion"] == "success" else "failed"


def gh(*args):
    out = subprocess.run(["gh", "api", *args], capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise OSError(out.stderr.strip())
    return out.stdout


def ask(sha, check=CHECK):
    return json.loads(gh(f"repos/{REPO}/commits/{sha}/check-runs?check_name={check}&per_page=100"))["check_runs"]


def rerun(run):
    """Start a failed check's job again. For GitHub Actions the check run's id is the job's."""
    gh("-X", "POST", f"repos/{REPO}/actions/jobs/{run['id']}/rerun")


def main(argv, ask=ask, sleep=time.sleep, clock=time.monotonic, rerun=rerun):
    argv = list(argv)
    wait, again, check = "--wait" in argv, "--rerun" in argv, CHECK
    if "--check" in argv[:-1]:
        check = argv.pop(argv.index("--check") + 1)
    shas = [a for a in argv if a not in ("--wait", "--rerun", "--check")]
    if len(shas) != 1 or len(shas[0]) != 40:
        print("usage: ci_ok.py FULL_SHA [--check NAME] [--rerun] [--wait]", file=sys.stderr)
        return 2
    sha, start, after = shas[0], clock(), 0
    while True:
        try:
            runs = ask(sha, check)
            now = verdict(runs, check, after)
            if now == "failed" and again:
                # Only a run newer than the failed one counts from here on.
                again, failed = False, newest(runs, check, after)
                rerun(failed)
                after, now = failed["id"], "pending"
                print(f"{check}: failed on {sha[:9]}; started once more")
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as e:
            print(f"{check}: could not ask GitHub: {e}", file=sys.stderr)
            now = "pending"
        if now != "pending" or not wait or clock() - start > LONGEST:
            print(f"{check}: {now} on {sha[:9]}")
            return {"passed": 0, "failed": 1, "pending": 2}[now]
        sleep(EVERY)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
