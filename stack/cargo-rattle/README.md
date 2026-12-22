# cargo rattle (command side)

The command half of [Rattle's package design](../../rfcs/0000-packages.md)
(RFC `0000-packages.md`). AlxcBTW's `rattle/bazel/crates.bzl` is the fetch
half: Bazel reads a package's manifest as data, checks the archive's sha256,
and proves the crates from their source. This is the other half — the tools an
author and a user run outside Bazel:

```console
$ cargo rattle pack [FOLDER]    # make NAME-VERSION.zip; print its sha256
$ cargo rattle add URL          # download, check sha256, write the dependency entry
$ cargo rattle proof-status     # render the verdict table: what proved what
$ cargo rattle metadata [FOLDER] # the package and its dependencies, as JSON
$ cargo rattle tree [FOLDER]     # print the dependency graph, as cargo tree does
$ cargo rattle lock [FOLDER]     # write Rattle.lock.json; --locked checks that it is current
$ cargo rattle vendor [PATH]     # copy every dependency's source into the repo, as cargo vendor does
$ cargo rattle tree -p NAME      # in a workspace: one member (also --workspace, --exclude)
$ cargo rattle bench [FILTER]    # time the programs in benches/, as cargo bench and criterion do
$ cargo rattle fuzz list|run|tmin   # feed the programs in fuzz/fuzz_targets/ generated inputs, as cargo fuzz does
$ cargo rattle publish [FOLDER] # check a package against the index's rules; print its entry
$ cargo rattle yank NAME VERSION REASON   # the entry that yanks a version (or --undo)
$ cargo rattle install --path DIR  # build a program of a Bazel module; put it in ROOT/bin
$ cargo rattle uninstall NAME      # remove a program that install put there
```

New to packages? [GUIDE.md](GUIDE.md) goes from an empty folder to a published package, in order. This page is the reference.

## Install

The name follows Cargo's rule for extra commands: any program named
`cargo-NAME` on `PATH` runs as `cargo NAME`. Put `stack/cargo-rattle/cargo-rattle`
on `PATH` (or link it into `~/.cargo/bin`), then run `cargo rattle add URL`.
Without Cargo, run `cargo-rattle add URL` directly; both forms do the same.

**On Windows**, `cargo rattle` does not find the script. On Windows, Cargo looks
on `PATH` (and in `~/.cargo/bin`) for a file named `cargo-rattle.exe`, and only
for that: a `cargo-rattle.cmd`, `.bat` or `.py`, or the bare script, is not
found (`find_external_subcommand` in Cargo's `src/bin/cargo/main.rs`). This
folder ships no binary, so run the script with Python 3.11 or later:

```console
> python path\to\cargo-rattle add URL
> py -3 path\to\cargo-rattle pack
```

The first argument `rattle` that Cargo adds is optional, so these are the same
commands as `cargo rattle add URL` and `cargo rattle pack`. `add` takes
`file:///C:/dir/pkg.zip` as well as `https://` URLs.

A package is a `.zip` of source files with a manifest, `Rattle.json`, at the
root of its one top folder. Nothing in it runs when it is fetched.

## Why this crate exists first

`cargo rattle add` takes a URL because there is no index yet (that is issue #405's
job). The fetch half already ships in `crates.bzl`; the command half has no
home, and without it a package author has no way to produce the archive Bazel
expects. Landing it under `stack/` keeps the two halves of one design together.

## Publishing to the index

The package index ([rfcs/0000-package-index.md](../../rfcs/0000-package-index.md)) is a
Git repository, `openrattleorg/crates-index`, with one JSON Lines file for each
package. Publishing is adding one line to one file. `publish` and `yank` make that
line and check it, on your machine, by the rules that the index's validator
(`.github/scripts/crate_index.py`) applies to the pull request, so that a refusal
comes before the pull request and not after it.

```console
$ cargo rattle publish --url https://github.com/you/http/releases/download/v0.1.0/http-0.1.0.zip --license Apache-2.0
cargo rattle: wrote http-0.1.0.zip (48211 bytes); upload exactly this file
cargo rattle: publish http 0.1.0 (sha256 53d6..., 48211 bytes)
  ok    the record is valid, and is the one that the validator builds from the manifest in the archive
  ...
{"t":"owners","github":[{"id":1000001,"login":"you"}]}
{"t":"version","vers":"0.1.0","url":"https://github.com/you/http/...","sha256":"53d6...","size":48211,...}
Nothing was sent.
```

1. `cargo rattle publish` packs the folder (as `pack` does) and prints the entry. It
   needs `--url`, where the archive will be uploaded (a release asset: not GitHub's
   archive of a tag), and a license (`--license`, or `license` in `rattle.toml`).
   `--description` and `--repository` are optional. Without `--url`, the URL of a
   `github.com` `--repository` gives the release asset of this version.
2. Upload the archive it wrote. The same folder packs to the same bytes, so what you
   upload is what `publish` checked.
3. `cargo rattle publish --submit` (same arguments) asks the URL for the archive,
   refuses if the bytes are not the ones it hashed, and then, with your own `gh`
   login, forks the index, adds the line on a branch and opens the pull request.
   It prints those four steps before it takes the first. The bot then validates and
   merges. By hand, you add the printed line to the printed file yourself.

`publish` takes a folder, a `.zip` that `pack` made, or (as the RFC writes it) the
`https://` URL of an uploaded archive, which it downloads. `yank NAME VERSION REASON`
and `yank NAME VERSION --undo` (or `unyank NAME VERSION`) make the `yank` and
`unyank` records the same way. Nothing is ever sent without `--submit`; the only
other thing that calls `gh` is `gh api user`, a read, to learn your numeric id. Give
`--owner ID=LOGIN` to work without `gh`.

The index is read from `--index`: a folder (a checkout of the index repository) or an
address (default: the `main` of the repository on `raw.githubusercontent.com`). What
is checked: the record's every field (version, URL spelling, sha256, size 22 bytes to
32 MiB, crates named after the package, `requires`, `rattle`, description, SPDX
license, repository); the manifest's keys; the names in the archive (V5: one top
folder, no `..`, no Windows device or Bazel file name, depth and length); the host of
the URL against `hosts.txt`; the name against `reserved.txt` and, for a folder index,
against the other names (V2); that the version is new, and that you are an owner of an
existing package; that each `requires` exists and is not yanked (but a manifest with `requires`, or a
`deps` entry naming a crate of another package, is refused for now: `crates.bzl` refuses
both until step 3 of the RFC for packages, so no one could build the package). What only the bot
can check is left to it, and `publish` says so: the contents of the zip beyond its
names, a name's likeness to others when the index is an address, and what the URL
serves for the bot.

## Metadata

`cargo rattle metadata [FOLDER]` prints one line of JSON about the package or program in
`FOLDER` (default: `.`), the way `cargo metadata --format-version 1` does for Cargo. It
reads local files only and never opens a connection. `--pretty` indents the JSON.

```console
$ cargo rattle metadata --pretty
{
  "format_version": 1,
  "root": {"manifest_path": "/work/app/Rattle.json", "package": null,
           "dependencies": [{"name": "http", "req": "0.1.0", "found": true, "compatible": true}]},
  "packages": [
    {"name": "http", "version": "0.1.0",
     "source": {"kind": "url", "url": "https://.../http-0.1.0.zip", "sha256": "932c..."},
     "status": "not-fetched", "local_path": null, "crates": null, "dependencies": null}
  ],
  "problems": []
}
```

- `format_version` is 1. A field is added without a new number; a field is renamed or
  dropped only with a new one.
- `root.package` is the folder's own `name`, `version`, `crates`, `rattle` and `requires`
  when its manifest has them (a package, or a `rattle.toml` that `pack` can turn into
  one), and `null` for a program that only lists `packages`. `root.dependencies` are the
  names in `requires`; with no `requires`, every package in `packages`.
- `packages` is the program's `packages`, sorted by name: `name`, `version` and `source`
  (`url` and `sha256`, or the `path` as written) are exactly the entry. The RFC says that
  `packages` is the lock file, so the dependency graph is one list, and each package's
  `dependencies` name the others by `requires`, with `found` (the name is in `packages`)
  and `compatible` (the listed version meets the requirement by the RFC's rule: same first
  number, or same first two when it is 0; `null` when a version is not three numbers).
- **A package's own manifest is not in its entry, only in the archive.** So the command
  does not download: `status` says what it could read. `path`: the folder's `Rattle.json`
  was read. `archive`: an archive was found here (a `file:///` URL, or `NAME-VERSION.zip`
  in the folder of `--archives DIR`), its sha256 is the entry's, and its manifest was
  read; `local_path` is that file. `not-fetched`: no archive here, so `crates` and
  `dependencies` are `null` (unknown, not empty). `sha256-mismatch`: an archive was there
  with another hash, and it is not read. `unreadable`: the archive, folder or entry is
  broken, or its manifest names another package or version. `problems` says what.
- There is no flag to download. `pack` and `add` already tell you the hash; Bazel fetches
  and checks the archives at build time.

## Tree

`cargo rattle tree [FOLDER]` draws the dependency graph that `metadata` reads, with the
lines of `cargo tree`. It takes the same `FOLDER` and `--archives DIR`, reads local files
only, and never downloads.

```console
$ cargo rattle tree --archives ~/.cache/rattle
app v1.2.3 (/work/app)
├── http v0.1.0
│   ├── ascii v0.2.1 (manifest not available: not fetched)
│   └── core v0.1.0
└── web v0.2.0
    └── core v0.1.0 (*)

(*) package tree already displayed
```

- The roots are the same as `metadata`'s `root.dependencies`; each package's children are
  its `requires`, in name order. A package that was opened above is marked `(*)` and not
  opened again, as `cargo tree` does; a cycle ends at that mark. A package with no
  dependencies is never marked.
- A package whose own manifest is not on this machine is a leaf, and the line says why:
  `(manifest not available: not fetched)`, or the archive's hash is wrong, or it can't be
  read. That leaf does not mean that it has no dependencies. Put the archive in the
  `--archives` folder as `NAME-VERSION.zip` to open it.
- `(needs 0.2.0)` after a package means that the listed version does not meet the
  requirement, and `NAME (not in packages)` that a requirement names no listed package.
  Bazel stops the build on both; `tree` shows them.
- `--charset ascii` draws with `|--` and `` `-- ``. Without it, the boxes are used when the
  output can show them, and ascii when it cannot (some Windows consoles).

## Lock

`packages` in `Rattle.json` already pins each package by version and sha256, and a build
reads nothing else (the RFC for packages: "`Rattle.json` is the lock file as well"). It
cannot hold more, because `crates.bzl` refuses every other key. What it lacks is what only
the archives say: which packages each one `requires`. `cargo rattle lock [FOLDER]` writes
that into `Rattle.lock.json` beside the manifest, so that the dependency graph, and the
check that it is met, need no archive. **A build never reads the lock file**, so a wrong
one cannot change a build; it can only make `--locked` refuse.

```console
$ cargo rattle lock
cargo rattle: wrote Rattle.lock.json (2 package(s))
$ cat Rattle.lock.json
{
  "format_version": 1,
  "requires": {},
  "packages": [
    {
      "name": "core",
      "version": "0.1.0",
      "source": {
        "kind": "url",
        "url": "https://example.org/core-0.1.0.zip",
        "sha256": "4c99..."
      },
      "requires": {}
    },
    {
      "name": "http",
      "version": "0.1.0",
      "source": {
        "kind": "url",
        "url": "https://example.org/http-0.1.0.zip",
        "sha256": "7592..."
      },
      "requires": {
        "core": "0.1.0"
      }
    }
  ]
}
$ cargo rattle lock --locked
cargo rattle: Rattle.lock.json is up to date
```

- **When it is written.** Only by `lock`, as `cargo generate-lockfile` does; `add` does not
  touch it, so after an `add`, `lock --locked` says what is new and `lock` writes it.
  The file is JSON because the manifest is, and sorted, so that a second run writes
  nothing (`unchanged`).
- **What it holds.** `packages`: each package of the manifest, by name, with `version`,
  `source` (`{"kind": "url", "url", "sha256"}` or `{"kind": "path", "path"}`, as the entry
  has it) and `requires` (name to least version, from the package's own manifest). Top
  level `requires` is the program's own, when its manifest has one.
- **What `lock` checks.** Each archive is taken as `vendor` takes it (a `file:///` url, else
  `--archives DIR`, else a download; `--offline` allows none) and its sha256 has to be the
  entry's. Then every `requires`, the program's and each package's, has to be met the way
  the build meets it: the package is in `packages`, with the same first number (or first two
  if that is 0) and at least the version asked. If any package fails, nothing is written and
  every failure is listed.
- **`--locked`** writes and downloads nothing. It fails unless the lock file is the one that
  `lock` would write from the manifest: a package added, removed, with another version,
  url, sha256 or `path`, another `requires` of the program, or a lock file that is missing,
  not JSON or not of `format_version` 1. For a package whose archive is not on this
  machine it takes `requires` from the lock, which is safe because the sha256 fixes the
  archive, and the sha256 is compared. An archive that is here (a `file:///` url,
  `--archives`) or a `path` folder is read, and has to agree.
- **`--offline`** (on `lock`): no download. An archive that is not here is answered by the
  old lock file if that has the same version and sha256, else it is an error naming the
  package.
- **Not done.** `update` (taking newer versions) and `audit`; `--locked` on commands other
  than `lock` and `vendor`; reading the lock file in Bazel, which would change `crates.bzl`.
  Feature flags are not part of this. For a workspace, see "Workspaces" below.

## Vendor

`cargo rattle vendor [PATH]` copies the source of every package in the `packages` of
`Rattle.json` into `PATH` (default: `vendor`), one folder for each package, so that a build
needs no network. It does what `cargo vendor` does: the folder is written, the messages go
to stderr, and what to change in the build goes to stdout.

```console
$ cargo rattle vendor
cargo rattle: vendored core 0.1.0
cargo rattle: vendored http 0.1.0
{
  "packages": {
    "core": {"version": "0.1.0", "path": "vendor/core"},
    "http": {"version": "0.1.0", "path": "vendor/http"}
  }
}
cargo rattle: vendored 2 package(s) into /work/app/vendor; put the `packages` printed on
stdout in place of the one in Rattle.json, and the build needs no network
```

- **Using it.** Cargo prints a source replacement for `.cargo/config.toml`. Rattle has no
  such file: `crates.bzl` already builds a package from a `path`, so the printed `packages`
  names each vendored folder by `path` (from the folder of `Rattle.json`), and you put it in
  place of the `packages` of `Rattle.json`. Bazel then fetches nothing. `path` entries are
  printed as they were.
- **What is checked, before anything is written.** Each archive must have the entry's
  `sha256` (a mismatch is refused, and so is a wrong archive in `--archives`, which is not
  replaced by a download), and it must pass the rules `publish` applies: one top folder
  `NAME-VERSION`, names that no system reads differently, no link, a manifest with that name
  and version. All packages are checked and unpacked in a scratch folder first, and the
  command lists every package that failed. If one did, the vendor folder is not touched.
- **Where an archive comes from.** A `file:///` url; else `NAME-VERSION.zip` in `--archives
  DIR`; else a download from the `https://` url, as `add` does. `--offline` allows no
  download, and a missing archive is then an error that names the package.
- **`.cargo-checksum.json`.** Each vendored folder gets the file that `cargo vendor` writes:
  `{"files": {"src/lib.rt": "<sha256>", ...}, "package": "<sha256 of the archive>"}`, with
  the sha256 of every file in the folder (without this file) and that of the archive. It
  marks the folder as written by `vendor`: only such a folder is ever replaced or removed.
  The build ignores it (`crates.bzl` reads only a crate's `src`, `specs`, `lemmas` and
  `proofs` folders).
- **A second run** makes the folder match the program. A folder whose files, and whose
  `package`, are the archive's is `unchanged` and not written; one that differs (an edit, a
  new version) is `updated`, and gets exactly the archive's files. A folder with that file
  that no entry names, and no `path` entry points into, is `removed`, as `cargo vendor`
  deletes what it did not write; `--no-delete` keeps it. Anything without the file is never
  touched: if `PATH/NAME` exists without it (a folder or a file of yours, `vendor .` next to
  a `src/` folder), that is an error, it is listed with the others, and nothing is written.
  Running it again on the `packages` it printed removes nothing.
- **`--locked` and `--frozen`.** `--locked` refuses, before anything is written, unless
  `Rattle.lock.json` agrees with `Rattle.json` (see Lock). `--frozen` is `--locked` and
  `--offline`.
- **Not done.** `--versioned-dirs` (a program lists one version of a package, so the
  folders are named by package), `--sync` and `--respect-source-config` have nothing to
  act on yet.

## Update

```console
$ cargo rattle update [NAME...] [--precise VERSION] [--recursive] [--dry-run] [--manifest-path FILE] [--index INDEX]
```

`update` takes newer versions of the packages in the `packages` of `Rattle.json` and
writes `Rattle.lock.json` again. `Rattle.json` is the lock that a build reads (the RFC
for packages: "`Rattle.json` is the lock file as well"), so the entries that move are
rewritten there: `version`, `url` and `sha256`, as the index's record gives them. Every
other key stays, and the file is written as `add` writes it (two-space indent). What a
version requires is read from the index, whose records hold `requires` from the archive's
own manifest, so no archive is downloaded.

```console
$ cargo rattle update
cargo rattle: adding ascii 0.2.0
cargo rattle: updating http 0.1.0 -> 0.1.1
cargo rattle: wrote Rattle.json
cargo rattle: wrote Rattle.lock.json (2 package(s))
```

It follows `cargo update` where it can:

- **The bounds** are those of the RFC: a version is within them when it is compatible with
  the one in the entry, which is the same first number, or the same first two while the
  first is 0, and not older. Without `NAME`, every package goes to the newest such version
  that is not yanked. A newer version outside the bounds is named, and left to you: change
  `requires` and the entry by hand, as for a breaking update in Cargo.
- **With `NAME`**, only those packages move. Another package moves only when a package that
  moves needs it (a `requires` that its version does not meet), and then to the least
  version that meets it, as the RFC's minimal version selection says, not the newest. A
  package that nobody lists yet is added the same way. Cargo does the same: "Its transitive
  dependencies are updated only if SPEC cannot be updated without them."
- **`--recursive`** moves what `NAME` needs to its newest too.
- **`--precise VERSION`** sets one package to one version, newer or older, within the
  bounds. A yanked version is allowed, with a warning, as in Cargo.
- **`--dry-run`** prints what would change and writes nothing.
- **A version is skipped** when what it requires cannot be had within the bounds (a
  package that is fixed, a first number that would change, or a package that the index
  lacks). The next older version is tried. If nothing fits, `update` refuses, names the
  requirement, and writes nothing.

Where it differs, and why:

- It never removes an entry. Cargo drops a package that nothing needs from `Cargo.lock`,
  but a program that lists no `requires` needs all of its `packages`, so here the entry
  stays and a note names it.
- A `path` package, a package that the index does not have, and an entry whose `sha256` is
  not the index's for its version are left as they are, and the line says why. `cargo rattle audit`
  (planned in the RFC) is for the last one.
- A yanked version that is locked is kept and never moved to another yanked one.
- There is no `--workspace`, `--locked`, `--offline` or `--frozen`. Path packages and members
  never move, so `--workspace` would have nothing to do, and `--index` may be a folder, which
  needs no network. `-p NAME` is the spelling of `cargo update -p`: it means the dependency
  `NAME`, as the positional `NAME` does. In a workspace, `update` changes the packages of every
  member (see "Workspaces").

## Search

```console
$ cargo rattle search [QUERY...] [--limit N] [--index INDEX]
$ cargo rattle search parser
http = "0.1.1"    # An HTTP/1.1 parser
```

`search` lists the packages whose name or description has every word of `QUERY`, ignoring
case, the best match first: the name that is the query, then names that start with it, then
names that have it, then the rest, and by name within each. Each line is `name = "version"`,
the newest version that is not yanked (the one `add` would pick), and the description after
a `#`. A package whose every version is yanked is shown with its newest and `(yanked)`.
Nothing found prints a line on stderr and exits 0. Text from the index is cleaned before it
is shown: a character that no record may hold becomes `?` or U+FFFD, so a description cannot
move the cursor.

Where it follows `cargo search`: the output, `--limit` (10 by default, at most 100) and
`--index`. Where it differs, and why:

- **The index cannot be listed over HTTPS.** Its files can only be asked for by name (RFC,
  "Reading it"). For an address, `search` reads the `search.json` that the site builder
  (`.github/scripts/crate_site.py`) writes: one folder above `index/`, or beside the index
  files when they are at the top of the site. The default is `https://crates.openrattle.org/index/`,
  so `https://crates.openrattle.org/search.json`. When that file is not served, `search`
  says so and names the way out: `--index FOLDER`, a checkout of the index, which is read
  package file by package file and needs no network.
- **The search is by words in the name and the description**, done here, not by a server
  (the RFC has none). There are no keywords or categories in a record.
- **`search.json` is not trusted**: it is at most 4 MiB, each entry has to have the form that
  the builder writes, and one that does not ends the command.
- A value of `--limit` outside 1 to 100 is refused.

## Workspaces

A workspace is several programs and packages that share one lock file. The root is a folder
whose `Rattle.json` has the key `workspace`, as Cargo's root has `[workspace]`:

```json
{"workspace": {"members": ["apps/*", "libs/core"], "exclude": ["apps/old"]}}
```

Each member is a folder with a `Rattle.json` of its own: a program with `packages`, or a
package with `name`, `version` and `crates`. That file is the one that Bazel reads, so it
is not changed. `Rattle.lock.json` is written once, at the root, for all members.

```console
$ cargo rattle lock                 # at the root, or in any member: the lock is the root's
cargo rattle: wrote Rattle.lock.json (2 package(s))
$ cargo rattle tree --workspace     # one tree for each member, as `cargo tree --workspace`
$ cargo rattle tree -p server       # a member, by its `name` (a program has none: use its path)
$ cargo rattle test --workspace --exclude web
```

- **Members.** `members` lists paths and globs (`*`, `?`, `[...]`, and `**` for any depth)
  from the root, with slashes. A glob takes the folders that have a `Rattle.json` and
  skips the others and the hidden ones; a path without a glob has to be such a folder.
  `exclude` removes folders again. `default-members` are the ones that a command takes at
  the root when you name none (all members otherwise). In a member's folder a command takes
  that member alone, as in Cargo.
- **Refused.** A member that is outside the root (`..`, an absolute path, a link that
  leaves it), the root itself as a member, an explicit path that is listed twice (a glob and
  a path that name one folder are one member), a member that has a `workspace` of its own,
  two members with one `name`, a folder below the root that is neither a member nor
  excluded, and any unknown key of `workspace`.
- **The root holds only `workspace`.** crates.bzl refuses every key of a `Rattle.json` that
  it does not know, and `workspace` is not one, so a root that was a program too could not be
  built. Put the program in a member folder. The root is read by this command alone.
- **One version of each package.** A program has one version of each package (the RFC,
  "Versions"), and so does a workspace: if two members list `http` with another version,
  url or sha256, every command refuses and names both. A `path` is compared from the root,
  so `../../libs/core` and `../../libs/../libs/core` are one. A member may list another
  member by `path`, as any path package.
- **The lock.** It is the lock of a program, with `members`: for each, its `path` and what
  its own `requires` asks for (the top-level `requires` is empty). `lock --locked` names a
  member that was added, removed or changed, and each member's requirements are checked
  against the one list of packages. A program that is not in a workspace gets the lock that
  it always had.
- **Commands.** `lock`, `vendor` and `update` take the whole workspace, as `cargo generate-lockfile`
  and `cargo vendor` do. `vendor` makes one vendor folder and prints, for each member, the
  `packages` to put in its `Rattle.json` (`path`s from that member's folder). `update` writes
  every member's `Rattle.json` that lists a package that moves, and adds a package that a
  moved one now needs to the members whose `packages` reach it. `tree` and `test` take
  `--workspace`, `-p NAME` and `--exclude NAME`. `test` runs the targets below each selected
  member's folder (a member has to be inside the Bazel module). `metadata` prints all members
  under `workspace` (`root`, `members` with their `path`, `name`, `package` and direct
  `dependencies`, `default_members`); its `root` is the member that you are in, and at the
  root of the workspace it has no package. All of these fields are new, so `format_version`
  stays 1.

Where it differs from Cargo, and why:

| Cargo | `cargo rattle` |
|---|---|
| the root may be a package too (`[package]` with `[workspace]`) | the root holds only `workspace`: crates.bzl would refuse the key in a program that Bazel reads |
| several versions of a package in one lock | one: a program has one version of each package, and the workspace shares its lock |
| `[workspace.dependencies]`, `[workspace.package]`, `workspace = true` | not here: no RFC has them, and crates.bzl would refuse each |
| `package.workspace` points a member at its root | not here: the root is found by walking up from the folder |
| `cargo update --workspace` | nothing to do: path packages and members never move |
| `cargo metadata` has `workspace_members` and `resolve` | `workspace.members`, with `packages` as for a program |
| `cargo test -p NAME NAME_FILTER` filters single tests | `-p` picks the Bazel targets below a member's folder; the filter is a text in the label, as for `test` |
| `-p` takes a package spec with a version | `-p` takes a `name`, or a member's path (a program has no name) |

## Design notes

- **Package names are crate names.** `crates.bzl` accepts lowercase letters
  and digits starting with a letter; dashes (the `rattle-*` repo convention)
  are refused, so a package is named by its crate, not by its repo. `pack`
  says so when it refuses.
- **`pack` synthesises a manifest** from `rattle.toml` + `BUILD.bazel` when no
  `Rattle.json` is present, so an existing repo can be packed today without
  first adopting the new format.
- **Build wiring is excluded from packages.** `crates.bzl` regenerates the
  build file from the manifest, so a package carries none: `pack` skips
  `BUILD.bazel`, `.bzl` files, and workspace metadata (plus `.git`).
- **`add` writes what Bazel re-checks.** The dependency entry holds the
  archive's sha256; Bazel checks the hash at build time, so nothing in the
  manifest has to be believed.
- **32 MiB cap** mirrors `crates.bzl`'s `MOST_BYTES`: a package is source
  code, not a binary distribution.
- **`pack` is reproducible.** Every entry has a fixed time and mode, the system that
  made it is always Unix, the entries are in the order of their names, and the files
  are stored, not deflated (a zlib build changes deflate's bytes). So the same files
  give the same sha256 whatever their times, whatever the system's order of a folder
  and whatever machine or Python packs: anyone can pack a commit and compare the hash
  with the index's, and `publish --submit` can check an upload against a second
  packing. The 32 MiB cap is on the archive as stored.
- **The rules are copied, not imported.** `stack/` programs do not read `.github/`,
  so the index rules in `cargo-rattle` are a copy of the validator's, and the tests
  hold both to the validator's own vectors (`tests/fixtures/index_build.json`) and,
  when the validator is in the tree, to its verdict on every entry that `publish` and
  `yank` print.

## Running tests

```console
$ cargo rattle test [FILTER] [--target LABEL] [--no-run] [-- BAZEL-ARGS]
```

Rattle has one way to run a crate's tests: the Bazel rule `rattle_test`
(`rattle/bazel/rules.bzl`), which runs each `#[test]` in a process of its own. `test`
finds the `rattle_test` targets of the Bazel module that you are in (it looks for a
`MODULE.bazel` upward from the current folder, and lists the targets with `bazel query`,
leaving out those tagged `manual`) and runs `bazel test` on them. It proves and runs
nothing itself. Install Bazelisk as `bazel`, or name the program in `$BAZEL`.

It behaves like `cargo test` where Rattle lets it:

- **FILTER** keeps the test targets whose label contains it. This is not Cargo's rule:
  Cargo filters single tests by name, and Rattle's harness has no way to run one test
  alone, so the smallest unit is a target. `--target LABEL` names a target directly.
- **`--no-run`** runs `bazel build` on the targets, so they are compiled (and proved,
  for a proved crate), and no test runs.
- **The summary line** is `test result: ok. N passed; M failed; K ignored; T test
  targets`, summed from the targets' `test.log` files. Bazel's own output comes first.
- **The exit status** is 0 when every test passed and 101, as for `cargo test`, when a
  test failed or Bazel could not finish. A refusal (no module, no target) is 1, as for
  the other commands.
- **After `--`** the arguments go to Bazel: `cargo rattle test -- --define checked=off`.

Checked once for real, on 2026-12-21: with Bazel 9.3.1 and a compiler built from commit
441618f2, `cargo rattle test stack_test` in `rattle/` ran `//tests/runner/stack:stack_test` and
`//compiler/base/stack/tests:stack_tests_run`, and printed `test result: ok. 6 passed`.

### Doc tests

```console
$ cargo rattle test --doc [FILTER] [--compiler DIR] [-j N]
$ cargo rattle test --no-doc
```

As `cargo test` does with rustdoc, `test` also runs the code examples in the doc comments
(`///` and `//!`) of the libraries of the package that you are in, after the test targets
pass (`--no-run` and `--target` skip them). The package is the nearest folder at or above you with a
`Rattle.json`; its libraries are the `crates` that have a `src/lib.rt` (or `lib.rs`).
`--doc` runs only the examples and needs no Bazel.

Each example is built as a program of its own that depends on the library (and on the
library's other crates of the package), with `rattle build --unproved`, and run. The compiler
is a folder with `rattle` and `std/`, as `stack/rattle.sh` takes it, named by `--compiler` or
`$RATTLE_COMPILER`. Examples and no compiler is a refusal (exit 1), not a pass. **Nothing is
proved here**: an example checks what the library does, and the proofs stay with `rattle_test`
and Bazel.

Rustdoc's rules, as far as Rattle has them:

- **Which fences.** A fence of three or more backticks or tildes, bare or with `rust` or
  `rattle` and the words below. Any other word (`text`, `console`, `antt`) makes it not an
  example. Indented code blocks are not examples.
- **`ignore`** (and `ignore-WORD`) is listed as ignored and never built. **`no_run`** builds the
  example and does not run it. **`compile_fail`** passes if the build fails. **`should_panic`**
  passes if the program panics (it is aborted by an illegal instruction: status 132, or the
  signal 4). `test_harness` is listed as ignored. The `editionYYYY` words are accepted and mean
  nothing.
- **Hidden lines.** A line that starts with `# ` (or is only `#`) is compiled and, in a
  rendering, hidden; `##` is a visible `#`. `#[attr]` and `#![attr]` lines are not hidden.
- **`fn main`.** An example with no `fn main` is put into one, with its `#![...]` and
  `extern crate` lines above it. The example names the library by its crate name
  (`use tiny::add;`), and its dependencies in the manifest are in reach as well.
- **Names.** `test src/lib.rt - inner::twice (line 14) ... ok`: the file from the package,
  the item's path (empty for the docs of the crate root), and the line of the opening fence.
  FILTER keeps the tests whose name has that text. The summary is
  `test result: ok. N passed; M failed; K ignored; F filtered out`, and a failure prints the
  compiler's or the program's output; the exit status is 101 if one failed.
- **Which files.** The root and the files that it reaches through `mod name;`
  (`name.rt`, `name/mod.rt`, `.rs` too), not a module with a `#[path]`.

Not supported: `/** */` doc comments, a `?` at the end of an example (the wrapper's `main`
returns nothing), doc comments from macros, and an example that needs a crate from another
package (it is refused, as Rattle has none yet). The scan reads lines, not Rattle: a `///` line
inside a raw string, or braces in a raw string, can confuse the name of a test, never what runs.
The examples are not run by Bazel, so they do not show in `bazel test //...`.

The `stack/` crates are not in a Bazel module of their own: `stack/test.sh` (rustc) and
`stack/rattle.sh` (the Rattle compiler, unproved) run those.

## Benchmarks

```console
$ cargo rattle bench [FILTER] [--bench NAME] [--no-run] [--sample-size N] [--warm-up-time SECONDS] [--compiler DIR]
```

As `cargo bench` does, `bench` builds the programs in the `benches/` folder of the package that
you are in (`benches/NAME.rt`, or `benches/NAME/main.rt`; `.rs` too) and reports how long each
takes. A benchmark is a whole program with a `fn main`, and it names the package's libraries by
their crate names (`tiny::add`), as the doc tests do. It is built with the same command as a doc
test, `rattle build --unproved`, against every library crate of the package; the compiler is a
folder with `rattle` and `std/`, named by `--compiler` or `$RATTLE_COMPILER`. Benchmarks and no
compiler is a refusal (exit 1), also with `--no-run`. The compiler has one build mode and no
optimization switch, so there is no `--release` to choose. Nothing is proved here.

```console
$ cargo rattle bench
     Running benches/sum.rt
Benchmarking sum: Warming up for 1.0000 s
Benchmarking sum: Collecting 20 samples (one run of the program each)
sum                     time:   [12.318 ms 12.502 ms 12.711 ms]
                        change: [-1.2213% +0.4120% +2.1402%] (p = 0.71 > 0.05)
                        No change in performance detected.
Found 1 outlier among 20 measurements (5.00%)
  1 (5.00%) high mild
```

**What is measured, and what is not.** One *sample* is one run of the whole program, timed with
`time.perf_counter` of this command from the start of the process to its end. That includes the
loading of the program and its start-up; the time in `fn main` is not separated out. So `bench` fits programs that run for milliseconds or longer; it cannot tell you the cost of
one call of a function, as criterion does by repeating a closure, and a benchmark that wants that
loops inside `main` itself. A clock inside the program is not used: `std::time::Instant` reads
`clock_gettime`, which the standard library has for Linux only, and a program that timed itself
would have to be written for it. The program's standard output is dropped; its standard error is
shown if it fails. It runs with the package folder as its working directory, as Cargo runs a
bench target, and with no input.

The numbers follow criterion's user guide ("Command-Line Output", "Analysis Process"), with the
differences named here:

- **Warm-up.** The program is run again and again for `--warm-up-time` seconds (default 1; at
  least one run), and these runs are not counted. Criterion warms up a loop for 3 seconds.
- **`time: [low mean high]`.** The mean of `--sample-size` runs (default 20, at least 10, as
  criterion's rule), with a 95% confidence interval from 2000 bootstrap resamples (criterion
  takes 100,000, and fits a line through its samples for the middle number). The random draws
  use a fixed seed, so the same samples print the same numbers.
- **Outliers.** Tukey's fences, 1.5 and 3 times the interquartile range, counted as `low
  mild`, `low severe`, `high mild`, `high severe`. They are reported and kept in the data.
- **Change.** Each run saves its samples in `target/rattle-bench/NAME.json` (a list of nanosecond
  times, format 1) of the package, and the next run compares with them: the relative change of the
  mean with its 95% bootstrap interval, and a p-value from a bootstrapped t-test on the two
  sets. `p < 0.05` and both ends of the interval beyond 2% (criterion's guide) is "Performance
  has improved." or "has regressed."; `p < 0.05` and less is "Change within noise threshold.";
  otherwise "No change in performance detected." Samples that are in the file and cannot be read
  are said so on standard error, and replaced. The saved file is from this machine: compare
  runs of one machine only. `--save-baseline` and `--baseline` are not there; the last run is
  the only baseline.
- **Selecting.** FILTER keeps the benchmarks whose name has that text; `--bench NAME` (repeatable,
  `*` and `?` match) names targets, and a name that matches none is refused. `--no-run` builds and
  prints where each program is (`target/rattle-bench/NAME.bin`). The benchmarks run one after the
  other, because they share the machine. The first one that fails (it did not build, ended with a
  status other than 0, panicked, or ran for more than 10 minutes) stops the run with exit 101,
  as `cargo bench` stops at the first executable that fails.

The programs and samples are written into `target/` of the package, and `pack` leaves that
folder out of an archive, as `cargo package` does.

Not there: `--save-baseline`, `--baseline`, throughput, plots, benchmarks that need a crate of
another package (refused, as for the doc tests), `#[bench]` functions inside a library, and
benchmarks of a package that is not a folder with a `Rattle.json`.

## Installing a program

```console
$ cargo rattle install --path DIR [--bin NAME] [--root DIR] [--force] [-- BAZEL-ARGS]
$ cargo rattle install --list [--root DIR]
$ cargo rattle uninstall NAME... [--root DIR]
```

A Rattle program is a `rattle_binary` target (`rattle/bazel/rules.bzl`) of a Bazel module.
`install --path DIR` lists the module's programs with `bazel query`, runs `bazel build` on
one, and copies the executable that Bazel made into `ROOT/bin/NAME`. It builds nothing else
and adds no way to skip a proof: a proved program is proved by that build. Install Bazelisk
as `bazel`, or name the program in `$BAZEL`.

- **Which program.** Without `--bin`, a module with exactly one program installs it; with
  several, the command stops and lists them. `--bin NAME` picks one by target name, and
  `--bin //package:name` names a label that is taken as it is (also a target tagged
  `manual`). The harnesses that `rattle_test` makes (`NAME_harness`, `NAME_io_harness`) are
  not programs. The file is named after the target.
- **Where.** `ROOT` is `--root`, else `$CARGO_INSTALL_ROOT`, else `$CARGO_HOME`, else
  `~/.cargo`; the program goes into `ROOT/bin`, which is made if it is missing. A warning
  says so when that folder is not on `PATH`.
- **What is written.** The file is copied to a name of its own in `bin/` and moved into
  place, so a failed copy leaves the old program. `ROOT/.rattle-install.json` records, for
  each program, its package and version (from the module's `Rattle.json`, if it has one),
  the folder and the label. A record that is not in this format is refused and never
  overwritten.
- **`--force` (`-f`).** Without it, `install` refuses (before it builds) a program that the
  record has, and a file in `bin/` that it did not write. With it the file and its record
  are replaced; a folder in the way is never replaced.
- **`--list`** prints `NAME vVERSION (FOLDER)` for each recorded program and builds nothing.
- **`uninstall NAME...`** removes those files and records. It removes only what the record
  names, so `uninstall ../x` or a file that Cargo put there is refused, and a refusal
  removes nothing.
- **After `--`** the arguments go to `bazel build`, and to `bazel info bazel-bin`, which says
  where the output is: `cargo rattle install --path . -- -c opt`.

**What is not here.** `cargo rattle install NAME[@VERSION]` is
accepted and refused: a package archive holds crates and no build file, and no RFC says
which program a package builds or where its build file comes from, so there is nothing to
build from an archive. The RFC has to answer that first (the manifest would need a field for
the program, and `crates.bzl` and the index validator would learn it). `--git`,
`--registry` and installing without `--path` are not there either.

Differences from `cargo install`, each deliberate:

| `cargo install` | `cargo rattle install` |
|---|---|
| `NAME` is a crate on crates.io | `NAME` is refused for now; only `--path DIR` works |
| `--path` is a package folder | `--path` is a Bazel module folder (it has `MODULE.bazel`) |
| builds with `cargo build --release` | builds with `bazel build`; flags go after `--` |
| records in `.crates.toml` and `.crates2.json` | records in `.rattle-install.json`; Cargo's two files are never touched, so the two tools do not read each other's installs |
| `--version`, `--bin`, `--bins`, `--example`, `--features`, `--locked`, `--target`, `--debug`, `--no-track`, `-j`, `--git`, `--index`, `--registry` | only `--bin`, `--root`, `--force` and `--list`; `--version` is accepted for a name and refused |
| `--root` also reads `install.root` of Cargo's config | `--root`, `$CARGO_INSTALL_ROOT`, `$CARGO_HOME`, `~/.cargo` |
| `cargo uninstall NAME` takes a package, with `--bin` | `uninstall` takes the names of programs |
| `cargo install --list` shows packages and their programs | `--list` shows programs |
| reinstalling the same version is ignored | it is refused unless `--force`, whatever the version |
| a program is `NAME.exe` on Windows | Rattle programs are Linux executables; the file is named after the target |

## Fuzzing

```console
$ cargo rattle fuzz list
$ cargo rattle fuzz run TARGET [PATH...] [--runs N] [--max-total-time SECONDS] [--max-len N] [--seed N] [--timeout SECONDS] [--compiler DIR]
$ cargo rattle fuzz tmin TARGET FILE [--runs N] [--timeout SECONDS] [--compiler DIR]
```

As `cargo fuzz` does ([the book](https://rust-fuzz.github.io/book/cargo-fuzz.html)), a fuzz target is
`fuzz/fuzz_targets/NAME.rt` (`.rs` too) in the package that you are in. It is a whole program with a
`fn main` that reads one input from the file named by its first argument, and that panics, or
otherwise crashes, when the input shows a bug. It names the package's libraries by their crate names,
and it is built once, with the command of the doc tests (`rattle build --unproved`, against every
library crate of the package; the compiler is a folder with `rattle` and `std/`, named by
`--compiler` or `$RATTLE_COMPILER`). No compiler is a refusal (exit 1). `list` needs none.

```rust
// fuzz/fuzz_targets/parse.rt
fn main() {
    let path = std::env::args().nth(1).unwrap();
    let data = std::fs::read(path).unwrap();
    tiny::parse(&data); // may panic
}
```

`run` reads the inputs in `fuzz/corpus/NAME` (or starts from one empty input), runs each once, and
then runs inputs that it makes from them: it flips a bit, changes, inserts or deletes bytes, copies a
piece of the input to another place in it, splices the start of one input and the end of another,
or writes an interesting number (0, 1, 255, 65535, 2^31 - 1, ... as 1, 2, 4 or 8 bytes, in either
byte order). Each run is one process, with the input in a file and no standard input. It goes on until
`--runs` runs or `--max-total-time` seconds are over, or for ever, as `cargo fuzz` does, until a crash.
A PATH that is a file is run alone, as `cargo fuzz run TARGET FILE` does, to replay a crash; a PATH
that is a folder adds seed inputs.

A **crash** is a panic (a Rattle panic aborts with an illegal instruction: status 132, or -4 as a
signal), any other signal (a stack overflow should be one: not tried), a Windows exception code (0xC0000000 and above),
or a run over `--timeout` seconds (default 10: a hang). The input is written to
`fuzz/artifacts/NAME/crash-SHA1` (`timeout-SHA1` for a hang), the program's last standard error is
shown, and the command prints how to replay and shrink it. The exit status is 101, as for the other
commands of this tool that fail a run. (`cargo fuzz` fails with status 1; the program
under test can also be run by hand: `target/rattle-fuzz/NAME/target.bin FILE`.) A program that
ends with some other status, such as 1 to refuse an input, did not crash.

`tmin` runs the crashing file once to see how it crashes (a panic, a hang, or a given signal), then
tries cutting out pieces of it, from halves down to single bytes, and then setting bytes to 0, and
keeps each change that crashes in the same way. It stops after `--runs` attempts (default 255, as
`cargo fuzz tmin`) and writes `fuzz/artifacts/NAME/minimized-from-SHA1` (SHA-1 of the original).
It refuses an input that does not crash.

**What is different from `cargo fuzz`:**

- **Black box.** The compiler has no coverage counters (checklist row `tool-coverage`), so nothing
  sees what code an input reached, and no input is kept for reaching new code. An input joins
  `fuzz/corpus/NAME` only when how the program ended (its status) together with the hash of its
  standard output has not been seen in the run, and not after 2000 inputs. A target that prints
  nothing keeps nearly nothing; one that prints something that depends on the input keeps the
  inputs that print something new. This is a much weaker guide than libFuzzer's, so expect to find
  shallow bugs (an input that is near a seed, or a number at a border), not a bug behind a four-byte
  checksum. A target can help by printing a short summary of what it did with the input.
- **One process for each input** (the cost of starting a process), where libFuzzer runs
  the target in a loop in one process. It is slow, and a crash is cleanly isolated.
- **`--seed N` makes a run repeatable** (the same inputs in the same order, for a target that gives
  the same answers). Without it, the seed comes from the clock and is printed.
- Options use `cargo fuzz`'s spelling where one exists, without libFuzzer's `-max_len=N` form after
  `--`: `--runs`, `--max-total-time`, `--max-len` (default 4096), `--seed`, `--timeout`.
- Not there: `init`, `add` (write `fuzz/fuzz_targets/NAME.rt` yourself), `cmin` (a corpus cannot be
  cut down to what covers the same code with no coverage), `coverage`, `fmt`, `--jobs`, sanitizers,
  dictionaries, `-fork`, and structured inputs (`Arbitrary`): the input is bytes.
- Nothing is proved. The target is built with `--unproved` and runs as an ordinary program with the
  rights of the user. `pack` leaves out `target/` but not `fuzz/`: delete `fuzz/artifacts` and
  `fuzz/corpus` before you pack if you do not want them in the archive.

## Tests

`tests/test_cargo_rattle.py` covers the paths that can fail quietly: packing a
manifest-authored and a synthesised package, the 32 MiB refusal, the name
rules, malformed archives, a missing manifest, a checksum mismatch, and
`proof-status` rendering. Run them with:

```console
$ python3 -m unittest discover -s tests -v
```

`tests/test_test_command.py` covers `test`: the targets it picks, the filter, `--no-run`,
the summary line and the exit statuses, against a fake `run_bazel` that records its
calls (no test starts Bazel or the compiler).
`tests/test_doc_tests.py` covers the doc tests: the fences, hidden lines, the wrapper, the names (also in
nested modules), each attribute and the refusals, against a stand-in compiler (a shell script); with
`RATTLE_COMPILER` set to a compiler package it also builds and runs real examples.

`tests/test_bench.py` covers `bench`: finding the targets, the statistics (interval, outliers, change,
the words of the verdict), the saved samples, and the running against a stand-in compiler; with
`RATTLE_COMPILER` set it also builds and times a real program.

`tests/test_install.py` covers `install`, `install --list` and `uninstall`: the choice of the
program, the refusals that come before a build, `--force`, the record and its refusals, the
root, and that a failed build or a missing output changes nothing. A fake `run_bazel` answers
and blocks nothing else; the network is blocked.

`tests/test_fuzz.py` covers `fuzz`: each mutator, the shrinking and the loop as pure functions with fixed seeds, the
running against a stand-in compiler (a crash, a signal, a hang, `--seed`, the corpus, `tmin`, each refusal); with
`RATTLE_COMPILER` set it also finds and shrinks a real panic.
`tests/test_workspace.py` covers workspaces: the finding of members (paths, globs, `exclude`,
`default-members`), each refusal, the lock at the root and `--locked` for it, `-p`,
`--workspace` and `--exclude` for `tree` and `test`, `metadata`, `vendor` and `update`.

`tests/test_update.py` covers `update`: the bounds, yanked versions, what a version
requires, `--precise`, `--recursive` and `--dry-run`, and that a refusal writes nothing. The index
is a folder that each test fills.

`tests/test_search.py` covers `search`: what matches and in which order, the display, the
cleaning of text, and both sources (a folder, and a `search.json` that a fake serves).

`tests/test_publish.py` covers `publish`, `yank` and `unyank`: each rule of the
index that an entry can break has a package that breaks it and is refused with the
validator's code (`license-form`, `name-reserved`, `url-host`, `requires-yanked`,
`zip-name-windows`, ...), a good package gives the exact line, and nothing reaches
`gh` or the network without `--submit` (both are replaced by fakes that record their
calls; no test opens a connection). `tests/test_metadata.py` covers `metadata`: each status, the format, the reading of
`requires`, and that no connection opens. `tests/test_lock.py` covers `lock`: what the file holds, a second run, each refused
requirement, `--offline`, every way that `--locked` can disagree, and `vendor --locked`. `tests/test_tree.py` covers `tree`: the drawing,
the `(*)` mark, a cycle, the leaf for a missing manifest, and both charsets. `tests/fixtures/` holds copies of the index's
first files (see `NOTE.txt` there).

## Status

v0.1.0. `add` is URL-only until the reader of the index lands (`add NAME`,
`update`); `publish` and `yank` make the index's entries. The receipt format (issue #4,
`rattle-pm`) and the index (issue #405) are the next two steps, and this crate is
the surface both land on.