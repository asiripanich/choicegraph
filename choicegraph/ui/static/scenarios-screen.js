// The Scenarios screen: one sheet with a row for each thing that some scenario changes, a column for each scenario, and the
// project's own value first. A cell is what the scenario says: typing writes it to the scenario's file, and emptying it takes it
// out, so that it is as the project has it (ui/scenario_sheet.py).
import { html, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, Box, focusOn, kept, plural, sentence, soft, useAway, useKept } from "./common.js";
import { SomethingElse } from "./scenarios-add.js";
import { WhatIf } from "./what-if.js";

const MANY = 12;  // the rows of one part, or of one model, that show without being asked for
const PARTS = { constants: "Constants", coefficients: "Coefficients", skims: "Skims, read times a number", "skim files": "Skim files", inputs: "Tables, read from another file", options: "Options" };
const partOf = (row) => `${row.part}/${row.model}`;

// what the bar lists about one cell: the change of its key, or of those under it
const changesOf = (changes, file, path) => changes.groups.flatMap((g) => g.items).filter((c) =>
  c.key && c.file === file && path.every((k, i) => String(c.key[i]) === String(k)));

// post: sends an edit; undo: takes changes back; run(name): the run form with the scenario; report(run): that run's results;
// results(base, run): both beside each other; setUp: the page where a language model is named
export function ScenariosScreen({ changes, post, undo, reads, open, run, report, results, setUp, notices, bar }) {
  const [sheet, setSheet] = useState(null);  // as it was last read
  const [why, setWhy] = useState({});  // a scenario that a run would not read -> the reason
  const [error, setError] = useState(null);
  const [more, setMore] = useKept("scenarios rows", []);  // rows that no scenario has a cell in: asked for, or just emptied
  const [answer, setAnswer] = useKept("scenarios answer", null);  // the scenario whose answer shows
  const [form, setForm] = useState(null);  // "new", {like}, or "row": what is being added
  const edits = useRef(0), going = useRef(new Map()), at = useRef(null);
  const lately = useRef(null);  // the column that was made or typed in last: a new row is for it
  const shown = (s) => { edits.current++; setSheet(s); };
  useEffect(() => {
    let stop = false;
    const asked = edits.current;  // an edit meanwhile answers with a newer sheet
    api("scenarios").then((s) => { if (!stop && edits.current === asked) { setSheet(s); setError(null); } }, (e) => { if (!stop && !e.stopped) setError(String(e.message || e)); });
    api("scenarios/problems").then((w) => { if (!stop) setWhy(w); }, () => {});
    return () => { stop = true; };
  }, [reads]);
  const send = async (body) => {
    const out = await post(body);
    if (out && out.sheet) shown(out.sheet);
    return out;
  };
  // the next edit of a cell waits for the one before, and says what that left in the file
  const put = async (column, row, value) => {
    const id = `${column.id} ${row.id}`;
    lately.current = column.id;
    const one = async (before) => {
      const was = await before;
      if (!value && !Object.keys(row.cells).some((c) => c !== column.id)) keep(row);
      return await send({ op: "set_cell", column: column.id, row: row.id, value, was }) ? value : was;
    };
    const mine = one(going.current.get(id) || (row.cells[column.id] || { text: "" }).text);
    going.current.set(id, mine);
    await mine;
    if (going.current.get(id) === mine) going.current.delete(id);
  };
  const keep = (row) => setMore([...(kept.get("scenarios rows") || []).filter((r) => r.id !== row.id), { ...row, cells: {} }]);
  const drop = (row) => setMore(more.filter((r) => r.id !== row.id));
  const cellOf = (row, column) => at.current && [...at.current.querySelectorAll("[data-row]")].find((c) => c.dataset.row === row && c.dataset.column === column);
  const add = (row) => {  // the keyboard goes to an empty cell of it
    if (!sheet.rows.some((r) => r.id === row.id)) keep(row);
    setForm(null);
    const id = partOf(row);
    if (parts.has(id) && isFolded(id, parts.get(id))) fold(id);
    const has = (sheet.rows.find((r) => r.id === row.id) || { cells: {} }).cells;
    const free = sheet.columns.filter((c) => !has[c.id]);
    const to = free.find((c) => c.id === lately.current) || free[0] || sheet.columns[0];
    if (to) requestAnimationFrame(() => focusOn(() => cellOf(row.id, to.id)));
  };
  const made = (out) => {
    setForm(null);
    lately.current = `scenario/${out.name}`;
    focusOn(() => at.current && at.current.querySelector(`[data-head="${CSS.escape(`scenario/${out.name}`)}"]`));
  };
  const rows = sheet ? [...sheet.rows, ...more.filter((r) => !sheet.rows.some((x) => x.id === r.id))] : [];
  const parts = new Map();
  const order = Object.keys(PARTS);
  for (const r of rows.sort((a, b) => order.indexOf(a.part) - order.indexOf(b.part))) parts.set(partOf(r), [...(parts.get(partOf(r)) || []), r]);
  const [unfolded, setUnfolded] = useKept("scenarios unfolded", []);  // the long parts whose rows show
  const isFolded = (id, its) => its.length > MANY && !unfolded.includes(id);
  const fold = (id) => setUnfolded(unfolded.includes(id) ? unfolded.filter((p) => p !== id) : [...unfolded, id]);
  const columns = sheet ? sheet.columns : [];
  const bare = columns.length > 0 && !rows.length;  // a first scenario, which changes nothing yet
  const grid = { gridTemplateColumns: `var(--what) var(--base) repeat(${columns.length}, minmax(var(--cell), var(--most)))` };
  return html`<div class="cols"><main class="page">
    ${notices}
    ${error ? html`<div class="notice" role="alert"><span>${error}</span></div>` : null}
    <div class="head"><h1>Scenarios</h1><p class="mut say">What each one changes. An empty cell is as the project has it.</p></div>
    ${sheet ? html`<${WhatIf} columns=${sheet.columns} answer=${answer} setAnswer=${setAnswer} ...${{ send, run, results, setUp, reads }} show=${(name) => made({ name })} />` : null}
    ${sheet ? html`<div class="sheet scn">
      ${columns.length ? html`<div class="scn-table" role="table" aria-label="Scenarios" ref=${at}>
        <div class="scn-row scn-heads" role="row" style=${grid}><span class="scn-what" role="columnheader"><b>What changes</b></span><span class="scn-base" role="columnheader"><b>Project</b><small>as it is</small></span>
          ${columns.map((c) => html`<${Head} key=${c.id} c=${c} why=${why[c.name]} send=${send} run=${run} report=${report} copy=${() => setForm({ like: c })} tell=${() => setAnswer(c.name)} />`)}</div>
        ${[...parts].map(([id, its]) => html`<${Part} key=${id} rows=${its} columns=${columns} grid=${grid} folded=${isFolded(id, its)} fold=${() => fold(id)} step=${its[0].step} open=${open}>
          ${(r) => html`<div class="scn-row" role="row" key=${r.id} style=${grid}>
            <div class="scn-what" role="rowheader"><span class="mono">${soft(r.name)}</span>${r.says ? html`<small>${r.says}</small>` : null}
              ${r.there ? null : html`<small class="warn">The project has no such ${r.part === "constants" ? "constant" : r.part === "coefficients" ? "coefficient" : r.part === "inputs" ? "table" : "option"}.</small>`}
              ${Object.keys(r.cells).length ? null : html`<button class="link sm" onClick=${() => drop(r)}>Take out the row</button>`}</div>
            <div class="scn-base" role="cell"><span title=${r.base}>${r.unit === "times" ? "times " : ""}${r.base}</span>${r.unit && r.unit !== "times" ? html`<small>${r.unit}</small>` : null}</div>
            ${columns.map((c) => html`<${Cell} key=${c.id} r=${r} c=${c} changes=${changes} put=${put} undo=${undo} />`)}</div>`}<//>`)}
        </div>` : html`<div class="scn-none"><p><b>There is no scenario yet.</b> A scenario is a small file of what differs from the project: a price, a skim that is read 20% faster, a table of another year. The project itself stays as it is.</p></div>`}
      <div class="scn-more">${form === "new" || form && form.like ? html`<${NewScenario} key=${form.like ? form.like.id : ""} columns=${columns} like=${form.like} send=${send} done=${made} close=${() => setForm(null)} />` :
        html`<button class=${`btn${form || bare ? "" : " strong"}`} onClick=${() => setForm("new")}>New scenario</button>
          ${columns.length ? html`<button class=${`btn${bare && !form ? " strong" : ""}`} aria-expanded=${form === "row" ? "true" : "false"} onClick=${() => setForm(form === "row" ? null : "row")}>Change something${bare ? "" : " else"}</button>` : null}`}</div>
      ${form === "row" ? html`<${SomethingElse} offers=${sheet.offers} there=${rows.map((r) => r.id)} add=${add} close=${() => setForm(null)} />` : null}
    </div>` : error ? null : html`<p class="loading">Reading the scenarios…</p>`}
    ${bar}
  </main></div>`;
}

// The rows of one part of the files, or of one model, under its name; a long one is folded, and says how many each has
function Part({ rows, columns, grid, folded, fold, step, open, children }) {
  const [{ part, model }] = rows;
  const many = rows.length > MANY;
  return html`<div class=${`scn-row scn-part${folded ? "" : " open"}`} role="row" style=${grid}>
      <span class="scn-what" role="rowheader">${many ? html`<button class="scn-fold" aria-expanded=${folded ? "false" : "true"} onClick=${fold}>${PARTS[part]}${model ? html` of <span class="mono">${soft(model)}</span>` : ""}</button>` :
        html`${PARTS[part]}${model ? html` of ${step ? html`<button class="link mono" title="Open the model" onClick=${() => open(step)}>${soft(model)}</button>` : html`<span class="mono">${soft(model)}</span>`}` : ""}`}</span>
      <span class="scn-base" role="cell"></span>${columns.map((c) => { const n = rows.filter((r) => r.cells[c.id]).length; return html`<span class="scn-n" role="cell">${folded && n ? `${n} changed` : ""}</span>`; })}</div>
    ${folded ? null : rows.map(children[0] || children)}`;
}

function Cell({ r, c, changes, put, undo }) {
  const cell = r.cells[c.id];
  const mine = changesOf(changes, cell ? cell.file : c.file, cell ? cell.path : r.path);
  const [one] = mine;
  const list = r.control.kind === "file" ? `files ${r.id}` : null;
  const label = `${r.name} in ${c.name}`;
  const was = !one ? "" : mine.length > 1 || one.now !== null && one.was === null ? cell ? "new" : "changed" : one.was === null ? "new" : `was ${one.was}`;
  return html`<div class=${`scn-cell${cell ? " has" : ""}${mine.length ? " ch" : ""}`} role="cell">
    <${Box} value=${cell ? cell.text : ""} save=${(v) => put(c, r, v)} aria-label=${label} placeholder=${r.unit === "times" ? "1" : r.base} class=${list ? "mono" : ""}
      data-row=${r.id} data-column=${c.id} inputmode=${r.control.kind === "number" ? "decimal" : null} title=${cell && cell.note ? cell.note : null} ...${list ? { list } : {}} />
    ${list ? html`<datalist id=${list}>${(r.control.choices || []).map((f) => html`<option value=${f}></option>`)}</datalist>` : null}
    ${mine.length ? html`<span class="scn-was"><span>${was.length > 30 ? "changed" : was}</span><button class="link" aria-label=${`Undo ${label}`} onClick=${() => undo({ items: mine.map((x) => x.id), made_here: mine.some((x) => x.here) })}>Undo</button></span>` : null}</div>`;
}

// A scenario over its column: its name, what it is, a run of it, and what can be done with it
function Head({ c, why, send, run, report, copy, tell }) {
  const [doing, setDoing] = useState("");  // "", menu, name or delete
  const box = useRef(null);
  useAway(box, () => setDoing((d) => d === "menu" ? "" : d));
  const back = () => { setDoing(""); focusOn(() => box.current && box.current.querySelector(".scn-dots")); };
  const rename = async (name) => { if (await send({ op: "rename_scenario", column: c.id, name })) setDoing(""); };
  const own = !c.owned ? "It is of a project that this one extends." : "";
  return html`<div class="scn-head" role="columnheader" ref=${box} onKeyDown=${(e) => { if (e.key === "Escape" && doing) back(); }}>
    ${doing === "name" ? html`<${Name} value=${c.name} word="Rename" save=${rename} close=${back} />` : html`<div class="scn-name"><b tabindex="-1" data-head=${c.id}>${soft(c.name)}</b>
      <span class="menus"><button class="scn-dots" aria-label=${`What to do with ${c.name}`} aria-haspopup="menu" aria-expanded=${doing === "menu" ? "true" : "false"} onClick=${() => setDoing(doing === "menu" ? "" : "menu")}>⋯</button>
        ${doing === "menu" ? html`<div class="scn-menu" role="menu">
          <button role="menuitem" onClick=${() => { setDoing(""); copy(); }}>Copy it</button>
          <button role="menuitem" disabled=${Boolean(own || c.from)} title=${own || (c.from ? "It is called as what made it" : "")} onClick=${() => setDoing("name")}>Rename it</button>
          <button role="menuitem" disabled=${Boolean(own)} title=${own} onClick=${() => setDoing("delete")}>Delete it</button></div>` : null}</span></div>`}
    ${doing === "delete" ? html`<div class="scn-ask" role="alertdialog" aria-label=${`Delete ${c.name}`}><p>Delete <span class="mono">${c.files.map(soft).join(" and ")}</span>?${c.runs.length ? ` ${c.runs.length === 1 ? "Its saved run stays" : `Its ${c.runs.length} saved runs stay`}.` : ""}</p>
        <button class="btn" onClick=${() => send({ op: "delete_scenario", column: c.id })}>Delete it</button> <button class="link" onClick=${back}>Keep it</button></div>` : html`
      <${Box} tag="textarea" rows="2" data-words class="scn-says" aria-label=${`What ${c.name} is`} placeholder="What is it?" value=${c.says} save=${(value) => send({ op: "describe_scenario", column: c.id, value })} />
      ${c.from ? html`<p class="scn-from">From the ${c.from.kind} ${soft(c.from.name)}${c.from.run ? html`. <button class="link" onClick=${() => report(c.from.run)}>${c.from.kind === "calibration" ? "See it, and accept" : "See it"}</button>` : ""}</p>` : null}
      ${why ? html`<${Why} text=${why.replace(/^project\.yaml: /, "").replace(`${c.file}: `, "")} />` : null}
      <button class="link sm" aria-label=${`Run ${c.name}`} onClick=${() => run(c.name)}>Run it</button>
      ${c.runs.length ? html`<button class="link sm" aria-label=${`What came out of ${c.name}`} onClick=${tell}>What came out</button>` : null}
      ${own ? html`<span class="mut sm" title="It is copied into this project once you change it">of the starter</span>` : null}`}</div>`;
}

// why a run would not read a scenario: a long reason is cut until it is pressed, so that the head stays low
function Why({ text }) {
  const [all, setAll] = useState(false);
  return html`<button class=${`warn scn-why${all ? " all" : ""}`} aria-expanded=${all ? "true" : "false"} onClick=${() => setAll(!all)}><b>A run would not start.</b> ${sentence(text)}</button>`;
}

function Name({ value, word, save, close, children }) {
  const [text, setText] = useState(value);
  const own = useRef(null);
  useLayoutEffect(() => { own.current.focus(); own.current.select(); }, []);
  const go = () => { if (text.trim()) text.trim() === value && word === "Rename" ? close() : save(text.trim()); };
  return html`<div class="scn-naming"><input ref=${own} class="sbox left mono" aria-label="Name of the scenario" value=${text} onInput=${(e) => setText(e.target.value)} onKeyDown=${(e) => { if (e.key === "Enter") go(); if (e.key === "Escape") { e.stopPropagation(); close(); } }} />
    ${children}<button class="btn strong" disabled=${!text.trim()} onClick=${go}>${word}</button><button class="link" onClick=${close}>Cancel</button></div>`;
}

function NewScenario({ columns, like, send, done, close }) {
  const names = columns.map((c) => c.name);
  const free = (stem) => { let n = 1; while (names.includes(`${stem}_${n}`)) n++; return `${stem}_${n}`; };
  const [from, setFrom] = useState(like ? like.id : "");
  const save = async (name) => { const out = await send({ op: "new_scenario", name, ...(from ? { like: from } : {}) }); if (out) done(out); };
  return html`<${Name} value=${like ? `${like.name}_copy` : free("scenario")} word="Make it" save=${save} close=${close}>
    ${columns.length ? html`<label class="scn-like">It starts <select value=${from} onChange=${(e) => setFrom(e.target.value)}><option value="">as the project is</option>${columns.map((c) => html`<option value=${c.id}>as ${c.name}</option>`)}</select></label>` : null}<//>`;
}
