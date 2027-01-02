// What `choicegraph validate` found of the base run, on the Results screen: how many measures are inside their limits,
// a bar for each, and its rows, as a table, a grid by area or dots of counts. The numbers come from ui/validation_setup.py.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { apart, value } from "./calibration.js";
import { api, coded, first, focusNow } from "./common.js";
import { Comparing, useValidating } from "./run-validation.js";
import { AreaMap, CountsMap } from "./validation-maps.js";
import { Visual } from "./visual.js";

const OUTS = 5;  // the rows outside that the top names
const LONG = 30;  // a table with more rows than this shows the furthest off
const AREAS = 10;  // areas of a grid that show at first
const ACROSS = 6;  // more values than this beside an area stand in a long table
const DOTS = 2000;  // more counts than this are thinned out
const REACH = 1.6;  // the most limits a bar reaches
const LINE = 58;  // percent of the way along a bar where the limit is
const MINUS = "\u2212";

export function useValidation({ on, run, made, signature }) {
  const [found, setFound] = useState(null);
  const [again, setAgain] = useState(0);
  useEffect(() => {
    if (!on) return;
    let live = true;
    api(`validation/results?run=${encodeURIComponent(run)}`).then((its) => live && setFound(its), (e) => live && setFound({ run, failed: String(e.message || e) }));
    return () => { live = false; };
  }, [on, run, made, signature, again]);
  return { found: found && found.run === run ? found : null, again: () => setAgain((n) => n + 1) };
}

const far = (ratio) => ratio === null || ratio === undefined ? Infinity : ratio;  // a row the model has no value for
const group = (x) => x.toLocaleString("en-US", { maximumFractionDigits: Math.abs(x) >= 100 ? 0 : Math.abs(x) >= 10 ? 1 : 2 });
const points = (x) => { const v = 100 * x, text = Math.abs(v).toFixed(1); return `${Number(text) === 0 ? "" : v > 0 ? "+" : MINUS}${text}`; };
const signed = (x) => `${x > 0 ? "+" : x < 0 ? MINUS : ""}${group(Math.abs(x))}`;
const amount = (x, m) => x === null ? "none" : m.kind === "shares" ? value(x, { share: true }) : m.kind === "counts" ? group(Math.round(x)) : group(x);
const inside = (a, b) => b ? ` (${(100 * Math.abs(a) / b).toFixed(1)}%)` : "";
const offBy = (r, m) => r.gap === null ? "" : m.kind === "shares" ? apart(r.gap, { share: true }) : `${signed(r.gap)}${inside(r.gap, r.observed)}`;
// as a word reads in the middle of a sentence; AM and CBD stay as they are
const mid = (s) => /^[A-Z][a-z]/.test(s) ? s[0].toLowerCase() + s.slice(1) : s;
const limitOf = (r, m) => {
  if (m.kind === "shares") return apart(r.tolerance, { share: true }, false).replace(/ points?$/, "").replace(/\.0+$/, "");
  const own = m.limits.tolerance;
  return typeof own === "string" ? own : group(r.tolerance);
};
// a row of a survey's share with few behind it is held no tighter than twice its sampling error
const widened = (r, m) => m.kind === "shares" && typeof m.limits.tolerance === "number" && r.tolerance !== null && r.tolerance > m.limits.tolerance * 1.001;
const percent = (x) => `${(100 * x).toFixed(1).replace(/\.0$/, "")}%`;

// ---------------------------------------------------------------------- the whole
// measure: the one that was opened last, which the address keeps; at(name): puts it there. maps: the measures that show as a map, which it keeps too; show(name, on) changes them; go: goes to another page of Results
export function Validation({ found, again, maps, measure, at, go }) {
  const job = useValidating(again);
  const [open, setOpen] = useState(null);  // the measures that are open; null: as at first
  const ready = Boolean(found && !found.failed), clicked = useRef("");  // the measure that a click here put in the address
  useEffect(() => { if (ready && measure && measure !== clicked.current && found.measures.some((m) => m.name === measure)) see(measure); clicked.current = ""; }, [ready, measure]);
  if (!found) return html`<p class="mut" aria-busy="true">Reading what was compared…</p>`;
  if (found.failed) return html`<p class="error" role="alert">${found.failed}</p>`;
  const own = found.measures.filter((m) => m.group !== "used");  // the homes a survey keeps aside count too
  const used = found.measures.filter((m) => m.group === "used");
  const good = own.filter((m) => m.inside).length;
  const all = own.length > 0 && good === own.length;
  const worst = own.filter((m) => !m.inside).sort((a, b) => far(b.gap_in_limits) - far(a.gap_in_limits))[0];
  const shown = open || new Set([...(worst ? [worst.name] : []), ...maps]);  // those that show a map are open
  const show = (name, on) => go({ maps: on ? [...maps, name] : maps.filter((n) => n !== name) });
  const drawn = { run: found.run, made: found.when, roads: found.roads, maps, show, go };
  const toggle = (name) => {
    const on = !shown.has(name), now = on ? name : measure === name ? "" : measure;
    setOpen(new Set(on ? [...shown, name] : [...shown].filter((n) => n !== name)));
    clicked.current = now;
    at(now);
  };
  function see(name) {  // also from the effect above
    setOpen(new Set([...shown, name]));
    requestAnimationFrame(() => { const row = document.getElementById(`va-${name}`); if (row) { row.scrollIntoView({ block: "start" }); focusNow(row.querySelector("button")); } });
  }
  const outs = own.filter((m) => !m.inside).flatMap(outsideOf).sort((a, b) => b.ratio - a.ratio);
  const estimated = used.every((m) => m.used_because.every((why) => why.includes("estimations/")));
  return html`<div class="calib vres">
    ${found.stale || job.going || job.failed ? html`<div class="fit care va-old" role="status"><p>The observed data or their limits have changed since this was compared.</p>
      ${job.going ? null : html`<button class="btn" onClick=${job.start}>Compare again</button>`}<${Comparing} job=${job} /></div>` : null}
    <section class="card wide verdict" aria-label="How close the base is">
      <p>How close is the base to data that no calibration or estimation used?</p>
      ${own.length ? html`<p class="vbig"><strong class=${all ? "vmet" : "voff"}>${good} of ${own.length}</strong> ${own.length === 1 ? "measure" : "measures"} inside your limits</p>
        <div class="vbar" aria-hidden="true"><i style=${{ width: `${100 * good / own.length}%` }}></i></div>`
      : html`<p>No independent measure: every one compared here is of data that a calibration or estimation used.</p>`}
      ${outs.length ? html`<h3>Outside</h3><ul class="vleft">${outs.slice(0, OUTS).map((o) => html`<li><${Diamond} /><span><${Sentence} o=${o} /></span></li>`)}</ul>
        ${outs.length > OUTS ? html`<p class="sm"><button class="link" onClick=${() => see(outs[OUTS].m.name)}>and ${outs.length - OUTS} more</button></p>` : null}` : null}
    </section>
    ${found.cannot.length || found.warnings.length ? html`<div class="cwarned" role="note">
      ${found.cannot.map((c) => html`<p key=${c.measure}><b>${c.said}</b> could not be compared, so it is not counted as inside: ${coded(c.why)}</p>`)}
      ${found.warnings.map((w) => html`<p key=${w}>${coded(w)}</p>`)}</div>` : null}
    ${own.length ? html`<${Measures} title="Each measure" says=${html`A bar that ends in the green is inside your limit. <span data-no-picture>Click a measure to see its rows.</span>${own.some((m) => m.apart !== null) ? " The mark | is the rest of the survey, against the same homes." : ""}`} these=${own} shown=${shown} toggle=${toggle} drawn=${drawn} />` : null}
    ${used.length ? html`<${Measures} title=${estimated ? "Used in estimation" : "Used in calibration"} says="The model was moved towards these data, so being inside says little. They are not counted above." these=${used} shown=${shown} toggle=${toggle} drawn=${drawn} />` : null}
  </div>`;
}

const Diamond = () => html`<svg class="cmark" viewBox="0 0 12 12" aria-hidden="true"><path d="M6 .8 11.2 6 6 11.2 .8 6Z" fill="var(--bad)" /></svg>`;

// what is outside of a measure that is: its rows, and its RMSE
function outsideOf(m) {
  const limit = m.limits.rmse_limit;
  const mean = limit !== null && (m.rmse === null || m.rmse > limit) ? [{ m, ratio: m.rmse === null ? Infinity : m.rmse / limit }] : [];
  return [...mean, ...m.rows.filter((r) => r.use && r.inside === false).map((r) => ({ m, r, ratio: far(r.ratio) }))];
}

function Sentence({ o: { m, r } }) {
  if (!r) return html`${m.said}: <b>RMSE is ${m.rmse === null ? "not known" : percent(m.rmse)}</b> of the mean count. <span class="mut">Your limit is ${percent(m.limits.rmse_limit)}.</span>`;
  // an area that is a number, or yes or no, says which column it is of
  const bare = m.area && /^(-?\d|yes$|no$)/.test(r.said[0]);
  const name = bare ? `${m.heads[1]} ${r.said.slice(1).map(mid).join(", ")} (${mid(m.heads[0])}: ${r.said[0]})` :
    [m.area && m.area.zone ? `${m.heads[1]} in ${r.said[0]}` : m.said, ...(m.area && m.area.zone ? r.said.slice(1) : r.said).map(mid)].join(", ");
  const model = r.model === null ? "nothing" : amount(r.model, m);
  const geh = m.limits.geh !== null;
  return html`${name}: <b>${model}</b>${m.kind === "counts" && r.model !== null ? " vehicles" : ""} in the model, ${amount(r.observed, m)} ${m.kind === "counts" ? "counted" : "observed"}.${" "}
    <span class="mut">${r.gap === null ? "" : geh ? `GEH is ${r.geh === null ? "not known" : r.geh.toFixed(1)}, and your limit is ${m.limits.geh}.` :
      `Off by ${m.kind === "shares" ? apart(r.gap, { share: true }, false) : `${group(Math.abs(r.gap))}${inside(r.gap, r.observed)}`}, and your limit is ${limitOf(r, m)}${widened(r, m) ? " (wider, as few were surveyed)" : ""}.`}
      ${r.rest !== null && r.tolerance !== null && Math.abs(r.rest - r.observed) > r.tolerance ? ` The rest of the survey is outside it too, at ${amount(r.rest, m)}.` : ""}</span>`;
}

// ---------------------------------------------------------------------- one bar each
function Measures({ title, says, these, shown, toggle, drawn }) {
  return html`<section class="card wide" data-visual aria-label=${title}><${Visual} name=${title.toLowerCase()} side /><h2>${title}</h2><p class="mut sm">${says}</p>
    <div class="va-chart">
      <div class="va-r va-head" aria-hidden="true"><span></span><span class="va-p"><span>your limit</span></span><span></span></div>
      ${these.map((m) => html`<${Measure} key=${m.name} m=${m} open=${shown.has(m.name)} toggle=${() => toggle(m.name)} drawn=${drawn} />`)}
    </div></section>`;
}

function Measure({ m, open, toggle, drawn }) {
  const x = m.gap_in_limits, over = x === null || x > REACH;
  return html`<div class="va-m" id=${`va-${m.name}`}>
    <div class="va-r" onClick=${toggle}>
      <div><button class="va-name" aria-expanded=${open} onClick=${(e) => { e.stopPropagation(); toggle(); }}><span aria-hidden="true">${open ? "▾" : "▸"}</span> ${m.said}</button>
        <small>${[m.kind === "counts" ? howAdded(m) : "", m.group === "used" ? m.chip : m.source].filter(Boolean).join(" · ")}</small></div>
      <span class="va-p" aria-hidden="true"><em></em><i class=${m.inside ? "" : "bad"} style=${{ width: `${Math.min(x === null ? REACH : x, REACH) * LINE}%` }}></i>
        ${m.apart === null ? null : html`<b style=${{ left: `${Math.min(m.apart, REACH) * LINE}%` }}></b>`}</span>
      <span class=${m.inside ? "va-word mut" : "va-word va-bad"}>${m.inside ? "inside" : "outside"}${over ? html`<small>${x === null ? "no model value" : `${x.toFixed(1)} times the limit`}</small>` : null}</span>
    </div>
    ${open ? html`<div class="va-open" data-visual><${Visual} name=${m.said} side><h2>${m.said}</h2><//><${Opened} m=${m} drawn=${drawn} /></div>` : null}
  </div>`;
}

// how the counts of a measure are added up, which tells two measures of one file apart
const howAdded = (m) => m.one_by_one ? "one by one" : `by ${m.columns.filter((c) => c !== "link_id").map((c) => c.replace(/_/g, " ")).join(" and ") || "nothing"}`;

// what an open measure shows: its numbers, or, where it can be drawn, a map of them
function Opened({ m, drawn }) {
  const across = m.area ? new Set(m.rows.map((r) => r.key[1])).size : 0;
  const grid = m.area && across <= ACROSS;
  const dots = m.one_by_one && m.pairs;
  const noun = m.kind === "counts" ? "counts" : "rows";
  const mappable = !!m.map || m.kind === "counts" && drawn.roads && m.rows.some((r) => r.links);
  const onMap = mappable && drawn.maps.includes(m.name);
  const other = dots ? "Plot" : "Table";
  const wider = m.rows.some((r) => widened(r, m));
  return html`${m.apart === null || m.apart <= 1 ? null : html`<p class="va-src">The rest of the survey misses your limit too, so this limit is tighter than the survey can tell.</p>`}
    <p class="va-src">${first(m.limit)}${wider ? ", wider where few were surveyed" : ""}.${m.limits.rmse_limit !== null && m.rmse !== null ? ` It is ${percent(m.rmse)}.` : ""}${m.rows_inside !== null ? ` ${m.rows_inside} of ${m.rows_used}${grid ? "" : ` ${noun}`} inside.` : ""}
      ${onMap ? "" : grid ? " In each cell: the model's share, and how far it is from the observed one." : dots ? " A dot is one count, and on the dashed line the model has as many vehicles as were counted." : ""}</p>
    ${mappable ? html`<div class="cviews va-switch" role="group" aria-label=${`${other} or map`}><button aria-pressed=${!onMap} onClick=${() => onMap && drawn.show(m.name, false)}>${other}</button>
      <button aria-pressed=${onMap} onClick=${() => onMap || drawn.show(m.name, true)}>Map</button></div>` : null}
    ${onMap ? m.map ? html`<${AreaMap} m=${m} run=${drawn.run} made=${drawn.made} />` : html`<${CountsMap} m=${m} run=${drawn.run} made=${drawn.made} go=${drawn.go} />`
      : grid ? html`<${Grid} m=${m} />` : dots ? html`<${Scatter} m=${m} /><${Worst} m=${m} />` : html`<${Rows} m=${m} />`}
    ${m.more ? html`<p class="mut sm">and ${m.more.toLocaleString()} more rows, in rows.csv</p>` : null}`;
}

// ---------------------------------------------------------------------- a table
function Table({ m, rows, named }) {
  const counts = m.kind === "counts", rest = rows.some((r) => r.rest !== null);
  return html`<div class="table-wrap"><table>
    <thead><tr>${m.heads.map((h) => html`<th>${h}</th>`)}<th class="r">${counts ? "Counted" : rest ? "Kept aside" : "Observed"}</th><th class="r">Model</th><th class="r">Off by</th></tr></thead>
    <tbody>${rows.map((r) => html`<tr key=${r.key.join("|")} class=${r.use ? "" : "mut"}>
      ${(named ? named(r) : r.said).map((s) => html`<td>${first(s)}</td>`)}
      <td class="r">${amount(r.observed, m)}${rest ? html`<small class="va-rest">rest ${amount(r.rest, m)}</small>` : null}</td><td class="r"><b>${amount(r.model, m)}</b></td>
      <td class=${r.inside === false ? "r va-bad" : "r"}>${r.use ? offBy(r, m) : "not used"}</td></tr>`)}</tbody></table></div>`;
}

const furthest = (a, b) => (b.ratio ?? Math.abs(b.gap || 0)) - (a.ratio ?? Math.abs(a.gap || 0));

function Rows({ m }) {
  const [all, setAll] = useState(false);
  const long = m.rows.length > LONG;
  const grouped = m.area ? [...m.rows].sort((a, b) => a.said[0].localeCompare(b.said[0])) : m.rows;
  const rows = long && !all ? [...m.rows].sort(furthest).slice(0, LONG) : grouped;
  return html`<${Table} m=${m} rows=${rows} />
    ${long ? html`<p class="sm"><button class="link" aria-expanded=${all ? "true" : "false"} onClick=${() => setAll(!all)}>${all ? "Show the furthest off" : `Show all ${m.rows.length} rows`}</button></p>` : null}`;
}

function Worst({ m }) {
  const rows = m.rows.filter((r) => r.use).sort((a, b) => Math.abs(far(b.gap)) - Math.abs(far(a.gap))).slice(0, 10);
  return html`<h3>${rows.length < 10 ? "Furthest off first" : "The 10 furthest off"}</h3><${Table} m=${m} rows=${rows} />`;
}

// ---------------------------------------------------------------------- by area: areas down, values across
function Grid({ m }) {
  const [all, setAll] = useState(false);
  const values = [], areas = new Map();
  for (const r of m.rows) {
    const [area, value_] = r.key;
    if (!values.some((v) => v.key === value_)) values.push({ key: value_, said: r.said[1] });
    const its = areas.get(area) || { key: area, said: r.said[0], cells: {}, worst: 0 };
    its.cells[value_] = r;
    if (r.use) its.worst = Math.max(its.worst, far(r.ratio));
    areas.set(area, its);
  }
  const ordered = [...areas.values()].sort((a, b) => b.worst - a.worst);
  return html`<div class="table-wrap"><table class="va-grid">
    <thead><tr><th rowspan="2">${m.heads[0]}</th><th class="va-across" colspan=${values.length}>${m.heads[1]}</th></tr>
      <tr>${values.map((v) => html`<th class="r">${first(v.said)}</th>`)}</tr></thead>
    <tbody>${(all ? ordered : ordered.slice(0, AREAS)).map((a) => html`<tr key=${a.key}><th>${a.said}</th>
      ${values.map((v) => {
        const r = a.cells[v.key];
        return r ? html`<td class=${r.inside === false ? "r va-out" : "r"} title=${`${amount(r.observed, m)} observed`}>${amount(r.model, m)}<small>${r.gap === null ? "" : m.kind === "shares" ? points(r.gap) : signed(r.gap)}</small></td>`
          : html`<td class="r mut">–</td>`;
      })}</tr>`)}</tbody></table></div>
    ${ordered.length > AREAS ? html`<p class="sm"><button class="link" aria-expanded=${all ? "true" : "false"} onClick=${() => setAll(!all)}>${all ? "Show fewer" : `and ${ordered.length - AREAS} more`}</button></p>` : null}`;
}

// ---------------------------------------------------------------------- counts one by one: the model against what was counted
const nice = (v) => { const ten = 10 ** Math.floor(Math.log10(v)); return [1, 2, 3, 4, 5, 6, 8, 10].map((k) => k * ten).find((x) => x >= v); };

function Scatter({ m }) {
  const pairs = m.pairs.filter((p) => p.observed !== null && p.model !== null);
  if (!pairs.length) return null;
  const step = Math.ceil(pairs.length / DOTS), drawn = step > 1 ? pairs.filter((_, i) => i % step === 0) : pairs;
  const periods = [...new Set(pairs.map((p) => p.period))], coloured = periods.length <= 4;
  const top = nice(pairs.reduce((most, p) => Math.max(most, p.observed, p.model), 1));
  const size = 300, left = 22, over = 6;
  const x = (v) => left + size * v / top, y = (v) => over + size - size * v / top;
  const total = pairs.length + (m.pairs_more || 0);
  return html`<svg class="va-sc" viewBox=${`0 0 ${left + size + over} ${size + over + 24}`} role="img" aria-label=${`Model against counted, ${total} counts`}>
      <path d=${`M${x(0)} ${y(top)} V${y(0)} H${x(top)}`} class="va-axis" />
      <path d=${`M${x(0)} ${y(0)} L${x(top)} ${y(top)}`} class="va-equal" />
      ${drawn.map((p) => html`<circle cx=${x(p.observed)} cy=${y(p.model)} r="3.2" class=${`va-d${coloured ? periods.indexOf(p.period) : 0}`}><title>${`Road ${p.link}, ${p.period}: ${group(p.model)} in the model, ${group(p.observed)} counted`}</title></circle>`)}
      ${coloured && periods.length > 1 ? periods.map((p, i) => html`<g key=${p}><circle cx=${left + 14} cy=${over + 10 + 18 * i} r="4" class=${`va-d${i}`} /><text x=${left + 24} y=${over + 14 + 18 * i}>${p}</text></g>`) : null}
      <text x=${x(top)} y=${size + over + 18} text-anchor="end">counted, up to ${top.toLocaleString("en-US")} vehicles</text>
      <text transform=${`translate(${left - 8} ${over + size / 2}) rotate(-90)`} text-anchor="middle">model</text>
    </svg>
    ${step > 1 || m.pairs_more ? html`<p class="mut sm">${drawn.length.toLocaleString()} of ${total.toLocaleString()} counts drawn</p>` : null}`;
}
