// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

//! Identifiers.
//!
//! There is no interner, so an identifier means the same on every thread and in every crate. Within
//! a pass it is a `&str` into the source, and a result that is cached holds a [`Name`].

ghost { from Rattle.base.specs.Text use Text };
ghost { from Rattle.core.specs.Lemmas.Traits.Cmp use text_total as nat_list_cmp_total };
ghost {
  from Rattle.core.specs.Lemmas.Traits.PartialCmp use of_equivalence as partial_equiv_from_equiv
};
ghost { from Rattle.core.specs.Text.Utf8 use IsUtf8 };
ghost { from Rattle.core.specs.Traits.Cmp use list_cmp as slice_cmp, nat_cmp };
ghost { from Rattle.limits.specs.TheConstants use SHORT_NAME_BYTES };
ghost { from Rattle.std_lemmas.specs.Comparisons use bytes_eq };
ghost {
  from Rattle.std_lemmas.specs.Lemmas.Comparisons use
    IsEquivalence-bytes_eq as nat_list_eq_equiv, IsPartialOrder-text_cmp as texts_po,
    bytes_eq-eq-text_eq as texts_ties
};
ghost { from std.Path use ap };

use limits::SHORT_NAME_BYTES;
use std::cmp::Ordering;
use std::marker::Model;
use std::{fmt, str};

/// An identifier that owns its text. A contract sees only the text.
#[derive(Debug, Drop)]
pub struct Name {
    text: Spelling,
}

/// Most names are short, and those need no allocation.
#[derive(Drop)]
pub(crate) enum Spelling {
    Short(Short),
    Long(String),
}

/// A text that is kept in place.
#[derive(Drop)]
pub(crate) struct Short {
    len: u8,
    bytes: [u8; SHORT_NAME_BYTES],
    ghost invariant: {
        (len ≤ SHORT_NAME_BYTES) × IsUtf8 (take len bytes)
    },
}

impl Model for Short {
    ghost Value = { Text };

    ghost Short = {
        λ len bytes. take len bytes
    };
}

impl Short {
    #[inline]
    fn new(text: &str) -> Self
        requires { length text.now ≤ SHORT_NAME_BYTES }
        ensures { result ≡ text.now }
    {
        let mut bytes = [0; SHORT_NAME_BYTES];
        bytes[..text.len()].copy_from_slice(text.as_bytes());
        Short {
            len: text.len() as u8,
            bytes,
        }
    }

    #[inline]
    fn as_str(&self) -> &str
        ensures { result.now ≡ self.now }
    {
        unsafe { str::from_utf8_unchecked(&self.bytes[..self.len as usize]) }
    }

    #[inline]
    fn copied(&self) -> Self
        ensures { result ≡ self.now }
    {
        Short {
            len: self.len,
            bytes: self.bytes,
        }
    }
}

impl Spelling {
    ghost { from Rattle.base.specs.Name use text_of };

    #[inline]
    fn as_str(&self) -> &str
        ensures { result.now ≡ text_of self.now }
    {
        match self {
            Spelling::Short(text) => text.as_str(),
            Spelling::Long(text) => text.as_str(),
        }
    }
}

// TODO(debug-output): say what this writes, once `Debug` has a contract.
impl fmt::Debug for Spelling {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        fmt::Debug::fmt(&self.as_str(), f)
    }
}

impl Model for Name {
    ghost { from Rattle.base.specs.Text use Text };

    ghost Value = { Text };

    ghost { from Rattle.base.specs.Name use text_of };

    ghost Name = {
        λ text. text_of text
    };
}

impl Name {
    #[inline]
    pub fn new(text: &str) -> Self
        ensures { result ≡ text.now }
    {
        let text = if text.len() <= SHORT_NAME_BYTES {
            Spelling::Short(Short::new(text))
        } else {
            Spelling::Long(String::from(text))
        };
        Name { text }
    }

    pub fn from_string(text: String) -> Self
        ensures { result ≡ text }
    {
        Name {
            text: Spelling::Long(text),
        }
    }

    #[inline]
    pub fn as_str(&self) -> &str
        ensures { result.now ≡ self.now }
    {
        self.text.as_str()
    }
}

impl Clone for Name {
    ghost { from Rattle.core.specs.Traits.Clone use always };

    ghost is_clone = { λ name clone. clone ≡ name };
    ghost exact = { always };

    fn clone(&self) -> Self {
        let text = match &self.text {
            Spelling::Short(text) => Spelling::Short(text.copied()),
            Spelling::Long(text) => Spelling::Long(text.clone()),
        };
        Name { text }
    }
}

// A comparison can't be derived for a type whose model hides something.
impl PartialEq for Name {
    ghost eq = { bytes_eq };

    ghost laws = {
        record {
          symm = (partial_equiv_from_equiv nat_list_eq_equiv).symm;
          trans = (partial_equiv_from_equiv nat_list_eq_equiv).trans; }
    };

    #[inline]
    fn eq(&self, other: &Self) -> bool {
        self.as_str() == other.as_str()
    }
}

impl Eq for Name {
    ghost laws = {
        record {
          refl = (nat_list_eq_equiv).refl;
          symm = (nat_list_eq_equiv).symm;
          congr = (nat_list_eq_equiv).congr; }
    };
}

impl PartialOrd for Name {
    ghost partial_cmp = { λ a b. Some (slice_cmp nat_cmp a b) };

    ghost laws = { record { antisymm = λ x y. ap Some (nat_list_cmp_total.antisymm x y); trans = texts_po.trans; matches_eq = texts_ties; congr = texts_po.congr } };

    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

impl Ord for Name {
    ghost cmp = { slice_cmp nat_cmp };

    ghost total = {
        record {
          antisymm = (nat_list_cmp_total).antisymm;
          trans = (nat_list_cmp_total).trans;
          congr = (nat_list_cmp_total).congr; }
    };

    ghost matches_partial_cmp = { λ _ _. refl };

    ghost matches_eq = { texts_ties };

    fn cmp(&self, other: &Self) -> Ordering {
        self.as_str().cmp(&other.as_str())
    }
}
