use crate::net::{self, TcpListener, TcpStream};
use crate::{block_on, spawn, timeout, Elapsed};
use std::net::Shutdown;
use std::rc::Rc;
use std::time::Duration;

/// Echoes each connection back until its writer shuts down.
async fn echo(stream: TcpStream) {
    let mut buffer = [0; 4096];
    loop {
        match stream.read(&mut buffer).await.unwrap() {
            0 => break,
            n => stream.write_all(&buffer[..n]).await.unwrap(),
        }
    }
    stream.shutdown(Shutdown::Write).unwrap();
}

#[test]
fn many_streams_progress_at_once_on_one_thread() {
    block_on(async {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let address = listener.local_addr().unwrap();
        let server = spawn(async move {
            for _ in 0..2 {
                let (stream, _) = listener.accept().await.unwrap();
                spawn(echo(stream));
            }
        });
        let mut clients = Vec::new();
        for seed in [3u8, 7] {
            clients.push(spawn(async move {
                // Far more than socket buffers hold: the echo must read and
                // write while this client still writes, on the same thread.
                let sent: Vec<u8> = (0..4 << 20).map(|i: u32| (i as u8).wrapping_mul(seed)).collect();
                let stream = Rc::new(connect(address).await.unwrap());
                let writer = Rc::clone(&stream);
                let payload = sent.clone();
                let writing = spawn(async move {
                    writer.write_all(&payload).await.unwrap();
                    writer.shutdown(Shutdown::Write).unwrap();
                });
                let mut back = Vec::new();
                stream.read_to_end(&mut back).await.unwrap();
                writing.await.unwrap();
                back == sent
            }));
        }
        for client in clients {
            assert!(client.await.unwrap(), "an echo came back changed");
        }
        server.await.unwrap();
    });
}

#[test]
fn a_dropped_read_leaves_nothing_waiting() {
    block_on(async {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let address = listener.local_addr().unwrap();
        let accepting = spawn(async move { listener.accept().await.unwrap().0 });
        let stream = connect(address).await.unwrap();
        let _held = accepting.await.unwrap();
        let mut buffer = [0; 8];
        assert_eq!(timeout(Duration::from_millis(20), stream.read(&mut buffer)).await.unwrap_err(), Elapsed);
        assert_eq!(net::pending(), 0);
    });
}

#[test]
fn connecting_to_a_closed_port_fails() {
    // Port 0 is never listened on, so the connect fails whatever else runs.
    // (A port that a listener just gave up can be handed to another test's
    // listener, or a socket's own source port, before this connect: the connect
    // then succeeds and takes a connection that test is waiting for.)
    let address = std::net::SocketAddr::from(([127, 0, 0, 1], 0));
    let result = block_on(connect(address));
    assert!(result.is_err());
}

/// Connects, failing the test instead of hanging when the helper thread's
/// wake is lost.
async fn connect(address: std::net::SocketAddr) -> std::io::Result<TcpStream> {
    timeout(Duration::from_secs(5), TcpStream::connect(address)).await.expect("the connect's wake never arrived")
}
