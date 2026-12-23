//! `publish`: upload a static site directory to S3-compatible object
//! storage, uploading only the files that changed.
//!
//! Owns: the pure planning in `plan` (page and fingerprint checks, cache
//! headers, path and prefix validation, upload order), and the disk and
//! store walk here in `publish_dir`. Pages (`.html`, `.htm`) are uploaded
//! last, so no page names an asset that is not in the store yet. Each file
//! carries its content type, a `Cache-Control` policy and its SHA-256 in
//! `x-amz-meta-sha256`; on a later run a `HEAD` compares those headers and
//! the digest, and a file is uploaded only when something differs.
//!
//! The properties it keeps, tested in `tests.rs`: planning puts non-pages
//! before pages and sorts each group by key; unsafe paths and prefixes are
//! refused; a second publish uploads only the changed file, and a third
//! uploads nothing; a changed cache lifetime re-uploads the same bytes.

pub mod plan;

use crate::plan::Options;
use object_store::{Date, Error as StoreError, Header, Store};
use std::path::Path;

/// What one publish did: keys uploaded and keys left unchanged, each in the
/// order they were planned (non-pages first, then pages).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Published {
    pub uploaded: Vec<String>,
    pub unchanged: Vec<String>,
}

/// Why a publish failed.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum PublishError {
    /// A path or prefix was unsafe or malformed.
    Plan(String),
    /// A file or folder could not be walked or read.
    Io(String),
    /// The object store refused an operation or was unreachable.
    Store(StoreError),
}

impl std::fmt::Display for PublishError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            PublishError::Plan(message) => write!(f, "invalid path or prefix: {message}"),
            PublishError::Io(message) => write!(f, "file error: {message}"),
            PublishError::Store(error) => write!(f, "object store error: {error}"),
        }
    }
}

impl std::error::Error for PublishError {}

impl From<StoreError> for PublishError {
    fn from(error: StoreError) -> PublishError {
        PublishError::Store(error)
    }
}

impl From<std::io::Error> for PublishError {
    fn from(error: std::io::Error) -> PublishError {
        PublishError::Io(error.to_string())
    }
}

/// Publishes every regular file under `dir` to `store`.
pub fn publish_dir(dir: &Path, store: &Store, date: &Date, options: &Options) -> Result<Published, PublishError> {
    let mut paths = Vec::new();
    walk(dir, "", &mut paths)?;
    let entries = plan::plan(&paths, &options.prefix).map_err(PublishError::Plan)?;
    let mut published = Published { uploaded: Vec::new(), unchanged: Vec::new() };
    for entry in entries {
        let full = dir.join(&entry.path);
        let bytes = std::fs::read(&full)
            .map_err(|error| PublishError::Io(format!("{}: {error}", full.display())))?;
        let digest = hex_digest(&crypto::sha256(&bytes));
        let content_type = files::mime::content_type(&entry.path);
        let cache = plan::cache_control(&entry.path, options.cache_seconds);
        let headers = [
            Header::new("content-type", content_type),
            Header::new("cache-control", &cache),
            Header::new("x-amz-meta-sha256", &digest),
        ];
        let unchanged = match store.head(&entry.key, date) {
            Ok(remote) => matches_remote(&remote, &digest, content_type, &cache),
            Err(StoreError::Server(server)) if server.status == 404 => false,
            Err(error) => return Err(PublishError::Store(error)),
        };
        if unchanged {
            published.unchanged.push(entry.key);
        } else {
            store.put_with_headers(&entry.key, &bytes, &headers, date)?;
            published.uploaded.push(entry.key);
        }
    }
    Ok(published)
}

/// Whether the `HEAD` response says the stored object already has the
/// desired digest and headers. Header names are compared without case.
fn matches_remote(headers: &[(String, String)], digest: &str, content_type: &str, cache: &str) -> bool {
    header_value(headers, "x-amz-meta-sha256").is_some_and(|value| value.eq_ignore_ascii_case(digest))
        && header_value(headers, "content-type") == Some(content_type)
        && header_value(headers, "cache-control") == Some(cache)
}

/// The trimmed value of the first header named `name`, ignoring case.
fn header_value<'a>(headers: &'a [(String, String)], name: &str) -> Option<&'a str> {
    headers
        .iter()
        .find(|(header_name, _)| header_name.eq_ignore_ascii_case(name))
        .map(|(_, value)| value.trim())
}

/// Walks `dir` recursively, collecting relative paths with `/` separators.
/// `.DS_Store` is skipped; symbolic links, non-regular files, non-UTF-8
/// names and IO errors are refused.
fn walk(dir: &Path, relative: &str, out: &mut Vec<String>) -> Result<(), PublishError> {
    let read = std::fs::read_dir(dir)
        .map_err(|error| PublishError::Io(format!("{}: {error}", dir.display())))?;
    let mut names = Vec::new();
    for entry in read {
        let entry = entry
            .map_err(|error| PublishError::Io(format!("{}: {error}", dir.display())))?;
        let name = entry.file_name();
        let Some(name) = name.to_str() else {
            return Err(PublishError::Io(format!("{}: a file name is not UTF-8", dir.display())));
        };
        if name == ".DS_Store" {
            continue;
        }
        names.push(name.to_string());
    }
    names.sort();
    for name in names {
        let full = dir.join(&name);
        let metadata = std::fs::symlink_metadata(&full)
            .map_err(|error| PublishError::Io(format!("{}: {error}", full.display())))?;
        let file_type = metadata.file_type();
        let child = if relative.is_empty() { name.clone() } else { format!("{relative}/{name}") };
        if file_type.is_symlink() {
            return Err(PublishError::Io(format!("refusing symbolic link {}", full.display())));
        }
        if file_type.is_dir() {
            walk(&full, &child, out)?;
        } else if file_type.is_file() {
            out.push(child);
        } else {
            return Err(PublishError::Io(format!("refusing non-regular file {}", full.display())));
        }
    }
    Ok(())
}

/// The lowercase hex SHA-256 of `bytes`.
fn hex_digest(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for &byte in bytes {
        out.push(HEX[usize::from(byte >> 4)] as char);
        out.push(HEX[usize::from(byte & 0x0f)] as char);
    }
    out
}

#[cfg(test)]
mod tests;
