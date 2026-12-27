// The Run screen, which starts `choicegraph run` or `choicegraph calibrate` (calibrate.js) and follows it, and the Results screen, which opens a saved run.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, labelOf, plural, soft, stageName } from "./common.js";
import { beside, start, writeHash } from "./compare-state.js";
import { CalibrateForm, CarryOn, Going } from "./calibrate.js";
import { Calibration } from "./calibration.js";
import { Problems, ToGet } from "./problems.js";

// ---------------------------------------------------------------------- the Run screen
// It starts `choicegraph run` (the command is shown) and follows the run's progress.jsonl: one row per step.
const FORM = { name: null, flow: "", scenario: "", memory: "", workers: "", as: "", sample: "", passes: "" };  // name null: a free one; flow "": the one the app shows; as, sample, passes: a calibration's

// seeResults(name): open a saved run on the Results screen; form and setForm: what is typed, kept while other screens show;
// calibrates: the form is that of a calibration, the picked one or the first; calibrate(name): show it (null: the form of a run)
export function RunScreen({ project, order, open, seeResults, form: typed, setForm, calibrates, picked, calibrate }) {
  const [data, setData] = useState(null);
  const form = { ...FORM, ...typed };
  const [asking, setAsking] = useState(null);  // the saved run that a second click replaces
  const [stopping, setStopping] = useState(false);
  const [error, setError] = useState(null);
  const [other, setOther] = useState(null);  // the run order and problems of a flow that the app does not show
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
    setStopping(false);
    const timer = setInterval(tick, going ? 1000 : 4000);
    return () => { stop = true; clearInterval(timer); };
  }, [going]);
  const [list, setList] = useState(null);  // the project's calibrations
  const [what, setWhat] = useState(null);  // what the picked one will do
  const aim = calibrates && list ? picked || (list[0] || {}).name || "" : "";
  useEffect(() => {
    if (!calibrates) return;
    let stop = false;
    api("calibrations").then((d) => { if (!stop) setList(d.calibrations); }, (e) => { if (!stop) setError(String(e.message || e)); });
    return () => { stop = true; };
  }, [calibrates, project.signature, going]);
  const known = (list || []).find((c) => c.name === aim);
  useEffect(() => {
    if (!known || known.error || going) return;
    let stop = false;
    api(`calibration?name=${encodeURIComponent(aim)}`).then((d) => { if (!stop) setWhat(d); }, (e) => { if (!stop) setError(String(e.message || e)); });
    return () => { stop = true; };
  }, [aim, list, going]);
  const doing = !going && what && what.name === aim ? what : null;
  // the run order and the check are those of the flow that runs, else of the one chosen in the form
  const flows = project.flows || [];
  const chosen = doing ? doing.flow : flows.includes(form.flow) ? form.flow : project.flow;
  const shown = going ? active.flow || flows[0] : chosen;
  useEffect(() => {
    if (shown === project.flow) return;
    let stop = false;
    api(`flow?name=${encodeURIComponent(shown)}`).then((o) => { if (!stop) setOther(o); }, (e) => { if (!stop) setError(String(e.message || e)); });
    return () => { stop = true; };
  }, [shown, project.flow, project.signature]);
  const plan = shown === project.flow ? { order, problems: project.problems || [], to_get: project.to_get || [], error: project.error } : other && other.flow === shown ? other : null;
  const problems = plan ? plan.error ? [plan.error] : plan.problems : [];
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const send = async (body, next) => {
    try {
      setError(null);
      await api("run", body);
      if (next) setForm(next);
      setData(await api("runs"));
    } catch (e) { setError(String(e.message || e)); }
  };
  const start = async () => {
    if (replaces && asking !== name) { setAsking(name); return; }
    setAsking(null);
    const { scenario, memory, workers } = form;
    await send({ name, flow, scenario, memory, workers, replace: replaces ? name : null }, { ...form, name: null });  // the next run gets a free name again
  };
  const stopRun = async () => { setStopping(true); try { await api("stop", {}); } catch (e) { setStopping(false); setError(String(e.message || e)); } };
  const flow = chosen && chosen !== flows[0] ? chosen : "";  // the command needs no --flow for the first
  const name = (form.name || "").trim() || free;
  const replaces = names.includes(name);
  const cmd = ["choicegraph run .", `--name ${name}`, flow && `--flow ${flow}`, form.scenario && `--scenario ${form.scenario}`,
    form.memory.trim() && `--memory ${form.memory.trim()}`, form.workers.trim() && `--workers ${form.workers.trim()}`].filter(Boolean).join(" ");
  const here = new Set(order.steps.map((s) => s.id));  // the steps the Models screen can open
  const lint = problems.length ? html`<div class="fit bad">${plan.error ? `The project does not read, so a run would not start: ${plan.error}` :
    html`Lint found ${plural(problems.length, "problem")}${flows.length > 1 ? ` in flow ${shown}` : ""}, so a run would stop before it starts.
    <${Problems} problems=${problems} open=${open} here=${here} />`}</div>` : null;
  const lacks = plan && !plan.error ? plan.to_get : [];  // what a run needs and this machine does not have
  const blocked = !plan || problems.length > 0 || lacks.length > 0;
  const before = html`${lint}${lacks.length ? html`<${ToGet} items=${lacks} />` : null}`;
  const again = doing && doing.plan ? new Set(doing.plan.again) : null;
  const cut = calibrates && active && active.started && !going ? (list || []).find((c) => c.name === active.name && c.stopped) : null;  // the one that just stopped
  const now = active && active.started ? html`<${RunNow} carry=${cut ? html`<${CarryOn} key=${cut.name} c=${cut} send=${send} lint=${blocked} />` : null} run=${active} stop=${stopRun} stopping=${stopping} seeResults=${seeResults} open=${open} here=${here} />` : null;
  const shownFirst = calibrates && active && active.calibration;  // how it ended, over the long form of the next
  const kind = (on, to, name) => html`<button class="sht" aria-current=${on ? "true" : "false"} onClick=${() => { if (!on) calibrate(to); }}>${name}</button>`;
  return html`<div class="cols run-cols">
    <aside class="rail" aria-label="Run order">
      <h2>Run order</h2>
      <p class="hint">${flows.length > 1 ? html`Flow <b>${shown}</b>. ` : ""}${again ? html`A pass runs the <b>marked</b> steps again.` : "Where the run is. Click a step to open it."}</p>
      ${plan ? html`<${RunSteps} order=${plan.order} here=${here} again=${again} progress=${!again && active && active.started && (active.flow || flows[0]) === shown ? active.progress : null} open=${open} />` :
        html`<p class="mut">Reading flow ${shown}…</p>`}
    </aside>
    <main class="main">
      ${error ? html`<div class="notice" role="alert"><span>${error}</span><button class="btn" onClick=${() => setError(null)}>Close</button></div>` : null}
      ${shownFirst ? now : null}
      ${data && !going ? html`<section class="card">
        <nav class="vtabs" aria-label="What to start">${kind(!calibrates, null, "Run the model")}${kind(calibrates, "", "Calibrate it")}</nav>
        ${calibrates ? list ? html`${before}<${CalibrateForm} list=${list} name=${aim} pick=${calibrate} what=${doing} form=${form} setForm=${setForm} runs=${data.runs}
          send=${send} lint=${blocked} open=${open} here=${here} above=${cut && cut.name} />` : html`<p class="mut">Reading…</p>` : html`
        <div class="run-form">
          <label>Name <input class="mono" value=${form.name === null ? free : form.name} placeholder=${free}
            onInput=${(e) => { setAsking(null); set("name")(e); }} /></label>
          ${flows.length > 1 ? html`<label>Flow <select value=${chosen} onChange=${set("flow")}>
            ${flows.map((f, k) => html`<option value=${f}>${f}${k ? "" : " (the first)"}</option>`)}</select></label>` : null}
          ${data.scenarios.length ? html`<label>Scenario <select value=${form.scenario} onChange=${set("scenario")}>
            <option value="">none: the project as it is</option>${data.scenarios.map((f) => html`<option value=${f}>${f}</option>`)}</select></label>` : null}
          <label>Memory <input class="mono" value=${form.memory} placeholder="default" onInput=${set("memory")} title="GB (16) or a percent of the machine's (80%)" /></label>
          <label>Workers <input class="mono" value=${form.workers} placeholder="default" onInput=${set("workers")} title="a number, or auto" /></label>
        </div>
        <p class="mut">Runs <span class="mono">${cmd}</span>, the same as from a shell. It saves to <span class="mono">runs/${name}</span>${replaces ? html`, <strong>replacing the run saved there</strong>` : ""}.</p>
        ${asking && asking === name && replaces ? html`<div class="notice" role="alert"><span>The results saved in${" "}
          <span class="mono">runs/${name}</span> are deleted once the new run finishes. To keep them, give the new run another name, such as <span class="mono">${data.free_name}</span>.</span>
          <button class="btn" onClick=${() => setAsking(null)}>Keep them</button></div>` : null}
        ${before}
        <div class="run-tools">
          <button class="btn strong" disabled=${blocked} onClick=${start}>${asking && asking === name && replaces ? `Replace runs/${name}` : "Start the run"}</button>
        </div>
        `}
      </section>` : null}
      ${shownFirst ? null : now}
      ${going ? html`<p class="mut">One run at a time: the form for the next one is back when this one ends.</p>` : null}
    </main>
    <aside class="side" aria-label="Saved runs">
      <h3>Saved runs</h3>
      ${!data ? html`<p class="mut">Reading…</p>` : data.runs.length ? html`<${SavedRuns} runs=${data.runs} show=${seeResults} />` : html`<p class="mut">No saved runs yet.</p>`}
      <p class="mut">These are the folders under <span class="mono">runs/</span>, as <span class="mono">choicegraph list</span> lists them. Click one to see its results, or put several side by side on the Compare screen.</p>
    </aside>
  </div>`;
}

const chipOf = (outcome) => `chip ${outcome === "finished" ? "good" : outcome === "running" || outcome === "checkpoint" ? "" : "bad"}`;

// the saved runs, each a button that opens the run; a run that goes, and the row of several seeds or of a study, open nothing
function SavedRuns({ runs, show, picked }) {
  const row = (r) => html`<span class="mono">${r.name}</span> <span class=${chipOf(r.outcome)}>${r.status}</span>
    <span class="mut sm">${[r.started && r.started.replace("T", " ").slice(0, 16), r.seconds != null && fmtSeconds(r.seconds),
      r.peak_gb != null && `${r.peak_gb} GB peak`, r.mb != null && `${r.mb} MB`].filter(Boolean).join(" · ")}</span>
    ${r.calibration ? html`<span class="mut sm">${r.calibration.met} of ${r.calibration.rows} target rows met</span>` : null}
    ${r.message ? html`<span class="mut sm">${r.message}</span>` : null}`;
  return html`<ul class="saved">${runs.map((r) => html`<li class=${r.name === picked ? "picked" : ""}>
    ${r.opens ? html`<button title=${`Open runs/${r.name}`} onClick=${() => show(r.name)}>${row(r)}</button>` : html`<div>${row(r)}</div>`}</li>`)}</ul>`;
}

function fmtSeconds(t) {
  if (t < 9.95) return `${t.toFixed(1)} s`;
  const s = Math.round(t), m = Math.floor(s / 60);
  return s < 60 ? `${s} s` : m < 60 ? `${m} min ${s % 60} s` : `${Math.floor(m / 60)} h ${m % 60} min`;
}

function latest(progress) {
  // the newest row for each step (package, step number): a step in a loop runs once a pass
  const out = new Map();
  for (const s of (progress && progress.steps) || []) out.set(`${s.package}|${s.name}`, s);
  return out;
}

// again: the steps that each pass of the picked calibration runs again
function RunSteps({ order, here, progress, open, again }) {
  const now = latest(progress);
  let head = null;
  const items = [];
  for (const s of order.steps) {
    const h = `${s.package}|${s.stage}`;
    if (h !== head) { items.push(html`<div class="stage">${stageName(s.stage)}</div>`); head = h; }
    const p = now.get(`${s.package}|${s.label}`);
    const mark = !p ? "waiting" : p.status;
    items.push(html`<button class=${`step run-${mark}${again && again.has(s.id) ? " again" : ""}`} disabled=${!here.has(s.id)} onClick=${() => open(s.id)}
      title=${here.has(s.id) ? `${s.label}: ${mark}` : `${s.label}: ${mark}. It is not in the flow the Models screen shows.`}>
      <span class="sn">${s.number}</span><span class="mark" aria-hidden="true">${mark === "done" ? "✓" : mark === "running" ? "●" : mark === "stopped" || mark === "failed" ? "✗" : "·"}</span>
      <span class="sl">${soft(s.label)}</span>
      ${s.problems ? html`<span class="bang" title="It does not fit: open it to see why">!</span>` : null}
      ${p && p.status === "done" ? html`<span class="secs mono">${fmtSeconds(p.seconds)}</span>` : null}
    </button>`);
  }
  return html`<div class="list">${items}</div>`;
}

// which pass a step belongs to: of a calibration, and of a loop
const passOf = (s) => [s.part && (s.iteration ? `calibration ${s.part}` : s.part), s.iteration && `pass ${s.iteration}`].filter(Boolean).join(", ");

// where a step runs, in a run of several processes: "pass 2, block 1" is said as "block 1" beside the pass
const places = (s) => s.where.map((w) => w.replace(/^(calibration )?pass \d+( again)?(, |$)/, "")).filter(Boolean).join(", ");

const PEAK = html`<th class="r" title="The most memory of its own the step's process held; in a run in blocks, that of every process added up">peak</th>`;

// what the run prints wraps, but not the lines of its table of steps, whose columns stand under each other
function RunNow({ run, carry, stop, stopping, seeResults, open, here }) {
  const box = useRef(null);
  useEffect(() => { if (box.current) box.current.scrollTop = box.current.scrollHeight; }, [run.console.length, run.console[run.console.length - 1]]);
  const steps = (run.progress && run.progress.steps) || [];
  const now = steps.filter((s) => s.status === "running");
  const state = run.running ? "running" : run.status || "stopped";
  const part = steps.length ? steps[steps.length - 1].part : null;  // of a calibration: the pass it is in, whose steps are shown
  const of = run.calibration ? steps.filter((s) => s.part === part) : steps;
  const broke = steps.find((s) => s.status === "failed" && here.has(`${s.package}.${s.name}`));
  const table = html`<table class="run-table"><thead><tr><th>step</th><th>status</th><th class="r">seconds</th><th class="r">rows</th>${PEAK}</tr></thead>
    <tbody>${of.map((s) => { const pass = run.calibration ? s.iteration && `pass ${s.iteration}` : passOf(s); return html`<tr class=${`run-${s.status}`}><td class="mono">${s.name}${pass ? html` <span class="mut">${pass}</span>` : null}</td>
      <td>${s.status}${s.ended > 1 ? html` <span class="mut">(${s.ended} parts)</span>` : null}</td><td class="r mono">${s.status === "running" ? "" : s.seconds.toFixed(1)}</td>
      <td class="r mono">${s.rows ? s.rows.toLocaleString() : ""}</td><td class="r mono">${s.peak_gb != null ? `${s.peak_gb} GB` : ""}</td></tr>`; })}</tbody></table>`;
  return html`<section class="card">
    <div class="run-head"><h2>runs/${run.name}</h2>
      <span role="status" class=${chipOf(state)}>${state}</span>
      <span class="mut">${run.seconds != null ? fmtSeconds(run.seconds) : run.running ? "starting" : ""}${run.running && run.progress.memory_gb != null ? ` · ${run.progress.memory_gb} GB in use now` : ""}${run.running && run.progress.processes > 1 ? ` · ${run.progress.processes} processes` : ""}</span>
      ${run.running ? html`<button class="btn right" disabled=${stopping} onClick=${stop}>${stopping ? "Stopping…" : `Stop runs/${run.name}`}</button>` :
        state === "finished" && run.shown ? html`<button class="btn right" onClick=${() => seeResults(run.shown)}>See the ${run.calibration ? "report" : "results"}${run.shown === run.name ? "" : ` of ${run.shown}`}</button>` : null}</div>
    ${state === "failed" && run.message ? html`<div class="fit bad" role="alert"><span class="why">${run.message}</span>
      ${broke ? html` <button class="link" onClick=${() => open(`${broke.package}.${broke.name}`)}>Open ${broke.name}</button>` : null}</div>` : null}
    ${run.command ? html`<p class="mut mono sm why">${run.command}</p>` : null}
    ${run.shown && run.shown !== run.name ? html`<p class="mut">A run of several seeds. Below is <span class="mono">${run.shown}</span>, the one that started last.</p>` : null}
    ${run.followed ? html`<p class="mut">This page did not start this run: it was started from a shell, or before the app was last started.</p>` : null}
    ${run.calibration ? html`<${Going} c=${run.calibration} running=${run.running} part=${part} busy=${now.length > 0} putBack=${run.put_back} name=${run.name} />` : null}
    ${carry}
    ${now.length ? html`<p>Now: ${now.map((s) => html`<span class="chip">${s.name}${passOf(s) ? `, ${passOf(s)}` : ""}${places(s) ? ` (${places(s)})` : ""}</span> `)}</p>` : null}
    ${!steps.length && run.put_back && run.calibration ? null : !steps.length ? html`<p class="mut">${run.running ? "Reading the project and the inputs…" : "No step ran."}</p>` : run.calibration ?
      html`<details class="summary" open=${run.running}><summary>Steps of ${part.replace(" again", ", run again")}</summary>${table}</details>` : table}
    <h3>What the run prints</h3>
    <pre class="console" ref=${box}>${run.console.map((line) => html`<div class=${/\S {4}/.test(line) ? "" : "wrap"}>${line || " "}</div>`)}</pre>
  </section>`;
}

// ---------------------------------------------------------------------- the Results screen
// One saved run: its steps, its summaries, what an edit made stale. Its button Compare opens the Compare screen with it.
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

// changes: the columns change and ..._change are signed and coloured
export function Table({ t, changes }) {
  const cols = t.columns.map((c, i) => {
    const values = t.rows.map((r) => r[i]).filter((v) => v !== null && v !== "");
    return { number: values.length > 0 && typeof values[0] === "number", chg: changes && /(^|_)change$/.test(c), head: c.replace(/_/g, " ") };
  });
  return html`<div class="table-wrap"><table class="data">
    <thead><tr>${cols.map((c) => html`<th class=${c.number ? "r" : ""}>${c.head}</th>`)}</tr></thead>
    <tbody>${t.rows.map((r) => html`<tr>${r.map((v, i) => {
      const { number, chg } = cols[i];
      return html`<td class=${number ? `r mono${chg && v > 0 ? " up" : chg && v < 0 ? " down" : ""}` : ""}>${chg ? signed(v) : num(v)}</td>`;
    })}</tr>`)}</tbody></table>
    ${t.height > t.rows.length ? html`<p class="mut sm">the first ${t.rows.length} of ${t.height.toLocaleString()} rows</p>` : null}</div>`;
}

// signature: changes with the project's files, and with it what is stale of the open run; picked: the name of the open run (empty: none), which the app keeps; part: "steps" for a calibration's run itself; compare(address): opens the Compare screen; calibrate(name): the Run screen with that calibration
export function ResultsScreen({ signature, open, picked, part, setPicked, compare, calibrate }) {
  const [list, setList] = useState(null);
  const [whole, setWhole] = useState([]);  // the finished runs as the Compare screen has them
  const [view, setView] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let stop = false;
    const tick = () => api("runs").then((d) => { if (!stop) setList(d.runs); }, (e) => { if (!stop) setError(String(e.message || e)); });
    tick();
    const timer = setInterval(tick, 4000);
    return () => { stop = true; clearInterval(timer); };
  }, []);
  const stampOf = (r) => `${r.name} ${r.started} ${r.status}`;  // another run of the same name is read again
  const all = list && list.map(stampOf).join("|");
  useEffect(() => {
    if (!list) return;
    let stop = false;
    api("dashboard/runs").then((d) => { if (!stop) setWhole(d.runs); }, () => {});
    return () => { stop = true; };
  }, [all]);
  const done = (list || []).filter((r) => r.outcome === "finished" && r.opens);
  const run = picked || (done.length ? (done.find((r) => r.name === "base") || done[0]).name : "");
  const row = (list || []).find((r) => r.name === run);
  useEffect(() => {
    if (!list || !run) return;
    let stop = false;  // a slow answer about the run picked before must not replace this one
    setBusy(true);
    setError(null);
    api(`run?name=${encodeURIComponent(run)}`).then((v) => { if (!stop) { setView(v); setBusy(false); } },
      (e) => { if (!stop) { setError(String(e.message || e)); setView(null); setBusy(false); } });
    return () => { stop = true; };
  }, [run, row && stampOf(row), !list, signature]);
  const study = start(whole);  // where there is nothing to open: a study beside its own run
  return html`<div class="cols results-cols">
    <aside class="rail" aria-label="Saved runs">
      <h2>Saved runs</h2>
      <p class="hint">Click a run to open it.</p>
      ${!list ? html`<p class="mut">Reading…</p>` : html`<${SavedRuns} runs=${list} picked=${run} show=${(name) => setPicked(name)} />`}
    </aside>
    <main class="main">
      ${error ? html`<div class="notice" role="alert"><span>${error}</span><button class="btn" onClick=${() => setError(null)}>Close</button></div>` : null}
      ${list && !run ? html`<section class="card"><h2>${list.length ? "No finished runs yet" : "No runs yet"}</h2>
        <p class="mut">Once a run has finished, its summaries and its time per step are here.${list.some((r) => r.opens) ? " Click a run on the left to see how far it got." : ""}</p>
        <div class="run-tools"><button class="btn strong" onClick=${() => { location.hash = "run"; }}>Go to Run</button>
          ${study.places.length ? html`<button class="btn" onClick=${() => compare(writeHash(study))}>Compare ${study.places.join(", ")} with the project as it is</button>` : null}</div></section>` : null}
      ${busy && !(view && view.name === run) ? html`<p class="mut">Reading the run…</p>` : !view ? null : html`<${OneRun} v=${view} open=${open} pair=${beside(whole, run)} compare=${compare} calibrate=${calibrate} part=${part} show=${(p) => setPicked(run, p)} />`}
    </main>
  </div>`;
}

// pair: what the Compare screen opens with for this run, or null where nothing can stand beside it
function OneRun({ v, open, pair, compare, calibrate, part, show }) {
  const m = v.meta;
  const finished = m.status === "finished";
  const going = m.status === "running";
  const report = v.calibration && part !== "steps";
  const tab = (to, name) => html`<button class="sht" aria-current=${(part === "steps") === (to === "steps") ? "true" : "false"} onClick=${() => show(to)}>${name}</button>`;
  return html`<div>
    <h1 class="step-name">runs/${v.name}</h1>
    <div class="facts">
      <span class=${chipOf(m.status)}>${m.status}</span>
      ${m.started ? html`<span class="chip">started ${m.started.replace("T", " ").slice(0, 16)}</span>` : null}
      ${m.seconds != null ? html`<span class="chip">${fmtSeconds(m.seconds)}</span>` : null}
      ${m.peak_gb != null ? html`<span class="chip">${m.peak_gb} GB peak</span>` : null}
      ${v.scenario ? html`<span class="chip">scenario ${v.scenario}</span>` : null}
      ${m.flow && m.flow !== "default" ? html`<span class="chip">flow ${m.flow}</span>` : null}
      ${pair ? html`<button class="btn" onClick=${() => compare(writeHash(pair))}>Compare with ${pair.with}</button>` : null}
      ${v.calibration ? html`<button class="btn" onClick=${() => calibrate(v.calibration.name)}>Calibrate again</button>` : null}
    </div>
    ${m.message ? html`<div class="fit bad why">${m.message}</div>` : null}
    ${v.calibration ? html`<nav class="vtabs" aria-label="Parts of this run">${tab("", "Calibration")}${tab("steps", "Summaries and steps")}</nav>` : null}
    ${report ? html`<${Calibration} key=${v.name} c=${v.calibration} open=${open} compare=${pair ? () => compare(writeHash(pair)) : null} />` : html`
    ${finished ? html`<section class="card">
      <h2>Since this run</h2>
      ${v.error ? html`<p class="error">${v.error}</p>` : v.stale.length || v.gone.length ? html`
        <p>Edits since this run make ${v.stale.length} step${v.stale.length === 1 ? "" : "s"} stale. A rerun recomputes ${v.stale.length === 1 ? "it" : "them"}.</p>
        <ul class="links">${v.stale.map((s) => html`<li><button onClick=${() => open(s.step)}>${labelOf(s.step)}</button>
          <span class=${s.own ? "" : "mut"}> ${s.reason}</span></li>`)}
          ${v.gone.map((g) => html`<li class="mut">${g}: no longer in the project</li>`)}</ul>` :
        html`<div class="fit good">Nothing changed since: the files and settings of every step are as they were.</div>`}
      <p class="mut sm">From <span class="mono">choicegraph status</span>: the specs, coefficients, code, constants and settings each step ran with. The inputs and skims are not checked.</p>
    </section>` : null}
    <section class="card">
      <h2>Summaries</h2>
      ${going ? html`<p class="mut">This run is still going: its summaries are written last. <button class="link" onClick=${() => { location.hash = "run"; }}>Follow it on the Run screen</button></p>` :
        v.summaries.length ? v.summaries.map((t) => html`<details class="summary" open=${v.summaries.length <= 4}>
        <summary><span class="mono">${t.name}</span> <span class="mut sm">${t.package}, ${t.height} row${t.height === 1 ? "" : "s"}</span></summary>
        <${Table} t=${t} /></details>`) : html`<p class="mut">${finished ? "The run wrote no summaries. A package lists them in its summaries.yaml." : "The run ended before its summaries, which are written last."}</p>`}
    </section>
    <section class="card">
      <h2>Time per step</h2>
      ${going && v.steps.length ? html`<p class="mut">So far, when this page read the run.</p>` : null}
      ${v.steps.length ? html`<table class="run-table"><thead><tr><th>step</th><th class="r">seconds</th><th class="r">rows</th>${PEAK}</tr></thead>
        <tbody>${v.steps.map((s) => html`<tr><td class="mono">${s.name}${passOf(s) ? html` <span class="mut">${passOf(s)}</span>` : null}${s.parts > 1 ? html` <span class="mut">(${s.parts} parts)</span>` : null}${s.status !== "stopped" ? null : going ? html` <span class="mut">running now</span>` : html` <span class="error">${m.status} here</span>`}</td>
          <td class="r mono">${s.seconds.toFixed(1)}</td><td class="r mono">${s.rows ? s.rows.toLocaleString() : ""}</td><td class="r mono">${s.peak_gb != null ? `${s.peak_gb} GB` : ""}</td></tr>`)}</tbody></table>` :
        html`<p class="mut">${going ? "No step has begun yet." : "No step ran."}</p>`}
    </section>`}
  </div>`;
}
