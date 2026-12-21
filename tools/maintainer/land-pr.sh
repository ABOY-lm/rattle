#!/usr/bin/env bash
# Land a pull request the way AGENTS.md says, keeping the author's credit:
#   1. bring main into the PR branch with a merge (never a rebase), and keep
#      both sides of any FORK-CHANGES.yaml list conflict;
#   2. refuse unless the PR head is the commit the maintainer reviewed
#      (--reviewed SHA), so nothing pushed after the review can land and no
#      unread script of the PR runs in the steps below;
#   3. regenerate REDTEST-CHECKLIST.yaml so main never holds a stale one;
#   4. run the offline repo checks;
#   5. push to the PR branch (the author's fork when maintainers may edit it),
#      wait until ci-ok passes on that exact commit, and merge it with a merge
#      commit. A red or missing ci-ok never merges, whoever runs this;
#   6. publish the web page to Cloudflare Pages when the PR changed it.
# Any other conflict stops the script for a person to resolve.
#
# Usage: tools/maintainer/land-pr.sh PR_NUMBER --reviewed SHA [--no-merge]
#   SHA is the PR head commit whose diff you read (gh pr view N --json headRefOid).
#   When CI takes long, use --no-merge, and run this again once ci-ok is green:
#   a reviewed head that is green and still merges cleanly lands without a new push.
set -euo pipefail
usage="usage: land-pr.sh PR_NUMBER --reviewed SHA [--no-merge]"
pr=${1:?$usage}; shift
reviewed='' nomerge=''
while [ $# -gt 0 ]; do
  case "$1" in
    --reviewed) reviewed=${2:?$usage}; shift 2 ;;
    --no-merge) nomerge=1; shift ;;
    *) echo "$usage" >&2; exit 2 ;;
  esac
done
[ -n "$reviewed" ] || { echo "land-pr: read the PR's diff first, then pass --reviewed SHA" >&2; exit 2; }
repo=openrattleorg/rattle
top=$(git rev-parse --show-toplevel); cd "$top"
[ -z "$(git status --porcelain --untracked-files=no)" ] || { echo "land-pr: the checkout has changes; commit or stash them" >&2; exit 1; }

info=$(gh pr view "$pr" -R "$repo" --json headRefName,headRepositoryOwner,headRepository,state \
  --jq '"\(.state) \(.headRepositoryOwner.login) \(.headRepository.name) \(.headRefName)"')
read -r state owner name ref <<<"$info"
[ "$state" = OPEN ] || { echo "land-pr: #$pr is $state" >&2; exit 1; }

# One landing at a time per checkout: a land-N branch that is not this PR's
# is another landing still running (its tests can take many minutes), and
# switching branches under it would carry its merge into this one.
others=$(git for-each-ref --format='%(refname:short)' 'refs/heads/land-*' | grep -vxF -e "land-$pr" -e "$ref" || true)
[ -z "$others" ] || { echo "land-pr: another landing is in progress here ($others); wait for it, or delete that branch if it was abandoned" >&2; exit 1; }

git fetch -q origin main
git fetch -q https://github.com/anthropics/rattle.git main:refs/upstream/main
git switch -q main && git merge -q --ff-only origin/main
# main's own copy, kept aside: the PR's copy must not judge the PR.
ci_ok=$(mktemp); trap 'rm -f "$ci_ok"' EXIT
cp tools/maintainer/ci_ok.py "$ci_ok"
main_before=$(git rev-parse HEAD)
git branch -D "land-$pr" >/dev/null 2>&1 || true
git fetch -q "https://github.com/$owner/$name.git" "$ref:land-$pr"
git switch -q "land-$pr"
before=$(git rev-parse HEAD)

# The maintainer reviewed one exact head commit; a later push must be read
# again. Check it before anything below runs the PR's own scripts.
case "$(git rev-parse "$before")" in
  "$(git rev-parse --verify -q "$reviewed^{commit}" 2>/dev/null || echo none)") ;;
  *) echo "land-pr: #$pr head is $before, not the reviewed $reviewed; read the new commits" >&2
     git switch -q main; exit 1 ;;
esac

clean=1
if ! git merge -q --no-edit origin/main; then
  clean=''
  # Two files resolve themselves: FORK-CHANGES.yaml keeps both sides' rows,
  # and REDTEST-CHECKLIST.yaml is regenerated just below, so either side does.
  # Anything else is resolved by hand.
  conflicted=$(git diff --name-only --diff-filter=U)
  others=$(printf '%s\n' "$conflicted" | grep -vxF -e FORK-CHANGES.yaml -e REDTEST-CHECKLIST.yaml || true)
  if [ -n "$others" ]; then
    echo "land-pr: resolve these by hand, then commit and rerun:" >&2; echo "$others" >&2; exit 1
  fi
  if printf '%s\n' "$conflicted" | grep -qxF FORK-CHANGES.yaml; then
    python3 -B - <<'PY'
import re
p = "FORK-CHANGES.yaml"
s = open(p, encoding="utf-8").read()
def keep_both(m):
    ours = m.group(1)
    return ours + "".join(l for l in m.group(2).splitlines(True) if l not in ours)
s = re.sub(r"<<<<<<< [^\n]*\n(.*?)=======\n(.*?)>>>>>>> [^\n]*\n", keep_both, s, flags=re.S)
open(p, "w", encoding="utf-8").write(s)
PY
    git add FORK-CHANGES.yaml
  fi
  if printf '%s\n' "$conflicted" | grep -qxF REDTEST-CHECKLIST.yaml; then
    git checkout -q --theirs REDTEST-CHECKLIST.yaml
    python3 -B .github/scripts/redtest_checklist.py >/dev/null
    git add REDTEST-CHECKLIST.yaml
  fi
  git commit -q --no-edit
fi

# Two generated parts: the feature totals and the checklist that hashes the tree.
python3 -B .github/scripts/functionality_checklist.py --fix >/dev/null
python3 -B .github/scripts/redtest_checklist.py >/dev/null
if ! git diff --quiet FUNCTIONALITY-CHECKLIST.yaml REDTEST-CHECKLIST.yaml; then
  git commit -q -m "Regenerate the checklists for #$pr" -m "No-lesson: routine reconcile when landing a PR" FUNCTIONALITY-CHECKLIST.yaml REDTEST-CHECKLIST.yaml
fi

python3 -B .github/scripts/windows_paths.py >/dev/null
python3 -B .github/scripts/fork_changes.py refs/upstream/main
python3 -B .github/scripts/md_links.py >/dev/null
python3 -B .github/scripts/skill_models.py
python3 -B .github/scripts/mistakes.py >/dev/null
python3 -B .github/scripts/redtest_checklist.py --check >/dev/null
[ ! -f antt/tools/american/american.py ] || python3 -B antt/tools/american/american.py --check >/dev/null

head=$(git rev-parse HEAD)
if [ "$head" != "$before" ]; then
  if [ -n "$clean" ] && [ -z "$nomerge" ] && python3 -B "$ci_ok" "$before"; then
    head=$before  # CI passed on what was reviewed, and the checks above passed on it merged with main
  else
    git push -q --no-verify "https://github.com/$owner/$name.git" "HEAD:$ref"
  fi
fi
git switch -q main
[ -n "$nomerge" ] && { echo "land-pr: #$pr is ready"; exit 0; }
# --admin passes every required check, so this wait is what keeps a red commit off main.
if ! python3 -B "$ci_ok" "$head" --wait; then
  git branch -D "land-$pr" >/dev/null
  echo "land-pr: #$pr is not merged: ci-ok has not passed on $head" >&2; exit 1
fi
gh pr merge "$pr" -R "$repo" --merge --admin --delete-branch --match-head-commit "$head"
# GitHub can take a moment to show the merge; wait for it before reading main.
merged=$(gh pr view "$pr" -R "$repo" --json mergeCommit --jq .mergeCommit.oid)
for _ in $(seq 20); do
  git fetch -q origin main
  git merge-base --is-ancestor "$merged" origin/main 2>/dev/null && break
  sleep 3
done
git merge -q --ff-only origin/main
git branch -D "land-$pr" >/dev/null
echo "land-pr: #$pr merged"

# The web page is served from Cloudflare Pages; publish it when the PR changed it.
if git diff --name-only "$main_before" HEAD | grep -qE '^(site/|\.github/scripts/(build_site\.sh|fork_table\.py)|tools/site-stats/numbers\.json)'; then
  tools/maintainer/deploy-site.sh || echo "land-pr: #$pr landed but the site did not publish; run tools/maintainer/deploy-site.sh" >&2
fi
