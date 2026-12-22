# runtime

An async runtime in plain Rust: a single-thread executor with spawned tasks, timers, and non-blocking TCP sockets waited on with `poll(2)` (`WSAPoll` on Windows). Tracking: [#240](https://github.com/openrattleorg/rattle/issues/240).

| Module | What | Notes |
|---|---|---|
| `executor` | `block_on`, `spawn`, `yield_now`, `JoinHandle`, `JoinError` | `block_on(future)` runs it and every task it spawns on this thread; `handle.await`, `abort()`, `is_finished()` |
| `time` | `sleep`, `sleep_until`, `timeout`, `Elapsed` | `timeout(d, future).await` gives `Err(Elapsed)` and drops the future where it waits |
| `net` | `TcpListener`, `TcpStream` | `bind`, `accept`, `connect`, `read`, `read_exact`, `read_to_end`, `write`, `write_all`, `shutdown`; `from_std` takes a socket that `std` made (a listener, or a clone of one) and makes it non-blocking, and `TcpStream::into_std` gives it back, blocking again, for code that blocks |

```rust
use runtime::{block_on, spawn, timeout, net::TcpListener};
use std::time::Duration;

block_on(async {
    let listener = TcpListener::bind("127.0.0.1:8080")?;
    loop {
        let (stream, _) = listener.accept().await?;
        spawn(async move {
            let mut line = [0; 64];
            if let Ok(Ok(n)) = timeout(Duration::from_secs(5), stream.read(&mut line)).await {
                stream.write_all(&line[..n]).await.ok();
            }
        });
    }
})
```

## Tasks

`block_on` owns the runtime for its thread; calling it inside itself panics. `spawn` (only inside `block_on`) starts a task beside the main future. A task runs only when its waker is called, and a waker kept after its task ended wakes nothing, even when a new task takes its place. A panic fails only its own task: its handle gives `Err(JoinError::Panicked(message))`. When `block_on` returns, tasks still running are dropped where they wait and their handles give `Err(JoinError::Cancelled)`, as `abort` does.

A waker may be called from any thread: it writes a byte to a socket pair the runtime waits on, but only while the runtime is waiting.

## Timers and sockets

Timers wait together: three sleeps of 200, 400 and 600 ms end at those times, in that order, in 600 ms in all. A dropped sleep or socket wait leaves nothing registered. Sockets are non-blocking; a read or write that would block waits for `poll(2)` to report the socket ready. `connect` runs on a short-lived helper thread, since a blocking connect has no portable non-blocking form in the standard library.

`poll(2)` is the crate's only `unsafe` code, declared with `unsafe extern "C"`. On Windows it is `WSAPoll` ([Microsoft](https://learn.microsoft.com/en-us/windows/win32/api/winsock2/nf-winsock2-wsapoll)), declared with `unsafe extern "system"`. Windows has no socket pair, so the wake pair is a loopback TCP connection that only this process can have made (the accepted peer must be the connector's own address). Windows 10 version 2004 or later: before it, `WSAPoll` never reported a failed non-blocking connect. The runtime does not use it for that, since `connect` runs on a helper thread with a blocking connect, so only the socket calls below are waited on. A closed socket in the set gets `POLLNVAL`, which counts as ready like `POLLERR` and `POLLHUP`, and the task sees the error on its retry. One thread runs one `block_on`; a program that wants several (the [server](../server/README.md)'s async mode runs one on each of a few event-loop threads) starts a thread for each and hands sockets over with `from_std`, and a waker may be called from any of them. Not yet: tasks that move between threads, UDP, Unix sockets, files, or IOCP (the faster way on Windows).
