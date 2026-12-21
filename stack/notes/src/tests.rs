//! The properties the crate doc claims, through the real routes and the
//! real `server::handle`, over a real database file.

use crate::store::Store;
use crate::{app, Config, MAX_NOTE, MAX_NOTES, MAX_USERS, SESSION_SECONDS};
use db::value::Value;
use http::router::Router;
use server::Handler;
use session::signed::{self, Keys};
use std::cell::Cell;
use std::io::{Cursor, Read, Write};
use std::path::PathBuf;
use std::sync::atomic::{AtomicUsize, Ordering};

struct Pipe(Cursor<Vec<u8>>, Vec<u8>);

impl Read for Pipe {
    fn read(&mut self, buf: &mut [u8]) -> std::io::Result<usize> {
        self.0.read(buf)
    }
}

impl Write for Pipe {
    fn write(&mut self, buf: &[u8]) -> std::io::Result<usize> {
        self.1.write(buf)
    }
    fn flush(&mut self) -> std::io::Result<()> {
        Ok(())
    }
}

thread_local! {
    /// The app's clock in these tests: each test thread has its own, and `server::handle` runs the handler on it.
    static NOW: Cell<u64> = const { Cell::new(1_800_000_000) };
}

fn clock() -> u64 {
    NOW.with(Cell::get)
}

fn pass_time(seconds: u64) {
    NOW.with(|now| now.set(now.get() + seconds));
}

const KEY: [u8; 32] = [7; 32];

fn keys(key: &[u8; 32]) -> Keys {
    Keys::new(&[key]).unwrap()
}

/// What an answer says.
struct Reply {
    status: u16,
    headers: Vec<(String, String)>,
    body: String,
}

impl Reply {
    fn header(&self, name: &str) -> Option<&str> {
        self.headers.iter().find(|(n, _)| n.eq_ignore_ascii_case(name)).map(|(_, v)| v.as_str())
    }

    /// The `Set-Cookie` field, whole.
    fn set_cookie(&self) -> &str {
        self.header("Set-Cookie").unwrap_or("")
    }

    /// The `name=value` of the `Set-Cookie`, as a browser sends it back.
    fn cookie(&self) -> String {
        self.set_cookie().split(';').next().unwrap_or("").to_string()
    }
}

/// An app over a database file of its own.
struct Site {
    router: Router<Handler>,
    path: PathBuf,
    secure: bool,
}

static FILES: AtomicUsize = AtomicUsize::new(0);

impl Site {
    fn new() -> Site {
        let path = std::env::temp_dir().join(format!("notes-test-{}-{}.db", std::process::id(), FILES.fetch_add(1, Ordering::SeqCst)));
        let _ = std::fs::remove_file(&path);
        NOW.with(|now| now.set(1_800_000_000));
        Site::open(path, false, MAX_USERS, MAX_NOTES)
    }

    fn open(path: PathBuf, secure: bool, max_users: usize, max_notes: usize) -> Site {
        let mut config = Config::new(keys(&KEY), secure);
        // The least `auth` takes, so that the tests do not spend their time hashing.
        config.iterations = auth::password::MIN_ITERATIONS;
        config.clock = clock;
        let store = Store::open(&path, max_users, max_notes).unwrap();
        Site { router: app(config, store).unwrap(), path, secure }
    }

    /// Stops the program and starts it again on the same file.
    fn restart(self) -> Site {
        let next = Site::open(self.path.clone(), self.secure, MAX_USERS, MAX_NOTES);
        // Not dropped: that would delete the file the new site is using.
        std::mem::forget(self);
        next
    }

    fn ask(&self, method: &str, path: &str, headers: &[(&str, &str)], body: &str) -> Reply {
        let extra: String = headers.iter().map(|(n, v)| format!("{n}: {v}\r\n")).collect();
        let request = format!("{method} {path} HTTP/1.1\r\nHost: a\r\n{extra}Content-Length: {}\r\n\r\n{body}", body.len());
        let mut pipe = Pipe(Cursor::new(request.into_bytes()), Vec::new());
        server::handle(&mut pipe, &self.router).unwrap();
        let out = String::from_utf8(pipe.1).unwrap();
        let (head, body) = out.split_once("\r\n\r\n").unwrap();
        let mut lines = head.split("\r\n");
        let status = lines.next().unwrap()[9..12].parse().unwrap();
        let headers = lines.filter_map(|l| l.split_once(": ")).map(|(n, v)| (n.to_string(), v.to_string())).collect();
        Reply { status, headers, body: body.to_string() }
    }

    fn get(&self, path: &str, cookie: &str) -> Reply {
        self.ask("GET", path, &[("Cookie", cookie)], "")
    }

    fn send(&self, method: &str, path: &str, cookie: &str, body: &str) -> Reply {
        self.ask(method, path, &[("Cookie", cookie)], body)
    }

    /// Signs up through the API and returns the cookie.
    fn sign_up(&self, name: &str) -> String {
        let reply = self.ask("POST", "/api/signup", &[], &format!(r#"{{"name": "{name}", "password": "correct horse"}}"#));
        assert_eq!(reply.status, 201, "{}", reply.body);
        reply.cookie()
    }

    fn add(&self, cookie: &str, text: &str) -> i64 {
        let reply = self.send("POST", "/api/notes", cookie, &format!(r#"{{"text": "{text}"}}"#));
        assert_eq!(reply.status, 201, "{}", reply.body);
        let value = json::decode(&reply.body).unwrap();
        let json::Value::Object(entries) = value else { panic!("{}", reply.body) };
        match entries.iter().find(|(k, _)| k == "id") {
            Some((_, json::Value::Number(id))) => *id as i64,
            _ => panic!("{}", reply.body),
        }
    }

    fn texts(&self, cookie: &str) -> String {
        let reply = self.get("/api/notes", cookie);
        assert_eq!(reply.status, 200, "{}", reply.body);
        reply.body
    }
}

impl Drop for Site {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(&self.path);
    }
}

#[test]
fn a_person_signs_up_and_keeps_notes_through_the_api() {
    let site = Site::new();
    let cookie = site.sign_up("ana");
    assert_eq!(site.texts(&cookie), r#"{"notes":[]}"#);
    let id = site.add(&cookie, "buy milk");
    assert_eq!(site.texts(&cookie), format!(r#"{{"notes":[{{"id":{id},"text":"buy milk"}}]}}"#));
    assert_eq!(site.get(&format!("/api/notes/{id}"), &cookie).body, format!(r#"{{"id":{id},"text":"buy milk"}}"#));
    let edit = site.send("PUT", &format!("/api/notes/{id}"), &cookie, r#"{"text": "buy oat milk"}"#);
    assert_eq!((edit.status, edit.body.as_str()), (200, format!(r#"{{"id":{id},"text":"buy oat milk"}}"#).as_str()));
    assert_eq!(site.send("DELETE", &format!("/api/notes/{id}"), &cookie, "").status, 204);
    assert_eq!(site.texts(&cookie), r#"{"notes":[]}"#);
    assert_eq!(site.get("/health", "").body, "ok");
}

#[test]
fn a_password_is_stored_only_as_auths_hash() {
    let site = Site::new();
    site.sign_up("ana");
    let mut file = db::store::Database::open(&site.path).unwrap();
    let rows = file.execute("SELECT hash FROM users WHERE name = ?", &[Value::Text("ana".into())]).unwrap().rows;
    let [row] = rows.as_slice() else { panic!("{rows:?}") };
    let [Value::Text(stored)] = row.as_slice() else { panic!("{row:?}") };
    assert!(stored.starts_with("$pbkdf2-sha256$i=10000$"), "{stored}");
    assert!(!stored.contains("correct horse"));
    assert_eq!(auth::password::verify(b"correct horse", stored, 1_000_000), Ok(true));
    assert_eq!(auth::password::verify(b"wrong horse", stored, 1_000_000), Ok(false));
}

#[test]
fn a_taken_name_a_weak_password_and_a_bad_name_are_refused() {
    let site = Site::new();
    site.sign_up("ana");
    let try_up = |name: &str, password: &str| site.ask("POST", "/api/signup", &[], &format!(r#"{{"name": "{name}", "password": "{password}"}}"#));
    assert_eq!(try_up("ana", "another one").status, 409);
    assert_eq!(try_up("bob", "short").status, 400);
    assert_eq!(try_up("bob", "1234567").status, 400);
    assert_eq!(try_up("bob", "12345678").status, 201);
    for name in ["", "ab", "Ana", "a b", "ana\\u0000", "é-é-é", &"a".repeat(33), "a/b"] {
        let reply = try_up(name, "long enough");
        assert_eq!(reply.status, 400, "{name:?}: {}", reply.body);
        assert_eq!(reply.header("Set-Cookie"), None);
    }
    assert_eq!(try_up(&"a".repeat(32), "long enough").status, 201);
    for body in ["", "nope", "[]", r#"{"name": "x"}"#, r#"{"name": 1, "password": "long enough"}"#, r#"{"name": "cy", "password": "long enough", "x": "y"}"#] {
        assert_eq!(site.ask("POST", "/api/signup", &[], body).status, 400, "{body}");
    }
}

#[test]
fn a_wrong_password_and_an_unknown_name_get_the_same_answer() {
    let site = Site::new();
    site.sign_up("ana");
    let login = |name: &str, password: &str| site.ask("POST", "/api/login", &[], &format!(r#"{{"name": "{name}", "password": "{password}"}}"#));
    let wrong = login("ana", "not the password");
    let unknown = login("nobody", "not the password");
    let bad_name = login("No Body!", "not the password");
    for reply in [&wrong, &unknown, &bad_name] {
        assert_eq!((reply.status, reply.body.as_str(), reply.header("Set-Cookie")), (401, "wrong name or password", None));
    }
    assert_eq!(login("ana", "correct horse").status, 200);
}

#[test]
fn signing_in_gives_a_new_session_each_time() {
    let site = Site::new();
    let first = site.sign_up("ana");
    let login = site.ask("POST", "/api/login", &[], r#"{"name": "ana", "password": "correct horse"}"#);
    assert_eq!(login.status, 200);
    let second = login.cookie();
    assert_ne!(first, second);
    // Both sessions work: a second device does not end the first.
    assert_eq!(site.get("/api/notes", &first).status, 200);
    assert_eq!(site.get("/api/notes", &second).status, 200);
}

#[test]
fn signing_out_ends_the_session_and_clears_the_cookie() {
    let site = Site::new();
    let cookie = site.sign_up("ana");
    let out = site.send("POST", "/api/logout", &cookie, "");
    assert_eq!(out.status, 204);
    assert!(out.set_cookie().starts_with("sid=;") && out.set_cookie().contains("Max-Age=0"), "{}", out.set_cookie());
    // The old cookie is still signed and not expired, but the session is gone.
    assert_eq!(site.get("/api/notes", &cookie).status, 401);
    assert_eq!(site.send("POST", "/api/notes", &cookie, r#"{"text": "x"}"#).status, 401);
    // Signing out with no session is not an error, and clears the cookie too.
    let again = site.send("POST", "/api/logout", "", "");
    assert_eq!(again.status, 204);
    assert!(again.set_cookie().contains("Max-Age=0"));
}

#[test]
fn the_cookie_is_signed_http_only_same_site_and_secure_over_tls() {
    let site = Site::new();
    let reply = site.ask("POST", "/api/signup", &[], r#"{"name": "ana", "password": "correct horse"}"#);
    let field = reply.set_cookie();
    assert!(field.starts_with("sid="), "{field}");
    for part in ["HttpOnly", "SameSite=Lax", "Path=/", &format!("Max-Age={SESSION_SECONDS}")] {
        assert!(field.contains(part), "{part} is not in {field}");
    }
    assert!(!field.contains("Secure"), "{field}");
    // The value is signed with the app's key, under the cookie's name.
    let value = reply.cookie();
    let cookies = session::cookie::Cookies::parse(&value);
    assert!(signed::read(&keys(&KEY), "sid", &cookies, clock(), &signed::Policy::new(SESSION_SECONDS)).is_ok());

    let path = site.path.with_extension("tls.db");
    let _ = std::fs::remove_file(&path);
    let tls = Site::open(path, true, MAX_USERS, MAX_NOTES);
    let reply = tls.ask("POST", "/api/signup", &[], r#"{"name": "ana", "password": "correct horse"}"#);
    let field = reply.set_cookie();
    assert!(field.starts_with("__Host-sid=") && field.contains("; Secure") && field.contains("HttpOnly") && field.contains("SameSite=Lax"), "{field}");
    assert_eq!(tls.get("/api/notes", &reply.cookie()).status, 200);
    // And the plain site's cookie is no session there.
    assert_eq!(tls.get("/api/notes", &value).status, 401);
    // Signing out writes the same name with the same flags, or a browser would not take it.
    let out = tls.send("POST", "/api/logout", &reply.cookie(), "");
    assert_eq!(out.status, 204);
    assert!(out.set_cookie().starts_with("__Host-sid=;") && out.set_cookie().contains("Max-Age=0") && out.set_cookie().contains("; Secure"), "{}", out.set_cookie());
}

#[test]
fn each_account_sees_and_edits_only_its_own_notes() {
    let site = Site::new();
    let (ana, bob) = (site.sign_up("ana"), site.sign_up("bob"));
    let mine = site.add(&ana, "ana's secret");
    let theirs = site.add(&bob, "bob's note");
    assert_eq!(site.texts(&ana), format!(r#"{{"notes":[{{"id":{mine},"text":"ana's secret"}}]}}"#));
    assert_eq!(site.texts(&bob), format!(r#"{{"notes":[{{"id":{theirs},"text":"bob's note"}}]}}"#));
    // Another account's note is 404, as if it were not there: never 403.
    let missing = site.get("/api/notes/999", &bob);
    for (method, body) in [("GET", ""), ("PUT", r#"{"text": "mine now"}"#), ("DELETE", "")] {
        let reply = site.send(method, &format!("/api/notes/{mine}"), &bob, body);
        assert_eq!((reply.status, reply.body.as_str()), (404, missing.body.as_str()), "{method}");
    }
    assert_eq!(site.send("POST", &format!("/notes/{mine}/delete"), &bob, "").status, 404);
    // None of it changed Ana's note.
    assert_eq!(site.get(&format!("/api/notes/{mine}"), &ana).body, format!(r#"{{"id":{mine},"text":"ana's secret"}}"#));
    assert!(!site.get("/", &bob).body.contains("ana&#39;s secret") && !site.get("/", &bob).body.contains("secret"));
    // A note id has one spelling, and a made-up one is 404 too.
    for id in ["01", "+1", "-1", "1.0", "x", "99999999999999999999"] {
        assert_eq!(site.get(&format!("/api/notes/{id}"), &ana).status, 404, "{id}");
    }
}

#[test]
fn a_forged_wrong_or_expired_cookie_is_no_session() {
    let site = Site::new();
    let cookie = site.sign_up("ana");
    assert_eq!(site.get("/api/notes", &cookie).status, 200);
    let value = cookie.strip_prefix("sid=").unwrap().to_string();
    // One character of the signature changed.
    let mut forged = value.clone().into_bytes();
    let last = forged.len() - 1;
    forged[last] = if forged[last] == b'A' { b'B' } else { b'A' };
    let forged = String::from_utf8(forged).unwrap();
    // A session id the database does not hold, signed with the right key.
    let unknown = signed::sign(&keys(&KEY), "sid", b"no-such-session", clock()).unwrap();
    // A real session id, signed with another key.
    let other = signed::sign(&keys(&[9; 32]), "sid", b"anything", clock()).unwrap();
    // The right value under another cookie's name.
    let renamed = signed::sign(&keys(&KEY), "other", b"anything", clock()).unwrap();
    for bad in [format!("sid={forged}"), format!("sid={unknown}"), format!("sid={other}"), format!("sid={renamed}"), "sid=".into(), "sid=x.y".into(), format!("sid={value}; sid={value}")] {
        assert_eq!(site.get("/api/notes", &bad).status, 401, "{bad}");
        assert_eq!(site.send("POST", "/api/notes", &bad, r#"{"text": "x"}"#).status, 401, "{bad}");
        assert!(site.get("/", &bad).body.contains("Sign in"), "{bad}");
    }
    // Past its week the genuine cookie is refused, and so is the session it named.
    pass_time(SESSION_SECONDS + 1);
    assert_eq!(site.get("/api/notes", &cookie).status, 401);
}

#[test]
fn a_stored_hash_that_auth_cannot_read_signs_nobody_in() {
    let site = Site::new();
    site.sign_up("ana");
    let mut file = db::store::Database::open(&site.path).unwrap();
    for hash in ["", "plain text", "$pbkdf2-sha256$i=10000$AAAA$AAAA"] {
        file.execute("UPDATE users SET hash = ? WHERE name = ?", &[Value::Text(hash.into()), Value::Text("ana".into())]).unwrap();
        let site = Site::open(site.path.clone(), false, MAX_USERS, MAX_NOTES);
        for password in ["correct horse", hash, ""] {
            let body = format!(r#"{{"name": "ana", "password": "{password}"}}"#);
            assert_eq!(site.ask("POST", "/api/login", &[], &body).status, 401, "{hash:?} {password:?}");
        }
        std::mem::forget(site);
    }
}

#[test]
fn the_database_ends_a_session_that_a_good_cookie_still_names() {
    let site = Site::new();
    let cookie = site.sign_up("ana");
    let rows = db::store::Database::open(&site.path).unwrap().execute("SELECT sid FROM sessions", &[]).unwrap().rows;
    let [row] = rows.as_slice() else { panic!("{rows:?}") };
    let [Value::Text(sid)] = row.as_slice() else { panic!("{row:?}") };
    // A week and a second later, a cookie signed just now for the old session id is
    // fresh to `session` but the session itself has ended.
    pass_time(SESSION_SECONDS + 1);
    let fresh = signed::sign(&keys(&KEY), "sid", sid.as_bytes(), clock()).unwrap();
    assert_eq!(site.get("/api/notes", &format!("sid={fresh}")).status, 401);
    assert_eq!(site.get("/api/notes", &cookie).status, 401);
    // A new sign in is a new session, and removes the old rows.
    assert_eq!(site.ask("POST", "/api/login", &[], r#"{"name": "ana", "password": "correct horse"}"#).status, 200);
    let rows = db::store::Database::open(&site.path).unwrap().execute("SELECT sid FROM sessions", &[]).unwrap().rows;
    assert_eq!(rows.len(), 1);
}

#[test]
fn a_session_the_database_forgot_is_no_session_even_with_a_good_cookie() {
    let site = Site::new();
    let cookie = site.sign_up("ana");
    let mut file = db::store::Database::open(&site.path).unwrap();
    file.execute("DELETE FROM sessions WHERE user_id = ?", &[Value::Int(1)]).unwrap();
    let site = site.restart();
    assert_eq!(site.get("/api/notes", &cookie).status, 401);
}

#[test]
fn accounts_notes_and_sessions_survive_a_restart() {
    let site = Site::new();
    let cookie = site.sign_up("ana");
    site.add(&cookie, "still here");
    let site = site.restart();
    assert_eq!(site.texts(&cookie), r#"{"notes":[{"id":1,"text":"still here"}]}"#);
    // The account and its password are there too, and the name is still taken.
    let login = site.ask("POST", "/api/login", &[], r#"{"name": "ana", "password": "correct horse"}"#);
    assert_eq!(login.status, 200);
    assert_eq!(site.ask("POST", "/api/signup", &[], r#"{"name": "ana", "password": "another one"}"#).status, 409);
    // New notes get new ids after the restart.
    assert_eq!(site.add(&login.cookie(), "second"), 2);
}

#[test]
fn nothing_that_changes_anything_works_without_a_session() {
    let site = Site::new();
    let cookie = site.sign_up("ana");
    let id = site.add(&cookie, "mine");
    let before = site.texts(&cookie);
    for (method, path, body) in [
        ("POST", "/api/notes", r#"{"text": "x"}"#),
        ("PUT", &format!("/api/notes/{id}"), r#"{"text": "x"}"#),
        ("DELETE", &format!("/api/notes/{id}"), ""),
        ("GET", "/api/notes", ""),
        ("GET", &format!("/api/notes/{id}"), ""),
        ("POST", "/notes", "text=x"),
        ("POST", &format!("/notes/{id}/delete"), ""),
    ] {
        for none in ["", "sid=nonsense", "other=1"] {
            let reply = site.send(method, path, none, body);
            assert_eq!(reply.status, 401, "{method} {path} {none:?}");
        }
    }
    assert_eq!(site.texts(&cookie), before);
}

#[test]
fn a_change_from_another_site_is_refused() {
    let site = Site::new();
    let cookie = site.sign_up("ana");
    let from = |origin: &str, path: &str, body: &str| site.ask("POST", path, &[("Cookie", &cookie), ("Origin", origin)], body);
    for origin in ["http://evil.example", "https://a.evil.example", "null", "http://a.evil.example", "", "http://"] {
        assert_eq!(from(origin, "/api/notes", r#"{"text": "x"}"#).status, 403, "{origin}");
        assert_eq!(from(origin, "/notes", "text=x").status, 403, "{origin}");
        assert_eq!(from(origin, "/logout", "").status, 403, "{origin}");
        assert_eq!(from(origin, "/api/login", r#"{"name": "ana", "password": "correct horse"}"#).status, 403, "{origin}");
    }
    assert_eq!(site.texts(&cookie), r#"{"notes":[]}"#);
    // The site's own origin, with either scheme, and no Origin at all, are fine.
    assert_eq!(from("http://a", "/api/notes", r#"{"text": "x"}"#).status, 201);
    assert_eq!(from("https://A", "/api/notes", r#"{"text": "y"}"#).status, 201);
    assert_eq!(site.ask("POST", "/api/notes", &[("Cookie", &cookie)], r#"{"text": "z"}"#).status, 201);
}

#[test]
fn bad_notes_are_refused_and_change_nothing() {
    let site = Site::new();
    let cookie = site.sign_up("ana");
    let long = format!(r#"{{"text": "{}"}}"#, "é".repeat(MAX_NOTE + 1));
    let exact = format!(r#"{{"text": "{}"}}"#, "é".repeat(MAX_NOTE));
    for body in ["", "nope", "[]", r#"{"text": 1}"#, r#"{"txt": "a"}"#, r#"{"text": "a", "x": "1"}"#, r#"{"text": ""}"#, r#"{"text": "a\u0000b"}"#, long.as_str()] {
        assert_eq!(site.send("POST", "/api/notes", &cookie, body).status, 400, "{body}");
    }
    assert_eq!(site.texts(&cookie), r#"{"notes":[]}"#);
    assert_eq!(site.send("POST", "/api/notes", &cookie, &exact).status, 201);
    // An edit is held to the same rules.
    assert_eq!(site.send("PUT", "/api/notes/1", &cookie, &long).status, 400);
    assert_eq!(site.send("PUT", "/api/notes/1", &cookie, r#"{"text": ""}"#).status, 400);
}

#[test]
fn an_account_keeps_at_most_max_notes_and_the_app_at_most_max_users() {
    let path = std::env::temp_dir().join(format!("notes-test-{}-caps.db", std::process::id()));
    let _ = std::fs::remove_file(&path);
    let site = Site::open(path, false, 2, 3);
    let (ana, bob) = (site.sign_up("ana"), site.sign_up("bob"));
    let third = site.ask("POST", "/api/signup", &[], r#"{"name": "cyd", "password": "correct horse"}"#);
    assert_eq!((third.status, third.header("Set-Cookie")), (503, None));
    for i in 0..3 {
        site.add(&ana, &format!("n{i}"));
    }
    let more = site.send("POST", "/api/notes", &ana, r#"{"text": "n3"}"#);
    assert_eq!(more.status, 409, "{}", more.body);
    // The cap is for each account; deleting makes room, and nothing was dropped.
    site.add(&bob, "bob's");
    assert_eq!(site.texts(&ana).matches("\"id\"").count(), 3);
    assert_eq!(site.send("DELETE", "/api/notes/1", &ana, "").status, 204);
    site.add(&ana, "n3");
}

#[test]
fn the_page_follows_the_session() {
    let site = Site::new();
    let nobody = site.get("/", "");
    assert_eq!(nobody.status, 200);
    assert!(nobody.body.starts_with("<!DOCTYPE html><html lang=\"en\">"), "{}", nobody.body);
    assert!(nobody.body.contains("action=\"/login\"") && nobody.body.contains("action=\"/signup\""), "{}", nobody.body);
    assert!(nobody.body.contains("type=\"password\"") && !nobody.body.contains("<ul"), "{}", nobody.body);

    let cookie = site.sign_up("ana");
    site.add(&cookie, "buy milk");
    let page = site.get("/", &cookie).body;
    assert!(page.contains("Signed in as ana.") && page.contains("<span>buy milk</span>"), "{page}");
    assert!(page.contains("action=\"/logout\"") && page.contains("action=\"/notes/1/delete\"") && !page.contains("action=\"/login\""), "{page}");
    // Someone else's page has none of it.
    let bob = site.sign_up("bob");
    let page = site.get("/", &bob).body;
    assert!(page.contains("Signed in as bob.") && !page.contains("buy milk"), "{page}");
}

#[test]
fn the_forms_sign_up_add_delete_and_sign_out() {
    let site = Site::new();
    let up = site.ask("POST", "/signup", &[], "name=ana&password=correct+horse%21");
    assert_eq!((up.status, up.header("Location")), (303, Some("/")));
    let cookie = up.cookie();
    assert_eq!(site.ask("POST", "/notes", &[("Cookie", &cookie)], "text=buy+%26+sell%3Cb%3E").status, 303);
    let page = site.get("/", &cookie).body;
    assert!(page.contains("<span>buy &amp; sell&lt;b&gt;</span>"), "{page}");
    // The password with its `!` and space was read as typed.
    assert_eq!(site.ask("POST", "/login", &[], "name=ana&password=correct+horse%21").status, 303);
    assert_eq!(site.ask("POST", "/login", &[], "name=ana&password=correct+horse").status, 401);
    assert_eq!(site.ask("POST", &format!("/notes/1/delete"), &[("Cookie", &cookie)], "").status, 303);
    assert!(!site.get("/", &cookie).body.contains("buy"));
    let out = site.ask("POST", "/logout", &[("Cookie", &cookie)], "");
    assert_eq!((out.status, out.header("Location")), (303, Some("/")));
    assert!(out.set_cookie().contains("Max-Age=0"));
    assert_eq!(site.get("/api/notes", &cookie).status, 401);
    // A refused form shows the page again with the reason, and the status.
    let refused = site.ask("POST", "/signup", &[], "name=ana&password=another+one");
    assert_eq!(refused.status, 409);
    assert!(refused.body.contains("role=\"alert\"") && refused.body.contains("that name is taken"), "{}", refused.body);
    for body in ["", "name=ana", "name=a&name=b&password=long+enough+x", "name=cy&password=%zz", "name=cy&password=long+enough&x=1"] {
        assert_eq!(site.ask("POST", "/signup", &[], body).status, 400, "{body}");
    }
}

#[test]
fn a_note_cannot_add_markup_to_the_page_and_shows_as_typed() {
    let site = Site::new();
    let cookie = site.sign_up("ana");
    let attack = r#"{"text": "<script>alert(1)</script><img src=x onerror=y>&"}"#;
    assert_eq!(site.send("POST", "/api/notes", &cookie, attack).status, 201);
    assert_eq!(site.send("POST", "/api/notes", &cookie, r#"{"text": "one\r\ntwo\rthree\tfour\u0001"}"#).status, 201);
    let page = site.get("/", &cookie).body;
    assert!(!page.contains("<script") && !page.contains("<img"), "{page}");
    assert!(page.contains("&lt;script&gt;alert(1)&lt;/script&gt;&lt;img src=x onerror=y&gt;&amp;"), "{page}");
    assert!(page.contains("<span>one&#13;\ntwo&#13;three\tfour\u{1}</span>"), "{page:?}");
}

#[test]
fn every_answer_says_not_to_cache_and_not_to_run_anything() {
    let site = Site::new();
    let cookie = site.sign_up("ana");
    for reply in [site.get("/", &cookie), site.get("/", ""), site.get("/api/notes", ""), site.get("/api/notes", &cookie)] {
        assert_eq!(reply.header("Cache-Control"), Some("no-store"));
        assert_eq!(reply.header("X-Content-Type-Options"), Some("nosniff"));
        assert!(reply.header("Content-Security-Policy").unwrap_or("").starts_with("default-src 'none'"));
    }
}

#[test]
fn no_request_makes_a_route_panic() {
    // A panic is a 500 here, and ends the whole program under Rattle.
    let site = Site::new();
    let cookie = site.sign_up("ana");
    site.add(&cookie, "mine");
    let long = "z".repeat(70_000);
    let bodies = ["", "{", "}", "null", "[]", "\"x\"", "{\"text\":", "{\"text\": null}", "{\"text\": \"\\ud800\"}", "{\"text\": \"\\u0000\"}", "\u{0}", "%", "%zz", "=", "&&&", "text", "text=%ff", "name=%e9&password=x", "+", &long];
    let ids = ["0", "1", "-1", "99999999999999999999", "%ff", "%", "é", "1%2F2", ".."];
    for cookie in [cookie.as_str(), "", "sid=\u{7f}", "sid=%", ";;;", "sid"] {
        for body in bodies {
            for (method, path) in [
                ("POST", "/signup"), ("POST", "/login"), ("POST", "/logout"), ("POST", "/notes"),
                ("POST", "/api/signup"), ("POST", "/api/login"), ("POST", "/api/logout"), ("POST", "/api/notes"),
            ] {
                let reply = site.ask(method, path, &[("Cookie", cookie)], body);
                assert_ne!(reply.status, 500, "{method} {path} {body:?} {cookie:?}");
            }
            for id in ids {
                for (method, path) in [("GET", "/api/notes/"), ("PUT", "/api/notes/"), ("DELETE", "/api/notes/"), ("POST", "/notes/")] {
                    let tail = if method == "POST" { format!("{path}{id}/delete") } else { format!("{path}{id}") };
                    let reply = site.ask(method, &tail, &[("Cookie", cookie)], body);
                    assert_ne!(reply.status, 500, "{method} {tail} {body:?} {cookie:?}");
                }
            }
        }
        assert_ne!(site.get("/", cookie).status, 500);
        assert_ne!(site.get("/api/notes", cookie).status, 500);
    }
}

#[test]
fn a_database_that_fails_is_a_500_and_changes_nothing() {
    let site = Site::new();
    let cookie = site.sign_up("ana");
    // A folder where the commit writes its new copy makes every commit fail.
    let mut blocker = site.path.clone().into_os_string();
    blocker.push(".partial");
    std::fs::create_dir(&blocker).unwrap();
    let failed = site.send("POST", "/api/notes", &cookie, r#"{"text": "lost"}"#);
    let signup = site.ask("POST", "/api/signup", &[], r#"{"name": "bob", "password": "correct horse"}"#);
    std::fs::remove_dir(&blocker).unwrap();
    assert_eq!((failed.status, signup.status), (500, 500));
    assert_eq!(site.texts(&cookie), r#"{"notes":[]}"#);
    // The failure left no half-made account and no open transaction: the same calls work now.
    assert_eq!(site.sign_up("bob").is_empty(), false);
    assert_eq!(site.add(&cookie, "kept"), 1);
}

/// There is no scanner for panics in the stack yet, so this one reads the app's
/// own sources for what can panic on request data.
#[test]
fn the_apps_code_has_nothing_that_can_panic() {
    for (file, source) in [("lib.rs", include_str!("lib.rs")), ("store.rs", include_str!("store.rs")), ("view.rs", include_str!("view.rs")), ("main.rs", include_str!("main.rs"))] {
        for (n, line) in source.lines().enumerate() {
            let code = line.trim_start();
            if code.starts_with("//") {
                continue;
            }
            for banned in [".unwrap()", ".expect(", "panic!", "unreachable!", "unimplemented!", "todo!", "assert!", "assert_eq!", ".remove(", ".swap_remove("] {
                assert!(!code.contains(banned), "{file}:{}: {banned} can panic: {code}", n + 1);
            }
            // An index or a slice range (`x[i]`, `x[1..]`) panics out of range; `get` does not.
            let bytes = code.as_bytes();
            for (i, b) in bytes.iter().enumerate() {
                let before = if i > 0 { bytes[i - 1] } else { b' ' };
                if *b == b'[' && (before.is_ascii_alphanumeric() || before == b'_' || before == b')' || before == b']') {
                    panic!("{file}:{}: an index can panic: {code}", n + 1);
                }
            }
        }
    }
}
