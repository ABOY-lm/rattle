//! The properties the module docs claim, over a loopback fake object store.

use crate::plan::{
    cache_control, is_fingerprinted, is_page, key_for, normalize_prefix, plan, validate_path, Options,
    DEFAULT_CACHE_SECONDS, IMMUTABLE_CACHE, PAGE_CACHE,
};
use crate::{publish_dir, PublishError};
use object_store::{Config, Credentials, Date, Header, Store};
use std::collections::HashMap;
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpListener};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::thread::{self, JoinHandle};
use std::time::Duration;

static NEXT_DIR: AtomicUsize = AtomicUsize::new(0);

fn example_credentials() -> Credentials {
    Credentials::new("AKIDEXAMPLE", "not-a-secret-test-key")
}

fn example_date() -> Date {
    Date { year: 2026, month: 12, day: 23, hour: 12, minute: 0, second: 0 }
}

fn hex_digest(bytes: &[u8]) -> String {
    let digest = crypto::sha256(bytes);
    let mut out = String::new();
    for byte in digest {
        out.push_str(&format!("{byte:02x}"));
    }
    out
}

// ---- fake S3 store ----

#[derive(Clone, Debug)]
struct Stored {
    body: Vec<u8>,
    headers: HashMap<String, String>,
}

#[derive(Clone, Debug)]
struct RequestRecord {
    method: String,
    path: String,
    headers: HashMap<String, String>,
}

#[derive(Default)]
struct State {
    objects: HashMap<String, Stored>,
    puts: Vec<String>,
    requests: Vec<RequestRecord>,
}

struct FakeStore {
    address: SocketAddr,
    shared: Arc<Mutex<State>>,
    stop: Arc<AtomicBool>,
    join: Option<JoinHandle<()>>,
}

impl FakeStore {
    fn start(bucket: &str) -> FakeStore {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let address = listener.local_addr().unwrap();
        listener.set_nonblocking(true).unwrap();
        let shared = Arc::new(Mutex::new(State::default()));
        let stop = Arc::new(AtomicBool::new(false));
        let thread_shared = Arc::clone(&shared);
        let thread_stop = Arc::clone(&stop);
        let bucket_prefix = format!("/{bucket}/");
        let join = thread::spawn(move || {
            while !thread_stop.load(Ordering::SeqCst) {
                match listener.accept() {
                    Ok((mut stream, _)) => {
                        let _ = stream.set_nonblocking(false);
                        let _ = stream.set_read_timeout(Some(Duration::from_secs(5)));
                        let _ = handle_one(&mut stream, &bucket_prefix, &thread_shared);
                    }
                    Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => {
                        thread::sleep(Duration::from_millis(1));
                    }
                    Err(_) => break,
                }
            }
        });
        FakeStore { address, shared, stop, join: Some(join) }
    }

    fn stop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        if let Some(join) = self.join.take() {
            let _ = join.join();
        }
    }

    fn puts(&self) -> Vec<String> {
        self.shared.lock().unwrap().puts.clone()
    }

    fn clear_puts(&self) {
        self.shared.lock().unwrap().puts.clear();
    }

    fn stored(&self, key: &str) -> Option<Stored> {
        self.shared.lock().unwrap().objects.get(key).cloned()
    }

    fn requests(&self) -> Vec<RequestRecord> {
        self.shared.lock().unwrap().requests.clone()
    }
}

impl Drop for FakeStore {
    fn drop(&mut self) {
        self.stop();
    }
}

fn handle_one(stream: &mut std::net::TcpStream, bucket_prefix: &str, shared: &Arc<Mutex<State>>) -> std::io::Result<()> {
    let mut head = Vec::new();
    let mut byte = [0u8; 1];
    while !head.ends_with(b"\r\n\r\n") {
        if stream.read_exact(&mut byte).is_err() {
            return Ok(());
        }
        head.push(byte[0]);
        if head.len() > 64 * 1024 {
            return Ok(());
        }
    }
    let text = String::from_utf8_lossy(&head);
    let mut lines = text.split("\r\n");
    let request_line = lines.next().unwrap_or("");
    let mut parts = request_line.split_whitespace();
    let method = parts.next().unwrap_or("").to_string();
    let path = parts.next().unwrap_or("").to_string();
    let mut headers = HashMap::new();
    for line in lines {
        if let Some((name, value)) = line.split_once(':') {
            headers.insert(name.trim().to_ascii_lowercase(), value.trim().to_string());
        }
    }
    let length = headers
        .get("content-length")
        .and_then(|value| value.parse::<usize>().ok())
        .unwrap_or(0);
    let mut body = vec![0u8; length];
    if length > 0 {
        stream.read_exact(&mut body)?;
    }
    let key = path.strip_prefix(bucket_prefix).unwrap_or(&path).to_string();
    let record = RequestRecord { method: method.clone(), path: path.clone(), headers: headers.clone() };
    let response = {
        let mut state = shared.lock().unwrap();
        state.requests.push(record);
        match method.as_str() {
            "PUT" => {
                let stored = Stored {
                    body,
                    headers: headers
                        .iter()
                        .filter(|(name, _)| {
                            matches!(name.as_str(), "content-type" | "cache-control" | "x-amz-meta-sha256")
                        })
                        .map(|(name, value)| (name.clone(), value.clone()))
                        .collect(),
                };
                state.objects.insert(key.clone(), stored);
                state.puts.push(key);
                b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n".to_vec()
            }
            "HEAD" => match state.objects.get(&key) {
                Some(stored) => {
                    let mut out = format!("HTTP/1.1 200 OK\r\nContent-Length: {}\r\n", stored.body.len());
                    for (name, value) in &stored.headers {
                        out.push_str(&format!("{name}: {value}\r\n"));
                    }
                    out.push_str("\r\n");
                    out.into_bytes()
                }
                None => b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n".to_vec(),
            },
            _ => b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n".to_vec(),
        }
    };
    stream.write_all(&response)?;
    stream.flush()
}

struct TempDir {
    path: PathBuf,
}

impl TempDir {
    fn new() -> TempDir {
        let id = NEXT_DIR.fetch_add(1, Ordering::SeqCst);
        let path = std::env::temp_dir().join(format!(
            "openrattle-publish-test-{}-{id}",
            std::process::id()
        ));
        let _ = std::fs::remove_dir_all(&path);
        std::fs::create_dir_all(&path).unwrap();
        TempDir { path }
    }

    fn write(&self, relative: &str, bytes: &[u8]) {
        let path = self.path.join(relative);
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent).unwrap();
        }
        std::fs::write(path, bytes).unwrap();
    }
}

impl Drop for TempDir {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.path);
    }
}

fn store_for(address: SocketAddr) -> Store {
    Store::new(Config {
        endpoint: format!("127.0.0.1:{}", address.port()),
        region: "us-east-1".to_string(),
        bucket: "site".to_string(),
        credentials: example_credentials(),
        service: "s3".to_string(),
    })
}

// ---- planning: pure rules ----

#[test]
fn page_fingerprint_and_cache_rules() {
    assert!(is_page("index.html"));
    assert!(is_page("about/index.HTML"));
    assert!(is_page("old.htm"));
    assert!(is_page("nested/OLD.Htm"));
    assert!(!is_page("style.css"));
    assert!(!is_page("page.html.txt"));
    assert!(!is_page("README"));

    assert!(is_fingerprinted("assets/app.0123456789abcdef.js"));
    assert!(is_fingerprinted("photo.800w.0123456789abcdef.jpg"));
    assert!(is_fingerprinted("a.ABCDEF0123456789.css"));
    assert!(!is_fingerprinted("assets/app.0123456789abcde.js"));
    assert!(!is_fingerprinted("assets/app.0123456789abcdef0.js"));
    assert!(!is_fingerprinted("assets/app.0123456789abcdeg.js"));
    assert!(!is_fingerprinted("style.css"));

    assert_eq!(cache_control("index.html", 60), PAGE_CACHE);
    assert_eq!(cache_control("assets/app.0123456789abcdef.js", 60), IMMUTABLE_CACHE);
    assert_eq!(cache_control("style.css", 60), "public, max-age=60");
    assert_eq!(cache_control("style.css", DEFAULT_CACHE_SECONDS), "public, max-age=3600");
}

#[test]
fn planning_orders_assets_before_pages_and_builds_keys() {
    let paths: Vec<String> = [
        "index.html",
        "style.css",
        "about/index.html",
        "assets/app.0123456789abcdef.js",
        "photo.800w.0123456789abcdef.jpg",
        "z.htm",
    ]
    .iter()
    .map(|p| p.to_string())
    .collect();
    let entries = plan(&paths, "/site/").unwrap();
    let keys: Vec<&str> = entries.iter().map(|entry| entry.key.as_str()).collect();
    assert_eq!(
        keys,
        [
            "site/assets/app.0123456789abcdef.js",
            "site/photo.800w.0123456789abcdef.jpg",
            "site/style.css",
            "site/about/index.html",
            "site/index.html",
            "site/z.htm",
        ]
    );
    assert_eq!(entries[0].path, "assets/app.0123456789abcdef.js");
    let last_asset = entries.iter().rposition(|entry| !is_page(&entry.path)).unwrap();
    let first_page = entries.iter().position(|entry| is_page(&entry.path)).unwrap();
    assert!(last_asset < first_page);
    assert_eq!(key_for("", "style.css").unwrap(), "style.css");
    assert_eq!(key_for("/site/", "style.css").unwrap(), "site/style.css");
}

#[test]
fn unsafe_paths_and_prefixes_are_refused() {
    for bad in ["", "/abs", "a//b", "a/./b", "a/../b", "..", ".", "a\\b", "a\nb", "a\0b"] {
        assert!(validate_path(bad).is_err(), "path {bad:?} was not refused");
    }
    for good in ["index.html", "about/index.html", "a..b", ".well-known/x"] {
        assert!(validate_path(good).is_ok(), "path {good:?} was refused");
    }
    assert_eq!(normalize_prefix("").unwrap(), "");
    assert_eq!(normalize_prefix("/").unwrap(), "");
    assert_eq!(normalize_prefix("/site/").unwrap(), "site");
    assert_eq!(normalize_prefix("a/b").unwrap(), "a/b");
    for bad in ["a//b", "a/./b", "a/../b", "a\\b", "a\nb"] {
        assert!(normalize_prefix(bad).is_err(), "prefix {bad:?} was not refused");
    }
    let paths = vec!["index.html".to_string(), "../escape".to_string()];
    assert!(plan(&paths, "").is_err());
    assert!(key_for("a/../b", "index.html").is_err());
}

#[cfg(unix)]
#[test]
fn a_symbolic_link_in_the_site_is_refused() {
    let dir = TempDir::new();
    dir.write("index.html", b"<html>hi</html>");
    let target = dir.path.join("target.txt");
    std::fs::write(&target, b"secret").unwrap();
    std::os::unix::fs::symlink(&target, dir.path.join("link.txt")).unwrap();
    let mut fake = FakeStore::start("site");
    let store = store_for(fake.address);
    let result = publish_dir(&dir.path, &store, &example_date(), &Options::default());
    assert!(matches!(result, Err(PublishError::Io(_))), "symlink was not refused: {result:?}");
    assert!(fake.puts().is_empty(), "nothing should be uploaded for a refused site");
    fake.stop();
}

// ---- publishing against the fake store ----

#[test]
fn publishing_twice_to_a_fake_store_uploads_only_what_changed() {
    let dir = TempDir::new();
    let page = b"<!doctype html><html><body>home</body></html>";
    let about = b"<!doctype html><html><body>about</body></html>";
    let script = b"console.log('app');";
    let style = b"body { margin: 0; }";
    dir.write("index.html", page);
    dir.write("about/index.html", about);
    dir.write("assets/app.0123456789abcdef.js", script);
    dir.write("style.css", style);
    dir.write(".DS_Store", b"ignored");

    let mut fake = FakeStore::start("site");
    let store = store_for(fake.address);
    let date = example_date();
    let options = Options::default();

    let first = publish_dir(&dir.path, &store, &date, &options).unwrap();
    let expected_order = vec![
        "assets/app.0123456789abcdef.js".to_string(),
        "style.css".to_string(),
        "about/index.html".to_string(),
        "index.html".to_string(),
    ];
    assert_eq!(first.uploaded, expected_order);
    assert!(first.unchanged.is_empty());
    assert_eq!(fake.puts(), expected_order, ".DS_Store must not be uploaded");

    // Every page PUT comes after every asset PUT.
    let page_puts: Vec<usize> = fake
        .puts()
        .iter()
        .enumerate()
        .filter(|(_, key)| is_page(key))
        .map(|(index, _)| index)
        .collect();
    let asset_puts: Vec<usize> = fake
        .puts()
        .iter()
        .enumerate()
        .filter(|(_, key)| !is_page(key))
        .map(|(index, _)| index)
        .collect();
    assert!(page_puts.iter().min().unwrap() > asset_puts.iter().max().unwrap());

    let page_stored = fake.stored("index.html").unwrap();
    assert_eq!(page_stored.body, page);
    assert_eq!(page_stored.headers.get("content-type").map(String::as_str), Some("text/html; charset=utf-8"));
    assert_eq!(page_stored.headers.get("cache-control").map(String::as_str), Some(PAGE_CACHE));
    assert_eq!(
        page_stored.headers.get("x-amz-meta-sha256").map(String::as_str),
        Some(hex_digest(page).as_str())
    );

    let asset_stored = fake.stored("assets/app.0123456789abcdef.js").unwrap();
    assert_eq!(asset_stored.body, script);
    assert_eq!(
        asset_stored.headers.get("content-type").map(String::as_str),
        Some("text/javascript; charset=utf-8")
    );
    assert_eq!(
        asset_stored.headers.get("cache-control").map(String::as_str),
        Some(IMMUTABLE_CACHE)
    );
    assert_eq!(
        asset_stored.headers.get("x-amz-meta-sha256").map(String::as_str),
        Some(hex_digest(script).as_str())
    );

    let style_stored = fake.stored("style.css").unwrap();
    assert_eq!(style_stored.headers.get("content-type").map(String::as_str), Some("text/css; charset=utf-8"));
    assert_eq!(
        style_stored.headers.get("cache-control").map(String::as_str),
        Some("public, max-age=3600")
    );
    assert_eq!(
        style_stored.headers.get("x-amz-meta-sha256").map(String::as_str),
        Some(hex_digest(style).as_str())
    );

    // The Authorization header signed the custom headers on PUT.
    for request in fake.requests().into_iter().filter(|request| request.method == "PUT") {
        assert!(request.path.starts_with("/site/"), "{}", request.path);
        let authorization = request.headers.get("authorization").unwrap();
        assert!(authorization.contains("SignedHeaders=cache-control;content-type;host;x-amz-content-sha256;x-amz-date;x-amz-meta-sha256"), "{authorization}");
    }

    // Change one file: the second run uploads only that key.
    let new_style = b"body { margin: 1px; }";
    dir.write("style.css", new_style);
    fake.clear_puts();
    let second = publish_dir(&dir.path, &store, &date, &options).unwrap();
    assert_eq!(second.uploaded, vec!["style.css".to_string()]);
    assert_eq!(
        second.unchanged,
        vec![
            "assets/app.0123456789abcdef.js".to_string(),
            "about/index.html".to_string(),
            "index.html".to_string(),
        ]
    );
    assert_eq!(fake.puts(), vec!["style.css".to_string()]);
    assert_eq!(fake.stored("style.css").unwrap().body, new_style);
    assert_eq!(
        fake.stored("style.css").unwrap().headers.get("x-amz-meta-sha256").map(String::as_str),
        Some(hex_digest(new_style).as_str())
    );

    // A third run with no change puts nothing.
    fake.clear_puts();
    let third = publish_dir(&dir.path, &store, &date, &options).unwrap();
    assert!(third.uploaded.is_empty());
    assert_eq!(third.unchanged.len(), 4);
    assert!(fake.puts().is_empty());

    fake.stop();
}

#[test]
fn changing_the_cache_lifetime_reuploads_even_unchanged_bytes() {
    let dir = TempDir::new();
    dir.write("index.html", b"<html>hi</html>");
    dir.write("style.css", b"body{}");
    dir.write("assets/app.0123456789abcdef.js", b"console.log(1)");
    let mut fake = FakeStore::start("site");
    let store = store_for(fake.address);
    let date = example_date();

    let first = publish_dir(&dir.path, &store, &date, &Options::default()).unwrap();
    assert_eq!(first.uploaded.len(), 3);
    fake.clear_puts();

    let options = Options { prefix: String::new(), cache_seconds: 60 };
    let second = publish_dir(&dir.path, &store, &date, &options).unwrap();
    assert_eq!(second.uploaded, vec!["style.css".to_string()]);
    assert!(second.unchanged.contains(&"index.html".to_string()));
    assert!(second.unchanged.contains(&"assets/app.0123456789abcdef.js".to_string()));
    assert_eq!(fake.puts(), vec!["style.css".to_string()]);
    assert_eq!(
        fake.stored("style.css").unwrap().headers.get("cache-control").map(String::as_str),
        Some("public, max-age=60")
    );
    fake.stop();
}

// ---- object-store header helper ----

#[test]
fn headers_are_normalized_before_signing_and_sending() {
    let header = Header::new("X-Amz-Meta-SHA256", "  ABC  ");
    assert_eq!(header.name, "x-amz-meta-sha256");
    assert_eq!(header.value, "ABC");
}
