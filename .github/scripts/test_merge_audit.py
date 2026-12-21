"""Tests for merge_audit.py: who may have merged a PR that touched the owner's paths."""
import unittest

import merge_audit as M

OWNERS = "* @o @core\n/rattle/ @core @o\n/.github/ @o\n/MAINTAINERS @o\n".replace("@core", "@org/core-maintainers")


def pr(number, merger, merged=True):
    return {"number": number, "merged_at": "2026-12-21T10:00:00Z" if merged else None,
            "merged_by": {"login": merger} if merger else None}


class Breaches(unittest.TestCase):
    def files(self, table):
        return lambda n: table[n]

    def test_a_core_maintainer_merging_an_owner_path_is_reported(self):
        found = M.breaches([pr(1, "AlxcBTW")], self.files({1: ["rattle/a.rt", ".github/workflows/x.yml"]}),
                           OWNERS.replace("@org/core-maintainers", "@openrattleorg/core-maintainers"))
        self.assertEqual(found, [(1, "alxcbtw", [".github/workflows/x.yml"])])

    def test_the_owner_merging_an_owner_path_passes(self):
        owners = OWNERS.replace("@org/core-maintainers", "@openrattleorg/core-maintainers")
        self.assertEqual(M.breaches([pr(2, "O")], self.files({2: ["MAINTAINERS"]}), owners), [])

    def test_open_paths_and_unmerged_prs_are_not_reported(self):
        owners = OWNERS.replace("@org/core-maintainers", "@openrattleorg/core-maintainers")
        self.assertEqual(M.breaches([pr(3, "someone"), pr(4, "someone", merged=False)],
                                    self.files({3: ["rattle/a.rt"], 4: [".github/x"]}), owners), [])

    def test_a_merge_with_no_merger_is_reported(self):
        owners = OWNERS.replace("@org/core-maintainers", "@openrattleorg/core-maintainers")
        self.assertEqual(M.breaches([pr(5, None)], self.files({5: [".github/x"]}), owners),
                         [(5, "(unknown)", [".github/x"])])

    def test_the_merger_is_read_from_the_pr_when_the_list_leaves_it_out(self):
        owners = OWNERS.replace("@org/core-maintainers", "@openrattleorg/core-maintainers")
        listed = {"number": 6, "merged_at": "2026-12-21T10:00:00Z"}
        self.assertEqual(M.breaches([listed], self.files({6: [".github/x"]}), owners,
                                    merger_of=lambda n: {"login": "o"}), [])
        self.assertEqual(M.breaches([listed], self.files({6: [".github/x"]}), owners,
                                    merger_of=lambda n: {"login": "Bo"}), [(6, "bo", [".github/x"])])


if __name__ == "__main__":
    unittest.main()
