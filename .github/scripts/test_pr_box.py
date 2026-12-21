"""Tests for pr_box.py: which descriptions show that tools/check.py was run."""
import json
import re
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import pr_box as B
from test_ci_queue import jobs, workflow_texts

SHA = "0123456789ab" + "c" * 28
AFTER = "2026-12-24T00:00:00Z"
ROOT = Path(__file__).resolve().parents[2]
RUN_BOX = 'python3 -B .github/scripts/pr_box.py "$PR"'


def pr(body, created=AFTER, kind="User"):
    return {"body": body, "created_at": created, "user": {"type": kind}}


class Box(unittest.TestCase):
    def held(self, body, commits=(SHA,), **kw):
        return B.problem(pr(body, **kw), list(commits))

    def test_the_printed_line_passes(self):
        self.assertIsNone(self.held("## Checklist\r\n\r\n" + B.receipt(SHA[:12]) + "\r\n"))

    def test_no_line_is_sent_back_with_the_command(self):
        for body in (None, "", "## Checklist\n- [x] I can explain every line of this PR.\n"):
            self.assertIn("python3 tools/check.py", self.held(body))

    def test_a_tick_without_a_commit_is_sent_back(self):
        for line in ("- [x] `tools/check.py`", "- [x] `tools/check.py` passed at `COMMIT`",
                     B.receipt(SHA[:12]).replace("[x]", "[ ]")):
            self.assertIsNotNone(self.held(line), line)

    def test_a_line_in_a_comment_or_a_code_block_does_not_count(self):
        line = B.receipt(SHA[:12])
        for body in (f"<!-- {line} -->", f"<!--\n{line}\n-->", f"```\n{line}\n```", f"```text\n{line}"):
            self.assertIsNotNone(self.held(body), body)

    def test_a_commit_of_another_pull_request_is_sent_back(self):
        self.assertIn("not in this pull request", self.held(B.receipt("f" * 12)))

    def test_an_earlier_commit_of_the_pull_request_is_enough(self):
        self.assertIsNone(self.held(B.receipt(SHA[:12]), commits=(SHA, "e" * 40)))

    def test_a_list_github_cut_short_refuses_nobody(self):
        self.assertIsNone(self.held(B.receipt("f" * 12), commits=["e" * 40] * B.LISTED))

    def test_bots_and_older_pull_requests_are_let_through(self):
        self.assertIsNone(self.held("", kind="Bot"))
        self.assertIsNone(self.held("", created="2026-12-22T00:00:00Z"))

    def test_it_reads_the_description_as_it_is_now(self):
        said = [json.dumps(pr("")), json.dumps([[{"sha": SHA}], [{"sha": "e" * 40}]])]
        run = mock.Mock(side_effect=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout=said.pop(0)))
        self.assertEqual(B.read("o/r", 7, run), (pr(""), [SHA, "e" * 40]))

    def test_the_template_asks_for_the_line_and_does_not_pass_as_it_stands(self):
        text = (ROOT / ".github/pull_request_template.md").read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^- \[ \] `tools/check\.py` passed at `COMMIT`")
        self.assertIsNotNone(self.held(text.replace("[ ]", "[x]")))


class Workflows(unittest.TestCase):
    """Which jobs wait for the box."""

    def setUp(self):
        self.texts = workflow_texts()

    def test_every_long_workflow_starts_with_the_box(self):
        for name, first, then in (("antt.yml", "changes", ("build", "stack", "stack-tools")),
                                  ("platforms.yml", "gate", ("build",)),
                                  ("landing.yml", "ready", ("landing",)),
                                  ("stack-cloud.yml", "ready", ("container",)),
                                  ("slow-kernel.yml", "ready", ("recheck",))):
            found = jobs(self.texts[name])
            self.assertIn(RUN_BOX, found[first], name)
            for job in then:
                needs = re.search(r"(?m)^    needs: (.+)$", found[job])
                self.assertIn(first, re.findall(r"[\w-]+", needs[1]), f"{name} {job}")

    def test_the_long_jobs_of_a_pull_request_wait_for_the_quick_checks(self):
        found = jobs(self.texts["antt.yml"])
        for job in ("build", "stack", "stack-tools"):
            self.assertIn("    needs: [changes, repo]\n", found[job], job)
            self.assertIn("(github.event_name != 'pull_request' || needs.repo.result == 'success')", found[job], job)

    def test_the_required_check_asks_again_when_the_description_is_edited(self):
        text = self.texts["trusted-base.yml"]
        self.assertIn(RUN_BOX, text)
        self.assertRegex(text, r"types: \[[^\]]*edited")

    def test_the_bot_knows_the_step_by_its_name(self):
        import automerge_bot
        steps = sum(t.count(f"- name: {automerge_bot.BOX_STEP}\n") for t in self.texts.values())
        self.assertEqual(steps, sum(t.count(RUN_BOX) for t in self.texts.values()))


if __name__ == "__main__":
    unittest.main()
