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

# A signal ends a call that waits.
"$tracer" record "$(type -P sleep)" "$copy" "$TEST_TMPDIR/calls"
status=0
timeout -k 9 1 "$copy" 60 || status=$?
[[ $status == 124 ]]
# An error that comes after the path was read leaves it in the record.
"$tracer" record "$(type -P cat)" "$copy" "$TEST_TMPDIR/calls"
"$copy" "$TEST_TMPDIR/missing" 2> "$TEST_TMPDIR/output" && exit 1
"$tracer" calls "$TEST_TMPDIR/calls" | expect ' openat\(.*\\x6d\\x69\\x73\\x73\\x69\\x6e\\x67.* = -2$'
# A program keeps the stack that it gives its handlers, also when it starts another one. A bad
# address of such a stack is an error, and a read at an offset shows the offset.
if python=$(type -P python3); then
  "$tracer" record "$python" "$copy" "$TEST_TMPDIR/calls"
  (ulimit -c 0; "$copy" -X faulthandler -c "import faulthandler, os
os.pread(os.open('$program', 0), 4, 77)
faulthandler._stack_overflow()") 2> "$TEST_TMPDIR/output" && exit 1
  expect '^Fatal Python error: Segmentation fault' < "$TEST_TMPDIR/output"
  [[ $(timeout -k 9 60 "$copy" -X faulthandler -c "import ctypes, os
print(os.waitpid(os.posix_spawn('/bin/true', ['true'], {}), 0)[1])
libc = ctypes.CDLL(None, use_errno=True)
for new, old in [(8, None), (None, 8)]:
    print(libc.sigaltstack(*map(ctypes.c_void_p, (new, old))), ctypes.get_errno())") == $'0\n-1 14\n-1 14' ]]
  "$copy" -c "import os
os.pread(os.open('$program', 0), 4, 77)"
  "$tracer" calls "$TEST_TMPDIR/calls" | expect ' pread64\(.*, 4, 77\) = 4$'
fi
"$tracer" record "$trace" "$copy" "$TEST_TMPDIR/calls" && exit 1

"$tracer" report "$program" && exit 1
"$tracer" instrument "$trace" "$copy" "$trace" && exit 1
exit 0
