# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""list.py RATTLE FOLDER...: writes, as JSON, each `program_test` of the BUILD.bazel files below RATTLE/tests/FOLDER... (for
example `programs library`), and the crates that it names. RATTLE is the folder `rattle/` of the repository. Only the keywords of
`program_test`, `rattle_binary` and `rattle_library` are read, so the files are parsed, not run (as ../std/list.py does).

    {"programs": [{"key", "folder", "name", "root", "status", "output", "input", "arguments", "variables", "ulimits", "signal",
                   "table_space", "tags", "flags", "deps", "targets"}],
     "crates":   {"//library/std": {"name", "folder", "root", "flags", "deps"}, ...}}

`folder` and `root` are relative to RATTLE, `output` and `input` to `folder` (as in ../std/list.py); `deps` are labels, with `//library/core` that every crate has put in.
`flags` are the compiler words that a crate's keywords stand for (`crate_edition`, `crate_features`, `crate_env`,
`debug_assertions`). `arguments` is null for a program that gets the scratch folder, as in `defs.bzl`.
"""
import ast, glob, json, os, re, sys
sys.stdout.reconfigure(encoding="utf-8")

rattle, folders = sys.argv[1], sys.argv[2:]
CORE = "//library/core"


NAMES = {"PANICKED": 132, "OVERFLOWED": 133}  # `defs.bzl`: the statuses of a program that died of SIGILL and SIGTRAP


def literal(node):
    if isinstance(node, ast.Name) and node.id in NAMES:
        return NAMES[node.id]
    try:
        return ast.literal_eval(node)
    except (ValueError, SyntaxError):
        return None


def value(node, env):
    """A keyword's value: a literal, or an expression of the variables of a list comprehension (`name + ".rt"`)."""
    try:
        return eval(compile(ast.Expression(node), "BUILD.bazel", "eval"), {"__builtins__": {}}, dict(NAMES, **env))
    except Exception:
        return None


def calls(build):
    """The `program_test`, `rattle_binary` and `rattle_library` calls of a BUILD.bazel file, with their keywords. A call in a
    list comprehension over a literal list is read once for each element."""
    tree = ast.parse(open(build, encoding="utf-8").read())
    inside = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ListComp) and len(node.generators) == 1 and isinstance(node.elt, ast.Call):
            inside.add(id(node.elt))
            target, items = node.generators[0].target, literal(node.generators[0].iter)
            names = [target.id] if isinstance(target, ast.Name) else [t.id for t in target.elts]
            for item in items or []:
                env = dict(zip(names, [item] if isinstance(target, ast.Name) else item))
                call = node.elt
                if getattr(call.func, "id", "") in ("program_test", "rattle_binary", "rattle_library"):
                    yield call.func.id, {k.arg: value(k.value, env) for k in call.keywords if k.arg}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and id(node) not in inside and getattr(node.func, "id", "") in ("program_test", "rattle_binary", "rattle_library"):
            yield node.func.id, {k.arg: literal(k.value) for k in node.keywords if k.arg}


def label(folder, text):
    if text.startswith(":"):
        return "//" + folder + ":" + text[1:]
    return text


def words(name, given):
    flags = []
    for feature in given.get("crate_features") or []:
        flags += ["--feature", f"{name}/{feature}"]
    if given.get("debug_assertions") is False:
        flags += ["--no-debug-assertions", name]
    if given.get("crate_edition"):
        flags += ["--edition", f"{name}/{given['crate_edition']}"]
    for variable, value in (given.get("crate_env") or {}).items():
        flags += ["--env", f"{name}/{variable}={value}"]
    return flags


def root_of(folder, given, stem):
    if given.get("root"):
        return folder + "/" + given["root"]
    for extension in ("rs", "rt"):
        if os.path.exists(os.path.join(rattle, folder, f"{stem}.{extension}")):
            return f"{folder}/{stem}.{extension}"
    return f"{folder}/{stem}.rt"


def targets_of(root):
    """The targets that the program's root file says it is for (`#![targets("x86_64-linux")]`), or null if it says none."""
    found = re.search(r'#!\[targets\(([^)]*)\)\]', open(os.path.join(rattle, root), encoding="utf-8").read())
    return re.findall(r'"([^"]*)"', found.group(1)) if found else None


crates, programs = {}, []
for top in ("library", "tests"):
    for build in sorted(glob.glob(os.path.join(rattle, top, "**", "BUILD.bazel"), recursive=True)):
        folder = os.path.relpath(os.path.dirname(build), rattle).replace("\\", "/")
        for kind, given in calls(build):
            if kind == "rattle_library":
                name = given["name"]
                deps = ([] if given.get("uses_core") is False else [CORE]) + [label(folder, d) for d in given.get("deps") or []]
                crates[f"//{folder}"] = {"name": name, "folder": folder, "root": root_of(folder, given, "src/lib"),
                                         "flags": words(name, given), "deps": deps}
for top in folders:
    for build in sorted(glob.glob(os.path.join(rattle, "tests", top, "**", "BUILD.bazel"), recursive=True)):
        folder = os.path.relpath(os.path.dirname(build), rattle).replace("\\", "/")
        for kind, given in calls(build):
            if kind != "program_test":
                continue
            name = given.get("name")
            if name is None:  # built by a loop of the BUILD file: not listed
                print("not listed:", folder, file=sys.stderr)
                continue
            deps = [CORE] + [label(folder, d) for d in given.get("deps") or []]
            where = folder.removeprefix("tests/").replace("/", "_")
            output = given.get("output")
            input_file = given.get("input")
            programs.append({
                # `name.v3` and the like are the same crate, built another way: the crate is called what comes before the dot.
                "key": where + "__" + name, "folder": folder, "name": name.partition(".")[0], "root": root_of(folder, given, "src/main"),
                "status": given.get("status", 0),
                "output": output, "input": input_file,
                "arguments": given.get("arguments"), "variables": given.get("variables") or {},
                "ulimits": given.get("ulimits", ["-s 8192"]), "signal": given.get("signal"),
                "table_space": given.get("table_space"),
                "tags": [t for t in ("loopback", "processor", "cc_deps", "rust_deps") if t in given],
                "flags": words(name, given), "deps": deps,
                "targets": targets_of(root_of(folder, given, "src/main")),
            })
json.dump({"programs": programs, "crates": crates}, sys.stdout, indent=1)
print()
