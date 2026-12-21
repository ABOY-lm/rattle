#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Run vector_add.ptx through the CUDA driver API, using only ctypes."""

from __future__ import annotations

import ctypes as C
import os
from pathlib import Path
import sys


CUresult = C.c_int
CUdevice = C.c_int
CUcontext = C.c_void_p
CUmodule = C.c_void_p
CUfunction = C.c_void_p
CUdeviceptr = C.c_ulonglong
CUstream = C.c_void_p


def load_driver():
    if os.name == "nt":
        return C.WinDLL("nvcuda.dll")
    return C.CDLL("libcuda.so.1")


def bind(driver, name, *argtypes):
    function = getattr(driver, name)
    function.restype = CUresult
    function.argtypes = list(argtypes)
    return function


def check(result, operation):
    if result != 0:
        raise RuntimeError(f"{operation} failed with CUDA error {result}")


def run_case(driver, function, count, threads, blocks):
    """Run one deterministic case, including all guarded output elements."""
    capacity = threads * blocks
    if count > capacity:
        raise ValueError(f"count {count} exceeds launch capacity {capacity}")

    cuMemAlloc = bind(
        driver, "cuMemAlloc_v2", C.POINTER(CUdeviceptr), C.c_size_t
    )
    cuMemFree = bind(driver, "cuMemFree_v2", CUdeviceptr)
    cuMemcpyHtoD = bind(
        driver,
        "cuMemcpyHtoD_v2",
        CUdeviceptr,
        C.c_void_p,
        C.c_size_t,
    )
    cuMemcpyDtoH = bind(
        driver,
        "cuMemcpyDtoH_v2",
        C.c_void_p,
        CUdeviceptr,
        C.c_size_t,
    )
    cuLaunchKernel = bind(
        driver,
        "cuLaunchKernel",
        CUfunction,
        C.c_uint,
        C.c_uint,
        C.c_uint,
        C.c_uint,
        C.c_uint,
        C.c_uint,
        C.c_uint,
        CUstream,
        C.POINTER(C.c_void_p),
        C.POINTER(C.c_void_p),
    )
    cuCtxSynchronize = bind(driver, "cuCtxSynchronize")

    # These small integer values are exactly representable as f32. The
    # padding inputs make a missing index guard write to allocated memory,
    # where the sentinel output makes the erroneous write observable.
    a_values = [float(i + 1) for i in range(capacity)]
    b_values = [float(i + 4) for i in range(capacity)]
    a_host = (C.c_float * capacity)(*a_values)
    b_host = (C.c_float * capacity)(*b_values)
    sentinel = -12345.0
    out_host = (C.c_float * capacity)(*([sentinel] * capacity))
    byte_count = C.sizeof(a_host)

    a_device = CUdeviceptr()
    b_device = CUdeviceptr()
    out_device = CUdeviceptr()
    allocations = []
    try:
        for pointer, name in (
            (a_device, "a"),
            (b_device, "b"),
            (out_device, "out"),
        ):
            check(
                cuMemAlloc(C.byref(pointer), byte_count),
                f"cuMemAlloc_v2({name})",
            )
            allocations.append(pointer)

        check(
            cuMemcpyHtoD(a_device, C.addressof(a_host), byte_count),
            "cuMemcpyHtoD_v2(a)",
        )
        check(
            cuMemcpyHtoD(b_device, C.addressof(b_host), byte_count),
            "cuMemcpyHtoD_v2(b)",
        )
        check(
            cuMemcpyHtoD(out_device, C.addressof(out_host), byte_count),
            "cuMemcpyHtoD_v2(out init)",
        )

        # Launch exactly the requested grid. Indices >= count must return
        # before loading or storing, leaving the sentinel padding untouched.
        a_argument = CUdeviceptr(a_device.value)
        b_argument = CUdeviceptr(b_device.value)
        out_argument = CUdeviceptr(out_device.value)
        count_argument = C.c_uint(count)
        kernel_parameters = (C.c_void_p * 4)(
            C.addressof(a_argument),
            C.addressof(b_argument),
            C.addressof(out_argument),
            C.addressof(count_argument),
        )
        check(
            cuLaunchKernel(
                function,
                blocks,
                1,
                1,
                threads,
                1,
                1,
                0,
                None,
                kernel_parameters,
                None,
            ),
            "cuLaunchKernel(vector_add)",
        )
        check(cuCtxSynchronize(), "cuCtxSynchronize")

        check(
            cuMemcpyDtoH(C.addressof(out_host), out_device, byte_count),
            "cuMemcpyDtoH_v2(out)",
        )
        result = list(out_host)
        expected = [a_values[i] + b_values[i] for i in range(count)]
        expected.extend([sentinel] * (capacity - count))
        if result != expected:
            raise AssertionError(f"expected {expected}, got {result}")

        padding_ok = result[count:] == expected[count:]
        print(f"case: count={count}, threads={threads}, blocks={blocks}")
        print(f"result: {result}")
        print(
            f"padding unchanged: {padding_ok} "
            f"({capacity - count} elements)"
        )
        print("PASS")
    finally:
        for pointer in reversed(allocations):
            cuda_result = cuMemFree(pointer)
            if cuda_result != 0:
                print(
                    f"cuMemFree_v2 failed with CUDA error {cuda_result}",
                    file=sys.stderr,
                )


def main():
    driver = load_driver()

    cuInit = bind(driver, "cuInit", C.c_uint)
    cuDeviceGet = bind(
        driver, "cuDeviceGet", C.POINTER(CUdevice), C.c_int
    )
    cuCtxCreate = bind(
        driver,
        "cuCtxCreate_v2",
        C.POINTER(CUcontext),
        C.c_uint,
        CUdevice,
    )
    cuCtxDestroy = bind(driver, "cuCtxDestroy_v2", CUcontext)
    cuModuleLoadData = bind(
        driver, "cuModuleLoadData", C.POINTER(CUmodule), C.c_char_p
    )
    cuModuleUnload = bind(driver, "cuModuleUnload", CUmodule)
    cuModuleGetFunction = bind(
        driver,
        "cuModuleGetFunction",
        C.POINTER(CUfunction),
        CUmodule,
        C.c_char_p,
    )

    context = CUcontext()
    module = CUmodule()

    try:
        check(cuInit(0), "cuInit")

        device = CUdevice()
        check(cuDeviceGet(C.byref(device), 0), "cuDeviceGet(0)")
        check(
            cuCtxCreate(C.byref(context), 0, device),
            "cuCtxCreate_v2",
        )

        ptx_path = Path(__file__).with_name("vector_add.ptx")
        ptx_data = ptx_path.read_bytes()
        check(
            cuModuleLoadData(C.byref(module), ptx_data),
            f"cuModuleLoadData({ptx_path})",
        )

        function = CUfunction()
        check(
            cuModuleGetFunction(C.byref(function), module, b"vector_add"),
            "cuModuleGetFunction(vector_add)",
        )

        print(f"PTX: {ptx_path}")
        for count, threads, blocks in ((3, 128, 1), (300, 128, 3)):
            run_case(driver, function, count, threads, blocks)
    finally:
        if module.value:
            cuda_result = cuModuleUnload(module)
            if cuda_result != 0:
                print(
                    f"cuModuleUnload failed with CUDA error {cuda_result}",
                    file=sys.stderr,
                )
        if context.value:
            cuda_result = cuCtxDestroy(context)
            if cuda_result != 0:
                print(
                    f"cuCtxDestroy_v2 failed with CUDA error {cuda_result}",
                    file=sys.stderr,
                )


if __name__ == "__main__":
    main()
