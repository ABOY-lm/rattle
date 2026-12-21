#!/usr/bin/env python3
"""Keep MISTAKES.yaml honest: every lesson has a guard that exists.

MISTAKES.yaml has two maps keyed by the same lesson key:

  enforcement: key -> list of refs to the checks that fail if the mistake returns
  lessons:     key -> {cause, prevention, guards}

A ref is one of
  gate:PATH        a script or hook that exists in the tree
  lint:PATH        same
  workflow:PATH::STEP NAME  a workflow file with a step or job of that name
  test:PATH::NAME  a test file that exists and contains NAME
  RT-..., OPT-...  a Redtest or Optimize id, kept as written

Checks (exit 1 on any problem):
  * both maps hold the same keys, and every lesson has cause and prevention;
  * every enforcement ref resolves in the tree;
  * every lesson key named by a `Mistake: KEY` commit trailer in REV_RANGE
    has a lesson. With --add-stubs a missing key gets a stub lesson written
    into MISTAKES.yaml; the stub reads TODO, which itself fails the check
    until someone fills it in, so a cited mistake is never forgotten.

Outside contributors never need a trailer: commits without one are fine.

Usage:
  python3 -B .github/scripts/mistakes.py [--commits REV_RANGE] [--add-stubs]
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

TODO = "TODO"
TRAILER = re.compile(r"^Mistake:\s*([a-z0-9][a-z0-9-]*)\s*$", re.M)
KEY = re.compile(r"^  ([a-z0-9][a-z0-9-]*):\s*$")
FIELD = re.compile(r"^    ([a-z_]+):\s*(.*)$")
NAME = re.compile(r"^ +(?:- )?name:[ \t]*(.+?)[ \t]*$", re.M)  # indented: the workflow's own name is no step
ITEM = re.compile(r"^  - (.+)$")


def parse(text: str) -> tuple[dict[str, list[str]], dict[str, dict[str, str]]]:
    """Read the two maps. The file is plain block YAML written by hand and by
    this script; a tiny reader keeps the check free of third-party modules."""
    enforcement: dict[str, list[str]] = {}
    lessons: dict[str, dict[str, str]] = {}
    section = None
    key = None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line.startswith(" "):
            section = line.split(":", 1)[0]
            key = None
            continue
        m = KEY.match(line)
        if m:
            key = m.group(1)
            if section == "enforcement":
                enforcement[key] = []
            elif section == "lessons":
                lessons[key] = {}
            continue
        if key is None:
            continue
        if section == "enforcement":
            m = ITEM.match(line)
            if m:
                enforcement[key].append(m.group(1).strip().strip("'\""))
        elif section == "lessons":
            m = FIELD.match(line)
            if m:
                lessons[key][m.group(1)] = m.group(2).strip().strip("'\"")
    return enforcement, lessons


def resolve(ref: str, root: Path) -> str | None:
    """Return a problem with one enforcement ref, or None when it resolves."""
    if re.match(r"^(RT|OPT)-[A-Z0-9-]+$", ref):
        return None
    kind, _, rest = ref.partition(":")
    if kind in ("gate", "lint"):
        return None if (root / rest).is_file() else f"{ref}: no such file"
    if kind == "workflow":
        # The file alone proves nothing: the step that checks can be deleted
        # and the workflow stays.
        path, _, name = rest.partition("::")
        if not (root / path).is_file():
            return f"{ref}: no such file"
        if not name:
            return f"{ref}: a workflow ref is workflow:PATH::STEP NAME"
        names = [n.strip("'\"") for n in NAME.findall((root / path).read_text(encoding="utf-8"))]
        return None if name in names else f"{ref}: {path} has no step or job named {name!r}"
    if kind == "test":
        path, sep, name = rest.partition("::")
        if not sep or not name:
            return f"{ref}: a test ref is test:PATH::NAME"
        f = root / path
        if not f.is_file():
            return f"{ref}: no such file"
        if name not in f.read_text(encoding="utf-8", errors="replace"):
            return f"{ref}: {path} has no {name}"
        return None
    return f"{ref}: unknown kind (gate, lint, workflow, test, RT-, OPT-)"


def cited_keys(rev_range: str, root: Path) -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(root), "log", "--format=%B%x00", rev_range],
        check=True, capture_output=True, text=True,
    ).stdout
    keys: list[str] = []
    for body in out.split("\0"):
        for k in TRAILER.findall(body):
            if k not in keys:
                keys.append(k)
    return keys


def stub(key: str) -> tuple[str, str]:
    return (
        f"  {key}:\n  - {TODO}\n",
        f"  {key}:\n    cause: {TODO}\n    prevention: {TODO}\n    guards: [{TODO}]\n",
    )


def add_stubs(text: str, keys: list[str]) -> str:
    """Append a stub enforcement row and lesson for each key at the end of
    its section, leaving every existing line byte for byte."""
    lines = text.splitlines(keepends=True)

    def insert(section: str, block: str) -> None:
        start = next(i for i, l in enumerate(lines) if l.startswith(f"{section}:"))
        if "{}" in lines[start]:
            lines[start] = f"{section}:\n"
        end = start + 1
        while end < len(lines) and (lines[end].startswith(" ") or not lines[end].strip()):
            end += 1
        while end > start + 1 and not lines[end - 1].strip():
            end -= 1
        lines.insert(end, block)

    for key in keys:
        enf, les = stub(key)
        insert("enforcement", enf)
        insert("lessons", les)
    return "".join(lines)


def check(root: Path, rev_range: str | None, write_stubs: bool) -> list[str]:
    path = root / "MISTAKES.yaml"
    text = path.read_text(encoding="utf-8")
    enforcement, lessons = parse(text)
    if rev_range:
        missing = [k for k in cited_keys(rev_range, root) if k not in lessons]
        if missing and write_stubs:
            text = add_stubs(text, missing)
            path.write_text(text, encoding="utf-8")
            enforcement, lessons = parse(text)
            print(f"mistakes: added stub lessons for {', '.join(missing)}; fill them in", file=sys.stderr)
        elif missing:
            return [f"Mistake: {k} is cited by a commit but MISTAKES.yaml has no lesson (run with --add-stubs)" for k in missing]
    problems: list[str] = []
    for k in sorted(set(enforcement) - set(lessons)):
        problems.append(f"{k}: in enforcement but has no lesson")
    for k in sorted(set(lessons) - set(enforcement)):
        problems.append(f"{k}: a lesson with no enforcement refs, so nothing stops it coming back")
    for k, lesson in lessons.items():
        for field in ("cause", "prevention"):
            v = lesson.get(field, "")
            if not v or v == TODO:
                problems.append(f"{k}: {field} is {'missing' if not v else 'still TODO'}")
    for k, refs in enforcement.items():
        if not refs:
            problems.append(f"{k}: no enforcement refs")
        for ref in refs:
            if ref == TODO:
                problems.append(f"{k}: enforcement ref is still TODO")
                continue
            p = resolve(ref, root)
            if p:
                problems.append(f"{k}: {p}")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--commits", help="git rev range whose Mistake: trailers must have lessons")
    ap.add_argument("--add-stubs", action="store_true", help="write a TODO lesson for each missing key")
    ap.add_argument("--root", default=None, help="repository root (default: git toplevel)")
    a = ap.parse_args(argv)
    root = Path(a.root) if a.root else Path(subprocess.run(
        ["git", "rev-parse", "--show-toplevel"], check=True, capture_output=True, text=True).stdout.strip())
    problems = check(root, a.commits, a.add_stubs)
    for p in problems:
        print(f"MISTAKES.yaml: {p}", file=sys.stderr)
    if not problems:
        print("MISTAKES.yaml: every lesson has a guard that exists")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
