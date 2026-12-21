# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""build.py [--linux] [--jobs N] [--only KEY,KEY...] COMPILER LINKER RATTLE OUT: builds each `program_test` of tests/programs and
tests/library for Windows into OUT/exe/KEY.exe, and writes OUT/manifest.json for run.ps1 and ../std/compare.py.

COMPILER is a `rattle`, LINKER the program `link_windows`, RATTLE the folder `rattle/` of the repository. The crates that a program
names are built first, once each, into OUT/crates (`std` for Windows, the others as they are: the way ../build_check.sh does it for the
standard library). A program that does not build or link, or that has no Windows meaning, still has its line in the manifest, with
`skip` or `build_failed`, so that compare.py can say why it has no result.

With --linux, the same programs are built for Linux with `rattle link` (LINKER is not used), run here as `program_test` runs them, and
their results are written to OUT/linux.results in run.ps1's format. compare.py then says whether this harness agrees with Bazel on Linux,
so that a difference on Windows is not a mistake of the harness.
"""
import argparse, base64, concurrent.futures, json, os, shutil, subprocess, subprocess as sp, sys, tempfile, time

ap = argparse.ArgumentParser()
ap.add_argument("--linux", action="store_true")
ap.add_argument("--jobs", type=int, default=12)
ap.add_argument("--only", default="")
ap.add_argument("compiler"); ap.add_argument("linker"); ap.add_argument("rattle"); ap.add_argument("out")
a = ap.parse_args()
here = os.path.dirname(os.path.abspath(__file__))
rattle, out, compiler, linker = (os.path.abspath(p) for p in (a.rattle, a.out, a.compiler, a.linker))
os.makedirs(out, exist_ok=True)
STD = ["core", "global", "os", "access", "heap", "alloc", "std"]
LIBS = ",".join(STD)

listing = json.loads(sp.run([sys.executable, "-B", os.path.join(here, "list.py"), rattle, "programs", "library"], check=True,
                            capture_output=True, text=True, encoding="utf-8").stdout)
crates, programs = listing["crates"], listing["programs"]
if a.only:
    wanted = set(a.only.split(","))
    programs = [p for p in programs if p["key"] in wanted]

# Programs with no meaning on Windows, or that this harness cannot build, with the reason. The folder `tests/programs/linux` is
# the raw system calls of Linux (`syscall` with Linux's numbers), which no Windows call stands for.
SKIPPED = json.load(open(os.path.join(here, "skipped.json"), encoding="utf-8"))


def closure(labels):
    """The crates below `labels`, each after those it uses."""
    order, seen = [], set()

    def visit(label):
        if label in seen:
            return
        seen.add(label)
        for dep in crates[label]["deps"]:
            visit(dep)
        order.append(label)
    for label in labels:
        visit(label)
    return order


def crate_dir(label):
    return os.path.join(out, "crates", label.strip("/").replace("/", "_"))


def options(order):
    words = []
    for label in order:
        words += ["--interface", crate_dir(label) + ".interface", "--codegen-interface", crate_dir(label) + ".codegen-interface"]
    return words


def run(words, log):
    started = time.time()
    done = sp.run(words, capture_output=True, text=True, encoding="utf-8", errors="replace")
    log.append(f"$ {' '.join(words)[:300]}\n{done.stdout}{done.stderr}".strip())
    return done.returncode == 0


def libraries(order):
    return ",".join(STD + [crates[l]["name"] for l in order if l.startswith("//library/") and crates[l]["name"] not in STD])


def build_crate(label, log):
    info = crates[label]
    below = closure(info["deps"])
    target = ["--target", "x86_64-windows"] if (label == "//library/std" and not a.linux) else []
    base = [compiler]
    root = os.path.join(rattle, info["root"])
    names = libraries([label] + below)
    for step in ("interface", "codegen-interface"):
        if not run(base + [step, "--library-crates", names, "--crate-name", info["name"], "--output", f"{crate_dir(label)}.{step}"]
                   + target + info["flags"] + options(below) + [root], log):
            return False
    return run(base + ["object", "--library-crates", names, "--crate-name", info["name"], "--output", crate_dir(label) + ".object",
                       "--baseline"] + target + info["flags"] + options(below) + [root], log)


def build_program(p):
    log = []
    exe = os.path.join(out, "exe", p["key"] + (".lin" if a.linux else ".exe"))
    os.makedirs(os.path.dirname(exe), exist_ok=True)
    if os.path.exists(exe) and not os.environ.get("REBUILD"):  # built by an earlier run
        return "built", ""
    below = closure(p["deps"])
    obj = os.path.join(out, "exe", p["key"] + ".object")
    names = libraries(below)
    root = os.path.join(rattle, p["root"])
    if not run([compiler, "object", "--library-crates", names, "--crate-name", p["name"], "--output", obj, "--baseline"] + p["flags"]
               + options(below) + [root], log):
        return "build_failed", "\n".join(log)
    objects = [obj] + [crate_dir(l) + ".object" for l in below]
    extra = ["--table-space", str(p["table_space"])] if p["table_space"] and not a.linux else []
    if a.linux:
        words = [compiler, "link", "--unproved", "--library-crates", names, "--crate-name", p["name"], "--output", exe] + objects
    else:
        words = [linker, "link", "--unproved", "--target", "x86_64-windows"] + extra + ["--library-crates", names, "--crate-name", p["name"],
                 "--output", exe] + objects
    ok = run(words, log)
    os.remove(obj)
    return ("built" if ok else "link_failed"), "\n".join(log)


def source(p, which):
    """The path of a program's `input` or `output`: a file of its folder, or one that a `genrule` of the folder's BUILD.bazel writes
    (the file is made in OUT/generated, by that rule's `cmd`)."""
    name = p[which]
    path = os.path.join(rattle, p["folder"], name)
    if os.path.exists(path):
        return path
    import ast
    for node in ast.walk(ast.parse(open(os.path.join(rattle, p["folder"], "BUILD.bazel"), encoding="utf-8").read())):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "genrule":
            given = {k.arg: ast.literal_eval(k.value) for k in node.keywords if k.arg}
            if name in given["outs"]:
                folder = os.path.join(out, "generated", p["folder"].replace("/", "_"))
                os.makedirs(folder, exist_ok=True)
                cmd = given["cmd"].replace("$(location %s)" % name, os.path.join(folder, name))
                for other in given["outs"]:
                    cmd = cmd.replace("$(location %s)" % other, os.path.join(folder, other))
                sp.run(["bash", "-c", cmd], check=True)
                return os.path.join(folder, name)
    raise FileNotFoundError(path)


def run_linux(p):
    """What `_run_test` of ../../defs.bzl does, for a program built here."""
    exe = os.path.join(out, "exe", p["key"] + ".lin")
    scratch = tempfile.mkdtemp(prefix="winprogs-")
    args = p["arguments"] if p["arguments"] is not None else [scratch]
    stdin = open(source(p, "input"), "rb") if p["input"] else subprocess.DEVNULL
    limits = [x for x in p["ulimits"]]
    shell = "".join(f"ulimit {l} || exit 99; " for l in limits) + 'exec "$0" "$@"'
    started = time.time()
    try:
        done = sp.run(["sh", "-c", shell, exe] + args, stdin=stdin, capture_output=True, timeout=60, cwd=scratch,
                      env=dict(os.environ, **p["variables"]))
        code = str(done.returncode if done.returncode >= 0 else 128 - done.returncode)
        stdout, stderr = done.stdout, done.stderr
    except sp.TimeoutExpired:
        code, stdout, stderr = "TIMEOUT", b"", b""
    ms = int((time.time() - started) * 1000)
    b = lambda x: base64.b64encode(x).decode()
    return f"RESULT {p['key']} {code} {ms} {b(stdout)} {b(stderr)}"


def main():
    for p in programs:
        if p["targets"] is not None and not any("windows" in t for t in p["targets"]) and p["key"] not in SKIPPED:
            SKIPPED[p["key"]] = "its source says `#![targets(%s)]`: it is for Linux only" % ", ".join('"%s"' % t for t in p["targets"])
    todo = [p for p in programs if p["key"] not in SKIPPED and not p["tags"] in (["cc_deps"], ["rust_deps"]) and
            not {"cc_deps", "rust_deps"} & set(p["tags"])]
    needed = closure([d for p in todo for d in p["deps"]])
    os.makedirs(os.path.join(out, "crates"), exist_ok=True)
    logs = {}
    for label in needed:
        log = []
        if not os.path.exists(crate_dir(label) + ".object") or os.environ.get("REBUILD"):
            if not build_crate(label, log):
                print("FAIL crate", label, "\n".join(log)[-2000:], flush=True)
                sys.exit(1)
            print("built crate", label, flush=True)
    results = {}
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        for p, (state, text) in zip(todo, pool.map(build_program, todo)):
            results[p["key"]] = (state, text)
            print(state.upper().ljust(13), p["key"], flush=True)
    manifest = []
    for p in programs:
        entry = dict(p)
        if p["key"] in SKIPPED:
            entry["skip"] = SKIPPED[p["key"]]
        elif {"cc_deps", "rust_deps"} & set(p["tags"]):
            entry["skip"] = "calls C or Rust code through `cc_deps` or `rust_deps`: needs a C toolchain beside the build"
        else:
            state, text = results[p["key"]]
            if state != "built":
                entry["build_failed"] = state
                os.makedirs(os.path.join(out, "logs"), exist_ok=True)
                open(os.path.join(out, "logs", p["key"] + ".txt"), "w", encoding="utf-8").write(text)
        if "skip" not in entry:
            os.makedirs(os.path.join(out, "inputs"), exist_ok=True)
            if p["input"]:
                shutil.copyfile(source(p, "input"), os.path.join(out, "inputs", p["key"]))
                entry["input_file"] = "inputs\\" + p["key"]
            if p["output"]:
                shutil.copyfile(source(p, "output"), os.path.join(out, "inputs", p["key"] + ".expected"))
                entry["output_file"] = "inputs/" + p["key"] + ".expected"
        manifest.append(entry)
    json.dump(manifest, open(os.path.join(out, "manifest.json"), "w", encoding="utf-8"), indent=1)
    if a.linux:
        built = [p for p in programs if p["key"] in results and results[p["key"]][0] == "built"]
        with concurrent.futures.ThreadPoolExecutor(4) as pool, open(os.path.join(out, "linux.results"), "w") as f:
            for line in pool.map(run_linux, built):
                f.write(line + "\n")


main()
