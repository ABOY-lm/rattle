//! `auth`: password hashes, bearer tokens, one-time codes and the client
//! side of OAuth 2.0 with PKCE for the Rattle back end. See issue #278.
//!
//! Owns: storing and checking a password, reading the `Authorization:
//! Bearer` field, the `401` answer with its `WWW-Authenticate` challenge,
//! signed tokens (JSON Web Tokens, HS256 only), the one-time codes of a
//! second factor (HOTP and TOTP), and the client side of OAuth 2.0
//! authorization code with PKCE (RFC 6749, RFC 7636, RFC 8707, RFC 9207).
//! Never absorbs: the clock, the storage of keys, hashes and secrets, and who
//! a user is. The time (`now`, in seconds since 1970), the salt and the keys
//! come in as arguments, so everything here is pure and can be proved. Salts
//! and keys must come from a random source (`crypto::random`, the OS). The one
//! exception is `otp::generate_secret`, which reads it itself and is the only
//! function here that does I/O.
//!
//! The properties it keeps, tested in `tests.rs` and `oauth/tests.rs`:
//!
//! - `password`: a stored hash is the text
//!   `$pbkdf2-sha256$i=ITERATIONS$SALT$HASH`, with salt and hash in
//!   unpadded base64url, and HASH is 32 bytes of PBKDF2-HMAC-SHA-256
//!   (RFC 8018). `hash` refuses fewer than `MIN_ITERATIONS`, a salt shorter
//!   than 16 bytes and a password longer than 4096 bytes. `verify` compares
//!   with `crypto::ct::eq`, refuses a stored text that is not exactly what
//!   `hash` writes (it is not a password that did not match: it is a broken
//!   store), and refuses more than the caller's `max_iterations`, so a
//!   stored text cannot make one check cost what it likes. `needs_rehash`
//!   says when a hash was made with fewer iterations than the caller now
//!   wants.
//! - `bearer`: the `Authorization` field read as RFC 6750 section 2.1 says:
//!   the scheme `Bearer` in any case, one or more spaces, then a `b64token`.
//!   No field is `Missing`; two fields, another scheme or a token with any
//!   other character is `Malformed`, never a token. `unauthorized` writes
//!   the `401` with `WWW-Authenticate: Bearer realm="..."` and the error
//!   code of section 3.1, and refuses a realm that could end the quoted
//!   string.
//! - `token`: `issue` signs a set of claims as a JWT (RFC 7519) with HS256
//!   (RFC 7515, HMAC-SHA-256) under the first key, and adds `iat` and
//!   `exp`; it refuses claims that would make a token longer than
//!   `MAX_TOKEN`, so every token it gives is one `verify` reads. `verify` takes any of the keys (rotation), checks the
//!   signature before it reads any claim, takes only `"alg":"HS256"`
//!   (never `none`, never another algorithm, never a `crit` header), reads
//!   the parts with the strict base64url of `session`, and then checks
//!   `exp` and `nbf` against `now` with the policy's leeway and `aud` when
//!   the caller names one. `Expired` is told only for a token whose
//!   signature is good; anything else wrong is `Invalid`.
//! - `otp`: HOTP (RFC 4226) with 6 to 8 digits and TOTP (RFC 6238) with SHA-1,
//!   SHA-256 or SHA-512 and a step of 30 seconds unless told otherwise. `verify`
//!   takes the code of the current step and of up to a given number of steps
//!   either side, compares each with `crypto::ct::eq` (all of them, whether or
//!   not one matched), tells the step that matched, and refuses any step at or
//!   before the `last_step` the caller stored, so a used code is not used
//!   again. A secret is at least 16 bytes. A wrong code, of any length or
//!   characters, is `None`, never a panic. `uri` writes the `otpauth://totp/`
//!   link of a QR code, with the issuer and the account percent-encoded.
//! - `base32`: RFC 4648 section 6 without padding, for the secret as an app
//!   shows it. `decode` reads capitals and small letters and refuses everything
//!   `encode` could not write (padding, white space, bits left over).
//! - `oauth`: the client side of authorization code with PKCE (RFC 6749
//!   section 4.1, RFC 7636, RFC 8707, RFC 9207). `authorization_url` percent-encodes
//!   every value; the verifier is the base64url of random bytes and only
//!   the S256 challenge is offered; `check_redirect` compares the state in
//!   constant time and refuses a repeated parameter or a wrong `iss`;
//!   `parse_token_response` and `parse_error_response` refuse a missing or
//!   wrongly typed member. The verifier, the state and the tokens have no
//!   readable `Debug`.

pub mod base32;
pub mod bearer;
pub mod oauth;
pub mod otp;
pub mod password;
pub mod token;

#[cfg(test)]
mod tests;
