//! Runs the notes example: `notes [ADDRESS]`, by default 0.0.0.0:8080 (the
//! port can also come from `PORT`, as container platforms set it).
//!
//! `NOTES_DB` is the database file (default `notes.db` in the current
//! folder). `NOTES_KEY` is the key that signs cookies, 32 bytes or more; without
//! it a new key is made at each start, and everyone signs in again after a
//! restart. `NOTES_SECURE=1` says that a proxy ends TLS in front of the app.
//! `NOTES_CLIENT_HEADER` names the header in which that proxy puts the client's
//! address (for example `X-Real-IP`), for the limit on sign in attempts; leave it
//! out unless the proxy always replaces that header.

use notes::store::Store;
use notes::Config;
use session::signed::Keys;
use std::net::TcpListener;
use std::path::PathBuf;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let address = std::env::args().nth(1).unwrap_or_else(|| {
        format!("0.0.0.0:{}", std::env::var("PORT").unwrap_or_else(|_| "8080".into()))
    });
    let path = PathBuf::from(std::env::var("NOTES_DB").unwrap_or_else(|_| "notes.db".into()));
    let key = match std::env::var("NOTES_KEY") {
        Ok(key) => key.into_bytes(),
        Err(_) => {
            eprintln!("notes: no NOTES_KEY, so sessions end when the program does");
            crypto::random::array::<32>().map_err(|e| e.to_string())?.to_vec()
        }
    };
    let keys = Keys::new(&[&key]).map_err(|e| format!("NOTES_KEY: {e:?}"))?;
    let store = Store::open(&path, notes::MAX_USERS, notes::MAX_NOTES)?;
    let server = server::Server::new(TcpListener::bind(&address)?)?;
    let secure = server.is_secure() || std::env::var("NOTES_SECURE").is_ok_and(|v| v == "1");
    let mut config = Config::new(keys, secure);
    config.client_header = std::env::var("NOTES_CLIENT_HEADER").ok().filter(|name| !name.is_empty());
    let router = notes::app(config, store)?;
    eprintln!("notes: listening on http://{address}, database {}", path.display());
    server.serve(router)?;
    Ok(())
}
