# vulkan

Zero-dependency SPIR-V 1.0 compute shader emitter and dynamic Vulkan 1.0
compute launcher (tracking:
[#41](https://github.com/rattle-foundation/rattle/issues/41),
[#42](https://github.com/rattle-foundation/rattle/issues/42)).

## Modules

| Module | What |
|---|---|
| `spirv` | Pure-Rust SPIR-V 1.0 binary emitter producing compute shaders with bounds checks (`gid < n`) for `vector_add`, `saxpy`, and `squared_relu`. |
| `runtime` | Dynamic Vulkan 1.0 loader (`vulkan-1.dll` on Windows, `libvulkan.so.1` on Linux) that allocates `HOST_VISIBLE \| HOST_COHERENT` storage buffers, builds compute pipelines from emitted SPIR-V words, dispatches on a compute queue, and reads back results. |

## Scope and limitations

- Emits SPIR-V 1.0 directly for three compute kernels; it is not yet a
  general Rattle compiler backend.
- Running the launcher requires a Vulkan 1.0 driver.
- `Launch: example runs` is marked Works based on one machine (NVIDIA GeForce
  RTX 5070, Windows); the Linux `libvulkan.so.1` runtime path is untested.
- Verified with Khronos `spirv-val --target-env vulkan1.0` and live execution
  on an NVIDIA GeForce RTX 5070 (Windows). On headless CI without a Vulkan
  driver or `spirv-val`, the runtime tests return early after checking SPIR-V
  headers and instructions.
- Nothing here is proved (level A1 at best: the vendor shader compiler and
  Vulkan driver are trusted).

## Tests

```sh
stack/test.sh vulkan
```

On Windows:

```powershell
powershell -ExecutionPolicy Bypass -File stack\test.ps1 vulkan
```
