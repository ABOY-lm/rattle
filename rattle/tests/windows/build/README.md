<!-- Copyright 2026 Open Rattle contributors -->
<!-- SPDX-License-Identifier: Apache-2.0 -->

# `rattle.exe build` for Windows

Nothing here is proved. `rattle build --unproved --baseline --target x86_64-windows` compiles and links a program in one process, with no proof, and its note says that nothing models Windows, so nothing about the program is proved. Only a `rattle` that is built for Windows does it (`bootstrap/windows.sh`); one on Linux refuses and names `link_windows`.

Run it on a Windows machine, with the folder that `bootstrap/windows.sh` wrote and the eight programs that `tests/windows/compiler/reference.sh` wrote (`progs\`): `run.cmd -Build DIR -Programs DIR` (Windows PowerShell 5.1). The standard library is given as built crates, `std\NAME.interface`, `.codegen-interface` and `.object` copied to `NAME.rti`, `.rtc` and `.rto`.

It prints one line for each of seven steps: the eight programs built, run and compared with `expected.txt`, and the note printed; a second build of the same source writing the same bytes and no `.partial` file; a source with one line changed giving a program that prints the new line, with the built crates' files untouched; an error in the source giving exit 1 and its place, and no file left (every step removes its old output first); a program that is still running when it is built again (Windows will not remove it, so the build stops with a message that names the file, and the program, its file and every other file stay as they were); and the options that are refused for Windows (a dev build, `-O3`, `--incremental`, and a build with no `--unproved`); and a build with `--image rattle_host.dll`, which `build` takes for Windows as `link` does, giving a program that runs. The exit code is the number of the first step that failed. `-Plant expected|same|syntax|running` breaks one input on purpose, and the step it belongs to (1, 2, 4, 5) must then fail.

A `build` compiles its sources again each time: it keeps no cache, and only `--incremental` (refused for Windows) keeps state. What a second build saves is the standard library, which is already built.
