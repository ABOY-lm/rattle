# https

HTTPS for [`server`](../server/README.md): a certificate chain and a P-256 key from PEM files, and one call that serves your routes over TLS 1.3. It joins [`tls`](../tls/README.md) (the protocol, as bytes in and bytes out), `server` (HTTP over a stream, with its limits, timeouts and clean stop) and the operating system's socket. Tracking: [#271](https://github.com/openrattleorg/rattle/issues/271), [the plan](../../rfcs/0000-https.md) step 8.

```rust
use std::{net::TcpListener, path::Path};

let tls = https::Tls::from_pem_files(Path::new("fullchain.pem"), Path::new("privkey.pem"))?;
let server = https::server(TcpListener::bind("0.0.0.0:8443")?, tls)?;
let stopper = server.stopper();      // as with `server::Server`
server.serve(router)?;               // or: https::serve(listener, router, tls)?
```

`notes` shows it: `notes 0.0.0.0:8443 --tls fullchain.pem privkey.pem`.

## Read this first

`tls` is plain Rust, **tested and not proved**, and has had **no outside review** ([its README](../tls/README.md#read-this-first)). This crate is the glue and the same is true of it. Until the interoperability runs of the plan are done, put a reverse proxy in front of a public server (see "HTTPS" in the [`server` README](../server/README.md#https)), and read "What this does not do" below.

## What it does

| | |
|---|---|
| `Tls::from_pem_files(chain, key)` | Reads both files once, at start (a file over 1 MiB, one that is not UTF-8 or one that is missing is `ConfigError::Read` with its path). A change of certificate needs a restart |
| `Tls::from_pem(chain_text, key_text)`, `Tls::new(chain_der, key)` | The same from text, or from the DER of the certificates and a `crypto::p256::SigningKey` |
| What `ConfigError` says | `Pem(..)` for a text that is not PEM, an encrypted key, a key of another kind (named: RSA, Ed25519, P-384) or no block; `KeyDoesNotMatch` for a key that is not the key of the first certificate, which would otherwise show only as a failed handshake in every browser; `ChainTooBig` over 65,535 bytes |
| `https::server(listener, tls)` | A `server::Server<Tls>`: `stopper()`, `serve(router)` and `is_secure()` are `server`'s own |
| `https::serve(listener, router, tls)` | As `server::serve` |
| `TlsStream` | `Read + Write` over a socket that the server shares, which sets its timeouts and cuts it off at a stop. You do not make one: `Tls` makes one for each connection (it is a `server::Transport`) |

How the stream behaves, each line tested:

- **The handshake** runs on the connection's own thread before its first request, with the deadline that `server` gives (`HANDSHAKE_TIMEOUT`, 10 s, as a total: a client that sends one byte every nine seconds does not get past it). A client that fails it is sent the alert that `tls` queued (written within one second), then the connection is closed and counted in `Stopper::handshakes()`.
- **Truncation.** A read returns `Ok(0)` only after the peer's `close_notify`. A connection that ends without one is `UnexpectedEof`, so a body that was cut off is never taken for a whole one (a request with half its body never reaches a handler, and `curl` treats a response that ends with the connection and has no `close_notify` as cut). An alert from the peer is `ConnectionAborted`; bytes that are not TLS are `InvalidData`.
- **Half-close.** A client may close its side as soon as it has sent, even in the flight of its `Finished` (TLS 1.3 allows it): what it sent before its `close_notify` is read, then `Ok(0)`. A client that closes before it has sent anything has not made a connection.
- **Timeouts** from the socket are passed on as they are, and nothing is lost: the half record that was read is kept, and so are the bytes that the socket did not take. So the server's ticks (it reads with a 50 ms timeout while a connection waits for a request) and its slow-client deadlines work on a TLS stream as on a socket.
- **Closing.** Dropping a stream that was set up writes what is unsent and then a `close_notify`, within one second.
- **ALPN** is `http/1.1`. A client that offers ALPN without it is refused with the alert of RFC 7301 (and counted); a client that offers none is served.
- **Limits** are `server`'s: 256 connections, 64 of them in a handshake at once (a 65th is closed at once, with no bytes), requests, bodies and timeouts as for plain HTTP. A handshake message may be 16 KiB.

## What this does not do

- A `101` on a TLS connection (WebSocket over `wss`): `server` answers the request with the 501 that `handle` gives. A later step changes `Takeover` from a socket to a boxed stream, which touches `http`, `ws` and `client`.
- HTTP/2 over TLS (`h2`), until `http2` is connected. Certificate reload. Client certificates. Session resumption and 0-RTT. SNI-based choice of certificate (one chain is served; the name is in `tls`'s `Status::Connected`). OCSP stapling. RSA and Ed25519 keys, and other curves. Reading the certificate (names, expiry): the key is compared with the certificate's, and nothing else of the certificate is looked at.
- **Slow clients from one address.** 64 clients that stall their handshakes keep new clients out for as long as they keep reconnecting. A limit per address belongs to a proxy or a later step.
- Wiping keys from memory, timing checks, a proof. See the README of `tls`.
- `Call` does not say whether it came over TLS (five crates build a `Call` by hand): ask `Server::is_secure()` and give the answer to the middleware that sets `Secure` on cookies.

## Tests

`stack/test.sh https` runs them. They need `openssl` and `curl` (each test that needs one says so and passes when it is missing: a skip, not a check). Each test makes a CA and a certificate for `localhost` and 127.0.0.1 with `openssl`, so that the clients verify the chain and the name.

- `openssl s_client` with the CA: verifies the chain and the name, negotiates TLS 1.3 with `TLS_CHACHA20_POLY1305_SHA256` and ALPN `http/1.1`, and gets the answer; with no ALPN it is served; with only `h2` it is refused and counted.
- `curl`: two requests of one command use one connection; 3,000,000 bytes down; 1 MiB up and back, byte for byte.
- A client that stops in the middle of a handshake (three of them) does not keep a real client out, and `stop` cuts them at once. 64 stalled handshakes: the next client is closed at once, and is served after they have gone. `accept` with a silent client gives up at the deadline it is given.
- A truncated connection: the client of `openssl s_client` is killed after it has sent, and the read is `UnexpectedEof`; a client that ends its input says `close_notify`, and the read is `Ok(0)`. A request with 10 of 100,000 body bytes and then no connection never reaches the handler. A response that ends with the connection is complete for `curl`.
- A client whose `Finished`, line and `close_notify` arrive in one read (a relay holds them until the client ends its side) is read to its end; one whose `close_notify` comes with its `Finished` and no data has not made a connection.
- A relay cuts each record of the request in two with 120 ms between the parts; the server's reads time out in the middle of a record (counted) and the 70 KB body arrives whole.
- The wrong key, an encrypted key, an Ed25519 key, no key, no certificate, the chain in the wrong order, a chain that is too long, a file that is missing, too large (exactly 1 MiB is read) or not text, each with its error.
- Plain HTTP sent to the TLS port is closed and counted; the failed handshake says why (`InvalidData`) and the client is sent `unexpected_message`; a plain alert from the client is `ConnectionAborted` and is not answered; a client that goes without a word is `UnexpectedEof`.

`stack/controls.py https` plants a bug for each guard and requires that exactly the named test fails.
