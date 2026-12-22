#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Which stack/ crates a pull request's negative controls cover, and on how many runners.

stack/controls.py holds over 1300 controls, about 50 runner-minutes for all of
them, and every pull request touching stack/ ran all of them on five runners
however small the change (22 Dec 2026). A control plants a bug in one crate and
needs that crate's tests to catch it, so a change can only break the controls
of the crates it changes and of the crates built on them (test.sh's CRATES
lists each crate's dependencies).

So a pull request runs the controls of the changed crates and every crate that
depends on them, on one runner for every PER_PART of them (at least one). A change to anything in stack/ that is not one crate's folder (test.sh,
controls.py, a shared file) runs everything, and so does every run on main.

    git diff --name-only BASE HEAD | stack_scope.py [--all]
prints three lines for $GITHUB_OUTPUT:
    stack_crates=NAMES     space separated; empty means every crate
    stack_controls=true    false when no control is in scope (the tests still run)
    stack_parts=[1,2,...]  the matrix
"""
import importlib.util
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# A part of 300 controls takes about 3 minutes, inside the job's timeout (#748).
PER_PART = 300
# Files outside stack/ that decide how the controls run: changing one runs them all.
RUNS_ALL = {".github/workflows/antt.yml", ".github/scripts/stack_scope.py"}
# Folders of stack/ that are not crates and that no crate reads: a change there can
# break no control. Their own tests are a step of antt.yml's stack job.
NOT_CRATES = {"cargo-rattle"}


def crates(test_sh):
    """{folder: {folders it depends on}} from test.sh's CRATES."""
    block = re.search(r"^CRATES=\(\n(.*?)^\)", test_sh, re.M | re.S)[1]
    rows = re.findall(r'^\s*"([\w-]+):(\w+):([\w,]*)"', block, re.M)
    folder_of = {name: folder for folder, name, _ in rows}
    return {folder: {folder_of[d] for d in deps.split(",") if d} for folder, _, deps in rows}


def counts(controls):
    """{crate folder: number of controls} from controls.py's CONTROLS rows."""
    out = {}
    for control in controls:
        out[control[0]] = out.get(control[0], 0) + 1
    return out


def load_controls(path):
    """controls.py's own CONTROLS list: its rows come in several spellings, so
    reading the module beats matching its text."""
    spec = importlib.util.spec_from_file_location("stack_controls", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.CONTROLS


def scope(files, graph):
    """The folders whose controls a change can break, or None for every crate."""
    changed = set()
    for f in files:
        if f in RUNS_ALL:
            return None
        if not f.startswith("stack/"):
            continue
        parts = f.split("/")
        if len(parts) > 2 and parts[1] in NOT_CRATES:
            continue
        if len(parts) < 3 or parts[1] not in graph:
            return None  # test.sh, controls.py or another shared file
        changed.add(parts[1])
    reach = set(changed)
    grew = True
    while grew:
        grew = False
        for folder, deps in graph.items():
            if folder not in reach and deps & reach:
                reach.add(folder)
                grew = True
    return reach


def parts(controls, per_part=PER_PART):
    """The matrix for this many controls: one part for every PER_PART, at least one."""
    return list(range(1, max(1, math.ceil(controls / per_part)) + 1))


def plan(files, graph, per_crate, everything=False, per_part=PER_PART):
    """(crate names for controls.py, whether controls run, the parts matrix)."""
    reach = None if everything else scope(files, graph)
    if reach is None:
        return [], True, parts(sum(per_crate.values()), per_part)
    wanted = sorted(f for f in reach if per_crate.get(f))
    if not wanted:
        return [], False, [1]
    return wanted, True, parts(sum(per_crate[f] for f in wanted), per_part)


def main(argv):
    graph = crates((ROOT / "stack/test.sh").read_text(encoding="utf-8"))
    per_crate = counts(load_controls(ROOT / "stack/controls.py"))
    names, run, parts = plan(sys.stdin.read().split(), graph, per_crate, "--all" in argv[1:])
    print(f"stack_crates={' '.join(names)}")
    print(f"stack_controls={'true' if run else 'false'}")
    print(f"stack_parts=[{','.join(map(str, parts))}]")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
