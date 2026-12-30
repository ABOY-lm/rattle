-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0
module

public import PTXModel.EmittedGroup
public meta import PTXModel.EmittedGroup

/-! `block_sums` of `emitted/group.ptx`, as instructions. -/

@[expose] public section

namespace PTXModel.EmittedGroup.BlockSums

def code : List Instr :=
  [ .ldParam64 0 0, .ldParam64 1 1, .movSpecial 0 .tid, .movShared 2, .cvtaShared 2 2,
    .movSpecial 1 .ctaid, .movSpecial 2 .ntid, .mulLo32 3 1 2, .movSpecial 4 .tid, .add32 5 3 (.reg 4),
    .cvtU64U32 3 5, .mulLo64Imm 4 3 4, .add64 5 0 (.reg 4), .ld32 6 5,
    .cvtU64U32 6 0, .mulLo64Imm 7 6 4, .add64 8 2 (.reg 7), .st32 8 6,
    .movSpecial 7 .ntid, .div32Imm 8 7 2,
    -- 20: the head of the loop
    .setp .gt 0 8 (.imm 0), .braUnless 0 23, .bra 24, .bra 43,
    .barSync 0, .setp .lt 1 0 (.reg 8), .braUnless 1 41,
    .cvtU64U32 9 0, .mulLo64Imm 11 9 4, .add64 12 2 (.reg 11), .mov64 10 (.reg 12),
    .mulLo64Imm 13 9 4, .add64 14 2 (.reg 13), .ld32 9 14,
    .add32 10 0 (.reg 8), .cvtU64U32 15 10, .mulLo64Imm 16 15 4, .add64 17 2 (.reg 16), .ld32 11 17,
    .add32 12 9 (.reg 11), .st32 10 12,
    .div32Imm 8 8 2, .bra 20,
    -- 43: after the loop
    .setp .eq 2 0 (.imm 0), .braUnless 2 51,
    .ld32 13 2, .movSpecial 14 .ctaid, .cvtU64U32 18 14, .mulLo64Imm 19 18 4, .add64 20 1 (.reg 19), .st32 20 13,
    .ret ]

-- The theorem is about the file: the build fails if `code` is not what it says.
#guard match read (include_str "../emitted/group.ptx") "block_sums" [.u64 0, .u64 0] with
  | .ok instrs => instrs == code.toArray
  | .error _ => false

end PTXModel.EmittedGroup.BlockSums

namespace PTXModel.EmittedGroup

/-- `sum_u32` of `emitted/reductions.ptx`, including the input bounds check. -/
def sumU32Code : List Instr :=
  [ .ldParam64 0 0, .ldParam64 1 1, .ldParam32 0 2, .movSpecial 1 .tid,
    .movShared 2, .cvtaShared 2 2, .movSpecial 2 .ctaid, .movSpecial 3 .ntid,
    .mulLo32 4 2 3, .movSpecial 5 .tid, .add32 6 4 (.reg 5),
    .setp .lt 0 6 (.reg 0), .braUnless 0 18,
    .cvtU64U32 3 6, .mulLo64Imm 4 3 4, .add64 5 0 (.reg 4), .ld32 7 5,
    .bra 19, .mov32 7 (.imm 0),
    .cvtU64U32 6 1, .mulLo64Imm 7 6 4, .add64 8 2 (.reg 7), .st32 8 7,
    .movSpecial 8 .ntid, .div32Imm 9 8 2,
    -- 25: the head of the loop
    .setp .gt 1 9 (.imm 0), .braUnless 1 28, .bra 29, .bra 48,
    .barSync 0, .setp .lt 2 1 (.reg 9), .braUnless 2 46,
    .cvtU64U32 9 1, .mulLo64Imm 11 9 4, .add64 12 2 (.reg 11), .mov64 10 (.reg 12),
    .mulLo64Imm 13 9 4, .add64 14 2 (.reg 13), .ld32 10 14,
    .add32 11 1 (.reg 9), .cvtU64U32 15 11, .mulLo64Imm 16 15 4, .add64 17 2 (.reg 16), .ld32 12 17,
    .add32 13 10 (.reg 12), .st32 10 13,
    .div32Imm 9 9 2, .bra 25,
    -- 48: after the loop
    .setp .eq 3 1 (.imm 0), .braUnless 3 56,
    .ld32 14 2, .movSpecial 15 .ctaid, .cvtU64U32 18 15, .mulLo64Imm 19 18 4, .add64 20 1 (.reg 19),
    .st32 20 14, .ret ]

#guard match read (include_str "../emitted/reductions.ptx") "sum_u32" [.u64 0, .u64 0, .u32 0] with
  | .ok instrs => instrs == sumU32Code.toArray
  | .error _ => false

/-- The tests and the repeated-launch theorem use the same launch dimensions, even for an empty input. -/
def reductionBlocks (threads length : Nat) : Nat :=
  max 1 ((length + threads - 1) / threads)

end PTXModel.EmittedGroup
