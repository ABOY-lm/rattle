import re
import unittest

import job_times

ANTT = """\
name: antt
jobs:
  stack:
    name: stack library tests (part ${{ matrix.part }})
    runs-on: ubuntu-latest
    timeout-minutes: 30
  repo:
    name: repo checks
    runs-on: ubuntu-latest
    timeout-minutes: 10
"""


def job(name, took, conclusion="success"):
    return {"name": name, "conclusion": conclusion, "started_at": "2026-12-21T10:00:00Z",
            "completed_at": f"2026-12-21T10:{took:02d}:00Z"}


class JobTimes(unittest.TestCase):
    def test_a_matrix_name_matches_each_part(self):
        rules = job_times.limits(ANTT)
        self.assertTrue(rules[0][0].match("stack library tests (part 3)"))
        self.assertFalse(rules[0][0].match("repo checks"))

    def test_a_job_within_half_its_limit_passes(self):
        jobs = [job("stack library tests (part 1)", 14), job("repo checks", 5)]
        self.assertEqual(job_times.too_slow(job_times.limits(ANTT), jobs), [])

    def test_a_job_over_half_its_limit_is_reported(self):
        jobs = [job("stack library tests (part 1)", 10), job("stack library tests (part 4)", 16)]
        self.assertEqual(job_times.too_slow(job_times.limits(ANTT), jobs),
                         ["`stack library tests (part ${{ matrix.part }})` took 16.0 min of its 30; give it at least 33"])

    def test_bookkeeping_after_the_last_step_is_not_counted(self):
        late = job("repo checks", 9)
        late["steps"] = [{"started_at": "2026-12-21T10:00:00Z", "completed_at": "2026-12-21T10:01:00Z"}]
        self.assertEqual(job_times.too_slow(job_times.limits(ANTT), [late]), [])

    def test_a_failed_or_cut_run_does_not_count(self):
        jobs = [job("repo checks", 9, "failure"), job("repo checks", 9, "cancelled")]
        self.assertEqual(job_times.too_slow(job_times.limits(ANTT), jobs), [])

    def test_the_gating_workflows_exist(self):
        for name in job_times.WORKFLOWS:
            self.assertTrue(job_times.limits((job_times.ROOT / ".github" / "workflows" / name).read_text()), name)
