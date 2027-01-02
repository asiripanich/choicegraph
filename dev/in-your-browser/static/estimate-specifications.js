// The specifications of an estimation (estimate.js): other ways to write its models, each fitted to the same survey. A list of them,
// two beside each other, a new one, and writing one to the project: in place of its model, or as a scenario. What the page
// shows comes from ui/specifications.py; their terms are changed on a page of their own (estimate-terms.js).
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { useAsked } from "./calibrate-setup.js";
import { api, Box, first, plural, soft, useKept } from "./common.js";
import { group, MINUS, said, Shares, SURE } from "./estimate-report.js";
import { useStart } from "./run-preview.js";

const PROJECT = "project";
const STATES = { none: "not fitted yet", unsettled: "its fit did not settle", changed: "changed since it was fitted" };
const LONG = 14;  // numbers that are shown at first
const code = (s) => html`<span class="mono">${soft(s)}</span>`;
const called = (n) => n === PROJECT ? "the project's model" : code(n);
const plainly = (n) => n === PROJECT ? "project" : n;
const signed = (x, d = 1) => group(x, d).replace("-", MINUS);
const chance = (p) => p < 0.001 ? "under 0.1%" : `${(100 * p).toFixed(p < 0.095 ? 1 : 0)}%`;
const ask = (route, query) => api(`estimation/${route}?${new URLSearchParams(query)}`);

// name: the estimation; signature: changes with its files and its fits; fit: the one that goes, or null; run(body): start a fit; send(op, more): an
// edit of the estimation's files, with the page read again; order(body): what is written to the project, its answer; terms(one, step): the page
// where its terms are changed; toRun: to the Run screen; compare({base, places}): saved runs beside each other
export function Specifications({ name, signature, fit, run, send, order, terms, toRun, compare }) {
  const [ref, setRef] = useKept(`estimation|${name}|with`, "");
  const [picked, setPicked] = useKept(`estimation|${name}|picked`, "");
  const [written, setWritten] = useKept(`estimation|${name}|written`, null);
  const [open, setOpen] = useState(null);  // {add} or {write: a specification}
  const got = useAsked(`${signature} ${ref}`, () => ask("specifications", { name, with: ref }));
  const pair = useRef(null), clicked = useRef(false);
  useEffect(() => {  // on a phone, what a click opens is below the list
    if (clicked.current && innerWidth < 760 && pair.current) pair.current.scrollIntoView({ block: "start" });
    clicked.current = false;
  }, [picked]);
  const it = got.said;
  if (!it) return html`<p class="loading">${got.error || "Comparing the specifications…"}</p>`;
  const all = it.specifications, by = Object.fromEntries(all.map((x) => [x.name, x]));
  const model = it.models.map((m) => m.said.toLowerCase()).join(" and ");
  if (all.length === 1 && !(open && open.add)) return html`<${None} model=${model} add=${() => setOpen({ add: true })} />`;
  const others = all.filter((x) => x.name !== it.with);
  const ranked = all.filter((x) => x.side && x.side.bic !== null && x.same_choices && !x.error).sort((a, b) => a.side.bic - b.side.bic);
  const on = by[picked] && picked !== it.with ? by[picked] : ranked.find((x) => x.test && x.test.tone === "better") || ranked.find((x) => x.name !== it.with) || others[0];
  const best = ranked.length > 1 ? ranked[0].name : null, going = fit && fit.status === "running";
  const done = (what) => { setWritten(what); setOpen(null); setRef(""); };
  if (open && open.write) return html`<${Write} name=${name} one=${open.write} signature=${signature} order=${order} done=${done} cancel=${() => setOpen(null)} />`;
  return html`
    ${written ? html`<${Written} it=${written} can=${got.late || it.undo} undo=${async () => { const out = await order({ op: "undo" }); if (out) setWritten(null); }} close=${() => setWritten(null)} />` : null}
    ${open && open.add ? html`<${Another} it=${it} send=${send} cancel=${() => setOpen(null)} made=${(one) => { setOpen(null); setPicked(one); }} />` : null}
    <section class="card" aria-label="The specifications">
      <div class="sp-head"><h2>Specifications of ${it.models.length > 1 ? code(name) : model}</h2>${ranked.length > 1 ? html`<label>beside <select aria-label="Compare with" value=${it.with} onChange=${(e) => { setRef(e.target.value); }}>${all.filter((x) => x.side).map((x) => html`<option value=${x.name}>${plainly(x.name)}</option>`)}</select></label>` : null}
        <button class="btn right" disabled=${Boolean(open)} onClick=${() => setOpen({ add: true })}>+ Another specification</button></div>
      <${List} ...${{ all, to: it.with, on, best, late: got.late, pick: (n) => { clicked.current = true; setPicked(n); } }} /></section>
    ${on ? html`<div ref=${pair}><${Pair} key=${`${on.name}|${it.with}`} ...${{ name, signature, on, to: it.with || PROJECT, best, going, send, terms, toRun, compare, undone: () => setPicked("") }}
      fitted=${going && fit.specification === on.name} fit=${() => run({ name, specification: on.name === PROJECT ? "" : on.name })} write=${() => setOpen({ write: on.name })} /></div>` : null}`;
}

function None({ model, add }) {
  return html`<section class="card" aria-label="The specifications"><h2>Try another way to write ${model}</h2>
    <p>A specification is a copy of the model with other terms or nests. It is fitted to the same survey, so that you can see which one explains better what people chose. Your project stays as it is until you write one to it.</p>
    <div class="sp-go"><button class="btn strong" onClick=${add}>+ Another specification</button></div></section>`;
}

// ---------------------------------------------------------------------- the list
function List({ all, to, on, best, late, pick }) {
  const at = all.find((x) => x.name === to), bic = (x) => x.side && x.side.bic !== null && x.same_choices ? x.side.bic : null, base = at ? bic(at) : null;
  const gain = (x) => base === null || bic(x) === null ? null : base - bic(x);
  const most = Math.max(...all.map((x) => Math.abs(gain(x) || 0)), 1), sorted = [...all].sort((a, b) => (bic(a) === null) - (bic(b) === null) || (bic(a) || 0) - (bic(b) || 0));
  const row = (x) => {
    const g = gain(x), t = x.test, width = `${50 * Math.abs(g || 0) / most}%`, says = x.error ? "Its files do not read" : STATES[x.state];
    return html`<tr key=${x.name} class=${on && on.name === x.name ? "on" : ""} onClick=${() => x.name !== to && pick(x.name)}>
      <td><button class="sp-name" disabled=${x.name === to} aria-pressed=${on && on.name === x.name ? "true" : "false"}>${soft(plainly(x.name))}</button>${x.in_project && x.name !== PROJECT ? html`<span class="chip">in the project</span>` : null}${x.name === best ? html`<span class="chip good" title="It has the lowest BIC">lowest BIC</span>` : null}
        <small>${x.name === PROJECT ? "The project's model" : x.description}</small>${says ? html`<small class="sp-care">${first(says)}</small>` : null}</td>
      <td class="r sp-wide">${x.side ? x.side.fitted : ""}</td><td class="r sp-wide">${x.side ? signed(x.side.log_likelihood) : ""}</td>
      <td class="sp-bar sp-wide" aria-hidden="true">${x.side && base !== null ? html`<span>${g ? html`<i class=${g > 0 ? "up" : "down"} style=${{ width }}></i>` : null}</span>` : null}</td>
      <td class="r">${g === null || x.name === to ? "" : group(Math.abs(g), 1)}<small>${!g || x.name === to ? "" : g > 0 ? "better" : "worse"}</small></td>
      <td>${x.name === to ? html`<span class="mut">compared with</span>` : !x.side ? "" : !x.same_choices ? html`<span class="mut">other choices</span>` : t ? html`<span class=${t.tone}>${t.word}</span>${t.chance === null || t.word === "The same" ? null : html`<small>by chance: ${chance(t.chance)}</small>`}` : ""}</td></tr>`;
  };
  return html`<table class=${`sp-list${late ? " late" : ""}`}><thead><tr><th>Click one to see what it says</th><th class="r sp-wide">fitted</th><th class="r sp-wide">log-likelihood</th><th class="sp-wide"></th><th class="r" title="BIC: twice the log-likelihood, with a charge for each coefficient that is fitted">BIC</th><th title="By chance: how often a survey of other people would show as large a difference between two that are as good">test</th></tr></thead>
    <tbody>${sorted.map(row)}</tbody></table>
    ${all.some((x) => x.test && x.test.tone && gain(x) && (gain(x) > 0) !== (x.test.tone === "better")) ? html`<p class="mut sm">The two can disagree: BIC charges each coefficient that is fitted, and the test asks only whether chance alone could make the difference.</p>` : null}`;
}

// ---------------------------------------------------------------------- one more
function Another({ it, send, cancel, made }) {
  const names = it.specifications.map((x) => x.name);
  const [named, setNamed] = useState(""), [says, setSays] = useState(""), [like, setLike] = useState(PROJECT), [models, setModels] = useState([it.models[0].name]), [busy, setBusy] = useState(false);
  const box = useRef(null);
  useEffect(() => { box.current.focus(); }, []);
  const make = async () => {
    setBusy(true);
    const done = await send("specify", { specification: named.trim(), description: says.trim(), like, models: like === PROJECT ? models : [] });
    setBusy(false);
    if (done) made(named.trim());
  };
  const taken = names.includes(named.trim());
  return html`<div class="cs-card sp-new" role="group" aria-label="Another specification"><h3>Another specification</h3>
    <div class="cs-rows"><label><span>Name</span><input ref=${box} class="cbox wide mono" value=${named} placeholder="car_nest" onInput=${(e) => setNamed(e.target.value)} /></label>
      <label><span>What it is<small>In one line.</small></span><input class="cbox wide" value=${says} placeholder="The ways by car in a nest" onInput=${(e) => setSays(e.target.value)} /></label>
      <label><span>Starts as a copy of</span><select value=${like} onChange=${(e) => setLike(e.target.value)}><option value=${PROJECT}>the project's model</option>${it.specifications.filter((x) => x.name !== PROJECT && !x.error).map((x) => html`<option value=${x.name}>${x.name}</option>`)}</select></label></div>
    ${it.models.length > 1 && like === PROJECT ? html`<p>The models that it writes in another way:</p>${it.models.map((m) => html`<label class="sp-tick"><input type="checkbox" checked=${models.includes(m.name)} onChange=${(e) => setModels(e.target.checked ? [...models, m.name] : models.filter((x) => x !== m.name))} /> ${m.said}</label>`)}` : null}
    <div class="sp-go"><button class="btn strong" disabled=${busy || !named.trim() || taken || !models.length} onClick=${make}>Make it</button><button class="btn" onClick=${cancel}>Cancel</button>
      <span class="mut sm">${taken ? "There is one of that name." : "Then change its terms, and fit it."}</span></div></div>`;
}

// ---------------------------------------------------------------------- one of them, beside the one that all are compared with
function Pair({ name, signature, on, to, best, going, fitted, fit, send, terms, toRun, compare, write, undone }) {
  const [asks, setAsks] = useState("");  // "try" or "delete"
  const got = useAsked(`${signature} ${to} ${on.name}`, () => ask("pair", { name, first: to, second: on.name }));
  const it = got.said, own = on.name !== PROJECT, ready = own && on.state === "fitted" && !on.in_project && !on.error;
  const same = !it || !it.differs.length, fresh = on.state === "none";  // nothing is changed in it yet
  const needs = !on.error && (on.state === "none" || on.state === "changed" || on.state === "unsettled");
  return html`<section class=${`card sp-pair${got.late ? " late" : ""}`} aria-label="Beside each other"><div class="sp-head"><h2>${own ? code(on.name) : "The project's model"} beside ${called(to)}</h2></div>
    ${own ? html`<${Box} data-words class="cs-say" aria-label="What it is" placeholder="What it is, in one line" value=${on.description} save=${(v) => send("describe", { specification: on.name, description: v })} />` : null}
    ${on.error ? html`<div class="fit bad"><b>Its files do not read.</b> ${on.error}</div>` : null}
    ${on.state === "changed" ? html`<div class="fit plain">It has changed since its last fit, so what is below is of what it was. Fit it again to see what that does.</div>` : on.state === "unsettled" ? html`<div class="fit care">The search for the best values did not end, so there is nothing to compare.</div>` : null}
    ${it ? html`${it.compared.map((c) => html`<${Verdict} c=${c} many=${it.compared.length > 1} first=${to} second=${on.name} />`)}${it.same.length ? html`<p class="mut sm">Both write ${it.same.join(" and ").toLowerCase()} in the same way, so ${it.same.length > 1 ? "they are" : "it is"} left out here.</p>` : null}` : html`<p class="mut">${got.error || "Comparing them…"}</p>`}
    <div class="sp-go">${on.steps.map((s) => html`<button class=${`btn${fresh && same ? " strong" : ""}`} onClick=${() => terms(on.name, s.id)}>${on.steps.length > 1 ? `Change ${s.said.toLowerCase()}` : "Change its terms"}</button>`)}
      ${needs ? html`<button class=${`btn${fresh && same && own ? "" : " strong"}`} disabled=${going} onClick=${fit}>${fitted ? "Fitting…" : on.state === "none" ? "Fit it" : "Fit it again"}</button>` : null}
      ${ready ? html`<button class="btn" aria-expanded=${asks === "try" ? "true" : "false"} onClick=${() => setAsks(asks === "try" ? "" : "try")}>Try it in a run</button><button class=${`btn${on.test && on.test.tone === "better" ? " strong" : ""}`} onClick=${write}>Write it to the project…</button>` : null}
      ${on.run ? html`<button class="link" onClick=${() => compare({ base: on.run.base, places: [on.run.name] })}>See what its run changes</button>` : null}
      ${own ? html`<button class="link right" onClick=${() => setAsks(asks === "delete" ? "" : "delete")}>Delete</button>` : null}</div>
    ${asks === "try" ? html`<${Try} name=${name} one=${on.name} toRun=${toRun} close=${() => setAsks("")} />` : null}
    ${asks === "delete" ? html`<div class="notice" role="alert"><span>The files of <span class="mono">${on.name}</span> are deleted.${on.in_project ? " The project keeps the model: it has a copy." : ""}</span>
      <button class="btn" onClick=${async () => { if (await send("unspecify", { specification: on.name })) undone(); }}>Delete it</button><button class="btn" onClick=${() => setAsks("")}>Keep it</button></div>` : null}
    ${it ? html`<h3>What differs</h3><${Differs} list=${it.differs} />
      ${it.rows.length ? html`<${Numbers} rows=${it.rows} names=${[to, on.name]} many=${new Set(it.rows.map((r) => r.model)).size > 1} />` : null}` : null}</section>
    ${it ? it.shares.map((s) => html`<div class="es-found"><${Shares} s=${{ ...s, rows: s.rows.map((r) => ({ ...r, now: r.first, fitted: r.second })) }} names=${[to, on.name].map(plainly)} /></div>`) : null}
    ${own && it && it.rows.length ? html`<p class="mut sm">All that its fit found, and what stayed as it was and why, is in <span class="mono">runs/${name}/specifications/${on.name}/report.md</span>.</p>` : null}`;
}

function Verdict({ c, many, first: a, second: b }) {
  const about = many ? html`<b>${first(c.models.join(" and ").replace(/_/g, " "))}: </b>` : null;
  if (c.why) return html`<div class="fit care">${about}<b>These two can't be compared.</b> ${first(c.why)}.</div>`;
  const how = c.test === "ratio" ? `One is a special case of the other, so this is a likelihood ratio test: ${group(c.value, 1)} for ${plural(c.extra, "coefficient")}.` :
    c.test === "closeness" ? `Neither is a special case of the other, so this is Vuong's test, with the choices of a household taken together: z = ${signed(c.value)}.` : "";
  const row = (words, key, d) => html`<tr><td>${words}</td>${[c.first, c.second].map((s) => html`<td class="r">${s[key] === null ? "" : signed(s[key], d)}</td>`)}</tr>`;
  return html`<p>${about}${c.tone ? html`<span class=${c.tone}>${c.word}.</span> ` : null}${[a, b].some((n) => n !== PROJECT && c.said.startsWith(n)) ? c.said : first(c.said)}.</p>
    <table class="sp-num sp-sides"><thead><tr><th>${group(c.choices)} choices of ${group(c.households)} households</th><th class="r">${soft(plainly(a))}</th><th class="r">${soft(plainly(b))}</th></tr></thead>
      <tbody>${row("Coefficients that are fitted", "fitted", 0)}${row("Log-likelihood (nearer 0 is better)", "log_likelihood", 1)}${c.weighted ? null : row("BIC (lower is better)", "bic", 1)}</tbody></table>
    ${how ? html`<p class="mut sm">${how}</p>` : null}`;
}

export function Differs({ list }) {
  if (!list.length) return html`<p class="mut">Nothing yet: their terms, nests and attributes are the same.</p>`;
  const line = (d, text, cls, sign) => text === null ? null : html`<li class=${cls}>${sign} ${d.kind === "term" ? null : html`<b>${soft(d.name)}:</b> `}${soft(text)}</li>`;
  return html`<ul class="sp-diff">${list.map((d) => d.kind === "file" ? html`<li>${soft(d.file)} does not read</li>` : html`${line(d, d.was, "out", MINUS)}${line(d, d.now, "in", "+")}`)}</ul>`;
}

function Numbers({ rows, names, many }) {
  const [all, setAll] = useState(false);
  const told = rows.filter((r) => [r.first, r.second].some((s) => s && s.fitted) || !r.first || !r.second), shown = all || told.length <= LONG + 2 ? told : told.slice(0, LONG), same = rows.length - told.length;
  const cell = (s) => !s ? html`<span class="mut">not in it</span>` : !s.fitted ? html`${said(s.value)} <small>${s.why ? `stays: ${s.why}` : "stays"}</small>` :
    html`${said(s.value)} <small>${s.error === null ? "" : `±${said(SURE * s.error)}`}</small>${s.turned ? html` <span class="chip bad" title="It started on the other side of 0">sign turned</span>` : null}`;
  return html`<h3>Their coefficients</h3><p class="mut sm">Those that differ most come first. ± holds the value 95 times of 100, by the chance of who was asked.</p>
    <div class="es-wide"><table class="sp-num"><thead><tr><th></th>${names.map((n) => html`<th class="r">${soft(plainly(n))}</th>`)}</tr></thead>
      <tbody>${shown.map((r, i) => html`${many && r.model !== (shown[i - 1] || {}).model ? html`<tr class="es-of"><th colspan="3" scope="colgroup"><b>${first(r.model.replace(/_/g, " "))}</b></th></tr>` : null}<tr><td title=${r.name}>${soft(first(r.said))}</td><td class="r">${cell(r.first)}</td><td class="r">${cell(r.second)}</td></tr>`)}</tbody></table></div>
    ${shown.length < told.length ? html`<button class="link" onClick=${() => setAll(true)}>Show the other ${told.length - shown.length}</button>` : null}
    ${same ? html`<p class="mut sm">${plural(same, "coefficient")} ${same === 1 ? "stays" : "stay"} as ${same === 1 ? "it was" : "they were"} in both.</p>` : null}`;
}

// ---------------------------------------------------------------------- a run with it, which changes nothing in the project
function Try({ name, one, toRun, close }) {
  const [sample, setSample] = useState(""), [busy, setBusy] = useState(false), [error, setError] = useState(null);
  const body = { tries: { estimation: name, specification: one }, sample: sample.trim() };
  const plan = useAsked(JSON.stringify(body), () => api("run", { ...body, dry: true })), would = plan.said;
  const start = async () => {
    setBusy(true);
    try { await api("run", { ...body, replace: would.way }); toRun(); } catch (e) { setError(String(e.message || e)); setBusy(false); }
  };
  const wrong = error || plan.error, off = busy || !would || Boolean(wrong), press = useStart(body, !plan.late, off, start);
  return html`<div class="cs-card sp-new" role="group" aria-label="Try it in a run"><p>The model runs with ${code(one)} in place of the project's own, and the project stays as it is.${would && would.saves.base ? " It has no run of its own yet to compare with, so that goes first." : ""}</p>
    <div class="cs-rows"><label><span>Households<small>A number, or a share such as 10%. Take as many as the project's own run has.</small></span><input class="cbox mono" value=${sample} placeholder="as the project says" onInput=${(e) => { setSample(e.target.value); setError(null); }} /></label></div>
    ${wrong ? html`<p class="cs-why" role="alert">${wrong}</p>` : would && would.way.length ? html`<p class="mut sm">It takes the place of the run saved in <span class="mono">${would.way.map((w) => `runs/${w}`).join(", ")}</span>.</p>` : null}
    <div class="sp-go"><button class="btn strong" disabled=${off} onClick=${press}>${would && would.runs > 1 ? `Start ${would.runs} runs` : "Start the run"}</button><button class="btn" onClick=${close}>Cancel</button></div></div>`;
}

// ---------------------------------------------------------------------- writing one to the project
function Write({ name, one, signature, order, done, cancel }) {
  const [way, setWay] = useState("replace"), [named, setNamed] = useState(null), [busy, setBusy] = useState(false);
  const got = useAsked(`${signature} ${one}`, () => ask("ahead", { name, specification: one }));
  const it = got.said, top = useRef(null);
  useEffect(() => { top.current.scrollIntoView({ block: "start" }); }, [Boolean(it)]);  // and when it has grown
  const node = (words, cls) => html`<span class=${`sp-node ${cls}`}>${soft(words)}</span>`, kid = (...x) => html`<span class="kid">${x}</span>`;
  const radio = (id, title, says, tree, end) => html`<button class="sp-way" role="radio" aria-checked=${way === id ? "true" : "false"} onClick=${() => setWay(id)}><h3>${title}</h3><span>${says}</span><span class="sp-tree">${tree}</span><span class="mut sm">${end}</span></button>`;
  const scenario = named === null ? it ? it.keep.name : "" : named, replaces = way === "replace";
  const write = async () => {
    setBusy(true);
    const out = await order(replaces ? { op: "replace", specification: one } : { op: "keep", specification: one, scenario: scenario.trim() });
    setBusy(false);
    if (out) done({ one, way, scenario: out.scenario, kept: out.kept, after: out.after });
  };
  const off = busy || !it || replaces && Boolean(it.replace.error) || !replaces && !scenario.trim();
  const press = useStart([one, way, scenario], !got.late, off, write);  // the files of a fit that just ended have this asked again
  return html`<section class="card" ref=${top} aria-label="Write it to the project"><h2>Write ${code(one)} to the project</h2>
    <div class="sp-ways" role="radiogroup" aria-label="How">
      ${radio("replace", "Replace the project's model", "Every run uses it from now on.",
        html`<span>${node("project", "new")} the new model</span>${kid(node("your scenarios", "new"), " the new model")}`, "A scenario beside the project shows what the policy does, and nothing else.")}
      ${radio("keep", "Keep it as a scenario", "The project keeps its model, and the new one stands beside it.",
        html`<span>${node("project", "old")} the old model</span>${kid(node("your scenarios", "old"), " the old model")}${kid(node(scenario || one, "new"), " the new model")}`, "Good for a second opinion. To try a policy on it, start that scenario from this one.")}</div>
    ${!it ? html`<p class="mut">${got.error || "Working out what that writes…"}</p>` : replaces ? it.replace.error ? html`<div class="fit bad" role="alert"><b>It can't take the model's place yet.</b> ${it.replace.error}</div>` : html`
        <h3>What is written</h3><${Lines} of=${it.replace.lines} /><h3>What to do after it</h3><${Lines} of=${toDo(it.replace.after)} />
        <p class="mut sm">Nothing of this is started for you.</p>` : html`
        <div class="cs-rows"><label><span>The scenario's name</span><input class="cbox mono" value=${scenario} onInput=${(e) => setNamed(e.target.value)} /></label></div>
        <div class="fit care"><b>Compare a policy only with a run on the same model.</b> Beside a run of the project, a policy on this model shows the change of the model too. So start the scenarios of those policies from <span class="mono">${scenario || one}</span>, and compare them with its run.</div>
        <h3>What is written</h3><${Lines} of=${it.keep.files.map((f) => f.replace(new RegExp(`^scenarios/${it.keep.name}(?=[./_])`), `scenarios/${scenario}`))} />`}
    <div class="sp-go"><button class="btn strong" disabled=${off} onClick=${press}>${replaces ? "Replace the model" : "Make the scenario"}</button><button class="btn" onClick=${cancel}>Cancel</button><span class="mut sm">One Undo takes all of it back.</span></div></section>`;
}

const toDo = (after) => [...after.map(first), "Run the project again: its saved runs are of the model that it had."];
const Lines = ({ of }) => html`<ul class="sp-after">${of.map((l) => html`<li>${soft(l)}</li>`)}</ul>`;

function Written({ it, can, undo, close }) {
  const top = useRef(null);
  useEffect(() => { top.current.scrollIntoView({ block: "center" }); }, []);
  return html`<section class="card sp-written" ref=${top} role="status" aria-label="Written">${it.way === "replace" ? html`<p class="sp-lead">${code(it.one)} is the project's model now</p>
      <p>The model that it had is in the list as ${code(it.kept)}.</p><h3>What to do now</h3><${Lines} of=${toDo(it.after)} />` :
    html`<p class="sp-lead">The scenario ${code(it.scenario)} has it now</p><p>The project keeps its model. To try a policy on the new one, start its scenario from ${code(it.scenario)}, and compare the two.</p>`}
    <div class="sp-go">${can ? html`<button class="btn" onClick=${undo}>Undo</button>` : null}<button class="link" onClick=${close}>Close</button></div></section>`;
}
