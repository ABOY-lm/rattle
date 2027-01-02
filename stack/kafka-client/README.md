# Kafka client

A blocking Kafka client for producing, fetching and looking up offsets. It keeps
connections to partition leaders and sends one request at a time on each
connection. Requests run on the calling thread. Name resolution may use the
shared socket helper's temporary resolver thread.

```rust
use std::collections::BTreeMap;
use kafka_client::{Acks, BrokerAddress, Client, FetchOptions, Options, TopicPartition};

let seed = BrokerAddress::new("broker.example", 9092);
let mut client = Client::connect(&[seed], &Options::default())?;
let partition = TopicPartition::new("events", 0);

// `batch_bytes` contains the output of kafka::records::encode_batch.
let produced = client.produce(&BTreeMap::from([(partition.clone(), batch_bytes)]), Acks::All, 1000);
let fetched = client.fetch(&BTreeMap::from([(partition, 0)]), &FetchOptions::default());
```

The client tries bootstrap brokers in the supplied order. It learns broker
addresses from Metadata and opens a leader connection when needed. Set
`Options::tls` to trusted certificate roots to use TLS for every connection.
The client verifies each advertised host on its own connection.

Use `Connection::connect` to talk to a single broker. It sends ApiVersions
first and requires support for the five wire versions in
[`kafka`](../kafka/README.md). Call `Connection::request` with a typed Kafka
request. The result contains one response, or `None` for a Produce request
with zero acknowledgments. A wrong correlation number, broken response or
I/O failure ends the connection. A timeout while reading a response also
ends it. `Error::NotSent` means this request was refused before writing.
`Error::Unknown` means the request may already have taken effect.

Produce returns a result for every supplied partition. With `Acks::None`,
`Unacknowledged` means the request was written without asking for a reply.
`Acks::Leader` and `Acks::All` wait for the broker's answer: `Appended` with
the offset, or `Error::Rejected` if the broker refused the batches. The client
requests fresh Metadata for explicit routing rejections naming an unknown
partition, a missing leader, the wrong leader or another leader epoch. It
retries only those rejected partitions. When no refresh is left, the next
operation asks for Metadata first. An error with an assigned offset leaves the
append outcome unknown. A routing error in that case expires the topic's
metadata for the next operation. So does a connection that fails, since the
leader may have moved to another broker. A connection that its broker closed
while it was idle is replaced before the next request. If an append may have
happened, the caller decides whether to retry. Without an idempotent producer,
repeating that append can write the record twice.

Fetch returns records at or after each requested offset. `next_offset`
advances through all complete batches, including control batches and empty
compacted batches. A response with no complete batches keeps the requested
offset. An offset outside the log comes back as a partition error. Use
`list_offsets` with `Offset::Earliest`, `Offset::Latest` or
`Offset::Timestamp` to look up positions.

The defaults are 30 seconds to connect and negotiate versions, and 30 seconds
for each request and response. The frame ceiling is 32 MiB in either direction
excluding the four-byte prefix. A response can contain at most 1,000,000
entries across its arrays, tags, batches, records and record headers. Metadata
routing allows three refreshes per operation with 100 ms before each refresh.
The default Fetch asks each broker for up to 4 MiB, with 1 MiB per partition,
and waits at most 500 ms for one byte. The frame ceiling still applies to the
broker's actual response.

## Not here yet

Sign-in, consumer groups, compression, idempotent producers, transactions and
incremental fetch sessions.
