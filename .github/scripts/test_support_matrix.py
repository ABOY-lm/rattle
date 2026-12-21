from pathlib import Path
import re
import unittest

import support_matrix as sm

LEGEND = {"yes": ["Y", "Works"], "plan": ["P", "Planned"]}


def data(cells):
    return {"legend": LEGEND, "grids": [{"id": "g", "title": "T", "columns": ["A", "B"],
                                         "rows": [{"capability": "Runs", "cells": cells}]}]}


class SupportMatrix(unittest.TestCase):
    def test_the_page_and_the_readme_both_get_text_tables(self):
        d = data([["yes", "native", 15, "4 of 8 features"], ["plan", "", 0, "0 of 8 features"]])
        md, page = sm.render(d, "md"), sm.render(d, "html")
        # The README's table is on its side: one row per platform, the count
        # full size and the unit, the note and the issue small after it.
        self.assertIn("| | Runs |\n|---|---|\n"
                      "| **A** | Y 4&nbsp;of&nbsp;8 <sub>features · native · [#15]</sub> |\n"
                      "| **B** | P 0&nbsp;of&nbsp;8 <sub>features</sub> |", md)
        self.assertIn("\n[#15]: https://github.com/openrattleorg/rattle/issues/15\n", md)
        self.assertNotIn("<details", md)  # nothing folded away behind a click
        wide = ('<td class="s-yes" data-label="A"><a href="https://github.com/openrattleorg/rattle/issues/15">'
                'Y 4 of 8 features, native</a></td><td class="s-plan" data-label="B">P 0 of 8 features</td>')
        self.assertIn(wide, page)
        self.assertIn('<tr><th scope="row">A</th><td class="s-yes"><a href="https://github.com/openrattleorg/rattle/issues/15">'
                      "Y 4 of 8 features, native</a></td></tr>", page)

    def test_no_table_is_a_picture(self):
        # The owner (22 Dec 2026): "why are you using screenshot on the
        # website and github page, instead of text, for the table?" A grid
        # drawn as an SVG cannot be selected, searched or read aloud, and on
        # a phone GitHub shrank it to a quarter of its size.
        d = data([["yes", "native", 15, "4 of 8 features"], ["plan", "", 0, "0 of 8 features"]])
        for fmt in ("md", "html"):
            out = sm.render(d, fmt)
            for mark in ("<img", "<svg", ".svg", ".png", "<picture", "<canvas"):
                self.assertNotIn(mark, out, fmt)
        self.assertFalse(hasattr(sm, "render_svg"))
        root = Path(__file__).resolve().parents[2]
        if not (root / "site" / "index.html").is_file():
            self.skipTest("a copy of .github alone (ci_controls); the checkout's CI runs this")
        self.assertEqual(sorted(p.name for p in (root / "site").glob("support*")), ["support.json"])
        for rel in ("README.md", "site/index.html"):
            text = (root / rel).read_text(encoding="utf-8")
            block = text[text.index(sm.START):text.index(sm.END)]
            self.assertNotRegex(block, r"<img|<svg|\.svg|<picture|<canvas", rel)
            self.assertIn("|---|" if rel == "README.md" else "<table", block)

    def test_a_readme_table_fits_a_phone(self):
        # GitHub's styles cannot be changed, and its phone page leaves a table
        # about 320px with 13px of padding each side of a cell: a table with
        # more than two capabilities beside the platform scrolls sideways
        # (measured in a phone render of github.com, 22 Dec 2026). So a grid
        # with more is split, and one long word never sets a column's width.
        self.assertLessEqual(sm.ACROSS, 2)
        d = data([["yes", "", 0, "1 of 2 features"], ["plan", "", 0, "0 of 2 checks"]])
        d["grids"][0]["columns"] = ["Web (WebAssembly)", "B"]
        d["grids"][0]["rows"] += [{"capability": f"Cap {n}", "cells": d["grids"][0]["rows"][0]["cells"]} for n in "234"]
        md = sm.render(d, "md")
        heads = [line for line in md.splitlines() if line.startswith("| | ")]
        self.assertEqual(heads, ["| | Runs | Cap 2 |", "| | Cap 3 | Cap 4 |"])
        self.assertIn("| **Web**<br><sub>(WebAssembly)</sub> | Y 1&nbsp;of&nbsp;2 <sub>features</sub> |", md)
        self.assertIn("| **B** | P 0&nbsp;of&nbsp;2 <sub>checks</sub> |", md)
        for line in md.splitlines():
            if line.startswith("|"):
                self.assertLessEqual(line.count(" | ") + 1, sm.ACROSS + 1, line)
        # every cell of the grid is in the narrow tables, once
        self.assertEqual(md.count("&nbsp;of&nbsp;"), 8)
        page = sm.render(d, "html")
        self.assertEqual(page.count('<div class="scroll wide">'), 1)
        self.assertEqual(page.count('<div class="scroll narrow">'), 2)
        self.assertEqual(page.count("<td"), 16)

    def test_a_row_with_the_wrong_width_or_an_unknown_status_is_refused(self):
        with self.assertRaises(ValueError):
            sm.render(data([["yes", "", 0, "1 of 1 features"]]), "md")
        with self.assertRaises(ValueError):
            sm.render(data([["yes", "", 0, "1 of 1 features"], ["maybe", "", 0, "0 of 1 features"]]), "html")

    def test_a_checklist_cell_counts_its_areas_open_rows(self):
        d = data([["checklist", "backend", 69], ["checklist", "cloud", 70]])
        d["legend"] = {"yes": ["Y", "Works"], "dev": ["D", "Dev"], "plan": ["P", "Planned"]}
        rows = [{"area": "backend", "openrattle": "Yes"}, {"area": "backend", "openrattle": "No"},
                {"area": "backend", "openrattle": "Owner don't need it"}, {"area": "cloud", "openrattle": "No"}]
        cells = sm.from_checklist(d, rows)["grids"][0]["rows"][0]["cells"]
        self.assertEqual(cells, [["dev", "", 69, "2 of 3 features"], ["plan", "", 70, "0 of 1 features"]])
        rows[1]["openrattle"] = "Yes"
        cells = sm.from_checklist(d, rows)["grids"][0]["rows"][0]["cells"]
        self.assertEqual(cells[0], ["yes", "", 69, "3 of 3 features"])
        with self.assertRaises(ValueError):
            sm.from_checklist(data([["checklist", "nowhere", 1], ["yes", "", 0, {"areas": ["backend"]}]]), rows)

    def test_every_cell_shows_n_of_m_and_m_grows_with_the_checklist(self):
        # The owner: every cell shows its progress as "182 of 520", and the
        # 520 grows when rows are added. A platform cell counts its areas'
        # rows done only where Rattle runs there (status yes).
        rows = [{"id": "a", "area": "proofs", "openrattle": "Yes"},
                {"id": "b", "area": "proofs", "openrattle": "No"}]
        d = data([["yes", "native", 1, {"areas": ["proofs"]}], ["plan", "", 2, {"areas": ["proofs"]}]])
        d["grids"][0]["rows"].append({"capability": "CI", "checks": ["build", "test", "lint"],
                                       "cells": [["yes", "", 3, {"checks": ["build", "test"]}],
                                                 ["plan", "", 4, {"rows": ["a", "b"]}]]})
        grid = sm.from_checklist(d, rows)["grids"][0]["rows"]
        self.assertEqual([c[3] for c in grid[0]["cells"]], ["1 of 2 features", "0 of 2 features"])
        self.assertEqual([c[3] for c in grid[1]["cells"]], ["2 of 3 checks", "1 of 2 features"])
        rows.append({"id": "c", "area": "proofs", "openrattle": "No"})
        grid = sm.from_checklist(d, rows)["grids"][0]["rows"]
        self.assertEqual(grid[0]["cells"][0][3], "1 of 3 features")
        for bad in ([["yes", "", 0]], [["yes", "", 0, {"rows": ["zz"]}]],
                    [["yes", "", 0, {"areas": ["nowhere"]}]]):
            with self.assertRaises(ValueError):
                sm.from_checklist(data(bad), rows)

    def test_the_published_grid_has_a_count_in_every_cell_and_no_proof_level_codes(self):
        if not (Path(__file__).resolve().parents[2] / "site" / "index.html").is_file():
            self.skipTest("a copy of .github alone (ci_controls); the checkout's CI runs this")
        # "dont just write a2 etc in the cell": the A1-A3 codes stay in the
        # roadmap, never as a cell's words.
        root = Path(__file__).resolve().parents[2]
        page = (root / "site" / "index.html").read_text()
        block = page[page.index(sm.START):page.index(sm.END)]
        cells = re.findall(r"<td[^>]*>(.*?)</td>", block)
        self.assertTrue(cells)
        for cell in cells:
            words = re.sub(r"<[^>]+>", "", cell)
            self.assertRegex(words, rf"\d+ of \d+ (features|checks)|^🔴 {sm.NOT_PLANNED}")
            self.assertNotRegex(words, r"\bA[1-3]\b")

    def test_a_not_planned_cell_says_so_and_counts_nothing(self):
        d = data([["no", "compile on a computer", 0], ["yes", "", 0, {"areas": ["backend"]}]])
        d["legend"] = {**LEGEND, "no": ["🔴", "Not planned"]}
        cells = sm.from_checklist(d, [{"area": "backend", "openrattle": "Yes"}])["grids"][0]["rows"][0]["cells"]
        self.assertEqual(cells[0], ["no", "compile on a computer", 0, "Not planned"])
        self.assertIn("🔴 Not planned, compile on a computer", sm.render(sm.from_checklist(d, [{"area": "backend", "openrattle": "Yes"}]), "html"))

    def test_splice_keeps_text_outside_the_markers(self):
        out = sm.splice(f"a {sm.START}old{sm.END} b", f"{sm.START}new{sm.END}")
        self.assertEqual(out, f"a {sm.START}new{sm.END} b")

    def test_the_site_table_stays_a_grid_on_a_phone(self):
        if not (Path(__file__).resolve().parents[2] / "site" / "index.html").is_file():
            self.skipTest("a copy of .github alone (ci_controls); the checkout's CI runs this")
        # The owner wants the support tables as a row-and-column grid at
        # every width, never stacked cards, never words split letter by
        # letter, and (22 Dec 2026) never text so small that it reads as a
        # screenshot: the first phone grid was the desktop one at 1.5vw,
        # under 6px on a 390px screen.
        css = (Path(__file__).resolve().parents[2] / "site" / "style.css").read_text()
        support = "\n".join(line for line in css.splitlines() if "table.support" in line)
        self.assertNotIn("display:", support)  # a table stays a table
        self.assertNotIn("attr(data-label)", css)
        self.assertNotIn("anywhere", support)
        self.assertNotIn("break-all", css)
        self.assertNotRegex(support, r"font-size: [\d.]+vw")  # never a size that follows the width down to nothing
        # Each grid is on the page twice and exactly one copy shows: the wide
        # one by default, the narrow tables on a phone.
        phone = css[css.index("@media (max-width: 960px)"):]
        phone = phone[:phone.index("\n}\n")]
        before = css[:css.index("@media (max-width: 960px)")]
        self.assertIn(".scroll.narrow { display: none; }", before)
        self.assertNotIn(".scroll.wide { display: none; }", before)
        self.assertIn(".scroll.wide { display: none; }", phone)
        self.assertIn(".scroll.narrow { display: block;", phone)
        # On a phone the text has a fixed size a person can read, and the
        # header cells follow it (the generic 14px spaced-out th rule split
        # "COMPILER" into "COM PILE R").
        size = re.search(r"\.narrow table\.support \{[^}]*font-size: (\d+)px;", phone)
        self.assertTrue(size, phone)
        self.assertGreaterEqual(int(size.group(1)), 13)
        self.assertIn("font-size: 1em; letter-spacing: 0", phone)
        floor = re.search(r"table\.support \{[^}]*font-size: clamp\((\d+)px,", before)
        self.assertGreaterEqual(int(floor.group(1)), 11)


if __name__ == "__main__":
    unittest.main()
