-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0
import WinCall.After
import WinCall.During
import WinUser.Step

/-! The second event of a call, its return, and how the two fit the events of WinUser. -/

namespace WinCall
open WinUser (Api Arg Effect Event Outcome Reply State argNumber find row run step)
open X86 (Profile UserRegs)

def HoldsOutput (see : Nat → Nat) (start : Nat) : Option (List Nat) → Prop
  | none => True
  | some b => bytesAt see start b.length = b

/-- What the reply says was written for each argument from `k` on is in its buffer. `old` and `u` are
those of the start, which say where the buffers are. -/
def OutputsAt (old see : Nat → Nat) (u : UserRegs) :
    (k : Nat) → List Arg → List (Nat × List Nat) → Prop
  | _, [], _ => True
  | k, _ :: args, outputs =>
    HoldsOutput see (argumentWord old u k) (find k outputs) ∧ OutputsAt old see u (k + 1) args outputs

/-- How many bytes of zeros the call gives: those of `VirtualAlloc`, if it succeeds. -/
def zerosGiven : Effect → List Arg → Reply → Nat
  | .allocates, args, reply => if reply.result == 0 then 0 else (argNumber args 1).getD 0
  | _, _, _ => 0

/-- `WinUser.Event.finish t reply`, for the call that started at `x`. -/
structure Returns (P : Program) (A : Assumed) (p : Profile) (rely : Rely) (t : Nat) (api : Api)
    (args : List Arg) (reply : Reply) (x y : Moment) : Prop where
  registers : After (returnAddress P t x) x.user y.user
  result : gpr y.user .rax % 2 ^ resultBits (row api).returns = reply.result
  /-- All steps of memory from the start to the return, with one moment between them. The named
  assumption: at that moment, the thread's earlier stores have reached memory. -/
  memory : ∃ middle, During P p rely t x args x.memory middle ∧
    During P p rely t x args middle y.memory ∧
    (A.orders api = true → middle.drained (.processor t) = true)
  outputs : OutputsAt (seen P t x.memory) (seen P t y.memory) x.user 0 args reply.outputs
  behind : bytesAt (seen P t y.memory) reply.result reply.behind.length = reply.behind
  zeros : ∀ i, i < zerosGiven (row api).effect args reply →
    seen P t y.memory (reply.result + i) = 0

/-- The two events in a run of WinUser, with those of other threads between them. -/
def InProcess (t : Nat) (api : Api) (args : List Arg) (reply : Reply) (s u : State) : Prop :=
  ∃ entered between reached, step s (.start t api args) = .next entered ∧
    run entered between = .next reached ∧ step reached (.finish t reply) = .next u

end WinCall
