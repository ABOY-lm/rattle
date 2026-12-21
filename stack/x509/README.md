# rattle-x509

X.509 certificates ([RFC 5280](https://www.rfc-editor.org/rfc/rfc5280)) as pure code: a strict DER reader and a certificate parser. Bytes in, values out. No input or output, no clock, no signature check. This is the first step of the certificate checking that a TLS client needs (`rfcs/0000-https.md` covers the server). A parser comes first because every later check reads what the parser gives it, and because it reads bytes that a stranger chose before anything has been checked.

## Read this first

This is plain Rust, **tested and not proved**, and it has had **no outside review**. It checks **nothing about trust**: a certificate that parses is only well formed. Whether it is signed by a key you trust, valid today, for this host, allowed to sign, and not excluded by a name constraint are questions for the verifier, which is a later step. Do not use `Certificate::parse` as a reason to accept anything.

The rules that the tests hold it to:

- No panic and no read past the end for any input. No allocation that grows with a length field: values are views into the input, and the lists are capped.
- One way to write each value: DER and nothing else. A second encoding of the same value is a way to make two programs read one signed certificate differently, so it is refused.
- Every refusal is an `Error` with a fixed text.
- What this crate does not understand and a verifier must not overlook is refused (a critical extension) or kept apart (a name type, a key type). It is never skipped silently.

## What is here

| Module | What it does |
|---|---|
| `der` | `Reader` (a cursor with checked reads of one element) and the checks for INTEGER, BOOLEAN, NULL, OBJECT IDENTIFIER and BIT STRING |
| `time` | UTCTime and GeneralizedTime as RFC 5280 4.1.2.5 has them, to seconds since 1970 |
| `oid` | The identifiers in use, as bytes |
| `name` | `Name` (kept as its bytes, equal if the bytes are equal), `GeneralName`, and the host name syntax |
| `algorithm` | `SignatureAlgorithmId` and `SubjectPublicKeyInfo` (RSA, P-256, P-384, P-521, Ed25519), checked for shape only |
| `extensions` | basicConstraints, keyUsage, extKeyUsage, subjectAltName, nameConstraints and the two key identifiers |
| `certificate` | `Certificate::parse` |

```rust
let cert = x509::Certificate::parse(der)?;
cert.tbs;                  // the bytes that the signature covers
cert.signature_algorithm;  // what the verifier has to check it with
cert.public_key.key;       // PublicKey::{Rsa, Ec, Ed25519, Unknown}
cert.extensions.subject_alt_name;
```

## What is refused

DER (`der`):

| Input | Error |
|---|---|
| A tag with a number of 31 or more | `HighTagNumber` |
| The length `0x80` (indefinite) | `IndefiniteLength` |
| A length that is not the shortest, or with more than 4 length bytes | `BadLength` |
| A length that runs past the input, or a cut header | `Truncated` |
| Bytes left after a structure that must end | `TrailingData` |
| An INTEGER that is empty or has a needless `0x00` or `0xFF` first byte | `BadInteger` |
| A BOOLEAN that is not `0x00` or `0xFF` | `BadBoolean` |
| An OBJECT IDENTIFIER that is empty, over 32 bytes, with a padded arc or an unfinished last arc | `BadOid` |
| A BIT STRING with 8 or more unused bits, unused bits in an empty one, or unused bits that are set | `BadBitString` |

Certificate (`certificate`, `extensions`, `name`, `algorithm`, `time`):

| Input | Error |
|---|---|
| More than 65,536 bytes | `TooLarge` |
| A version other than v1 (absent) and v3, a written-out v1, extensions in v1 | `BadVersion`, `BadExtension` |
| A negative or padded serial, or over 20 bytes (zero is read: a real root has it) | `BadSerial` |
| The two copies of the signature algorithm differing by one byte | `AlgorithmMismatch` |
| An empty issuer; an empty subject without a critical subject alternative name | `BadName` |
| `notAfter` before `notBefore` | `BadValidity` |
| A time that is not `YYMMDDHHMMSSZ` (or `YYYYMMDDHHMMSSZ`, read for any year from 1950: a Mozilla root needs it), does not exist, or has second 60 | `BadTime` |
| An issuerUniqueID or subjectUniqueID | `UniqueIdentifier` |
| A string that does not fit its type, or an empty one, in a name | `BadString` |
| ECDSA or Ed25519 parameters present, RSA PKCS#1 parameters other than NULL | `BadAlgorithm` |
| A point that is not `04 X Y` of the curve's length, an even RSA modulus, one under 512 or over 16384 bits, an exponent that is even, under 3 or over 2^33 - 1 | `BadPublicKey` |
| An extension twice | `DuplicateExtension` |
| A critical extension that is not one of the six it reads | `UnknownCriticalExtension` |
| A written-out default (`cA FALSE`, `critical FALSE`) | `BadBoolean` |
| A path length without `cA`, a `keyUsage` with trailing zero bits or none set, an empty list, a name constraint with a minimum or a maximum, a critical key identifier | `BadExtension` |
| A host name with a bad label, over 253 bytes, a wildcard that is not the whole first label with two labels after it, an address of the wrong length, a mask that is not ones then zeros, a control character in an e-mail name or a URI | `BadGeneralName` |
| More than 32 extensions, or 1024 names in one list | `TooLarge` |

**Decisions that are not in the RFC**, each tested:

- *Critical means understood.* The precertificate poison of RFC 6962 and the policy extensions are critical in the wild, and none is processed here, so a certificate with one is refused. A non-critical extension that is not read is skipped without a look at its value.
- *A name type that is not read is not dropped.* `otherName`, `x400Address`, `ediPartyName` and `registeredID` have their own `GeneralName` variants, so a verifier that applies name constraints can see that a constraint or a name of a type it does not check is there, and fail closed.
- *Policy is not here.* An RSA key under 2048 bits, an exponent under 65,537, SHA-1 (an `Unknown` algorithm) and a leaf with serial 0 all parse. The verifier refuses them.
- *No point check.* An EC key is only checked for its form. That the point is on the curve is checked by the crypto code when the key is used.

## Tests

- **Recorded chains.** `testdata/chains.txt` has 8 chains as real servers sent them (GitHub, Google, Amazon, Wikipedia, GoDaddy, Microsoft, and the PostgreSQL endpoints of Neon and Supabase), 26 certificates with RSA-2048 and 4096 keys, P-256 and P-384 keys, and ECDSA and RSA signatures, together with what `openssl x509 -text` says about each. Every field that the parser gives is compared with it, and the issuer of each certificate must equal the subject of the next, byte for byte. `capture.py` makes the file (see its doc). It is a recording, not something that a later run reproduces.
- **Built certificates.** `testing.rs` builds a valid certificate from parts; each test breaks one part.
- **Cut and mutated.** A real certificate cut at every length is refused. A seeded generator cuts, flips, inserts, deletes, duplicates and overwrites bytes (40,000 in the normal run; `X509_MUTATIONS=N X509_SEED=S` for more), and nothing may panic or return a view outside the input.
- **System roots.** `x509-tests --ignored the_system_roots_all_parse` reads every certificate of a PEM bundle (`X509_ROOTS`, default `/etc/ssl/certs/ca-certificates.crt`). It is ignored in the normal run because it needs a bundle.
- **Controls.** `controls.py` plants 81 bugs, one at a time, and requires that exactly the named test fails.

Still to come: the signature check, path building and name matching, and with them the Wycheproof and x509-limbo suites, which need a verifier to run against.

## Run

```
stack/test.sh x509
python3 -B stack/controls.py x509
```
