# Packed FP32 matrix product with a variable inner size

`matmul_any` takes three device pointers followed by `rows`, `inner`, and
`columns` as `u32`. For row `r` and column `c`, it multiplies
`left[r * inner + k]` by `right[k * columns + c]` in increasing `k` order.
The first rounded FP32 product seeds the sum. Each subsequent product is
rounded before the FP32 addition, in the same order as the three-term
kernel. The empty dot product stores positive zero and reads neither input.

Use a one-dimensional grid with one block per row and a block width `T` of
`min(columns, 256)`. Lane `t` writes columns `t, t + T, t + 2*T, ...` below
`columns`. Adjacent lanes visit adjacent cells, and columns beyond 1,024 use
the same grid. An extra block or lane with no work performs no memory access.
Each cell gets one store, with no shared memory, atomics or barriers.

## Host bounds

- Convert all three extents to `u32` with checks. Compute `rows * inner`,
  `inner * columns`, and `rows * columns` and their four-byte sizes with
  checked host arithmetic. Require exact buffer lengths and a common CUDA
  context. If `rows` or `columns` is zero, return before launching.
- For a launch, require the three cell counts to fit `u32` and check
  `columns - 1 + T <= u32::MAX` in wide arithmetic, including the final lane
  increment. The inner increment is at most `inner`. The three row-major
  element offsets are smaller than their respective cell counts.
- Check the grid and block widths against the device's x-axis limits and `T`
  against its threads-per-block limit and the CUDA limit of 1,024. The other
  axes are one and the dynamic shared-memory size is zero.
- Check four-byte alignment and the checked `u64` exclusive end of each
  nonempty device range. The output must be disjoint from both input ranges.
  The input ranges may overlap. With `inner = 0`, both input ranges are empty
  and their addresses are unused. Hold the buffer borrows through the wait.

## Proof of the emitted loop

Reuse the per-thread trace and global memory argument in
`EmittedMatmulProof.lean` on `n-1446p`. At the inner loop head, prove that
`1 <= k <= inner` and `sum` is exactly the left-associated FP32 result of
terms `0` through `k - 1` read from initial memory. The first product
establishes the invariant. Each back edge reads two in-bounds cells and
extends the sum once. The guard gives `k = inner` at exit and `inner - k`
decreases. The zero case bypasses the loads and loop.

At the outer loop head, prove the lane has visited exactly its earlier
columns and has `c = t + q*T` for some `q`. The number of remaining columns
for that lane decreases. Quotient and remainder by `T` identify the visit
and lane uniquely. Together with the row and address bounds, this proves
coverage and disjoint stores. Replace the old fixed instruction counts with
per-thread bounds from both loops. For any schedule that supplies those
turns, the inputs and all non-output cells retain their original bits.
