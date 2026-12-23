//! Planning a static site upload: pure, with no file system and no socket.
//!
//! Owns: which site paths are pages, which carry a content hash, what
//! `Cache-Control` value each gets, how a key is built from a prefix and a
//! relative path, and the upload order.
//!
//! Pages come last: an uploaded page must never name an asset that is not
//! in storage yet. Each group is sorted by key, so the plan is
//! deterministic for the same input.

/// The cache lifetime used for an ordinary file when no `--cache` is given.
pub const DEFAULT_CACHE_SECONDS: u64 = 3600;

/// Pages always revalidate, so a new deploy is seen at once.
pub const PAGE_CACHE: &str = "public, max-age=0, must-revalidate";

/// A name carrying a 16-hex-digit fingerprint never changes its bytes.
pub const IMMUTABLE_CACHE: &str = "public, max-age=31536000, immutable";

/// The number of hex digits in a fingerprint segment, matching
/// `assets::HASH_DIGITS` (the hashed asset names).
pub const HASH_DIGITS: usize = 16;

/// How keys are built and how long ordinary files are cached.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Options {
    /// The key prefix for every uploaded object, without leading or trailing
    /// `/`. Empty means the bucket root.
    pub prefix: String,
    /// The `max-age` in seconds for files that are neither pages nor
    /// fingerprinted.
    pub cache_seconds: u64,
}

impl Default for Options {
    fn default() -> Options {
        Options { prefix: String::new(), cache_seconds: DEFAULT_CACHE_SECONDS }
    }
}

/// One file to publish: its relative site path and its full object key.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Entry {
    /// The path relative to the site directory, with `/` separators.
    pub path: String,
    /// The object key in the bucket.
    pub key: String,
}

/// Whether `path` names a page (`.html` or `.htm`, in any case).
pub fn is_page(path: &str) -> bool {
    match path.rsplit_once('.') {
        Some((_, extension)) => extension.eq_ignore_ascii_case("html") || extension.eq_ignore_ascii_case("htm"),
        None => false,
    }
}

/// Whether `path` has a dot-separated file name segment of exactly 16 ASCII
/// hex digits, such as `assets/app.0123456789abcdef.js` or
/// `photo.800w.0123456789abcdef.jpg`.
pub fn is_fingerprinted(path: &str) -> bool {
    let name = path.rsplit('/').next().unwrap_or(path);
    name.split('.').any(|segment| {
        segment.len() == HASH_DIGITS && segment.bytes().all(|b| b.is_ascii_hexdigit())
    })
}

/// The `Cache-Control` value for a file path.
pub fn cache_control(path: &str, cache_seconds: u64) -> String {
    if is_page(path) {
        PAGE_CACHE.to_string()
    } else if is_fingerprinted(path) {
        IMMUTABLE_CACHE.to_string()
    } else {
        format!("public, max-age={cache_seconds}")
    }
}

/// Normalizes a prefix by stripping leading and trailing `/`, and refuses a
/// prefix with a control character, backslash, empty (repeated `/`), `.` or
/// `..` segment.
pub fn normalize_prefix(prefix: &str) -> Result<String, String> {
    let trimmed = prefix.trim_matches('/');
    if trimmed.is_empty() {
        return Ok(String::new());
    }
    if trimmed.chars().any(|c| c.is_control()) {
        return Err("the prefix contains a control character".to_string());
    }
    if trimmed.contains('\\') {
        return Err("the prefix contains a backslash".to_string());
    }
    if trimmed.contains("//") {
        return Err("the prefix has a repeated slash".to_string());
    }
    for segment in trimmed.split('/') {
        if segment.is_empty() || segment == "." || segment == ".." {
            return Err(format!("the prefix has a {segment:?} segment"));
        }
    }
    Ok(trimmed.to_string())
}

/// Refuses a relative site path that is empty, absolute, contains a control
/// character or backslash, or has an empty, `.` or `..` segment.
pub fn validate_path(path: &str) -> Result<(), String> {
    if path.is_empty() {
        return Err("the site path is empty".to_string());
    }
    if path.starts_with('/') {
        return Err(format!("{path:?} is an absolute path"));
    }
    if path.chars().any(|c| c.is_control()) {
        return Err(format!("{path:?} contains a control character"));
    }
    if path.contains('\\') {
        return Err(format!("{path:?} contains a backslash"));
    }
    if path.contains("//") {
        return Err(format!("{path:?} has a repeated slash"));
    }
    for segment in path.split('/') {
        if segment.is_empty() || segment == "." || segment == ".." {
            return Err(format!("{path:?} has a {segment:?} segment"));
        }
    }
    Ok(())
}

/// Builds the object key for a normalized prefix and a relative site path.
pub fn key_for(prefix: &str, path: &str) -> Result<String, String> {
    let prefix = normalize_prefix(prefix)?;
    validate_path(path)?;
    if prefix.is_empty() {
        Ok(path.to_string())
    } else {
        Ok(format!("{prefix}/{path}"))
    }
}

/// Plans the upload order for `paths`: non-pages first, then pages, each
/// group sorted by key ascending.
pub fn plan(paths: &[String], prefix: &str) -> Result<Vec<Entry>, String> {
    let prefix = normalize_prefix(prefix)?;
    let mut entries = Vec::with_capacity(paths.len());
    for path in paths {
        validate_path(path)?;
        let key = if prefix.is_empty() { path.clone() } else { format!("{prefix}/{path}") };
        entries.push(Entry { path: path.clone(), key });
    }
    entries.sort_by(|a, b| {
        let a_page = is_page(&a.path);
        let b_page = is_page(&b.path);
        a_page.cmp(&b_page).then_with(|| a.key.cmp(&b.key))
    });
    Ok(entries)
}
