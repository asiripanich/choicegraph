// What the Results screen says of many runs: what each study takes as uncertain, side by side, and one row of an open panel
// in every seed and every draw behind it, with the inputs that move it.
import { html, useEffect, useState } from "./vendor/preact-htm.js";
import { api, plural, soft } from "./common.js";
import { axis, colorOf, delta, isShare, Mark, rowName, shown, signed, whole } from "./compare-numbers.js";
import { Visual } from "./visual.js";

const said = (text) => text.replace(/-(?=\d)/g, "\u2212");
const several = (column) => column.kind !== "run";
// whether a row has more to show than its own numbers
export const hasRuns = (columns) => columns.some(several);

// ---------------------------------------------------------------------- what the studies take as uncertain
const LANE = 11;  // the height of a study's line, in pixels

export function Uncertain({ studies, columns }) {
  const there = studies.map((s) => ({ ...s, column: columns.find((c) => c.run === s.name && c.own) })).filter((s) => s.column && s.inputs.length);
  if (!there.length) return null;
  const names = [...new Set(there.flatMap((s) => s.inputs.map((i) => i.input)))];
  const of = (study, name) => study.inputs.find((i) => i.input === name);
  const ends = there.flatMap((s) => s.inputs.flatMap((i) => i.low === null ? [] : [100 * i.low, 100 * i.high]));
  const ax = axis(Math.min(0, ...ends), Math.max(0, ...ends), 4);
  const at = (x) => 100 * (x - ax.a) / (ax.b - ax.a);
  const height = Math.max(26, there.length * LANE + 10);
  const one = there.length === 1;
  const line = (i, study, k) => i && i.low !== null ? html`<b style=${{ top: `${(height - there.length * LANE) / 2 + k * LANE + 3}px`, left: `${at(100 * i.low)}%`, width: `${at(100 * i.high) - at(100 * i.low)}%`, background: colorOf(study.column.slot) }}></b>` : null;
  return html`<details class="ccard cuncertain" data-visual open>
    <summary><${Visual} name="what is uncertain" side /><h2>What is uncertain</h2><span class="mut sm">${one ? "What the study draws anew for each of its runs." : "What each study draws anew for each of its runs."} All else is as the project has it.</span></summary>
    <div class="cchart" style=${{ "--studies": there.length }} role="table" aria-label="What is uncertain">
      <div class="crow first" role="row"><span role="columnheader"><span class="sr-only">Input</span></span><span class="mut cdrawn" role="columnheader">The range drawn, in percent of the project's own value</span>
        ${there.map((s) => html`<span class="cstudy" role="columnheader"><${Mark} slot=${s.column.slot} /> <span class="mono">${soft(s.name)}</span><br /><span class="mut">${s.description ? `${s.description} ` : ""}${plural(s.column.n, "draw")}</span></span>`)}</div>
      ${names.map((name) => html`<div class="crow" role="row" key=${name}><span class="mono cname" role="rowheader">${soft(name)}</span>
        <span class="cplot" aria-hidden="true" style=${{ height: `${height}px` }}>${ends.length ? ax.ticks.map((t) => html`<i class=${t === 0 ? "zero" : ""} style=${{ left: `${at(t)}%` }}></i>`) : null}
          ${there.map((s, k) => line(of(s, name), s, k))}</span>
        ${there.map((s) => { const i = of(s, name); return html`<span class="cstudy" role="cell">${i ? said(i.says) : html`<span class="mut">not varied</span>`}</span>`; })}</div>`)}
      ${ends.length ? html`<div class="crow last" aria-hidden="true"><span></span><span class="caxis">${ax.ticks.map((t) => html`<span style=${{ left: `${at(t)}%` }}>${t === 0 ? "0" : `${signed(t, ax.digits)}%`}</span>`)}</span>${there.map(() => html`<span></span>`)}</div>` : null}
    </div></details>`;
}

// ---------------------------------------------------------------------- one row in every run
const BINS = 110;  // places for a dot along the line
const UP = 6;  // from a dot to the one on top of it, in pixels
const HIGH = 42;  // the most that dots on top of each other take
const INPUTS = 6;  // the inputs drawn

// ask: the question the screen is an answer to, {base, own, runs, filters, anyway, bands}, and when its runs were made; view: "change", or "values"
export function EveryRun({ ask, panel, row, nest, columns, base, view }) {
  const [got, setGot] = useState({});  // {of, answer} or {of, error}, and the question with when its runs were made
  const question = new URLSearchParams({ base: ask.base, bases: JSON.stringify(ask.own), runs: ask.runs.join(","), filters: JSON.stringify(ask.filters), anyway: ask.anyway.join(","), bands: JSON.stringify(ask.bands || {}), panel: panel.name, key: JSON.stringify(row.key), nest: nest ? "1" : "" }).toString();
  const of = JSON.stringify([question, ask.made]);
  useEffect(() => {
    let gone = false;
    api(`dashboard/spread?${question}`).then((answer) => { if (!gone) setGot({ of, answer }); }, (e) => { if (!gone) setGot({ of, error: String(e.message || e) }); });
    return () => { gone = true; };
  }, [of]);
  if (got.of !== of) return html`<p class="mut cevery-run" role="status">Reading every run…</p>`;
  if (got.error) return html`<p class="error cevery-run" role="alert">${got.error}</p>`;
  const change = view === "change";
  const unit = isShare(panel) ? change ? " pts" : "%" : change ? "%" : "";
  const onValue = (v) => isShare(panel) ? 100 * v : v;
  const lanes = [];
  if (!change && got.answer.base.length > 1) lanes.push({ name: "", label: base, slot: -1, kind: "seeds", points: got.answer.base, x: (p) => onValue(p.value) });
  for (const c of columns) {
    const found = got.answer.columns[c.name];
    if (!found || !found.points.length) continue;
    const d = delta(panel, row, c.name);
    if (change && (!d || d.at(1) === null)) continue;  // from 0: it has no percent
    lanes.push({ ...c, ...found, ...(change ? {} : found.of_value), d, x: (p) => change ? d.at(p.change || 0) : onValue(p.value) });
  }
  if (!lanes.length) return html`<p class="mut cevery-run">Nothing to draw: ${rowName(panel, row)} is 0 in ${base}, so a change has no percent. Values shows it.</p>`;
  const own = (l) => change ? l.d.x : row.values[l.name] === null ? null : onValue(row.values[l.name]);
  const xs = lanes.flatMap((l) => [...l.points.map(l.x), own(l)]).filter((x) => x !== null);
  const fine = change || isShare(panel);  // whether a step under 1 says something: axis() has none
  const ax = fine ? tight(change ? [0, ...xs] : xs) : tight(xs);
  const at = (x) => 100 * (x - ax.a) / (ax.b - ax.a);
  const sizes = lanes.flatMap((l) => (l.moved_by || []).slice(0, INPUTS).map((m) => Math.abs(effect(l, m, panel, change))));
  const most = Math.max(...sizes, 1e-12);
  const studies = lanes.some((l) => l.kind === "study");
  const title = `${rowName(panel, row)} in every run${change ? ", as a change" : ""}`;
  return html`<section class=${`cevery-run${studies ? "" : " only"}`} aria-label=${title}>
    <h3>Every run ${change ? html`<span class="mut">${isShare(panel) ? "change in share, percentage points" : "change, percent"}</span>` : null}</h3>
    ${studies ? html`<h3>What moves it <span class="mut">an input from low to high</span></h3>` : null}
    ${lanes.map((l) => html`<${Lane} key=${l.name} lane=${l} at=${at} ax=${ax} change=${change} own=${own(l)} span=${spanOf(l, row, change, onValue)} unit=${unit} panel=${panel} />
      ${studies ? html`<${Movers} lane=${l} change=${change} most=${most} panel=${panel} unit=${isShare(panel) ? " pts" : change ? "%" : ""} />` : null}`)}
    <div class="clane-axis" aria-hidden="true"><span class="caxis">${ax.ticks.map((t) => html`<span style=${{ left: `${at(t)}%` }}>${tick(t, ax.digits, change)}${isShare(panel) && !change ? "%" : ""}</span>`)}</span></div>
    <p class="mut csmall cevery-note">${note(lanes, studies)}</p>
  </section>`;
}

// the range that the panel shows for this column, on the axis of the lanes
function spanOf(lane, row, change, onValue) {
  if (change) return lane.d.lo === null ? null : [lane.d.lo, lane.d.hi];
  const span = row.spans[lane.name];
  return span ? span.map(onValue) : null;
}

function note(lanes, studies) {
  const seeds = lanes.some((l) => l.kind === "seeds");
  const held = [...new Set(lanes.filter((l) => l.kind === "study").map((l) => (l.range || "").replace(/ of its [\d,]+ runs?$/, "")))].filter(Boolean);
  return [
    "A dot is one run.",
    held.length ? `The shade holds ${held.join(" or ")} of a study's runs.` : "",
    seeds ? "The shade of seeds is where their mean lies, 95 times in 100: they differ by chance alone." : lanes.some((l) => l.kind === "run") ? "The shade of one run is where the average of many runs lies, 95 times in 100: chance alone." : "",
    "The upright line is the number in the table.",
    studies ? "The percent beside an input is its share of the ups and downs. A pale bar could be chance." : "",
  ].filter(Boolean).join(" ");
}

function tick(t, digits, change) {
  const text = Math.abs(t).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return t < 0 ? `\u2212${text}` : change && t > 0 ? `+${text}` : text;
}

// an axis as wide as the numbers are, whatever their size: {a, b, ticks, digits}
export function tight(xs, n = 5) {
  const lo = Math.min(...xs);
  const hi = Math.max(...xs);
  const wide = hi - lo || Math.abs(hi) * 0.1 || 1;
  const raw = wide / n;
  const m = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((k) => k * m).find((s) => s >= raw * 0.999);
  const a = Math.floor((lo - wide * 0.02) / step) * step;
  const b = Math.ceil((hi + wide * 0.02) / step) * step;
  const ticks = [];
  for (let i = 0; a + i * step <= b + step / 1000; i++) { const t = a + i * step; ticks.push(Math.abs(t) < step / 1000 ? 0 : t); }
  return { a, b, ticks, digits: Math.max(0, -Math.floor(Math.log10(step) + 1e-9)) };
}

function Lane({ lane, change, at, ax, own, span, unit, panel }) {
  const color = colorOf(lane.slot);
  const count = new Map();
  const dots = lane.points.map((p) => {
    const x = lane.x(p);
    const bin = Math.round(at(x) / 100 * BINS);
    const k = count.get(bin) || 0;
    count.set(bin, k + 1);
    return { p, x, bin, k };
  });
  const tall = Math.max(...count.values(), 1);
  const up = Math.min(UP, HIGH / tall);
  const height = Math.max(20, tall * up + 12);
  const all = lane.points.map(lane.x);
  const what = lane.kind === "study" ? "draw" : "seed";
  const n = (x) => change ? signed(x) : unit ? x.toFixed(1) : shown(x, panel);
  const from = n(Math.min(...all));
  const to = n(Math.max(...all));
  const says = from === to ? `all ${Math.min(...all) === Math.max(...all) ? "" : "about "}${from}${unit}` : `${from} to ${to}${unit}`;
  return html`<div class="clane">
    <p class="clane-of"><${Mark} slot=${lane.slot} /> <span class="mono">${soft(lane.label)}</span> <span class="mut">${plural(lane.points.length, what)}, ${says}</span></p>
    <div class="cplot" style=${{ height: `${height}px` }} aria-hidden="true">
      ${ax.ticks.map((t) => html`<i class=${t === 0 && ax.a < 0 ? "zero" : ""} style=${{ left: `${at(t)}%` }}></i>`)}
      ${span ? html`<b class="cshade" style=${{ left: `${at(span[0])}%`, width: `${Math.max(0, at(span[1]) - at(span[0]))}%`, background: color }}></b>` : null}
      ${own === null ? null : html`<b class="cnow" style=${{ left: `${at(own)}%`, background: color }}></b>`}
      ${dots.map(({ p, x, bin, k }) => html`<s style=${{ left: `${100 * bin / BINS}%`, bottom: `${3 + k * up}px`, background: color }} title=${`${p.run}: ${n(x)}${unit}`}></s>`)}
    </div></div>`;
}

// what a row goes by, in the unit of the lanes
const effect = (lane, m, panel, change) => change ? lane.d.at(m.effect) : isShare(panel) ? 100 * m.effect : m.effect;

function Movers({ lane, change, most, panel, unit }) {
  if (lane.kind !== "study") return html`<p class="mut cmoves sm">Seeds have the same inputs.</p>`;
  const x = lane.points.map(lane.x);
  if (Math.min(...x) === Math.max(...x)) return html`<p class="mut cmoves sm">No input moves it.</p>`;
  if (!lane.moved_by.length) return html`<p class="mut cmoves sm">It takes ${lane.needed} draws to say what moves a row of this study; there are ${lane.points.length}.</p>`;
  const some = lane.moved_by.slice(0, INPUTS);
  const rest = lane.moved_by.length - some.length;
  return html`<div class="cmoves"><ul>${some.map((m) => {
    const x = effect(lane, m, panel, change);
    const wide = 50 * Math.abs(x) / most;
    const size = signed(x) + unit;
    return html`<li key=${m.input} class=${m.said ? "" : "cpale"} title=${m.said ? null : "An input that does nothing could have this share by chance"}><span class="mono">${soft(m.input)}</span>
      <span class="cmove" aria-hidden="true"><i></i><b style=${{ left: `${m.among || x < 0 ? 50 - (m.among ? wide / 2 : wide) : 50}%`, width: `${wide}%`, background: colorOf(lane.slot) }}></b></span>
      <span class="cnum">${m.among ? size.replace(/^[+\u2212]/, "") : size}</span><span class="cnum mut">${Math.max(0, Math.round(100 * m.share))}%</span></li>`;
  })}</ul>
    ${rest || lane.explained !== null && lane.explained < 0.5 ? html`<p class="mut csmall">${rest ? `${whole(rest)} more moved it less. ` : ""}${lane.explained < 0.5 ? lane.moved_by.length > 1 ? "One by one the inputs explain less than half of it: they act together, or it bends or jumps." : "It does not follow a straight line: it bends or jumps." : ""}</p>` : null}</div>`;
}
