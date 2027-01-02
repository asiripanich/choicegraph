// A row of the Scenarios sheet, and a cell of it: what one scenario or study says of one thing.
import { html, useRef, useState } from "./vendor/preact-htm.js";
import { few } from "./scenarios-forms.js";
import { Box, focusOn, sentence, soft } from "./common.js";
import { isStudy, LIKE, pathIn, RANGE } from "./scenarios-study.js";
import { bandOf, ownerOf, Tip, valueOf, wordOf } from "./scenarios-tree.js";

// what the bar lists about one cell: the change of its key, or of those under it
export const changesOf = (changes, file, path) => changes.groups.flatMap((g) => g.items).filter((c) =>
  c.key && c.file === file && path.every((k, i) => String(c.key[i]) === String(k)));

// What a cell was, and the way back. its: the changes that this is about
export const Undo = ({ its, says, label, undo }) => html`<span class="scn-was"><span>${says.length > 30 ? "changed" : says}</span>
  <button class="link" aria-label=${`Undo ${label}`} onClick=${() => undo({ items: its.map((x) => x.id), made_here: its.some((x) => x.here) })}>Undo</button></span>`;

// Who a change is for: everybody, or a segment of the project. Another one gets a row of its own for the same thing
function WhoFor({ r, groups, pick }) {
  const said = (g) => g.not ? `${g.name}: ${g.not}` : g.says ? `${g.name}: ${g.says}` : g.name;
  const [at, setAt] = useState(0);  // the box goes back to what this row is for
  const to = (e) => { const group = e.target.value; setAt(at + 1); if (group !== r.group) pick(group); };
  return html`<label class=${`scn-for${r.group ? " some" : ""}`}><span class="sr-only">Who ${r.name} changes for</span><span class="scn-for-said" aria-hidden="true">${r.group ? html`For ${soft(r.group)}` : "For everybody"}</span>
    <select key=${at} value=${r.group || ""} onChange=${to}><option value="">For everybody</option>
      ${groups.map((g) => html`<option value=${g.name} disabled=${Boolean(g.not)}>${said(g)}</option>`)}
      ${r.group && !groups.some((g) => g.name === r.group) ? html`<option value=${r.group}>${r.group}</option>` : null}
      ${groups.length ? null : html`<option value="?" disabled>To pick a group, save one as a segment on the Results tab</option>`}</select></label>`;
}

// columns: those that are shown, of all; elsewhere: the scenarios that change it, when none of them is shown; drop: takes out a row that no scenario has a cell in; fresh: the scenarios whose value the last edit changed; addFor(row, group): a row
// for the same thing and other people; every: of a row for a group, that for everybody; note: what goes on with everybody's number;
// not beside the button that takes out a row, which would move under a click as the next answer takes the note away
// head: what stands at its left in place of its name, and more: under its words; kind: a class more; cell(c, its): what stands in a column in place of a Cell
export function Row({ r, columns, all = columns, first, grid, fresh, changes, put, undo, drop, groups, addFor, every, elsewhere, note, head, more, kind = "", cell }) {
  const [hot, setHot] = useState("");  // the scenario whose band the pointer or the keyboard is on
  const [at, setAt] = useState(null);  // the column whose cell has the keyboard
  const on = (e) => { const cell = e.target.closest(".scn-cell"); setHot(cell ? cell.dataset.from || "" : ""); return cell; };
  const files = r.part === "inputs" || r.part === "skim files";
  return html`<div class=${`scn-row${r.group ? " group" : ""}${kind}`} role="row" style=${grid} onPointerOver=${on} onPointerLeave=${() => setHot("")} onFocusCapture=${(e) => { const cell = on(e); setAt(cell && e.target.dataset.column || null); }} onBlurCapture=${() => { setAt(null); setHot(""); }}>
    <div class="scn-what" role="rowheader">${head || html`<span class="mono">${soft(r.name)}</span>`}${r.says ? html`<small>${r.says}</small>` : null}${more || null}
      ${elsewhere ? html`<small>changed in ${few(elsewhere)}</small>` : null}
      ${r.there ? null : html`<small class="warn">The project has no such ${r.part === "constants" ? "constant" : r.part === "coefficients" ? "coefficient" : r.part === "inputs" ? "table" : r.part === "steps" ? "model" : "option"}.</small>`}
      ${r.whose ? html`<${WhoFor} r=${r} groups=${groups} pick=${(group) => addFor(r, group)} />` : null}
      ${!Object.keys(r.cells).length && drop ? html`<button class="link sm" onClick=${drop}>Take out the row</button>` : note ? html`<small class="scn-note">${sentence(note)}</small>` : null}</div>
    ${r.group ? html`<div class="scn-base" role="cell">${every ? html`<small>as everybody</small>` : html`<span>${r.unit === "times" ? "times " : ""}${r.base}</span><small>for everybody</small>`}</div>` : html`<div class="scn-base" role="cell"><span class=${files ? "mono" : ""} title=${r.base}>${r.unit === "times" ? "times " : ""}${files ? soft(r.base) : r.base}</span>${r.unit && r.unit !== "times" ? html`<small>${r.unit}</small>` : null}${r.holds ? html`<small>${r.holds}</small>` : null}</div>`}
    ${columns.map((c, k) => {
      const its = { r, every, c, k, columns, all, first: c === first, hot, fresh: fresh.includes(c.name), at: at === c.id, changes, put, undo };
      return cell ? cell(c, its) : html`<${Cell} key=${c.id} ...${its} />`;
    })}</div>`;
}

// Why a column has no cell in a row, "" where it has one; and what stands there
export const whyNot = (r, c) => (r.not || {})[c.kind] || (r.not || {})[c.id] || "";
export const NoCell = ({ why, first }) => html`<div class=${`scn-cell not${first ? " first" : ""}`} role="cell" title=${sentence(why)}><span class="unseen">${sentence(why)}</span></div>`;

// What only the scenario's file sets: shown, with no box to type in
const Said = ({ r, its, title, band, edge, from }) => html`<div class=${`scn-cell ${band}${edge}`} role="cell" title=${title || null}>${its ? html`<div class="scn-in scn-read"><span data-row=${r.id}>${its.text}</span>
    ${its.holds ? html`<small class="scn-holds" title=${its.holds}>${its.holds}</small>` : null}${from ? html`<small class="scn-from-it">from ${soft(from)}</small>` : null}</div>` : null}</div>`;

// The shadow pricing method of a scenario, picked by its name. Nothing picked: as what it starts from has it. The list lies
// over the name, which takes a second line where the column is narrow: a box cuts it off
function Method({ r, c, value, theirs, put, label }) {
  const names = r.control.choices;
  const other = value && !names.some(([v]) => v === value) ? [[value, value]] : [];
  const none = theirs ? wordOf(r, theirs.text) : `As ${c.extends || "the project"}`;
  return html`<span class=${`scn-pick${value ? "" : theirs ? " theirs" : " empty"}`}><span aria-hidden="true">${value ? wordOf(r, value) : none} ▾</span>
    <select value=${value} aria-label=${label} data-row=${r.id} data-column=${c.id} onChange=${(e) => put(c, r, e.target.value)}>
      <option value="">${none}</option>${[...names, ...other].map(([v, word]) => html`<option value=${v}>${word}</option>`)}</select></span>`;
}

export function Cell({ r, every, c, k, columns, all, first, hot, fresh, at, changes, put, undo }) {
  const cell = r.cells[c.id], study = isStudy(c), not = whyNot(r, c);
  const theirs = cell || study ? null : (r.below || {})[c.id];  // what the scenario that it starts from says
  const [turn, setTurn] = useState(0);  // the box is another one once what was typed in it is dropped
  const own = useRef(null);
  const edge = first ? " first" : "";
  if (r.control.kind === "read" && !study) return html`<${Said} r=${r} its=${cell || theirs} title=${cell ? `Set in ${cell.file}` : theirs ? `From ${theirs.from}` : ""} band=${bandOf(r, columns, k)} edge=${edge} from=${theirs ? theirs.from : ""} />`;
  if (not && !cell && !theirs) return html`<${NoCell} why=${not} first=${first} />`;
  const mine = changesOf(changes, cell ? cell.file : c.file, cell ? cell.path : pathIn(r, c));
  const [one] = mine;
  const list = r.control.kind === "file" ? `files ${r.id}` : null;
  const label = `${r.label || r.name}${r.group ? ` for ${r.group}` : ""} in ${c.name}`;
  const usual = r.group && every ? valueOf(every, c.id) : r.base;  // what these people have where nothing is said of them
  const was = !one ? "" : mine.length > 1 || one.now !== null && one.was === null ? cell ? "new" : "changed" : one.was === null ? "new" : `was ${one.was}`;
  const from = ownerOf(r, c.id), holds = (cell || theirs || {}).holds;
  const heal = () => { put(c, r, ""); setTurn(turn + 1); focusOn(() => own.current && own.current.querySelector("input")); };
  const pick = r.control.kind === "method" && !study;
  return html`<div class=${`scn-cell ${bandOf(r, columns, k)}${from && from === hot ? " lit" : ""}${fresh ? " fresh" : ""}${edge}`} role="cell" data-from=${from || null} ref=${own}><div class="scn-in">
    ${pick ? html`<${Method} key=${turn} r=${r} c=${c} value=${cell ? cell.text : ""} theirs=${theirs} put=${put} label=${label} />` : html`<${Box} key=${turn} value=${cell ? cell.text : ""} save=${(v) => put(c, r, v)} aria-label=${label} placeholder=${study ? LIKE[r.part] || RANGE : theirs ? theirs.text : r.unit === "times" && !(r.group && every) ? "1" : usual} class=${list || r.part === "skim files" ? "mono" : ""}
      data-row=${r.id} data-column=${c.id} inputmode=${r.control.kind === "number" && !study ? "decimal" : null} number=${r.control.kind === "number" && !study ? String : null} title=${cell ? cell.note || null : theirs ? `From ${theirs.from}` : null} ...${list ? { list } : {}} />`}
    ${list ? html`<datalist id=${list}>${(r.control.choices || []).map((f) => html`<option value=${f}></option>`)}</datalist>` : null}
    ${cell && cell.called ? html`<small>${cell.note}</small>` : holds ? html`<small class="scn-holds" title=${holds}>${holds}</small>` : null}
    ${theirs ? html`<small class="scn-from-it">from ${soft(theirs.from)}</small>` : null}
    ${mine.length ? html`<${Undo} its=${mine} says=${was} label=${label} undo=${undo} />` : null}</div>
    ${at && !study && !r.label ? html`<${Tip} r=${r} c=${c} columns=${all} heal=${heal} />` : null}</div>`;
}
