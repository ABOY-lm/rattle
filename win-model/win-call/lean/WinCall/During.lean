-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0
import WinCall.Before

/-! What happens to memory while a thread is in a call. The other threads run on, so this is a
sequence of steps of the x86 model's memory with its store buffers. The call is no step of a
processor: only what it does to memory shows. -/

namespace WinCall
open WinUser (Arg)
open X86 (Agent Loc MemEvent Memory Profile)

/-- The bytes that an event writes. -/
def written : MemEvent → Loc
  | .store _ bytes => bytes.loc
  | .rmw _ changes | .walkUpdate changes => changes.map (·.addr)
  | _ => []

def inWritten (spans : List Span) (address : Nat) : Bool :=
  spans.any fun s => s.written && inSpan s address

/-- What the call may write of the program's memory. -/
def mayWrite (P : Program) (thread : Nat) (x : Moment) (args : List Arg) (address : Nat) : Bool :=
  isScratch P thread x args address || inWritten (spans P thread x args) address

/-- Each byte of the program among these is one that the call may write. The rest of memory is
Windows' own, and nothing is said of it. -/
def Allowed (P : Program) (thread : Nat) (x : Moment) (args : List Arg) (loc : Loc) : Prop :=
  ∀ a, P.own a = true → P.place a ∈ loc → mayWrite P thread x args a = true

/-- What the program knows of its other threads, and of what Windows does for their calls. -/
abbrev Rely := Agent Nat → MemEvent → Prop

inductive During (P : Program) (p : Profile) (rely : Rely) (t : Nat) (x : Moment)
    (args : List Arg) : Memory Nat → Memory Nat → Prop
  | done {m} : During P p rely t x args m m
  /-- Windows works on the call, on this processor or another, or by a device. -/
  | call (j : Agent Nat) (e : MemEvent) {m n o} (allowed : Allowed P t x args (written e))
      (step : m.Serve p j e n) (rest : During P p rely t x args n o) : During P p rely t x args m o
  /-- Something else goes on. -/
  | other (j : Agent Nat) (e : MemEvent) {m n o} (isOther : j ≠ .processor t) (relied : rely j e)
      (step : m.Serve p j e n) (rest : During P p rely t x args n o) : During P p rely t x args m o
  /-- A store leaves some buffer. -/
  | lands (j : Agent Nat) {m n o} (step : m.Internal p j n)
      (rest : During P p rely t x args n o) : During P p rely t x args m o

end WinCall
