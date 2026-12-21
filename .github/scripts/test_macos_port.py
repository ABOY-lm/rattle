#!/usr/bin/env python3
"""The macOS port builds only in a two-hour job, so these cheap tests hold what a merge has broken before."""
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "rattle/bootstrap/macos"))
import generate_sources as gs  # noqa: E402


def targets(crate):
    """What the crate's root lists, or None when a script generates the root or it lists nothing."""
    try:
        text = gs.crate_root(crate).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    listed = re.search(r"^#!\[targets\(([^)]*)\)\]", text, re.M)
    return set(re.findall(r'"([^"]+)"', listed[1])) if listed else None


class Port(unittest.TestCase):
    def test_a_crate_lists_every_target_of_the_crates_that_use_it(self):
        lacking, seen = [], 0
        for crate in gs.all_crates("compiler/cli/rattle"):
            wanted = targets(crate)
            for dep in gs.deps_of(crate) if wanted else ():
                has = targets(dep)
                seen += has is not None
                if has is not None and not wanted <= has:
                    lacking.append(f"{dep} lacks {sorted(wanted - has)}, which {crate} lists")
        self.assertGreater(seen, 100)
        self.assertEqual(lacking, [])

    def test_every_arm64_verdict_says_that_its_code_is_not_proved(self):
        for name in ("proved.rt", "hosted.rt"):
            text = (ROOT / "rattle/compiler/cli/rattle/src" / name).read_text(encoding="utf-8")
            branch = text[text.index("if let Some(os) = arm64_os {"):]
            branch = branch[:branch.index("\n    }\n")]
            self.assertRegex(branch, r"note_unproved_code\(\)\?;[\s\S]*disk::write_executable_bytes", name)

    def test_the_self_test_looks_for_that_note(self):
        note = re.search(r'fn note_unproved_code\(\)[^{]*\{\s*disk::note\("([^"]+)"\)',
                         (ROOT / "rattle/compiler/cli/rattle/src/proved.rt").read_text(encoding="utf-8"))
        script = (ROOT / "rattle/bootstrap/macos/rattle-macos").read_text(encoding="utf-8")
        self.assertIn(f'ARM64_NOTE = "{note[1]}"', script)


if __name__ == "__main__":
    unittest.main()
