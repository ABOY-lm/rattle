-- SPDX-License-Identifier: Apache-2.0
import A64

namespace A64Test.RetTag

/-! Linux A64 ignores the top byte of a branch target. RET X30 with a tagged
X30 must set PC to the untagged address and leave X30 unchanged. This case is
kept out of `test/hardware/cases.tsv` because `test/hardware/record.sh` pins
its digest; the 35 hardware cases stay as recorded. -/

open A64

-- X30 = 0x2a00200000000808, RET X30 (word 0xd65f03c0) at PC 0x200000000800.
-- Linux recorded PC = 0x0000200000000808 and kept the tag in X30.
def retTagState : State :=
  { regs := fun i => if i.val == 30 then 0x2a00200000000808 else 0
    sp := 0
    pc := 0x200000000800
    code := fun a => if a == 0x200000000800 then some 0xd65f03c0 else none
    mem := fun _ => none }

theorem retIgnoresTopByte :
    (step retTagState).map (fun s => (s.pc == 0x0000200000000808)
      && (readReg s 30 == 0x2a00200000000808)) = some true := by decide

end A64Test.RetTag
