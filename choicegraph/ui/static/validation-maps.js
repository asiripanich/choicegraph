// The maps of a validation's measures on the Results screen: shares by area of a zone, and traffic counts on the roads. Blue is
// where the model is too high, orange where it is too low, strong only outside the limit. The numbers are the rows of the
// measure (ui/validation_setup.py); the places are those of the map of the zones and of the roads.
import { html, useEffect, useMemo, useState } from "./vendor/preact-htm.js";
import { first } from "./common.js";
import { useAsked, Working } from "./compare-asked.js";
import { CHANCE, List, Places } from "./compare-map.js";
import { onPage } from "./light-dark.js";
import { LESS, MORE, strip } from "./network-look.js";
import { drawing, network } from "./network-map.js";
import { ZoneMap } from "./zone-map.js";

const FAINT = "#d3d4dd", INSIDE = "#9fa1ae";  // a road without a count, and one whose count is inside
const MINUS = "\u2212";
const left = new Map();  // the period of a measure's map that was left for Roads, to come back to it

const group = (x) => x.toLocaleString("en-US", { maximumFractionDigits: Math.abs(x) >= 100 ? 0 : Math.abs(x) >= 10 ? 1 : 2 });
const signed = (x, digits) => {
  const text = digits === undefined ? group(Math.abs(x)) : Math.abs(x).toFixed(digits);
  return `${Number(text.replace(/,/g, "")) === 0 ? "" : x > 0 ? "+" : MINUS}${text}`;
};
const percent = (x) => `${(100 * x).toFixed(1).replace(/\.0$/, "")}%`;
// around the city: below the key on a wide map, and beside the buttons on a narrow one, where the key stands above
const pad = () => window.matchMedia("(max-width: 600px)").matches ? { top: 24, right: 92 } : { top: 86 };

// how far off a row is in the unit of the measure's limit: {x: signed, lim: the limit of it, suffix, digits}
function judge(m) {
  const { geh, tolerance, rmse_limit } = m.limits;
  if (geh !== null) return { x: (r) => r.geh === null ? null : Math.sign(r.gap) * r.geh, lim: () => geh, suffix: "", digits: 1, said: `GEH at most ${geh}` };
  if (typeof tolerance === "string" && tolerance.trim().endsWith("%"))
    return { x: (r) => r.observed ? 100 * r.gap / r.observed : null, lim: () => parseFloat(tolerance), suffix: "%", digits: 1, said: `within ${tolerance.trim()}` };
  if (m.kind === "shares") return { x: (r) => 100 * r.gap, lim: (r) => 100 * r.tolerance, suffix: "", digits: 1 };
  if (tolerance !== null) return { x: (r) => r.gap, lim: (r) => r.tolerance, suffix: "", said: `within ${group(Number(tolerance))}` };
  // an RMSE has no limit for one row: a row is quiet while it is at most that share of the mean count
  const counted = m.rows.filter((r) => r.use && r.observed !== null);
  const limit = rmse_limit * counted.reduce((sum, r) => sum + r.observed, 0) / (counted.length || 1);
  return { x: (r) => r.gap, lim: () => limit, suffix: "", said: `within ${percent(rmse_limit)} of the mean count`, together: true };
}

// the rows of a measure that a map can colour, each with its x, its limit and whether it is outside
export function judged(m, rows) {
  const j = judge(m);
  return { ...j, rows: rows.filter((r) => r.use && r.gap !== null).map((r) => {
    const x = j.x(r), lim = j.lim(r);
    return { r, x, lim, outside: r.inside === null ? Math.abs(x) > lim : r.inside === false };
  }).filter((e) => e.x !== null) };
}

// 0 inside the limit, 1 outside it, 2 past twice the limit: how strong the colour of a row is
export const strength = (e) => e.outside ? Math.abs(e.x) > 2 * e.lim ? 2 : 1 : 0;
const worse = (a, b) => b.outside - a.outside || Math.abs(b.x) / (b.lim || 1) - Math.abs(a.x) / (a.lim || 1);

// ---------------------------------------------------------------------- shares by area
export function AreaMap({ m, run, made }) {
  const ground = useAsked("map", JSON.stringify([run, made]), { run });
  const values = useMemo(() => [...new Map(m.rows.map((r) => [r.key[1], r.said[1]]))], [m]);
  const all = useMemo(() => judged(m, m.rows), [m]);
  const worst = useMemo(() => [...all.rows].sort(worse)[0], [all]);
  const [picked, pick] = useState(null);
  const value = picked ?? (worst ? worst.r.key[1] : values[0] && values[0][0]);
  const these = useMemo(() => all.rows.filter((e) => e.r.key[1] === value), [all, value]);
  const entries = useMemo(() => these.map((e) => ({ name: first(e.r.said[0]), i: m.map.keys.indexOf(e.r.key[0]), was: e.r.observed, now: e.r.model, change: e.r.gap, x: e.x, clear: e.outside, strength: strength(e) })), [these]);
  const lim = these.length ? these[0].lim : 0;
  const colouring = useMemo(() => ({
    of: (e) => !e.strength ? e.change > 0 ? CHANCE.more : CHANCE.less : (e.change > 0 ? MORE : LESS)[e.strength],
    ends: [lim, 2 * lim], more: [CHANCE.more, MORE[1], MORE[2]], less: [CHANCE.less, LESS[1], LESS[2]], own: [], chance: true,
  }), [lim]);
  const view = useMemo(() => ({ by: m.columns[0], names: m.map.names.map(first), of: { zones: m.map.zones, area: m.map.area }, panel: m.name, at: value }), [m, value]);
  const said = (e) => `${percent(e.now)} in the model, ${percent(e.was)} observed`;
  const words = {
    alone: false, all: true, value: (e) => `${signed(e.x, all.digits)}${all.suffix}`, range: said, unclear: "inside", chance: "Inside your limit",
    tip: (e) => `${e.name}\n${percent(e.now)} in the model\n${percent(e.was)} observed`, own: said, unseen: "nothing observed",
    less: "Too few", more: "Too many", number: (b) => `${b}${all.suffix}`, title: "Furthest outside", none: ["All inside", "All inside"], nobody: "nothing observed",
  };
  const inside = these.filter((e) => !e.outside).length;
  const limit = all.said || `within ${group(lim)} points`;
  return html`<div class="va-map">
    <div class="va-ask">
      <label class="cask-one"><span>${first(m.heads[1])}</span><select value=${value} onChange=${(e) => pick(e.target.value)}>${values.map(([key, name]) => html`<option key=${key} value=${key}>${first(name)}</option>`)}</select></label>
      <span class="mut sm">${inside} of ${these.length} ${these.length === 1 ? "area" : "areas"} inside, each ${limit}</span></div>
    ${ground.error ? html`<p class="error">${ground.error}</p>` : !ground.fresh ? html`<${Working}>Reading where the areas are…<//>`
      : html`<${Places} view=${view} ground=${ground.view} entries=${entries} words=${words} colouring=${colouring} pad=${pad()} keyAbove=${true}
        says=${`Map of ${m.said}: how far the model is from what was observed, in each area. The list beside it says the same.`} />`}
  </div>`;
}

// ---------------------------------------------------------------------- traffic counts on the roads
export function CountsMap({ m, run, made, go }) {
  const ground = useAsked("map", JSON.stringify([run, made]), { run });
  const roads = useAsked("network", JSON.stringify([run, made, "counts"]), { base: run, run: "", anyway: "" });
  const at = m.columns.indexOf("period");
  const periodOf = (r) => at < 0 ? "day" : r.key[at];
  const all = useMemo(() => judged(m, m.rows.filter((r) => r.links)), [m]);
  const periods = useMemo(() => [...new Map(all.rows.map((e) => [periodOf(e.r), at < 0 ? "The whole day" : e.r.said[at]]))], [all]);
  const [picked, pick] = useState(left.get(m.name) ?? null);
  const worst = useMemo(() => [...all.rows].sort(worse)[0], [all]);
  const period = picked ?? (worst ? periodOf(worst.r) : "day");
  const wrong = ground.error || roads.error;
  const view = roads.view;
  const inPeriod = all.rows.filter((e) => periodOf(e.r) === period);
  const inside = inPeriod.filter((e) => !e.outside).length;
  const noun = m.one_by_one ? "counts" : "lines";
  return html`<div class="va-map">
    <div class="va-ask">
      ${periods.length > 1 ? html`<div class="cviews" role="group" aria-label="Period">${periods.map(([name, said]) => html`<button key=${name} aria-pressed=${name === period} onClick=${() => pick(name)}>${first(said)}</button>`)}</div>` : null}
      <span class="mut sm">${all.together ? `${inside} of ${inPeriod.length} ${noun} ${all.said}. Your limit is for all of them together.` : `${inside} of ${inPeriod.length} ${noun} inside${all.said ? `, each ${all.said}` : ""}`}</span></div>
    ${wrong ? html`<p class="error">${wrong}</p>` : !ground.fresh || !roads.fresh ? html`<${Working}>Reading where the roads are…<//>`
      : view.why || !view.roads ? html`<p class="mut">There is no map of the roads: ${view.why || "the run put no vehicles on them"}.</p>`
      : html`<${Roads} key=${period} m=${m} view=${view} ground=${ground.view} entries=${inPeriod} suffix=${all.suffix} digits=${all.digits} together=${all.together} period=${at < 0 ? "" : period} go=${go} />`}
  </div>`;
}

function Roads({ m, view, ground, entries, suffix, digits, together, period, go }) {
  useEffect(() => {  // back from Roads: where the reader was
    if (left.delete(m.name)) document.getElementById(`va-${m.name}`)?.scrollIntoView({ block: "start" });
  }, []);
  const its = useMemo(() => network(view.nodes, view.roads.from, view.roads.to), [view]);
  const where = useMemo(() => new Map(view.roads.id.map((id, i) => [id, i])), [view]);
  const named = (id) => {
    const i = where.get(id), name = i === undefined || !view.roads.name ? "" : view.roads.names[view.roads.name[i]] || "";
    return name ? `${name}, ${id}` : `Road ${id}`;
  };
  // a row of the list for each count or line, the furthest outside first
  const rows = useMemo(() => [...entries].sort(worse).map((e, i) => {
    const links = e.r.links.map((id) => where.get(id)).filter((k) => k !== undefined);
    const name = m.one_by_one ? named(e.r.links[0]) : e.r.said.filter((_, k) => m.columns[k] !== "period").map(first).join(", ");
    return { i, name, links, lost: e.r.links.length - links.length, id: e.r.links[0], was: e.r.observed, now: e.r.model, change: e.r.gap, x: e.x, clear: e.outside, strength: strength(e), lim: e.lim };
  }), [entries, where]);
  // what each road shows: of two lines that share one, the worse, which comes first
  const of = useMemo(() => {
    const out = new Map();
    for (const row of rows) for (const link of row.links) if (!out.has(link)) out.set(link, row);
    return out;
  }, [rows]);
  const colour = (e) => !e.strength ? INSIDE : (e.change > 0 ? MORE : LESS)[e.strength];
  const top = rows.reduce((most, r) => Math.max(most, r.was), 1), lim = rows.length ? rows[0].lim : 0;
  const [pinned, setPinned] = useState(-1), [over, setOver] = useState(-1);
  const said = (e) => `${group(Math.round(e.now))} in the model, ${group(Math.round(e.was))} counted`;
  const marked = pinned >= 0 ? rows[pinned].links : over >= 0 ? rows[over].links : [];
  const lines = useMemo(() => drawing(its, {
    look: (i) => { const row = of.get(i); return row ? { size: 0.35 + 0.65 * row.was / top, colour: colour(row), over: row.clear ? 1 + (Math.abs(row.x) > 2 * row.lim) : 0 } : { size: 0, colour: FAINT, over: -1 }; },
    marked, says: (i) => { const row = of.get(i); return row ? `${row.name}\n${said(row)}` : named(view.roads.id[i]); },
    go: (i) => setPinned(of.has(i) ? of.get(i).i : -1),
  }), [its, of, marked.join()]);
  const zones = useMemo(() => view.own ? { ids: [], names: [], points: { x: [], y: [] }, shapes: null, credit: "", why: "", unplaced: "", ...view.own, box: its.box } : ground, [view, ground]);
  const on = useMemo(() => new Map(rows.map((r) => [r.i, r])), [rows]);
  const words = {
    alone: false, all: true, value: (e) => `${signed(e.x, digits)}${suffix}`, range: said, unclear: together ? "close" : "inside", tip: (e) => `${e.name}\n${said(e)}`,
    own: (e) => html`${said(e)}${e.links.length === 1 ? html`<br /><button class="link sm va-see" onClick=${() => { left.set(m.name, period || "day"); go({ look: "roads", of: "", pick: `link:${e.id}`, time: period }); }}>See it under Roads</button>` : null}`,
    title: together ? "Furthest off" : "Furthest outside", none: together ? ["Furthest off", "Furthest off"] : ["All inside", "All inside"],
  };
  const paint = { of: colour };
  const short = (x) => `${Number(x.toPrecision(2)).toLocaleString("en-US")}${suffix}`;
  const key = html`<div class="ckeys"><div><span>Too low</span>${strip([LESS[2], LESS[1], INSIDE, MORE[1], MORE[2]], [`${MINUS}${short(2 * lim)}`, `${MINUS}${short(lim)}`, `+${short(lim)}`, `+${short(2 * lim)}`])}<span>Too high</span></div>
    <div><span class="cramp"><span><i style=${{ background: onPage(INSIDE) }}></i></span></span><span>${together ? `Within ${short(lim)} vehicles` : "Inside your limit"}</span></div>
    <div class="cnet-wide"><svg width="42" height="12" viewBox="0 0 42 12" aria-hidden="true"><path d="M0 5.5 42 1V11Z" /></svg><span>Up to ${group(Math.round(top))} counted</span></div></div>`;
  const lost = rows.filter((r) => r.lost).length;
  return html`<div class="cmap-both"><div>
      <div class="cmap-key">${key}</div>
      <div class="cmap-box"><${ZoneMap} zones=${zones} lines=${lines} pad=${pad()} says=${`Map of ${m.said}: how far the model is from each count. The list beside it says the same.`}>${key}<//></div></div>
    <${List} key=${period} entries=${rows} paint=${paint} words=${words} pinned=${pinned} pin=${setPinned} over=${setOver} on=${on} /></div>
    ${lost ? html`<p class="mut sm">Not on the map: ${lost === 1 ? "1 count" : `${group(lost)} counts`} on links that join a zone to the roads, or that have no place.</p>` : null}`;
}
