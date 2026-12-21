<!-- Copyright 2026 Open Rattle contributors -->
<!-- SPDX-License-Identifier: Apache-2.0 -->

# PTX vector-add example

This directory contains a hand-written PTX `vector_add` kernel and a Python
`ctypes` test that loads it through the CUDA driver API. It is a research
example toward #297, not output from a Rattle compiler backend and not a Rattle
proof. The vendor PTX compiler, CUDA driver, firmware and GPU remain trusted.

## Run locally

From the repository root, with an NVIDIA GPU and driver installed:

```sh
ptxas -arch=sm_120 -o /tmp/vector_add.cubin rattle/examples/ptx/vector_add.ptx
python3 rattle/examples/ptx/test_vector_add.py
```

The test uses the system CUDA driver (`nvcuda.dll` on Windows or
`libcuda.so.1` on Linux), not a Python CUDA package. It checks a small launch
and a three-block launch, including sentinel elements for threads beyond the
requested count.

The free CI runners do not have a GPU, so they do not execute this hardware
test. A local NVIDIA run is required to validate it. The current PTX 9.0 and
`sm_120` target also limits which GPUs and drivers can use this exact file.
