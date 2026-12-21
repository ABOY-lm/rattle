#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Run here what CI will run on your pull request, before you open it.

    python3 tools/check.py            # everything your change needs
    python3 tools/check.py --quick    # only the repo checks, a few minutes
    python3 tools/check.py --list     # name the steps, run nothing

It compares your last commit with main, picks the checks that a required CI
job would run for those files, and stops at nothing: every failure is shown in
one go. Commit first: CI sees commits, not your working tree.

When everything passed it prints one ticked line. Put it in the pull request's
description: without it CI starts no long job and nothing merges (pr_box.py).

A step that cannot run on this machine (no Chrome, no bash on Windows) is
printed as NOT RUN. Copy those lines into "What I could not check" in the pull
request; CI runs them. Exit status: 0 passed, 1 failed, 2 could not start.

Standard library only; Python 3.9 or newer on Linux, macOS or Windows.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ".github/scripts"
OURS = "https://github.com/openrattleorg/rattle.git"
UPSTREAM = "https://github.com/anthropics/rattle.git"
PY = [sys.executable, "-B"]
# Their tests need more memory or time than a check before each push should
# take, and no required job runs them.
LONG_TESTS = {"antt", "antt-elab"}


class Step:
    def __init__(self, name, cmd, cwd=".", missing=None):
        self.name, self.cmd, self.cwd, self.missing = name, cmd, cwd, missing


def script(name, *args):
    return PY + [f"{SCRIPTS}/{name}", *args]


def repo_steps(base, upstream):
    """The `repo` job of antt.yml; test_check.py fails when the two differ."""
    lint = None if shutil.which("actionlint") else "actionlint is not installed (github.com/rhysd/actionlint)"
    return [
        Step("workflow files (actionlint)", ["actionlint"], missing=lint),
        Step("paths Windows can check out", script("windows_paths.py")),
        Step("test ports", script("free_ports.py")),
        Step("CODEOWNERS matches MAINTAINERS", script("codeowners.py", "--check")),
        Step("names follow Rust", script("naming.py", "--check")),
        Step("workflow time limits", script("workflow_limits.py", "--check")),
        Step("project YAML templates", script("project_yaml.py", "--check")),
        Step("page assets", script("site_assets.py", "--check")),
        Step("page FAQ", script("site_faq.py")),
        Step("support grid", script("support_matrix.py", "--check")),
        Step("shipped skills", script("skill_models.py")),
        Step("functionality checklist", script("functionality_checklist.py", "--check", "--base", base)),
        Step("Markdown links", script("md_links.py")),
        Step("unit tests of the repo checks", PY + ["-m", "unittest", "discover", "-s", SCRIPTS, "-p", "test_*.py"]),
        Step("FORK-CHANGES.yaml", script("fork_changes.py", upstream or "-"),
             missing=None if upstream else f"{UPSTREAM} could not be fetched"),
        Step("floor documents", script("floor_docs.py")),
        Step("MISTAKES.yaml", script("mistakes.py", "--commits", f"{base}..HEAD")),
        Step("no key or token in a commit", script("no_secrets.py", base, "HEAD")),
    ]


def controls_step():
    return Step("planted CI bugs are caught", script("ci_controls.py"))


def antt_crates(files):
    """The changed members of AnTT's workspace, as (package name)."""
    out = set()
    for f in files:
        m = re.match(r"antt/((?:crates|kernels)/[^/]+|tools/agda2antt)/", f)
        toml = ROOT / "antt" / m[1] / "Cargo.toml" if m else None
        if toml and toml.is_file():
            name = re.search(r'^name\s*=\s*"([^"]+)"', toml.read_text(encoding="utf-8"), re.M)
            if name:
                out.add(name[1])
    return sorted(out)


def antt_steps(files):
    cargo = None if shutil.which("cargo") else "cargo is not installed (rustup.rs)"
    exe = "target/release/antt" + (".exe" if os.name == "nt" else "")
    antt = str(ROOT / "antt" / exe)
    steps = [
        Step("cargo fmt", ["cargo", "fmt", "--all", "--check"], "antt", cargo),
        Step("release build", ["cargo", "build", "--release", "-p", "antt", "-p", "antt-core"], "antt", cargo),
        Step("antt check lib", [antt, "check", "lib"], "antt", cargo),
        Step("first-proof tutorial", PY + [f"../{SCRIPTS}/first_proof.py", exe], "antt", cargo),
    ]
    for crate in antt_crates(files):
        # antt-export and the like build in seconds; the two long ones are named, never run unasked.
        long = f"long; run (cd antt && ./devloop.sh {crate}) if you changed how it behaves" if crate in LONG_TESTS else None
        steps.append(Step(f"cargo test -p {crate}", ["cargo", "test", "-p", crate], "antt", long or cargo))
    return steps


def has_wasm():
    if not shutil.which("rustup"):
        return False
    done = subprocess.run(["rustup", "target", "list", "--installed"], cwd=ROOT, capture_output=True, text=True)
    return "wasm32-unknown-unknown" in done.stdout


def has_chrome():
    return bool(os.environ.get("CHROME")) or any(shutil.which(n) for n in (
        "google-chrome", "chromium", "chromium-browser", "chrome",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))


def stack_steps(files):
    said = subprocess.run(script("stack_scope.py"), cwd=ROOT, input="\n".join(files) + "\n",
                          capture_output=True, text=True, check=True).stdout
    scope = dict(line.split("=", 1) for line in said.splitlines() if "=" in line)
    crates = scope["stack_crates"].split()
    rustc = None if shutil.which("rustc") else "rustc is not installed (rustup.rs)"
    bash = None if shutil.which("bash") else "test.sh needs bash (Git for Windows has one)"
    web = (None if has_wasm() else "run: rustup target add wasm32-unknown-unknown") or \
          (None if has_chrome() else "no Chrome or Chromium found; set CHROME to one")
    steps = [Step("stack crate tests", ["bash", "stack/test.sh"], missing=rustc or bash)]
    if scope["stack_controls"] == "true":
        steps.append(Step("planted stack bugs are caught", PY + ["stack/controls.py", *crates], missing=rustc or bash))
    steps.append(Step("cargo rattle", PY + ["-m", "unittest", "discover", "-s", "stack/cargo-rattle/tests"], missing=rustc))
    for test in ("ui-web/test.py", "ui-web/test_lazy.py", "ui-web/test_stream.py", "app/test.py"):
        steps.append(Step(f"browser: {test}", PY + [f"stack/{test}"], missing=rustc or web))
    return steps


def steps_for(files, base, upstream, quick=False):
    """What a pull request changing `files` must pass."""
    steps = repo_steps(base, upstream)
    if any(f.startswith(".github/") for f in files):
        steps.append(controls_step())
    if quick:
        return steps
    ci = ".github/workflows/antt.yml" in files
    if ci or any(f.startswith("antt/") for f in files):
        steps += antt_steps(files)
    if ci or f"{SCRIPTS}/stack_scope.py" in files or any(f.startswith("stack/") for f in files):
        steps += stack_steps(files)
    return steps


def git(*args, check=True):
    return subprocess.run(["git", *args], cwd=ROOT, check=check, capture_output=True, text=True)


def fetch(url, ref):
    """Fetch main of url as ref, and return ref; None when there is no network."""
    done = git("fetch", "--quiet", "--no-tags", url, f"+refs/heads/main:{ref}", check=False)
    return ref if done.returncode == 0 else None


def run(step):
    start = time.time()
    try:
        done = subprocess.run(step.cmd, cwd=ROOT / step.cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        code, out = done.returncode, done.stdout.decode("utf-8", "replace")
    except OSError as e:
        code, out = 1, str(e)
    return code, out, time.time() - start


def report(steps, runner=None, say=None):
    """Run each step; returns (names that failed, names not run)."""
    runner, say = runner or run, say or print
    failed, skipped = [], []
    for step in steps:
        if step.missing:
            say(f"NOT RUN  {step.name}: {step.missing}")
            skipped.append(step.name)
            continue
        code, out, took = runner(step)
        say(f"{'ok     ' if code == 0 else 'FAILED '}  {step.name} ({took:.0f} s)")
        if code:
            failed.append(step.name)
            say("    " + "\n    ".join(out.rstrip().splitlines()[-40:]))
            say(f"    to run it alone: (cd {step.cwd} && {' '.join(step.cmd)})")
    return failed, skipped


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quick", action="store_true", help="only the repo checks")
    ap.add_argument("--list", action="store_true", help="name the steps, run nothing")
    args = ap.parse_args(argv)
    if git("status", "--porcelain", "--untracked-files=no").stdout.strip():
        print("check: commit your changes first; CI sees commits, not your working tree", file=sys.stderr)
        return 2
    main_ref = fetch(OURS, "refs/check/main")
    if main_ref is None:
        print("check: could not fetch main from GitHub, so what your change is compared with is unknown", file=sys.stderr)
        return 2
    base = git("merge-base", main_ref, "HEAD", check=False).stdout.strip()
    # CI tests your commit merged into today's main, so judge that merge's files.
    tree = git("merge-tree", "--write-tree", "--no-messages", main_ref, "HEAD", check=False)
    if not base or tree.returncode:
        print("check: your branch does not merge cleanly into main; merge main into it first", file=sys.stderr)
        return 1
    files = [f for f in git("diff", "--name-only", "--no-renames", main_ref, tree.stdout.split()[0]).stdout.splitlines() if f]
    steps = steps_for(files, base, fetch(UPSTREAM, "refs/check/upstream"), args.quick)
    if args.list:
        for step in steps:
            print(f"{step.name}: {step.missing or ' '.join(step.cmd)}")
        return 0
    print(f"check: {len(files)} file(s) differ from main, {len(steps)} step(s)")
    behind = git("rev-list", "--count", f"HEAD..{main_ref}").stdout.strip()
    failed, skipped = report(steps)
    head = git("rev-parse", "--short=12", "HEAD").stdout.strip()
    if behind != "0":
        print(f"note: main has {behind} commit(s) your branch lacks; CI tests the two merged")
    if failed:
        print(f"check: FAILED at {head}: {', '.join(failed)}")
        return 1
    if args.quick:
        print(f"check: the quick checks passed at {head}; run it without --quick before you tick the box")
        return 0
    print(f"check: passed at {head}\n\nPut this line under Checklist in the pull request's description:\n")
    print(f"- [x] My checks are green: `tools/check.py` passed at `{head}`")
    if skipped:
        print(f"\nand this under What I could not check:\n\nNot run here: {', '.join(skipped)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
