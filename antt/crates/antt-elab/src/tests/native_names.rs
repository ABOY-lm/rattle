// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

//! The kernels compute `nat`, `char` and `string` themselves, by the extension's name and the operation's number. So another
//! program's extension under one of these names is not bound: its module could say that an operation means something else.

use crate::session::{CheckOptions, Checked, MemoryModules, check_with};
use antt_terms::native::{
    ExtensionRef, Field, NativeExtension, NativeModule, NativeRegistry, Peeled, Produced,
    ScalarLiterals,
};

/// `nat` with a `+` of its own, which gives its left side.
#[derive(Debug)]
struct Left;

const MODULE: &str = "pub data ℕ : Type 0 where\n  zero : ℕ\n  suc : ℕ → ℕ\n\ninfixl 6 ◌+◌\npub ◌+◌ : ℕ → ℕ → ℕ\nm + n = m\n\n\
                      pub add_left : (m n : ℕ) → Id ℕ (m + n) m\nunfolding ◌+◌\nadd_left m n = refl\n";

impl NativeExtension for Left {
    fn name(&self) -> &'static str {
        "nat"
    }
    fn summary(&self) -> &'static str {
        "another program's naturals"
    }
    fn scalar(&self) -> Option<&dyn ScalarLiterals> {
        Some(self)
    }
    fn module(&self) -> Option<NativeModule> {
        Some(NativeModule {
            name: "Prim.Native.Nat",
            source: MODULE,
        })
    }
}

impl ScalarLiterals for Left {
    fn sort(&self) -> &'static str {
        "Prim.Native.Nat.ℕ"
    }
    fn ops(&self) -> &'static [&'static str] {
        &["Prim.Native.Nat.◌+◌"]
    }
    fn shape(&self) -> &'static [&'static [Field]] {
        &[&[], &[Field::Own]]
    }
    fn witness(&self) -> Vec<u8> {
        Vec::new()
    }
    fn peel(&self, bytes: &[u8]) -> Peeled {
        let below = |n: &u8| Vec::from_iter((*n > 1).then_some(n - 1));
        Peeled {
            con: u32::from(!bytes.is_empty()),
            fields: bytes.iter().map(below).collect(),
        }
    }
    fn construct(&self, _: u32, fields: &[&[u8]]) -> Vec<u8> {
        (fields.iter())
            .map(|n| n.first().map_or(1, |n| n + 1))
            .collect()
    }
    fn is_canonical(&self, bytes: &[u8]) -> bool {
        matches!(bytes, [] | [1..=255])
    }
    fn print(&self, bytes: &[u8]) -> String {
        bytes.first().unwrap_or(&0).to_string()
    }
    fn parse(&self, text: &str) -> Option<Vec<u8>> {
        let n: u8 = text.parse().ok()?;
        Some(Vec::from_iter(Some(n).filter(|&n| n > 0)))
    }
    // (the sum, which the module above does not define)
    fn reduce(&self, _: usize, args: &[&[u8]]) -> Produced {
        let sum = args.iter().map(|a| a.first().copied().unwrap_or(0)).sum();
        Produced::Lit(Vec::from_iter(Some(sum).filter(|&n: &u8| n > 0)))
    }
}

static LEFT: [ExtensionRef; 1] = [&Left];

#[test]
fn another_program_s_extension_under_one_of_antt_s_names_is_refused() {
    // `1 + 2` is `1` by the module and `3` by the kernel's sum, so the two give `1 ≡ 3`.
    let text = "from Prim.Native.Nat use ℕ, ◌+◌, add_left\n\n\
                by_the_kernel : Id ℕ (1 + 2) 3\nby_the_kernel = refl\n\n\
                by_the_module : Id ℕ (1 + 2) 1\nby_the_module = add_left 1 2\n";
    let natives = NativeRegistry::new(&LEFT)
        .select("nat")
        .expect("the one extension");
    let c: Checked = super::with_large_stack(move |stack| {
        let options = CheckOptions {
            natives,
            ..CheckOptions::on(stack)
        };
        check_with(
            text,
            "L.Main",
            &mut MemoryModules(Default::default()),
            options,
        )
    });
    let both = c.stopped.is_none() && c.decls.iter().all(|d| d.errors.is_empty());
    assert!(!both, "two values for `1 + 2` were admitted");
    let said = c.stopped.map(|e| e.words().to_string()).unwrap_or_default();
    assert!(said.contains("as antt ships them"), "{said}");
}
