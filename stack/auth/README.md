# auth

Password hashes, bearer tokens, one-time codes and the client side of OAuth 2.0 with PKCE for the Rattle back end, with no I/O but one: `otp::generate_secret` reads the OS random source. The time, the salts and the keys are arguments, so nothing else here reads a clock or a random source. Tracking: [#278](https://github.com/openrattleorg/rattle/issues/278). It uses [`crypto`](../crypto/README.md) for PBKDF2, HMAC (SHA-1, SHA-256 and SHA-512), the random source and the constant-time compare, [`session`](../session/README.md) for strict base64url, [`json`](../json/README.md) for the claims and [`http`](../http/README.md) for `Request` and `Response`.

| Module | What it does |
|---|---|
| `password` | `hash(password, salt, RECOMMENDED_ITERATIONS)` gives `$pbkdf2-sha256$i=600000$SALT$HASH`; `verify(password, &stored, max_iterations)` and `needs_rehash(&stored, iterations)` |
| `bearer` | `token(&request)` reads one `Authorization: Bearer` field (RFC 6750); `unauthorized(realm, error)` writes the `401` and its `WWW-Authenticate` challenge |
| `token` | JSON Web Tokens with HS256: `issue(&keys, &claims, now, lifetime)` and `verify(&keys, &jwt, now, &policy)`, with key rotation, `exp`, `nbf` and `aud` |
| `otp` | `Totp::default().verify(&secret, code, now, DEFAULT_WINDOW, last_step)` checks a TOTP code (RFC 6238); `hotp`, `hotp_verify` (RFC 4226); `generate_secret(len)`; `uri(issuer, account, &secret, &totp)` writes the `otpauth://totp/` link of a QR code |
| `base32` | `encode(bytes)` and `decode(text)`: RFC 4648 without padding, the secret as an app shows it |
| `oauth` | The client side of OAuth 2.0 authorization code with PKCE (RFC 6749 section 4.1, RFC 7636, RFC 8707, RFC 9207): `authorization_url` builds the URL with percent-encoding, `Verifier` and `State` are made from random bytes (only the S256 challenge, never plain), `check_redirect` compares the state in constant time, `code_request_body` and `refresh_request_body` build the token request, and `parse_token_response` and `parse_error_response` read the answers with `json` |

```rust
// sign up: a 16-byte salt from the OS
let stored = password::hash(form_password, &salt, password::RECOMMENDED_ITERATIONS)?;
// log in
if password::verify(form_password, &stored, 1_000_000)? {
    let keys = Keys::new(&[&key_from_the_os])?;      // 32 bytes or more, newest first
    let jwt = token::issue(&keys, &[("sub", Value::String(user_id))], now, 3600)?;
}
// later requests
match bearer::token(&request).map(|t| token::verify(&keys, t, now, &Policy::new())) {
    Ok(Ok(claims)) => { /* claims.get("sub") */ }
    Ok(Err(_)) => bearer::unauthorized("api", Some(Error::InvalidToken)),
    Err(Refused::Missing) => bearer::unauthorized("api", None),
    Err(Refused::Malformed) => bearer::unauthorized("api", Some(Error::InvalidRequest)),
}
```

## Two-step sign in

An authenticator app and the server work out the same short number from a shared secret and the time. The server keeps the secret and the last step it accepted; the app holds the secret from a QR code that carries the link.

```rust
// turn it on: make a secret, show the link as a QR code, keep the secret once a first code is right
let secret = otp::generate_secret(otp::RECOMMENDED_SECRET)?;          // 20 bytes from the OS
let link = otp::uri("Example", "alice@example.com", &secret, &Totp::default())?;
// or show base32::encode(&secret) to be typed in

// sign in, after the password: the code, the time and the step stored for this person
match Totp::default().verify(&secret, form_code, now, otp::DEFAULT_WINDOW, stored_last_step)? {
    Some(step) => { /* store step as the new last_step, then sign in */ }
    None => { /* wrong, or used already: count the try, say "code not right" */ }
}
```

- **A code is used once.** `verify` returns the step that matched. Store it, and pass it back as `last_step`: a code of that step, or of an earlier one, is then refused, so a code that was seen on the wire or over a shoulder cannot be used again (RFC 6238, section 5.2). The store and its update have to be one step that two requests cannot both win (a database `UPDATE ... WHERE last_step < ?`), or the same code works twice.
- **The window.** A step is 30 seconds. `DEFAULT_WINDOW` (1) takes the step before and the one after as well, which forgives a clock up to 30 seconds off. A larger window gives an attacker more codes to hit with each guess: stay at 1 unless you have a reason.
- **Limit the tries.** A code of six digits has a million values. This crate does not count wrong codes: the caller must, per person, and lock or slow down after a few (RFC 4226, section 7.3).
- **A wrong code is `None`.** A code that is too short or too long, or has a letter, a space or any other character, is `None` like any wrong one; so is a code with a leading zero left out. `Err(Refused)` is for a call that cannot be right: a secret under 16 bytes, digits outside 6 to 8, a window over 10.
- **Hashes.** SHA-1 is what every app does, and some apps ignore `algorithm=` in the link and use SHA-1 whatever it says, so `Totp::default()` is SHA-1. Use SHA-256 or SHA-512 only for an app that you know reads it. HMAC-SHA-1 is not weakened by the collisions found in SHA-1, but SHA-1 is in `crypto` for this and nothing else.
- **Keep the secret secret.** The link holds it in base32; do not log it, and store the secret as you store a key (encrypted, or at least apart from the password hashes). `base32::decode` is strict, so remove spaces or dashes from a typed secret first.
- **Recovery codes** (for a lost phone) are not here: make them from `crypto::random` and store them as password hashes.

## OAuth 2.0 with PKCE (client side)

The `oauth` module is the client side of the authorization code flow with PKCE (RFC 6749 section 4.1, RFC 7636, RFC 8707, RFC 9207). It is pure: no network and no I/O. The caller makes the HTTP requests, gives the random bytes, and stores the verifier and the state between the two requests.

```rust
// 1. start the flow: a separate buffer of random bytes from the OS for
// each secret (why: the bullet below), the URL to send the person to
let verifier_random = crypto::random::array::<32>()?;   // 32 bytes or more
let state_random = crypto::random::array::<32>()?;
let verifier = oauth::Verifier::new(&verifier_random)?;
let state = oauth::State::new(&state_random)?;
let url = oauth::authorization_url("https://server.example.com/authorize", &oauth::AuthorizationRequest {
    client_id: "my-client",
    redirect_uri: "https://client.example.com/cb",
    scope: Some("read"),
    state: &state,
    verifier: &verifier,
    resource: None,                                   // RFC 8707 audience
})?;
// send the person to `url`

// 2. the person comes back: check the redirect
match oauth::check_redirect(&query_from_the_redirect, &state, Some("https://server.example.com/"))? {
    oauth::RedirectResult::Code(code) => {
        // 3. exchange the code at the token endpoint
        let body = oauth::code_request_body(&code, "my-client", "https://client.example.com/cb", &verifier, None)?;
        // POST `body` to the token endpoint, then:
        let token = oauth::parse_token_response(&response_body)?;
        // use token.access_token; keep token.refresh_token for later
    }
    oauth::RedirectResult::Error { error, .. } => { /* tell the person */ }
}

// later: refresh the token
let body = oauth::refresh_request_body(token.refresh_token.as_deref().unwrap(), "my-client", None)?;
// POST `body`, then parse_token_response again
```

- **Only S256.** The challenge is base64url of SHA-256 of the verifier (RFC 7636 section 4.2). The plain method is never offered.
- **One buffer per secret.** The verifier and the state are both the base64url of the random bytes you give them, so one buffer passed to both makes the state equal to the verifier — and the state is written into the URL the browser sees, which discloses the verifier. Fill a separate buffer for each, as the example above does.
- **The state is compared in constant time**, on every response including an error, so an injected error cannot skip the check. A repeated parameter, a wrong state is refused.
- **An expected issuer is required.** With `Some(issuer)`, a redirect whose `iss` is missing or differs is refused (RFC 9207 section 2.4). Pass `None` only for a server whose metadata does not say `authorization_response_iss_parameter_supported`.
- **Secrets are never printed.** `Verifier`, `State` and the tokens of a `Token` have no readable `Debug`.
- **Every value is percent-encoded.** A scope, a redirect URI or a resource cannot inject another parameter into the URL or the body.
- **The responses are read strictly.** A missing or wrongly typed member is refused, not defaulted.

## What it is not

- **Not Argon2.** Passwords use PBKDF2-HMAC-SHA-256, which needs only the hash this stack already has. Argon2id is memory-hard and better against GPUs; it needs BLAKE2b and is open work. The stored text names its algorithm, so a second one can be added beside it.
- **HS256 only.** Tokens are signed with a shared key. RS256, ES256 and EdDSA wait for the signatures of `rfcs/0000-https.md`. A token with any other `alg`, with `none`, or with a `crit` header is refused.
- **Client side only.** The `oauth` module builds requests and reads responses; it does not serve the authorization or token endpoints, and it does no network I/O.
- **Tested, not proved.** The tests are in `src/tests.rs` and `src/oauth/tests.rs` (`stack/test.sh auth`), with the vectors of RFC 7515 (appendix A.1), all of RFC 4226 appendix D and RFC 6238 appendix B (the three hashes, each with its own seed), RFC 7636 appendix B, RFC 4648 section 10, and hashes from Python's `hashlib`. `stack/controls.py auth` plants a bug in each guard of `password`, `bearer`, `token`, `otp` and `base32` and requires that its test fails; the `oauth` module has no planted-bug control yet. No theorem covers any of it, and nothing checks by machine that the time it takes does not depend on secrets.
