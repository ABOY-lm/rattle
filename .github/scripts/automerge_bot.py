#!/usr/bin/env python3
"""The auto-merge bot: approve first-time CI runs, merge what the gate passes,
and keep REDTEST-CHECKLIST.yaml fresh after a merge.

Run by .github/workflows/automerge.yml from a checkout of main, with
GITHUB_TOKEN in GH_TOKEN. It reads PRs as data (git objects and API JSON) and
never runs a file from one. The decisions are automerge_gate.py's; this file
only gathers the inputs and acts on the verdicts.

Usage: automerge_bot.py approve-ci | boxes | merge | reconcile
Environment: GH_REPO (owner/name), AUTOMERGE (`on` to act), DRY_RUN (`true`
to only report), GITHUB_STEP_SUMMARY (optional).
"""
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import automerge_gate as G
import pr_box
from trusted_base import core_maintainers

ROOT = G.ROOT
REPO = os.environ.get("GH_REPO", "")
MARK = "<!-- automerge -->"
CI_MARK = "<!-- automerge-ci:"
BOX_RUN_MINUTES = 60  # a run the box stops ends in minutes, unless its last job waits for a runner
BOX_MARK = "<!-- automerge-box -->"
BOX_STEP = "Its author ran tools/check.py (the line in the description)"  # its name in every workflow
MERGED_MARK = "<!-- automerge-merged -->"
QUEUED = re.compile(r"<!-- automerge-queued: ([0-9a-f]{40}) (\d+) -->")
# What gh prints when GitHub itself is in trouble for a moment, not when it refuses.
PASSING_TROUBLE = re.compile(r"HTTP 5\d\d|HTTP 429|timeout|timed out|connection re|unexpected EOF|TLS handshake", re.I)
WAITS = (5, 20, 60)
CLEARED = "Update: the earlier reasons have cleared. Nothing blocks this PR on the bot's side now."


def log(msg):
    print(msg, flush=True)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as fh:
            fh.write(msg + "\n")


def run_gh(cmd, data=None, retry=True, run=subprocess.run, sleep=time.sleep):
    """gh's output. A question GitHub answers with a 5xx, or does not answer,
    is asked again three times, a minute at the longest, and then fails as before.

    One 503 on a read used to end the whole run, and with it every merge of
    that run (MISTAKES: bot-dies-on-one-5xx). A write is never sent twice:
    GitHub may have done it before the answer was lost.
    """
    for wait in (*WAITS, None):
        try:
            return run(cmd, check=True, capture_output=True, text=True,
                       input=json.dumps(data) if data is not None else None).stdout
        except subprocess.CalledProcessError as e:
            if wait is None or not retry or not PASSING_TROUBLE.search(e.stderr or ""):
                raise
            log(f"gh: {(e.stderr or '').strip()[:120]}; asking again in {wait} s")
            sleep(wait)


def gh(*args, data=None, retry=None):
    """`gh api` returning parsed JSON (or None for an empty answer)."""
    cmd = ["gh", "api", "-H", "Accept: application/vnd.github+json", *args]
    out = run_gh(cmd, data, retry=("-X" not in args) if retry is None else retry)
    return json.loads(out) if out.strip() else None


def gh_pages(path):
    pages = json.loads(run_gh(["gh", "api", "--paginate", "--slurp", path]))
    items = []
    for p in pages:
        items.extend(p if isinstance(p, list) else p.get("workflow_runs", p.get("check_runs", [])))
    return items


def git(*args, check=True):
    return subprocess.run(["git", *args], cwd=ROOT, check=check, capture_output=True, text=True)


def acting():
    return os.environ.get("AUTOMERGE") == "on" and os.environ.get("DRY_RUN") != "true"


def now():
    return dt.datetime.now(dt.timezone.utc)


def since(hours):
    return (now() - dt.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(s):
    return dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)


# ---------- inputs ----------

def base_context():
    policy = G.load_policy((ROOT / ".github/automerge.yaml").read_text())
    codeowners = (ROOT / ".github/CODEOWNERS").read_text()
    tree_lower, hosts = G.tree_context("origin/main")
    return {"policy": policy, "owners": G.owner_rules(codeowners), "codeowners": codeowners,
            "core": core_maintainers((ROOT / "MAINTAINERS").read_text()), "tree_lower": tree_lower, "known_hosts": hosts, "switch": os.environ.get("AUTOMERGE", "")}


def open_prs():
    return gh_pages(f"repos/{REPO}/pulls?state=open&per_page=100")


def fetch_head(number):
    git("fetch", "--quiet", "--no-tags", "origin", f"+refs/pull/{number}/head:refs/pr/{number}")
    return f"refs/pr/{number}"


def read_files(number, policy, head_sha=None):
    """The PR's files, or None. With head_sha, None also when the fetched head is
    another commit: the checks and the merge pin are for head_sha, so the files
    judged must be too."""
    try:
        ref = fetch_head(number)
        if head_sha is not None and git("rev-parse", ref).stdout.strip() != head_sha:
            log(f"  #{number}: head moved during the read; judged next run")
            return None
        return G.collect("origin/main", ref, max_files=policy["max_files"])
    except (subprocess.CalledProcessError, ValueError, UnicodeDecodeError) as e:
        log(f"  #{number}: unreadable ({e})")
        return None


def pr_facts(raw):
    """The gate's view of a PR, from the REST objects."""
    number = raw["number"]
    full = gh(f"repos/{REPO}/pulls/{number}")
    reviews = gh_pages(f"repos/{REPO}/pulls/{number}/reviews?per_page=100")
    latest = {}
    for r in reviews:
        if r.get("user") and r["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            latest[r["user"]["id"]] = r["state"]
    commits = gh_pages(f"repos/{REPO}/pulls/{number}/commits?per_page=100")
    head = full["head"]
    user = full["user"]
    created = parse_time(full["created_at"])
    pushed = [parse_time(c["commit"]["committer"]["date"]) for c in commits[-1:]
              if c.get("commit", {}).get("committer", {}).get("date")]
    age_from = max([created] + [min(p, now()) for p in pushed])
    threads, in_queue = open_threads(number)
    return {
        "number": number, "state": full["state"], "draft": full.get("draft", False),
        "base_ref": full["base"]["ref"], "mergeable": full.get("mergeable"),
        "labels": [x["name"] for x in full.get("labels", [])],
        "changes_requested": "CHANGES_REQUESTED" in latest.values(),
        "author_id": user["id"], "author_login": user["login"], "author_type": user["type"],
        "commit_author_ids": [(c.get("author") or {}).get("id") for c in commits],
        "commit_author_logins": [(c.get("author") or {}).get("login") for c in commits],
        "commits": full.get("commits", len(commits)),
        "head_sha": head["sha"], "head_ref": head["ref"],
        "same_repo": (head.get("repo") or {}).get("full_name") == REPO,
        "age_minutes": (now() - age_from).total_seconds() / 60,
        "open_threads": threads, "in_queue": in_queue, "node_id": full["node_id"],
    }


THREADS = """query($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) { pullRequest(number: $number) {
    isInMergeQueue
    reviewThreads(first: 100, after: $after) {
      nodes { isResolved } pageInfo { hasNextPage endCursor } } } } }"""


def open_threads(number):
    """How many review conversations on the PR are unresolved, and whether it is in the merge queue."""
    owner, name = REPO.split("/")
    count, after = 0, None
    while True:
        args = ["graphql", "-f", f"query={THREADS}", "-f", f"owner={owner}", "-f", f"name={name}",
                "-F", f"number={number}"]
        if after:
            args += ["-f", f"after={after}"]
        pull = gh(*args)["data"]["repository"]["pullRequest"]
        page = pull["reviewThreads"]
        count += sum(1 for t in page["nodes"] if not t["isResolved"])
        if not page["pageInfo"]["hasNextPage"]:
            return count, bool(pull.get("isInMergeQueue"))
        after = page["pageInfo"]["endCursor"]


def head_checks(sha):
    return G.newest_checks(gh_pages(f"repos/{REPO}/commits/{sha}/check-runs?per_page=100"))


def main_red():
    """True unless the newest run of antt.yml on main with a ci-ok verdict passed."""
    runs = G.main_runs(lambda page: (gh(
        f"repos/{REPO}/actions/workflows/antt.yml/runs?branch=main"
        f"&per_page=100&page={page}") or {}).get("workflow_runs", []), REPO)
    return G.main_red(runs, REPO,
                      lambda run_id: (gh(f"repos/{REPO}/actions/runs/{run_id}/jobs?per_page=100") or {}).get("jobs", []))


def merges_today():
    """(per-author counts, total) of the bot's merges in the last 24 hours."""
    found = gh(f"search/issues?q=repo:{REPO}+is:pr+is:merged+merged:>={since(24)}&per_page=100")
    per, total = {}, 0
    for item in (found or {}).get("items", []):
        # Only the bot's own marker counts: anyone can paste the text, and
        # pasted copies would use up the caps and stall the bot.
        if any(MERGED_MARK in (c.get("body") or "") for c in bot_comments(item["number"])):
            total += 1
            per[item["user"]["id"]] = per.get(item["user"]["id"], 0) + 1
    return per, total


def bot_comments(number):
    return [c for c in gh_pages(f"repos/{REPO}/issues/{number}/comments?per_page=100")
            if (c.get("user") or {}).get("login") == "github-actions[bot]"]


def say(number, body, mark=MARK):
    """One sticky comment per PR per mark, edited only when its text changes.
    A comment GitHub does not take is logged and written on the next run: it never ends this one."""
    if not acting():
        log(f"  #{number}: would comment: {body.splitlines()[0]}")
        return
    try:
        _say(number, f"{mark}\n{body}", mark)
    except subprocess.CalledProcessError as e:
        log(f"  #{number}: the comment was not written: {(e.stderr or '').strip()[:200]}")


def _say(number, body, mark):
    for c in bot_comments(number):
        if (c.get("body") or "").startswith(mark):
            if c["body"] != body:
                gh(f"repos/{REPO}/issues/comments/{c['id']}", "-X", "PATCH", "--input", "-",
                   data={"body": body})
            return
    gh(f"repos/{REPO}/issues/{number}/comments", "-X", "POST", "--input", "-", data={"body": body})


def clear(number):
    """Mark an earlier hold comment as cleared, so it no longer reads as blocking."""
    try:
        _clear(number)
    except subprocess.CalledProcessError as e:
        log(f"  #{number}: the hold comment was not cleared: {(e.stderr or '').strip()[:200]}")


def _clear(number):
    for c in bot_comments(number):
        body = c.get("body") or ""
        if body.startswith(MARK + "\n") and CLEARED not in body:
            if not acting():
                log(f"  #{number}: would mark the hold comment cleared")
                return
            gh(f"repos/{REPO}/issues/comments/{c['id']}", "-X", "PATCH", "--input", "-",
               data={"body": f"{MARK}\n{CLEARED}"})
            return


def hold_text(reasons):
    return ("Thanks! This PR can't merge automatically yet, for this reason:\n\n"
            + G.explain(reasons)
            + "\n\nNothing is wrong with sending it. A maintainer will look at it and land it, "
              "usually within a day, and you keep the credit. You don't need to do anything.")


READY = ("Every check passed and the gate found nothing to hold. This PR touches paths the core team owns, "
         "which the bot never merges. You are a core maintainer, so you can merge it yourself: no second "
         "review is needed.")


# ---------- approve-ci ----------

def approve_ci():
    ctx = base_context()
    waiting = gh_pages(f"repos/{REPO}/actions/runs?status=action_required&per_page=100")
    if not waiting:
        log("approve-ci: no runs wait for approval")
        return 0
    by_head = {p["head"]["sha"]: p for p in open_prs()}
    approved = {}
    for c in gh_pages(f"repos/{REPO}/issues/comments?since={since(24)}&per_page=100"):
        body = c.get("body") or ""
        if (c.get("user") or {}).get("login") == "github-actions[bot]" and CI_MARK in body:
            uid = body.split(CI_MARK, 1)[1].split("-->", 1)[0].strip().split()[0]
            approved[uid] = approved.get(uid, 0) + 1
    total = sum(approved.values())
    done = set()
    for run in waiting:
        raw = by_head.get(run["head_sha"])
        if raw is None:
            log(f"approve-ci: run {run['id']} is for no open PR's current head; left alone")
            continue
        number = raw["number"]
        uid = str(raw["user"]["id"])
        if run["head_sha"] in done:
            reasons = set()
        else:
            facts = {"author_id": raw["user"]["id"], "author_type": raw["user"]["type"]}
            ctx["author_ci_today"] = approved.get(uid, 0)
            ctx["repo_ci_today"] = total
            files = read_files(number, ctx["policy"], run["head_sha"])
            if files is None and git("rev-parse", f"refs/pr/{number}", check=False).stdout.strip() \
                    not in ("", run["head_sha"]):
                continue  # a newer push has its own run; judge that one
            reasons = G.ci_reasons(facts, files, ctx)
        if reasons:
            log(f"approve-ci: #{number} run {run['id']} held: {sorted(reasons)}")
            say(number, "Thanks! CI for a first contribution waits for a maintainer this time, "
                        "for this reason:\n\n" + G.explain(sorted(reasons))
                + "\n\nA maintainer will start it soon. You don't need to do anything.",
                mark="<!-- automerge-ci-hold -->")
            continue
        log(f"approve-ci: #{number} run {run['id']} approved")
        if acting():
            gh(f"repos/{REPO}/actions/runs/{run['id']}/approve", "-X", "POST")
            if run["head_sha"] not in done:
                gh(f"repos/{REPO}/issues/{number}/comments", "-X", "POST", "--input", "-",
                   data={"body": f"{CI_MARK} {uid} {run['head_sha']} -->\nCI started for {run['head_sha'][:7]}."})
                approved[uid] = approved.get(uid, 0) + 1
                total += 1
        done.add(run["head_sha"])
    return 0


# ---------- boxes ----------

def ran_minutes(run):
    return (parse_time(run["updated_at"]) - parse_time(run["run_started_at"])).total_seconds() / 60


def held_by_the_box(run):
    """Whether pr_box.py is what failed this run."""
    if ran_minutes(run) > BOX_RUN_MINUTES:
        return False  # it got past the first job, so spare the API call
    jobs = gh(f"repos/{REPO}/actions/runs/{run['id']}/jobs?per_page=100")["jobs"]
    return any(s["name"] == BOX_STEP and s["conclusion"] == "failure" for j in jobs for s in j.get("steps") or [])


def boxes():
    """Send back each PR whose description lacks the tools/check.py line, tell one
    that changes protected files that it waits for a maintainer, and start
    again the runs that stopped for either once the reason is gone.

    It only comments and re-runs a run that pr_box.py itself stopped, and that
    run judges the description again, so nothing starts that the gate refuses.
    """
    prs = {p["head"]["sha"]: p for p in open_prs() if pr_box.applies(p)}
    why = {}
    for run in gh_pages(f"repos/{REPO}/actions/runs?event=pull_request&status=failure"
                        f"&created=%3E{since(72)}&per_page=100") if prs else []:
        raw = prs.get(run["head_sha"])
        # Editing the description starts trusted-base by itself.
        if raw is None or run["name"] == "trusted-base" or run.get("run_attempt", 1) > 5:
            continue
        number = raw["number"]
        if why.get(number) or not held_by_the_box(run):
            continue  # one held run is enough to say why
        if number not in why:
            now = pr_box.read(REPO, number)
            why[number] = pr_box.problem(now) or pr_box.waits(now)
            if why[number]:
                log(f"boxes: #{number} waits")
                say(number, "Thanks for this PR! CI has not started and the PR can't merge yet.\n\n" + why[number],
                    mark=BOX_MARK)
        if why[number] is None:
            log(f"boxes: #{number} run {run['id']} ({run['name']}) started again")
            if acting():
                gh(f"repos/{REPO}/actions/runs/{run['id']}/rerun-failed-jobs", "-X", "POST")
    log(f"boxes: {len(why)} PR(s) had runs that waited")
    return 0


# ---------- reconcile ----------

def regenerate():
    """REDTEST-CHECKLIST.yaml as main's own generator writes it for origin/main."""
    git("checkout", "--quiet", "--detach", "origin/main")
    subprocess.run([sys.executable, "-B", ".github/scripts/redtest_checklist.py"], cwd=ROOT,
                   check=True, capture_output=True)
    data = (ROOT / G.RECONCILE_FILE).read_bytes()
    git("checkout", "--quiet", "--", G.RECONCILE_FILE)
    return data


def reconcile_pr():
    for p in open_prs():
        if p["head"]["ref"] == G.RECONCILE_BRANCH and (p["head"].get("repo") or {}).get("full_name") == REPO:
            return p
    return None


def reconcile():
    """Keep one bot PR that brings REDTEST-CHECKLIST.yaml up to date with main."""
    git("fetch", "--quiet", "origin", "main")
    fresh = regenerate()
    current = git("show", f"origin/main:{G.RECONCILE_FILE}").stdout.encode()
    pr = reconcile_pr()
    if fresh == current:
        if pr and acting():
            gh(f"repos/{REPO}/pulls/{pr['number']}", "-X", "PATCH", "--input", "-",
               data={"state": "closed"})
        log("reconcile: the checklist on main is fresh")
        return 0
    if pr:
        branch_file = git("show", f"origin/{G.RECONCILE_BRANCH}:{G.RECONCILE_FILE}", check=False)
        base_ok = git("merge-base", "--is-ancestor", "origin/main", f"origin/{G.RECONCILE_BRANCH}",
                      check=False).returncode == 0
        if branch_file.returncode == 0 and branch_file.stdout.encode() == fresh and base_ok:
            log(f"reconcile: #{pr['number']} is current")
            return 0
    log("reconcile: the checklist on main is stale; refreshing the bot PR")
    if not acting():
        return 0
    git("checkout", "--quiet", "-B", G.RECONCILE_BRANCH, "origin/main")
    (ROOT / G.RECONCILE_FILE).write_bytes(fresh)
    git("add", G.RECONCILE_FILE)
    git("-c", "user.name=github-actions[bot]",
        "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
        "commit", "--quiet", "-m", "REDTEST-CHECKLIST.yaml: regenerate after an auto-merge\n\n"
        "No-lesson: generated by the auto-merge bot from main's own generator.")
    # The bot's own branch, rebuilt from main each time (as upstream-sync does).
    git("push", "--quiet", "--force", "origin", f"HEAD:refs/heads/{G.RECONCILE_BRANCH}")
    git("checkout", "--quiet", "--detach", "origin/main")
    if pr is None:
        made = gh(f"repos/{REPO}/pulls", "-X", "POST", "--input", "-", data={
            "title": "REDTEST-CHECKLIST.yaml: regenerate after an auto-merge",
            "head": G.RECONCILE_BRANCH, "base": "main",
            "body": "The auto-merge bot regenerated the checklist with main's own generator. "
                    "It merges itself once its checks pass.\n\n## Soundness\n\nOne generated file, "
                    "byte for byte what `.github/scripts/redtest_checklist.py` writes for main."})
        number = made["number"]
    else:
        number = pr["number"]
    # Runs started by GITHUB_TOKEN events do not start on their own.
    subprocess.run(["gh", "workflow", "run", "antt.yml", "--ref", G.RECONCILE_BRANCH], check=True)
    subprocess.run(["gh", "workflow", "run", "trusted-base.yml", "--ref", G.RECONCILE_BRANCH,
                    "-f", f"pr={number}"], check=True)
    return 0


def try_reconcile():
    """reconcile(), but a refusal never stops merging: it returns 1, and the run ends red."""
    try:
        return reconcile()
    except subprocess.CalledProcessError as e:
        log(f"::error::reconcile refused, merging goes on: {(e.stderr or '').strip()[:300]}. If GitHub does not "
            "let Actions open a pull request, the owner turns that on under Settings, Actions, General.")
        git("checkout", "--quiet", "--detach", "origin/main", check=False)
        return 1


# ---------- merge ----------

def dispatch_main_gates(paths):
    """A merge by GITHUB_TOKEN starts no push runs; start main's gates by hand."""
    wanted = ["antt.yml"]
    if any(p.startswith("antt/") for p in paths):
        wanted.append("platforms.yml")
    if any(p.startswith("stack/") for p in paths):
        wanted.append("stack-cloud.yml")
    for wf in wanted:
        subprocess.run(["gh", "workflow", "run", wf, "--ref", "main"], check=True)


def ensure_main_run():
    """Start antt.yml on main when red main has no run for its tip, once per tip.

    A tip whose only runs were cancelled gets another; the bot's ten-minute
    schedule keeps that to one per tick.
    """
    tip = gh(f"repos/{REPO}/commits/main")["sha"]
    runs = (gh(f"repos/{REPO}/actions/workflows/antt.yml/runs?branch=main&head_sha={tip}")
            or {}).get("workflow_runs", [])
    if G.needs_main_run(runs):
        subprocess.run(["gh", "workflow", "run", "antt.yml", "--ref", "main"], check=True)


# main's own whole-tree checks that are quick enough to run before each merge.
MERGE_CHECKS = ("md_links.py", "windows_paths.py", "support_matrix.py --check", "naming.py --check")


def merge_breaks(head, base="origin/main", cwd=ROOT, checks=MERGE_CHECKS):
    """What main's own checks say against the tree this merge would make, or None.

    A PR's checks ran against main as it was then; main has moved since, and
    two changes that each pass alone can fail together. The tree is written to
    a temporary folder as data. .github/ there is main's, never the PR's, and
    the checks run without the bot's token.
    """
    with tempfile.TemporaryDirectory(prefix="merge-result-") as tmp:
        tree = Path(tmp) / "tree"
        tree.mkdir()
        env = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}
        env.update(GIT_DIR=git_dir(cwd), GIT_WORK_TREE=str(tree), GIT_INDEX_FILE=str(Path(tmp) / "index"))
        subprocess.run(["git", "read-tree", "--reset", "-u", G.merge_result(base, head, cwd)],
                       cwd=tree, env=env, check=True, capture_output=True)
        shutil.rmtree(tree / ".github", ignore_errors=True)
        subprocess.run(["git", "checkout", "--quiet", base, "--", ".github"], cwd=tree, env=env,
                       check=True, capture_output=True)
        for check in checks:
            script, *args = check.split()
            done = subprocess.run([sys.executable, "-B", f".github/scripts/{script}", *args],
                                  cwd=tree, env=env, capture_output=True, text=True)
            if done.returncode != 0:
                return f"{script}: {(done.stdout + done.stderr).strip()[-600:]}"
    return None


def git_dir(cwd):
    return subprocess.run(["git", "rev-parse", "--absolute-git-dir"], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout.strip()


def checklist_stale():
    git("fetch", "--quiet", "origin", "main")
    fresh = regenerate()
    return fresh != git("show", f"origin/main:{G.RECONCILE_FILE}").stdout.encode(), fresh


def queue_on():
    """True when a rule on main sends every merge through GitHub's merge queue."""
    return any(r.get("type") == "merge_queue" for r in gh(f"repos/{REPO}/rules/branches/main") or [])


def queue_tries(number, sha):
    """How often the bot has queued this PR at this head, from its own comment."""
    for c in bot_comments(number):
        m = QUEUED.search(c.get("body") or "")
        if m and m.group(1) == sha:
            return int(m.group(2))
    return 0


ENQUEUE = """mutation($pr: ID!, $head: GitObjectID!) {
  enqueuePullRequest(input: {pullRequestId: $pr, expectedHeadOid: $head}) { mergeQueueEntry { position } } }"""


def enqueue(facts):
    """Add the PR to the merge queue at the judged head; "" or what GitHub said against it.

    The mutation only adds what can be added now, and never arms an auto-merge
    that would fire on a later, unjudged push.
    """
    try:
        gh("graphql", "-f", f"query={ENQUEUE}", "-f", f"pr={facts['node_id']}",
           "-f", f"head={facts['head_sha']}", retry=False)
        return ""
    except subprocess.CalledProcessError as e:
        return (e.stderr or e.stdout or "refused").strip()


def merge():
    git("fetch", "--quiet", "origin", "main")
    ctx = base_context()
    policy = ctx["policy"]
    # The queue tests every change merged with main as it is now, so a red
    # run of main no longer has to hold everything: what is still broken
    # fails in the queue, and what is not goes on (main_watch.py raises the alarm).
    queued = queue_on()
    ctx["main_red"] = False if queued else main_red()
    if ctx["main_red"]:
        ensure_main_run()
    per_author, total = merges_today()
    stale, fresh = checklist_stale()
    ctx["regenerated"] = fresh
    merged = 0
    rows = []
    for raw in sorted(open_prs(), key=lambda p: p["number"]):
        number = raw["number"]
        try:
            facts = pr_facts(raw)
        except subprocess.CalledProcessError as e:
            rows.append((number, "hold", ["unreadable"]))
            log(f"merge: #{number} unreadable: {e.stderr.strip()[:200]}")
            continue
        reconcile_case = G.is_reconcile(facts)
        if facts["in_queue"]:
            rows.append((number, "queued", []))
            continue
        # A stale REDTEST-CHECKLIST.yaml on main holds nothing: it is one
        # generated file, and the next land-pr or checklist PR refreshes it.
        if merged >= policy["merges_per_run"]:
            rows.append((number, "wait", ["next run"]))
            continue
        if reconcile_case:
            facts["based_on_main"] = git("merge-base", "--is-ancestor", "origin/main",
                                         fetch_head(number), check=False).returncode == 0
        core = G.is_core(facts["author_login"], ctx)
        files = read_files(number, G.limits(policy, core), facts["head_sha"])
        if files is None and git("rev-parse", f"refs/pr/{number}", check=False).stdout.strip() \
                not in ("", facts["head_sha"]):
            facts["moved"] = True
        ctx["author_merges_today"] = per_author.get(facts["author_id"], 0)
        ctx["repo_merges_today"] = total
        verdict, reasons = G.judge(facts, files, head_checks(facts["head_sha"]), ctx)
        tries = queue_tries(number, facts["head_sha"]) if queued and verdict == "auto" else 0
        if tries >= G.QUEUE_TRIES:
            verdict, reasons = "hold", ["queue"]
        rows.append((number, verdict, reasons))
        if verdict == "ready":
            say(number, READY)
            continue
        if verdict != "auto":
            durable = [r for r in reasons if r not in G.TRANSIENT]
            if durable and not reconcile_case:
                say(number, hold_text(durable))
            elif not reconcile_case:
                clear(number)
            continue
        try:
            # With the queue on, the queue runs every check on the merged tree.
            broken = None if reconcile_case or queued else merge_breaks(facts["head_sha"])
        except subprocess.CalledProcessError as e:
            rows[-1] = (number, "hold", ["unreadable"])
            log(f"merge: #{number}: the merged tree could not be made: {e}")
            continue
        if broken:
            log(f"merge: #{number} breaks a check once merged: {broken}")
            rows[-1] = (number, "hold", ["stale-base"])
            say(number, hold_text(["stale-base"]))
            continue
        if not acting():
            log(f"merge: #{number} would merge at {facts['head_sha'][:7]}")
            continue
        if queued:
            refused = enqueue(facts)
        else:
            done = subprocess.run(["gh", "pr", "merge", str(number), "--merge",
                                   "--match-head-commit", facts["head_sha"]],
                                  capture_output=True, text=True)
            refused = done.stderr.strip() if done.returncode else ""
        if refused:
            log(f"merge: #{number} refused by GitHub: {refused[:300]}")
            rows[-1] = (number, "hold", ["refused"])
            continue
        clear(number)
        merged += 1
        total += 1
        per_author[facts["author_id"]] = per_author.get(facts["author_id"], 0) + 1
        if queued:
            # The merge itself comes later, from the queue; main_watch.py starts
            # main's gates then, and the next run sees a stale checklist.
            rows[-1] = (number, "queued", [])
            say(number, f"<!-- automerge-queued: {facts['head_sha']} {tries + 1} -->\n"
                        f"Added to the merge queue at {facts['head_sha'][:7]}: every check passed and the "
                        "auto-merge gate found nothing to hold. The queue tests it once more, merged with "
                        f"main as it is now, and then merges it. Thank you, @{facts['author_login']}! "
                        "The commits are yours, as you wrote them.", mark=MERGED_MARK)
            continue
        if not reconcile_case:
            gh(f"repos/{REPO}/issues/{number}/comments", "-X", "POST", "--input", "-", data={
                "body": f"{MERGED_MARK}\nMerged automatically at {facts['head_sha'][:7]}: every check "
                        "passed and the auto-merge gate found nothing to hold. Thank you, "
                        f"@{facts['author_login']}! The commits are yours, as you wrote them."})
        stale, fresh = checklist_stale()
        ctx["regenerated"] = fresh
        if stale:
            try_reconcile()
        else:
            dispatch_main_gates([f["path"] for f in files or []])
    log("| PR | verdict | reasons |\n|---|---|---|")
    for number, verdict, reasons in rows:
        log(f"| #{number} | {verdict} | {', '.join(reasons)} |")
    # Still stale here means the last merge's reconcile was refused or never ran.
    return try_reconcile() if stale else 0


if __name__ == "__main__":
    if not REPO:
        sys.exit("GH_REPO is not set")
    table = {"approve-ci": approve_ci, "boxes": boxes, "merge": merge, "reconcile": reconcile}
    if len(sys.argv) != 2 or sys.argv[1] not in table:
        sys.exit(__doc__)
    sys.exit(table[sys.argv[1]]())
