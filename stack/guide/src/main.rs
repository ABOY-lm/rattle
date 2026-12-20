//! Runs the guide app: `guide [ADDRESS]`, by default 0.0.0.0:8080 (the port
//! can also come from `PORT`, as container platforms set it).
//!
//! The data is in PostgreSQL when `PGHOST` is set, with `PGPORT` (5432),
//! `PGUSER`, `PGPASSWORD` and `PGDATABASE` as `psql` reads them, and in
//! memory otherwise. `GUIDE_PLAIN_HTTP=1` turns off the `Secure` flag of
//! the session cookie, for a try on `http://127.0.0.1`.

use guide::database::Database;
use guide::store::{Memory, Store};
use guide::Settings;
use session::signed::Keys;
use std::net::TcpListener;
use std::time::{SystemTime, UNIX_EPOCH};

fn store() -> Result<Box<dyn Store>, String> {
    let Ok(host) = std::env::var("PGHOST") else {
        eprintln!("guide: no PGHOST, so the data stays in memory");
        return Ok(Box::new(Memory::default()));
    };
    let port = std::env::var("PGPORT").ok().map_or(Ok(5432), |port| port.parse()).map_err(|_| "PGPORT is not a port")?;
    let user = std::env::var("PGUSER").map_err(|_| "PGHOST is set, so PGUSER has to be")?;
    let mut config = postgres::Config::new(&host, port, &user);
    if let Ok(password) = std::env::var("PGPASSWORD") {
        config = config.password(&password);
    }
    if let Ok(database) = std::env::var("PGDATABASE") {
        config = config.database(&database);
    }
    Ok(Box::new(Database::connect(config).map_err(|why| why.0)?))
}

fn run() -> Result<(), String> {
    let address = std::env::args().nth(1).unwrap_or_else(|| format!("0.0.0.0:{}", std::env::var("PORT").unwrap_or_else(|_| "8080".into())));
    let mut key = [0u8; 32];
    crypto::random::fill(&mut key).map_err(|why| why.to_string())?;
    let settings = Settings {
        keys: Keys::new(&[&key]).map_err(|why| format!("{why:?}"))?,
        secure: std::env::var("GUIDE_PLAIN_HTTP").as_deref() != Ok("1"),
        iterations: auth::password::RECOMMENDED_ITERATIONS,
        now: Box::new(|| SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |since| since.as_secs())),
        random: Box::new(|buf| crypto::random::fill(buf).is_ok()),
    };
    let router = guide::app(store()?, settings)?;
    let listener = TcpListener::bind(&address).map_err(|why| format!("cannot listen on {address}: {why}"))?;
    eprintln!("guide: listening on http://{}", listener.local_addr().map_err(|why| why.to_string())?);
    server::serve(listener, router).map_err(|why| why.to_string())
}

fn main() {
    if let Err(why) = run() {
        eprintln!("guide: {why}");
        std::process::exit(1);
    }
}
