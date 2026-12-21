use crate::i18n::Catalog;

fn catalog() -> Catalog {
    Catalog::new("en-US")
        .with("en", "title", "Welcome")
        .with("en-US", "save", "Save")
        .with("fr", "title", "Bienvenue")
        .with("fr-CA", "title", "Bienvenue au Canada")
        .with("fr", "empty", "")
}

#[test]
fn catalog_selects_exact_language_and_fallback_locales() {
    let catalog = catalog();
    assert_eq!(
        catalog.translate("fr-CA", "title"),
        Some("Bienvenue au Canada")
    );
    assert_eq!(catalog.translate("fr-FR", "title"), Some("Bienvenue"));
    assert_eq!(catalog.translate("fr-FR", "save"), Some("Save"));
    assert_eq!(catalog.translate("de-DE", "title"), Some("Welcome"));
    assert_eq!(catalog.translate("de-DE", "save"), Some("Save"));
    assert_eq!(catalog.translate("de-DE", "missing"), None);
    assert_eq!(catalog.translate("fr", "empty"), Some(""));
}

#[test]
fn catalog_normalizes_locale_names_and_replaces_messages() {
    let mut catalog = Catalog::new("EN_us").with("fr_CA", "title", "Bonjour");
    assert_eq!(catalog.translate("FR-ca", "title"), Some("Bonjour"));
    assert_eq!(
        catalog.insert("fr-CA", "title", "Salut"),
        Some("Bonjour".to_string())
    );
    assert_eq!(catalog.text("fr-CA", "title"), "Salut");
    assert_eq!(catalog.text("de", "missing"), "missing");
}
