//! Portals: children drawn in another place of the page than their parent,
//! for a dialog or a menu that a parent's `overflow` or `z-index` would cut.
//!
//! Owns: the node that stands for a portal. Never absorbs: the page; the
//! browser renderer (`stack/ui-web/src/ui.js`) puts the children in place.
//! For everything else a portal is an ordinary node with ordinary children:
//! diffs, keys, state and events (a click in a dialog reaches the handlers of
//! the component that opened it) follow the tree, not the page.

use crate::element::{BuildError, Element, Node};

/// The tag of a portal in the tree and in the page.
pub const TAG: &str = "ui-portal";

/// Draws `children` at the end of the first element of the page that the CSS
/// selector `to` finds: `"body"`, `"#dialogs"`. That element must be outside
/// the app, or the app's own host. In HTML made on a server the children stay
/// where the portal is, so a page without scripts still shows them.
pub fn portal(to: &str, children: impl IntoIterator<Item = Element>) -> Result<Node, BuildError> {
    // Neither the empty node left behind nor the wrapper makes a box.
    Node::new(TAG)?.attr("to", to)?.attr("style", "display:contents")?.with_children(children)
}
