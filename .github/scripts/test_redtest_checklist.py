"""Tests for redtest_checklist.py: classes, modules and the --check mode."""

import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import redtest_checklist as r  # noqa: E402


class Classify(unittest.TestCase):
    def test_every_class(self):
        self.assertEqual(r.classify("antt/third_party/x/y.rs"), "vendored")
        self.assertEqual(r.classify("rattle/tests/a.rt"), "test")
        self.assertEqual(r.classify("antt/crates/antt-lsp/src/tests.rs"), "test")
        self.assertEqual(r.classify(".github/workflows/claim.yml"), "tooling")
        # The CI automation is product: a bug in it stalls every pull request.
        self.assertEqual(r.classify(".github/workflows/antt.yml"), "production")
        self.assertEqual(r.module_of(".github/scripts/ci_queue.py"), "ci-automation")
        self.assertEqual(r.classify("antt/tools/par-tests/par_tests.py"), "tooling")
        self.assertEqual(r.classify("README.md"), "docs")
        self.assertEqual(r.classify("antt/crates/antt-lsp/src/position.rs"), "production")

    def test_a_patched_vendored_file_is_ours(self):
        with mock.patch.object(r, "PATCHED", ["antt/third_party/x/*.antt"]):
            self.assertEqual(r.classify("antt/third_party/x/a.antt"), "production")
            self.assertEqual(r.module_of("antt/third_party/x/a.antt"), "patched-vendored")
            self.assertEqual(r.classify("antt/third_party/x/a.rs"), "vendored")

    def test_modules(self):
        self.assertEqual(r.module_of("antt/crates/antt-lsp/src/position.rs"), "antt-crate-antt-lsp")
        self.assertEqual(r.module_of("rattle/compiler/x.rs"), "rattle-compiler")
        self.assertEqual(r.module_of("antt/Cargo.toml"), "build-manifests")


class CheckMode(unittest.TestCase):
    def test_check_fails_on_a_stale_file_and_passes_on_a_fresh_one(self):
        with tempfile.TemporaryDirectory() as d:
            out = pathlib.Path(d) / "REDTEST-CHECKLIST.yaml"
            with mock.patch.object(r, "OUT", out), mock.patch.object(r, "render", lambda: "fresh\n"):
                out.write_text("stale\n")
                self.assertEqual(r.main(["x", "--check"]), 1)
                self.assertEqual(r.main(["x"]), 0)
                self.assertEqual(r.main(["x", "--check"]), 0)

    def test_no_check_is_pass_without_a_receipt(self):
        text = r.render()
        self.assertNotIn("status: Pass", text)
        self.assertIn("pass: 0", text)


if __name__ == "__main__":
    unittest.main()
