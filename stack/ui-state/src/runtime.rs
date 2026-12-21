//! The app runtime: messages in, patches out.
//!
//! Owns: the `App` trait, `Outbox` and `Runtime`, which runs an app's
//! messages in order and diffs the view once they are all handled.
//! Never absorbs: any platform call. A renderer passes events by name or path and
//! applies the patches that come back; only that step is trusted.
//! The properties it keeps, tested in `tests.rs`: messages run first in,
//! first out, follow-ups included; applying the patches to what was shown
//! gives the view of the new state; a run that never settles stops at
//! `MAX_MESSAGES` and changes nothing that is shown.

use crate::events::{Control, Event, EventResult};
use std::collections::VecDeque;
use std::future::{Future, ready};
use std::pin::Pin;
use ui::diff::{Patch, diff};
use ui::element::Element;

/// The future returned by an asynchronous event handler. It can borrow the
/// state, event data, control flags and outbox until the handler completes.
pub type EventHandler<'a> = Pin<Box<dyn Future<Output = ()> + 'a>>;

/// The most handlers and messages one dispatch runs, follow-ups included.
pub const MAX_MESSAGES: usize = 10_000;

/// Messages an update sends on, handled after it in the same dispatch.
pub struct Outbox<M> {
    queued: Vec<M>,
}

impl<M> Outbox<M> {
    pub fn send(&mut self, msg: M) {
        self.queued.push(msg);
    }
}

/// An app in the Elm style that RFC 0058 prefers for proofs: state, the
/// messages that change it, and a pure view.
pub trait App {
    type State;
    type Msg;

    /// Handles one message. Pure but for `state` and `send`.
    fn update(state: &mut Self::State, msg: Self::Msg, send: &mut Outbox<Self::Msg>);

    /// What the state looks like.
    fn view(state: &Self::State) -> Element;

    /// The message an event names. An element asks for one with an attribute
    /// such as `data-on-click="add"`; the renderer passes `"add"` here.
    fn message(name: &str) -> Option<Self::Msg>;

    /// Handle a named listener while an event bubbles. A handler can write
    /// signals in the state and send follow-ups. Existing apps handle the
    /// named message directly, without needing to inspect the payload.
    fn on_event(
        state: &mut Self::State,
        name: &str,
        _event: Event<'_>,
        _control: &mut Control,
        send: &mut Outbox<Self::Msg>,
    ) {
        if let Some(msg) = Self::message(name) {
            Self::update(state, msg, send);
        }
    }

    /// Handles a named listener as a future. The default runs the ordinary
    /// synchronous handler; an asynchronous app overrides this method and
    /// returns a boxed future. The renderer polls it before delivering the
    /// event to the next ancestor.
    fn on_event_async<'a>(
        state: &'a mut Self::State,
        name: &'a str,
        event: Event<'a>,
        control: &'a mut Control,
        send: &'a mut Outbox<Self::Msg>,
    ) -> EventHandler<'a> {
        Self::on_event(state, name, event, control, send);
        Box::pin(ready(()))
    }
}

/// A dispatch sent messages on forever.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Runaway;

/// An app, its state and the tree on screen.
pub struct Runtime<A: App> {
    state: A::State,
    shown: Element,
}

impl<A: App> Runtime<A> {
    /// Starts an app. The tree to show first is `shown()`.
    pub fn new(state: A::State) -> Runtime<A> {
        let shown = A::view(&state);
        Runtime { state, shown }
    }

    pub fn state(&self) -> &A::State {
        &self.state
    }

    pub fn shown(&self) -> &Element {
        &self.shown
    }

    /// Handles `msg` and every message it sends on, then gives the patches
    /// from the tree shown to the new view. On `Runaway` the state has the
    /// messages handled so far, and the tree shown is unchanged.
    pub fn dispatch(&mut self, msg: A::Msg) -> Result<Vec<Patch>, Runaway> {
        self.run(VecDeque::from([msg]), 0)
    }

    fn run(
        &mut self,
        mut queue: VecDeque<A::Msg>,
        mut handled: usize,
    ) -> Result<Vec<Patch>, Runaway> {
        while let Some(next) = queue.pop_front() {
            if handled == MAX_MESSAGES {
                return Err(Runaway);
            }
            handled += 1;
            let mut outbox = Outbox { queued: Vec::new() };
            A::update(&mut self.state, next, &mut outbox);
            queue.extend(outbox.queued);
        }
        let view = A::view(&self.state);
        let patches = diff(&self.shown, &view);
        self.shown = view;
        Ok(patches)
    }

    /// Handles the event an element named. `None` when the app knows no
    /// such message, which changes nothing.
    pub fn event(&mut self, name: &str) -> Option<Result<Vec<Patch>, Runaway>> {
        let msg = A::message(name)?;
        Some(self.dispatch(msg))
    }

    /// Deliver an event to a node in the shown tree, then to its ancestors.
    /// The root is `[]`; each step counts every child, including text.
    /// An invalid target or a path without listeners leaves the view alone.
    pub fn event_at(&mut self, path: &[usize], event: Event<'_>) -> EventResult {
        let mut control = Control::default();
        let patches = self.bubble(path, event, &mut control);
        EventResult { control, patches }
    }

    /// Delivers an event with asynchronous handlers. The returned future
    /// completes after every handler and follow-up message has run and the
    /// patches have been computed. Use `event_at` for synchronous dispatch.
    pub async fn event_at_async(&mut self, path: &[usize], event: Event<'_>) -> EventResult {
        let mut control = Control::default();
        let patches = self.bubble_async(path, event, &mut control).await;
        EventResult { control, patches }
    }

    fn bubble(
        &mut self,
        path: &[usize],
        event: Event<'_>,
        control: &mut Control,
    ) -> Result<Vec<Patch>, Runaway> {
        let mut outbox = Outbox { queued: Vec::new() };
        let mut handled = 0;
        for name in event.handlers(&self.shown, path).into_iter().rev() {
            if handled == MAX_MESSAGES {
                return Err(Runaway);
            }
            handled += 1;
            A::on_event(&mut self.state, name, event, control, &mut outbox);
            if control.propagation_stopped() {
                break;
            }
        }
        if handled == 0 {
            return Ok(Vec::new());
        }
        // Follow-ups share the dispatch budget. One diff covers all writes.
        self.run(outbox.queued.into(), handled)
    }

    async fn bubble_async(
        &mut self,
        path: &[usize],
        event: Event<'_>,
        control: &mut Control,
    ) -> Result<Vec<Patch>, Runaway> {
        let mut outbox = Outbox { queued: Vec::new() };
        let mut handled = 0;
        let mut handlers = event.handlers(&self.shown, path);
        handlers.reverse();
        for name in handlers {
            if handled == MAX_MESSAGES {
                return Err(Runaway);
            }
            handled += 1;
            A::on_event_async(&mut self.state, name, event, control, &mut outbox).await;
            let stopped = control.propagation_stopped();
            if stopped {
                break;
            }
        }
        if handled == 0 {
            return Ok(Vec::new());
        }
        // As in synchronous dispatch, follow-ups share the budget and one
        // diff covers all writes after the asynchronous handlers finish.
        self.run(VecDeque::from(outbox.queued), handled)
    }
}
