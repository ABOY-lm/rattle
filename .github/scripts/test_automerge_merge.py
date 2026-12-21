"""What the merge bot does around a merge: automerge_bot.merge() and its helpers."""
import contextlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import automerge_bot as B

SCRIPTS = Path(__file__).resolve().parent


def git(cwd, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True, env=env).stdout


class MergeResult(unittest.TestCase):
    """merge_breaks() on a small repository that has main's own link checker."""
    CHECKS = ("md_links.py", "windows_paths.py")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        git(self.dir, "init", "-q", "-b", "main")
        self.commit({**{f".github/scripts/{n}": (SCRIPTS / n).read_text(encoding="utf-8") for n in self.CHECKS},
                     "ROADMAP.md": "# Roadmap\n", "docs/a.md": "# A\n"})

    def commit(self, files):
        for path, text in files.items():
            p = self.dir / path
            if text is None:
                p.unlink()
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        git(self.dir, "add", "-A")
        git(self.dir, "commit", "-qm", "c")

    def breaks(self, head="pr"):
        return B.merge_breaks(head, base="main", cwd=self.dir, checks=self.CHECKS) or ""

    def test_a_merge_result_with_a_broken_link_is_held(self):
        git(self.dir, "checkout", "-q", "-b", "pr")
        self.commit({"docs/b.md": "# B\n[the plan](../ROADMAP.md)\n"})
        self.assertEqual(self.breaks(), "")   # green on the main it was written on
        git(self.dir, "checkout", "-q", "main")
        self.commit({"ROADMAP.md": None, "ROADMAP.yaml": "rows: []\n"})
        self.assertEqual(self.breaks("main"), "")   # and main alone is green too
        self.assertIn("ROADMAP.md", self.breaks())

    def test_the_checks_are_mains_own(self):
        # A PR that rewrites a check to always pass is still judged by main's.
        git(self.dir, "checkout", "-q", "-b", "pr")
        self.commit({".github/scripts/md_links.py": "", "docs/b.md": "[gone](gone.md)\n"})
        self.assertIn("gone.md", self.breaks())

    def test_the_checkout_is_left_alone(self):
        git(self.dir, "checkout", "-q", "-b", "pr")
        self.commit({"docs/b.md": "# B\n"})
        git(self.dir, "checkout", "-q", "main")
        self.breaks()
        self.assertEqual(git(self.dir, "status", "--porcelain"), "")
        self.assertFalse((self.dir / "docs/b.md").exists())

    def test_every_check_exists(self):
        for check in B.MERGE_CHECKS:
            self.assertTrue((SCRIPTS / check.split()[0]).is_file(), check)


class MergeRun(unittest.TestCase):
    """One run of merge() with GitHub and git faked: one PR the gate passes."""

    def run_merge(self, breaks=None, stale=False, refuse=False, verdict=("auto", []), queue=False):
        pr = {"number": 5, "head_sha": "h", "author_id": 7, "author_login": "ada", "head_ref": "x",
              "in_queue": False, "node_id": "n"}
        ok = subprocess.CompletedProcess([], 0, "", "")
        self.said, self.ran, self.queued = [], [], []

        def spawn(cmd, **kw):
            self.ran.append(cmd)
            return ok

        def reconcile():
            if refuse:
                raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 403")
            return 0
        fakes = {
            "log": lambda msg: None, "git": lambda *a, **k: ok, "gh": lambda *a, **k: {},
            "base_context": lambda: {"policy": {"merges_per_run": 5, "max_files": 50}},
            "queue_on": lambda: queue, "queue_tries": lambda n, sha: 0,
            "enqueue": lambda facts: self.queued.append(facts["head_sha"]) or "",
            "main_red": lambda: False, "merges_today": lambda: ({}, 0),
            "checklist_stale": lambda: (stale, b""), "open_prs": lambda: [{"number": 5}],
            "pr_facts": lambda raw: dict(pr), "read_files": lambda *a: [], "head_checks": lambda sha: [],
            "merge_breaks": lambda head: breaks, "acting": lambda: True, "clear": lambda n: None,
            "say": lambda n, body, **kw: self.said.append(body), "reconcile": reconcile,
            "dispatch_main_gates": lambda paths: None,
        }
        with contextlib.ExitStack() as stack:
            for name, fake in fakes.items():
                stack.enter_context(mock.patch.object(B, name, fake))
            stack.enter_context(mock.patch.object(B.G, "judge", lambda *a: verdict))
            stack.enter_context(mock.patch.object(B.subprocess, "run", spawn))
            code = B.merge()
        self.merged = [c for c in self.ran if c[:3] == ["gh", "pr", "merge"]]
        return code

    def test_a_clean_pr_merges(self):
        self.assertEqual(self.run_merge(), 0)
        self.assertEqual(len(self.merged), 1)

    def test_a_pr_that_breaks_main_once_merged_is_not_merged(self):
        self.assertEqual(self.run_merge(breaks="md_links.py: broken"), 0)
        self.assertEqual(self.merged, [])
        self.assertIn("stale-base", self.said[0])

    def test_the_merge_queue_does_its_own_check_of_the_merged_tree(self):
        self.assertEqual(self.run_merge(breaks="md_links.py: broken", queue=True), 0)
        self.assertEqual((self.queued, self.merged), (["h"], []))

    def test_a_refused_reconcile_fails_the_run_after_merging(self):
        self.assertEqual(self.run_merge(stale=True, refuse=True), 1)
        self.assertEqual(len(self.merged), 1)

    def test_a_reconcile_that_works_passes_the_run(self):
        self.assertEqual(self.run_merge(stale=True), 0)

    def test_a_ready_pr_is_told_and_not_merged(self):
        self.assertEqual(self.run_merge(verdict=("ready", ["core-owned"])), 0)
        self.assertEqual(self.merged, [])
        self.assertEqual(self.said, [B.READY])
