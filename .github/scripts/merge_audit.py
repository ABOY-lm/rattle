#!/usr/bin/env python3
"""Did every commit on main come through the merge queue, green? If not, say so.

Run every hour by .github/workflows/merge-audit.yml from a checkout of main.
It fails, and keeps one open issue, when any of this is true:

1. A commit on main's first-parent line has no passed gate run from the merge
   queue on that exact commit. The queue tests the commit that becomes main,
   so a commit without such a run was pushed or merged past the queue.
2. A landing changed a path that is the owner's alone (trusted_base.py) and
   the pull request's head carries no `owner-approved` status from the owner.
3. main's rules no longer hold a merge queue with ci-ok and trusted-base
   required, or somebody may bypass them.

This is what makes a break-glass visible. The owner can still switch the
rule off in the repository settings (GitHub records that in the rule's
history), and this audit then reports the switch and every commit that
landed meanwhile until the owner lists it in EXCUSED with the reason, in a
pull request of its own.

It audits from the first commit the queue landed: before the queue is
switched on there is nothing to hold main to, and it only says so.

Usage: merge_audit.py
Environment: GH_REPO (owner/name), DRY_RUN (`true` to only report).
"""
import subprocess
import sys

import automerge_bot as B
import main_watch as W
import trusted_base as T

REPO = B.REPO
TITLE = "A commit reached main outside the merge queue"
DAYS = 14     # how far back main is read
MOST = 300    # and at most this many commits
REQUIRED = {"ci-ok", "trusted-base"}
QUEUE_BRANCH = "gh-readonly-queue/main/"
# commit -> why it was let in past the queue. Each row is a break-glass the owner answers for.
EXCUSED = {}


def tested_by_queue(runs):
    """The commits with a passed gate run of the merge queue: its own event, or the
    bot's dispatch on the queue's branch (main_watch.py)."""
    return {r["head_sha"] for r in runs
            if r.get("conclusion") == "success" and (r.get("head_branch") or "").startswith(QUEUE_BRANCH)
            and r.get("event") in ("merge_group", "workflow_dispatch")
            and (r.get("head_repository") or {}).get("full_name") == REPO}


def rule_findings(rules, bypass):
    """What is wrong with main's rules. bypass: ruleset id -> its bypass actors, where readable."""
    kinds = {r.get("type"): r for r in rules}
    out = []
    if "merge_queue" not in kinds:
        out.append("main has no merge queue rule: anything that passes on its own can merge")
    need = {c.get("context") for r in rules if r.get("type") == "required_status_checks"
            for c in (r.get("parameters") or {}).get("required_status_checks", [])}
    for check in sorted(REQUIRED - need):
        out.append(f"no rule on main requires the check `{check}`")
    for r in rules:
        if r.get("type") in ("merge_queue", "required_status_checks") and bypass.get(r.get("ruleset_id")):
            out.append(f"ruleset {r.get('ruleset_id')} ({r['type']}) lets somebody bypass it")
    return sorted(set(out))


def audit(commits, tested, owner_files, approved, rules, bypass, excused=EXCUSED):
    """None while the queue was never on; else the findings, [] when all is well.

    commits: (sha, [parents]) on main's first-parent line, newest first.
    tested: the commits the queue's gate passed on. owner_files(sha, parents):
    the owner-only paths the commit changed. approved(sha): the owner approved it.
    """
    on = [n for n, (sha, _) in enumerate(commits) if sha in tested]
    queue_rule = any(r.get("type") == "merge_queue" for r in rules)
    if not on and not queue_rule:
        return None
    out = rule_findings(rules, bypass)
    # Everything from the queue's first landing on; with the rule on and no
    # landing yet, nothing has reached main since.
    for sha, parents in commits[:max(on) + 1 if on else 0]:
        if sha in excused:
            continue
        if sha not in tested:
            out.append(f"{sha} reached main without a passed ci-ok from the merge queue on it")
        files = owner_files(sha, parents)
        head = parents[1] if len(parents) > 1 else sha
        if files and not approved(head):
            out.append(f"{sha} changes the owner's paths ({', '.join(files[:5])}) and {head[:9]} "
                       "carries no `owner-approved` status from the owner")
    return out


# ---------- reading git and GitHub ----------

def commits():
    out = B.git("log", "--first-parent", f"--since={DAYS}.days", "-n", str(MOST), "--format=%H %P", "origin/main").stdout
    return [(line.split()[0], line.split()[1:]) for line in out.splitlines() if line.strip()]


def owner_files(sha, parents):
    if not parents:
        return []
    files = [f for f in B.git("diff", "--name-only", "-z", "--no-renames", parents[0], sha).stdout.split("\0") if f]
    owners = B.git("show", f"{parents[0]}:.github/CODEOWNERS", check=False)
    return T.owner_only(files, owners.stdout) if owners.returncode == 0 else files


def queue_runs():
    since = B.since(DAYS * 24 + 24)
    runs = []
    for event in ("merge_group", "workflow_dispatch"):
        runs += B.gh_pages(f"repos/{REPO}/actions/workflows/antt.yml/runs?event={event}&status=success"
                           f"&created=%3E%3D{since}&per_page=100")
    return runs


def bypass_of(rules):
    out = {}
    for rid in {r.get("ruleset_id") for r in rules if r.get("ruleset_id")}:
        try:
            out[rid] = (B.gh(f"repos/{REPO}/rulesets/{rid}") or {}).get("bypass_actors") or []
        except subprocess.CalledProcessError:
            out[rid] = []  # not readable with this token: the rule's presence is still checked
    return out


def main():
    B.git("fetch", "--quiet", "origin", "main")
    rules = B.gh(f"repos/{REPO}/rules/branches/main") or []
    found = audit(commits(), tested_by_queue(queue_runs()), owner_files,
                  lambda sha: T.approved(T.statuses_of(sha)), rules, bypass_of(rules))
    if found is None:
        B.log("merge-audit: main has no merge queue yet, and no commit came through one; nothing to hold main to")
        return 0
    open_now = W.issues(TITLE)
    if not found:
        B.log("merge-audit: every commit on main since the queue's first landing passed the queue")
        for issue in open_now:
            W.post(f"issues/{issue['number']}/comments", body="The audit is clean again.")
            W.post(f"issues/{issue['number']}", "PATCH", state="closed")
        return 0
    body = ("The hourly audit of `main` (.github/scripts/merge_audit.py) found:\n\n"
            + "\n".join(f"- {f}" for f in found)
            + "\n\nOnly code that passed the required checks, in the exact combination that lands, may reach "
              "main, for everyone. Put the rule back, or list the commit in EXCUSED in merge_audit.py with "
              "the reason. This issue closes itself when the audit is clean.")
    for f in found:
        B.log(f"::error::{f}")
    if not open_now:
        W.post("issues", title=TITLE, body=body)
    elif open_now[0].get("body") != body:
        W.post(f"issues/{open_now[0]['number']}", "PATCH", body=body)
    return 1


if __name__ == "__main__":
    if not REPO:
        sys.exit("GH_REPO is not set")
    sys.exit(main())
