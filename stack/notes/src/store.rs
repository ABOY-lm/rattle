//! Everything the app keeps, in one `db` file: accounts, live sessions and
//! notes. This is the only module that writes SQL, and every value goes in
//! as a `?` parameter.
//!
//! Each note belongs to one account. Every read and write of a note names its
//! owner in the `WHERE`, so a note that is not yours is the same as a note
//! that is not there.
//!
//! No method here panics: a database that fails gives `Failure`, and the
//! caller answers 500.

use db::store::Database;
use db::value::Value;
use std::path::Path;
use std::sync::{Mutex, MutexGuard};

/// The database said no, or the file could not be written. The reason is
/// not passed on: a client has no use for it.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Failure;

/// One note, as its owner sees it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Note {
    pub id: i64,
    pub text: String,
}

/// What `add_user` did.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Added {
    /// The new account's id.
    Id(i64),
    /// An account has this name already.
    Taken,
    /// There are `MAX_USERS` accounts.
    Full,
}

const SCHEMA: [&str; 3] = [
    "CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, hash TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS sessions (sid TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires INTEGER NOT NULL)",
    "CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, body TEXT NOT NULL)",
];

/// The open database. One lock covers it, so two requests never run SQL at
/// once.
pub struct Store {
    db: Mutex<Database>,
    max_users: usize,
    max_notes: usize,
}

impl Store {
    /// Opens the file (or starts a new one) and makes the tables.
    pub fn open(path: &Path, max_users: usize, max_notes: usize) -> Result<Store, String> {
        let mut db = Database::open(path)?;
        for sql in SCHEMA {
            db.execute(sql, &[])?;
        }
        Ok(Store { db: Mutex::new(db), max_users, max_notes })
    }

    fn lock(&self) -> MutexGuard<'_, Database> {
        // A thread that panicked while it held the lock leaves a database
        // whose statements are all or nothing, so it is safe to go on.
        self.db.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    /// The account called `name`: its id and password hash.
    pub fn user_by_name(&self, name: &str) -> Result<Option<(i64, String)>, Failure> {
        let out = run(&mut self.lock(), "SELECT id, hash FROM users WHERE name = ?", &[text(name)])?;
        Ok(match out.first().map(Vec::as_slice) {
            Some([Value::Int(id), Value::Text(hash)]) => Some((*id, hash.clone())),
            _ => None,
        })
    }

    /// The name of account `id`.
    pub fn user_name(&self, id: i64) -> Result<Option<String>, Failure> {
        let out = run(&mut self.lock(), "SELECT name FROM users WHERE id = ?", &[Value::Int(id)])?;
        Ok(match out.first().map(Vec::as_slice) {
            Some([Value::Text(name)]) => Some(name.clone()),
            _ => None,
        })
    }

    /// Makes an account, unless the name is taken or there are too many.
    pub fn add_user(&self, name: &str, hash: &str) -> Result<Added, Failure> {
        let mut db = self.lock();
        in_transaction(&mut db, |db| {
            if !run(db, "SELECT id FROM users WHERE name = ?", &[text(name)])?.is_empty() {
                return Ok(Added::Taken);
            }
            if count(db, "SELECT count(*) FROM users", &[])? >= self.max_users as i64 {
                return Ok(Added::Full);
            }
            let id = next_id(db, "SELECT id FROM users ORDER BY id DESC LIMIT 1")?;
            run(db, "INSERT INTO users VALUES (?, ?, ?)", &[Value::Int(id), text(name), text(hash)])?;
            Ok(Added::Id(id))
        })
    }

    /// Records a session that ends at `expires` (seconds).
    pub fn add_session(&self, sid: &str, user: i64, expires: u64) -> Result<(), Failure> {
        let expires = i64::try_from(expires).map_err(|_| Failure)?;
        run(&mut self.lock(), "INSERT INTO sessions VALUES (?, ?, ?)", &[text(sid), Value::Int(user), Value::Int(expires)])?;
        Ok(())
    }

    /// The account that session `sid` belongs to, if it has not ended.
    pub fn session_user(&self, sid: &str, now: u64) -> Result<Option<i64>, Failure> {
        let now = i64::try_from(now).map_err(|_| Failure)?;
        let out = run(&mut self.lock(), "SELECT user_id FROM sessions WHERE sid = ? AND expires > ?", &[text(sid), Value::Int(now)])?;
        Ok(match out.first().map(Vec::as_slice) {
            Some([Value::Int(id)]) => Some(*id),
            _ => None,
        })
    }

    /// Forgets session `sid`, so that its cookie is worth nothing even
    /// before it expires.
    pub fn end_session(&self, sid: &str) -> Result<(), Failure> {
        run(&mut self.lock(), "DELETE FROM sessions WHERE sid = ?", &[text(sid)])?;
        Ok(())
    }

    /// Forgets the sessions that ended before `now`.
    pub fn purge_sessions(&self, now: u64) -> Result<(), Failure> {
        let now = i64::try_from(now).map_err(|_| Failure)?;
        run(&mut self.lock(), "DELETE FROM sessions WHERE expires <= ?", &[Value::Int(now)])?;
        Ok(())
    }

    /// The notes of `owner`, oldest first.
    pub fn notes(&self, owner: i64) -> Result<Vec<Note>, Failure> {
        let out = run(&mut self.lock(), "SELECT id, body FROM notes WHERE owner_id = ? ORDER BY id", &[Value::Int(owner)])?;
        Ok(out.iter().filter_map(|row| note_of(row)).collect())
    }

    /// Note `id`, if `owner` has it.
    pub fn note(&self, owner: i64, id: i64) -> Result<Option<Note>, Failure> {
        let out = run(&mut self.lock(), "SELECT id, body FROM notes WHERE id = ? AND owner_id = ?", &[Value::Int(id), Value::Int(owner)])?;
        Ok(out.first().and_then(|row| note_of(row)))
    }

    /// Adds a note for `owner`. `None` when `owner` has `max_notes` already.
    pub fn add_note(&self, owner: i64, body: &str) -> Result<Option<Note>, Failure> {
        let mut db = self.lock();
        in_transaction(&mut db, |db| {
            if count(db, "SELECT count(*) FROM notes WHERE owner_id = ?", &[Value::Int(owner)])? >= self.max_notes as i64 {
                return Ok(None);
            }
            let id = next_id(db, "SELECT id FROM notes ORDER BY id DESC LIMIT 1")?;
            run(db, "INSERT INTO notes VALUES (?, ?, ?)", &[Value::Int(id), Value::Int(owner), text(body)])?;
            Ok(Some(Note { id, text: body.to_string() }))
        })
    }

    /// Changes the text of note `id` of `owner`. False when `owner` has no such note.
    pub fn edit_note(&self, owner: i64, id: i64, body: &str) -> Result<bool, Failure> {
        let mut db = self.lock();
        let sql = "UPDATE notes SET body = ? WHERE id = ? AND owner_id = ?";
        Ok(changed(&mut db, sql, &[text(body), Value::Int(id), Value::Int(owner)])? > 0)
    }

    /// Deletes note `id` of `owner`. False when `owner` has no such note.
    pub fn delete_note(&self, owner: i64, id: i64) -> Result<bool, Failure> {
        let mut db = self.lock();
        Ok(changed(&mut db, "DELETE FROM notes WHERE id = ? AND owner_id = ?", &[Value::Int(id), Value::Int(owner)])? > 0)
    }
}

fn text(s: &str) -> Value {
    Value::Text(s.to_string())
}

fn note_of(row: &[Value]) -> Option<Note> {
    match row {
        [Value::Int(id), Value::Text(body)] => Some(Note { id: *id, text: body.clone() }),
        _ => None,
    }
}

fn run(db: &mut Database, sql: &str, params: &[Value]) -> Result<Vec<Vec<Value>>, Failure> {
    db.execute(sql, params).map(|out| out.rows).map_err(|_| Failure)
}

fn changed(db: &mut Database, sql: &str, params: &[Value]) -> Result<usize, Failure> {
    db.execute(sql, params).map(|out| out.changed).map_err(|_| Failure)
}

fn count(db: &mut Database, sql: &str, params: &[Value]) -> Result<i64, Failure> {
    match run(db, sql, params)?.first().map(Vec::as_slice) {
        Some([Value::Int(n)]) => Ok(*n),
        _ => Err(Failure),
    }
}

/// One more than the id that `sql` finds (the largest), or 1 for an empty table.
fn next_id(db: &mut Database, sql: &str) -> Result<i64, Failure> {
    match run(db, sql, &[])?.first().map(Vec::as_slice) {
        None => Ok(1),
        Some([Value::Int(last)]) => last.checked_add(1).ok_or(Failure),
        Some(_) => Err(Failure),
    }
}

/// Runs `body` between BEGIN and COMMIT, and rolls back when it fails.
fn in_transaction<T>(db: &mut Database, body: impl FnOnce(&mut Database) -> Result<T, Failure>) -> Result<T, Failure> {
    run(db, "BEGIN", &[])?;
    let result = body(db).and_then(|value| run(db, "COMMIT", &[]).map(|_| value));
    if result.is_err() && db.in_transaction() {
        // A failed COMMIT keeps the transaction open, so end it.
        let _ = run(db, "ROLLBACK", &[]);
    }
    result
}
