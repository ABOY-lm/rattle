- Start date: 2026-12-22
- RFC PR: (fill in after opening)
- Tracking issue: #1152

# Summary

Add `std::env::set_var` and `std::env::remove_var`. Today the contracts of `var`, `var_os`, `var_bytes`, `vars` and `vars_os` say that the answer comes from the environment that the program *started* with. The first `set_var` makes that false. So this needs a decision about what those contracts say, before code. The proposal: the run keeps an append-only list of changes to the environment, the readers answer from the starting environment with those changes applied, and the starting environment stays available under a name of its own.

# Motivation

Rust programs set variables for the libraries they call and for the programs they start, and tests set one to try both sides of a branch. Rattle can read the environment but not change it, so such a program can't be ported.

It can't be added as an ordinary patch. This is `var_bytes` in `rattle/library/std/src/env.rt`:

```rattle
pub fn var_bytes(name: &[u8]) -> Option<&'static [u8]>
    ensures { specs.env.bytes_of result ≡ specs.env.first_value name.now (specs.env.environment this-call.ends) }
```

`specs.env.environment` is `environment_in` of `rattle/logic/descriptions/src/Io/Started.antt`, which reads the ghost name that "holds it from the start". It is one fixed value for the whole run. With a `set_var` that works as in Rust, `set_var("A", "1")` followed by `var("A")` would have to return both `1` and what the program started with. The proofs of `var` could then not be finished, and an axiom that closed the gap would prove anything.

# Guide-level explanation

```rattle
use std::env;

fn main() {
    // SAFETY: no foreign code in this program reads the environment.
    unsafe { env::set_var("MODE", "fast") };
    println!("{}", env::var("MODE").unwrap());

    unsafe { env::remove_var("MODE") };
    assert!(env::var("MODE").is_err());
}
```

Both have Rust's signatures and are `unsafe`, as in the 2024 edition. Both panic on what Rust documents as a panic: an empty name, a name with `=` or a zero byte, or a value with a zero byte.

A contract that is about the environment picks one of two meanings:

| A clause says | It means |
|---|---|
| `specs.env.environment this-call.ends` | What the program started with, as now |
| `specs.env.HasNow this-call.ends entries` (name proposed) | `entries` is what the start and the changes so far may give |

`var` and the other readers promise the second. A program that never calls `set_var` or `remove_var` can still prove the first about them, from a fact that says there were no changes.

# Reference-level explanation

## The list of changes

A clause can already speak of something that other threads add to: the log of system calls. `rattle/logic/descriptions/src/Io/Known.antt` holds it as a chain of ghost names, each with one link and the next name, and a clause says what is true of every log that the run may have by now. The changes to the environment get a chain of the same kind. A link is a name with `Some value` for `set_var` or with `None` for `remove_var`.

```antt
Change = List ℕ × Option (List ℕ)

changed : List Change → (start : List (List ℕ)) → List (List ℕ)
```

`changed` follows what Rust programs see on Linux. Setting a variable replaces its first entry, or adds one at the end. Removing one takes out every entry with the name.

The contracts become, in words:

- `set_var name value`: after it, the list has this change, and whatever it had before is still in front of it.
- `var name`: there is a list of changes that the run may have by now, no shorter than any that the caller already knows of, and the result is `first_value name (changed changes start)`.
- `vars`: the same, with `variables` in place of `first_value`. The iterator is a snapshot, as in Rust.

Another thread may add a change between two calls, so `set_var` followed by `var` gives the value only to a caller that knows no one else makes changes. That is the same limit that a program has about its log today, and `MayEndAs` in the same file shows how `main` can rule others out.

## How it runs

- The strings from the loader stay as they are, in read-only memory. The changes are in a table in `std`, behind a lock, that is empty until the first `set_var`. A program that has none reads one atomic more per `var`.
- `var_bytes` returns `&'static [u8]`, so a value that it may have given out can never be freed. The table therefore leaks a value that is replaced. The other way is to leave `var_bytes` on the starting environment and document it. See the unresolved questions.
- `temp_dir` and `home_dir` go through `var_os`, so they follow the changes without an edit.
- `process::Command` has a list of changes of its own for the child (`env`, `env_remove`, `env_clear`). What the child inherits has to become the changed environment, with the command's own changes on top.
- Windows has a module of its own, `env.windows.rt`, that keeps the same contract text although "nothing proves them for Windows". It has to get the same table, with names compared without case.

## Steps

1. The chain and `changed` in the descriptions, with the lemma that the list only grows. No contract changes.
2. The readers get the new contracts, over a list that is always empty. This shows what the change costs existing proofs, with no new behaviour.
3. The table, `set_var` and `remove_var`, with tests for replacing, removing, an entry that is there twice, a name with `=`, two threads, and a started program.
4. The same on Windows.

In this repository, step 2 reaches one proved program outside `std`: `rattle/tests/programs/inputs/variable`. Its `main` promises that the exit status is the first byte of `MODE` in `this-call.inputs.environment`, and its proof goes through `var_bytes`. It has to keep that promise word for word, with one more step in the proof: this program makes no changes. If that step is hard to write, the design is wrong. The other places that name the environment's specs are `std`'s own `env` modules, its `conversions` tests and the `echo` program, which uses only the part about arguments. Code outside this repository may depend on them too.

# Soundness and the trusted base

Nothing new should be trusted. The table is ordinary Rattle code, and its contracts are proved like those of the rest of `std`. The definition of `changed` is part of what a reader of a contract has to understand, but a mistake in it makes a contract say something unwanted, not a false proof pass.

The risk is in the other direction: adding `set_var` *without* changing the readers. Then either their proofs fail, which is the good case, or someone marks them as assumed, and the two contracts contradict each other. Steps 1 and 2 come first so that this state never exists.

`Known.antt` and `Started.antt` are part of how a claim is stated, so a reviewer should read step 1 as a change to what claims mean, even though existing claims should keep their meaning word for word.

# Drawbacks

- Every reader's contract gets longer, for a function that few programs should call.
- A program that proves something about `var` has to say that nothing changes the environment. Now it gets that for free.
- A lock in `var` means that a signal handler can't safely call it.

# Alternatives

| Design | Why not |
|---|---|
| Do nothing | Programs that call `set_var` can't be ported. The contracts stay simple. This is a fair answer if porting isn't a goal yet |
| Weaken the readers to say nothing about the value | Loses a proved property for everyone, for the sake of a few |
| `set_var` that readers don't see, only started programs do | Simple and sound, but it has Rust's name with another meaning, which is worse than not having it |
| A value that owns the environment, passed to each reader | The strongest contracts, with no lock. But no Rust code has it, so nothing ports |
| `set_var` that needs a proof that no reader's result is used later | Can't be checked across crates |

# Prior art

- Rust: both functions became `unsafe` in the 2024 edition, because C's `getenv` in another thread may read while they write. `std` has a lock, but C code doesn't take it.
- C: `setenv` need not be safe to call from several threads, and what `getenv` returned may be overwritten.

# Unresolved questions

To settle here:

1. Is porting programs that call `set_var` worth a longer contract on every reader? If not, this RFC should be declined, and the two checklist rows should say so.
2. Should `var_bytes` follow the changes and leak replaced values, or stay on the starting environment?

Can wait for the implementation:

3. The names `HasNow`, `Change` and `changed`.
4. Whether foreign code linked into a program should see the changes through C's `environ`. This RFC says no. That would leave the functions `unsafe` only to match Rust.

# Revisions

- 2026-12-22: first draft.
