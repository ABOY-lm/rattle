#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# trace_test.sh TRACER PROGRAM LIST..
set -euo pipefail

tracer=$1 program=$2 copy=$TEST_TMPDIR/copy trace=$TEST_TMPDIR/trace

# expect PATTERN..: each has to match a line of the standard input.
expect() {
  local text pattern
  text=$(cat)
  for pattern; do
    grep -qE -- "$pattern" <<< "$text" || { printf '%s\n' "$text" "No line matches $pattern" >&2; exit 1; }
  done
}

# Writing over a copy keeps it executable, even where chmod does nothing.
cp /usr/bin/true "$copy"
"$tracer" instrument "$program" "$copy" "$trace" "${@:3}"
"$program" > "$TEST_TMPDIR/expected"
"$copy" | cmp - "$TEST_TMPDIR/expected"

"$tracer" report "$trace" 100 | expect \
  ' 2 threads' ' 1  main$' ' 3  round$' ' 3  spread$' ' 3  half$' ' 3  triple$' ' 20000  next$' \
  ' 2007  descend$' ' 2007 +2007  descents$' ' 5000 +5000  deepest$' \
  ' 3 +3  laps$' ' 3 +12  fourth$' ' 20000 +200010000  results$' \
  ' [0-9]{2,}\.[0-9]+ +[0-9]+  [a-z]: second leg$' \
  '^ +[0-9.]+ +[0-9]{3,}\.[0-9]+  second leg$' '^ +[0-9.]+ +[0-9]{3,}\.[0-9]+  lasting$'
"$tracer" json "$trace" 0 | expect '"tid":1,"name":"round \[a \\u0022label\\u0022\]"' '"tid":0,"name":"second leg"' \
  '"tid":2,"name":"help \[baton\]".*"cat":"first leg"'

# The other builds may inline the allocator.
[[ $program != *baseline* ]] || "$tracer" report "$trace" 100 | expect ' 1 +1024 +1024 +[0-9]+  allocating$'

# A crash loses nothing.
"$copy" abort > "$TEST_TMPDIR/output" && exit 1
"$tracer" report "$trace" 100 | expect ' 1  dying$'

# The calls of a run have the bytes that it wrote, and its end.
"$tracer" record "$program" "$copy" "$TEST_TMPDIR/calls"
"$copy" | cmp - "$TEST_TMPDIR/expected"
"$tracer" calls "$TEST_TMPDIR/calls" > "$TEST_TMPDIR/lines"
expect ' exit_group\(0\) += \?$' ' \+\+\+ exited with 0 \+\+\+$' < "$TEST_TMPDIR/lines"
printf '%b' "$(sed -nE 's/^.* write\(1, "([^"]*)".*$/\1/p' "$TEST_TMPDIR/lines" | tr -d '\n')" |
  cmp - "$TEST_TMPDIR/expected"
"$tracer" calls "$trace" && exit 1
"$tracer" record "$trace" "$copy" "$TEST_TMPDIR/calls" && exit 1

"$tracer" report "$program" && exit 1
"$tracer" instrument "$trace" "$copy" "$trace" && exit 1
exit 0
