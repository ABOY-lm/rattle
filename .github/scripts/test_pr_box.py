"""Tests for pr_box.py: which descriptions show that tools/check.py was run."""
import json
import re
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import pr_box as B
from test_ci_queue import jobs, triggers, workflow_texts

SHA = "0123456789ab" + "c" * 28
AFTER = "2026-12-24T00:00:00Z"
ROOT = Path(__file__).resolve().parents[2]
RUN_BOX = 'python3 -B .github/scripts/pr_box.py "$PR"'


def pr(body, created=AFTER, kind="User", commits=(SHA,), files=("stack/ui/src/lib.rs",), started_by=(), login="someone"):
    return {"body": body, "created_at": created, "user": {"type": kind, "login": login},
            "commits": list(commits), "files": list(files), "started_by": list(started_by)}


class Box(unittest.TestCase):
    def held(self, body, **kw):
        return B.problem(pr(body, **kw))

    def test_the_printed_line_passes(self):
        self.assertIsNone(self.held("## Checklist\r\n\r\n" + B.receipt(SHA[:12]) + "\r\n"))

    def test_no_line_is_sent_back_with_the_command(self):
        for body in (None, "", "## Checklist\n- [x] I can explain every line of this PR.\n"):
            self.assertIn("python3 tools/check.py", self.held(body))

    def test_a_tick_without_a_commit_is_sent_back(self):
        for line in ("- [x] `tools/check.py`", "- [x] `tools/check.py` passed at `COMMIT`",
                     B.receipt(SHA[:12]).replace("[x]", "[ ]")):
            self.assertIsNotNone(self.held(line), line)

    def test_who_says_the_checks_are_red_is_told_to_make_them_green_first(self):
        line = B.receipt(SHA[:12])
        for answer in (line.replace("[x]", "[ ]"), line.replace("are green", "are red"), line.replace("passed", "failed"),
                       line.replace("are green", "are not green"), "- [x] My checks are green: `tools/check.py`"):
            self.assertIn("make sure they are green first", self.held(answer) or "", answer)

    def test_a_line_in_a_comment_or_a_code_block_does_not_count(self):
        line = B.receipt(SHA[:12])
        for body in (f"<!-- {line} -->", f"<!--\n{line}\n-->", f"```\n{line}\n```", f"```text\n{line}"):
            self.assertIsNotNone(self.held(body), body)

    def test_a_commit_of_another_pull_request_is_sent_back(self):
        self.assertIn("not in this pull request", self.held(B.receipt("f" * 12)) or "")

    def test_an_earlier_commit_of_the_pull_request_is_enough(self):
        self.assertIsNone(self.held(B.receipt(SHA[:12]), commits=(SHA, "e" * 40)))

    def test_a_list_github_cut_short_refuses_nobody(self):
        self.assertIsNone(self.held(B.receipt("f" * 12), commits=["e" * 40] * B.LISTED))

    def test_bots_and_older_pull_requests_are_let_through(self):
        self.assertIsNone(self.held("", kind="Bot"))
        self.assertIsNone(self.held("", created="2026-12-22T00:00:00Z"))

    def test_it_reads_the_description_as_it_is_now(self):
        def who(name):
            return {"author": {"__typename": "User", "login": name}}
        said = {"data": {"repository": {"pullRequest": {
            "body": "", "createdAt": AFTER, **who("someone"),
            "commits": {"nodes": [{"commit": {"oid": SHA}}]}, "files": {"nodes": [{"path": "tools/x.sh"}]},
            "comments": {"nodes": [{"body": "please type /ci here", **who("no")}, {"body": "ok\r\n/ci\r\n", **who("yes")},
                                   {"body": "/ci", "author": None}]},
            "reviews": {"nodes": [who("approver")]}}}}}
        run = mock.Mock(side_effect=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(said)))
        self.assertEqual(B.read("o/r", 7, run), pr("", files=["tools/x.sh"], started_by=["yes", "", "approver"]))
        self.assertEqual(run.call_count, 1)

    def test_the_template_asks_for_the_line_and_does_not_pass_as_it_stands(self):
        text = (ROOT / ".github/pull_request_template.md").read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^- \[ \] My checks are green: `tools/check\.py` passed at `COMMIT`")
        self.assertIsNotNone(self.held(text.replace("[ ]", "[x]")))


class Protected(unittest.TestCase):
    """A pull request that changes protected files starts nothing until a maintainer says so."""
    FILES = (".github/workflows/antt.yml", "tools/check.py", "antt/kernels/proved/store/src/raw.rs")

    def test_it_waits_for_the_owner_or_a_core_maintainer(self):
        for path in self.FILES:
            self.assertIn(path, B.waits(pr("", files=["stack/ui/src/lib.rs", path])) or "", path)

    def test_a_word_from_the_owner_or_a_core_maintainer_starts_it(self):
        for who in ("noler-projects", "alxcbtw", "DavidNiessen"):
            self.assertIsNone(B.waits(pr("", files=self.FILES, started_by=["x", who])), who)

    def test_a_word_from_anyone_else_starts_nothing(self):
        self.assertIsNotNone(B.waits(pr("", files=self.FILES, started_by=["someone", "", "a-stranger"])))

    def test_a_maintainers_own_pull_request_starts_at_once(self):
        self.assertIsNone(B.waits(pr("", files=self.FILES, login="AlxcBTW")))

    def test_open_files_wait_for_nobody(self):
        self.assertIsNone(B.waits(pr("", files=["stack/ui/src/lib.rs", "REDTEST-CHECKLIST.yaml"])))

    def test_a_file_list_github_cut_short_waits(self):
        self.assertIsNotNone(B.waits(pr("", files=[f"stack/{n}.rs" for n in range(B.LISTED)])))

    def test_the_line_is_asked_for_first_and_trusted_base_asks_for_nothing_else(self):
        said = pr(B.receipt(SHA[:12]), files=self.FILES)
        with mock.patch.object(B, "read", lambda *_: said), mock.patch.dict("os.environ", GH_REPO="o/r"), \
                mock.patch("builtins.print"):
            self.assertEqual((B.main(["7"]), B.main(["--line", "7"])), (1, 0))
            said["body"] = ""
            self.assertEqual((B.main(["7"]), B.main(["--line", "7"])), (1, 1))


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

    def test_no_job_of_a_pull_request_starts_before_the_box(self):
        # Every workflow a pull request starts: a job over ten minutes, and each job
        # beside ci-ok, needs a job that runs the box. ci-ok itself only reports.
        for name, text in self.texts.items():
            if "pull_request" not in triggers(text):
                continue
            found = jobs(text)
            needs = {job: set(re.findall(r"[\w-]+", (re.search(r"(?m)^    needs: (.+)$", body) or ["", ""])[1]))
                     for job, body in found.items()}
            for job, body in found.items():
                minutes = int(re.search(r"(?m)^    timeout-minutes: (\d+)", body)[1])
                if RUN_BOX in body or job == "ci-ok" or (minutes <= 10 and "ci-ok" not in found):
                    continue
                self.assertTrue(any(RUN_BOX in found[first] for first in needs[job]), f"{name} {job}")

    def test_the_long_jobs_of_a_pull_request_wait_for_the_quick_checks(self):
        found = jobs(self.texts["antt.yml"])
        self.assertIn("(github.event_name != 'pull_request' || needs.changes.result == 'success')", found["repo"])
        for job in ("build", "stack", "stack-tools"):
            self.assertIn("    needs: [changes, repo]\n", found[job], job)
            self.assertIn("(github.event_name != 'pull_request' || needs.repo.result == 'success')", found[job], job)

    def test_the_required_check_asks_again_when_the_description_is_edited(self):
        text = self.texts["trusted-base.yml"]
        self.assertIn('pr_box.py --line "$PR"', text)
        self.assertRegex(text, r"types: \[[^\]]*edited")

    def test_the_bot_knows_the_step_by_its_name(self):
        import automerge_bot
        steps = sum(t.count(f"- name: {automerge_bot.BOX_STEP}\n") for t in self.texts.values())
        self.assertEqual(steps, sum(len(re.findall(r'pr_box\.py (?:--line )?"\$PR"', t)) for t in self.texts.values()))


if __name__ == "__main__":
    unittest.main()
