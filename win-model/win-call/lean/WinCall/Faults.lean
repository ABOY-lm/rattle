-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0
import WinCall.Proofs

/-! Planted faults: wrong calls and wrong functions, each with a proof that the statement refuses it.
AnTT's file has four more, on a worked example. -/

namespace WinCall
open WinUser (Api Arg Reply)
open X86 (Profile)

/-- A function that comes back with another `rdi`. -/
theorem refuses_changed_rdi {P : Program} {A : Assumed} {p : Profile} {rely : Rely} {t : Nat}
    {made : Option Nat} {api : Api} {args : List Arg} {reply : Reply} {x y : Moment}
    (changed : y.user.gpr.get .rdi ≠ x.user.gpr.get .rdi) :
    ¬Returns P A p rely t made api args reply x y :=
  fun returns => changed (returns.registers.kept .rdi rfl)

/-- A caller whose `rsp` was no multiple of 16 at the call. -/
theorem refuses_unaligned {P : Program} {A : Assumed} {rely : Rely} {t : Nat} {api : Api}
    {args : List Arg} {x : Moment} (off : gpr x.user .rsp % 16 ≠ 8) : ¬Starts P A rely t api args x :=
  fun starts => off starts.before.aligned

end WinCall
