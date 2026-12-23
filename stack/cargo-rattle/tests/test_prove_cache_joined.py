# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""What the proof cache (test_prove_cache.py) does with the other changes of `prove` that came in beside it:
features in Rattle.json, and a package with both src/lib and src/main. Each pull request tested its own;
these test the two together, with the stand-in compiler of test_prove_cache.py.

Run: python3 -m unittest test_prove_cache_joined -v
"""

import json

from test_build import write
from test_prove_cache import CacheBase


class Features(CacheBase):
    def featured(self):
        pkg = self.program()
        data = json.loads((pkg / "Rattle.json").read_text(encoding="utf-8"))
        data["features"] = {"default": ["fast"], "fast": [], "extra": []}
        (pkg / "Rattle.json").write_text(json.dumps(data), encoding="utf-8")
        return pkg

    def test_another_set_of_features_does_not_find_the_cache_and_the_same_one_does(self):
        pkg = self.featured()
        self.again(pkg)
        status, err = self.again(pkg)
        self.assertEqual(status, 0, err)
        self.assertEqual(self.exec.restored("theorem"), [True, True])
        # Another program is another proof: nothing of the first one's cache goes into its steps.
        status, err = self.again(pkg, "--features", "extra")
        self.assertEqual(status, 0, err)
        self.assertEqual(self.exec.restored("theorem"), [False, False])
        status, err = self.again(pkg, "--features", "extra")
        self.assertEqual(self.exec.restored("theorem"), [True, True])
        # One entry is kept for a step: back to the first set, and it is not found (and never wrongly found).
        status, err = self.again(pkg)
        self.assertEqual(self.exec.restored("theorem"), [False, False])
        status, err = self.again(pkg, "--no-default-features")
        self.assertEqual(self.exec.restored("theorem"), [False, False])


class LibraryAndProgram(CacheBase):
    def both(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {
            "specs/Lib.antt": "-- the spec\n", "proofs/Lib.antt": "-- the proof\n"})})
        write(pkg / "crates/sift/src/main.rt", "fn main() {}\n")
        return pkg

    def test_the_library_and_its_program_each_keep_their_own_and_find_it_again(self):
        pkg = self.both()
        status, err = self.again(pkg)
        self.assertEqual(status, 0, err)
        names = sorted({name.split(".")[0] for _, name, _ in self.exec.seen})
        self.assertEqual(names, ["sift", "sift_main"])
        first = len(self.exec.seen)
        status, err = self.again(pkg)
        self.assertEqual(status, 0, err)
        self.assertEqual(len(self.exec.seen), first)
        self.assertTrue(all(self.exec.restored()), self.exec.restored())
        self.assertIn("Reused what antt kept of %d steps" % first, err)

    def test_what_is_kept_for_the_library_is_not_put_into_the_steps_of_the_program(self):
        pkg = self.both()
        self.again(pkg)
        by_crate = {}
        for entry in self.entries():
            seal = json.loads((entry / "seal.json").read_text(encoding="utf-8"))
            by_crate.setdefault(seal["crate"], []).append(seal["step"])
        self.assertEqual(sorted(by_crate), ["sift", "sift_main"])
        # a seal is for one crate and one step: the program's steps ask for the program's
        for crate, steps in by_crate.items():
            self.assertEqual(len(steps), len(set(steps)), crate)
