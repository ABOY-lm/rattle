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

    def test_the_tree_has_none(self):
        self.assertEqual(free_ports.main([]), 0)


if __name__ == "__main__":
    unittest.main()
