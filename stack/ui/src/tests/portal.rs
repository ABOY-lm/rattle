use crate::diff::{Patch, apply, diff};
use crate::element::{BuildError, Element, Node};
use crate::portal::portal;
use crate::render::render_to_string;

fn page(to: &str, words: &[&str]) -> Element {
    let rows = words.iter().map(|word| {
        Element::node(Node::new("p").unwrap().key(word).child(Element::text(word)).unwrap())
    });
    let button = Element::node(Node::new("button").unwrap());
    let portal = Element::node(portal(to, rows).unwrap());
    Element::node(Node::new("main").unwrap().with_children([button, portal]).unwrap())
}

#[test]
fn a_server_draws_a_portals_children_where_the_portal_is() {
    assert_eq!(
        render_to_string(&page("#a > b", &["hi"])),
        r##"<main><button></button><ui-portal to="#a &gt; b" style="display:contents"><p>hi</p></ui-portal></main>"##
    );
}

#[test]
fn a_change_in_a_portal_is_a_patch_at_its_place_in_the_tree() {
    let (mut old, new) = (page("body", &["a", "b"]), page("body", &["b", "a", "c"]));
    let patches = diff(&old, &new);
    assert!(patches.iter().any(|patch| matches!(patch, Patch::Insert { path, .. } if path == &[1])), "{patches:?}");
    apply(&mut old, &patches).unwrap();
    assert_eq!(old, new);
    let moved = diff(&page("body", &["a"]), &page("#menu", &["a"]));
    assert!(matches!(moved.as_slice(), [Patch::SetAttrs { path, .. }] if path == &[1]), "only the target: {moved:?}");
}

#[test]
fn a_portals_children_follow_the_rules_of_any_node() {
    let row = || Element::node(Node::new("p").unwrap().key("a"));
    assert_eq!(portal("body", [row(), row()]).err(), Some(BuildError::DuplicateKey("a".into())));
}
