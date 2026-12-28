// One setting of the project as a row: its name, its control, what it does, where its value comes from, and Undo. The server
// says which control, by what the key takes (ui/settings.py), and which rows a page has (ui/pages.py). What holds without the
// key shows in grey: typing writes the key, and emptying the box takes it out again.
import { html, useContext, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { Box, Stopped, useDraft } from "./common.js";
import { Steps } from "./shares.js";

// the changes of this key, of those under it (not for a row that is exact), and of a whole that it is in, where this part of
// it is another: changes is what the bar lists
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
// also: the names beside its own that the same control writes
export const changesOf = (row, changes) => changes.groups.flatMap((g) => g.items).filter((c) =>
  c.key && c.file === row.file && !(row.exact && c.key.length > row.path.length) && (c.key.length >= row.path.length || !same(row.value, row.below)) &&
  [row.path, ...(row.also || []).map((k) => [...row.path.slice(0, -1), k])].some((path) => path.every((k, i) => i >= c.key.length || String(c.key[i]) === String(k))));

// set(row, value) for rows that the server gives as a page: post sends an edit (app.js), and answers null when it was
// refused; shown(page): the page as it reads after it. value left out: only the comment beside it changes ({note}). The next
// edit of a row waits for the one before, and says what that left in the file.
export function useSet(post, page, shown) {
  const going = useRef(new Map());
  return async (row, value, more = {}) => {
    const at = JSON.stringify([row.file, row.path]);
    const one = async (before) => {
      const { was } = await before;
      const out = await post({ op: "set_key", file: row.file, path: row.path, was, page, ...(value === undefined ? {} : { value }), ...more });
      if (out && out.page) shown(out.page);
      return { ok: Boolean(out), was: out ? out.value : was };
    };
    const mine = one(going.current.get(at) || { was: row.written ? row.value : null });
    going.current.set(at, mine);
    const { ok } = await mine;
    if (going.current.get(at) === mine) going.current.delete(at);
    return ok;
  };
}

export const Rows = ({ rows, ...more }) => html`<div class="srows">${rows.map((r) => html`<${Setting} key=${JSON.stringify([r.file, r.path])} row=${r} ...${more} />`)}</div>`;

export function Setting({ row, changes, set, undo, open }) {
  const mine = changesOf(row, changes);
  const [c] = mine;
  const whole = mine.some((x) => x.key.length < row.path.length);
  const noted = mine.every((x) => x.kind === "note");
  // what is picked again as it is without the key: the key goes, unless the file had it before the app
  const put = (v, picked) => set(row, picked && c && !whole && c.added && same(v, row.below) ? null : v);
  const note = (at) => html`<label class="snote"># <${Box} aria-label=${`The note beside ${row.name}`} placeholder=${at} value=${row.note} save=${(text) => set(row, undefined, { note: text })} /></label>`;
  return html`<div class=${`srow${mine.length ? " ch" : ""}${row.first === false ? " under" : ""}`}>
    <div class="sname"><span class=${row.mono ? "mono" : ""}>${row.name}</span>
      ${row.own && row.first !== false && row.written ? note("what it is, and its unit") : row.about || row.key ? html`<small class=${row.about ? "" : "mono"}>${row.about || row.key}</small>` : null}</div>
    <div class="sctl"><${Control} control=${row.control} value=${row.value} text=${row.text} written=${row.written} edited=${mine.length && !noted} label=${row.name} save=${put} />
      ${row.written && row.note && !row.own ? note("") : null}</div>
    <div class="ssays">${row.says}${row.used ? html`<${Readers} used=${row.used} open=${open} />` : null}
      ${row.warn ? html`<p class="warn">${row.warn}</p>` : null}</div>
    <${From} row=${row} mine=${mine} undo=${undo} set=${set} /></div>`;
}

// what reads it: steps, by their ids, and tables, which have a formula or a check that names it
export function Readers({ used, open }) {
  const steps = used.filter((id) => id.includes(".")), tables = used.filter((id) => !id.includes(".")).map((id) => id.replace(/^table /, ""));
  const where = tables.length > 1 ? `tables ${tables.slice(0, -1).join(", ")} and ${tables.at(-1)}` : `table ${tables[0]}`;
  return html`${steps.length ? html`Used by <${Steps} ids=${steps} open=${open} />${tables.length ? ` and in ${where}` : ""}` : tables.length ? `Used in ${where}` : "No model reads it."}`;
}

// where a value comes from, or what it was and Undo. mine: its changes
export function From({ row, mine, undo, set }) {
  const whole = mine.some((x) => x.key.length < row.path.length), made = mine.some((x) => x.here), noted = mine.every((x) => x.kind === "note");
  const drop = row.own && row.written && !(mine[0] && mine[0].added);  // Undo takes a new one away
  return html`<div class="sfrom">${mine.length ? html`<span class="was">${noted ? "note changed" : whole ? wasIn(row) : wasOf(mine, made, row)}</span>
        <button class="link" aria-label=${`Undo ${row.name}`} onClick=${() => whole ? set(row, "") : undo({ items: mine.map((x) => x.id), made_here: made })}>Undo</button>` : html`<span class=${row.written ? "own" : ""}>${row.from}</span>`}
      ${drop ? html`<button class="link" aria-label=${`Delete ${row.name}`} disabled=${(row.used || []).length > 0} title=${(row.used || []).length ? "It is in use" : ""} onClick=${() => set(row, null)}>Delete</button>` : null}</div>`;
}

// what Undo gives back: the value of before the app, or of when it started for one that had been changed before that too.
// Where the file had none, that is the value that holds without it
function wasOf(mine, made, row) {
  if (mine.length > 1) return "changed";
  const [c] = mine;
  const was = made && c.older ? c.held : c.was;
  if (was === null || was === undefined || was === "") {
    if (c.nothing === "not there") return "new";
    const none = row.control.kind === "ways" && row.control.choices.find((choice) => choice[2] === null);  // As the run
    return `was ${textOf(row.below) ? inWords(row.control, textOf(row.below)) : none ? none[1] : row.control.empty || c.nothing || "empty"}`;
  }
  const said = inWords(row.control, was);
  return said.length > 34 ? "changed" : `was ${said}`;
}

// the same for one part of a whole that changed: Undo of it leaves the others as they are
function wasIn(row) {
  const was = inWords(row.control, textOf(row.below));
  return was && was.length <= 30 ? `was ${was}` : "changed";
}

// a value of the file as its control says it: Monte Carlo draws, for monte_carlo. A number, and what was typed, as it is
function inWords(c, said) {
  if (c.kind === "switch") return said === "true" ? c.on : said === "false" ? c.off : said;
  if (!["buttons", "list", "ways"].includes(c.kind) || /\d/.test(said)) return said;
  const plain = (v) => textOf(v).replace(/["\s]/g, ""), first = c.kind === "ways" ? 2 : 0;
  const found = c.choices.find((choice) => plain(choice[first]) === plain(said));
  return found ? found[1] : said;
}

const textOf = (v) => v === null || v === undefined ? "" : typeof v === "string" ? v : JSON.stringify(v);

// The control of a value alone. text: how a box says the value; written: whether it is there, or holds without being
// written, in grey; save(value, picked): picked is false for what was typed, a text that the server reads as the key takes it
export function Control({ control: c, value, text = textOf(value), written = true, edited = false, label, save }) {
  const locked = useContext(Stopped);
  const [picked, setPicked] = useState(null), last = useRef(0);  // {on}: what was just picked shows at once
  const pick = async (v, on = v) => {
    const mine = ++last.current;
    setPicked({ on });
    await save(v, true);
    if (last.current === mine) setPicked(null);
  };
  const now = picked ? picked.on : c.kind === "ways" ? c.way : value;
  const box = (kind, more = {}) => html`<${Box} class=${`sbox${kind}${edited ? " edited" : ""}`} aria-label=${label} value=${written ? text : ""} placeholder=${(!written && text) || c.empty || ""} save=${save} ...${more} />
    ${c.unit ? html`<span class="mut sm">${c.unit}</span>` : null}`;
  const group = (choices, on, take) => html`<div class="segs framed" role="group" aria-label=${label}>${choices.map(([v, word]) => html`<button class=${`seg${v === on ? " on" : ""}`}
    aria-pressed=${v === on ? "true" : "false"} disabled=${locked} onClick=${() => { if (v !== on) take(v); }}>${word}</button>`)}</div>`;
  if (c.kind === "switch") return html`<button class="switch" role="switch" aria-checked=${now ? "true" : "false"} aria-label=${label} disabled=${locked} onClick=${() => pick(!now)}><i></i></button><span class="sm">${now ? c.on : c.off}</span>`;
  if (c.kind === "buttons") return group(c.choices, now, pick);
  if (c.kind === "ways") return html`<${Ways} control=${c} way=${now} ...${{ group, pick, written, edited, label, save, locked }} />`;
  if (c.kind === "said") return html`<span class="sm">${c.text}</span>`;  // nothing to choose, and what holds
  if (c.kind === "codes") return html`<${Codes} pairs=${Array.isArray(value) ? value : []} label=${label} save=${save} locked=${locked} />`;
  if (c.kind === "names") return html`<${Names} control=${c} names=${value || []} label=${label} save=${save} locked=${locked} />`;
  if (c.kind === "list" && !c.free) return html`<select aria-label=${label} class=${edited ? "edited" : ""} disabled=${locked} value=${textOf(now)} onChange=${(e) => pick(c.choices[e.target.selectedIndex][0])}>${c.choices.map(([v, word]) => html`<option value=${textOf(v)}>${word}</option>`)}</select>`;
  if (c.kind === "list" || c.kind === "file") {
    const id = `of ${label}`;
    return html`${box(" left wide mono", { list: id })}<datalist id=${id}>${(c.choices || []).map((v) => Array.isArray(v) ? html`<option value=${v[0]}>${v[1]}</option>` : html`<option value=${v}></option>`)}</datalist>`;
  }
  if (c.kind === "between") return html`<${Between} ends=${value} label=${label} save=${save} written=${written} />`;
  if (c.kind === "number") return box("", { inputmode: "decimal" });
  return box(` left${c.kind === "yaml" ? " mono" : ""}${c.wide || c.kind === "yaml" || c.kind === "ids" ? " wide" : ""}`, c.kind === "text" && c.wide ? { "data-words": true } : {});
}

// One key with several forms, such as all, 1000, 10% or a list of ids: a button for each (a list for more than four), and
// the box of the one it has. A form with no first value has a box that asks for one, and is written once that is typed
function Ways({ control: c, way, group, pick, written, edited, label, save, locked }) {
  const [asked, setAsked] = useState(null);
  const at = useRef(null);
  useLayoutEffect(() => setAsked(null), [c.way, JSON.stringify(c.text)]);  // before the page is painted: the box would blink empty
  useLayoutEffect(() => { const box = asked && at.current && at.current.querySelector("input, select"); if (box) box.focus(); }, [asked]);
  const [, , , box] = c.choices.find(([id]) => id === asked) || [null, null, null, way === c.way ? c.box : null];
  const take = (id) => {
    const [, , first, asks] = c.choices.find((x) => x[0] === id);
    setAsked(asks && id !== c.way ? id : null);
    if (!asks && id !== c.way) pick(first, id);
  };
  // ids get the brackets that the file has around them, a share its %; a list with nothing left in it goes
  const put = (v, picked) => save(Array.isArray(v) ? v.length ? v : null : !v || !box.wrap ? v :
    box.kind !== "ids" ? box.wrap.join(v) : /^[\d\s,;]+$/.test(v) ? box.wrap.join(v.split(/[\s,;]+/).filter(Boolean).join(", ")) : v, picked);
  const on = asked || way;
  return html`${c.choices.length > 4 ? html`<select aria-label=${label} disabled=${locked} value=${on} onChange=${(e) => take(e.target.value)}>${c.choices.map(([id, word]) => html`<option value=${id}>${word}</option>`)}</select>` : group(c.choices, on, take)}
    ${box ? html`<span class="sway" ref=${at} key=${on}><${Control} control=${box} value=${asked ? null : c.text} text=${asked ? "" : c.text} written=${written || Boolean(asked)} edited=${edited && !asked} label=${label} save=${put} /></span>` : null}`;
}

function Names({ control: c, names, label, save, locked }) {
  const left = (c.choices || []).filter((n) => !names.includes(n));
  return html`${names.map((n) => html`<span class="sone mono">${n}<button aria-label=${`Take out ${n}`} disabled=${locked} onClick=${() => save(names.filter((x) => x !== n), true)}>×</button></span>`)}
    ${!c.choices ? html`<${Box} class="sbox left" aria-label=${`Add to ${label}`} placeholder="add a name" value="" save=${(t) => save([...names, t])} />` :
      left.length ? html`<select aria-label=${`Add to ${label}`} disabled=${locked} value="" onChange=${(e) => { if (e.target.value) save([...names, e.target.value], true); }}><option value="">Add…</option>${left.map((n) => html`<option value=${n}>${n}</option>`)}</select>` : null}`;
}

// The lower and the higher end of a range, which is written once both are there and goes with either
function Between({ ends, label, save, written }) {
  const [typed, setTyped] = useState([null, null]);
  const now = [0, 1].map((i) => typed[i] ?? (ends ? String(ends[i]) : ""));
  const put = (i, text) => {
    const next = now.map((x, k) => k === i ? text : x);
    setTyped(next);
    const read = next.map((x) => Number(x.replace("−", "-").replace(",", ".") || NaN));
    if (next.some((x) => !x)) return ends && !text ? save(null).then(() => setTyped([null, null])) : null;
    return save(read.some(Number.isNaN) ? next : read).then(() => setTyped([null, null]));
  };
  return [0, 1].map((i) => html`${i ? html`<span class="mut sm">to</span>` : null}<${Box} key=${i} class="sbox" inputmode="decimal" aria-label=${`${label}, ${i ? "to" : "from"}`} value=${written || typed[i] !== null ? now[i] : ""} placeholder=${ends ? String(ends[i]) : ["from", "to"][i]} save=${(t) => put(i, t)} />`);
}

// The codes of a column, each with what it means. A new one is saved once its code is there
function Codes({ pairs, label, save, locked }) {
  const set = (i, j, text) => save(pairs.map((p, k) => k === i ? p.map((x, m) => m === j ? text : x) : p));
  const row = (code, says, i) => html`<div class="scode" key=${`${i} ${code}`}>
    <${Box} class="sbox" aria-label=${`${label}, code ${i + 1}`} value=${String(code)} save=${(t) => t ? set(i, 0, t) : false} />
    <${Box} class="sbox left wide" aria-label=${`What ${code} means`} placeholder="what it means" value=${says} save=${(t) => set(i, 1, t)} />
    <button class="link sm" aria-label=${`Take out ${code}`} disabled=${locked || pairs.length === 1} onClick=${() => save(pairs.filter((_, k) => k !== i))}>×</button></div>`;
  return html`<div class="scodes">${pairs.map(([code, says], i) => row(code, says || "", i))}
    <div class="scode" key="new"><${Box} class="sbox" aria-label=${`${label}, a new code`} placeholder="a code" value="" save=${(t) => t ? save([...pairs, [t, ""]]) : false} /></div></div>`;
}

// A row to write for something new: add is what its group can get more of (ui/pages.py). names: those that are taken
export function AddRow({ add, names, page, post, shown }) {
  const [form, setForm] = useState(null);  // {name, value, note}, or null while it is closed
  const box = useRef(null), open = form !== null;
  useLayoutEffect(() => { if (open) { box.current.scrollIntoView({ block: "nearest" }); box.current.querySelector("input").focus(); } }, [open]);
  useDraft(form && (form.name || form.value).trim() ? form.name + form.value : null, add.what);
  const name = form ? form.name.trim() : "";
  const bad = !name ? "" : !/^[A-Za-z_]\w*$/.test(name) ? "A name has letters, digits and _ only." : names.includes(name) ? `There is a ${add.what} ${name} already.` : "";
  const ready = form && name && form.value.trim() && !bad;
  const save = async () => {
    if (!ready) return;
    const out = await post({ op: "set_key", file: add.file, path: [...add.path, name], value: form.value, was: null, page, ...(form.note.trim() ? { note: form.note } : {}) });
    if (out) { setForm(null); shown(out.page); }
  };
  if (!form) return html`<div class="sadd"><button class="btn" onClick=${() => setForm({ name: "", value: "", note: "" })}>Add ${add.what === "option" ? "an" : "a"} ${add.what}</button></div>`;
  const field = (k, says, cls) => html`<input class=${`sbox ${cls}`} aria-label=${says} placeholder=${says} value=${form[k]} onInput=${(e) => setForm({ ...form, [k]: e.target.value })} />`;
  return html`<div class="srow adding" ref=${box} onKeyDown=${(e) => { if (e.key === "Enter" && e.target.tagName === "INPUT") save(); if (e.key === "Escape") setForm(null); }}>
    <div class="sname">${field("name", add.name, "left wide mono")}</div><div class="sctl">${field("value", add.value, "")}</div>
    <div class="ssays">${add.note ? field("note", add.note, "left wide") : null}${bad ? html`<p class="warn">${bad}</p>` : null}</div>
    <div class="sfrom row-gap"><button class="btn strong" disabled=${!ready} onClick=${save}>Add</button><button class="link" onClick=${() => setForm(null)}>Cancel</button></div></div>`;
}
