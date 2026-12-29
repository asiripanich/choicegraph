// Tables and columns, a page of the Project screen: what each column of a table holds, the formulas, links and checks beside
// them, and a form for a new one of each (ui/tables.py). A column opens into its settings, a row each (setting.js).
import { html, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { Box, plural, SavePage, soft, useDraft, useKept } from "./common.js";
import { changesOf, Control, From, Readers, Rows } from "./setting.js";

const KINDS = [["int", "Whole number"], ["float", "Number"], ["bool", "Yes or no"], ["str", "Text"], ["none", "Anything, not checked"]];
const LEVELS = [["error", "The run stops"], ["warn", "It only says so"]];

// the tables in the list of pages, under the page that is open: how many things of each are changed
export function TableList({ page, name, changes, visit }) {
  const changed = (table) => changes.groups.flatMap((g) => g.items).filter((i) => i.group === "page:tables" && i.key && i.key[1] === table).length;
  return html`<div class="tlist">${page.tables.map((t) => html`<button class="step" key=${t.name} aria-current=${t.name === name ? "true" : "false"} onClick=${() => visit(`tables/${t.name}`)}>
    <span class="sl mono">${soft(t.name)}</span>${changed(t.name) ? html`<span class="nc" title=${`${changed(t.name)} changed here`}>${changed(t.name)}</span>` : html`<small class="mut">${t.columns}</small>`}</button>`)}</div>`;
}

// post: sends an edit; shown(page): the page as it reads after it
export function TablePage({ page, changes, post, shown, undo, open, visit, said }) {
  const [find, setFind] = useState("");
  const [opened, setOpened] = useKept(`table ${page.table}`, {});  // the rows that are open
  const going = useRef(new Map());  // the edits of a row on their way to the file: the next one waits
  const send = async (file, at, value, more = {}) => {
    const out = await post({ op: "set_column", file, at, value, page: page.page, ...more });
    if (out) shown(out.page);
    return Boolean(out);
  };
  const set = (row, value) => {
    const at = JSON.stringify([row.file, row.at]);
    const mine = (going.current.get(at) || Promise.resolve()).then(() => send(row.file, row.at, value));
    going.current.set(at, mine);
    return mine;
  };
  const add = (part, name, value) => send(page.file, [page.table, part, name], value, { new: true });
  const turn = (id) => setOpened({ ...opened, [id]: !opened[id] });
  if (!page.parts) return html`<div class="sheet settings"><p class="mut sfile">${page.says}</p></div>`;
  const words = find.trim().toLowerCase();
  const fits = (...said) => !words || said.join(" ").toLowerCase().includes(words);
  const { attrs, derived, links, checks } = page.parts;
  const more = { changes, set, undo, open };
  const things = (part, list) => list.map((x) => html`<${Thing} key=${`${part} ${x.name}`} x=${x} part=${part} table=${page.table} opened=${opened[`${part} ${x.name}`]} turn=${() => turn(`${part} ${x.name}`)} drop=${() => send(x.file, [page.table, part, x.name], null)} ...${more} />`);
  const columns = attrs.filter((x) => fits(x.name, x.says, x.holds, ...x.codes)), formulas = derived.filter((x) => fits(x.name, x.row.text));
  const linked = links.filter((x) => fits(x.name, x.holds)), checked = checks.filter((x) => fits(x.name, x.says));
  const nothing = words && !columns.length && !formulas.length && !linked.length && !checked.length;
  const names = [...attrs, ...derived, ...links].map((x) => x.name).concat(page.key);
  const section = (title, says, rows, form) => words && !rows.length ? null : html`<section><div class="shead"><h2>${title}</h2><span class="mut sm">${says}</span></div>${rows}${words ? null : form}</section>`;
  return html`<div class="sheet settings">
    <div class="tfind"><input class="find" type="search" aria-label="Find a column" placeholder="Find a column" value=${find} onInput=${(e) => setFind(e.target.value)} />
      <${SavePage} of="tables" says="What every table holds as one file, to send or to keep: it opens in any browser" said=${said} /></div>
    ${nothing ? html`<p class="mut sfile">Nothing matches.</p>` : null}
    ${section("Columns", "That the inputs have, or a model fills in.", things("attrs", columns), html`<${NewThing} what="column" names=${names} fields=${COLUMN} save=${(f) => add("attrs", f.name, { type: f.type === "none" ? null : f.type, unit: f.unit, description: f.description })} />`)}
    ${section("Worked out by a formula", "Every model that reads this table can use them.", formulas.map((x) => html`<${Formula} key=${x.name} x=${x} drop=${() => send(x.row.file, x.row.at, null)} ...${more} />`), html`<${NewThing} what="formula" names=${names} fields=${FORMULA} save=${(f) => add("derived", f.name, f.formula)} />`)}
    ${section("Links", "A row of another table that each row belongs to.", things("links", linked), html`<${NewThing} what="link" names=${names} fields=${linkFields(page.tables)} save=${(f) => add("links", f.name, { to: f.to, missing: f.has === "ok" ? "ok" : null, many: f.has === "many" ? true : null })} />`)}
    ${section("Checks", "What holds for every row of the inputs.", things("checks", checked), html`<${NewThing} what="check" names=${[]} fields=${CHECK} save=${(f) => add("checks", f.name, { level: f.level === "error" ? null : f.level, says: f.says })} />`)}
    ${words ? null : html`<section><div class="shead"><h2>The table</h2></div><${Rows} rows=${page.rows} ...${more} /></section>
      <${NewThing} what="table" names=${page.tables.map((t) => t.name)} fields=${TABLE} save=${async (f) => { if (await send(page.add, [f.name], { key: f.key }, { new: true })) { visit(`tables/${f.name}`); return true; } return false; }} />`}
    <p class="mut sm sfile">Saved in <span class="mono">${page.file}</span>, which says only what is new or other than ${page.starter ? html`in ${page.starter}` : "below"}.</p></div>`;
}

// a column, a link or a check: one line, which opens into its settings
function Thing({ x, part, opened, turn, drop, changes, ...more }) {
  const mine = x.rows.flatMap((r) => changesOf(r, changes));
  const id = `${part}-${x.name}`;
  return html`<div class=${`tthing${opened ? " open" : ""}${mine.length ? " ch" : ""}`}>
    <button class="tline" aria-expanded=${opened ? "true" : "false"} aria-label=${x.name} onClick=${turn}>
      <span class="tname mono">${soft(x.name)}</span><span class="tholds">${x.holds}</span><span class="tsays mut">${x.says || x.codes.join(", ")}</span>
      <span class="tfrom mut">${mine.length ? html`<span class="was">${mine.some((c) => c.added && c.key.length <= 4) ? "new" : "changed"}</span>` : x.from}</span></button>
    ${opened ? html`<div class="tmore" role="group" aria-label=${`Settings of ${x.name}`} key=${id}><${Rows} rows=${x.rows} changes=${changes} ...${more} />
      <p class="mut sm tused"><${Readers} used=${x.used} open=${more.open} />${x.own ? html` <button class="link sm" aria-label=${`Delete ${x.name}`} disabled=${x.used.length > 0} title=${x.used.length ? "It is in use" : ""} onClick=${drop}>Delete</button>` : null}</p></div>` : null}</div>`;
}

function Formula({ x, changes, set, undo, open, drop }) {
  const { row } = x, mine = changesOf(row, changes);
  return html`<div class=${`srow tformula${mine.length ? " ch" : ""}`}>
    <div class="sname"><span class="mono">${soft(x.name)}</span></div>
    <div class="sctl"><${Control} control=${row.control} value=${row.value} text=${row.text} written=${true} edited=${mine.length} label=${x.name} save=${(v) => set(row, v)} /></div>
    <div class="ssays"><${Readers} used=${x.used} open=${open} /></div>
    <${From} row=${{ ...row, own: x.own, used: x.used }} mine=${mine} undo=${undo} set=${drop} /></div>`;
}

// ---------------------------------------------------------------------- a new one
const COLUMN = [["name", "Name"], ["type", "What it holds", KINDS], ["unit", "Unit", null, "such as years"], ["description", "Meaning", null, "in plain words"]];
const FORMULA = [["name", "Name"], ["formula", "Formula", null, "age >= 65"]];
const CHECK = [["name", "Every row", null, "age >= 0"], ["level", "When a row does not", LEVELS], ["says", "In words", null, "nobody is younger than 0"]];
const TABLE = [["name", "Name"], ["key", "Key column", null, "firm_id"]];
const linkFields = (tables) => [["name", "Name"], ["to", "Points to", tables.map((t) => [t.name, t.name])], ["has", "Each row has", [["", "one, always"], ["ok", "one or none"], ["many", "several"]]]];
const SENTENCES = ["description", "says"];
const NEEDED = ["name", "formula", "key"];  // without which there is nothing to add

function NewThing({ what, names, fields, save }) {
  const [form, setForm] = useState(null);  // field -> its text, or null while it is closed
  const [busy, setBusy] = useState(false);
  const box = useRef(null), open = form !== null;
  useLayoutEffect(() => { if (open) { box.current.scrollIntoView({ block: "nearest" }); box.current.querySelector("input").focus(); } }, [open]);
  const typed = form ? fields.filter(([, , choices]) => !choices).map(([k]) => form[k]).join("") : "";
  const sent = useDraft(typed.trim() ? typed : null, what);
  if (!form) return html`<div class="sadd"><button class="btn" onClick=${() => setForm(Object.fromEntries(fields.map(([k, , choices]) => [k, choices ? choices[0][0] : ""])))}>Add a ${what}</button></div>`;
  const name = form.name.trim();
  const bad = !name ? "" : what !== "check" && !/^[^\W\d]\w*$/.test(name) ? "A name has letters, digits and _ only, and starts with a letter." : names.includes(name) ? `${name} is there already.` : "";
  const ready = !busy && !bad && NEEDED.every((k) => !(k in form) || form[k].trim());
  const put = async () => {
    if (!ready) return;
    setBusy(true);
    const done = await sent(save({ ...form, name }));
    setBusy(false);
    if (done) setForm(null);
  };
  return html`<div class="tnew" ref=${box} role="group" aria-label=${`A new ${what}`} onKeyDown=${(e) => { if (e.key === "Enter" && e.target.tagName === "INPUT") put(); if (e.key === "Escape") setForm(null); }}>
    ${fields.map(([k, title, choices, says]) => html`<label class=${`sm${["formula", "description", "says"].includes(k) || k === "name" && what === "check" ? " grow" : ""}`}>${title}
      ${choices ? html`<select value=${form[k]} onChange=${(e) => setForm({ ...form, [k]: e.target.value })}>${choices.map(([v, word]) => html`<option value=${v}>${word}</option>`)}</select>` :
        html`<input class="sbox left" data-words=${SENTENCES.includes(k) || undefined} placeholder=${says || ""} value=${form[k]} onInput=${(e) => setForm({ ...form, [k]: e.target.value })} />`}</label>`)}
    <span class="row-gap"><button class="btn strong" disabled=${!ready} onClick=${put}>Add</button><button class="link" onClick=${() => setForm(null)}>Cancel</button></span>
    ${bad ? html`<p class="warn">${bad}</p>` : null}</div>`;
}
