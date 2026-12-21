"""free_ports.py refuses a port read from a dropped listener."""
import unittest

import free_ports


class FreePorts(unittest.TestCase):
    def test_a_port_from_a_dropped_listener_is_refused(self):
        text = 'let port = std::net::TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port();\n'
        self.assertEqual(len(free_ports.problems("a.rs", text)), 1)

    def test_a_tuple_address_is_refused_too(self):
        text = 'let p = TcpListener::bind(("127.0.0.1", 0)).unwrap().local_addr().unwrap().port();\n'
        self.assertEqual(len(free_ports.problems("a.rs", text)), 1)

    def test_a_question_mark_or_expect_chain_is_refused(self):
        for text in ('let p = TcpListener::bind("127.0.0.1:0")?.local_addr()?.port();\n',
                     'let p = TcpListener::bind("[::1]:0").expect("bind").local_addr().unwrap().port();\n'):
            self.assertEqual(len(free_ports.problems("a.rs", text)), 1, text)

    def test_wrapped_chain_reports_the_bind_line_only(self):
        call = 'TcpListener::bind("127.0.0.1:0")\n    .unwrap()\n    .local_addr().unwrap().port();'
        found = free_ports.problems("a.rs", "\nlet p = " + call)
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith("a.rs:2:"))
        for example in ["// free-port-probe: closed\n" + call, "/* " + call + " */",
                        "// " + call.replace("\n", ""), 'r#"' + call + '"#']:
            self.assertEqual(free_ports.problems("a.rs", example), [])

    def test_a_kept_listener_passes(self):
        text = ('let listener = TcpListener::bind("127.0.0.1:0").unwrap();\n'
                'let port = listener.local_addr().unwrap().port();\n')
        self.assertEqual(free_ports.problems("a.rs", text), [])

    def test_a_marked_probe_for_a_closed_port_passes(self):
        text = ('// free-port-probe: nothing listens\n'
                'let port = TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port();\n')
        self.assertEqual(free_ports.problems("a.rs", text), [])

    def test_rust_characters_before_a_bind_do_not_hide_it(self):
        call = 'TcpListener::bind("127.0.0.1:0").unwrap().local_addr();'
        for literal in ("'\"'", "b'\"'", r"""'\"'""", r"'\''", r"'\u{22}'", r"b'\x22'"):
            with self.subTest(literal=literal):
                text = f"let c = {literal};\n{call}"
                found = free_ports.problems("a.rs", text)
                self.assertEqual(len(found), 1)
                self.assertTrue(found[0].startswith("a.rs:2:"))

    def test_lifetimes_do_not_swallow_a_bind(self):
        text = """fn f<'a>(x: &'a str) {
            TcpListener::bind("127.0.0.1:0").unwrap().local_addr();
        }"""
        self.assertEqual(len(free_ports.problems("a.rs", text)), 1)

    def test_raw_strings_can_end_in_a_backslash(self):
        for raw in (r'r"C:\"', r'r##"C:\"##', r'br"C:\"', r'cr"C:\"'):
            with self.subTest(raw=raw):
                text = f'let path = {raw}; TcpListener::bind("127.0.0.1:0").unwrap().local_addr();'
                self.assertEqual(len(free_ports.problems("a.rs", text)), 1)

    def test_raw_string_prefix_must_not_be_part_of_an_identifier(self):
        text = ('identifierr#"ordinary"; TcpListener::bind("127.0.0.1:0").unwrap().local_addr(); '
                '"marker"#')
        self.assertEqual(len(free_ports.problems("a.rs", text)), 1)

    def test_only_newlines_separate_marker_lines(self):
        call = 'TcpListener::bind("127.0.0.1:0").unwrap().local_addr();'
        with self.subTest("marker on the previous line"):
            marked = "//\u2028\u2028 free-port-probe: closed\n" + call
            self.assertEqual(free_ports.problems("a.rs", marked), [])
        with self.subTest("marker two lines above"):
            unrelated = "//\u2028\u2028 free-port-probe: closed\n\n" + call
            found = free_ports.problems("a.rs", unrelated)
            self.assertEqual(len(found), 1)
            self.assertTrue(found[0].startswith("a.rs:3:"))

    def test_the_tree_has_none(self):
        self.assertEqual(free_ports.main([]), 0)


if __name__ == "__main__":
    unittest.main()
