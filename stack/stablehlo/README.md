# stablehlo

Zero-dependency StableHLO v1.0 intermediate representation, static shape/type
verifier, MLIR text emitter, CPU reference evaluator, and order-independent
floating-point error bounds, following
[`rfcs/0000-ml-accelerators.md`](../../rfcs/0000-ml-accelerators.md) (tracking:
[#42](https://github.com/rattle-foundation/rattle/issues/42)).

## Modules

| Module | What |
|---|---|
| `ir` | `ElemType`, `TensorType`, `Op`, `Module`, `Builder`, and `validate_module` for the full starting op set (elementwise, shape, `dot_general`, `reduce`, `convert`, `compare`, `select`, `constant`). |
| `emit` | `emit_module`: emits validated StableHLO v1.0 MLIR assembly text with explicit `precision = [...]` on `dot_general`. |
| `eval` | `eval_module`: CPU reference evaluator for every op in the subset. |
| `bounds` | Order-independent error bounds (`unit_roundoff`, `gamma`, `dot_error_bound`, `within_bound`). |

## Scope and limitations

- Runs on CPU with `rustc` alone (no Cargo or external dependencies).
- Emitted MLIR text has not yet been validated against OpenXLA's
  `stablehlo-translate` / XLA compiler or executed on Google TPU or AWS
  Trainium hardware.
- Nothing here is proved (level A1 at best, once connected to a compiler
  backend and formal model).

## Tests

```sh
stack/test.sh stablehlo
```

On Windows:

```powershell
powershell -ExecutionPolicy Bypass -File stack\test.ps1 stablehlo
```
