#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Asks a program built with `server::serve` for pages over HTTP/2, with curl.

    stack/server/h2-curl.py PROGRAM   # PROGRAM ADDRESS serves on ADDRESS, as `notes` does

It starts PROGRAM on a free loopback port and runs `curl --http2-prior-knowledge`
against it: a GET, a POST with a body, an unknown path, and then HTTP/1.1 on the
same port. It exits 0 when each answer is right, and 77 (skipped) when there is no
curl or it has no HTTP/2. Not part of `test.sh`, which has the same cases in
`server/src/tests/h2.rs` with no program and no curl.
"""
import shutil
import socket
import subprocess
import sys
import time


def curl(*args):
    done = subprocess.run(["curl", "-sS", "--max-time", "20", "-w", "\n%{http_version} %{http_code}", *args],
                          capture_output=True, text=True)
    body, _, tail = done.stdout.rpartition("\n")
    return done.returncode, body, tail, done.stderr


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    if not shutil.which("curl") or "HTTP2" not in subprocess.run(["curl", "--version"], capture_output=True, text=True).stdout:
        print("h2-curl.py: skipped, curl has no HTTP/2")
        return 77
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    address = "127.0.0.1:%d" % port
    program = subprocess.Popen([sys.argv[1], address], stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)
        url = "http://" + address
        h2 = ["--http2-prior-knowledge"]
        checks = [
            ("GET /health", curl(*h2, url + "/health"), "ok", "2 200"),
            ("POST /api/notes", curl(*h2, "-X", "POST", "-d", '{"text":"from curl"}', url + "/api/notes"), None, "2 201"),
            ("GET /api/notes", curl(*h2, url + "/api/notes"), None, "2 200"),
            ("GET /nope", curl(*h2, url + "/nope"), "not found", "2 404"),
            ("HTTP/1.1 on the same port", curl("--http1.1", url + "/health"), "ok", "1.1 200"),
        ]
        bad = 0
        for name, (code, body, tail, err), want_body, want_tail in checks:
            right = code == 0 and tail == want_tail and (want_body is None or body == want_body)
            print("%s %s: %s %r %s" % ("ok  " if right else "FAIL", name, tail, body[:60], err.strip()))
            bad += not right
        listed = checks[2][1][1]
        if "from curl" not in listed:
            print("FAIL the posted note is not in the list: %r" % listed)
            bad += 1
        return 1 if bad else 0
    finally:
        program.terminate()
        program.wait()


if __name__ == "__main__":
    sys.exit(main())
