#!/usr/bin/env python3
"""The owner's machine runs repo code only inside tools/maintainer/sandboxed.sh.

land-pr.sh and the git hooks run with the owner's login at hand, on code a core
maintainer may have merged (workflows, CI scripts, build files). Each call of
that code must go through the sandbox, which takes away the network and the
keychain, so a merged change cannot use the login to take the org over.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNNERS = ["tools/maintainer/land-pr.sh", "tools/hooks/pre-commit", "tools/hooks/pre-push"]
# A call of repo code: a script under .github/scripts, antt/tools, tools/, or cargo.
REPO_CODE = re.compile(r'python3 -B (-m unittest|"?\$top/|\.github/scripts/|antt/tools/)|cargo (fmt|test|build|run)|"\$top/tools/[\w-]+\.sh"')
BOXED = re.compile(r'"?\$sb"? (python3|cargo|"\$top/tools/)')


def unboxed(text):
    bad = []
    for n, line in enumerate(text.splitlines(), 1):
        # Advice printed to the user (echo "... run cargo fmt ...") is not a call.
        code = re.sub(r'echo "[^"]*"', 'echo', line.split(" #", 1)[0])
        if code.lstrip().startswith("#"):
            continue
        for m in REPO_CODE.finditer(code):
            head = code[:m.start()]
            if not re.search(r'"?\$sb"? $', head):
                bad.append(n)
    return bad


class Sandboxed(unittest.TestCase):
    def test_every_call_of_repo_code_runs_boxed(self):
        for rel in RUNNERS:
            with self.subTest(rel):
                self.assertEqual(unboxed((ROOT / rel).read_text()), [], rel)

    def test_an_unboxed_call_is_caught(self):
        self.assertEqual(unboxed('x\npython3 -B .github/scripts/md_links.py\n'), [2])
        self.assertEqual(unboxed('(cd antt && cargo fmt --all --check)\n'), [1])
        self.assertEqual(unboxed('"$top/tools/no-core-in-checkout.sh" || fail=1\n'), [1])
        self.assertEqual(unboxed('$sb x || { echo "run python3 -B .github/scripts/a.py" >&2; }\n'), [])
        self.assertEqual(unboxed('"$sb" python3 -B .github/scripts/md_links.py\n$sb cargo fmt --all\n'), [])

    def test_the_sandbox_takes_the_network_and_the_keychain(self):
        text = (ROOT / "tools/maintainer/sandboxed.sh").read_text()
        for must in ("network-outbound", "SecurityServer", "Keychains", ".config/gh", "env -i"):
            self.assertIn(must, text)


if __name__ == "__main__":
    unittest.main()
