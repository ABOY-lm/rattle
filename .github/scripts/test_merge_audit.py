"""merge_audit.py: a commit that reached main past the merge queue is found, whoever put it there."""
import unittest

import merge_audit as A

QUEUE = {"type": "merge_queue", "ruleset_id": 1}
CHECKS = {"type": "required_status_checks", "ruleset_id": 1, "parameters": {"required_status_checks": [
    {"context": "ci-ok", "integration_id": 15368}, {"context": "trusted-base", "integration_id": 15368}]}}
RULES = [QUEUE, CHECKS]


def audit(commits, tested, owner=(), approved=(), rules=RULES, bypass=None, excused=()):
    return A.audit([(sha, ["p", "head-" + sha]) for sha in commits], set(tested),
                   lambda sha, parents: ["tools/x.sh"] if sha in owner else [],
                   lambda sha: sha in approved, rules, bypass or {}, dict.fromkeys(excused, "why"))


class Audit(unittest.TestCase):
    def test_every_commit_the_queue_tested_is_fine(self):
        self.assertEqual(audit(["c", "b", "a"], "abc"), [])

    def test_a_commit_merged_past_the_queue_is_found(self):
        """22 of 60 merges reached main with a red or missing ci-ok, all by the owner's account."""
        found = audit(["c", "b", "a"], "ac")
        self.assertEqual(len(found), 1)
        self.assertIn("b reached main without a passed ci-ok from the merge queue", found[0])

    def test_commits_from_before_the_queue_are_not_held_to_it(self):
        self.assertEqual(audit(["c", "b", "a"], "bc"), [])
        self.assertIsNone(audit(["c", "b", "a"], "", rules=[]))

    def test_the_queue_switched_off_is_found_with_what_landed_meanwhile(self):
        found = audit(["c", "b", "a"], "a", rules=[])
        self.assertEqual(len(found), 5, found)     # no queue, two checks not required, two commits
        self.assertTrue(any("no merge queue rule" in f for f in found))
        self.assertTrue(any(f.startswith("c reached main") for f in found))

    def test_a_check_no_longer_required_or_a_bypass_is_found(self):
        only_ci = dict(CHECKS, parameters={"required_status_checks": [{"context": "ci-ok"}]})
        self.assertEqual(audit(["a"], "a", rules=[QUEUE, only_ci]), ["no rule on main requires the check `trusted-base`"])
        found = audit(["a"], "a", bypass={1: [{"actor_type": "RepositoryRole", "actor_id": 5}]})
        self.assertEqual(len(found), 2, found)
        self.assertIn("lets somebody bypass it", found[0])

    def test_the_owners_paths_need_the_owners_approval_on_the_pull_requests_head(self):
        self.assertEqual(audit(["b", "a"], "ab", owner="b", approved=["head-b"]), [])
        found = audit(["b", "a"], "ab", owner="b", approved=["b"])
        self.assertEqual(len(found), 1)
        self.assertIn("carries no `owner-approved` status from the owner", found[0])

    def test_an_excused_commit_is_passed_over_and_no_other(self):
        self.assertEqual(audit(["c", "b", "a"], "ac", excused="b"), [])
        self.assertEqual(len(audit(["c", "b", "a"], "a", excused="b")), 1)


class Runs(unittest.TestCase):
    def test_only_a_passed_run_on_the_queues_own_branch_counts(self):
        saved, A.REPO = A.REPO, "o/r"
        self.addCleanup(lambda: setattr(A, "REPO", saved))

        def run(sha, event="merge_group", branch="gh-readonly-queue/main/pr-7-x", conclusion="success", repo="o/r"):
            return {"head_sha": sha, "event": event, "head_branch": branch, "conclusion": conclusion,
                    "head_repository": {"full_name": repo}}
        runs = [run("a"), run("b", "workflow_dispatch"), run("c", "push", "main"), run("d", conclusion="failure"),
                run("e", "workflow_dispatch", "main"), run("f", "pull_request", "gh-readonly-queue/main/x"),
                run("g", repo="fork/r")]
        self.assertEqual(A.tested_by_queue(runs), {"a", "b"})


if __name__ == "__main__":
    unittest.main()
