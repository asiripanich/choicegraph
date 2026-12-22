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

// a term being written and not saved yet: leaving the step or the page asks first
const draft = { text: null };
const leave = () => draft.text === null || confirm("The term you are writing is not saved. Leave it?");
addEventListener("beforeunload", (e) => { if (draft.text !== null) e.preventDefault(); });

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
  const [screen, showScreen] = useState("models");
  const setScreen = (s) => { if (s === screen || leave()) { if (s !== screen) draft.text = null; showScreen(s); } };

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
    const on = () => { draft.text = null; setWhere(stepFromHash()); };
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
    // while a file does not read (it is being edited by hand) the step stays as it was, with any term being written
    api(q).then((s) => setStep((old) => s.unread && old && !old.error ? old : s), (e) => setStep({ error: String(e.message || e) }));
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
  // a change of a step's settings or place (any step, not only the open one). In a starter's package a move or a
  // take out is one line of steps: in project.yaml; in a package.yaml the project owns, that file is edited.
  const stepEdit = useCallback(async (id, op, args) => {
    try {
      const out = await api("edit", { step: id, op, ...args });
      setChanges(out.changes);
      setNotice(null);
      if (out.step && id === where.id) setStep(out.step);
      if (!out.step && id === where.id) {  // taken out: open the step that now has its place
        setStep(null);  // never act on the step that went
        const o = await api("steps");
        const next = o.steps.find((s) => s.package === (step && step.package) && s.index >= (args.index || 0)) || o.steps[0];
        if (next) location.replace(`#${encodeURIComponent(next.id)}`);
      }
      loadAll();
      return true;
    } catch (e) {
      setNotice(String(e.message || e));
      return false;
    }
  }, [where.id, step]);
  const undo = useCallback(async (all) => {
    try {
      const out = await api("undo", { all });
      setChanges(out.changes);
      setNotice(out.kept.length ? out.kept.join(" ") : out.undone.length ? null : "Nothing to undo.");
      await loadAll();
    } catch (e) {
      setNotice(String(e.message || e));
    }
  }, []);

  if (error) return html`<div class="card" style="margin:24px"><h2>Could not read the project</h2><p class="error">${error}</p></div>`;
  if (!project || !order) return html`<p class="loading">Reading the project…</p>`;
  const open = (id, file) => {
    const to = encodeURIComponent(file ? `${id}|${file}` : id);
    if (location.hash.slice(1) !== to && leave()) location.hash = to;
  };
  if (screen === "results") return html`<div class="app">
    <${Top} project=${project} screen=${screen} setScreen=${setScreen} />
    <${ResultsScreen} open=${(id) => { setScreen("models"); open(id); }} />
  </div>`;
  if (screen === "run") return html`<div class="app">
    <${Top} project=${project} screen=${screen} setScreen=${setScreen} />
    <${RunScreen} project=${project} order=${order} open=${(id) => { setScreen("models"); open(id); }} />
  </div>`;
  return html`<div class="app">
    <${Top} project=${project} screen=${screen} setScreen=${setScreen} />
    <div class="cols">
      <${RunOrder} order=${order} current=${where.id} open=${open} stepEdit=${stepEdit} />
      <main class="main">
        ${notice ? html`<div class="notice toast" role="alert"><span>${notice}</span>
          <button class="ghost" onClick=${() => setNotice(null)}>Close</button></div>` : null}
        ${project.error ? html`<div class="card" role="alert"><h2>The project could not be read</h2><p class="error">${project.error}</p>
          <p class="muted">${step && !step.error ? "The step below is as it was before. " : ""}The page follows once the file reads again.</p></div>` : null}
        ${step && step.error && project.error ? null : step ? html`<${StepView} step=${step} open=${open} edit=${edit} stepEdit=${stepEdit} />` : html`<p class="loading">Reading the step…</p>`}
      </main>
      <${Side} step=${step} project=${project} open=${open} changes=${changes} undo=${undo} />
    </div>
  </div>`;
}

function Top({ project, screen, setScreen }) {
  const n = (project.problems || []).length;
  return html`<header class="top">
    <span class="brand">choicegraph</span>
    <span class="proj"><strong>${project.name}</strong>${project.extends && project.extends.length ?
      html`<span>extends ${project.extends.join(" → ")}</span>` : null}</span>
    <nav class="tabs" aria-label="Screens">
      <button class="tab" aria-current=${screen === "models" ? "page" : "false"} onClick=${() => setScreen("models")}>Models</button>
      <button class="tab" aria-current=${screen === "run" ? "page" : "false"} onClick=${() => setScreen("run")}>Run</button>
      <button class="tab" aria-current=${screen === "results" ? "page" : "false"} onClick=${() => setScreen("results")}>Results</button>
    </nav>
    <span class="spacer"></span>
    ${project.error ? html`<span class="chip bad">a file does not read</span>` :
      n ? html`<span class="chip bad" title=${project.problems.join("\n")}>${n} problem${n === 1 ? "" : "s"} lint found</span>` :
      html`<span class="chip good">Every step fits</span>`}
  </header>`;
}

function RunOrder({ order, current, open, stepEdit }) {
  const [drag, setDrag] = useState(null);  // the step being dragged
  const [over, setOver] = useState(null);
  // where a step can be dropped: anywhere in its package (a line of steps: in project.yaml), or in its stage
  // (a package.yaml the project owns, edited in place)
  const group = (s) => s.scope === "package" ? s.package : `${s.package}|${s.stage}`;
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
    const fits = drag && drag !== s && group(drag) === group(s);
    out.push(html`<button class=${`step-row${over === s.id && fits ? " drop" : ""}${drag === s ? " dragging" : ""}`}
        aria-current=${s.id === current ? "true" : "false"} onClick=${() => open(s.id)}
        title=${`${s.label}: ${s.kind}. Drag it to another place in its ${s.scope}.`} draggable="true"
        onDragStart=${(e) => { setDrag(s); e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", s.id); }}
        onDragEnd=${() => { setDrag(null); setOver(null); }}
        onDragOver=${(e) => { if (fits) { e.preventDefault(); setOver(s.id); } }}
        onDragLeave=${() => setOver(null)}
        onDrop=${(e) => { e.preventDefault(); const d = drag; setDrag(null); setOver(null);
          if (d && fits) stepEdit(d.id, "move_step", { index: d.index, to: s.index }); }}>
      <span class="num mono">${s.number}</span><span class=${`dot k-${dot}`} aria-hidden="true"></span>
      <span class="name mono">${s.label}</span>
      ${s.problems ? html`<span class="bang" title="lint found a problem">!</span>` : null}
    </button>`);
  }
  flush();
  const out = order.taken_out || [];
  return html`<aside class="order" aria-label="Run order">
    <h2>Run order</h2>
    <p class="hint">Every step, in the order it runs. Click one to open it; drag it to move it in its package.</p>
    <div class="order-list">${order.error ? html`<p class="error">${order.error}</p>` : items}</div>
    ${out.length ? html`<div class="taken-out" aria-label="Taken out of the run">
      <div class="stage-head">taken out by project.yaml</div>
      ${out.map((t) => html`<div class="taken-row"><span class="name mono">${t.package}.${t.label}</span>
        <button class="ghost" title="Drop its null line from steps: in project.yaml"
          onClick=${() => stepEdit(t.id, "put_back_step", {})}>Put back</button></div>`)}
    </div>` : null}
  </aside>`;
}

function Place({ step, stepEdit }) {
  const l = step.list;
  if (!l) return null;
  const move = (to) => stepEdit(step.id, "move_step", { index: l.index, to });
  const only = l.first === l.last;
  return html`<div class="place" aria-label="Its place in the run">
    <button class="ghost" disabled=${l.index <= l.first} onClick=${() => move(l.index - 1)}>Move up</button>
    <button class="ghost" disabled=${l.index >= l.last} onClick=${() => move(l.index + 1)}>Move down</button>
    <button class="ghost" disabled=${only} title=${only ? `It is the only step of its ${l.scope}` : ""}
      onClick=${() => stepEdit(step.id, "take_out_step", { index: l.index })}>Take out of the run</button>
    <span class="muted">${l.owned
      ? html`moves edit <span class="mono">${l.file}</span>`
      : html`a move writes one line to <span class="mono">steps:</span> in project.yaml`}</span>
  </div>`;
}

function Settings({ step, stepEdit }) {
  const st = step.settings;
  const [adding, setAdding] = useState(false);
  const [key, setKey] = useState("");
  const [value, setValue] = useState("");
  if (!st || !st.goes_to) return null;
  const set = (k, v) => stepEdit(step.id, "set_setting", { key: k, value: v });
  const add = async () => { if (await set(key.trim(), value)) { setAdding(false); setKey(""); setValue(""); } };
  return html`<section class="card settings-card" aria-label="Settings">
    <div class="settings-head"><h2>Settings</h2><span class="muted">the step's <span class="mono">with:</span>, and how it finds shadow prices; a change goes to${" "}
      <span class="mono">${st.goes_to === "project.yaml" ? "steps: in project.yaml" : st.goes_to}</span></span></div>
    ${st.rows.length ? html`<div class="set-rows">${st.rows.map((r) => html`<div class=${`set-row${r.filled ? " filled" : ""}`}>
      <span class="set-key mono">${r.key}</span>
      ${r.filled ? html`<span class="set-val mono muted" title=${r.value}>${r.value}</span>
          <span class="muted">${r.fixed ? "set by the extension" : "the extension's default"}</span>
          ${r.fixed ? null : html`<button class="ghost" onClick=${() => set(r.key, r.value)}>Set it here</button>`}` :
        r.value === null ? html`<span class="set-val muted">taken out</span><span></span>
          <button class="ghost" onClick=${() => stepEdit(step.id, "restore_setting", { key: r.key })}>Put back the starter's</button>` :
        html`<input class="set-val mono" aria-label=${`${r.key}, value`} value=${r.value} spellcheck="false"
            onKeyDown=${(e) => { if (e.key === "Enter") e.target.blur(); if (e.key === "Escape") { e.target.value = r.value; e.target.blur(); } }}
            onBlur=${(e) => { if (e.target.value.trim() !== r.value) set(r.key, e.target.value); }} />
          <span class="muted">${r.changed ? html`changed${r.starter !== null ? html`; the starter's: <span class="mono">${r.starter}</span>` : " here"}` :
            r.goes_to && r.goes_to !== st.goes_to ? html`a change goes to steps: in ${r.goes_to}` : ""}</span>
          <span class="set-tools">
            ${r.restorable && r.starter !== null ? html`<button class="ghost" onClick=${() => stepEdit(step.id, "restore_setting", { key: r.key })}>Put back the starter's</button>` : null}
            <button class="del" aria-label=${`Take out ${r.key}`} onClick=${() => stepEdit(step.id, "unset_setting", { key: r.key })}>Take out</button>
          </span>`}
    </div>`)}</div>` : st.in_file ? null : html`<p class="muted">No settings. ${step.kind === "model" ? "A model's own settings are in its spec." : ""}</p>`}
    ${st.in_file ? html`<p class="muted">What the step does is written in <span class="mono">${st.in_file}</span>; ${st.in_file_owned ? "edit it there" : "to change it, give the project its own copy of the file"}.</p>` : null}
    ${adding ? html`<div class="add-row set-add">
      <label>Name <input class="mono" value=${key} placeholder="max_iterations" onInput=${(e) => setKey(e.target.value)} /></label>
      <label>Value <input class="mono" value=${value} placeholder="10, [1, 2] or {a: 1}" onInput=${(e) => setValue(e.target.value)}
        onKeyDown=${(e) => { if (e.key === "Enter") add(); }} /></label>
      <button class="ghost" disabled=${!key.trim() || !value.trim()} onClick=${add}>Add</button>
      <button class="ghost" onClick=${() => setAdding(false)}>Cancel</button></div>` :
      html`<button class="ghost add" onClick=${() => setAdding(true)}>Add a setting</button>`}
  </section>`;
}

function StepView({ step, open, edit, stepEdit }) {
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
    <${Place} step=${step} stepEdit=${stepEdit} />
    <${Settings} key=${step.id} step=${step} stepEdit=${stepEdit} />
    ${step.model ? html`
      ${step.files.length > 1 ? html`<div class="files" role="tablist" aria-label="Specs this step reads">
        ${step.files.map((f, i) => html`<button class="file-tab mono" role="tab" aria-current=${f.open ? "true" : "false"}
          onClick=${() => open(step.id, i === 0 ? null : f.file)}>${f.file}</button>`)}
      </div>` : null}
      <${Model} key=${step.id + "|" + step.model.file} model=${step.model} lit=${lit} setLit=${setLit}
        filter=${filter} setFilter=${setFilter} edit=${edit} open=${open} step=${step.id} />` :
      html`<${CodeStep} step=${step} />`}
  </div>`;
}

function scrollTo(selector) {
  requestAnimationFrame(() => {
    const el = document.querySelector(selector);
    if (el) el.scrollIntoView({ block: "nearest", behavior: "smooth" });
  });
}

// The tabs of a spec: its terms, then what they are made of. Only the terms are edited here; the rest shows as
// written, with its line, and is edited in the file.
function tabsOf(model) {
  const count = (section) => model.parts.filter((p) => p.section === section).length;
  return [
    ["terms", "Utilities", model.terms.length],
    ["attributes", "Attributes", count("attributes")],
    ["alternatives", "Alternatives", Math.max(model.alternatives.length, count("availability"))],
    ["nests", "Nests", model.nests ? nestsIn(model.nests) : 0],
    ["prepare", "Prepared columns", count("prepare")],
    ["settings", "Settings", count("settings")],
  ].filter(([k, , n]) => n || k === "terms" && model.key);
}

function Model({ model, lit, setLit, filter, setFilter, edit, open, step }) {
  const [editing, setEditing] = useState(null);  // a term's index, or "new"
  const [tab, setTab] = useState(model.key ? "terms" : "settings");
  const [asked, setAsked] = useState(null);  // {at: the line clicked in, trail: [name, a name in its definition, ...]}
  const ask = (at, ref) => setAsked((a) => a && a.at === at && a.trail.length === 1 && a.trail[0] === ref ? null : { at, trail: [ref] });
  const answer = (at) => asked && asked.at === at ? html`<${Answer} model=${model} trail=${asked.trail} open=${open} step=${step}
    follow=${(ref) => setAsked({ at, trail: [...asked.trail, ref] })} back=${(n) => setAsked({ at, trail: asked.trail.slice(0, n) })}
    close=${() => setAsked(null)} />` : null;
  const on = (at) => asked && asked.at === at ? asked.trail[0] : null;
  const show = (k) => { if (k !== tab && leave()) { draft.text = null; setEditing(null); setAsked(null); setFilter(""); setTab(k); if (pane.current) pane.current.scrollTop = 0; } };
  const pane = useRef(null);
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
  const tabs = tabsOf(model);
  return html`<div class="two">
    <section class=${`pane${tab === "nests" ? " wide" : ""}`} aria-label="The model" ref=${pane}>
      <div class="pane-head"><span class="file">${model.file}</span>
        <${Owner} owned=${model.owned} overrides=${model.overrides} what="spec" />
        <div class="part-tabs" role="tablist" aria-label="Parts of the spec">${tabs.map(([k, label, n]) => html`<button role="tab"
          class="part-tab" aria-selected=${k === tab ? "true" : "false"} onClick=${() => show(k)}>${label} <span>${n}</span></button>`)}</div></div>
      ${tab !== "terms" ? html`<${Parts} model=${model} tab=${tab} ask=${ask} on=${on} answer=${answer} filter=${filter} setFilter=${setFilter} />` : html`
      <div class="code">
        <div class="legend" aria-hidden="true">${LEGEND.map(([k, label]) => html`<span class=${`t-${k}`} style=${k === "coefficient" ? "color:var(--tok-coefficient)" : ""}>${label}</span>`)}</div>
        <div class="filter"><input aria-label="Filter the terms" placeholder="Filter the terms, for example income" spellcheck="false"
          value=${filter} onInput=${(e) => setFilter(e.target.value)} />
          <span>${words ? `${shown.length} of ${model.terms.length}` : ""}</span></div>
        ${shown.map((t) => editing === t.index ?
          html`<${TermEditor} key=${"e" + t.index} model=${model} start=${t.text} number=${t.index + 1} edit=${edit}
            save=${(text) => edit("set_term", { index: t.index, text, expect: t.text })} close=${() => setEditing(null)} />` :
          html`<${TermRow} key=${t.index} term=${t} lit=${lit} pick=${pick} addRow=${addRow}
            ask=${(ref) => ask(`t${t.index}`, ref)} on=${on(`t${t.index}`)} answer=${answer(`t${t.index}`)}
            onEdit=${() => setEditing(t.index)}
            onCopy=${() => edit("add_term", { index: t.index, text: t.text })}
            onDelete=${() => edit("delete_term", { index: t.index, expect: t.text })} />`)}
        ${editing === "new" ? html`<${TermEditor} key="new" model=${model} start="" number=${model.terms.length + 1} edit=${edit}
            save=${(text) => edit("add_term", { text })} close=${() => setEditing(null)} />` :
          html`<div class="add-term"><button class="mini" onClick=${() => setEditing("new")}>Add a term</button></div>`}
      </div>
      <p class="muted help">Click a coefficient to see its rows and every term that uses it, or any other name to see
        what it is. Edit, Copy and Delete change lines of the spec; each change shows on the right as the lines it
        writes, and can be undone.</p>`}
    </section>
    <${Coefficients} model=${model} lit=${lit} pick=${pick} edit=${edit} />
  </div>`;
}

function Owner({ owned, overrides, what }) {
  if (owned && overrides) return html`<span class="badge own" title=${`Stands in for ${overrides}: the starter's later changes to it no longer reach this project`}>this project's own copy</span>`;
  if (owned) return html`<span class="badge own">this project's file</span>`;
  return html`<span class="badge" title=${`Read from a project this one extends, or from the extension. The first edit copies the ${what} into this project.`}>from the starter: an edit copies it here</span>`;
}

// ask(ref) opens the answer to "what is this name"; without it the names are plain text
function Tokens({ term, lit, pick, ask, on }) {
  return term.tokens.map((k) => k.ref && ask ?
    html`<button class=${`nm t-${k.kind}${k.ref === on ? " on" : ""}`} aria-expanded=${k.ref === on ? "true" : "false"}
      aria-label=${`${k.text}: show what it is`} onClick=${() => ask(k.ref)}>${k.text}</button>` :
    k.kind === "coefficient" && pick ?
    html`<button class=${`tk${k.name === lit ? " on" : ""}${term.missing.includes(k.name) ? " gone" : ""}`}
      aria-label=${`coefficient ${k.name}: show its rows and every term that uses it`} onClick=${() => pick(k.name)}>${k.text}</button>` :
    k.kind === "space" ? " " : html`<span class=${`t-${k.kind}`}>${k.text}</span>`);
}

// What a name is: its definition, value or place in the tables. A name in the definition opens in its place, and the
// trail at the top leads back.
function Answer({ model, trail, open, step, follow, back, close }) {
  const box = useRef(null);
  useEffect(() => { if (box.current) box.current.scrollIntoView({ block: "nearest", behavior: "smooth" }); }, [trail.length]);
  const m = model.names[trail[trail.length - 1]];
  if (!m) return null;
  const parts = m.parts.map((i) => model.parts[i]);
  const table = m.value !== null && typeof m.value === "object" ? Object.entries(m.value) : null;
  return html`<div class="answer" ref=${box} role="region" aria-label=${`What ${m.label} is`}>
    <div class="answer-head">
      ${trail.slice(0, -1).map((ref, i) => html`<button class="crumb mono" onClick=${() => back(i + 1)}>${(model.names[ref] || {}).label || ref}</button><span aria-hidden="true">/</span>`)}
      <strong class="mono">${m.label}</strong><span class="kind">${m.kind}</span>
      <button class="mini" aria-label="Close" onClick=${close}>Close</button></div>
    ${m.says ? html`<div class="says">${m.says}</div>` : null}
    ${m.value !== null && !table ? html`<div class="mono value">${String(m.value)}</div>` : null}
    ${table ? html`<div class="codes">${table.map(([k, v]) => html`<span><b class="mono">${k}</b> ${String(v)}</span>`)}</div>` : null}
    ${m.formula.length ? html`<div class="def"><span class="defs"><${Tokens} term=${{ tokens: m.formula }} /></span></div>` : null}
    ${parts.length ? html`<div class="def-list">${parts.map((p) => html`<${PartRow} key=${p.index} part=${p} name=${p.under || (p.section === "settings" ? p.name : "")} ask=${follow} />`)}</div>` : null}
    ${[["Written by", m.steps], ["Its rows are made by", m.rows]].map(([how, steps]) => steps.length ? html`<div class="says">${how} ${
      steps.map((s, i) => html`${i ? ", " : ""}<button class="go" onClick=${() => open(s)}>${s.split(":")[1]}</button>`)}.</div>` : null)}
    ${m.file ? html`<div class="says"><button class="go" onClick=${() => open(step, m.file)}>Open ${m.file}</button></div>` : null}
  </div>`;
}

// one entry of the spec as written: what it is for, its expression, its line in the file
function PartRow({ part, name, ask, on, children }) {
  return html`<div class="def" data-part=${part.index}>
    ${name ? html`<span class="def-name">${name}</span>` : null}
    <span class="defs">${part.tokens.length ? html`<${Tokens} term=${part} ask=${ask} on=${on} />` : part.text}${children}</span>
    <span class="def-line" title="Its line in the spec">line ${part.line}</span>
  </div>`;
}

const PART_HELP = {
  attributes: "Values the utilities and availability name. An entry under an alternative, or under a set of them, holds for those only; elsewhere it is 0.",
  alternatives: "What the chooser picks from, and when each one is on offer.",
  nests: "Alternatives in one nest are closer substitutes. A nest's scale is its mu row in the coefficients.",
  prepare: "Columns made for the choosers before this step runs. They are not kept in the tables.",
  settings: "Everything else the spec says.",
};

function Parts({ model, tab, ask, on, answer, filter, setFilter }) {
  const words = filter.trim().toLowerCase();
  const fits = (...text) => !words || text.join(" ").toLowerCase().includes(words);
  const row = (p, name) => html`<${PartRow} key=${p.index} part=${p} name=${name} ask=${(ref) => ask(`p${p.index}`, ref)} on=${on(`p${p.index}`)} />
    ${answer(`p${p.index}`)}`;
  let body;
  let none = false;
  if (tab === "nests") body = html`<div class="tree"><${Nest} node=${model.nests} model=${model} top /></div>`;
  else if (tab === "alternatives") {
    const when = model.parts.filter((p) => p.section === "availability");
    const held = new Set();
    const rows = model.alternatives.filter((a) => fits(a, ...when.filter((p) => p.alternatives.includes(a)).map((p) => p.text))).map((a) => {
      const mine = when.filter((p) => p.alternatives.includes(a));
      mine.forEach((p) => held.add(p.index));
      return html`<div class="alt"><div class="alt-name mono">${a}</div>
        ${mine.length ? mine.map((p) => html`<div data-alt=${a}><${PartRow} part=${p} name=${p.under === a ? "" : p.under}
            ask=${(ref) => ask(`p${p.index}:${a}`, ref)} on=${on(`p${p.index}:${a}`)} />${answer(`p${p.index}:${a}`)}</div>`) :
          html`<div class="always">Always on offer</div>`}</div>`;
    });
    none = !rows.length;
    body = html`${model.alternatives_from ? html`<div class="says pad">Each row of ${model.alternatives_from} is an alternative.</div>` : null}
      ${rows}${words ? null : when.filter((p) => !held.has(p.index)).map((p) => row(p, p.under))}`;
  } else {
    const mine = model.parts.filter((p) => p.section === tab && fits(p.under, p.name, p.text));
    let under = "";
    none = !mine.length;
    body = mine.map((p) => {
      const head = p.under && p.under !== under ? html`<div class="alt-name mono under">${p.under}</div>` : null;
      under = p.under;
      return html`${head}${row(p, p.name)}`;
    });
  }
  return html`<div class="code parts">
      ${tab !== "nests" ? html`<div class="filter"><input aria-label="Filter these entries" placeholder="Filter, for example a name or an alternative" spellcheck="false"
        value=${filter} onInput=${(e) => setFilter(e.target.value)} /></div>` : null}
      ${body}${words && none ? html`<div class="always">Nothing here has “${filter.trim()}”.</div>` : null}</div>
    <p class="muted help">${PART_HELP[tab]} ${tab === "nests" ? "" : "Click a name to see what it is."} To change this part, edit ${model.file}: the page follows.</p>`;
}

function nestsIn(node) {  // how many nests are below a node of the tree
  return node.children.reduce((n, c) => n + (c.children.length ? 1 + nestsIn(c) : 0), 0);
}

function Nest({ node, model, top }) {
  const mu = model.rows.filter((r) => r.name === "mu" && r.index === node.name).map((r) => r.values.value).join(", ");
  const at = node.children.length > 0;
  return html`<div class=${`nest${at ? "" : " leaf"}`}>
    <span class=${`nest-name mono${at ? " in" : ""}`}>${top ? "all alternatives" : node.name}${at && !top ? html`<span class="mu">${mu ? `scale ${mu}` : "no mu row"}</span>` : null}</span>
    ${at ? html`<div class="nest-in">${node.children.map((c) => html`<${Nest} node=${c} model=${model} />`)}</div>` : null}
  </div>`;
}

function TermRow({ term, lit, pick, addRow, onEdit, onCopy, onDelete, ask, on: open, answer }) {
  const on = lit && term.coefficients.includes(lit);
  return html`<div class=${`term${on ? " lit" : ""}`} data-term=${term.index}>
    <span class="n" aria-hidden="true">${term.index + 1}</span>
    <div class="body"><${Tokens} term=${term} lit=${lit} pick=${pick} ask=${ask} on=${open} />${answer}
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
  for (const p of model.parts) {
    if (p.section === "attributes") words.add(p.name);
    if (p.section === "prepare" && !p.name.endsWith(":")) words.add(`chooser.${p.name}`);
  }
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
  for (const ch of text.replace(/'[^']*'|"[^"]*"/g, "")) {  // a bracket inside quoted text is text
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
  useEffect(() => { draft.text = text.trim() && text !== start ? text : null; }, [text]);
  useEffect(() => () => { draft.text = null; }, []);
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
      <${Owner} owned=${model.coefficients_owned} overrides=${model.coefficients_overrides} what="coefficients file" />
      ${model.coefficients_changed ? html`<span class="muted small">with the rows that <span class="mono">coefficients:</span> in project.yaml changes; edit those rows in the CSV it names</span>` : null}</div>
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
        ${use ? html`<div class="use">${use}</div>` : html`<div class="use none">no term of this spec uses it</div>`}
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
  return html`<div class="card">
    <h2>${step.kind === "own code" ? "Your code" : step.kind === "code" ? "A step of the extension's code" : "Trip matrices"}</h2>
    <p class="muted">This step has no utilities. ${step.declared.file ? html`It is listed in <span class="mono">${step.declared.file}:${step.declared.line}</span>.` : null}</p>
    ${step.detail.length ? html`<ul class="links">${step.detail.map((d) => html`<li class="muted">${d}</li>`)}</ul>` : null}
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
    <h3>Where its settings are</h3>
    <p class="muted mono">${step.declared.file}${step.declared.line ? `:${step.declared.line}` : ""}</p>`;
  return html`<aside class="side" aria-label="About this step">
    ${about}
    <h3>What this writes to the files</h3>
    <${Writes} changes=${changes} undo=${undo} />
    <p class="muted">The files stay the truth. Edit them by hand and this page follows.</p>
  </aside>`;
}


// ---------------------------------------------------------------------- the Run screen
// It starts `choicegraph run` (the command is shown) and follows the run's progress.jsonl: one row per step.
function RunScreen({ project, order, open }) {
  const [data, setData] = useState(null);
  const [form, setForm] = useState({ name: null, flow: "", scenario: "", memory: "", workers: "" });  // name null: a free one
  const [asking, setAsking] = useState(null);  // the saved run that a second click replaces
  const [error, setError] = useState(null);
  const active = data && data.active;
  const going = active && active.running;
  const names = data ? data.runs.map((r) => r.name) : [];
  const free = !data ? "" : form.scenario && !names.includes(form.scenario) ? form.scenario : data.free_name;
  useEffect(() => {
    let stop = false;
    const tick = async () => {
      try { const d = await api("runs"); if (!stop) setData(d); } catch (e) { if (!stop) setError(String(e.message || e)); }
    };
    tick();
    const timer = setInterval(tick, going ? 1000 : 4000);
    return () => { stop = true; clearInterval(timer); };
  }, [going]);
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const start = async () => {
    if (replaces && asking !== name) { setAsking(name); return; }
    setAsking(null);
    try {
      setError(null);
      await api("run", { ...form, name, replace: replaces ? name : null });
      setData(await api("runs"));
    } catch (e) { setError(String(e.message || e)); }
  };
  const stopRun = async () => { try { await api("stop", {}); } catch (e) { setError(String(e.message || e)); } };
  const problems = project.problems || [];
  const name = (form.name || "").trim() || free;
  const replaces = names.includes(name);
  const cmd = ["choicegraph run .", `--name ${name}`, form.flow && `--flow ${form.flow}`, form.scenario && `--scenario ${form.scenario}`,
    form.memory.trim() && `--memory ${form.memory.trim()}`, form.workers.trim() && `--workers ${form.workers.trim()}`].filter(Boolean).join(" ");
  return html`<div class="cols run-cols">
    <aside class="order" aria-label="Run order">
      <h2>Run order</h2>
      <p class="hint">Where the run is. Click a step to open it.</p>
      <${RunSteps} order=${order} progress=${active && active.progress} open=${open} />
    </aside>
    <main class="main">
      <section class="card">
        <h2>Start a run</h2>
        <div class="run-form">
          <label>Name <input class="mono" value=${form.name === null ? free : form.name} placeholder=${free}
            onInput=${(e) => { setAsking(null); set("name")(e); }} /></label>
          ${data && data.flows.length > 1 ? html`<label>Flow <select value=${form.flow} onChange=${set("flow")}>
            <option value="">${data.flows[0]} (the first)</option>${data.flows.slice(1).map((f) => html`<option value=${f}>${f}</option>`)}</select></label>` : null}
          ${data && data.scenarios.length ? html`<label>Scenario <select value=${form.scenario} onChange=${set("scenario")}>
            <option value="">none: the project as it is</option>${data.scenarios.map((f) => html`<option value=${f}>${f}</option>`)}</select></label>` : null}
          <label>Memory <input class="mono" value=${form.memory} placeholder="default" onInput=${set("memory")} title="GB (16) or a percent of the machine's (80%)" /></label>
          <label>Workers <input class="mono" value=${form.workers} placeholder="default" onInput=${set("workers")} title="a number, or auto" /></label>
        </div>
        <p class="muted">Runs <span class="mono">${cmd}</span>, the same as from a shell. It saves to <span class="mono">runs/${name}</span>${replaces && !(going && active.name === name) ? html`, <strong>replacing the run saved there</strong>` : ""}.</p>
        ${asking && asking === name && replaces ? html`<div class="notice" role="alert"><span>This deletes the results saved in${" "}
          <span class="mono">runs/${name}</span>. To keep them, give the new run another name, such as <span class="mono">${data.free_name}</span>.</span>
          <button class="ghost" onClick=${() => setAsking(null)}>Keep them</button></div>` : null}
        ${problems.length ? html`<div class="fit bad">Lint found ${problems.length} problem${problems.length === 1 ? "" : "s"}, so a run would stop before it starts. Fix ${problems.length === 1 ? "it" : "them"} on the Models screen first.</div>` : null}
        ${error ? html`<div class="notice" role="alert"><span>${error}</span><button class="ghost" onClick=${() => setError(null)}>Close</button></div>` : null}
        <div class="run-tools">
          <button class="mini primary big" disabled=${going || problems.length > 0} onClick=${start}>${asking && asking === name && replaces ? `Replace runs/${name}` : "Start the run"}</button>
          ${going ? html`<button class="ghost" onClick=${stopRun}>Stop it</button>` : null}
        </div>
      </section>
      ${active && active.started ? html`<${RunNow} run=${active} />` : null}
    </main>
    <aside class="side" aria-label="Saved runs">
      <h3>Saved runs</h3>
      ${!data ? html`<p class="muted">Reading…</p>` : data.runs.length ? html`<ul class="saved">${data.runs.map((r) => html`<li>
        <div><span class="mono">${r.name}</span> <span class=${`chip small ${r.status === "finished" ? "good" : r.status === "running" ? "" : "bad"}`}>${r.status}</span></div>
        <div class="muted small">${[r.started && r.started.replace("T", " ").slice(0, 16), r.seconds != null && `${fmtSeconds(r.seconds)}`,
          r.peak_gb != null && `${r.peak_gb} GB peak`, r.mb != null && `${r.mb} MB`].filter(Boolean).join(" · ")}</div>
        ${r.message ? html`<div class="muted small">${r.message}</div>` : null}
      </li>`)}</ul>` : html`<p class="muted">No saved runs yet.</p>`}
      <p class="muted">These are the folders under <span class="mono">runs/</span>, as <span class="mono">choicegraph runs</span> lists them. Open one on the Results screen, or compare two.</p>
    </aside>
  </div>`;
}

function fmtSeconds(t) {
  if (t < 60) return `${t.toFixed(t < 10 ? 1 : 0)} s`;
  const m = Math.floor(t / 60);
  return m < 60 ? `${m} min ${Math.round(t % 60)} s` : `${Math.floor(m / 60)} h ${m % 60} min`;
}

function latest(progress) {
  // the newest row for each step (package, step number): a step in a loop runs once a pass
  const out = new Map();
  for (const s of (progress && progress.steps) || []) out.set(`${s.package}|${s.name}`, s);
  return out;
}

function RunSteps({ order, progress, open }) {
  const now = latest(progress);
  let head = null;
  const items = [];
  for (const s of order.steps) {
    const h = `${s.package} / ${s.stage || "steps"}`;
    if (h !== head) { items.push(html`<div class="stage-head">${h}</div>`); head = h; }
    const p = now.get(`${s.package}|${s.label}`);
    const mark = !p ? "waiting" : p.status;
    items.push(html`<button class=${`step-row run-${mark}`} onClick=${() => open(s.id)} title=${`${s.label}: ${mark}`}>
      <span class="num mono">${s.number}</span><span class="mark" aria-hidden="true">${mark === "done" ? "✓" : mark === "running" ? "●" : mark === "stopped" ? "✗" : "·"}</span>
      <span class="name mono">${s.label}</span>
      ${p && p.status === "done" ? html`<span class="secs mono">${fmtSeconds(p.seconds)}</span>` : null}
    </button>`);
  }
  return html`<div class="order-list">${items}</div>`;
}

function RunNow({ run }) {
  const box = useRef(null);
  useEffect(() => { if (box.current) box.current.scrollTop = box.current.scrollHeight; }, [run.console.length, run.console[run.console.length - 1]]);
  const steps = (run.progress && run.progress.steps) || [];
  const now = steps.filter((s) => s.status === "running");
  const state = run.running ? "running" : run.status || "stopped";
  return html`<section class="card">
    <div class="run-head"><h2>runs/${run.name}</h2>
      <span class=${`chip ${state === "finished" ? "good" : state === "running" ? "" : "bad"}`}>${state}</span>
      <span class="muted">${fmtSeconds(run.seconds)}${run.running && run.progress.memory_gb != null ? ` · ${run.progress.memory_gb} GB in use now` : ""}${run.running && run.progress.processes > 1 ? ` · ${run.progress.processes} processes` : ""}</span></div>
    ${run.followed ? html`<p class="muted">This page did not start this run: it was started from a shell, or before the app was last started.</p>` : null}
    ${now.length ? html`<p>Now: ${now.map((s) => html`<span class="chip">${s.name}${s.iteration ? `, pass ${s.iteration}` : ""}${s.where.filter(Boolean).length ? ` in ${s.where.filter(Boolean).join(", ")}` : ""}</span> `)}</p>` : null}
    ${steps.length ? html`<table class="run-table"><thead><tr><th>step</th><th>status</th><th class="r">seconds</th><th class="r">rows</th><th class="r">peak</th></tr></thead>
      <tbody>${steps.map((s) => html`<tr class=${`run-${s.status}`}><td class="mono">${s.name}${s.iteration ? html` <span class="muted">pass ${s.iteration}</span>` : null}</td>
        <td>${s.status}${s.ended > 1 ? html` <span class="muted">(${s.ended} parts)</span>` : null}</td><td class="r mono">${s.status === "running" ? "" : s.seconds.toFixed(1)}</td>
        <td class="r mono">${s.rows ? s.rows.toLocaleString() : ""}</td><td class="r mono">${s.peak_gb != null ? `${s.peak_gb} GB` : ""}</td></tr>`)}</tbody></table>` :
      html`<p class="muted">${run.running ? "Reading the project and the inputs…" : "No step ran."}</p>`}
    <h3>What the run prints</h3>
    <pre class="console" ref=${box}>${run.console.join("\n")}</pre>
  </section>`;
}

// ---------------------------------------------------------------------- the Results screen
// One saved run (its steps, its summaries, what an edit made stale), or two side by side as `choicegraph compare`.
function num(x) {
  if (x === null || x === undefined || x === "") return "";
  if (typeof x !== "number") return String(x);
  if (Number.isInteger(x)) return x.toLocaleString();
  const a = Math.abs(x);
  return a >= 100 ? x.toLocaleString(undefined, { maximumFractionDigits: 1 }) : a >= 1 ? x.toFixed(2) : x.toPrecision(3);
}

function signed(x) {
  if (typeof x !== "number" || x === 0) return num(x);
  return (x > 0 ? "+" : "") + num(x);
}

function Table({ t, changes }) {
  // changes: columns ending in _change are signed and coloured
  return html`<div class="table-wrap"><table class="data">
    <thead><tr>${t.columns.map((c) => html`<th class=${c.endsWith("_change") ? "r chg" : ""}>${c.replace(/_/g, " ")}</th>`)}</tr></thead>
    <tbody>${t.rows.map((r) => html`<tr>${r.map((v, i) => {
      const chg = changes && t.columns[i].endsWith("_change") || t.columns[i] === "change";
      const cls = typeof v === "number" ? `r mono${chg && v > 0 ? " up" : chg && v < 0 ? " down" : ""}` : "";
      return html`<td class=${cls}>${chg ? signed(v) : num(v)}</td>`;
    })}</tr>`)}</tbody></table>
    ${t.height > t.rows.length ? html`<p class="muted small">the first ${t.rows.length} of ${t.height.toLocaleString()} rows</p>` : null}</div>`;
}

function ResultsScreen({ open }) {
  const [list, setList] = useState(null);
  const [pick, setPick] = useState({ run: "", other: "" });
  const [view, setView] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api("runs").then((d) => {
      setList(d.runs);
      const done = d.runs.filter((r) => r.status === "finished");
      if (done.length) setPick((p) => p.run ? p : { run: (done.find((r) => r.name === "base") || done[0]).name, other: "" });
    }, (e) => setError(String(e.message || e)));
  }, []);
  useEffect(() => {
    if (!pick.run) return;
    setBusy(true);
    setError(null);
    const q = pick.other ? `compare?base=${encodeURIComponent(pick.run)}&scenario=${encodeURIComponent(pick.other)}${pick.anyway ? "&anyway=1" : ""}` : `run?name=${encodeURIComponent(pick.run)}`;
    api(q).then((v) => { setView({ kind: pick.other ? "compare" : "run", ...v }); setBusy(false); },
      (e) => { setError(String(e.message || e)); setView(null); setBusy(false); });
  }, [pick.run, pick.other, pick.anyway]);
  const save = async () => {
    try { const v = await api("compare", { base: pick.run, scenario: pick.other, anyway: !!pick.anyway }); setView({ kind: "compare", ...v }); } catch (e) { setError(String(e.message || e)); }
  };
  const done = (list || []).filter((r) => r.status === "finished");
  return html`<div class="cols results-cols">
    <aside class="order" aria-label="Saved runs">
      <h2>Saved runs</h2>
      <p class="hint">Open a run. Pick a second one to see the two side by side.</p>
      ${!list ? html`<p class="muted">Reading…</p>` : !done.length ? html`<p class="muted">No finished runs yet: start one on the Run screen.</p>` : html`
        <label class="pick">Run <select value=${pick.run} onChange=${(e) => setPick({ run: e.target.value, other: pick.other === e.target.value ? "" : pick.other })}>
          ${done.map((r) => html`<option value=${r.name}>${r.name}</option>`)}</select></label>
        <label class="pick">Beside <select value=${pick.other} onChange=${(e) => setPick({ run: pick.run, other: e.target.value })}>
          <option value="">nothing: this run alone</option>
          ${done.filter((r) => r.name !== pick.run).map((r) => html`<option value=${r.name}>${r.name}</option>`)}</select></label>
        <ul class="saved">${list.map((r) => html`<li class=${r.name === pick.run || r.name === pick.other ? "picked" : ""}>
          <span class="mono">${r.name}</span> <span class=${`chip small ${r.status === "finished" ? "good" : r.status === "running" ? "" : "bad"}`}>${r.status}</span>
          <div class="muted small">${[r.started && r.started.replace("T", " ").slice(0, 16), r.seconds != null && fmtSeconds(r.seconds)].filter(Boolean).join(" · ")}</div></li>`)}</ul>`}
    </aside>
    <main class="main results-main">
      ${error ? html`<div class="notice" role="alert"><span>${error}</span><button class="ghost" onClick=${() => setError(null)}>Close</button></div>` : null}
      ${busy ? html`<p class="loading">Reading the runs…</p>` : !view ? null : view.kind === "run" ? html`<${OneRun} v=${view} open=${open} />` : view.refused ? html`<div class="card" role="alert">
        <h2>These two runs are not like for like</h2>
        <p>${view.refused}.</p>
        <p class="muted">To see what a scenario does, run both on the same households and seed.</p>
        <button class="ghost" onClick=${() => setPick({ ...pick, anyway: true })}>Compare them anyway</button></div>` :
        html`<${TwoRuns} v=${view} save=${save} />`}
    </main>
  </div>`;
}

function OneRun({ v, open }) {
  const m = v.meta;
  return html`<div>
    <h1 class="step-name">runs/${v.name}</h1>
    <div class="facts">
      <span class=${`chip ${m.status === "finished" ? "good" : "bad"}`}>${m.status}</span>
      ${m.started ? html`<span class="chip">started ${m.started.replace("T", " ").slice(0, 16)}</span>` : null}
      ${m.seconds != null ? html`<span class="chip">${fmtSeconds(m.seconds)}</span>` : null}
      ${m.peak_gb != null ? html`<span class="chip">${m.peak_gb} GB peak</span>` : null}
      ${v.scenario ? html`<span class="chip">scenario ${v.scenario}</span>` : null}
      ${m.flow && m.flow !== "default" ? html`<span class="chip">flow ${m.flow}</span>` : null}
    </div>
    ${m.message ? html`<div class="fit bad">${m.message}</div>` : null}
    <section class="card">
      <h2>Since this run</h2>
      ${v.error ? html`<p class="error">${v.error}</p>` : v.stale.length || v.gone.length ? html`
        <p>Edits since this run make ${v.stale.length} step${v.stale.length === 1 ? "" : "s"} stale. A rerun recomputes ${v.stale.length === 1 ? "it" : "them"}.</p>
        <ul class="links">${v.stale.map((s) => html`<li><button onClick=${() => open(`${s.package}:${s.step}`)}>${s.step}</button>
          <span class=${s.own ? "" : "muted"}> ${s.reason}</span></li>`)}
          ${v.gone.map((g) => html`<li class="muted">${g}: no longer in the project</li>`)}</ul>` :
        html`<div class="fit good">Nothing changed since: the files and settings of every step are as they were.</div>`}
      <p class="muted small">From <span class="mono">choicegraph status</span>: the specs, coefficients, code, constants and settings each step ran with. The inputs and skims are not checked.</p>
    </section>
    <section class="card">
      <h2>Summaries</h2>
      ${v.summaries.length ? v.summaries.map((t) => html`<details class="summary" open=${v.summaries.length <= 4}>
        <summary><span class="mono">${t.name}</span> <span class="muted small">${t.package}, ${t.height} row${t.height === 1 ? "" : "s"}</span></summary>
        <${Table} t=${t} /></details>`) : html`<p class="muted">The run wrote no summaries. A package lists them in its summaries.yaml.</p>`}
    </section>
    <section class="card">
      <h2>Time per step</h2>
      ${v.steps.length ? html`<table class="run-table"><thead><tr><th>step</th><th class="r">seconds</th><th class="r">rows</th><th class="r">peak</th></tr></thead>
        <tbody>${v.steps.map((s) => html`<tr><td class="mono">${s.name}${s.iteration ? html` <span class="muted">pass ${s.iteration}</span>` : null}${s.parts > 1 ? html` <span class="muted">(${s.parts} parts)</span>` : null}</td>
          <td class="r mono">${s.seconds.toFixed(1)}</td><td class="r mono">${s.rows ? s.rows.toLocaleString() : ""}</td><td class="r mono">${s.peak_gb != null ? `${s.peak_gb} GB` : ""}</td></tr>`)}</tbody></table>` :
        html`<p class="muted">No steps.csv in this run.</p>`}
    </section>
  </div>`;
}

const TABLE_NAMES = { runs: "Time and memory", roads: "Roads", transit: "Transit", trips: "Trips in the matrices" };

function TwoRuns({ v, save }) {
  const moved = v.summaries.filter((s) => s.moved);
  const same = v.summaries.length - moved.length;
  return html`<div>
    <h1 class="step-name">${v.scenario} <span class="muted">beside</span> ${v.base}</h1>
    <p class="muted">What <span class="mono">choicegraph compare ${v.scenario} --base ${v.base}${v.anyway ? " --anyway" : ""}</span> works out: each summary side by side,
      the biggest moves first. ${v.saved ? html`Saved to <span class="mono">${v.saved}</span>.` :
      html`<button class="ghost" onClick=${save}>Save these tables to runs/${v.scenario}/compare</button>`}</p>
    ${v.told.length ? html`<div class="fit bad">The runs were also told different things, so not every change is the scenario's:
      <ul>${v.told.map((t) => html`<li>${t}</li>`)}</ul></div>` : null}
    ${Object.values(v.left_out || {}).some((n) => n) ? html`<div class="fit bad">Households a run skipped are left out of both: ${Object.entries(v.left_out).filter(([, n]) => n).map(([k, n]) => `${n} by ${k}`).join(", ")}.</div>` : null}
    <section class="card">
      <h2>What moved most</h2>
      ${moved.length ? html`<table class="run-table"><thead><tr><th>summary and row</th><th class="r">${v.base}</th><th class="r">${v.scenario}</th><th class="r">change</th></tr></thead>
        <tbody>${moved.slice(0, 12).map((s) => html`<tr><td class="mono">${s.moved.label}</td><td class="r mono">${num(s.moved.base)}</td><td class="r mono">${num(s.moved.scenario)}</td>
          <td class=${`r mono ${s.moved.change > 0 ? "up" : "down"}`}>${signed(s.moved.change)}${s.moved.base ? ` (${(100 * s.moved.change / s.moved.base).toFixed(1)}%)` : ""}</td></tr>`)}</tbody></table>` :
        html`<div class="fit good">Every summary is the same in both runs.</div>`}
      ${same && moved.length ? html`<p class="muted small">${same} of ${v.summaries.length} summaries are the same in both runs.</p>` : null}
      ${v.only_one.length ? html`<p class="muted small">Only one run wrote ${v.only_one.join(", ")}.</p>` : null}
    </section>
    ${Object.entries(v.tables).map(([k, t]) => html`<section class="card"><h2>${TABLE_NAMES[k] || k}</h2><${Table} t=${t} changes=${true} /></section>`)}
    <section class="card">
      <h2>Summaries side by side</h2>
      ${v.summaries.map((t) => html`<details class="summary" open=${!!t.moved && moved.indexOf(t) < 3}>
        <summary><span class="mono">${t.name}</span> <span class="muted small">${t.moved ? "changed" : "the same"}, ${t.height} row${t.height === 1 ? "" : "s"}</span></summary>
        <${Table} t=${t} changes=${true} /></details>`)}
    </section>
  </div>`;
}

render(html`<${App} />`, document.getElementById("app"));
