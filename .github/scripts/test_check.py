"""Tests for tools/check.py: it runs what the required CI jobs run."""
import importlib.util
import re
import unittest
from pathlib import Path
from unittest import mock

import pr_box
from test_ci_queue import jobs, workflow_texts

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("check", ROOT / "tools/check.py")
C = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(C)

# On a pull request this one only warns.
WARNS = {"redtest_checklist.py"}


def words(steps):
    return "\n".join(" ".join(str(w) for w in s.cmd) for s in steps)


def scripts(text):
    return set(re.findall(r"scripts/(\w+\.py)", text))


class SameAsCi(unittest.TestCase):
    def setUp(self):
        self.jobs = jobs(workflow_texts()["antt.yml"])

    def test_every_repo_check_of_ci_runs_here(self):
        here = C.steps_for([".github/workflows/antt.yml"], "BASE", "UP")
        self.assertLessEqual(scripts(self.jobs["repo"]) - WARNS, scripts(words(here)))
        self.assertIn("actionlint", words(here))
        self.assertIn("unittest discover -s .github/scripts", words(here))

    def test_every_command_of_the_build_job_runs_here(self):
        here = words(C.antt_steps([]))
        for cmd in ("cargo build --release -p antt -p antt-core", "check lib", "first_proof.py"):
            self.assertIn(cmd, self.jobs["build"])
            self.assertIn(cmd, here)

    def test_every_stack_test_of_ci_runs_here(self):
        here = words(C.stack_steps(["stack/test.sh"]))
        for path in re.findall(r"stack/[\w./-]+", self.jobs["stack"].split("steps:")[1] + self.jobs["stack-tools"]):
            if not path.endswith("/"):
                self.assertIn(path, here)


class Scope(unittest.TestCase):
    def names(self, *files, **kw):
        return [s.name for s in C.steps_for(list(files), "BASE", "UP", **kw)]

    def test_a_docs_change_runs_only_the_repo_checks(self):
        self.assertEqual(self.names("docs/a.md"), [s.name for s in C.repo_steps("BASE", "UP")])

    def test_antt_and_stack_changes_add_their_own(self):
        self.assertIn("release build", self.names("antt/lib/x.antt"))
        self.assertIn("cargo test -p antt-text", self.names("antt/crates/antt-text/src/lib.rs"))
        self.assertNotIn("release build", self.names("stack/ui/src/lib.rs"))
        self.assertIn("stack crate tests", self.names("stack/ui/src/lib.rs"))

    def test_quick_leaves_the_builds_out(self):
        self.assertNotIn("release build", self.names("antt/lib/x.antt", quick=True))

    def test_the_long_test_programs_are_named_and_not_run(self):
        step = [s for s in C.antt_steps(["antt/crates/antt-elab/src/lib.rs"]) if "antt-elab" in s.name][0]
        self.assertIn("devloop.sh antt-elab", step.missing)


class Report(unittest.TestCase):
    def test_a_failure_does_not_hide_the_next_one(self):
        steps = [C.Step("a", ["a"]), C.Step("b", ["b"]), C.Step("c", ["c"], missing="no c"), C.Step("d", ["d"])]
        codes = {"a": 1, "b": 0, "d": 1}
        said = []
        got = C.report(steps, lambda s: (codes[s.name], "out", 0), said.append)
        self.assertEqual(got, (["a", "d"], ["c"]))
        self.assertTrue(any("NOT RUN  c" in line for line in said))

    def run_main(self, codes, *argv):
        said = []
        answers = {"status": "", "merge-base": "b" * 40, "merge-tree": "t" * 40, "diff": "docs/a.md\n",
                   "rev-list": "0", "rev-parse": "0123456789ab"}
        git = lambda *a, check=True: mock.Mock(stdout=answers[a[0]], returncode=0)  # noqa: E731
        with mock.patch.object(C, "git", git), mock.patch.object(C, "fetch", lambda url, ref: ref), \
                mock.patch.object(C, "run", lambda s: (codes, "", 0)), \
                mock.patch("builtins.print", lambda *a, **k: said.append(" ".join(map(str, a)))):
            return C.main(list(argv)), "\n".join(said)

    def test_a_pass_prints_the_line_the_gate_accepts(self):
        code, said = self.run_main(0)
        self.assertEqual(code, 0)
        self.assertEqual(pr_box.named(said), ["0123456789ab"])

    def test_no_line_after_a_failure_or_a_quick_run(self):
        code, said = self.run_main(1)
        self.assertEqual((code, pr_box.named(said)), (1, []))
        self.assertEqual(pr_box.named(self.run_main(0, "--quick")[1]), [])


if __name__ == "__main__":
    unittest.main()
