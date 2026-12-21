use super::{Counter, CounterState};
use crate::events::{Control, Event};
use crate::reactive::Reactive;
use crate::runtime::{App, EventHandler, MAX_MESSAGES, Outbox, Runaway, Runtime};
use crate::signals::Signal;
use std::cell::Cell;
use std::future::{Future, poll_fn};
use std::task::{Context, Poll, Waker};
use ui::diff::{Patch, apply};
use ui::element::{Element, Node};

struct Page {
    ui: Reactive<i32>,
    x: Signal,
    y: Signal,
    calls: Vec<String>,
    views: Cell<usize>,
}

impl Page {
    fn start() -> Runtime<Self> {
        let mut ui = Reactive::new();
        Runtime::new(Self {
            x: ui.signal(0),
            y: ui.signal(0),
            ui,
            calls: Vec::new(),
            views: Cell::new(0),
        })
    }
}

impl App for Page {
    type State = Self;
    type Msg = ();

    fn view(page: &Page) -> Element {
        page.views.set(page.views.get() + 1);
        let total = page.ui.peek(page.x).unwrap() + page.ui.peek(page.y).unwrap();
        let button = Node::new("button")
            .unwrap()
            .attr("data-on-click", "pick")
            .unwrap();
        let row = Node::new("div")
            .unwrap()
            .child(Element::node(button))
            .unwrap();
        let input = Node::new("input")
            .unwrap()
            .attr("data-on-input", "edit")
            .unwrap()
            .attr("data-on-keydown", "key")
            .unwrap();
        let form = Node::new("form")
            .unwrap()
            .attr("data-on-click", "parent")
            .unwrap()
            .attr("data-on-submit", "save")
            .unwrap()
            .child(Element::text(&total.to_string()))
            .unwrap()
            .child(Element::node(row))
            .unwrap()
            .child(Element::node(input))
            .unwrap();
        Element::node(form)
    }

    fn message(_: &str) -> Option<()> {
        None
    }

    fn on_event(
        page: &mut Page,
        name: &str,
        event: Event<'_>,
        control: &mut Control,
        out: &mut Outbox<()>,
    ) {
        match (name, event) {
            ("pick", Event::Click { x, y }) => {
                page.calls.push("button".into());
                page.ui.set(page.x, x).unwrap();
                page.ui.set(page.y, y).unwrap();
                if x < 0 {
                    control.stop_propagation();
                } else {
                    control.prevent_default();
                }
                out.send(());
            }
            ("parent", Event::Click { x, .. }) => {
                assert_eq!(page.ui.peek(page.x), Some(&x));
                assert!(control.default_prevented());
                page.calls.push("parent".into());
            }
            ("edit", Event::Input { value }) => page.calls.push(value.into()),
            ("key", Event::KeyDown { key }) => page.calls.push(key.into()),
            ("save", Event::Submit) => {
                page.calls.push("save".into());
                control.prevent_default();
            }
            _ => panic!("wrong listener for {event:?}: {name}"),
        }
    }

    fn update(page: &mut Page, _: (), _: &mut Outbox<()>) {
        page.calls.push("follow-up".into());
    }
}

#[test]
fn a_click_bubbles_from_the_button_unless_stopped() {
    let mut app = Page::start();
    let mut screen = app.shown().clone();
    let result = app.event_at(&[1, 0], Event::Click { x: 7, y: 2 });
    assert!(result.control.default_prevented());
    assert!(!result.control.propagation_stopped());
    assert_eq!(app.state().calls, ["button", "parent", "follow-up"]);
    let patches = result.patches.unwrap();
    assert_eq!(
        patches,
        [Patch::SetText {
            path: vec![0],
            text: "9".into()
        }]
    );
    apply(&mut screen, &patches).unwrap();
    assert_eq!(&screen, app.shown());
    assert_eq!(app.state().views.get(), 2); // Initial view and one update.

    let result = app.event_at(&[1, 0], Event::Click { x: -4, y: 1 });
    assert!(!result.control.default_prevented());
    assert!(result.control.propagation_stopped());
    assert_eq!(&app.state().calls[3..], ["button", "follow-up"]);
    apply(&mut screen, &result.patches.unwrap()).unwrap();
    assert_eq!(&screen, app.shown());
    assert_eq!(app.state().views.get(), 3);
}

#[test]
fn only_matching_handlers_receive_input_keys_and_submit() {
    let mut app = Page::start();
    let edit = app.event_at(&[2], Event::Input { value: "東京" });
    assert!(edit.patches.unwrap().is_empty());
    let key = app.event_at(&[2], Event::KeyDown { key: "Enter" });
    assert!(!key.control.default_prevented());
    let submit = app.event_at(&[], Event::Submit);
    assert!(submit.control.default_prevented());
    assert_eq!(app.state().calls, ["東京", "Enter", "save"]);
}

#[test]
fn invalid_targets_never_trigger_ancestor_handlers() {
    let mut app = Page::start();
    for path in [&[0][..], &[0, 0], &[1, 0, 9], &[usize::MAX]] {
        let result = app.event_at(path, Event::Submit);
        assert!(!result.control.default_prevented());
        assert!(result.patches.unwrap().is_empty());
    }
    let unhandled = app.event_at(&[1, 0], Event::Input { value: "" });
    assert!(unhandled.patches.unwrap().is_empty());
    assert!(app.state().calls.is_empty());
    assert_eq!(app.state().views.get(), 1);
}

#[test]
fn the_default_handler_delivers_a_named_message() {
    let mut app = Runtime::<Counter>::new(CounterState {
        n: 0,
        log: Vec::new(),
    });
    let result = app.event_at(&[1], Event::Click { x: 0, y: 0 });
    assert!(!result.patches.unwrap().is_empty());
    assert_eq!(app.state().n, 1);
}

#[test]
fn a_runaway_keeps_cancellation_and_the_last_view() {
    struct Loop;
    impl App for Loop {
        type State = usize;
        type Msg = ();

        fn view(n: &usize) -> Element {
            Element::node(
                Node::new("form")
                    .unwrap()
                    .attr("data-on-submit", "save")
                    .unwrap()
                    .child(Element::text(&n.to_string()))
                    .unwrap(),
            )
        }
        fn message(_: &str) -> Option<()> {
            None
        }
        fn on_event(
            _: &mut usize,
            _: &str,
            _: Event<'_>,
            control: &mut Control,
            out: &mut Outbox<()>,
        ) {
            control.prevent_default();
            out.send(());
        }
        fn update(n: &mut usize, _: (), out: &mut Outbox<()>) {
            *n += 1;
            out.send(());
        }
    }
    let mut app = Runtime::<Loop>::new(0);
    let result = app.event_at(&[], Event::Submit);
    assert_eq!(result.patches, Err(Runaway));
    assert!(result.control.default_prevented());
    assert_eq!(*app.state(), MAX_MESSAGES - 1);
    assert_eq!(app.shown(), &Loop::view(&0));
}

struct AsyncPage;

impl App for AsyncPage {
    type State = Vec<String>;
    type Msg = ();

    fn view(state: &Vec<String>) -> Element {
        let button = Node::new("button")
            .unwrap()
            .attr("data-on-click", "save")
            .unwrap();
        let root = Node::new("div").unwrap();
        let root = root.child(Element::node(button)).unwrap();
        Element::node(root.child(Element::text(&state.join(","))).unwrap())
    }

    fn message(_: &str) -> Option<()> {
        None
    }

    fn update(state: &mut Vec<String>, _: (), _: &mut Outbox<()>) {
        state.push("follow-up".into());
    }

    fn on_event_async<'a>(
        state: &'a mut Vec<String>,
        name: &'a str,
        event: Event<'a>,
        control: &'a mut Control,
        send: &'a mut Outbox<()>,
    ) -> EventHandler<'a> {
        Box::pin(async move {
            assert_eq!(name, "save");
            assert!(matches!(event, Event::Click { x: 7, y: 2 }));
            let mut waiting = true;
            poll_fn(move |cx| {
                if waiting {
                    waiting = false;
                    cx.waker().wake_by_ref();
                    Poll::Pending
                } else {
                    Poll::Ready(())
                }
            })
            .await;
            state.push("async".into());
            control.prevent_default();
            send.send(());
        })
    }
}

#[test]
fn an_async_handler_finishes_before_the_result_is_returned() {
    let mut app = Runtime::<AsyncPage>::new(Vec::new());
    let mut screen = app.shown().clone();
    let result = {
        let mut future = std::pin::pin!(app.event_at_async(&[0], Event::Click { x: 7, y: 2 }));
        let mut cx = Context::from_waker(Waker::noop());
        assert!(future.as_mut().poll(&mut cx).is_pending());
        match future.as_mut().poll(&mut cx) {
            Poll::Ready(result) => result,
            Poll::Pending => panic!("async handler did not finish"),
        }
    };
    assert!(result.control.default_prevented());
    assert_eq!(app.state().join(","), "async,follow-up");
    let patches = result.patches.unwrap();
    assert!(!patches.is_empty());
    apply(&mut screen, &patches).unwrap();
    assert_eq!(&screen, app.shown());
}

#[test]
fn async_dispatch_preserves_synchronous_handlers_and_bubbling() {
    let mut app = Page::start();
    let result = {
        let mut future = std::pin::pin!(app.event_at_async(&[1, 0], Event::Click { x: 7, y: 2 }));
        let mut cx = Context::from_waker(Waker::noop());
        match future.as_mut().poll(&mut cx) {
            Poll::Ready(result) => result,
            Poll::Pending => panic!("synchronous handler returned pending"),
        }
    };
    assert!(result.control.default_prevented());
    assert!(!result.control.propagation_stopped());
    assert_eq!(app.state().calls, ["button", "parent", "follow-up"]);
    assert!(!result.patches.unwrap().is_empty());
}
