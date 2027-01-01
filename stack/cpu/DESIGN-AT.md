# oneDNN on the CPU (#1446)

`stack/cpu` is a Rust-dialect Rattle crate for host compute. The name adds
`cpu` to `NAMING.yaml`. It uses `gpu_core::Conv2dShape` and
`gpu_core::GemmShape` for now. These layouts are device-independent and
would fit a shared compute crate. Moving them is outside this lane.

On Linux x86-64, each operation opens `libdnnl.so.3` with the system
loader, as the GPU adapters do, and resolves the C exports that operation
needs. Programs link the loader and can start without oneDNN. Other
targets return an unsupported-platform error. Open and lookup errors
identify the library or export. Report the library's effective CPU ISA
as its dispatch ceiling. The choice of implementation for an operation
is up to oneDNN.

Use checked packed FP32 slices. Check their exact lengths, alignment
and signed byte spans before opening the library. SGEMM calls the
synchronous row-major entry point with alpha 1 and beta 0.
Convolution is forward cross-correlation with NCHW source and destination,
OIHW weights, one group, symmetric padding, native FP32 and no bias.
Convert the shape's dilation factors to oneDNN's gap counts.

The convolution call owns one library reference, then the CPU engine,
in-order stream, three memory descriptors, strict FP32 attributes,
primitive descriptor, primitive and three memory objects. It keeps a
stack of successful creations and destroys it in reverse. The library
closes last. Failed creation gives no owned handle. Teardown attempts
every applicable destroy, preserving an earlier operation error.

Convolution passes pointers to owned staging buffers. The staging memory
stays live and inaccessible to Rust while the stream could use it.
Wait after every execution attempt, even if execution returns an error.
Copy the result to the caller only after successful execution and wait.
A failed wait leaves completion unknown. Keep the stream, its resources,
staging allocations and library alive for the life of the process, and
return the wait error with the execution status.

Trust the loader's selected oneDNN library and the supplied C headers
for the ABI. Trust oneDNN to honor the checked packed descriptors and
memory sizes, complete SGEMM before return, and complete stream work
before a successful wait. No numerical proof is claimed. Real-library
tests compare against gpu-core's slow FP64 references, and a recording
stub exercises ABI arguments, refusal and teardown without oneDNN.
