# publish

Uploads a static site directory to S3-compatible object storage behind a
CDN, uploading only the files that changed. Tracking:
[#1427](https://github.com/openrattleorg/rattle/issues/1427).

```sh
stack/test.sh publish
AWS_ACCESS_KEY_ID=... AWS_SECRET_ACCESS_KEY=... \
  "$STACK_OUT/publish" site/ --bucket my-site --endpoint s3.amazonaws.com --region us-east-1 --prefix site/
```

Or from Rust:

```rust
use publish::plan::Options;
use publish::publish_dir;
use object_store::{Config, Credentials, Date, Store};

let store = Store::new(Config {
    endpoint: "localhost:9000".into(),
    region: "us-east-1".into(),
    bucket: "site".into(),
    credentials: Credentials::new(&access, &secret),
    service: "s3".into(),
});
let published = publish_dir(std::path::Path::new("site"), &store, &date, &Options::default())?;
println!("uploaded {:?}", published.uploaded);
```

`publish_dir` walks the folder, refuses symbolic links, non-regular files
and non-UTF-8 names, and skips `.DS_Store`. Every relative path becomes a
key under `Options.prefix` (leading and trailing `/` stripped). The pure
rules live in `plan`: pages (`.html` and `.htm`, any case) come last, and
within the non-page group and the page group keys are sorted ascending, so
no page is ever put in place before an asset it can name. Unsafe paths and
prefixes (control characters, backslashes, repeated `/`, empty, `.` or `..`
segments, absolute site paths) are refused before anything is uploaded.

## Cache policy and headers

| File | `Content-Type` | `Cache-Control` |
|---|---|---|
| `.html` / `.htm` | `files::mime::content_type` (`text/html; charset=utf-8`) | `public, max-age=0, must-revalidate` |
| A name with a 16-hex-digit dot segment (e.g. `assets/app.0123456789abcdef.js`, `photo.800w.0123456789abcdef.jpg`) | from the extension | `public, max-age=31536000, immutable` |
| Anything else | from the extension | `public, max-age=<cache_seconds>` (default 3600) |

Every object also carries `x-amz-meta-sha256`, the lowercase hex SHA-256 of
its bytes. On a later publish a `HEAD` is compared with the desired headers
and digest; the file is uploaded only when the metadata or headers differ.
Changing `cache_seconds` therefore re-uploads files whose bytes did not
change, because their `Cache-Control` header did.

## Limitations and tests

`object-store` speaks plain `http://` only: use this on a private network
(for example a local MinIO or a fake S3 server), never across the internet
until TLS roots can be named. The tests in `src/tests.rs` start a stateful
fake S3 HTTP server on loopback and publish twice, checking that the second
run uploads only the changed file, and that the third uploads nothing.

Run them with:

```sh
bash stack/test.sh publish
```
