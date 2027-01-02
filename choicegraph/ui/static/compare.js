// The numbers of the Results screen (results.js): the list of decisions, a panel for each of them (compare-panels.js) under the headline
// figures, what no filter reaches, and what is said while there are no numbers to show.
import { html, useEffect, useState } from "./vendor/preact-htm.js";
import { api, sentence, soft, stageName } from "./common.js";
import { drawnWords, filtersSaid, largest, Mark, signed, whole } from "./compare-numbers.js";
import { byChange, Heads, Legend, Panel } from "./compare-panels.js";
import { Uncertain } from "./compare-spread.js";
import { VIEWS } from "./compare-state.js";
import { Table } from "./runs.js";

// What is of the whole run and of no single choice model, above the list of these. rows: [what, its name], with `overview` for all of them; current: the
// one that is open; changes: roads and transit -> {was, now, slot} of the run that changes it most; compared: whether they can have a change
export function WholeRun({ rows, current, changes, compared, go }) {
  const percent = ({ was, now }) => 100 * (now / was - 1);
  const told = { roads: "distance driven", transit: "boardings" }, those = compared.map((what) => told[what]);
  return html`<nav class="cdecisions cwhole" aria-label="Whole run"><h2>Whole run</h2>
    <p class="mut csmall">${those.length === 1 ? `Change in all ${those[0]}, over the day.` : those.length ? "Change in all distance driven and all boardings, over the day." : "What all the choice models give together."}</p>
    ${rows.map(([what, name]) => {
      const change = changes[what];
      return html`<button key=${what} class="step" aria-current=${what === current ? "true" : "false"} title=${told[what] ? `${change ? `${change.run}: ${told[what]}, ${signed(percent(change))}% over the whole day. ` : ""}Of everyone: filters do not reach it.` : null} onClick=${() => go(what)}>
        <span class="cstep">${name}</span>${change ? html`<${Mark} slot=${change.slot} size=${9} hollow=${true} /><span class="cnum">${signed(percent(change))}%</span>` : null}</button>`;
    })}</nav>`;
}

// the choice models and the summaries, the same whichever of them is open and however it is looked at
export function Decisions({ panels, columns, rank, order, current, open, faded, summary }) {
  const zones = panels.filter((p) => p.by_zone);
  const plain = panels.filter((p) => !p.by_zone);
  const place = new Map(plain.map((p, i) => [p, i + 1]));
  const sorted = order === "moved" && columns.length > 0;
  const [models, summaries] = [plain.filter((p) => p.step !== null), plain.filter((p) => p.step === null)].map((its) => sorted ? byChange(its, rank) : its);
  const stages = sorted && models.length ? [{ title: rank.title, items: models }] : [];
  if (!sorted) for (const p of models) {
    const title = stageName(p.stage), last = stages[stages.length - 1];
    if (last && last.title === title) last.items.push(p); else stages.push({ title, items: [p] });
  }
  const says_ = sorted ? "The biggest first" : "In run order";
  const any = columns.length > 0 && panels.some((p) => largest(p, rank));
  // the tables that changed though no change in them is named here: each says why itself, but for a change that is too small to say
  const changed = panels.filter((p) => rank.of.some((c) => (p.biggest[c.name] || {}).change));
  const unnamed = !changed.length ? "None of these changed." : changed.every((p) => p.few) ? "Only tables of fewer than 500 rows changed."
    : changed.every((p) => p.few || p.by_zone) ? "Only tables by zone, or of fewer than 500 rows, changed." : "No change is large enough to name.";
  const unsure = changed.some((p) => !p.few && !p.by_zone && rank.of.some((c) => { const big = p.biggest[c.name] || {}; return big.change && !big.clear; }));
  const study = rank.of.length > 0 && rank.of.every((c) => c.kind === "study");
  const says = !columns.length ? "In run order. A click opens one."
    : rank.own ? `${says_}, each with the farthest that the study's inputs move it.`
    : !rank.ranged ? any ? `${says_}, each with its largest change. A hollow mark could be chance.` : `In run order. ${unnamed}`
    : study ? any ? `${says_}, each with its largest change that goes ${drawnWords(rank.of[0]).same}.` : "In run order. No change goes the same way in every draw."
    : any ? `${says_}, each with its largest clear change.` : `In run order. ${unsure ? "No change is clear yet." : unnamed}`;
  const item = (p) => {
    const big = columns.length ? largest(p, rank) : null;
    return html`<button key=${p.name} class="step" aria-current=${p.name === current ? "true" : "false"} title=${big ? `${big.column.label}: ${big.label}, ${big.text}` : null} onClick=${() => open(p.name)}>
      <span class="sn">${place.get(p)}</span><span class="cstep">${soft(p.name)}</span>${big ? html`<${Mark} slot=${big.column.slot} size=${9} hollow=${!big.clear} /><span class="cnum">${big.text}</span>` : null}</button>`;
  };
  const more = summaries.length > 0 || zones.length > 0 || !!summary;
  return html`<nav class=${`cdecisions${faded ? " cdim" : ""}`} aria-label=${!models.length ? "Summaries" : more ? "Choice models and summaries" : "Choice models"}>
    ${models.length ? html`<h2>Choice models</h2><p class="mut csmall">${says}</p>` : null}
    ${stages.map((s) => html`<div class="stage">${s.title}</div>${s.items.map(item)}`)}
    ${more ? html`<h2 class="csums">Summaries</h2>` : null}${models.length || !summaries.length ? null : html`<p class="mut csmall">${says}</p>`}
    ${summaries.map(item)}
    ${zones.length ? html`<details class="czones" open=${zones.some((p) => p.name === current)}><summary class="stage">Tables by zone (${zones.length})</summary>${zones.map(item)}</details>` : null}
    ${summary ? html`<button class="link sm cnew" onClick=${() => summary("")}>+ New summary</button>` : null}
  </nav>`;
}

// ---------------------------------------------------------------------- the numbers
// groups: the runs that others stand beside, with their columns (compare-state.js)
export function Numbers({ view, ask, groups, columns, rank, base, state, go, open, charts, runs, clear, summary, runThese, toScenarios }) {
  const alone = !columns.length;
  const top = view.levels.find((l) => !l.parent);
  const nobody = view.levels.length > 0 && view.levels.every((l) => l.kept === 0) || top && top.kept === 0;
  const refused = Object.keys(view.refused).length + Object.keys(view.cannot).length;
  if (nobody) return html`<section class="ccard cstate"><h2>Nobody is left</h2><p class="mut">No row of ${base} passes all these filters. Take one away, or start again.</p>
    <button class="btn strong" onClick=${clear}>Clear filters</button></section>`;
  const shows = alone && state.view === "change" ? "values" : state.view;
  const one = state.open ? view.panels.find((p) => p.name === state.open) : null;
  const plain = view.panels.filter((p) => !p.by_zone);
  const zones = view.panels.filter((p) => p.by_zone);
  const panels = one ? [one] : state.order === "moved" ? byChange(plain, rank) : plain;
  const legend = (short) => html`<${Legend} short=${short} groups=${groups} columns=${columns} base=${base} view=${shows} open=${!!one} own=${view.panels.some((p) => (p.alternatives || []).some((r) => r.spans[""]))} />`;
  const panel = (p) => html`<${Panel} key=${p.name + (one ? "|open" : "")} panel=${p} groups=${groups} columns=${columns} base=${base} view=${shows} open=${!!one} onOpen=${() => open(p.name)} ask=${ask} row=${state.row} onRow=${(row) => go({ row })} summary=${summary}
    over=${html`${legend(true)}${filtersSaid(state.filters) ? html`<p class="mut sm">${filtersSaid(state.filters)}</p>` : null}`} />`;
  const left = Object.entries(view.left_out);
  return html`${!one && alone && (runs.filter((r) => !r.study).length < 2 || refused) ? html`<section class="ccard cstate"><${Alone} base=${base} runs=${runs} refused=${refused} runThese=${runThese} toScenarios=${toScenarios} /></section>` : null}
    <${Uncertain} studies=${view.studies} columns=${columns} />
    ${one ? null : html`<${Heads} heads=${view.heads} groups=${groups} levels=${view.levels} summary=${summary} />`}
    <div ref=${charts}></div>
    <div class="cbarrow">
      <div class="cviews" role="group" aria-label="What the charts show">${Object.entries(VIEWS).filter(([k]) => !alone || k !== "change").map(([k, name]) => html`<button aria-pressed=${shows === k} onClick=${() => go({ view: k })}>${name}</button>`)}</div>
      ${one || alone ? null : html`<label class="mut sm">Order <select value=${state.order} onChange=${(e) => go({ order: e.target.value })}>
        <option value="run">Run order</option><option value="moved">${rank.title}</option></select></label>`}
      ${filtersSaid(state.filters) ? html`<span class="cfor" title=${filtersSaid(state.filters)}>Only ${view.segment ? html`<b class="mono">${view.segment}</b>` : "those in the filters"}</span>` : null}
      ${legend()}
    </div>
    <section class=${one ? "cpanels one" : "cpanels"} aria-label="Choice models">${panels.map(panel)}</section>
    ${!one && zones.length ? html`<${ByZone} zones=${zones} panel=${panel} />` : null}
    ${!one && left.length ? html`<p class="mut sm">Without a panel: ${left.map(([name, why], i) => html`${i ? "; " : ""}<span class="mono">${name}</span>, as ${why}`)}.</p>` : null}`;
}

// the tables with a row for each zone: too many rows, or too small, to say what moved
function ByZone({ zones, panel }) {
  const [open, setOpen] = useState(false);
  return html`<details class="ccard cbeside" open=${open} onToggle=${(e) => setOpen(e.currentTarget.open)}>
    <summary><h2>Tables by zone</h2><span class="mut sm">${zones.length} tables with a row for each zone, so they stand outside the order by change.</span></summary></details>
    ${open ? html`<section class="cpanels" aria-label="Tables by zone">${zones.map(panel)}</section>` : null}`;
}

// a filter that can't be read: it is mended at its own box, and one that has no box is taken off here
export function Wrong({ wrong, levels, filters, drop }) {
  const lost = wrong.filter(([table]) => !levels.some((l) => l.table === table));
  return html`<section class="ccard cstate" role="alert"><h2>${wrong.length === 1 ? "One filter has a mistake" : `${wrong.length} filters have a mistake`}</h2>
    <p class="mut">${lost.length < wrong.length ? `What is wrong stands beside ${wrong.length === 1 ? "it" : "each"} above. Click a filter to mend it, or take it away with ×. Then the numbers come back.` : "The numbers come back when it is taken off."}</p>
    ${lost.map(([table, why]) => html`<p class="error" key=${table}><span class="mono">${table}: ${filters[table]}</span><br />${sentence(why)} <button class="btn" onClick=${() => drop(table)}>Take it off</button></p>`)}</section>`;
}

// runThese(things): the Run screen with these ticked, as its form names them; toScenarios(): the Scenarios screen
function Alone({ base, runs, refused, runThese, toScenarios }) {
  const others = runs.filter((r) => !r.study).length > 1;
  const [scenarios, setScenarios] = useState(null), one = scenarios && scenarios.length === 1 ? scenarios[0] : "";
  useEffect(() => { if (!others) api("runs").then((d) => setScenarios(d.scenarios), () => {}); }, [others]);
  if (others) return html`<h2>${refused ? "No other run is shown" : "Pick a run to compare"}</h2>
    <p class="mut">${refused ? "The list of runs says why." : "Tick one or more in the list of runs. Each keeps its colour on every chart."} Below are ${base}'s own numbers.</p>`;
  return html`<h2>Only ${base} is here</h2>
    <p class="mut">${!scenarios ? "" : !scenarios.length ? "To compare, add a scenario: what would be different, such as a higher fare. Then run it. " :
      one ? html`To compare, run the scenario <span class="mono">${one}</span>. ` : `To compare, run one of the project's ${scenarios.length} scenarios. `}Below are ${base}'s own numbers.</p>
    ${!scenarios ? null : html`<button class="btn strong" onClick=${!scenarios.length ? toScenarios : () => runThese(one ? [`scenario/${one}`] : [])}>${!scenarios.length ? "Add a scenario" : one ? `Run ${one}` : "Choose a scenario to run"}</button>`}`;
}

export function NoBase({ runThese }) {
  return html`<section class="ccard cstate"><h2>There is nothing to compare with</h2>
    <p class="mut">No run of the project as it is keeps its tables. Run it once more, and the others can stand beside it.</p>
    <button class="btn strong" onClick=${() => runThese(["base"])}>Go to Run</button></section>`;
}

export function NoRuns({ error, some, toRun }) {
  return html`<section class="ccard cstate"><h2>No finished runs yet</h2>
    ${error ? html`<p class="error">${error.text}</p>` : null}
    <p class="mut">What a run gave is here once it has finished.${some ? " Click a run in the list to see how far it got." : ""}</p>
    <div class="row-gap"><button class="btn strong" onClick=${toRun}>Go to Run</button></div></section>`;
}

// while the first answer is worked out: which run is being read
export function Waiting() {
  const [now, setNow] = useState(null);
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const later = setTimeout(() => setSlow(true), 250);
    const timer = setInterval(() => api("dashboard/reading").then((d) => setNow(d.reading ? d : null), () => {}), 400);
    return () => { clearTimeout(later); clearInterval(timer); };
  }, []);
  if (!slow) return null;
  return html`<section class="ccard cstate cwait" role="status">
    <p>${now ? html`Reading <span class="mono">${now.reading}</span>${now.of > 1 && now.at ? `, ${now.at} of ${now.of}` : ""}…` : "Working out the numbers…"}</p>
    <p class="mut sm">A run is read whole the first time, which can take some seconds. After that a filter is quick.</p>
    <div class="ctrack" aria-hidden="true"><i class="going"></i></div>
  </section>`;
}

// ---------------------------------------------------------------------- what no filter reaches: roads, transit, trips in the matrices, time and memory
const TABLES = { roads: "Roads", transit: "Transit", trips: "Trips in the matrices" };  // `runs`, time and memory, is under Run details

// baseOf(run): what it stands beside
export function Beside({ baseOf, made, columns, anyway, filtered }) {
  const runs = [...new Set(columns.filter((c) => c.kind !== "study").map((c) => c.run))];
  const [open, setOpen] = useState(false);
  const [pick, setPick] = useState("");
  const [got, setGot] = useState({});  // run -> its tables, or {error}
  const run = runs.includes(pick) ? pick : runs[0], base = baseOf(run);
  const forced = anyway.includes(run);
  const key = `${run}|${base}|${forced}|${made}`;
  useEffect(() => {
    if (!open || !run || got[key]) return;
    api(`dashboard/beside?base=${encodeURIComponent(base)}&run=${encodeURIComponent(run)}${forced ? "&anyway=1" : ""}`).then(
      (d) => setGot((g) => ({ ...g, [key]: d })), (e) => setGot((g) => ({ ...g, [key]: { error: String(e.message || e) } })));
  }, [open, key]);
  if (!runs.length) return null;
  const v = got[key];
  const tables = v && v.tables ? Object.entries(v.tables).filter(([k]) => TABLES[k]) : [];
  const out = v && v.left_out ? Object.entries(v.left_out).filter(([, n]) => n) : [];
  return html`<details class="ccard cbeside" open=${open} onToggle=${(e) => setOpen(e.currentTarget.open)}>
    <summary><h2>Roads, transit and the trips in the matrices</h2><span class="mut sm">For everyone. ${filtered ? "The filters above do not reach these." : "Filters do not reach these."}</span></summary>
    ${runs.length > 1 ? html`<div class="cviews" role="group" aria-label="Which run">${runs.map((r) => html`<button class="mono" aria-pressed=${r === run} onClick=${() => setPick(r)}>${r}</button>`)}</div>` : null}
    ${!open ? null : !v ? html`<p class="mut">Reading ${run} and ${base}. Adding up the trips in the matrices takes some seconds…</p>` : v.error || v.refused ? html`<p class="error">${sentence(v.error || v.refused, [run, base])}</p>` : html`
      ${v.edited ? html`<div class="fit plain">Edited between the two runs: ${v.edited}</div>` : null}
      ${v.told.length ? html`<div class="fit bad">${run} and ${base} were told different things, so not every change is the scenario's:<ul>${v.told.map((t) => html`<li>${t}</li>`)}</ul></div>` : null}
      ${out.length ? html`<div class="fit bad">Households that a run skipped are left out of both: ${out.map(([k, n]) => `${n} by ${k}`).join(", ")}.</div>` : null}
      ${tables.length ? null : html`<p class="mut">These runs have none of these.</p>`}
      ${tables.length && columns.some((c) => c.run === run && c.n < 3) ? html`<p class="mut sm">These changes have no range, as the households alone can't tell it. Run both with <span class="mono">--seeds 4</span> for one.</p>` : null}
      ${tables.map(([k, t]) => html`<h3>${TABLES[k]}</h3>${t.total ? html`<${Table} t=${{ columns: Object.keys(t.total), rows: [Object.values(t.total)], height: 1 }} changes=${true} />
        <details class="ceach"><summary>Each of the ${whole(t.height)} matrices, by mode and period</summary><${Table} t=${t} changes=${true} /></details>` : html`<${Table} t=${t} changes=${true} />`}`)}`}
  </details>`;
}
