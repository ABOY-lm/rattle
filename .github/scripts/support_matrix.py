"""Render the support grid from site/support.json into the site and the README.

One data file, two readers, both real text (selectable, searchable, read by
screen readers and cheap for an agent; never a picture). README.md gets
Markdown tables that fit GitHub's phone page, whose styles cannot be changed
and which leaves a table about 320px: platforms go down, at most ACROSS
capabilities go across, and a grid with more is split into several tables.
The web page gets each grid twice, and its style sheet shows one: the wide
grid on a wide screen, the same narrow tables on a phone. With --check it only reports drift, so CI fails when
someone edits one copy by hand.

Usage: support_matrix.py [--check]
"""
import html
import json
import sys
from pathlib import Path

import functionality_checklist

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "site/support.json"
ISSUES = "https://github.com/openrattleorg/rattle/issues/"
START, END = "<!-- support:start -->", "<!-- support:end -->"
TARGETS = {"site/index.html": "html", "README.md": "md"}
NOT_PLANNED = "Not planned"
# Capabilities across in one narrow table (the README's, and the web page's
# on a phone). GitHub pads every cell 13px a side
# and a phone leaves the table about 320px, so a third one scrolls sideways
# (measured in a phone render of github.com, 22 Dec 2026).
ACROSS = 2


def done_of(rows):
    """How many of the checklist rows are not open: Yes, or an owner ruling."""
    return sum(r.get("openrattle") != "No" for r in rows)


def progress(row, cell, rows):
    """The "N of M" a cell shows, from what its fourth element names.

    {"areas": [...]}: every checklist row of those areas; they count as done
    only where the cell's platform runs them (status yes), since a feature
    works on a platform only once Rattle does. {"rows": [ids]}: those
    checklist rows. {"checks": [...]}: the CI checks run there, out of the
    grid row's "checks".
    """
    status, _, _, src = cell
    if "checks" in src:
        unknown = set(src["checks"]) - set(row["checks"])
        if unknown:
            raise ValueError(f"{row['capability']}: checks {sorted(unknown)} not in the row's list")
        return f"{len(src['checks'])} of {len(row['checks'])} checks"
    if "areas" in src:
        picked = [r for r in rows if r.get("area") in src["areas"]]
        done = done_of(picked) if status == "yes" else 0
    else:
        by_id = {r["id"]: r for r in rows}
        missing = [i for i in src["rows"] if i not in by_id]
        if missing:
            raise ValueError(f"{row['capability']}: no checklist rows {missing}")
        picked = [by_id[i] for i in src["rows"]]
        done = done_of(picked)
    if not picked:
        raise ValueError(f"{row['capability']}: no checklist rows for {src}")
    return f"{done} of {len(picked)} features"


def from_checklist(data, rows):
    """`data` with every cell's progress counted from the checklist `rows`.

    A ["checklist", AREA, issue] cell takes its status from its area too, and
    a ["no", note, issue] cell (not planned) shows no count.
    Every cell ends up [status, note, issue, progress].
    """
    grids = []
    for grid in data["grids"]:
        out_rows = []
        for row in grid["rows"]:
            cells = []
            for cell in row["cells"]:
                status, note, issue = cell[:3]
                if status == "no":
                    # Never coming to that platform: no progress to count.
                    cells.append([status, note, issue, NOT_PLANNED])
                elif status == "checklist":
                    area = [r for r in rows if r.get("area") == note]
                    if not area:
                        raise ValueError(f"{grid['id']}: no checklist rows in area {note!r}")
                    done = done_of(area)
                    status = "yes" if done == len(area) else "dev" if done else "plan"
                    cells.append([status, "", issue, f"{done} of {len(area)} features"])
                elif len(cell) == 4:
                    cells.append([status, note, issue, progress(row, cell, rows)])
                else:
                    raise ValueError(f"{grid['id']}: '{row['capability']}' has a cell with no progress source")
            out_rows.append({**row, "cells": cells})
        grids.append({**grid, "rows": out_rows})
    return {**data, "grids": grids}


def cell_words(cell):
    """The progress, then the note: "3 of 8 features, machine code"."""
    _, note, _, count = cell
    return f"{count}, {note}" if note else count


def cell_text(legend, cell, fmt):
    status, note, issue, count = cell
    if fmt == "html":
        text = html.escape(f"{legend[status][0]} {cell_words(cell)}")
        return f'<a href="{ISSUES}{issue}">{text}</a>' if issue else text
    # GitHub has no font sizes, but it keeps <sub>: the count stays full
    # size, and its unit, the note and the issue follow it, small (on a
    # phone they wrap under it). The issue is a reference link; md_links() gives its address
    # once for the whole block, so the source stays short to read.
    number, unit = count, ""
    for word in (" features", " checks"):
        if count.endswith(word):
            # "0 of 64" stays on one line: no-break spaces
            number, unit = count[:-len(word)].replace(" ", "&nbsp;"), word.strip()
    small = " · ".join(([unit] if unit else []) + ([note] if note else []) + ([f"[#{issue}]"] if issue else []))
    return f"{legend[status][0]} {number}" + (f" <sub>{small}</sub>" if small else "")


def md_links(data):
    """One "[#N]: address" line for each issue the grids name, in number order."""
    issues = sorted({cell[2] for grid in data["grids"] for row in grid["rows"] for cell in row["cells"] if cell[2]})
    return [f"[#{n}]: {ISSUES}{n}" for n in issues]


def across(grid):
    """The grid's capabilities, ACROSS at a time: each lot is one narrow table."""
    return [grid["rows"][at:at + ACROSS] for at in range(0, len(grid["rows"]), ACROSS)]


def md_tables(legend, grid):
    """The grid as Markdown tables on their side: one row per platform, ACROSS capabilities across."""
    out = []
    for rows in across(grid):
        out += ["", "| | " + " | ".join(row["capability"] for row in rows) + " |", "|---|" + "---|" * len(rows)]
        for i, col in enumerate(grid["columns"]):
            cells = " | ".join(cell_text(legend, row["cells"][i], "md") for row in rows)
            # "Web (WebAssembly)": the words in brackets go under the name,
            # small, or that one long word sets the width of the column.
            name, _, more = col.partition(" (")
            small = f"<br><sub>({more}</sub>" if more else ""
            out.append(f"| **{name}**{small} | {cells} |")
    return out


def legend_line(legend, fmt):
    parts = [f"{icon} {words}" for icon, words in legend.values()]
    text = " · ".join(parts)
    return f'<p class="legend">{html.escape(text)}</p>' if fmt == "html" else text


def render(data, fmt):
    legend = data["legend"]
    out = [START]
    if fmt == "md":
        out.append("")
    out.append(legend_line(legend, fmt))
    for grid in data["grids"]:
        width = len(grid["columns"])
        for row in grid["rows"]:
            if len(row["cells"]) != width:
                raise ValueError(f"{grid['id']}: '{row['capability']}' has {len(row['cells'])} cells, not {width}")
            for status, *_ in row["cells"]:
                if status not in legend:
                    raise ValueError(f"{grid['id']}: unknown status {status!r}")
        if fmt == "html":
            out.append(f"<h3>{html.escape(grid['title'])}</h3>")
            # The same cells twice, and site/style.css shows one copy: the
            # wide grid from 961px up, the narrow tables (the README's shape)
            # on a phone, where nine columns would be too small to read.
            out.append('<div class="scroll wide"><table class="support">')
            heads = "".join(f'<th scope="col">{html.escape(c)}</th>' for c in grid["columns"])
            out.append(f"<thead><tr><th></th>{heads}</tr></thead><tbody>")
            for row in grid["rows"]:
                cells = "".join(
                    f'<td class="s-{c[0]}" data-label="{html.escape(col)}">{cell_text(legend, c, fmt)}</td>'
                    for col, c in zip(grid["columns"], row["cells"]))
                out.append(f'<tr><th scope="row">{html.escape(row["capability"])}</th>{cells}</tr>')
            out.append("</tbody></table></div>")
            for rows in across(grid):
                out.append('<div class="scroll narrow"><table class="support">')
                heads = "".join(f'<th scope="col">{html.escape(row["capability"])}</th>' for row in rows)
                out.append(f"<thead><tr><th></th>{heads}</tr></thead><tbody>")
                for i, col in enumerate(grid["columns"]):
                    cells = "".join(f'<td class="s-{row["cells"][i][0]}">{cell_text(legend, row["cells"][i], fmt)}</td>'
                                    for row in rows)
                    out.append(f'<tr><th scope="row">{html.escape(col)}</th>{cells}</tr>')
                out.append("</tbody></table></div>")
        else:
            out += ["", f"**{grid['title']}**", *md_tables(legend, grid)]
    if fmt == "md":
        out += ["", *md_links(data), ""]
    out.append(END)
    return "\n".join(out)


def splice(text, block):
    a, b = text.index(START), text.index(END) + len(END)
    return text[:a] + block + text[b:]


def main(argv):
    check = "--check" in argv
    data = json.loads(DATA.read_text(encoding="utf-8"))
    checklist = (ROOT / functionality_checklist.NAME).read_text(encoding="utf-8")
    data = from_checklist(data, functionality_checklist.parse(checklist)[1])
    stale = []
    wanted = {rel: (lambda rel=rel, fmt=fmt: splice((ROOT / rel).read_text(encoding="utf-8"), render(data, fmt)))
              for rel, fmt in TARGETS.items()}
    for rel, make in wanted.items():
        path = ROOT / rel
        old = path.read_text(encoding="utf-8") if path.exists() else None
        new = make()
        if new != old:
            stale.append(rel)
            if not check:
                path.write_text(new, encoding="utf-8")
    if check:
        for rel in stale:
            print(f"::error file={rel}::support grid differs from site/support.json; run .github/scripts/support_matrix.py")
        return 1 if stale else 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
