use crate::i18n::Translations;
use crate::runtime::{App, Outbox, Runtime};
use crate::signals::Reader;
use ui::element::{Element, Node};
use ui::i18n::Catalog;
use ui::render::render_to_string;

fn catalog() -> Catalog {
    Catalog::new("en")
        .with("en", "title", "Welcome")
        .with("en", "save", "Save")
        .with("fr", "title", "Bienvenue")
        .with("fr-CA", "title", "Bienvenue au Canada")
}

#[test]
fn locale_reads_subscribe_and_wake_only_their_readers() {
    let mut messages = Translations::new(catalog(), "en");
    assert_eq!(messages.get("title"), Some("Welcome"));
    assert_eq!(messages.text("title"), "Welcome");
    assert_eq!(messages.read("title", 1), Some("Welcome"));
    assert_eq!(messages.read_text("title", 2), "Welcome");

    messages.set_locale("fr");
    assert_eq!(messages.take_woken(), [1, 2]);
    assert_eq!(messages.text("title"), "Bienvenue");
    assert_eq!(
        messages.text("save"),
        "Save",
        "a missing French message uses the fallback locale"
    );
    assert_eq!(messages.read_text("title", 1), "Bienvenue");
    assert_eq!(messages.read_text("title", 2), "Bienvenue");

    messages.set_locale("fr");
    assert!(
        messages.take_woken().is_empty(),
        "an equal locale wakes nobody"
    );
    messages.unsubscribe(1);
    messages.set_locale("en");
    assert_eq!(
        messages.take_woken(),
        [2],
        "only the remaining reader is woken"
    );
}

#[test]
fn locale_is_normalized_at_entry() {
    const READER: Reader = 1;
    let mut messages = Translations::new(catalog(), "EN_us");
    assert_eq!(messages.locale(), "en-us");
    assert_eq!(messages.text("title"), "Welcome");
    assert_eq!(messages.read_text("title", READER), "Welcome");

    messages.set_locale("EN_us");
    assert!(
        messages.take_woken().is_empty(),
        "equivalent locales wake nobody"
    );

    messages.set_locale("fr_CA");
    assert_eq!(messages.locale(), "fr-ca");
    assert_eq!(messages.take_woken(), [READER]);
    assert_eq!(messages.read_text("title", READER), "Bienvenue au Canada");
}

enum Msg {
    English,
    French,
    CanadianFrench,
    German,
}

struct Localized;

impl App for Localized {
    type State = Translations;
    type Msg = Msg;

    fn update(state: &mut Translations, msg: Msg, _: &mut Outbox<Msg>) {
        let locale = match msg {
            Msg::English => "en",
            Msg::French => "fr",
            Msg::CanadianFrench => "fr-CA",
            Msg::German => "de",
        };
        state.set_locale(locale);
    }

    fn view(state: &Translations) -> Element {
        // This app view is intentionally untracked; reactive reads are covered above.
        let title = Node::new("h1")
            .unwrap()
            .child(Element::text(state.text("title")))
            .unwrap();
        let save = Node::new("p")
            .unwrap()
            .child(Element::text(state.text("save")))
            .unwrap();
        let page = Node::new("div")
            .unwrap()
            .child(Element::node(title))
            .unwrap()
            .child(Element::node(save))
            .unwrap();
        Element::node(page)
    }

    fn message(name: &str) -> Option<Msg> {
        match name {
            "en" => Some(Msg::English),
            "fr" => Some(Msg::French),
            "ca" => Some(Msg::CanadianFrench),
            "de" => Some(Msg::German),
            _ => None,
        }
    }
}

#[test]
fn an_app_renders_translations_and_fallbacks_when_locale_changes() {
    let mut app = Runtime::<Localized>::new(Translations::new(catalog(), "en"));
    assert_eq!(
        render_to_string(app.shown()),
        "<div><h1>Welcome</h1><p>Save</p></div>"
    );
    for (event, expected) in [
        ("fr", "<div><h1>Bienvenue</h1><p>Save</p></div>"),
        ("ca", "<div><h1>Bienvenue au Canada</h1><p>Save</p></div>"),
        ("de", "<div><h1>Welcome</h1><p>Save</p></div>"),
        ("en", "<div><h1>Welcome</h1><p>Save</p></div>"),
    ] {
        app.event(event).unwrap().unwrap();
        assert_eq!(render_to_string(app.shown()), expected, "event {event}");
    }
}
