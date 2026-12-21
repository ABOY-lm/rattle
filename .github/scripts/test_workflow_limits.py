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


GATED = """\
name: antt
on:
  pull_request:
concurrency:
  group: x
jobs:
  build:
    runs-on: ubuntu-latest
    timeout-minutes: 60
  ci-ok:
    needs: [build]
    runs-on: ubuntu-latest
    timeout-minutes: 5
"""


class Bounds(unittest.TestCase):
    def test_a_gated_workflow_within_the_hour_passes(self):
        self.assertEqual(workflow_limits.problems("antt.yml", GATED), [])

    def test_a_limit_over_an_hour_needs_the_allow_list(self):
        text = GOOD.replace("timeout-minutes: 10", "timeout-minutes: 90")
        self.assertEqual(workflow_limits.problems("x.yml", text),
                         ["x.yml: job `build` runs 90 min; over an hour needs a LONG_JOBS row"])

    def test_a_listed_job_over_its_listed_limit_is_refused(self):
        text = GOOD.replace("  build:", "  landing:").replace("timeout-minutes: 10", "timeout-minutes: 400")
        self.assertEqual(workflow_limits.problems("landing.yml", text),
                         ["landing.yml: job `landing` runs 400 min; LONG_JOBS allows 350"])

    def test_a_long_job_beside_the_gate_is_refused(self):
        text = GATED.replace("timeout-minutes: 60", "timeout-minutes: 350")
        self.assertEqual(workflow_limits.problems("antt.yml", text),
                         ["antt.yml: job `build` runs 350 min beside ci-ok; give it a workflow of its own"])
        listed = GATED.replace("  build:", "  landing:").replace("[build]", "[landing]").replace("timeout-minutes: 60", "timeout-minutes: 300")
        self.assertEqual(workflow_limits.problems("landing.yml", listed),
                         ["landing.yml: job `landing` runs 300 min beside ci-ok; give it a workflow of its own"])

    def test_a_required_job_on_macos_is_refused(self):
        text = GATED.replace("  build:\n    runs-on: ubuntu-latest", "  build:\n    runs-on: macos-latest")
        self.assertEqual(workflow_limits.problems("antt.yml", text),
                         ["antt.yml: ci-ok needs `build`, which runs on macos-latest; required jobs run on ubuntu"])

    def test_a_long_advisory_lane_on_every_pull_request_is_refused(self):
        text = GOOD.replace("  push:", "  pull_request:").replace("timeout-minutes: 10", "timeout-minutes: 150")
        self.assertEqual(workflow_limits.problems("platforms.yml", text),
                         ["platforms.yml: job `build` runs 150 min on every pull request; ask for a label in its if:"])
        labelled = text.replace("    runs-on:", "    if: contains(github.event.pull_request.labels.*.name, 'platforms')\n    runs-on:")
        self.assertEqual(workflow_limits.problems("platforms.yml", labelled), [])
        gate = "  gate:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n    steps:\n      - run: python3 -B .github/scripts/platform_lanes.py\n"
        gated = text.replace("  build:\n", "  build:\n    if: needs.gate.outputs.build == 'true'\n").replace("jobs:\n", "jobs:\n" + gate)
        self.assertEqual(workflow_limits.problems("platforms.yml", gated), [])
        no_decider = gated.replace("platform_lanes.py", "true")
        self.assertEqual(len(workflow_limits.problems("platforms.yml", no_decider)), 1)

    def test_workflow_run_without_a_conclusion_filter_is_refused(self):
        text = GOOD.replace("  push:\n", "  workflow_run:\n    workflows: [antt]\n    types: [completed]\n")
        self.assertEqual(workflow_limits.problems("x.yml", text),
                         ["x.yml: starts on workflow_run without filtering on github.event.workflow_run.conclusion"])
        filtered = text.replace("    runs-on:", "    if: github.event.workflow_run.conclusion == 'success'\n    runs-on:", 1)
        self.assertEqual(workflow_limits.problems("x.yml", filtered), [])
        requested = text.replace("types: [completed]", "types: [requested]")
        self.assertEqual(workflow_limits.problems("x.yml", requested), [])

    def test_an_unsharded_step_in_a_sharded_job_is_refused(self):
        text = GOOD.replace("      - run: echo hi\n", (
            "      - name: Whole suite\n        run: test.sh\n"
            "      - name: My part\n        run: controls.py --shard ${{ strategy.job-index }}\n"))
        self.assertEqual(workflow_limits.problems("x.yml", text), [
            "x.yml: sharded job `build` repeats step `Whole suite` in every part; "
            "give it `if: matrix.part == 1` or a shard"])
        once = text.replace("      - name: Whole suite\n", "      - name: Whole suite\n        if: matrix.part == 1\n")
        self.assertEqual(workflow_limits.problems("x.yml", once), [])
