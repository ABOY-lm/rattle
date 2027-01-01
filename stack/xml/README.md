# xml

A pull reader and writer for [XML 1.0](https://www.w3.org/TR/REC-xml/) in UTF-8. Both use Rattle's Rust dialect and only the standard library. The reader needs no document tree: it keeps a 4 KiB input buffer, the current event, and names of the open elements.

`Reader::new(source)` takes any blocking `std::io::Read`. Call `read_event()` until it returns `Ok(None)`; a start event can arrive before later input has been read or validated. A failed reader returns the same error on later calls. The error offset is how many input bytes were consumed when the reader found the problem. An empty element is one start event with `empty: true`, not a start and an end. CDATA becomes text; comments and processing instructions have their own events. The optional initial UTF-8 byte order mark and XML declaration are not events.

The reader checks element names and nesting, duplicate attribute names, and the XML character range. It normalizes CRLF and CR to LF on input and turns literal attribute tabs and line breaks into spaces. Character references are decoded after those steps, so a reference to a tab or line break keeps its value. Only the five predefined entities and numeric references are recognized. All DTD declarations are refused; this crate does not resolve an entity, fetch a schema, open an external document, or interpret a namespace prefix. Non-UTF-8 encodings are not supported.

`Writer` writes to a bounded string. It escapes character data and attributes in their respective contexts, preserves attribute order, and refuses an event before modifying the output if it cannot be written. `finish()` returns the string only once the single root element is closed:

```rust
use xml::{Attribute, Writer};

let mut writer = Writer::new();
writer.start("report", &[Attribute { name: "name".to_string(), value: "A & B".to_string() }])?;
writer.text("<draft>")?;
writer.end("report")?;
let document = writer.finish()?;
// <report name="A &amp; B">&lt;draft&gt;</report>
```

The limits cover 16 MiB per document, 1 MiB per tag or text span, 128 nested elements, 64 attributes per start tag, and 256 UTF-8 bytes per name. The writer also counts the escaped bytes and treats adjacent text writes as one span, so its output stays within the reader's limits. An empty element counts toward depth.

`stack/test.sh xml` runs the crate's tests: deterministic round trips, UTF-8 and delimiter boundaries across short reads, a refused or truncated document, normalization, entity restrictions, writer error recovery, and each size limit. This crate has tests, not proofs.
