// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! `publish [DIR] --bucket BUCKET [--endpoint HOST] [--region REGION]
//! [--prefix PREFIX] [--cache SECONDS]`: uploads a static site directory to
//! S3-compatible object storage. DIR defaults to `.`. Credentials come from
//! `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`.

use object_store::{Config, Credentials, Date, Store};
use publish::plan::{self, Options};
use std::path::Path;

const USAGE: &str = "usage: publish [DIR] --bucket BUCKET [--endpoint HOST] [--region REGION] [--prefix PREFIX] [--cache SECONDS]";

struct Ask {
    dir: String,
    bucket: String,
    endpoint: String,
    region: String,
    prefix: String,
    cache: u64,
}

fn main() {
    let raw: Vec<String> = std::env::args().skip(1).collect();
    let words: Vec<&str> = raw.iter().map(String::as_str).collect();
    let ask = match parse(&words) {
        Ok(ask) => ask,
        Err(error) => {
            eprintln!("publish: {error}\n{USAGE}");
            std::process::exit(2);
        }
    };
    if let Err(error) = run(ask) {
        eprintln!("publish: {error}");
        std::process::exit(1);
    }
}

/// Parses the command line without panicking.
fn parse(words: &[&str]) -> Result<Ask, String> {
    let mut dir: Option<String> = None;
    let mut bucket: Option<String> = None;
    let mut endpoint: Option<String> = None;
    let mut region: Option<String> = None;
    let mut prefix: Option<String> = None;
    let mut cache: Option<u64> = None;
    let mut i = 0;
    while i < words.len() {
        let word = words[i];
        let (option, value) = match word {
            "--bucket" | "--endpoint" | "--region" | "--prefix" | "--cache" => {
                i += 1;
                let Some(value) = words.get(i) else {
                    return Err(format!("{word} needs a value"));
                };
                (Some(word), Some(*value))
            }
            _ if word.starts_with('-') => return Err(format!("unknown option {word:?}")),
            _ => {
                if dir.is_some() {
                    return Err(format!("unexpected extra folder {word:?}"));
                }
                if word.is_empty() {
                    return Err("the folder is empty".to_string());
                }
                dir = Some(word.to_string());
                (None, None)
            }
        };
        if let Some(option) = option {
            let value = value.unwrap_or("");
            match option {
                "--bucket" => {
                    if bucket.is_some() {
                        return Err("--bucket given twice".to_string());
                    }
                    if value.is_empty() {
                        return Err("--bucket is empty".to_string());
                    }
                    bucket = Some(value.to_string());
                }
                "--endpoint" => {
                    if endpoint.is_some() {
                        return Err("--endpoint given twice".to_string());
                    }
                    if value.is_empty() {
                        return Err("--endpoint is empty".to_string());
                    }
                    endpoint = Some(value.to_string());
                }
                "--region" => {
                    if region.is_some() {
                        return Err("--region given twice".to_string());
                    }
                    if value.is_empty() {
                        return Err("--region is empty".to_string());
                    }
                    region = Some(value.to_string());
                }
                "--prefix" => {
                    if prefix.is_some() {
                        return Err("--prefix given twice".to_string());
                    }
                    prefix = Some(value.to_string());
                }
                "--cache" => {
                    if cache.is_some() {
                        return Err("--cache given twice".to_string());
                    }
                    cache = Some(
                        value
                            .parse::<u64>()
                            .map_err(|_| format!("--cache takes a whole number of seconds, not {value:?}"))?,
                    );
                }
                _ => return Err(format!("unknown option {option:?}")),
            }
        }
        i += 1;
    }
    let Some(bucket) = bucket else {
        return Err("--bucket is required".to_string());
    };
    Ok(Ask {
        dir: dir.unwrap_or_else(|| ".".to_string()),
        bucket,
        endpoint: endpoint.unwrap_or_else(|| "s3.amazonaws.com".to_string()),
        region: region.unwrap_or_else(|| "us-east-1".to_string()),
        prefix: prefix.unwrap_or_default(),
        cache: cache.unwrap_or(plan::DEFAULT_CACHE_SECONDS),
    })
}

/// Reads the credentials, builds the store and publishes the folder.
fn run(ask: Ask) -> Result<(), String> {
    let access_key = std::env::var("AWS_ACCESS_KEY_ID")
        .map_err(|_| "AWS_ACCESS_KEY_ID is not set".to_string())?;
    let secret_key = std::env::var("AWS_SECRET_ACCESS_KEY")
        .map_err(|_| "AWS_SECRET_ACCESS_KEY is not set".to_string())?;
    if access_key.is_empty() {
        return Err("AWS_ACCESS_KEY_ID is empty".to_string());
    }
    if secret_key.is_empty() {
        return Err("AWS_SECRET_ACCESS_KEY is empty".to_string());
    }
    let prefix = plan::normalize_prefix(&ask.prefix).map_err(|error| format!("prefix: {error}"))?;
    let options = Options { prefix, cache_seconds: ask.cache };
    let date = current_date()?;
    let store = Store::new(Config {
        endpoint: ask.endpoint,
        region: ask.region,
        bucket: ask.bucket,
        credentials: Credentials::new(&access_key, &secret_key),
        service: "s3".to_string(),
    });
    let published = publish::publish_dir(Path::new(&ask.dir), &store, &date, &options)
        .map_err(|error| format!("{}: {error}", ask.dir))?;
    for key in &published.uploaded {
        println!("uploaded {key}");
    }
    for key in &published.unchanged {
        println!("unchanged {key}");
    }
    println!(
        "published {} uploaded, {} unchanged",
        published.uploaded.len(),
        published.unchanged.len()
    );
    Ok(())
}

/// The current UTC time as the store's signing date.
fn current_date() -> Result<Date, String> {
    let unix = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_err(|_| "the system clock is before 1970".to_string())?
        .as_secs();
    let seconds = i64::try_from(unix).map_err(|_| "the system clock is out of range".to_string())?;
    let now = datetime::DateTime::from_unix(seconds, 0, datetime::zone::Offset::UTC)
        .ok_or_else(|| "the system clock is out of range".to_string())?;
    let day = now.date();
    let (hour, minute, second) = now.time();
    Ok(Date {
        year: day.year(),
        month: day.month(),
        day: day.day(),
        hour,
        minute,
        second,
    })
}
