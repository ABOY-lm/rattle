#!/usr/bin/env bash
# Builds the web page (site/ at a commit) into OUT, ready for Cloudflare Pages.
# Both the pages workflow and tools/maintainer/deploy-site.sh run this, so the
# page is built the same way wherever it is published from.
#
# deploy-site.sh runs it with the owner's logins, so this script and
# fork_table.py are owner-only, and what it reads from site/ is only data.
#
# Usage: build_site.sh OUT [REF]   (REF defaults to HEAD; needs gh and GH_TOKEN
#                                   or a gh login, for the fork table)
set -euo pipefail

out=${1:?usage: build_site.sh OUT [REF]}
ref=${2:-HEAD}
here=$(cd "$(dirname "$0")" && pwd)
root=$(git rev-parse --show-toplevel)
cd "$root"

# Publish what the commit holds, never the working tree.
# A link could publish, or overwrite, a file outside the page.
links=$(git ls-tree -r "$ref" site | grep -v '^100' || true)
[ -z "$links" ] || { echo "::error::site/ holds something other than plain files: $links"; exit 1; }
rm -rf "$out"
mkdir -p "$out"
git archive "$ref" site | tar -x -C "$out" --strip-components=1

# Each <lastmod>git:PATH</lastmod> becomes the date PATH last changed at REF,
# so the sitemap never carries a date someone typed and forgot.
grep -o 'git:[^<]*' "$out/sitemap.xml" | cut -d: -f2- | sort -u | while read -r file; do
  # The name goes into a sed script below, so it is a plain path.
  case "$file" in ''|*[!A-Za-z0-9._/-]*) echo "::error file=site/sitemap.xml::not a plain path: $file"; exit 1 ;; esac
  day=$(git log -1 --format=%cs "$ref" -- "$file")
  [ -n "$day" ] || { echo "::error file=site/sitemap.xml::$file has no history"; exit 1; }
  sed "s|git:$file<|$day<|g" "$out/sitemap.xml" > "$out/sitemap.xml.new"
  mv "$out/sitemap.xml.new" "$out/sitemap.xml"
done
if grep -q 'git:' "$out/sitemap.xml"; then
  echo "::error file=site/sitemap.xml::unstamped git: dates remain"
  exit 1
fi

# Ranks every fork of upstream and fails if we are not first, so the
# "most actively maintained fork" line is never published untrue.
python3 -I -B "$here/fork_table.py" "$out/index.html"
