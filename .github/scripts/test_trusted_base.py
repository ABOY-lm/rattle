"""Tests for trusted_base.py: which paths are trusted, and what counts as a reason."""
import os
import re
import unittest
from pathlib import Path

import trusted_base as T
from test_automerge_gate import Repo, criss_cross, git

PATS = T.patterns("* @o\n/antt/kernels/ @o\n/antt/devloop.sh @o\n**/lean-toolchain @o\n**/third_party/ @o\n/.github/ @o\n")


class Paths(unittest.TestCase):
    def test_trusted(self):
        for path in ("antt/kernels/a.rs", "antt/devloop.sh", "x86-model/lean-toolchain", "lean-toolchain",
                     "rattle/third_party/x/y", "third_party/z", ".github/workflows/a.yml"):
            self.assertTrue(T.trusted(path, PATS), path)

    def test_not_trusted(self):
        for path in ("antt/devloop.sh.bak", "antt/kernelsX/a", "x/lean-toolchain.txt", "my_third_party/a",
                     "stack/ui/src/lib.rs", "github/a", "antt/docs/kernels/a.md"):
            self.assertFalse(T.trusted(path, PATS), path)

    def test_the_real_list_reads(self):
        self.assertIn("/antt/kernels/", T.patterns())


class FailsClosed(unittest.TestCase):
    def test_unknown_pattern_forms_are_refused(self):
        for bad in ("*.rs", "docs", "/antt/crates/antt-*/", "antt/lib/", "/a/[ab]/"):
            with self.assertRaises(T.BadPattern, msg=bad):
                T.patterns(f"{bad} @o\n")


class Reasons(unittest.TestCase):
    def test_text_counts(self):
        self.assertTrue(T.soundness_text("## Soundness\nThe kernel is unchanged.\n## Other\n"))

    def test_missing_empty_or_comment_only_does_not(self):
        for body in ("", "## Summary\nx", "## Soundness\n\n## Next\ny", "## Soundness\n<!-- say why -->\n"):
            self.assertFalse(T.soundness_text(body), body)


class MergeResult(unittest.TestCase):
    def test_a_revert_hidden_by_two_merge_bases_is_seen(self):
        repo = Repo()
        self.addCleanup(repo.tmp.cleanup)
        core = criss_cross(repo.dir)
        self.assertIn(core, T.changed_files("main", "evil", cwd=repo.dir))

    def test_a_conflict_is_refused(self):
        repo = Repo()
        self.addCleanup(repo.tmp.cleanup)
        git(repo.dir, "checkout", "-q", "-b", "x", "main")
        repo.write("docs/guide.md", "x\n")
        git(repo.dir, "commit", "-qam", "x")
        git(repo.dir, "checkout", "-q", "main")
        repo.write("docs/guide.md", "y\n")
        git(repo.dir, "commit", "-qam", "y")
        self.assertIsNone(T.changed_files("main", "x", cwd=repo.dir))


if __name__ == "__main__":
    unittest.main()


class CoreSelfMerge(unittest.TestCase):
    CO = ("* @o\n/docs/\n/stack/\n/antt/kernels/ @o @openrattleorg/core-maintainers\n"
          "/antt/kernels/build.rs @o\n/.github/ @o\n/tools/ @o\n")

    def test_core_and_open_paths_are_the_core_maintainers_to_merge(self):
        self.assertEqual(T.owner_only(["antt/kernels/a.rs", "stack/x.rs", "docs/a.md"], self.CO), [])

    def test_the_owners_paths_stay_the_owners(self):
        files = [".github/workflows/a.yml", "tools/x.py", "README.md", "antt/kernels/build.rs", "antt/kernels/b.rs"]
        self.assertEqual(T.owner_only(files, self.CO), files[:4])

    def test_prose_lines_are_the_core_teams_and_not_trusted(self):
        co = self.CO + "/README.md @o @openrattleorg/core-maintainers # prose\n/.github/a.md @o @openrattleorg/core-maintainers # prose\n"
        self.assertEqual(T.owner_only(["README.md", ".github/a.md", ".github/workflows/a.yml"], co),
                         [".github/workflows/a.yml"])
        pats = T.patterns(co)
        self.assertNotIn("/README.md", pats)
        self.assertFalse(T.trusted("README.md", pats))
        self.assertIn("/antt/kernels/", pats)

    def test_the_real_prose_lines_leave_workflows_the_owners(self):
        self.assertEqual(T.owner_only(["README.md", "site/index.html", "AGENTS.md", ".github/workflows/a.yml",
                                       ".github/CODEOWNERS", "site/_headers"]),
                         [".github/workflows/a.yml", ".github/CODEOWNERS"])

    def test_core_maintainers_may_merge_everything_that_cannot_take_the_repo_over(self):
        self.assertEqual(T.owner_only(["antt/third_party/x.rs", "rattle/library/third_party/std/a.rt",
                                       "ptx-model/a.lean", "win-model/win-user/b.lean", "NAMING.yaml",
                                       "MISTAKES.yaml", "arm64-model/a.lean", "rattle/compiler/x.rt"]), [])

    def test_what_could_take_the_repo_over_stays_the_owners(self):
        # The org can be taken only through the workflows' secrets and rules, code run with the owner's
        # login, or the list of who is core; everything else is the core team's (owner, 21 Dec 2026).
        files = ["MAINTAINERS", "tools/maintainer/land-pr.sh", "tools/hooks/pre-commit", ".github/CODEOWNERS",
                 ".github/workflows/ci.yml", ".github/scripts/trusted_base.py"]
        self.assertEqual(T.owner_only(files), files)

    def test_what_cannot_take_the_org_over_is_the_core_teams(self):
        files = ["AGENTS.md", "CLAUDE.md", "SECURITY.yaml", "LICENSE", "NOTICE", "skills/a/SKILL.md", "site/app.js",
                 "antt/Cargo.lock", "antt/rust-toolchain.toml", "antt/devloop.sh", "rattle/bazel/a.bzl",
                 "x86-model/lakefile.lean", "win-model/win-user/lean/lean-toolchain", "win-model/new.antt"]
        self.assertEqual(T.owner_only(files), [])

    def test_the_owners_paths_fail_whoever_wrote_the_pr(self):
        # A core maintainer may merge any PR, so a second account's PR (or a push to the owner's own PR)
        # must fail as well: the author is never consulted.
        import io, contextlib
        saved = T.changed_files, os.environ.get("PR_AUTHOR"), os.environ.get("PR_BODY")
        T.changed_files = lambda base, head: [".github/workflows/ci.yml"]
        os.environ["PR_BODY"] = "## Soundness\nfine\n"
        try:
            for author in ("noler-projects", "AlxcBTW", "a-new-account", ""):
                os.environ["PR_AUTHOR"] = author
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(T.main(["a", "b"]), 1, author)
                self.assertIn("owner's alone, whoever wrote the PR", out.getvalue())
        finally:
            T.changed_files = saved[0]
            for k, v in (("PR_AUTHOR", saved[1]), ("PR_BODY", saved[2])):
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    def test_the_core_list_is_read_from_maintainers(self):
        self.assertEqual(T.core_maintainers("x\nCore maintainers: @AlxcBTW @Bo\ny\n"), {"alxcbtw", "bo"})
        self.assertEqual(T.core_maintainers("nothing\n"), set())
        if not (T.ROOT / "MAINTAINERS").exists():
            self.skipTest("a copy of .github alone (ci_controls); the checkout's CI runs this")
        self.assertIn("alxcbtw", T.core_maintainers())


class RunsFromTheBase(unittest.TestCase):
    """The workflow that runs this gate runs the base's script on the PR's data, never the PR's code."""
    WORKFLOW = Path(__file__).resolve().parents[1] / "workflows" / "trusted-base.yml"

    def test_the_gate_runs_the_bases_script_on_the_prs_data(self):
        text = self.WORKFLOW.read_text()
        checkouts = re.findall(r"uses: actions/checkout@.*\n        with:\n((?:          .*\n)*)", text)
        self.assertEqual(len(checkouts), 1)
        self.assertIn("ref: ${{ steps.pr.outputs.base }}", checkouts[0])
        self.assertIn("persist-credentials: false", checkouts[0])
        self.assertNotRegex(text, r"github\.event\.pull_request\.head|git (checkout|switch)[^\n]*refs/pr")
