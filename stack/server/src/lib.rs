//! `server`: the I/O half of the Rattle back end. See issue #69 (B1).
//!
//! Owns: the socket. It reads a request, routes it with `http::router`,
//! calls the handler and writes the response, and does so again while the
//! connection may be kept (RFC 9112 section 9.3). What HTTP decides is in
//! the pure `http` crate; what stays here is trusted I/O, kept small so it
//! is easy to read.
//!
//! The properties it keeps, tested in `tests.rs`: a refused head gets its
//! status (400, 431, 501, 505) and the handler never runs; a body larger
//! than `MAX_BODY` gets 413 before it is read (a chunked one, as soon as it
//! passes it), and a chunked body is decoded in full, with its trailers
//! dropped, before the handler runs; an unknown path gets 404 and
//! a known path with another method gets 405 with `Allow`; a handler that
//! panics gets 500 and the server keeps serving; past `MAX_CONNECTIONS`
//! open at once (not counting the switched ones, which have `MAX_UPGRADED` of
//! their own), a new connection gets 503 at once; an HTTP/1.1 connection
//! serves up to `MAX_REQUESTS` requests, one after the other, and answers
//! pipelined ones in order; it closes, and says `Connection: close`, after
//! `Connection: close` or HTTP/1.0, after a body that ends with the
//! connection (`Response::until_close`), after a refused request, a request
//! whose body was not read in full, a panic, the last allowed request or
//! `TIMEOUT` of silence, so no body is ever parsed as the next request;
//! a request (head and body) that is not read in full within `TIMEOUT` of its
//! first byte, and a response (or one piece of a streamed one) that is not
//! written in full within `TIMEOUT`, close the connection too, however
//! slowly the client keeps sending or reading: the timeout of a socket
//! counts each wait, not the whole operation, so the deadline is kept here;
//! `HEAD` is answered as `GET` without the body. An HTTP/1.1 request with
//! `Expect: 100-continue` gets `100 Continue` before its body is read, unless
//! it is answered at once with its final status (413, 404, 405) or some of
//! its body has come already, so a client that waits for the 100 never
//! waits out `TIMEOUT` (RFC 9110 section 10.1.1). A streamed response
//! (`Response::streaming`) is written piece by piece, chunked for HTTP/1.1
//! and until the connection closes for HTTP/1.0, with no body for `HEAD`,
//! 204 and 304; if a piece fails (an error or a panic) no end is written and
//! the connection closes, so the body is cut, never complete. A streamed
//! response of known length (`Response::streaming_sized`) is written as it
//! is, and exactly that long: pieces that end short of the length, or would
//! run past it, cut the body and close the connection, so the client sees
//! a short body (or none) against its `Content-Length`, never a wrong one.
//!
//! A shortage of the system costs the connection that meets it, never the
//! server: an `accept` that fails (no file descriptors left, no memory) is
//! tried again after `ACCEPT_WAIT`, and a connection for which no thread can
//! be started is answered 503 and gives its place back. Only
//! `ACCEPT_FAILURES` failed accepts in a row, a minute, end `serve`, with the
//! last error.
//!
//! The same port speaks HTTP/2 with prior knowledge (RFC 9113 section 3.3),
//! chosen by the first 24 bytes (`h2.rs` has the rules and the tests in
//! `tests/h2.rs`): the client preface means HTTP/2, anything else is
//! HTTP/1.1 as above. A handler is the same for both.
//!
//! `Server` adds a clean stop (issue #279). `Stopper::stop(deadline)`, from
//! any thread, refuses new connections from then on (the listener is
//! closed), closes a connection that is waiting for a request within
//! `IDLE_TICK`, finishes a request in hand and answers it with
//! `Connection: close` (pipelined requests behind it are not started), and
//! cuts off what is still open at `deadline`, saying how many in its
//! `Report`. `serve` returns after that. How it wakes `accept`: a connection
//! to the listener's own address (loopback for 0.0.0.0 and ::). That fails
//! only when nothing can connect there, and `Report::woken` says so. A full
//! connection limit does not matter, the stop is checked before the limit.
//!
//! A `Transport` is what `Server<T>` leaves open: how a socket becomes the stream that requests are read from
//! (`Plain` is the socket itself; TLS is the next step of the HTTPS plan). `Transport::accept` runs on the connection's own
//! thread before its first request, with a deadline of `HANDSHAKE_TIMEOUT` in total. For a transport that is not
//! `RAW`, at most `MAX_HANDSHAKES` connections are in `accept` at once (a new one is closed at once, with no
//! answer, since its protocol has not begun), a connection that fails is closed and counted
//! (`Stopper::handshakes`), a `stop` cuts the ones that are still in `accept` at once, a `101` gets the 501 of
//! `handle`, and a connection that is turned away for the limit of `MAX_CONNECTIONS` is closed, not answered in
//! HTTP. For `Plain` none of this is there: it behaves as it did before the trait.
//!
//! One case is lost on purpose: a request still in transit at the very
//! moment of the stop may be dropped, as if it had come a moment later.
//!
//! `Server::serve_async` (issue #270, `asynch.rs`) serves the same requests with the same answers, limits and
//! timeouts on a fixed number of threads, `loops + workers` of its `AsyncConfig`, however many connections are
//! open: the event loops of `runtime` wait for all of them, and a handler runs on a worker. `serve` stays as it is,
//! one thread per connection. Plain HTTP only, since a `Transport` sets a connection up with blocking calls.

#[cfg(any(unix, windows))]
mod asynch;
#[cfg(any(unix, windows))]
pub use asynch::{serve_async, AsyncConfig, MAX_ASYNC_CONNECTIONS};

mod h2;

pub use h2::MAX_STREAMS;

use http::chunked::{self, Decoder};
use http::request::{parse, Framing, Parsed, Refused, Request};
use http::response::{Response, Takeover, LAST_CHUNK};
use http::router::{Found, Router};
use std::cell::Cell;
use std::io::{self, ErrorKind, Read, Write};
use std::net::{IpAddr, Ipv4Addr, Ipv6Addr, Shutdown as How, SocketAddr, TcpListener, TcpStream};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Condvar, Mutex, MutexGuard};
use std::time::{Duration, Instant};

/// The largest body a request may carry.
pub const MAX_BODY: usize = 1024 * 1024;
/// How many connections may be open at once.
pub const MAX_CONNECTIONS: usize = 256;
/// How many connections that a `101` handed over may be open at once. They
/// do not count in `MAX_CONNECTIONS`, so that connections that stay open for
/// hours cannot use up the room for plain requests; past this a switch is
/// refused with a 503.
pub const MAX_UPGRADED: usize = 256;
/// How many requests one connection may carry before it is closed.
pub const MAX_REQUESTS: usize = 100;
/// How long the accept loop waits after an `accept` that failed (no file
/// descriptors left, no memory) before it tries again: the connections that
/// are open give theirs back as they end.
const ACCEPT_WAIT: Duration = Duration::from_millis(100);
/// How many `accept`s in a row may fail before the loop gives up and `serve`
/// returns the error: a minute, which no shortage of descriptors lasts, but a
/// listener that is broken for good does.
const ACCEPT_FAILURES: u32 = 600;
/// How long a slow client may take to send one request or to read one
/// response (one piece of a streamed one), each as a whole, and how long a
/// kept connection may sit idle between requests.
pub const TIMEOUT: Duration = Duration::from_secs(10);

/// How long a connection of a transport that is not [`Transport::RAW`] may take to be set up (for TLS: the
/// handshake), as a total from the start of its thread. The transport is given the time (`accept`'s deadline), and
/// the connection is closed if it is not done.
pub const HANDSHAKE_TIMEOUT: Duration = Duration::from_secs(10);
/// How many connections of a transport that is not [`Transport::RAW`] may be between `accept` and the end of
/// `Transport::accept` at once. They count in `MAX_CONNECTIONS` too. A client that is slow to set up a connection
/// can then take only this many of the places, and established connections keep theirs. One more is closed at once.
pub const MAX_HANDSHAKES: usize = 64;

/// What a handler is given.
pub struct Call<'a> {
    pub request: &'a Request,
    /// The `:name` parts of the route, decoded.
    pub params: Vec<(String, String)>,
    pub body: &'a [u8],
    /// The client's address, when the stream is a socket (`serve`), and
    /// `None` for `handle` on a stream of another kind.
    pub peer: Option<SocketAddr>,
}

impl Call<'_> {
    pub fn param(&self, name: &str) -> Option<&str> {
        self.params.iter().find(|(n, _)| n == name).map(|(_, v)| v.as_str())
    }
}

pub type Handler = Box<dyn Fn(&Call) -> Response + Send + Sync>;

/// How often a connection that waits for a new request looks at whether the
/// server is stopping. This is the longest an idle connection outlives a stop.
const IDLE_TICK: Duration = Duration::from_millis(50);
/// How long `Stopper::stop` tries to reach the listener, and how long it then
/// waits for the accept loop to end if it could not.
const WAKE_TIMEOUT: Duration = Duration::from_secs(5);

/// What `Stopper::stop` found.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Report {
    /// Connections that were still open at the deadline and were cut off.
    pub cut_off: usize,
    /// The accept loop ended. False only when `stop` could not connect to the
    /// listener, so the loop waits for the next connection from anyone.
    pub woken: bool,
}

struct State {
    /// Connections open now. Those that are not switched are what
    /// `MAX_CONNECTIONS` limits.
    open: usize,
    /// Of `open`, the ones that a `101` handed over (or is about to): what
    /// `MAX_UPGRADED` limits.
    switched: usize,
    /// The accept loop still owns the listener.
    accepting: bool,
    next: u64,
    /// Of `open`, the ones that are being set up by `Transport::accept`: what `MAX_HANDSHAKES` limits.
    handshaking: usize,
    /// Each open connection, shared with its thread, to cut it off at a
    /// deadline. One socket, so no second file descriptor per connection.
    conns: Vec<Conn>,
    /// Set when `stop` is done, which is when `serve` may return.
    report: Option<Report>,
}

/// An open connection, as `stop` sees it.
struct Conn {
    id: u64,
    handle: Handle,
    /// Still in `Transport::accept`: `stop` cuts it at once, since it has no request to finish.
    handshaking: bool,
}

/// How `stop` reaches a connection.
enum Handle {
    /// One thread per connection: the socket, which `stop` shuts down.
    Socket(Arc<TcpStream>),
    /// The async mode: the connection's task, which `stop` wakes and tells to end.
    #[cfg(any(unix, windows))]
    Task(Arc<asynch::Gate>),
}

impl Conn {
    fn cut(&self) {
        match &self.handle {
            Handle::Socket(socket) => {
                let _ = socket.shutdown(How::Both);
            }
            #[cfg(any(unix, windows))]
            Handle::Task(gate) => gate.cut(),
        }
    }
}

struct Shared {
    stopping: AtomicBool,
    /// How many `Transport::accept` calls failed, and how many connections were closed at once for
    /// `MAX_HANDSHAKES`.
    failed: AtomicU64,
    refused: AtomicU64,
    state: Mutex<State>,
    changed: Condvar,
    /// Where `stop` connects to wake `accept`.
    wake: Vec<SocketAddr>,
    /// The accept tasks of the async mode (`serve_async`), which `stop` wakes without a connection.
    #[cfg(any(unix, windows))]
    acceptors: Mutex<Vec<Arc<asynch::Gate>>>,
    /// Threads that the async mode runs now.
    threads: std::sync::atomic::AtomicUsize,
    /// Test seam: how many of the next accepts of the async mode fail as if no descriptor were left.
    #[cfg(test)]
    fail_accepts: std::sync::atomic::AtomicU32,
}

impl Shared {
    fn state(&self) -> MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    fn stopping(&self) -> bool {
        self.stopping.load(Ordering::SeqCst)
    }
}

/// What a connection is made of between the socket and the requests: the one thing that differs between plain HTTP
/// and HTTPS. `Server<T>` accepts sockets, counts and limits connections, times requests and stops; a `Transport`
/// turns a socket into the stream that requests are read from and answers are written to.
///
/// What a transport may rely on: `accept` runs on the connection's own thread, once per connection, before its
/// first request. The server sets the socket's timeouts itself afterwards (and at each request), and `stop` cuts
/// the socket at a deadline, so a stream that shares the socket sees `TimedOut`, `WouldBlock` or an end as any
/// stream of a socket does, and must keep what it has read so far when a call is tried again (the server's own
/// ticks of `IDLE_TICK` read with a short timeout and try again).
pub trait Transport: Send + Sync + 'static {
    /// What a connection reads requests from and writes answers to once it is set up.
    type Stream: Read + Write + Send;

    /// The stream is the socket itself: nothing is set up before the first request, and its bytes are the socket's.
    /// Then there is no handshake to time or to limit (`HANDSHAKE_TIMEOUT` and `MAX_HANDSHAKES` do not apply, a
    /// connection that is turned away is answered with its 503), and a `101` may take the socket over. A transport
    /// that sets something up, or changes the bytes, is not raw: a `101` on it gets the 501 that `handle` gives.
    const RAW: bool;

    /// Sets the connection up, on its own thread. It must be done by `deadline`, which is a total (the time left
    /// is what each wait is given), or fail with `TimedOut`. An `Err` closes the connection and is counted in
    /// `Stopper::handshakes`; nothing else is done for it, so the transport sends whatever its protocol says (an
    /// alert) before it returns. A panic is an `Err`. Whatever timeouts it leaves on the socket, the server sets
    /// its own (`TIMEOUT`) when `accept` is done.
    fn accept(&self, socket: &Arc<TcpStream>, deadline: Instant) -> io::Result<Self::Stream>;

    /// Whether what a client sends and reads is protected on the way (`Server::is_secure`). The server does
    /// nothing with it: a program that sets `Secure` on cookies, or redirects to `https://`, asks.
    fn is_secure(&self) -> bool;
}

/// Plain HTTP: the socket as it is.
pub struct Plain;

/// The stream of [`Plain`]: the socket, read and written through a shared reference.
pub struct PlainStream(Arc<TcpStream>);

impl Read for PlainStream {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        (&*self.0).read(buf)
    }
}

impl Write for PlainStream {
    fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
        (&*self.0).write(buf)
    }

    fn flush(&mut self) -> io::Result<()> {
        (&*self.0).flush()
    }
}

impl Transport for Plain {
    type Stream = PlainStream;
    const RAW: bool = true;

    fn accept(&self, socket: &Arc<TcpStream>, _deadline: Instant) -> io::Result<PlainStream> {
        Ok(PlainStream(Arc::clone(socket)))
    }

    fn is_secure(&self) -> bool {
        false
    }
}

/// A listener ready to serve. Take a `Stopper` from it before `serve`, and
/// give that to whatever decides when to stop (a signal thread, a test).
/// `Server` is plain HTTP; `Server::with_transport` serves another transport
/// (the `https` crate has TLS).
pub struct Server<T: Transport = Plain> {
    listener: TcpListener,
    shared: Arc<Shared>,
    transport: Arc<T>,
}

/// Asks a running `Server` to stop. Clone it and use it from any thread.
#[derive(Clone)]
pub struct Stopper(Arc<Shared>);

/// What `Stopper::handshakes` counts, from the start of the server.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Handshakes {
    /// Connections whose `Transport::accept` returned an error or panicked.
    pub failed: u64,
    /// Connections closed at once because `MAX_HANDSHAKES` were being set up already.
    pub refused: u64,
}

impl Server {
    /// A plain HTTP server.
    pub fn new(listener: TcpListener) -> io::Result<Server> {
        Server::with_transport(listener, Plain)
    }
}

impl<T: Transport> Server<T> {
    pub fn with_transport(listener: TcpListener, transport: T) -> io::Result<Server<T>> {
        let local = listener.local_addr()?;
        // A listener on 0.0.0.0 or :: has no address to connect to; its own
        // machine is reached by loopback.
        let wake = match local.ip() {
            ip if !ip.is_unspecified() => vec![local],
            IpAddr::V4(_) => vec![SocketAddr::new(Ipv4Addr::LOCALHOST.into(), local.port())],
            IpAddr::V6(_) => vec![
                SocketAddr::new(Ipv6Addr::LOCALHOST.into(), local.port()),
                SocketAddr::new(Ipv4Addr::LOCALHOST.into(), local.port()),
            ],
        };
        let state = State { open: 0, switched: 0, handshaking: 0, accepting: true, next: 0, conns: Vec::new(), report: None };
        let shared = Shared {
            stopping: AtomicBool::new(false),
            failed: AtomicU64::new(0),
            refused: AtomicU64::new(0),
            state: Mutex::new(state),
            changed: Condvar::new(),
            wake,
            #[cfg(any(unix, windows))]
            acceptors: Mutex::new(Vec::new()),
            threads: std::sync::atomic::AtomicUsize::new(0),
            #[cfg(test)]
            fail_accepts: std::sync::atomic::AtomicU32::new(0),
        };
        Ok(Server { listener, shared: Arc::new(shared), transport: Arc::new(transport) })
    }

    pub fn stopper(&self) -> Stopper {
        Stopper(Arc::clone(&self.shared))
    }

    /// Whether the transport protects the connection (see `Transport::is_secure`).
    pub fn is_secure(&self) -> bool {
        self.transport.is_secure()
    }

    /// Serves `router` until `Stopper::stop` has finished (then `Ok`), or
    /// until `ACCEPT_FAILURES` accepts in a row have failed (then the last
    /// error is returned: the listener is broken, not short of descriptors).
    /// One thread per connection.
    pub fn serve(self, router: Router<Handler>) -> io::Result<()> {
        let Server { listener, shared, transport } = self;
        let router = Arc::new(router);
        let result = accept_loop(&listener, &router, &shared, &transport);
        // Close the listener before telling anyone: from here on a new
        // connection is refused by the system, not left in its queue.
        drop(listener);
        shared.state().accepting = false;
        shared.changed.notify_all();
        result?;
        let mut state = shared.state();
        while state.report.is_none() {
            state = shared.changed.wait(state).unwrap_or_else(|poisoned| poisoned.into_inner());
        }
        Ok(())
    }
}

/// Starts a thread for one connection: `Err` when the system has none to give.
type Spawn<'a> = &'a dyn Fn(Box<dyn FnOnce() + Send>) -> io::Result<()>;

fn new_thread(job: Box<dyn FnOnce() + Send>) -> io::Result<()> {
    std::thread::Builder::new().spawn(job).map(drop)
}

/// How the accept loop answers an `accept` that fails.
#[derive(Clone, Copy)]
struct Patience {
    wait: Duration,
    failures: u32,
}

/// Turns a connection away at once. A raw transport answers it in HTTP; any other would only send bytes that its
/// own protocol cannot read, so the socket is closed.
fn turn_away<T: Transport>(socket: &TcpStream, response: Response) {
    if T::RAW {
        // (This short answer fits in the empty buffer of a new connection, so it cannot wait for a slow reader.)
        let _ = (&*socket).write_all(&closing(response).to_bytes());
    }
}

fn accept_loop<T: Transport>(listener: &TcpListener, router: &Arc<Router<Handler>>, shared: &Arc<Shared>, transport: &Arc<T>) -> io::Result<()> {
    let patience = Patience { wait: ACCEPT_WAIT, failures: ACCEPT_FAILURES };
    accept_connections(&mut || listener.accept().map(|(stream, _)| stream), &new_thread, patience, router, shared, transport)
}

/// Takes connections from `accept` and gives each a thread from `spawn`, until
/// the server stops. A shortage of the system (no descriptor for the new
/// connection, no thread for it) costs that connection, never the server: an
/// `accept` that fails is tried again after `patience.wait`, and a connection
/// that gets no thread is answered 503 (turned away, for a transport that is
/// not raw). Only `patience.failures` failed `accept`s in a row end the loop,
/// with the last error.
fn accept_connections<T: Transport>(
    accept: &mut dyn FnMut() -> io::Result<TcpStream>,
    spawn: Spawn,
    patience: Patience,
    router: &Arc<Router<Handler>>,
    shared: &Arc<Shared>,
    transport: &Arc<T>,
) -> io::Result<()> {
    let mut failed = 0;
    loop {
        let stream = match accept() {
            Ok(stream) => stream,
            // The client went away while it waited, or a signal came: nothing was lost.
            Err(e) if matches!(e.kind(), ErrorKind::Interrupted | ErrorKind::ConnectionAborted | ErrorKind::ConnectionReset) => continue,
            Err(e) => {
                if shared.stopping() {
                    return Ok(());
                }
                failed += 1;
                if failed > patience.failures {
                    return Err(e);
                }
                std::thread::sleep(patience.wait);
                continue;
            }
        };
        failed = 0;
        // A connection that cannot be set up (its peer may have gone already,
        // which some systems report here) is dropped, and the loop goes on.
        if stream.set_read_timeout(Some(TIMEOUT)).and_then(|()| stream.set_write_timeout(Some(TIMEOUT))).is_err() {
            continue;
        }
        // Counted under the lock that `stop` also takes, after it has set the
        // flag: a connection is either refused here or counted before `stop`
        // looks, never missed in between.
        let mut state = shared.state();
        if shared.stopping() {
            drop(state);
            // This is `stop`'s own wake-up, or a client that came too late.
            turn_away::<T>(&stream, Response::text(503, "shutting down"));
            return Ok(());
        }
        if state.open.saturating_sub(state.switched) >= MAX_CONNECTIONS {
            drop(state);
            turn_away::<T>(&stream, Response::text(503, "busy"));
            continue;
        }
        if !T::RAW && state.handshaking >= MAX_HANDSHAKES {
            drop(state);
            shared.refused.fetch_add(1, Ordering::SeqCst);
            continue;
        }
        let socket = Arc::new(stream);
        let cut = Arc::clone(&socket);
        let id = state.next;
        state.next += 1;
        state.open += 1;
        if !T::RAW {
            state.handshaking += 1;
        }
        state.conns.push(Conn { id, handle: Handle::Socket(cut), handshaking: !T::RAW });
        drop(state);
        let (router, shared, transport) = (Arc::clone(router), Arc::clone(shared), Arc::clone(transport));
        let (refuse, server) = (Arc::clone(&socket), Arc::clone(&shared));
        let job = move || {
            let reserved = serve_connection(&socket, &router, &shared, &*transport, id);
            let mut state = shared.state();
            state.open -= 1;
            if reserved {
                state.switched -= 1;
            }
            state.conns.retain(|conn| conn.id != id);
            drop(state);
            shared.changed.notify_all();
        };
        if spawn(Box::new(job)).is_err() {
            // No thread to serve it: give its place back (a stop waits for the
            // open ones to end; the handshake was never begun) and tell the
            // client, as for a full house.
            let mut state = server.state();
            state.open -= 1;
            if !T::RAW {
                state.handshaking -= 1;
            }
            state.conns.retain(|conn| conn.id != id);
            drop(state);
            server.changed.notify_all();
            turn_away::<T>(&refuse, Response::text(503, "busy"));
        }
    }
}

/// One connection, from its thread's start to its end. True if it took one of the places of `MAX_UPGRADED`, which
/// the caller gives back with the connection's own.
fn serve_connection<T: Transport>(socket: &Arc<TcpStream>, router: &Router<Handler>, shared: &Shared, transport: &T, id: u64) -> bool {
    let Some(mut stream) = set_up(socket, shared, transport, id) else { return false };
    let set_timeout = |wait| {
        let _ = socket.set_read_timeout(Some(wait));
    };
    let set_write_timeout = |wait| {
        let _ = socket.set_write_timeout(Some(wait));
    };
    // Whether this connection took one of the places of `MAX_UPGRADED`.
    let reserved = Cell::new(false);
    let reserve = || {
        let mut state = shared.state();
        let free = state.switched < MAX_UPGRADED;
        if free {
            state.switched += 1;
            reserved.set(true);
        }
        free
    };
    // A client that hangs up early is its own problem, not ours.
    let life = Life {
        stopping: &shared.stopping,
        set_timeout: Some(&set_timeout),
        set_write_timeout: Some(&set_write_timeout),
        timeout: TIMEOUT,
        peer: socket.peer_addr().ok(),
        can_switch: T::RAW,
        prior_knowledge: T::RAW,
        reserve: Some(&reserve),
    };
    if let Ok(Some((then, early))) = run(&mut stream, router, &life) {
        // The new protocol waits as long as it likes for the peer;
        // a write still may not hang. `stop` cuts it at its deadline.
        // (Only a raw transport gets here, so the socket is the stream.)
        let _ = socket.set_read_timeout(None);
        let _ = socket.set_write_timeout(Some(TIMEOUT));
        if let Ok(owned) = socket.try_clone() {
            // A panic there ends this connection, not the count of
            // open ones, which `stop` waits on.
            let _ = catch_unwind(AssertUnwindSafe(move || then(owned, early)));
        }
    }
    reserved.get()
}

/// `Transport::accept` for one connection, within its `HANDSHAKE_TIMEOUT`: the stream, or None when it failed (it
/// is counted, and its place is free again).
fn set_up<T: Transport>(socket: &Arc<TcpStream>, shared: &Shared, transport: &T, id: u64) -> Option<T::Stream> {
    let deadline = Instant::now() + HANDSHAKE_TIMEOUT;
    let accepted = catch_unwind(AssertUnwindSafe(|| transport.accept(socket, deadline))).unwrap_or_else(|_| Err(io::Error::other("accept panicked")));
    if !T::RAW {
        let mut state = shared.state();
        state.handshaking -= 1;
        if let Some(conn) = state.conns.iter_mut().find(|conn| conn.id == id) {
            conn.handshaking = false;
        }
    }
    match accepted {
        Ok(stream) => {
            if !T::RAW {
                // A transport waits in short steps and leaves its last one on the socket: a write that a read
                // causes (TLS answering a key update) would time out at once. Back to what the accept loop set.
                let _ = socket.set_read_timeout(Some(TIMEOUT));
                let _ = socket.set_write_timeout(Some(TIMEOUT));
            }
            Some(stream)
        }
        Err(_) => {
            shared.failed.fetch_add(1, Ordering::SeqCst);
            None
        }
    }
}

impl Stopper {
    /// True once `stop` was called. A handler may look at it, for instance to
    /// fail a readiness check.
    pub fn is_stopping(&self) -> bool {
        self.0.stopping()
    }

    /// How many threads the async mode (`serve_async`) runs now: its event loops, its workers and one for each
    /// connection that a `101` handed over. Zero for the mode of one thread per connection.
    pub fn async_threads(&self) -> usize {
        self.0.threads.load(Ordering::SeqCst)
    }

    /// How many connections failed to be set up by the transport and how many were turned away for
    /// `MAX_HANDSHAKES`, since the server started. (Always zero for plain HTTP.)
    pub fn handshakes(&self) -> Handshakes {
        Handshakes { failed: self.0.failed.load(Ordering::SeqCst), refused: self.0.refused.load(Ordering::SeqCst) }
    }

    /// Stops the server and waits up to `deadline` for it to finish.
    ///
    /// New connections are refused from now on. A connection waiting for its
    /// next request is closed within `IDLE_TICK`: it looks at the flag, since
    /// Windows can't wake a blocked read from another thread. A request being
    /// read or answered is finished, and its answer says `Connection: close`.
    /// A connection handed over by a `101` (a WebSocket) is not looked at:
    /// it is cut at `deadline` like the rest, unless it ends first.
    /// What is still open when `deadline` ends is cut off, and counted. The
    /// handlers of cut-off connections may still run to their end: when the
    /// program must not wait for them, it exits after `serve` returns.
    ///
    /// Calling it again, from any thread, is harmless.
    pub fn stop(&self, deadline: Duration) -> Report {
        let shared = &*self.0;
        // A deadline past what the clock can hold is none.
        let until = Instant::now().checked_add(deadline);
        // The flag first, then the wake-up: the connection that wakes
        // `accept` must find the flag set.
        shared.stopping.store(true, Ordering::SeqCst);
        // A connection that is still being set up has no request to finish: cut it now, not at the deadline.
        // (The accept loop counts a connection under this lock after looking at the flag, so none is missed.)
        let state = shared.state();
        for conn in state.conns.iter().filter(|conn| conn.handshaking) {
            conn.cut();
        }
        // The async mode has no thread that looks at the flag every `IDLE_TICK`: its tasks are woken to look now.
        #[cfg(any(unix, windows))]
        {
            for conn in &state.conns {
                if let Handle::Task(gate) = &conn.handle {
                    gate.nudge();
                }
            }
            for gate in shared.acceptors.lock().unwrap_or_else(|poisoned| poisoned.into_inner()).iter() {
                gate.nudge();
            }
        }
        let accepting = state.accepting;
        drop(state);
        let reached = accepting && shared.wake.iter().any(|address| TcpStream::connect_timeout(address, WAKE_TIMEOUT).is_ok());
        // Not reached can also mean that a client came first: it ended the
        // loop, and the listener is closed. The loop says so in a moment.
        let patience = Instant::now() + WAKE_TIMEOUT;
        let mut state = shared.state();
        while state.accepting || state.open > 0 {
            let now = Instant::now();
            let mut left = until.map_or(Duration::from_secs(3600), |until| until.saturating_duration_since(now));
            if state.open == 0 && !reached {
                left = left.min(patience.saturating_duration_since(now));
            }
            if left.is_zero() {
                break;
            }
            state = shared.changed.wait_timeout(state, left).unwrap_or_else(|poisoned| poisoned.into_inner()).0;
        }
        let woken = reached || !state.accepting;
        let cut_off = state.open;
        for conn in &state.conns {
            conn.cut();
        }
        let report = *state.report.get_or_insert(Report { cut_off, woken });
        drop(state);
        shared.changed.notify_all();
        report
    }
}

/// Serves `router` on `listener` until the listener is broken for good (see
/// `Server::serve`), one thread per connection. A program that wants to stop
/// it cleanly uses `Server`.
pub fn serve(listener: TcpListener, router: Router<Handler>) -> io::Result<()> {
    Server::new(listener)?.serve(router)
}

/// What a connection needs to know about the server around it.
struct Life<'a> {
    stopping: &'a AtomicBool,
    /// Sets the read timeout of the socket. None for a stream that is not
    /// one, or whose owner set its own timeout: then there is no ticking.
    set_timeout: Option<&'a dyn Fn(Duration)>,
    /// The same for writes.
    set_write_timeout: Option<&'a dyn Fn(Duration)>,
    /// How long one request may take to arrive and one response (or piece)
    /// to leave, as a whole. `TIMEOUT` but in tests.
    timeout: Duration,
    /// The client's address, for `Call::peer`.
    peer: Option<SocketAddr>,
    /// The connection is a socket that a `101` can hand over.
    can_switch: bool,
    /// The first bytes may be the preface of HTTP/2 (RFC 9113 section 3.3): a cleartext
    /// transport. A transport that knows by other means (ALPN `h2`) calls `h2::serve` itself.
    prior_knowledge: bool,
    /// Asked before a `101` is written: whether there is a place for one more
    /// switched connection, which this call then holds. None: no limit.
    reserve: Option<&'a dyn Fn() -> bool>,
}

/// The most that one `write` is given. The timeout of a socket is meant for
/// one wait, and on macOS it counts each wait for room in the buffer, not
/// the whole call: one large `write` to a slow reader would never time out.
const WRITE_SLICE: usize = 64 * 1024;

/// The interim answer to a request that says `Expect: 100-continue`.
const CONTINUE: &[u8] = b"HTTP/1.1 100 Continue\r\n\r\n";

/// Makes the next read wait at most until `deadline`: sets the socket's
/// timeout to what is left, or fails with `TimedOut` when nothing is. The
/// socket's own timeout counts each wait, so a client that sends a byte every
/// few seconds would never trip it; this is called before every read of a
/// request.
fn before_read(life: &Life, deadline: Option<Instant>) -> io::Result<()> {
    let Some(deadline) = deadline else { return Ok(()) };
    let left = deadline.saturating_duration_since(Instant::now());
    if left.is_zero() {
        return Err(ErrorKind::TimedOut.into());
    }
    if let Some(set) = life.set_timeout {
        set(left);
    }
    Ok(())
}

/// Writes all of `bytes` within `life.timeout` of now, in slices, setting the
/// socket's timeout to what is left before each. Fails with `TimedOut` when
/// the client has not taken it all by then.
fn put(stream: &mut impl Write, life: &Life, mut bytes: &[u8]) -> io::Result<()> {
    let deadline = Instant::now().checked_add(life.timeout);
    while !bytes.is_empty() {
        if let Some(deadline) = deadline {
            let left = deadline.saturating_duration_since(Instant::now());
            if left.is_zero() {
                return Err(ErrorKind::TimedOut.into());
            }
            if let Some(set) = life.set_write_timeout {
                set(left);
            }
        }
        match stream.write(&bytes[..bytes.len().min(WRITE_SLICE)]) {
            Ok(0) => return Err(ErrorKind::WriteZero.into()),
            Ok(n) => bytes = &bytes[n..],
            Err(e) if e.kind() == ErrorKind::Interrupted => {} // by a signal: try again
            Err(e) => return Err(e),
        }
    }
    Ok(())
}

/// Answers the requests on `stream`, one after the other, until one of them
/// closes the connection or the client stops.
pub fn handle(stream: &mut (impl Read + Write), router: &Router<Handler>) -> io::Result<()> {
    let never = AtomicBool::new(false);
    let life = Life { stopping: &never, set_timeout: None, set_write_timeout: None, timeout: TIMEOUT, peer: None, can_switch: false, prior_knowledge: true, reserve: None };
    run(stream, router, &life).map(drop)
}

/// A connection handed over by a `101`: what serves it, and the bytes read
/// past the request.
type Switch = (Takeover, Vec<u8>);

fn run(stream: &mut (impl Read + Write), router: &Router<Handler>, life: &Life) -> io::Result<Option<Switch>> {
    // Bytes read past the end of the last request: the start of the next.
    let mut buffer = Vec::new();
    // The client preface of HTTP/2 with prior knowledge (RFC 9113 section 3.3),
    // on the same port: whatever else comes first is HTTP/1.1.
    if life.prior_knowledge {
        match h2::sniff(stream, life, &mut buffer)? {
            h2::Sniff::Http2 => return h2::serve(stream, router, life, buffer).map(|()| None),
            h2::Sniff::Idle => return Ok(None),
            h2::Sniff::Http1 => {}
        }
    }
    for served in 1..=MAX_REQUESTS {
        let Some(answer) = answer(stream, router, &mut buffer, life)? else { return Ok(None) };
        // A stop closes the connection after the request in hand; pipelined
        // requests behind it are not answered (RFC 9112 section 9.3.2: the
        // client may send them again).
        let keep = answer.keep && served < MAX_REQUESTS && !life.stopping.load(Ordering::SeqCst);
        // A body that ends with the connection (`until_close`, HTTP/1.0) has
        // nothing else to tell the client where it ends (RFC 9112 section
        // 6.3), so the connection must close after it.
        let keep = keep && !ends_at_close(&answer.response, answer.head);
        if answer.response.is_switching() {
            // Only a request that ended cleanly, on a socket, while the
            // server runs, is switched: otherwise the bytes that follow are
            // not the new protocol's, or nobody could serve them.
            let refusal = match () {
                _ if !life.can_switch => Response::text(501, "this connection cannot switch protocols"),
                _ if !keep || answer.head => Response::text(503, "cannot switch protocols now"),
                _ if life.reserve.is_some_and(|reserve| !reserve()) => Response::text(503, "too many switched connections"),
                _ => {
                    put(stream, life, &answer.response.to_head_bytes())?;
                    stream.flush()?;
                    return Ok(answer.response.take_over().map(|then| (then, buffer)));
                }
            };
            let refusal = closing(refusal);
            // A refused switch still answers a `HEAD` with no body.
            put(stream, life, &if answer.head { refusal.to_head_bytes() } else { refusal.to_bytes() })?;
            stream.flush()?;
            return Ok(None);
        }
        let response = if keep { answer.response } else { closing(answer.response) };
        if response.is_streamed() {
            // Cut short: the client has what it has, and no more may follow it.
            if !send_streamed(stream, life, &response, answer.head)? || !keep {
                return Ok(None);
            }
            continue;
        }
        put(stream, life, &if answer.head { response.to_head_bytes() } else { response.to_bytes() })?;
        stream.flush()?;
        if !keep {
            return Ok(None);
        }
    }
    Ok(None)
}

struct Answer {
    response: Response,
    /// The request was `HEAD`: send the head only.
    head: bool,
    /// The request ended exactly where `buffer` now starts, and nobody asked
    /// to close: the connection may carry another.
    keep: bool,
}

/// Reads one request, leaving what follows it in `buffer`. None when the
/// client left, or sat idle, between requests.
fn answer(stream: &mut (impl Read + Write), router: &Router<Handler>, buffer: &mut Vec<u8>, life: &Life) -> io::Result<Option<Answer>> {
    let end = |response| Ok(Some(Answer { response, head: false, keep: false }));
    let mut chunk = [0u8; 4096];
    // Waiting for the first byte of a request: look up every `IDLE_TICK`.
    let idle_since = Instant::now();
    let mut ticking = buffer.is_empty() && life.set_timeout.is_some();
    // When the request must be in: `timeout` after its first byte, or from
    // now when the start of it is in `buffer` already.
    let mut deadline = if buffer.is_empty() { None } else { Instant::now().checked_add(life.timeout) };
    if let (true, Some(set)) = (ticking, life.set_timeout) {
        set(IDLE_TICK);
    }
    let (request, used) = loop {
        match parse(buffer) {
            Ok(Parsed::Done(request, used)) => break (request, used),
            Ok(Parsed::Incomplete) => {}
            Err(refused) => return end(refusal(refused)),
        }
        before_read(life, deadline)?;
        let n = match stream.read(&mut chunk) {
            Ok(n) => n,
            Err(e) if buffer.is_empty() && matches!(e.kind(), ErrorKind::TimedOut | ErrorKind::WouldBlock) => {
                if ticking && !life.stopping.load(Ordering::SeqCst) && idle_since.elapsed() < TIMEOUT {
                    continue;
                }
                0
            }
            Err(e) => return Err(e),
        };
        if n == 0 && buffer.is_empty() {
            return Ok(None);
        }
        if n == 0 {
            return end(Response::text(400, "the request ended early"));
        }
        if buffer.is_empty() {
            // A request has begun: the slow-client timeout applies, and a stop
            // waits for it.
            deadline = Instant::now().checked_add(life.timeout);
        }
        buffer.extend_from_slice(&chunk[..n]);
        ticking = false;
    };
    *buffer = buffer.split_off(used);
    let framing = request.framing().expect("parse checked it");
    let length = if let Framing::Length(n) = framing { n } else { 0 };
    // Past this line the body counts as unread, so each early answer below
    // keeps the connection only when there is no body to leave behind.
    let keep = framing == Framing::Length(0) && !request.wants_close();
    let head = request.method == "HEAD";
    let answer = |response| Ok(Some(Answer { response, head, keep }));
    // Past the parsing, an error still answers a `HEAD` with no body; the
    // connection closes, since the body was not read in full or the handler
    // panicked. `end` above is only for errors before the method could be
    // read.
    let failed = |response| Ok(Some(Answer { response, head, keep: false }));
    if length > MAX_BODY {
        return Ok(Some(Answer { response: Response::text(413, "body too large"), head, keep: false }));
    }
    let method = if head { "GET" } else { request.method.as_str() };
    let (found, params) = match router.find(method, &request.path) {
        Found::Route(handler, params) => (handler, params),
        Found::NotFound => return answer(Response::text(404, "not found")),
        Found::NotAllowed(methods) => {
            let allow = methods.join(", ");
            return answer(Response::text(405, "method not allowed").header("Allow", &allow).expect("tokens"));
        }
    };
    // A client that waits for `100 Continue` before it sends the body gets
    // it now, once the head is known to be answerable (the early answers
    // above are the final status it may get instead), and only when none of
    // the body is here yet (RFC 9110 section 10.1.1).
    let has_body = framing == Framing::Chunked || length > 0;
    if has_body && buffer.is_empty() && request.expects_continue() {
        put(stream, life, CONTINUE)?;
        stream.flush()?;
    }
    let body = if framing == Framing::Chunked {
        match read_chunked(stream, buffer, life, deadline)? {
            Ok(body) => body,
            Err(response) => return failed(response),
        }
    } else {
        let mut body = std::mem::take(buffer);
        *buffer = if body.len() > length { body.split_off(length) } else { Vec::new() };
        while body.len() < length {
            before_read(life, deadline)?;
            let n = stream.read(&mut chunk[..(length - body.len()).min(4096)])?;
            if n == 0 {
                return failed(Response::text(400, "the body ended early"));
            }
            body.extend_from_slice(&chunk[..n]);
        }
        body
    };
    let call = Call { request: &request, params, body: &body, peer: life.peer };
    match catch_unwind(AssertUnwindSafe(|| found(&call))) {
        Ok(response) => {
            // HTTP/1.0 has no chunks: a streamed body there ends with the connection.
            let response = if request.version == (1, 0) { response.until_close() } else { response };
            Ok(Some(Answer { response, head, keep: !request.wants_close() }))
        }
        Err(_) => failed(Response::text(500, "internal server error")),
    }
}

/// Reads a chunked body, leaving what follows it in `buffer`. The answer to
/// send instead when it is refused, too large or ends early.
fn read_chunked(stream: &mut impl Read, buffer: &mut Vec<u8>, life: &Life, deadline: Option<Instant>) -> io::Result<Result<Vec<u8>, Response>> {
    let mut decoder = Decoder::new(chunked::Limits::new(MAX_BODY));
    let mut chunk = [0u8; 4096];
    loop {
        match decoder.feed(buffer) {
            Ok(used) => buffer.drain(..used),
            Err(chunked::Error::Malformed) => return Ok(Err(Response::text(400, "bad chunked body"))),
            Err(chunked::Error::BodyTooLarge) => return Ok(Err(Response::text(413, "body too large"))),
            Err(chunked::Error::LineTooLong) => return Ok(Err(Response::text(431, "chunk line or trailers too large"))),
        };
        if decoder.is_done() {
            return Ok(Ok(decoder.into_body()));
        }
        before_read(life, deadline)?;
        let n = stream.read(&mut chunk)?;
        if n == 0 {
            return Ok(Err(Response::text(400, "the body ended early")));
        }
        buffer.extend_from_slice(&chunk[..n]);
    }
}

/// The next piece of a streamed body; a panic in the producer is an error.
fn pull(response: &Response) -> Option<io::Result<Vec<u8>>> {
    catch_unwind(AssertUnwindSafe(|| response.next_piece())).unwrap_or_else(|_| Some(Err(io::Error::other("a piece panicked"))))
}

/// Writes a streamed response. False when it was cut short or refused. The
/// first piece is read before the head is written, so that its failure is
/// a clean 500, not a 200 that stops.
fn send_streamed(stream: &mut impl Write, life: &Life, response: &Response, head: bool) -> io::Result<bool> {
    let has_body = !head && response.has_body();
    let mut next = if has_body { Some(pull(response)) } else { None };
    if let Some(Some(Err(_))) = next {
        put(stream, life, &closing(Response::text(500, "internal server error")).to_bytes())?;
        stream.flush()?;
        return Ok(false);
    }
    put(stream, life, &response.to_head_bytes())?;
    stream.flush()?;
    if !has_body {
        return Ok(true);
    }
    let promised = response.promised_length();
    let mut sent: u64 = 0;
    loop {
        match next.take().unwrap_or_else(|| pull(response)) {
            Some(Ok(piece)) => {
                sent += piece.len() as u64;
                if promised.is_some_and(|promised| sent > promised) {
                    return Ok(false);
                }
                let bytes = if response.is_chunked() { http::response::chunk(&piece) } else { piece };
                if !bytes.is_empty() {
                    put(stream, life, &bytes)?;
                    stream.flush()?;
                }
            }
            None => {
                if promised.is_some_and(|promised| sent < promised) {
                    return Ok(false);
                }
                if response.is_chunked() {
                    put(stream, life, LAST_CHUNK)?;
                    stream.flush()?;
                }
                return Ok(true);
            }
            Some(Err(_)) => return Ok(false),
        }
    }
}

fn refusal(refused: Refused) -> Response {
    match refused {
        Refused::Malformed => Response::text(400, "bad request"),
        Refused::TooLarge => Response::text(431, "request head too large"),
        Refused::Unsupported => Response::text(501, "that transfer coding is not supported"),
        Refused::Version => Response::text(505, "use HTTP/1.1"),
    }
}

/// Whether the body of `response`, as sent, ends only where the connection
/// does: streamed with no chunks and no promised length. A `HEAD` answer, a
/// 204 or a 304 sends no body, so nothing ends there.
fn ends_at_close(response: &Response, head: bool) -> bool {
    response.is_streamed() && !response.is_chunked() && response.promised_length().is_none() && !head && response.has_body()
}

fn closing(response: Response) -> Response {
    response.header("Connection", "close").expect("valid header")
}

#[cfg(test)]
mod tests;
