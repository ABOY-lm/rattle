#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Plants one error at a time in a copy, and passes if antt then refuses the named lemma.

`model` changes the model. Its first change makes each write durable at once, which would make any
program safe. The others each drop an assumption, so none is in the model without a use.
`replace` changes the program that replaces a file.

    planted.py model|replace [ANTT]
"""

import concurrent.futures
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

ANTT = sys.argv[2] if len(sys.argv) > 2 else "antt"
DISK = pathlib.Path(__file__).resolve().parent.parent
LIBRARY = (DISK / "../../../antt/lib").resolve()

WRITE = "with_file disk n (changed (disk.files n) (overwrite (content (disk.files n)) at bytes))"
FLUSH = "act disk (sync_file n) = with_file disk n (settled (content (disk.files n)))"
FOLDER = """act disk (sync_folder n) =
    with_folder disk n (record { synced = names_of (disk.folders n); later = [] })"""
MODEL = [
    ("strong_model", "a_write_may_be_lost", WRITE,
     "with_file disk n (settled (overwrite (content (disk.files n)) at bytes))"),
    ("no_A1_shorter", "settled_survives", "  pub no_shorter :", "  pub other_shorter :"),
    ("no_A1_longer", "settled_survives", "  pub no_longer :", "  pub other_longer :"),
    ("no_A2", "settled_survives", "  pub bytes :\n", "  pub other_bytes :\n"),
    ("no_A3", "renamed", "[ (from_name, none), (to_name, some file) ] ∷ folder.later",
     "[ (from_name, none) ] ∷ [ (to_name, some file) ] ∷ folder.later"),
    ("no_A4", "settled_holds", "Kept synced [] left = left ≡ synced", "Kept synced [] left = left ≡ left"),
    ("no_A5", "after_sync", FLUSH, "act disk (sync_file n) = disk"),
    ("no_A6", "new_after_the_folder", FOLDER, "act disk (sync_folder n) = disk"),
    ("no_A7", "after_create", "cond (eqb disk.next other) (settled []) (disk.files other)",
     "cond (eqb disk.next other) (settled [ 0 ]) (disk.files other)"),
]

TAIL = "[ sync_file file, rename folder partial name, sync_folder folder ]"
START = "create folder partial ∷ writes file 0 pieces"
REPLACE = [
    ("no_fsync", "replace_is_old_or_new", TAIL, "[ rename folder partial name, sync_folder folder ]"),
    ("rename_before_the_fsync", "replace_is_old_or_new", TAIL,
     "[ rename folder partial name, sync_file file, sync_folder folder ]"),
    ("rename_before_the_writes", "replace_is_old_or_new", START + "\n    ++ " + TAIL,
     "create folder partial ∷ rename folder partial name ∷ writes file 0 pieces\n"
     "    ++ [ sync_file file, sync_folder folder ]"),
    ("fsync_of_another_file", "replace_is_old_or_new", TAIL,
     "[ sync_file (suc file), rename folder partial name, sync_folder folder ]"),
    ("no_fsync_of_the_folder", "replace_is_durable", TAIL, "[ sync_file file, rename folder partial name ]"),
]
GROUPS = {"model": ("Disk", MODEL), "replace": ("Replace", REPLACE)}


def lay_out(copy):
    shutil.copytree(DISK / "src", copy / "src")
    shutil.copytree(DISK / "tests/src", copy / "tests/src")
    for project in ["antt-project.json", "tests/antt-project.json"]:
        text = (DISK / project).read_text()
        for up in ["../../../../antt/lib", "../../../antt/lib"]:
            text = text.replace(up, str(LIBRARY))
        (copy / project).write_text(text)


def check(folder):
    run = subprocess.run([ANTT, "check", "-j", "1", str(folder)], capture_output=True, text=True)
    return run.returncode, run.stdout + run.stderr


def unchanged(work):
    copy = work / "unchanged/disk"
    lay_out(copy)
    passed = all(check(copy / library)[0] == 0 for library in ["src", "tests/src"])
    return passed, "accepted" if passed else "refused"


def refused(module, change, work):
    name, lemma, old, new = change
    copy = work / name / "disk"
    lay_out(copy)
    file = copy / f"src/{module}.antt"
    text = file.read_text()
    if text.count(old) != 1:
        return False, f"the rule stands {text.count(old)} times in {module}.antt"
    file.write_text(text.replace(old, new))
    # A change that is no more than bad syntax shows nothing.
    if module == "Disk" and check(file)[0] != 0:
        return False, "the changed model itself is refused"
    said = ""
    for library in ["src", "tests/src"]:
        status, words = check(copy / library)
        said += words
        if status not in (0, 1) or ": Parse:" in words or ": Scope:" in words:
            return False, f"antt ended with {status}, not for the lemma"
    if f"in `{lemma}`" in said:
        return True, f"`{lemma}` is refused"
    return False, f"`{lemma}` is still accepted"


def main():
    module, changes = GROUPS[sys.argv[1]]
    with tempfile.TemporaryDirectory() as folder:
        work = pathlib.Path(folder)
        os.environ.setdefault("ANTT_CACHE_DIR", str(work / "cache"))
        os.environ["ANTT_NO_PROJECT_YAML"] = "1"
        # This one goes first and alone, and fills the cache for the others.
        names, results = ["unchanged"], [unchanged(work)]
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            results += pool.map(lambda change: refused(module, change, work), changes)
        names += [f"{change[0]}_refused" for change in changes]
    for name, (passed, why) in zip(names, results):
        print(f"{'ok  ' if passed else 'FAIL'} {name}: {why}")
    count = sum(passed for passed, _ in results)
    print(f"{count} of {len(results)} ok")
    return 0 if count == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
