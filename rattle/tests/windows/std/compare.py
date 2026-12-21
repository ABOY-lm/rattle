# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""compare.py MANIFEST RESULTS TESTS: compares what run.ps1 saw (RESULTS, its output saved to a file) with what each program test
of TESTS (library/std/tests) asks of its program: the exit status and the exact standard output (the `output` file, empty if none).
Prints one line for each program, then the number that matched. Exits 1 if any differs in a way that DIFFERENT does not name, or
if a program has no result.

Two programs differ on Windows for a reason of Windows, and each is compared with what it should print there:
  system_dns__messages    a nameserver of /etc/resolv.conf can have a zone that is an interface's name (`fe80::1%lo`). Linux has an
                          interface `lo`, which is number 1; Windows' loopback has another name, so that nameserver is dropped, as for
                          `%no-such`. The test's expected line is that without its first entry.
  system_signals__signals  `Signals::new` needs `signalfd`; Windows has no signals to take. It reports the error and the program
                          ends with 1, before it prints `ready`.
"""
import base64, codecs, json, os, sys
from pathlib import Path

DIFFERENT = {
    "system_dns__messages": (0, lambda text: text.replace(b"[[fe80::1%1]:53, [fe80::2%7]:53]", b"[[fe80::2%7]:53]")),
    "system_signals__signals": (1, lambda text: b""),
}

manifest, results, tests = sys.argv[1:4]
seen = {}
# Windows PowerShell 5.1 redirects with > in UTF-16LE with a BOM. PowerShell 7 uses UTF-8.
data = Path(results).read_bytes()
encoding = "utf-16" if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else "utf-8-sig"
for line in data.decode(encoding).splitlines():
    part = line.split(" ")
    if part[0] == "RESULT":
        seen[part[1]] = (part[2], int(part[3]), base64.b64decode(part[4] if len(part) > 4 else ""))
good = 0
programs = json.load(open(manifest))
for p in programs:
    wanted_status, wanted = p["status"], b""
    if p["output"]:
        wanted = open(os.path.join(tests, p["folder"], p["output"]), "rb").read()
    note = ""
    if p["key"] in DIFFERENT:
        wanted_status, change = DIFFERENT[p["key"]]
        wanted = change(wanted)
        note = " (the Windows difference)"
    if p["key"] not in seen:
        print("FAIL", p["key"], "no result")
        continue
    status, ms, out = seen[p["key"]]
    problems = []
    if status != str(wanted_status):
        problems.append(f"exit {status}, wanted {wanted_status}")
    if out != wanted:
        problems.append(f"output of {len(out)} bytes, wanted {len(wanted)}")
    if problems:
        print("FAIL", p["key"], "; ".join(problems))
    else:
        good += 1
        print("ok  ", p["key"], f"{ms} ms{note}")
print(f"{good} of {len(programs)} programs as they should be")
sys.exit(0 if good == len(programs) else 1)
