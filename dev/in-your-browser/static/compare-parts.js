// "What did what" of the Results screen: how much of a scenario's change each of its parts did, as steps from the base to all of them
// together. The runs that tell the parts apart are made on asking (`choicegraph compare SCENARIO --parts`), and shown once they are all
// there. The filters above it hold here too, where they are a segment that was saved before the runs were made.
import { html, useState } from "./vendor/preact-htm.js";
import { first, soft } from "./common.js";
import { useAsked, Working } from "./compare-asked.js";
import { filtersSaid, moved, rowName, rowsOf, shown, signed, whole } from "./compare-numbers.js";
import { rowId } from "./compare-state.js";
import { Visual } from "./visual.js";

const ALL = "all", TOGETHER = "together", ALONE = "alone:", LAST = "last:";  // the columns of core.change_by_part
const COUNTED = ["no", "one", "two", "three", "four", "five", "six"];
const ROOM = 0.32;  // what the axis leaves under the lowest step, as a share of all the steps
// a name that starts a line: words get a capital, what is written in a file stays as it is
const titled = (name) => /[_.*|\d]|[a-z][A-Z]/.test(name) ? name : first(name);
const word = (n) => COUNTED[n] || String(n);

// what the server says of the run; again: grows when the parts got other names; status: how far their runs are
export const useParts = ({ on, base, run, made, filters, again, status }) =>
  useAsked("dashboard/parts", on && run ? JSON.stringify([base, run, made, filters, again, status]) : null, { base, run, filters: JSON.stringify(filters) });

// whether this can be told of a panel of the view: it has a number that every run has
export const canPart = (p) => !p.by_zone && !p.more && p.alternatives.length > 0;

// ---------------------------------------------------------------------- what is counted
const panelsOf = (view) => [...view.heads, ...view.panels].filter(canPart);
const rowsIn = (panel) => [...panel.groups.map((row) => ({ row, id: rowId(row, true), nest: true })), ...panel.alternatives.map((row) => ({ row, id: rowId(row, false) }))]
  .filter(({ row }) => row.changes[ALL] && row.changes[ALL].change !== null);
const isOne = (panel) => !panel.groups.length && panel.alternatives.length === 1 && !panel.alternatives[0].key.length;

// how much a panel's largest change says: one that is clear before any other, and then the most people, tours or trips
const weight = (p) => { const big = p.biggest[ALL]; return !big ? 0 : (big.clear ? 1e12 : 0) + Math.abs(big.change); };

// the panel and the row that the address names, or else the largest clear change of all parts together
function picked(view, { open, pick }) {
  const panels = panelsOf(view).filter((p) => rowsIn(p).length);
  const rank = { of: [{ name: ALL }], ranged: true }, several = panels.filter((p) => !isOne(p)), counts = several.filter((p) => p.value === "count");
  const best = counts.sort((a, b) => weight(b) - weight(a))[0] || several.sort((a, b) => moved(b, rank) - moved(a, rank))[0] || panels[0];
  const panel = panels.find((p) => p.name === open) || (open ? null : best);
  if (!panel) return { panels, panel: null };
  const rows = rowsIn(panel), big = panel.biggest[ALL];
  const usual = big && rows.find((r) => Boolean(r.nest) === big.nest && JSON.stringify(r.row.key) === JSON.stringify(big.key));
  return { panels, panel, rows, at: rows.find((r) => r.id === pick) || usual || rows[0] };
}

// the choice model or summary that is shown, for the list on the left
export const partsOpen = (view, asks) => { const at = view && view.view ? picked(view.view, asks).panel : null; return at ? at.name : asks.open; };

// what a number of the row is called: its trips, or the summary itself
function named(panel, row) {
  if (isOne(panel)) return { name: panel.said, things: "" };
  const things = panel.value === "count" ? rowsOf(panel.table) : "";
  return { name: rowName(panel, row), things };
}

// ---------------------------------------------------------------------- the words
const and = (names) => names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;

// The headline: which part did the most of it, where the ranges can tell
export function headline(parts, all) {
  if (!all.change) return "Together they change nothing here";
  if (!all.clear) return "All together, this could be chance";
  const side = Math.sign(all.change), size = (p) => side * p.change;
  const [top, next] = [...parts].sort((a, b) => size(b) - size(a)), against = parts.filter((p) => p.clear && size(p) < 0);
  const share = size(top) / Math.abs(all.change), name = titled(top.name);
  if (against.length) return `${name} did the most, and ${and(against.map((p) => p.name))} worked against it`;
  const near = next && top.low !== null && next.low !== null && (side > 0 ? next.high >= top.low : next.low <= top.high);
  if (near) return `${name} and ${next.name} did about as much`;
  return `${name} did ${share > 0.95 ? "nearly all of it" : share > 0.55 ? "more than half of it" : share >= 0.45 ? "about half of it" : "the most of it"}`;
}

const by = (x, panel) => shown(Math.abs(x), panel);

function together({ panel, row, n }) {
  const c = row.changes[ALL], was = row.values[""], { name, things } = named(panel, row);
  const counts = panel.value === "count" || panel.value === "sum";
  const said = !c.change ? "no change" : `${by(c.change, panel)} ${counts ? c.change < 0 ? "fewer" : "more" : c.change < 0 ? "lower" : "higher"}${things ? ` ${things}` : ""}`;
  return `${name}: ${said}${was && c.change ? ` (${signed(100 * c.change / Math.abs(was))}%)` : ""} when ${n === 2 ? "both" : `all ${word(n)}`} change together`;
}

// What the parts do to each other: how far their changes one at a time are from what they do together
function eachOther({ panel, row, n }) {
  const all = row.changes[ALL].change, one = row.changes[ALONE].change, rest = all - one, side = Math.sign(all), its = n === 2 ? "the two" : `the ${word(n)}`;
  if (!all || one === null) return "";
  if (Math.abs(rest) < 0.02 * Math.abs(all)) return `Run one at a time, ${its} add up to about as much: they hardly touch each other.`;
  if (side * one < 0) return `Run one at a time, ${its} add up to ${shown(one, panel)}, which is the other way: what they do together comes from the changes acting on each other, and is shared out here.`;
  return side * rest > 0 ? `Run one at a time, ${its} add up to only ${by(one, panel)}. The other ${by(rest, panel)} ${n === 2 ? "come from the two" : "come from the changes"} helping each other, and are shared out here.`
    : `Run one at a time, ${its} add up to ${by(one, panel)}, which is ${by(rest, panel)} more than together: the changes get in each other's way, and that is shared out here.`;
}

// ---------------------------------------------------------------------- the screen
// runs: the names of those that a scenario made; run: the one that is taken apart; found: useParts; going: how far its runs are, null when
// none goes; ended: how the last ones that were asked for ended; took: how long the run took; start(again): make the runs;
// name(scenario, parts): write the names; askSave: save the filters as a segment, null when they are one
export function WhatDidWhat({ base, runs, run, asks, found, going, ended, took, go, start, name, toRun, some, clear, askSave }) {
  const { view: it, fresh, error } = found, wait = !fresh && !error;
  const picks = runs.length > 1 ? html`<div class="cask"><div class="cviews" role="group" aria-label="Which run">${runs.map((r) => html`<button key=${r} class="mono" aria-pressed=${r === run} onClick=${() => go({ of: r === runs[0] ? "" : r })}>${r}</button>`)}</div></div>` : null;
  const state = !it ? null : it.why || it.refused || it.cannot || !it.view;
  return html`${picks}
    ${error ? html`<section class="ccard cstate" role="alert"><h2>This can't be worked out</h2><p class="error">${error}</p></section>` : null}
    ${wait && !(it && going) ? html`<${Working}>Adding up what each change did…<//>` : null}
    ${it && !error ? html`<div class=${wait && !going ? "cresult cdim" : "cresult"} inert=${wait && !going}>
      ${it.why ? html`<section class="ccard cstate"><h2>${it.lines.length < 2 ? "There is nothing to take apart" : it.parts.length < 2 ? "Its changes are all in one part" : "First put its changes into parts"}</h2><p>${first(it.why)}.</p>${it.lines.length > 1 ? null : html`<p class="mut">A scenario that changes two things or more can be split into what each of them did.</p>`}</section>`
        : it.refused ? html`<${Refused} text=${it.refused} toRun=${toRun} />`
        : it.cannot ? html`<section class="ccard cstate"><h2>These filters can't be asked here</h2><p>${first(it.cannot)}.</p>
          <p class="mut">The runs that tell the changes apart keep their numbers for everyone and for each saved segment, not every household.${askSave ? " Save these filters as a segment, and the runs can be made again with it." : ""}</p>
          <${Start} label=${askSave ? "" : "Make the runs again"} make=${() => start(true)} going=${going}><button class=${askSave ? "btn" : "btn strong"} onClick=${clear}>Clear filters</button>${askSave ? html`<button class="btn strong" onClick=${askSave}>Save as a segment</button>` : null}<//></section>`
        : !it.view ? html`<${Ask} it=${it} run=${run} going=${going} ended=${ended} took=${took} start=${start} toRun=${toRun} />`
        : html`<${Card} key=${`${run} ${it.view.segment}`} view=${it.view} parts=${it.parts} base=${base} asks=${asks} go=${go} />`}
      ${it.lines.length > 1 ? html`<${Names} key=${JSON.stringify(it.lines)} it=${it} open=${Boolean(state && it.why)} name=${name} />` : null}</div>` : null}`;
}

// the base can't have runs beside it: why, and what changed since, each on a line of its own
function Refused({ text, toRun }) {
  const [why, ...changed] = text.split("\n  - ");
  return html`<section class="ccard cstate"><h2>Run the project again first</h2><p>${first(why)}${changed.length ? null : "."}</p>
    ${changed.length ? html`<ul>${changed.map((c) => html`<li key=${c}>${c}</li>`)}</ul>` : null}
    <div class="row-gap"><button class="btn strong" onClick=${toRun}>To the Run screen</button></div></section>`;
}

// before the runs are there: how many it takes, and the button that makes them
function Ask({ it, run, going, ended, took, start, toRun }) {
  const left = it.changed ? it.needs - 1 : it.needs - it.there, n = it.parts.length;
  if (going) return html`<section class="ccard cstate" role="status"><h2>Making the runs that tell the ${word(n)} changes apart</h2>
    <p>${it.there} of ${it.needs} are there.</p><div class="ctrack" role="progressbar" aria-valuemin="0" aria-valuemax=${it.needs} aria-valuenow=${it.there}><i style=${{ width: `${100 * it.there / it.needs}%` }}></i></div>
    <p class="mut">You can leave this page: they go on. <button class="link" onClick=${toRun}>See them on the Run screen</button></p></section>`;
  return html`<section class="ccard cstate"><h2>What did each of the ${word(n)} changes do?</h2>
    <p><span class="mono">${soft(it.scenario)}</span> makes ${word(n)} changes at once: ${and(it.parts)}. To tell them apart, choicegraph runs it with some of the changes and without the others.</p>
    <p>That takes ${it.needs} runs. ${it.needs - left === 1 ? "One of them is" : `${it.needs - left} of them are`} there, so ${left === 1 ? "one is" : `${left} are`} still to be made${took ? html`; <span class="mono">${soft(run)}</span> took ${took}` : ""}.</p>
    ${it.changed ? html`<p class="cwarn">${first(it.changed)}, so they are made again.</p>` : null}
    ${ended && ended.state !== "finished" ? html`<p class="cwarn">The last time they ${ended.state === "stopped" ? "were stopped" : "did not finish"}: those that did are kept. <button class="link" onClick=${toRun}>See what happened</button></p>` : null}
    <${Start} label="Find out" make=${() => start(Boolean(it.changed))} /></section>`;
}

// the button that has the runs made, and why it could not; label "": no such button; children: the buttons before it
function Start({ label, make, going, children }) {
  const [asked, setAsked] = useState(false), [wrong, setWrong] = useState("");
  const tell = async () => {
    setAsked(true);
    setWrong("");
    try { await make(); } catch (e) { setWrong(String(e.message || e)); }
    setAsked(false);
  };
  return html`${wrong ? html`<p class="error" role="alert">${wrong}</p>` : null}
    <div class="row-gap">${children}${label ? html`<button class="btn strong" disabled=${asked || Boolean(going)} onClick=${tell}>${asked ? "Starting…" : going ? "Making the runs…" : label}</button>` : null}</div>`;
}

function Card({ view, parts, base, asks, go }) {
  const { panels, panel, rows, at } = picked(view, asks), n = parts.length;
  const [copied, setCopied] = useState(false);
  if (!panel) return html`<section class="ccard cstate"><h2 class="mono">${soft(asks.open)}</h2><p>This table has no number that every run has. Pick another table.</p></section>`;
  const row = at.row, c = row.changes, all = c[ALL], each = parts.map((p) => ({ name: p, ...c[p] }));
  const steps = c[TOGETHER] && c[TOGETHER].change ? [...each, { name: TOGETHER, ...c[TOGETHER] }] : each;
  const copy = async () => { try { await navigator.clipboard.writeText(view.command); setCopied(true); } catch (e) { setCopied(false); } };
  const heads = panels.filter(isOne), others = panels.filter((p) => !isOne(p));
  const choose = (value) => { const [name, id] = JSON.parse(value); go({ open: name, pick: id }); };
  const value = (p, id) => JSON.stringify([p.name, id]);
  const now = isOne(panel) ? value(panel, "") : value(panel, at.id), nests = isOne(panel) ? [] : rows.filter((r) => r.nest);
  const list = (its) => its.map((r) => html`<option value=${value(panel, r.id)}>${rowName(panel, r.row)}</option>`);
  return html`<article class="ccard cparts" data-visual aria-label="Effect of each change">
    <div class="cpanel-head"><div><h2>${headline(each, all)}</h2><p class="mut">${together({ panel, row, n })}</p></div>
      <div class="cask-one" data-no-picture><select aria-label="The result to show" value=${now} onChange=${(e) => choose(e.target.value)}>
        ${isOne(panel) ? null : html`${nests.length ? html`<optgroup label=${`${panel.name}: together`}>${list(nests)}</optgroup>` : null}<optgroup label=${nests.length ? `${panel.name}: one by one` : panel.name}>${list(rows.filter((r) => !r.nest))}</optgroup>`}
        ${heads.length ? html`<optgroup label="Totals">${heads.map((p) => html`<option value=${value(p, "")}>${p.said}</option>`)}</optgroup>` : null}
        ${others.length ? html`<optgroup label="Another choice model or summary">${others.filter((p) => p !== panel).map((p) => html`<option value=${value(p, "")}>${p.name}</option>`)}</optgroup>` : null}</select></div>
      <${Visual} name=${`effect of each change on ${panel.name}`}>${filtersSaid(asks.filters) ? html`<p class="mut sm">${filtersSaid(asks.filters)}</p>` : null}<//></div>
    <${Steps} was=${row.values[""]} steps=${steps} all=${all} panel=${panel} base=${base} n=${n} />
    <p class="mut">${eachOther({ panel, row, n })}${steps.length > n ? " The step Together is what three or more of them do only when they are all there, which no change has for itself." : ""}</p>
    <${Alone} parts=${each} c=${c} panel=${panel} n=${n} />
    <p class="mut csmall">${steps.some((s) => s.low !== null) ? "± is chance: the average share of many runs, with other random numbers and other households like these, lies that close 95 times in 100. " : "There is no range for this number, as the households alone can't tell it. "}A share is what a change does on average, whichever order the changes come in. It is a fair way to split what they do together, and not the only one.</p>
    ${view.command ? html`<p class="mut sm ccommand"><span>The same numbers on the command line: <span class="mono">${view.command}</span></span> <button class="link sm" onClick=${copy}>${copied ? "Copied" : "Copy"}</button></p>` : null}
  </article>`;
}

const range = (s, panel) => s.low === null || s.low === undefined ? "" : `± ${by((s.high - s.low) / 2, panel)}`;
const change = (x, panel) => x === null || x === undefined ? "–" : `${x > 0 ? "+" : x < 0 ? "\u2212" : ""}${by(x, panel)}`;

// From the base down or up to all of them together. Where each step begins and ends is said to the style sheet as shares of the axis
// (--a: its lower end, --h: its height, --to: where it ends), which draws them side by side or, where it is narrow, one under another.
function Steps({ was, steps, all, panel, base, n }) {
  let at = was;
  const its = steps.map((s) => { const from = at; at += s.change || 0; return { ...s, from, to: at }; });
  const ends = [was, was + all.change, ...its.map((s) => s.to)], lo = Math.min(...ends), hi = Math.max(...ends), span = hi - lo || Math.abs(hi) || 1;
  const under = Math.max(0, lo - ROOM * span), start = lo < 0 ? lo - ROOM * span : under < 0.4 * hi ? 0 : under, scale = hi - start || 1, y = (v) => (v - start) / scale;
  const style = (a, b, to) => ({ "--a": y(Math.min(a, b)), "--h": Math.abs(y(a) - y(b)), "--to": y(to) });
  const bar = (name, value, last) => html`<li class=${`wf-whole${last ? " wf-last" : ""}`} style=${style(start, value, value)}><span class="wf-name">${name}</span><span class="wf-box"><i></i></span><span class="wf-says"><b>${shown(value, panel)}</b></span></li>`;
  return html`<ol class="wf" style=${{ "--n": its.length + 2 }}>
    ${bar(soft(base), was)}
    ${its.map((s) => html`<li key=${s.name} class=${`${s.change > 0 ? "wf-more" : "wf-less"}${s.clear || !s.change || s.low === null ? "" : " wf-chance"}`} style=${style(s.from, s.to, s.to)}>
      <span class="wf-name">${titled(s.name)}</span><span class="wf-box"><i></i></span><span class="wf-says"><b>${change(s.change, panel)}</b> <small>${range(s, panel)}</small></span></li>`)}
    ${bar(n === 2 ? "Both" : `All ${word(n)}`, was + all.change, true)}</ol>
    <p class="mut csmall wf-note">${start ? "The axis does not start at zero. " : ""}${its.some((s) => s.change && !s.clear && s.low !== null) ? "Pale: the change could be chance." : ""}</p>`;
}

// the numbers behind the shares
function Alone({ parts, c, panel, n }) {
  return html`<details class="cparts-more"><summary>Each change alone, and as the last one</summary>
    <div class="ctable"><table><thead><tr><th>The change</th><th>Its share</th><th>Alone</th><th>As the last</th></tr></thead>
      <tbody>${parts.map((p) => html`<tr key=${p.name}><th>${titled(p.name)}</th><td>${change(p.change, panel)} <small class="mut">${range(p, panel)}</small></td><td>${change(c[ALONE + p.name].change, panel)}</td><td>${change(c[LAST + p.name].change, panel)}</td></tr>`)}
        <tr class="cparts-sum"><th>Added up</th><td>${change(parts.reduce((x, p) => x + (p.change || 0), 0), panel)}</td><td>${change(c[ALONE].change, panel)}</td><td>${change(parts.reduce((x, p) => x + (c[LAST + p.name].change || 0), 0), panel)}</td></tr></tbody></table></div>
    <p class="mut csmall">Alone: the project with this change and no other. As the last: what it adds when ${n === 2 ? "the other is" : "all the others are"} there already. ${n > 3 ? "The share is the mean of the two." : "The share is the mean over every order."}</p></details>`;
}

// ---------------------------------------------------------------------- what the parts are called
// Each change of the scenario, and the name of the part that it is in: changes with one name are one part.
function Names({ it, open, name }) {
  const [typed, setTyped] = useState(() => it.lines.map((line) => line.part)), [saving, setSaving] = useState(false);
  const same = it.lines.every((line, k) => line.part === typed[k].trim());
  const save = async () => {
    const parts = {};
    it.lines.forEach((line, k) => { const part = typed[k].trim(); if (part && part !== line.name && part !== line.says.split(":")[0]) (parts[part] = parts[part] || []).push(line.name); });
    setSaving(true);
    await name(it.scenario, parts);
    setSaving(false);
  };
  return html`<details class="ccard cnames" open=${open}><summary>Name the changes, or put some together</summary>
    <p class="mut">Changes with the same name count as one. The names are kept in <span class="mono">scenarios/${soft(it.scenario)}.yaml</span>, and they change nothing in a run.</p>
    <ul>${it.lines.map((line, k) => html`<li key=${line.name}><span class="mono" title=${line.name}>${soft(line.says)}</span>
      <input data-words list="cnames-had" aria-label=${`The name of ${line.says}`} value=${typed[k]} onInput=${(e) => setTyped(typed.map((t, i) => i === k ? e.target.value : t))} onKeyDown=${(e) => { if (e.key === "Enter" && !same) save(); }} /></li>`)}</ul>
    <datalist id="cnames-had">${[...new Set(typed.map((t) => t.trim()).filter(Boolean))].map((t) => html`<option value=${t}></option>`)}</datalist>
    <button class="btn strong" disabled=${same || saving} onClick=${save}>${saving ? "Saving…" : "Save the names"}</button></details>`;
}
