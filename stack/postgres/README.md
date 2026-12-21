# postgres

A blocking PostgreSQL client for the Rattle back end, on `std::net`. It connects, signs in with SCRAM-SHA-256, runs statements through the extended query protocol and ends the session in order. Every decision lives in pure modules with no I/O (`message`, `frontend`, `scram`, `login`, `exchange`, `row`, `param`, `reuse`), so they can be proved; what remains in `lib.rs` is a small amount of trusted I/O (the socket, the deadlines, the system's random bytes on Unix). Tracking: [#282](https://github.com/openrattleorg/rattle/issues/282).

**There is no TLS yet ([#271](https://github.com/openrattleorg/rattle/issues/271)).** Everything, the password proof included, crosses the network readable, so use it on a private network, never across the internet. Because of that, a server that asks for a clear-text or an MD5 password is refused with an error that says why, and the password is never sent.

```rust
use postgres::{Config, Connection, Options};

let config = Config::new("10.0.0.7", 5432, "app").password(&secret).database("shop");
let mut db = Connection::connect(&config, &Options::default())?;

// Values go beside the SQL, never into it.
let rows = db.query("SELECT id, name FROM users WHERE name = $1 AND age > $2::int", &[&name, &18])?;
for row in &rows {
    println!("{:?} {:?}", row.get_i64(0)?, row.get_text(1)?);   // None is SQL NULL
}

let mut tx = db.transaction()?;          // dropped without commit: ROLLBACK
tx.execute("UPDATE accounts SET balance = balance - $1 WHERE id = $2", &[&50, &1])?;
tx.execute("UPDATE accounts SET balance = balance + $1 WHERE id = $2", &[&50, &2])?;
tx.commit()?;
db.close()?;
```

| Part | What it does |
|---|---|
| `Connection::connect` | Start-up (protocol 3.0, `client_encoding=UTF8`), then sign in. One deadline, `connect_timeout`, covers connecting and signing in |
| `query`, `execute` | `Parse`, `Bind`, `Describe`, `Execute`, `Sync` in one write. The SQL is one statement with `$1`, `$2`, ...; the values are sent in `Bind`, each with its own length, in text format. There is no function that builds SQL from values, and a NUL byte in the SQL is refused. `execute` returns the count from the command tag |
| `ToParam` | Strings, `bool`, the integer types, `&T` and `Option<T>` (`None` is NULL). A bare NULL has no type for the server to guess: write `$1::int` |
| `Rows`, `Row` | Columns (name and type OID), rows, the command tag. `Row::get` gives `Option<&[u8]>` (`None` is NULL), `get_text`, `get_i32`, `get_i64` and `get_bool` read it and say `BadValue` when it does not fit |
| `transaction` | `BEGIN`, and a guard that `ROLLBACK`s when dropped. `commit` says `RolledBack` when the transaction had failed and the server rolled it back instead. One inside another is refused |
| `close` | `Terminate`; a dropped connection sends it too |
| `Pool` | Connections kept for reuse, with a size limit and a wait limit (see below) |
| `Error` | `Connect`, `Timeout`, `Io`, `Protocol`, `TooLarge`, `Unsupported`, `Auth`, `Server` (with the SQLSTATE, message, detail, hint and position), `BadRequest`, `NoColumn`, `BadValue`, `RolledBack`, `Unusable` |

## A pool of connections

Each `Connection::connect` is a TCP connect and a SCRAM sign-in (PBKDF2, 4,096 rounds by default), so a server that opens one per request wastes most of its time there. `Pool` keeps connections and lends them out.

```rust
use postgres::{Pool, PoolOptions};

let pool = Pool::new(&config, &Options::default(), &PoolOptions { max_size: 8, ..PoolOptions::default() })?;
let handler_pool = pool.clone();            // cheap: clones share one pool

let mut db = handler_pool.get()?;           // waits at most checkout_timeout, then PoolError::Timeout
let rows = db.query("SELECT 1", &[])?;      // a PooledConnection is a Connection
drop(db);                                   // back to the pool
pool.close();
```

| Setting | Default | Meaning |
|---|---|---|
| `max_size` | 10 | Most connections open at once, in use and idle together. At least 1 |
| `checkout_timeout` | 30 s | How long `get` waits, a new sign-in included. Then `PoolError::Timeout { waited, max_size }` |
| `max_lifetime` | 30 min | A connection this old is closed when it is returned, or before it is handed out again. `None`: no limit |
| `max_idle_age` | 10 min | An idle connection this old is closed, not reused. `None`: no limit |

What it promises:

- A connection that saw an I/O error, a timeout, a protocol error or a fatal server error is closed when it is returned, never handed out again.
- A connection returned inside a transaction, open or failed, is closed too. It is not repaired: ending the session makes the server roll the transaction back, and nothing is sent on a connection in an unknown state. Commit or roll back before you drop the guard.
- Old and long-idle connections are closed lazily, at the next `get` and at a return: there is no thread of its own, as in Go's `database/sql`. A quiet pool keeps its idle connections until the next `get` or `close`. A server that restarts leaves dead idle connections; the first statement on one fails with an error, the guard is dropped, and the next `get` opens a fresh one.
- `close` ends the idle sessions, wakes every waiting `get` with `PoolError::Closed`, and closes the connections in use as they are returned.
- Nothing is opened until the first `get`. A failed sign-in gives its place back.
- Waiting threads are not served in order of arrival. The count is per process: `max_size` times the number of processes must stay below PostgreSQL's `max_connections`.
- Bad settings (a size of 0, a time of zero) are an error from `Pool::new`, not a panic.

The module doc of `pool` cites the rules of r2d2, Go's `database/sql` and deadpool that these follow, and lists each property with its test. The decisions (what to do next, keep or close, too old or not) are in `reuse`, with no I/O and a clock that is a parameter.

## Signing in

SCRAM-SHA-256 as in RFC 5802 with the details of RFC 7677 and the PostgreSQL docs ("SCRAM-SHA-256 Authentication"). The nonce comes from `Options::nonce`, which is `crypto::random::fill` by default (`/dev/urandom` on Unix, so Unix only: on Windows sign-in fails with the error `this system has no source of random bytes here` until `crypto::random` has a source there) and which a test or a caller can replace. PBKDF2 is built on `crypto::hmac_sha256`. The client checks that:

- the server's nonce begins with ours and adds to it;
- the iteration count is at most `Options::max_iterations` (default 600,000; PostgreSQL uses 4,096), before any hashing is done, so a server cannot keep us busy;
- the server's signature is right, compared in constant time. After SCRAM has started, `AuthenticationOk` counts only once that has happened: a server that says "ok" without proving it knows the password is an error.

Not done: SASLprep (RFC 4013/7613). The password is used as its UTF-8 bytes. For an ASCII password that is identical. For one with characters that SASLprep would change (such as a no-break space or a compatibility form), the proof differs from the server's and sign-in fails with `28P01`; it never succeeds wrongly. The user name is sent empty in the SCRAM message, as libpq does: PostgreSQL takes it from the start-up message. Channel binding (`SCRAM-SHA-256-PLUS`) needs TLS.

## Base64 for SCRAM

The public `postgres::base64::{encode,decode}` API is exposed by `pub mod base64` in `src/lib.rs` for the Base64 used by SCRAM-SHA-256:

- `encode(bytes: &[u8]) -> String` implements RFC 4648 section 4: the alphabet is `A-Z`, `a-z`, `0-9`, `+`, `/` (not base64url), and padding is canonical: each group has four characters, with `=` only at the end when needed. SCRAM uses this encoding for the random nonce, the salt (`s=`), the client proof (`p=`) and the server signature (`v=`), as required by RFC 5802 section 2.2.
- `decode(text: &str) -> Option<Vec<u8>>` accepts only canonical RFC 4648/5802 input. It returns `None` for a length not divisible by four, padding in the middle or too much padding, characters outside the alphabet, or non-zero spare bits. Missing required padding, base64url characters, whitespace and otherwise non-canonical inputs are refused rather than silently normalized.

```rust
use postgres::base64::{encode, decode};

fn main() {
    assert_eq!(encode(b"foo"), "Zm9v");
    assert_eq!(decode("Zm9v"), Some(b"foo".to_vec()));
    assert_eq!(encode(b"f"), "Zg==");
    assert_eq!(decode("Zg="), None);   // missing required padding
    assert_eq!(decode("Zh=="), None);  // non-zero spare bits
}
```

## After an error

- A server error (`Error::Server`) is read on to `ReadyForQuery`, so the connection is in a known state and can carry on. A failed transaction stays failed (`tx_status()` says `Failed`) until it is rolled back.
- A fatal server error (`FATAL`, `PANIC`: for example the administrator ended the session), a broken or cut-off read, a timeout, a message that is not the protocol, a result over its limit and a COPY all make the connection **unusable**: every later call says `Error::Unusable` and sends nothing, and the socket is shut down. A late answer to a statement that timed out can never be taken for the answer to the next.
- A call that our own checks refuse (`BadRequest`, a NUL in the SQL) sends nothing and changes nothing.

## Limits and deadlines

`Options`: `connect_timeout` 10 s; `timeout` 30 s for one statement (writing it and reading the whole answer, one deadline, so a server that sends a byte now and then cannot hold the caller); `max_message` 16 MiB, checked as soon as the five header bytes of a message are in, before anything is buffered; `max_rows` 1,000,000; `max_result_bytes` 64 MiB; `max_iterations` 600,000. Every count and length inside a message is checked against the bytes that are left before anything is allocated, and the decoder never panics, whatever a server sends. It takes bytes in any split.

Looking up a host name has no deadline (`std` cannot bound it); an address needs none.

## Not here yet

TLS, COPY (refused, and the connection becomes unusable), notifications (`LISTEN`/`NOTIFY` messages are ignored safely, never delivered), binary formats, cancelling a statement, prepared statements that live beyond one call, `Parse` with parameter types, sending several statements in one call, float, bytea, date and array conversions, the other authentication methods (Kerberos, GSS, SSPI, clear-text, MD5).

```sh
stack/test.sh postgres
```

The tests run a scripted fake server over loopback for the order of messages and for servers that misbehave. They also use the example of RFC 7677. The pool's tests use a fake server that takes many connections. Real runs against an official `postgres` image are done by hand for now (see the PR): `a_pool_against_a_real_server_shares_few_sessions_and_drops_bad_ones` is `#[ignore]`d and runs with `PGHOST` (and `PGPORT`) set, a role `alice` with the password `pencil` and a database `shop`, as `postgres-tests --ignored`.
