// SPDX-License-Identifier: Apache-2.0

//! `ptx::translate` on the text that `emit_ptx` writes. `testdata/device.ptx` is its output for
//! `rattle/tests/ptx/device`, made with the compiler of commit 57318d650.

use crate::ptx::{kernels, translate};
use crate::{Arg, Error, SPIRV_MAGIC, VulkanDevice, words_to_bytes};

const DEVICE: &str = include_str!("testdata/device.ptx");

fn module(body: &str) -> String {
    format!(".visible .entry k(\n    .param .u64 k_param_0\n)\n{{\n{body}}}\n")
}

/// Runs `spirv-val`, where it is installed.
fn validate(words: &[u32], name: &str) {
    let path = std::env::temp_dir().join(format!("rattle-ptx-{}-{name}.spv", std::process::id()));
    std::fs::write(&path, words_to_bytes(words)).unwrap();
    let out = std::process::Command::new("spirv-val").args(["--target-env", "vulkan1.2"]).arg(&path).output();
    let _ = std::fs::remove_file(&path);
    match out {
        Ok(out) => assert!(out.status.success(), "{name}: {}", String::from_utf8_lossy(&out.stderr)),
        Err(error) => assert_eq!(error.kind(), std::io::ErrorKind::NotFound, "{error}"),
    }
}

#[test]
fn the_kernels_that_rattle_wrote_are_translated() {
    let device = DEVICE.replace("\r\n", "\n");
    assert_eq!(kernels(&device), ["vector_add", "saxpy"]);
    for name in kernels(&device) {
        let words = translate(&device, &name).unwrap();
        assert_eq!(words[0], SPIRV_MAGIC);
        validate(&words, &name);
    }
}

#[test]
fn a_loop_and_a_branch_back_are_allowed() {
    let body = "    .reg .pred %p<1>;\n    .reg .u32 %r<2>;\n\n    mov.u32 %r0, 0;\nL1:\n    add.u32 %r0, %r0, 1;\n    setp.lt.u32 %p0, %r0, 10;\n    @%p0 bra L1;\n    ret;\n";
    validate(&translate(&module(body), "k").unwrap(), "loop");
}

#[test]
fn what_it_cannot_translate_is_refused_with_its_name() {
    let body = "    .reg .u32 %r<2>;\n\n    atom.add.u32 %r0, [%r1], 1;\n    ret;\n";
    let refused = translate(&module(body), "k").unwrap_err().to_string();
    assert_eq!(refused, "the instruction `atom.add.u32`");
    assert!(translate(&module("    ret;\n"), "other").is_err());
}

#[test]
fn an_address_in_the_threads_memory_cannot_be_used_in_a_later_block() {
    // Its variable is never written, so reading it there would give an undefined value.
    let body = "    .local .align 8 .b8 values[8];\n    .reg .u64 %rd<3>;\n\n    mov.u64 %rd0, values;\n    bra L1;\nL1:\n    mov.u64 %rd1, %rd0;\n    add.u64 %rd2, %rd1, 1;\n    ret;\n";
    let refused = translate(&module(body), "k").unwrap_err().to_string();
    assert_eq!(refused, "an address in the thread's memory that is kept or passed on");
}

/// The device, or `None` where there is no Vulkan 1.2 device with what a kernel needs.
fn device() -> Option<VulkanDevice> {
    match VulkanDevice::open_for_kernels() {
        Ok(device) => Some(device),
        // -7, -8, -9: an extension, a feature or a driver that is not there.
        Err(Error::Unavailable(_) | Error::VkError { code: -9 | -8 | -7, .. }) => None,
        Err(error) => panic!("{error}"),
    }
}

#[test]
fn the_translated_kernels_compute_what_the_cpu_does() {
    let Some(device) = device() else { return };
    let text = DEVICE.replace("\r\n", "\n");
    // Not a whole number of workgroups, and longer than what is written, to see that nothing else is touched.
    let n = 1000;
    let a: Vec<f32> = (0..n).map(|i| i as f32 * 0.25 - 100.0).collect();
    let b: Vec<f32> = (0..n).map(|i| 3.0 / (i as f32 + 1.0)).collect();
    let bits = |x: &[f32]| x.iter().map(|v| v.to_bits()).collect::<Vec<u32>>();

    let (mut x, mut y, mut out) = (bits(&a), bits(&b), vec![7u32; n + 64]);
    let spv = translate(&text, "vector_add").unwrap();
    let mut args = [Arg::Buffer(&mut x), Arg::Buffer(&mut y), Arg::Buffer(&mut out), Arg::Word(n as u32)];
    // SAFETY: the kernel reads and writes the elements below its last argument, the length of each buffer.
    unsafe { device.run_kernel(&spv, &mut args, n as u32) }.unwrap();
    for i in 0..n {
        assert_eq!(out[i], (a[i] + b[i]).to_bits(), "vector_add at {i}");
    }
    assert!(out[n..].iter().all(|&v| v == 7), "vector_add wrote past the length");

    let (mut x, mut out) = (bits(&a), bits(&b));
    let spv = translate(&text, "saxpy").unwrap();
    let mut args = [Arg::Word(2.5f32.to_bits()), Arg::Buffer(&mut x), Arg::Buffer(&mut out), Arg::Word(n as u32)];
    // SAFETY: as above.
    unsafe { device.run_kernel(&spv, &mut args, n as u32) }.unwrap();
    for i in 0..n {
        assert_eq!(out[i], (2.5 * a[i] + b[i]).to_bits(), "saxpy at {i}");
    }
}
