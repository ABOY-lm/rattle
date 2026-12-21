"""Tests for model_declaration.py: an AI disclosure names the harness and the exact model."""
import unittest

import model_declaration as M

TICKED = "## LLM use\n\n- [ ] No LLM was used.\n- [x] An LLM helped. Model(s): {} and what it did: code\n"
UNTICKED = "## LLM use\n\n- [x] No LLM was used.\n- [ ] An LLM helped. Model(s): <!-- e.g. x --> and what it did:\n"
DAY = "2026-12-23"


class Declarations(unittest.TestCase):
    def test_a_harness_and_a_versioned_model_pass(self):
        for good in ("Claude Code (claude-opus-5-5)", "Antigravity (gemini-4.0-pro)", "Codex CLI (gpt-5.2-codex)",
                     "Cursor (claude-sonnet-5-5)", "GitHub Copilot (gpt-5)"):
            self.assertIsNone(M.declaration_problem(good), good)

    def test_a_bare_tool_or_a_bare_model_fails(self):
        for bad in ("Antigravity", "anti gravity", "Claude", "Claude Opus 5.5", "ChatGPT", "an LLM",
                    "Antigravity (gemini)", "Cursor (auto)", "Claude Code (opus)", "Antigravity (4.0)",
                    "Cursor (latest)", "gemini-4.0-pro (gemini-4.0-pro)"):
            self.assertIsNotNone(M.declaration_problem(bad), bad)


class Body(unittest.TestCase):
    def test_unticked_is_not_judged(self):
        self.assertIsNone(M.body_problems(UNTICKED))

    def test_ticked_needs_every_declaration_exact(self):
        self.assertEqual(M.body_problems(TICKED.format("Claude Code (claude-opus-5-5)")), [])
        self.assertEqual(M.body_problems(TICKED.format("Claude Code (claude-opus-5-5), Antigravity (gemini-4.0-pro)")), [])
        self.assertTrue(M.body_problems(TICKED.format("Antigravity")))
        self.assertTrue(M.body_problems(TICKED.format("Claude Code (claude-opus-5-5) and Antigravity")))
        self.assertTrue(M.body_problems(TICKED.format("<!-- e.g. Claude Opus 5.5 -->")))


class Commits(unittest.TestCase):
    def test_a_vague_assisted_by_fails(self):
        log = [("a" * 40, DAY, "x: y\n\nAssisted-by: Antigravity\n")]
        self.assertTrue(M.problems(TICKED.format("Antigravity (gemini-4.0-pro)"), log))

    def test_an_ai_co_author_needs_an_assisted_by(self):
        msg = "x: y\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\n"
        body = TICKED.format("Claude Code (claude-opus-5-5)")
        self.assertTrue(M.problems(body, [("a" * 40, DAY, msg)]))
        ok = msg + "Assisted-by: Claude Code (claude-opus-5-5)\n"
        self.assertEqual(M.problems(body, [("a" * 40, DAY, ok)]), [])

    def test_an_ai_trailer_needs_the_box_ticked(self):
        log = [("a" * 40, DAY, "x: y\n\nAssisted-by: Claude Code (claude-opus-5-5)\n")]
        self.assertTrue(M.problems(UNTICKED, log))

    def test_a_human_co_author_needs_nothing(self):
        log = [("a" * 40, DAY, "x: y\n\nCo-authored-by: Bo <bo@example.org>\n")]
        self.assertEqual(M.problems(UNTICKED, log), [])

    def test_commits_before_the_rule_are_left_alone(self):
        log = [("a" * 40, "2026-12-01", "x: y\n\nAssisted-by: Antigravity\n")]
        self.assertEqual(M.problems(UNTICKED, log), [])


if __name__ == "__main__":
    unittest.main()
