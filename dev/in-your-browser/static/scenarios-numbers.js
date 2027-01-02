// A coefficient with several numbers on the Scenarios sheet. Its row takes one value for all of them, or says how many a scenario
// changes. Opened, it has a row for each number, in the columns of the sheet, or a table where they differ by two keys, for one scenario at
// a time (ui/scenario_numbers.py).
import { html, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { numberIn, readNumber, rowsOf } from "./clipboard.js";
import { and, Box, first, focusOn, fmt, plural, soft } from "./common.js";
import { timesIn, timesOf } from "./select-cells.js";
import { Cell, changesOf, NoCell, Row, Undo, whyNot } from "./scenarios-row.js";
import { isStudy, RANGE } from "./scenarios-study.js";
import { bandOf, ownerOf, Under } from "./scenarios-tree.js";

const FEW = 30;  // rows of numbers that show without being asked for
const EMPTY = { own: {}, theirs: {} };
const ANY = "*";

export const saidBy = (r, id) => r.numbers.said && r.numbers.said[id] || EMPTY;
const liveOf = ({ names, off }) => names.map((_, k) => k).filter((k) => !off.includes(k) || off.length === names.length);
const short = (v) => v.trim() === "" || Number.isNaN(Number(v)) ? v : fmt(Number(v));  // as it stands in a table
const nameOf = (r, k) => r.numbers.names[k];
const isTable = (r) => r.numbers.keys.length > 1;
// which number it is, in words: "2 cars", or "School, Bike"
export const wordsOf = ({ numbers }, k) => numbers.at[k].map((v, n) => {
  const [id, says] = numbers.keys[n][v];
  return id !== ANY ? says : numbers.keys[n].length > 1 || !numbers.by[n] ? "any other" : `every ${numbers.by[n]}`;
}).join(", ");
const textOf = (x) => typeof x === "string" ? x : x.text;  // of a study it is a cell
// what a scenario has for a number: its own, that of one that it starts from, or the project's
const hasOf = (r, id, k) => { const { own, theirs } = saidBy(r, id); return own[k] !== undefined ? textOf(own[k]) : theirs[k] ? theirs[k][0] : r.numbers.base[k]; };
// what an edit asks for, with each "times" worked out from what the number is now
export const worked = (r, id, asked) => !asked.values ? asked :
  { values: Object.fromEntries(Object.entries(asked.values).map(([name, v]) => [name, Array.isArray(v) ? timesOf(v, Number(hasOf(r, id, r.numbers.names.indexOf(name)))) : v])) };
const span = (texts) => { const all = texts.map(Number), a = Math.min(...all), b = Math.max(...all); return a === b ? fmt(a) : `${fmt(a)} to ${fmt(b)}`; };

// One of its numbers as a row of the sheet has it
function alone(r, k) {
  const cells = {}, below = {}, not = { ...r.not };
  for (const [id, { own, theirs, all }] of Object.entries(r.numbers.said || {})) {
    if (own[k] !== undefined) cells[id] = typeof own[k] === "string" ? { text: own[k], note: "", file: `scenarios/${id.slice(id.indexOf("/") + 1)}.yaml`, path: ["coefficients", r.model, nameOf(r, k)] } : own[k];
    else if (theirs[k]) below[id] = { text: theirs[k][0], from: theirs[k][1] };
    if (all) not[id] = `it varies with all the others: ${all.text}`;
  }
  return { ...r, id: `${r.part}/${r.model}/${nameOf(r, k)}`, name: nameOf(r, k), label: `${r.name} for ${wordsOf(r, k)}`, says: "", unit: "", base: r.numbers.base[k], path: ["coefficients", r.model, nameOf(r, k)], cells, below, not };
}

// What an edit did, for the bar. args: what was sent to set_numbers; before, after: the row as it was, and as it is
export function toldOf(before, after, columns, c, args) {
  const what = html`<b>${soft(before.name)}</b> in <b>${soft(c.name)}</b>`, live = liveOf(before.numbers), n = live.length;
  const which = "all" in args ? live : Object.keys(args.values).map((name) => before.numbers.names.indexOf(name));
  const value = "all" in args ? args.all : which.length === 1 ? Object.values(args.values)[0] : "", some = value || Object.values(args.values || {}).some(Boolean);
  const from = (k) => { const { theirs } = saidBy(after, c.id); return theirs[k] ? soft(theirs[k][1]) : "the project"; };
  const its = columns.filter((x) => !isStudy(x) && which.some((k) => ((saidBy(some ? after : before, x.id).theirs[k]) || [])[1] === c.name)).map((x) => x.name);
  const many = which.length === n ? `all ${n} numbers` : plural(which.length, "number");
  let words;
  if (which.length === 1) words = value ? html`${what}, ${wordsOf(before, which[0])}: ${value} now. It was ${hasOf(before, c.id, which[0])}. The other numbers stay as they are.` :
    html`${what}, ${wordsOf(before, which[0])}: as in ${from(which[0])} again, ${hasOf(after, c.id, which[0])}.`;
  else if (value) words = html`${what}: ${many} are ${value} now.`;
  else words = some ? html`${what}: ${many} are changed.` : html`${what}: ${many} are as in ${from(which[0])} again.`;
  return { row: "", its: [c.name, ...its], words: html`${words}${its.length ? html` ${and(its.map(soft))} ${its.length > 1 ? "follow" : "follows"}.` : ""}` };
}

// A block that was copied from a spreadsheet, as [line, column, text], or why it does not go in. fits(line, column): whether there is a
// number; null for a text that is one number alone, which the box takes by itself
function pasted(e, fits) {
  const rows = rowsOf(e.clipboardData.getData("text"));
  if (rows.length < 2 && rows[0].length < 2) return null;
  e.preventDefault();
  const out = [];
  for (const [i, row] of rows.entries()) for (const [j, text] of row.entries()) {
    const value = text && (numberIn(text) ?? readNumber(text));
    if (text && value === null) return { no: html`<b>${text}</b> is not a number, so nothing changed.` };
    if (fits(i, j)) out.push([i, j, value]);
    else if (text) return { no: html`${plural(rows.length, "row")} of ${plural(row.length, "number")} were copied, and there are not so many from here on. Nothing changed.` };
  }
  return { out };
}

// change(c, args): one edit of a scenario's numbers, {all} or {values}; tell(words): says something in the bar; put: as of any other row;
// shown: "" while closed, or the column whose numbers the table has; show(id)
export function Numbers({ r, shown, show, change, tell, latest, ...row }) {
  const { columns, grid, put, first: begins } = row, { numbers } = r, live = liveOf(numbers), n = numbers.names.length, isOpen = Boolean(shown);
  const [every, setEvery] = useState(false), box = useRef(null), able = columns.filter((c) => !whyNot(r, c));
  const open = (id, k = null) => {  // the keyboard goes to a number of this column
    const to = id || able.find((c) => c.id === latest()) || able.find((c) => r.cells[c.id]) || able[0] || columns[0];
    show(to.id || to);
    if (id) requestAnimationFrame(() => focusOn(() => {
      const all = box.current ? [...box.current.querySelectorAll(`input[data-column="${CSS.escape(id)}"]`)] : [], at = all.find((x) => k !== null && x.dataset.row === alone(r, k).id) || all[0];
      const table = at && at.closest(".num-sheet");
      if (table) table.scrollIntoView({ block: "start" });  // its heads stay in sight
      return at && { focus: () => { at.focus({ preventScroll: Boolean(table) }); at.select(); } };
    }));
  };
  const word = isOpen ? `Close the ${n} numbers` : `Show the ${n} numbers`, by = numbers.by.filter(Boolean).join(" and ");
  const head = html`<button class="num-fold" aria-expanded=${isOpen ? "true" : "false"} onClick=${() => isOpen ? show("") : open()}>${soft(r.name)}</button>`;
  const more = html`<button class="link num-show" onClick=${() => isOpen ? show("") : open()}>${word}</button>`;
  const each = (c, v, k) => { if (isStudy(c)) return put(c, alone(r, k), v); const x = v && readNumber(v), times = timesIn(v);
    return change(c, { values: { [nameOf(r, k)]: times || (x === null ? v : x) } }); };
  const place = (k) => numbers.at[k][0], list = numbers.names.map((_, k) => k).sort((a, b) => place(a) - place(b));
  const has = (k) => Object.values(numbers.said || {}).some(({ own }) => own[k] !== undefined);
  const few = every || n <= FEW ? list : list.filter((k, i) => i < FEW || has(k));
  const paste = (e) => {  // down over the numbers, and right over the scenarios
    if (!e.target.dataset.row) return;
    const i0 = few.findIndex((k) => alone(r, k).id === e.target.dataset.row), j0 = columns.findIndex((c) => c.id === e.target.dataset.column);
    if (isStudy(columns[j0])) return;
    const got = pasted(e, (i, j) => few[i0 + i] !== undefined && columns[j0 + j] && !isStudy(columns[j0 + j]));
    if (!got) return;
    e.target.blur();
    if (got.no) { tell(got.no); return; }
    const to = new Map();
    for (const [i, j, v] of got.out) to.set(j, { ...to.get(j), [nameOf(r, few[i0 + i])]: v });
    for (const [j, values] of to) change(columns[j0 + j], { values });
  };
  const next = (e) => {  // Enter and the arrows go down a column
    const { row: at, column } = e.target.dataset;
    if (!at || !["Enter", "ArrowDown", "ArrowUp"].includes(e.key)) return;
    const all = [...box.current.querySelectorAll(`input[data-column="${CSS.escape(column)}"]`)], to = all[all.indexOf(e.target) + (e.key === "ArrowUp" ? -1 : 1)];
    if (!to && e.key === "Enter") return;  // the last one: the box saves it, as any other
    e.preventDefault();
    e.stopPropagation();
    if (to) { to.focus(); to.select(); }
  };
  const table = isTable(r);
  return html`<${Row} ...${row} r=${{ ...r, unit: by && by !== "option" ? `by ${by}` : r.unit }} head=${head} more=${more} kind=${isOpen ? " opened" : ""}
      cell=${(c, its) => html`<${Whole} key=${c.id} ...${its} r=${r} live=${live} isOpen=${isOpen} open=${open} change=${change} every=${null} />`} />
    ${isOpen ? html`<div class="num-of" ref=${box} role="presentation">${table ? html`<${Table} r=${r} live=${live} columns=${able} on=${able.find((c) => c.id === shown) || able[0] || columns[0]} show=${show} change=${change} each=${each} tell=${tell} />` : html`<div role="presentation" onKeyDownCapture=${next} onPasteCapture=${paste}>
      ${few.map((k) => html`<${Row} key=${k} columns=${columns} all=${row.all} first=${begins} grid=${grid} fresh=${[]} changes=${row.changes} undo=${row.undo} put=${(c, _, v) => each(c, v, k)} r=${alone(r, k)} kind=" single"
        head=${html`<span>${wordsOf(r, k)}</span><span class="mono">${soft(nameOf(r, k).slice(r.name.length))}</span>`} />`)}
      ${few.length < n ? html`<div class="num-rest"><button class="link" onClick=${() => setEvery(true)}>Show the other ${n - few.length} numbers</button></div>` : null}</div>`}</div>` : null}`;
}

// The cell of the whole coefficient: one value for all of its numbers, or how many of them the scenario changes
function Whole({ r, live, c, k, columns, all: everyColumn, first: begins, hot, fresh, at, changes, put, undo, isOpen, open, change }) {
  const { own, theirs, all } = saidBy(r, c.id), study = isStudy(c), n = live.length, cell = r.cells[c.id], from = ownerOf(r, c.id);
  const [asked, setAsked] = useState(false), me = useRef(null);
  useLayoutEffect(() => { if (asked && me.current) { const to = me.current.querySelector("input"); if (to) to.focus(); } }, [asked]);
  const its = Object.keys(Object.keys(own).length ? own : study ? {} : theirs).map(Number), value = all ? all.text : cell ? cell.text : ((r.below || {})[c.id] || {}).text || "";
  const rest = study ? [] : Object.values(theirs), below = own && Object.keys(own).length && rest.length ? `; ${rest.length} more from ${rest[0][1]}` : "";
  const mixed = its.length > 0 && !value && !asked;
  if (whyNot(r, c) && !cell && !its.length) return html`<${NoCell} why=${whyNot(r, c)} first=${begins} />`;
  const { every } = r.numbers, label = `All ${n} numbers of ${r.name} in ${c.name}`;
  const save = (v) => {
    setAsked(false);
    if (study) return put(c, { ...r, id: all ? all.row : `${r.part}/${r.model}/${every || r.name}` }, v);
    const x = v && readNumber(v);
    return change(c, { all: x === null ? v : x });
  };
  const mine = changesOf(changes, (cell || c).file, ["coefficients", r.model]).filter((x) => String(x.key[2] || "").split("[")[0] === r.name);
  const texts = (x) => textOf(own[x] !== undefined ? own[x] : theirs[x][0]);
  const said = its.length === n && live.every((x) => its.includes(x)) ? `all ${n} ${study ? "vary" : "changed"}` : `${its.length} of ${n} ${study ? "vary" : "changed"}`;
  const heal = () => { save(""); focusOn(() => me.current && me.current.querySelector("input")); };
  const usual = everyColumn.find((x) => !isStudy(x) && x.name === c.extends);
  return html`<div class=${`scn-cell ${bandOf(r, columns, k)}${from && from === hot ? " lit" : ""}${fresh ? " fresh" : ""}${begins ? " first" : ""}`} role="cell" data-from=${from || null} ref=${me} onBlurCapture=${(e) => { if (e.target.tagName === "INPUT") setAsked(false); }}><div class="scn-in">
    ${mixed ? html`<button class="num-mixed" aria-label=${`${said} of ${r.name} in ${c.name}`} onClick=${() => open(c.id, its[0])}><b>${said}</b>${isOpen ? null : html`<small>${its.slice(0, 3).map((x) => `${wordsOf(r, x)}: ${texts(x)}`).join("; ")}${its.length > 3 ? "; …" : ""}${below}</small>`}</button>
        ${isOpen && !study && every ? html`<small class="num-all"><button class="link" onClick=${() => setAsked(true)}>One value for all</button></small>` : null}` :
      html`<${Box} value=${cell ? value : ""} save=${save} inputmode=${study ? null : "decimal"} number=${study ? null : String} aria-label=${label} placeholder=${study ? RANGE : value || `one value for all ${n}`} title=${cell && cell.note || null} data-row=${r.id} data-column=${c.id} />
        ${cell && cell.called ? html`<small>${cell.note}</small>` : value ? html`<small>for all ${n} numbers</small>` : null}`}
    ${!cell && from ? html`<small class="scn-from-it">from ${soft(from)}</small>` : null}
    ${mine.length ? html`<${Undo} its=${mine} says=${mine.length === 1 && mine[0].was !== null && value ? `was ${mine[0].was}` : cell && value ? "new" : "changed"} label=${label} undo=${undo} />` : null}</div>
    ${at && !isOpen && !mixed ? html`<${Under}>${study ? html`A range here is for <b>all ${n} numbers</b>, which vary together.` : value ? html`${cell ? "This is" : html`From <b>${soft(from)}</b>:`} the value of <b>all ${n} numbers</b>.` : html`A value here is for <b>all ${n} numbers</b>.`}
      ${all ? null : html`<button class="link" tabindex="-1" onClick=${() => { document.activeElement.blur(); open(c.id); }}>Give each its own ${study ? "range" : "value"}</button>`}
      ${cell && !study ? html`<button class="link" tabindex="-1" onClick=${heal}>Take ${usual ? "them" : r.base} from ${usual ? usual.name : "the project"} again</button>` : null}<//>` : null}</div>`;
}

// The lines and the columns of the table: the longer key goes down. at[line][column]: a number, or undefined; whole: the lines that have
// one number for every column
function layOut({ keys, at }) {
  const down = keys[1].length >= keys[0].length ? 1 : 0, across = 1 - down;
  const cells = keys[down].map(() => []);
  at.forEach((p, k) => { cells[p[down]][p[across]] = k; });
  const any = keys[across].findIndex(([id]) => id === ANY);
  const whole = cells.map((line) => any >= 0 && line[any] !== undefined && line.every((x, q) => q === any || x === undefined));
  const heads = keys[across].map((_, q) => q).filter((q) => q !== any || cells.some((line, i) => line[any] !== undefined && !whole[i]) || keys[across].length === 1);
  const words = (n, v) => n[v][0] === ANY ? "Any other" : first(n[v][1]);
  return { cells, any, heads, whole: whole.map((w) => w && heads.some((q) => q !== any)), line: (i) => words(keys[down], i), head: (q) => words(keys[across], q), across };
}

// The numbers of a coefficient with two keys, of one scenario at a time
function Table({ r, live, columns, on: c, show, change, each, tell }) {
  const { numbers } = r, { own } = saidBy(r, c.id), study = isStudy(c), it = layOut(numbers);
  const [sel, setSel] = useState(null);  // [line, column, line, column, by]: where it began, and where it goes to, as they are shown; by: "column" for a whole one
  const [text, setText] = useState(""), [only, setOnly] = useState(false);
  const drag = useRef(false), sheet = useRef(null);
  const given = Object.values(saidBy(r, c.id).theirs), n = numbers.names.length, count = Object.keys(own).length, some = only && count > 0, shows = (k) => k !== undefined && (!some || own[k] !== undefined);
  const lines = it.cells.map((_, i) => i).filter((i) => it.cells[i].some(shows));
  const seen = it.heads.filter((q) => !some || lines.some((i) => !it.whole[i] && shows(it.cells[i][q]))), heads = seen.length ? seen : it.heads.slice(0, 1);
  const at = (i, q) => it.cells[lines[i]][it.whole[lines[i]] ? it.any : heads[q]];
  const box = sel && { l0: Math.min(sel[0], sel[2]), l1: Math.max(sel[0], sel[2]), h0: Math.min(sel[1], sel[3]), h1: Math.max(sel[1], sel[3]), by: sel[4] };
  // a number that stands for every column is none of one column
  const inside = (i, q) => Boolean(box) && !(box.by === "column" && it.whole[lines[i]] && heads.length > 1) && i >= box.l0 && i <= box.l1 && q >= box.h0 && q <= box.h1;
  const chosen = box ? [...new Set(lines.flatMap((_, i) => heads.map((_, q) => inside(i, q) ? at(i, q) : undefined)))].filter((k) => live.includes(k)) : [];
  const many = box && (box.l0 !== box.l1 || box.h0 !== box.h1) && chosen.length > 0;
  const pick = (to) => { setSel(to); setText(""); };
  const write = (texts) => change(c, { values: Object.fromEntries(texts.map(([k, v]) => [nameOf(r, k), v])) });
  const all = () => {
    const times = timesIn(text), x = readNumber(text);
    if (!times && x === null) { tell(html`<b>${text}</b> is not a number, so nothing changed.`); return; }
    write(chosen.map((k) => [k, times || x]));
    setText("");
  };
  const paste = (e, i0, q0) => {
    const got = pasted(e, (i, q) => lines[i0 + i] !== undefined && heads[q0 + q] !== undefined && at(i0 + i, q0 + q) !== undefined);
    if (!got) return;
    if (document.activeElement) document.activeElement.blur();
    if (got.no) tell(got.no); else write(got.out.map(([i, q, v]) => [at(i0 + i, q0 + q), v]));
  };
  useEffect(() => { const up = () => { drag.current = false; }; addEventListener("pointerup", up); return () => removeEventListener("pointerup", up); }, []);
  const does = useRef(null);
  does.current = { copy: (e) => { e.preventDefault(); e.clipboardData.setData("text/plain", lines.slice(box.l0, box.l1 + 1).map((_, i) => heads.slice(box.h0, box.h1 + 1).map((_, q) => { const k = at(box.l0 + i, box.h0 + q); return k === undefined ? "" : hasOf(r, c.id, k); }).join("\t")).join("\n")); }, paste: (e) => paste(e, box.l0, box.h0) };
  useEffect(() => {  // of a block, which no box has
    if (!many || study) return;
    const act = (e) => { if (!document.activeElement || !document.activeElement.matches("input, textarea")) does.current[e.type](e); };
    addEventListener("copy", act);
    addEventListener("paste", act);
    return () => { removeEventListener("copy", act); removeEventListener("paste", act); };
  }, [Boolean(many), study]);
  const press = (e, i, q) => {
    if (e.shiftKey && sel) { e.preventDefault(); pick([sel[0], sel[1], i, q]); } else { drag.current = e.pointerType === "mouse" && !e.button; pick([i, q, i, q]); }
  };
  const over = (i, q) => { if (drag.current && sel && (sel[2] !== i || sel[3] !== q)) { document.activeElement.blur(); getSelection().removeAllRanges(); pick([sel[0], sel[1], i, q]); } };
  const next = (e) => {  // Enter and the arrows go down a column
    if (!["Enter", "ArrowDown", "ArrowUp"].includes(e.key) || !e.target.dataset.line) return;
    const by = e.key === "ArrowUp" ? -1 : 1, q = Number(e.target.dataset.head);
    let i = Number(e.target.dataset.line) + by;
    while (lines[i] !== undefined && at(i, q) === undefined) i += by;
    const to = lines[i] !== undefined && sheet.current.querySelector(`input[data-line="${i}"]${it.whole[lines[i]] ? "" : `[data-head="${q}"]`}`);
    if (!to && e.key === "Enter") return;
    e.preventDefault();
    e.stopPropagation();
    if (to) { to.focus(); to.select(); pick([i, q, i, q]); }
  };
  const cell = (k, i, q) => {
    const text = own[k] === undefined ? "" : textOf(own[k]), has = hasOf(r, c.id, k), from = saidBy(r, c.id).theirs[k], { all: together } = saidBy(r, c.id);
    return html`<${Box} key=${`${c.id} ${k}`} value=${text} placeholder=${study ? "" : fmt(Number(has))} title=${from ? `${has}, from ${from[1]}` : `${text ? `${text}. ` : ""}${numbers.base[k]} in the project`} save=${(v) => each(c, v, k)} inputmode=${study ? null : "decimal"} number=${study ? null : short} readonly=${Boolean(together)}
      aria-label=${`${r.name} for ${wordsOf(r, k)} in ${c.name}`} data-row=${alone(r, k).id} data-column=${c.id} data-line=${i} data-head=${q} onPasteCapture=${(e) => { if (!study) paste(e, i, q); }} />`;
  };
  const looks = (k, i, q) => `${own[k] !== undefined ? "own" : saidBy(r, c.id).theirs[k] ? "theirs" : ""}${many && inside(i, q) ? " in" : ""}`;
  const key = (n, word) => numbers.by[n] || word;
  return html`<section class="num-sheet" aria-label=${`The numbers of ${r.name}`} ref=${sheet} onKeyDown=${(e) => { if (e.key === "Escape") pick(null); }}>
    <div class="num-head"><span><b class="mono">${soft(r.name)}</b> in</span>${columns.length > 1 ? html`<div class="segs framed" role="group" aria-label="Whose numbers">${columns.map((x) => html`<button class=${`seg${x === c ? " on" : ""}`} aria-pressed=${x === c ? "true" : "false"} onClick=${() => { pick(null); show(x.id); }}>${soft(x.name)}</button>`)}</div>` : html`<b class="mono">${soft(c.name)}</b>`}
      <span class="mut">${saidBy(r, c.id).all ? `all vary together: ${saidBy(r, c.id).all.text}` : `${count ? `${count} of ${n} ${study ? "vary" : "changed"}` : "nothing changed"}${given.length ? `, ${given.length} from ${given[0][1]}` : ""}`}</span>
      <label><input type="checkbox" checked=${Boolean(some)} disabled=${!count} onChange=${(e) => { pick(null); setOnly(e.target.checked); }} />Only what is changed</label></div>
    <div class=${`num-bar${many && !study ? " on" : ""}`}>${many && !study ? html`<b>${plural(chosen.length, "number")}</b><span class="mut">${span(chosen.map((k) => hasOf(r, c.id, k)))}</span>
        <input class="sbox" aria-label="A value for all of them" placeholder="0 or ×0.9" value=${text} onInput=${(e) => setText(e.target.value)} onKeyDown=${(e) => { if (e.key === "Enter" && text.trim()) all(); }} />
        <button class="btn" disabled=${!text.trim()} onClick=${all}>Change all ${chosen.length}</button>
        ${chosen.some((k) => own[k] !== undefined) ? html`<button class="link" onClick=${() => write(chosen.filter((k) => own[k] !== undefined).map((k) => [k, ""]))}>${c.extends ? `As in ${c.extends} again` : "As in the project again"}</button>` : null}` :
      html`<span class="mut">${study ? html`Type a range in a number, such as <span class="mono">${RANGE}</span>.` : `Click a number to change it. For many at once, click the name of a row or a column, drag over a block, or paste from a spreadsheet.`}</span>`}</div>
    <div class="num-scroll"><table class="num-table"><thead><tr><td></td>${heads.map((h, q) => html`<th scope="col" key=${h} class=${many && box.l0 === 0 && box.l1 === lines.length - 1 && q >= box.h0 && q <= box.h1 ? "in" : ""}><button onClick=${() => pick([0, q, lines.length - 1, q, "column"])}>${it.head(h)}</button></th>`)}</tr></thead>
      <tbody onKeyDownCapture=${next}>${lines.map((l, i) => html`<tr key=${l}><th scope="row" class=${many && heads.every((_, q) => inside(i, q)) ? "in" : ""}><button onClick=${() => pick([i, 0, i, heads.length - 1])}>${it.line(l)}</button></th>
        ${it.whole[l] ? html`<td colspan=${heads.length} class=${looks(at(i, 0), i, sel && many ? box.h0 : 0)} onPointerDown=${(e) => press(e, i, e.shiftKey && sel ? sel[3] : 0)} onPointerEnter=${() => { if (sel) over(i, sel[3]); }}><div class="every">${cell(at(i, 0), i, 0)}<small>every ${key(it.across, "one")}</small></div></td>` :
          heads.map((h, q) => { const k = at(i, q); return k === undefined ? html`<td key=${h} class="none"></td>` : html`<td key=${h} class=${looks(k, i, q)} onPointerDown=${(e) => press(e, i, q)} onPointerEnter=${() => over(i, q)}>${cell(k, i, q)}</td>`; })}</tr>`)}</tbody></table></div></section>`;
}
