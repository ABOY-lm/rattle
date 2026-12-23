# object-store

A client for S3-compatible object storage: AWS Signature Version 4 (header
signing and presigned URLs) built on `crypto`, and GET, PUT, HEAD, DELETE of
an object over `client`, with path-style addressing.

## Read this first

This is plain Rust, **tested and not proved**, and it has had **no outside
review**. The signatures match two examples of the Amazon S3 documentation,
a signed `GET` and a presigned one. It was never run against a real store.

Plain `http://` only: this crate has no way yet to name the roots that
`client` needs for TLS. Use it on a private network, never across the
internet.

## What is here

| Module | What it owns |
|---|---|
| `sigv4` | AWS Signature Version 4: `sign` (header signing) and `presign` (presigned URLs). Pure: the date is given by the caller, never read from the clock. The `Debug` of `Credentials` hides the secret key. |
| `encode` | Percent-encoding of object keys (each `/`-separated segment encoded on its own) and query parameters (sorted by encoded key then value), as SigV4 requires. |
| `error` | `Error` and `ServerError`: errors carry the HTTP status and the XML `Code` element (such as `NoSuchKey` or `AccessDenied`). |
| `store` | `Store`: GET, PUT, PUT with extra signed headers (`put_with_headers`), HEAD and DELETE of an object. Path-style addressing (`http://endpoint/bucket/key`). An empty key, a control character or a `.` or `..` segment is refused before anything is sent; extra request headers such as `Content-Type`, `Cache-Control` and metadata are signed and sent, and a bad header is refused with `BadHeader`. Size limits on keys and bodies. |

## The properties it keeps

Tested in `src/tests.rs` over loopback sockets against a scripted fake
server:

- the two documented signatures;
- an empty key (it would name the bucket), a control character and a `.`
  or `..` segment are refused before anything is sent; spaces and non-ASCII
  bytes are percent-encoded;
- keys are percent-encoded as SigV4 requires (unreserved characters kept,
  everything else `%XX` uppercase);
- errors are read from the HTTP status and the XML `Code` element;
- `put_with_headers` signs and sends its extra headers, and refuses a bad header name or value;
- keys (1024 bytes) and bodies (10 MiB) have size limits;
- secrets never appear in `Debug` output or in any error.

## Status

`stack/controls.py` does not yet have controls for this crate.
