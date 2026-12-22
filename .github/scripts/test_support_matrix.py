from pathlib import Path
import json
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
        # The count is full size and the unit, the note and the issue small after it.
        self.assertIn("| | A | B |\n|---|---|---|\n"
                      "| **Runs** | Y 4&nbsp;of&nbsp;8 <sub>features · native · [#15]</sub> | P 0&nbsp;of&nbsp;8 <sub>features</sub> |", md)
        self.assertIn("\n[#15]: https://github.com/openrattleorg/rattle/issues/15\n", md)
        self.assertNotIn("<details", md)  # nothing folded away behind a click
        wide = ('<td class="s-yes" data-label="A"><a href="https://github.com/openrattleorg/rattle/issues/15">'
                'Y 4 of 8 features, native</a></td><td class="s-plan" data-label="B">P 0 of 8 features</td>')
        self.assertIn(wide, page)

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

    def test_each_grid_is_one_table_like_a_spreadsheet(self):
        # The owner, 22 Dec 2026: "why our website the table become bullet
        # point again, i want the excel like table". A grid had been split
        # into two-column tables for phones, which read as lists.
        d = data([["yes", "", 0, "1 of 2 features"], ["plan", "", 0, "0 of 2 checks"]])
        grid = d["grids"][0]
        grid["rows"] += [{"capability": f"Cap {n}", "cells": grid["rows"][0]["cells"]} for n in "234"]
        page = sm.render(d, "html")
        self.assertEqual(page.count("<table"), 1)
        self.assertEqual(page.count("<td"), 8)
        self.assertNotIn("narrow", page)
        md = sm.render(d, "md")
        self.assertEqual([x for x in md.splitlines() if x.startswith("| | ")], ["| | A | B |"])
        # more columns than GitHub's page holds: the same one table on its side
        grid["columns"] = ["Web (WebAssembly)"] + [f"P{n}" for n in range(sm.README_COLUMNS)]
        for row in grid["rows"]:
            row["cells"] = [["yes", "", 0, "1 of 2 features"]] * len(grid["columns"])
        md = sm.render(d, "md")
        self.assertEqual([x for x in md.splitlines() if x.startswith("| | ")], ["| | Runs | Cap 2 | Cap 3 | Cap 4 |"])
        self.assertIn("| **Web**<br><sub>(WebAssembly)</sub> | Y 1&nbsp;of&nbsp;2 <sub>features</sub> |", md)
        self.assertEqual(md.count("&nbsp;of&nbsp;"), 4 * len(grid["columns"]))

    def test_the_infra_grid_names_every_provider(self):
        root = Path(__file__).resolve().parents[2]
        if not (root / "site" / "support.json").is_file():
            self.skipTest("a copy of .github alone (ci_controls); the checkout's CI runs this")
        grids = {g["id"]: g for g in json.loads((root / "site" / "support.json").read_text(encoding="utf-8"))["grids"]}
        self.assertEqual(grids["infra"]["columns"],
                         ["Google Cloud", "AWS", "Azure", "Oracle Cloud", "Backblaze", "GitHub"])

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
        # The owner wants the support tables as one row-and-column grid at
        # every width, like a spreadsheet: never stacked cards, never split
        # into short lists, never words split letter by letter. Small text on
        # a phone is fine.
        root = Path(__file__).resolve().parents[2]
        css = (root / "site" / "style.css").read_text(encoding="utf-8")
        support = "\n".join(line for line in css.splitlines() if "table.support" in line)
        self.assertNotIn("display:", support)  # a table stays a table
        self.assertNotIn("attr(data-label)", css)
        self.assertNotIn("anywhere", support)
        self.assertNotIn("break-all", css)
        self.assertNotRegex(css, r"\.scroll[^{]*\{[^}]*display:")  # no copy hidden at some width
        page = (root / "site" / "index.html").read_text(encoding="utf-8")
        block = page[page.index(sm.START):page.index(sm.END)]
        grids = json.loads((root / "site" / "support.json").read_text(encoding="utf-8"))["grids"]
        self.assertEqual(block.count("<table"), len(grids))
        readme = (root / "README.md").read_text(encoding="utf-8")
        block = readme[readme.index(sm.START):readme.index(sm.END)]
        self.assertEqual(block.count("\n|---|"), len(grids))
        # On a phone the whole grid is the desktop one zoomed out, headers
        # included (the generic 14px spaced-out th rule split "COMPILER").
        phone = css[css.index("@media (max-width: 960px)"):]
        phone = phone[:phone.index("\n}\n")]
        self.assertRegex(phone, r"table\.support \{ font-size: [\d.]+vw; \}")
        self.assertIn("font-size: 1em; letter-spacing: 0", phone)


if __name__ == "__main__":
    unittest.main()
