# ui-terminal

Shows a [`ui-state`](../ui-state/README.md) app in a terminal ([#885](https://github.com/openrattleorg/rattle/issues/885)). The app is the same one that runs in a browser: its view is an element tree, and keys, mouse and pastes reach it as the same events.

| File | Owns |
|---|---|
| [`src/session.rs`](src/session.rs) | Focus, the caret, scrolling, and what a key or a click does to a control unless the app prevents it |
| [`src/layout.rs`](src/layout.rs) | Element tree to rows of cells: blocks, wrapped text, lists, tables, flex rows and columns, boxes, controls |
| [`src/paint.rs`](src/paint.rs) | The bytes that change one frame into the next: only rows that look different are sent |
| [`src/keys.rs`](src/keys.rs) | What a terminal sends, as keys, mouse events and pastes |
| [`src/fields.rs`](src/fields.rs) | What a person typed or picked, and the keys that edit text |
| [`src/follow.rs`](src/follow.rs) | Where an element is after the app changed the page, so focus and typed text stay on it |
| [`src/style.rs`](src/style.rs) | The part of an element's own `style` that a terminal can show |
| [`src/width.rs`](src/width.rs) | Which characters take two cells or none (Unicode 17) |
| [`src/screen.rs`](src/screen.rs) | The terminal itself: the only file that reads or writes it |
| [`src/main.rs`](src/main.rs) | A task list to try it with |

## Example

```rust
let mut session: Session<Tasks> = Session::new(State::default(), 80, 24);
ui_terminal::run(&mut session, |session| Ok(true))?;
```

The closure runs before each frame, about ten times a second or more: call `session.send(message)` there for timers and for work done on other threads, and return false to stop. `Session` never touches the terminal, so a test can give it `Input`s and read `session.frame().text()`.

To try the task list: `STACK_OUT=/tmp/ui stack/test.sh ui-terminal && /tmp/ui/ui_terminal`.

## Keys

Tab and Shift+Tab move focus, Enter and Space press a button, Space checks a box, arrows pick a radio button or an option and move the caret, and Enter in a field submits its form. Keys that the focused element has no use for scroll. Ctrl+C closes the session. An app can prevent each of these in `keydown`, as in a browser. `session::SUPPORTED` lists the events that are sent.

## What it does not do

- Read style sheets or classes: only an element's own `style`, and of that `display`, flex direction and grow, `gap`, `padding`, vertical `margin`, `border`, `width`, colors and text styles. A cell counts as 8 by 16 pixels.
- Merge table cells, scroll a part of the page, or keep focus inside an open dialog.
- Validate fields, or limit what can be typed by an input's type. Dates, numbers and ranges are typed as text. A `select` holds one option, and a file can't be picked.
- Follow links or send forms to a server: the app handles the click or the submit.
- Send key releases, mouse moves, or a `keydown` that says Shift was held with a plain key.
- Speak to a screen reader, other than by the text on the screen.
- Run on Windows, or without the `stty` program: `run` returns an error. Ctrl+Z does not suspend it. A process that is killed leaves the terminal as it was during the session; `reset` repairs it.

## Tests

`stack/test.sh ui-terminal` runs the unit tests. They compare followed paths with what `ui::diff` does to random trees, lay out random trees and check that no row is too wide and no control character is left, and show painted frames on a small terminal model that disagrees about wide characters. `stack/controls.py ui-terminal` breaks each behaviour on purpose and checks that exactly its test fails. `stack/ui-terminal/test.py PROGRAM` uses the task list in a real pseudo-terminal; CI does not run it.
