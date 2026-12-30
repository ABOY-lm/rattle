# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Run with python3 test_compare.py. No Windows host or compiler needed."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
COMPARE = HERE / "compare.py"
DIFFERENCES = HERE.parent / "programs/differences.py"
BUILD = HERE.parent / "programs/build.py"

TOOL_SCRIPT = """import sys
from pathlib import Path
with open("calls", "a", encoding="utf-8") as log:
    print(sys.argv[1], sys.argv[sys.argv.index("--crate-name") + 1], file=log)
Path(sys.argv[sys.argv.index("--output") + 1]).write_bytes(b"ok")
"""


def encode_result(key, status, stdout=b"", ms=5):
    """Format one `RESULT` line matching run.ps1."""
    return f"RESULT {key} {status} {ms} {base64.b64encode(stdout).decode('ascii')} \n"


class Compare(unittest.TestCase):
    def run_compare(self, manifest_items, results_text, diffs_path=None, expected_files=None):
        """Run compare.py in a temporary folder and return the CompletedProcess."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, content in (expected_files or {}).items():
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
            manifest, results = root / "manifest.json", root / "results.txt"
            manifest.write_text(json.dumps(manifest_items), encoding="utf-8")
            results.write_text(results_text, encoding="utf-8")
            cmd = [sys.executable, "-B", str(COMPARE), str(manifest), str(results), str(root)]
            if diffs_path is not None:
                cmd.append(str(diffs_path))
            return subprocess.run(cmd, capture_output=True, text=True)

    def test_duplicate_result(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            manifest, results = root / "manifest.json", root / "results.txt"
            manifest.write_text(json.dumps([dict(key="calls", status=42, output=None)]), encoding="ascii")
            for first, last in [(43, 42), (42, 43), (42, 42)]:
                with self.subTest(first=first, last=last):
                    results.write_text(f"RESULT calls {first} 1  \nRESULT calls {last} 2  \n", encoding="ascii")
                    run = subprocess.run(
                        [sys.executable, COMPARE, manifest, results, root],
                        capture_output=True, text=True)
                    self.assertEqual(run.returncode, 1, run.stderr)
                    self.assertIn("duplicate result for calls", run.stderr)

    def test_redirected_results(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            manifest, results = root / "manifest.json", root / "results.txt"
            manifest.write_text(json.dumps([dict(key="calls", status=42, output=None)]), encoding="ascii")
            for encoding in ("utf-8", "utf-8-sig", "utf-16"):
                for status in (42, 43):
                    with self.subTest(encoding=encoding, status=status):
                        results.write_bytes(f"RESULT calls {status} 1  \r\n".encode(encoding))
                        run = subprocess.run(
                            [sys.executable, COMPARE, manifest, results, root],
                            capture_output=True, text=True)
                        self.assertEqual(run.returncode, int(status != 42), run.stderr)
                        self.assertIn("1 of 1" if status == 42 else "exit 43, wanted 42", run.stdout)

    def test_legacy_known_rejects_fatal_and_empty_failures(self):
        """Legacy KNOWN tuples must fail on build/link failure, timeout, unexpected crash, or empty output."""
        expected = {"vectored.stdout": b"abcd"}
        cases = [
            ("link_failed", dict(key="library_io__vectored", folder=".", name="vectored", status=132,
                                 output="vectored.stdout", build_failed="link_failed"), "", "link_failed"),
            ("build_failed", dict(key="library_io__vectored", folder=".", name="vectored", status=132,
                                  output="vectored.stdout", build_failed="build_failed"), "", "build_failed"),
            ("timeout", dict(key="library_io__vectored", folder=".", name="vectored", status=132,
                             output="vectored.stdout"), encode_result("library_io__vectored", "TIMEOUT"), "timeout"),
            ("crash", dict(key="library_io__vectored", folder=".", name="vectored", status=132,
                           output="vectored.stdout"), encode_result("library_io__vectored", -1073741819), "unexpected crash"),
            ("empty_output", dict(key="library_io__vectored", folder=".", name="vectored", status=132,
                                  output="vectored.stdout"), encode_result("library_io__vectored", -1073741795, b""), "empty output"),
        ]
        for label, entry, result, needle in cases:
            with self.subTest(case=label):
                run = self.run_compare([entry], result, diffs_path=DIFFERENCES, expected_files=expected)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertIn(needle, run.stdout)

        # Non-fatal, non-empty diff with expected panic status still counts as known until exact output is recorded.
        run = self.run_compare(
            [dict(key="library_io__vectored", folder=".", name="vectored", status=132, output="vectored.stdout")],
            encode_result("library_io__vectored", -1073741795, b"ab"),
            diffs_path=DIFFERENCES, expected_files=expected)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("1 known to fail", run.stdout)
        self.assertIn("exact output not yet recorded", run.stdout)

    def test_structured_known_requires_exact_match(self):
        """Structured KNOWN entries accept only the exact recorded status, output/transform, or build_failed."""
        with tempfile.TemporaryDirectory() as folder:
            diffs = Path(folder) / "diffs.py"
            diffs.write_text(
                "STATUS = {132: -1073741795}\n"
                "DIFFERENT = {}\n"
                "KNOWN = {\n"
                "    'exact_out': {'category': 'by design', 'why': 'short read', 'status': -1073741795, 'output': b'ab'},\n"
                "    'exact_transform': {'category': 'test', 'why': 'diff line', 'transform': lambda b: b.replace(b'4', b'2', 1)},\n"
                "    'exact_link': {'category': 'missing', 'why': 'no symbol', 'build_failed': 'link_failed'},\n"
                "}\n",
                encoding="utf-8",
            )
            files = {"a.out": b"abcd", "b.out": b"bytes 4\n"}

            # Exact known difference + passing program succeed.
            ok_manifest = [
                dict(key="exact_out", folder=".", name="exact_out", status=132, output="a.out"),
                dict(key="exact_transform", folder=".", name="exact_transform", status=0, output="b.out"),
                dict(key="exact_link", folder=".", name="exact_link", status=0, output=None, build_failed="link_failed"),
                dict(key="passes", folder=".", name="passes", status=0, output="b.out"),
            ]
            ok_results = (
                encode_result("exact_out", -1073741795, b"ab")
                + encode_result("exact_transform", 0, b"bytes 2\n")
                + encode_result("passes", 0, b"bytes 4\n")
            )
            run = self.run_compare(ok_manifest, ok_results, diffs_path=diffs, expected_files=files)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn("1 of 4 programs as they should be, 3 known to fail, 0 not as they should be", run.stdout)

            # Wrong output, crash, timeout, wrong build_failed, or unexpectedly passing all fail.
            bad_cases = [
                ("wrong_out", [dict(key="exact_out", folder=".", name="exact_out", status=132, output="a.out")],
                 encode_result("exact_out", -1073741795, b"ac")),
                ("crash", [dict(key="exact_out", folder=".", name="exact_out", status=132, output="a.out")],
                 encode_result("exact_out", -1073741819, b"ab")),
                ("timeout", [dict(key="exact_out", folder=".", name="exact_out", status=132, output="a.out")],
                 encode_result("exact_out", "TIMEOUT", b"")),
                ("link_failed_unlisted", [dict(key="exact_out", folder=".", name="exact_out", status=132,
                                               output="a.out", build_failed="link_failed")], ""),
                ("wrong_build_failed", [dict(key="exact_link", folder=".", name="exact_link", status=0,
                                             output=None, build_failed="build_failed")], ""),
                ("passes_but_known", [dict(key="exact_transform", folder=".", name="exact_transform", status=0,
                                           output="b.out")], encode_result("exact_transform", 0, b"bytes 4\n")),
            ]
            for label, manifest, results in bad_cases:
                with self.subTest(case=label):
                    run = self.run_compare(manifest, results, diffs_path=diffs, expected_files=files)
                    self.assertEqual(run.returncode, 1, run.stdout + run.stderr)

    def test_invalid_known_entry_fails_loudly(self):
        """Unknown keys or malformed KNOWN entries must raise an error instead of silently matching."""
        bad_entries = [
            ("unknown keys", "KNOWN = {'x': {'category': 'test', 'why': 'typo', 'stdout': b'ab'}}\n"),
            ("at least one of", "KNOWN = {'x': {'category': 'test', 'why': 'no expectation'}}\n"),
            ("cannot combine", "KNOWN = {'x': {'category': 'test', 'why': 'both', 'build_failed': 'link_failed', 'output': b''}}\n"),
            ("build_failed' or 'link_failed", "KNOWN = {'x': {'category': 'test', 'why': 'bad build', 'build_failed': 'oops'}}\n"),
            ("must be bytes", "KNOWN = {'x': {'category': 'test', 'why': 'str out', 'output': 'ab'}}\n"),
            ("must be callable", "KNOWN = {'x': {'category': 'test', 'why': 'bad fn', 'transform': 123}}\n"),
        ]
        with tempfile.TemporaryDirectory() as folder:
            for expected_msg, content in bad_entries:
                with self.subTest(expected=expected_msg):
                    diffs = Path(folder) / "bad_diffs.py"
                    diffs.write_text(content, encoding="utf-8")
                    run = self.run_compare([dict(key="x", folder=".", name="x", status=0, output=None)],
                                           encode_result("x", 0, b"ab"), diffs_path=diffs)
                    self.assertNotEqual(run.returncode, 0)
                    self.assertIn(expected_msg, run.stderr)


class ProgramBuildCache(unittest.TestCase):
    """Exercise build.py caching on both Windows (.cmd stand-ins) and POSIX (executable scripts)."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for name, text in {
            "library/core/BUILD.bazel": 'rattle_library(name="core", uses_core=False)',
            "library/core/src/lib.rt": "mod one;",
            "library/core/src/one.rt": "",
            "library/std/BUILD.bazel": 'rattle_library(name="std")',
            "library/std/src/lib.rt": "",
            "tests/programs/example/BUILD.bazel": 'program_test(name="example", deps=["//library/std"])',
            "tests/programs/example/src/main.rt": "",
        }.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        if os.name == "nt":
            (self.root / "tool.py").write_text(TOOL_SCRIPT, encoding="utf-8")
            self.compiler = "compiler.cmd"
            self.linker = "linker.cmd"
            wrapper = f'@"{sys.executable}" -B "%~dp0tool.py" %*\r\n'
            for name in (self.compiler, self.linker):
                (self.root / name).write_text(wrapper, encoding="utf-8")
        else:
            self.compiler = "compiler"
            self.linker = "linker"
            script = "#!/usr/bin/env python3\n" + TOOL_SCRIPT
            for name in (self.compiler, self.linker):
                path = self.root / name
                path.write_text(script, encoding="utf-8")
                path.chmod(0o755)

    def build(self, compiler=None, linker=None, rebuild=""):
        calls = self.root / "calls"
        calls.write_text("", encoding="utf-8")
        env = dict(os.environ, REBUILD=rebuild)
        run = subprocess.run(
            [sys.executable, "-B", str(BUILD), compiler or self.compiler, linker or self.linker, ".", "out"],
            cwd=self.root, capture_output=True, text=True, env=env,
        )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("BUILT", run.stdout)
        return calls.read_text(encoding="utf-8").splitlines()

    def test_cache_invalidation_and_reuse(self):
        """No edit reuses cache; source, crate, flag, tool, stamp, and REBUILD=1 changes rebuild."""
        first = self.build()
        self.assertIn("object core", first)
        self.assertIn("object std", first)
        self.assertIn("object example", first)
        # (a) No edit and REBUILD=0 both reuse cached artifacts.
        self.assertEqual(self.build(), [])
        self.assertEqual(self.build(rebuild="0"), [])
        # (b) Program source edit rebuilds only the program.
        (self.root / "tests/programs/example/src/main.rt").write_text("changed", encoding="utf-8")
        self.assertEqual(self.build(), ["object example", "link example"])
        # (c) Lower crate edit rebuilds the crate, dependent crates, and program.
        (self.root / "library/core/src/one.rt").write_text("changed", encoding="utf-8")
        self.assertEqual(self.build(), first)
        # (d) Compiler path change (even identical contents) and flag change rebuild.
        alt_compiler = "compiler_alt.cmd" if os.name == "nt" else "compiler_alt"
        alt_path = self.root / alt_compiler
        alt_path.write_bytes((self.root / self.compiler).read_bytes())
        if os.name != "nt":
            alt_path.chmod(0o755)
        self.assertEqual(self.build(compiler=alt_compiler), first)
        (self.root / "tests/programs/example/BUILD.bazel").write_text(
            'program_test(name="example", deps=["//library/std"], debug_assertions=False)', encoding="utf-8")
        self.assertEqual(self.build(compiler=alt_compiler), ["object example", "link example"])
        # (e) Corrupt or missing stamp rebuilds.
        stamp = self.root / "out/exe/programs_example__example.exe.key"
        stamp.write_bytes(b"corrupt")
        self.assertEqual(self.build(compiler=alt_compiler), ["object example", "link example"])
        stamp.unlink()
        self.assertEqual(self.build(compiler=alt_compiler), ["object example", "link example"])
        # (f) REBUILD=1 forces full rebuild even with valid stamps.
        self.assertEqual(self.build(compiler=alt_compiler, rebuild="1"), first)


if __name__ == "__main__":
    unittest.main()
