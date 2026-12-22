#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Checks `rattle build -g`. At each level, the program is built with and without line tables, and:
#  * every loaded segment, and so every byte that the program sees, is the same in both: the whole
#    pages it maps, as the x86 model reads them;
#  * the new sections, .debug_abbrev, .debug_info and .debug_line, are in no loaded segment;
#  * both programs run, and end the same;
#  * where nothing is inlined, each function's address maps to the line and the column of its name, and
#    `main`'s does at every level. The thunk of a generic function maps to that function.
# `lines.py` reads the tables, so no binutils are needed. If `addr2line` is there, it has to agree.
# Steps and options that can't give line tables refuse `-g`. It runs the programs, so it needs a sandbox.
set -euo pipefail

rattle=$(realpath -s "$RATTLE")
core=$(realpath -s "$(dirname "$0")/../../library/core/core")
here=$(realpath -s "$(dirname "$0")")
mkdir -p "$1"
cd "$1"
cp "$here/app.rt" app.rt

# at NAME: the line and the column of the first `fn NAME`, as `app.rt:LINE:COLUMN`.
at() {
    awk -v word="fn $1" '{ column = index($0, word) } column { print "app.rt:" NR ":" column + 3; exit }' app.rt
}

# maps PROGRAM SYMBOL FUNCTION: the address of SYMBOL is on the line of FUNCTION's name.
maps() {
    local found
    found=$(python3 -B "$here/lines.py" line "$1" "$2")
    [[ $found == "$(at "$3")" ]] || { echo "$1: $2 is at $found, not at $(at "$3")"; exit 1; }
    if command -v addr2line > /dev/null; then
        local address
        address=$(python3 -B "$here/lines.py" symbols "$1" | awk -v name="$2" '$2 == name { print $1; exit }')
        found=$(addr2line --exe "$1" "$address")
        [[ $found == */"$(at "$3" | cut -d: -f1,2)" ]] || { echo "$1: addr2line puts $2 at $found"; exit 1; }
    fi
}

# same PLAIN WITH: both run and end the same, and load the same bytes.
same() {
    local plain with
    "./$1" && plain=0 || plain=$?
    "./$2" && with=0 || with=$?
    [[ $plain == 0 && $with == 0 ]] || { echo "$1 ends with $plain, $2 with $with"; exit 1; }
    python3 -B "$here/lines.py" loaded "$1" > "$1.loaded"
    python3 -B "$here/lines.py" loaded "$2" > "$2.loaded"
    [[ -s $1.loaded ]] || { echo "$1 loads nothing"; exit 1; }
    cmp -s "$1.loaded" "$2.loaded" || { echo "$2 loads other bytes than $1:"; diff "$1.loaded" "$2.loaded"; exit 1; }
    # No segment shows a byte from the section headers on, and the bytes before them are the same.
    local prefix
    prefix=$(python3 -B "$here/lines.py" prefix "$1")
    [[ $(python3 -B "$here/lines.py" prefix "$2") == "$prefix" ]] ||
        { echo "$2 has its section headers elsewhere"; exit 1; }
    cmp -n "$prefix" "$1" "$2" || { echo "$2 differs from $1 before the section headers"; exit 1; }
    python3 -B "$here/lines.py" unloaded "$2" > /dev/null
    if python3 -B "$here/lines.py" unloaded "$1" 2> /dev/null; then
        echo "$1 has line tables without -g"
        exit 1
    fi
}

for level in "" --baseline -O3 "--fuel 0"; do
    name=app${level// /}
    read -ra options <<< "$level"
    "$rattle" build --unproved "${options[@]}" --crate-name app --output "$name" "core=$core.rti" app=app.rt,core
    "$rattle" build --unproved -g "${options[@]}" --crate-name app --output "$name.g" "core=$core.rti" \
        app=app.rt,core
    same "$name" "$name.g"
    maps "$name.g" app::main main
done

for program in app--baseline.g app--fuel0.g; do
    maps "$program" app::square square
    maps "$program" app::impl-Counter::bump bump
    maps "$program" app::inner::first first
    maps "$program" app::inner::first.thunk first
done

# refuses MESSAGE STEP OPTION...: the step fails with that message.
refuses() {
    if "$rattle" "${@:2}" 2> errors; then
        echo "rattle ${*:2} doesn't fail"
        exit 1
    fi
    grep -q -- "$1" errors || { echo "rattle $2 fails with another message:"; cat errors; exit 1; }
}
"$rattle" object --baseline --crate-name app --interface "$core.rti" --codegen-interface "$core.rtc" \
    --output app.rto app.rt
refuses "only \`build\` takes \`-g\`" link --unproved -g --crate-name app --output linked "$core.rto" app.rto
refuses "doesn't go with" build --unproved -g --incremental --crate-name app --output kept "core=$core.rti" \
    app=app.rt,core
for target in arm64-macos aarch64-linux; do
    refuses "the ARM64 backend writes no line tables" build --unproved -g --target "$target" --crate-name app \
        --output "app.$target" "core=$core.rti" app=app.rt,core
    [[ ! -e app.$target ]] || { echo "rattle wrote app.$target after refusing it"; exit 1; }
done
