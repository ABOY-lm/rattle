# A CUDA call for the three-term matrix product

Expose this as `Gpu::matmul3()`, which loads the compiler-emitted kernel for
reuse. A three-term dot product is useful for applying a packed transform
with three input coordinates to many rows. The fixed size also gives callers
the exact FP32 evaluation order already modeled in Lean. The existing cuBLAS
API serves products with a variable inner dimension.

The host accepts packed `rows × 3` and `3 × columns` FP32 buffers and an
exclusive packed output. A `gpu_core::MatmulShape` checks dimensions and
computes exact buffer lengths. The wrapper checks all three contexts and
lengths, and a zero-row or zero-column product returns without driver work.
For a nonempty product, check the kernel's 32-bit element counts, buffer
alignment, and address ranges before attempting a launch. The output must
be disjoint from both inputs. The two inputs may share storage.

Launch one block per row and one thread per column on the x axes. The
current kernel can cover at most 1,024 columns in one block. Each active
thread owns one output cell. After the launch attempt, wait on the context
and return the first error if both launch and wait fail.

Embed the byte-for-byte `emit_ptx` output from `n-1446p` through a relative
link to `ptx-model/emitted/matmul.ptx`, as the reductions do. A variable-size
kernel would require new compiler output and a proof of the loop's running
FP32 sum, bounds on every indexed input load, and the same disjoint-store
and schedule arguments.
