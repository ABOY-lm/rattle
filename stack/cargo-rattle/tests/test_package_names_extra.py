# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""More tests for package names with `-` and `_` (issue 13), on top of test_package_names.py.

The rules, each with a test below:

  form        lowercase ASCII letters and digits, starting with a letter, `-` and `_` between parts
  crate       the package's own crate is its name with each `-` written as `_` (`my-app` is `my_app` in code)
  apart       two names that differ only in `-` and `_` are one name: no manifest, lock, vendor folder, index
              or `requires` holds both, and one never stands in for the other
  crates      a crate has `_` and no `-`, and starts with its package's crate name
  renames     `package = "..."` of Cargo is refused: a crate is known by its name alone
  paths       a name never becomes a path or an option without these rules (no leading `-`, no capital,
              no device name of Windows, no other script, no newline at the end)

The index side (`check_new_name`, `check_version_record`) passes the same vectors as crate_index.py.
The compiler is the stand-in of test_build.py. Run: python3 -m unittest discover -s tests -v
"""

import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

from test_build import Base, STD, write
from test_cargo_rattle import _cwd, cargo_rattle, run_cargo_rattle
from test_metadata import write_program


def package_folder(root, name, version="0.1.0", crates=None):
    """A package folder with a manifest and a library, named as the manifest says."""
    folder = Path(root) / name
    crate = name.replace("-", "_")
    manifest = {"name": name, "version": version,
                "crates": crates if crates is not None else {crate: {"path": ".", "deps": ["std"]}}}
    write(folder / "Rattle.json", json.dumps(manifest))
    write(folder / "src" / "lib.rt", "pub fn f() {}\n")
    return folder


class Form(unittest.TestCase):
    GOOD = ("a", "tiny", "my-app", "my_app", "tokio-util", "rand_core", "serde_json", "a1", "a-1", "x86-64",
            "a-b-c", "a_b-c", "rattle-json")
    BAD = ("", "Tiny", "TINY-text", "my-App", "2fast", "-x", "_x", "a b", "a.b", "a/b", "a\\b", "..", "a\n", "my-app\n", "\u00e4b", "a\u2010b",
           "\uff41b", "a\u0430b", "a\u0660", "a-\u0661")

    def test_names_of_cargo_with_lowercase_letters_are_names(self):
        for name in self.GOOD:
            with self.subTest(name=name):
                self.assertIsNone(cargo_rattle.package_name_problem(name))
                self.assertTrue(cargo_rattle._NAME_OK.match(name))
                self.assertTrue(cargo_rattle._INDEX_NAME.fullmatch(name))

    def test_what_cargo_takes_and_a_file_name_cannot_have_is_refused(self):
        for name in self.BAD:
            with self.subTest(name=name):
                self.assertFalse(cargo_rattle._NAME_OK.match(name))
                self.assertFalse(cargo_rattle._INDEX_NAME.fullmatch(name))
                self.assertIn("is not a package name", cargo_rattle.package_name_problem(name))

    def test_a_name_that_is_a_crate_of_the_library_or_a_device_of_windows_is_refused(self):
        for name in ("std", "core", "alloc", "con", "nul", "aux", "com1", "lpt9"):
            with self.subTest(name=name):
                self.assertIsNotNone(cargo_rattle.package_name_problem(name))

    def test_the_crate_of_a_name_has_underscores(self):
        self.assertEqual(cargo_rattle.crate_name_for("tokio-util"), "tokio_util")
        self.assertEqual(cargo_rattle.crate_name_for("rand_core"), "rand_core")
        self.assertEqual(cargo_rattle.crate_name_for("a-b_c-d"), "a_b_c_d")
        for name in self.GOOD:
            self.assertRegex(cargo_rattle.crate_name_for(name), r"[a-z][a-z0-9_]*\Z")


class New(Base):
    def test_a_dash_and_an_underscore_both_make_a_package_whose_crate_has_an_underscore(self):
        for given in ("my-app", "my_app"):
            with self.subTest(given=given):
                code, _, err = self.run_in(self.work, "new", given)
                self.assertEqual(code, 0, err)
                manifest = json.loads((self.work / given / "Rattle.json").read_text(encoding="utf-8"))
                self.assertEqual(manifest, {"name": given, "version": "0.1.0",
                                            "crates": {"my_app": {"path": ".", "deps": ["std"]}}})

    def test_the_package_with_a_dash_builds_as_the_crate_with_an_underscore(self):
        self.run_in(self.work, "new", "my-app")
        folder = self.work / "my-app"
        code, _, err = self.run_in(folder, "build", "--compiler", str(self.compiler))
        self.assertEqual(code, 0, err)
        command, = self.fake.commands("build")
        self.assertEqual(command[command.index("--crate-name") + 1], "my_app")
        self.assertTrue(any(p.name == "my_app" for p in (folder / "target").rglob("*")),
                        "the program's file is named by its crate")

    def test_a_library_with_a_dash_is_a_crate_with_an_underscore_for_the_compiler(self):
        self.run_in(self.work, "new", "tokio-util", "--lib")
        code, _, err = self.run_in(self.work / "tokio-util", "check", "--compiler", str(self.compiler))
        self.assertEqual(code, 0, err)
        names = [c[c.index("--crate-name") + 1] for c in self.fake.commands("interface")]
        self.assertEqual(names, ["tokio_util"])

    def test_the_folder_may_name_the_package_with_a_dash_and_init_does_too(self):
        folder = self.work / "some-lib"
        folder.mkdir()
        code, _, err = self.run_in(folder, "init", "--lib")
        self.assertEqual(code, 0, err)
        manifest = json.loads((folder / "Rattle.json").read_text(encoding="utf-8"))
        self.assertEqual((manifest["name"], list(manifest["crates"])), ("some-lib", ["some_lib"]))

    def test_a_bad_name_says_what_a_name_is_and_what_to_try(self):
        for given, hint in (("Tokio-Util", "tokio-util"), ("my app", "my-app")):
            with self.subTest(given=given):
                code, _, err = self.run_in(self.work, "new", "--name", given, "x" + str(len(given)))
                self.assertEqual(code, 1)
                self.assertIn("is not a package name", err)
                if hint:
                    self.assertIn("try `%s`" % hint, err)
        self.assertEqual(sorted(p.name for p in self.work.iterdir()), [])

    def test_a_name_that_is_a_device_of_windows_is_refused_on_every_system(self):
        code, _, err = self.run_in(self.work, "new", "--name", "nul", "x")
        self.assertEqual(code, 1)
        self.assertIn("device", err)


class Apart(Base):
    """`a-b` and `a_b` are one crate name, so no list may hold both."""

    def program(self, packages, **more):
        folder = self.work / "prog"
        for name in packages:
            package_folder(self.work, name)
        manifest = {"name": "prog", "version": "0.1.0",
                    "crates": {"prog": {"path": ".", "deps": ["std"] + sorted({n.replace("-", "_") for n in packages})}},
                    "packages": {name: {"version": "0.1.0", "path": "../" + name} for name in packages}}
        manifest.update(more)
        write(folder / "Rattle.json", json.dumps(manifest))
        write(folder / "src" / "main.rt", "fn main() {}\n")
        return folder

    def refused(self, code, err, a="a-b", b="a_b"):
        self.assertEqual(code, 1, err)
        self.assertIn("`%s`" % a.replace("-", "_"), err)
        self.assertIn(a, err)
        self.assertIn(b, err)
        self.assertIn("normalize to the crate name", err)

    def test_one_package_alone_builds_with_either_spelling(self):
        for name in ("a-b", "a_b"):
            with self.subTest(name=name):
                folder = self.program([name])
                shutil.rmtree(folder / "target", ignore_errors=True)
                code, _, err = self.run_in(folder, "build", "--compiler", str(self.compiler))
                self.assertEqual(code, 0, err)
                words = [w for c, _ in self.fake.calls for w in c]
                self.assertTrue(any(w.startswith("a_b=") for w in words), words)
                self.assertFalse(any(w.startswith("a-b") for w in words), words)
                self.fake.calls.clear()

    def test_a_program_that_lists_both_spellings_is_refused_by_a_build(self):
        folder = self.program(["a-b", "a_b"])
        code, _, err = self.run_in(folder, "build", "--compiler", str(self.compiler))
        self.refused(code, err)
        self.assertEqual(self.fake.calls, [])

    def test_the_program_itself_and_a_package_may_not_differ_only_in_a_dash(self):
        folder = self.program(["my-app"], name="my_app")
        code, _, err = self.run_in(folder, "build", "--compiler", str(self.compiler))
        self.refused(code, err, "my-app", "my_app")

    def test_metadata_tree_and_lock_refuse_both_spellings_too(self):
        folder = self.program(["a-b", "a_b"])
        for command in ("metadata", "tree", "lock"):
            with self.subTest(command=command):
                code, _, err = self.run_in(folder, command)
                self.refused(code, err)
        self.assertFalse((folder / "Rattle.lock.json").exists())

    def test_a_lock_file_that_holds_both_is_refused_and_not_used(self):
        folder = self.program(["a-b"])
        code, _, err = self.run_in(folder, "lock")
        self.assertEqual(code, 0, err)
        lock = json.loads((folder / "Rattle.lock.json").read_text(encoding="utf-8"))
        lock["packages"].append(dict(lock["packages"][0], name="a_b"))
        (folder / "Rattle.lock.json").write_text(json.dumps(lock), encoding="utf-8")
        for command in (["lock", "--locked"], ["vendor", "--locked"], ["update"]):
            with self.subTest(command=command):
                code, _, err = self.run_in(folder, *command)
                self.refused(code, err)

    def test_the_lock_keeps_each_name_as_written(self):
        folder = self.program(["tokio-util", "rand_core"])
        code, _, err = self.run_in(folder, "lock")
        self.assertEqual(code, 0, err)
        lock = json.loads((folder / "Rattle.lock.json").read_text(encoding="utf-8"))
        self.assertEqual([p["name"] for p in lock["packages"]], ["rand_core", "tokio-util"])
        code, _, err = self.run_in(folder, "lock", "--locked")
        self.assertEqual(code, 0, err)

    def test_add_refuses_the_other_spelling_and_writes_nothing(self):
        folder = self.program(["a-b"])
        package_folder(self.work, "a_b")
        before = (folder / "Rattle.json").read_bytes()
        code, _, err = self.run_in(folder, "add", "--path", "../a_b")
        self.refused(code, err)
        self.assertEqual((folder / "Rattle.json").read_bytes(), before)

    def test_add_takes_the_same_spelling_again_as_a_replacement(self):
        folder = self.program(["a-b"])
        code, _, err = self.run_in(folder, "add", "--path", "../a-b")
        self.assertEqual(code, 0, err)

    def test_vendor_refuses_both_spellings(self):
        folder = self.program(["a-b", "a_b"])
        code, _, err = self.run_in(folder, "vendor")
        self.refused(code, err)
        self.assertFalse((folder / "vendor").exists())

    def test_a_workspace_that_lists_both_in_different_members_is_refused(self):
        root = self.work / "ws"
        for member, name in (("m1", "a-b"), ("m2", "a_b")):
            package_folder(self.work, name)
            write(root / member / "Rattle.json", json.dumps({
                "name": member, "version": "0.1.0", "crates": {member: {"path": ".", "deps": ["std"]}},
                "packages": {name: {"version": "0.1.0", "path": "../../" + name}}}))
            write(root / member / "src" / "lib.rt", "pub fn f() {}\n")
        write(root / "Rattle.json", json.dumps({"workspace": {"members": ["m1", "m2"]}}))
        code, _, err = self.run_in(root, "metadata")
        self.refused(code, err)

    def test_two_packages_cannot_share_a_crate_when_they_are_different_names(self):
        """`a` may have the crate `a_b` (a name and `_` and more), and `a-b` has it as its own:
        two packages with one crate are refused by name, whoever was first."""
        write(self.work / "a" / "Rattle.json", json.dumps({
            "name": "a", "version": "0.1.0", "crates": {"a_b": {"path": ".", "deps": ["std"]}}}))
        write(self.work / "a" / "src" / "lib.rt", "pub fn f() {}\n")
        folder = self.program(["a-b"])
        manifest = json.loads((folder / "Rattle.json").read_text(encoding="utf-8"))
        manifest["packages"]["a"] = {"version": "0.1.0", "path": "../a"}
        write(folder / "Rattle.json", json.dumps(manifest))
        code, _, err = self.run_in(folder, "build", "--compiler", str(self.compiler))
        self.assertEqual(code, 1, err)
        self.assertIn("two crates are named `a_b`", err)

    def test_what_is_a_dash_in_a_crate_is_refused_with_the_name_to_write(self):
        folder = self.program(["a-b"])
        manifest = json.loads((self.work / "a-b" / "Rattle.json").read_text(encoding="utf-8"))
        manifest["crates"] = {"a-b": {"path": ".", "deps": ["std"]}}
        write(self.work / "a-b" / "Rattle.json", json.dumps(manifest))
        code, _, err = self.run_in(folder, "build", "--compiler", str(self.compiler))
        self.assertEqual(code, 1, err)
        self.assertIn("`a-b`", err)

    def test_package_as_in_cargo_is_refused_and_says_why(self):
        folder = self.program(["a-b"])
        manifest = json.loads((folder / "Rattle.json").read_text(encoding="utf-8"))
        manifest["packages"]["other"] = dict(manifest["packages"]["a-b"], package="a-b")
        write(folder / "Rattle.json", json.dumps(manifest))
        code, _, err = self.run_in(folder, "build", "--compiler", str(self.compiler))
        self.assertEqual(code, 1, err)
        self.assertIn("`package`", err)
        self.assertIn("known by its name alone", err)


class Paths(Base):
    """A name is a folder name (`target/packages/NAME-VERSION`, `vendor/NAME`) and an argument."""

    def test_a_name_that_could_leave_the_folder_or_start_an_option_is_not_taken_from_a_manifest(self):
        for name in ("../escape", "-x", "a/b", "A-B", "con", "a\n", "a b", ".."):
            with self.subTest(name=name):
                folder = self.work / "prog"
                write(folder / "Rattle.json", json.dumps({
                    "name": "prog", "version": "0.1.0", "crates": {"prog": {"path": ".", "deps": ["std"]}},
                    "packages": {name: {"version": "0.1.0", "url": "https://example.org/x.zip", "sha256": "0" * 64}}}))
                write(folder / "src" / "main.rt", "fn main() {}\n")
                code, _, err = self.run_in(folder, "build", "--compiler", str(self.compiler))
                self.assertEqual(code, 1, err)
                self.assertEqual(self.fake.calls, [])
                self.assertFalse((self.work / "escape").exists())
                self.assertFalse((folder / "target" / "packages").exists())

    def test_a_crate_that_starts_an_option_or_is_a_device_is_refused(self):
        for crate in ("-x", "--crate-name", "_x", "Aa", "con", "nul", "a\n", "a b"):
            with self.subTest(crate=crate):
                folder = self.work / "prog"
                write(folder / "Rattle.json", json.dumps({
                    "name": "prog", "version": "0.1.0", "crates": {crate: {"path": ".", "deps": ["std"]}}}))
                write(folder / "src" / "main.rt", "fn main() {}\n")
                code, _, err = self.run_in(folder, "build", "--compiler", str(self.compiler))
                self.assertEqual(code, 1, err)
                self.assertEqual(self.fake.calls, [])

    def test_names_that_differ_only_in_case_are_not_names(self):
        """A system that ignores case would make one folder of `tiny-text` and `Tiny-Text`."""
        for name in ("Tiny-Text", "TINY-TEXT", "tiny-Text"):
            self.assertIsNotNone(cargo_rattle.package_name_problem(name))

    def test_a_package_with_a_dash_in_the_cache_folder_and_a_version_that_cannot_hide_in_it(self):
        """`NAME-VERSION` splits at the last dash because a version has three numbers: `a-1` at 0.0.1 and
        `a` at `1-0.0.1` would be one folder otherwise."""
        entry = {"version": "1-0.0.1", "url": "https://example.org/a.zip", "sha256": "0" * 64}
        folder = self.work / "prog"
        write(folder / "Rattle.json", json.dumps({
            "name": "prog", "version": "0.1.0", "crates": {"prog": {"path": ".", "deps": ["std"]}},
            "packages": {"a": entry}}))
        write(folder / "src" / "main.rt", "fn main() {}\n")
        code, _, err = self.run_in(folder, "build", "--compiler", str(self.compiler))
        self.assertEqual(code, 1, err)
        self.assertIn("three numbers", err)

    def test_a_dashed_package_from_an_archive_goes_to_its_own_folder_and_builds(self):
        archive = self.tmp / "tokio-util-1.2.3.zip"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("tokio-util-1.2.3/Rattle.json", json.dumps({
                "name": "tokio-util", "version": "1.2.3",
                "crates": {"tokio_util": {"path": ".", "deps": ["std"]}}}))
            z.writestr("tokio-util-1.2.3/src/lib.rt", "pub fn f() {}\n")
        import hashlib
        folder = self.work / "prog"
        write(folder / "Rattle.json", json.dumps({
            "name": "prog", "version": "0.1.0", "crates": {"prog": {"path": ".", "deps": ["std", "tokio_util"]}},
            "packages": {"tokio-util": {"version": "1.2.3", "url": archive.as_uri(),
                                        "sha256": hashlib.sha256(archive.read_bytes()).hexdigest()}}}))
        write(folder / "src" / "main.rt", "fn main() {}\n")
        code, _, err = self.run_in(folder, "build", "--compiler", str(self.compiler))
        self.assertEqual(code, 0, err)
        self.assertTrue((folder / "target" / "packages" / "tokio-util-1.2.3" / "Rattle.json").is_file())
        build, = self.fake.commands("build")
        self.assertEqual(build[build.index("--crate-name") + 1], "prog")
        self.assertTrue(any(a.startswith("tokio_util=") for a in build), build)
        self.assertFalse(any(a.startswith("tokio-util") for a in build), build)


class Pack(unittest.TestCase):
    def make(self, root, name, toml_name=None, crates=()):
        folder = Path(root) / name
        write(folder / "rattle.toml", '[package]\nname = "%s"\nversion = "0.1.0"\n' % (toml_name or name))
        write(folder / "BUILD.bazel", "".join('rattle_library(name = "%s")\n' % c for c in crates))
        return folder

    def test_a_manifest_with_a_dashed_name_and_its_crate_packs_to_a_dashed_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = package_folder(directory, "tokio-util")
            with _cwd(directory):
                archive, manifest, _ = cargo_rattle.pack_folder(folder)
            self.assertEqual(archive.name, "tokio-util-0.1.0.zip")
            self.assertEqual(list(manifest["crates"]), ["tokio_util"])
            with zipfile.ZipFile(Path(directory) / archive.name) as z:
                self.assertIn("tokio-util-0.1.0/Rattle.json", z.namelist())

    def test_a_repo_that_was_named_by_its_crate_still_is(self):
        """`rattle-json` with a crate `json` packed as `json` before dashes were names, and still does."""
        with tempfile.TemporaryDirectory() as directory:
            folder = self.make(directory, "rattle-json", crates=("json",))
            with _cwd(directory):
                archive, manifest, synthesised = cargo_rattle.pack_folder(folder)
            self.assertEqual((manifest["name"], list(manifest["crates"]), synthesised),
                             ("json", ["json"], True))

    def test_a_repo_whose_crates_fit_its_dashed_name_is_named_by_it(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = self.make(directory, "rattle-json", crates=("rattle_json", "rattle_json_more"))
            with _cwd(directory):
                archive, manifest, _ = cargo_rattle.pack_folder(folder)
            self.assertEqual(manifest["name"], "rattle-json")

    def test_a_name_that_is_no_name_is_refused_before_a_file_is_written(self):
        for name in ("A-b", "-a"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                folder = package_folder(directory, "ok")
                write(folder / "Rattle.json", json.dumps({"name": name, "version": "0.1.0",
                                                          "crates": {"ok": {"path": "."}}}))
                with _cwd(directory):
                    code, _, err = run_cargo_rattle("pack", str(folder))
                self.assertEqual(code, 1)
                self.assertIn("not a package name", err)
                self.assertEqual([p.name for p in Path(directory).glob("*.zip")], [])


class Index(unittest.TestCase):
    """The index rules, as `crate_index.py` has them (its vectors are the same files)."""

    def test_a_run_of_separators_or_one_at_the_end_does_not_make_another_name(self):
        for new, there in (("a--b", "a-b"), ("a_-b", "a_b"), ("abc-", "abc"), ("abc", "abc_")):
            with self.subTest(new=new):
                self.assertEqual(self.refusal(cargo_rattle.check_new_name, new, [there], []),
                                 "name-confusable")

    def record(self, name="tokio-util", crates=("tokio_util",), requires=None):
        return {"t": "version", "vers": "0.1.0", "url": "https://github.com/x/y/releases/download/v0.1.0/y.zip",
                "sha256": "0" * 64, "size": 9000, "crates": list(crates), "requires": requires or {},
                "license": "MIT"}

    def refusal(self, call, *args):
        with self.assertRaises(cargo_rattle.Refusal) as caught:
            call(*args)
        return caught.exception.code

    def test_a_name_with_a_dash_or_an_underscore_is_a_new_name(self):
        for name in ("tokio-util", "rand_core", "serde_json"):
            self.assertIsNone(cargo_rattle.check_new_name(name, ["tiny"], []))

    def test_a_new_name_that_differs_only_in_dash_and_underscore_is_confusable(self):
        self.assertEqual(self.refusal(cargo_rattle.check_new_name, "tokio_util", ["tokio-util"], []),
                         "name-confusable")
        self.assertEqual(self.refusal(cargo_rattle.check_new_name, "tokio-util", ["tokio_util"], []),
                         "name-confusable")
        self.assertEqual(self.refusal(cargo_rattle.check_new_name, "tokio-util", [], ["tokio_util"]),
                         "name-confusable")

    def test_a_new_name_of_the_wrong_form_is_refused(self):
        for name in ("Tokio-util", "-tokio", "_tokio", "tokio\n", "a-b" * 20):
            self.assertEqual(self.refusal(cargo_rattle.check_new_name, name, [], []), "name-form", name)

    def test_a_dashed_package_has_crates_with_underscores(self):
        cargo_rattle.check_version_record(self.record(crates=["tokio_util", "tokio_util_more"]), "tokio-util")
        cargo_rattle.check_version_record(self.record("tokio_util", crates=["tokio_util"]), "tokio_util")
        for crates in (["tokio-util"], ["tokio"], ["tokio_util_more-x"], ["other"]):
            self.assertEqual(self.refusal(cargo_rattle.check_version_record, self.record(crates=crates),
                                          "tokio-util"), "crates-form", crates)

    def test_requires_may_not_name_one_crate_twice_or_the_package_itself_by_its_other_spelling(self):
        self.assertEqual(self.refusal(cargo_rattle.check_version_record, self.record(
            requires={"as-ci": "0.1.0", "as_ci": "0.1.0"}), "tokio-util"), "requires-form")
        self.assertEqual(self.refusal(cargo_rattle.check_version_record, self.record(
            requires={"tokio_util": "0.1.0"}), "tokio-util"), "requires-form")
        cargo_rattle.check_version_record(self.record(requires={"as-ci": "0.1.0"}), "tokio-util")

    def test_a_package_file_is_found_by_its_name_as_written_and_not_by_its_other_spelling(self):
        self.assertEqual(cargo_rattle.package_path("tokio-util"), "packages/to/tokio-util.json")
        self.assertEqual(cargo_rattle.package_path("tokio_util"), "packages/to/tokio_util.json")
        self.assertNotEqual(cargo_rattle.package_path("tokio-util"), cargo_rattle.package_path("tokio_util"))


if __name__ == "__main__":
    unittest.main()
