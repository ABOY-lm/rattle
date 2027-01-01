# regex

Regular expressions. A search takes time linear in the text, whatever the pattern, so a pattern from a stranger can't make it hang.

```rust
let version = Regex::new("v[0-9]+(?:[.][0-9]+)*")?;
let text = "since v1.20, June";
let found = version.find(text).unwrap();
assert_eq!(&text[found.start..found.end], "v1.20");
assert!(!version.is_match("no number"));
```

| Written | Matches |
|---|---|
| `a`, `日` | This character |
| `.` | Any character except a line feed |
| `[a-z_]`, `[^a-z_]` | One of these characters, or any other, a line feed too. A `-` stands first or last, or after a `\` |
| `ab`, `a\|b` | One after the other; the first if it fits, or else the second |
| `(ab)`, `(?:ab)` | The same as `ab`, as one part |
| `a*`, `a+`, `a?` | Any number, at least one, or at most one; as many as possible |
| `a{2}`, `a{2,}`, `a{2,5}` | This many |
| `a*?`, `a{2,5}?` and so on | The same, as few as possible |
| `^`, `$` | The start and the end of the whole text, not of a line |
| `\n`, `\r`, `\t`, `\v`, `\f`, `\x41`, `\x{1F600}`, `\u{1F600}` | A character by name or number |
| `\.`, `\\`, `\[` and so on | This punctuation mark |

- **Which match:** `find` gives the match that starts first. Of several that start there it gives the one that prefers the earlier alternative and the longer or shorter repetition, as in Perl. `is_match` may stop earlier.
- **Rounds that read nothing:** a way that comes back to the same point of the pattern without having read anything is dropped. So `(?:a*)*` ends. Where the part that is repeated can match nothing, as in `(?:a*|b+)*` or `(?:a||b)*`, the match can therefore be longer or shorter than Perl's.
- **How it stays linear:** all ways through a pattern advance together, one character at a time. Two ways that are at the same point of the pattern go on alike, so one of them is dropped. The work for each character is at most a small multiple of the steps of the pattern.
- **Limits:** `Regex::new` takes patterns of up to 10 000 steps (`MAX_STEPS`), and a repetition such as `a{100}` counts 100 times. `Regex::with_steps` sets another limit. Groups nest up to 200 deep.
- **Refused**, with the place and the reason: everything that isn't in the table. References to what a group matched and looking ahead or behind stay out, because they can't be searched in linear time.
- **Not there yet:** what each group matched, all matches in a text, replacing and splitting, `\d`, `\w`, `\s`, `\b`, `\p{…}`, flags such as `(?i)`.

Nothing here is proved. The tests compare 24 000 random searches with a slow matcher that tries one way after the other, and count the steps of patterns that take such a matcher exponential time.

```sh
stack/test.sh regex
```
