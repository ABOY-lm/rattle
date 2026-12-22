// A form driven over ui-live, for the browser test (stack/ui-live/test.py).
// `locked` refuses every edit: the server's view of it never changes. A
// button that counts its clicks is drawn by a portal, outside the form.
use std::sync::Arc;

use http::{response::Response, router::Router};
use server::Handler;
use ui::element::{Element, Node};
use ui_state::events::{Control, Event};
use ui_state::forms::{Form, Input, Value};
use ui_state::runtime::{App, Outbox};

struct Settings;

impl App for Settings {
    type State = (Form<'static>, u32);
    type Msg = ();

    fn update(_: &mut Self::State, _: (), _: &mut Outbox<()>) {}

    fn view((form, clicks): &Self::State) -> Element {
        let shown = ["alerts", "name", "locked"].map(|name| match form.get(name) {
            Some(Value::Checked(on)) => format!("{name}={on}"),
            Some(Value::Text(text)) => format!("{name}={text}"),
            None => String::new(),
        });
        let output = Node::new("output").unwrap().child(Element::text(&shown.join(" "))).unwrap();
        let button = Node::new("button").unwrap().attr("id", "clicks").unwrap().attr("data-on-click", "click").unwrap();
        let button = button.child(Element::text(&clicks.to_string())).unwrap();
        let outside = ui::portal::portal("body", [Element::node(button)]).unwrap();
        Element::node(form.node().unwrap().with_children([Element::node(output), Element::node(outside)]).unwrap())
    }

    fn message(_: &str) -> Option<()> {
        None
    }

    fn on_event(state: &mut Self::State, name: &str, event: Event<'_>, control: &mut Control, _: &mut Outbox<()>) {
        let (form, clicks) = state;
        if name == "click" {
            *clicks += 1;
        } else if name != "settings:locked" {
            form.handle(name, event, control);
        }
    }
}

fn start() -> (Form<'static>, u32) {
    let fields = [
        ("alerts", "Send alerts", Input::Checkbox(false)),
        ("name", "Name", Input::Text("")),
        ("locked", "Locked", Input::Checkbox(false)),
    ];
    (Form::new("settings", fields).unwrap(), 0)
}

fn asset(body: Vec<u8>, ty: &'static str) -> Handler {
    let mut response = Response::new(200).header("Content-Type", ty).unwrap();
    response.body = body;
    Box::new(move |_| response.clone())
}

// The page to serve is the first argument. Prints the address, then each
// result the page posts, on a line of its own.
fn main() {
    let page = std::fs::read(std::env::args_os().nth(1).unwrap()).unwrap();
    let live = Arc::new(ui_live::Live::<Settings>::new(start));
    let router = Router::new()
        .route("GET", "/", asset(page, "text/html; charset=utf-8"))
        .route("GET", "/live.js", asset(ui_live::CLIENT.into(), "text/javascript"))
        .route("GET", "/ui.js", asset(ui_live::UI.into(), "text/javascript"))
        .route("GET", "/live", live.handler())
        .route(
            "POST",
            "/result",
            Box::new(|call: &server::Call| {
                println!("{}", String::from_utf8_lossy(call.body).replace('\n', " | "));
                Response::new(204)
            }),
        );
    let socket = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    println!("http://{}/", socket.local_addr().unwrap());
    server::serve(socket, router).unwrap();
}
