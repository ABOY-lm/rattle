#!/usr/bin/env bash
# One run of the stats job against a clone of openrattleorg/stats: asks
# GitHub, writes stats.json and card.svg, and commits and pushes them when
# they changed. The workflow in openrattleorg/stats (stats.yml) and a
# maintainer's desktop (desktop.py) both run this, so the file is written the
# same way wherever it is written from.
#
# Two writers may run at once. Each starts from the newest file; the one that
# pushes second is refused by GitHub, writes nothing, and that is fine: the
# file the other one pushed is as new.
#
# Usage: publish.sh DATA   (DATA: a clone of openrattleorg/stats that can push;
#                           GITHUB_TOKEN, if set, is used to read GitHub)
set -euo pipefail

data=${1:?usage: publish.sh DATA}
here=$(cd "$(dirname "$0")" && pwd)

# Until every fork has been looked at once, the fork table is not whole. A
# late timer would leave it so for days, so a run then does up to four rounds:
# 4 rounds x 39 calls x 4 runs an hour is 624 of the token's 1000 calls.
for _ in 1 2 3 4; do
  node "$here/src/main.mjs" "$data/stats.json"
  if grep -q '^  "complete": true' "$data/stats.json"; then break; fi
done
cd "$data"
for file in stats.json card.svg; do
  if [ -f "$file" ]; then git add "$file"; fi
done
if git diff --cached --quiet; then
  echo "stats: nothing new to commit"
  exit 0
fi
# The workflow's commits are the Actions bot's; a desktop names itself (desktop.py).
git -c user.name="${STATS_NAME:-github-actions[bot]}" \
  -c user.email="${STATS_EMAIL:-41898282+github-actions[bot]@users.noreply.github.com}" \
  commit -q -m "stats: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
if git push -q; then exit 0; fi
# Refused: harmless only if another writer's file is there now. Anything else
# (a token without the right, no network) is a failure and must look like one.
before=$(git rev-parse HEAD~1)
git fetch -q origin
if [ "$(git rev-parse FETCH_HEAD)" = "$before" ]; then
  echo "stats: the push was refused and nobody else pushed" >&2
  exit 1
fi
echo "stats: another run pushed first; its file stands"
