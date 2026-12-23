# Replay one A64 instruction at a time

From `arm64-model/`, on any host with the pinned Lean toolchain:

```sh
lake build
lake env lean test/A64Test/Hardware.lean
```

A clean build runs the replay as part of `A64Test`. Run the second command
after editing just the TSV, since Lake can reuse a cached module. It reads
the current file and exits silently on success. A failure names the case
and the first difference. Neither command executes the C recorder.

## Record again on Linux AArch64

From the same directory on a native little-endian AArch64 Linux system:

```sh
sh ./test/hardware/record.sh
```

The script takes the first seven columns of `cases.tsv`, checks their SHA-256,
builds the recorder in a temporary directory, runs it twice and diffs both
recordings against each other and the checked-in text. It leaves the file
alone. The digest guards against accidental edits. **Review the words and
their inputs before running them.** The recorder executes machine code in
its own process and provides no isolation from untrusted input.

Use GCC with static libc, an executable temporary directory and a kernel
with `MAP_FIXED_NOREPLACE`. The process needs fixed virtual addresses,
a writable executable code page and ordinary delivery of signals including
`SIGTRAP`. A signal handler sets the initial state. The next breakpoint
captures the result, including the target PC for a taken branch.

## What the comparison covers

The 35 rows are independent. There are 22 integer cases, five branches and
eight aligned 64-bit loads and stores, including pairs and base writeback.
They were recorded again on 22 December 2026 on Apple Silicon running
AArch64 Linux in Docker's VM (Linux 7.0.14-linuxkit, GCC 13.3.0). Both
recordings matched. This is a finite hardware comparison on one CPU family.

The ten tab-separated fields are the recorder's text format:

```text
id  class  inst  asm  word  in  memin  out  memout  end
```

`inst` and `asm` are labels. The test puts the 32-bit hex `word` at
`0x200000000800` and calls `A64.step` once. It checks X0 through X30, SP,
PC and all four NZCV bits. The recorder prints every named or changed
register. Omitted general registers are zero and the default SP is
`0x300000001080`. N is the high bit of the flag digit.

For memory cases, `memin` gives the base address and 256 bytes in address
order. `memout` gives the same bytes after the instruction. The test compares
all 32 little-endian words at byte addresses eight apart, including unchanged
words. The test does not observe model writes outside that window. Other
cases have no data window (`-`). Only rows ending in `ok` are accepted.
Faults, system calls and unaligned accesses are outside this set.

## Source and scope

[The recorder and original samples](https://github.com/parasxos/rattle-arm64/tree/d2b5618580957cf53fb0bb60079857e06c39df39/rattle/compiler/backend/aarch64/model/tests/vectors)
are under Apache-2.0. `record.c` is unchanged. The rows retain their IDs and
the first ten fields from `sample/integer.tsv`, `sample/control.tsv` and
`sample/memory.tsv`. The headers and empty note column were removed.
No Sail specification or code is used.

One boundary case in that source is worth keeping separate. In
`control-01163`, `ret` (word `d65f03c0`) branches to X30 with a tagged
address. The recorded PC is `0x0000200000000808`. The model clears the top
byte of a `RET` target and keeps the tag in X30. This case is not in
`cases.tsv`, because `record.sh` pins its digest; it lives in
`test/A64Test/RetTag.lean`. The replay compares PCs exactly, without masking
the top byte. The 35 cases use untagged targets.
