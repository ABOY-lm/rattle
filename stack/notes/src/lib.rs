//! `notes`: an example app with accounts, built from the stack. `ui` renders
//! the page on the server, `json` reads and writes the API, `http` routes,
//! `server` owns the socket (only in `main.rs`), `db` keeps everything in one
//! file, `auth` hashes the passwords and `session` signs the cookie.
//!
//! Owns: sign up, sign in and sign out, the notes of each account, and the
//! routes for the page and for the JSON API. The properties it keeps, tested
//! in `tests.rs`:
//!
//! - a password is stored only as `auth`'s hash, and a name is taken once;
//! - a name has 3 to 32 characters of `a-z`, `0-9`, `_` and `-`, and a
//!   password at least 8 characters (`auth` itself sets no minimum), so
//!   anything else is refused with 400, a taken name with 409;
//! - a wrong password and an unknown name get the same answer, 401, and cost
//!   the same work;
//! - the cookie is signed by `session`, `HttpOnly` and `SameSite=Lax`, and
//!   `Secure` when the app is told it runs over TLS; it names a session that
//!   the database holds, so sign out ends the session for good, a forged or
//!   expired cookie counts as no cookie, and a new sign in makes a new
//!   session;
//! - every read and write of a note names its owner, so another account's
//!   note answers 404, the same as a note that is not there;
//! - without a session every route that changes anything, and every read of
//!   notes, answers 401;
//! - a request that changes something and carries an `Origin` other than its
//!   own `Host` is refused with 403;
//! - a note shows on the page exactly as typed, escaped, and has 1 to
//!   `MAX_NOTE` characters and no U+0000; an account keeps at most
//!   `MAX_NOTES` notes, and the app at most `MAX_USERS` accounts;
//! - the notes are in the database file when a request ends, so they are
//!   there after a restart;
//! - no request can panic the program: Rattle's programs abort on a panic,
//!   which would end the server for everyone. Request data is never
//!   unwrapped or indexed, and a database that fails gives 500.

use crypto::random;
use http::request::Request;
use http::response::Response;
use http::router::{percent_decode, Router};
use json::Value;
use server::{Call, Handler};
use session::cookie::{Cookies, SetCookie};
use session::signed::{self, Keys, Policy};
use session::base64url;
use std::sync::Arc;
use std::time::{SystemTime, UNIX_EPOCH};

pub mod store;
mod view;

use store::{Added, Failure, Note, Store};

pub const MAX_NOTE: usize = 500;
/// The most notes one account keeps.
pub const MAX_NOTES: usize = 100;
/// The most accounts. Every commit writes the whole file, so the file must stay small.
pub const MAX_USERS: usize = 1000;
pub const MIN_NAME: usize = 3;
pub const MAX_NAME: usize = 32;
/// `auth` takes any password up to its own limit; the app asks for more than that.
pub const MIN_PASSWORD: usize = 8;
/// A session lasts a week from the sign in.
pub const SESSION_SECONDS: u64 = 7 * 24 * 60 * 60;
/// The most iterations of an account's stored hash that `sign_in` will run.
const MAX_ITERATIONS: u32 = 1_000_000;

/// What the app is told when it starts.
pub struct Config {
    /// The signing keys of the cookie, newest first, 32 bytes or more each.
    pub keys: Keys,
    /// Whether the browser reaches the app over TLS (the server says so, or a
    /// proxy that ends TLS). Then the cookie is `Secure` and named `__Host-sid`.
    pub secure: bool,
    /// The cost of a new password hash. Leave it at `auth`'s recommendation;
    /// tests lower it to the least `auth` takes.
    pub iterations: u32,
    /// Seconds since 1970. A field so that a test can move time.
    pub clock: fn() -> u64,
}

impl Config {
    pub fn new(keys: Keys, secure: bool) -> Config {
        Config { keys, secure, iterations: auth::password::RECOMMENDED_ITERATIONS, clock: system_time }
    }
}

/// The system clock; 0 if it is set before 1970.
pub fn system_time() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

/// What the routes share.
struct Ctx {
    config: Config,
    store: Store,
    /// The cookie's name: `__Host-sid` where it can be `Secure`, `sid` where not.
    cookie: &'static str,
    /// A hash that no password matches, checked when the name is unknown so
    /// that an unknown name takes as long as a wrong password.
    decoy: String,
}

/// Why a request was turned down: a status and a short reason for the person.
struct Refusal(u16, String);

impl Refusal {
    fn new(status: u16, why: &str) -> Refusal {
        Refusal(status, why.to_string())
    }

    fn response(&self) -> Response {
        Response::text(self.0, &self.1)
    }
}

impl From<Failure> for Refusal {
    fn from(_: Failure) -> Refusal {
        Refusal::new(500, "the database failed")
    }
}

/// The signed-in account.
struct Who {
    id: i64,
    name: String,
    sid: String,
}

/// The app's routes, over the database in `store`.
pub fn app(config: Config, store: Store) -> Result<Router<Handler>, String> {
    let salt = random::array::<16>().map_err(|e| e.to_string())?;
    // Hashing a random text no one is told makes a hash that no sign-in can match.
    let secret = random::array::<16>().map_err(|e| e.to_string())?;
    let decoy = auth::password::hash(&secret, &salt, config.iterations).map_err(|e| format!("{e:?}"))?;
    let cookie = if config.secure { "__Host-sid" } else { "sid" };
    let ctx = Arc::new(Ctx { config, store, cookie, decoy });
    Ok(Router::new()
        .route("GET", "/", on(&ctx, page))
        .route("POST", "/signup", on(&ctx, form_sign_up))
        .route("POST", "/login", on(&ctx, form_sign_in))
        .route("POST", "/logout", on(&ctx, form_sign_out))
        .route("POST", "/notes", on(&ctx, form_add))
        .route("POST", "/notes/:id/delete", on(&ctx, form_delete))
        .route("POST", "/api/signup", on(&ctx, api_sign_up))
        .route("POST", "/api/login", on(&ctx, api_sign_in))
        .route("POST", "/api/logout", on(&ctx, api_sign_out))
        .route("GET", "/api/notes", on(&ctx, api_list))
        .route("POST", "/api/notes", on(&ctx, api_add))
        .route("GET", "/api/notes/:id", on(&ctx, api_get))
        .route("PUT", "/api/notes/:id", on(&ctx, api_edit))
        .route("DELETE", "/api/notes/:id", on(&ctx, api_delete))
        .route("GET", "/health", Box::new(|_: &Call| Response::text(200, "ok")) as Handler))
}

/// A route: refuses a cross-site change, runs `handler`, and adds the headers
/// that every answer of the app carries.
fn on(ctx: &Arc<Ctx>, handler: fn(&Ctx, &Call) -> Response) -> Handler {
    let ctx = ctx.clone();
    Box::new(move |call: &Call| {
        let reads = matches!(call.request.method.as_str(), "GET" | "HEAD");
        let response = if !reads && !same_origin(call.request) {
            Refusal::new(403, "a request from another site is refused").response()
        } else {
            handler(&ctx, call)
        };
        harden(response)
    })
}

/// Whether a request that changes something comes from this site. A browser
/// sends `Origin` on every such request; a program that sends none (curl) is not
/// a browser that someone else's page is steering. `SameSite=Lax` already keeps
/// the cookie off a cross-site POST, and this is the second layer.
fn same_origin(request: &Request) -> bool {
    let Some(origin) = request.header("Origin") else { return true };
    let Some(host) = request.header("Host") else { return false };
    let authority = origin.strip_prefix("https://").or_else(|| origin.strip_prefix("http://"));
    authority.is_some_and(|authority| authority.eq_ignore_ascii_case(host))
}

/// No caching of what depends on a session, no guessing of the type, no
/// script or outside content on the page, and no framing.
fn harden(response: Response) -> Response {
    let headers = [
        ("Cache-Control", "no-store"),
        ("X-Content-Type-Options", "nosniff"),
        ("Content-Security-Policy", "default-src 'none'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"),
    ];
    headers.into_iter().fold(response, |response, (name, value)| set(response, name, value))
}

/// Adds a header; a header that can't be added turns the answer into a 500 rather than a panic.
fn set(response: Response, name: &str, value: &str) -> Response {
    response.header(name, value).unwrap_or_else(|_| Response::text(500, "internal error"))
}

fn body(status: u16, kind: &str, text: String) -> Response {
    let mut response = Response::new(status);
    response.body = text.into_bytes();
    set(response, "Content-Type", kind)
}

fn json_response(status: u16, entries: Vec<(&str, Value)>) -> Response {
    let entries = entries.into_iter().map(|(key, value)| (key.to_string(), value)).collect();
    body(status, "application/json", json::encode(&Value::Object(entries)))
}

fn redirect(to: &str) -> Response {
    set(Response::new(303), "Location", to)
}

fn note_json(note: &Note) -> Value {
    Value::Object(vec![("id".into(), Value::Number(note.id as f64)), ("text".into(), Value::String(note.text.clone()))])
}

// ---- input ----------------------------------------------------------------------------------------

/// The strings of a JSON object that has exactly the fields `keys`, in the order of `keys`.
fn json_fields(request_body: &[u8], keys: &[&str]) -> Result<Vec<String>, Refusal> {
    let wrong = || Refusal::new(400, &format!("send a JSON object with the text fields {}", keys.join(", ")));
    let text = std::str::from_utf8(request_body).map_err(|_| Refusal::new(400, "the body is not UTF-8"))?;
    let Value::Object(entries) = json::decode(text).map_err(|_| Refusal::new(400, "the body is not JSON"))? else {
        return Err(wrong());
    };
    let mut pairs = Vec::new();
    for (key, value) in entries {
        let Value::String(value) = value else { return Err(wrong()) };
        pairs.push((key, value));
    }
    pick(&pairs, keys).ok_or_else(wrong)
}

/// The fields of an `application/x-www-form-urlencoded` body that has exactly the names `keys`.
fn form_fields(request_body: &[u8], keys: &[&str]) -> Result<Vec<String>, Refusal> {
    let wrong = || Refusal::new(400, "the form is not the one this page sends");
    let text = std::str::from_utf8(request_body).map_err(|_| Refusal::new(400, "the body is not UTF-8"))?;
    let mut pairs = Vec::new();
    for part in text.split('&').filter(|part| !part.is_empty()) {
        let (name, value) = part.split_once('=').unwrap_or((part, ""));
        let decode = |s: &str| percent_decode(&s.replace('+', " "));
        pairs.push((decode(name).ok_or_else(wrong)?, decode(value).ok_or_else(wrong)?));
    }
    pick(&pairs, keys).ok_or_else(wrong)
}

/// The values of `keys` in `pairs`, each name once, and no other name.
fn pick(pairs: &[(String, String)], keys: &[&str]) -> Option<Vec<String>> {
    if pairs.len() != keys.len() {
        return None;
    }
    keys.iter()
        .map(|key| {
            let mut found = pairs.iter().filter(|(name, _)| name == key);
            match (found.next(), found.next()) {
                (Some((_, value)), None) => Some(value.clone()),
                _ => None,
            }
        })
        .collect()
}

/// The two values of a two-field body.
fn two(fields: Vec<String>) -> Result<(String, String), Refusal> {
    let mut fields = fields.into_iter();
    match (fields.next(), fields.next()) {
        (Some(first), Some(second)) => Ok((first, second)),
        _ => Err(Refusal::new(400, "the body has the wrong fields")),
    }
}

/// The one value of a one-field body.
fn one(fields: Vec<String>) -> Result<String, Refusal> {
    fields.into_iter().next().ok_or_else(|| Refusal::new(400, "the body has the wrong fields"))
}

fn check_name(name: &str) -> Result<(), Refusal> {
    let chars = name.chars().count();
    if !(MIN_NAME..=MAX_NAME).contains(&chars) || !name.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_' || b == b'-') {
        return Err(Refusal::new(400, "a name has 3 to 32 characters: a to z, 0 to 9, _ and -"));
    }
    Ok(())
}

fn check_password(password: &str) -> Result<(), Refusal> {
    if password.chars().count() < MIN_PASSWORD {
        return Err(Refusal::new(400, "a password has at least 8 characters"));
    }
    if password.len() > auth::password::MAX_PASSWORD {
        return Err(Refusal::new(400, "the password is too long"));
    }
    Ok(())
}

fn check_note(text: &str) -> Result<(), Refusal> {
    // No page can show U+0000: a parser drops it (see `ui::render`).
    if text.contains('\0') {
        return Err(Refusal::new(400, "the note has a NUL character"));
    }
    match text.chars().count() {
        0 => Err(Refusal::new(400, "the note is empty")),
        n if n > MAX_NOTE => Err(Refusal::new(400, "the note is longer than 500 characters")),
        _ => Ok(()),
    }
}

/// The id in `/notes/:id`, only in the spelling that `to_string` writes, so
/// that a note has one address. Anything else is not a note: 404.
fn note_id(call: &Call) -> Result<i64, Refusal> {
    let not_found = || Refusal::new(404, "no such note");
    let text = call.param("id").ok_or_else(not_found)?;
    let id: i64 = text.parse().map_err(|_| not_found())?;
    if id.to_string() == text { Ok(id) } else { Err(not_found()) }
}

// ---- accounts and sessions ------------------------------------------------------------------------

impl Ctx {
    fn now(&self) -> u64 {
        (self.config.clock)()
    }

    fn policy(&self) -> Policy {
        Policy::new(SESSION_SECONDS)
    }

    /// The account that the request's cookie names, if the cookie is ours, is
    /// not expired and its session is still in the database.
    fn who(&self, request: &Request) -> Result<Option<Who>, Failure> {
        let now = self.now();
        let cookies = Cookies::from_request(request);
        let Ok(verified) = signed::read(&self.config.keys, self.cookie, &cookies, now, &self.policy()) else { return Ok(None) };
        let Ok(sid) = String::from_utf8(verified.payload) else { return Ok(None) };
        let Some(id) = self.store.session_user(&sid, now)? else { return Ok(None) };
        let Some(name) = self.store.user_name(id)? else { return Ok(None) };
        Ok(Some(Who { id, name, sid }))
    }

    /// The signed-in account, or the refusal for a request that needs one.
    fn need(&self, request: &Request) -> Result<Who, Refusal> {
        self.who(request)?.ok_or_else(|| Refusal::new(401, "sign in first"))
    }

    /// A new session for `user`, and the cookie that carries it. Always a new
    /// random id, so a cookie from before the sign in is never reused.
    fn start(&self, user: i64) -> Result<SetCookie, Refusal> {
        let internal = |_| Refusal::new(500, "internal error");
        let now = self.now();
        self.store.purge_sessions(now)?;
        let sid = base64url::encode(&random::array::<16>().map_err(internal)?);
        self.store.add_session(&sid, user, now.saturating_add(SESSION_SECONDS))?;
        let cookie = signed::issue(&self.config.keys, self.cookie, sid.as_bytes(), now, &self.policy()).map_err(|_| Refusal::new(500, "internal error"))?;
        Ok(cookie.secure(self.config.secure))
    }

    fn sign_up(&self, name: &str, password: &str) -> Result<SetCookie, Refusal> {
        check_name(name)?;
        check_password(password)?;
        let salt = random::array::<16>().map_err(|_| Refusal::new(500, "internal error"))?;
        let hash = auth::password::hash(password.as_bytes(), &salt, self.config.iterations).map_err(|_| Refusal::new(500, "internal error"))?;
        match self.store.add_user(name, &hash)? {
            Added::Id(id) => self.start(id),
            Added::Taken => Err(Refusal::new(409, "that name is taken")),
            Added::Full => Err(Refusal::new(503, "this app takes no more accounts")),
        }
    }

    fn sign_in(&self, name: &str, password: &str) -> Result<SetCookie, Refusal> {
        let found = if check_name(name).is_ok() { self.store.user_by_name(name)? } else { None };
        // An unknown name is checked against the decoy: the same work, the same answer.
        let stored = found.as_ref().map_or(self.decoy.as_str(), |(_, hash)| hash.as_str());
        let matches = auth::password::verify(password.as_bytes(), stored, MAX_ITERATIONS).unwrap_or(false);
        match found {
            Some((id, _)) if matches => self.start(id),
            _ => Err(Refusal::new(401, "wrong name or password")),
        }
    }

    /// Ends the request's session, if it has one. The cookie is cleared either way.
    fn sign_out(&self, request: &Request) -> Result<SetCookie, Refusal> {
        if let Some(who) = self.who(request)? {
            self.store.end_session(&who.sid)?;
        }
        Ok(SetCookie::delete(self.cookie).secure(self.config.secure))
    }
}

fn with_cookie(response: Response, cookie: &SetCookie) -> Response {
    cookie.add_to(response).unwrap_or_else(|_| Response::text(500, "internal error"))
}

// ---- the page and its forms -----------------------------------------------------------------------

/// The page for whoever asks, with `message` above it and `status` as the answer.
fn render(ctx: &Ctx, request: &Request, status: u16, message: Option<&str>) -> Response {
    let html = match ctx.who(request) {
        Err(_) => return Refusal::from(Failure).response(),
        Ok(None) => view::page(&view::Viewer::Nobody, message),
        Ok(Some(who)) => match ctx.store.notes(who.id) {
            Err(_) => return Refusal::from(Failure).response(),
            Ok(notes) => view::page(&view::Viewer::Account { name: &who.name, notes: &notes }, message),
        },
    };
    match html {
        Some(html) => body(status, "text/html; charset=utf-8", html),
        None => Response::text(500, "internal error"),
    }
}

fn page(ctx: &Ctx, call: &Call) -> Response {
    render(ctx, call.request, 200, None)
}

/// What a form route does with a refusal: the page again, with the reason.
fn again(ctx: &Ctx, call: &Call, refusal: Refusal) -> Response {
    render(ctx, call.request, refusal.0, Some(&refusal.1))
}

fn form_sign_up(ctx: &Ctx, call: &Call) -> Response {
    match form_fields(call.body, &["name", "password"]).and_then(two).and_then(|(name, password)| ctx.sign_up(&name, &password)) {
        Ok(cookie) => with_cookie(redirect("/"), &cookie),
        Err(refusal) => again(ctx, call, refusal),
    }
}

fn form_sign_in(ctx: &Ctx, call: &Call) -> Response {
    match form_fields(call.body, &["name", "password"]).and_then(two).and_then(|(name, password)| ctx.sign_in(&name, &password)) {
        Ok(cookie) => with_cookie(redirect("/"), &cookie),
        Err(refusal) => again(ctx, call, refusal),
    }
}

fn form_sign_out(ctx: &Ctx, call: &Call) -> Response {
    match ctx.sign_out(call.request) {
        Ok(cookie) => with_cookie(redirect("/"), &cookie),
        Err(refusal) => refusal.response(),
    }
}

fn form_add(ctx: &Ctx, call: &Call) -> Response {
    match add(ctx, call, form_fields(call.body, &["text"])) {
        Ok(_) => redirect("/"),
        Err(refusal) => again(ctx, call, refusal),
    }
}

fn form_delete(ctx: &Ctx, call: &Call) -> Response {
    match delete(ctx, call) {
        Ok(()) => redirect("/"),
        Err(refusal) => again(ctx, call, refusal),
    }
}

// ---- the JSON API ---------------------------------------------------------------------------------

fn api_sign_up(ctx: &Ctx, call: &Call) -> Response {
    let result = json_fields(call.body, &["name", "password"]).and_then(two).and_then(|(name, password)| Ok((ctx.sign_up(&name, &password)?, name)));
    match result {
        Ok((cookie, name)) => with_cookie(json_response(201, vec![("name", Value::String(name))]), &cookie),
        Err(refusal) => refusal.response(),
    }
}

fn api_sign_in(ctx: &Ctx, call: &Call) -> Response {
    let result = json_fields(call.body, &["name", "password"]).and_then(two).and_then(|(name, password)| Ok((ctx.sign_in(&name, &password)?, name)));
    match result {
        Ok((cookie, name)) => with_cookie(json_response(200, vec![("name", Value::String(name))]), &cookie),
        Err(refusal) => refusal.response(),
    }
}

fn api_sign_out(ctx: &Ctx, call: &Call) -> Response {
    match ctx.sign_out(call.request) {
        Ok(cookie) => with_cookie(Response::new(204), &cookie),
        Err(refusal) => refusal.response(),
    }
}

fn api_list(ctx: &Ctx, call: &Call) -> Response {
    let result = ctx.need(call.request).and_then(|who| Ok(ctx.store.notes(who.id)?));
    match result {
        Ok(notes) => json_response(200, vec![("notes", Value::Array(notes.iter().map(note_json).collect()))]),
        Err(refusal) => refusal.response(),
    }
}

fn api_add(ctx: &Ctx, call: &Call) -> Response {
    match add(ctx, call, json_fields(call.body, &["text"])) {
        Ok(note) => json_response(201, vec![("id", Value::Number(note.id as f64)), ("text", Value::String(note.text))]),
        Err(refusal) => refusal.response(),
    }
}

fn api_get(ctx: &Ctx, call: &Call) -> Response {
    let result = ctx.need(call.request).and_then(|who| {
        let id = note_id(call)?;
        ctx.store.note(who.id, id)?.ok_or_else(|| Refusal::new(404, "no such note"))
    });
    match result {
        Ok(note) => body(200, "application/json", json::encode(&note_json(&note))),
        Err(refusal) => refusal.response(),
    }
}

fn api_edit(ctx: &Ctx, call: &Call) -> Response {
    let result = ctx.need(call.request).and_then(|who| {
        let id = note_id(call)?;
        let text = one(json_fields(call.body, &["text"])?)?;
        check_note(&text)?;
        if ctx.store.edit_note(who.id, id, &text)? { Ok(Note { id, text }) } else { Err(Refusal::new(404, "no such note")) }
    });
    match result {
        Ok(note) => body(200, "application/json", json::encode(&note_json(&note))),
        Err(refusal) => refusal.response(),
    }
}

fn api_delete(ctx: &Ctx, call: &Call) -> Response {
    match delete(ctx, call) {
        Ok(()) => Response::new(204),
        Err(refusal) => refusal.response(),
    }
}

/// Adds the note in `fields` for the signed-in account (the session is checked first).
fn add(ctx: &Ctx, call: &Call, fields: Result<Vec<String>, Refusal>) -> Result<Note, Refusal> {
    let who = ctx.need(call.request)?;
    let text = one(fields?)?;
    check_note(&text)?;
    ctx.store.add_note(who.id, &text)?.ok_or_else(|| Refusal::new(409, "you have 100 notes: delete one first"))
}

fn delete(ctx: &Ctx, call: &Call) -> Result<(), Refusal> {
    let who = ctx.need(call.request)?;
    let id = note_id(call)?;
    if ctx.store.delete_note(who.id, id)? { Ok(()) } else { Err(Refusal::new(404, "no such note")) }
}

#[cfg(test)]
mod tests;
