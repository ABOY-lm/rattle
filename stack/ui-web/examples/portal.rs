// A page with a dialog drawn elsewhere, in the page's own #dialogs element,
// and a menu drawn from inside the dialog at the end of the body.
use json::Value;
use ui::element::{Element, Node};
use ui::portal::portal;
use ui_state::events::{Control, Event};
use ui_state::runtime::{App, Outbox};
use ui_web::hydration::{self, Hydrate};

struct Page;

#[derive(Clone)]
struct State {
    open: bool,
    menu: bool,
    name: String,
    inside: u32,
    rows: Vec<String>,
    place: &'static str,
}

fn state(open: bool) -> State {
    State { open, menu: false, name: String::new(), inside: 0, rows: vec!["a".into(), "b".into()], place: "#dialogs" }
}

fn node(tag: &str, attrs: &[(&str, &str)], children: Vec<Element>) -> Element {
    let node = attrs.iter().fold(Node::new(tag).unwrap(), |node, (name, value)| node.attr(name, value).unwrap());
    Element::node(node.with_children(children).unwrap())
}

fn button(name: &str) -> Element {
    node("button", &[("id", name), ("data-on-click", name)], vec![Element::text(name)])
}

impl App for Page {
    type State = State;
    type Msg = ();

    fn update(_: &mut State, _: (), _: &mut Outbox<()>) {}

    fn on_event(state: &mut State, name: &str, event: Event<'_>, control: &mut Control, _: &mut Outbox<()>) {
        match (name, event) {
            ("toggle", _) => state.open = !state.open,
            ("menu", _) => state.menu = !state.menu,
            ("lost", _) => state.place = "#nowhere",
            ("name", Event::Input { value }) => state.name = value.to_owned(),
            ("swap", _) => state.rows.reverse(),
            ("add", _) => state.rows.push(format!("row {}", state.rows.len())),
            ("elsewhere", _) => state.place = if state.place == "body" { "#dialogs" } else { "body" },
            // Around the portal in the tree, not in the page.
            ("around", _) => state.inside += 1,
            ("stay", _) => control.stop_propagation(),
            _ => {}
        }
    }

    fn view(state: &State) -> Element {
        let mut parts = vec![button("toggle")];
        if state.open {
            let rows = state.rows.iter().map(|row| {
                Element::node(Node::new("li").unwrap().key(row).child(Element::text(row)).unwrap())
            });
            let mut dialog = vec![
                node("input", &[("id", "name"), ("data-on-input", "name")], vec![]),
                node("ul", &[], rows.collect()),
                button("swap"),
                button("add"),
                button("elsewhere"),
                button("lost"),
                button("menu"),
                button("stay"),
            ];
            if state.menu {
                dialog.push(Element::node(portal("body", [node("menu", &[], vec![button("toggle-menu"), button("menu")])]).unwrap()));
            }
            parts.push(Element::node(portal(state.place, [node("dialog", &[("open", "")], dialog)]).unwrap()));
        }
        let shown = format!("{} {}", state.name, state.inside);
        parts.push(node("output", &[], vec![Element::text(&shown)]));
        node("section", &[("data-on-click", "around")], parts)
    }

    fn message(_: &str) -> Option<()> {
        None
    }
}

impl Hydrate for Page {
    fn save(state: &State) -> Value {
        Value::Bool(state.open)
    }

    fn restore(data: &Value) -> Option<State> {
        let Value::Bool(open) = data else { return None };
        Some(state(*open))
    }
}

#[cfg(not(target_arch = "wasm32"))]
fn main() {
    print!("{}", hydration::render::<Page>(&state(true)));
}

#[cfg(target_arch = "wasm32")]
#[unsafe(no_mangle)]
pub extern "C" fn ui_start() -> usize {
    ui_web::start::<Page>(state(false))
}

#[cfg(target_arch = "wasm32")]
#[unsafe(no_mangle)]
pub extern "C" fn ui_hydrate() -> usize {
    hydration::resume::<Page>()
}
