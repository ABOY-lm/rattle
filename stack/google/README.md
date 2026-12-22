# google

Clients for two Google Cloud APIs, over the HTTPS client of this stack: Cloud Firestore and BigQuery. Both can be tried without a billing account.

```rust
use google::{bigquery, firestore, Google};

let google = Google::new("my-project", &token, client::Options { tls: Some(roots), ..Default::default() })?;

let note = vec![("text".to_string(), firestore::Field::String("hello".to_string()))];
firestore::put(&google, "notes", "n1", &note)?;
let found = firestore::get(&google, "notes", "n1")?; // Some(fields), or None
firestore::delete(&google, "notes", "n1")?;

let who = [("who", bigquery::Parameter::String("ada".to_string()))];
let rows = bigquery::query(&google, "SELECT @who AS name", &who, 100_000_000)?;
```

## The token

Every request carries an OAuth access token that the caller gives. This crate doesn't make one or renew it: it has no RSA signing, so it can't use the key file of a service account.

- On your machine: `gcloud auth print-access-token`.
- On Google Cloud: ask the metadata server of the machine, `GET http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token` with `Metadata-Flavor: Google`.

A token lasts about an hour. It is never printed: `Debug` leaves it out and no error holds it, or the body of an answer.

## What is not here

| API | Not done |
|---|---|
| Firestore | other databases than `(default)`, queries, transactions, listing, updating some fields only, fields of other types than string, integer and boolean (reading one is an error), IDs that need escaping in a path |
| BigQuery | loading and streaming data, jobs other than one statement, nested and repeated values (reading one is an error), parameters of other types than `STRING`, `INT64` and `BOOL` |

At most 10,000 rows are read, and a statement may take 60 requests, each of which waits up to 10 seconds for its job.
