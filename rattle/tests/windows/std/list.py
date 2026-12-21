# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""list.py TESTS: writes, as JSON, each `program_test` of the BUILD.bazel files below TESTS (library/std/tests): its folder, name, root
file, the status it must end with, and the file of the output that it must print (null for none), its table space and its `ulimit` options. Only these keys are read, so
the file is parsed, not run."""
import ast, glob, json, os, sys

tests = sys.argv[1]
programs = []
for build in sorted(glob.glob(tests + "/**/BUILD.bazel", recursive=True)):
    folder = os.path.dirname(build)
    for node in ast.walk(ast.parse(open(build, encoding="utf-8").read())):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "program_test":
            given = {k.arg: ast.literal_eval(k.value) for k in node.keywords if k.arg}
            where = os.path.relpath(folder, tests).replace("\\", "/")
            root = given.get("root") or ("src/main.rt" if os.path.exists(folder + "/src/main.rt") else "src/main.rs")
            programs.append({
                "folder": where, "name": given["name"], "root": root, "status": given.get("status", 0),
                "output": given.get("output"), "table_space": given.get("table_space"),
                "ulimits": given.get("ulimits", []), "key": where.replace("/", "_") + "__" + given["name"],
            })
json.dump(programs, sys.stdout, indent=1)
print()
