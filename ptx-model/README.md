# ptx-model

A deliberately small Lean model for a PTX-like f32 vector-add kernel. It is an
executable model and a set of checked examples, not a complete PTX ISA model.

## Included subset

- global f32 loads and stores with 4-byte alignment and bounds checks;
- f32 addition and unsigned 32-bit address arithmetic with `UInt32` wrapping;
- an unsigned comparison and a conditional branch;
- private registers, a program counter, and a finite shared global memory;
- sequential execution of threads with fuel-bounded interpretation;
- 1D grid/block launch structures, overflow-free launch validation and ceiling division matching RFC #74 (`PTXModel/Grid.lean`);
- traced sequential grid execution (`runGridTraced`) and data-race / bounds checking (`PTXModel/RaceCheck.lean`);
- an executable co-simulation driver (`ptx-cosim` in `PTXModel/Main.lean`) and Python CUDA Driver API harness (`cosim/run_cosim.py`);
- a CTA-level model (`PTXModel/Barrier.lean`, checked tests in `PTXModel/BarrierTests.lean`) with `.shared` and `.global` address spaces (`MemSpace`), explicit `AtomMem` (`List UInt32`) atomic counter cells, phase-locked `bar.sync` execution (`runCtaPhased`), barrier-divergence detection (early `ret` vs `bar.sync`, mismatched barrier IDs), phase-scoped data-race detection (`checkPhaseRaceFree`, with pure proofs `ctaConflicts_symm` and `ctaConflicts_irrefl`), scoped `atom.add.u32` (`cta` | `gpu` | `sys`), and generic power-of-two tree reduction (`reduceSumCtaCode`).

The vector-add example stores three contiguous vectors in one memory allocation.
The tests check the result, out-of-bounds threads, sentinel cells beyond `count`,
invalid and overflowing launch configurations, invalid addresses, binary32
rounding, signed zeros, synthetic traces, and a deliberately racy kernel.
The CTA barrier/atomic tests check 1-, 4-, and 8-thread `.shared` tree
reductions, divergent barrier exit, mismatched barrier IDs, missing-barrier
shared-memory races (uniform barriers with a phase-0 race), CTA-scoped
`atom.add.u32`, mixed atomic/non-atomic conflicts, cross-space and cross-phase
isolation, `shr.u32` shifts `>= 32`, `-0.0` preservation, and binary32
tree-reduction order (`2^24 + 1`).

## Build and check

From this directory, with Lean 4.33.1 installed through elan:

```sh
elan toolchain install leanprover/lean4:v4.33.1
elan run leanprover/lean4:v4.33.1 lake build
elan run leanprover/lean4:v4.33.1 lake build PTXModel
elan run leanprover/lean4:v4.33.1 lake exe ptx-cosim --self-test
elan run leanprover/lean4:v4.33.1 lake exe ptx-cosim --reduce 4 3f800000,40000000,40400000,40800000
```

`lakefile.lean` (owned by `@noler-projects` in `.github/CODEOWNERS`) adds the
`ptx-cosim` executable target rooted at `PTXModel.Main` and sets `PTXModel`'s
`globs` to `#[.one `PTXModel]` so `lake build PTXModel` stays library-clean.
No `lakefile.lean` changes are needed to add `Barrier.lean` and
`BarrierTests.lean` because both are imported by `PTXModel.lean`.

## Hardware co-simulation (#22, #297)

GPU compute in Rattle is a research item at assurance level **A1**: the vendor's
PTX compiler (`ptxas` / driver JIT), CUDA driver, firmware, and GPU hardware are
trusted. `cosim/run_cosim.py` uses only the Python standard library (`ctypes`
against `nvcuda.dll` on Windows or `libcuda.so.1` on Linux) and compares every
output 32-bit IEEE-754 word bit-for-bit between `ptx-cosim` and the GPU:

- `vector_add` (8 cases): checks `race_free == true`, `oob_writes == 0`, and untouched sentinel padding.
- `reduce_sum` (9 cases, `.shared` + `bar.sync 0` tree reduction): checks `uniform == true`, `race_free == true`, exact phase count (`log2(blockX) + 2`), and bit-exact IEEE-754 output matching the tree order `s[tid] += s[tid + stride]`.

```sh
# CPU-only CI check (no GPU required)
python cosim/run_cosim.py --lean-only

# Require a live CUDA GPU (skips with exit 0 if --require-gpu is omitted)
python cosim/run_cosim.py --require-gpu
```

### Tested hardware output

On **NVIDIA GeForce RTX 5070** (`sm_120`, driver API version `13040`, `ptxas`
V13.3.33):

- `lake exe ptx-cosim --self-test`: `{"ok":true,"self_test":"passed"}` (covers `vector_add` multi-block, `count=0`, `2^24 + 1`, racy store, hex codec, plus CTA reduction, divergent barrier, mismatched barrier ID, missing-barrier race, scoped `atom.add.u32`, and mixed atomic/non-atomic conflict).
- `lake exe ptx-cosim --reduce 4 3f800000,40000000,40400000,40800000`: `{"ok":true,"uniform":true,"race_free":true,"phases":4,"out":"41200000"}`
- `python -B cosim/run_cosim.py --lean-only`: `lean-only PASSED (17/17 cases: 8 vector_add + 9 reduce)`
- `python -B cosim/run_cosim.py --require-gpu`:
  - `ptxas` note: CUDA 13.3 removed offline `-arch sm_70`, so PTX 8.0 / `.target sm_70` is validated offline with `-arch sm_120` and JIT-loaded directly by the driver.
  - `vector_add`: PTX 8.0 / `.target sm_70` (`-arch sm_120`, 5712 bytes) and PTX 9.0 / `.target sm_120` (5712 bytes).
  - `reduce_sum`: PTX 8.0 / `.target sm_70` (`-arch sm_120`, 6296 bytes) and PTX 9.0 / `.target sm_120` (6296 bytes).
  - `PASSED: 17 cases (8 vector_add + 9 reduce) x 2 PTX target(s) = 34/34 bit-exact matches (Lean <-> NVIDIA GeForce RTX 5070)`
  - `vector_add` matrix (8 cases): `count=0` (`1x4`, sentinel-only), `count=1` (`1x32`), `count=3` (`1x4`, PR #888), `count=5` (`2x4` with sentinels), `count=7` (`2x4`), `count=33` (`2x32`), `count=300` (`2x256`, matching PR #883), and 15 IEEE-754 binary32 edge pairs (`2^24 + 1`, ties-to-even `2^24 + 2` / `+ 3`, negatives, cancellation to `+0.0`, `-0.0 + -0.0`, `-0.0 + +0.0`, `0.1f + 0.2f`, subnormal preservation/carry, and `±inf + 1`).
  - `reduce_sum` matrix (9 cases): `blockX=4` integers (`0x41200000`), negatives (`0xc0300000`), all `-0.0` (`0x80000000`), fractional `0.1f + 0.2f` (`0x3e99999a`), tree-order `2^24 + 1` (`0x4b800001`), `blockX=8` mixed rounding (`0x4b800001`), `blockX=8` `-0.0` + subnormal preservation (`0x00000004`), `blockX=32` integers 1..32 (`0x44040000`), and `blockX=32` edge mix (`0x4b800001`).

## Limits

The companion AnTT abstraction is in `antt/` (#915). It uses natural numbers,
so it does not reproduce `UInt32` overflow or the full `Float32` value set and
is not a general semantic twin.

`PTXModel/Barrier.lean` is a lockstep, phase-locked CTA model rather than the
full axiomatic PTX weak memory-consistency model (Lustig et al.):

- Within each phase, threads execute sequentially in `tid` order rather than enumerating all concurrent interleavings, weak reorderings, or fence/acquire-release visibility edges.
- `ctaConflicts` treats any two atomic accesses to the same `(phase, space, address)` as race-free; full PTX memory consistency additionally requires compatible scopes (`cta` / `gpu` / `sys`) for inter-CTA or host-visible synchronization.
- `atomMem` (`List UInt32`) is stored separately from `globalMem`/`sharedMem` (`List Float32`) so integer atomic counters and exact binary32 cells do not alias silently; non-atomic vs atomic conflicts are still caught when `space` and `address` match in the same phase.
- Warp-level intrinsics (shuffles, ballots, independent thread scheduling beyond barrier divergence) and inter-CTA barriers are not modeled.
- NaN payload bits are intentionally omitted from the cross-hardware bit-exact matrix.
- `cosim/run_cosim.py` tests self-contained `vector_add` and `reduce_sum` PTX kernels through the CUDA driver API; it does not prove the vendor compiler, driver, firmware, or GPU.
- `fuel`, `phaseFuel`, and `maxPhases` are recursion budgets, not instruction counts. They are interpretability devices for this executable model, not assumptions from Rattle's threat model or hardware guarantees.
