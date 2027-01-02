// The table of a choice model: a row for each term, a column for each option, and in each cell a number that can be
// edited. The server lays it out (ui/model_table.py) and says which cell of the CSV each number is; this draws it.
import { html, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "./vendor/preact-htm.js";
import { bands, blue, first, fmt, focusOn, hourName, labelOf, leave, plural, shade, Stopped, tint, useDraft, useKept } from "./common.js";
import { readNumber } from "./clipboard.js";
import { copyOf, lined, MoveTools, OffLink, OffRow, placeOf, TermTools, useLines } from "./move-terms.js";
import { Briefs, madeIn, marked, pieceAt, Pointed, useAsked } from "./names.js";
import { onPhone, Pad } from "./phone-number-keys.js";
import { formulaOf, Views } from "./formula-pills.js";
import { boxOf, Chosen, Grip, RangeBar, ranged, timesIn, timesOf, useRange } from "./select-cells.js";
import { Segments } from "./segments.js";
import { newRows, oneLine, TermEditor, useWriting } from "./edit-terms.js";
import { Names, Spec } from "./formula-names.js";

const nameWidth = (px) => `min(${px}px, var(--names, 300px))`;  // the least width of the names of the rows: --names is small on a phone (app.css)
const NO_CELL = -1;
const ROWS_SHOWN = 40;
const NBSP = "\u00a0";
const PARTS = {
  start: { title: "Leaves at", more: "later", less: "earlier", before: "before", after: "after" },
  end: { title: "Gets back at", more: "later", less: "earlier", before: "before", after: "after" },
  duration: { title: "Hours away", more: "longer", less: "shorter", before: "under", after: "over" },
};

// the number that gets the full colour: most of the model's are smaller, and a larger one looks the same
function scaleOf(model) {
  const sizes = model.rows.flatMap((r) => model.columns.map((c) => Math.abs(Number(r.values[c] || 0)))).filter((x) => x && x < 90).sort((a, b) => a - b);
  return Math.min(5, Math.max(0.3, sizes[Math.floor(sizes.length * 0.85)] || 1));
}

// How wide the columns are and how large the text of their heads is, so that a head breaks between its words and never
// inside one: a word that does not fit is a little smaller, and the columns get wider when that is not enough
const HEAD = 12, LEAST = 11, PADS = 17;  // px: the text of a head, the smallest one, and what is beside it in its column
const ruler = document.createElement("canvas").getContext("2d");
const sizes = new Map();
function longestWord(name) {
  if (!sizes.has(name)) {
    ruler.font = `${HEAD}px ${getComputedStyle(document.body).fontFamily}`;
    sizes.set(name, Math.max(...name.split(/ +|(?<=-)/).map((w) => ruler.measureText(w).width)));
  }
  return sizes.get(name);
}
export function fitHeads(names, wide) {
  const longest = names.map(longestWord);
  const width = Math.max(wide, Math.min(150, Math.ceil(Math.max(...longest) * LEAST / HEAD) + PADS));
  return { wide: width, text: longest.map((w) => w + PADS > width ? `font-size: ${Math.max(LEAST, HEAD * (width - PADS) / w).toFixed(2)}px` : "") };
}

// The head of the names of a table's rows. The first table of the page has the switch of how names show beside it
const Title = ({ name, top }) => html`<span class="bt"><span class="bname">${name}</span>${top ? html`<${Views} />` : null}</span>`;

// What the colours mean, in the bar under the table; nothing for a table where no number makes an option more or less likely
export function Legend({ model }) {
  const refs = (model.sheet.refs || []).flat();
  if (["fixed", "shares"].includes(model.sheet.shape) || model.sheet.refs && !refs.some((r) => r.sign)) return null;
  const scale = scaleOf(model);
  const steps = [-1, -0.6, -0.3, -0.1, -0.02, 0, 0.02, 0.1, 0.3, 0.6, 1].map((k) => tint(k * scale, scale));
  const cap = fmt(scale, 1);
  return html`<span class="legend"><span class="lgd" title=${`The colour stops growing at ${cap}: a coefficient further from 0 looks the same`}><span>less likely<span class="far">, -${cap} or less</span></span><i class="ramp" style=${`background: linear-gradient(90deg, ${steps.join(", ")}) var(--page)`}></i><span><span class="far">${cap} or more, </span>more likely</span></span>
    ${refs.some((r) => r.sign && r.amounts.length) ? html`<span class="lgd" title="This coefficient multiplies an amount, such as minutes, dollars or people. The colour says which way more of it works, not how much it matters"><i class="less"></i><i class="moreso"></i>pale: times an amount</span>` : null}</span>`;
}

// what a term is multiplied by, in words: chooser.income_in_thousands as "income in thousands"
const amountName = (a) => /^[\w.]+$/.test(a) ? a.slice(a.lastIndexOf(".") + 1).replace(/_/g, " ") : a;
const timesAmounts = (amounts) => amounts.map((a) => `, times ${amountName(a)}`).join("");

// The numbers of the open model: what each cell holds, and what it held before the project changed it.
export function useNumbers(model, changes) {
  return useMemo(() => {
    const width = model.columns.length;
    const before = new Map();  // `name|index|column` of a number, or `name|index` of a whole row that is new
    for (const g of changes.groups) for (const c of g.items) {
      if (c.table !== model.coefficients_shown) continue;
      for (const [name, index, column, was] of c.cells) {
        const at = [name, index, ...(column === null ? [] : [column])].join("|");
        if (!before.has(at)) before.set(at, was);  // changed in two files: what it was in the starter's comes first
      }
    }
    const at = (cell) => {
      const blank = cell < NO_CELL;
      const n = blank ? -cell - 2 : cell;
      const row = model.rows[Math.floor(n / width)];
      const column = model.columns[n % width];
      const text = row.values[column];
      return { cell: n, row, column, text, value: text.trim() === "" ? null : Number(text), was: before.get(`${row.name}|${row.index}|${column}`) ?? before.get(`${row.name}|${row.index}`) };
    };
    return { at, scale: scaleOf(model) };
  }, [model, changes]);
}

// One number that can be edited, in every cell it stands for. Enter saves it and goes to the number below; ×0.9 multiplies what is
// there. A number typed while the one before is on its way to the file waits for the answer, and is then an edit of what the file
// holds. It is sent wherever the keyboard is by then: only what is typed since it came back to the cell waits, or goes with Escape.
// Where it stands in a range of numbers, a key may be for all of them (select-cells.js).
export function Num({ cells, label, edit, narrow, box, kind }) {
  const [text, setText] = useState(null);  // what is typed and not confirmed yet; null when nothing is
  const [sent, setSent] = useState(null);  // what is confirmed and not in the file yet
  const [inside, setInside] = useState(false);
  const own = useRef(null);
  // the same for the code that waits for an answer. next: what is confirmed and waits for it. saw: the cells as they
  // were when the typing began: the server refuses if the file has moved on
  const [live, setLive] = useState(() => ({ text: null, next: null, saw: cells, inside: false, clicked: false, sending: false }));
  const [from, setFrom] = useState(null);  // the box whose typing this one goes on with
  const locked = useContext(Stopped), range = useContext(Chosen);
  const now = sent === null ? cells[0].text : sent;
  const changed = cells.some((c) => c.was !== undefined);
  const value = sent === null ? cells[0].value : sent === "" ? null : Number(sent);
  const put = (v) => { live.text = v; setText(v); if (range) range.typing(v, { cells, box: own.current, live, save }); };
  const focused = (on) => { live.inside = on; live.clicked = false; setInside(on); };
  const type = (e) => { if (live.text === null) live.saw = cells; put(e.target.value); };
  const save = async () => {
    focused(false);
    if (live.text !== null) {
      const typed = live.text.trim(), times = timesIn(typed);
      put(null);
      if (times && range && range.on) { range.change(...times); return; }
      live.next = times ? timesOf(times, value) : readNumber(typed) ?? typed;
      setSent(live.next);
    }
    if (live.sending) return;  // the loop below takes it
    live.sending = true;
    while (live.next !== null) {
      const to = live.next;
      const saw = live.saw;
      live.next = null;
      if (to === saw[0].text.trim()) continue;
      const each = new Map(saw.map((c) => [c.cell, { line: c.row.line, expect: c.row.key, column: c.column, was: c.text, value: to }]));
      const done = await edit("set_cells", { cells: [...each.values()] });
      live.saw = done ? saw.map((c) => ({ ...c, text: to })) : saw;
    }
    live.sending = false;
    setSent(null);
  };
  // The row was drawn at another place while somebody typed in it, by an edit that was on its way
  useLayoutEffect(() => {
    if (from) {
      own.current.focus();
      own.current.setSelectionRange(from.selectionStart, from.selectionEnd);
      put(live.text);
      return;
    }
    const num = range && range.goesOn(cells, own.current);
    if (num) { setLive(num.live); setText(num.live.text); setFrom(num.box); }
  }, [from]);
  // the cell got another number while the keyboard is in it and nothing is typed: the next key replaces all of it
  useLayoutEffect(() => { if (live.inside && live.text === null) own.current.select(); }, [now]);
  // the first click takes the whole number, so that what is typed replaces it, also after Enter opened it; the next one puts
  // the caret in it
  const press = (e) => {
    if (locked || document.activeElement === e.target && (live.clicked || live.text !== null)) return;
    e.preventDefault();
    e.target.focus();
    e.target.select();
    live.clicked = true;
  };
  const below = (step) => {
    const all = [...document.querySelectorAll(".sheet input.num")];
    const x = own.current.getBoundingClientRect();
    const next = all.filter((e) => { const b = e.getBoundingClientRect(); return step * (b.top - x.top) > 4 && b.left < x.right && b.right > x.left; });
    const to = step > 0 ? next[0] : next[next.length - 1];
    if (to) to.focus(); else own.current.blur();
  };
  const key = (e) => {
    if (e.altKey) return;  // for its row (move-terms.js)
    const { selectionStart, selectionEnd, value: said } = own.current;
    if (range && range.key(e, { typed: live.text, whole: selectionStart === 0 && selectionEnd === said.length, drop: () => put(null) })) return;
    if (e.key === "Enter" || e.key === "ArrowDown") { e.preventDefault(); below(1); }
    if (e.key === "ArrowUp") { e.preventDefault(); below(-1); }
    if (e.key === "Escape") { e.preventDefault(); put(null); requestAnimationFrame(() => own.current && own.current.blur()); }
  };
  const plain = Number.isNaN(value) ? now : fmt(value, narrow ? Math.abs(value) >= 10 ? 1 : 2 : 3);
  const was = changed ? cells.find((c) => c.was !== undefined).was : null;
  const title = `${label}${changed ? `, was ${was === "" ? "blank" : was}` : ""}${cells.length > 1 ? `, sets ${cells.length} numbers` : ""}`;
  return html`<input ref=${own} class=${`num${changed || sent !== null ? " edited" : ""}${value === 0 ? " zero" : ""}${narrow ? " nar" : ""}${box ? " box" : ""}${now === "" ? " blank" : ""} ${kind || ""}`}
    aria-label=${title} title=${title} inputmode=${range && onPhone.matches ? "none" : "decimal"} readonly=${locked} value=${text !== null ? text : inside ? now : plain}
    onMouseDown=${press}
    data-typed=${text !== null || null}
    onFocus=${(e) => { if (range) range.focused(e.target); if (locked) return; e.target.value = text === null ? now : text; focused(true); e.target.select(); }}
    onInput=${type} onBlur=${(e) => { if (range) range.left(e.target); if (own.current || !range) save(); }} onKeyDown=${key} />`;  // no own: it goes away (select-cells.js)
}

// the first number of a row, or of the rows under it that belong to the same term
function numberOf(row) {
  for (let at = row; at && (at === row || !at.matches(".row")); at = at.nextElementSibling) {
    const box = at.querySelector("input.num");
    if (box) return box;
  }
  return null;
}

const Empty = ({ span }) => html`<span class="td" style=${span ? `grid-column: span ${span}` : ""}></span>`;

export function Sheet({ step, edit, open, find, picked, setPicked, changes, turn }) {
  const model = step.model;
  const sheet = model.sheet;
  const numbers = useNumbers(model, changes);
  const terms = model.terms;
  const here = `${step.id}|${model.file}`;
  const [row, setRow] = useKept(`${here}|row`, null);  // the open row: {index, text} of its first term
  const [editing, write, shut] = useWriting();  // the term that is written: index and text as it was opened (edit-terms.js)
  const [opened, setOpened] = useKept(`${here}|opened`, {});  // heads that show each of their columns
  const [split, setSplit] = useState({});
  const [made, setMade] = useState([]);  // coefficients that are new: they show a number for each option, though all are 0
  const [everything, setEverything] = useKept(`${here}|everything`, false);
  const [zeros, setZeros] = useKept(`${here}|zeros`, false);
  const [extra, setExtra] = useState(false);  // the coefficients no term uses
  const [theirs, setTheirs] = useState(false);  // those no term of this spec names, that are read all the same
  const [block, setBlock] = useKept(`${here}|block`, "");
  const { view } = useContext(Spec);  // how the names of the formulas show
  const locked = useContext(Stopped);
  const range = useRange({ model, edit, locked, keep: (names) => setSplit((s) => ({ ...s, ...Object.fromEntries(names.map((name) => [name, true])) })) });
  const asked = useAsked(model, open, step.id);
  useEffect(() => { setSplit({}); }, [picked.join()]);
  const words = find.trim().toLowerCase();

  // of a schedule, the hours that its terms have for what is picked
  const hours = sheet.hours && { ...sheet.hours, ...sheet.hours.by_pick[sheet.hours.picks.map((i) => picked[i] || 0).join(",")] };

  // ---- the open row and the term being written. Both follow the term when others are put in or taken out above it
  const selected = placeOf(terms, row);
  const writing = placeOf(terms, editing);
  const copying = editing && editing.of ? placeOf(terms, editing.of) : null;  // the term that a copy is written of, under it
  const isNew = !!editing && editing.text === null && copying === null;
  const lost = !!editing && editing.text !== null && writing === null && !editing.saving && editing.changed;  // its term went from the file
  const pick = (i) => setRow(i === null ? null : { index: i, text: terms[i].text });
  const start = (i, at = null) => write(i === null ? {} : { index: i, text: terms[i].text, name: sheet.labels[i], at });
  const copy = (i) => {
    const { typed, at, own, like } = copyOf(new Names(model), terms[i].text), called = terms[i].comment ? `${terms[i].comment} (copy)` : null;
    write({ of: { index: i, text: terms[i].text }, typed, at, called, copy: { typed, called, own, like, label: sheet.labels[i] } });
  };
  const lines = useLines({ model, edit, range, locked, copy, opened: row, selected, pick });
  // how: what ended the writing (edit-terms.js). The keyboard goes to the first number of a term that has a new one, else back to its row
  const done = (held, how, made) => {
    shut(held);
    if (how === "left") return;
    focusOn(() => {
      const from = held.of && lines.own(placeOf(terms, held.of));
      if (held.text === null && how === "cancel") return from ? from.querySelector(".tb") : document.querySelector(".addterm");
      const at = document.querySelector(held.text === null ? ".sheet .row.sel" : `.sheet .row[data-term="${held.index}"]`);
      return at ? (made || how === "tab") && numberOf(at) || at.querySelector(".tb") : document.querySelector(`[aria-label="Edit term ${held.index + 1}"]`);
    });
  };
  const change = async ({ text, name, rows }) => {
    const held = editing, was = held.text;
    if (!await edit("set_term", { index: writing, text, name, expect: was, rows })) return false;
    setMade((names) => [...names, ...rows.map((r) => r.name)]);
    if (row && row.text === was) setRow({ index: writing, text: oneLine(text) });  // the open row stays open
    return true;
  };
  const addNew = async ({ text, name, rows }) => {
    if (!await edit("add_term", { text, name, rows, ...(copying !== null && { index: copying }) })) return false;
    if (copying === null) setMade((names) => [...names, ...rows.map((r) => r.name)]);
    setRow({ index: copying === null ? terms.length : copying + 1, text: oneLine(text) });
    return true;
  };
  const writer = (more) => html`<${TermEditor} key=${editing.text === null ? "new" : editing.index} model=${model} held=${editing} close=${(how, made) => done(editing, how, made)} numbersOf=${numbersOf} ...${more} />`;
  const writes = (n, title) => html`<div class="tr row" style="grid-template-columns: 34px minmax(0, 1fr)"><span class="rn">${n}</span><span class="rh writes">${writer({ title, word: "Add", save: addNew })}</span></div>`;
  // the name that is clicked gets the keyboard, for the keys of its line: Safari gives a button none
  const flipRow = (some, on) => pick(on ? null : some[0]);

  // ---- columns: a head for one alternative, or for the alternatives of one nest until it is opened
  const heads = [];
  const groups = sheet.groups.length ? sheet.groups : sheet.columns.map((c, i) => ({ name: c.name, code: c.id, first: i, count: 1 }));
  for (const g of groups) {
    const flip = () => setOpened({ ...opened, [g.code]: !opened[g.code] });
    if (g.count > 1 && opened[g.code]) {
      for (let i = 0; i < g.count; i++) heads.push({ name: `${i ? "" : `${g.name}: `}${sheet.columns[g.first + i].short}`, code: sheet.columns[g.first + i].id, id: sheet.columns[g.first + i].id, from: g.first + i, count: 1, flip: i ? null : flip, open: true });
    } else heads.push({ name: g.name, code: g.count > 1 ? `${plural(g.count, "alternative")}, click to see each` : sheet.columns[g.first].id, id: g.count > 1 ? g.code : sheet.columns[g.first].id, from: g.first, count: g.count, flip: g.count > 1 ? flip : null });
  }
  const nested = groups.some((g) => g.count > 1);
  const n = heads.length;
  const one = sheet.shape === "value" || sheet.shape === "hours";
  const said = heads.map((h) => h.flip ? `${h.name}${NBSP}${h.open ? "▾" : "▸"}` : h.name);  // the arrow stays with the last word
  const { wide, text: headText } = fitHeads(said, one ? 120 : sheet.shape === "keys" ? n > 9 ? 84 : 96 : nested ? 76 : n > 18 ? 62 : n > 10 ? 72 : n > 4 ? 96 : 118);
  const narrow = wide < 66, titles = heads.map((h) => h.name), ids = heads.map((h) => h.id);
  const cols = `34px minmax(${nameWidth(n > 18 ? 240 : 280)}, 1fr) repeat(${n}, ${wide}px)`;
  const minWidth = `calc(${nameWidth(n > 18 ? 240 : 280)} + ${34 + n * wide}px)`;

  // ---- cells
  const cellsOf = (ref) => ref.cells[ref.picks.map((i) => picked[i] || 0).join(",")] || [];
  // the numbers of a coefficient for what is picked: {heads: [{name, low, high}] by the heads of the table, scale}; null where it has none
  const refOf = useMemo(() => new Map(sheet.refs.flat().map((r) => [r.name, r])), [sheet]);
  const numbersOf = (name) => {
    const ref = refOf.get(name), cells = ref ? cellsOf(ref) : [];
    const sum = (name, all) => { const some = all.filter((v) => v !== null && !Number.isNaN(v)); return { name, low: some.length ? Math.min(...some) : null, high: some.length ? Math.max(...some) : null }; };
    const at = (some) => some.filter((c) => c >= 0).map((c) => numbers.at(c).value);
    if (ref) return { scale: numbers.scale, heads: ref.span === "each" ? groups.map((g) => sum(g.name, at(cells.slice(g.first, g.first + g.count)))) : [sum("", at(cells.slice(0, 1)))] };
    const rows = model.rows.filter((r) => r.name === name);  // no term reads it
    return { scale: numbers.scale, heads: [sum("", rows.flatMap((r) => model.columns.map((c) => (r.values[c] || "").trim() === "" ? null : Number(r.values[c]))))] };
  };
  // a row as a line of the range (select-cells.js): for each head, the cells that its number stands for, of which the blank ones only when all are
  const lineAt = (ref, label, term) => range.line({
    names: [label, ref ? ref.name : ""], heads: titles, ids, term, keep: () => ref && ref.span === "each" && !runOf(ref) ? ref.name : null,
    places: () => {
      const cells = ref ? cellsOf(ref) : [];
      const of = (some, more) => { const real = some.filter((c) => c >= 0), all = real.length ? real : some.filter((c) => c < NO_CELL); return all.length ? { cells: all.map(numbers.at), ...more } : null; };
      if (ref && ref.span === "each") return heads.map((h) => of(cells.slice(h.from, h.from + h.count)));
      const one = of(cells.slice(0, 1), { wide: ref && ref.span === "wide" && n > 1 });
      return heads.map((_, i) => i && !(one && one.wide) ? null : one);
    },
  });
  const number = (ids, label, more) => { const cells = ids.map(numbers.at); return html`<${Num} key=${boxOf(cells)} cells=${cells} label=${label} edit=${edit} ...${more || {}} />`; };
  // whether the term does anything for one of a head's options: what it is multiplied by may be 0 there
  const touches = (ref, h) => sheet.columns.slice(h.from, h.from + h.count).some((c) => !ref.off.includes(c.id));
  const td = (ids, h, ref, name, save = edit) => {
    const real = ids.filter((c) => c >= 0);
    const on = touches(ref, h);
    const some = real.length && real.length < ids.length;  // a nest where only some options have a number
    const label = `${name}, ${some ? sheet.columns.slice(h.from, h.from + h.count).filter((_, i) => ids[i] >= 0).map((c) => c.name).join(", ") : h.name}${on ? "" : " (0 whatever the coefficient: the term does not hold for this alternative)"}`;
    const colour = (v) => on ? shade(v, ref, numbers.scale) : "transparent";
    const of = some ? html`<span class="of">${real.length} of ${ids.length}</span>` : null;
    const blank = ids.filter((c) => c < NO_CELL);
    if (!real.length) return blank.length ? html`<span class="td">${number(blank, label, { narrow, edit: save })}</span>` : html`<${Empty} />`;
    const values = real.map((c) => numbers.at(c).value);
    const lo = Math.min(...values);
    const hi = Math.max(...values);
    if (lo === hi || real.length === 1) return html`<span class=${`td${of ? " part" : ""}`} style=${`background: ${colour(values[0])}`}>${number(real, label, { narrow, edit: save })}${of}</span>`;
    return html`<span class=${`td${of ? " part" : ""}`} style=${`background: ${lo * hi < 0 ? "transparent" : colour((lo + hi) / 2)}`}><button class="many" title="They differ inside this group: click to see each" onClick=${h.flip}>${fmt(lo, 1)} to ${fmt(hi, 1)}</button>${of}</span>`;
  };
  // the options that a row of one number holds for, in a few words, and all of their names
  const whichOptions = (ref) => {
    if (sheet.shape === "keys") return [`one value, not by ${amountName(sheet.key)}`, ""];
    if (!ref.off.length) return ["one coefficient for the whole row", ""];
    const on = sheet.columns.filter((c) => !ref.off.includes(c.id)).map((c) => c.name);
    const off = sheet.columns.filter((c) => ref.off.includes(c.id)).map((c) => c.name);
    const named = on.length <= off.length ? on.join(" and ") : `every alternative but ${off.join(" and ")}`;
    const said = Math.min(on.length, off.length) < 3 && named.length * 7 < n * wide - 220 ? named : `${on.length} of the ${sheet.columns.length} alternatives`;
    return [on.length ? `one coefficient, for ${said}` : "one coefficient, but the term is 0 for every alternative", `It holds for ${on.join(", ") || "none"}. The term is 0 for ${off.join(", ")}`];
  };
  // the columns that one number is drawn for, as they all hold it: [the first, the one after the last]; null where each has its own
  const runOf = (ref) => {
    const cells = cellsOf(ref), real = cells.filter((c) => c >= 0), each = heads.map((h) => cells.slice(h.from, h.from + h.count));
    const full = each.map((some) => some.every((c) => c >= 0)), from = full.indexOf(true), to = full.lastIndexOf(true) + 1;
    if (real.length <= 3 || (to - from) * wide <= 150 || split[ref.name] || made.includes(ref.name) || new Set(real).size !== real.length) return null;
    if (!full.slice(from, to).every(Boolean) || each.some((some, i) => !full[i] && some.some((c) => c >= 0))) return null;
    return new Set(real.map((c) => numbers.at(c).value)).size === 1 ? [from, to] : null;
  };
  const lineOf = (ref, label) => {
    const cells = cellsOf(ref);
    if (!cells.length || cells.every((c) => c === NO_CELL)) return html`<${Empty} span=${n} />`;
    if (ref.span === "wide") {
      const v = numbers.at(cells[0]).value;
      if (one) return html`<span class="td" style=${`background: ${shade(v, ref, numbers.scale)}`}>${number(cells, label)}</span>`;
      // columns that are a key's values: the term may hold for some of them only, so only the number is coloured
      const colours = heads.map((h, i) => (sheet.shape === "keys" ? i === 0 : touches(ref, h)) ? shade(v, ref, numbers.scale) : "transparent");
      const [says, all] = whichOptions(ref);
      return html`<span class="td" style=${`grid-column: span ${n}; background: ${bands(colours)}`}>${number(cells, label, { kind: "ea" })}<span class="ct" title=${all}>${says}</span></span>`;
    }
    if (ref.span === "first") return html`${td([cells[0]], heads[0], ref, label)}${n > 1 ? html`<${Empty} span=${n - 1} />` : null}`;
    const each = heads.map((h) => ({ h, cells: cells.slice(h.from, h.from + h.count) }));
    // a row stays as it is while its cells are edited: joined at once, it would take away the box that is typed in
    const save = (...its) => { setSplit((s) => ({ ...s, [ref.name]: true })); return edit(...its); };
    const cell = ({ h, cells: some }) => td(some, h, ref, label, save);
    const run = runOf(ref);
    if (run) {
      const [from, to] = run, real = cells.filter((c) => c >= 0), room = (to - from) * wide;  // the words get shorter with it
      const colours = each.slice(from, to).map(({ h }) => touches(ref, h) ? shade(numbers.at(real[0]).value, ref, numbers.scale) : "transparent");
      return html`${each.slice(0, from).map(cell)}<span class="td" style=${`grid-column: span ${to - from}; background: ${bands(colours)}`}>${number(real, label, { kind: "ea" })}
        ${room > 220 ? html`<span class="ct">${room > 330 ? `the same in ${real.length === cells.length ? "all" : "these"} ${real.length} columns` : `same in ${real.length}`}</span>` : null}<button class="link sm" onClick=${() => setSplit({ ...split, [ref.name]: true })}>Split</button></span>${each.slice(to).map(cell)}`;
    }
    return each.map(cell);
  };
  // the numbers of a term that is switched off: only read
  const stillOf = (refs) => {
    const [ref] = refs, cells = ref ? cellsOf(ref) : [];
    const still = (some, span = 1) => {
      const values = some.filter((c) => c >= 0).map((c) => numbers.at(c).value).filter((v) => v !== null), lo = Math.min(...values), hi = Math.max(...values);
      return html`<span class="td still" style=${`grid-column: span ${span}`}>${!values.length ? "" : lo === hi ? fmt(lo, narrow ? 2 : 3) : `${fmt(lo, 1)} to ${fmt(hi, 1)}`}</span>`;
    };
    if (refs.length > 1) return html`<span class="td still" style=${`grid-column: span ${n}`}>${refs.length} coefficients</span>`;
    if (ref && ref.span === "each") return heads.map((h) => still(cells.slice(h.from, h.from + h.count)));
    return html`${still(cells.filter((c) => c !== NO_CELL).slice(0, 1))}${n > 1 ? html`<${Empty} span=${n - 1} />` : null}`;
  };
  const offRow = (k) => html`<${OffRow} key=${`off ${k}`} lines=${lines} k=${k} label=${sheet.off[k].label} formula=${formulaOf(model, model.off[k], view, { made: madeIn(model, model.off[k]) })} cols=${cols}>${stillOf(sheet.off[k].refs)}<//>`;
  const isZero = (ref) => {
    const cells = cellsOf(ref);  // a number that was just emptied keeps its row in sight
    return cells.some((c) => c >= 0) && cells.filter((c) => c !== NO_CELL).map(numbers.at).every((c) => !c.value && c.was === undefined);
  };

  // ---- rows
  const has = (...said) => said.join(" ").toLowerCase().includes(words);
  const matches = (some, label) => !words || some.includes(writing) || some.includes(copying) || some.some((t) => has(sheet.labels[t], label || "", terms[t].text, ...[...madeIn(model, terms[t]).values()].flat().map((x) => x.text)));
  const rowOf = (some, cells, label, subs) => {
    lines.row(some);
    const t = terms[some[0]];
    const on = some.includes(selected), alone = some.length === 1;
    const name = label || sheet.labels[some[0]];
    const missing = some.flatMap((i) => terms[i].missing);
    const opens = (e) => { if (marked()) return; if (alone) start(some[0], pieceAt(e)); else flipRow(some, on); };
    return html`<div key=${some[0]} data-own=${some[0]}><div class=${`tr row${on ? " sel" : ""}`} style=${`grid-template-columns: ${cells.cols || cols}`} data-term=${some[0]} data-l=${missing.length ? null : cells.line}>
        <span class="rn" title="Choose the coefficients of this term">${some[0] + 1}</span>
        ${alone && writing === some[0] ? html`<span class="rh writes">${writer({ term: writing, title: `Term ${writing + 1}`, save: change })}</span>` : html`<span class="rh">
          <button class="tb" onClick=${(e) => { e.currentTarget.focus(); flipRow(some, on); }} onKeyDown=${(e) => { if (e.key === "F2") { e.preventDefault(); if (alone) start(some[0]); } }} aria-expanded=${on ? "true" : "false"}>
            <span class="tl" title=${lines.moves(some) ? "Click to open, drag to move" : null}>${name}${alone ? null : html`<span class="chip">${some.length} terms</span>`}</span></button>
          <span class="ft" onClick=${opens}>${formulaOf(model, t, view, { narrow: !!cells.cols, made: madeIn(model, t) })}</span>
          ${alone ? null : html`<span class="moreterms" onClick=${opens}>and ${plural(some.length - 1, "more term")}</span>`}</span>`}
        ${missing.length ? html`<span class="td" style="grid-column: 3 / -1"><span class="warn">p.${missing[0]} has no coefficient yet</span>
          <button class="link sm" onClick=${() => edit("add_rows", { rows: newRows(model, missing[0], t.text) })}>Add it</button></span>` : cells.body}
      </div>
      ${on ? html`<${Detail} model=${model} some=${some} asked=${asked} lines=${lines} start=${start} notes=${notesOf(some)} writing=${writing} writer=${() => writer({ term: writing, title: `Term ${writing + 1}`, save: change })} />` : null}
      ${missing.length ? null : subs}
      ${some.includes(copying) ? writes(copying + 2, `A copy of term ${copying + 1}`) : null}</div>`;
  };
  // who else reads the numbers of the open row: an edit changes them too
  const notesOf = (some) => {
    const mine = new Set(some.flatMap((t) => sheet.refs[t].flatMap(cellsOf)).filter((c) => c >= 0));
    const others = terms.filter((t) => !some.includes(t.index) && sheet.refs[t.index].some((r) => cellsOf(r).some((c) => mine.has(c)))).map((t) => t.index + 1);
    const out = [];
    if (others.length) out.push(`${others.length === 1 ? "Term" : "Terms"} ${others.slice(0, 6).join(", ")}${others.length > 6 ? ` and ${others.length - 6} more` : ""} ${others.length === 1 ? "uses" : "use"} the same ${mine.size === 1 ? "number" : "numbers"}, so an edit here changes ${others.length === 1 ? "both" : "them all"}.`);
    sheet.picks.forEach((p, i) => {
      if (p.options.length < 2) return;
      const reads = some.flatMap((t) => sheet.refs[t]).filter((r) => r.picks.includes(i));
      const shares = p.options.filter((_, o) => o !== (picked[i] || 0) && reads.some((r) => (r.cells[r.picks.map((k) => k === i ? o : picked[k] || 0).join(",")] || []).some((c) => mine.has(c))));
      if (!reads.length) { if (mine.size) out.push(`The same for every ${p.name.toLowerCase()}.`); return; }
      if (!shares.length) return;
      const all = shares.length === p.options.length - 1;
      out.push(`Some of these coefficients also hold for ${all ? `every other ${p.name.toLowerCase()}` : shares.map((o) => o.name).join(", ")}.`);
    });
    for (const t of some) for (const name of terms[t].coefficients) {
      const note = model.rows.find((r) => r.name === name && r.note);
      if (note) out.push(`${name}: ${note.note}`);
    }
    return [...new Set(out)];
  };

  let left = 0;
  let hidden = 0;
  const limit = (rows) => {
    if (everything || rows.length <= ROWS_SHOWN + 5) return rows;
    const most = Math.max(ROWS_SHOWN, ...[selected, writing, copying].map((t) => rows.findIndex(({ some }) => some && some.includes(t)) + 1));
    left += rows.length - most;
    return rows.slice(0, most);
  };
  const body = (some) => {
    const refs = sheet.refs[some[0]];
    const label = sheet.labels[some[0]];
    if (refs.length < 2) return rowOf(some, { line: lineAt(refs[0], label, some[0]), body: refs.length ? lineOf(refs[0], label) : html`<${Empty} span=${n} />` });
    const subs = refs.map((r) => html`<div class="tr sub" style=${`grid-template-columns: ${cols}`} data-l=${lineAt(r, `${label}, ${r.label}`, some[0])}><span></span><span class="subname" title=${r.name}>${r.label}</span>
      ${lineOf(r, `${label}, ${r.label}`)}</div>`);
    return rowOf(some, { body: html`<${Empty} span=${n} />` }, null, subs);
  };
  const head = (title, top) => html`<div class="tr th" style=${`grid-template-columns: ${cols}`} data-h=${range.count}><span></span><${Title} name=${title} top=${top} />
    ${heads.map((h, i) => html`<span class="hc" title=${`${h.code}. Click beside the name to choose the column`} style=${headText[i]}>${h.flip ? html`<button class="hb" onClick=${h.flip} aria-expanded=${h.open ? "true" : "false"}>${h.name}${NBSP}<span aria-hidden="true">${h.open ? "▾" : "▸"}</span></button>` : h.name}</span>`)}</div>`;

  let tables;
  const offs = model.off.filter((x) => !words || has(sheet.off[x.index].label, x.text));
  if (sheet.shape === "hours") tables = html`<${Hours} sheet=${sheet} hours=${hours} picked=${picked} cellsOf=${cellsOf} numbers=${numbers} number=${number} rowOf=${rowOf} matches=${matches} words=${words} range=${range} switched=${offs.map((x) => offRow(x.index))} />`;
  else {
    const few = sheet.rows.length <= 8;  // a small table shows all it has, such as the constant of a new model at 0
    const shown = new Set(sheet.rows.filter((some) => {
      if (words) return matches(some);
      if (few) return true;
      const refs = sheet.refs[some[0]];
      const zero = refs.length === 1 && isZero(refs[0]) && !some.includes(selected);
      if (zero) hidden++;
      return !zero || zeros;
    }));
    const every = hidden === sheet.rows.length && !zeros;  // nothing else would show
    if (every) hidden = 0;
    // the rows, {some} of terms and {off} of one that is switched off, which stands where the file has it
    const under = (t) => offs.filter((x) => x.after === t).map((x) => ({ off: x.index }));
    const kept = [...under(-1), ...sheet.rows.flatMap((some) => [...(every || shown.has(some) ? [{ some }] : []), ...some.flatMap(under)])];
    const section = (key, title, mine, top, drawn = mine) => {
      lines.table(mine.filter((x) => x.some).map((x) => x.some));
      return html`<section key=${key}>${head(title, top)}${drawn.map((x) => x.some ? body(x.some) : offRow(x.off))}</section>`;
    };
    if (sheet.blocks) {
      const all = sheet.blocks;
      const pickBlock = (id) => { if (id === block || !leave()) return; if (editing) shut(editing); setBlock(id); };
      const shows = all.options.filter((o) => !block || o.id === block).map((o) => [o, kept.filter((x) => (x.some ? all.of[x.some[0]] : all.off[x.off]) === o.id)]).filter(([, mine]) => mine.length);
      tables = html`<${Segments} inner name=${all.name} options=${[{ id: "", name: "Everyone" }, ...all.options]} on=${block || ""} pick=${pickBlock} />
        ${shows.map(([o, mine], i) => section(o.id, o.name, mine, !i))}`;
    } else tables = section("terms", "Term", kept, true, limit(kept));
    if (words && !kept.length) tables = html`${tables}<p class="mut none">Nothing matches.</p>`;
  }
  range.showAll = left ? () => setEverything(true) : null;
  const unused = sheet.unused || [], elsewhere = sheet.elsewhere || [];
  const others = elsewhere.every((x) => x.steps.length) ? `other steps use` : `used elsewhere`;
  const longest = hours ? Math.max(0, ...hours.parts.map((p) => p.hours.length)) : 0;
  const least = longest ? `${Math.max(1090, longest > 20 ? 274 + longest * 48 : 0)}px` : minWidth;
  return html`<${Chosen.Provider} value=${range}><div class="sheet" tabindex="-1" ...${lined(lines)}><div style=${`min-width: ${least}`}>
    ${model.shared_with.length ? html`<p class="note">${model.shared_with.map(labelOf).join(" and ")} ${model.shared_with.length === 1 ? "uses" : "use"} the same coefficients, so an edit here changes ${model.shared_with.length === 1 ? "both" : "them all"}.</p>` : null}
    ${tables}
    ${isNew ? writes(terms.length + 1, "New term") : null}
    ${lost ? html`<div class="det new"><p class="warn">The file no longer has the term you are editing (it was term ${editing.index + 1}).</p>${writer({ title: "Your term", word: "Add as a new term", save: addNew })}</div>` : null}
    <div class="below">
      ${left ? html`<button class="link" onClick=${() => setEverything(true)}>Show the other ${left} rows</button>` : null}
      ${hidden ? html`<button class="link" onClick=${() => setZeros(!zeros)}>${zeros ? "Hide" : "Show"} ${plural(hidden, "row")} that ${hidden === 1 ? "is" : "are"} all 0</button>` : null}
      ${model.key && !isNew ? html`<button class="link addterm" onClick=${() => start(null)}>Add a term</button>` : null}
      ${elsewhere.length ? html`<button class="link" aria-expanded=${theirs ? "true" : "false"} onClick=${() => setTheirs(!theirs)}>${theirs ? "Hide" : "Show"} ${plural(elsewhere.length, "coefficient")} ${others}</button>` : null}
      ${unused.length ? html`<button class="link" aria-expanded=${extra ? "true" : "false"} onClick=${() => setExtra(!extra)}>${extra ? "Hide" : "Show"} ${plural(unused.length, "coefficient")} no term uses</button>` : null}
    </div>
    <${Legend} model=${model} />
    ${theirs ? html`<${Elsewhere} model=${model} list=${elsewhere} />` : null}
    ${extra ? html`<${Unused} model=${model} rows=${unused.map((i) => model.rows[i])} edit=${edit} />` : null}
    <${Files} model=${model} />
    <${Grip} range=${range} /><${Pointed} model=${model} />
  </div></div><${RangeBar} range=${range} rows=${() => html`<${OffLink} lines=${lines} />`} /><${Pad} range=${range} turns=${{ undo: step.undo, turn }} /><//>`;
}

// The open row: what each name of its formula is, and what can be done with the term. A row of several terms has the formula of each
// here, which is written in this place
function Detail({ model, some, asked, lines, start, notes, writing, writer }) {
  const { view } = useContext(Spec), own = useRef(null);
  useLayoutEffect(() => { own.current.closest("[data-own]").scrollIntoView({ block: "nearest" }); }, []);  // it may open out of sight
  const refs = [...new Set(some.flatMap((t) => model.terms[t].tokens.map((k) => k.ref).filter(Boolean)))].filter((r) => model.brief[r]);
  const at = `t${some[0]}`, alone = some.length === 1, moves = html`<${MoveTools} lines=${lines} some=${some} />`;
  const tools = (i) => html`<${TermTools} lines=${lines} i=${i} start=${start}>${alone ? moves : null}<//>`;
  return html`<div class="det" data-writes ref=${own}>
    ${alone ? null : some.map((i) => writing === i ? html`<div class="dl" key=${i}><span class="mut sm">${i + 1}</span>${writer()}</div>` :
      html`<div class="dl" key=${i}><span class="mut sm">${i + 1}</span><span class="ft" onClick=${(e) => { if (!marked()) start(i, pieceAt(e)); }}>${formulaOf(model, model.terms[i], view, { made: madeIn(model, model.terms[i]) })}</span>${tools(i)}</div>`)}
    <${Briefs} model=${model} refs=${refs} ask=${asked.ask(at)} on=${asked.on(at)} />
    ${asked.answer(at)}
    ${notes.map((t) => html`<p class="sm why">${t}</p>`)}
    ${alone ? tools(some[0]) : html`<span class="tools">${moves}</span>`}
  </div>`;
}

// What a coefficient is multiplied by, hour by hour, in words (shape_of in ui/schedule_hours.py), or as the spec writes it
function eachHour({ shape, text }, word, unit, name) {
  const { is, at, times, most } = shape;
  const by = (x) => `${most ? `, ${most} at most` : ""}${x === 1 ? "" : `, times ${fmt(x)}`}`;
  if (is === "later") return `for each ${unit} ${times > 0 ? word.more : word.less}${by(Math.abs(times))}`;
  if (is === "before" || is === "after") return `for each ${unit} ${word[is]} ${name(at)}${by(times)}`;
  if (is === "sqrt_before" || is === "sqrt_after") return `times the square root of the ${unit}s ${word[is.slice(5)]} ${name(at)}${by(times)}`;
  if (is === "from") return `for each ${unit} away from ${name(at)}${by(times)}`;
  if (is === "same") return `in the coloured ${unit}s${by(times)}`;
  return `times ${text}`;
}

// A schedule: the hour of leaving, the hour of getting back and the hours away, each with a column for every hour
function Hours({ sheet, hours, picked, cellsOf, numbers, number, rowOf, matches, words, range, switched }) {
  const { clock, lasts, parts, pairs, rest, off, common } = hours;  // clock: a period -> the hour at which it begins; lasts: its hours
  const unit = clock && lasts === 1 ? "hour" : clock && lasts === 0.5 ? "half hour" : "period", an = unit === "hour" ? "an" : "a";
  const cellOf = (t) => sheet.refs[t][0] ? cellsOf(sheet.refs[t][0]).filter((c) => c !== NO_CELL) : [];
  const valueOf = (t) => { const c = cellOf(t)[0]; return c >= 0 ? numbers.at(c).value || 0 : 0; };
  // the chances that the terms that hold for everyone give on their own, added up over the pairs of hours on offer
  const chance = useMemo(() => {
    const u = { start: {}, end: {}, duration: {} };
    for (const p of parts) for (const r of p.rows) if (r.common) {
      const add = (i, x) => { u[p.by][p.hours[i]] = (u[p.by][p.hours[i]] || 0) + x; };
      if (r.each) r.each.factors.forEach((f, i) => add(i, valueOf(r.terms[0]) * f));
      for (const run of r.runs) for (let i = run.from; i < run.from + run.count; i++) add(i, valueOf(run.term));
    }
    if (!Object.values(u).some((x) => Object.keys(x).length)) return null;
    const out = { start: {}, end: {}, duration: {} };
    let all = 0;
    for (const [s, e] of pairs) {
      const w = Math.exp((u.start[s] || 0) + (u.end[e] || 0) + (u.duration[e - s] || 0));
      out.start[s] = (out.start[s] || 0) + w;
      out.end[e] = (out.end[e] || 0) + w;
      out.duration[e - s] = (out.duration[e - s] || 0) + w;
      all += w;
    }
    for (const k of Object.keys(out)) for (const h of Object.keys(out[k])) out[k][h] /= all;
    return out;
  }, [sheet, numbers, picked]);
  let some = 0;
  const lineAt = (label, name, heads, term, places, ids) => range.line({ names: [label, name], heads, ids, term, places, keep: () => null });
  const nameOf = (t) => (sheet.refs[t][0] || { name: "" }).name, placeOf = (cells, wide = false) => cells.length ? { cells: cells.map(numbers.at), wide } : null;
  const fits = (r) => matches(r.terms, r.label), drawn = (p) => p.rows.some(fits);
  const tables = parts.map((p) => {
    const m = p.hours.length;
    const cols = `34px minmax(${nameWidth(240)}, 1fr) repeat(${m}, minmax(${m > 20 ? 48 : 43}px, 48px))`;
    const word = PARTS[p.by];
    const rows = p.rows.filter(fits);
    if (!rows.length) return null;
    some += rows.length;
    const top = chance ? Math.max(...Object.values(chance[p.by])) : 1;
    const away = p.by === "duration", known = away ? lasts : clock;
    const name = (h) => !known ? String(h) : away ? String(h * lasts) : hourName(clock[h]);
    const heads = p.hours.map((h) => !away && clock && clock[h] % 12 ? `${name(h).split(" ")[0]} ${clock[h] % 24 < 12 ? "am" : "pm"}` : name(h));  // each its own, where 6 is in the table twice
    return html`<section key=${p.by}>
      <div class="tr th" style=${`grid-template-columns: ${cols}`} data-h=${range.count}><span></span><${Title} name=${known ? word.title : word.title.replace(" at", ", period").replace("Hours away", "Periods away")} top=${p === parts.find(drawn)} />
        ${p.hours.map((h) => html`<span class="hc mid">${name(h)}</span>`)}</div>
      ${chance && !words ? html`<div class="tr cbars" style=${`grid-template-columns: ${cols}`}><span></span><span class="sm mut barsay">Probability, from the terms that hold for ${common}</span>
        ${p.hours.map((h) => { const c = chance[p.by][h] || 0; return html`<span class="bar" title=${`${name(h)}: ${(c * 100).toFixed(1)}%`}><span style=${`height: ${Math.max(1, 30 * c / top).toFixed(1)}px`}></span></span>`; })}</div>` : null}
      ${rows.map((r) => {
        const label = r.label || sheet.labels[r.terms[0]];
        const line = lineAt(label, nameOf(r.terms[0]), heads, r.terms[0], () => {
          if (r.each) { const one = placeOf(cellOf(r.terms[0]), true); return heads.map(() => one); }
          const runs = r.runs.map((run) => [run.from, run.from + run.count, placeOf(cellOf(run.term))]);
          return heads.map((_, i) => (runs.find(([from, to]) => i >= from && i < to) || [])[2] || null);
        }, p.hours.map(String));
        let body;
        if (r.each) {
          const v = valueOf(r.terms[0]);
          const cell = cellOf(r.terms[0]);
          const { factors, amounts } = r.each;
          const says = `${eachHour(r.each, word, unit, name)}${timesAmounts(amounts)}`;
          const how = { sign: 1, amounts };
          const sum = (f, i) => `${name(p.hours[i])}: ${fmt(v)} × ${fmt(f)} = ${fmt(v * f)}${timesAmounts(amounts)}`;
          body = html`<span class="td hourly" style=${`grid-column: span ${m}`}>
            <span class="hrs">${factors.map((f, i) => html`<i title=${sum(f, i)} style=${`background: ${shade(v * f, how, numbers.scale)}`}></i>`)}</span>
            <span class="stay">${cell.length ? number(cell, `${label}, ${says}. ${factors.slice(0, 2).map(sum).join("; ")}`, { kind: "ea" }) : null}<span class="ct">${says}</span></span></span>`;
        } else {
          let at = 0;
          body = r.runs.map((run) => {
            const gap = run.from - at;
            at = run.from + run.count;
            const v = valueOf(run.term);
            const cell = cellOf(run.term);
            const when = `${run.count > 1 ? `${name(p.hours[run.from])} to ${name(p.hours[at - 1])}` : name(p.hours[run.from])}${timesAmounts(run.amounts)}`;
            const long = m > 20 && run.count > 8;  // its middle may be off the screen: the number stays at the left
            const num = cell.length ? number(cell, `${label}, ${when}`, { narrow: run.count === 1, kind: long ? "ea" : "mid" }) : null;
            return html`${gap ? html`<${Empty} span=${gap} />` : null}<span class="td" style=${`grid-column: span ${run.count}; background: ${shade(v, { sign: 1, amounts: run.amounts }, numbers.scale)}`}>
              ${long ? html`<span class="stay">${num}</span>` : num}</span>`;
          });
          if (at < m) body.push(html`<${Empty} span=${m - at} />`);
        }
        return rowOf(r.terms, { cols, body, line }, label);
      })}</section>`;
  });
  // what the bars leave out, in words
  const apart = parts.flatMap((p) => p.rows).filter((r) => !r.common);
  const timesAmount = (r) => r.each ? r.each.amounts.length > 0 : r.runs.some((run) => run.amounts.length);
  const without = [apart.some((r) => !timesAmount(r)) && "the terms of some travellers only", apart.some(timesAmount) && `${apart.every(timesAmount) ? "the terms" : "those"} that multiply an amount`,
    rest.length && `${rest.length === 1 ? "the one" : `the ${rest.length}`} at the end that no single ${unit} decides, such as travel time`].filter(Boolean);
  const cols = `34px minmax(${nameWidth(280)}, 1fr) 120px`, heads = ["Value"];
  const loose = (title, terms, top) => terms.length ? html`<section><div class="tr th" style=${`grid-template-columns: ${cols}`} data-h=${range.count}><span></span><${Title} name=${title} top=${top} /><span class="hc">Value</span></div>
      ${terms.map((t) => {
        const refs = sheet.refs[t];
        const cellFor = (r) => { const c = cellsOf(r).filter((x) => x !== NO_CELL).slice(0, 1); return c.length ? html`<span class="td" style=${`background: ${off.includes(t) ? "transparent" : shade(numbers.at(c[0]).value, r, numbers.scale)}`}>${number(c, `${sheet.labels[t]}, ${r.label}`)}</span>` : html`<${Empty} />`; };
        const line = (r, label) => lineAt(label, r ? r.name : "", heads, t, () => [r ? placeOf(cellsOf(r).filter((x) => x !== NO_CELL).slice(0, 1)) : null]);
        return refs.length < 2 ? rowOf([t], { cols, line: line(refs[0], sheet.labels[t]), body: refs.length ? cellFor(refs[0]) : html`<${Empty} />` }) :
          rowOf([t], { cols, body: html`<${Empty} />` }, null, refs.map((r) => html`<div class="tr sub" style=${`grid-template-columns: ${cols}`} data-l=${line(r, `${sheet.labels[t]}, ${r.label}`)}><span></span><span class="subname" title=${r.name}>${r.label}</span>${cellFor(r)}</div>`));
      })}</section>` : null;
  const others = [...rest, ...off].filter((t) => matches([t])), loosely = others.filter((t) => rest.includes(t));
  const chosen = hours.picks.map((i) => sheet.picks[i].options[picked[i] || 0].name).join(", ");
  return html`${chance && !words ? html`<p class="note"><span>The bars show how likely each ${unit} would be if only the terms that hold for ${common} counted.${without.length ? ` They leave out ${without.length > 1 ? `${without.slice(0, -1).join(", ")}, and ${without[without.length - 1]}` : without[0]}.` : ""}</span></p>` : null}
    ${tables}
    ${loose(`Not tied to ${an} ${unit}`, loosely, !some)}
    ${loose(`Always 0 for ${chosen}`, others.filter((t) => off.includes(t)), !some && !loosely.length)}
    ${switched.length ? html`<section><div class="tr th" style=${`grid-template-columns: ${cols}`}><span></span><${Title} name="Switched off" top=${!some && !others.length} /><span class="hc">Value</span></div>${switched}</section>` : null}
    ${words && !some && !others.length && !switched.length ? html`<p class="mut none">Nothing matches.</p>` : null}`;
}

// A row of the CSV that no term names: its name and numbers
const unnamed = (model, r) => html`<span class="mono">${r.name}${r.index ? ` / ${r.index}` : ""}</span>
  <span class="mut sm">${model.columns.filter((c) => r.values[c]).slice(0, 6).map((c) => `${c === "value" ? "" : `${c} `}${r.values[c]}`).join(", ") || "blank"}</span>`;

// Those that are read all the same, by another step or by this one outside its terms: no Delete, which would break it
function Elsewhere({ model, list }) {
  return html`<div class="unused"><p class="mut sm">Rows of ${model.coefficients_shown} that no term of this spec names, but that are used.</p>
    ${list.map(({ row, steps }) => html`<div class="un" key=${model.rows[row].key}>${unnamed(model, model.rows[row])}
      <span class="used sm">${steps.length ? `Used by ${steps.map(labelOf).join(" and ")}` : "Used elsewhere in this model"}</span></div>`)}</div>`;
}

function Unused({ model, rows, edit }) {
  return html`<div class="unused"><p class="mut sm">Rows of ${model.coefficients_shown} that nothing in the project reads.</p>
    ${rows.map((r) => html`<div class="un" key=${r.key}>${unnamed(model, r)}
      <button class="link sm" aria-label=${`Delete row ${r.key}`} onClick=${() => edit("delete_row", { line: r.line, expect: r.key })}>Delete</button></div>`)}</div>`;
}

// Where the table is written: the spec, its CSV, and the files that project.yaml's coefficients: gives numbers by, in place
// of the CSV's. An edit of a starter's file copies it into the project first; a number of its CSV goes to a row of its own
export function Files({ model }) {
  const { numbers_go_to: to, coefficients_changed: over } = model;
  const from = (owned, stands) => owned ? stands ? "this project's own copy" : "this project's file" : "from the starter: the first edit copies it into this project";
  const files = [[model.file, from(model.owned, model.overrides)]];
  if (model.coefficients_shown) files.push([model.coefficients_shown, to ? html`from the starter, and stays as it is: a coefficient you change goes to <span class="mono">${to}</span>` : from(model.coefficients_owned, model.coefficients_overrides)]);
  for (const f of over || []) files.push([f.file, `gives ${f.rows} of these coefficients`]);
  return html`<div class="where">${files.map(([f, says]) => html`<p><span class="mono">${f}</span> <span>${says}</span></p>`)}</div>`;
}

// ---------------------------------------------------------------------- a household's joint choice
const setName = (types, names) => {
  const n = new Map();
  for (const t of types) n.set(t, (n.get(t) || 0) + 1);
  return first([...n].map(([t, c]) => `${c > 1 ? `${c} × ` : ""}${names.get(t).toLowerCase()}`).join(", "));
};
const COUNTS = ["", "", "Two people", "Three people", "Four people", "Five people", "Six people"];

export function Together({ step, edit, find, changes, turn }) {
  const model = step.model;
  const sheet = model.sheet;
  const numbers = useNumbers(model, changes);
  const range = useRange({ model, edit, locked: useContext(Stopped) });
  const alternatives = sheet.alternatives;
  const [day, setDay] = useState(alternatives[0].id);
  const names = new Map(sheet.types.map((t) => [t.id, t.name]));
  const words = find.trim().toLowerCase();
  const added = useRef(null), body = useRef(null);  // the number that was just added is brought in sight
  useEffect(() => {
    if (!added.current) return;
    const { alt, who, count } = added.current, named = who.map((t) => names.get(t)), day = alternatives.find((a) => a.id === alt).name;
    const labels = !who.length ? [`${count} people`] : who.length === 2 ? [named.join(" and "), named.reverse().join(" and ")] : sheet.sets.filter((s) => [...s.types].sort().join("|") === [...who].sort().join("|")).map((s) => setName(s.types, names));
    const box = [...body.current.querySelectorAll("[aria-label]")].find((e) => labels.some((l) => e.getAttribute("aria-label").startsWith(l)) && e.getAttribute("aria-label").includes(`, ${day}`));
    added.current = null;
    if (box) box.scrollIntoView({ block: "center" });
  }, [sheet.count]);
  const cell = (at, label) => at === undefined || at === NO_CELL ? html`<${Empty} />` : html`<span class="td" style=${`background: ${tint(numbers.at(at).value, numbers.scale)}`}>
    <${Num} key=${boxOf([numbers.at(at)])} cells=${[numbers.at(at)]} label=${label} edit=${edit} /></span>`;
  const head = (title, heads, cols) => html`<div class="tr th" style=${`grid-template-columns: ${cols}`} data-h=${range.count}><span></span><span class="bt">${title}</span>${heads.map((h) => html`<span class="hc">${h}</span>`)}</div>`;
  // cells: for each head, the number and what it is called
  const row = (label, heads, cells, cols) => {
    const line = range.line({ names: [label, ""], heads, ids: heads === who ? sheet.types.map((t) => t.id) : alternatives.map((a) => a.id), term: label, keep: () => null, places: () => cells.map(([at]) => at === undefined || at === NO_CELL ? null : { cells: [numbers.at(at)] }) });
    return html`<div class="tr plain" key=${label} style=${`grid-template-columns: ${cols}`} data-l=${line}><span></span><span class="tl pad">${label}</span>${cells.map(([at, name]) => cell(at, name))}</div>`;
  };
  const who = sheet.types.map((t) => t.name), days = alternatives.map((a) => a.name);
  const pairs = new Map(sheet.sets.filter((s) => s.types.length === 2).map((s) => [s.types.join("|"), s.cells]));
  const pairOf = (a, b) => pairs.get([a, b].sort().join("|")) || pairs.get([a, b].join("|")) || pairs.get([b, a].join("|")) || {};
  const sizes = [...new Set(sheet.sets.map((s) => s.types.length))].filter((k) => k !== 2).sort();
  const wide = `34px minmax(${nameWidth(270)}, 1fr) repeat(${sheet.types.length}, 88px)`;
  const three = `34px minmax(${nameWidth(270)}, 1fr) repeat(${alternatives.length}, 118px)`;
  const dayName = alternatives.find((a) => a.id === day).name;
  const fits = (label) => !words || label.toLowerCase().includes(words);
  return html`<${Chosen.Provider} value=${range}><div class="sheet" tabindex="-1" ...${ranged(range)}><div ref=${body} style=${`min-width: calc(${nameWidth(270)} + ${34 + sheet.types.length * 88}px)`}>
    ${pairs.size ? html`<section><${Segments} inner name="Kind of day" options=${alternatives} on=${day} pick=${setDay} />
      ${head("Two people do the same", who, wide)}
      <p class="note">Added when both have this kind of day. The table reads the same both ways.</p>
      ${sheet.types.filter((t) => fits(t.name)).map((t) => row(t.name, who, sheet.types.map((u) => [pairOf(t.id, u.id)[day], `${t.name} and ${u.name}, ${dayName}`]), wide))}</section>` : null}
    ${sizes.map((k) => { const rows = sheet.sets.filter((s) => s.types.length === k).map((s) => [setName(s.types, names), s.cells]).filter(([label]) => fits(label));
      const used = sheet.sets.filter((s) => s.types.length === k).flatMap((s) => Object.values(s.cells));
      return rows.length ? html`<section>${head(k === 1 ? "On their own" : `${COUNTS[k] || `${k} people`} do the same`, days, three)}
        ${new Set(used).size < used.length ? html`<p class="note">Some rows share one coefficient in the file, so they change together.</p>` : null}
        ${rows.map(([label, cells]) => row(label, days, alternatives.map((a) => [cells[a.id], `${label}, ${a.name}`]), three))}</section>` : null; })}
    ${sheet.everyone.length && fits("the whole household people") ? html`<section>${head("The whole household does the same", days, three)}
      ${sheet.everyone.map((s) => { const label = `${s.count} people${s.count === sheet.most ? " who choose together" : ""}`; return row(label, days, alternatives.map((a) => [s.cells[a.id], `${label}, ${a.name}`]), three); })}</section>` : null}
    <${Grip} range=${range} /></div>
    ${words ? null : html`<${NewGain} sheet=${sheet} edit=${edit} done=${(alt, who, count) => { setDay(alt); added.current = { alt, who, count }; }} />`}
    <${Legend} model=${model} />
    <${Files} model=${model} /></div><${RangeBar} range=${range} /><${Pad} range=${range} turns=${{ undo: step.undo, turn }} /><//>`;
}

// a number that the model does not have yet: for members of some types, or a whole household of so many, who do the same
function NewGain({ sheet, edit, done }) {
  const [form, setForm] = useState(null);  // null while it is closed; who: the types picked, or [] for the whole household
  const box = useRef(null), open = form !== null;
  useLayoutEffect(() => { if (open) box.current.querySelector("select").focus(); }, [open]);
  const sent = useDraft(form && form.value.trim() ? form.value : null, "number");
  const types = sheet.every_type;
  if (!open) return html`<div class="sadd"><button class="btn" onClick=${() => setForm({ alt: sheet.alternatives[0].id, who: types.length ? ["", ""] : [], count: "3", value: "" })}>Add a coefficient</button></div>`;
  const set = (more) => setForm({ ...form, ...more });
  const whole = !form.who.length, picked = form.who.filter(Boolean);
  const number = form.value.trim(), ready = number !== "" && !isNaN(number) && (whole ? /^\d+$/.test(form.count.trim()) : picked.length > 0);
  const add = async () => {
    if (!ready || !await sent(edit("add_gain", { alt: form.alt, value: number, ...(whole ? { all: form.count.trim() } : { types: picked }) }))) return;
    done(form.alt, picked, form.count.trim());
    setForm(null);
  };
  const pick = (k, id) => { const who = form.who.map((t, j) => j === k ? id : t); set({ who: who.every(Boolean) && who.length < sheet.at_once ? [...who, ""] : who }); };
  const list = (label, value, options, change) => html`<label class="sm">${label}<select value=${value} onChange=${(e) => change(e.target.value)}>${options.map(([v, word]) => html`<option value=${v}>${word}</option>`)}</select></label>`;
  return html`<div class="tnew" ref=${box} role="group" aria-label="A new coefficient" onKeyDown=${(e) => { if (e.key === "Enter" && e.target.tagName === "INPUT") add(); if (e.key === "Escape") setForm(null); }}>
    ${list("All of them choose", form.alt, sheet.alternatives.map((a) => [a.id, a.name]), (alt) => set({ alt }))}
    ${types.length ? list("Who", whole ? "all" : "some", [["some", "These people"], ["all", "The whole household"]], (v) => set({ who: v === "all" ? [] : ["", ""] })) : null}
    ${whole ? html`<label class="sm">People in it<input class="sbox" inputmode="numeric" value=${form.count} onInput=${(e) => set({ count: e.target.value })} /></label>` :
      form.who.map((id, k) => list(`Person ${k + 1}`, id, [["", "nobody"], ...types.map((t) => [t.id, t.name])], (v) => pick(k, v)))}
    <label class="sm">Adds to the utility<input class="sbox" inputmode="decimal" value=${form.value} onInput=${(e) => set({ value: e.target.value })} /></label>
    <span class="row-gap"><button class="btn strong" disabled=${!ready} onClick=${add}>Add</button><button class="link" onClick=${() => setForm(null)}>Cancel</button></span></div>`;
}

export function Fixed({ step }) {
  const { alternatives, rows } = step.model.sheet;
  const cols = `34px minmax(${nameWidth(270)}, 1fr) repeat(${alternatives.length}, 118px)`;
  return html`<div class="sheet"><div style=${`min-width: min(700px, calc(var(--names, 700px) + ${34 + alternatives.length * 118}px))`}><section>
    <div class="tr th" style=${`grid-template-columns: ${cols}`}><span></span><span class="bt">Fixed shares</span>${alternatives.map((a) => html`<span class="hc">${a.name}</span>`)}</div>
    <p class="note">The spec gives these shares as they are: nothing is weighed up.</p>
    ${rows.map((r) => html`<div class="tr plain" style=${`grid-template-columns: ${cols}`}><span></span><span class="tl pad">${r.name}</span>
      ${r.shares.map((v) => html`<span class="td" style=${`background: ${blue(((v || 0) * 0.45).toFixed(2))}`}><span class="ct share">${v ? `${(v * 100).toFixed(1)}%` : ""}</span></span>`)}</div>`)}
    </section><${Files} model=${step.model} /></div></div>`;
}
