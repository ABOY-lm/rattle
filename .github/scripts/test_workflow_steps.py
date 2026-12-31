"""What holds for the steps of every workflow file."""
import re
import subprocess
import unittest

import ci_slots as S

PIPED = re.compile(r'\|\s*tee\b[^\n|]*\$GITHUB_OUTPUT')

# Whose actions a workflow of this repository may run, the examples for a project of your own included.
OWNERS = {"actions", "bazelbuild", "github", "openrattleorg", "Swatinem"}


def other_owners(text: str) -> set[str]:
    """The owners of actions in this workflow that are not in OWNERS. An action of our own starts with `./`."""
    return set(re.findall(r"(?m)^[ -]*uses: *\W?([\w-]+)/", text)) - OWNERS


def hides_a_crash(step: str, defaults: str) -> bool:
    """Whether a program that crashes in this step leaves an empty output and a green step."""
    named = re.search(r"(?m)^ *shell: bash\b", step) or re.search(r"(?m)^ *shell: bash\b", defaults)
    return bool(PIPED.search(step)) and not named


class Steps(unittest.TestCase):
    def test_an_answer_that_goes_through_a_pipe_fails_with_its_program(self):
        """GitHub sets pipefail only where bash is named. Without it the end of the pipe decides."""
        asked = 0
        for path in sorted(S.WORKFLOWS.glob("*.yml")):
            for job_id, block in S.job_blocks(path.read_text(encoding="utf-8")).items():
                head, _, steps = block.partition("    steps:\n")
                for step in re.split(r"(?m)^      - ", steps):
                    asked += bool(PIPED.search(step))
                    self.assertFalse(hides_a_crash(step, head), f"{path.name}: {job_id}: name bash in the step:\n{step}")
        self.assertGreater(asked, 0)

    def test_a_step_with_a_pipe_needs_a_named_bash(self):
        step = 'run: python3 -B x.py | tee -a "$GITHUB_OUTPUT"\n'
        self.assertTrue(hides_a_crash(step, "    runs-on: ubuntu-latest\n"))
        self.assertFalse(hides_a_crash("        shell: bash\n        " + step, ""))
        self.assertFalse(hides_a_crash(step, "    defaults:\n      run:\n        shell: bash\n"))
        self.assertFalse(hides_a_crash('run: python3 -B x.py >> "$GITHUB_OUTPUT"\n', ""))

    def test_an_action_of_another_owner_is_not_used(self):
        """Work that is taken from another project can bring that project's own actions, on its account."""
        root = S.WORKFLOWS.parents[1]
        listed = subprocess.run(["git", "ls-files", "*.yml", "*.yaml"], cwd=root, capture_output=True, text=True, check=True)
        asked = 0
        for name in listed.stdout.splitlines():
            text = (root / name).read_text(encoding="utf-8")
            asked += "uses:" in text
            self.assertEqual(other_owners(text), set(), name)
        self.assertGreater(asked, 0)
        self.assertEqual(other_owners("      - uses: someone/setup@1 # v1\n        uses: ./.github/a\n"), {"someone"})


if __name__ == "__main__":
    unittest.main()
