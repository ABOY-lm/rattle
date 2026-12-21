#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Write the page's live numbers from a core maintainer's desktop, every five minutes.

GitHub starts the timed workflow of openrattleorg/stats hours late, so a
desktop runs the same job (publish.sh) too, as tools/gc/gc.py does for the
run queue. It uses no Actions runner. When no desktop is awake, the timed
workflow still writes the file and the page asks GitHub itself, so nothing
depends on this machine alone.

    python3 tools/site-stats/desktop.py token       # store the token (asked for, never echoed)
    python3 tools/site-stats/desktop.py once        # one run
    python3 tools/site-stats/desktop.py install     # every five minutes: launchd or systemd --user
    python3 tools/site-stats/desktop.py uninstall

The token is a fine-grained personal access token with access to
openrattleorg/stats only, permission "Contents: Read and write", nothing
else. All it can leak is the right to write that one data repo, whose file
the page checks number by number. Anything but a fine-grained token
(github_pat_...) is refused.

Each run fetches tools/site-stats from main into a fresh temporary folder,
clones openrattleorg/stats beside it and runs publish.sh with that token
alone: a clean environment, and on macOS the sandbox tools/gc/gc.py uses
(no keychain, no reads of credential files). The token reaches git through
its environment, never a command line or a config file.
"""
import base64
import getpass
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

CODE = "openrattleorg/rattle"
DATA = "openrattleorg/stats"
SERVICE = "openrattle-stats"
LABEL = "org.openrattle.stats"
EVERY_MINUTES = 5
# What one run needs from main: everything in tools/site-stats the job reads.
FILES = ("publish.sh", "numbers.json", "package.json", "src/main.mjs", "src/stats.js", "src/card.js")

# The token store, the token check and the macOS sandbox are gc.py's own.
_spec = importlib.util.spec_from_file_location("openrattle_gc", Path(__file__).resolve().parents[1] / "gc/gc.py")
gc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gc)
gc.SERVICE = SERVICE


def git_env(token, work):
    """The run's whole environment: the token, for GitHub's API and for git over https, and nothing of the user's."""
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return {
        "GITHUB_TOKEN": token, "HOME": str(work), "TMPDIR": str(work), "PATH": os.environ.get("PATH", ""),
        "STATS_NAME": "Open Rattle stats (desktop)", "STATS_EMAIL": "stats@openrattle.org",
        "LANG": "en_US.UTF-8", "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
        "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}",
    }


def fetch(rel, dest):
    """One file of tools/site-stats at main. Public, so it is read with no token."""
    url = f"https://raw.githubusercontent.com/{CODE}/main/tools/site-stats/{rel}"
    with urllib.request.urlopen(url, timeout=60) as resp:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(resp.read())


def commands(work):
    """The two commands of a run: clone the data repo, then publish into it."""
    clone = ["git", "clone", "-q", "--depth", "1", f"https://github.com/{DATA}.git", str(work / "data")]
    publish = ["bash", str(work / "code/publish.sh"), str(work / "data")]
    if gc.system() == "Darwin":
        box = ["/usr/bin/sandbox-exec", "-D", f"WORK={work}", "-p", gc.sandbox_profile(Path.home().resolve())]
        return [box + clone, box + publish]
    return [clone, publish]


def once():
    token = gc.read_token()
    why = gc.usable(token)
    if why:
        sys.exit(why.replace("tools/gc/gc.py", "tools/site-stats/desktop.py"))
    if not shutil.which("node"):
        sys.exit("node is not on PATH: the stats job needs it")
    with tempfile.TemporaryDirectory(prefix="openrattle-stats-") as tmp:
        work = Path(tmp).resolve()
        for rel in FILES:
            fetch(rel, work / "code" / rel)
        for cmd in commands(work):
            done = subprocess.run(cmd, env=git_env(token, work), cwd=work)
            if done.returncode:
                return done.returncode
    return 0


def store_token():
    print("Token: fine-grained, openrattleorg/stats only, Contents: read and write.")
    gc.store_token()


def schedule_files(script, python):
    """What `install` writes: gc.py's launchd or systemd files, under this job's names."""
    files = {}
    for path, text in gc.schedule_files(script, python).items():
        name = path.name.replace(gc.LABEL, LABEL).replace("openrattle-gc", SERVICE)
        files[path.with_name(name)] = (text.replace(gc.LABEL, LABEL).replace("openrattle-gc", SERVICE)
                                       .replace("Open Rattle Actions collector", "Open Rattle live numbers"))
    return files


def install():
    why = gc.usable(gc.read_token())
    if why:
        sys.exit(why.replace("tools/gc/gc.py", "tools/site-stats/desktop.py"))
    files = schedule_files(Path(__file__).resolve(), sys.executable)
    if not files:
        sys.exit("only launchd (macOS) and systemd --user (Linux) are set up here")
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    if gc.system() == "Darwin":
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"], capture_output=True)
        subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(next(iter(files)))], check=True)
    else:
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "--user", "enable", "--now", f"{SERVICE}.timer"], check=True)
    print(f"installed: the numbers are written every {EVERY_MINUTES} minutes")


def uninstall():
    if gc.system() == "Darwin":
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"], capture_output=True)
    else:
        subprocess.run(["systemctl", "--user", "disable", "--now", f"{SERVICE}.timer"], capture_output=True)
    for path in schedule_files(Path(__file__).resolve(), sys.executable):
        path.unlink(missing_ok=True)
    print("uninstalled")


def main(argv):
    actions = {"token": store_token, "once": once, "install": install, "uninstall": uninstall}
    if len(argv) != 2 or argv[1] not in actions:
        sys.exit(__doc__)
    return actions[argv[1]]() or 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
