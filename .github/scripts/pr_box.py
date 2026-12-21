#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""A pull request shows that its author ran tools/check.py before CI spends a runner on it.

The queue is shared by everyone: a pull request that a local run would have
failed used to take hours of runners first. So tools/check.py ends with a
line for the pull request's description, and it names the commit it passed on:

    - [x] `tools/check.py` passed at `0123456789ab`

Until the description has that ticked line, naming a commit of this pull
request, no long job starts (antt.yml's `changes`, and the first job of each
other long workflow) and trusted-base fails, so nothing can merge. Adding the
line is enough: automerge_bot.py starts the held runs again.

A later commit does not need a new line: the quick checks (`repo` in antt.yml)
run on every push and still go first. The line is the author's word, not
proof; what it stops is a pull request nobody ran anything on.

Usage: GH_REPO=OWNER/NAME pr_box.py NUMBER    (needs gh and GH_TOKEN)
"""
import json
import os
import re
import subprocess
import sys

COMMAND = "tools/check.py"
# Pull requests opened before the box existed never saw it.
SINCE = "2026-12-23T12:00:00Z"
# GitHub lists at most this many commits of a pull request.
LISTED = 250
LINE = re.compile(r"^\s*[-*+]\s+\[[xX]\]\s[^\n]*" + re.escape(COMMAND) + r"[^\n]*?\bpassed at `?([0-9a-f]{12,40})\b", re.M)


def receipt(commit):
    """The line tools/check.py prints for the pull request's description."""
    return f"- [x] `{COMMAND}` passed at `{commit}`"


def named(body):
    """The commits that ticked lines name, outside comments and code blocks."""
    text = re.sub(r"<!--.*?(-->|\Z)", "", (body or "").replace("\r\n", "\n"), flags=re.S)
    text = re.sub(r"^ {0,3}(```|~~~).*?(^ {0,3}\1|\Z)", "", text, flags=re.S | re.M)
    return LINE.findall(text)


def applies(pr):
    """Not to a bot's pull request, nor to one opened before the box existed."""
    return (pr.get("user") or {}).get("type") != "Bot" and pr["created_at"] >= SINCE


def problem(pr, commits):
    """Why the pull request must wait, or None. commits: its commits' full hashes."""
    if not applies(pr):
        return None
    how = (f"Run `python3 {COMMAND}` on your last commit, fix what it reports, and put the line it prints "
           f"under Checklist in the description, like: {receipt('0123456789ab')} "
           "CI then starts by itself within about ten minutes; no new push is needed.")
    shas = named(pr.get("body"))
    if not shas:
        return f"The description does not show that you ran the checks. {how}"
    if len(commits) < LISTED and not any(c.startswith(s) for s in shas for c in commits):
        return f"The commit in the {COMMAND} line ({shas[0]}) is not in this pull request. {how}"
    return None


def read(repo, number, run=subprocess.run):
    """The pull request and its commits' hashes, from GitHub."""
    def api(*args):
        return json.loads(run(["gh", "api", *args], check=True, capture_output=True, text=True).stdout)
    pr = api(f"repos/{repo}/pulls/{number}")
    pages = api("--paginate", "--slurp", f"repos/{repo}/pulls/{number}/commits?per_page=100")
    return pr, [c["sha"] for page in pages for c in page]


def main(argv):
    if len(argv) != 1 or not argv[0].isdigit():
        print(__doc__, file=sys.stderr)
        return 2
    why = problem(*read(os.environ["GH_REPO"], argv[0]))
    if why:
        print(f"::error title=Run the checks first::{why}")
        return 1
    print(f"pr-box: {COMMAND} was run, or the box does not apply")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
