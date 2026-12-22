// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Signals whose value is still there the next time the program runs.
//! Issue #1159.
//!
//! Owns: when a signal's value is loaded and saved (`persistent`), the text
//! it is saved as (`Saved`), where the text goes (`Storage`), and the storage
//! a program on a computer or phone uses (`Folder`). Never absorbs: tracking
//! reads and writes (`reactive`), or a browser's own storage, which a
//! renderer supplies as another `Storage`.
//!
//! The value is loaded once, when the signal is made. After that an effect
//! saves it, so writes between two views cost one save, of the last value.
//! Two signals made with one key do not follow each other: share the signal.
//!
//! ```ignore
//! let store = Rc::new(Folder::of_app("com.example.shop").ok_or("no home folder")?);
//! let volume = persistent(&mut ui, store, "volume", || 50i64);
//! ui.set(volume.signal, 70)?;
//! ui.after_apply()?; // saved: the next run starts at 70
//! ```

use std::cell::RefCell;
use std::collections::BTreeMap;
use std::ffi::OsString;
use std::fs::{self, OpenOptions};
use std::io::{self, ErrorKind, Write};
use std::path::{Path, PathBuf};
use std::rc::Rc;
use std::sync::atomic::{AtomicU64, Ordering};

use crate::reactive::{EffectId, Reactive};
use crate::signals::Signal;

/// A value that can be saved as text and read back.
///
/// `from_text(&v.to_text())` must give a value equal to `v`. `None` means the
/// text is not one of these values, such as one an older version wrote.
pub trait Saved: Sized {
    fn to_text(&self) -> String;
    fn from_text(text: &str) -> Option<Self>;
}

impl Saved for String {
    fn to_text(&self) -> String {
        self.clone()
    }
    fn from_text(text: &str) -> Option<Self> {
        Some(text.into())
    }
}

macro_rules! saved_as_displayed {
    ($($t:ty),*) => {$(
        impl Saved for $t {
            fn to_text(&self) -> String {
                self.to_string()
            }
            fn from_text(text: &str) -> Option<Self> {
                text.parse().ok()
            }
        }
    )*};
}
saved_as_displayed!(bool, char, i32, i64, u32, u64, usize, f32, f64);

/// Where saved values live, by key. Any string is a key.
pub trait Storage {
    /// The text last saved under `key`, or `None` if there is none.
    fn load(&self, key: &str) -> io::Result<Option<String>>;
    /// Replace the text under `key`. On an error the old text must stand.
    fn save(&self, key: &str, text: &str) -> io::Result<()>;
}

/// Values kept only as long as the program runs: for tests and previews.
#[derive(Default)]
pub struct Memory(RefCell<BTreeMap<String, String>>);

impl Storage for Memory {
    fn load(&self, key: &str) -> io::Result<Option<String>> {
        Ok(self.0.borrow().get(key).cloned())
    }
    fn save(&self, key: &str, text: &str) -> io::Result<()> {
        self.0.borrow_mut().insert(key.into(), text.into());
        Ok(())
    }
}

/// One file per key in one folder, made on the first save.
///
/// A save writes a new file beside the old one and renames it into place, so
/// a program stopped halfway leaves the old value whole. On Unix only the
/// user can read the files. They are not encrypted: a password belongs in the
/// system's keychain, not here.
pub struct Folder(PathBuf);

impl Folder {
    pub fn new(folder: impl Into<PathBuf>) -> Self {
        Folder(folder.into())
    }

    /// The folder this system keeps the data of the app `id` in, for this
    /// user. `None` if the system names no such folder or `id` is not a plain
    /// name (letters, digits, `.`, `-` and `_`, not starting with a dot).
    pub fn of_app(id: &str) -> Option<Self> {
        data_folder(std::env::consts::OS, id, |name| std::env::var_os(name)).map(Folder)
    }

    pub fn path(&self) -> &Path {
        &self.0
    }

    /// The file for `key`. Lowercase letters, digits, `-` and `_` stand for
    /// themselves and every other byte is `%` and two digits, so keys that
    /// differ only in case still differ where file names ignore it, and no key
    /// reaches outside the folder. `key-` keeps clear of names a system reserves.
    fn file(&self, key: &str) -> PathBuf {
        let mut name = String::from("key-");
        for byte in key.bytes() {
            if byte.is_ascii_lowercase() || byte.is_ascii_digit() || matches!(byte, b'-' | b'_') {
                name.push(byte as char);
            } else {
                name.push_str(&format!("%{byte:02x}"));
            }
        }
        self.0.join(name)
    }
}

/// `Folder::of_app` for the system named `os`, with `var` reading the
/// environment.
pub(crate) fn data_folder(os: &str, id: &str, var: impl Fn(&str) -> Option<OsString>) -> Option<PathBuf> {
    let plain = |c: char| c.is_ascii_alphanumeric() || matches!(c, '.' | '-' | '_');
    if id.is_empty() || id.starts_with('.') || !id.chars().all(plain) {
        return None;
    }
    // A relative path would depend on where the program was started.
    let folder = |name: &str| var(name).map(PathBuf::from).filter(|path| path.has_root());
    let base = match os {
        "macos" | "ios" => folder("HOME")?.join("Library/Application Support"),
        "windows" => folder("APPDATA")?,
        _ => match folder("XDG_DATA_HOME") {
            Some(data) => data,
            None => folder("HOME")?.join(".local/share"),
        },
    };
    Some(base.join(id))
}

impl Storage for Folder {
    fn load(&self, key: &str) -> io::Result<Option<String>> {
        match fs::read_to_string(self.file(key)) {
            Ok(text) => Ok(Some(text)),
            Err(e) if e.kind() == ErrorKind::NotFound => Ok(None),
            Err(e) => Err(e),
        }
    }

    fn save(&self, key: &str, text: &str) -> io::Result<()> {
        static NEXT: AtomicU64 = AtomicU64::new(0);
        fs::create_dir_all(&self.0)?;
        // No key's file starts with `new-`, and no two saves share one.
        let new = self.0.join(format!("new-{}-{}", std::process::id(), NEXT.fetch_add(1, Ordering::Relaxed)));
        let written = write_new(&new, text).and_then(|()| fs::rename(&new, self.file(key)));
        if written.is_err() {
            let _ = fs::remove_file(&new);
        }
        written
    }
}

fn write_new(path: &Path, text: &str) -> io::Result<()> {
    let mut options = OpenOptions::new();
    options.write(true).create(true).truncate(true);
    #[cfg(unix)]
    std::os::unix::fs::OpenOptionsExt::mode(&mut options, 0o600);
    let mut file = options.open(path)?;
    file.write_all(text.as_bytes())?;
    // Before the rename, or a power cut could leave the new name with no text.
    file.sync_all()
}

/// A signal that is saved, made by `persistent`.
pub struct Persistent {
    /// Read and write it like any other signal of the graph.
    pub signal: Signal,
    /// The effect that saves. `Reactive::remove_effect` stops the saving and
    /// leaves the signal and the saved value; dropping this does nothing.
    pub saver: EffectId,
    failed: Rc<RefCell<Option<io::Error>>>,
}

impl Persistent {
    /// The last load or save that failed since this was last asked. The
    /// signal works either way, so a program may show it or let it be.
    /// `InvalidData` from a load means the text was not a `T`.
    pub fn take_error(&self) -> Option<io::Error> {
        self.failed.borrow_mut().take()
    }
}

/// A signal that starts at the value saved under `key`, or at `first()` if
/// there is none that can be read, and is saved after each view in which it
/// changed (`Reactive::after_apply`).
///
/// Making it writes nothing, so a text that can't be read stays until the
/// signal changes. A save that fails is tried again on the next change.
pub fn persistent<T: Saved + PartialEq + 'static>(
    ui: &mut Reactive<T>,
    storage: Rc<dyn Storage>,
    key: &str,
    first: impl FnOnce() -> T,
) -> Persistent {
    let mut error = None;
    let loaded = match storage.load(key) {
        Ok(None) => None,
        Ok(Some(text)) => {
            let value = T::from_text(&text);
            if value.is_none() {
                error = Some(io::Error::new(ErrorKind::InvalidData, format!("the value saved as {key:?} can't be read")));
            }
            value
        }
        Err(e) => {
            error = Some(e);
            None
        }
    };
    let value = loaded.unwrap_or_else(first);
    let mut last = value.to_text();
    let signal = ui.signal(value);
    let failed = Rc::new(RefCell::new(error));
    let (key, report) = (key.to_string(), Rc::clone(&failed));
    let saver = ui.effect(move |cx| {
        let text = cx.read(signal)?.to_text();
        if text != last {
            match storage.save(&key, &text) {
                Ok(()) => last = text,
                Err(e) => *report.borrow_mut() = Some(e),
            }
        }
        None
    });
    Persistent { signal, saver, failed }
}
