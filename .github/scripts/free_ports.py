#!/usr/bin/env python3
"""Refuse a test that picks a free port by binding port 0 and dropping the listener.

`TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port()` closes
the port as soon as it is read. Whatever is handed that number (a server
program, a second bind) binds it later, and in between any other test running
at the same time can take it. Two servers then share one port and a client
reaches the wrong one: stack/tls's OpenSSL test failed main that way
(MISTAKES.yaml test-port-picked-then-dropped).

Keep the listener and pass it on, or let the server bind port 0 itself and
read back the port it reports. A probe that wants a closed port on purpose
(to see a refused connection) says so with `free-port-probe:` on its own line
or the line above.

Usage: python3 -B .github/scripts/free_ports.py [FILE...]  (default: tracked *.rs)
"""
from __future__ import annotations

import re
import subprocess
import sys

DROPPED = re.compile(r"TcpListener::bind\([^;]*?(?::|,\s*)0\b[^;]*?\)\s*"
                     r"(?:\.unwrap\(\)|\?|\.expect\([^;]*?\))\s*\.local_addr\(\)")
MARK = "free-port-probe:"


# Skip comments and literals as starting points. Match the entire call chain
# before moving on so address literals remain visible to DROPPED.
TOKENS = re.compile(
    r'//[^\n]*|/\*.*?\*/'
    r"""|(?:\bb)?'(?:[^'\\\n\r\t]|\\(?:[nrt\\0'"]|x[0-9a-fA-F]{2}|u\{[0-9a-fA-F_]+\}))'"""
    r'|(?<!\w)[bc]?r(?P<hashes>#*)".*?"(?P=hashes)|"(?:[^"\\]|\\.)*"'
    r'|(?P<dropped>' + DROPPED.pattern + r')', re.DOTALL,
)


def problems(path: str, text: str) -> list[str]:
    found = []
    lines = text.split("\n")
    if "TcpListener::bind" not in text:
        return found
    for match in TOKENS.finditer(text):
        if match["dropped"] is None:
            continue
        number = text.count("\n", 0, match.start()) + 1
        if MARK in lines[number - 1] or (number > 1 and MARK in lines[number - 2]):
            continue
        found.append(f"{path}:{number}: a port picked by a dropped listener; keep the listener "
                     f"or let the server bind port 0 itself (MISTAKES.yaml test-port-picked-then-dropped)")
    return found


def main(argv: list[str]) -> int:
    paths = argv or subprocess.run(["git", "ls-files", "-z", "*.rs"], capture_output=True, check=True,
                                   text=True).stdout.split("\0")
    found = []
    for path in filter(None, paths):
        try:
            with open(path, encoding="utf-8", errors="replace") as source:
                text = source.read()
        except FileNotFoundError:
            continue
        found += problems(path, text)
    for line in found:
        print(line)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
