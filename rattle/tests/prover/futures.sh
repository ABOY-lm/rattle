#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# A goal's text doesn't apply an `async fn`'s clauses to its future.
source "$(dirname "$0")/steps.sh"
library=core

proving_step() {
  step "$@" "${logic[@]}" --checked-logic "$work/core.logic"
}

core=$(dirname "$0")/../../library/core
step logic core "${logic[@]}"
step interface core "$core/src/lib.rt"
proving_step contracts core "$core/src/lib.rt" $(find -L "$core/specs" -name '*.antt' -printf '--antt %P=%p\n') \
  $(find -L "$core/proofs" -path '*/proofs/Impls*.antt' -printf '--antt ../proofs/%P=%p\n')

cat > "$work/app.rt" << 'END'
async fn same(n: u8) -> u8 ensures { result ≡ n } { n }

async fn user() -> u8 ensures { result ≡ 3 } {
    let first = same(1);
    let second = same(2);
    first.await
}
END
source=(--interface "$work/core.interface" --contracts "$work/core.contracts" "$work/app.rt")
proving_step contracts app "${source[@]}"
fails proving_step theorem app "${source[@]}" --contracts "$work/app.contracts" --only user

if ! grep -qF 'Promises same-first.result (λ result. ⟦result ≡ n⟧ where n = 1)' "$work/errors" ||
  ! grep -qF 'drop-second : ' "$work/errors" || grep -qF 'drop-second : ⟦result' "$work/errors"; then
  cat "$work/errors"
  exit 1
fi

# A trait's generic method can have a future as its bound only if no impl can replace it.
extension='use core::future::Future;
pub trait Pairs: Future { METHOD pair<B: Future>(self, other: B) -> (Self, B) { (self, other) } }'
echo "${extension/METHOD/fn}" > "$work/app.rt"
fails proving_step contracts app "${source[@]}"
grep -qF 'or write `final fn`' "$work/errors"

echo "${extension/METHOD/final fn}" > "$work/app.rt"
proving_step contracts app "${source[@]}"
proving_step theorem app "${source[@]}" --contracts "$work/app.contracts"

echo 'use core::future::Future;
pub trait Pairs<B: Future>: Future { fn pair(self, other: B) -> (Self, B) { (self, other) } }' > "$work/app.rt"
proving_step contracts app "${source[@]}"
proving_step theorem app "${source[@]}" --contracts "$work/app.contracts"

# Cross-crate async fn holding an Fn/FnMut/FnOnce-bounded future.
cat > "$work/dep.rs" << 'END'
async fn id_fn<F: Fn()>(f: F) -> u32 {
    let _ = f;
    1
}
async fn id_fn_mut<F: FnMut()>(f: F) -> u32 {
    let _ = f;
    2
}
async fn id_fn_once<F: FnOnce()>(f: F) -> u32 {
    let _ = f;
    3
}
pub fn one() {}
pub async fn read(x: u32) -> u32 {
    x + id_fn(one).await
}
pub async fn read_closure(x: u32) -> u32 {
    let y = x;
    x + id_fn_mut(move || { let _ = y; }).await + id_fn_once(|| {}).await
}
END
cat > "$work/caller.rs" << 'END'
pub fn f() {
    let _made = dep::read(1);
    let _made_closure = dep::read_closure(2);
}
END
step interface dep --interface "$work/core.interface" "$work/dep.rs"
proving_step contracts dep --interface "$work/core.interface" --contracts "$work/core.contracts" "$work/dep.rs"
proving_step theorem dep --interface "$work/core.interface" --contracts "$work/core.contracts" --contracts "$work/dep.contracts" "$work/dep.rs"
proving_step contracts caller --interface "$work/core.interface" --interface "$work/dep.interface" --contracts "$work/core.contracts" --contracts "$work/dep.contracts" "$work/caller.rs"
proving_step theorem caller --interface "$work/core.interface" --interface "$work/dep.interface" --contracts "$work/core.contracts" --contracts "$work/dep.contracts" --contracts "$work/caller.contracts" "$work/caller.rs"
proving_step typing dep --contracts "$work/core.contracts" "$work/dep.theorem"
proving_step typing caller --contracts "$work/core.contracts" --contracts "$work/dep.contracts" "$work/caller.theorem"
