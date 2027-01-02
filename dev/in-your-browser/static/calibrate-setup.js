// The page that sets a calibration up: what it should meet, beside what the model gives now; what may move; and how it
// searches. A new one stays on the page until it is made. One of the project is written with each edit (ui/calibration_edit.py).
// The model's own values, and what an entry picks, come from ui/calibration_setup.py.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { MovesEntry } from "./calibrate-moves.js";
import { PickTarget, TargetCard } from "./calibrate-targets.js";
import { api, Box, first, kept, Pick, plural, useKept } from "./common.js";
import { CALIBRATE, Next, Where } from "./next-steps.js";

const EMPTY = { name: "", description: "", targets: [], parameters: [], method: "newton", passes: "", through: "", flow: "", watch: [], survey: null };
const METHODS = [
  ["newton", "All at once", "Works out from the model's own probabilities how each coefficient moves every target, and moves them all together. The usual choice."],
  ["log_ratio", "By ln(target / model)", "Moves each coefficient by the log of its own target over the model's share. For one constant to one share, as many projects do by hand."],
  ["spsa", "By trial", "Nudges every coefficient a little, looks at what that does, and steps. Slower; for targets that the other two do not settle."],
];
// each option: its name in the file, what it is, and what it is when left out
const OPTIONS = {
  newton: [["max_calls", "Model calls in a pass, at most", 60]],
  log_ratio: [["damping", "The share of the log that a coefficient moves by, at most 1", 1], ["iterations", "Steps in a pass, at most", 20]],
  spsa: [["iterations", "Steps in a pass", 100], ["warm_up", "Tries that set the first step", 5], ["first_step", "How far the first steps move a coefficient", 0.1], ["per_parameter", "Move a coefficient that does little further (true)", "false"],
    ["c", "Size of the nudge", 0.1], ["a", "Step gain", "worked out"], ["A", "Stability", "a tenth of the steps"], ["alpha", "How fast the steps shrink", 0.602], ["gamma", "How fast the nudge shrinks", 0.101], ["seed", "Random seed", 0]],
};
export const numeric = (text) => text.trim() === "" ? null : text.trim() === "true" ? true : text.trim() === "false" ? false : Number.isNaN(Number(text)) ? text.trim() : Number(text);
const ask = (route, query) => api(`calibration/${route}?${new URLSearchParams(Object.entries(query).map(([k, v]) => [k, typeof v === "string" ? v : JSON.stringify(v)]))}`);

// The last answer to a question, and why it was refused. It is asked again when `key` changes; null: not asked.
// next(): resolves with the answer to the next key, or to one after it that took its place
export function useAsked(key, question) {
  const [got, setGot] = useState({ said: null, error: null, key: null });
  const waits = useRef([]);
  useEffect(() => {
    if (key === null) return;
    let stop = false;
    const mine = waits.current;  // they asked before this question was put
    waits.current = [];
    const answer = (it) => { if (stop) return; setGot(it); mine.splice(0).forEach((told) => told()); };
    const timer = setTimeout(() => question().then((said) => answer({ said, error: null, key }),
      (e) => answer((old) => e.stopped ? old : { ...old, error: String(e.message || e), key })), got.key === null ? 0 : 150);
    return () => { stop = true; clearTimeout(timer); waits.current.push(...mine); };
  }, [key]);
  return { ...got, late: got.key !== key, next: () => new Promise((told) => { waits.current.push(told); }) };
}

// [the key of what a page shows, again(made)]: the key changes when the project's files do, and with each edit made here, whose answer
// says the signature of the files it left (made): when the project comes back with that one there is nothing more to read
export function useReadOnce(signature) {
  const of = useRef(signature), made = useRef(new Set()), [times, setTimes] = useState(0);
  if (!made.current.has(signature)) of.current = signature;
  return [`${of.current} ${times}`, (its) => { if (its) made.current.add(its); setTimes((n) => n + 1); }];
}

// name: the calibration of the address, "" for a new one; signature: changes with the project's files; go(name): to another's page,
// run(name): to where it is started; toRuns: to the Run screen; saved(changes): an edit was written
export function CalibrationPage({ name, signature, go, run, toRuns, saved }) {
  return name ? html`<${Made} key=${name} name=${name} signature=${signature} go=${go} run=${run} toRuns=${toRuns} saved=${saved} />` :
    html`<${New} signature=${signature} go=${go} toRuns=${toRuns} saved=${saved} />`;
}

// ---------------------------------------------------------------------- a new one, on the page only
function New({ signature, go, toRuns, saved }) {
  const [it, keep] = useKept("calibration|new", EMPTY);
  const now = useRef(it);  // two edits may come before the page is drawn again
  const set = (change) => { now.current = { ...now.current, ...change(now.current) }; keep(now.current); };
  const [from, setFrom] = useKept("calibration|run", "");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const start = useAsked(`${signature} ${from}`, () => ask("start", { run: from }));
  if (!start.said) return html`<main class="page csetup"><p class="loading">${start.error || "Reading the project…"}</p></main>`;
  if (!start.said.runs.length) return html`<main class="page csetup"><div class="cs-in"><h1>New calibration</h1>
    <${Next} way=${CALIBRATE} at=${0} says="run the model once" more="A calibration starts from what the model gives now, so each target can stand beside the model's own share."><button class="btn strong" onClick=${toRuns}>Go to Run</button></${Next}></div></main>`;
  const each = (name, change) => ({ targets }) => ({ targets: targets.map((t) => t.name === name ? { ...t, ...change(t) } : t) });
  const ops = {
    rows: (t, cells) => set(each(t.name, ({ rows }) => ({ rows: rows.map((r) => cells.has(r) ? { ...r, ...cells.get(r) } : r) }))) || true,
    key: (t, key, value) => set(each(t.name, ({ written }) => ({ written: { ...written, [key]: value } }))),
    drop: (t) => set(({ targets }) => ({ targets: targets.filter((x) => x !== t && x.name !== t.name) })),
    add: (t) => set((s) => ({ targets: [...s.targets, t], parameters: [...s.parameters, ...missing(s.parameters, t)], name: s.name || (s.targets.length ? "" : unused(t.name, start.said.taken)) })),
    entry: (i, entry) => set(({ parameters }) => ({ parameters: parameters.map((e, k) => k === i ? entry : e) })),
    addEntry: (entry) => set(({ parameters }) => ({ parameters: [...parameters, entry] })),
    dropEntry: (i) => set(({ parameters }) => ({ parameters: parameters.filter((_, k) => k !== i) })),
    how: (key, value) => set(() => ({ [key]: value })),
    survey: (survey, names) => set(({ targets }) => ({ survey, targets: targets.map((t) => ({ ...t, surveyed: names.includes(t.name) })) })),
  };
  const make = async () => {
    setBusy(true);
    try {
      const { targets, through, flow, passes, survey, ...rest } = now.current;
      const linked = nameOf(rest.method) === "log_ratio" ? rest.parameters.map((e) => e.link || !targets.length ? e : { ...e, link: targets[0].name }) : rest.parameters;
      const out = await api("calibration", { op: "new", ...rest, parameters: linked, passes: numeric(String(passes)), method: rest.method === "newton" ? null : rest.method, survey,
        run: through || flow ? { ...(flow ? { flow } : {}), ...(through ? { through } : {}) } : null, targets: targets.map(sent) });
      now.current = EMPTY;
      kept.delete("calibration|new");
      saved(out.changes);
      go(out.name);
    } catch (e) { setError(String(e.message || e)); setBusy(false); }
  };
  const typed = it.targets.some((t) => t.given || t.surveyed || t.rows.some((r) => r.target));
  // what it still needs, why, and where that is
  const lacks = !it.targets.length ? ["pick the targets", "Such as how many go by each mode.", ".cs-pick button, .cs-part .btn"] : !typed ? ["type a target", "Beside what the model gives now, type what it should give. Rows left empty have no target.", ".cs-table input"] :
    !it.parameters.length ? ["pick the coefficients to adjust", "The calibration changes only these.", '[aria-label="Coefficients to adjust"] .btn'] : !it.name.trim() ? ["give it a name", "It is saved under that name.", ".cs-foot input"] : null;
  return html`<main class="page csetup"><div class="cs-in">
    <div class="cs-head"><h1>New calibration</h1><${WhichRun} runs=${start.said.runs} run=${start.said.run} pick=${setFrom} /></div>
    <${Next} way=${CALIBRATE} at=${1} says=${lacks ? lacks[0] : "make the calibration"} more=${lacks ? lacks[1] : "It is written to your project then. Nothing runs yet."}>
      ${lacks ? html`<${Where} at=${lacks[2]} />` : html`<button class="btn strong" disabled=${busy} onClick=${make}>Make the calibration</button>`}</${Next}>
    ${error ? html`<div class="fit bad" role="alert"><b>Not made.</b> ${error}</div>` : null}
    <${Parts} it=${it} ops=${ops} start=${start.said} signature=${signature} draft=${true} models=${null} />
    <div class="cs-foot"><label>Name <input class="mono" value=${it.name} placeholder="work_modes" onInput=${(e) => { setError(null); set(() => ({ name: e.target.value })); }} /></label>
      ${it.targets.length || it.parameters.length ? html`<button class="link" onClick=${() => { now.current = EMPTY; keep(EMPTY); setError(null); }}>Start over</button>` : null}
      <span class="mut sm">${it.name.trim() ? html`Writes <span class="mono">calibrations/${it.name.trim()}/</span>. ` : ""}Nothing is written until you make it.</span></div>
  </div></main>`;
}

const unused = (name, taken) => { let out = name, k = 2; while (taken.includes(out)) out = `${name}_${k++}`; return out; };
// a target as the server makes one
const sent = (t) => t.given ? { name: t.name } : { ...t.written, name: t.name, ...(t.own ? {} : { summary: t.summary }), columns: t.columns,
  rows: t.surveyed ? null : t.rows.map((r) => ({ key: r.key, cells: { target: r.target || "", tolerance: r.tolerance || "", n: r.n || "", count: r.count || "", use: r.use || "", note: r.note || "" } })) };
// the entries suggested for a target, of models that no entry moves yet
const missing = (entries, t) => (t.suggest || []).filter((e) => !entries.some((x) => Object.keys(e.rows).some((m) => x && x.rows && m in x.rows)));
const nameOf = (method) => (method && method.use) || method || "newton";

// ---------------------------------------------------------------------- one of the project's
function Made({ name, signature, go, run, toRuns, saved }) {
  const [from, setFrom] = useKept("calibration|run", "");
  const [error, setError] = useState(null);
  const [read, again] = useReadOnce(signature), left = useRef(null);  // left: the files as the last edit here left them
  const [going, setGoing] = useState(false);  // whether it is asked to be taken away
  const key = `${read} ${from}`;
  const got = useAsked(key, () => ask("setup", { name, run: from }));
  const start = useAsked(key, () => ask("start", { run: from }));
  const plan = useAsked(key, () => api(`calibration?name=${encodeURIComponent(name)}`));
  const it = got.said;
  const write = async (op, more) => {
    setError(null);  // as it is sent: the answer to an edit before this one must not take away why this one was refused
    try {
      const out = await api("calibration", { op, name, ...more });
      left.current = out.signature;
      saved(out.changes);
      return true;
    } catch (e) { setError(String(e.message || e)); return false; }
  };
  const next = () => { again(left.current); return got.next(); };
  const send = async (op, more) => { const done = await write(op, more); if (done) await next(); return done; };  // what was typed shows until the page has read it
  if (!it) return html`<main class="page csetup"><p class="loading">${got.error || "Reading the calibration…"}</p></main>`;
  const goals = (it.raw && it.raw.targets) || {}, method = (it.raw && it.raw.method) || "newton", ran = (it.raw && it.raw.run) || {};
  const how = (key, value) => key === "through" || key === "flow" ? send("key", { path: ["run", key], value }) :
    key === "passes" ? send("key", { path: ["passes"], value: numeric(String(value)) }) :
    key === "method" && nameOf(value) === "log_ratio" ? link(value) : send("key", { path: [key], value: key === "method" && value === "newton" ? null : value });
  const link = async (value) => {  // this method needs to know the target that each entry follows
    for (const [i, { entry }] of it.parameters.entries()) if (!entry.link && !await write("parameter", { index: i, entry: { ...entry, link: it.targets[0].name } })) { await next(); return false; }
    return send("key", { path: ["method"], value });
  };
  const ops = {
    rows: (t, cells) => send("rows", { target: t.name, columns: t.columns, rows: [...cells].map(([r, c]) => ({ key: r.key, cells: c })) }),
    key: (t, key, value) => send("key", { path: ["targets", t.name, key], value }),
    drop: (t) => send("no_target", { target: t.name }),
    add: async (t) => {
      const { name: target, ...more } = sent(t);
      const ok = await write("target", { target, ...more });
      for (const entry of ok ? missing(it.parameters.map((p) => p.entry), t) : []) await write("parameter", { entry: nameOf(method) === "log_ratio" ? { ...entry, link: target } : entry });
      if (ok) await next();
      return ok;
    },
    entry: (index, entry) => send("parameter", { index, entry }),
    addEntry: (entry) => send("parameter", { entry: nameOf(method) === "log_ratio" ? { ...entry, link: it.targets[0].name } : entry }),
    dropEntry: (index) => send("no_parameter", { index }),
    survey: (survey, targets) => send("survey", { survey, targets }),
    how,
  };
  const what = plan.said, shown = { ...it, parameters: (it.parameters || []).map((p) => p.entry), method, through: ran.through || "", flow: ran.flow || "", passes: it.raw && it.raw.passes || "", watch: it.watch || [], survey: it.raw && it.raw.survey || null };
  return html`<main class="page csetup"><div class="cs-in">
    <div class="cs-head"><h1 class="mono">${name}</h1><${WhichRun} runs=${it.runs} run=${it.run} pick=${setFrom} />
      <span class="right row-gap"><button class="btn" onClick=${() => setGoing(!going)}>Delete</button></span></div>
    ${it.error ? null : what && (what.problems.length || !what.plan) || plan.error ? html`<${Next} way=${CALIBRATE} at=${1} says="fill in what is missing" more="The yellow box says what."><${Where} at=".csetup .fit.care, .csetup .fit.bad" /></${Next}>` :
      html`<${Next} way=${CALIBRATE} at=${2} says="run the calibration" more="Everything below is filled in, and can stay as it is. Your project changes only when you accept the result."><button class="btn strong" disabled=${!what} onClick=${() => run(name)}>Start it</button></${Next}>`}
    ${going ? html`<div class="notice" role="alert"><span>The files of <span class="mono">calibrations/${name}</span> are deleted. Its saved runs stay, and so do coefficients that were accepted.</span>
      <button class="btn" onClick=${async () => { if (await write("delete")) go(null); }}>Delete it</button><button class="btn" onClick=${() => setGoing(false)}>Keep it</button></div>` : null}
    ${it.error ? html`<div class="fit bad" role="alert"><b>The file does not read.</b> ${it.error}</div>` : html`
      <${Box} data-words class="cs-say" aria-label="What it is for" placeholder="What it is for, in one line" value=${it.description} save=${(v) => send("key", { path: ["description"], value: v })} />
      <${Ready} what=${what} error=${plan.error} late=${plan.late} />
      ${error ? html`<div class="fit bad cs-refused" role="alert"><b>Not written.</b> ${error} <button class="slink" onClick=${() => setError(null)}>Close</button></div>` : null}
      <${Parts} it=${shown} got=${it.parameters} ops=${ops} start=${start.said || { offers: [], run: "" }} signature=${key} draft=${false} />
      <p class="mut sm">Written in <span class="mono">${it.file}</span>, each edit at once.${it.owned ? "" : " It is a calibration of the project that this one extends: your first edit copies it here."}</p>`}
  </div></main>`;
}

// whether it can start, and what it would do
function Ready({ what, error, late }) {
  if (error) return html`<div class="fit bad">${error}</div>`;
  if (!what) return html`<div class="fit plain mut">Checking…</div>`;
  if (what.problems.length || !what.plan) return html`<div class=${`fit care${late ? " late" : ""}`}><b>Not ready to start.</b> ${what.problems.map((p) => html`<div>${p}</div>`)}</div>`;
  const p = what.plan, cells = p.shifts.reduce((n, s) => n + s.cells, 0), rows = p.targets.filter((t) => t.calibrated).reduce((n, t) => n + t.rows.filter((r) => r.used).length, 0);
  return html`<div class=${`fit good${late ? " late" : ""}`}><b>Ready.</b> It moves ${plural(cells, "coefficient")} in ${plural(p.shifts.length, "group")} to meet ${plural(rows, "target row")}, and runs ${p.again.length} of ${p.steps} steps again in each pass.
    ${p.warnings.length ? html`<details><summary>${plural(p.warnings.length, "warning")} about the targets</summary>${p.warnings.map((w) => html`<p>${w}</p>`)}</details>` : null}</div>`;
}

const WhichRun = ({ runs, run, pick }) => runs.length ? html`<label class="cs-run">The model's own values are those of <select value=${run} onChange=${(e) => pick(e.target.value)}>${runs.map((r) => html`<option value=${r.name}>${r.name}</option>`)}</select></label>` : null;

// ---------------------------------------------------------------------- its three parts
// it: {targets, parameters, method, passes, through, flow, watch, survey}; got: what each entry picks, once written; ops: its edits
function Parts({ it, got, ops, start, signature, draft }) {
  const [adding, setAdding] = useState(draft && !it.targets.length);
  const models = useAsked(signature, () => ask("numbers", {}));
  const picks = useAsked(got ? null : `${signature} ${JSON.stringify(it.parameters)}`, () => ask("picked", { parameters: it.parameters }));
  const picked = got || (picks.said ? picks.said.picked : []);
  const names = it.targets.map((t) => t.name);
  const add = async (t) => { if (await ops.add(t) !== false) setAdding(false); };
  const target = (offer, more) => ask("target", { run: start.run, step: offer.step || "", ...(offer.given ? { given: offer.name } : { summary: { ...offer.summary, ...more } }) });
  const by = nameOf(it.method);
  return html`
    <section class="cs-part" aria-label="Targets"><h2><i>1</i>Targets</h2>
      ${it.targets.map((t) => html`<${TargetCard} key=${t.name} t=${t} run=${start.run} ops=${ops} draft=${draft} only=${it.targets.length === 1} />`)}
      ${adding ? html`<${PickTarget} offers=${start.offers} taken=${names} read=${target} add=${add} close=${it.targets.length ? () => setAdding(false) : null} />` :
        html`<button class="btn" onClick=${() => setAdding(true)}>+ Add a target</button>`}
      <${Survey} survey=${it.survey} targets=${it.targets} save=${ops.survey} />
    </section>
    <section class="cs-part" aria-label="Coefficients to adjust"><h2><i>2</i>Coefficients to adjust</h2>
      ${it.parameters.length ? null : html`<p class="mut">Nothing yet. Adding a target puts the constants of its model here, and you can change them.</p>`}
      ${it.parameters.map((e, i) => html`<${MovesEntry} key=${i} entry=${e} picked=${picked[i]} models=${models.said ? models.said.models : []} read=${(model) => ask("numbers", { model })}
        save=${(entry) => ops.entry(i, entry)} drop=${it.parameters.length > 1 || draft ? () => ops.dropEntry(i) : null} targets=${by === "log_ratio" ? names : null} />`)}
      <button class="btn" disabled=${!models.said || !models.said.models.length} onClick=${async () => {
        const model = (it.targets.map((t) => (t.suggest || [])[0]).filter(Boolean).map((e) => Object.keys(e.rows)[0])[0]) || (it.parameters[0] ? Object.keys(it.parameters[0].rows)[0] : models.said.models[0].name);
        const { names: all } = await ask("numbers", { model });
        const used = JSON.stringify(it.parameters);
        const free = all.find((n) => !used.includes(n.name)) || all[0];
        ops.addEntry({ rows: { [model]: free.name }, ...(free.alts.length ? { group: "alt" } : {}) });
      }}>+ Add coefficients to adjust</button>
    </section>
    <${How} it=${it} ops=${ops} models=${models.said ? models.said.models : []} start=${start} by=${by} />`;
}

// ---------------------------------------------------------------------- how it searches
function How({ it, ops, models, start, by }) {
  const [more, setMore] = useKept("calibration|how", false);
  const given = (typeof it.method === "object" && it.method && it.method[by]) || {};
  const option = (key, text) => {
    const { [key]: _, ...rest } = given, value = numeric(text), all = value === null ? rest : { ...rest, [key]: value };
    return ops.how("method", Object.keys(all).length ? { use: by, [by]: all } : by);
  };
  const watched = start.offers.filter((o) => o.own && !it.targets.some((t) => t.name === o.name));
  return html`<section class="cs-part" aria-label="Method"><h2><i>3</i>Method</h2>
    <div class="cs-how" role="group" aria-label="Method">${METHODS.map(([id, name, says]) => html`<button aria-pressed=${by === id ? "true" : "false"} onClick=${() => by !== id && ops.how("method", id)}><b>${name}</b><span>${says}</span></button>`)}</div>
    <div class="cs-rows">
      <label><span>Passes, at most<small>How many times it runs the model again. It ends earlier once every target is met.</small></span><${Box} class="cbox" inputmode="numeric" placeholder="6" value=${String(it.passes || "")} save=${(v) => ops.how("passes", v)} /></label>
      ${more ? html`
        ${OPTIONS[by].map(([key, says, usual]) => html`<label><span>${says}<small class="mono">${by}: ${key}</small></span><${Box} class="cbox" placeholder=${String(usual)} value=${given[key] === undefined || given[key] === null ? "" : String(given[key])} save=${(v) => option(key, v)} /></label>`)}
        <label><span>Stop each pass after<small>A model of the run. Empty: the last one that the targets need.</small></span><${Pick} value=${it.through || ""} save=${(v) => ops.how("through", v)}><option value="">worked out</option>${models.map((m) => html`<option value=${m.name}>${m.said}</option>`)}</${Pick}></label>
        ${it.flows && it.flows.length > 1 ? html`<label><span>Flow<small>Which run order it calibrates.</small></span><${Pick} value=${it.flow || ""} save=${(v) => ops.how("flow", v)}><option value="">the first</option>${it.flows.map((f) => html`<option value=${f}>${f}</option>`)}</${Pick}></label>` : null}
        ${watched.length ? html`<div><span>Also report<small>Summaries to see before and after, with no target.</small></span><span class="cs-chips">${watched.map((o) => html`<button class="cs-chip" aria-pressed=${it.watch.includes(o.name) ? "true" : "false"}
          onClick=${() => ops.how("watch", it.watch.includes(o.name) ? it.watch.filter((w) => w !== o.name) : [...it.watch, o.name])}>${first(o.said)}</button>`)}</span></div>` : null}` : null}
    </div>
    <button class="link" aria-expanded=${more ? "true" : "false"} onClick=${() => setMore(!more)}>${more ? "Fewer settings" : "More settings"}</button>
  </section>`;
}

// survey: null, a folder, or {project, weights}; targets: which of them follow it; save(survey, names)
function Survey({ survey, targets, save }) {
  const now = typeof survey === "string" ? { project: survey } : survey || {};
  const [typed, setTyped] = useState(null);  // {project, weights, names} until it is saved
  const at = typed || { project: now.project || "", weights: Object.entries(now.weights || {}).map(([k, v]) => `${k}: ${v}`).join(", "), names: targets.filter((t) => t.surveyed).map((t) => t.name) };
  const set = (change) => setTyped({ ...at, ...change });
  const pairs = at.weights.split(",").map((x) => x.split(":").map((y) => y.trim())).filter((x) => x[0] && x[1]).map(([k, v]) => [k, numeric(v)]);
  const put = async () => { if (await save(!at.project.trim() ? null : pairs.length ? { project: at.project.trim(), weights: Object.fromEntries(pairs) } : at.project.trim(), at.project.trim() ? at.names : []) !== false) setTyped(null); };
  const own = targets.filter((t) => !t.given && !t.counts && (t.here !== false || t.surveyed));
  return html`<details class="cs-more" open=${Boolean(survey)}><summary>Work targets out from a survey project</summary>
    <div class="cs-rows"><label><span>The survey's project folder<small>From the calibration's own folder.</small></span><input class="cbox wide mono" placeholder="../../../survey" value=${at.project} onInput=${(e) => set({ project: e.target.value })} /></label>
    <label><span>Weights<small>A table and its column of weights.</small></span><input class="cbox wide mono" placeholder="tours: tour_weight" value=${at.weights} onInput=${(e) => set({ weights: e.target.value })} /></label>
    ${own.length ? html`<div><span>Targets that follow it<small>In place of what is typed.</small></span><span class="cs-chips">${own.map((t) => html`<button class="cs-chip" aria-pressed=${at.names.includes(t.name) ? "true" : "false"} onClick=${() => set({ names: at.names.includes(t.name) ? at.names.filter((n) => n !== t.name) : [...at.names, t.name] })}>${first(t.said || t.name)}</button>`)}</span></div>` : null}
    ${typed ? html`<div class="run-tools"><button class="btn strong" onClick=${put}>${at.project.trim() ? "Use the survey" : "Leave the survey out"}</button><button class="btn" onClick=${() => setTyped(null)}>Forget it</button></div>` : null}</div></details>`;
}
