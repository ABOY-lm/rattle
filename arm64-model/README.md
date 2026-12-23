# AArch64 (A64) integer model

A Lean 4 model of 64-bit A64 user mode, in the style of `x86-model/x86/lean`. It
has no dependencies beyond Lean core. Tracking issue:
[#7](https://github.com/openrattleorg/rattle/issues/7).

## Scope

64-bit A64, user mode. Decode, encode and execute for:

- `ADD`/`SUB`, immediate and register variants (the register variant takes
  an LSL shift amount only)
- `MOVZ`/`MOVK`
- `LDR`/`STR`, immediate unsigned offset (scaled by 8)
- `LDP`/`STP`, 64-bit, signed offset, pre-index and post-index (imm7
  scaled by 8), so `stp x29, x30, [sp, #-16]!` and `ldp x29, x30, [sp],
  #16`; the CONSTRAINED UNPREDICTABLE encodings (writeback onto `Rt` or
  `Rt2`, `LDP` into one register twice) do not decode
- `B`, `BL`, `RET`; `RET` ignores bits 63 to 56 of its target, as Linux
  does with top-byte ignore (the tag stays in the source register)
- `ADDS`/`SUBS`, immediate and register (LSL only), which set NZCV;
  `CMP` and `CMN` are these with `Rd = 31`
- `AND`/`ORR`/`EOR`/`ANDS`, shifted register (LSL only); `MOV Xd, Xm`
  is `ORR Xd, XZR, Xm` and `TST` is `ANDS` with `Rd = 31`
- `B.cond` (all sixteen condition codes), `CBZ`/`CBNZ`, `TBZ`/`TBNZ`
- `AND`/`ORR`/`EOR`/`ANDS`, immediate: any 64-bit bitmask immediate
  (`and x0, x1, #0xff`, `mov x0, #0x5555555555555555`, `tst x1, #0xf0`);
  encodings that name no mask do not decode
- `ADD`/`SUB`/`ADDS`/`SUBS`, extended register: `Rm` zero- or
  sign-extended from a byte, halfword, word or doubleword, then shifted
  left by 0 to 4 (so `add x0, x1, w2, sxtw #3` and `add sp, sp, x1`)

State: NZCV, 31 general-purpose registers, SP, PC, and two partial maps:
`code`, keyed by 4-aligned instruction addresses, and `mem`, keyed by byte
addresses. `step` yields `none` on a fetch miss or an undecodable word; no
faults are modelled. An LDR from an unmapped address reads as zero.

Register 31 means what real A64 says for each field. It is SP as the base
of `LDR`/`STR`/`LDP`/`STP`, as `Rd` or `Rn` of `ADD`/`SUB` immediate or extended
register (so `MOV` to and from SP), as `Rn` of `ADDS`/`SUBS` immediate or
extended register (so `CMP SP, #n`), and as `Rd` of `AND`/`ORR`/`EOR`
immediate (so `and sp, x1, #0xfffffffffffffff0`). Everywhere else it is XZR: reads
yield zero and writes are discarded. An SP that is not 16-byte aligned is
not checked; hardware faults on a load or store through one.

Out of scope: 32-bit variants, shifted-register
forms beyond LSL, the inverted logical forms (`BIC`, `ORN`, `EON`, `BICS`),
other loads and stores (`LDNP`/`STNP`, 32-bit and byte forms, register
offsets, `LDUR`/`STUR`, pre- and post-index `LDR`/`STR`), the system and
SIMD instruction spaces, and faults, including the SP alignment fault.

## Encodings

The field layouts follow the A64 encoding space. Test anchors are in
`test/A64Test/Anchors.lean`. The forms in scope also match instructions
assembled with llvm-mc (LLVM, Apache 2.0 WITH LLVM-exception), used only as
a check. No specification text is copied.

## Building and testing

With elan and the pinned toolchain:

    lake build

The tests are Lean theorems: the anchors, encode/decode round-trips for
every form, and execution sequences with hand-computed results — checked
when `A64Test` builds, in the style of x86-model's example library.

## Co-simulation

Not done yet: the model has not been run against ARM64 hardware or Sail-arm.
Tracked in #7.
