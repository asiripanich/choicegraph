// What a table of numbers gives a spreadsheet, and what it takes from one. A line of the table has its names, its heads and what the
// files call these (ids), and its places: {cells, wide}, one for each head, or the same one for several where one number stands for
// them all; null where there is no number. A cell is what useNumbers().at gives: {cell, text, value, ...}. Nothing here touches the page.
import { fmt, plural } from "./common.js";

const MINUS = /[\u2212\u2013]/g;
const PLAIN = /^[-+]?(\d+\.?\d*|\.\d+)(e[-+]?\d+)?$/i;

// what a spreadsheet copies: a line of text for each row, also for a blank one at the end, with a tab between two cells, and quotes
// around a cell that has either in it
export function rowsOf(text) {
  const all = text.replace(/\r\n?/g, "\n").replace(/\n$/, ""), rows = [[]], cell = /(?:"((?:[^"]|"")*)"(?=[\t\n]|$)|([^\t\n]*))(\t|\n|$)/y;
  for (;;) {
    const [, quoted, plain, end] = cell.exec(all);
    rows[rows.length - 1].push((quoted === undefined ? plain : quoted.replace(/""/g, '"')).replace(/\s+/g, " ").trim());
    if (!end) return rows;
    if (end === "\n") rows.push([]);
  }
}

// A number as a program shows it, written as the file has it: with a real minus, 1,234.5, (0.5) for less than 0, or 0,5 where the
// comma is the point. null when it is none
export function numberIn(text, comma = false) {
  let t = text.replace(MINUS, "-").replace(/[\s\u00a0\u202f]/g, "");
  if (/^\(.+\)$/.test(t)) t = `-${t.slice(1, -1)}`;
  const [thousands, point] = comma ? ["\\.", ","] : [",", "\\."];
  if (new RegExp(`^[-+]?\\d{1,3}(${thousands}\\d{3})+(${point}\\d*)?$`).test(t)) t = t.replace(new RegExp(thousands, "g"), "");
  if (comma) t = t.replace(",", ".");
  return PLAIN.test(t) ? t.replace(/^\+/, "") : null;
}

// whether a comma is the point in these cells: true, false, or null when 1,234 could be either
function commaIn(cells) {
  const some = cells.map((c) => c.replace(MINUS, "-").replace(/\s/g, "")).filter((c) => /^[-+(]*[\d.]*,[\d.,]*\)?$/.test(c));
  if (!some.length) return false;
  if (some.some((c) => /^[-+(]*(0?,\d+|\d+,(\d{1,2}|\d{4,}))\)?$/.test(c) || /\.\d{3},/.test(c))) return true;
  return cells.some((c) => /\.\d/.test(c)) ? false : null;
}

// one number on its own, as it is typed or pasted: 0,5 is 0.5, and 1,234 could be two things
export const readNumber = (text) => numberIn(text, commaIn([text]) === true);

const same = (a, b) => a.trim() === b.trim() || a.trim() !== "" && b.trim() !== "" && Number(a) === Number(b);
const plainly = (s) => s.replace(/:00\b/, "").replace(/\s+/g, " ").trim().toLowerCase();  // a spreadsheet makes 6 am a time: 6:00 AM

// what a place gives a spreadsheet: its number, or "-0.3 to 1.2" where the options of a group differ; nothing beside the first of its columns
export function textAt(line, h) {
  const p = line.places[h];
  if (!p || !p.cells.length || line.places.indexOf(p) !== h) return "";
  if (p.cells.every((c) => same(c.text, p.cells[0].text))) return p.cells[0].text.trim();
  const some = p.cells.filter((c) => c.value !== null).map((c) => c.value);
  return `${fmt(Math.min(...some), 1)} to ${fmt(Math.max(...some), 1)}`;
}

const quoted = (s) => /[\t\n"]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
// the lines of a range as text. named: with the names of its rows and its heads, which `fit` finds again wherever they stand
export function textOf(lines, { l0, l1, h0, h1 }, named) {
  const out = [];
  for (let l = l0; l <= l1; l++) {
    const line = lines[l], heads = line.heads.slice(h0, h1 + 1);
    if (named && (l === l0 || lines[l - 1].heads !== line.heads)) out.push(["", ...heads]);
    out.push([...(named ? [line.names[0]] : []), ...heads.map((_, k) => textAt(line, h0 + k))]);
  }
  return out.map((r) => `${r.map(quoted).join("\t")}\n`).join("");
}

// Where the numbers of some rows of text go in the table: {to: Map of cell -> {cell, value}} or {no: why not}. Nothing is written
// unless all of them fit. They go from the first place of the range on, and over all of it when it is that many times as large. Where
// names of rows or of columns were copied too, these say where the numbers go, in any order: a name that the table does not have is
// no reason to guess
export function fit(rows, lines, { l0, l1, h0, h1 }) {
  const comma = commaIn(rows.flat());
  if (comma === null) return { no: `${rows.flat().find((c) => c.includes(","))} can be read in two ways. Copy the numbers without a comma.` };
  const isNumber = (c) => c.split(" to ").every((x) => numberIn(x, comma) !== null), some = (r) => r.some(isNumber);  // see textAt
  const columnOf = ({ heads, ids = [] }, t) => heads.findIndex((h, i) => t && [h, ids[i] || ""].some((x) => plainly(x) === plainly(t)));
  const [top, ...rest] = rows;
  const headed = rest.some(some) && (some(top) ? ["", "name"].includes(plainly(top[0])) && top.slice(1).every((t) => columnOf(lines[l0], t) >= 0) : top.some(Boolean)), body = headed ? rest : rows;
  const named = body.some((r) => some(r.slice(1))) && body.every((r) => !isNumber(r[0]) && (r[0] || !some(r))), skip = named ? 1 : 0;
  const titles = headed ? top.slice(skip) : [], byHead = titles.some(Boolean), alone = "Copy the numbers alone to paste them as they stand.";

  // ---- which line each row is, and which head each column
  const wide = Math.max(...rows.map((r) => r.length)) - skip, deep = body.length;
  const times = (all, one) => all % one ? 1 : all / one;
  const down = named ? 1 : times(l1 - l0 + 1, deep), to = [];
  let last = l0 - 1, far = h0;
  for (let i = 0; i < deep * down; i++) {
    const row = body[i % deep];
    if (named) {
      const all = row[0] ? lines.flatMap((x, l) => x.names.some((n) => plainly(n) === plainly(row[0])) ? [l] : []) : [];
      if (!all.length && row.slice(1).some(Boolean)) return { no: `The table has no row called “${row[0]}”. ${alone}` };
      if (!all.length) continue;  // a title among the rows, or an empty one
      last = all.find((l) => l > last) ?? all[0];
    } else last++;
    if (last >= lines.length) return { no: `${plural(deep, "row")} were copied, and the table has ${lines.length - l0} from here on.` };
    const { heads } = lines[last], found = titles.map((t) => columnOf(lines[last], t)), across = byHead ? 1 : times(h1 - h0 + 1, wide);
    far = Math.max(far, Math.min(heads.length, h0 + wide * across) - 1);
    for (let k = 0; k < wide * across; k++) {
      const text = row[skip + k % wide] || "", h = byHead ? found[k] : h0 + k;
      if (byHead && (h === undefined || h < 0)) {
        if (text) return { no: titles[k] ? `The table has no column called “${titles[k]}”. ${alone}` : `A column without a name has ${text}.` };
      } else if (h < heads.length) to.push([last, h, text]);
      else if (text) return { no: `${plural(wide, "column")} were copied, and the table has ${heads.length - h0} from here on.` };
    }
  }
  return { none: "The table has these numbers already.", box: named || byHead ? null : { l0, l1: last, h0, h1: far }, ...settled(to, lines, comma) };
}

// The first line of a range in all the lines under it, or its first column in all beside it. chosen(place): whether it is one of the range
export function fillOf(lines, { l0, l1, h0, h1 }, way, chosen) {
  const list = [], down = way === "down";
  if (down ? l0 === l1 : h0 === h1) return { no: `Choose the ${down ? "rows under" : "columns beside"} them too, and they are filled ${way}.` };
  for (let l = l0; l <= l1; l++) for (let h = h0; h <= h1; h++) {
    const [from, at] = down ? [l0, h] : [l, h0], first = lines[from].places[at], p = lines[l].places[h];
    if (!chosen(first) || !chosen(p) || p === first) continue;
    if (first.cells.some((c) => !same(c.text, first.cells[0].text))) return { no: `${lines[from].names[0]} has more than one number under ${lines[from].heads[at]}. Open it first.` };
    list.push([l, h, first.cells[0].text.trim()]);
  }
  return settled(list, lines, false);
}

// the same of a list of [line, head, text]: one value for each cell of the file, or why that cannot be
export function settled(list, lines, comma) {
  const at = new Map();  // a place -> what it gets
  for (const [l, h, text] of list) {
    const line = lines[l], p = line.places[h], value = text && numberIn(text, comma), where = `${line.names[0]}, ${line.heads[h]}`;
    if (text && value === null) {
      if (p && text === textAt(line, h)) continue;  // the options of a group that differ, as they were copied
      return { no: `“${text}” is not a number (${where}).` };
    }
    if (!p || !p.cells.length) {
      if (Number(value)) return { no: `${line.names[0]} has no number for ${line.heads[h]}, and ${text} was meant for it.` };
      continue;
    }
    if (!text && line.places.indexOf(p) !== h) continue;  // beside a number that stands for several columns
    const got = at.get(p);
    if (got && got.value && value && !same(got.value, value)) return { no: `${line.names[0]} has one number for several columns, and gets both ${got.text} and ${text}.` };
    if (!got || value) at.set(p, { value, text, l });
  }
  const to = new Map();  // a cell of the file -> what it gets
  for (const [p, { value, text, l }] of at) for (const c of p.cells) {
    const got = to.get(c.cell);
    if (got && !same(got.value, value)) return { no: `${lines[got.l].names[0]} and ${lines[l].names[0]} use the same number, and get ${got.text || "a blank"} and ${text || "a blank"}.` };
    to.set(c.cell, { cell: c, value, text, l });
  }
  for (const [n, { cell, value }] of to) if (same(cell.text, value) || cell.value === null && Number(value) === 0) to.delete(n);  // it is there, or says as much as the blank
  return { to };
}
