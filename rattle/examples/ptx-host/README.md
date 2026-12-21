# ptx-host

Zero-dependency Rust PTX emitter and cross-platform CUDA Driver API + cuBLAS host runner for Open Rattle issues `#22` and `#297` (CUDA-compatible PTX, not a CUDA clone).

GPU compute is the **most research-heavy row** of the roadmap. This example sits at assurance level **A1**: the PTX emitter, NVIDIA's PTX-to-SASS compiler, the CUDA driver, cuBLAS/cuBLASLt, GPU firmware, and GPU hardware are all trusted, and every foreign function signature in `src/cuda_driver.rs` and `src/cublas.rs` is documented as an A1 axiom.

## Layout

- `Cargo.toml` — standalone `std`-only crate (`edition = "2021"`, zero external dependencies, empty `[workspace]` table so Cargo never merges into parent workspaces).
- `src/ptx.rs` — safe, zero-`unsafe` PTX emitter targeting portable `PTX 8.0` / `sm_70` (default, Volta through Blackwell via driver JIT), Ampere+ `PTX 8.0` / `sm_80` (minimum target for TF32 `mma.sync` and `cp.async`), and native `PTX 9.0` / `sm_120`. Emits nine kernels with explicit `cvta.to.global.u64`, `.param .u64` pointers before scalar params, overflow-safe 64-bit byte offsets (`mul.wide.u32` / `shl.b64`), explicit IEEE-754 `rn` ops, and exact single-allocation `String::with_capacity` buffers:
  - `vector_add` (`add.rn.f32`), `vector_scale` (`mul.rn.f32`), `vector_axpy` (`fma.rn.f32`)
  - `vector_add_v4` (4x-unrolled coalesced `u64` grid-stride `ld.global.v4.f32` / `st.global.v4.f32` processing 16 `f32` per thread per iteration, leftover single-`v4` loop, and block-0 thread-0 `count & 3` scalar tail; exact for any `grid.x >= 1`)
  - `reduce_sum_f32` (grid-stride `u64` loop over fixed 256-thread blocks / 8 warps, `shfl.sync.bfly.b32` with mask `0xffffffff`, 32-byte `.shared` scratch, uniform `bar.sync 0`)
  - `reduce_sum_v4_f32` (`.maxntid 256, 1, 1`, 128-bit `ld.global.v4.f32` grid-stride loop accumulating into 4 independent registers `%f0..%f3`, block-0 `count & 3` scalar tail, warp-shuffle + 32-byte `.shared` reduction)
  - `matmul_tiled_f32` (16×16 `.shared` tiled `C = A * B`, two 1024-byte tiles, zero-filled OOB loads for uniform `bar.sync 0`, 16× unrolled `fma.rn.f32`)
  - `matmul_regtiled_f32` (`.maxntid 256, 1, 1`, `BM = 128, BN = 128, BK = 8`, `(16, 16, 1)` block, `8×8` output sub-tile = 64 `fma.rn.f32` accumulators/thread, CTA L2 cache swizzling `GROUP_M = 8`, double-buffered padded `smem_a[2][8][132]` + `smem_b[2][8][132]` = `16,896` B `.align 16`, double-buffered register fragments `a_frag[2][8]` / `b_frag[2][8]`, branchless `v4_fast_loop` with `ld.global.v4.f32` + `st.shared.v4.f32` for full aligned tiles, predicated `v4` edge path, scalar fallback for unaligned `n`/`k`/ptrs, and `st.global.v4.f32` epilogue stores)
  - `matmul_tf32_tc` (`.maxntid 128, 1, 1`, `sm_80`+ pure PTX Tensor Core kernel using `mma.sync.aligned.m16n8k8.row.col.f32.tf32.tf32.f32`, `BM = 128, BN = 64, BK = 16`, 4 warps arranged `2×2` = 64 FP32 accumulators/thread, CTA L2 swizzling `GROUP_M = 4`, bank-conflict-free double-buffered `smem_a[2][128][20]` + `smem_b[2][16][72]` = `29,696` B `.align 16`, `cp.async.cg.shared.global` 16B async copies with branchless full-tile path and `src-size` zero-fill edge path, double-buffered `A`/`B` MMA fragments, `cvt.rna.tf32.f32`, scalar fallback, and `st.global.v2.f32` epilogue stores)
- `src/launch.rs` — safe, zero-`unsafe` launch geometry and buffer bounds checks: `Dim3`, `MatmulDims`, `DEFAULT_BLOCK_SIZE = 256`, `REDUCE_BLOCK_SIZE = 256`, `MATMUL_TILE_SIZE = 16`, `MATMUL_REGTILED_{BM, BN, BLOCK} = 128/128/16`, `MATMUL_TF32_{BM, BN, BLOCK} = 128/64/128`, `VEC4_ALIGN = 16`, `overflow_safe_blocks`, `vec4_thread_count`, `vec8_thread_count`, `DeviceSliceSpec`, `LaunchConfig::{for_elementwise, for_elementwise_vec4, for_elementwise_vec8, for_elementwise_vec4_grid_stride, for_reduce_256, for_matmul_2d, for_matmul_regtiled, for_matmul_tf32_tc}`, and `validate_{launch, launch_unary, launch_vec4, launch_vec4_grid_stride, vec4_alignment, reduce_256, reduce_v4_256, matmul, matmul_elem}`.
- `src/cuda_driver.rs` — dynamic loader for `nvcuda.dll` (Windows) and `libcuda.so.1` (Linux). Gracefully returns `CudaError::DriverUnavailable` when absent. Single-threaded (`Rc`, `!Send`/`!Sync`) RAII wrappers: `CudaContext`, reusable `DeviceBuffer<T>` (now including `u16` for raw binary16 FP16 storage), `CudaStream`, `CudaEvent`, zero-initialized `PinnedBuffer<T>`, `CudaModule`, and `CudaFunction` (preserving all existing APIs and adding `launch_vector_add_v4_grid_stride_on_stream` and `launch_matmul_tf32_tc_on_stream`).
- `src/cublas.rs` — zero-dependency dynamic cuBLAS FFI (`cublas64_13.dll` / `cublas64_12.dll` + `%CUDA_PATH%` fallbacks on Windows; `libcublas.so.13` / `libcublas.so.12` / `libcublas.so` on Linux). Constants and signatures verified verbatim against CUDA 13.3 `cublas_api.h` and `library_types.h`. Provides pure safe IEEE-754 binary16 helpers (`f32_to_f16_bits`, `f16_bits_to_f32`) and single-threaded RAII `CublasHandle` zero-copy row-major GEMM via column-major `C^T = B^T * A^T`:
  - `CublasHandle::sgemm_f32` (`cublasSgemm_v2`, exact FP32 CUDA cores)
  - `CublasHandle::gemm_tf32` (`cublasGemmEx`, `CUDA_R_32F` + `CUBLAS_COMPUTE_32F_FAST_TF32` + `CUBLAS_GEMM_DEFAULT_TENSOR_OP`)
  - `CublasHandle::gemm_f16_f32accum` (`cublasGemmEx`, `CUDA_R_16F` A/B + `CUDA_R_32F` C + `CUBLAS_COMPUTE_32F` + `CUBLAS_GEMM_DEFAULT`)
  - `CublasHandle::gemm_f16` (`cublasGemmEx`, `CUDA_R_16F` I/O + `CUBLAS_COMPUTE_16F` + `u16` `0x3C00`/`0x0000` scalars + `CUBLAS_GEMM_DEFAULT`)
- `src/tests.rs` — pure host unit tests (exact single-allocation capacity, parameter ordering, brace balance, PTX instruction presence, `f32`/`f16` bit-exact conversion round-trip, overflow, alignment, reduce/matmul validation) plus an `#[ignore]` hardware smoke test.
- `src/main.rs` — CLI binary supporting `--emit-ptx` (all 9 kernels, `sm_70`/`sm_80`/`sm_120`), `--run-tests` (`--require-gpu`), and `--bench` (GPU-side `CudaEvent` timing for bandwidth at 16M/64M, tiled/regtiled/TF32-TC matmul, cuBLAS FP32/TF32/FP16-F32acc/FP16, and pinned PCIe H2D/D2H).

Only `src/cuda_driver.rs` and `src/cublas.rs` contain `unsafe` code.

## Usage

```sh
# Run pure unit tests (works on any host without a GPU)
cargo test

# Emit PTX to stdout
cargo run -- --emit-ptx matmul_regtiled_f32 --arch sm_70
cargo run -- --emit-ptx matmul_tf32_tc --arch sm_80
cargo run -- --emit-ptx matmul_tf32_tc --arch sm_120

# Run hardware verification (exits 0 with SKIP if no GPU/driver is found)
cargo run -- --run-tests

# Require a local NVIDIA GPU (fails if unavailable)
cargo run -- --run-tests --require-gpu

# Run release hardware tests and benchmarks
cargo run --release -- --run-tests --bench --require-gpu

# Run the ignored hardware smoke unit test directly
cargo test -- --ignored
```

## Verification run (Windows, CUDA 13.3, RTX 5070)

Executed inside `rattle/examples/ptx-host/` with `ptxas` 13.3 (`V13.3.33`) and an `NVIDIA GeForce RTX 5070` (GB205, `sm_120`, 48 SMs / 6,144 CUDA cores, 12 GB GDDR7 @ 28 Gbps = **672 GB/s** peak; spec boost ~2.51 GHz → **30.9 TFLOPS** FP32, **30.9 TFLOPS** TF32 dense [61.7 sparse], **61.7 TFLOPS** FP16→FP32 dense [123.5 sparse], **123.5 TFLOPS** FP16→FP16 dense [246.9 sparse]; measured transient boost reaches ~2.7–3.09 GHz):

- `cargo fmt --check` — exit `0`
- `cargo clippy --all-targets -- -D warnings` — exit `0` (zero warnings)
- `cargo test` — `15 passed; 0 failed; 1 ignored` (`0.01s`)
- `cargo test -- --ignored` — `1 passed; 0 failed; 15 filtered out` (`0.18s`)

### `ptxas` offline resource table (all 9 kernels: 0 B stack, 0 B spill stores, 0 B spill loads)

CUDA 13.3 `ptxas` dropped `--gpu-name sm_70`; `.target sm_70` PTX was checked offline with `--gpu-name sm_75` and `--gpu-name sm_120`. `matmul_tf32_tc` requires `sm_80`+ and was checked with `sm_80 -> sm_80`, `sm_80 -> sm_120`, and `sm_120 -> sm_120` (identical resource counts on `sm_120`).

| Kernel | `sm_70 -> sm_75` regs | `sm_80 -> sm_80` regs | `sm_120` regs | Barriers | Shared mem | Stack / Spill |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `vector_add` | 12 | — | 12 | 0 | 0 B | 0 / 0 B |
| `vector_add_v4` | 54 | — | 44 | 0 | 0 B | 0 / 0 B |
| `vector_scale` | 10 | — | 10 | 0 | 0 B | 0 / 0 B |
| `vector_axpy` | 12 | — | 12 | 0 | 0 B | 0 / 0 B |
| `reduce_sum_f32` | 11 | — | 14 | 1 | 32 B | 0 / 0 B |
| `reduce_sum_v4_f32` | 22 | — | 20 | 1 | 32 B | 0 / 0 B |
| `matmul_tiled_f32` | 35 | — | 36 | 1 | 2,048 B | 0 / 0 B |
| `matmul_regtiled_f32` | 127 | — | 125 | 1 | 16,896 B | 0 / 0 B |
| `matmul_tf32_tc` | — | 126 | 160 | 1 | 29,696 B | 0 / 0 B |

### RTX 5070 hardware verification & benchmarks (`CudaEvent::elapsed_ms`)

- Accuracy (all targets pass with untouched 37-element `0xDEAD_BEEF` sentinel tails):
  - `vector_add_v4` (both full `vec4` grid and capped 1024-block grid-stride): `[0, 1, 2, 3, 4, 5, 7, 8, 9, 255, 256, 257, 300, 10_003]` bit-exact.
  - `matmul_regtiled_f32`: `1×1×1`, `17×19×23`, `130×135×25`, `132×136×28`, `256×256×256` bit-exact integers.
  - `matmul_tf32_tc` (`sm_80`, `sm_120`): `1×1×1`, `17×19×23`, `130×135×25`, `132×136×28`, `256×256×256` bit-exact integers + fractional `256×256×256` (`rel_tol = 5e-3`).
  - `cublas` (`17×19×23` / `256×256×256`):
    - `sgemm_f32`: `max_rel = 2.06e-7` / `1.74e-6`
    - `gemm_tf32`: `max_rel = 9.41e-4` / `2.74e-3`
    - `gemm_f16_f32accum`: `max_rel = 9.41e-4` / `2.74e-3`
    - `gemm_f16`: `max_rel = 1.68e-3` / `5.64e-3`

| Benchmark | Final run (`sm_120` / cuBLAS) | Observed peak (this pass) | % of RTX 5070 spec dense peak |
| --- | ---: | ---: | ---: |
| `vector_add` (16M, 50×) | 521.8 GB/s (0.386 ms) | 593.0 GB/s | 88.2% of 672 GB/s |
| `vector_add_v4` (16M, 50×, 1024 blk) | 524.9 GB/s (0.384 ms) | 592.6 GB/s | 88.2% of 672 GB/s |
| `vector_add` (64M, 20×) | 532.3 GB/s (1.513 ms) | 592.2 GB/s | 88.1% of 672 GB/s |
| `vector_add_v4` (64M, 20×, 1024 blk) | 541.8 GB/s (1.486 ms) | 592.2 GB/s | 88.1% of 672 GB/s |
| `reduce_sum_f32` (16M, 50×) | 513.1 GB/s (0.131 ms) | 592.5 GB/s | 88.2% of 672 GB/s |
| `reduce_sum_v4_f32` (16M, 50×) | 554.3 GB/s (0.121 ms) | 618.2 GB/s | 92.0% of 672 GB/s |
| `reduce_sum_f32` (64M, 20×) | 577.3 GB/s (0.465 ms) | 604.8 GB/s | 90.0% of 672 GB/s |
| `reduce_sum_v4_f32` (64M, 20×) | 541.3 GB/s (0.496 ms) | **632.2 GB/s** | **94.1% of 672 GB/s** |
| `matmul_tiled_f32` (1024³, 20×) | 2.58 TFLOPS (0.831 ms) | 2.84 TFLOPS | 9.2% of 30.9 TFLOPS |
| `matmul_regtiled_f32` (1024³, 20×) | 15.21 TFLOPS (0.141 ms) | 16.17 TFLOPS (`sm_80`) | 52.3% of 30.9 TFLOPS |
| `matmul_regtiled_f32` (2048³, 10×) | 21.48 TFLOPS (0.800 ms) | 21.48 TFLOPS | 69.5% of 30.9 TFLOPS |
| `matmul_regtiled_f32` (4096³, 5×) | **23.33 TFLOPS** (5.891 ms) | **23.33 TFLOPS** | **75.5% of 30.9 TFLOPS** (98.8% of cuBLAS) |
| `matmul_tf32_tc` (1024³, 20×) | 22.39 TFLOPS (0.096 ms) | 25.11 TFLOPS | 81.3% of 30.9 TFLOPS |
| `matmul_tf32_tc` (2048³, 10×) | 28.42 TFLOPS (0.604 ms) | 28.42 TFLOPS | 92.0% of 30.9 TFLOPS |
| `matmul_tf32_tc` (4096³, 5×) | 29.10 TFLOPS (4.724 ms) | **31.50 TFLOPS** | **101.9% of 30.9 TFLOPS** (98.0% of cuBLAS) |
| `matmul_tf32_tc` (6144³, 3×) | 29.26 TFLOPS (15.853 ms) | **29.99 TFLOPS** | **97.1% of 30.9 TFLOPS** |
| `cublasSgemm_v2` FP32 (2048³, 10×) | 23.95 TFLOPS (0.717 ms) | 23.95 TFLOPS | 77.5% of 30.9 TFLOPS |
| `cublasSgemm_v2` FP32 (4096³, 5×) | 23.61 TFLOPS (5.822 ms) | 23.61 TFLOPS | 76.4% of 30.9 TFLOPS |
| `cublasGemmEx` TF32 TC (2048³, 10×) | 34.00 TFLOPS (0.505 ms) | 34.00 TFLOPS | 110.0% of 30.9 TFLOPS |
| `cublasGemmEx` TF32 TC (4096³, 5×) | 35.01 TFLOPS (3.926 ms) | **35.01 TFLOPS** | **113.3% of 30.9 TFLOPS** |
| `cublasGemmEx` FP16→FP32 (2048³, 10×) | 67.05 TFLOPS (0.256 ms) | 67.07 TFLOPS | 108.7% of 61.7 TFLOPS |
| `cublasGemmEx` FP16→FP32 (4096³, 5×) | 62.22 TFLOPS (2.209 ms) | **65.48 TFLOPS** | **106.1% of 61.7 TFLOPS** |
| `cublasGemmEx` FP16 TC (2048³, 10×) | 121.56 TFLOPS (0.141 ms) | 121.56 TFLOPS | 98.4% of 123.5 TFLOPS |
| `cublasGemmEx` FP16 TC (4096³, 5×) | **129.03 TFLOPS** (1.065 ms) | **129.38 TFLOPS** | **104.8% of 123.5 TFLOPS** |
| `PinnedBuffer` async H2D (64 MiB, 20×) | 27.0 GB/s | 28.2 GB/s | PCIe Gen4/5 host-limited |
| `PinnedBuffer` async D2H (64 MiB, 20×) | 27.6 GB/s | 27.7 GB/s | PCIe Gen4/5 host-limited |

*(Desktop WDDM power/boost fluctuation accounts for ~8–12% spread between runs; peak >100% figures reflect RTX 5070 boosting above its 2.51 GHz spec boost clock under bursty workloads. All `cublas` numbers use `CUBLAS_GEMM_DEFAULT_TENSOR_OP` for TF32 and `CUBLAS_GEMM_DEFAULT` for FP16/FP16→FP32 based on empirical CUDA 13.3 sweeps.)*

## What could not be verified

- **Linux (`libcuda.so.1` and `libcublas.so.*`) compilation and runtime paths** — only Windows (`nvcuda.dll`, `cublas64_13.dll`) was compiled and executed on this host.
- **Non-Blackwell GPU hardware** — `sm_70` and `sm_80` PTX were JIT-loaded and verified on an RTX 5070 (`sm_120`), not on physical Volta/Turing/Ampere/Ada/Hopper GPUs.
- **Offline `ptxas --gpu-name sm_70` assembly** — CUDA 13.3 `ptxas` dropped `sm_70` as an offline target; `sm_70` PTX was checked offline with `--gpu-name sm_75` and `--gpu-name sm_120` instead.
- **GPU and cuBLAS CI execution** — hosted CI runners do not have NVIDIA GPUs or cuBLAS, so CI can only run the pure unit tests and `--run-tests` skip path.
