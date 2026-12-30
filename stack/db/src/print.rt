// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! What the program `db` writes: the answer to a statement, one row a line,
//! values split by tabs.

use std::io::{self, Write};

use crate::engine::Output;
use crate::value::Value;

/// Writes what a statement returned. A reader that has gone, such as `head`
/// when it has its lines, has what it wanted: that is no error.
pub fn print(output: &Output, out: &mut impl Write) -> io::Result<()> {
    match lines(output, out) {
        Err(e) if e.kind() == io::ErrorKind::BrokenPipe => Ok(()),
        written => written,
    }
}

fn lines(output: &Output, out: &mut impl Write) -> io::Result<()> {
    if !output.columns.is_empty() {
        writeln!(out, "{}", output.columns.iter().map(|name| shown(name)).collect::<Vec<_>>().join("\t"))?;
    }
    for row in &output.rows {
        let cells: Vec<String> = row
            .iter()
            .map(|v| match v {
                Value::Null => "NULL".to_string(),
                Value::Int(n) => n.to_string(),
                Value::Text(t) => shown(t),
            })
            .collect();
        writeln!(out, "{}", cells.join("\t"))?;
    }
    if output.changed > 0 {
        writeln!(out, "{} rows changed", output.changed)?;
    }
    out.flush()
}

/// Text as it may go to a terminal: a tab or a new line is a space, and every other control character, which
/// could move the cursor or write over what is there, is written out.
pub fn shown(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    for c in text.chars() {
        match c {
            '\t' | '\n' => out.push(' '),
            c if c.is_control() => out.extend(c.escape_default()),
            c => out.push(c),
        }
    }
    out
}
