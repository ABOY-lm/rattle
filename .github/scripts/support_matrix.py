"""Render the support grid from site/support.json into the site and the README.

One data file, two readers, both real text (selectable, searchable, read by
screen readers and cheap for an agent; never a picture). Each grid is ONE
table with every row and column in it, like a spreadsheet, in the README and
on the web page at every width: never split into smaller tables, never lists
or cards (the owner, twice: site-grid-turned-into-cards in MISTAKES.yaml).
With --check it only reports drift, so CI fails when someone edits one copy
by hand.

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
# GitHub's page is about 830px wide and its styles cannot be changed, so a
# README grid with more columns than this lies on its side: its columns go
# down and its capabilities across. It is still one table.
README_COLUMNS = 6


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


def md_table(legend, grid):
    """The grid as one Markdown table, on its side when it has too many columns for GitHub's page."""
    def head(name):
        # "Web (WebAssembly)": the words in brackets go under the name,
        # small, or that one long word sets the width of the column.
        name, _, more = name.partition(" (")
        return name + (f"<br><sub>({more}</sub>" if more else "")

    def bold(name):
        name, mark, more = name.partition("<br>")
        return f"**{name}**{mark}{more}"

    cols, rows = [head(c) for c in grid["columns"]], grid["rows"]
    cells = [[cell_text(legend, c, "md") for c in row["cells"]] for row in rows]
    names = [row["capability"] for row in rows]
    if len(cols) > README_COLUMNS:
        cols, names, cells = names, cols, [list(line) for line in zip(*cells)]
    out = ["", "| | " + " | ".join(cols) + " |", "|---|" + "---|" * len(cols)]
    return out + [f"| {bold(name)} | " + " | ".join(line) + " |" for name, line in zip(names, cells)]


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
            out.append('<div class="scroll"><table class="support">')
            heads = "".join(f'<th scope="col">{html.escape(c)}</th>' for c in grid["columns"])
            out.append(f"<thead><tr><th></th>{heads}</tr></thead><tbody>")
            for row in grid["rows"]:
                cells = "".join(
                    f'<td class="s-{c[0]}" data-label="{html.escape(col)}">{cell_text(legend, c, fmt)}</td>'
                    for col, c in zip(grid["columns"], row["cells"]))
                out.append(f'<tr><th scope="row">{html.escape(row["capability"])}</th>{cells}</tr>')
            out.append("</tbody></table></div>")
        else:
            out += ["", f"**{grid['title']}**", *md_table(legend, grid)]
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
