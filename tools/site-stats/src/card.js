// Copyright 2026 Open Rattle contributors. Apache-2.0.
// Draws card.svg from a stats.json document: our numbers, and the ranked
// fork table once every fork has been looked at. The README shows this
// picture, so no count is typed into the README and none there goes stale.
// Which numbers it shows, their words and their format come from
// numbers.json. Plain text in, text out: nothing here asks the network.

const OURS = "openrattleorg/rattle";
const WIDTH = 480;
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
  "November", "December"];

// The same two formats, under the same names, as site/live-stats.js and fork_table.py.
export const FORMATS = {
  plain: (n) => String(n),
  grouped: (n) => String(n).replace(/\B(?=(\d{3})+$)/g, ","),
};

const esc = (text) => String(text).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const clip = (text, most) => (text.length > most ? `${text.slice(0, most - 1)}…` : text);

// "21 December 2026, 20:04 UTC" from "2026-12-21T20:04:18Z".
export const day = (stamp) => {
  const [, y, m, d, hh, mm] = /^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d)/.exec(stamp);
  return `${Number(d)} ${MONTHS[Number(m) - 1]} ${y}, ${hh}:${mm} UTC`;
};

// The picture as text, or null while the document has no numbers yet.
export const card = (doc, numbers) => {
  if (!doc || !doc.repo || !doc.as_of) return null;
  const shown = numbers.filter((n) => n.shown.includes("card") && Number.isSafeInteger(doc.repo[n.key]));
  if (!shown.length) return null;
  const rows = doc.forks && doc.forks.complete === true ? doc.forks.rows : [];
  const step = WIDTH / shown.length;
  const out = [];
  let y = 44;
  shown.forEach((n, i) => {
    const x = Math.round(step * (i + 0.5));
    out.push(`<text class="n" x="${x}" y="${y}">${esc(FORMATS[n.format](doc.repo[n.key]))}</text>`,
      `<text class="l" x="${x}" y="${y + 22}">${esc(n.short)}</text>`);
  });
  y += 50;
  if (rows.length) {
    const cols = [[14, "s", "Fork"], [330, "e", "Commits"], [400, "e", "People"], [466, "e", "Stars"]];
    out.push(`<line class="r" x1="14" x2="${WIDTH - 14}" y1="${y - 16}" y2="${y - 16}"/>`);
    out.push(...cols.map(([x, a, head]) => `<text class="h ${a}" x="${x}" y="${y}">${head}</text>`));
    rows.forEach((r, i) => {
      y += 22;
      const cells = [`${i + 1}. ${clip(r.name, 34)}`, r.ahead, r.contributors, r.stars];
      const mine = r.name === OURS ? " b" : "";
      out.push(...cols.map(([x, a], k) => `<text class="c ${a}${mine}" x="${x}" y="${y}">${esc(cells[k])}</text>`));
    });
    y += 10;
  }
  y += 16;
  out.push(`<text class="w" x="${WIDTH / 2}" y="${y}">Counted ${esc(day(doc.as_of))}</text>`);
  const height = y + 14;
  return [
    `<svg xmlns="http://www.w3.org/2000/svg" width="${WIDTH}" height="${height}" viewBox="0 0 ${WIDTH} ${height}" role="img" aria-label="Open Rattle in numbers">`,
    "<style>",
    "text{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif;fill:#1f2328}",
    ".n{font-size:28px;font-weight:700;text-anchor:middle;fill:#c2410c}",
    ".l,.w{font-size:12px;text-anchor:middle;fill:#59636e}",
    ".h{font-size:12px;fill:#59636e}.c{font-size:13px}.b{font-weight:700}.e{text-anchor:end}",
    ".r{stroke:#d1d9e0}",
    "@media(prefers-color-scheme:dark){text{fill:#f0f6fc}.n{fill:#fb923c}.l,.w,.h{fill:#9198a1}.r{stroke:#3d444d}}",
    "</style>",
    ...out,
    "</svg>",
    "",
  ].join("\n");
};
