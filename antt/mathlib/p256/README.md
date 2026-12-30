# P-256: the mathematics behind `stack/crypto`

Proofs about the curve P-256 on top of this Mathlib. They will show that the formulas for adding and doubling points in
[`stack/crypto`](../../../stack/crypto/README.md) are the group law of the curve (step 2 of
[#676](https://github.com/rattle-foundation/rattle/issues/676)). Nothing in `stack/crypto` imports them.

| File | What it proves |
|---|---|
| [`Primes.antt`](src/Primes.antt) | the Lucas test, with powers computed on native numbers: `lucas` turns a certificate into `Nat.Prime p` |
| [`Modulus.antt`](src/Modulus.antt) | `modulus-is_prime`: the modulus of P-256, 2²⁵⁶ - 2²²⁴ + 2¹⁹² + 2⁹⁶ - 1, is a prime |

Check them from this folder:

```
antt check src
```

The first run checks the part of Mathlib that they import, some 2,860 modules: 4 minutes and 4 GB of memory with 12 threads.
Later runs take seconds.

**Axioms.** The proofs rest on `lem`, excluded middle, and on `eps`, the choice function of this library. Both come in
through Mathlib; [`TRUST.md`](../TRUST.md) says what they mean.
