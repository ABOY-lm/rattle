//! The packets of QUIC version 1, from bytes and to bytes.
//!
//! | Module | RFC |
//! |---|---|
//! | `varint` | 9000 section 16: integers of 1, 2, 4 or 8 bytes |
//! | `number` | 9000 section 17.1: packet numbers cut to 1 to 4 bytes |
//! | `header` | 9000 section 17: what a datagram holds, before any key |
//! | `frame` | 9000 section 19: the frames in a packet's payload |
//! | `params` | 9000 section 18: transport parameters |
//! | `protect` | 9001 section 5: keys, sealing and opening packets |

pub mod error;
pub mod frame;
pub mod header;
pub mod number;
pub mod params;
pub mod protect;
pub mod varint;

/// Which end of a connection sent something.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Side {
    Client,
    Server,
}

/// The version that this code speaks (RFC 9000 section 15).
pub const VERSION: u32 = 1;

/// The longest connection ID of version 1 (RFC 9000 section 17.2).
pub const MAX_CONNECTION_ID: usize = 20;
