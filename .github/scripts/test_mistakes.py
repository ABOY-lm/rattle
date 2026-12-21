"""Tests for mistakes.py: each kind of broken MISTAKES.yaml is refused."""
import subprocess
import tempfile
import unittest
from pathlib import Path

import mistakes

GOOD = """schema: mistakes
enforcement:
  slow-thing:
  - gate:tools/guard.sh
  - test:tests/t.py::test_fast
lessons:
  slow-thing:
    cause: it was slow
    prevention: keep it fast
    guards: [tools/guard.sh]
"""


class Repo:
    def __init__(self, text=GOOD):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "tools").mkdir()
        (self.root / "tools/guard.sh").write_text("#!/bin/sh\n")
        (self.root / "tests").mkdir()
        (self.root / "tests/t.py").write_text("def test_fast(): pass\n")
        (self.root / "MISTAKES.yaml").write_text(text)
        g = ["git", "-C", str(self.root)]
        subprocess.run(g + ["init", "-q"], check=True)
        subprocess.run(g + ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                            "--allow-empty", "-m", "base"], check=True)

    def commit(self, msg):
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@t",
                        "commit", "-q", "--allow-empty", "-m", msg], check=True)

    def check(self, rng=None, stubs=False):
        return mistakes.check(self.root, rng, stubs)


class MistakesTest(unittest.TestCase):
    def test_a_good_file_passes(self):
        self.assertEqual(Repo().check(), [])

    def test_a_lesson_without_enforcement_fails(self):
        r = Repo(GOOD.replace("enforcement:\n  slow-thing:\n  - gate:tools/guard.sh\n  - test:tests/t.py::test_fast\n", "enforcement:\n"))
        self.assertIn("slow-thing: a lesson with no enforcement refs, so nothing stops it coming back", r.check())

    def test_enforcement_without_a_lesson_fails(self):
        r = Repo(GOOD.replace("lessons:\n", "lessons:\n  other:\n    cause: x\n    prevention: y\n").replace(
            "enforcement:\n", "enforcement:\n  ghost:\n  - gate:tools/guard.sh\n"))
        p = r.check()
        self.assertIn("ghost: in enforcement but has no lesson", p)
        self.assertIn("other: a lesson with no enforcement refs, so nothing stops it coming back", p)

    def test_a_guard_that_does_not_exist_fails(self):
        r = Repo(GOOD.replace("gate:tools/guard.sh", "gate:tools/gone.sh"))
        self.assertIn("slow-thing: gate:tools/gone.sh: no such file", r.check())

    def test_a_test_ref_whose_name_is_absent_fails(self):
        r = Repo(GOOD.replace("::test_fast", "::test_renamed"))
        self.assertIn("slow-thing: test:tests/t.py::test_renamed: tests/t.py has no test_renamed", r.check())

    def workflow(self, ref):
        r = Repo(GOOD.replace("gate:tools/guard.sh", ref))
        (r.root / "ci.yml").write_text(
            "name: ci\njobs:\n  a:\n    name: 'job a'\n    steps:\n"
            "      - name: Run the guard\n        run: tools/guard.sh\n      # - name: Gone\n")
        return r.check()

    def test_a_workflow_ref_names_a_step_or_a_job(self):
        self.assertEqual(self.workflow("workflow:ci.yml::Run the guard"), [])
        self.assertEqual(self.workflow("workflow:ci.yml::job a"), [])

    def test_a_workflow_ref_without_a_step_fails(self):
        self.assertEqual(self.workflow("workflow:ci.yml"),
                         ["slow-thing: workflow:ci.yml: a workflow ref is workflow:PATH::STEP NAME"])

    def test_a_workflow_ref_to_a_missing_step_fails(self):
        for name in ("Run the", "Gone", "ci"):   # a part of a name, a comment, the workflow itself
            self.assertEqual(self.workflow(f"workflow:ci.yml::{name}"),
                             [f"slow-thing: workflow:ci.yml::{name}: ci.yml has no step or job named {name!r}"])

    def test_an_empty_cause_fails(self):
        r = Repo(GOOD.replace("    cause: it was slow\n", ""))
        self.assertIn("slow-thing: cause is missing", r.check())

    def test_a_cited_key_without_a_lesson_fails(self):
        r = Repo()
        r.commit("fix\n\nMistake: new-thing")
        self.assertEqual(r.check("HEAD~1..HEAD"),
                         ["Mistake: new-thing is cited by a commit but MISTAKES.yaml has no lesson (run with --add-stubs)"])

    def test_a_cited_known_key_passes(self):
        r = Repo()
        r.commit("fix\n\nMistake: slow-thing")
        self.assertEqual(r.check("HEAD~1..HEAD"), [])

    def test_a_commit_without_a_trailer_passes(self):
        r = Repo()
        r.commit("an outside contributor's fix")
        self.assertEqual(r.check("HEAD~1..HEAD"), [])

    def test_add_stubs_writes_a_todo_lesson_that_still_fails(self):
        r = Repo()
        r.commit("fix\n\nMistake: new-thing")
        p = r.check("HEAD~1..HEAD", stubs=True)
        enforcement, lessons = mistakes.parse((r.root / "MISTAKES.yaml").read_text())
        self.assertEqual(enforcement["new-thing"], ["TODO"])
        self.assertEqual(lessons["new-thing"]["cause"], "TODO")
        self.assertEqual(enforcement["slow-thing"], ["gate:tools/guard.sh", "test:tests/t.py::test_fast"])
        self.assertIn("new-thing: cause is still TODO", p)
        self.assertIn("new-thing: enforcement ref is still TODO", p)

    def test_add_stubs_fills_an_empty_template(self):
        r = Repo("schema: mistakes\nenforcement: {}\nlessons: {}\n")
        r.commit("fix\n\nMistake: first-one")
        r.check("HEAD~1..HEAD", stubs=True)
        enforcement, lessons = mistakes.parse((r.root / "MISTAKES.yaml").read_text())
        self.assertEqual(list(enforcement), ["first-one"])
        self.assertEqual(list(lessons), ["first-one"])


if __name__ == "__main__":
    unittest.main()
