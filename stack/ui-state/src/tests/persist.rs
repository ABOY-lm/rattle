// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

use crate::globals::{Global, Globals};
use crate::persist::{Folder, Memory, Saved, Storage, data_folder, persistent};
use crate::reactive::Reactive;
use std::cell::{Cell, RefCell};
use std::ffi::OsString;
use std::fs;
use std::io::{self, ErrorKind};
use std::path::{Path, PathBuf};
use std::rc::Rc;

/// A folder of this test's own that does not exist yet.
fn folder(name: &str) -> PathBuf {
    let path = std::env::temp_dir().join(format!("ui-state-persist-{}-{name}", std::process::id()));
    let _ = fs::remove_dir_all(&path);
    path
}

/// The text of each save, in order. Fails while `broken`.
#[derive(Default)]
struct Journal {
    saves: RefCell<Vec<String>>,
    broken: Cell<bool>,
}

impl Storage for Journal {
    fn load(&self, _: &str) -> io::Result<Option<String>> {
        Ok(self.saves.borrow().last().cloned())
    }
    fn save(&self, _: &str, text: &str) -> io::Result<()> {
        if self.broken.get() {
            return Err(ErrorKind::StorageFull.into());
        }
        self.saves.borrow_mut().push(text.into());
        Ok(())
    }
}

#[test]
fn a_value_saved_in_one_run_is_there_in_the_next() {
    let path = folder("runs");
    for (before, after) in [("light", "dark"), ("dark", "two\nlines, \u{e9} \u{1f600}"), ("two\nlines, \u{e9} \u{1f600}", ""), ("", "x")] {
        // A new graph and a new `Folder` each time, as in a new process.
        let mut ui = Reactive::new();
        let theme = persistent(&mut ui, Rc::new(Folder::new(&path)), "theme", || "light".to_string());
        assert_eq!(ui.peek(theme.signal).unwrap(), before);
        ui.set(theme.signal, after.into()).unwrap();
        ui.after_apply().unwrap();
        assert!(theme.take_error().is_none());
    }
    let left: Vec<_> = fs::read_dir(&path).unwrap().map(|e| e.unwrap().file_name()).collect();
    assert_eq!(left, ["key-theme"], "a save left another file behind");
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let mode = fs::metadata(path.join("key-theme")).unwrap().permissions().mode();
        assert_eq!(mode & 0o077, 0, "another user can read the value");
    }
    fs::remove_dir_all(&path).unwrap();
}

#[test]
fn only_a_change_is_saved_and_once_for_each_view() {
    let store = Rc::new(Journal::default());
    let mut ui = Reactive::new();
    let count = persistent(&mut ui, store.clone(), "count", || 1i64);
    ui.after_apply().unwrap();
    assert!(store.saves.borrow().is_empty(), "the first value was saved with no change");
    for n in [2, 3, 4] {
        ui.set(count.signal, n).unwrap();
    }
    ui.after_apply().unwrap();
    ui.after_apply().unwrap();
    assert_eq!(*store.saves.borrow(), ["4"]);
    // Changed and changed back before the view: nothing to save.
    ui.set(count.signal, 5).unwrap();
    ui.set(count.signal, 4).unwrap();
    ui.after_apply().unwrap();
    assert_eq!(*store.saves.borrow(), ["4"]);
    assert!(ui.remove_effect(count.saver));
    ui.set(count.signal, 6).unwrap();
    ui.after_apply().unwrap();
    assert_eq!(*store.saves.borrow(), ["4"]);
}

#[test]
fn a_text_that_cannot_be_read_gives_the_first_value_and_stays_until_a_change() {
    let path = folder("damaged");
    fs::create_dir_all(&path).unwrap();
    for damaged in [&b"twelve"[..], b"", b"12\0", b"\xff\xfe"] {
        fs::write(path.join("key-count"), damaged).unwrap();
        let mut ui = Reactive::new();
        let count = persistent(&mut ui, Rc::new(Folder::new(&path)), "count", || 7i64);
        assert_eq!(ui.peek(count.signal), Some(&7));
        assert_eq!(count.take_error().unwrap().kind(), ErrorKind::InvalidData);
        assert!(count.take_error().is_none(), "one failure was told twice");
        ui.after_apply().unwrap();
        assert_eq!(fs::read(path.join("key-count")).unwrap(), damaged);
        ui.set(count.signal, 8).unwrap();
        ui.after_apply().unwrap();
        assert_eq!(fs::read(path.join("key-count")).unwrap(), b"8");
    }
    fs::remove_dir_all(&path).unwrap();
}

#[test]
fn a_failed_save_is_reported_and_tried_again_on_the_next_change() {
    let store = Rc::new(Journal::default());
    let mut ui = Reactive::new();
    let count = persistent(&mut ui, store.clone(), "count", || 1i64);
    store.broken.set(true);
    ui.set(count.signal, 2).unwrap();
    ui.after_apply().unwrap();
    assert_eq!(count.take_error().unwrap().kind(), ErrorKind::StorageFull);
    assert_eq!(ui.peek(count.signal), Some(&2), "the signal lost its value");
    store.broken.set(false);
    ui.set(count.signal, 1).unwrap();
    ui.after_apply().unwrap();
    assert!(store.saves.borrow().is_empty(), "the value that is already stored was saved");
    ui.set(count.signal, 2).unwrap();
    ui.after_apply().unwrap();
    assert_eq!(*store.saves.borrow(), ["2"]);
}

#[test]
fn a_save_that_cannot_finish_leaves_no_file_behind() {
    let path = folder("unfinished");
    // A folder where the key's file would go: the last step, the rename, fails.
    fs::create_dir_all(path.join("key-count/inside")).unwrap();
    assert!(Folder::new(&path).save("count", "2").is_err());
    let left: Vec<_> = fs::read_dir(&path).unwrap().map(|e| e.unwrap().file_name()).collect();
    assert_eq!(left, ["key-count"]);
    fs::remove_dir_all(&path).unwrap();
}

#[test]
fn every_key_has_a_file_of_its_own_inside_the_folder() {
    let path = folder("keys");
    let store = Folder::new(&path);
    let keys = ["", ".", "..", "../out", "/out", "a/b", "a\\b", "a:b", "a", "A", "%41", "a b", "con", "\u{e9}", "a\0b"];
    for key in keys {
        store.save(key, &format!("for {key:?}")).unwrap();
    }
    for key in keys {
        assert_eq!(store.load(key).unwrap(), Some(format!("for {key:?}")), "{key:?}");
    }
    let mut names: Vec<String> = fs::read_dir(&path).unwrap().map(|e| e.unwrap().file_name().into_string().unwrap()).collect();
    assert_eq!(names.len(), keys.len());
    names.iter_mut().for_each(|name| *name = name.to_lowercase());
    names.sort();
    names.dedup();
    assert_eq!(names.len(), keys.len(), "two keys differ only in case");
    assert_eq!(store.load("never saved").unwrap(), None);
    fs::remove_dir_all(&path).unwrap();
}

#[test]
fn an_apps_folder_is_the_systems_and_its_name_cannot_leave_it() {
    let at = |os: &str, id: &str, vars: &[(&str, &str)]| {
        data_folder(os, id, |name| vars.iter().find(|(n, _)| *n == name).map(|(_, v)| OsString::from(v)))
    };
    let home = ("HOME", "/home/me");
    let is = |path: &str| Some(Path::new(path).to_path_buf());
    assert_eq!(at("macos", "org.shop", &[home]), is("/home/me/Library/Application Support/org.shop"));
    assert_eq!(at("windows", "org.shop", &[home, ("APPDATA", "/roaming")]), is("/roaming/org.shop"));
    assert_eq!(at("linux", "org.shop", &[home]), is("/home/me/.local/share/org.shop"));
    assert_eq!(at("linux", "org.shop", &[home, ("XDG_DATA_HOME", "/data")]), is("/data/org.shop"));
    assert_eq!(at("linux", "org.shop", &[home, ("XDG_DATA_HOME", "data")]), is("/home/me/.local/share/org.shop"));
    assert_eq!(at("macos", "org.shop", &[]), None);
    assert_eq!(at("macos", "org.shop", &[("HOME", "")]), None);
    for id in ["", ".", "..", "../x", "a/b", "a\\b", ".hidden", "a b", "c:"] {
        assert_eq!(at("macos", id, &[home]), None, "{id:?} was taken");
    }
}

#[test]
fn a_plain_value_reads_back_as_itself() {
    fn same<T: Saved + PartialEq + std::fmt::Debug>(values: &[T]) {
        for value in values {
            assert_eq!(T::from_text(&value.to_text()).as_ref(), Some(value));
        }
    }
    same(&[i64::MIN, -1, 0, i64::MAX]);
    same(&[u64::MAX, 0]);
    same(&[0.1, -0.0, f64::MAX, f64::MIN_POSITIVE, f64::INFINITY]);
    same(&[true, false]);
    same(&['a', '\n', '\u{1f600}']);
    same(&[String::new(), " \r\n ".into()]);
}

thread_local! {
    static DISK: Rc<Memory> = Rc::default();
}
static VOLUME: Global<i64> = Global::memo(|app| {
    let disk = DISK.with(Rc::clone);
    Ok(persistent(app.reactive(), disk, "volume", || 50).signal)
});

#[test]
fn a_global_can_be_a_saved_signal() {
    let mut first = Globals::new();
    assert_eq!(first.get(&VOLUME), Ok(&50));
    first.set(&VOLUME, 70).unwrap();
    first.reactive().after_apply().unwrap();
    assert_eq!(Globals::new().get(&VOLUME), Ok(&70));
}
