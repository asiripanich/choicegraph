// An estimation: the survey, the models it says something of, and which of their numbers are fitted to it; starting it; and what it
// found (estimate-report.js). A new one stays on the page until it is made. One of the project is written with each edit
// (ui/estimation_edit.py); what the page shows comes from ui/estimation_setup.py, and how a fit goes from ui/run_estimation.py.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { MovesEntry, Pattern } from "./calibrate-moves.js";
import { numeric, useAsked, useReadOnce } from "./calibrate-setup.js";
import { api, Box, first, kept, Pick, plural, Tick, useKept, useSent } from "./common.js";
import { NumberTable } from "./estimate-numbers.js";
import { Found } from "./estimate-report.js";
import { ESTIMATE, Next, point, Where } from "./next-steps.js";
import { Specifications } from "./estimate-specifications.js";

const EMPTY = { name: "", description: "", survey: "", models: [] };  // models: [{name, written: {observed, weight, sample}}]
const OTHER = "\u0000other";
const PARTS = ["setup", "specifications", "result"];  // the tabs of one, as the address has them
const ask = (route, query = {}) => api(`estimation/${route}?${new URLSearchParams(Object.entries(query).map(([k, v]) => [k, typeof v === "string" ? v : JSON.stringify(v)]))}`);
const listed = (x) => x === undefined || x === null ? [] : Array.isArray(x) ? x : [x];
const single = (list) => list.length ? list.length === 1 ? list[0] : list : null;
const unused = (name, taken) => { let out = name, k = 2; while (taken.includes(out)) out = `${name}_${k++}`; return out; };

// name: the estimation of the address, "" for a new one; signature: changes with the project's files; go(name): to another's page,
// null: to the list; part: the tab that the address asks for, or ""; show(part): puts another in the address; saved(changes): an edit was written; runs(scenario): to the Run screen, to run it; terms(one, step), toRun, compare: estimate-specifications.js
export function EstimationPage({ name, part, show, signature, go, saved, runs, terms, toRun, compare }) {
  return name ? html`<${Made} key=${name} ...${{ name, part, show, signature, go, saved, runs, terms, toRun, compare }} />` : html`<${New} signature=${signature} go=${go} saved=${saved} />`;
}

// ---------------------------------------------------------------------- the list, on the Run screen
export function EstimateForm({ signature, show }) {
  const got = useAsked(signature, () => ask("listed"));
  const more = html`<div class="run-tools"><button class="btn" onClick=${() => show("")}>+ New estimation</button></div>`;
  if (!got.said) return html`<p>${got.error || "Reading…"}</p>`;
  const all = got.said.estimations;
  return html`<${Next} way=${ESTIMATE} at=${0} says=${all.length ? "open one below" : "make your first one"} more=${all.length ? "It is set up already. Or make a new one for another model." : "Say which survey you have, and which models it tells something of."}>${all.length ? null : html`<button class="btn strong" onClick=${() => show("")}>+ New estimation</button>`}</${Next}>
    <p class="mut">An estimation fits a model's coefficients to what the people of a survey chose. A calibration moves them to meet totals.</p>
    ${all.length ? html`<ul class="saved cpick" aria-label="Estimations">${all.map((e) => html`<li><button onClick=${() => show(e.name)}><span class="mono">${e.name}</span>
      <span class="mut sm">${e.error ? "Its file does not read" : first(e.description) || e.models.join(", ")}</span>
      ${e.fit ? html`<span class="mut sm">${e.fit.settled ? `Last time: ${plural(e.fit.fitted, "coefficient")} fitted` : "Last time: it did not settle"}</span>` : null}</button></li>`)}</ul>` : null}
    ${all.length ? more : null}`;
}

// ---------------------------------------------------------------------- a new one, on the page only
function New({ signature, go, saved }) {
  const [it, keep] = useKept("estimation|new", EMPTY);
  const now = useRef(it);  // two edits may come before the page is drawn again
  const set = (change) => { now.current = { ...now.current, ...change }; keep(now.current); setError(null); };
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const got = useAsked(signature, () => ask("start"));
  const path = it.survey || (got.said && got.said.surveys.length ? got.said.surveys[0].path : "");
  const survey = useAsked(path ? `${signature} ${path}` : null, () => ask("survey", { path }));
  if (!got.said) return html`<main class="page csetup"><p class="loading">${got.error || "Reading the project…"}</p></main>`;
  const start = got.said, tables = path && survey.said && !survey.said.error ? survey.said.tables : {};
  const ops = {
    survey: (v) => set({ survey: v }),
    set: (name, written) => set({ models: it.models.map((m) => m.name === name ? { ...m, written } : m) }),
    add: (name) => set({ models: [...it.models, { name, written: {} }], name: it.name || (it.models.length ? "" : unused(name, start.taken)) }),
    drop: (name) => set({ models: it.models.filter((m) => m.name !== name) }),
    free: true,  // none is needed until it is made
    order: (names) => set({ models: names.map((n) => it.models.find((m) => m.name === n)) }),
  };
  const make = async () => {
    setBusy(true);
    try {
      const out = await api("estimation", { op: "new", name: it.name, description: it.description, survey: path, models: Object.fromEntries(it.models.map((m) => [m.name, m.written])) });
      now.current = EMPTY;
      kept.delete("estimation|new");
      saved(out.changes);
      go(out.name);
    } catch (e) { setError(String(e.message || e)); setBusy(false); }
  };
  // what it still needs, why, and where that is
  const lacks = !path || survey.said && survey.said.error ? ["pick the survey", "It is a project of its own, with what people said they did.", ".es-survey select, .es-survey input"] :
    !it.models.length ? ["add a model to fit", "Pick one that the survey tells something of, such as how people travel.", ".es-add select"] : !it.name.trim() ? ["give it a name", "It is saved under that name.", ".cs-foot input"] : null;
  return html`<main class="page csetup"><div class="cs-in">
    <div class="cs-head"><h1>New estimation</h1></div>
    <${Next} way=${ESTIMATE} at=${1} says=${lacks ? lacks[0] : "make the estimation"} more=${lacks ? lacks[1] : "Every coefficient that the survey can tell is fitted, until you say less."}>
      ${lacks ? html`<${Where} at=${lacks[2]} />` : html`<button class="btn strong" disabled=${busy} onClick=${make}>Make the estimation</button>`}</${Next}>
    ${error ? html`<div class="fit bad" role="alert"><b>Not made.</b> ${error}</div>` : null}
    <${WhichSurvey} path=${path} start=${start} said=${survey.said} save=${ops.survey} />
    <${Models} models=${it.models} start=${start} tables=${tables} ops=${ops} />
    <div class="cs-foot"><label>Name <input class="mono" value=${it.name} placeholder="modes_2023" onInput=${(e) => set({ name: e.target.value })} /></label>
      ${it.models.length ? html`<button class="link" onClick=${() => set(EMPTY)}>Start over</button>` : null}
      <span class="mut sm">${it.name.trim() ? html`Writes <span class="mono">estimations/${it.name.trim()}/</span>. ` : ""}Nothing is written until you make it.</span></div>
  </div></main>`;
}

// ---------------------------------------------------------------------- one of the project's
function Made({ name, part, show, signature, go, saved, runs, terms, toRun, compare }) {
  const [error, setError] = useState(null);
  const [key, again] = useReadOnce(signature), left = useRef(null);  // left: the files as the last edit here left them
  const [going, setGoing] = useState(false);  // whether it is asked to be taken away
  const [tab, keepTab] = useKept(`estimation|${name}|tab`, PARTS.includes(part) ? part : null);
  const setTab = (id) => { keepTab(id); show(id); };
  useEffect(() => { if (PARTS.includes(part)) keepTab(part); else if (tab) show(tab); }, [part]);
  const [fit, setFit] = useState(null);  // the one that the app started
  const ended = fit && fit.name === name && fit.status !== "running" ? `${fit.status} ${fit.specification} ${fit.seconds}` : "";
  const got = useAsked(key, () => ask("setup", { name }));
  const others = tab === "specifications";  // that page asks for what it shows, and doesn't wait for what the others ask
  const start = useAsked(others ? null : key, () => ask("start"));
  const it = got.said;
  const plan = useAsked(it && !it.error && !others ? key : null, () => ask("plan", { name }));
  const report = useAsked(`${key} ${ended}`, () => ask("report", { name }));
  const survey = useAsked(it && it.survey && !others ? `${signature} ${it.survey}` : null, () => ask("survey", { path: it.survey }));
  const goes = Boolean(fit) && fit.status === "running";
  useEffect(() => {  // a fit started here, or before the page was opened
    let stop = false, timer = null;
    const look = () => ask("going").then((s) => { if (stop) return; setFit(s); if (s.status === "running") timer = setTimeout(look, 700); }, () => {});
    look();
    return () => { stop = true; clearTimeout(timer); };
  }, [goes]);
  const write = async (op, more) => {
    setError(null);  // as it is sent: the answer to an edit before this one must not take away why this one was refused
    try {
      const out = await api("estimation", { op, name, ...more });
      left.current = out.signature;
      saved(out.changes);
      return true;
    } catch (e) { setError(String(e.message || e)); return false; }
  };
  const send = async (op, more) => {  // what was typed shows until the page has read it
    const done = await write(op, more);
    if (done) { again(left.current); await got.next(); }
    return done;
  };
  const run = async (body) => { try { setError(null); setFit(await api("estimate", body)); if (!body.stop) setTab(others ? "specifications" : "result"); } catch (e) { setError(String(e.message || e)); } };
  if (!it) return html`<main class="page csetup"><p class="loading">${got.error || "Reading the estimation…"}</p></main>`;
  const order = async (body) => {  // what is written to the project from the list of the specifications
    setError(null);
    try { const out = await api("estimation", { ...body, name }); saved(out.changes); again(out.signature); return out; } catch (e) { setError(String(e.message || e)); return null; }
  };
  const its = fit && fit.name === name && fit.status !== "none", mine = its && !fit.specification, has = Boolean(report.said && report.said.fit);
  const on = tab || (has ? "result" : "setup"), ready = others || plan.said && !plan.said.problems.length;
  const pick = (id, says) => html`<button class="sht" aria-current=${on === id ? "true" : "false"} onClick=${() => setTab(id)}>${says}</button>`;
  return html`<main class="page csetup"><div class="cs-in">
    <div class="cs-head"><h1 class="mono">${name}</h1>
      <span class="right row-gap"><button class="btn" onClick=${() => setGoing(!going)}>Delete</button>
        ${has && !(goes && its) ? html`<button class="btn" disabled=${!ready || goes} title=${goes ? `The estimation ${fit.name} is going` : ""} onClick=${() => run({ name })}>Fit it again</button>` : null}</span></div>
    ${it.error ? null : html`<${Now} ...${{ fit: goes ? fit : null, its, found: has ? report.said : null, ready, checked: others || plan.said || plan.error, failed: mine && fit.status === "failed", stop: () => run({ stop: true }),
      start: () => run({ name }), setUp: () => setTab("setup"), result: () => setTab("result"), runs, toRun }} />`}
    ${going ? html`<div class="notice" role="alert"><span>The files of <span class="mono">estimations/${name}</span> are deleted. What it found stays in <span class="mono">runs/${name}</span>, and so do values that were accepted.</span>
      <button class="btn" onClick=${async () => { if (await write("delete")) go(null); }}>Delete it</button><button class="btn" onClick=${() => setGoing(false)}>Keep it</button></div>` : null}
    ${it.error ? html`<div class="fit bad" role="alert"><b>The file does not read.</b> ${it.error}</div>` : html`
      <${Box} data-words class="cs-say" aria-label="What it is for" placeholder="What it is for, in one line" value=${it.description} save=${(v) => send("key", { path: ["description"], value: v })} />
      <nav class="vtabs" aria-label="Parts">${pick("setup", "Set-up")}${pick("specifications", "Specifications")}${pick("result", "Result")}</nav>
      ${error ? html`<div class="fit bad cs-refused" role="alert"><b>${on === "setup" ? "Not written." : "Not done."}</b> ${error} <button class="slink" onClick=${() => setError(null)}>Close</button></div>` : null}
      ${on === "setup" ? html`<${Ready} what=${plan.said} error=${plan.error} late=${plan.late} />
          ${!start.said ? html`<p class="loading">Reading the project…</p>` : html`<${Parts} it=${it} start=${start.said} survey=${survey.said} send=${send} />`}
          <p class="mut sm">Written in <span class="mono">${it.file}</span>, each edit at once.${it.owned ? "" : " It is an estimation of the project that this one extends: your first edit copies it here."}</p>` : on === "specifications" ? html`
        ${its && !mine ? html`<${Progress} fit=${fit} settled=${false} />` : null}
        <${Specifications} ...${{ name, signature: `${key} ${ended}`, fit: goes ? fit : null, run, send, order, terms, toRun, compare }} />` : html`
        ${mine ? html`<${Progress} fit=${fit} settled=${has && report.said.fit.settled} />` : null}
        ${has && !(goes && mine) ? html`<${Found} it=${report.said} name=${name} late=${report.late} start=${start.said} runs=${runs}
            accepted=${(changes) => { saved(changes); again(); }} />` :
          mine ? null : html`<p>There is no result yet. ${ready ? "Start the fit to get one." : "See Set-up for what it still needs."}</p>`}`}`}
  </div></main>`;
}

// what to press now. fit: the one that is going, of this estimation (its) or of another; found: what the last one gave; failed: it broke off
function Now({ fit, its, found, ready, checked, failed, stop, start, setUp, result, runs, toRun }) {
  const next = (at, says, more, does) => html`<${Next} way=${ESTIMATE} at=${at} says=${says} more=${more}>${does}</${Next}>`;
  const press = (label, go, off) => html`<button class="btn strong" disabled=${Boolean(off)} onClick=${go}>${label}</button>`;
  if (fit && its) return next(2, "wait, it is fitting", "You can go to another screen meanwhile.", html`<button class="btn" onClick=${stop}>Stop</button>`);
  if (fit) return next(2, "wait for the other fit", `The estimation ${fit.name} is going, and one goes at a time.`);
  if (checked && !ready && !(found && !found.changed && ["kept", "accepted"].includes(found.standing))) return next(1, "fill in what is missing", "The yellow box in Set-up says what.", html`<${Where} at=".csetup .fit.care, .csetup .fit.bad" before=${setUp} />`);
  const again = press("Fit it again", start, !ready);
  if (failed) return next(2, "see why it did not finish", "Result says what went wrong. Change the set-up, or fit it again.", again);
  if (!found) return next(2, "start the fit", "Everything in Set-up is filled in, and can stay as it is. Your project changes only when you accept the result.", press("Start the fit", start, !ready));
  if (found.changed) return next(2, "fit it again", "The set-up has changed since the last fit.", again);
  if (found.standing === "accepted") return next(5, "run your project with its new coefficients", "They are the project's own now.", press("Go to Run", toRun));
  if (found.standing === "dropped") return next(2, "fit it again", "The project does not have these coefficients any more.", again);
  if (found.standing !== "kept") return next(1, "change the set-up", "There is nothing to accept: Result says why. Fewer coefficients to fit, or more people in the survey, can help.", press("Go to Set-up", setUp));
  return next(3, "see what the new coefficients do", "Run them beside your project. If you like them, accept them on Result: only then does your project change.",
    html`<button class="link" onClick=${() => { result(); point(".vnext .btn.strong"); }}>Where do I accept?</button>${press("Run with them", () => runs(found.scenario))}`);
}

// whether it can start, and what it would do
function Ready({ what, error, late }) {
  if (error) return html`<div class="fit bad">${error}</div>`;
  if (!what) return html`<div class="fit plain mut">Checking the survey against the models…</div>`;
  if (what.problems.length) return html`<div class=${`fit care${late ? " late" : ""}`}><b>Not ready to start.</b> ${what.problems.map((p) => html`<p>${p}</p>`)}</div>`;
  const n = what.fits.reduce((sum, f) => sum + f.numbers, 0);
  return html`<div class=${`fit good${late ? " late" : ""}`}><b>Ready.</b> It fits up to ${plural(n, "coefficient")} of ${what.fits.map((f) => f.models.join(" and ")).join(", then ")}. Those that the survey can't tell stay as they are.
    ${what.runs.length ? html`<p>Before that it runs ${what.runs.join(", ")} on the survey${what.draws.length ? `; ${what.draws.join(", ")} ${what.draws.length > 1 ? "are" : "is"} drawn, not observed` : ""}.</p>` : null}
    ${what.notes.length ? html`<details><summary>${plural(what.notes.length, "note")} on what it takes for granted</summary>${what.notes.map((w) => html`<p>${first(w)}.</p>`)}</details>` : null}</div>`;
}

function Progress({ fit, settled }) {
  const lines = fit.lines.filter((l) => l.trim());
  if (fit.status === "running") return html`<section class="cs-card es-going" aria-label="How it goes" role="status"><b>Fitting${fit.specification ? html` <span class="mono">${fit.specification}</span>` : ""}…</b> <span class="mut">${Math.round(fit.seconds)} s</span>
    <pre>${lines.slice(-10).join("\n") || "Reading the project and the survey"}</pre></section>`;
  if (fit.status === "stopped") return html`<div class="fit plain">You stopped it after ${Math.round(fit.seconds)} s. ${settled ? "What the fit before it found is below." : "Nothing was kept."}</div>`;
  if (fit.status === "failed") return html`<div class="fit bad" role="alert"><b>It did not finish as it should.</b><pre class="es-why">${lines.slice(-8).join("\n")}</pre></div>`;
  return null;
}

// ---------------------------------------------------------------------- the survey, the models, the numbers
function WhichSurvey({ path, start, said, save }) {
  const [typing, setTyping] = useState(false);
  const known = start.surveys.some((s) => s.path === path);
  const other = typing || path && !known || !start.surveys.length;
  const rows = said && !said.error ? said.holds : [];
  return html`<section class="cs-part" aria-label="The survey"><h2><i>1</i>The survey</h2>
    <p class="mut">A project of its own, which holds what people said they did: its households, persons, tours and trips.</p>
    <div class="es-survey">${start.surveys.length ? html`<${Pick} aria-label="Survey" value=${other ? OTHER : path} save=${(v) => { setTyping(v === OTHER); return v !== OTHER && save(v); }}>
      ${start.surveys.map((s) => html`<option value=${s.path}>${s.name}</option>`)}<option value=${OTHER}>Another folder…</option></${Pick}>` : null}
      ${other ? html`<${Box} class="cbox wide mono" aria-label="The survey's folder, from the project's" placeholder="../survey_2023" value=${known ? "" : path} save=${async (v) => { if (!v || await save(v) !== false) setTyping(false); }} />` : null}
      ${rows.length ? html`<span class="mut sm">It has ${rows.join(", ")}.</span>` : null}</div>
    ${said && said.error ? html`<p class="cs-why" role="alert">${said.error}</p>` : null}
    ${!start.surveys.length ? html`<p class="mut sm">No survey project was found beside this one. It is a folder with a <span class="mono">project.yaml</span> that says <span class="mono">extends:</span> this project, and the survey's tables under <span class="mono">inputs:</span>.</p>` : null}</section>`;
}

function Models({ models, start, tables, ops }) {
  const names = models.map((m) => m.name), left = start.models.filter((m) => !names.includes(m.name));
  const move = (i, by) => { const to = [...names]; [to[i], to[i + by]] = [to[i + by], to[i]]; ops.order(to); };
  return html`<section class="cs-part" aria-label="The models"><h2><i>2</i>The models to fit</h2>
    ${models.length > 1 ? html`<p class="mut">They are fitted in this order. A model that reads the logsum of another comes after it.</p>` : null}
    ${models.map((m, i) => html`<${ModelCard} key=${m.name} m=${m} of=${start.models.find((x) => x.name === m.name)} tables=${tables} save=${(written) => ops.set(m.name, written)}
      drop=${models.length > 1 || ops.free ? () => ops.drop(m.name) : null} up=${i ? () => move(i, -1) : null} down=${i < models.length - 1 ? () => move(i, 1) : null} />`)}
    ${left.length ? html`<label class="es-add"><select aria-label="Add a model" value="" onChange=${(e) => { const v = e.target.value; e.target.value = ""; if (v) ops.add(v); }}>
      <option value="">+ Add a model</option>${left.map((m) => html`<option value=${m.name}>${first(m.said)}</option>`)}</select></label>` : null}</section>`;
}

function ModelCard({ m, of, tables, save, drop, up, down }) {
  const [w, send] = useSent(m.written, save);
  const its = of || { said: m.name, choosers: "", observed: null };
  const has = tables[its.choosers];
  const own = its.observed && /^\w+\.\w+$/.test(its.observed) ? its.observed.split(".")[1] : null;
  const lacks = !w.observed && has && (own ? !has.includes(own) : Boolean(its.needs));
  const put = (key, v) => { const next = { ...w }; if (v === null || v === "") delete next[key]; else next[key] = v; return send(next); };
  const column = (key, label, none) => has ? html`<select aria-label=${label} value=${w[key] || ""} onChange=${(e) => put(key, e.target.value)}><option value="">${none}</option>${has.map((c) => html`<option value=${`${its.choosers}.${c}`}>${its.choosers}.${c}</option>`)}
      ${w[key] && !has.includes(w[key].split(".")[1]) ? html`<option value=${w[key]}>${w[key]}</option>` : null}</select>` :
    html`<${Box} class="cbox wide mono" aria-label=${label} placeholder=${none} value=${w[key] || ""} save=${(v) => put(key, v)} />`;
  return html`<div class="cs-card" role="group" aria-label=${its.said}>
    <div class="cs-card-head"><h3>${first(its.said)}</h3><span class="right row-gap">${up ? html`<button class="link" onClick=${up} aria-label=${`Fit ${its.said} earlier`}>Earlier</button>` : null}${down ? html`<button class="link" onClick=${down} aria-label=${`Fit ${its.said} later`}>Later</button>` : null}
      ${drop ? html`<button class="link" onClick=${drop}>Take out</button>` : null}</span></div>
    <div class="cs-rows">
      ${its.fixed ? html`<div><span>What people chose</span><span class="mono sm">${its.observed}</span></div>` : html`<label><span>What people chose<small>${`The column of the survey's ${its.choosers || "table"} that holds it.`}</small></span>${column("observed", "What people chose", its.observed || "pick a column")}</label>`}
      ${lacks ? html`<p class="cs-why" role="alert">The survey's ${its.choosers} have no column ${own || "that is known to hold it"}. Pick the one that says what they chose.</p>` : null}
      <label><span>Counts for<small>An expansion weight of the survey.</small></span>${column("weight", "Weight", "one each")}</label>
      ${its.zones ? html`<label><span>Zones to compare<small>A sample is quicker: this many for each person.</small></span><${Box} class="cbox" inputmode="numeric" placeholder="all" value=${w.sample ? String(w.sample) : ""} save=${(v) => put("sample", numeric(v))} /></label>` : null}
    </div></div>`;
}

// the parts of one that is made: each edit is written
function Parts({ it, start, survey, send }) {
  const [more, setMore] = useKept("estimation|more", false);
  const [rules, setRules] = useKept("estimation|rules", false);
  const [open, setOpen] = useState(null);
  const [names, setNames] = useState({});
  const labels = it.models.map((m) => m.name.split(".").pop()), mine = start.models.filter((m) => labels.includes(m.name));
  const read = async (model) => { const got = await ask("numbers", { model }); setNames((n) => ({ ...n, [model]: got.names })); return got; };
  useEffect(() => { if (rules) for (const m of mine) if (!names[m.name]) read(m.name).catch(() => {}); }, [rules, labels.join()]);
  // what is taken out, put in or moved shows at once, and is as the file says again when an edit is refused
  const [order, setOrder] = useSent(it.models.map((m) => m.name)), [numbers, setNumbers] = useSent(it.parameters), [fixed, setFixed] = useSent(it.fixed);
  const models = order.map((n) => it.models.find((m) => m.name === n) || { name: n, written: {} });
  const ops = {
    set: (model, written) => send("model", { model, written }), add: (model) => setOrder([...order, model], () => send("model", { model, written: {} })),
    drop: (model) => setOrder(order.filter((n) => n !== model), () => send("no_model", { model })), order: (to) => setOrder(to, () => send("order", { models: to })),
  };
  const stays = (model, list) => setFixed({ ...fixed, [model]: single(list) }, () => send("key", { path: ["fixed", model], value: single(list) }));
  const keeps = Object.keys(fixed).filter((m) => listed(fixed[m]).length);
  const plain = (e) => e.group === "each" && Object.keys(e).every((k) => k === "rows" || k === "group");
  const special = numbers.filter((p) => p.error || !plain(p.entry)).length;  // sets of numbers that a tick doesn't say all of
  return html`
    <${WhichSurvey} path=${it.survey} start=${start} said=${survey} save=${(path) => send("survey", { path })} />
    <${Models} models=${models} start=${start} tables=${survey && !survey.error ? survey.tables : {}} ops=${ops} />
    <section class="cs-part" aria-label="What is fitted"><h2><i>3</i>Which coefficients are fitted</h2>
      <p class="mut">A coefficient with a tick is fitted to the survey. Without one it keeps the value it has now, whatever the survey says. In a row of several, press a coefficient to keep that one alone.</p>
      ${it.tables.map((t) => html`<${NumberTable} key=${t.model} t=${t} put=${(cells, on) => send("fit", { model: t.model, cells, fit: on })} here=${() => send("here", { model: t.model })} />`)}
      <button class="link" aria-expanded=${rules ? "true" : "false"} onClick=${() => setRules(!rules)}>${rules ? "Hide limits and shared coefficients" : "Limits, and coefficients that are fitted as one"}</button>${special && !rules ? html` <span class="mut sm">${plural(special, "set")} of this estimation</span>` : null}
      ${rules ? html`<div class="en-rules">
        <p class="mut">The sets of coefficients as the file has them. A set can be fitted as one coefficient, or stay within limits.</p>
        ${numbers.map((p, i) => html`<${MovesEntry} key=${i} free=${true} entry=${p.entry} picked=${p} models=${mine} read=${read} save=${(entry) => send("parameter", { index: i, entry })} drop=${numbers.length > 1 ? () => setNumbers(numbers.filter((_, k) => k !== i), () => send("no_parameter", { index: i })) : null} />`)}
        <button class="btn" onClick=${() => { const model = mine[0].name, used = JSON.stringify(it.parameters.map((p) => p.entry.rows)); const free = (names[model] || []).find((n) => !used.includes(`"${n.name}`)); send("parameter", { entry: { rows: { [model]: free ? free.name : "*" }, group: "each" } }); }}>+ Add a set</button>
        ${keeps.map((m) => { const list = listed(fixed[m]); return html`<div class="cs-card" role="group" aria-label=${`What stays of ${m}`}><b>${first((start.models.find((x) => x.name === m) || { said: m }).said)}</b>: what stays, as the file has it
          ${list.map((p, i) => html`<${Pattern} key=${`${m}|${i}`} text=${typeof p === "string" ? p : `re: ${p.re}`} names=${names[m] || []} open=${open === `${m}|${i}`} show=${(on) => setOpen(on ? `${m}|${i}` : null)}
            save=${(t) => stays(m, list.map((x, k) => k === i ? /^re:/.test(t) ? { re: t.slice(3).trim() } : t : x))} drop=${() => stays(m, list.filter((_, k) => k !== i))} />`)}</div>`; })}</div>` : null}</section>
    <section class="cs-part" aria-label="More settings"><button class="link" aria-expanded=${more ? "true" : "false"} onClick=${() => setMore(!more)}>${more ? "Fewer settings" : "More settings"}</button>
      ${more ? html`<div class="cs-rows">
        <label><span>A coefficient needs at least<small>This many choices that ask for more of it, and as many for less. With fewer it stays as it is.</small></span><${Box} class="cbox" inputmode="numeric" placeholder=${String(start.standard.min_choosers)} value=${it.raw.min_choosers === undefined ? "" : String(it.raw.min_choosers)} save=${(v) => send("key", { path: ["min_choosers"], value: numeric(v) })} /></label>
        <label><span>Hold one weight of each size term<small>The others are then relative to it. Without it they have no scale of their own.</small></span><${Tick} value=${it.hold_size_unit} save=${(on) => send("key", { path: ["hold_size_unit"], value: on ? null : false })} /></label></div>` : null}</section>`;
}
