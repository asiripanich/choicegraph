// The runs of the Results screen (results.js): what is saved, read again while the page is open, and the list on the left where they
// are ticked.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, coded, focusNow, sentence, soft } from "./common.js";
import { Mark } from "./compare-numbers.js";
import { bases, called, ownBases } from "./compare-state.js";
import { chipOf, fmtSeconds } from "./runs.js";

const nameIn = (runs, name) => runs.some((r) => r.name === name);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// {runs, saved, active, error, look}: those that have numbers to show (api/dashboard/runs), every folder of runs/, also of a run that failed,
// stopped or still goes (api/runs), and look() to read them now. active:
// what the app was asked to run (Runner.status). runs is null until both are there. shown: a ref to the names of
// the runs that are asked for
export function useSavedRuns(shown) {
  const [runs, setRuns] = useState(null);
  const [saved, setSaved] = useState(null);
  const [active, setActive] = useState(null);
  const [error, setError] = useState(null);
  const folders = () => api("runs").then((d) => { setSaved((old) => same(old, d.runs) ? old : d.runs); setActive((old) => same(old, d.active) ? old : d.active); }, () => setSaved((old) => old || []));
  const look = () => {
    folders();
    api("dashboard/runs").then((d) => { setRuns(d.runs); setError(null); }, (e) => { setRuns((old) => old || []); setError(String(e.message || e)); });
  };
  useEffect(() => {
    look();
    const on = () => { if (!document.hidden) look(); };  // the person comes back to the page
    // and every 4 seconds. A run that is being made again has no numbers until it has finished: till then what is shown of it stays
    const later = (now) => (old) => old && (same(old, now) || shown.current.some((n) => nameIn(old, n) && !nameIn(now, n))) ? old : now;
    const timer = setInterval(() => { if (document.hidden) return; folders(); api("dashboard/runs").then((d) => setRuns(later(d.runs)), () => {}); }, 4000);
    document.addEventListener("visibilitychange", on);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", on); };
  }, []);
  return { runs: saved && runs, saved: saved || [], active, error, look };
}

// the box of a run, for the keyboard to go on at
export const boxOf = (name) => [...document.querySelectorAll(".crun input")].find((x) => x.value === name);

const NOT_WHOLE = "It did not finish, so there are no numbers to show. Click its name to see how far it got.";

// ticked: the names of the runs that are shown; each: whether some stand beside another than the base; toggle(name): its box; only(name): that
// run and no other; rebase(name): another base for all, "" for each its own
export function Runs({ runs, saved, ticked, state, each, view, columns, gone, toggle, only, rebase, anyway }) {
  const known = new Map(runs.map((r) => [r.name, r]));
  const folder = new Map(saved.map((r) => [r.name, r]));
  const slotOf = (name) => {
    if (name === state.base) return -1;
    const column = columns.find((c) => c.name === name);
    return state.places.includes(name) ? state.places.indexOf(name) : column ? column.slot : null;
  };
  const why = (of, name) => view && view[of][name];
  const seeds = (name) => saved.filter((r) => r.name.startsWith(`${name}/`)).map((r) => r.name);
  const row = (name) => {
    const run = known.get(name), its = folder.get(name) || {}, seed = name.includes("/");
    const on = ticked.includes(name);
    const all = on ? columns.filter((c) => c.run === name) : [];
    // Of a study: the project as it is, and its scenarios. They are there from the start: its numbers take seconds, and if these came with
    // them, the runs below would move, and a click on one would miss it.
    const early = on && !view && run && run.scenarios.length ? [null, ...run.scenarios].map((s) => all.find((c) => c.scenario === s) || { kind: "study", scenario: s, own: !s, slot: s ? null : slotOf(name) }) : all;
    const parts = early.some((c) => !c.own && c.kind === "study") ? early : [];
    const slot = on && !parts.length ? slotOf(name) : null;
    const times = [!seed && its.started && its.started.replace("T", " ").slice(5, 16), its.seconds != null && fmtSeconds(its.seconds), !seed && (seeds(name).length ? `${seeds(name).length} seeds` : its.peak_gb != null && `${its.peak_gb} GB`)].filter(Boolean).join(" · ");
    const says = run && run.kind === "study" ? `a study: ${run.about}` : times || run && run.about;
    const opens = !!run || its.opens;
    return html`<div key=${name} class=${seed ? "rseed" : ""}><div class=${`crun${on ? " on" : ""}`}>
        ${seed ? null : html`<input type="checkbox" value=${name} aria-label=${`Tick ${name}`} checked=${on && !!run} disabled=${!run} title=${run ? null : NOT_WHOLE} onChange=${() => toggle(name)} />`}
        <button class="rname" disabled=${!opens} title=${`${name}${run && run.about ? `: ${run.about}` : ""}${opens ? ". Click to see this run only" : ""}`} onClick=${() => only(name)}>
          <span class="mono">${soft(seed ? name.split("/")[1] : name)}</span>${slot === null ? null : html` <${Mark} slot=${slot} />`}
          ${its.outcome && its.outcome !== "finished" && !(run && run.kind === "study") ? html`<span class=${chipOf(its.outcome)}>${its.status}</span>` : null}
          <span class="mut csmall">${says}</span>
          ${its.calibration ? html`<span class="mut csmall">${its.calibration.met} of ${its.calibration.rows} target rows met</span>` : null}</button></div>
      ${parts.map((c) => html`<p class="cpart">${c.slot === null ? html`<span class="cmark"></span>` : html`<${Mark} slot=${c.slot} />`}${c.own ? "the project as it is" : html`<span class="mono">${soft(c.scenario)}</span>`}</p>`)}
      ${on && why("refused", name) ? html`<div class="crefused" role="note"><p>${coded(sentence(why("refused", name), [...known.keys()]))}</p>
        <button class="btn" onClick=${() => { focusNow(boxOf(name)); anyway(name); }}>Compare anyway</button></div>` : null}
      ${on && why("cannot", name) ? html`<div class="ccannot" role="note"><p>${coded(sentence(why("cannot", name), [...known.keys()]))}</p></div>` : null}</div>`;
  };
  // those that have numbers first, and then those that did not finish, without the test runs that a look asks for; the seeds of a run are listed under it when it is the one that is shown
  const alone = ticked.length === 1 ? ticked[0].split("/")[0] : null;
  const names = [...runs.filter((r) => !r.study).map((r) => r.name), ...saved.filter((r) => !r.name.includes("/") && !r.batch && !known.has(r.name)).map((r) => r.name)]
    .flatMap((name) => [name, ...(name === alone ? seeds(name) : [])]);
  const count = ticked.filter((n) => names.includes(n)).length;
  // the base is one of those that are ticked: of a study, its own run of the project as it is
  const choices = bases(runs.filter((r) => ticked.includes(r.name) || ticked.includes(r.study)));
  // whether some could stand beside another than the base that they would have
  const can = each || choices.length > 2 && Object.keys(ownBases(runs, { base: choices[0].name, places: ticked })).length > 0;
  const hint = count > 1 ? "Click a name to see that run only." : !count ? "Tick a run to see its results." : known.has(ticked[0]) ? "Tick another run to compare it with this one." : "";
  return html`<section class="cruns" aria-label="Saved runs">
    <h2>Saved runs</h2>
    ${hint ? html`<p class="mut csmall">${hint}</p>` : null}
    ${choices.length > 1 ? html`<label class=${`cbase-pick${can ? " can" : ""}`}><span>Compared with</span><select class=${each ? "" : "mono"} value=${each ? "" : state.base} onChange=${(e) => rebase(e.target.value)}>
      ${can ? html`<option value="">the one each starts from</option>` : null}${choices.map((r) => html`<option value=${r.name}>${called(r)}</option>`)}</select></label>` : null}
    <div class="crunlist">${names.map(row)}</div>
    ${gone.map((n) => html`<div class="ccannot" role="note"><p><span class="mono">${n}</span> is gone: there is no saved run of this name any more.</p><button class="btn" onClick=${() => toggle(n)}>Take it off the list</button></div>`)}
  </section>`;
}
