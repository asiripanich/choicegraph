// The report of a calibration, on the Results screen: how many target rows are met, how far each was and is from its
// target, and what the calibration changed. The numbers come from ui/calibration_results.py.
import { html, useState } from "./vendor/preact-htm.js";
import { api, first, labelOf, plural } from "./common.js";
import { BASE } from "./compare-numbers.js";
import { CALIBRATE, Next, point } from "./next-steps.js";
import { Table } from "./runs.js";
import { Visual } from "./visual.js";

const LONG = 12;  // a target with more rows than this shows those that were or are off
const OFF = 5;  // the rows still off that the top of the page names
const FAR = 6;  // the most tolerances the plot reaches: a row further off stands at its edge
const MINUS = "\u2212";

const group = (x, d) => x.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
const minus = (text) => text.replace("-", MINUS);
const digits = (a) => a >= 100 || a === 0 ? 0 : a >= 10 ? 1 : a >= 1 ? 2 : 3;

// a value of a target: a share in percent, a count whole, any other number to three digits or so
export const value = (x, t) => x === null ? "none" : minus(t.share ? `${group(100 * x, 1)}%` : group(x, t.value === "count" ? 0 : digits(Math.abs(x))));
// a difference between two values, in points for a share
export function apart(x, t, sign = true, more = false) {
  const v = Math.abs(t.share ? 100 * x : x);
  const text = t.share ? group(v, more || v < 0.095 && v >= 0.005 ? 2 : 1) : group(v, t.value === "count" ? 0 : digits(v));
  return `${!sign || !Number(text.replace(/,/g, "")) ? "" : x > 0 ? "+" : MINUS}${text}${t.share ? text === "1.0" ? " point" : " points" : ""}`;
}
const shifted = (x) => `${x > 0 ? "+" : x < 0 ? MINUS : ""}${Math.abs(x).toFixed(3)}`;
// how far a row is off, with one digit more where the tolerance would read the same
const offBy = (r, t, sign) => apart(r.after - r.target, t, sign, !r.met && off(r) < 1.1);
const off = (r) => r.after === null ? 0 : Math.abs(r.after - r.target) / r.tolerance;

// accepted(changes): its numbers were made the project's own
export function Calibration({ c, open, compare, accepted }) {
  const calibrated = c.targets.filter((t) => t.calibrated);
  const only = c.targets.filter((t) => !t.calibrated);
  const { is } = c.standing, left = c.rows - c.met;
  return html`<div class="calib">
    ${is === "kept" ? html`<${Next} way=${CALIBRATE} at=${3} says=${left ? `decide about the ${plural(left, "row")} still off` : "see what else the new coefficients move"}
      more=${left ? "Why it ended is below. Change the calibration and run it again, or accept the coefficients as they are." : "If you like them, accept them: only then does your project change."}>
      <button class="link" onClick=${() => point(".vnext .btn.strong")}>Where do I accept?</button>${compare ? html`<button class="btn strong" onClick=${compare}>Compare the runs</button>` : null}</${Next}>` :
      is === "accepted" ? html`<${Next} way=${CALIBRATE} at=${5} says="go on with your project" more="Every new run and scenario uses these coefficients now." />` : null}
    <${Verdict} c=${c} targets=${calibrated} compare=${compare} accepted=${accepted} />
    <section class="card wide" data-visual aria-label="Targets">
      <${Visual} name="targets before and after" side /><h2>Before and after</h2>
      <${Key} few=${Math.max(0, ...calibrated.flatMap((t) => t.rows.map((r) => r.few)))} />
      ${calibrated.map((t) => html`<${TargetRows} key=${t.name} t=${t} shifts=${c.shifts} />`)}
    </section>
    <${Changed} shifts=${c.shifts} warned=${[...c.few, ...c.loose]} open=${open} />
    ${only.length ? html`<section class="card wide" data-visual aria-label="Only reported"><${Visual} name="only reported" side /><h2>Only reported</h2>
      <p class="mut sm">The calibration did not aim at these (<span class="mono">objective: false</span>). They are as the runs drew them: the project as it was, and this run.</p>
      ${only.map((t) => html`<${TargetRows} key=${t.name} t=${t} shifts=${[]} />`)}</section>` : null}
    ${c.watched.length ? html`<section class="card wide"><h2>Watched</h2>${c.watched.map((t) => html`<details class="summary">
      <summary><span class="mono">${t.name}</span> <span class="mut sm">${plural(t.height, "row")}, before and after</span></summary><${Table} t=${t} /></details>`)}</section>` : null}
    <${Passes} c=${c} />
  </div>`;
}

// ---------------------------------------------------------------------- the answer first
function Verdict({ c, targets, compare, accepted }) {
  const all = c.met === c.rows;
  const left = targets.flatMap((t) => t.rows.filter((r) => !r.met).map((r) => ({ t, r }))).sort((a, b) => off(b.r) - off(a.r));
  const part = (n) => `${c.rows ? 100 * n / c.rows : 0}%`;
  return html`<section class="card wide verdict">
    ${c.description ? html`<p>${first(c.description)}</p>` : null}
    <p class="vbig"><strong class=${all ? "vmet" : "voff"}>${c.met} of ${c.rows}</strong> target rows met <span class="mut">${c.met_before} before</span></p>
    <div class="vbar" aria-hidden="true"><i style=${{ width: part(c.met) }}></i><b style=${{ left: part(c.met_before) }}></b></div>
    ${left.length ? html`<h3>Still off</h3>
      <ul class="vleft">${left.slice(0, OFF).map(({ t, r }) => html`<li><${Dot} met=${false} /><span>${first(r.said.join(", ")) || t.name}: <b>${value(r.after, t)}</b> against a target of ${value(r.target, t)}. <span class="mut">Off by ${offBy(r, t, false)}, and the tolerance is ${apart(r.tolerance, t, false)}.${r.few ? html` Few observations are behind the target: <${Sample} r=${r} />.` : null}</span></span></li>`)}</ul>
      ${left.length > OFF ? html`<p class="mut sm">and ${left.length - OFF} more, below</p>` : null}
      <p class="mut sm">Why it ended: ${c.reason}, after ${plural(c.passes.length, "pass").replace("passs", "passes")}.</p>` : null}
    ${c.apart.length ? html`<div class="fit bad">This run drew ${c.apart.length === 1 ? "a row" : "rows"} further from the calibrated values than chance explains: ${c.apart.join("; ")}.</div>` : null}
    <${Standing} c=${c} compare=${compare} accepted=${accepted} />
  </section>`;
}

function Standing({ c, compare, accepted }) {
  const { is, run } = c.standing;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const accept = async () => {
    setBusy(true);
    setError(null);
    try { accepted((await api("calibration", { op: "accept", name: c.name, run })).changes); } catch (e) { setError(String(e.message || e)); }
    setBusy(false);
  };
  const scenario = html`<span class="mono">${c.name}</span>`;
  if (is === "kept") return html`<div class="fit vnext"><p><b>Your project has not changed.</b> The new coefficients wait in the scenario ${scenario}. ${compare ? html`<button class="link" onClick=${compare}>See what else they move</button>` : null}</p>
    ${error ? html`<p class="cs-why" role="alert">${error}</p>` : null}
    <div class="run-tools"><button class="btn strong" disabled=${busy} onClick=${accept}>${busy ? "Accepting…" : "Accept these coefficients"}</button><span>They become the project's own. The changes list on Models can take them back.</span></div></div>`;
  if (is === "accepted") return html`<div class="fit good vnext"><b>Accepted.</b> The project now has these coefficients. You can still change each of them on Models.</div>`;
  if (is === "replaced") return html`<div class="fit vnext">The scenario ${scenario} now holds the coefficients of <span class="mono">runs/${run}</span>, a later calibration.</div>`;
  if (is === "dropped") return html`<div class="fit vnext">The project does not have these coefficients: its coefficients changed since, or the scenario ${scenario} was taken away. Calibrate again to use them.</div>`;
  if (is === "nothing") return html`<div class="fit vnext">No coefficient moved, so there is nothing to accept.</div>`;
  return null;
}

// ---------------------------------------------------------------------- the targets
const Dot = ({ met, before }) => before ? html`<svg class="cmark" viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="4" fill="var(--page)" stroke=${BASE} stroke-width="1.6" /></svg>` :
  met ? html`<svg class="cmark" viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="4.6" fill="var(--good)" /></svg>` :
  html`<svg class="cmark" viewBox="0 0 12 12" aria-hidden="true"><path d="M6 .8 11.2 6 6 11.2 .8 6Z" fill="var(--bad)" /></svg>`;

// the observations behind a target, marked where a calibration warns that they are few
const ofAll = (r) => r.whole !== null && group(r.whole, 0) !== group(r.sample, 0) ? `${group(r.sample, 0)} of ${group(r.whole, 0)} observations` : "";
export const Sample = ({ r }) => r.few ? html`<b class=${`vfew${r.few > 1 ? " far" : ""}`} title=${`${ofAll(r) ? `${ofAll(r)}. ` : ""}One standard error is ${group(100 * r.error, 0)}% of the target`}>${group(r.sample, 0)}<span class="sr-only">, ${r.few > 1 ? "far too few" : "few"}</span></b>` : r.sample === null ? "" : html`<span title=${ofAll(r)}>${group(r.sample, 0)}</span>`;

const Key = ({ few }) => html`<div class="clegend"><span><${Dot} before=${true} />before</span><span><${Dot} met=${true} />after, met</span><span><${Dot} met=${false} />after, still off</span>
  <span><i class="vband"></i>inside the tolerance</span>${few ? html`<span><b class="vfew">123</b>a small sample: the target itself is unsure</span>` : null}${few > 1 ? html`<span><b class="vfew far">123</b>far too small</span>` : null}
  <span class="mut" data-no-picture>Click a row to see what moved it.</span></div>`;

function TargetRows({ t, shifts }) {
  const [all, setAll] = useState(false);
  const [picked, setPicked] = useState(null);
  const was = t.rows.filter((r) => !r.met || !r.met_before);
  const fold = t.rows.length > LONG && was.length < t.rows.length;
  const rows = fold && !all ? was : t.rows;
  const met = t.rows.filter((r) => r.met).length;
  const thin = t.rows.filter((r) => r.few && !was.includes(r)).length;
  const wide = [...new Set(t.rows.map((r) => r.tolerance))];
  const far = Math.max(1.6, ...t.rows.flatMap((r) => [r.before, r.after].filter((v) => v !== null).map((v) => Math.abs(v - r.target) / r.tolerance)));
  const reach = Math.min(FAR, far * 1.06);
  // rows of several keys stand under the first of them
  const heads = t.rows.length > 1 && t.rows.every((r) => r.said.length > 1);
  let under = null;
  const sampled = t.rows.some((r) => r.sample !== null);
  const unit = t.share ? "" : ` (${t.value})`;
  return html`<div class="vtarget">
    <div class="vhead"><h3 class="mono">${t.name}</h3><span class=${`chip ${met === t.rows.length ? "good" : "bad"}`}>${met} of ${t.rows.length} met</span>
      <span class="mut sm">${[t.of && `by ${t.of.toLowerCase()}`, wide.length === 1 && t.rows.length ? `tolerance ${apart(wide[0], t, false)}` : "each row has its own tolerance", t.source].filter(Boolean).join(" · ")}</span></div>
    ${rows.length ? html`<div class=${`cchart vchart${sampled ? " sampled" : ""}`} role="table" aria-label=${`${t.name}: each row against its target`}>
      <div class="crow first" role="row"><span role="columnheader"><span class="sr-only">row</span></span><span class="vscale" role="columnheader"><span>under</span><span>target</span><span>over</span></span>
        <span class="cnum" role="columnheader">target${unit}</span>${sampled ? html`<span class="cnum" role="columnheader" title="How many observations the row itself has">sample</span>` : null}<span class="cnum" role="columnheader">before</span><span class="cnum" role="columnheader">after</span><span class="cnum" role="columnheader">off by</span></div>
      ${rows.map((r) => {
        const head = heads && r.said[0] !== under ? (under = r.said[0]) : null;
        const on = picked === r.name;
        return html`${head ? html`<div class="crow vgroup" role="row"><span role="rowheader">${first(head)}</span></div>` : null}
          <div class=${`crow data${on ? " on" : ""}`} role="row" key=${r.name}>
            <span class=${heads ? "cunder" : ""} role="rowheader"><button class="vname" title=${r.name} aria-expanded=${on ? "true" : "false"} onClick=${() => setPicked(on ? null : r.name)}>${first((heads ? r.said.slice(1) : r.said).join(", ")) || "All"}</button></span>
            <${Plot} r=${r} reach=${reach} /><span class="cnum mut" role="cell">${value(r.target, t)}</span>
            ${sampled ? html`<span class="cnum mut" role="cell"><${Sample} r=${r} /></span>` : null}<span class="cnum mut" role="cell">${value(r.before, t)}</span>
            <span class="cnum" role="cell"><b>${value(r.after, t)}</b></span><span class=${`cnum${r.met ? " mut" : " voff"}`} role="cell">${r.after === null ? "" : offBy(r, t)}<span class="sr-only">${r.met ? ", met" : ", still off"}</span></span></div>
          ${on ? html`<div class="vwhy" role="row"><div role="cell"><${Why} r=${r} t=${t} shifts=${shifts} /></div></div>` : null}`;
      })}</div>` : null}
    ${fold ? html`<p class="sm"><button class="link" aria-expanded=${all ? "true" : "false"} onClick=${() => setAll(!all)}>${all ? "Show only the rows that were off" :
      was.length ? `Show the other ${t.rows.length - was.length}, met before and after${thin ? `, ${thin} with a small sample` : ""}` : `Show the ${t.rows.length} rows, all met before and after`}</button></p>` : null}
    ${t.unused.length ? html`<p class="mut sm">Not used, as the target's file says (<span class="mono">use: no</span>): ${t.unused.join("; ")}.</p>` : null}
    ${t.left_out.length ? html`<p class="mut sm">Left out, as nobody in this run can choose ${t.left_out.length === 1 ? "it" : "them"}: ${t.left_out.join("; ")}.</p>` : null}
  </div>`;
}

function Plot({ r, reach }) {
  const at = (v) => 50 + 50 * Math.max(-1, Math.min(1, (v - r.target) / r.tolerance / reach));
  const b = r.before === null ? null : at(r.before), a = r.after === null ? null : at(r.after);
  const beyond = r.before !== null && Math.abs(r.before - r.target) / r.tolerance > reach;
  return html`<span class="cplot vplot" role="cell">
    <em style=${{ left: `${50 - 50 / reach}%`, width: `${100 / reach}%` }}></em><i class="zero" style=${{ left: "50%" }}></i>
    ${a !== null && b !== null ? html`<b style=${{ left: `${Math.min(a, b)}%`, width: `${Math.abs(a - b)}%` }}></b>` : null}
    ${b !== null ? html`<span style=${{ left: `${b}%` }} title=${beyond ? "Further off than the drawing reaches" : null}>${beyond ? html`<u>${b < 50 ? "‹" : "›"}</u>` : null}<${Dot} before=${true} /></span>` : null}
    ${a !== null ? html`<span style=${{ left: `${a}%` }}><${Dot} met=${r.met} /></span>` : null}</span>`;
}

// What moved a row: by how much each shift did, as the row answers a small move of it (the solve's own measure), so about
function Why({ r, t, shifts }) {
  const moved = r.moves.map((m, i) => ({ s: shifts[i], unit: m, by: m * shifts[i].value })).sort((a, b) => Math.abs(b.by) - Math.abs(a.by));
  const seen = moved.filter((m) => Math.abs(m.by) >= 0.05 * r.tolerance).slice(0, 5);
  const top = Math.max(...seen.map((m) => Math.abs(m.by)), 1e-12);
  const strongest = [...moved].sort((a, b) => Math.abs(b.unit) - Math.abs(a.unit))[0];
  const gap = r.after === null ? 0 : Math.abs(r.after - r.target);
  const wider = r.tolerance > r.asked * 1.0001;
  const weak = !r.met && strongest && Math.abs(strongest.unit) < gap;
  return html`<div class="vdetail">
    <p>${r.before === null || r.after === null ? null : html`From ${value(r.before, t)} to <b>${value(r.after, t)}</b>. The target is ${value(r.target, t)}, give or take ${apart(r.tolerance, t, false)}.`}
      ${r.drawn !== null ? html` <span class="mut">The run itself drew ${value(r.drawn, t)}: chance moves it a little.</span>` : null}</p>
    ${r.error !== null ? html`<p class=${r.few || wider ? "" : "mut"}>${r.sample === null ? html`The count may itself be ${apart(2 * r.error * Math.abs(r.target), t, false)} off.` : html`The target rests on ${ofAll(r) || `a sample of ${group(r.sample, 0)}`}, so it may itself be ${apart(2 * r.error * Math.abs(r.target), t, false)} off, by the chance of who was asked.`}
      ${wider ? ` That is why its tolerance is ${apart(r.tolerance, t, false)}, not the ${apart(r.asked, t, false)} asked for.` : null}
      ${r.few ? html` One standard error is ${group(100 * r.error, 0)}% of the target. To leave the row out, write <span class="mono">no</span> under a <span class="mono">use</span> column of the target's CSV.` : null}</p>` : null}
    ${seen.length ? html`<table class="vmoves"><thead><tr><th>What moved it</th><th></th><th class="r">by about</th></tr></thead><tbody>${seen.map((m) => html`<tr>
        <td>${first(m.s.said)} <span class="mut cnum">${shifted(m.s.value)}</span>${m.s.at_limit ? html` <span class="chip bad">at its limit</span>` : null}</td>
        <td><${Bar} x=${m.by / top} /></td><td class="r cnum">${apart(m.by, t)}</td></tr>`)}</tbody></table>` :
      r.moves.length ? html`<p class="mut">None of the coefficients that moved had much to do with this row.</p>` : null}
    ${weak ? html`<p class="cwarn">Nothing that may change moves this row much: 1 added to ${strongest.s.said}, the strongest, moves it by about ${apart(strongest.unit, t)}, and it is ${offBy(r, t, false)} off.
      Add the coefficients that belong to it under <span class="mono">parameters:</span> in calibration.yaml.</p>` : null}
  </div>`;
}

const Bar = ({ x }) => html`<span class="vshift" aria-hidden="true"><i style=${{ left: `${x < 0 ? 50 + 50 * x : 50}%`, width: `${50 * Math.abs(x)}%` }}></i></span>`;

// ---------------------------------------------------------------------- what it changed
function Changed({ shifts, warned, open }) {
  const [picked, setPicked] = useState(null);
  const cells = shifts.reduce((n, s) => n + s.cells.length, 0);
  const top = Math.max(...shifts.map((s) => Math.abs(s.value)), 1e-12);
  const off = shifts.some((s) => s.could_be_off !== null);
  return html`<section class="card wide" data-visual aria-label="What it changed">
    <${Visual} name="what it changed" side /><h2>What it changed</h2>
    <p class="mut sm">${plural(shifts.length, "shift")} on ${plural(cells, "coefficient")}. A shift is one coefficient added to every coefficient it holds. <span data-no-picture>Click one to see them.</span></p>
    <table class="vshifts"><thead><tr><th>shift</th><th></th><th class="r">added</th><th class="r">may move</th>${off ? html`<th class="r" title="How far from its value the shift could be, the others following, before the targets came out one tolerance further off">could be off</th>` : null}<th class="r">coefficients</th></tr></thead>
      <tbody>${shifts.map((s) => {
        const on = picked === s.name;
        const models = [...new Map(s.cells.map((c) => [c.model, c.step])).entries()];
        return html`<tr class=${on ? "on" : ""}><td><button class="vname" title=${s.name} aria-expanded=${on ? "true" : "false"} onClick=${() => setPicked(on ? null : s.name)}>${first(s.said)}</button>${s.at_limit ? html` <span class="chip bad">at its limit</span>` : null}</td>
            <td><${Bar} x=${s.value / top} /></td><td class="r cnum"><b>${shifted(s.value)}</b></td><td class="r cnum mut">${minus(`${Number(s.lowest.toFixed(3))}`)} to ${minus(`${Number(s.highest.toFixed(3))}`)}</td>${off ? html`<td class="r cnum mut">${s.could_be_off === null ? "" : `±${Number(s.could_be_off.toPrecision(2))}`}</td>` : null}<td class="r cnum">${s.cells.length}</td></tr>
          ${on ? html`<tr class="on"><td colspan=${off ? 6 : 5}><div class="vcells"><table><thead><tr><th>coefficient</th><th class="r">before</th><th class="r">after</th></tr></thead>
            <tbody>${s.cells.map((c) => html`<tr><td title=${c.name}>${c.said}</td><td class="r cnum mut">${minus(c.before.toFixed(3))}</td><td class="r cnum"><b>${minus(c.after.toFixed(3))}</b></td></tr>`)}</tbody></table></div>
            <p class="sm">In ${models.map(([model, step], i) => html`${i ? ", " : ""}${step ? html`<button class="slink" onClick=${() => open(step)}>${labelOf(step)}</button>` : html`<span class="mono">${model}</span>`}`)}</p></td></tr>` : null}`;
      })}</tbody></table>
    ${warned.map((line) => html`<p class="vthin">${first(line)}.</p>`)}
  </section>`;
}

// ---------------------------------------------------------------------- how it got there
function Passes({ c }) {
  return html`<section class="card wide"><details class="vpasses"><summary><h2>How it got there</h2> <span class="mut sm">${c.passes.length === 1 ? "1 pass" : `${c.passes.length} passes`}: ${c.reason}</span></summary>
    <table class="run-table"><thead><tr><th>pass</th><th class="r">rows met</th><th class="r" title="How far off the furthest row was: 1 is the edge of its tolerance">furthest row, in tolerances</th><th></th></tr></thead>
      <tbody>${c.passes.map((p) => html`<tr><td>${p.number}</td><td class="r">${p.met} of ${c.rows}</td><td class="r">${p.furthest === null ? "" : p.furthest.toFixed(2)}</td><td>${p.number === c.kept ? html`<span class="chip good">kept</span>` : ""}</td></tr>`)}</tbody></table>
    <p class="mut sm">Method: <span class="mono">${c.method}</span>. The values before and after are what the models' probabilities give, so chance has no part in them.</p>
    ${c.notes.length ? html`<h3>Good to know</h3><ul class="vnotes">${c.notes.map((n) => html`<li>${n}</li>`)}</ul>` : null}</details></section>`;
}
