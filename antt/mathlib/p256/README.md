# P-256: the mathematics behind `stack/crypto`

Proofs about the curve P-256 on top of this Mathlib. They will show that the formulas for adding and doubling points in
[`stack/crypto`](../../../stack/crypto/README.md) are the group law of the curve (step 2 of
[#676](https://github.com/rattle-foundation/rattle/issues/676)). Nothing in `stack/crypto` imports them.

| File | What it proves |
|---|---|
| [`Primes.antt`](src/Primes.antt) | the Lucas test, with powers computed on native numbers: `lucas` turns a certificate into `Nat.Prime p` |
| [`Modulus.antt`](src/Modulus.antt) | `modulus-is_prime`: the modulus of P-256, 2²⁵⁶ - 2²²⁴ + 2¹⁹² + 2⁹⁶ - 1, is a prime |
| [`NoRoot.antt`](src/NoRoot.antt) | `no_root`: x³ - 3x + b has no root modulo that prime, so no point of the curve has order 2 |

Check them from this folder:

```
antt check src
```

With nothing in the cache this also checks the part of Mathlib that they import, some 2,850 modules. With Preview 4's
`antt` and 12 threads on x86-64 Linux, that took 127 s and 3.3 GB of memory (`--no-cache`), and a second run 4 s and 1 GB.

**Axioms.** The proofs rest on `lem`, excluded middle, and on `eps`, the choice function of this library. Both come in
through Mathlib; [`TRUST.md`](../TRUST.md) says what they mean.
