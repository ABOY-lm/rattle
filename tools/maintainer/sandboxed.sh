#!/bin/bash
# Run repo code on the owner's machine without the owner's login.
#
# Core maintainers merge workflows, CI scripts, build files and the rest of
# the tree, and the owner's machine runs that code when it checks or lands a
# PR. The owner's gh login can administer the org, so repo code runs here:
#   - with a clean environment: no GH_TOKEN, cloud keys or other secrets;
#   - with no keychain: the gh, git and bot tokens live there;
#   - with no reads of credential files (gh, ssh, git, netrc, cloud, agents);
#   - with no network unless --net is given (a build that fetches crates);
#   - writing only the checkout, the temp folder and build caches, and never
#     a place that runs later outside this box: git hooks and config,
#     tools/hooks/, tools/maintainer/, shell startup files, launch agents.
# macOS only (sandbox-exec). Usage: tools/maintainer/sandboxed.sh [--net] CMD...
set -euo pipefail
net=0
if [ "${1:-}" = "--net" ]; then net=1; shift; fi
[ $# -gt 0 ] || { echo "usage: sandboxed.sh [--net] CMD..." >&2; exit 2; }
top=$(git rev-parse --show-toplevel)
gitdir=$(cd "$top" && cd "$(git rev-parse --git-common-dir)" && pwd -P)
top=$(cd "$top" && pwd -P)
tmp=$(cd "${TMPDIR:-/tmp}" && pwd -P)
home=$(cd "$HOME" && pwd -P)

profile='(version 1)
(allow default)
(deny mach-lookup
  (global-name "com.apple.SecurityServer")
  (global-name "com.apple.securityd.xpc")
  (global-name "com.apple.security.agent")
  (global-name "com.apple.security.authhost"))
(deny file-read*
  (subpath (string-append (param "HOME") "/.ssh"))
  (subpath (string-append (param "HOME") "/.config/gh"))
  (subpath (string-append (param "HOME") "/.aws"))
  (subpath (string-append (param "HOME") "/.wrangler"))
  (subpath (string-append (param "HOME") "/Library/Preferences/.wrangler"))
  (subpath (string-append (param "HOME") "/Library/Keychains"))
  (subpath (string-append (param "HOME") "/.claude"))
  (subpath (string-append (param "HOME") "/.codex"))
  (subpath (string-append (param "HOME") "/ci/secrets"))
  (literal (string-append (param "HOME") "/.git-credentials"))
  (literal (string-append (param "HOME") "/.netrc")))
(deny file-write* (subpath (param "HOME")) (subpath "/Volumes") (subpath "/private/tmp"))
(allow file-write*
  (subpath (param "TOP"))
  (subpath (param "TMP"))
  (subpath (string-append (param "HOME") "/.cargo/registry"))
  (subpath (string-append (param "HOME") "/.cargo/git"))
  (subpath (string-append (param "HOME") "/Library/Caches")))
(deny file-write*
  (subpath (string-append (param "GITDIR") "/hooks"))
  (literal (string-append (param "GITDIR") "/config"))
  (subpath (string-append (param "TOP") "/tools/hooks"))
  (subpath (string-append (param "TOP") "/tools/maintainer")))'
if [ $net = 0 ]; then
  profile="$profile
(deny network-outbound (remote ip))"
fi

exec /usr/bin/sandbox-exec -D HOME="$home" -D TOP="$top" -D TMP="$tmp" -D GITDIR="$gitdir" -p "$profile" \
  /usr/bin/env -i HOME="$HOME" PATH="$PATH" TMPDIR="$tmp" LANG="${LANG:-en_US.UTF-8}" \
  USER="${USER:-}" TERM="${TERM:-dumb}" GIT_CONFIG_NOSYSTEM=1 "$@"
