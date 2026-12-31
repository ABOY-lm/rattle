#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Runs the tests of the Windows part of std on a Windows machine, in the bash that comes with git.
#
#   run.sh BUILD WORK [--plant]
#
# BUILD holds rattle.exe, rattle_host.dll and std/, as rattle/bootstrap/windows.sh writes them. WORK is a new folder.
# The programs are in rattle/tests/unproved/std_windows: std_windows.sh compiles them on Linux and runs none of them.
# rattle.exe builds each one here, and it runs in an empty folder of its own. A program exits with the number of its
# first check that failed, 0 if none, and names the check in a text file or on its output. A program that waits for ever
# is ended after two minutes and counts as failed. --plant turns one check of descriptors around, so the run must fail.
set -euo pipefail
[[ $# == 2 || ($# == 3 && $3 == --plant) ]] || { echo "usage: run.sh BUILD WORK [--plant]" >&2; exit 2; }
sources=$(cd "$(dirname "$0")/../../unproved/std_windows" && pwd)
build=$(cd "$1" && pwd)
[[ ! -e $2 ]] || { echo "run.sh: $2 is there already" >&2; exit 2; }
mkdir -p "$2/std"
work=$(cd "$2" && pwd)

libraries=core,os,access,heap,global,alloc,std
built=()
for crate in core os access heap global alloc std; do
    cp "$build/std/$crate.interface" "$work/std/$crate.rti"
    cp "$build/std/$crate.codegen-interface" "$work/std/$crate.rtc"
    cp "$build/std/$crate.object" "$work/std/$crate.rto"
    built+=("$crate=../std/$crate.rti")
done

programs=(files/calls files/public files/positional files/offsets files/stream_vectored files/metadata files/sockets
    files/status files/control files/socketcalls files/descriptors
    windows/net/calls windows/net/inherit windows/net/join windows/net/options windows/net/tcp windows/os_names)
[[ $# == 2 ]] || programs=(files/descriptors)

failed=()
for program in "${programs[@]}"; do
    folder=$work/${program//\//-}
    mkdir -p "$folder/empty"
    if [[ -f $sources/$program.rt ]]; then
        cp "$sources/$program.rt" "$folder/app.rt"
    else
        cat "$sources/$program.rtpart" "$sources/files/common.rtpart" > "$folder/app.rt"
    fi
    if [[ $# == 3 ]]; then
        sed -i 's/r.check(1, "and has the same inode", /&!/' "$folder/app.rt"
        grep -q '"and has the same inode", !' "$folder/app.rt" || { echo "run.sh: the check to turn around is gone" >&2; exit 2; }
    fi
    if ! (cd "$folder" && "$build/rattle.exe" build --unproved --baseline --target x86_64-windows --library-crates "$libraries" \
        --crate-name app --output app.exe "${built[@]}" "app=app.rt,$libraries") > "$folder/build.log" 2>&1; then
        echo "FAIL $program does not build"
        tail -n 20 "$folder/build.log"
        failed+=("$program")
        continue
    fi
    status=0
    (cd "$folder/empty" && timeout 120 ../app.exe) > "$folder/output.log" 2>&1 || status=$?
    if [[ $status == 0 ]]; then
        echo "ok   $program"
    else
        echo "FAIL $program: exit code $status"
        cat "$folder/output.log"
        for report in calls public positional offsets stream metadata sockets status control socketcalls descriptors; do
            [[ ! -f $folder/empty/$report.txt ]] || cat "$folder/empty/$report.txt"
        done
        failed+=("$program")
    fi
done
echo "$((${#programs[@]} - ${#failed[@]})) of ${#programs[@]} programs passed"
[[ ${#failed[@]} == 0 ]]
