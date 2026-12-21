import tempfile
import unittest
from pathlib import Path

import workflow_limits

ROOT = Path(__file__).resolve().parents[2]

GOOD = """\
name: x
on:
  push:
concurrency:
  group: x
jobs:
  build:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - run: echo hi
  reuse:
    uses: ./.github/workflows/other.yml
"""


CODEQL = """\
name: CodeQL
on:
  push:
    branches: [main]
  schedule:
    - cron: "41 3 * * 0"
concurrency:
  group: codeql
jobs:
  analyze:
    runs-on: ubuntu-latest
    timeout-minutes: 120
"""


def codeql_root(tmp, text):
    wf = Path(tmp) / ".github" / "workflows"
    wf.mkdir(parents=True)
    if text is not None:
        (wf / "codeql.yml").write_text(text)
    return Path(tmp)


class WorkflowLimits(unittest.TestCase):
    def test_codeql_on_main_and_a_schedule_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(workflow_limits.codeql_problems(codeql_root(tmp, CODEQL)), [])

    def test_a_missing_codeql_workflow_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(
                workflow_limits.codeql_problems(codeql_root(tmp, None)),
                ["codeql.yml: missing; code scanning must be a workflow in the repo"],
            )

    def test_codeql_on_pull_requests_is_refused(self):
        text = CODEQL.replace("  schedule:", "  pull_request:\n  schedule:")
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(
                workflow_limits.codeql_problems(codeql_root(tmp, text)),
                ["codeql.yml: runs on pull_request; scan main and a schedule only"],
            )

    def test_the_repository_follows_the_rule(self):
        self.assertEqual(workflow_limits.check(ROOT), [])

    def test_a_job_with_a_limit_and_a_group_passes(self):
        self.assertEqual(workflow_limits.problems("x.yml", GOOD), [])

    def test_a_job_without_a_timeout_is_refused(self):
        text = GOOD.replace("    timeout-minutes: 10\n", "")
        self.assertEqual(
            workflow_limits.problems("x.yml", text),
            ["x.yml: job `build` has no timeout-minutes"],
        )

    def test_a_timeout_on_a_step_does_not_count_for_the_job(self):
        text = GOOD.replace(
            "    timeout-minutes: 10\n    steps:\n      - run: echo hi\n",
            "    steps:\n      - run: echo hi\n        timeout-minutes: 10\n",
        )
        self.assertIn("x.yml: job `build` has no timeout-minutes",
                      workflow_limits.problems("x.yml", text))

    def test_a_workflow_without_concurrency_is_refused(self):
        text = GOOD.replace("concurrency:\n  group: x\n", "")
        self.assertEqual(
            workflow_limits.problems("x.yml", text),
            ["x.yml: no concurrency group, at the top or on every job"],
        )

    def test_concurrency_on_every_job_is_enough(self):
        text = GOOD.replace("concurrency:\n  group: x\n", "").replace(
            "    timeout-minutes: 10\n",
            "    timeout-minutes: 10\n    concurrency:\n      group: b\n",
        ).replace(
            "    uses: ./.github/workflows/other.yml\n",
            "    uses: ./.github/workflows/other.yml\n    concurrency:\n      group: r\n",
        )
        self.assertEqual(workflow_limits.problems("x.yml", text), [])

    def test_concurrency_on_only_some_jobs_is_refused(self):
        text = GOOD.replace("concurrency:\n  group: x\n", "").replace(
            "    timeout-minutes: 10\n",
            "    timeout-minutes: 10\n    concurrency:\n      group: b\n",
        )
        self.assertIn("x.yml: no concurrency group, at the top or on every job",
                      workflow_limits.problems("x.yml", text))


if __name__ == "__main__":
    unittest.main()
