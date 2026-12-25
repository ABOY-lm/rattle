#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# The planted bug for gdb.sh: the program's `.debug_frame` is renamed, so gdb cannot unwind from the
# code and a backtrace loses the callers. gdb.sh has to fail.
# If it passes, it does not check what it says it checks. Same inputs as gdb.sh.
set -uo pipefail
here=$(realpath -s "$(dirname "$0")")

if PLANT_NO_FRAME=1 bash "$here/gdb.sh" "$1" > "$1.planted.log" 2>&1; then
    echo "gdb.sh passes without .debug_frame, so it does not need it"
    exit 1
fi
echo "gdb_planted.sh ok: gdb.sh fails without .debug_frame"
