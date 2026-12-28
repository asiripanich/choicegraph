// One setting of the project as a row: its name, its control, what it does, where its value comes from, and Undo. The server
// says which control, by what the key takes (ui/settings.py), and which rows a page has (ui/pages.py). What holds without the
// key shows in grey: typing writes the key, and emptying the box takes it out again.
import { html, useContext, useRef, useState } from "./vendor/preact-htm.js";
import { Box, Stopped, useDraft } from "./common.js";
import { Steps } from "./shares.js";

// the changes of this key, of those under it (not for a row that is exact), and of a whole that it is in, where this part of
// it is another: changes is what the bar lists
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const changesOf = (row, changes) => changes.groups.flatMap((g) => g.items).filter((c) =>
  c.key && c.file === row.file && !(row.exact && c.key.length > row.path.length) && (c.key.length >= row.path.length || !same(row.value, row.below)) && row.path.every((k, i) => i >= c.key.length || String(c.key[i]) === String(k)));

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
  const made = mine.some((x) => x.here), noted = mine.every((x) => x.kind === "note");
  // what is picked again as it is without the key: the key goes, unless the file had it before the app
  const put = (v) => set(row, typeof v !== "string" && c && !whole && c.was === null && same(v, row.below) ? null : v);
  const note = (at) => html`<label class="snote"># <${Box} aria-label=${`The note beside ${row.name}`} placeholder=${at} value=${row.note} save=${(text) => set(row, undefined, { note: text })} /></label>`;
  const drop = row.own && row.written && !(c && c.was === null);
  const steps = (row.used || []).filter((id) => id.includes(".")), others = (row.used || []).filter((id) => !id.includes("."));
  return html`<div class=${`srow${mine.length ? " ch" : ""}${row.first === false ? " under" : ""}`}>
    <div class="sname"><span class=${row.mono ? "mono" : ""}>${row.name}</span>
      ${row.own && row.first !== false && row.written ? note("what it is, and its unit") : row.about || row.key ? html`<small class=${row.about ? "" : "mono"}>${row.about || row.key}</small>` : null}</div>
    <div class="sctl"><${Control} control=${row.control} value=${row.value} text=${row.text} written=${row.written} edited=${mine.length && !noted} label=${row.name} save=${put} />
      ${row.written && row.note && !row.own ? note("") : null}</div>
    <div class="ssays">${row.says}${steps.length ? html`Used by <${Steps} ids=${steps} open=${open} />${others.length ? ` and in ${others.join(", ")}` : ""}` : others.length ? `Used in ${others.join(", ")}` : row.used ? "No model reads it." : null}
      ${row.warn ? html`<p class="warn">${row.warn}</p>` : null}</div>
    <div class="sfrom">${mine.length ? html`<span class="was">${noted ? "note changed" : whole ? wasIn(row) : wasOf(mine, made)}</span>
        <button class="link" aria-label=${`Undo ${row.name}`} onClick=${() => whole ? set(row, "") : undo({ items: mine.map((x) => x.id), made_here: made })}>Undo</button>` : html`<span class=${row.written ? "own" : ""}>${row.from}</span>`}
      ${drop ? html`<button class="link" aria-label=${`Delete ${row.name}`} disabled=${row.used.length > 0} title=${row.used.length ? "A model reads it" : ""} onClick=${() => set(row, null)}>Delete</button>` : null}</div></div>`;
}

// what Undo gives back: the value of before the app, or of when it started for one that had been changed before that too
function wasOf(mine, made) {
  if (mine.length > 1) return "changed";
  const [c] = mine;
  const was = made && c.older ? c.held : c.was;
  const said = was === null || was === undefined ? c.nothing : was;
  return !said || said === "not there" ? "new" : said.length > 34 ? "changed" : `was ${said}`;
}

// the same for one part of a whole that changed: Undo of it leaves the others as they are
function wasIn(row) {
  const was = textOf(row.below);
  return was && was.length <= 30 ? `was ${was}` : "changed";
}

const textOf = (v) => v === null || v === undefined ? "" : typeof v === "string" ? v : JSON.stringify(v);

// The control of a value alone. text: how a box says the value; written: whether it is there, or holds without being
// written, in grey; save(value): text for what was typed, which the server reads as the key takes it
export function Control({ control: c, value, text = textOf(value), written = true, edited = false, label, save }) {
  const locked = useContext(Stopped);
  const box = (kind, more = {}) => html`<${Box} class=${`sbox${kind}${edited ? " edited" : ""}`} aria-label=${label} value=${written ? text : ""} placeholder=${written ? c.empty || "" : text || c.empty || ""} save=${save} ...${more} />
    ${c.unit ? html`<span class="mut sm">${c.unit}</span>` : null}`;
  const group = (choices, on, pick) => html`<div class="segs framed" role="group" aria-label=${label}>${choices.map(([v, word]) => html`<button class=${`seg${v === on ? " on" : ""}`}
    aria-pressed=${v === on ? "true" : "false"} disabled=${locked} onClick=${() => { if (v !== on) pick(v); }}>${word}</button>`)}</div>`;
  if (c.kind === "switch") return html`<button class="switch" role="switch" aria-checked=${value ? "true" : "false"} aria-label=${label} disabled=${locked} onClick=${() => save(!value)}><i></i></button><span class="sm">${value ? c.on : c.off}</span>`;
  if (c.kind === "buttons") return group(c.choices, value, save);
  if (c.kind === "ways") return html`${group(c.choices, c.way, (way) => save(c.choices.find((x) => x[0] === way)[2]))}
    ${c.box ? html`<${Control} control=${c.box} value=${c.text} text=${c.text} written=${written} edited=${edited} label=${label} save=${(t) => save(t && c.box.wrap ? c.box.wrap.join(t) : t)} />` : null}`;
  if (c.kind === "said") return html`<span class="sm">${c.text}</span>`;  // nothing to choose, and what holds
  if (c.kind === "names") return html`<${Names} control=${c} names=${value || []} label=${label} save=${save} locked=${locked} />`;
  if (c.kind === "list" && !c.free) return html`<select aria-label=${label} class=${edited ? "edited" : ""} disabled=${locked} value=${textOf(value)} onChange=${(e) => save(c.choices[e.target.selectedIndex][0])}>${c.choices.map(([v, word]) => html`<option value=${textOf(v)}>${word}</option>`)}</select>`;
  if (c.kind === "list" || c.kind === "file") {
    const id = `of ${label}`;
    return html`${box(" left wide mono", { list: id })}<datalist id=${id}>${(c.choices || []).map((v) => Array.isArray(v) ? html`<option value=${v[0]}>${v[1]}</option>` : html`<option value=${v}></option>`)}</datalist>`;
  }
  if (c.kind === "number") return box("", { inputmode: "decimal" });
  return box(` left${c.kind === "yaml" ? " mono" : ""}${c.wide || c.kind === "yaml" ? " wide" : ""}`);
}

function Names({ control: c, names, label, save, locked }) {
  const left = (c.choices || []).filter((n) => !names.includes(n));
  return html`${names.map((n) => html`<span class="sone mono">${n}<button aria-label=${`Take out ${n}`} disabled=${locked} onClick=${() => save(names.filter((x) => x !== n))}>×</button></span>`)}
    ${!c.choices ? html`<${Box} class="sbox left" aria-label=${`Add to ${label}`} placeholder="add a name" value="" save=${(t) => save([...names, t])} />` :
      left.length ? html`<select aria-label=${`Add to ${label}`} disabled=${locked} value="" onChange=${(e) => { if (e.target.value) save([...names, e.target.value]); }}><option value="">Add…</option>${left.map((n) => html`<option value=${n}>${n}</option>`)}</select>` : null}`;
}

// A row to write for something new: add is what its group can get more of (ui/pages.py). names: those that are taken
export function AddRow({ add, names, page, post, shown }) {
  const [form, setForm] = useState(null);  // {name, value, note}, or null while it is closed
  const box = useRef(null);
  useDraft(form && (form.name || form.value).trim() ? form.name + form.value : null, add.what);
  const name = form ? form.name.trim() : "";
  const bad = !name ? "" : !/^[A-Za-z_]\w*$/.test(name) ? "A name has letters, digits and _ only." : names.includes(name) ? `There is a ${add.what} ${name} already.` : "";
  const ready = form && name && form.value.trim() && !bad;
  const save = async () => {
    if (!ready) return;
    const out = await post({ op: "set_key", file: add.file, path: [...add.path, name], value: form.value, was: null, page, ...(form.note.trim() ? { note: form.note } : {}) });
    if (out) { setForm(null); shown(out.page); }
  };
  if (!form) return html`<div class="sadd"><button class="btn" onClick=${() => { setForm({ name: "", value: "", note: "" }); requestAnimationFrame(() => { if (box.current) { box.current.scrollIntoView({ block: "nearest" }); box.current.querySelector("input").focus(); } }); }}>Add ${add.what === "option" ? "an" : "a"} ${add.what}</button></div>`;
  const field = (k, says, cls) => html`<input class=${`sbox ${cls}`} aria-label=${says} placeholder=${says} spellcheck="false" value=${form[k]} onInput=${(e) => setForm({ ...form, [k]: e.target.value })} />`;
  return html`<div class="srow adding" ref=${box} onKeyDown=${(e) => { if (e.key === "Enter" && e.target.tagName === "INPUT") save(); if (e.key === "Escape") setForm(null); }}>
    <div class="sname">${field("name", add.name, "left wide mono")}</div><div class="sctl">${field("value", add.value, "")}</div>
    <div class="ssays">${add.note ? field("note", add.note, "left wide") : null}${bad ? html`<p class="warn">${bad}</p>` : null}</div>
    <div class="sfrom row-gap"><button class="btn strong" disabled=${!ready} onClick=${save}>Add</button><button class="link" onClick=${() => setForm(null)}>Cancel</button></div></div>`;
}
