#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Has CI passed on exactly this commit? land-pr.sh asks before it merges.

    python3 -B tools/maintainer/ci_ok.py SHA           # what is known now
    python3 -B tools/maintainer/ci_ok.py SHA --wait    # until there is a verdict

The merge uses the owner's right to pass branch protection, because the
trusted-base check fails on the owner's paths by design. That right also
passes a ci-ok that failed or never ran, so this is what holds a landing to it.

Exit 0: ci-ok, reported by GitHub Actions, passed on SHA. 1: it ended any
other way. 2: no verdict yet, or GitHub could not be asked.
"""
import json
import subprocess
import sys
import time

REPO = "openrattleorg/rattle"
CHECK = "ci-ok"
ACTIONS = 15368  # the GitHub Actions app; a check of this name from another app counts for nothing
EVERY = 60
LONGEST = 6 * 3600


def verdict(runs):
    """"passed", "failed" or "pending", from the check runs of one commit."""
    ours = [r for r in runs if r["name"] == CHECK and r["app"]["id"] == ACTIONS]
    if not ours:
        return "pending"
    newest = max(ours, key=lambda r: r["id"])
    if newest["status"] != "completed":
        return "pending"
    return "passed" if newest["conclusion"] == "success" else "failed"


def ask(sha):
    out = subprocess.run(["gh", "api", f"repos/{REPO}/commits/{sha}/check-runs?check_name={CHECK}&per_page=100"],
                         capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise OSError(out.stderr.strip())
    return json.loads(out.stdout)["check_runs"]


def main(argv, ask=ask, sleep=time.sleep, clock=time.monotonic):
    wait = "--wait" in argv
    shas = [a for a in argv if a != "--wait"]
    if len(shas) != 1 or len(shas[0]) != 40:
        print("usage: ci_ok.py FULL_SHA [--wait]", file=sys.stderr)
        return 2
    sha, start = shas[0], clock()
    while True:
        try:
            now = verdict(ask(sha))
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as e:
            print(f"ci-ok: could not ask GitHub: {e}", file=sys.stderr)
            now = "pending"
        if now != "pending" or not wait or clock() - start > LONGEST:
            print(f"ci-ok: {now} on {sha[:9]}")
            return {"passed": 0, "failed": 1, "pending": 2}[now]
        sleep(EVERY)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
