// The other side of the Compare screen: what the people of one run could choose, beside what they chose. A row for each option of a
// decision and a column for each group of its choosers; in each cell the light bar is how many the option was available to, and
// the dark one on it how many chose it. The filters above it hold here too.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, percent, soft } from "./common.js";
import { levelName, rowsOf, whole } from "./compare-numbers.js";

const FEW = 100;  // a group of fewer choosers than this is faded: a few of them make its shares
const SHARE = "5% chance or more";
let asked = 0;

const share = (x) => x === null || x === undefined ? "–" : x === 0 ? "0%" : x < 0.0005 ? "<0.1%" : percent(x);

// the switch at the top of the screen
export function Which({ could, go }) {
  return html`<div class="cviews" role="group" aria-label="What the screen shows">
    <button aria-pressed=${!could} onClick=${() => go({ could: false })}>What they chose</button>
    <button aria-pressed=${could} onClick=${() => go({ could: true, row: "" })}>What they could choose</button></div>`;
}

// What the server says of these people's choices: {key, view} of the last answer, and an error. key: the question, with when the
// run was made; null while there is nothing to ask
export function useCould({ on, page, run, made, panel, filters, by, likely }) {
  const [answer, setAnswer] = useState(null);
  const [error, setError] = useState(null);
  const key = on && run ? JSON.stringify([run, made, panel, filters, by, likely]) : null;
  // the question of what is drawn, set as it is drawn: an effect runs a moment later, and an answer to the question before that came in
  // between would take the place of the one that is shown, which is not asked for again
  const now = useRef(null);
  now.current = key;
  useEffect(() => {
    const n = ++asked;
    if (!key || answer && answer.key === key) return;
    const q = new URLSearchParams({ run, panel, filters: JSON.stringify(filters), by, likely: likely ? "1" : "", page, asked: n });
    api(`dashboard/could?${q}`).then((view) => {
      if (key !== now.current || view.superseded) return;
      setAnswer({ key, view });
      setError(null);
    }, (e) => { if (key === now.current) setError({ key, text: String(e.message || e) }); });
  }, [key]);
  return { view: answer && answer.view, fresh: !!key && !!answer && answer.key === key, error: error && error.key === key ? error.text : null };
}

// runs: the names of the base and of the runs that are picked; asks: what the address says: {of, by, likely}
export function Could({ runs, run, asks, found, go, some, clear }) {
  const { view, fresh, error } = found;
  const wait = !fresh && !error;
  const told = view && !view.why;
  const picks = runs.length > 1 ? html`<div class="cviews" role="group" aria-label="Which run">${runs.map((r) => html`<button key=${r} class="mono" aria-pressed=${r === run} onClick=${() => go({ of: r === runs[0] ? "" : r })}>${r}</button>`)}</div>` : null;
  return html`
    <div class="cask">${picks}
      <div class="cask-one"><span>Count an option when it</span><div class="cviews" role="group" aria-label="When an option counts">
        <button aria-pressed=${!asks.likely} onClick=${() => go({ likely: false })}>was available</button>
        <button aria-pressed=${asks.likely} onClick=${() => go({ likely: true })}>had a ${SHARE}</button></div></div>
      ${told ? html`<${GroupBy} view=${view} pick=${(by) => go({ by })} />` : null}</div>
    ${error ? html`<section class="ccard cstate" role="alert"><h2>This can't be worked out</h2><p class="error">${error}</p>${some ? html`<button class="btn" onClick=${clear}>Clear filters</button>` : null}</section>` : null}
    ${wait ? html`<${Working} />` : null}
    ${view && !error ? html`<div class=${wait ? "cresult cdim" : "cresult"} inert=${wait}>${view.why ? html`<section class="ccard cstate"><h2 class="mono">${soft(view.panel)}</h2>
      <p>What people could choose here can't be shown: ${view.why}${/[.!?]$/.test(view.why) ? "" : "."}</p><p class="mut">Pick another decision on the left.</p></section>`
      : html`<${Card} key=${view.panel} view=${view} run=${run} likely=${asks.likely} some=${some} clear=${clear} />`}</div>` : null}`;
}

function Working() {
  const [slow, setSlow] = useState(false);
  useEffect(() => { const later = setTimeout(() => setSlow(true), 400); return () => clearTimeout(later); }, []);
  return slow ? html`<section class="cwait quick" role="status"><p>Working out what each of them could choose. The first time for a decision, this takes some seconds…</p>
    <div class="ctrack" aria-hidden="true"><i class="going"></i></div></section>` : null;
}

function GroupBy({ view, pick }) {
  const now = view.by ? `${view.by.table}.${view.by.column}` : "";
  const tables = [...new Set(view.can_by.map((c) => c.table))];
  return html`<label class="cask-one"><span>Group by</span><select value=${now} onChange=${(e) => pick(e.target.value)}>
    ${now ? null : html`<option value="">nothing</option>`}
    ${tables.map((t) => html`<optgroup label=${levelName(t)}>${view.can_by.filter((c) => c.table === t).map((c) => html`<option value=${`${t}.${c.column}`}>${c.column}${c.says ? `: ${c.says}` : ""}</option>`)}</optgroup>`)}
  </select></label>`;
}

// the rows of the table: the nests of a nested logit, with the options of each under it when they are all shown
function rowsIn(view, all) {
  const there = (r) => r.available.some((x) => x > 0) || r.chosen.some((x) => x > 0);
  if (!view.nests.length) return view.options.filter(there).map((row) => ({ row }));
  const inside = new Set(view.nests.flatMap((n) => n.holds));
  const loose = view.options.filter((o, k) => !inside.has(k) && there(o)).map((row) => ({ row }));
  const nests = view.nests.filter(there).flatMap((row) => {
    const its = row.holds.map((k) => view.options[k]).filter(there);
    return [{ row, nest: its.length > 1 }, ...(all && its.length > 1 ? its.map((o) => ({ row: o, under: true })) : [])];
  });
  return [...nests, ...loose];
}

function Card({ view, run, likely, some, clear }) {
  const [all, setAll] = useState(false);  // the options under their nests
  const { groups, by, options } = view;
  const of = rowsOf(view.table);
  const rows = rowsIn(view, all);
  const never = options.filter((o) => !o.available.some((x) => x > 0) && !o.chosen.some((x) => x > 0));
  const shown = groups.map((g, k) => ({ ...g, k })).filter((g) => g.k === 0 || g.rows > 0);
  const had = likely ? `With a ${SHARE}` : "Available";
  if (!groups[0].rows) return html`<section class="ccard cstate"><h2>Nobody is left</h2><p class="mut">None of the ${of} that make this choice pass${some ? " these filters" : ""}.</p>${some ? html`<button class="btn strong" onClick=${clear}>Clear filters</button>` : null}</section>`;
  const [read, homes] = view.homes;
  return html`<article class="ccard ccould" aria-label=${view.panel}>
    <div class="cpanel-head"><div><h2>What they could choose, and what they chose</h2>
      <p class="mut sm"><span class="mono">${soft(view.panel)}</span>${view.said ? `: ${view.said}` : ""}</p></div>
      <p class="ckey"><span><i class="had"></i>${had}</span><span><i class="took"></i>Chosen</span></p></div>
    <div class="ctable"><table>
      <caption class="sr-only">For each option, the share of ${of} in ${run} that ${likely ? `had a ${SHARE} of it` : "it was available to"}, and the share that chose it</caption>
      <thead><tr><th scope="col">${by ? html`<span class="csmall">by ${by.said.split(",")[0].toLowerCase()}</span>` : ""}</th>${shown.map((g) => html`<th key=${g.k} scope="col" class=${g.rows < FEW ? "few" : ""}><strong>${g.k ? g.said : "Everyone"}</strong><span>${whole(g.rows)} ${of}</span></th>`)}
        <th scope="col" class="cthen">Chosen when ${likely ? "likely enough" : "available"}</th></tr></thead>
      <tbody>${rows.map(({ row, nest, under }) => html`<tr key=${`${nest ? "nest " : ""}${row.value}`}><th scope="row" class=${nest ? "cnest" : under ? "cunder" : ""}>${row.said}</th>
        ${shown.map((g) => html`<${Cell} key=${g.k} row=${row} at=${g.k} of=${of} who=${g.k ? g.said : ""} few=${g.rows < FEW} likely=${likely} />`)}
        <td class="cthen">${share(row.took[0])}</td></tr>`)}</tbody></table></div>
    ${view.nests.length ? html`<button class="link sm" aria-expanded=${all} onClick=${() => setAll(!all)}>${all ? "Show the groups of options only" : `Show all ${options.length - never.length} options`}</button>` : null}
    ${never.length ? html`<p class="mut sm">${likely ? "Never with such a chance" : "Never available"}: ${never.map((o) => o.said).join(", ")}.</p>` : null}
    ${view.notes.map((note) => html`<p class="cwarn sm" key=${note}>${note}.</p>`)}
    <p class="mut csmall">${read < homes ? `Worked out from ${whole(read)} of the ${whole(homes)} households, evenly picked. ` : ""}Worked out again with the run's own tables and coefficients, as a run keeps only what was chosen.${shown.some((g) => g.rows < FEW) ? ` A faded group has fewer than ${FEW} ${of}.` : ""}</p>
  </article>`;
}

function Cell({ row, at, of, who, few, likely }) {
  const [had, chose, took] = [row.available[at], row.chosen[at], row.took[at]];
  const says = `${row.said}${who ? `, ${who}` : ""}: ${likely ? `${share(had)} of the ${of} had a ${SHARE} of it` : `available to ${share(had)} of the ${of}`}, and ${share(chose)} chose it${took === null ? "" : `. Of those with it, ${share(took)} chose it`}`;
  const none = !had && !chose;
  return html`<td class=${few ? "few" : ""} title=${says}><span class="cboth"><span class=${none ? "mut" : ""}>${share(had)}</span><strong>${none ? "" : share(chose)}</strong></span>
    <span class="cpair" aria-hidden="true"><i class="had" style=${{ width: `${100 * had}%` }}></i><i class="took" style=${{ width: `${100 * chose}%` }}></i></span></td>`;
}

// the decisions that the list on the left has here, each with why it can't be shown (`cannot`)
export const couldDecide = (panels, view) => panels.filter((p) => p.step !== null).map((p) => ({ ...p, cannot: view && view.panels[p.name] || "" }));
