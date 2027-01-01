// How the runs of the Results screen (results.js) went: when each ran, how long it took and with how much memory, what an edit
// since then made out of date, the time of every step, and the summaries as the runs wrote them. One run reads as a page about
// that run; several have a column each.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, kept, labelOf, plural, soft } from "./common.js";
import { Mark } from "./compare-numbers.js";
import { chipOf, fmtSeconds, passOf, PEAK, Table } from "./runs.js";

// What `api/run` says of each of these runs, by name: its view, {failed}, or nothing yet. It is read again when the run is made again under
// its name (stamp) and when a file of the project changes (signature), as that may make it out of date; till then the last one stays.
export function useRunViews(names, stamp, signature) {
  const [got, setGot] = useState({});
  const asked = useRef({});  // name -> the question whose answer is wanted, set as the page is drawn
  const all = names.map((n) => (asked.current[n] = `${stamp(n)}|${signature}`)).join("\n");
  const sent = useRef({});
  useEffect(() => {
    for (const name of names) {
      const key = asked.current[name];
      if (sent.current[name] === key) continue;
      sent.current[name] = key;
      const put = (v) => { if (asked.current[name] === key) setGot((old) => ({ ...old, [name]: v })); };
      api(`run?name=${encodeURIComponent(name)}`).then(put, (e) => put({ failed: String(e.message || e) }));
    }
  }, [all]);
  return got;
}

const outOfDate = (v) => v.stale.length + v.gone.length;

// one line under the title: whether what is shown is still what the project would give
export function Since({ names, views, see }) {
  const old = names.filter((n) => views[n] && !views[n].failed && outOfDate(views[n]));
  if (!old.length) return null;
  return html`<p class="rsince" role="note">Edits since then make steps of ${old.map((n, i) => html`${i ? i === old.length - 1 ? " and " : ", " : ""}<span class="mono">${n}</span>`)} out of date.
    ${" "}<button class="link" onClick=${see}>See which</button></p>`;
}

// what looks wrong in each run that is ticked, under the title: nothing where nothing does
export function Found({ names, views, open }) {
  const all = names.flatMap((n) => ((views[n] || {}).found || []).map((f) => ({ n, ...f })));
  if (!all.length) return null;
  const prices = (step) => { kept.set(`${step}|want`, "Shadow prices"); open(step); };
  return html`<div class="cwarned" role="note">${all.map(({ n, says, do: todo, open: step }) => html`<p key=${n + says}>${names.length > 1 ? html`<span class="mono">${n}</span>: ` : null}${says} ${todo}
    ${step ? html`${" "}<button class="link" onClick=${() => prices(step)} aria-label=${`Change shadow pricing of ${labelOf(step).replaceAll("_", " ")}`}>Change shadow pricing</button>` : null}</p>`)}</div>`;
}

// again: runs only these steps again, null for a run that kept no checkpoints
function Stale({ v, open, again }) {
  if (v.error) return html`<p class="error">${v.error}</p>`;
  if (!outOfDate(v)) return html`<div class="fit good">Nothing changed since: the files and settings of every step are as they were.</div>`;
  const n = v.stale.length;
  return html`${n ? html`<p>Edits since this run make ${plural(n, "step")} out of date. A rerun computes ${n === 1 ? "it" : "them"} again.</p>` : null}
    <ul class="links">${v.stale.map((s) => html`<li><button onClick=${() => open(s.step)}>${labelOf(s.step)}</button><span class=${s.own ? "" : "mut"}> ${s.reason}</span></li>`)}
      ${v.gone.map((g) => html`<li class="mut">${g}: no longer in the project</li>`)}</ul>
    ${n ? again ? html`<div class="run-tools"><button class="btn strong" onClick=${again}>Run only what changed</button></div>` :
      html`<p class="mut sm">This run kept no checkpoints, so a rerun starts at the beginning. The Run form can have the next run keep them.</p>` : null}`;
}

const when = (m) => m.started ? m.started.replace("T", " ").slice(0, 16) : "";
const flowOf = (m) => m.flow && m.flow !== "default" ? m.flow : "";

// the facts of one run, under its name: its row in the list of saved runs, which is there before the run itself is read
export function Facts({ row, more }) {
  if (!row) return null;
  const facts = [row.started && `started ${when(row)}`, row.seconds != null && fmtSeconds(row.seconds), row.peak_gb != null && `${row.peak_gb} GB peak`, row.mb != null && `${row.mb} MB on disk`,
    row.scenario && `scenario ${row.scenario}`, flowOf(row) && `flow ${flowOf(row)}`, more].filter(Boolean);
  return html`<div class="facts"><span class=${chipOf(row.outcome)}>${row.status}</span>${facts.map((fact) => html`<span class="chip">${fact}</span>`)}</div>
    ${row.message ? html`<div class="fit bad why">${row.message}</div>` : null}`;
}

const MEASURES = {
  seconds: { name: "Seconds", said: (x) => x.toFixed(1) },
  rows: { name: "Rows", said: (x) => x ? x.toLocaleString() : "" },
  peak_gb: { name: "Peak memory", said: (x) => `${x} GB`, by: (x) => x.toFixed(2) },
};
const said = (step, k) => !step || step[k] == null ? "" : MEASURES[k].said(step[k]);
// how much more or less than in the base; nothing where that reads as 0
function apart(step, base, k) {
  if (!step || !base || !step[k] || !base[k]) return "";
  const text = (MEASURES[k].by || MEASURES[k].said)(Math.abs(step[k] - base[k]));
  return /[1-9]/.test(text) ? `${step[k] > base[k] ? "+" : "\u2212"}${text}` : "";
}
const labelled = (s) => html`<span class="mono">${soft(s.name)}</span>${passOf(s) ? html` <span class="mut">${passOf(s)}</span>` : null}`;

// names: the runs that are ticked, the base first, and studies: those of them that are studies; slot(name): the colour of a run; size(name): its
// MB on disk; open(id): a step on the Models screen; toRun(): the Run screen; seeTimes(run): its times there, on the graph;
// carryOn(run): what runs only its stale steps again, or null
export function HowItRan({ names, studies, views, slot, size, open, toRun, seeTimes, carryOn }) {
  const runs = names.filter((n) => !studies.includes(n));
  if (runs.some((n) => !views[n])) return html`<p class="mut">Reading ${runs.length === 1 ? "the run" : "the runs"}…</p>`;
  const read = runs.filter((n) => !views[n].failed);
  return html`${runs.filter((n) => views[n].failed).map((n) => html`<p class="error" key=${n}>${n}: ${views[n].failed}</p>`)}
    ${studies.map((n) => html`<p class="mut" key=${n}><span class="mono">${n}</span> is a study of many runs.${n === (names[0] || "").split("/")[0] ? " Below is its own run of the project as it is." : " They are not listed here."}</p>`)}
    ${read.length === 1 ? html`<${One} name=${read[0]} seeTimes=${seeTimes} v=${views[read[0]]} open=${open} toRun=${toRun} carryOn=${carryOn} />` : read.length ? html`<${Several} names=${read} views=${views} slot=${slot} size=${size} open=${open} seeTimes=${seeTimes} carryOn=${carryOn} />` : null}`;
}

const Times = ({ run, see }) => html`<button class="link right" onClick=${() => see(run)}>See the times on the graph</button>`;

function One({ name, v, open, toRun, seeTimes, carryOn }) {
  const m = v.meta, finished = m.status === "finished" || m.outcome === "finished", going = m.status === "running";
  return html`
    ${finished ? html`<section class="ccard"><h2>Since this run</h2><${Stale} v=${v} open=${open} again=${carryOn(name)} />
      <p class="mut sm rfrom">From <span class="mono">choicegraph status</span>: the specs, coefficients, code, constants and settings each step ran with. The inputs and skims are not checked.</p></section>`
      : going ? html`<p class="mut">This run is still going: what its people chose is here once it has finished. <button class="link" onClick=${toRun}>Follow it on the Run screen</button></p>`
      : html`<p class="mut">This run did not finish, so there are no choices to show. Below is how far it got.</p>`}
    <section class="ccard"><div class="rhead"><h2>Time per step</h2>${v.steps.length ? html`<${Times} run=${name} see=${seeTimes} />` : null}</div>
      ${v.seeds ? html`<p class="mut sm">The average of its ${plural(v.seeds, "seed")}, and the highest peak.</p>` : null}
      ${v.steps.length ? html`<div class="table-wrap rlong"><table class="run-table"><thead><tr><th>step</th><th class="r">seconds</th><th class="r">rows</th>${PEAK}</tr></thead>
        <tbody>${v.steps.map((s) => html`<tr><td>${labelled(s)}${s.parts > 1 ? html` <span class="mut">(${s.parts} parts)</span>` : null}${s.status !== "stopped" ? null : going ? html` <span class="mut">running now</span>` : html` <span class="error">${m.status} here</span>`}</td>
          ${Object.keys(MEASURES).map((k) => html`<td class="r mono">${said(s, k)}</td>`)}</tr>`)}</tbody></table></div>`
        : html`<p class="mut">${going ? "No step has begun yet." : "No step ran."}</p>`}</section>`;
}

function Several({ names, views, slot, size, open, seeTimes, carryOn }) {
  const [measure, setMeasure] = useState("seconds");
  const steps = new Map();  // of every run, in the order of the first that has it
  for (const n of names) for (const s of views[n].steps) {
    const key = [s.package, s.name, s.loop, s.iteration, s.part].join("|");
    if (!steps.has(key)) steps.set(key, { step: s, by: {} });
    steps.get(key).by[n] = s;
  }
  const [base, ...others] = names;
  const heads = (align) => names.map((n) => html`<th scope="col" class=${align} key=${n}><${Mark} slot=${slot(n)} /> ${align ? html`<button class="link mono" title="See its times on the graph" onClick=${() => seeTimes(n)}>${soft(n)}</button>` : html`<span class="mono">${soft(n)}</span>`}</th>`);
  const row = (name, cell) => names.some((n) => cell(views[n], n)) ? html`<tr><th scope="row">${name}</th>${names.map((n) => html`<td>${cell(views[n], n) || html`<span class="mut">none</span>`}</td>`)}</tr>` : null;
  const averaged = names.filter((n) => views[n].seeds);
  return html`
    <section class="ccard"><h2>Each run</h2><div class="table-wrap"><table class="run-table reach"><thead><tr><td></td>${heads("")}</tr></thead><tbody>
      ${row("Status", ({ meta }) => html`<span class=${chipOf(meta.outcome || meta.status)}>${meta.status}</span>`)}
      ${row("Scenario", (v) => v.scenario)}
      ${row("Started", (v) => when(v.meta))}
      ${row("Took", (v) => v.meta.seconds != null && fmtSeconds(v.meta.seconds))}
      ${row("Peak memory", (v) => v.meta.peak_gb != null && `${v.meta.peak_gb} GB`)}
      ${row("On disk", (v, n) => size(n) != null && `${size(n)} MB`)}
      ${row("Flow", (v) => flowOf(v.meta))}
      ${row("Random seed", (v) => v.meta.seed != null && String(v.meta.seed))}
      ${row("Out of date", (v, n) => v.error || outOfDate(v) ? html`<details><summary>${v.error ? "not checked" : plural(outOfDate(v), "step")}</summary><${Stale} v=${v} open=${open} again=${carryOn(n)} /></details>` : "nothing")}
    </tbody></table></div></section>
    <section class="ccard"><div class="rhead"><h2>Every step</h2>
      <div class="cviews" role="group" aria-label="What the table shows">${Object.entries(MEASURES).map(([k, { name }]) => html`<button aria-pressed=${k === measure} onClick=${() => setMeasure(k)}>${name}</button>`)}</div></div>
      <div class="table-wrap rlong"><table class="run-table"><thead><tr><th>step</th>${heads("r")}</tr></thead>
        <tbody>${[...steps.values()].map(({ step, by }) => html`<tr><td>${labelled(step)}</td><td class="r mono">${said(by[base], measure)}</td>
          ${others.map((n) => html`<td class="r mono">${said(by[n], measure)} <span class="mut rapart">${apart(by[n], by[base], measure)}</span></td>`)}</tr>`)}</tbody></table></div>
      <p class="mut sm">The small number is the difference from <span class="mono">${base}</span>.${averaged.length ? html` Of several seeds (${averaged.join(", ")}) it is the average.` : ""}</p></section>`;
}

// the summaries' CSV files with every column of them: the panels above show one value of each
export function Written({ names, views, filtered }) {
  const [open, setOpen] = useState(false);
  const [pick, setPick] = useState("");
  const run = names.includes(pick) ? pick : names[0];
  const v = views[run];
  return html`<details class="ccard cbeside" open=${open} onToggle=${(e) => setOpen(e.currentTarget.open)}>
    <summary><h2>The summary tables as they were written</h2><span class="mut sm">Every column of them, for everyone.${filtered ? " The filters above do not reach these." : ""}</span></summary>
    ${names.length > 1 ? html`<div class="cviews" role="group" aria-label="Which run">${names.map((n) => html`<button class="mono" aria-pressed=${n === run} onClick=${() => setPick(n)}>${n}</button>`)}</div>` : null}
    ${!open ? null : !v ? html`<p class="mut">Reading ${run}…</p>` : v.failed ? html`<p class="error">${v.failed}</p>` : v.summaries.length ? v.summaries.map((t) => html`<details class="summary" key=${t.name}>
      <summary><span class="mono">${t.name}</span> <span class="mut sm">${t.package}, ${plural(t.height, "row")}</span></summary><${Table} t=${t} /></details>`)
      : html`<p class="mut">${v.seeds ? "Each seed wrote its own: click a seed in the list of runs." : "The run wrote no summaries. A package lists them in its summaries.yaml."}</p>`}
  </details>`;
}
