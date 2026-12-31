- Start date: 2026-12-30
- RFC PR: #8991
- Tracking issue: #1612

# Summary

This RFC narrows soundness class `C116` (`antt/docs/soundness-record.md:18,412`) in three layers: (1) forbidding tactics, `unfold … in`, and budget/cache-sensitive instance search directly inside `axiom` signatures; (2) enforcing fail-closed propagation of kernel and elaborator resource limits (`⊥`) across conversion, batched clause checks, and tactic proof checks so a limit can never trigger a fallback branch; and (3) tracking transitive `choice-sensitive` taint bits separately for each definition's type and body so that any `axiom` whose signature or `unfolding` cone depends on a budget- or order-sensitive elaboration choice is rejected with a provenance chain naming the exact offending construct and dependency path. Host-supplied file/library ordering remains outside this RFC.

# Motivation

In AnTT, an `axiom` is part of what a project explicitly trusts (`--allow-axioms`, `antt-project.json`). For that trust boundary to mean what the author wrote, the term the kernel receives for an allowed `axiom` must not silently shift across runs, caches, unfolding orders, step limits, or interfaces vs. sources.

`C116` records that today what AnTT fills in — **in or beneath** an allowed axiom's statement — can depend on:

1. **Direct synthesis in `axiom` signatures:** `antt/crates/antt-refiner/src/decl.rs` currently rejects only pretypes, holes, and hidden names inside an `axiom` type. Tactics (`grind`, `simp`, `first_of`, …), `unfold … in`, and budget-sensitive instance searches are still accepted directly inside an `axiom` statement.
2. **Limit-dropping fallbacks in the elaborator:** resource limits hit during conversion, batched checks, or tactic proof verification must fail closed instead of being coerced into a negative answer or fallback branch. *(Per `#1612`, specific live limit-drop sites identified in the `5c81bddb7` audit were reported privately via GitHub Security Advisories and are intentionally omitted from this public RFC.)*
3. **Definitions *beneath* axioms (`unfolding` cones):** even if direct `axiom` signatures are clean — and our census at `5c81bddb7` shows all 6 non-test `axiom` declarations across 4 files (`Axiom.antt`, `prim.core.antt`, `coded/src/Choice.antt`, `tools/translate/base/src/Base/Choice.antt`) are already free of tactics, `unfold … in`, and synthesized instances — a definition opened via `unfolding` beneath an allowed axiom can invoke `grind`, `grind_qf`, `simp`, `first_of`, etc. at a data position. `soundness-record.md:18` notes that `⊥` has already been derived at default limits in roughly ten made-up shapes this way.

The real ecosystem migration cost for Layers 1 and 2 is **0 non-test declarations** across `41,644` tracked `.antt` files. Layer 3 needs a settled contract in this RFC: what counts as a budget- or order-sensitive choice, how the checker records it across module artifacts (`.oantt` / `.iantt`), and what authors see when an axiom is refused.

# Guide-level explanation

Once this RFC lands, three rules govern `axiom` declarations and resource limits:

1. **Keep `axiom` statements direct.** Write an `axiom`'s type using explicit definitions, universe `{ℓ}` binders, and structural implicits. Calling a tactic (`grind`, `simp`, `first_of`, …), writing `unfold … in`, or triggering a budget-sensitive instance lookup directly inside an `axiom` type is rejected with an error naming the construct:

   ```text
   error[TacticInAxiomStatement]: `grind` cannot appear in an `axiom` statement
    --> src/Foo.antt:4:18
     |
   4 | axiom bad : Eq (grind) zero
     |                  ^^^^^
   note: lift the term into a definition if needed, or state the axiom directly
   ```

   Binding an instance-implicit parameter *inside a record type* referenced by an axiom (such as `Eps.pick : (α : Type ℓ) ⦃c : Coded α⦄ → ∥ α ∥₁ → α`) remains allowed, because binding `⦃...⦄` performs no instance search.

2. **A limit always fails — it never falls through.** Whenever the kernel or elaborator hits a step, memory, stack, byte, nesting, or body limit inside a comparison, batched clause check, or tactic proof check, the declaration fails with `ResourceLimit` rather than treating the question as `false` and trying another clause or `first_of` branch.

3. **No choice-sensitive definitions beneath an `axiom`.** If a definition uses a construct whose elaborated term may depend on step limits, unfolding order, or search counts (for example `grind` / `grind_qf` choosing a value at data, `simp` / `rw` / `search` choosing among lemmas or places past a bound, `first_of` choosing an entry, or a tactic-filled `unfold … in`), the checker marks that definition **choice-sensitive** — and propagates the mark transitively through its signature and `unfolding` cone. Normal theorems and functions may freely use such definitions. Only an `axiom` is refused if its signature or `unfolding` cone touches one:

   ```text
   error[ChoiceSensitiveAxiomCone]: axiom `Foo.bad` rests on a choice-sensitive definition
    --> src/Foo.antt:12:7
     |
   12 | axiom bad : P helper
      |       ^^^
   note: provenance:
     `Foo.bad` references `Foo.helper` (in its type)
     `Foo.helper` unfolds `Foo.pick` (via `unfolding` line)
     `Foo.pick` used `grind` at a data position (src/Foo.antt:5:12)
   help: replace the tactic in `Foo.pick` with an explicit term, or seal `Foo.pick` so `Foo.bad`'s statement does not unfold it
   ```

# Reference-level explanation

## Layer 1 — Direct `axiom` signature restriction

- **Scope:** Any declaration with `sealing.axiom == true` in `antt/crates/antt-refiner/src/decl.rs`.
- **Mechanism:** Set a dedicated read-mode flag `in_axiom_statement = true` (separate from the existing signature-reading mode used for hole-standing assumed signatures) while checking an axiom's signature and `unfolding` guard.
- **Rejected directly in `axiom` statements:**
  1. Any tactic call (including `grind`, `grind_qf`, `simp`, `rw`, `rw⁻¹`, `grw`, `cc`, `omega`, `search`, `hlevel`, `assumption`, `reify`, `first_of`, and plug-in tactics).
  2. Any `unfold … in` expression (`Text::Unfold`).
  3. Any instance search that is not purely structural (Phase 1 simplification: reject **all** synthesized instance lookups directly inside an `axiom` signature; 0 non-test declarations affected).
- **Explicitly allowed:**
  - Universe binders `{ℓ}` and explicit universe instantiation `{ℓ, ℓ'}`.
  - Implicit parameter *binders* (`{x : A}` and `⦃c : C⦄` in `axiom` or referenced `record`/`data` types).
  - Plain structural implicit arguments forced directly by unification without instance lookup or tactics (if a structural implicit unfolds a choice-sensitive definition, Layer 3 catches it).
- **Diagnostics:** One dedicated error variant per class naming the exact construct and source span (`TacticInAxiomStatement`, `UnfoldInAxiomStatement`, `InstanceSearchInAxiomStatement`).

## Layer 2 — Fail-closed limit propagation (`⊥`)

**Invariant:** For every call to the kernel or elaborator evaluator made during checking, unification, clause confirmation, or tactic execution, a `ResourceLimit` result (`Stopped::Limit`, `Answer::Limit`, `Said::Limit`, or `at_a_limit(&no)`) must propagate as failure (`⊥`) and must **never** be coerced into `false`, `Differs`, `TypeMismatch`, `IllTyped`, or `None` to trigger another branch.

Implementation requirements (tracked and patched privately per `#1612` before public disclosure):

1. Every unification/constraint entry point propagates `ResourceLimit` immediately and never overwrites an existing failure.
2. Every clause-confirmation / batched kernel check propagates `ResourceLimit`, declined, and internal errors unconditionally instead of falling back to per-clause execution.
3. Every tactic proof-check boundary distinguishes kernel resource limits from ill-typed proof terms so a limit always aborts rather than triggering backtracking or `first_of`.
4. Lookup paths distinguish suggestion-only fallbacks from committed elaborations, keeping committed lookups fail-closed.

## Layer 3 — Definitions beneath axioms (choice-sensitivity tainting)

### What counts as choice-sensitive (`C`)

Because an `unfolding` line can open a definition that is otherwise sealed (`f.@unfolding`, see `antt/crates/antt-elab/src/by_need.rs:13,125-138`), each declaration `d` carries **two separate bits** — **`type_choice_sensitive(d)`** and **`body_choice_sensitive(d)`** — plus a **required** provenance witness `(kind, span, optional_dep)` whenever either bit is `true`:

1. **Direct trigger during elaboration of `d`'s type (`type_choice_sensitive`) or body (`body_choice_sensitive`):**
   - A tactic filled a goal or premise where a **data** value or unforced instance was chosen (`grind`, `grind_qf`, `search`, `simp`, `rw`, `rw⁻¹`, `grw`, `cc`, `omega`, `hlevel`, `assumption`, `reify`, or a plug-in tactic). Under the v1 default, this applies to all tactic-filled terms including purely propositional (`IsProp`) proofs that hit no bound; see Unresolved Question #1 for a possible future exemption.
   - A tactic hit an internal bound/count/cut that changed which branch or lemma was tried (`chose-data`, `first_of` passing over a call that broke off at a ceiling or left an argument blank, `met_a_bound`).
   - An `unfold … in` occurred whose constant choice depends on free/idle variables or comparison size.
   - An instance lookup selected among multiple candidates by import/line order or fell back after a refusal.
2. **Transitive propagation (cone rule):**
   - `type_choice_sensitive(d)` is set if `d`'s **type** mentions any item `e` with `type_choice_sensitive(e)` — or if `d`'s type opens `e`'s body via an `unfolding` / `abbrev` path and `body_choice_sensitive(e)` is set.
   - `body_choice_sensitive(d)` is set if `d`'s **body** mentions any item `e` with `type_choice_sensitive(e)` — or if `d`'s body opens `e`'s body (via `abbrev`, `unfoldable`, or an `unfolding` line) and `body_choice_sensitive(e)` is set.
   - Crucially, a *sealed* theorem or lemma whose **type** is clean and whose **proof body** uses `grind`/`simp`/`first_of` (including a purely propositional `simp` proof under the v1 default) records `type_choice_sensitive(d) = false` and `body_choice_sensitive(d) = true`: it does **not** taint an `axiom` unless an `unfolding` line actually opens `d`'s body beneath that `axiom`.

### How the checker records and persists it

- Add two compact per-item flags (`type_choice_sensitive`, `body_choice_sensitive`) to declaration rows (`Declared` in `antt-tree`/`antt-elab`), defaulting to clean (`false`) for core `.core.antt` primitives, with a **required** provenance record for each flag that is `true` (clean declarations carry no provenance entry).
- Persist both bits — and the required provenance record for every `true` mark — in `.oantt` module artifacts and `.iantt` interface files (`antt-formats` envelope bump, per `antt/docs/packaging.md` §4.3a).
- **Missing mark fails closed (format version bump + row validation):** an artifact or interface written before these marks existed — or produced by a tool that does not record them — is **refused by its format version**. In addition, readers **must validate every applicable declaration row** even when the format version matches, refusing the artifact or interface if either `type_choice_sensitive` or `body_choice_sensitive` is absent or if a `true` mark lacks its provenance record (never reading a missing field as clean).
- **Cache reuse must depend on taint reads:** every `type_choice_sensitive` and `body_choice_sensitive` mark consulted during checking — including marks reached transitively through `unfolding` cones — must be recorded in the checker's reuse reads alongside the elaborated type/body terms. A taint-only change (even when the elaborated term is unchanged) must invalidate every dependent cached record and force a recheck so a cached `axiom` can never skip `ChoiceSensitiveAxiomCone`; when all recorded marks and terms are unchanged, cache reuse remains allowed.
- For **linked interfaces vs. sources**: because both bits are part of the checked interface summary and recorded in reuse reads, a downstream module checking against an `.iantt` interface enforces the exact same axiom cone rule as checking against source — without needing the upstream proof body.
- When `antt print --standalone` or `antt report` runs on a project, include both flags in the trust/axiom diagnostics when an axiom is inspected or rejected.

### When the checker refuses

- **Only at `axiom` admission** (not when defining helper lemmas or functions): after `d`'s signature (and its group's `unfolding` line, if any) is elaborated, check every referenced item `e` in `d`'s type and unfolding cone. If `type_choice_sensitive(e)` is true — or `body_choice_sensitive(e)` is true for any `e` whose body is opened in `d`'s cone — reject `d` with `ChoiceSensitiveAxiomCone` and print the shortest provenance chain from `d` to the originating construct and source span.
- **No silent downgrade:** an `axiom` that depends on a choice-sensitive definition cannot be allowed by `--allow-axioms` unless an explicit, separate flag is introduced (see Unresolved Question #3; default is **hard refusal**).

## Implementation plan (reviewable PRs)

1. **Private fixes (Layer 2):** Fix the live limit-drop sites coordinated privately via GitHub Security Advisories, each with a failing regression test.
2. **PR (Layer 1):** Add `in_axiom_statement` guard in `decl.rs` rejecting tactics, `unfold … in`, and synthesized instance searches in `axiom` signatures, with one test per case.
3. **PR (Layer 3a):** Add `type_choice_sensitive` / `body_choice_sensitive` taint flags + provenance tracking in `antt-refiner` / `antt-tactics` and enforce them at `axiom` declarations (in-memory, single-crate).
4. **PR (Layer 3b):** Persist `type_choice_sensitive` / `body_choice_sensitive` (and required provenance) in `.oantt` / `.iantt` artifacts (`antt-formats` envelope), record taint reads in cache reuse dependencies, and add interface-vs-source parity plus warm-cache taint-only invalidation tests.
5. **PR (Docs):** Update `antt/docs/soundness-record.md` (`C116`), `rattle/docs/THREAT_MODEL.md`, and `antt/docs/elaborator/codes/`.

# Soundness and the trusted base

- **What stops being trusted:** Implicit assumptions that kernel limits inside unification/clause batching are harmlessly retried, and that definitions opened beneath an `axiom` contain only deterministic, limit-independent terms.
- **What becomes trusted:** Nothing new enters the kernel's trusted base (`kernels/judge` and `kernels/proved` are unchanged). The taint flags live in the elaborator and artifact envelope (already trusted for elaborating surface syntax to kernel terms and for cache integrity per `antt/docs/what-accepted-says.md`).
- **Why this cannot make a false proof pass:** Every layer strictly *rejects* inputs that were previously accepted (monotonic restriction). It adds no admission path, weakens no kernel rule, and never skips a kernel check.
- **Threat model update:** Update `rattle/docs/THREAT_MODEL.md` alongside Layers 1 and 3 to record the narrowed `C116` surface (noting remaining host-level ordering items outside this RFC, such as lent files/libraries in another order).

# Drawbacks

- **Artifact format bump:** Persisting `type_choice_sensitive` / `body_choice_sensitive` in `.oantt` / `.iantt` requires a one-time format version bump and cache invalidation.
- **Potential false positives in Layer 3:** A definition marked `abbrev` or `unfoldable` that uses a deterministic proof tactic (for instance, `rw` proving an irrelevant `IsProp` field inside a record constructor) could taint an `axiom` that mentions the record type unless `IsProp` erasure or a narrow allowlist is supported.
- **Does not by itself solve host ordering:** As `soundness-record.md:18` notes, lent files/libraries supplied in different orders by a host remain a separate front-end/host concern.

# Alternatives

1. **Full limit/order monotonicity checking (`E(w) ∈ {R(w), ⊥}`):**
   - *Pros:* Accepts strictly more programs (any tactic that happens to produce the same term under all limits/orders passes).
   - *Cons:* Hard to decide statically, expensive to verify dynamically (requires replay under altered limits/orders), and brittle as new tactics or memo tables are added. Tainting is sound, cheap (`O(1)` per dependency edge), compositional across `.iantt` interfaces, and gives clear diagnostics.
2. **Blanket syntactic ban on all tactics in any `abbrev` / `unfoldable` body:**
   - *Pros:* Simpler than tainting.
   - *Cons:* Breaks legitimate non-axiom libraries that use `simp`/`grind`/`rw` inside `abbrev`/`unfoldable` helpers without ever placing them beneath an `axiom`.
3. **Do nothing:**
   - Leaves `C116` open as an `F` (false-statement) soundness class where `⊥` can be accepted at default limits under allowed axioms.

# Prior art

- **Lean 4:** Forbids `sorry`/tactics directly inside `axiom` declarations (axioms have only a type, never a proof body), and tracks axiom usage transitively via kernel constants (`#print axioms`). However, Lean still allows tactics inside type expressions and `abbrev`s via `by`, which can produce limit- or order-sensitive definitions beneath an axiom — the exact gap Layer 3 closes.
- **Agda:** Restricts `postulate` to type signatures (no clauses), while still allowing instance search (`{{...}}`) and reflection macros inside types; `--safe` restricts unsafe features transitively across modules via interface flags (closely analogous to Layer 3's persisted `type_choice_sensitive` / `body_choice_sensitive` bits).
- **Coq / Rocq:** `Axiom` / `Parameter` declarations take types without proof scripts, and the kernel checks terms independently of `Ltac`, though `Ltac` terms/typeclass resolution inside a definition unfolded by an `Axiom` type can similarly shift meaning across resolution order.
- **F* / Verus:** Distinguish pure spec/ghost contexts from SMT-dependent proofs and track effect/totality qualifiers transitively across module interfaces — the same compositional design pattern used in Layer 3.

# Unresolved questions

1. **Should `IsProp` proof fields inside `abbrev` / `unfoldable` bodies avoid tainting?** Safe default for v1: taint *all* tactic-filled terms in `unfolding` cones, and only exempt `IsProp` if real libraries hit false positives.
2. **How should batched clause checks behave when a combined check hits a limit?** Default recommendation: fail closed unconditionally, matching "a limit fails, and never falls through", unless existing suites rely on per-clause execution at default limits.
3. **Should there be an escape hatch flag (e.g., `--allow-choice-sensitive-axioms`) for fuzzers or legacy experiments?** Recommended default: **no** for production checking (keep the trust boundary crisp).
4. **How should tactic memo collisions and plug-in tactics interact with tainting?** Recommended default: conservatively mark any plug-in tactic output inside an `unfolding` cone as `choice_sensitive` unless the plug-in explicitly certifies determinism.
5. **Exact diagnostic codes and wording:** Confirm `TacticInAxiomStatement`, `UnfoldInAxiomStatement`, `InstanceSearchInAxiomStatement`, and `ChoiceSensitiveAxiomCone` against `antt/docs/elaborator/codes/` conventions and RFC `0184` (diagnostic index).

# Revisions

- 2026-12-30: first draft, informed by the `5c81bddb7` audit of `#1612`.
- 2026-12-31: redacted live limit-drop file/line details from the public RFC text per `@manelsen` on `#1612` (reported privately via GitHub Security Advisories).
- 2026-12-31: narrowed summary wording from "closes" to "narrows" `C116` (host ordering remains outside scope), filled in `RFC PR: #8991`, split Layer 3 taint into `type_choice_sensitive` and `body_choice_sensitive` (since `unfolding` can open a sealed definition via `f.@unfolding`), and specified that artifacts missing these marks are refused by format version bump.
- 2026-12-31: aligned the v1 `IsProp` proof-body wording with Unresolved Question #1 (all tactic-filled terms are marked in v1 by default), required provenance persistence whenever a mark is `true`, and required per-row validation that both marks are present even when the format version matches.
- 2026-12-31: required cache reuse reads to include every `type_choice_sensitive` / `body_choice_sensitive` mark read directly or transitively through `unfolding` cones so a taint-only edit invalidates cached dependent axioms (while unchanged marks still allow reuse).
- 2026-12-31: aligned remaining single-flag wording (`type_choice_sensitive` / `body_choice_sensitive`) and normalized `antt/docs/packaging.md` and `by_need.rs:13,125-138` citations.
