#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Checks what the lint step warns about, what it leaves alone, and how an attribute sets a lint.
set -euo pipefail

rattle=$(realpath -s "$RATTLE")
mkdir -p "$1"
cd "$1"

# lint FILE
lint() {
    "$rattle" lint --crate-name app --output app.lints "$1" 2> printed
}

# finds FILE LINE...: the step succeeds with just these warnings, each at its place, and writes what it prints.
finds() {
    lint "$1" || { echo "$1 should only warn"; cat printed; exit 1; }
    cmp printed app.lints
    shorten printed > found
    printf '%s\n' "${@:2}" | grep . > wanted || true
    diff wanted found || { echo "the warnings differ in $1"; cat printed; exit 1; }
}

# fails FILE LINE...: the same, for a crate that has an error.
fails() {
    ! lint "$1" || { echo "$1 should fail"; exit 1; }
    [[ ! -e app.lints ]]
    shorten printed > found
    printf '%s\n' "${@:2}" > wanted
    diff wanted found || { echo "the errors differ in $1"; cat printed; exit 1; }
}

# Puts each message on a line with its place.
shorten() {
    awk '/^(warning|error): / { message = $0 } $1 == "-->" { print $2 " " message }' "$1"
}

# In both kinds of file.
for file in used.rs used.rt; do
    cat > $file <<'END'
struct Point { x: u32, y: u32 }
const LIMIT: u32 = 3;
const _: u32 = 4;
static NAMES: [u32; 2] = [1, 2];
type Pair = (u32, u32);
trait Shape { fn area(&self, scale: u32) -> u32; }
impl Shape for Point { fn area(&self, scale: u32) -> u32 { self.x * self.y * scale } }
impl Point { fn swapped(self) -> Pair { let Point { x, y } = self; (y, x) } }
pub fn public(_ignored: u32) {}
#[no_mangle]
extern "C" fn exported() {}
macro_rules! call { ($name:ident) => { $name() } }
fn from_a_macro() -> u32 { 5 }
fn closures(all: &[u32]) -> u32 {
    let add = |a: u32, b: u32| a + b;
    let mut sum = 0;
    for &it in all { sum = add(sum, it); }
    match sum { 0 => 1, other if other > LIMIT => other, _ => NAMES[0] }
}
fn main() {
    let (a, b) = Point { x: 1, y: 2 }.swapped();
    let _ = closures(&[a, b, call!(from_a_macro)]);
    let shown = 7;
    println!("{shown}");
}
END
    finds $file

    cat > un$file <<'END'
fn main() {
    // A comment that has count is no use.
    let count = 1;
    let mut later: u32;
    let (first, second) = (1, 2);
    let add = |left: u32, right: u32| left + first;
    if let Some(inner) = Some(add(1, 2)) {}
    for index in 0..3 {}
}
fn helper(size: u32, _kept: u32) { helper(1, 2) }
struct Lonely;
enum Choice { One }
const SIZE: u32 = 1;
static PLACE: u32 = 1;
type Alias = u32;
pub struct Shown;
impl Shown {
    fn hidden(&self) {}
    pub fn seen(&self, depth: u32) {}
}
pub(crate) fn inside() {}
END
    finds un$file \
        "un$file:3:9 warning: unused variable: \`count\` [unused_variables]" \
        "un$file:4:13 warning: unused variable: \`later\` [unused_variables]" \
        "un$file:5:17 warning: unused variable: \`second\` [unused_variables]" \
        "un$file:6:27 warning: unused variable: \`right\` [unused_variables]" \
        "un$file:7:17 warning: unused variable: \`inner\` [unused_variables]" \
        "un$file:8:9 warning: unused variable: \`index\` [unused_variables]" \
        "un$file:10:4 warning: function \`helper\` is never used [dead_code]" \
        "un$file:10:11 warning: unused variable: \`size\` [unused_variables]" \
        "un$file:11:8 warning: struct \`Lonely\` is never used [dead_code]" \
        "un$file:12:6 warning: enum \`Choice\` is never used [dead_code]" \
        "un$file:13:7 warning: constant \`SIZE\` is never used [dead_code]" \
        "un$file:14:8 warning: static \`PLACE\` is never used [dead_code]" \
        "un$file:15:6 warning: type alias \`Alias\` is never used [dead_code]" \
        "un$file:18:8 warning: function \`hidden\` is never used [dead_code]" \
        "un$file:19:24 warning: unused variable: \`depth\` [unused_variables]" \
        "un$file:21:15 warning: function \`inside\` is never used [dead_code]"
    grep -qx 'found 16 warnings' printed
done

# A contract uses a name too.
cat > contract.rt <<'END'
pub fn same(number: u32, other: u32) -> u32
    ensures { result ≡ number }
{
    7
}
END
finds contract.rt 'contract.rt:1:26 warning: unused variable: `other` [unused_variables]'

cat > allowed.rs <<'END'
#![allow(dead_code)]
#[allow(unused_variables)]
fn whole(a: u32) { let b = 1; }
#[expect(unused)]
fn expected(a: u32) {}
#[cfg_attr(any(), allow(unused_variables))]
fn sometimes(a: u32) {}
#[allow(clippy::unused, reason = "unused")]
fn of_another_tool(a: u32) {}
#[doc = "allow(unused)"]
fn documented(a: u32) {}
fn parts(#[allow(unused)] a: u32, b: u32) {
    #[allow(unused_variables)]
    let c = 1;
    let d = 1;
}
#[allow(unused)]
mod inner {
    fn deep(a: u32) {}
    #[warn(unused_variables)]
    fn closer(a: u32) {}
}
fn from_inside(a: u32) { #![allow(unused_variables)] }
END
finds allowed.rs \
    'allowed.rs:9:20 warning: unused variable: `a` [unused_variables]' \
    'allowed.rs:11:15 warning: unused variable: `a` [unused_variables]' \
    'allowed.rs:12:35 warning: unused variable: `b` [unused_variables]' \
    'allowed.rs:15:9 warning: unused variable: `d` [unused_variables]' \
    'allowed.rs:21:15 warning: unused variable: `a` [unused_variables]'

# A denied lint fails the step, and a warning beside it still shows.
cat > denied.rs <<'END'
#[deny(unused_variables)]
pub fn strict(a: u32) {}
pub fn loose(a: u32) {}
#[forbid(unused_variables)]
pub mod forbidden {
    #[allow(unused_variables)]
    pub fn no_way_out(a: u32) {}
}
END
fails denied.rs \
    'denied.rs:2:15 error: unused variable: `a` [unused_variables]' \
    'denied.rs:3:14 warning: unused variable: `a` [unused_variables]' \
    'denied.rs:7:23 error: unused variable: `a` [unused_variables]'
grep -qx 'found 2 errors' printed

# It turns what would warn into an error, and nothing that is allowed.
printf '#![deny(warnings)]\n#[allow(unused)]\nfn a() {}\nfn b() {}\n' > warnings.rs
fails warnings.rs 'warnings.rs:4:4 error: function `b` is never used [dead_code]'

# A file's settings hold for the files below it, and a use in any file counts.
mkdir -p outer
printf '#![allow(unused_variables)]\nmod outer;\nfn used_below() {}\nfn main() {}\n' > files.rs
printf 'pub mod below;\nfn dead(a: u32) {}\n' > outer/mod.rs
printf '#!/usr/bin/env rattle\n#[warn(unused_variables)]\npub fn go(a: u32) { super::super::used_below() }\n' > outer/below.rs
finds files.rs \
    './outer/mod.rs:2:4 warning: function `dead` is never used [dead_code]' \
    './outer/below.rs:3:11 warning: unused variable: `a` [unused_variables]'

# Code that a condition leaves out is not warned about, and what it names counts as used.
printf '#[cfg(any())]\nfn gone(a: u32) { kept() }\nfn kept() {}\n' > conditions.rs
finds conditions.rs

for text in 'fn main( {}' 'fn main() { let = 1; }'; do
    echo "$text" > broken.rs
    ! lint broken.rs
    grep -qF "this doesn't parse" printed
done
