// The project against a finished ActivitySim run (ui/compare_activitysim.py), opened from Results: the folder to compare with, each model beside
// what ActivitySim chose, and of one model why its first choices that differ came out as they did.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, plural, sentence } from "./common.js";
import { whole } from "./compare-numbers.js";
import { FolderBox, useAsked, Why } from "./folders.js";
import { fmtSeconds } from "./runs.js";

const SAYS = { same: ["same", "The same"], known: ["known", "ActivitySim's own fault"], look: ["look", "To look into"], partly: ["", "Only who chooses"] };
const LEAD = {
  same: ["good", "Nothing differs."],
  known: ["good", "Nothing to correct here."],
  look: ["care", "There is something to look into."],
};
const LEAD_MORE = { same: "", known: " What differs comes from faults of ActivitySim's own.", look: "" };

// model: the one that is open, "" for none; see(model): opens one; open(step): a step on the Models screen; back(): to Results
export function AgainstPage({ model, steps, signature, see, open, back }) {
  const [it, setIt] = useState(null), [error, setError] = useState(""), [times, setTimes] = useState(0);
  const going = it && it.going.status === "running";
  useEffect(() => {
    let stop = false, timer = null;
    const look = () => api("against").then((got) => {
      if (stop) return;
      setIt(got);
      setError("");
      if (got.going.status === "running") timer = setTimeout(look, 600);
    }, (e) => { if (!stop) setError(e.message); });
    look();
    return () => { stop = true; clearTimeout(timer); };
  }, [signature, times]);
  if (!it) return html`<main class="page csetup"><p class="loading">${error || "Looking for the last comparison…"}</p></main>`;
  const { report } = it, one = report && model ? report.models.find((m) => m.model === model) : null;
  const again = () => setTimes((n) => n + 1);
  return html`<main class="page csetup"><div class="cs-in ag">
    <p class="ag-back"><button class="link" onClick=${model ? () => see("") : back}>‹ ${model ? "All models" : "Results"}</button></p>
    ${model ? html`<${Model} key=${model} name=${model} m=${one} report=${report} going=${it.going} steps=${steps} open=${open} again=${again} />` : html`
      <h1>Against ActivitySim</h1>
      <p class="mut">Each model runs from ActivitySim's own tables, with the random numbers that ActivitySim drew. So every choice should be the same.</p>
      <${Ask} it=${it} again=${again} />
      ${report && !going ? html`<${Found} it=${it} see=${see} />` : null}`}
  </div></main>`;
}

// ---------------------------------------------------------------------- what to compare with
function Ask({ it, again }) {
  const { report, going } = it, [output, setOutput] = useState(report ? report.output : ""), [seed, setSeed] = useState(report ? String(report.base_seed) : "0");
  const [busy, why, ask] = useAsked(), goes = going.status === "running", every = !going.name;
  const start = async (e) => {
    e.preventDefault();
    if (await ask("against", { output, base_seed: seed.trim() })) again();
  };
  return html`<div><form class="ccard ag-ask" aria-label="The ActivitySim run" onSubmit=${start}>
      <${FolderBox} label="Output folder" hint="the one that ActivitySim wrote" value=${output} set=${setOutput} here=${it.here} can=${(f) => f.run} act="Use this folder" lacks="This folder holds no tables of an ActivitySim run." />
      <div class="ag-line"><label><span>Base seed</span><input class="txt" inputmode="numeric" value=${seed} onInput=${(e) => setSeed(e.target.value)} /></label>
        <span class="mut sm">What <span class="mono">rng_base_seed</span> says in its settings.yaml; 0 where it says nothing.</span></div>
      <div class="row-gap">${goes ? html`<button key="stop" type="button" class="btn" onClick=${async () => { if (await ask("against", { stop: true })) again(); }}>Stop</button>` :
        html`<button key="go" class="btn strong" disabled=${busy || !output.trim()}>${report ? "Check again" : "Check"}</button>`}
        ${report || goes ? null : html`<span class="mut sm">The project needs the same input files as that run.</span>`}</div>
      <${Why} text=${why} /></form>
    ${every ? html`<${Going} going=${going} />` : null}</div>`;
}

// how one that was started goes, or why there is nothing to show of it
function Going({ going }) {
  const lines = (going.lines || []).filter((l) => l.trim());
  if (going.status === "running") {
    const at = lines.map((l) => /^(\d+) of (\d+): (\w+)$/.exec(l)).filter(Boolean).pop();
    return html`<section class="ccard ag-going" aria-label="How it goes"><b role="status">${at ? html`Comparing <span class="mono">${at[3]}</span>` : "Reading the two sides…"}</b> <span class="mut">${at ? `${at[1]} of ${at[2]} steps · ` : ""}${fmtSeconds(going.seconds)}</span>
      <div class="ag-done" aria-hidden="true"><i style=${`width:${at ? 100 * at[1] / at[2] : 0}%`}></i></div></section>`;
  }
  if (going.status === "stopped") return html`<div class="fit plain">You stopped it after ${fmtSeconds(going.seconds)}.</div>`;
  if (going.status !== "failed") return null;
  const said = lines.filter((l) => !/^\d+ of \d+: /.test(l));
  return html`<div class="fit bad" role="alert"><b>It could not compare the two.</b><pre class="es-why">${said.slice(-8).join("\n")}</pre></div>`;
}

// ---------------------------------------------------------------------- what it found
const chose = (n, of) => n === of ? `All ${plural(of, "model")} choose what ActivitySim chose` : `${n} of ${plural(of, "model")} choose what ActivitySim chose`;

function Found({ it, see }) {
  const { report: r, changed } = it, [tone, says] = LEAD[r.verdict], alone = r.asked_for.length > 0, when = new Date(r.began * 1000);
  const same = r.columns - r.columns_differ, bits = [...r.lost, ...r.left_out], odd = r.models.filter((m) => m.says === r.verdict && r.verdict !== "same");
  return html`<section aria-label="What it found">
    <div class=${`ccard ag-top ag-${tone}`}>
      <div class="ag-count" aria-hidden="true"><b>${r.same}</b><span>of ${r.of}</span></div>
      <div><h2>${chose(r.same, r.of)}</h2>
        <p><b>${says}</b>${LEAD_MORE[r.verdict]}</p>
        ${odd.length ? html`<p>${odd.map((m, i) => html`${i ? ", " : ""}<button class="link mono" key=${m.model} onClick=${() => see(m.model)}>${m.model}</button> <span class="mut">${m.differ ? `${whole(m.differ)} of ${whole(m.choices)}` : ""}</span>`)}</p>` : null}
        <p class="mut sm">${plural(r.households, "household")} · ${same === r.columns ? `all ${whole(r.columns)} columns that both have are the same` : `${whole(r.columns_differ)} of ${whole(r.columns)} columns differ`}${r.not_compared ? ` · ${plural(r.not_compared, "model")} not compared` : ""} · checked ${when.toLocaleString("en-GB", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" })}, ${fmtSeconds(r.seconds)}</p></div></div>
    ${changed ? html`<div class="fit care"><b>The project has changed since.</b> Check again to see whether it still chooses the same.</div>` : null}
    ${alone ? html`<div class="fit plain">Only ${r.asked_for.join(", ")} was asked for. Check again for every model.</div>` : null}
    ${r.other_numbers ? html`<div class="fit care"><b>Nearly every choice differs.</b> The ActivitySim run may have had another base seed: look for <span class="mono">rng_base_seed</span> in its settings.yaml.</div>` : null}
    ${r.failed.map((f) => html`<div class="fit bad" key=${f.model}><b class="mono">${f.model}</b> could not run: ${f.why}</div>`)}
    ${r.order.length ? html`<div class="fit care"><b>Steps in another order.</b>${r.order.map((o) => html`<p>${o}</p>`)}</div>` : null}
    <${Models} models=${r.models} see=${see} />
    ${r.few.length ? html`<p class="mut sm">Fewer than 100 choices to go by: ${r.few.join(", ")}. Compare more households to be sure of these.</p>` : null}
    ${r.differing_columns.length ? html`<${Columns} columns=${r.differing_columns} />` : null}
    ${bits.length ? html`<details class="ag-left" open=${r.lost.length > 0}><summary>Not compared</summary><ul>${bits.map((b) => html`<li key=${b.why}><b class="mono">${b.names.join(", ")}</b><small>${sentence(b.why)}</small></li>`)}</ul></details>` : null}
  </section>`;
}

function Models({ models, see }) {
  const most = Math.max(1, ...models.map((m) => m.choices || 0));
  return html`<div class="ag-wide"><table class="ag-models"><thead><tr><th scope="col">Model</th><th scope="col" class="n">Choices</th><th scope="col" class="n">Differ</th><th scope="col">What it says</th></tr></thead>
    <tbody>${models.map((m) => {
      const [kind, says] = SAYS[m.says], more = m.says !== "same";
      return html`<tr key=${m.model} class=${more ? "on" : ""}><th scope="row"><button class="link mono" onClick=${() => see(m.model)}>${m.model}</button></th>
        <td class="n">${m.choices === null ? "" : whole(m.choices)}${m.choices === null ? null : html`<i class="ag-bar" aria-hidden="true"><i style=${`width:${100 * Math.sqrt(m.choices / most)}%`}></i></i>`}</td>
        <td class="n">${m.differ === null ? "" : m.differ ? html`<b>${whole(m.differ)}</b>` : "0"}</td>
        <td><span class=${`ag-says ${kind}`}>${kind === "same" ? "✓ " : ""}${says}${m.choices === null && kind === "same" && m.notes.length ? `, ${m.notes[0]}` : ""}</span></td></tr>`;
    })}</tbody></table></div>`;
}

const Columns = ({ columns }) => html`<h2 class="ag-h">Columns that differ</h2>
  <ul class="ag-columns">${columns.map((c) => html`<li key=${c.column}><b class="mono">${c.column}</b> <span class="mut">${whole(c.differ)} of ${whole(c.rows)} rows, after ${c.after}</span>
    ${c.known.map(([n, why]) => html`<small>${whole(n)} of these: ${why}</small>`)}
    <small>${c.first.map(([id, a, b]) => `${id} has ${a} in ActivitySim and ${b} here`).join("; ")}</small></li>`)}</ul>`;

// ---------------------------------------------------------------------- one model
function Model({ name, m, report, going, steps, open, again }) {
  const [one, setOne] = useState(null), [busy, why, ask] = useAsked(), head = useRef(null);
  const mine = going.name === name, goes = going.status === "running", at = mine ? going.status : "";
  useEffect(() => { if (head.current) head.current.focus(); }, []);
  useEffect(() => { if (!goes) api(`against/model?name=${encodeURIComponent(name)}`).then((got) => setOne(got.report), () => setOne(null)); }, [goes, report && report.began]);
  if (!m) return html`<h1 class="mono">${name}</h1><p>The last comparison says nothing of a model of this name.</p>`;
  const [kind, says] = SAYS[m.says], its = steps.filter((s) => m.steps.includes(s.label));
  const told = one || (report.asked_for.includes(name) ? report : null), reasons = told ? told.explained.filter((e) => e.model === name) : [];
  const look = async () => { if (await ask("against", { output: report.output, base_seed: report.base_seed, model: name })) again(); };
  const notes = m.notes.filter((n) => !n.startsWith("first: "));
  return html`<div><h1 class="mono" ref=${head} tabindex="-1">${name}</h1>
    <p class="ag-line"><span class=${`ag-says ${kind}`}>${kind === "same" ? "✓ " : ""}${says}</span> ${m.choices === null ? null : html`<span class="mut">${m.differ ? `${whole(m.differ)} of ${plural(m.choices, "choice")} differ` : `${plural(m.choices, "choice")} compared`}${m.logsums_off === null ? "" : `, logsums within ${m.logsums_off ? m.logsums_off.toExponential(0) : "0"}`}</span>`}
      ${its.map((s) => html` <button class="link" key=${s.id} onClick=${() => open(s.id)}>Open ${its.length > 1 ? html`<span class="mono">${s.label}</span>` : "the model"}</button>`)}</p>
    ${notes.length ? html`<ul class="ag-notes">${notes.map((n) => html`<li key=${n}>${sentence(n)}</li>`)}</ul>` : null}
    ${m.first.length ? html`<h2 class="ag-h">${m.first.length < m.differ ? `The first ${m.first.length} that differ` : "Those that differ"}</h2>
      <div class="ag-wide"><table class="ag-models"><thead><tr><th scope="col">Who</th><th scope="col">ActivitySim chose</th><th scope="col">This project chose</th><th scope="col" class="n">Probability here of ActivitySim's choice</th></tr></thead>
        <tbody>${m.first.map((f) => html`<tr key=${f.who}><th scope="row">${f.who}</th><td class="mono">${f.activitysim}</td><td class="mono">${f.choicegraph}</td><td class="n">${f.chance === null ? "" : chance(f.chance)}</td></tr>`)}</tbody></table></div>
      ${reasons.length ? null : html`<div class="row-gap ag-why"><button class="btn strong" disabled=${busy || goes} onClick=${look}>See why the first ones differ</button><span class="mut sm">Works out their utilities here, term by term.</span></div>`}` : null}
    <${Why} text=${why} />
    ${mine && at !== "finished" ? html`<${Going} going=${going} />` : null}
    ${reasons.map((e, i) => html`<${Reason} key=${e.who} e=${e} open=${!i} known=${kind === "known"} />`)}</div>`;
}
const chance = (p) => p < 0.0005 ? "under 0.1%" : `${(p * 100).toFixed(1)}%`;

// The utilities of the two choices of one chooser, term by term: a term that both have stands on one line
function Reason({ e, open, known }) {
  const sides = [["ActivitySim's choice", e.activitysim, e.p_activitysim], ["this project's choice", e.choicegraph, e.p_choicegraph]];
  const of = (option) => (e.options.find((o) => o.option === option) || { terms: [] }).terms;
  const terms = [...new Set(sides.flatMap(([, option]) => of(option).map((t) => t.term)))].sort((a, b) => a.startsWith("=") - b.startsWith("="));
  const cell = (t) => !t ? html`<td class="n mut">–</td>` : html`<td class="n"><b>${t.utility === null ? "not available" : t.utility.toFixed(3)}</b>${t.coefficient === null ? null : html`<small class="mut">${Number(t.coefficient.toPrecision(5))}${t.value === null ? "" : ` × ${Number(t.value.toPrecision(4))}`}</small>`}</td>`;
  return html`<details class="ccard ag-reason" open=${open}><summary>${e.who}: ${e.activitysim} in ActivitySim, ${e.choicegraph} here</summary>
    ${e.draw === null ? null : html`<p>Both sides drew the random number ${e.draw.toFixed(4)}, so it is the utilities that differ. ${known ? "" : "Look for the term whose coefficient is not ActivitySim's."}</p>`}
    <div class="ag-wide"><table class="ag-terms"><thead><tr><th scope="col">Utility here, term by term</th>${sides.map(([whose, option, p]) => html`<th scope="col" class="n"><span class="mono">${option}</span><small class="mut">${whose}${p === null ? "" : `, ${chance(p)}`}</small></th>`)}</tr></thead>
      <tbody>${terms.map((name) => html`<tr key=${name} class=${name.startsWith("=") ? "sum" : ""}><th scope="row" class="mono">${name.replace(/^= /, "")}</th>${sides.map(([, option]) => cell(of(option).find((t) => t.term === name)))}</tr>`)}</tbody></table></div></details>`;
}
