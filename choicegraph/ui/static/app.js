// The choicegraph ui page. Everything it shows comes from the server's JSON; it keeps no model of the project.
// Left: every step in run order. Middle: the open step's utilities and coefficients, linked both ways, and edited
// in place. Right: whether the step fits, what it reads and writes, and every line the app has written.
import { html, render, useEffect, useRef, useState, useCallback } from "./vendor/preact-htm.js";

const TOKEN = new URLSearchParams(location.search).get("token") || "";
const LEGEND = [
  ["coefficient", "coefficient"],
  ["data", "data column"],
  ["constant", "constant"],
  ["function", "function"],
  ["number", "number"],
  ["text", "text"],
];

async function api(path, body) {
  const init = { headers: { "X-Token": TOKEN } };
  if (body !== undefined) {
    init.method = "POST";
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  const res = await fetch(`/api/${path}`, init);
  const out = await res.json();
  if (!res.ok) throw new Error(out.error || res.statusText);
  return out;
}

function stepFromHash() {
  const h = decodeURIComponent(location.hash.slice(1));
  const [id, file] = h.split("|");
  return { id: id || null, file: file || null };
}

function App() {
  const [project, setProject] = useState(null);
  const [order, setOrder] = useState(null);
  const [where, setWhere] = useState(stepFromHash());
  const [step, setStep] = useState(null);
  const [changes, setChanges] = useState([]);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [signature, setSignature] = useState(null);

  const loadAll = useCallback(async () => {
    try {
      const [p, o, c] = await Promise.all([api("project"), api("steps"), api("changes")]);
      setProject(p);
      setOrder(o);
      setChanges(c.changes);
      setSignature(p.signature);
      setError(null);
    } catch (e) {
      setError(String(e.message || e));
    }
  }, []);

  useEffect(() => { loadAll(); }, []);
  useEffect(() => {
    const on = () => setWhere(stepFromHash());
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  useEffect(() => {  // pick the first model when no step is open
    if (!where.id && order && order.steps.length) {
      const first = order.steps.find((s) => s.kind === "model") || order.steps[0];
      location.replace(`#${encodeURIComponent(first.id)}`);
    }
  }, [order, where.id]);
  useEffect(() => {
    if (!where.id) return;
    const q = `step?id=${encodeURIComponent(where.id)}` + (where.file ? `&file=${encodeURIComponent(where.file)}` : "");
    api(q).then(setStep, (e) => setStep({ error: String(e.message || e) }));
  }, [where.id, where.file, signature]);
  useEffect(() => {  // the files are the truth: when one changes, read again
    const timer = setInterval(async () => {
      try {
        const { signature: now } = await api("signature");
        if (signature && now !== signature) loadAll();
      } catch (e) { /* the server stopped: keep what is shown */ }
    }, 2000);
    return () => clearInterval(timer);
  }, [signature]);

  // one edit of the open model's files; the server answers with the step as it now reads
  const edit = useCallback(async (op, args) => {
    try {
      const out = await api("edit", { step: where.id, file: where.file, op, ...args });
      setStep(out.step);
      setChanges(out.changes);
      setNotice(null);
      loadAll();  // the run order's marks and the problem count
      return true;
    } catch (e) {
      setNotice(String(e.message || e));
      return false;
    }
  }, [where.id, where.file]);
  const undo = useCallback(async (all) => {
    try {
      const out = await api("undo", { all });
      setChanges(out.changes);
      setNotice(out.undone.length ? null : "Nothing to undo.");
      await loadAll();
    } catch (e) {
      setNotice(String(e.message || e));
    }
  }, []);

  if (error) return html`<div class="card" style="margin:24px"><h2>Could not read the project</h2><p class="error">${error}</p></div>`;
  if (!project || !order) return html`<p class="loading">Reading the project…</p>`;
  const open = (id, file) => { location.hash = encodeURIComponent(file ? `${id}|${file}` : id); };
  return html`<div class="app">
    <${Top} project=${project} />
    <div class="cols">
      <${RunOrder} order=${order} current=${where.id} open=${open} />
      <main class="main">
        ${notice ? html`<div class="notice" role="alert"><span>${notice}</span>
          <button class="ghost" onClick=${() => setNotice(null)}>Close</button></div>` : null}
        ${project.error ? html`<div class="card"><h2>project.yaml could not be read</h2><p class="error">${project.error}</p></div>` :
          step ? html`<${StepView} step=${step} open=${open} edit=${edit} />` : html`<p class="loading">Reading the step…</p>`}
      </main>
      <${Side} step=${step} project=${project} open=${open} changes=${changes} undo=${undo} />
    </div>
  </div>`;
}

function Top({ project }) {
  const n = (project.problems || []).length;
  return html`<header class="top">
    <span class="brand">choicegraph</span>
    <span class="proj"><strong>${project.name}</strong>${project.extends && project.extends.length ?
      html`<span>extends ${project.extends.join(" → ")}</span>` : null}</span>
    <nav class="tabs" aria-label="Screens">
      <button class="tab" aria-current="page">Models</button>
      <button class="tab" disabled title="Coming in a later version">Run</button>
      <button class="tab" disabled title="Coming in a later version">Results</button>
    </nav>
    <span class="spacer"></span>
    ${project.error ? html`<span class="chip bad">project.yaml has an error</span>` :
      n ? html`<span class="chip bad" title=${project.problems.join("\n")}>${n} problem${n === 1 ? "" : "s"} lint found</span>` :
      html`<span class="chip good">Every step fits</span>`}
  </header>`;
}

function RunOrder({ order, current, open }) {
  const items = [];
  let stage = null;
  let loop = null;
  let inLoop = [];
  const flush = () => {
    if (loop) items.push(html`<div class="loop"><div class="loop-head">loop <strong>${loop.name}</strong>, at most ${loop.max_iterations} passes</div>${inLoop}</div>`);
    loop = null;
    inLoop = [];
  };
  for (const s of order.steps) {
    const lp = order.loops.find((l) => l.name === s.loop) || null;
    if ((lp && lp.name) !== (loop && loop.name)) { flush(); loop = lp; stage = null; }
    const out = loop ? inLoop : items;
    const head = `${s.package} / ${s.stage || "steps"}`;
    if (head !== stage) { out.push(html`<div class="stage-head">${head}</div>`); stage = head; }
    const dot = s.kind === "model" ? "model" : s.kind === "own code" ? "own" : s.kind === "code" ? "code" : "matrices";
    out.push(html`<button class="step-row" aria-current=${s.id === current ? "true" : "false"} onClick=${() => open(s.id)}
        title=${`${s.label}: ${s.kind}`}>
      <span class="num mono">${s.number}</span><span class=${`dot k-${dot}`} aria-hidden="true"></span>
      <span class="name mono">${s.label}</span>
      ${s.problems ? html`<span class="bang" title="lint found a problem">!</span>` : null}
    </button>`);
  }
  flush();
  return html`<aside class="order" aria-label="Run order">
    <h2>Run order</h2>
    <p class="hint">Every step, in the order it runs. Click one to open it.</p>
    <div class="order-list">${order.error ? html`<p class="error">${order.error}</p>` : items}</div>
  </aside>`;
}

function StepView({ step, open, edit }) {
  const [lit, setLit] = useState(null);
  const [filter, setFilter] = useState("");
  useEffect(() => { setLit(null); }, [step.id, step.model && step.model.file]);
  if (step.error) return html`<div class="card"><h2>${step.id || "Step"}</h2><p class="error">${step.error}</p></div>`;
  const where = [step.package, step.stage].filter(Boolean).join(" / ") + (step.loop ? `, in loop ${step.loop}` : "");
  return html`<div>
    <div class="where">${where}</div>
    <h1 class="step-name">${step.label}</h1>
    <div class="facts">
      <span class="chip">${step.kind === "model" ? "choice model" : step.kind === "own code" ? "your code" : step.kind === "code" ? "extension code" : step.kind}</span>
      ${step.summary.map((t) => html`<span class="chip">${t}</span>`)}
    </div>
    ${step.model ? html`
      ${step.files.length > 1 ? html`<div class="files" role="tablist" aria-label="Specs this step reads">
        ${step.files.map((f, i) => html`<button class="file-tab mono" role="tab" aria-current=${f.open ? "true" : "false"}
          onClick=${() => open(step.id, i === 0 ? null : f.file)}>${f.file}</button>`)}
      </div>` : null}
      <${Model} key=${step.id + "|" + step.model.file} model=${step.model} lit=${lit} setLit=${setLit}
        filter=${filter} setFilter=${setFilter} edit=${edit} />` :
      html`<${CodeStep} step=${step} />`}
  </div>`;
}

function scrollTo(selector) {
  requestAnimationFrame(() => {
    const el = document.querySelector(selector);
    if (el) el.scrollIntoView({ block: "nearest", behavior: "smooth" });
  });
}

function Model({ model, lit, setLit, filter, setFilter, edit }) {
  const [editing, setEditing] = useState(null);  // a term's index, or "new"
  const pick = (name) => {
    const next = lit === name ? null : name;
    setLit(next);
    if (next) {
      scrollTo(`[data-coef="${CSS.escape(next)}"]`);
      const t = model.terms.find((x) => x.coefficients.includes(next));
      if (t) scrollTo(`[data-term="${t.index}"]`);
    }
  };
  if (model.problem) return html`<div class="card"><h2>${model.file}</h2><p class="error">${model.problem}</p></div>`;
  const words = filter.trim().toLowerCase();
  const shown = words ? model.terms.filter((t) => t.text.toLowerCase().includes(words)) : model.terms;
  const addRow = (name, text) => edit("add_row", { values: newRow(name, text) });
  return html`<div class="two">
    ${model.key ? html`<section class="pane" aria-label="Utilities">
      <div class="pane-head"><h2>Utilities</h2><span class="file">${model.file}</span>
        <span class="badge">${model.terms.length} term${model.terms.length === 1 ? "" : "s"}</span>
        <${Owner} owned=${model.owned} overrides=${model.overrides} what="spec" /></div>
      <div class="code">
        <div class="legend" aria-hidden="true">${LEGEND.map(([k, label]) => html`<span class=${`t-${k}`} style=${k === "coefficient" ? "color:var(--tok-coefficient)" : ""}>${label}</span>`)}</div>
        <div class="filter"><input aria-label="Filter the terms" placeholder="Filter the terms, for example income" spellcheck="false"
          value=${filter} onInput=${(e) => setFilter(e.target.value)} />
          <span>${words ? `${shown.length} of ${model.terms.length}` : ""}</span></div>
        ${shown.map((t) => editing === t.index ?
          html`<${TermEditor} key=${"e" + t.index} model=${model} start=${t.text} number=${t.index + 1} edit=${edit}
            save=${(text) => edit("set_term", { index: t.index, text, expect: t.text })} close=${() => setEditing(null)} />` :
          html`<${TermRow} key=${t.index} term=${t} lit=${lit} pick=${pick} addRow=${addRow}
            onEdit=${() => setEditing(t.index)}
            onCopy=${() => edit("add_term", { index: t.index, text: t.text })}
            onDelete=${() => edit("delete_term", { index: t.index, expect: t.text })} />`)}
        ${editing === "new" ? html`<${TermEditor} key="new" model=${model} start="" number=${model.terms.length + 1} edit=${edit}
            save=${(text) => edit("add_term", { text })} close=${() => setEditing(null)} />` :
          html`<div class="add-term"><button class="mini" onClick=${() => setEditing("new")}>Add a term</button></div>`}
      </div>
      <p class="muted help">Click a coefficient to see its rows and every term that uses it. Edit, Copy and Delete change
        lines of the spec; each change shows on the right as the lines it writes, and can be undone.</p>
    </section>` : html`<section class="pane"><div class="card"><h2>No utilities</h2>
      <p class="muted">${model.file} has no utilities: list. A probability table or an extension's own kind of model
      has its settings in the spec itself.</p></div></section>`}
    <${Coefficients} model=${model} lit=${lit} pick=${pick} edit=${edit} />
  </div>`;
}

function Owner({ owned, overrides, what }) {
  if (owned && overrides) return html`<span class="badge own" title=${`Stands in for ${overrides}: the starter's later changes to it no longer reach this project`}>this project's own copy</span>`;
  if (owned) return html`<span class="badge own">this project's file</span>`;
  return html`<span class="badge" title=${`Read from a project this one extends, or from the extension. The first edit copies the ${what} into this project.`}>from the starter: an edit copies it here</span>`;
}

function Tokens({ term, lit, pick }) {
  return term.tokens.map((k) => k.kind === "coefficient" ?
    html`<button class=${`tk${k.name === lit ? " on" : ""}${term.missing.includes(k.name) ? " gone" : ""}`}
      aria-label=${`coefficient ${k.name}: show its rows and every term that uses it`} onClick=${() => pick(k.name)}>${k.text}</button>` :
    k.kind === "space" ? " " : html`<span class=${`t-${k.kind}`}>${k.text}</span>`);
}

function TermRow({ term, lit, pick, addRow, onEdit, onCopy, onDelete }) {
  const on = lit && term.coefficients.includes(lit);
  return html`<div class=${`term${on ? " lit" : ""}`} data-term=${term.index}>
    <span class="n" aria-hidden="true">${term.index + 1}</span>
    <div class="body"><${Tokens} term=${term} lit=${lit} pick=${pick} />
      ${term.missing.map((m) => html`<div class="lack"><span class="warn">p.${m} has no row in the coefficients file</span>
        <button class="mini" onClick=${() => addRow(m, term.text)}>Add the row</button></div>`)}
    </div>
    <div class="term-tools">
      <button class="mini" aria-label=${`Edit term ${term.index + 1}`} onClick=${onEdit}>Edit</button>
      <button class="mini" aria-label=${`Copy term ${term.index + 1}`} onClick=${onCopy}>Copy</button>
      <button class="mini" aria-label=${`Delete term ${term.index + 1}`} onClick=${onDelete}>Delete</button>
    </div>
  </div>`;
}

// the names a term can use, for the chips under the editor: coefficients, and the data and names the spec uses
function vocabulary(model) {
  const words = new Set();
  for (const r of model.rows) words.add(`p.${r.name}`);
  for (const t of model.terms) for (const k of t.tokens) {
    if (k.kind === "coefficient" || k.kind === "data" || k.kind === "constant" || k.kind === "name") words.add(k.text);
  }
  return [...words].sort();
}

// a new row for a coefficient a term names: blank cells to fill when the term reads it by alternative (p.x[..., alt]),
// else a value of 0, so that the row is whole from the start
function newRow(name, text) {
  const byAlt = new RegExp(`\\bp\\.${name}\\[[^\\]]*\\balt\\b`).test(text || "");
  return byAlt ? { name } : { name, value: "0" };
}

function brackets(text) {
  let depth = 0;
  for (const ch of text) {
    if (ch === "(" || ch === "[") depth++;
    else if (ch === ")" || ch === "]") depth--;
    if (depth < 0) return "a bracket closes before it opens";
  }
  return depth ? `${depth} bracket${depth === 1 ? "" : "s"} still open` : null;
}

function TermEditor({ model, start, number, save, close, edit }) {
  const [text, setText] = useState(start);
  const [caret, setCaret] = useState(start.length);
  const box = useRef(null);
  useEffect(() => { if (box.current) { box.current.focus(); box.current.setSelectionRange(start.length, start.length); } }, []);
  const word = (text.slice(0, caret).match(/[\w.]+$/) || [""])[0];
  const vocab = vocabulary(model);
  const hints = word.length >= 2 ? vocab.filter((w) => w !== word && w.toLowerCase().includes(word.toLowerCase())).slice(0, 8) : [];
  const use = (w) => {
    const next = text.slice(0, caret - word.length) + w + text.slice(caret);
    setText(next);
    const at = caret - word.length + w.length;
    setCaret(at);
    requestAnimationFrame(() => { if (box.current) { box.current.focus(); box.current.setSelectionRange(at, at); } });
  };
  const names = [...new Set([...text.matchAll(/\bp\.(\w+)/g)].map((m) => m[1]))];
  const problem = brackets(text);
  const submit = async () => { if (!problem && text.trim() && await save(text)) close(); };
  const key = (e) => {
    if (e.key === "Escape") close();
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); submit(); }
  };
  return html`<div class="term editing">
    <span class="n" aria-hidden="true">${number}</span>
    <div class="body">
      <textarea ref=${box} class="mono" rows="2" spellcheck="false" aria-label=${`Term ${number}`}
        placeholder="p.coef_name[alt] * chooser.column" value=${text}
        onInput=${(e) => { setText(e.target.value); setCaret(e.target.selectionStart); }}
        onKeyUp=${(e) => setCaret(e.target.selectionStart)} onClick=${(e) => setCaret(e.target.selectionStart)} onKeyDown=${key} />
      ${hints.length ? html`<div class="hints"><span>Names that fit:</span>${hints.map((h) => html`<button class="sug mono" onClick=${() => use(h)}>${h}</button>`)}</div>` : null}
      ${problem ? html`<span class="warn">${problem}</span>` : null}
      ${names.map((n) => html`<${InlineRows} model=${model} name=${n} text=${text} edit=${edit} />`)}
      <div class="editor-tools">
        <button class="mini primary" disabled=${!!problem || !text.trim()} onClick=${submit}>Save</button>
        <button class="mini" onClick=${close}>Cancel</button>
        <span class="muted-dark">Ctrl+Enter saves, Esc cancels</span>
      </div>
    </div>
  </div>`;
}

// the values of one coefficient the term being edited names, under it, so a term and its values are made in one place
function InlineRows({ model, name, text, edit }) {
  const rows = model.rows.filter((r) => r.name === name);
  if (!rows.length) return html`<div class="lack"><span class="warn">p.${name} has no row yet</span>
    <button class="mini" onClick=${() => edit("add_row", { values: newRow(name, text) })}>Add the row</button></div>`;
  return html`<div class="inline-rows">
    <span class="inline-name mono">${name}</span>
    ${rows.slice(0, 4).map((r) => html`<${Cells} model=${model} row=${r} edit=${edit} dark />`)}
    ${rows.length > 4 ? html`<span class="muted-dark">and ${rows.length - 4} more rows on the right</span>` : null}
  </div>`;
}

function Cells({ model, row, edit, dark }) {
  const [extra, setExtra] = useState([]);  // blank columns the person chose to fill
  const filled = model.columns.filter((c) => row.values[c] !== "" || extra.includes(c));
  const blank = model.columns.filter((c) => !filled.includes(c));
  const set = (c, v) => {
    if ((row.values[c] || "") === v.trim()) return;
    edit("set_cell", { line: row.line, expect: row.key, values: { [c]: v } });
  };
  return html`<div class=${`cells${dark ? " dark" : ""}`}>
    ${row.index ? html`<span class="index">${row.index}</span>` : null}
    ${filled.map((c) => html`<label class="cell"><span>${c}</span><input class="mono" size="7" value=${row.values[c] || ""}
      aria-label=${`${row.key}, ${c}`} onChange=${(e) => set(c, e.target.value)} /></label>`)}
    ${blank.length ? html`<select class="fill" aria-label=${`Fill another column of ${row.key}`} value=""
      onChange=${(e) => { if (e.target.value) setExtra([...extra, e.target.value]); }}>
      <option value="">${filled.length ? "+ column" : "+ fill a column"}</option>
      ${blank.map((c) => html`<option value=${c}>${c}</option>`)}</select>` : null}
  </div>`;
}

function Coefficients({ model, lit, pick, edit }) {
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");
  const [index, setIndex] = useState("");
  if (!model.coefficients_file) return html`<section class="pane" aria-label="Coefficients"><div class="card"><h2>Coefficients</h2>
    <p class="muted">This spec names no coefficients file.</p></div></section>`;
  if (!model.coefficients_path) return html`<section class="pane" aria-label="Coefficients"><div class="card"><h2>Coefficients</h2>
    <p class="error">${model.coefficients_file} is not in any folder of the package.</p></div></section>`;
  const add = async () => {
    if (await edit("add_row", { values: index.trim() ? { name: name.trim(), index: index.trim() } : { name: name.trim() } })) {
      setAdding(false); setName(""); setIndex("");
    }
  };
  return html`<section class="pane" aria-label="Coefficients">
    <div class="pane-head"><h2>Coefficients</h2><span class="file">${model.coefficients_shown}</span>
      <span class="badge">${model.rows.length} row${model.rows.length === 1 ? "" : "s"}</span>
      <${Owner} owned=${model.coefficients_owned} overrides=${model.coefficients_overrides} what="coefficients file" /></div>
    <div class="rows">${groups(model.rows).map(([rname, rows]) => {
      const used = [...new Set(rows.flatMap((r) => r.used_by))].sort((a, b) => a - b);
      const use = rname === "mu" ? "a nest's scale" : used.length ?
        `used by term${used.length === 1 ? "" : "s"} ${used.map((i) => i + 1).join(", ")}` : null;
      return html`<div class=${`row${lit === rname ? " lit" : ""}`} data-coef=${rname}>
        <div class="row-head"><button class="coef-name" aria-pressed=${lit === rname ? "true" : "false"}
          onClick=${() => pick(rname)}>${rname}</button>${rows.length > 1 ? html`<span class="muted">${rows.length} rows</span>` : null}</div>
        ${rows.map((r) => html`<div class="sub"><${Cells} model=${model} row=${r} edit=${edit} />
          ${r.note ? html`<span class="note">${r.note}</span>` : null}
          <button class="del" aria-label=${`Delete row ${r.key}`} onClick=${() => edit("delete_row", { line: r.line, expect: r.key })}>Delete</button></div>`)}
        ${use ? html`<div class="use">${use}</div>` : html`<div class="use none">no term uses this row</div>`}
      </div>`;
    })}</div>
    ${adding ? html`<div class="row add-row">
      <label>Name <input class="mono" value=${name} placeholder="coef_name" onInput=${(e) => setName(e.target.value)} /></label>
      <label>Index <input class="mono" value=${index} placeholder="optional, e.g. work" onInput=${(e) => setIndex(e.target.value)} /></label>
      <button class="ghost" disabled=${!name.trim()} onClick=${add}>Add</button><button class="ghost" onClick=${() => setAdding(false)}>Cancel</button>
    </div>` : html`<button class="ghost add" onClick=${() => setAdding(true)}>Add a coefficient</button>`}
  </section>`;
}

function groups(rows) {
  // the rows of one coefficient (one per index value) together, in the order the file first names each
  const out = new Map();
  for (const r of rows) {
    if (!out.has(r.name)) out.set(r.name, []);
    out.get(r.name).push(r);
  }
  return [...out.entries()];
}

function CodeStep({ step }) {
  const settings = step.settings && Object.keys(step.settings).length ? JSON.stringify(step.settings, null, 2) : null;
  return html`<div class="card">
    <h2>${step.kind === "own code" ? "Your code" : step.kind === "code" ? "A step of the extension's code" : "Trip matrices"}</h2>
    <p class="muted">This step has no utilities. ${step.declared.file ? html`It is listed in <span class="mono">${step.declared.file}:${step.declared.line}</span>.` : null}</p>
    ${step.detail.length ? html`<ul class="links">${step.detail.map((d) => html`<li class="muted">${d}</li>`)}</ul>` : null}
    ${settings ? html`<h3>Settings</h3><pre class="settings">${settings}</pre>` : null}
  </div>`;
}

function Writes({ changes, undo }) {
  if (!changes.length) return html`<div class="writes-box">Nothing yet. Change a coefficient or edit a term and the lines appear here.</div>`;
  return html`<div>
    ${changes.map((c) => html`<div class="diff">
      <div class="diff-file mono">${c.file}</div>
      ${c.copied_from ? html`<div class="diff-note">new file, copied from ${c.copied_from}; only the changed lines are shown</div>` : null}
      ${c.gone ? html`<div class="diff-note">taken out</div>` : null}
      ${c.lines.map((l) => html`<div class=${`dl ${l.sign === "-" ? "minus" : "plus"}`}><span class="ln">${l.line}</span><span class="sg">${l.sign}</span><span class="tx">${l.text}</span></div>`)}
    </div>`)}
    <div class="undo"><button class="ghost" onClick=${() => undo(false)}>Undo the last edit</button>
      <button class="ghost" onClick=${() => undo(true)}>Undo all</button></div>
  </div>`;
}

function Side({ step, project, open, changes, undo }) {
  const fromList = (list) => list.length ? html`<ul class="links">${list.map((d) => html`<li>
    ${d.step ? html`<button onClick=${() => open(d.step)}>${d.step.split(":")[1]}</button>` : "the inputs"}
    ${d.next_pass ? html`<span class="muted"> (the pass before)</span>` : null}
    <div class="cols-read">${d.columns.join(", ")}</div></li>`)}</ul>` : null;
  const about = !step || step.error || project.error ?
    html`<p class="muted">Open a step in the list on the left to see whether it fits and what it reads.</p>` : html`
    <h3>Does it fit?</h3>
    ${step.problems.length ? step.problems.map((p) => html`<div class="fit bad"><strong aria-hidden="true">✗ </strong>${p}</div>`) :
      html`<div class="fit good"><strong aria-hidden="true">✓ </strong>Lint finds nothing wrong with this step.</div>`}
    <h3>Reads what these steps write</h3>
    ${fromList(step.reads_from) || html`<p class="muted">Only the inputs and skims.</p>`}
    <h3>Writes</h3>
    ${step.writes.length ? html`<div class="cols-read mono muted">${step.writes.join(", ")}</div>` : html`<p class="muted">Nothing another step reads by name.</p>`}
    <h3>Read by</h3>
    ${fromList(step.read_by) || html`<p class="muted">No later step reads what it writes.</p>`}
    <h3>Where it is listed</h3>
    <p class="muted mono">${step.declared.file}${step.declared.line ? `:${step.declared.line}` : ""}</p>`;
  return html`<aside class="side" aria-label="About this step">
    ${about}
    <h3>What this writes to the files</h3>
    <${Writes} changes=${changes} undo=${undo} />
    <p class="muted">The files stay the truth. Edit them by hand and this page follows.</p>
  </aside>`;
}

render(html`<${App} />`, document.getElementById("app"));
