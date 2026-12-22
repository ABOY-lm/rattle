# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""stack_scope.py: a pull request runs the stack controls its change can break, and no fewer."""
import re
import subprocess
import sys
import unittest
from pathlib import Path

import stack_scope as S

ROOT = Path(__file__).resolve().parents[2]
TEST_SH = '''CRATES=(
  "log:rattle_log:"
  "http:rattle_http:rattle_log"
  "ws:rattle_ws:rattle_http"
  "server:rattle_server:rattle_ws,rattle_log"
  "tls:rattle_tls:"
  "docs:rattle_docs:"
)
'''
GRAPH = S.crates(TEST_SH)
PER = {"log": 10, "http": 20, "ws": 10, "server": 40, "tls": 20}
EACH = 20  # controls a part takes in these tests


class Graph(unittest.TestCase):
    def test_crates_maps_folders_to_dependency_folders(self):
        self.assertEqual(GRAPH, {"log": set(), "http": {"log"}, "ws": {"http"},
                                 "server": {"ws", "log"}, "tls": set(), "docs": set()})

    def test_the_real_test_sh_holds_every_crate_with_controls(self):
        graph = S.crates((ROOT / "stack/test.sh").read_text(encoding="utf-8"))
        self.assertGreater(len(graph), 20)
        for folder, deps in graph.items():
            self.assertLessEqual(deps, set(graph), folder)
        self.assertLessEqual(set(S.counts(S.load_controls(ROOT / "stack/controls.py"))), set(graph))


class Scope(unittest.TestCase):
    def test_a_crate_change_reaches_every_crate_built_on_it(self):
        self.assertEqual(S.scope(["stack/log/src/lib.rs"], GRAPH), {"log", "http", "ws", "server"})
        self.assertEqual(S.scope(["stack/http/src/lib.rs"], GRAPH), {"http", "ws", "server"})

    def test_a_leaf_change_stays_in_its_crate(self):
        self.assertEqual(S.scope(["stack/server/src/a.rs", "stack/tls/tests/t.rs"], GRAPH), {"server", "tls"})

    def test_files_outside_stack_reach_nothing(self):
        self.assertEqual(S.scope(["antt/src/lib.rs", "README.md"], GRAPH), set())

    def test_shared_files_and_the_runner_run_everything(self):
        for f in ("stack/test.sh", "stack/controls.py", "stack/README.md", "stack/assets/x.css",
                  ".github/workflows/antt.yml", ".github/scripts/stack_scope.py"):
            self.assertIsNone(S.scope(["stack/log/src/lib.rs", f], GRAPH), f)

    def test_a_folder_that_is_no_crate_reaches_nothing(self):
        self.assertEqual(S.scope(["stack/cargo-rattle/cargo-rattle"], GRAPH), set())
        self.assertEqual(S.scope(["stack/cargo-rattle/README.md", "stack/tls/a.rs"], GRAPH), {"tls"})
        self.assertIsNone(S.scope(["stack/cargo-rattle"], GRAPH), "a file of that name is shared")

    def test_no_crate_or_control_is_called_not_a_crate(self):
        graph = S.crates((ROOT / "stack/test.sh").read_text(encoding="utf-8"))
        self.assertFalse(S.NOT_CRATES & set(graph))
        for control in S.load_controls(ROOT / "stack/controls.py"):
            self.assertNotIn(control[1].split("/")[0], S.NOT_CRATES, control[:2])

    def test_every_real_control_is_in_scope_when_its_planted_file_changes(self):
        # A control may plant its bug in a crate its tests' crate depends on;
        # the dependents rule must still pick it.
        graph = S.crates((ROOT / "stack/test.sh").read_text(encoding="utf-8"))
        for control in S.load_controls(ROOT / "stack/controls.py"):
            self.assertIn(control[0], S.scope(["stack/" + control[1]], graph), control[:2])


class Plan(unittest.TestCase):
    def test_everything_runs_all_parts_with_no_crate_filter(self):
        self.assertEqual(S.plan([], GRAPH, PER, everything=True, per_part=EACH), ([], True, [1, 2, 3, 4, 5]))
        self.assertEqual(S.plan(["stack/test.sh"], GRAPH, PER, per_part=EACH), ([], True, [1, 2, 3, 4, 5]))

    def test_parts_follow_the_number_of_controls(self):
        # log reaches 80 controls: 4 parts of 20.
        self.assertEqual(S.plan(["stack/log/a.rs"], GRAPH, PER, per_part=EACH),
                         (["http", "log", "server", "ws"], True, [1, 2, 3, 4]))
        # server alone is 40: 2 parts; 41 would need 3.
        self.assertEqual(S.plan(["stack/server/a.rs"], GRAPH, PER, per_part=EACH), (["server"], True, [1, 2]))
        self.assertEqual(S.plan(["stack/server/a.rs"], GRAPH, {**PER, "server": 41}, per_part=EACH)[2], [1, 2, 3])
        # a few controls still get one part.
        self.assertEqual(S.plan(["stack/ws/a.rs"], GRAPH, {**PER, "ws": 1, "server": 0}, per_part=EACH),
                         (["ws"], True, [1]))

    def test_no_control_in_scope_runs_the_tests_on_one_part(self):
        self.assertEqual(S.plan(["stack/docs/a.md"], GRAPH, PER, per_part=EACH), ([], False, [1]))
        self.assertEqual(S.plan(["antt/x.rs"], GRAPH, PER, per_part=EACH), ([], False, [1]))


class Workflow(unittest.TestCase):
    def test_every_folder_of_python_tests_in_stack_has_a_step(self):
        folders = {p.parent.parent.name for p in (ROOT / "stack").glob("*/tests/test_*.py")}
        self.assertEqual(folders, S.NOT_CRATES)

    def test_main_prints_the_three_outputs(self):
        out = subprocess.run([sys.executable, "-B", str(ROOT / ".github/scripts/stack_scope.py"), "--all"],
                             input="", capture_output=True, text=True, check=True).stdout
        total = len(S.load_controls(ROOT / "stack/controls.py"))
        self.assertEqual(out, f"stack_crates=\nstack_controls=true\nstack_parts={S.parts(total)}\n".replace(" ", ""))

    def test_antt_yml_feeds_the_stack_job_from_the_scope(self):
        text = (ROOT / ".github/workflows/antt.yml").read_text(encoding="utf-8")
        job = text[text.index("\n  stack:\n"):text.index("\n  repo:\n")]
        self.assertIn("part: ${{ fromJSON(needs.changes.outputs.stack_parts) }}", job)
        self.assertRegex(job, r"if: strategy\.job-index == 0\n\s+run: \|\n\s+rustc --version\n\s+stack/test\.sh")
        self.assertIn("if: needs.changes.outputs.stack_controls == 'true'", job)
        self.assertRegex(job, r'controls\.py --shard "[^"]+" \$CRATES')
        for folder in sorted(S.NOT_CRATES):
            # Without this step nothing in CI runs them (MISTAKES.yaml tests-that-no-job-runs).
            self.assertRegex(job, r"if: strategy\.job-index == 0\n\s+working-directory: stack/" + re.escape(folder)
                             + r"\n\s+run: python3 -B -m unittest discover -s tests\n")
        changes = text[text.index("\n  changes:\n"):text.index("\n  landing:\n")]
        self.assertEqual(len(re.findall(r"stack_scope\.py", changes)), 3, "outputs comment, everything(), the diff")


if __name__ == "__main__":
    unittest.main()
