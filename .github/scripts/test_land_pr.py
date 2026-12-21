"""tools/maintainer/land-pr.sh checks the reviewed commit before it runs anything from the PR."""
import re
import unittest
from pathlib import Path

LAND = Path(__file__).resolve().parents[2] / "tools/maintainer/land-pr.sh"


class Order(unittest.TestCase):
    def test_reviewed_head_is_checked_before_any_pr_code_runs(self):
        text = LAND.read_text(encoding="utf-8")
        check = text.index('"$reviewed^{commit}"')
        switch = text.index('git switch -q "land-$pr"')
        runs = [m.start() for m in re.finditer(r"^\s*(python3|bash|sh|tools/|\./|\.github/)", text, re.M)
                if m.start() > switch]
        self.assertTrue(runs)
        self.assertLess(check, min(runs))

    def test_generated_conflicts_resolve_themselves(self):
        text = LAND.read_text(encoding="utf-8")
        block = text[text.index("if ! git merge -q --no-edit origin/main; then"):]
        block = block[:block.index("\nfi\n")]
        self.assertNotIn("FORK-CHANGES.md", text)
        self.assertIn("grep -vxF -e FORK-CHANGES.yaml -e REDTEST-CHECKLIST.yaml", block)
        self.assertIn("redtest_checklist.py", block)


if __name__ == "__main__":
    unittest.main()
