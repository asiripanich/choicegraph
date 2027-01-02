// A study on the Run screen: what it draws, and how far it is. A study is many runs, so the graph
// shows one of them: the project as it is, then the run that started last (ui/run_study.py).
import { html, useEffect, useState } from "./vendor/preact-htm.js";
import { api, plural, sentence, soft } from "./common.js";
import { reason } from "./run-times.js";
import { fmtSeconds } from "./runs.js";

// What a study draws, under the ticks of the form (run-form.js), which has how many runs are left. alone: whether nothing else is
// ticked; reads: changes with the project and its runs; change: to the studies, on the Scenarios screen
export function StudyDraws({ name, alone, reads, change }) {
  const [what, setWhat] = useState(null);
  useEffect(() => {
    let over = false;
    api(`study?name=${encodeURIComponent(name)}`).then((got) => { if (!over) setWhat(got); }, () => {});
    return () => { over = true; };
  }, [name, reads]);
  if (!what || what.error) return null;  // the form says why it can't run
  const table = html`<table class="rs-varies"><thead><tr><th>varies</th><th>in the project</th><th>drawn</th></tr></thead>
      <tbody>${what.varies.map((v) => html`<tr key=${v.name}><td class="mono">${soft(v.name)}</td><td>${v.own}</td><td>${v.range}</td></tr>`)}</tbody></table>
    <p>${plural(what.draws, "draw")} of ${what.varies.length === 1 ? "this number" : "these numbers"}, for the project${what.scenarios.map((s) => html` and for <span class="mono">${soft(s)}</span>`)}, and the same once with nothing drawn: ${plural(what.runs, "run")}.</p>
    ${what.notes.map((n) => html`<p class="mut sm">${sentence(n, what.scenarios)}</p>`)}
    <p><button class="slink" onClick=${change}>Change ${name}</button></p>`;
  return html`<details class="rs" open=${alone}><summary>What <span class="mono">${soft(name)}</span> draws</summary>${table}</details>`;
}

// s: how far it is (ui/run_study.py); short: its line among those that were asked for has its bar already; carry: to the form that starts the runs that are left
export function StudyGoes({ s, goes, shown, short, carry }) {
  const over = s.done + s.failures;
  const part = (n) => `${s.of ? 100 * n / s.of : 0}%`;
  return html`<section class="rs" aria-label="How far the study is">
    ${short ? null : html`<p class="rs-count"><b>${s.done}</b> of ${plural(s.of, "run")} done${s.failures ? html`, <b class="bad">${s.failures} failed</b>` : ""}</p>
    <div class="rs-bar" role="progressbar" aria-valuemin="0" aria-valuemax=${s.of} aria-valuenow=${over}><i style=${{ width: part(s.done) }}></i><i class="bad" style=${{ width: part(s.failures) }}></i><i class="now" style=${{ width: part(s.now.length) }}></i></div>`}
    ${goes ? html`<p>${s.now.length > 1 ? `${s.now.length} runs go now, side by side.` : s.now.length ? "One run goes now." : "Between two runs…"} ${s.left ? `About ${fmtSeconds(s.left)} left.` : over ? "" : "The project as it is goes first, by itself."}</p>
      <p class="mut sm">The graph shows <span class="mono">${soft((shown || "").split("/").pop())}</span>, the one that started last.</p>` : null}
    ${s.failed.length ? html`<div class="fit bad">${s.failed.map((f) => html`<p><span class="mono">${soft(f.name)}</span>: ${reason(f.message)}</p>`)}${s.failures > s.failed.length ? html`<p>and ${s.failures - s.failed.length} more</p>` : null}</div>` : null}
    ${!goes && over < s.of || !goes && s.failures ? html`<p>What is done is kept. Starting it again makes ${s.of - s.done === 1 ? "the run that is" : `the ${s.of - s.done} runs that are`} left.</p>
      <div class="run-tools"><button class="btn strong" onClick=${carry}>Carry on</button></div>` : null}</section>`;
}
