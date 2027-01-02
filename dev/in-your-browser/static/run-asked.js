// The runs that one press of Start asked for, as lines of the panel: how each stands and how long it took. They go one after the
// other, scenarios several at once where they fit (ui/run_queue.py). A click on a name shows its times on the graph.
import { html } from "./vendor/preact-htm.js";
import { clock } from "./run-times.js";
import { plural } from "./common.js";
import { fmtSeconds } from "./runs.js";

// what one of several is: a seed of a run, or a run of a study or of a batch of test runs
export const oneOf = (r) => r.of === "base" || r.of.startsWith("scenario/") ? "seed" : "run";
/** Where Results shows what a batch of test runs says, as compare-state.js has it, by the kind of the batch. batch: as the server says
 *  it of a run: {kind, base, about}; null: nothing shows it. */
export const pageOf = (batch) => batch && PAGES[batch.kind] ? PAGES[batch.kind](batch) : null;
const PAGES = {
  split: ({ base, about }) => ({ base, places: [about.scenario], look: "parts" }),
};
export const toCome = (asked) => asked.filter((r) => r.state === "running" || r.state === "waiting");
const SAYS = { waiting: "waits", left: "not started", checkpoint: "stopped" };

/** What stands beside what in Results once they are over, null while there is nothing to compare: each run of a scenario beside the nearest
 *  one that it starts from, which is ticked too. The base is the project's own run, or else the one that all of them come from; a study stands
 *  beside its own run of the project as it is, and a batch has a page of its own. saved: the runs that are there. */
export function toCompare(asked, saved) {
  const done = asked.filter((r) => r.state === "finished" && /^(base$|scenario\/|study\/)/.test(r.of)), studies = done.filter((r) => r.of.startsWith("study/")), others = done.filter((r) => !studies.includes(r));
  const there = (name) => saved.some((s) => s.name === name && s.outcome === "finished"), from = others.map((r) => (r.bases || []).filter(there)).filter((names) => names.length);
  const near = [...new Set(from.map((names) => names[0]))], shared = near.length > 1 && from[0].find((name) => from.every((names) => names.includes(name)));
  const base = (others.find((r) => r.of === "base") || {}).name || shared || near[0] || (others[0] || {}).name || (studies.length ? `${studies[0].name}/base_000` : "");
  const places = [...new Set([...near, ...done.map((r) => r.name)])].filter((name) => name !== base);
  return places.length ? { base, places } : null;
}

// name: the run whose times show; show(name): those of another; halt(name): stop it; stopping: the name of one that was told to, or
// "all"; compare: null, or a function that opens Results on them
export function Asked({ asked, name, show, halt, stopping, compare }) {
  const count = (state) => asked.filter((r) => r.state === state).length, left = toCome(asked).length, done = count("finished");
  const title = left ? `${done} of ${asked.length} done` : done === asked.length ? `All ${done} finished` :
    [[done, "finished"], [count("failed"), "failed"], [count("stopped"), "stopped"], [count("left"), "not started"]].filter(([n]) => n).map((x) => x.join(" ")).join(", ");
  const base = asked.find((r) => r.of === "base");
  return html`<section class="r-asked" aria-label="The runs you asked for">
    ${asked.length > 1 ? html`<h3 aria-live="polite">${title}</h3>` : null}
    <ol>${asked.map((r) => {
      const goes = r.state === "running", said = SAYS[r.state] || r.state, at = r.whole ? r.done / r.whole : 0;
      return html`<li key=${r.name} class=${`r-is-${r.state}`}><i class="r-dot" aria-hidden="true"></i>
        ${r.state === "waiting" || r.state === "left" ? html`<span class="mono">${r.name}</span>` : html`<button class="g-link mono" aria-pressed=${r.name === name ? "true" : "false"} title="Show its times on the graph" onClick=${() => show(r.name)}>${r.name}</button>`}
        <em>${goes ? r.seconds == null ? "starting" : clock(r.seconds) : r.state === "finished" ? r.seconds == null ? "finished" : fmtSeconds(r.seconds) : said}</em>
        ${goes && r.stops && asked.length > 1 ? html`<button class="slink" aria-label=${`Stop ${r.name}`} disabled=${Boolean(stopping)} onClick=${() => halt(r.name)}>${stopping === r.name || stopping === "all" ? "Stopping…" : "Stop"}</button>` : null}
        ${r.whole ? html`<small><span>${r.done.toLocaleString("en")} of ${plural(r.whole, oneOf(r))}</span><i><i style=${{ width: `${100 * at}%` }}></i></i></small>` : null}</li>`;
    })}</ol>
    ${count("left") && base && base.state === "failed" ? html`<p>The others did not start: they begin from what <span class="mono">${base.name}</span> ends on.</p>` : null}
    ${compare ? html`<div class="run-tools"><button class="btn strong" onClick=${compare}>Compare them</button></div>` : null}</section>`;
}
