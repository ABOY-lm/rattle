#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""A pull request shows that its author ran tools/check.py before CI spends a runner on it.

The queue is shared by everyone: a pull request that a local run would have
failed used to take hours of runners first. So tools/check.py ends with a
line for the pull request's description, and it names the commit it passed on:

    - [x] My checks are green: `tools/check.py` passed at `0123456789ab`

Until the description has that ticked line, naming a commit of this pull
request, no long job starts (antt.yml's `changes`, and the first job of each
other long workflow) and trusted-base fails, so nothing can merge. Adding the
line is enough: automerge_bot.py starts the held runs again.

A later commit does not need a new line: the quick checks (`repo` in antt.yml)
run on every push and still go first. The line is the author's word, not
proof; what it stops is a pull request nobody ran anything on.

A pull request that changes a protected file (the trusted base, or a path that
is the owner's alone; CODEOWNERS says which) also waits for a person: nothing
long starts until the owner or a core maintainer (MAINTAINERS) comments `/ci`
on it or approves it. Their own pull requests start at once.

Usage: GH_REPO=OWNER/NAME pr_box.py [--line] NUMBER    (needs gh and GH_TOKEN)
       --line judges the description alone, for trusted-base, which starts nothing
"""
import json
import os
import re
import subprocess
import sys

import trusted_base

COMMAND = "tools/check.py"
# Pull requests opened before the box existed never saw it.
SINCE = "2026-12-23T12:00:00Z"
# One question to GitHub lists at most this many commits or files of a pull request.
LISTED = 100
OWNER = "noler-projects"
START = re.compile(r"^\s*/ci\s*$", re.M)
QUESTION = """query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) { pullRequest(number: $number) {
    body createdAt author { __typename login }
    commits(last: 100) { nodes { commit { oid } } }
    files(first: 100) { nodes { path } }
    comments(last: 100) { nodes { body author { login } } }
    reviews(last: 100, states: APPROVED) { nodes { author { login } } } } } }"""
LINE = re.compile(r"^\s*[-*+]\s+\[[xX]\]\s(?![^\n]*\b(?:red|not|failed|fails)\b)[^\n]*" + re.escape(COMMAND) + r"[^\n]*?\bpassed at `?([0-9a-f]{12,40})\b", re.M)

# The box in any state: not ticked, ticked with no commit, or answered with a failure.
ANSWER = re.compile(r"^\s*[-*+]\s+\[[ xX]\]\s[^\n]*" + re.escape(COMMAND), re.M)


def receipt(commit):
    """The line tools/check.py prints for the pull request's description."""
    return f"- [x] My checks are green: `{COMMAND}` passed at `{commit}`"


def named(body):
    """The commits that ticked lines name."""
    return LINE.findall(shown(body))


def shown(body):
    """The description outside comments and code blocks."""
    text = re.sub(r"<!--.*?(-->|\Z)", "", (body or "").replace("\r\n", "\n"), flags=re.S)
    return re.sub(r"^ {0,3}(```|~~~).*?(^ {0,3}\1|\Z)", "", text, flags=re.S | re.M)


def applies(pr):
    """Not to a bot's pull request, nor to one opened before the box existed."""
    return (pr.get("user") or {}).get("type") != "Bot" and pr["created_at"] >= SINCE


def protected(files):
    """The files a maintainer must look at before CI spends a runner on them."""
    pats = trusted_base.patterns()
    alone = set(trusted_base.owner_only(files))
    return [f for f in files if f in alone or trusted_base.trusted(f, pats)]


def waits(pr):
    """Why a pull request that changes protected files must wait for a person, or None."""
    if not applies(pr):
        return None
    may = trusted_base.core_maintainers() | {OWNER}
    if {who.lower() for who in [pr["user"]["login"], *pr["started_by"]]} & may:
        return None
    found = protected(pr["files"])
    if not found and len(pr["files"]) < LISTED:
        return None
    what = ", ".join(f"`{f}`" for f in found[:3]) + (" and more" if len(found) > 3 else "")
    return (f"This pull request changes protected files ({what or 'too many files to list'}), so CI waits for a person. "
            "It starts within about ten minutes after the owner or a core maintainer comments `/ci` "
            "or approves the pull request. You have nothing to do.")


def problem(pr):
    """Why the pull request's description sends it back, or None."""
    if not applies(pr):
        return None
    how = (f"Run `python3 {COMMAND}` on your last commit, fix what it reports, and put the line it prints "
           f"under Checklist in the description, like: {receipt('0123456789ab')} "
           "CI then starts by itself within about ten minutes; no new push is needed.")
    shas, commits = named(pr.get("body")), pr["commits"]
    if not shas:
        if ANSWER.search(shown(pr.get("body"))):
            return ("The description does not say that your checks are green (the box is not ticked, names no commit, "
                    f"or says they failed). Please check yourself and make sure they are green first. {how}")
        return f"The description does not show that you ran the checks. {how}"
    if len(commits) < LISTED and not any(c.startswith(s) for s in shas for c in commits):
        return f"The commit in the {COMMAND} line ({shas[0]}) is not in this pull request. {how}"
    return None


def read(repo, number, run=subprocess.run):
    """The pull request as GitHub has it now, in one question (the token's hourly limit is shared)."""
    owner, name = repo.split("/")
    out = run(["gh", "api", "graphql", "-f", f"query={QUESTION}", "-f", f"owner={owner}", "-f", f"name={name}",
               "-F", f"number={number}"], check=True, capture_output=True, text=True).stdout
    pr = json.loads(out)["data"]["repository"]["pullRequest"]

    def login(said):
        return (said["author"] or {}).get("login", "")  # a deleted account has no author
    comments = [c for c in pr["comments"]["nodes"] if START.search(c["body"])]
    return {"body": pr["body"], "created_at": pr["createdAt"],
            "user": {"type": (pr["author"] or {}).get("__typename"), "login": login(pr)},
            "commits": [c["commit"]["oid"] for c in pr["commits"]["nodes"]],
            "files": [f["path"] for f in (pr["files"] or {"nodes": []})["nodes"]],
            "started_by": [login(said) for said in comments + pr["reviews"]["nodes"]]}


def main(argv):
    line_only = argv[:1] == ["--line"]
    argv = argv[line_only:]
    if len(argv) != 1 or not argv[0].isdigit():
        print(__doc__, file=sys.stderr)
        return 2
    pr = read(os.environ["GH_REPO"], argv[0])
    why = problem(pr)
    if why:
        print(f"::error title=Run the checks first::{why}")
        return 1
    why = None if line_only else waits(pr)
    if why:
        print(f"::error title=Waiting for a maintainer::{why}")
        return 1
    print(f"pr-box: {COMMAND} was run, or the box does not apply")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
