//! GET, PUT, HEAD and DELETE of an object over `stack/client`, with SigV4
//! signing.
//!
//! Owns: `Store`, which holds the endpoint, region, credentials and bucket,
//! and the four object operations. Each operation validates the key, builds
//! the path-style URL, signs the request (including any extra headers given
//! to `put_with_headers`), sends it through `client::send`, and reads errors
//! from the status and the XML `Code` element.
//!
//! Path-style addressing is used: the URL is
//! `http://endpoint/bucket/encoded-key`, not `bucket.endpoint/key`.
//!
//! The properties it keeps, tested in `tests.rs`: an empty key, a control
//! character or a `.` or `..` segment is refused before anything is sent;
//! keys are percent-encoded as SigV4 requires; errors carry the status and the XML
//! `Code`; bodies and keys have size limits; secrets never appear in
//! `Debug` output or in any error.

use crate::encode::{encode_path, encode_query, encode_segment};
use crate::error::{Error, ServerError};
use crate::sigv4::{self, Credentials, Date};
use client::request::Request;
use client::url::Url;
use client::{Options, Response};

/// The largest object key we accept, in bytes. S3 keys are up to 1024
/// bytes; we refuse longer ones before building a URL.
pub const MAX_KEY: usize = 1024;

/// The largest request body we will send, in bytes (default 10 MiB, the
/// same as `client::Options::default().max_body`).
pub const MAX_BODY: usize = 10 * 1024 * 1024;

/// The largest error body we will read and parse for the XML `Code`, in
/// bytes.
pub const MAX_ERROR_BODY: usize = 64 * 1024;

/// Where and how to reach the object store.
#[derive(Clone)]
pub struct Config {
    /// The endpoint host, e.g. `"s3.amazonaws.com"` or `"localhost:9000"`
    /// for a fake server. No scheme; `http://` is assumed (for TLS,
    /// `client` needs roots, which this crate can't name yet).
    pub endpoint: String,
    /// The AWS region, e.g. `"us-east-1"`.
    pub region: String,
    /// The bucket name.
    pub bucket: String,
    /// Access key ID and secret access key.
    pub credentials: Credentials,
    /// The service name for signing, `"s3"` for S3-compatible stores.
    pub service: String,
}

impl std::fmt::Debug for Config {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        // The credentials (and thus the secret) are never printed.
        f.debug_struct("Config")
            .field("endpoint", &self.endpoint)
            .field("region", &self.region)
            .field("bucket", &self.bucket)
            .field("credentials", &"[redacted]")
            .field("service", &self.service)
            .finish()
    }
}

/// A client for one bucket on one endpoint.
pub struct Store {
    config: Config,
    options: Options,
}

impl Store {
    /// Creates a store with the default options (30 s timeout, 16 KiB head,
    /// 100 headers, 10 MiB body).
    pub fn new(config: Config) -> Store {
        Store { config, options: Options::default() }
    }

    /// Creates a store with explicit options.
    pub fn with_options(config: Config, options: Options) -> Store {
        Store { config, options }
    }

    /// The full path for an object: `/bucket/encoded-key`.
    ///
    /// An empty key is refused: `/bucket/` names the bucket, so a delete
    /// would delete the bucket. So are a `.` or `..` segment, which a server
    /// or proxy may resolve into another object or bucket, and control
    /// characters. Everything else, a space included, is percent-encoded.
    fn object_path(&self, key: &str) -> Result<String, Error> {
        let bucket = &self.config.bucket;
        if bucket.is_empty() || bucket.contains('/') || bucket == "." || bucket == ".." {
            return Err(Error::BadKey("the bucket name is empty, a dot segment or holds a slash"));
        }
        if key.is_empty() {
            return Err(Error::BadKey("is empty"));
        }
        if key.len() > MAX_KEY {
            return Err(Error::TooLarge("the object key"));
        }
        if key.bytes().any(|b| b.is_ascii_control()) || bucket.bytes().any(|b| b.is_ascii_control()) {
            return Err(Error::BadKey("contains a control character"));
        }
        if key.split('/').any(|segment| segment == "." || segment == "..") {
            return Err(Error::BadKey("has a `.` or `..` segment"));
        }
        Ok(format!("/{}{}", encode_segment(bucket), encode_path(key)))
    }

    /// Parses the URL and returns it with the authority (the `Host` header
    /// value) for signing.
    fn parse_url(&self, path: &str) -> Result<(String, String), Error> {
        let url_text = format!("http://{}{}", self.config.endpoint, path);
        let url = Url::parse(&url_text).map_err(|_| Error::BadHeader("the URL could not be parsed"))?;
        Ok((url_text, url.authority()))
    }

    /// Signs and sends a request, returning the response or a server error.
    /// `headers` are extra request headers: they are signed and sent.
    fn send_signed(
        &self,
        method: &str,
        path: &str,
        body: &[u8],
        headers: &[sigv4::Header],
        date: &Date,
    ) -> Result<Response, Error> {
        check_date(date)?;
        let (url_text, authority) = self.parse_url(path)?;
        let extra: Vec<sigv4::Header> =
            headers.iter().map(|h| sigv4::Header::new(&h.name, &h.value)).collect();
        let signed = sigv4::sign(
            &self.config.credentials,
            method,
            path,
            "",
            &extra,
            body,
            date,
            &self.config.region,
            &self.config.service,
            &authority,
        );
        let mut request = Request::new(method, &url_text)
            .map_err(|_| Error::BadHeader("the URL could not be built"))?;
        for header in &extra {
            request = request
                .header(&header.name, &header.value)
                .map_err(|_| Error::BadHeader("a request header"))?;
        }
        let request = request
            .header("x-amz-date", &signed.amz_date)
            .map_err(|_| Error::BadHeader("x-amz-date"))?
            .header("x-amz-content-sha256", &signed.content_sha256)
            .map_err(|_| Error::BadHeader("x-amz-content-sha256"))?
            .header("Authorization", &signed.authorization)
            .map_err(|_| Error::BadHeader("Authorization"))?
            .body(body);
        let response = client::send(&request, &self.options).map_err(|e| {
            Error::Client(match e {
                client::Error::BadUrl(_) => "the URL is not valid",
                client::Error::BadRequest(_) => "the request is not valid",
                client::Error::Connect(_) => "could not connect",
                client::Error::Timeout => "timed out",
                client::Error::Io(_) => "the connection failed",
                client::Error::Malformed(_) => "the answer is malformed",
                client::Error::TooLarge(_) => "the answer is too large",
                // A client that speaks TLS has one more kind.
                #[allow(unreachable_patterns)]
                _ => "the connection could not be secured",
            })
        })?;
        if (200..300).contains(&response.status) {
            Ok(response)
        } else {
            Err(parse_server_error(&response))
        }
    }

    /// GET an object. Returns the body.
    pub fn get(&self, key: &str, date: &Date) -> Result<Vec<u8>, Error> {
        let path = self.object_path(key)?;
        let response = self.send_signed("GET", &path, b"", &[], date)?;
        Ok(response.body)
    }

    /// PUT an object. `body` is the object content.
    pub fn put(&self, key: &str, body: &[u8], date: &Date) -> Result<(), Error> {
        self.put_with_headers(key, body, &[], date)
    }

    /// PUT an object with extra request headers (e.g. `content-type`,
    /// `cache-control` or metadata). The headers are signed as part of
    /// SigV4 and sent with the request; an invalid header name or value is
    /// refused with `Error::BadHeader` before anything is sent.
    pub fn put_with_headers(
        &self,
        key: &str,
        body: &[u8],
        headers: &[sigv4::Header],
        date: &Date,
    ) -> Result<(), Error> {
        if body.len() > MAX_BODY {
            return Err(Error::TooLarge("the object body"));
        }
        for header in headers {
            let controlled = ["host", "content-length", "transfer-encoding", "connection", "x-amz-date", "x-amz-content-sha256", "authorization"]
                .iter()
                .any(|name| header.name.eq_ignore_ascii_case(name));
            if controlled {
                return Err(Error::BadHeader("a header this operation controls"));
            }
        }
        let path = self.object_path(key)?;
        self.send_signed("PUT", &path, body, headers, date)?;
        Ok(())
    }

    /// HEAD an object. Returns the response headers (e.g. `Content-Length`,
    /// `ETag`).
    pub fn head(&self, key: &str, date: &Date) -> Result<Vec<(String, String)>, Error> {
        let path = self.object_path(key)?;
        let response = self.send_signed("HEAD", &path, b"", &[], date)?;
        Ok(response.headers)
    }

    /// DELETE an object.
    pub fn delete(&self, key: &str, date: &Date) -> Result<(), Error> {
        let path = self.object_path(key)?;
        self.send_signed("DELETE", &path, b"", &[], date)?;
        Ok(())
    }

    /// Builds a presigned URL for GET. Returns the full URL with the
    /// `X-Amz-*` query parameters appended.
    pub fn presign_get(&self, key: &str, date: &Date, expires: u32) -> Result<String, Error> {
        if !(1..=604800).contains(&expires) {
            return Err(Error::BadDate("expires must be 1 to 604800 seconds (7 days)"));
        }
        check_date(date)?;
        let path = self.object_path(key)?;
        let (_, authority) = self.parse_url(&path)?;
        let params = sigv4::presign(
            &self.config.credentials,
            "GET",
            &path,
            &[],
            date,
            &self.config.region,
            &self.config.service,
            &authority,
            expires,
        );
        let query = encode_query(&params);
        Ok(format!("http://{}{}?{}", self.config.endpoint, path, query))
    }
}

/// Refuses a date that does not exist, before it is signed and sent.
fn check_date(date: &Date) -> Result<(), Error> {
    if date.is_valid() {
        Ok(())
    } else {
        Err(Error::BadDate("not a date and time that exist"))
    }
}

/// Parses the XML `Code` and `Message` elements from an error body.
/// Returns a `ServerError` with the status and the code.
fn parse_server_error(response: &Response) -> Error {
    let body = &response.body[..response.body.len().min(MAX_ERROR_BODY)];
    let text = String::from_utf8_lossy(body);
    let code = xml_element(&text, "Code").unwrap_or_default();
    let message = xml_element(&text, "Message").unwrap_or_default();
    Error::Server(ServerError { status: response.status, code, message })
}

/// Extracts the text of the first `<tag>...</tag>` element, if present.
fn xml_element(text: &str, tag: &str) -> Option<String> {
    let open = format!("<{tag}>");
    let close = format!("</{tag}>");
    let start = text.find(&open)? + open.len();
    let end = text[start..].find(&close)? + start;
    Some(text[start..end].to_string())
}
