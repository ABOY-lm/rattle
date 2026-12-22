#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Report each landing on main that changed an owner-only path and that its owner did not make.

    python3 -I -B owner_audit.py BEFORE AFTER [--issue]

What keeps the owner's paths the owner's is the required trusted-base check. A
required check is matched by its name, so a job of the same name in another
workflow could stand in for it. This reads what landed instead: every commit on
main's first-parent line after BEFORE, up to AFTER.
  - Each landing is judged by the CODEOWNERS of the main it landed on, never by
    the one it brought, and the code that reads it is BEFORE's trusted_base.py.
  - A change to the gate or to this audit (OWN) counts as the owner's path
    whatever CODEOWNERS says.
  - A landing with no pull request has no merger, so it is reported too.

It runs in two places, because a landing can also change the place it runs from:
ci-sweep.yml, with the copy of this file from before the landings it reads, and
tools/maintainer/land-pr.sh, with the owner's own copy, on everything new since
the owner last updated main. What neither can see is in MISTAKES.yaml,
gate-run-from-the-pr. --issue also opens an issue for each finding.
Needs gh, GH_REPO (owner/name) and the history from BEFORE to AFTER.
"""
import json
import os
import subprocess
import sys
import types

RULES = ".github/scripts/trusted_base.py"
OWNERS = ".github/CODEOWNERS"
OWN = {RULES, OWNERS, ".github/workflows/trusted-base.yml", ".github/workflows/ci-sweep.yml",
       "tools/maintainer/owner_audit.py", "tools/maintainer/land-pr.sh"}


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def gh(path):
    return json.loads(subprocess.run(["gh", "api", path], check=True, capture_output=True, text=True).stdout)


def rules_at(rev):
    rules = types.ModuleType("trusted_base")
    rules.__file__ = os.path.abspath(RULES)
    exec(compile(git("show", f"{rev}:{RULES}"), RULES, "exec"), rules.__dict__)
    return rules


def merger_of(sha):
    """The login that merged the pull request whose merge is this commit, or None."""
    repo = os.environ["GH_REPO"]
    for pr in gh(f"repos/{repo}/commits/{sha}/pulls"):
        if pr.get("merge_commit_sha") == sha:
            return (gh(f"repos/{repo}/pulls/{pr['number']}").get("merged_by") or {}).get("login")
    return None


def breaches(before, after, merger_of=merger_of):
    """[(commit, merger, [paths])] for each landing on the owner's paths that is not the owner's."""
    rules, out = rules_at(before), []
    for sha in git("rev-list", "--first-parent", "--reverse", f"{before}..{after}").split():
        # --no-renames: a file moved out of an owner's folder shows its old name too.
        files = [f for f in git("diff", "--name-only", "--no-renames", "-z", f"{sha}^1", sha).split("\0") if f]
        owners = git("show", f"{sha}^1:{OWNERS}")
        alone = sorted({*rules.owner_only(files, owners), *OWN.intersection(files)})
        if not alone:
            continue
        may = set.intersection(*({o.lstrip("@").lower() for o in rules.owners(f, owners) if o != rules.CORE_TEAM}
                                 for f in alone))
        merger = (merger_of(sha) or "").lower()
        if merger not in may:
            out.append((sha, merger or "(no pull request)", alone))
    return out


def open_issue(title, sha, merger, alone):
    repo = os.environ["GH_REPO"]
    # Only this workflow's own issues count, so nobody can file one first to keep it quiet.
    if gh(f"search/issues?q=repo:{repo}+is:issue+author:app/github-actions+in:title+{sha[:12]}").get("total_count"):
        return
    body = (f"{sha} changed paths only their owner lands, and {merger} landed it:\n\n"
            + "\n".join(f"- `{f}`" for f in alone[:50])
            + "\n\nRead the whole change, and check that the trusted-base check on its head came from "
              ".github/workflows/trusted-base.yml.")
    subprocess.run(["gh", "issue", "create", "-R", repo, "--title", title, "--body", body], check=True)


def main(argv):
    issue = "--issue" in argv
    revs = [a for a in argv if a != "--issue"]
    if len(revs) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    found = breaches(*revs)
    for sha, merger, alone in found:
        title = f"owner audit: {sha[:12]} landed owner-only paths, merged by {merger}"
        print(f"::error::{title}: {', '.join(alone[:10])}")
        if issue:
            open_issue(title, sha, merger, alone)
    if not found:
        print("owner audit: every landing on an owner-only path was its owner's")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
