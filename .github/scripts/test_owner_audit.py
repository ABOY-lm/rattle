"""Tests for tools/maintainer/owner_audit.py: a landing on the owner's paths that the owner did not make."""
import importlib.util
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools/maintainer/owner_audit.py"
spec = importlib.util.spec_from_file_location("owner_audit", SCRIPT)
A = importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)

CORE = "@openrattleorg/core-maintainers"
OWNERS = f"* @o {CORE}\n/rattle/ {CORE} @o\n/.github/ @o\n/MAINTAINERS @o\n"
RULES = (ROOT / ".github/scripts/trusted_base.py").read_text()


class Audit(unittest.TestCase):
    """The audit on a small repository, with the mergers given instead of read from GitHub."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
        for who in ("AUTHOR", "COMMITTER"):
            env |= {f"GIT_{who}_NAME": "t", f"GIT_{who}_EMAIL": "t@example.org"}
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        A.git("init", "-q", "-b", "main", ".")
        self.mergers = {}
        self.before = self.commit({".github/CODEOWNERS": OWNERS, ".github/scripts/trusted_base.py": RULES, "MAINTAINERS": "1\n"})

    def commit(self, files):
        for name, text in files.items():
            Path(name).parent.mkdir(parents=True, exist_ok=True)
            Path(name).write_text(text)
        A.git("add", "-A")
        A.git("commit", "-q", "-m", "x")
        return A.git("rev-parse", "HEAD").strip()

    def land(self, merger, files):
        """A pull request with these files, merged into main by `merger`."""
        A.git("switch", "-q", "-c", "topic")
        self.commit(files)
        A.git("switch", "-q", "main")
        A.git("merge", "-q", "--no-ff", "-m", "merge", "topic")
        A.git("branch", "-q", "-D", "topic")
        sha = A.git("rev-parse", "HEAD").strip()
        self.mergers[sha] = merger
        return sha

    def found(self):
        return A.breaches(self.before, "main", self.mergers.get)

    def test_a_core_maintainer_landing_an_owner_path_is_reported(self):
        sha = self.land("Bo", {"rattle/a.rt": "1\n", ".github/workflows/x.yml": "1\n"})
        self.assertEqual(self.found(), [(sha, "bo", [".github/workflows/x.yml"])])

    def test_the_owner_landing_it_and_anyone_landing_the_rest_pass(self):
        self.land("O", {"MAINTAINERS": "2\n"})
        self.land("Bo", {"rattle/a.rt": "1\n"})
        self.assertEqual(self.found(), [])

    def test_a_landing_cannot_hide_itself_with_its_own_codeowners(self):
        opened = OWNERS.replace(" @o\n", f" @o {CORE}\n")
        self.assertNotEqual(opened, OWNERS)
        sha = self.land("Bo", {".github/CODEOWNERS": opened, "MAINTAINERS": "2\n", ".github/workflows/x.yml": "1\n"})
        self.assertEqual(self.found(), [(sha, "bo", [".github/CODEOWNERS", ".github/workflows/x.yml", "MAINTAINERS"])])

    def test_a_landing_cannot_hide_itself_with_its_own_rules(self):
        blind = RULES + "\n\ndef owner_only(files, text=None):\n    return []\n"
        one = self.land("Bo", {".github/scripts/trusted_base.py": blind, "MAINTAINERS": "2\n"})
        two = self.land("Bo", {"MAINTAINERS": "3\n"})
        self.assertEqual([sha for sha, _, _ in self.found()], [one, two])

    def test_a_change_to_the_audit_is_the_owners_whatever_codeowners_says(self):
        self.land("O", {".github/CODEOWNERS": f"* @o {CORE}\n"})
        for name in sorted(A.OWN):
            sha = self.land("Bo", {name: (OWNERS if name == A.OWNERS else "") + f"# {name}\n"})
            self.assertIn((sha, "bo", [name]), self.found())
        for name in A.OWN:
            self.assertTrue((ROOT / name).exists(), f"{name} moved: name its new place in OWN")

    def test_a_commit_with_no_pull_request_is_reported(self):
        sha = self.commit({"MAINTAINERS": "2\n"})
        self.assertEqual(self.found(), [(sha, "(no pull request)", ["MAINTAINERS"])])

    def test_an_owner_path_moved_away_is_reported(self):
        A.git("mv", "MAINTAINERS", "rattle-notes")
        sha = self.commit({})
        self.mergers[sha] = "Bo"
        self.assertEqual(self.found(), [(sha, "bo", ["MAINTAINERS"])])


class Merger(unittest.TestCase):
    def test_the_merger_is_read_from_the_pull_request_of_that_merge(self):
        # GitHub lists every pull request that holds the commit, and the list names no merger.
        answers = {"repos/a/b/commits/abc/pulls": [{"number": 1, "merge_commit_sha": "fff"}, {"number": 2, "merge_commit_sha": "abc"}],
                   "repos/a/b/pulls/2": {"merged_by": {"login": "Bo"}}, "repos/a/b/commits/def/pulls": []}
        with mock.patch.dict(os.environ, GH_REPO="a/b"), mock.patch.object(A, "gh", answers.__getitem__):
            self.assertEqual((A.merger_of("abc"), A.merger_of("def")), ("Bo", None))


class Places(unittest.TestCase):
    """The audit runs from outside what it judges."""

    def test_the_sweep_runs_the_copy_from_before_the_landings(self):
        job = (ROOT / ".github/workflows/ci-sweep.yml").read_text().split("\n  audit:\n", 1)[1]
        self.assertIn('git show "$before:tools/maintainer/owner_audit.py" > "$RUNNER_TEMP/owner_audit.py"', job)
        self.assertIn('python3 -I -B "$RUNNER_TEMP/owner_audit.py" "$before" origin/main --issue', job)
        self.assertIn("fetch-depth: 0", job)

    def test_a_landing_audits_before_it_takes_main_in(self):
        text = (ROOT / "tools/maintainer/land-pr.sh").read_text()
        audit = text.index("owner_audit.py")
        self.assertIn('git show main:tools/maintainer/owner_audit.py', text)
        self.assertLess(audit, text.index("git merge -q --ff-only origin/main"))
        self.assertLess(audit, text.index('git switch -q "land-$pr"'))


if __name__ == "__main__":
    unittest.main()
