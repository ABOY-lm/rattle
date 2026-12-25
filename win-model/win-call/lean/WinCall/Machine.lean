-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0
import WinUser.Api
import WinUser.Bytes
import X86.Machine.Memory
import X86.State.Regs

/-! What the statement needs to know of the program, and how it reads registers and memory. -/

namespace WinCall
open WinUser (Api number)
open X86 (Gpr Memory PAddr UserRegs)

structure Program where
  /-- Where the byte at an address of the process lies in the memory of the x86 model. It stays
  there for the whole call. -/
  place : Nat → PAddr
  /-- The memory that is the program's from the start of the call to its return: its image, its
  stacks and its mappings, but not what the call itself frees or gives. -/
  own : Nat → Bool
  /-- Of that, what is committed and may be read and written. -/
  usable : Nat → Bool
  /-- The lowest address of a thread's stack. -/
  stackLow : (thread : Nat) → Nat
  /-- The import address table. -/
  table : Nat
  /-- Which function each of its slots is for. -/
  imports : (slot : Nat) → Option Api

/-- What no page of Microsoft's says, and a proof has to assume. -/
structure Assumed where
  /-- With this much committed stack below its return address, the function does not run out of it. -/
  stackBytes : Api → Nat
  /-- At some moment of the call, all that the thread stored before it has reached memory. -/
  orders : Api → Bool

/-- A thread between two instructions, with the memory of all threads. -/
structure Moment where
  user : UserRegs
  memory : Memory Nat

/-- The byte that the thread sees at an address, through its own store buffer. -/
def seen (P : Program) (thread : Nat) (m : Memory Nat) (address : Nat) : Nat :=
  ((m.view (.processor thread)).get (P.place address)).toNat

def bytesAt (see : Nat → Nat) (address : Nat) : (count : Nat) → List Nat
  | 0 => []
  | n + 1 => see address :: bytesAt see (address + 1) n

def wordAt (see : Nat → Nat) (address : Nat) : Nat := number (bytesAt see address 8)

def gpr (u : UserRegs) (r : Gpr) : Nat := (u.gpr.get r).toNat

/-- The thread is about to run the first instruction of the function that slot `n` holds. A call or
jump through the slot leads here, and so does one through a register that was loaded from it. -/
def AtImport (P : Program) (thread n : Nat) (x : Moment) : Prop :=
  x.user.rip.toNat = wordAt (seen P thread x.memory) (P.table + 8 * n)

/-- Where the call returns to: the word that `rsp` points to at that moment. -/
def returnAddress (P : Program) (thread : Nat) (x : Moment) : Nat :=
  wordAt (seen P thread x.memory) (gpr x.user .rsp)

end WinCall
