// The Run screen, which starts `choicegraph run` and follows it, and the Results screen, which opens a saved run or puts
// two side by side.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, labelOf, stageName } from "./common.js";

// "finished" and "running"; of a study or several seeds "9 runs finished", "study running, 4 of 9 runs"
const chipOf = (status) => `chip ${/finished$/.test(status) ? "good" : /running/.test(status) ? "" : "bad"}`;

// ---------------------------------------------------------------------- the Run screen
// It starts `choicegraph run` (the command is shown) and follows the run's progress.jsonl: one row per step.
export function RunScreen({ project, order, open }) {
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
    <aside class="rail" aria-label="Run order">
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
        <p class="mut">Runs <span class="mono">${cmd}</span>, the same as from a shell. It saves to <span class="mono">runs/${name}</span>${replaces && !(going && active.name === name) ? html`, <strong>replacing the run saved there</strong>` : ""}.</p>
        ${asking && asking === name && replaces ? html`<div class="notice" role="alert"><span>The results saved in${" "}
          <span class="mono">runs/${name}</span> are deleted once the new run finishes. To keep them, give the new run another name, such as <span class="mono">${data.free_name}</span>.</span>
          <button class="btn" onClick=${() => setAsking(null)}>Keep them</button></div>` : null}
        ${problems.length ? html`<div class="fit bad">Lint found ${problems.length} problem${problems.length === 1 ? "" : "s"}, so a run would stop before it starts. Fix ${problems.length === 1 ? "it" : "them"} on the Models screen first.</div>` : null}
        ${error ? html`<div class="notice" role="alert"><span>${error}</span><button class="btn" onClick=${() => setError(null)}>Close</button></div>` : null}
        <div class="run-tools">
          <button class="btn strong" disabled=${going || problems.length > 0} onClick=${start}>${asking && asking === name && replaces ? `Replace runs/${name}` : "Start the run"}</button>
          ${going ? html`<button class="btn" onClick=${stopRun}>Stop it</button>` : null}
        </div>
      </section>
      ${active && active.started ? html`<${RunNow} run=${active} />` : null}
    </main>
    <aside class="side" aria-label="Saved runs">
      <h3>Saved runs</h3>
      ${!data ? html`<p class="mut">Reading…</p>` : data.runs.length ? html`<ul class="saved">${data.runs.map((r) => html`<li>
        <div><span class="mono">${r.name}</span> <span class=${chipOf(r.status)}>${r.status}</span></div>
        <div class="mut sm">${[r.started && r.started.replace("T", " ").slice(0, 16), r.seconds != null && `${fmtSeconds(r.seconds)}`,
          r.peak_gb != null && `${r.peak_gb} GB peak`, r.mb != null && `${r.mb} MB`].filter(Boolean).join(" · ")}</div>
        ${r.message ? html`<div class="mut sm">${r.message}</div>` : null}
      </li>`)}</ul>` : html`<p class="mut">No saved runs yet.</p>`}
      <p class="mut">These are the folders under <span class="mono">runs/</span>, as <span class="mono">choicegraph list</span> lists them. Open one on the Results screen, or compare two.</p>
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
    const h = `${s.package}|${s.stage}`;
    if (h !== head) { items.push(html`<div class="stage">${stageName(s.stage)}</div>`); head = h; }
    const p = now.get(`${s.package}|${s.label}`);
    const mark = !p ? "waiting" : p.status;
    items.push(html`<button class=${`step run-${mark}`} onClick=${() => open(s.id)} title=${`${s.label}: ${mark}`}>
      <span class="sn">${s.number}</span><span class="mark" aria-hidden="true">${mark === "done" ? "✓" : mark === "running" ? "●" : mark === "stopped" ? "✗" : "·"}</span>
      <span class="sl">${s.label}</span>
      ${p && p.status === "done" ? html`<span class="secs mono">${fmtSeconds(p.seconds)}</span>` : null}
    </button>`);
  }
  return html`<div class="list">${items}</div>`;
}

// which pass a step belongs to: of a calibration, and of a loop
const passOf = (s) => [s.part && (s.iteration ? `calibration ${s.part}` : s.part), s.iteration && `pass ${s.iteration}`].filter(Boolean).join(", ");

// where a step runs, in a run of several processes: "pass 2, block 1" is said as "block 1" beside the pass
const places = (s) => s.where.map((w) => w.replace(/^(calibration )?pass \d+( again)?(, |$)/, "")).filter(Boolean).join(", ");

function RunNow({ run }) {
  const box = useRef(null);
  useEffect(() => { if (box.current) box.current.scrollTop = box.current.scrollHeight; }, [run.console.length, run.console[run.console.length - 1]]);
  const steps = (run.progress && run.progress.steps) || [];
  const now = steps.filter((s) => s.status === "running");
  const state = run.running ? "running" : run.status || "stopped";
  return html`<section class="card">
    <div class="run-head"><h2>runs/${run.name}</h2>
      <span class=${chipOf(state)}>${state}</span>
      <span class="mut">${fmtSeconds(run.seconds)}${run.running && run.progress.memory_gb != null ? ` · ${run.progress.memory_gb} GB in use now` : ""}${run.running && run.progress.processes > 1 ? ` · ${run.progress.processes} processes` : ""}</span></div>
    ${run.followed ? html`<p class="mut">This page did not start this run: it was started from a shell, or before the app was last started.</p>` : null}
    ${now.length ? html`<p>Now: ${now.map((s) => html`<span class="chip">${s.name}${passOf(s) ? `, ${passOf(s)}` : ""}${places(s) ? ` (${places(s)})` : ""}</span> `)}</p>` : null}
    ${steps.length ? html`<table class="run-table"><thead><tr><th>step</th><th>status</th><th class="r">seconds</th><th class="r">rows</th><th class="r">peak</th></tr></thead>
      <tbody>${steps.map((s) => html`<tr class=${`run-${s.status}`}><td class="mono">${s.name}${passOf(s) ? html` <span class="mut">${passOf(s)}</span>` : null}</td>
        <td>${s.status}${s.ended > 1 ? html` <span class="mut">(${s.ended} parts)</span>` : null}</td><td class="r mono">${s.status === "running" ? "" : s.seconds.toFixed(1)}</td>
        <td class="r mono">${s.rows ? s.rows.toLocaleString() : ""}</td><td class="r mono">${s.peak_gb != null ? `${s.peak_gb} GB` : ""}</td></tr>`)}</tbody></table>` :
      html`<p class="mut">${run.running ? "Reading the project and the inputs…" : "No step ran."}</p>`}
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
    ${t.height > t.rows.length ? html`<p class="mut sm">the first ${t.rows.length} of ${t.height.toLocaleString()} rows</p>` : null}</div>`;
}

export function ResultsScreen({ open }) {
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
    let stop = false;  // a slow answer about the runs picked before must not replace this one
    setBusy(true);
    setError(null);
    const q = pick.other ? `compare?base=${encodeURIComponent(pick.run)}&scenario=${encodeURIComponent(pick.other)}${pick.anyway ? "&anyway=1" : ""}` : `run?name=${encodeURIComponent(pick.run)}`;
    api(q).then((v) => { if (!stop) { setView({ kind: pick.other ? "compare" : "run", ...v }); setBusy(false); } },
      (e) => { if (!stop) { setError(String(e.message || e)); setView(null); setBusy(false); } });
    return () => { stop = true; };
  }, [pick.run, pick.other, pick.anyway]);
  const save = async () => {
    try { const v = await api("compare", { base: pick.run, scenario: pick.other, anyway: !!pick.anyway }); setView({ kind: "compare", ...v }); } catch (e) { setError(String(e.message || e)); }
  };
  const done = (list || []).filter((r) => r.status === "finished");
  return html`<div class="cols results-cols">
    <aside class="rail" aria-label="Saved runs">
      <h2>Saved runs</h2>
      <p class="hint">Open a run. Pick a second one to see the two side by side.</p>
      ${!list ? html`<p class="mut">Reading…</p>` : !done.length ? html`<p class="mut">No finished runs yet: start one on the Run screen.</p>` : html`
        <label class="pick">Run <select value=${pick.run} onChange=${(e) => setPick({ run: e.target.value, other: pick.other === e.target.value ? "" : pick.other })}>
          ${done.map((r) => html`<option value=${r.name}>${r.name}</option>`)}</select></label>
        <label class="pick">Beside <select value=${pick.other} onChange=${(e) => setPick({ run: pick.run, other: e.target.value })}>
          <option value="">nothing: this run alone</option>
          ${done.filter((r) => r.name !== pick.run).map((r) => html`<option value=${r.name}>${r.name}</option>`)}</select></label>
        <ul class="saved">${list.map((r) => html`<li class=${r.name === pick.run || r.name === pick.other ? "picked" : ""}>
          <span class="mono">${r.name}</span> <span class=${chipOf(r.status)}>${r.status}</span>
          <div class="mut sm">${[r.started && r.started.replace("T", " ").slice(0, 16), r.seconds != null && fmtSeconds(r.seconds)].filter(Boolean).join(" · ")}</div></li>`)}</ul>`}
    </aside>
    <main class="main">
      ${error ? html`<div class="notice" role="alert"><span>${error}</span><button class="btn" onClick=${() => setError(null)}>Close</button></div>` : null}
      ${busy ? html`<p class="mut">Reading the runs…</p>` : !view ? null : view.kind === "run" ? html`<${OneRun} v=${view} open=${open} />` : view.refused ? html`<div class="card" role="alert">
        <h2>These two runs are not like for like</h2>
        <p>${view.refused}.</p>
        <p class="mut">To see what a scenario does, run both on the same households and seed.</p>
        <button class="btn" onClick=${() => setPick({ ...pick, anyway: true })}>Compare them anyway</button></div>` :
        html`<${TwoRuns} v=${view} save=${save} />`}
    </main>
  </div>`;
}

function OneRun({ v, open }) {
  const m = v.meta;
  return html`<div>
    <h1 class="step-name">runs/${v.name}</h1>
    <div class="facts">
      <span class=${chipOf(m.status)}>${m.status}</span>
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
        <ul class="links">${v.stale.map((s) => html`<li><button onClick=${() => open(s.step)}>${labelOf(s.step)}</button>
          <span class=${s.own ? "" : "mut"}> ${s.reason}</span></li>`)}
          ${v.gone.map((g) => html`<li class="mut">${g}: no longer in the project</li>`)}</ul>` :
        html`<div class="fit good">Nothing changed since: the files and settings of every step are as they were.</div>`}
      <p class="mut sm">From <span class="mono">choicegraph status</span>: the specs, coefficients, code, constants and settings each step ran with. The inputs and skims are not checked.</p>
    </section>
    <section class="card">
      <h2>Summaries</h2>
      ${v.summaries.length ? v.summaries.map((t) => html`<details class="summary" open=${v.summaries.length <= 4}>
        <summary><span class="mono">${t.name}</span> <span class="mut sm">${t.package}, ${t.height} row${t.height === 1 ? "" : "s"}</span></summary>
        <${Table} t=${t} /></details>`) : html`<p class="mut">The run wrote no summaries. A package lists them in its summaries.yaml.</p>`}
    </section>
    <section class="card">
      <h2>Time per step</h2>
      ${v.steps.length ? html`<table class="run-table"><thead><tr><th>step</th><th class="r">seconds</th><th class="r">rows</th><th class="r">peak</th></tr></thead>
        <tbody>${v.steps.map((s) => html`<tr><td class="mono">${s.name}${s.iteration ? html` <span class="mut">pass ${s.iteration}</span>` : null}${s.parts > 1 ? html` <span class="mut">(${s.parts} parts)</span>` : null}</td>
          <td class="r mono">${s.seconds.toFixed(1)}</td><td class="r mono">${s.rows ? s.rows.toLocaleString() : ""}</td><td class="r mono">${s.peak_gb != null ? `${s.peak_gb} GB` : ""}</td></tr>`)}</tbody></table>` :
        html`<p class="mut">No steps.csv in this run.</p>`}
    </section>
  </div>`;
}

const TABLE_NAMES = { runs: "Time and memory", roads: "Roads", transit: "Transit", trips: "Trips in the matrices" };

function TwoRuns({ v, save }) {
  const moved = v.summaries.filter((s) => s.moved);
  const same = v.summaries.length - moved.length;
  return html`<div>
    <h1 class="step-name">${v.scenario} <span class="mut">beside</span> ${v.base}</h1>
    <p class="mut">What <span class="mono">choicegraph compare ${v.scenario} --base ${v.base}${v.anyway ? " --anyway" : ""}</span> works out: each summary side by side,
      the biggest moves first. ${v.saved ? html`Saved to <span class="mono">${v.saved}</span>.` :
      html`<button class="btn" onClick=${save}>Save these tables to runs/${v.scenario}/compare</button>`}</p>
    ${v.told.length ? html`<div class="fit bad">The runs were also told different things, so not every change is the scenario's:
      <ul>${v.told.map((t) => html`<li>${t}</li>`)}</ul></div>` : null}
    ${Object.values(v.left_out || {}).some((n) => n) ? html`<div class="fit bad">Households a run skipped are left out of both: ${Object.entries(v.left_out).filter(([, n]) => n).map(([k, n]) => `${n} by ${k}`).join(", ")}.</div>` : null}
    <section class="card">
      <h2>What moved most</h2>
      ${moved.length ? html`<table class="run-table"><thead><tr><th>summary and row</th><th class="r">${v.base}</th><th class="r">${v.scenario}</th><th class="r">change</th></tr></thead>
        <tbody>${moved.slice(0, 12).map((s) => html`<tr><td class="mono">${s.moved.label}</td><td class="r mono">${num(s.moved.base)}</td><td class="r mono">${num(s.moved.scenario)}</td>
          <td class=${`r mono ${s.moved.change > 0 ? "up" : "down"}`}>${signed(s.moved.change)}${s.moved.base ? ` (${(100 * s.moved.change / s.moved.base).toFixed(1)}%)` : ""}</td></tr>`)}</tbody></table>` :
        html`<div class="fit good">Every summary is the same in both runs.</div>`}
      ${same && moved.length ? html`<p class="mut sm">${same} of ${v.summaries.length} summaries are the same in both runs.</p>` : null}
      ${v.only_one.length ? html`<p class="mut sm">Only one run wrote ${v.only_one.join(", ")}.</p>` : null}
    </section>
    ${Object.entries(v.tables).map(([k, t]) => html`<section class="card"><h2>${TABLE_NAMES[k] || k}</h2><${Table} t=${t} changes=${true} /></section>`)}
    <section class="card">
      <h2>Summaries side by side</h2>
      ${v.summaries.map((t) => html`<details class="summary" open=${!!t.moved && moved.indexOf(t) < 3}>
        <summary><span class="mono">${t.name}</span> <span class="mut sm">${t.moved ? "changed" : "the same"}, ${t.height} row${t.height === 1 ? "" : "s"}</span></summary>
        <${Table} t=${t} changes=${true} /></details>`)}
    </section>
  </div>`;
}
