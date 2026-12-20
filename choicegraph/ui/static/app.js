// The choicegraph ui page. Everything it shows comes from the server's JSON; it keeps no model of the project.
// Left: every step in run order. Middle: the open step's utilities and coefficients, linked both ways.
// Right: whether the step fits, what it reads and writes, and (next) the lines an edit writes.
import { html, render, useEffect, useMemo, useState, useCallback } from "./vendor/preact-htm.js";

const TOKEN = new URLSearchParams(location.search).get("token") || "";
const LEGEND = [
  ["coefficient", "coefficient"],
  ["data", "data column"],
  ["constant", "constant"],
  ["function", "function"],
  ["number", "number"],
  ["text", "text"],
];

async function api(path) {
  const res = await fetch(`/api/${path}`, { headers: { "X-Token": TOKEN } });
  const body = await res.json();
  if (!res.ok) throw new Error(body.error || res.statusText);
  return body;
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
  const [error, setError] = useState(null);
  const [signature, setSignature] = useState(null);

  const loadAll = useCallback(async () => {
    try {
      const [p, o] = await Promise.all([api("project"), api("steps")]);
      setProject(p);
      setOrder(o);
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
  // pick the first step when none is open
  useEffect(() => {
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
  // the files are the truth: when one changes, read again
  useEffect(() => {
    const timer = setInterval(async () => {
      try {
        const { signature: now } = await api("signature");
        if (signature && now !== signature) loadAll();
      } catch (e) { /* the server stopped: keep what is shown */ }
    }, 2000);
    return () => clearInterval(timer);
  }, [signature]);

  if (error) return html`<div class="card" style="margin:24px"><h2>Could not read the project</h2><p class="error">${error}</p></div>`;
  if (!project || !order) return html`<p class="loading">Reading the project…</p>`;
  const open = (id, file) => { location.hash = encodeURIComponent(file ? `${id}|${file}` : id); };
  return html`<div class="app">
    <${Top} project=${project} />
    <div class="cols">
      <${RunOrder} order=${order} current=${where.id} open=${open} />
      <main class="main">
        ${project.error ? html`<div class="card"><h2>project.yaml could not be read</h2><p class="error">${project.error}</p></div>` :
          step ? html`<${StepView} step=${step} open=${open} />` : html`<p class="loading">Reading the step…</p>`}
      </main>
      <${Side} step=${step} project=${project} open=${open} />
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

function StepView({ step, open }) {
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
      <${Model} model=${step.model} lit=${lit} setLit=${setLit} filter=${filter} setFilter=${setFilter} />` :
      html`<${CodeStep} step=${step} />`}
  </div>`;
}

function scrollTo(selector) {
  requestAnimationFrame(() => {
    const el = document.querySelector(selector);
    if (el) el.scrollIntoView({ block: "nearest", behavior: "smooth" });
  });
}

function Model({ model, lit, setLit, filter, setFilter }) {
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
  return html`<div class="two">
    ${model.key ? html`<section class="pane" aria-label="Utilities">
      <div class="pane-head"><h2>Utilities</h2><span class="file">${model.file}</span>
        <span class="badge">${model.terms.length} term${model.terms.length === 1 ? "" : "s"}</span>
        <${Owner} owned=${model.owned} /></div>
      <div class="code">
        <div class="legend" aria-hidden="true">${LEGEND.map(([k, label]) => html`<span class=${`t-${k}`} style=${k === "coefficient" ? "color:var(--tok-coefficient)" : ""}>${label}</span>`)}</div>
        <div class="filter"><input aria-label="Filter the terms" placeholder="Filter the terms, for example income" spellcheck="false"
          value=${filter} onInput=${(e) => setFilter(e.target.value)} />
          <span>${words ? `${shown.length} of ${model.terms.length}` : ""}</span></div>
        ${shown.map((t) => html`<${TermRow} term=${t} lit=${lit} pick=${pick} />`)}
      </div>
    </section>` : html`<section class="pane"><div class="card"><h2>No utilities</h2>
      <p class="muted">${model.file} has no utilities: list. A probability table or an extension's own kind of model
      has its settings in the spec itself.</p></div></section>`}
    <${Coefficients} model=${model} lit=${lit} pick=${pick} />
  </div>`;
}

function Owner({ owned }) {
  return owned ? html`<span class="badge own">this project's file</span>` :
    html`<span class="badge" title="Read from a project this one extends, or from the extension">from the starter</span>`;
}

function TermRow({ term, lit, pick }) {
  const on = lit && term.coefficients.includes(lit);
  return html`<div class=${`term${on ? " lit" : ""}`} data-term=${term.index}>
    <span class="n" aria-hidden="true">${term.index + 1}</span>
    <div class="body">${term.tokens.map((k) => k.kind === "coefficient" ?
      html`<button class=${`tk${k.name === lit ? " on" : ""}${term.missing.includes(k.name) ? " gone" : ""}`}
        aria-label=${`coefficient ${k.name}: show its rows and every term that uses it`} onClick=${() => pick(k.name)}>${k.text}</button>` :
      k.kind === "space" ? " " : html`<span class=${`t-${k.kind}`}>${k.text}</span>`)}
      ${term.missing.map((m) => html`<span class="warn">p.${m} has no row in the coefficients file</span>`)}
    </div>
  </div>`;
}

function Coefficients({ model, lit, pick }) {
  if (!model.coefficients_file) return html`<section class="pane" aria-label="Coefficients"><div class="card"><h2>Coefficients</h2>
    <p class="muted">This spec names no coefficients file.</p></div></section>`;
  if (!model.coefficients_path) return html`<section class="pane" aria-label="Coefficients"><div class="card"><h2>Coefficients</h2>
    <p class="error">${model.coefficients_file} is not in any folder of the package.</p></div></section>`;
  return html`<section class="pane" aria-label="Coefficients">
    <div class="pane-head"><h2>Coefficients</h2><span class="file">${model.coefficients_shown}</span>
      <span class="badge">${model.rows.length} row${model.rows.length === 1 ? "" : "s"}</span>
      <${Owner} owned=${model.coefficients_owned} /></div>
    <div class="rows">${groups(model.rows).map(([name, rows]) => {
      const used = [...new Set(rows.flatMap((r) => r.used_by))].sort((a, b) => a - b);
      const use = name === "mu" ? "a nest's scale" : used.length ?
        `used by term${used.length === 1 ? "" : "s"} ${used.map((i) => i + 1).join(", ")}` : null;
      return html`<div class=${`row${lit === name ? " lit" : ""}`} data-coef=${name}>
        <div class="row-head"><button class="coef-name" aria-pressed=${lit === name ? "true" : "false"}
          onClick=${() => pick(name)}>${name}</button>${rows.length > 1 ? html`<span class="muted">${rows.length} rows</span>` : null}</div>
        ${rows.map((r) => {
          const cells = model.columns.filter((c) => r.values[c] !== "");
          return html`<div class="sub">${r.index ? html`<span class="index">${r.index}</span>` : null}
            ${cells.length ? cells.map((c) => html`<span class="cell"><span>${c}</span>${r.values[c]}</span>`) :
              html`<span class="muted">every cell blank: the term enters no alternative</span>`}
            ${r.note ? html`<span class="note">${r.note}</span>` : null}</div>`;
        })}
        ${use ? html`<div class="use">${use}</div>` : html`<div class="use none">no term uses this row</div>`}
      </div>`;
    })}</div>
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

function Side({ step, project, open }) {
  if (!step || step.error || project.error) return html`<aside class="side" aria-label="About this step">
    <p class="muted">Open a step in the list on the left to see whether it fits and what it reads.</p></aside>`;
  const fromList = (list) => list.length ? html`<ul class="links">${list.map((d) => html`<li>
    ${d.step ? html`<button onClick=${() => open(d.step)}>${d.step.split(":")[1]}</button>` : "the inputs"}
    ${d.next_pass ? html`<span class="muted"> (the pass before)</span>` : null}
    <div class="cols-read">${d.columns.join(", ")}</div></li>`)}</ul>` : null;
  return html`<aside class="side" aria-label="About this step">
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
    <p class="muted mono">${step.declared.file}${step.declared.line ? `:${step.declared.line}` : ""}</p>
    <h3>What this writes to the files</h3>
    <div class="writes-box">Nothing: this version only reads. Editing comes next, and each change will show here as the lines it writes.</div>
    <p class="muted">The files stay the truth. Edit them by hand and this page follows.</p>
  </aside>`;
}

render(html`<${App} />`, document.getElementById("app"));
