# compress

DEFLATE (RFC 1951) and gzip (RFC 1952) in plain Rust, for the gzip layer of [`middleware`](../middleware/README.md). Tracking: [#276](https://github.com/openrattleorg/rattle/issues/276).

| Module | Function | Notes |
|---|---|---|
| `crc32` | `crc32(bytes)`, `update(crc, bytes)` | The CRC of gzip and PNG |
| `deflate` | `deflate(bytes) -> Vec<u8>` | Raw DEFLATE: one block with the fixed codes, or stored blocks when shorter |
| `inflate` | `inflate(bytes, max) -> Result<Vec<u8>, Error>` | Stored, fixed and dynamic blocks; refuses more than `max` bytes of output |
| `gzip` | `gzip(bytes)`, `gunzip(bytes, max)` | Writes one member, no name and no time; reads a series of members (RFC 1952 §2.2) |

## Example

```rust
let input: &[u8] = b"hello hello hello";
let packed = compress::gzip(input);
let restored = compress::gunzip(&packed, input.len()).unwrap();
assert_eq!(restored.as_slice(), input);
```

The `max` bound stops decompression at that many output bytes, protecting memory from a small stream expanding without bound.

## What it does not do

- **Dynamic codes when writing.** The encoder writes only the fixed Huffman codes, so its output is some 10–20% larger than zlib's on text. Every decoder reads it.
- **Streaming.** Both directions take and give whole buffers. The middleware compresses whole bodies only.
- **zlib's wrapper** (RFC 1950, `Content-Encoding: deflate`): not written, since browsers disagree on what `deflate` means; gzip is what they all accept.

## Limits

The encoder tries at most 64 earlier places for each repeat, so its time is linear in the input. The decoder stops at `max` bytes of output, so a small stream cannot fill the memory (a 1 KB stream can expand to more than 1 MB). With several gzip members, `max` covers all of their outputs together.

## Tests

`stack/test.sh compress`. They check the CRC check values, that every input of many shapes (empty, noise, runs, text, a repeat at the edge of the window) comes back through `inflate` and `gunzip`, streams written by zlib (fixed, dynamic and stored) against fixed bytes, the output limit over several members together, and that truncated, trailing, reserved and wrong-checksum streams are refused.
