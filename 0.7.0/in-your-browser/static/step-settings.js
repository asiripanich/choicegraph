// The settings of a step: a row for each (setting.js), in groups, as ui/step_settings.py gives them. A setting that maps names to
// more settings is a table under them, and what the extension sets for its model is listed last.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { Box, first, kept, plural, useDraft } from "./common.js";
import { Rows } from "./setting.js";

export const countSettings = (s) => s ? [...s.groups, ...s.tables].reduce((n, g) => n + g.rows.filter((r) => !r.rare).length, 0) : 0;

export function StepSettings({ step, edit, undo, changes, open }) {
  const { groups, tables, fixed, add, goes_to: goes } = step.settings;
  const [adding, setAdding] = useState(false);
  const page = useRef(null);
  useEffect(() => {  // the group that a link asked for is scrolled to, after the tab is back where it was
    const want = kept.get(`${step.id}|want`);
    if (!want) return;
    kept.delete(`${step.id}|want`);
    const head = [...page.current.querySelectorAll("h2")].find((h) => h.textContent === want);
    if (head) head.scrollIntoView({ block: "start" });
  }, []);
  const before = useRef(new Map());  // the edits of a row on their way to the file: the next one waits
  const set = (row, value) => {
    const at = JSON.stringify(row.at);
    const mine = (before.current.get(at) || Promise.resolve()).then(() => edit("set_row", { at: row.at, value }));
    before.current.set(at, mine);
    return mine;
  };
  const files = [...new Set([...groups.flatMap((g) => g.rows), ...tables].map((x) => x.file.split(": ").pop()))];
  if (!groups.length && !tables.length) return html`<div class="sett"><h2>Settings</h2><p class="mut">This step has no settings.</p></div>`;
  const group = (g) => html`<${Group} key=${`${step.id} ${g.title}`} g=${g} changes=${changes} set=${set} undo=${undo} open=${open} />`;
  return html`<div class="settings" ref=${page}>
    ${groups.slice(0, -1).map(group)}
    ${tables.map((g, i) => html`<${Table} key=${g.title + i} g=${g} edit=${edit} />`)}
    ${groups.slice(-1).map(group)}
    ${add && goes ? html`<div class="sadd">${adding ? html`<${NewSetting} edit=${edit} close=${() => setAdding(false)} file=${goes} />` : html`<button class="link sm" onClick=${() => setAdding(true)}>Add a setting</button>`}</div>` : null}
    ${fixed.length ? html`<details class="sfixed"><summary>Set by the extension</summary><p class="mut sm">Its model needs these as they are.</p>
      <dl>${fixed.flatMap((g) => g.rows.map((r) => html`<div><dt class="mono">${g.title ? `${g.title.toLowerCase()}: ` : ""}${r.name}</dt><dd class="mono">${r.cells.map((c) => c.value).join(", ")}</dd></div>`))}</dl></details>` : null}
    <p class="mut sm sfile">Saved in ${files.map((f, i) => html`${i ? " and " : ""}<span class="mono">${f}</span>`)}.</p></div>`;
}

// a group with those that one hardly ever changes behind a button, until one of them is set
function Group({ g, ...more }) {
  const [all, setAll] = useState(false);
  const rare = g.rows.filter((r) => r.rare).length;
  return html`<section><div class="shead"><h2>${g.title}</h2>${g.says ? html`<span class="mut sm">${g.says}</span>` : null}</div>
    <${Rows} rows=${all ? g.rows : g.rows.filter((r) => !r.rare)} ...${more} />
    ${rare ? html`<div class="sadd"><button class="link sm" aria-expanded=${all ? "true" : "false"} onClick=${() => setAll(!all)}>${all ? "Show fewer" : `${plural(rare, "more setting")}`}</button></div>` : null}</section>`;
}

// ---------------------------------------------------------------------- tables
// what the file gets for a cell, when the cells of its row have these texts
function written(row, cell, texts) {
  const text = texts[row.cells.indexOf(cell)];
  if (row.pair) return texts[1] ? `[${texts[0]}, ${texts[1]}]` : texts[0];  // a name, and what it is multiplied by
  if (text === "" || /^[[{]/.test(text)) return text;
  if (cell.list) return `[${text}]`;
  if (!cell.each) return text;
  const names = texts[row.cells.findIndex((c) => c.list)].replace(/^\[|\]$/g, "").split(",").map((n) => n.trim()).filter(Boolean);
  return `{${names.map((n) => `${n}: ${text}`).join(", ")}}`;
}

function Table({ g, edit }) {
  // the rows on their way to the file. The next edit of one waits, and starts from what the one before left: the last that is
  // typed is the one kept, and what a cell writes may be made of the others of its row
  const going = useRef(new Map());
  const set = async (row, cell, text) => {
    const at = JSON.stringify([row.cells[0].key, row.cells[0].path]);
    const save = async (before) => {
      const had = await before;
      const texts = had.texts.map((t, i) => row.cells[i] === cell ? text : t);
      const ok = await edit(cell.op, { key: cell.key, path: cell.path, value: written(row, cell, texts) });
      return { ok, texts: ok ? texts : had.texts };
    };
    const mine = save(going.current.get(at) || { texts: row.cells.map((c) => c.value) });
    going.current.set(at, mine);
    const { ok } = await mine;
    if (going.current.get(at) === mine) going.current.delete(at);
    return ok;
  };
  const says = g.heads.length < 2 && g.rows.some((r) => r.says || r.columns);
  const cols = `grid-template-columns: ${g.heads.length === 3 ? "150px minmax(0, 1fr) 80px 92px" : g.heads.length === 2 ? "150px minmax(0, 1fr) 90px" : says ? "150px minmax(0, 1fr) 215px" : "150px minmax(0, 1fr)"}`;
  return html`<div class="sett"><div class="fh2"><h2>${g.title}</h2>${g.says ? html`<span class="mut sm">${g.says}</span>` : null}</div>
    <div class="sr sh" style=${cols}><span></span>${says ? html`<span></span>` : null}${g.heads.map((h) => html`<span>${h}</span>`)}</div>
    ${g.rows.map((r) => html`<div class="sr" key=${r.name} style=${cols}><span class="mono sk">${r.name}</span>
      ${says ? html`<span class="sm mut sm2">${r.says}${r.columns ? html`<details><summary>${plural(r.columns.length, "column")}</summary>${r.columns.join(", ")}</details>` : null}
        ${r.standard ? html` <span class="chip" title="Nobody has set it: the extension's own value is used">standard value</span>` : null}</span>` : null}
      ${r.cells.map((c, j) => html`<${SetCell} key=${j} cell=${c} label=${`${r.name}, ${g.heads[j] || "value"}`} save=${(text) => set(r, c, text)} />`)}</div>`)}</div>`;
}

function SetCell({ cell, label, save }) {
  const changed = cell.value !== cell.was;
  const title = `${label}${changed ? `, was ${cell.was === "" ? "not set" : cell.was}` : ""}`;
  return html`<span><${Box} class=${`txt${changed ? " edited" : ""}`} aria-label=${title} title=${title} placeholder=${cell.hint || ""} value=${cell.value} save=${save} /></span>`;
}

function NewSetting({ edit, close, file }) {
  const [key, setKey] = useState("");
  const [value, setValue] = useState("");
  const box = useRef(null);
  useEffect(() => { box.current.querySelector("input").focus(); }, []);
  const sent = useDraft(key.trim() || value.trim() ? key + value : null, "setting");
  const add = async () => { if (key.trim() && value.trim() && await sent(edit("set_setting", { key: key.trim(), value }))) close(); };
  return html`<div class="newset" ref=${box} onKeyDown=${(e) => { if (e.key === "Escape") close(); }}><label class="sm">Name <input class="txt" value=${key} placeholder="max_iterations" onInput=${(e) => setKey(e.target.value)} /></label>
    <label class="sm">Value <input class="txt" value=${value} placeholder="10, [1, 2] or {a: 1}" onInput=${(e) => setValue(e.target.value)} onKeyDown=${(e) => { if (e.key === "Enter") add(); }} /></label>
    <button class="btn strong" disabled=${!key.trim() || !value.trim()} onClick=${add}>Add</button><button class="btn" onClick=${close}>Cancel</button>
    <span class="mut sm">${first("saved in")} ${file}</span></div>`;
}
