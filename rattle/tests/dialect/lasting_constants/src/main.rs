// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A pointer to a borrowed constant stays valid, wherever the borrow became a pointer.

const ONE: u64 = 42;
const MANY: [u64; 4] = [1, 2, 3, 4];

const TITLE: &str = "spare";

struct Pair {
    first: u64,
    second: [u64; 2],
}

const PAIR: Pair = Pair {
    first: 9,
    second: [10, 11],
};

struct Keep(*const u64);

impl Keep {
    #[inline(never)]
    fn new(it: &u64) -> Keep {
        Keep(it)
    }
}

#[inline(never)]
fn by_variable() -> *const u64 {
    let it = &MANY;
    it as *const [u64; 4] as *const u64
}

#[inline(never)]
fn by_struct() -> *const u64 {
    Keep::new(&ONE).0
}

#[inline(never)]
fn by_literal() -> *const u64 {
    let it: &u64 = &77;
    it
}

#[inline(never)]
fn by_field() -> *const u64 {
    let it = &PAIR.second;
    let _ = PAIR.first;
    &it[1]
}

#[inline(never)]
fn by_closure() -> *const u64 {
    let make = || {
        let it = &MANY[2];
        it as *const u64
    };
    make()
}

/// Computing the constant needs another crate's type, and this crate has no `const_eval`. So it isn't kept, and the function still compiles.
#[inline(never)]
fn beside_a_pointer() -> bool {
    let here = 5u8;
    let pointer: *const u8 = &here;
    let title = &TITLE;
    !pointer.is_null() && title.starts_with("sp")
}

/// Whether it is in this thread's stack, near this frame.
#[inline(never)]
fn is_in_stack(pointer: *const u64) -> bool {
    let here = 0u64;
    (pointer as usize).abs_diff(&raw const here as usize) < 1 << 20
}

fn show(name: &str, pointer: *const u64) {
    if is_in_stack(pointer) {
        println!("{name}: gone");
    } else {
        println!("{name}: {}", unsafe { *pointer });
    }
}

fn main() {
    show("variable", by_variable());
    show("struct", by_struct());
    show("literal", by_literal());
    show("field", by_field());
    show("closure", by_closure());
    println!("beside: {}", beside_a_pointer());
}
