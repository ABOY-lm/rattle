# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Each kind of dishonest row must be refused by functionality_checklist.py."""

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
import functionality_checklist as fc  # noqa: E402

HEAD = """schema: functionality-checklist-v1
document: FUNCTIONALITY-CHECKLIST
meta:
  areas: [backend]
  allowed_states:
    - "Yes"
    - "No"
    - "Owner don't need it"
    - "Owner added function"
    - "Owner override"
    - "Others"
  row_count: {n}
  openrattle_state_counts:
    "Yes": {yes}
    "No": {no}
    "Owner don't need it": 0
    "Owner added function": 0
    "Owner override": 0
    "Others": {others}
rows:
"""

GOOD_YES = """  - id: server-serve
    area: backend
    feature: "Serve HTTP"
    rust: "hyper"
    openrattle: "Yes"
    origin: fork
    evidence: [stack/server/src/lib.rs]
    test_file: stack/server/src/tests.rs
    test_name: a_panicking_handler_gets_500
    achieved_at: 2026-12-20
"""

GOOD_NO = """  - id: server-tls
    area: backend
    feature: "HTTPS"
    rust: "rustls"
    openrattle: "No"
    issue: 69
"""


def run(rows: str, yes=1, no=1, others=0, n=None):
    if n is None:
        n = rows.count("  - id:")
    text = HEAD.format(n=n, yes=yes, no=no, others=others) + rows
    meta, parsed = fc.parse(text)
    return fc.problems(meta, parsed, fc.tracked())


class Checklist(unittest.TestCase):
    def test_good_rows_pass(self):
        self.assertEqual(run(GOOD_YES + GOOD_NO), [])

    def test_the_real_file_passes(self):
        meta, rows = fc.parse((fc.ROOT / fc.NAME).read_text())
        self.assertEqual(fc.problems(meta, rows, fc.tracked()), [])

    def test_no_without_issue(self):
        found = run(GOOD_YES + GOOD_NO.replace("    issue: 69\n", ""))
        self.assertTrue(any("needs the issue" in p for p in found), found)

    def test_yes_whose_test_no_ci_job_runs(self):
        row = GOOD_YES.replace("stack/server/src/tests.rs", "rattle/tests/language/mutable_statics/src/main.rt")
        found = run(row.replace("a_panicking_handler_gets_500", "raw_borrows") + GOOD_NO)
        self.assertEqual(found, ["server-serve: no CI job runs rattle/tests/language/mutable_statics/src/main.rt"
                                 " (RUNNERS in this script)"])

    def test_every_runner_is_still_in_its_workflow(self):
        for pattern, workflow, words in fc.RUNNERS:
            with self.subTest(pattern=pattern):
                text = (fc.ROOT / ".github/workflows" / workflow).read_text(encoding="utf-8")
                self.assertTrue(any(words in line for line in text.splitlines()
                                    if not line.lstrip().startswith("#")))

    def test_yes_whose_test_is_not_there(self):
        found = run(GOOD_YES.replace("a_panicking_handler_gets_500", "no_such_test") + GOOD_NO)
        self.assertTrue(any("does not contain" in p for p in found), found)

    def test_yes_whose_test_name_is_only_a_substring_or_helper(self):
        for name in ("panicking", "exchange_in_steps"):
            with self.subTest(name=name):
                found = run(GOOD_YES.replace("a_panicking_handler_gets_500", name) + GOOD_NO)
                self.assertTrue(any("does not contain" in p for p in found), found)

    def test_evidence_matches_declarations_and_complete_markers(self):
        cases = (
            ("test.js", "async function test_result() {}", "test_result", "result"),
            ("test.py", "def test_result(): pass", "test_result", "result"),
            ("test.yml", "    runner: ubuntu-24.04-arm", "ubuntu-24.04-arm", "24.04"),
            ("test.sh", "test $(id -u) -eq 65534", "65534", "5534"),
            ("test.rs", "#[test]\n// comment\n#[ignore]\nfn test_result() {}", "test_result", "result"),
        )
        with TemporaryDirectory() as directory:
            for filename, source, full, partial in cases:
                with self.subTest(filename=filename):
                    path = Path(directory) / filename
                    path.write_text(source, encoding="utf-8")
                    self.assertTrue(fc.contains_test(path, full))
                    self.assertFalse(fc.contains_test(path, partial))

    def test_yes_with_missing_evidence(self):
        found = run(GOOD_YES.replace("stack/server/src/lib.rs", "stack/server/src/gone.rs") + GOOD_NO)
        self.assertTrue(any("not a tracked" in p for p in found), found)

    def test_fork_yes_without_date(self):
        found = run(GOOD_YES.replace("    achieved_at: 2026-12-20\n", "") + GOOD_NO)
        self.assertTrue(any("needs achieved_at" in p for p in found), found)

    def test_fork_yes_with_invalid_date(self):
        for date in ("2026-02-31", "2026-02-29", "20261220"):
            with self.subTest(date=date):
                found = run(GOOD_YES.replace("2026-12-20", date) + GOOD_NO)
                self.assertTrue(any("achieved_at must" in p for p in found), found)

    def test_fork_yes_with_valid_leap_day(self):
        self.assertEqual(run(GOOD_YES.replace("2026-12-20", "2024-02-29") + GOOD_NO), [])

    def test_invented_state(self):
        found = run(GOOD_YES + GOOD_NO.replace('"No"', '"Partly"'), no=0)
        self.assertTrue(any("not an allowed state" in p for p in found), found)

    def test_others_without_reason(self):
        found = run(GOOD_YES + GOOD_NO.replace('"No"', '"Others"'), no=0, others=1)
        self.assertTrue(any("Others needs a reason" in p for p in found), found)

    def test_owner_state_without_ruling(self):
        row = GOOD_NO.replace('"No"', '"Owner don\'t need it"')
        found = run(GOOD_YES + row, no=0)
        self.assertTrue(any("owner's ruling" in p for p in found), found)

    def test_repeated_id(self):
        found = run(GOOD_YES + GOOD_YES, yes=2, no=0)
        self.assertTrue(any("repeated id" in p for p in found), found)

    def test_wrong_totals(self):
        """They warn and never fail: two pull requests that each finish a row leave main's total wrong."""
        text = HEAD.format(n=2, yes=2, no=0, others=0) + GOOD_YES + GOOD_NO
        meta, rows = fc.parse(text)
        self.assertTrue(any("state_counts differ" in p for p in fc.stale_totals(meta, rows)))
        self.assertEqual(run(GOOD_YES + GOOD_NO, yes=2, no=0), [])

    def test_unknown_area(self):
        found = run(GOOD_YES + GOOD_NO.replace("area: backend", "area: kitchen"))
        self.assertTrue(any("not in meta.areas" in p for p in found), found)

    def test_a_renamed_row_keeps_its_old_id(self):
        _, old = fc.parse(HEAD.format(n=2, yes=1, no=1, others=0) + GOOD_YES + GOOD_NO)
        renamed = GOOD_NO.replace("id: server-tls", "id: server-https\n    renamed_from: server-tls")
        _, now = fc.parse(HEAD.format(n=2, yes=1, no=1, others=0) + GOOD_YES + renamed)
        self.assertEqual(fc.missing(old, now, "main"), [])
        self.assertEqual(run(GOOD_YES + renamed), [])

    def test_a_row_renamed_without_its_old_id_is_deleted(self):
        _, old = fc.parse(HEAD.format(n=2, yes=1, no=1, others=0) + GOOD_YES + GOOD_NO)
        _, now = fc.parse(HEAD.format(n=2, yes=1, no=1, others=0) + GOOD_YES
                          + GOOD_NO.replace("id: server-tls", "id: server-https"))
        self.assertEqual(fc.missing(old, now, "main"), ["server-tls: deleted since main; rows are append-only"])

    def test_fix_recounts(self):
        text = HEAD.format(n=9, yes=9, no=9, others=9) + GOOD_YES + GOOD_NO
        meta, rows = fc.parse(text)
        fixed = fc.fix(text, rows, meta["allowed_states"])
        meta, rows = fc.parse(fixed)
        self.assertEqual(fc.stale_totals(meta, rows), [])
        self.assertEqual(fc.problems(meta, rows, fc.tracked()), [])


if __name__ == "__main__":
    unittest.main()
