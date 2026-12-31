// The other side of the Results screen's numbers: what the people of one run could choose, beside what they chose. A row for each option of a
// decision and a column for each group of its choosers; in each cell the light bar is how many the option was available to, and
// the dark one on it how many chose it. The filters above it hold here too.
import { html, useState } from "./vendor/preact-htm.js";
import { percent, soft } from "./common.js";
import { useAsked, Working } from "./compare-asked.js";
import { levelName, rowsOf, whole } from "./compare-numbers.js";
import { LEASTS } from "./compare-state.js";
import { wholeAddress } from "./whole-model.js";

const FEW = 100;  // a group of fewer choosers than this is faded: a few of them make its shares
const USUAL = 5;  // percent: where the second way to count an alternative starts
const real = (least) => `a realistic choice (${least || USUAL}% probability or more)`;

const share = (x) => x === null || x === undefined ? "–" : x === 0 ? "0%" : x < 0.0005 ? "<0.1%" : percent(x);

// What the server says of these people's choices
export function useCould({ on, page, run, made, panel, filters, by, likely }) {
  const key = on && run ? JSON.stringify([run, made, panel, filters, by, likely]) : null;
  return useAsked("dashboard/could", key, { run, panel, filters: JSON.stringify(filters), by, likely: likely || "", page });
}

// runs: the names of the base and of the runs that are picked; asks: what the address says: {of, by, likely}
export function Could({ runs, run, asks, found, go, some, clear }) {
  const { view, fresh, error } = found;
  const wait = !fresh && !error;
  const told = view && !view.why;
  const picks = runs.length > 1 ? html`<div class="cviews" role="group" aria-label="Which run">${runs.map((r) => html`<button key=${r} class="mono" aria-pressed=${r === run} onClick=${() => go({ of: r === runs[0] ? "" : r })}>${r}</button>`)}</div>` : null;
  return html`
    <div class="cask">${picks}
      <div class="cask-one"><span>Count an alternative when it</span><div class="cviews" role="group" aria-label="When an alternative counts">
        <button aria-pressed=${!asks.likely} onClick=${() => go({ likely: 0 })}>was available</button>
        <button aria-pressed=${!!asks.likely} title=${`The model gave it a probability of ${asks.likely || USUAL}% or more`} onClick=${() => go({ likely: asks.likely || USUAL })}>was a realistic choice</button></div></div>
      ${asks.likely ? html`<div class="cask-one"><span>Lowest probability</span><div class="cviews" role="group" aria-label="Lowest probability">
        ${LEASTS.map((n) => html`<button key=${n} aria-pressed=${asks.likely === n} onClick=${() => go({ likely: n })}>${n}%</button>`)}</div></div>` : null}
      ${told ? html`<${GroupBy} view=${view} pick=${(by) => go({ by })} />` : null}</div>
    ${error ? html`<section class="ccard cstate" role="alert"><h2>This can't be worked out</h2><p class="error">${error}</p>${some ? html`<button class="btn" onClick=${clear}>Clear filters</button>` : null}</section>` : null}
    ${wait ? html`<${Working}>Working out what each of them could choose. The first time for a model, this takes some seconds…<//>` : null}
    ${view && !error ? html`<div class=${wait ? "cresult cdim" : "cresult"} inert=${wait}>${view.why ? html`<section class="ccard cstate"><h2 class="mono">${soft(view.panel)}</h2>
      <p>What people could choose here can't be shown: ${view.why}${/[.!?]$/.test(view.why) ? "" : "."}</p><p class="mut">Pick another choice model.</p></section>`
      : html`<${Card} key=${view.panel} view=${view} run=${run} filters=${asks.filters} likely=${asks.likely} some=${some} clear=${clear} />`}</div>` : null}`;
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

function Card({ view, run, filters, likely, some, clear }) {
  const [all, setAll] = useState(false);  // the options under their nests
  const { groups, by, options } = view;
  const of = rowsOf(view.table);
  const rows = rowsIn(view, all);
  const never = options.filter((o) => !o.available.some((x) => x > 0) && !o.chosen.some((x) => x > 0));
  const shown = groups.map((g, k) => ({ ...g, k })).filter((g) => g.k === 0 || g.rows > 0);
  const had = likely ? `Realistic (${likely}% or more)` : "Available";
  if (!groups[0].rows) return html`<section class="ccard cstate"><h2>Nobody is left</h2><p class="mut">None of the ${of} that make this choice pass${some ? " these filters" : ""}.</p>${some ? html`<button class="btn strong" onClick=${clear}>Clear filters</button>` : null}</section>`;
  const [read, homes] = view.homes;
  const why = (row) => row.option === null || row.option === undefined ? row.said : html`<a class="cwhy" href=${`#${wholeAddress({ run, model: view.model, option: row.option, filters })}`} title=${`Who chose it, and who did not: ${row.said}`}>${row.said}</a>`;
  return html`<article class="ccard ccould" aria-label=${view.panel}>
    <div class="cpanel-head"><div><h2>What they could choose, and what they chose</h2>
      <p class="mut sm"><span class="mono">${soft(view.panel)}</span>${view.said ? `: ${view.said}` : ""}</p></div>
      <p class="ckey"><span><i class="had"></i>${had}</span><span><i class="took"></i>Chosen</span></p></div>
    <div class="ctable"><table>
      <caption class="sr-only">For each alternative, the share of ${of} in ${run} ${likely ? `for which it was ${real(likely)}` : "that it was available to"}, and the share that chose it</caption>
      <thead><tr><th scope="col">${by ? html`<span class="csmall">by ${by.said.split(",")[0].toLowerCase()}</span>` : ""}</th>${shown.map((g) => html`<th key=${g.k} scope="col" class=${g.rows < FEW ? "few" : ""}><strong>${g.k ? g.said : "Everyone"}</strong><span>${whole(g.rows)} ${of}</span></th>`)}
        <th scope="col" class="cthen">Chosen when ${likely ? "realistic" : "available"}</th></tr></thead>
      <tbody>${rows.map(({ row, nest, under }) => html`<tr key=${`${nest ? "nest " : ""}${row.value}`}><th scope="row" class=${nest ? "cnest" : under ? "cunder" : ""}>${why(row)}</th>
        ${shown.map((g) => html`<${Cell} key=${g.k} row=${row} at=${g.k} of=${of} who=${g.k ? g.said : ""} few=${g.rows < FEW} likely=${likely} />`)}
        <td class="cthen">${share(row.took[0])}</td></tr>`)}</tbody></table></div>
    ${view.nests.length ? html`<button class="link sm" aria-expanded=${all} onClick=${() => setAll(!all)}>${all ? "Show the groups of alternatives only" : `Show all ${options.length - never.length} options`}</button>` : null}
    ${never.length ? html`<p class="mut sm">${likely ? "Never a realistic choice" : "Never available"}: ${never.map((o) => o.said).join(", ")}.</p>` : null}
    ${view.notes.map((note) => html`<p class="cwarn sm" key=${note}>${note}.</p>`)}
    <p class="mut csmall">${read < homes ? `Worked out from ${whole(read)} of the ${whole(homes)} households, evenly picked. ` : ""}Worked out again with the run's own tables and coefficients, as a run keeps only what was chosen.${shown.some((g) => g.rows < FEW) ? ` A faded group has fewer than ${FEW} ${of}.` : ""}</p>
  </article>`;
}

function Cell({ row, at, of, who, few, likely }) {
  const [had, chose, took] = [row.available[at], row.chosen[at], row.took[at]];
  const says = `${row.said}${who ? `, ${who}` : ""}: ${likely ? `${real(likely)} for ${share(had)} of the ${of}` : `available to ${share(had)} of the ${of}`}, and ${share(chose)} chose it${took === null ? "" : `. Of those with it, ${share(took)} chose it`}`;
  const none = !had && !chose;
  return html`<td class=${few ? "few" : ""} title=${says}><span class="cboth"><span class=${none ? "mut" : ""}>${share(had)}</span><strong>${none ? "" : share(chose)}</strong></span>
    <span class="cpair" aria-hidden="true"><i class="had" style=${{ width: `${100 * had}%` }}></i><i class="took" style=${{ width: `${100 * chose}%` }}></i></span></td>`;
}
