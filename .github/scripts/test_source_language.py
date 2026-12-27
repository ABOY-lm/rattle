# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""source_language.py: each planted file or line in the wrong language is refused, and upstream's Rust is not."""
import importlib.util
import inspect
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import source_language as S

CONTROLS = Path(__file__).resolve().parents[2] / "stack/controls.py"

BUILT = {"http", "ui"}
GOOD = ["antt/crates/antt/src/lib.rs", "antt/Cargo.toml", "rattle/tests/dialect/unions/src/main.rs",
        "rattle/compiler/driver/src/modules.rt", "rattle/bootstrap/image/Cargo.toml",
        "stack/http/src/lib.rs", "stack/http/src/head.rt", "stack/http/src/read_head.rs",
        "stack/ui-web/examples/counter.rs", "stack/crypto/aead/src/lib.rt", "stack/test.sh"]


def kinds(problems):
    return sorted(p.split(":", 1)[0] for p in problems)


class State(unittest.TestCase):
    def test_upstreams_rust_and_the_stack_of_today_pass(self):
        self.assertEqual(S.state_problems(GOOD, BUILT), [])

    def test_a_rust_file_in_a_new_place_is_refused(self):
        for f in ("tools/fast/src/main.rs", "newthing/lib.rs", ".github/scripts/x.rs", "win-model/a.rs"):
            self.assertEqual(kinds(S.state_problems(GOOD + [f], BUILT)), ["rust-outside"], f)

    def test_cargo_never_builds_the_stack(self):
        for f in ("stack/http/Cargo.toml", "stack/Cargo.lock", "stack/ui/build.rs"):
            self.assertEqual(kinds(S.state_problems(GOOD + [f], BUILT)), ["cargo"], f)

    def test_a_new_cargo_crate_is_refused_and_upstreams_are_not(self):
        self.assertEqual(kinds(S.state_problems(GOOD + ["rattle/tools/new/Cargo.toml"], BUILT)), ["cargo"])
        self.assertEqual(S.state_problems(GOOD + ["antt/crates/new/Cargo.toml", "antt/crates/new/src/lib.rs"], BUILT), [])

    def test_a_crate_that_rattle_would_never_build_is_refused(self):
        for root in ("stack/orm/src/lib.rs", "stack/orm/src/main.rs"):
            self.assertEqual(kinds(S.state_problems(GOOD + [root], BUILT)), ["crate-not-built"], root)
        self.assertEqual(S.state_problems(GOOD + ["stack/orm/src/lib.rs"], BUILT | {"orm"}), [])

    def test_a_rust_file_that_nothing_builds_is_refused(self):
        self.assertEqual(kinds(S.state_problems(GOOD + ["stack/http/benches/speed.rs"], BUILT)), ["not-built"])
        self.assertEqual(S.state_problems(GOOD + ["stack/ui-web/examples/new.rs"], BUILT), [])

    def test_a_module_with_two_files_is_refused(self):
        self.assertEqual(kinds(S.state_problems(GOOD + ["stack/http/src/head.rs"], BUILT)), ["two-files"])
        self.assertEqual(kinds(S.state_problems(GOOD + ["stack/http/src/head/mod.rs"], BUILT)), ["two-files"])

    def test_the_crates_are_read_from_test_sh(self):
        text = 'x\nCRATES=(\n  "no-panic:no_panic:"\n  "ui-state:ui_state:ui"\n)\n  "decoy:not_a_crate:"\n'
        self.assertEqual(S.crates(text), {"no-panic", "ui-state"})
        self.assertEqual(S.crates("no list"), set())


class Delta(unittest.TestCase):
    def test_one_more_test_hidden_from_rattle_is_refused(self):
        old = S.hidden({"stack/ui/src/tests.rs": f"{S.HIDDEN}\nfn a() {{}}\n"})
        more = S.hidden({"stack/ui/src/tests.rs": f"{S.HIDDEN}\nfn a() {{}}\n{S.HIDDEN}\nfn b() {{}}\n"})
        self.assertEqual(kinds(S.delta_problems([], [], old, more)), ["hidden-from-rattle"])
        self.assertEqual(S.delta_problems([], [], old, old), [])
        self.assertEqual(S.delta_problems([], [], more, old), [])

    def test_a_file_of_rattle_is_counted_like_one_of_rust(self):
        self.assertEqual(S.hidden({"stack/ui/src/tests.rs": S.HIDDEN, "stack/ui/src/more.rt": S.HIDDEN,
                                   "stack/ui/README.md": S.HIDDEN}), {"ui": 2})

    def test_every_spelling_of_the_mark_is_counted(self):
        for line in (S.HIDDEN, '#[cfg(all(test, panic = "unwind"))]', '#[cfg(all(unix, panic = "unwind"), )]',
                     '#[cfg(panic="unwind")]', '#[cfg(all(\n    test,\n    panic = "unwind",\n))]', '#![cfg(panic = "unwind")]'):
            self.assertEqual(S.hidden({"stack/ui/src/tests.rs": f"{line}\nfn a() {{}}\n"}), {"ui": 1}, line)
        two = f"{S.HIDDEN} fn a() {{}} {S.HIDDEN} fn b() {{}}\n"
        self.assertEqual(S.hidden({"stack/ui/src/tests.rs": two}), {"ui": 2})
        for line in ('#[cfg(not(panic = "unwind"))]', "#[cfg(test)]", '#[cfg(test)]\nconst A: &str = "unwind";'):
            self.assertEqual(S.hidden({"stack/ui/src/tests.rs": f"{line}\nfn a() {{}}\n"}), {"ui": 0}, line)

    def test_controls_py_and_this_check_find_the_same_marks(self):
        spec = importlib.util.spec_from_file_location("stack_controls", CONTROLS)
        controls = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(controls)
        # What controls.py looks for. When it changes there, HIDES has to follow.
        self.assertIn(r"""r'^ *#\[cfg\((?!not)[^\n]*panic = "unwind"[^\n]*\n(?:""", inspect.getsource(controls.Waiting.left_out))
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "ui/src").mkdir(parents=True)
            (Path(folder) / "rattle.sh").write_text(
                "".join(f"{name}=(\n)\n" for name in ("KNOWN_LIBRARY", "KNOWN_TESTS_DO_NOT_BUILD", "KNOWN_TEST_FAILS")))
            for line in (S.HIDDEN, '#[cfg(all(test, panic = "unwind"))]', '#[cfg(all(unix, panic = "unwind"))]'):
                text = f"{line}\n#[test]\nfn a() {{}}\n"
                (Path(folder) / "ui/src/tests.rs").write_text(text)
                self.assertEqual(controls.Waiting(folder).left_out("ui"), {"a"}, line)
                self.assertEqual(S.hidden({"stack/ui/src/tests.rs": text}), {"ui": 1}, line)

    def test_the_marks_are_read_from_a_commit(self):
        before = os.getcwd()
        with tempfile.TemporaryDirectory() as folder:
            try:
                os.chdir(folder)
                texts = {"stack/ui/src/a.rs": S.HIDDEN + "\n", "stack/ui/src/b.rt": '#[cfg(all(test, panic = "unwind"))]\n',
                         "stack/ui/src/c.rt": "fn c() {}\n"}
                for path, text in texts.items():
                    Path(path).parent.mkdir(parents=True, exist_ok=True)
                    Path(path).write_text(text)
                for args in (["init", "-q"], ["add", "."],
                             ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "a"]):
                    subprocess.run(["git", *args], check=True)
                files, found = S.tree("HEAD")
            finally:
                os.chdir(before)
        self.assertEqual((sorted(files), S.hidden(found)), (sorted(texts), {"ui": 2}))

    def test_a_mark_that_moves_inside_its_crate_is_no_news(self):
        old = S.hidden({"stack/ui/src/tests.rs": S.HIDDEN})
        new = S.hidden({"stack/ui/src/tests/html.rs": S.HIDDEN})
        self.assertEqual(S.delta_problems([], [], old, new), [])

    def test_a_new_crate_may_not_start_with_a_hidden_test(self):
        self.assertEqual(kinds(S.delta_problems([], [], {}, S.hidden({"stack/orm/src/tests.rs": S.HIDDEN}))),
                         ["hidden-from-rattle"])

    def test_a_proved_file_renamed_to_rs_is_refused(self):
        old, new = ["stack/http/src/head.rt"], ["stack/http/src/head.rs"]
        self.assertEqual(kinds(S.delta_problems(old, new, {}, {})), ["contracts-lost"])
        self.assertEqual(S.delta_problems(old, ["stack/http/src/other.rs"], {}, {}), [])
        self.assertEqual(S.delta_problems(["stack/a.rs"], ["stack/a.rt"], {}, {}), [])


class Ban(unittest.TestCase):
    def test_a_crate_whose_root_is_rattle_has_to_be_built_too(self):
        self.assertEqual(kinds(S.state_problems(["stack/new/src/lib.rt"], set())), ["crate-not-built"])
        self.assertEqual(S.state_problems(["stack/db-proofs/src/lib.rt"], set()), [])

    def test_no_new_rust_file_comes_in(self):
        for f in ("stack/http/src/new.rs", "rattle/tests/dialect/new/src/main.rs", "antt/crates/antt/src/new.rs",
                  "stack/ui-web/examples/new.rs", "antt/crates/new/Cargo.toml"):
            self.assertEqual(kinds(S.comes_back(GOOD, GOOD + [f])), ["rust-comes-back"], f)
        self.assertEqual(S.comes_back(GOOD, GOOD + ["stack/http/src/new.rt"]), [])

    def test_no_new_settings_of_a_rust_tool_come_in(self):
        for f in ("tools/fast/Cargo.lock", "rust-toolchain.toml", "rattle/rustfmt.toml", "antt/crates/new/clippy.toml",
                  "antt/crates/new/miri.sh", "rattle/.cargo/config.toml"):
            self.assertEqual(kinds(S.comes_back(GOOD, GOOD + [f])), ["rust-comes-back"], f)
        self.assertEqual(S.comes_back(GOOD, GOOD + ["stack/http/config.toml"]), [])

    def test_a_crate_of_plain_rattle_stays_plain(self):
        old = ["rattle/tools/format/src/main.rt", "stack/http/src/lib.rs", "stack/http/src/head.rt", "rattle/tests/dialect/a/src/main.rt"]
        self.assertEqual(kinds(S.dialect_comes_in(old, [], ["rattle/tools/format/src/new.rt"])), ["dialect-comes-in"])
        self.assertEqual(kinds(S.dialect_comes_in(old, [], ["rattle/tools/format/src/main.rt"])), ["dialect-comes-in"])
        for f in ("stack/http/src/lib.rt", "rattle/tests/dialect/a/src/more.rt", "stack/orm/src/lib.rt"):
            self.assertEqual(S.dialect_comes_in(old, [], [f]), [], f)
        self.assertEqual(S.dialect_comes_in(old, [old[0]], [old[0], "rattle/tools/format/src/new.rt"]), [])

    def test_the_mark_of_the_dialect_is_read_from_a_commit(self):
        before = os.getcwd()
        with tempfile.TemporaryDirectory() as folder:
            try:
                os.chdir(folder)
                Path("a.rt").write_text("// one\n#![dialect(Rust)]\n")
                Path("b.rt").write_text("// #![dialect(Rust)] is not here\n")
                for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "a"]):
                    subprocess.run(["git", *args], check=True)
                self.assertEqual(S.marked("HEAD"), ["a.rt"])
            finally:
                os.chdir(before)

    def test_a_rust_file_that_moves_is_new(self):
        self.assertEqual(kinds(S.comes_back(["stack/a/src/b.rs"], ["stack/a/src/c.rs"])), ["rust-comes-back"])
        self.assertEqual(S.comes_back(["stack/a/src/b.rs"], ["stack/a/src/b.rt"]), [])

    def test_upstreams_files_and_the_open_pull_requests_of_that_day_come_in(self):
        self.assertEqual(S.comes_back(GOOD, GOOD + ["antt/crates/antt/src/new.rs"], ["antt/crates/antt/src/new.rs"]), [])
        self.assertEqual(S.comes_back(GOOD, GOOD + list(S.BEFORE_THE_BAN)), [])


if __name__ == "__main__":
    unittest.main()
