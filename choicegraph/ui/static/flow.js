// The page of a step that is not a choice model: what it reads, what it writes, and its settings.
import { html, useContext, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { first, plural, Stopped, useDraft } from "./common.js";
import { Steps } from "./shares.js";

export function Flow({ step, edit, open }) {
  const io = step.io || { reads: [], writes: [] };
  return html`<div class="sheet"><div class="flow">
    <section><h2>Reads</h2>${io.reads.length ? io.reads.map((t) => html`<${Table} key=${t.name} t=${t} open=${open} how="Written by" many=${io.reads.length > 4} />`) : html`<p class="mut">Nothing the project knows of.</p>`}</section>
    <div class="arr" aria-hidden="true"><span></span></div>
    <section><h2>Writes</h2>${io.writes.length ? io.writes.map((t) => html`<${Table} key=${t.name} t=${t} open=${open} how="Read by" many=${io.writes.length > 4} />`) : html`<p class="mut">Nothing another step reads by name.</p>`}
      <${Settings} step=${step} edit=${edit} /></section>
  </div></div>`;
}

function Table({ t, open, how, many }) {
  const [all, setAll] = useState(false);
  const most = many ? 3 : 6;
  const rows = all || t.rows.length <= most + 1 ? t.rows : t.rows.slice(0, most);
  return html`<div class="fc"><div class="fh"><b>${t.name}</b>${t.rows.length > most ? html`<span class="mut sm">${plural(t.rows.length, t.name === "files" ? "file" : "column")}</span>` : null}</div>
    ${rows.map((c) => html`<div class="fr" key=${c.column}>${c.column ? html`<span class="mono">${c.column}</span>` : null}<span class=${c.column ? "" : "fw"}>${c.says}</span>
      ${c.steps.length ? html`<span class="fb">${how} <${Steps} ids=${c.steps} open=${open} /></span>` : null}
      ${c.note ? html`<span class="fb">${c.note}</span>` : null}</div>`)}
    ${rows.length < t.rows.length ? html`<button class="link sm inrow" onClick=${() => setAll(true)}>Show the other ${t.rows.length - rows.length}</button>` : null}</div>`;
}

// ---------------------------------------------------------------------- settings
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

export function Settings({ step, edit }) {
  const { groups, goes_to: goes } = step.settings;
  const [adding, setAdding] = useState(false);
  const shown = step.kind === "model" ? groups.filter((g) => g.rows.some((r) => !r.fixed)) : groups;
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
  return html`${shown.length ? null : html`<div class="sett"><h2>Settings</h2><p class="mut">This step has no settings.</p></div>`}
    ${shown.map((g, i) => { const one = g.heads.length < 2;
      const cols = `grid-template-columns: ${g.heads.length === 3 ? "150px minmax(0, 1fr) 80px 92px" : g.heads.length === 2 ? "150px minmax(0, 1fr) 90px" : g.rows.some((r) => r.says || r.columns) ? "150px minmax(0, 1fr) 215px" : "150px minmax(0, 1fr)"}`;
      const says = one && g.rows.some((r) => r.says || r.columns);
      return html`<div class="sett" key=${g.title + i}><div class="fh2"><h2>${g.title || "Settings"}</h2><span class="mut sm">saved in ${g.file}</span></div>
        ${g.says ? html`<p class="mut sm">${g.says}</p>` : null}
        <div class="sr sh" style=${cols}><span></span>${says ? html`<span></span>` : null}${g.heads.map((h) => html`<span>${h}</span>`)}</div>
        ${g.rows.map((r) => html`<div class="sr" key=${r.name} style=${cols}><span class="mono sk">${r.name}</span>
          ${says ? html`<span class="sm mut sm2">${r.says}${r.columns ? html`<details><summary>${plural(r.columns.length, "column")}</summary>${r.columns.join(", ")}</details>` : null}
            ${r.standard ? html` <span class="chip" title="Nobody has set it: the extension's own value is used">standard value</span>` : null}</span>` : null}
          ${r.cells.map((c, j) => html`<${SetCell} key=${j} cell=${c} label=${`${r.name}, ${g.heads[j] || "value"}`} fixed=${r.fixed} save=${(text) => set(r, c, text)} />`)}</div>`)}</div>`; })}
    ${goes ? html`<div class="sett">${adding ? html`<${NewSetting} edit=${edit} close=${() => setAdding(false)} file=${goes} />` : html`<button class="link sm" onClick=${() => setAdding(true)}>Add a setting</button>`}</div>` : null}`;
}

// As a number of the sheet (Num): what is typed stays there when an answer or another's edit of the file comes in.
function SetCell({ cell, label, fixed, save }) {
  const [text, setText] = useState(null);  // what is typed and not confirmed yet; null when nothing is
  const [sent, setSent] = useState(null);  // what is confirmed and not in the file yet
  const own = useRef(null);
  const saves = useRef(0);
  const locked = useContext(Stopped);
  if (fixed) return html`<span class="mono sm fixed" title="Set by the extension">${cell.value}</span>`;
  const changed = cell.value !== cell.was;
  const now = sent === null ? cell.value : sent;
  const put = async () => {
    setText(null);
    if (text === null || text.trim() === now) return;
    const mine = ++saves.current;
    setSent(text.trim());
    await save(text.trim());
    if (saves.current === mine) setSent(null);
  };
  const title = `${label}${changed ? `, was ${cell.was === "" ? "not set" : cell.was}` : ""}`;
  return html`<span><input ref=${own} class=${`txt${changed ? " edited" : ""}`} aria-label=${title} title=${title} spellcheck="false" readonly=${locked} placeholder=${cell.hint || ""} value=${text === null ? now : text}
    onInput=${(e) => setText(e.target.value)} onBlur=${put}
    onKeyDown=${(e) => { if (e.key === "Enter") e.target.blur(); if (e.key === "Escape") { setText(null); requestAnimationFrame(() => own.current && own.current.blur()); } }} /></span>`;
}

function NewSetting({ edit, close, file }) {
  const [key, setKey] = useState("");
  const [value, setValue] = useState("");
  const box = useRef(null);
  useEffect(() => { box.current.querySelector("input").focus(); }, []);
  useDraft(key.trim() || value.trim() ? key + value : null, "setting");
  const add = async () => { if (key.trim() && value.trim() && await edit("set_setting", { key: key.trim(), value })) close(); };
  return html`<div class="newset" ref=${box} onKeyDown=${(e) => { if (e.key === "Escape") close(); }}><label class="sm">Name <input class="txt" value=${key} placeholder="max_iterations" onInput=${(e) => setKey(e.target.value)} /></label>
    <label class="sm">Value <input class="txt" value=${value} placeholder="10, [1, 2] or {a: 1}" onInput=${(e) => setValue(e.target.value)} onKeyDown=${(e) => { if (e.key === "Enter") add(); }} /></label>
    <button class="btn strong" disabled=${!key.trim() || !value.trim()} onClick=${add}>Add</button><button class="btn" onClick=${close}>Cancel</button>
    <span class="mut sm">${first("saved in")} ${file}</span></div>`;
}
