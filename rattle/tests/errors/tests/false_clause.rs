// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

trait spec {}

// After a whole bound it takes `spec {}` for a clause, and the next block for the body.
fn main() {
    #[cfg(test)]
    fn helper<T>() where T: Copy spec {}
    { unreachable!(); }
}
