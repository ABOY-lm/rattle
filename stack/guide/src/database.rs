//! The store on PostgreSQL. Every value goes beside the SQL as a `$1`
//! parameter, never into it.

use crate::store::{Store, StoreError};
use crate::MAX_NOTES;
use postgres::{Config, Connection, Options};

const SCHEMA: [&str; 2] = [
    "CREATE TABLE IF NOT EXISTS users (name text PRIMARY KEY, hash text NOT NULL)",
    "CREATE TABLE IF NOT EXISTS notes (id bigserial PRIMARY KEY, text text NOT NULL)",
];

/// One connection, opened again when it is no longer usable (the server
/// restarted, a statement timed out).
pub struct Database {
    config: Config,
    connection: Option<Connection>,
}

fn failed(error: postgres::Error) -> StoreError {
    StoreError(error.to_string())
}

impl Database {
    /// Connects, and creates the tables if they are not there. Fails when
    /// the database cannot be reached, so a wrong password stops the
    /// program at the start and not at the first request.
    pub fn connect(config: Config) -> Result<Database, StoreError> {
        let mut database = Database { config, connection: None };
        database.connection()?;
        Ok(database)
    }

    fn connection(&mut self) -> Result<&mut Connection, StoreError> {
        if !self.connection.as_ref().is_some_and(Connection::is_usable) {
            let mut connection = Connection::connect(&self.config, &Options::default()).map_err(failed)?;
            for sql in SCHEMA {
                connection.execute(sql, &[]).map_err(failed)?;
            }
            self.connection = Some(connection);
        }
        Ok(self.connection.as_mut().expect("opened above"))
    }
}

impl Store for Database {
    fn notes(&mut self) -> Result<Vec<String>, StoreError> {
        let keep = MAX_NOTES as i32;
        let rows = self
            .connection()?
            .query("SELECT text FROM notes ORDER BY id DESC LIMIT $1::int", &[&keep])
            .map_err(failed)?;
        let mut notes = Vec::new();
        for row in &rows {
            notes.push(row.get_text(0).map_err(failed)?.unwrap_or_default().to_string());
        }
        notes.reverse();
        Ok(notes)
    }

    fn add_note(&mut self, text: &str) -> Result<(), StoreError> {
        let keep = MAX_NOTES as i32;
        let mut transaction = self.connection()?.transaction().map_err(failed)?;
        transaction.execute("INSERT INTO notes (text) VALUES ($1)", &[&text]).map_err(failed)?;
        let sql = "DELETE FROM notes WHERE id NOT IN (SELECT id FROM notes ORDER BY id DESC LIMIT $1::int)";
        transaction.execute(sql, &[&keep]).map_err(failed)?;
        transaction.commit().map_err(failed)
    }

    fn add_user(&mut self, name: &str, hash: &str) -> Result<bool, StoreError> {
        let sql = "INSERT INTO users (name, hash) VALUES ($1, $2) ON CONFLICT DO NOTHING";
        Ok(self.connection()?.execute(sql, &[&name, &hash]).map_err(failed)? == 1)
    }

    fn hash_of(&mut self, name: &str) -> Result<Option<String>, StoreError> {
        let rows = self.connection()?.query("SELECT hash FROM users WHERE name = $1", &[&name]).map_err(failed)?;
        match rows.get(0) {
            Some(row) => Ok(row.get_text(0).map_err(failed)?.map(str::to_string)),
            None => Ok(None),
        }
    }
}
