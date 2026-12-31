#!/usr/bin/env python3
"""Each proof step of crypto-proofs.yml is left out when a run with the commit's own compiler has checked the commit."""
import os
import re
import unittest
from pathlib import Path

WORKFLOW = os.path.join(os.path.dirname(__file__), "..", "workflows", "crypto-proofs.yml")


class CoveredRun(unittest.TestCase):
    def test_every_later_check_skips(self):
        with open(WORKFLOW, encoding="utf-8") as f:
            steps = re.split(r"\n      - ", f.read())
        start = next(i for i, s in enumerate(steps) if s.startswith("name: Check the proofs"))
        checks = [s for s in steps[start + 1:] if s.startswith("name: Check ")]
        self.assertTrue(checks)
        self.assertEqual([s.split("\n")[0] for s in checks if "steps.proofs.outputs.covered == ''" not in s], [])


class EveryProof(unittest.TestCase):
    def test_each_proof_of_the_stack_is_checked_here(self):
        # A folder of stack/ with its own MODULE.bazel is in no other build, so a proof that this file doesn't name is checked nowhere.
        stack = Path(__file__).resolve().parents[2] / "stack"
        folders = sorted(it.parent.name for it in stack.glob("*/MODULE.bazel"))
        self.assertIn("crypto", folders)
        text = Path(WORKFLOW).read_text(encoding="utf-8")
        steps = [s for s in re.split(r"\n      (?:- |#)", text) if s.startswith("name: Check ")]
        for name in folders:
            with self.subTest(name):
                self.assertIn(f'      - "stack/{name}/**"\n', text)
                self.assertTrue([s for s in steps if re.search(rf"working-directory: stack/{name}\n|python3 -B stack/{name}/", s)])


if __name__ == "__main__":
    unittest.main()
