// What the Results screen draws and says of its numbers: the mark of each run, a change with its range, an axis, and a
// filter's expression taken apart and put together again. Nothing here touches the page or the server.
import { html } from "./vendor/preact-htm.js";
import { first } from "./common.js";
import { onPage } from "./light-dark.js";
import { group, MINUS, signed, whole } from "./numbers.js";

// ---------------------------------------------------------------------- runs
// Four colours that a colour-blind reader can tell apart, in this order. The fifth to eighth run have them again with
// another shape, and so on, so no two runs of up to sixteen look the same.
export const COLORS = ["#1f5fb0", "#d97706", "#8a2f86", "#10a37f"].map(onPage);
export const BASE = onPage("#5b616e");
const SHAPES = [
  html`<circle cx="6" cy="6" r="4.1" />`,
  html`<rect x="2.2" y="2.2" width="7.6" height="7.6" />`,
  html`<path d="M6 1.2 10.8 6 6 10.8 1.2 6Z" />`,
  html`<path d="M6 1.7 10.7 10.1H1.3Z" />`,
];
export const colorOf = (slot) => slot < 0 ? BASE : COLORS[slot % COLORS.length];
const shapeOf = (slot) => SHAPES[Math.floor(slot / COLORS.length) % SHAPES.length];

// the mark of a run: filled where a change's range leaves out zero (and wherever it only names the run), else hollow
export function Mark({ slot, hollow, size = 12 }) {
  if (slot < 0) return html`<span class="cbase" aria-hidden="true"></span>`;
  const color = colorOf(slot);
  return html`<svg class="cmark" width=${size} height=${size} viewBox="0 0 12 12" aria-hidden="true">
    <g fill=${hollow ? "var(--page)" : color} stroke=${color} stroke-width="2" stroke-linejoin="round">${shapeOf(slot)}</g></svg>`;
}

// ---------------------------------------------------------------------- numbers
export { signed, whole };

// a value of a panel as people write it: a share in percent, a count whole, any other number to three digits or so
export function shown(value, panel) {
  if (value === null || value === undefined) return "none";
  if (typeof value !== "number") return String(value);
  if (isShare(panel)) return `${group(100 * value, 1)}%`.replace("-", MINUS);
  const a = Math.abs(value);
  if (panel.whole || a >= 1000 || value === 0) return whole(value).replace("-", MINUS);
  return group(value, a >= 100 ? 0 : a >= 10 ? 1 : a >= 1 ? 2 : 3).replace("-", MINUS);
}

export const isShare = (panel) => panel.value === "share";

// A row's change in one run, in the unit the page shows it in: points of a share, else percent of what it is a change from.
// x is null for a change that has no percent (from 0) or that a run does not have. `clear`: its range leaves out zero.
export function delta(panel, row, name) {
  const c = row.changes[name];
  if (!c || c.change === null || c.change === undefined) return null;
  const of = isShare(panel) ? 1 : row.values[name] - c.change;
  const scale = isShare(panel) ? 100 : of ? 100 / Math.abs(of) : null;
  const ranged = c.low !== null && c.low !== undefined && c.high !== null && c.high !== undefined;
  const at = (v) => scale === null ? null : v * scale;
  return {
    x: c.change === 0 ? 0 : at(c.change), lo: ranged ? at(c.low) : null, hi: ranged ? at(c.high) : null, ranged,
    clear: ranged && !c.nobody && (c.low > 0 || c.high < 0), still: ranged && !c.low && !c.high, nobody: !!c.nobody, by: c.moved_by || null, unit: isShare(panel) ? " pts" : "%",
    plain: `${c.change > 0 ? "+" : MINUS}${shown(Math.abs(c.change), panel)}`, at,
  };
}

// the digits that a change and its range are said with: enough to tell the ends apart from each other and from zero
function digits(d) {
  const all = [d.x, d.lo, d.hi];
  if (Math.max(...all.map(Math.abs)) >= 100) return 0;
  const said = (v) => Number(v.toFixed(1));
  const lost = (d.clear ? all : [d.lo, d.hi]).some((v) => v && !said(v)) || d.lo !== d.hi && said(d.lo) === said(d.hi);
  return lost ? 2 : 1;
}

// What the range of a run's change says. Of runs and their seeds: whether the change may be chance. Every draw of a study has the same people
// and random numbers, so nothing there is chance: whether the change goes the same way whatever the inputs are.
export const drawnWords = (column) => ({
  same: /^all /.test(column.range || "") ? "the same way in every draw" : "the same way in at least 19 of 20 draws",
  both: "up in some draws and down in others",
});
function note(d, column) {
  if (!d.ranged) return column.kind === "study" ? "no range" : "could be chance";
  if (column.kind !== "study") return d.clear ? "clear" : "could be chance";
  if (d.still) return "the same in every draw";
  return d.clear ? drawnWords(column).same : d.lo < 0 && d.hi > 0 ? drawnWords(column).both : "no change in some draws";
}

// what is said of a change: the number, its range, and what the range says of it. A study's project as it is has the range
// for its number, as it does not change.
export function words(d, column) {
  if (!d) return { text: "none", range: "", note: "not in both runs" };
  if (d.x === null) return { text: d.plain, range: "from 0", note: note(d, column) };
  if (d.nobody) return { text: d.x === 0 ? "0" + d.unit : signed(d.x, digits(d)) + d.unit, range: "no household changed", note: "" };
  if (d.lo === null) return { text: signed(d.x) + d.unit, range: "no range", note: note(d, column) };
  const k = digits(d);
  const range = d.still ? "no change" : `${signed(d.lo, k)} to ${signed(d.hi, k)}`;
  if (column.own && d.x === 0) return { text: d.still ? "0" : range + d.unit, range: "", note: note(d, column) };
  return { text: signed(d.x, k) + d.unit, range, note: note(d, column) };
}

// ---------------------------------------------------------------------- what moved most
// The columns that are looked at for it: a study's project as it is only where nothing else stands beside the base. `ranged`:
// some of them have a range, so a change without one, or whose range has zero in it, is not named.
export function rankOf(columns) {
  const others = columns.filter((c) => !c.own);
  const of = others.length ? others : columns;
  const own = !others.length && of.length > 0;
  const ranged = !own && of.some((c) => c.range);
  return { of, own, ranged, title: own ? "Widest range" : ranged && of.some((c) => c.kind !== "study") ? "Biggest clear change" : "Biggest change" };
}
const biggest = (panel, rank) => panel.few || panel.by_zone ? [] : rank.of.map((column) => ({ column, big: panel.biggest[column.name] })).filter((x) => x.big);

// how far a panel moved, for that order: points of a share, and a count's change as a share of the whole table, which is
// comparable; another number's as a share of the table's largest. Those that are named come before the others.
export function moved(panel, rank) {
  const base = panel.alternatives.map((r) => Math.abs(typeof r.values[""] === "number" ? r.values[""] : 0));
  const whole = isShare(panel) ? 1 : panel.value === "count" || panel.value === "sum" ? base.reduce((a, b) => a + b, 0) : Math.max(...base, 0);
  return Math.max(0, ...biggest(panel, rank).map(({ big }) => Math.abs(big.change) / (whole || 1) + (rank.ranged && big.clear ? 1000 : 0)));
}

// the largest change of a panel among the columns, as the list of decisions says it; null where there is none to name
export function largest(panel, rank) {
  let best = null;
  for (const x of biggest(panel, rank)) if ((!rank.ranged || x.big.clear) && (!best || Math.abs(x.big.change) > Math.abs(best.big.change))) best = x;
  if (!best) return null;
  const { big, column } = best;
  const key = JSON.stringify(big.key);
  const row = (big.nest ? panel.groups : panel.alternatives).find((r) => JSON.stringify(r.key) === key);
  const d = row && delta(panel, row, column.name);
  if (!d) return null;
  const x = d.at(big.change);
  if (x !== null && Math.abs(x) < 0.005) return null;  // too small to name
  return { column, label: rowName(panel, row), clear: d.clear, text: x === null ? d.plain : signed(x) + d.unit };
}

// an axis from lo to hi with about n round steps: {a, b, ticks, digits}
export function axis(lo, hi, n = 4) {
  const raw = Math.max(hi - lo, 1) / n;
  const m = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((k) => k * m).find((s) => s >= raw * 0.999);
  let a = Math.floor(lo / step + 1e-9) * step;
  let b = Math.ceil(hi / step - 1e-9) * step;
  if (a === b) { a = -step; b = step; }
  const ticks = [];
  for (let i = 0; a + i * step <= b + step / 1000; i++) { const t = a + i * step; ticks.push(Math.abs(t) < step / 1000 ? 0 : t); }
  return { a, b, ticks, digits: step < 1 ? 1 : 0 };
}

// ---------------------------------------------------------------------- rows
export const rowName = (panel, row) => first(row.said) || "All";

// what bins are of, where nothing else says it: "miles", or the name of the column in a model's spec
export const measure = (panel) => panel.bins ? panel.bins.unit || panel.bins.of : "";

// whether the rows have an order of their own, such as bins and hours, that a change of place would break
export const ordered = (panel) => panel.kind === "bins" || panel.alternatives.length <= 30 && panel.alternatives.every((r) => r.key.length === 1 && typeof r.key[0] === "number");

export const empty = (row) => Object.values(row.values).every((v) => !v);

export const size = (row) => Math.max(0, ...Object.values(row.changes).map((c) => Math.abs(c.change || 0)));

// the n rows that changed most (by their value when nothing is beside the base), the ordered ones in their own order
export function most(panel, rows, n) {
  if (rows.length <= n) return rows;
  const by = rows.map((r) => ({ r, s: size(r), v: Math.abs(Number(r.values[""]) || 0) }));
  by.sort((x, y) => y.s - x.s || y.v - x.v);
  const picked = by.slice(0, n).map((x) => x.r);
  return ordered(panel) ? rows.filter((r) => picked.includes(r)) : picked;
}

// ---------------------------------------------------------------------- filters
// the text at the places where a word of the expression stands outside brackets and quotes
function pieces(text, word) {
  const out = [];
  let depth = 0;
  let quote = null;
  let from = 0;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quote) { if (c === "\\") i++; else if (c === quote) quote = null; continue; }
    if (c === "'" || c === '"') { quote = c; continue; }
    if ("([".includes(c)) depth++;
    else if (")]".includes(c)) depth--;
    else if (!depth && text.startsWith(word, i) && !/[\w.]/.test(text[i - 1] || " ") && !/\w/.test(text[i + word.length] || " ")) {
      out.push(text.slice(from, i).trim());
      from = i + word.length;
      i = from - 1;
    }
  }
  return [...out, text.slice(from).trim()];
}
const loose = (text) => pieces(text, "or").length > 1 || pieces(text, "if").length > 1;

const NAME = "([A-Za-z_]\\w*(?:\\.[A-Za-z_]\\w*)*)";
const NUMBER = "(-?\\d+(?:\\.\\d+)?(?:[eE][-+]?\\d+)?)";
const VALUE = `(?:${NUMBER}|'(?:[^'\\\\]|\\\\.)*'|"(?:[^"\\\\]|\\\\.)*"|True|False)`;
const ONE = new RegExp(`^${NAME} *== *(${VALUE})$`);
const MANY = new RegExp(`^${NAME} +in +\\[ *(${VALUE}(?: *, *${VALUE})*) *\\]$`);
const EMPTY = new RegExp(`^isnull\\( *${NAME} *\\)$`);
const SIDE = new RegExp(`^${NAME} *(>=|<=|<|>) *${NUMBER}$`);

function literal(text) {
  if (text === "True" || text === "False") return text === "True";
  return /^['"]/.test(text) ? text.slice(1, -1).replace(/\\(.)/g, "$1") : Number(text);
}
export function quoted(v) {
  if (typeof v === "boolean") return v ? "True" : "False";
  return typeof v === "number" ? String(v) : `'${String(v).replace(/\\/g, "\\\\").replace(/'/g, "\\'")}'`;
}

function clause(text) {
  const one = ONE.exec(text);
  if (one) return { text, column: one[1], values: [literal(one[2])] };
  const many = MANY.exec(text);
  if (many) return { text, column: many[1], values: many[2].match(new RegExp(VALUE, "g")).map(literal) };
  const empty = EMPTY.exec(text);
  if (empty) return { text, column: empty[1], empty: true };
  const side = SIDE.exec(text);
  if (side) return { text, column: side[1], [side[2][0] === ">" ? "from" : "to"]: { value: Number(side[3]), same: side[2].length === 2 } };
  return { text };
}

// A filter as the chips it is shown as: what `and` joins, with a from and a to on one column as one. A chip has its text, and
// `column` with `values`, `from` and `to` or `empty` when the editor can open it again; an expression of another form only its text.
export function chips(expression) {
  const text = (expression || "").trim();
  if (!text) return [];
  if (loose(text)) return [{ text }];
  const out = [];
  for (const c of pieces(text, "and").map(clause)) {
    const last = out[out.length - 1];
    if (last && c.column === last.column && last.from && !last.to && c.to) out[out.length - 1] = { ...last, to: c.to, text: `${last.text} and ${c.text}` };
    else out.push(c);
  }
  return out;
}

export const joined = (list) => list.map((c) => list.length > 1 && loose(c.text) ? `(${c.text})` : c.text).join(" and ");

export const oneOf = (column, values) => values.length === 1 ? `${column} == ${quoted(values[0])}` : `${column} in [${values.map(quoted).join(", ")}]`;

// was: the chip that is being changed, whose > and < stay as they are
export function between(column, from, to, was) {
  const sign = (end, mark) => was && was[end] && !was[end].same ? mark : `${mark}=`;
  return [from !== null && `${column} ${sign("from", ">")} ${from}`, to !== null && `${column} ${sign("to", "<")} ${to}`].filter(Boolean).join(" and ");
}

// a chip in words; says: a value -> what it means, for the columns whose values are known; unit: of its numbers
export function chipText(chip, says, unit = "") {
  if (chip.values) {
    const said = chip.values.map((v) => says && says.get(v) || (typeof v === "boolean" ? v ? "Yes" : "No" : String(v)));
    return said.length > 3 ? `${said.slice(0, 2).join(", ")} and ${said.length - 2} more` : said.length === 3 ? `${said[0]}, ${said[1]} or ${said[2]}` : said.join(" or ");
  }
  if (chip.empty) return "no value";
  if (!chip.column) return chip.text;
  const sign = /\bdollars?\b/.test(unit) ? "$" : "";
  const n = (v) => (v < 0 ? MINUS : "") + sign + Math.abs(v).toLocaleString("en-US", { maximumFractionDigits: 6 });
  const { from, to } = chip;
  if (from && to) return from.value === to.value ? n(from.value) : `${n(from.value)} to ${n(to.value)}`;
  return from ? `${from.same ? "" : "over "}${n(from.value)}${from.same ? " or more" : ""}` : `${to.same ? "" : "under "}${n(to.value)}${to.same ? " or less" : ""}`;
}

// the filters of a picture, which stands without the boxes they are written in
export const filtersSaid = (filters) => Object.entries(filters || {}).filter(([, text]) => text).map(([table, text]) => `${levelName(table)}: ${text}`).join("; ");

export const sameFilters = (a, b) => {
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length && keys.every((k) => a[k] === b[k]);
};

// ---------------------------------------------------------------------- levels
const LABELS = { persons: "People" };
export const levelName = (table) => { const t = LABELS[table] || table.replace(/_/g, " "); return t[0].toUpperCase() + t.slice(1); };
export const rowsOf = (table) => levelName(table).toLowerCase();

export const oneOfRows = (table) => table === "persons" ? "person" : table.replace(/_/g, " ").replace(/s$/, "");
export const both = (names) => [names.slice(0, -1).join(", "), names[names.length - 1]].filter(Boolean).join(" and ");

// The levels in a line, from households down to the longest way (households, persons, tours, trips), and the other tables.
export function line(levels) {
  const under = (t) => levels.filter((l) => l.parent === t);
  const depth = (t) => 1 + Math.max(0, ...under(t).map((l) => depth(l.table)));
  const main = [];
  let at = levels.find((l) => !l.parent);
  while (at) {
    main.push(at);
    at = under(at.table).sort((a, b) => depth(b.table) - depth(a.table) || b.rows - a.rows)[0];
  }
  return { main, others: levels.filter((l) => !main.includes(l)) };
}
