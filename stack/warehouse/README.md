# warehouse

A data warehouse from a server: load rows in batches, and page through a query's answer. The first warehouse is BigQuery, over its REST API, with the access tokens of [`google-storage`](../google-storage/README.md). Tracking: [#1430](https://github.com/openrattleorg/rattle/issues/1430).

**No real warehouse was used.** It has only run against a server in its tests, whose answers were written by hand after the service's documentation. They are not recordings of the real service.

| Module | What | Notes |
|---|---|---|
| `client` | `Warehouse` | One project: `new`, `at` for an emulator or a private endpoint, `in_location`, `in_batches_of` |
| `query` | `Query`, `Answer` | `Warehouse::query` waits for the end of a statement, `Answer::next_page` reads its rows |
| `load` | `Row`, `Loaded`, `Refused`, `Stopped` | `Warehouse::load` sends rows and names the bad ones |
| `value` | `Value`, `Type`, `Column` | What a cell and a parameter hold |

```rust
let scope = "https://www.googleapis.com/auth/bigquery";
let key = std::fs::read_to_string(path)?;
let tokens = Arc::new(Tokens::of_key_file_for(&key, scope, Some(roots.clone()))?);
let warehouse = Warehouse::new("my-project", tokens, Options { tls: Some(roots), ..Options::default() })?;

let row = Row { id: Some("order-17".into()), columns: vec![("id".into(), Value::Int(17)), ("city".into(), Value::Text(city))] };
for refused in warehouse.load("shop", "orders", &[row])?.refused {
    log(refused.row, refused.problems);
}

let query = Query::new("SELECT id FROM shop.orders WHERE city = @city").with("city", Value::Text(city)).at_most_bytes(1_000_000_000);
let mut answer = warehouse.query(&query)?;
while let Some(rows) = answer.next_page()? {
    // each row has a `Value` for each of `answer.columns()`
}
```

On Google Cloud, `Tokens::of_this_machine()` takes the token of the account that the server runs as. That account needs the right to this scope.

## Queries

| Rule | How |
|---|---|
| A value never becomes a part of the SQL | `Query::new` takes text of the program itself (`&'static str`), so SQL that is put together while the program runs does not compile. Values go beside it, each with a name and a type |
| A cut answer is an error | The pages have to have as many rows together as the answer says: otherwise `Incomplete`. A page that names itself as the next one is `Unreadable` |
| A cell has the type of its column | A cell that does not fit is `Unreadable`, never a guess |
| Cost has a limit if you set one | `at_most_bytes` lets the service refuse a statement that would read more |
| Memory has a limit | One page is in memory at a time, at most `Options::max_body` bytes. Ask for fewer rows with `page`, or raise the limit |

A parameter is a single value or a list. It is not null: write `IS NULL` in the SQL. The name of a table cannot be a parameter in this language.

`NUMERIC` and `BIGNUMERIC` stay text, since no number type here holds all of their digits. A timestamp is in microseconds since 1970, in UTC.

`StillRunning` means that the time of `wait` was over. The statement runs on in the warehouse, and is billed.

## Loads

Rows go in requests of at most 500 rows and 5 000 000 bytes: this crate's own choice, to change with `in_batches_of`. The service is asked to take the good rows of a request and to name the bad ones.

| What happened | What you get |
|---|---|
| The service did not take a row | It is in `refused`, with its place in what you gave, the column and the service's reason in one word |
| A row cannot be sent: a name that no column has, a column twice, more than a request holds | It is in `refused` as well, with one of `badColumnName`, `repeatedColumn`, `mixedList`, `outOfRange`, `tooDeep`, `tooLarge`, `badId` |
| A request failed | `Stopped`: the rows before `next` are settled, `in_doubt` rows from there may be in the table or not, and the rest was not sent |

The service's sentence about a bad row is left out, since it may hold the value.

Nothing is sent again but a request whose token was refused, which the service did not act on. To go on after `Stopped`, load the rows from `next` on. A row with an `id` that arrives twice within about a minute is mostly kept once. The service does not promise it, so rows that must not be there twice need a check of your own.

## What it does not do

- **Other warehouses**: Redshift and Snowflake are open in the issue.
- **Files as a source** (load jobs), and the newer streaming interface with exactly one copy of each row.
- **Records as parameters**, and tables made or changed other than by a statement.
- **Stopping a statement** that still runs.

## Tests

`stack/test.sh warehouse`. A scripted server on this machine records what it was sent. Tests cover an answer of several pages, a load with one bad row, batches cut to the byte, pages that do not add up, cells of a wrong type, hostile names, loads that stop, refused tokens, and a secret sent back in an error. Bugs are planted by `stack/controls.py warehouse`.
