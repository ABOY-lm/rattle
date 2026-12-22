//! `http3`: HTTP/3 for the Rattle back end. See issue #273.
//!
//! Owns (currently): the packets of QUIC version 1 (`quic`, RFC 9000 and RFC
//! 9001), and what HTTP/3 puts on QUIC's streams: frames and stream types
//! (`frame`), `settings`, header fields compressed with QPACK (`qpack`, RFC
//! 9204) and the rules on requests and responses (`message`, RFC 9114). Not
//! here yet: the connection between the two, with its streams, loss recovery
//! and TLS handshake.
//!
//! All of it is pure: no sockets, no clocks, no threads and no `unsafe`. Like
//! the rest of `stack/`, these files use Rattle's Rust dialect (`.rs`), so
//! `rustc` builds them today; contracts come when moved to `.rt`.

pub mod error;
pub mod frame;
pub mod message;
pub mod qpack;
pub mod quic;
pub mod settings;

#[cfg(test)]
mod rfc9001_vectors;
#[cfg(test)]
mod tests;
