// The Compare screen: saved runs beside a base, for everyone or for one part of the population. The runs and the decisions
// are on the left; the filters (compare-filters.js), the headline figures and a panel for each decision
// (compare-panels.js) on the right. What is asked stands in the address, so a reload and the back button show the same.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, first, plural, soft, stageName } from "./common.js";
import { Who } from "./compare-filters.js";
import { largest, Mark } from "./compare-numbers.js";
import { byChange, Heads, Legend, Panel, Tip } from "./compare-panels.js";
import { put, readHash, start, take, VIEWS, withSlots, writeHash } from "./compare-state.js";
import { Table } from "./runs.js";

const PAGE = Math.random().toString(36).slice(2);  // this page, so that the server can drop its older questions

// ---------------------------------------------------------------------- the screen
export function CompareScreen({ hash, signature }) {
  const state = readHash(hash);
  const [runs, setRuns] = useState(null);
  const [answer, setAnswer] = useState(null);  // {key, view}: the last answer, and the question it is to
  const [error, setError] = useState(null);  // {key, text}
  const [again, setAgain] = useState(0);  // a question asked again, after a segment was saved
  const [saving, setSaving] = useState(false);
  const asked = useRef(0);
  const charts = useRef(null);  // where the charts start, above the bar that stays in view
  const was = useRef("");
  const go = (what) => { location.hash = writeHash({ ...state, ...what }); };
  const list = () => api("dashboard/runs").then((d) => setRuns(d.runs), (e) => { setRuns((r) => r || []); setError({ key: null, text: String(e.message || e) }); });

  useEffect(() => {  // the runs, and again when the person comes back to the page
    list();
    const on = () => { if (!document.hidden) list(); };
    document.addEventListener("visibilitychange", on);
    return () => document.removeEventListener("visibilitychange", on);
  }, []);
  useEffect(() => {  // the first time there is nothing in the address: show what is most likely wanted
    if (runs && runs.length && !state.base) location.replace(writeHash({ ...state, ...start(runs) }));
  }, [runs, hash]);

  const known = new Set((runs || []).map((r) => r.name));
  const picked = state.places.filter((r) => r && r !== state.base);
  const here = picked.filter((r) => known.has(r));
  const gone = runs ? [state.base, ...picked].filter((r) => r && !known.has(r)) : [];
  const ready = runs && known.has(state.base);
  const key = JSON.stringify([state.base, here, state.filters, state.anyway]);
  useEffect(() => {  // the last click wins: an answer to an older question is dropped here, or not worked out at all
    if (!ready) return;
    const n = ++asked.current;
    const q = new URLSearchParams({ base: state.base, runs: here.join(","), filters: JSON.stringify(state.filters), anyway: state.anyway.join(","), page: PAGE, asked: n });
    api(`dashboard?${q}`).then((view) => {
      if (n !== asked.current || view.superseded) return;
      setAnswer({ key, view });
      setError(null);
    }, (e) => {
      if (n !== asked.current) return;
      setError({ key, text: String(e.message || e) });
      list();  // a run may be gone since
    });
  }, [ready, key, again, signature]);

  useEffect(() => {  // a decision that opens is shown from its top; closing it goes back to where it stands among the others
    const before = was.current;
    was.current = state.open;
    if (before === state.open || !charts.current) return;
    const to = state.open ? charts.current : document.getElementById(`panel-${before}`) || charts.current;
    const main = charts.current.closest(".main");
    const under = state.open ? 0 : charts.current.nextElementSibling.offsetHeight + 12;
    main.scrollTop += to.getBoundingClientRect().top - main.getBoundingClientRect().top - under;
  }, [state.open]);

  if (!runs) return html`<div class="cols compare"><main class="main" aria-busy="true"><p class="mut">Looking for saved runs…</p></main></div>`;
  if (!runs.length) return html`<div class="cols compare"><main class="main"><${NoRuns} error=${error} /></main></div>`;

  const fresh = !!answer && answer.key === key;
  const failed = error && (error.key === key || error.key === null) ? error.text : null;
  const view = answer && answer.view;
  const columns = view ? withSlots(view.columns, state.places) : [];
  const taken = new Set(columns.filter((c) => c.name !== c.run && state.places.includes(c.run)).map((c) => c.slot));  // by a study's scenarios
  const toggle = (name) => go(state.places.includes(name) ? { places: take(state.places, name) } : { places: put(state.places, name, taken) });
  const rebase = (name) => {  // the base goes where the new one was picked, so that the two change places
    const places = take(state.places, name);
    go({ base: name, places: state.places.includes(name) && known.has(state.base) ? put(places, state.base, taken) : places, open: state.open });
  };
  const open = (name) => go({ open: name });
  const some = Object.keys(state.filters).length > 0;
  const wait = !fresh && !failed && ready;
  return html`<div class="cols compare">
    <aside class="rail" aria-label="Runs and decisions">
      <${Runs} runs=${runs} state=${state} view=${fresh ? view : null} columns=${columns} gone=${gone} toggle=${toggle} rebase=${rebase}
        anyway=${(name) => go({ anyway: [...state.anyway, name] })} drop=${(name) => go({ places: take(state.places, name) })} />
      ${view && view.panels.length ? html`<${Decisions} panels=${view.panels} columns=${columns} current=${state.open} open=${open} faded=${!fresh} />` : null}
    </aside>
    <main class="main" aria-busy=${wait}>
      <${Title} state=${state} view=${fresh ? view : null} columns=${columns} here=${here} some=${some} askSave=${() => setSaving(true)} />
      ${fresh && Object.keys(view.warned).length ? html`<div class="cwarned" role="note">${Object.entries(view.warned).map(([name, why]) => html`<p key=${name}><span class="mono">${name}</span>${state.anyway.includes(name) ? " is shown all the same. " : ": "}${ticked(sentence(why, [...known]))}
        ${name === state.base ? null : html` <button class="link" onClick=${() => go({ places: take(state.places, name) })} aria-label=${`Leave ${name} out`}>Leave it out</button>`}</p>`)}</div>` : null}
      ${view ? html`<${Who} run=${state.base} levels=${view.levels} columns=${columns} filters=${state.filters} segments=${view.segments} fresh=${fresh}
        setFilters=${(filters) => { setSaving(false); go({ filters }); }} saving=${saving} setSaving=${setSaving} onSaved=${() => { setSaving(false); setAgain((n) => n + 1); }} />` : null}
      ${!ready ? html`<section class="ccard cstate"><h2>${state.base} is gone</h2><p class="mut">There is no saved run of this name any more. Pick another base on the left.</p></section>` : null}
      ${failed ? html`<section class="ccard cstate" role="alert"><h2>This can't be worked out</h2><p class="error">${sentence(failed, [...known])}</p>
        <div class="row-gap">${some ? html`<button class="btn" onClick=${() => go({ filters: {} })}>Clear filters</button>` : null}<button class="btn" onClick=${() => { setError(null); setAgain((n) => n + 1); }}>Try again</button></div></section>` : null}
      ${wait ? html`<${Waiting} first=${!view} />` : null}
      ${view && !failed && ready ? html`<div class=${fresh ? "cresult" : "cresult cdim"} inert=${!fresh}>
        <${Results} view=${view} columns=${columns} state=${state} go=${go} open=${open} charts=${charts} runs=${runs} />
        ${columns.length ? html`<${Beside} key=${state.base} base=${state.base} columns=${columns} anyway=${state.anyway} filtered=${some} />` : null}</div>` : null}
    </main>
    <${Tip} />
  </div>`;
}

// what the server says, as a sentence; the name of a run or of a file at its start stays as it is
const sentence = (text, names = []) => {
  const t = text.trim();
  const named = /^\S+[/._]\w/.test(t) || names.some((n) => t.startsWith(n) && !/\w/.test(t[n.length] || " "));
  return (named ? t : first(t)) + (/[.!?]$/.test(t) ? "" : ".");
};

// a sentence with its `commands` set as such
const ticked = (text) => text.split("`").map((part, i) => i % 2 ? html`<span class="mono">${part}</span>` : part);

// ---------------------------------------------------------------------- what is beside what, and the command that prints it
function Title({ state, view, columns, here, some, askSave }) {
  const [copied, setCopied] = useState(false);
  const [saved, setSaved] = useState(null);
  const names = view ? [...new Set(columns.map((c) => c.run))] : here;
  useEffect(() => { setSaved(null); setCopied(false); }, [view]);
  const copy = async () => {
    try { await navigator.clipboard.writeText(view.command); setCopied(true); } catch (e) { setCopied(false); }
  };
  const save = async () => {
    setSaved({ text: "Saving…" });
    try {
      const out = await api("dashboard/save", { base: state.base, runs: [...new Set(columns.map((c) => c.run))], segment: view.segment, anyway: state.anyway });
      setSaved({ text: `Saved to ${out.saved.join(", ")}` });
    } catch (e) { setSaved({ text: String(e.message || e), bad: true }); }
  };
  const unnamed = view && some && !view.segment;
  return html`<header class="ctitle">
    <div><h1>${!names.length ? html`${state.base} <span>on its own</span>` : html`${names.length < 3 ? names.join(" and ") : `${names.length} runs`} <span>beside</span> ${state.base}`}${view && view.segment ? html` <span>for</span> ${view.segment}` : null}</h1>
      ${unnamed ? html`<p class="sm cwarn">These filters have no name yet. <button class="link" onClick=${askSave}>Save these filters as a segment</button> to use them on the command line.</p>`
        : view && view.command ? html`<p class="mut sm ccommand"><span>The same numbers on the command line: <span class="mono">${view.command}</span></span>
          <button class="link sm" onClick=${copy}>${copied ? "Copied" : "Copy"}</button></p>` : null}
      ${saved ? html`<p class=${`sm ${saved.bad ? "error" : "csaved"}`} role="status">${saved.text}</p>` : null}</div>
    <button class="btn" disabled=${!view || !columns.length || unnamed} title=${unnamed ? "Save the filters as a segment first" : null} onClick=${save}>Save these tables</button>
  </header>`;
}

// ---------------------------------------------------------------------- the runs, on the left
function Runs({ runs, state, view, columns, gone, toggle, rebase, anyway, drop }) {
  const slot = (name) => { const c = columns.find((x) => x.name === name); return state.places.includes(name) ? state.places.indexOf(name) : c ? c.slot : null; };
  const bases = runs.filter((r) => r.kind !== "study");
  const names = runs.map((r) => r.name);
  const why = (of, name) => view && view[of] && view[of][name];
  return html`<section class="cruns" aria-label="Runs">
    <h2>Runs</h2>
    <label class="cbase-pick"><span>Compared with</span><select class="mono" value=${state.base} onChange=${(e) => rebase(e.target.value)}>
      ${gone.includes(state.base) ? html`<option value=${state.base}>${state.base} (gone)</option>` : null}
      ${bases.map((r) => html`<option value=${r.name}>${r.name}</option>`)}</select></label>
    ${runs.length < 2 ? null : html`<div class="crunlist">${runs.filter((r) => r.name !== state.base).map((r) => {
      const on = state.places.includes(r.name);
      const parts = on ? columns.filter((c) => c.run === r.name && c.name !== r.name) : [];
      return html`<div key=${r.name}><label class="crun"><input type="checkbox" checked=${on} onChange=${() => toggle(r.name)} />
          ${on ? html`<${Mark} slot=${slot(r.name)} />` : html`<span class="cmark"></span>`}<span><span class="mono">${soft(r.name)}</span><br /><span class="mut csmall">${r.kind === "study" ? "a study: " : ""}${r.about}</span></span></label>
        ${parts.map((c) => html`<p class="cpart"><${Mark} slot=${c.slot} /><span class="mono">${soft(c.scenario || c.name)}</span></p>`)}
        ${on && why("refused", r.name) ? html`<div class="crefused" role="note"><p>${ticked(sentence(why("refused", r.name), names))}</p><button class="btn" onClick=${() => anyway(r.name)}>Compare anyway</button></div>` : null}
        ${on && why("cannot", r.name) ? html`<div class="ccannot" role="note"><p>${ticked(sentence(why("cannot", r.name), names))}</p></div>` : null}</div>`;
    })}</div>`}
    ${gone.filter((n) => n !== state.base).map((n) => html`<div class="ccannot" role="note"><p><span class="mono">${n}</span> is gone: there is no saved run of this name any more.</p><button class="btn" onClick=${() => drop(n)}>Take it off the list</button></div>`)}
  </section>`;
}

function Decisions({ panels, columns, current, open, faded }) {
  const stages = [];
  panels.forEach((p, i) => {
    const title = p.step === null ? "Summaries" : stageName(p.stage);
    const last = stages[stages.length - 1];
    if (last && last.title === title) last.items.push([p, i]); else stages.push({ title, items: [[p, i]] });
  });
  const any = columns.length > 0 && panels.some((p) => largest(p, columns));
  return html`<nav class=${`cdecisions${faded ? " cdim" : ""}`} aria-label="Decisions">
    <h2>Decisions</h2>
    <p class="mut csmall">${!columns.length ? "In run order. A click opens one." : any ? "In run order, each with its largest clear change." : "In run order. No change is clear yet."}</p>
    ${stages.map((s) => html`<div class="stage">${s.title}</div>${s.items.map(([p, i]) => {
      const big = columns.length ? largest(p, columns) : null;
      return html`<button key=${p.name} class="step" aria-current=${p.name === current ? "true" : "false"} title=${big ? `${big.column.name}: ${big.label}` : null} onClick=${() => open(p.name)}>
        <span class="sn">${i + 1}</span><span class="cstep">${soft(p.name)}</span>${big ? html`<${Mark} slot=${big.column.slot} size=${9} /><span class="cnum">${big.text}</span>` : null}</button>`;
    })}`)}
  </nav>`;
}

// ---------------------------------------------------------------------- the numbers
function Results({ view, columns, state, go, open, charts, runs }) {
  const alone = !columns.length;
  const top = view.levels.find((l) => !l.parent);
  const nobody = view.levels.length > 0 && view.levels.every((l) => l.kept === 0) || top && top.kept === 0;
  const refused = Object.keys(view.refused).length + Object.keys(view.cannot).length;
  if (nobody) return html`<section class="ccard cstate"><h2>Nobody is left</h2><p class="mut">No row of ${view.base} passes all these filters. Take one away, or start again.</p>
    <button class="btn strong" onClick=${() => go({ filters: {} })}>Clear filters</button></section>`;
  const shows = alone && state.view === "change" ? "values" : state.view;
  const one = state.open ? view.panels.find((p) => p.name === state.open) : null;
  const panels = one ? [one] : state.order === "moved" ? byChange(view.panels, columns) : view.panels;
  const left = Object.entries(view.left_out);
  return html`${alone ? html`<section class="ccard cstate"><${Alone} base=${view.base} runs=${runs} refused=${refused} /></section>` : null}
    <${Heads} heads=${view.heads} columns=${columns} base=${view.base} />
    <div ref=${charts}></div>
    <div class="cbarrow">
      <div class="cviews" role="group" aria-label="What the charts show">${Object.entries(VIEWS).map(([k, name]) => html`<button aria-pressed=${shows === k} disabled=${alone && k === "change"} onClick=${() => go({ view: k })}>${name}</button>`)}</div>
      ${one ? html`<button class="btn" onClick=${() => go({ open: "" })}>Every decision</button>` : html`<label class="mut sm">Order <select value=${state.order} disabled=${alone} onChange=${(e) => go({ order: e.target.value })}>
        <option value="run">Run order</option><option value="moved">Biggest clear change</option></select></label>`}
      <${Legend} columns=${columns} base=${view.base} view=${shows} open=${!!one} />
    </div>
    <section class=${one ? "cpanels one" : "cpanels"} aria-label="Decisions">${panels.map((p) => html`<${Panel} key=${p.name + (one ? "|open" : "")} panel=${p} columns=${columns} base=${view.base} view=${shows} open=${!!one} onOpen=${() => open(p.name)} />`)}</section>
    ${!one && left.length ? html`<p class="mut sm">Without a panel: ${left.map(([name, why], i) => html`${i ? "; " : ""}<span class="mono">${name}</span>, as ${why}`)}.</p>` : null}`;
}

function Alone({ base, runs, refused }) {
  const others = runs.length > 1;
  const [scenarios, setScenarios] = useState([]);
  useEffect(() => { if (!others) api("runs").then((d) => setScenarios(d.scenarios), () => {}); }, [others]);
  if (others) return html`<h2>${refused ? "No other run is shown" : "Pick a run to compare"}</h2>
    <p class="mut">${refused ? "The list on the left says why." : "Tick one or more runs on the left. Each keeps its colour on every chart."} Below are ${base}'s own numbers.</p>`;
  return html`<h2>Only ${base} is here</h2>
    <p class="mut">To compare, make another run: ${scenarios.length ? html`the project has ${plural(scenarios.length, "scenario")} to run.` : html`put what changes in <span class="mono">scenarios/dearer.yaml</span> and run it.`}</p>
    <pre class="ccode">choicegraph run . --scenario ${scenarios[0] || "dearer"}</pre>
    <p class="mut">The Run screen does the same. Below are ${base}'s own numbers.</p>`;
}

function NoRuns({ error }) {
  return html`<section class="ccard cstate"><h2>No finished runs yet</h2>
    ${error ? html`<p class="error">${error.text}</p>` : null}
    <p class="mut">This screen puts saved runs beside each other. Make the first one here, or on the Run screen:</p>
    <pre class="ccode">choicegraph run . --name base</pre></section>`;
}

// while an answer is worked out: the first time, which run is being read
function Waiting({ first }) {
  const [now, setNow] = useState(null);
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const later = setTimeout(() => setSlow(true), 250);
    const timer = first && setInterval(() => api("dashboard/reading").then((d) => setNow(d.reading), () => {}), 400);
    return () => { clearTimeout(later); clearInterval(timer); };
  }, []);
  if (!slow) return null;
  return html`<section class=${first ? "ccard cstate cwait" : "cwait quick"} role="status">
    <p>${first ? now ? html`Reading <span class="mono">${now}</span>…` : "Working out the numbers…" : "Working out the new numbers…"}</p>
    ${first ? html`<p class="mut sm">A run is read whole the first time, which can take some seconds. After that a filter is quick.</p>` : null}
    <div class="ctrack" aria-hidden="true"><i class="going"></i></div>
  </section>`;
}

// ---------------------------------------------------------------------- what no filter reaches: roads, transit, trips in the matrices, time and memory
const TABLES = { roads: "Roads", transit: "Transit", trips: "Trips in the matrices", runs: "Time and memory" };

function Beside({ base, columns, anyway, filtered }) {
  const runs = [...new Set(columns.filter((c) => c.kind !== "study").map((c) => c.run))];
  const [open, setOpen] = useState(false);
  const [pick, setPick] = useState("");
  const [got, setGot] = useState({});  // run -> its tables, or {error}
  const run = runs.includes(pick) ? pick : runs[0];
  const forced = anyway.includes(run);
  const key = `${run}|${forced}`;
  useEffect(() => {
    if (!open || !run || got[key]) return;
    api(`dashboard/beside?base=${encodeURIComponent(base)}&run=${encodeURIComponent(run)}${forced ? "&anyway=1" : ""}`).then(
      (d) => setGot((g) => ({ ...g, [key]: d })), (e) => setGot((g) => ({ ...g, [key]: { error: String(e.message || e) } })));
  }, [open, key]);
  if (!runs.length) return null;
  const v = got[key];
  const out = v && v.left_out ? Object.entries(v.left_out).filter(([, n]) => n) : [];
  return html`<details class="ccard cbeside" open=${open} onToggle=${(e) => setOpen(e.currentTarget.open)}>
    <summary><h2>Roads, transit, time and memory</h2><span class="mut sm">For everyone. ${filtered ? "The filters above do not reach these." : "Filters do not reach these."}</span></summary>
    ${runs.length > 1 ? html`<div class="cviews" role="group" aria-label="Which run">${runs.map((r) => html`<button class="mono" aria-pressed=${r === run} onClick=${() => setPick(r)}>${r}</button>`)}</div>` : null}
    ${!open ? null : !v ? html`<p class="mut">Reading ${run} and ${base}. Adding up the trips in the matrices takes some seconds…</p>` : v.error || v.refused ? html`<p class="error">${sentence(v.error || v.refused, [run, base])}</p>` : html`
      ${v.told.length ? html`<div class="fit bad">${run} and ${base} were told different things, so not every change is the scenario's:<ul>${v.told.map((t) => html`<li>${t}</li>`)}</ul></div>` : null}
      ${out.length ? html`<div class="fit bad">Households that a run skipped are left out of both: ${out.map(([k, n]) => `${n} by ${k}`).join(", ")}.</div>` : null}
      ${Object.entries(v.tables).map(([k, t]) => html`<h3>${TABLES[k] || k}</h3><${Table} t=${t} changes=${true} />`)}`}
  </details>`;
}
