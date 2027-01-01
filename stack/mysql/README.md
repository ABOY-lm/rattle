# mysql

A blocking [MySQL 8 client](https://github.com/openrattleorg/rattle/issues/2324) written in Rattle. It uses [crypto](../crypto/README.md), [tls](../tls/README.md) and [x509](../x509/README.md). It needs no MySQL client library.

## Connect and run a query

Pass the DER bytes of the trusted root certificate as `ca`. The server certificate must match the host or IP address. Set `database` to `Some(name)` to select a database at login.

```rust
#![dialect(Rust)]

use mysql::{Config, Connection, Error, Value};
use std::time::Duration;

fn example(host: String, port: u16, user: String, password: String, ca: Vec<u8>) -> Result<(), Error> {
    let mut db = Connection::connect(&Config {
        host, port, user, password,
        database: None,
        tls_roots: Some(vec![ca]),
        timeout: Duration::from_secs(10),
    })?;
    db.begin()?;
    let result = db.execute("SELECT CAST(? AS SIGNED) AS n", &[Value::Int(-7)])?;
    assert_eq!(result.rows, vec![vec![Value::Int(-7)]]);
    db.commit()?;
    let answer = db.query("SELECT 'hello' AS greeting")?;
    assert_eq!(answer.rows, vec![vec![Value::Text("hello".into())]]);
    db.close()
}
```

- `query` sends one SQL statement. Use `execute` for user-supplied values. It prepares the statement on the server, binds each `?` in order, reads the binary result and closes the statement. Parameters are sent apart from SQL. A parameter cannot stand for a table or column name.
- `QueryResult` contains `columns` in order and `rows` in that same order. For an OK reply, read `affected_rows` and `last_insert_id`.
- `begin`, `commit` and `rollback` are explicit. A nested `begin` is refused. Some statements, including ordinary CREATE TABLE, [commit implicitly](https://dev.mysql.com/doc/refman/8.4/en/implicit-commit.html).
- `in_transaction()` reports the last status from an OK or EOF packet. A server error carries no status. With autocommit off, even a failed first insert can start a transaction. Call `rollback` after a transaction error, even if `in_transaction()` still reports false.
- `Error::Server` gives the error code, SQL state when present, and message. If closing a prepared statement also fails, the client returns the original server error. After a broken exchange, later commands return `Error::Unusable`. Losing the connection after a write can leave the outcome unknown. The client never retries a statement.
- `close` consumes the connection and sends COM_QUIT without waiting for a reply. Dropping the connection closes the socket without sending a command.

## Values

| MySQL result | Rattle value |
|---|---|
| SQL NULL | `Value::Null` |
| Signed or unsigned integer, including YEAR | `Int(i64)` or `UInt(u64)` |
| FLOAT or DOUBLE | `Float(f64)`, finite values only |
| Character data, JSON, DECIMAL | `Text(String)` in UTF-8, keeping the digits of a decimal |
| Binary strings, BLOB, BIT, GEOMETRY | `Bytes(Vec<u8>)` |

Both query paths use this mapping. For prepared parameters, `Text` sends a string and `Bytes` sends binary data. The connection starts in utf8mb4. Keep that character set for the session.

## Login and limits

- Use `tls_roots: Some(roots)` to request TLS 1.3. Certificate verification is mandatory in this mode. The client answers an optional certificate request with an empty list. It cannot present a client certificate and never falls back to plain TCP after a TLS failure.
- The account must use `caching_sha2_password`, even when the server announces `mysql_native_password` as its default. A full login with a nonempty password requires verified TLS. Plain TCP (`tls_roots: None`) supports a cached login or an empty password, leaves traffic unencrypted and does not fetch an RSA key. A cache miss can happen after a server restart.
- `timeout` covers the whole login, including waiting for DNS. After login it applies to each read or write operation, including partial transfers within it. A query with many packets can take longer.
- One packet holds at most 16,777,214 payload bytes. Fragmentation, LOCAL INFILE, multiple results, cursors and temporal result types are unsupported. Cast temporal values to CHAR to read them as text.
- The client buffers a result in memory. Limits are 4,096 columns, 65,536 rows, 1,048,576 values and 32 MiB of payload per result. Each prepare metadata block has its own 32 MiB limit.

## Tests

Run `stack/test.sh mysql` from the repository root. The regular tests need no database. [The recorded session](src/tests.rt) checks the bytes sent by the client against replies from MySQL 8.0.46 with a fixed handshake challenge. It covers login, recovery after a server error, both query protocols and transaction commands. Separate tests run TLS over loopback.

[The live test](src/tests/live.rt) is opt-in. Use a disposable MySQL 8 server on 127.0.0.1 with a certificate for that IP and an account named `rattle_test` using `caching_sha2_password`. Grant it CREATE TEMPORARY TABLES on the database `rattle_test`. Start with a fresh account to exercise full authentication. In a private directory put `port` and `password` without trailing newlines, the DER root in `ca.der` and an unrelated DER root in `other.der`.

```sh
export RATTLE_MYSQL_TEST_DIR=/absolute/path/to/private/directory
out=$(mktemp -d)
STACK_OUT="$out" stack/test.sh mysql
id=$(awk '/::real_mysql_over_verified_tls / {print $1}' "$out/log/mysql.list")
status=0
"$out/programs/mysql_tests" "$id" || status=$?
test "$status" = 50
```

The Rattle test harness returns 50 on success. The test checks the negotiated cipher, writes and reads a temporary InnoDB table, commits one insert, rolls another back and checks rejection of an unrelated root.
