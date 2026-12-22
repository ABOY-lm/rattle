# azure-blob

A client for Azure Blob Storage on [`crypto`](../crypto/README.md) and [`client`](../client/README.md). Tracking: [#70](https://github.com/openrattleorg/rattle/issues/70).

```rust
use azure_blob::{Config, Key, Store};
let store = Store::new(Config {
    endpoint: "http://127.0.0.1:10000/devstoreaccount1".to_string(), // the account's BlobEndpoint
    account: "devstoreaccount1".to_string(),
    key: Key::from_base64(&std::env::var("AZURE_STORAGE_KEY")?).ok_or("not a key")?,
    container: "photos".to_string(),
})?;
let now = i64::try_from(std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)?.as_secs())?;
store.put("cats/a.jpg", &bytes, "image/jpeg", now)?;
let back = store.get("cats/a.jpg", now)?;
let link = store.link("cats/a.jpg", now, 600)?; // readable for ten minutes, without the key
```

| What | How |
|---|---|
| `get`, `put`, `head`, `delete` | One block blob of at most 10 MiB, signed with the account's Shared Key |
| `link` | A service shared access signature that reads one blob, for 1 second to 7 days |
| Errors | The status and Azure's code, such as `BlobNotFound`. The key is never printed |
| Names | A container name that Azure wouldn't take, and a blob name with a control character or an empty, `.` or `..` segment, are refused before anything is sent |

**`client` has no TLS yet.** Requests go over plain HTTP, so they reach the Azurite emulator, or an account that doesn't require secure transfer, over a private network only. An account requires it unless someone turned that off. A link for an `https://` endpoint needs no request, and allows HTTPS only.

No listing, no large uploads in blocks, no leases, snapshots or Microsoft Entra ID.

## Run the tests

```sh
stack/test.sh azure-blob
```

The strings to sign are compared with the examples of Microsoft's [Authorize with Shared Key](https://learn.microsoft.com/en-us/rest/api/storageservices/authorize-with-shared-key) page. That page gives no key, so the signatures in the tests were computed by a second implementation of its rules and of the [service SAS](https://learn.microsoft.com/en-us/rest/api/storageservices/create-service-sas) page's. In the tests the operations run against a fake server. A run by hand against the Azurite 3.38.0 emulator, with names in several scripts, empty blobs and links, ran without a failure; **nothing here has talked to Azure itself.**
