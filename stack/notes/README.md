# notes

The example app of the stack, with accounts: people sign up and sign in, and each one sees and edits only their own notes, which are still there after a restart. [`ui`](../ui/README.md) renders the page on the server, [`json`](../json/README.md) reads and writes the API, [`http`](../http/README.md) routes, [`server`](../server/README.md) owns the socket, [`db`](../db/README.md) keeps everything in one file, [`auth`](../auth/README.md) hashes the passwords and [`session`](../session/README.md) signs the cookie. Copy it to start your own.

From the repository root, build and start the app. Use an absolute output
path because `stack/test.sh` changes into `stack/` before building.

```sh
STACK_OUT="$PWD/out" stack/test.sh notes
NOTES_DB="$PWD/notes.db" ./out/notes 127.0.0.1:8080
```

The program listens on the address you supply. If you omit the address,
it listens on all interfaces, using `PORT` or port 8080 by default.

| Setting | What it does |
|---|---|
| `NOTES_DB` | The database file. Default `notes.db` in the current folder. One program at a time may use it |
| `NOTES_KEY` | The key that signs the cookie, 32 bytes or more. Without it the program makes a new key at each start, so everyone signs in again after a restart. Keep one key secret, like a password |
| `NOTES_SECURE=1` | Say that a proxy ends TLS in front of the app: the cookie is then `Secure` and named `__Host-sid` |

Open <http://127.0.0.1:8080/> in a browser, or use these commands in another terminal. `-c` and `-b` keep the cookie in a file:

```sh
curl -c jar -X POST -d '{"name": "ana", "password": "correct horse"}' 127.0.0.1:8080/api/signup
curl -b jar -X POST -d '{"text": "hello"}' 127.0.0.1:8080/api/notes   # {"id":1,"text":"hello"}
curl -b jar 127.0.0.1:8080/api/notes                                  # {"notes":[{"id":1,"text":"hello"}]}
curl -b jar -X POST 127.0.0.1:8080/api/logout
curl 127.0.0.1:8080/api/notes                                         # sign in first (401)
```

## Routes

| Route | What it does |
|---|---|
| `GET /` | The page: forms to sign in and sign up, or, when signed in, your notes with forms to add, delete and sign out. Every word a person typed is escaped, so a note can't add markup or script |
| `POST /signup`, `/login`, `/logout` | The page's forms. Each answers `303` back to `/`, or the page again with the reason |
| `POST /notes`, `POST /notes/:id/delete` | The page's forms to add and delete a note |
| `POST /api/signup` | `{"name": "...", "password": "..."}`: makes an account and signs in. 201 and the cookie; 400 for a bad name or password, 409 for a taken name, 503 when there are `MAX_USERS` accounts |
| `POST /api/login` | The same body: 200 and the cookie, or 401 `wrong name or password`, the same answer for an unknown name |
| `POST /api/logout` | 204, ends the session and clears the cookie. Works with no session too |
| `GET /api/notes` | `{"notes": [{"id": 1, "text": "..."}]}`, yours only |
| `POST /api/notes` | `{"text": "..."}`, 1 to 500 characters and no U+0000: 201 and the note; 409 when you have 100 |
| `GET`, `PUT`, `DELETE /api/notes/:id` | Read, replace (`{"text": "..."}`) or delete one of your notes. A note that is not yours is 404, the same as one that does not exist |
| `GET /health` | `ok`, for load balancers and container checks |

Without a session, every route of notes answers 401. A name is 3 to 32 characters of `a-z`, `0-9`, `_` and `-`; a password is at least 8 characters (`auth` sets no minimum, so the app does). Errors are short plain text.

## What is stored

One file, three tables, every value a `?` parameter:

| Table | Holds |
|---|---|
| `users` | `id`, `name`, and the password as `auth`'s hash (`$pbkdf2-sha256$i=600000$SALT$HASH`): the password itself is never stored or logged |
| `sessions` | A random session id, its account and when it ends, a week after sign in |
| `notes` | `id`, the owner's id and the text |

The cookie is `sid=VALUE` (`__Host-sid` over TLS), `HttpOnly`, `SameSite=Lax` and `Path=/`, and `Secure` when the app is told it runs over TLS. Its value is only the session id, signed with `session` ([what that stops and what it doesn't](../session/README.md#signed-sessions)). The id is looked up in the database on every request, so signing out, or deleting a row, ends the session at once even if someone kept a copy of the cookie. A new sign in always makes a new session.

## What it does not do yet

- **No TLS.** `server` has none yet ([the plan](../../rfcs/0000-https.md)), so run it behind a proxy that ends TLS, bind it to `127.0.0.1`, and set `NOTES_SECURE=1` ([server](../server/README.md#https)). Over plain HTTP, a password and a cookie can be read on the way.
- **No limit on sign in attempts.** A guesser can try passwords as fast as the app hashes them. Put a [`middleware`](../middleware/README.md) rate limit or the proxy's in front.
- **No CSRF token.** `SameSite=Lax` keeps the cookie off a cross-site POST, and a request that changes something is refused when its `Origin` is not its own `Host`. A browser that sends neither is not covered.
- **No password reset, no email, no change of password or name, no way to delete an account.**
- **No concurrency beyond one lock.** One request at a time touches the database, and each commit writes the whole file, so it suits an app's own small data (at most `MAX_USERS` accounts and `MAX_NOTES` notes each).
- **A panic ends the program under Rattle**, and `server` can only answer 500 for it under `rustc`. So nothing in this crate unwraps, indexes or asserts on request data, and a test reads the sources for those words.

## Tests

```sh
stack/test.sh notes
python3 -B stack/controls.py notes
```

The tests go through the real routes, `server::handle` and a real database file, and cover each line of the crate doc in `src/lib.rs`: sign up, a taken name, a weak password, a wrong password, sign in and out, a note for each account, another account's note being 404, a forged, other-key, renamed, doubled or expired cookie, a session the database forgot, notes that survive a restart, a request with no session, a request from another site, the caps, the escaping of notes, a database that fails, and requests made to hit every route with odd bodies and ids. The controls plant one mistake each (a dropped owner check, a cookie without `HttpOnly`, a session that is not ended, a database that forgets at start, and so on).
