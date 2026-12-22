//! X.509 certificates as pure code: a strict DER reader and a certificate
//! parser (RFC 5280). Bytes in, values out; no input or output, no clock, no
//! files, no signature check.
//!
//! This is the first step of a TLS client's certificate checking (`rfcs/0000-https.md` covers
//! the server). A parser comes first because every later check
//! reads what the parser gives it, and because it handles bytes that a stranger
//! chose before anything has been checked. The rules it is held to:
//!
//! - No panic and no read past the end for any input.
//! - No allocation that grows with a length field: values are views into the input, and
//!   the lists (extensions, names) are capped.
//! - One way to write each value: DER and nothing else (see `der`).
//! - Every refusal is an [`Error`] with a fixed text.
//! - What this crate does not understand and a verifier must not overlook is
//!   refused (a critical extension) or kept apart (a name type, a key type), never
//!   skipped silently.
//!
//! Plain Rust, tested and not proved, and with no outside review. Do not put it
//! in front of a trust decision on the strength of these tests alone.
//!
//! | Module | What |
//! |---|---|
//! | `error` | the error type |
//! | `der` | the DER reader and the checks for each primitive type |
//! | `time` | UTCTime and GeneralizedTime to Unix seconds |
//! | `oid` | the identifiers in use, as bytes |
//! | `name` | `Name` and `GeneralName` |
//! | `algorithm` | signature algorithm identifiers and public keys |
//! | `extensions` | the extensions that a client reads |
//! | `certificate` | `Certificate::parse` |
//!
//! The tests are in `tests/`, a file for each module, with a builder for certificates in `testing.rs`.

pub mod algorithm;
pub mod certificate;
pub mod der;
pub mod error;
pub mod extensions;
pub mod name;
pub mod oid;
pub mod time;

pub use certificate::{Certificate, Version, MAX_CERT_LEN};
pub use error::{Error, Result};

#[cfg(test)]
mod testing;
#[cfg(test)]
mod tests;
