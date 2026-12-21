#!/usr/bin/env python3
"""Find a merge into main that landed an owner-only path without the owner.

A core maintainer may merge any PR past code-owner review; what keeps the
owner's paths (.github/, tools/, MAINTAINERS and the rest: trusted_base.py
owner_only) the owner's is the required trusted-base check. A required check
is matched by its name, and on the free plan it cannot be pinned to one
workflow, so a job of the same name in another workflow could stand in for
it. This audit reads what actually merged: each PR merged into main in the
window whose files include an owner-only path must have been merged by one
of that path's CODEOWNERS owners. Anything else is reported, and an issue is
opened so it stays visible after the run.

  merge_audit.py [MINUTES]   audit the PRs merged in the last MINUTES (default 60)

Run by .github/workflows/ci-sweep.yml from a checkout of main, with
GITHUB_TOKEN in GH_TOKEN and GH_REPO set; it reads PRs only as API data.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys

import trusted_base as T

def breaches(prs, files_of, codeowners=None, merger_of=None):
    """[(number, merger, [owner-only files])] for each merged PR an owner did not merge.

    The list of PRs carries no merger, so merger_of(number) reads it from the PR itself."""
    out = []
    for pr in prs:
        if not pr.get("merged_at"):
            continue
        files = files_of(pr["number"])
        alone = T.owner_only(files, codeowners)
        if not alone:
            continue
        merged_by = pr.get("merged_by") or (merger_of(pr["number"]) if merger_of else None)
        merger = ((merged_by or {}).get("login") or "").lower()
        allowed = None
        for f in alone:
            names = {o.lstrip("@").lower() for o in T.owners(f, codeowners)}
            allowed = names if allowed is None else allowed & names
        if merger not in (allowed or set()):
            out.append((pr["number"], merger or "(unknown)", alone))
    return out


def gh(*args):
    return json.loads(subprocess.run(["gh", "api", *args], check=True, capture_output=True, text=True).stdout)


def recent(minutes, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    since = now - dt.timedelta(minutes=minutes)
    page = gh(f"repos/{os.environ['GH_REPO']}/pulls?state=closed&base=main&sort=updated&direction=desc&per_page=100")
    return [p for p in page if p.get("merged_at")
            and dt.datetime.fromisoformat(p["merged_at"].replace("Z", "+00:00")) >= since]


def files_of(number):
    pages = json.loads(subprocess.run(
        ["gh", "api", "--paginate", "--slurp", f"repos/{os.environ['GH_REPO']}/pulls/{number}/files?per_page=100"],
        check=True, capture_output=True, text=True).stdout)
    return [f["filename"] for page in pages for f in page] + \
           [f["previous_filename"] for page in pages for f in page if f.get("previous_filename")]


def report(found):
    repo = os.environ["GH_REPO"]
    for number, merger, alone in found:
        title = f"merge audit: #{number} landed owner-only paths, merged by {merger}"
        print(f"::error::{title}: {', '.join(alone[:10])}")
        same = gh(f"search/issues?q=repo:{repo}+is:issue+in:title+%22merge+audit:+%23{number}+%22")
        if same.get("total_count"):
            continue
        body = (f"#{number} changed paths only the owner lands (trusted_base.py owner_only), "
                f"but {merger} merged it, not their owner:\n\n" + "\n".join(f"- `{f}`" for f in alone[:50]) +
                "\n\nCheck that the trusted-base check on its head came from .github/workflows/trusted-base.yml.")
        subprocess.run(["gh", "issue", "create", "-R", repo, "--title", title, "--body", body], check=False)


def main(argv):
    minutes = int(argv[0]) if argv else 60
    found = breaches(recent(minutes), files_of,
                     merger_of=lambda n: gh(f"repos/{os.environ['GH_REPO']}/pulls/{n}").get("merged_by"))
    if found:
        report(found)
        return 1
    print(f"merge audit: every merge of the last {minutes} minutes that touched an owner-only path was the owner's")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
