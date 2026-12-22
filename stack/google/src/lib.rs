// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! `google`: clients for two Google Cloud APIs, Firestore (documents) and BigQuery (queries).
//!
//! Owns: [`Google`] (a project, an access token and the options of `client`) and [`Error`]. Every call
//! goes to `https://{service}.googleapis.com` with the token as `Authorization: Bearer`. The host is
//! fixed here and is never taken from the caller, so the token can't be sent anywhere else. The one
//! other address is `http://127.0.0.1`, for tests ([`Google::loopback`]).
//!
//! The token is the caller's, from `gcloud auth print-access-token` or from the metadata server of the
//! machine; this crate doesn't make or renew it. The certificates to trust are the caller's too:
//! `Options.tls`. Without them nothing is sent.

pub mod bigquery;
mod error;
pub mod firestore;

pub use error::Error;

use client::request::Request;
use client::{Options, Response};
use json::Value;
use std::fmt;

/// The project to work in and a token of one of its principals.
pub struct Google {
    project: String,
    token: String,
    options: Options,
    loopback: Option<u16>,
}

impl fmt::Debug for Google {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("Google").field("project", &self.project).field("token", &"[redacted]").finish()
    }
}

impl Google {
    /// Refuses a project ID that is not 6 to 30 lower-case letters, digits and hyphens, from a letter to
    /// a letter or a digit: it becomes part of a path. Refuses a token that could not be a header value.
    pub fn new(project: &str, token: &str, options: Options) -> Result<Google, Error> {
        let plain = |b: u8| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-';
        let starts = project.bytes().next().is_some_and(|b| b.is_ascii_lowercase());
        if !(6..=30).contains(&project.len()) || !starts || project.ends_with('-') || !project.bytes().all(plain) {
            return Err(Error::BadInput("not the ID of a project"));
        }
        if token.is_empty() || token.len() > 4096 || !token.bytes().all(|b| b.is_ascii_graphic()) {
            return Err(Error::BadInput("not an access token"));
        }
        Ok(Google { project: project.to_string(), token: token.to_string(), options, loopback: None })
    }

    /// Sends to `http://127.0.0.1:{port}` in place of Google.
    pub fn loopback(mut self, port: u16) -> Google {
        self.loopback = Some(port);
        self
    }

    pub fn project(&self) -> &str {
        &self.project
    }

    /// One request, and the JSON of a `2xx` answer.
    pub(crate) fn call(&self, service: &str, method: &str, path: &str, body: Option<&Value>) -> Result<Value, Error> {
        let url = match self.loopback {
            Some(port) => format!("http://127.0.0.1:{port}{path}"),
            None => format!("https://{service}.googleapis.com{path}"),
        };
        let mut request = Request::new(method, &url).map_err(Error::Client)?;
        let bearer = format!("Bearer {}", self.token);
        request = request.header("authorization", &bearer).map_err(Error::Client)?;
        let text = body.map(json::encode);
        if let Some(text) = &text {
            request = request.header("content-type", "application/json").map_err(Error::Client)?.body(text.as_bytes());
        }
        let response = client::send(&request, &self.options).map_err(Error::Client)?;
        if !(200..300).contains(&response.status) {
            return Err(Error::Service { status: response.status, code: error_code(&response) });
        }
        decode(&response.body)
    }
}

fn decode(body: &[u8]) -> Result<Value, Error> {
    let text = std::str::from_utf8(body).map_err(|_| Error::Answer("not UTF-8"))?;
    json::decode(text).map_err(|_| Error::Answer("not JSON"))
}

/// The name of the error, `error.status`, such as `PERMISSION_DENIED`. Only its capitals and `_` are
/// kept, and no message: a service may repeat in it what was sent.
fn error_code(response: &Response) -> String {
    let body = decode(&response.body).ok();
    // A method that answers a stream puts its error in an array.
    let first = match &body {
        Some(Value::Array(items)) => items.first(),
        other => other.as_ref(),
    };
    let named = first.and_then(|it| it.get("error")).and_then(|it| it.get("status")).and_then(Value::as_str);
    named.unwrap_or_default().chars().filter(|c| c.is_ascii_uppercase() || *c == '_').take(64).collect()
}

/// An object from names and values.
pub(crate) fn object(fields: Vec<(&str, Value)>) -> Value {
    Value::Object(fields.into_iter().map(|(name, value)| (name.to_string(), value)).collect())
}

pub(crate) fn string(value: &str) -> Value {
    Value::String(value.to_string())
}

#[cfg(test)]
mod tests;
