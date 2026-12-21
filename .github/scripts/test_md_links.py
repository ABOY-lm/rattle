"""Tests for md_links.py."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import md_links as M


def bad(text, rel="ROADMAP.yaml"):
    return [t for _, t in M.broken(rel, text)]


class Links(unittest.TestCase):
    def test_existing_files_and_anchors_pass(self):
        self.assertEqual(bad("[a](CONTRIBUTING.yaml) [b](rattle/docs/THREAT_MODEL.md#scope) [c](/README.md)"), [])

    def test_decode_local_paths_once_after_removing_query_and_fragment(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(M, "ROOT", Path(tmp)):
            for name in ["part_1.md", "a b+#.md", "%20.md"]:
                (M.ROOT / name).touch()
            self.assertEqual(bad("[a](part%5F1.md) [b](a%20b+%23.md?q=1#top) [c](%2520.md)"), [])
            self.assertEqual(bad("[d](missing%20file.md)"), ["missing%20file.md"])

    def test_relative_to_the_file(self):
        self.assertEqual(bad("[t](THREAT_MODEL.md)", "rattle/docs/x.md"), [])
        self.assertEqual(bad("[t](THREAT_MODEL.md)"), ["THREAT_MODEL.md"])

    def test_web_mail_anchor_and_code_are_skipped(self):
        text = "[w](https://x.invalid/none.md) [m](mailto:a@b.invalid) [h](#top) `[c](nope.md)`\n```\n[f](nope.md)\n```\n"
        self.assertEqual(bad(text), [])

    def test_only_a_matching_fence_closes_code(self):
        text = (
            "````markdown\n"
            "```\n[short](short.md)\n"
            "~~~\n[mixed](mixed.md)\n"
            "````python\n[info](info.md)\n"
            "`````  \n[outside](outside.md)\n"
        )
        self.assertEqual(list(M.broken("ROADMAP.yaml", text)), [(9, "outside.md")])

    def test_tilde_fences_and_unclosed_fences(self):
        text = "~~~~text\n~~~\n[short](short.md)\n~~~~\n[outside](outside.md)"
        self.assertEqual(bad(text), ["outside.md"])
        self.assertEqual(bad("~~~text\n[inside](inside.md)"), [])

    def test_inline_backticks_do_not_open_a_fence(self):
        self.assertEqual(bad("```literal``` [outside](outside.md)"), ["outside.md"])

    def test_titles_and_angle_brackets(self):
        self.assertEqual(bad('[a](nope.md "title") [b](<gone.md>)'), ["nope.md", "gone.md"])

    def test_the_tree_has_no_broken_links(self):
        self.assertEqual(M.main([]), 0)


if __name__ == "__main__":
    unittest.main()
