// The map of the Results screen: where a run differs from the base. Each zone, or each larger area, has the colour of its change:
// blue for more, orange for less, pale where the change could be chance. With no run beside the base, the map shows the base's own
// numbers. The filters above it hold here too.
import { html, useMemo, useState } from "./vendor/preact-htm.js";
import { first, soft } from "./common.js";
import { useAsked, Working } from "./compare-asked.js";
import { onPage } from "./light-dark.js";
import { rowId, rowOf } from "./compare-state.js";
import { filtersSaid, rowName, rowsOf, signed, whole } from "./compare-numbers.js";
import { canJoin, joined } from "./zone-areas.js";
import { VIOLET, ZoneMap } from "./zone-map.js";
import { Visual } from "./visual.js";

export const MORE = ["#a6c5f0", "#5a90dc", "#1b54ad"], LESS = ["#f8c290", "#e2812f", "#a34505"];  // from a small change to a large one
export const CHANCE = { more: "#e9f0fb", less: "#fcefe1" };
const OWN = VIOLET.slice(1);  // a run's own numbers
const LISTED = 10, MOST = 200;  // areas in the list at first, and when all of them are asked for
const EVERY = "all";
export const ZONES = "zones";  // the address, for the zones as they are

// ---------------------------------------------------------------------- the questions
// own: the runs that stand beside another than the base; asks: what the address says: {open, pick, at, area}; the map's own question is asked
// again only for another base
export function useWhere({ on, page, base, own, runs, run, made, panel, filters, anyway, asks }) {
  const { pick, at, area } = asks, { key, nest } = rowOf(pick);
  const question = on && base ? JSON.stringify([base, own, runs, run, made, panel, filters, anyway, pick, at, area]) : null, under = own[run] || base;
  const found = useAsked("dashboard/map", question, {
    base, bases: JSON.stringify(own), runs: runs.join(","), run, panel, filters: JSON.stringify(filters), anyway: anyway.join(","), key, nest: nest ? "1" : "", at, page,
    ...(area === ZONES ? { zones: "1" } : area ? { by: area } : {}),
  });
  const ground = useAsked("map", on && base ? JSON.stringify([under, made]) : null, { run: under });
  return { ...found, ground };
}

// ---------------------------------------------------------------------- the numbers
// The areas of an answer, or its zones that have rows: {name, i (its place on the map, -1 for none)}
export function placesOf(view, zones) {
  const at = new Map(zones.ids.map((id, i) => [id, i]));
  const area = view.areas.find((a) => a.column === view.by);
  return view.ids.map((id, k) => {
    const i = view.by ? k : at.get(id) ?? -1;
    const said = view.by ? view.names[k] : zones.names[i];
    const name = view.by ? /^-?[\d.]+$/.test(said) ? `${area.said} ${said}` : said : said ? `${said}, zone ${id}` : `Zone ${id}`;
    return { name, i };
  });
}

// What the map and the list draw of an answer, an entry for each of its places: {name, i, was, now, x, lo, hi (in the unit that is
// shown; x null: a change from zero), clear}
const read = (view, zones, unit) => placesOf(view, zones).map((place, k) => ({ ...place, ...numbers(view, k, unit) }));

function numbers(of, k, unit) {
  const get = (name) => of[name] && (k === null ? of[name] : of[name][k]);
  if (of.change === undefined) return { was: get("was"), x: get("was"), clear: true };
  const was = get("was"), scale = unit === "percent" ? was ? 100 / was : null : 1, at = (v) => v === null || scale === null ? null : v * scale;
  const change = get("change");
  return { was, now: get("now"), change, x: change === 0 ? 0 : at(change), lo: at(get("low")), hi: at(get("high")), clear: get("clear") };
}

const ROUND = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10];
function round(x) {
  const m = 10 ** Math.floor(Math.log10(x));
  return Number((ROUND.reduce((a, b) => Math.abs(b - x / m) < Math.abs(a - x / m) ? b : a) * m).toPrecision(2));
}

// Where one colour ends and the next begins: round numbers, which leave the last colour for the largest few. parts: the share of the sizes
// that is below each
function breaks(sizes, parts) {
  const sorted = sizes.filter((s) => s > 0).sort((a, b) => a - b), out = [];
  for (const part of sorted.length ? parts : []) {
    const b = round(sorted[Math.floor(part * sorted.length)]);
    if (b > (out[out.length - 1] || sorted[0])) out.push(b);
  }
  return out;
}

// the colours of the entries: {of(entry), swatches: [[colour, the number that it ends with]], from smallest to largest}
export function colours(entries, alone) {
  const strong = entries.filter((e) => e.clear && e.x !== 0), ends = breaks(strong.filter((e) => e.x !== null).map((e) => Math.abs(e.x)), alone ? [0.35, 0.65, 0.88] : [0.45, 0.82]);
  const ramp = (scale) => ends.length ? scale.filter((_, k) => k >= scale.length - 1 - ends.length) : scale.slice(1, 2);  // fewer steps: the stronger ones
  const step = (scale, x) => { const c = ramp(scale), k = x === null ? c.length - 1 : ends.filter((b) => Math.abs(x) >= b).length; return c[k]; };
  const of = (e) => {
    if (alone) return e.x ? step(OWN, e.x) : null;
    if (!e.change) return null;
    return e.clear ? step(e.change > 0 ? MORE : LESS, e.x) : e.change > 0 ? CHANCE.more : CHANCE.less;
  };
  const has = (side) => strong.some((e) => side * (e.change ?? e.x) > 0);
  return { of, ends, more: !alone && has(1) ? ramp(MORE) : [], less: !alone && has(-1) ? ramp(LESS) : [], own: alone && strong.length ? ramp(OWN) : [], chance: !alone && entries.some((e) => e.change && !e.clear) };
}

const count = (x) => Number.isInteger(x) || Math.abs(x) >= 100 ? whole(x) : x.toFixed(1);
const saidChange = (x, unit, digits = Number.isInteger(x) || Math.abs(x) >= 20 ? 0 : 1) => x === null ? "from 0" : unit === "percent" ? `${signed(x, digits)}%` : signed(x, digits);
function saidRange({ lo, hi }, unit) {
  if (lo === null || lo === undefined || hi === null) return "";
  const digits = Math.max(Math.abs(lo), Math.abs(hi)) >= 20 ? 0 : 1;
  return `${saidChange(lo, unit, digits)} to ${saidChange(hi, unit, digits)}`;
}

// ---------------------------------------------------------------------- the screen
// base: what the run stands beside; runs: those that can be shown; run: the one that is, "" for the base alone; found: what useWhere says; panels:
// those of the view
export function OnMap({ base, runs, run, asks, found, panels, go, some, clear }) {
  const { view, fresh, error, ground } = found;
  const wrong = error || ground.error, wait = !wrong && !(fresh && ground.fresh);
  const usual = asks.pick || asks.at || asks.area;
  return html`
    ${view && (!view.why || runs.length > 1) ? html`<${Controls} view=${view} panel=${panels.find((p) => p.name === view.panel)} runs=${runs} run=${run} asks=${asks} go=${go} />` : null}
    ${wrong ? html`<section class="ccard cstate" role="alert"><h2>This can't be worked out</h2><p class="error">${wrong}</p><div class="row-gap">
      ${some ? html`<button class="btn" onClick=${clear}>Clear filters</button>` : null}${usual ? html`<button class="btn" onClick=${() => go({ pick: "", at: "", area: "" })}>Start with the usual map</button>` : null}</div></section>` : null}
    ${wait ? html`<${Working}>Counting zone by zone. The first time, this takes some seconds…<//>` : null}
    ${view && ground.view && !wrong ? html`<div class=${wait ? "cresult cdim" : "cresult"} inert=${wait}>${view.why ? html`<section class="ccard cstate"><h2 class="mono">${soft(view.panel)}</h2>
      <p>This can't be shown on a map: ${view.why}${/[.!?]$/.test(view.why) ? "" : "."}</p>${Object.values(view.panels).some((why) => !why) ? html`<p class="mut">Pick another choice model.</p>` : null}</section>`
      : html`<${Card} view=${view} ground=${ground.view} panel=${panels.find((p) => p.name === view.panel)} base=${base} asks=${asks} some=${some} go=${go} clear=${clear} />`}</div>` : null}`;
}

// what a panel's rows are called here, by the text that the address has for them: its nests first
function options(panel) {
  if (!panel || panel.by_zone || panel.kind === "bins") return [];
  const named = (rows, nest) => rows.filter((r) => r.key.length).map((row) => ({ id: rowId(row, nest), says: rowName(panel, row), nest }));
  return [...named(panel.groups, true), ...named(panel.alternatives, false)];
}
const picked = (view) => view.key === null ? EVERY : rowId({ key: view.key }, view.nest);
const rowsIn = (view, panel) => panel && panel.value === "sum" ? first(panel.name.replace(/_/g, " ")) : first(rowsOf(view.table));

function Controls({ view, panel, runs, run, asks, go }) {
  const which = runs.length > 1 ? html`<div class="cviews" role="group" aria-label="Which run">${runs.map((r) => html`<button key=${r} class="mono" aria-pressed=${r === run} onClick=${() => go({ of: r === runs[0] ? "" : r })}>${r}</button>`)}</div>` : null;
  if (view.why) return html`<div class="cask">${which}</div>`;
  const all = options(panel), now = picked(view), nests = all.filter((o) => o.nest), rest = all.filter((o) => !o.nest), rows = rowsIn(view, panel).toLowerCase();
  const list = (its) => its.map((o) => html`<option value=${o.id}>${o.says}</option>`);
  return html`<div class="cask">
    ${which}
    ${all.length ? html`<label class="cask-one"><span>Count</span><select value=${now} onChange=${(e) => go({ pick: e.target.value })}>
      <option value=${EVERY}>all ${rows}</option>${all.some((o) => o.id === now) || now === EVERY ? null : html`<option value=${now}>${view.key.join(", ")}</option>`}
      ${nests.length ? html`<optgroup label="Together">${list(nests)}</optgroup><optgroup label="One by one">${list(rest)}</optgroup>` : list(rest)}</select></label>` : null}
    <label class="cask-one"><span>By zone of</span><select value=${view.at} onChange=${(e) => go({ at: e.target.value })}>
      ${[...view.places].reverse().map((p) => html`<option value=${p.name}>${p.said}</option>`)}</select></label>
    ${view.areas.length ? html`<label class="cask-one"><span>Show</span><select value=${view.by || ZONES} onChange=${(e) => go({ area: e.target.value })}>
      ${view.areas.map((a) => html`<option value=${a.column}>${a.said} (${a.n})</option>`)}<option value=${ZONES}>Every zone (${whole(view.zones)})</option></select></label>` : null}
    ${view.change === undefined ? null : html`<div class="cviews" role="group" aria-label="The change in">
      <button aria-pressed=${asks.unit !== "percent"} onClick=${() => go({ unit: "" })}>Numbers</button><button aria-pressed=${asks.unit === "percent"} onClick=${() => go({ unit: "percent" })}>Percent</button></div>`}
  </div>`;
}

function Card({ view, ground, panel, base, asks, some, go, clear }) {
  const alone = view.change === undefined, unit = alone ? "" : asks.unit;
  const entries = useMemo(() => read(view, view.by ? { ids: [], names: [] } : ground, unit), [view, ground, unit]);
  const rows = rowsIn(view, panel), total = numbers(view.total, null, unit), nowhere = view.nowhere;
  const option = view.key === null ? null : options(panel).find((o) => o.id === picked(view));
  const area = view.areas.find((a) => a.column === view.by), place = view.places.find((p) => p.name === view.at);
  if (!total.was && !total.now) return html`<section class="ccard cstate"><h2>Nothing to count</h2><p class="mut">None of the ${rows.toLowerCase()} are like this${some ? " under these filters" : ""}.</p>${some ? html`<button class="btn strong" onClick=${clear}>Clear filters</button>` : null}</section>`;
  const words = wordsOf({ base, run: view.run, unit, alone });
  const what = `${rows}${option ? `: ${option.says}` : view.key === null ? "" : `: ${view.key.join(", ")}`}`;
  const unclear = alone ? 0 : entries.filter((e) => e.change && !e.clear).length, moved = alone ? 0 : entries.filter((e) => e.change).length;
  return html`<article class="ccard cmap" data-visual aria-label="Map">
    <div class="cpanel-head"><div><h2>${what}</h2><p class="mut sm"><span class="mono">${soft(view.panel)}</span>, by zone of ${place.said.toLowerCase()}${area ? `, put together by ${/^[A-Z]+$/.test(area.said) ? area.said : area.said.toLowerCase()}` : ""}${alone ? null : html`. <span class="mono">${soft(view.run)}</span> beside <span class="mono">${soft(base)}</span>`}</p></div>
      <p class="cmap-total"><strong>${alone ? count(total.was) : saidChange(total.x, unit)}</strong><span class="mut sm">${alone ? "in all" : total.change ? html`in all, ${total.clear ? saidRange(total, unit) : "which could be chance"}` : "no change in all"}</span></p>
      <${Visual} name=${`map of ${view.panel}`}>${alone ? html`<p class="mono">${base}</p>` : null}${filtersSaid(asks.filters) ? html`<p class="mut sm">${filtersSaid(asks.filters)}</p>` : null}<//></div>
    <${Places} view=${view} ground=${ground} entries=${entries} words=${words} says=${`Map of ${what}: ${alone ? "how many" : "the change"} in each ${area ? area.said.toLowerCase() : "zone"}. The list beside it says the same.`} />
    ${unclear > moved / 2 ? html`<p class="cwarn sm">In ${whole(unclear)} of the ${whole(moved)} ${area ? "areas" : "zones"} with a change, it could be chance: too few households changed there.${larger(view) ? html` <span data-no-picture>Larger areas tell more: <button class="link" onClick=${() => go({ area: larger(view).column })}>show ${larger(view).said.toLowerCase()} (${larger(view).n})</button>.</span>` : ""}</p>` : null}
    ${nowhere.was || nowhere.now ? html`<p class="mut sm">Not on the map: ${count(alone ? nowhere.was : nowhere.now)} ${rows.toLowerCase()} without such a zone${alone ? "" : `, ${count(nowhere.was)} in ${base}`}.</p>` : null}
    ${alone ? null : html`<p class="mut csmall">A range holds the average change of many runs 95 times in 100, ${view.ranged === "seeds" ? "as told by the seeds of the runs" : "as told by how many households changed, and by how much"}. Pale: the range has zero in it, so the change could be chance.</p>`}
  </article>`;
}

// the next column that puts the zones into fewer areas
const larger = (view) => view.areas.find((a) => a.n < (view.by ? view.ids.length : view.zones));

// the area of each zone in the order that the map has them
export function inOrder({ zones, area }, ids) {
  const of = new Map(zones.map((zone, k) => [zone, area[k]]));
  return ids.map((id) => of.get(id) ?? -1);
}

// What the map, its key and its list say of an entry, where each is a count and its change: {alone (nothing stands beside the base), value, range
// and tip (of an entry, as text), own (of the one that was clicked), number (of the key), less and more (the ends of the key), title (of the
// list), none (that nothing is clear, or that nothing changed), nobody (of a zone without an entry)}
function wordsOf({ base, run, unit, alone }) {
  const value = (e) => alone ? count(e.was) : saidChange(e.x, unit), range = (e) => alone ? "" : saidRange(e, unit);
  return {
    alone, value, range, number: (b) => `${b}${unit === "percent" ? "%" : ""}`, less: alone ? "Few" : "Less", more: alone ? "Many" : "More",
    tip: (e) => {
      if (alone) return `${e.name}\n${count(e.was)}`;
      if (!e.change) return `${e.name}\n${count(e.was)} in both`;
      return `${e.name}\n${value(e)}${range(e) ? ` (${range(e)})` : ""}${e.clear ? "" : "\nCould be chance"}\n${base}: ${count(e.was)}\n${run}: ${count(e.now)}`;
    },
    own: (e) => alone ? count(e.was) : html`${e.change ? value(e) : "No change"}${e.change && range(e) ? html` <span class="mut">(${range(e)})</span>` : ""}<br /><span class="mut sm">${base}: ${count(e.was)}. ${run}: ${count(e.now)}.${!e.change || e.clear ? "" : " Could be chance."}</span>`,
    title: alone ? "The most" : "The largest clear changes", none: ["No place has a clear change", "No place has a change"], nobody: "none",
  };
}

// The map and the list beside it. view: {by, of, names} of the answer; ground: the zones; says: what the map is of, for those who don't see it.
// Where the colours are not those of a change: colouring, as colours() answers it; pad: of zone-map.js; keyAbove: the key stands above the
// map too, where the map is narrow
export function Places({ view, ground, entries, words, says, colouring, pad, keyAbove }) {
  const [mark, setMark] = useState({ i: -1 });  // places on the map: the area that was clicked, and the one whose row the pointer is on
  const [over, setOver] = useState(-1);
  const area = useMemo(() => view.by ? inOrder(view.of, ground.ids) : null, [ground, view.by, view.of && view.of.area.join()]);
  const { larger } = ground, coarse = larger && ground.points && !(area && canJoin(ground, area));  // the shapes are too large for what is asked
  const drawn = !!ground.points && !coarse;
  const zones = useMemo(() => area && drawn ? joined(ground, area, view.names) : ground, [ground, view.by, view.of && view.of.area.join(), view.names && view.names.join("|")]);
  const pinned = mark.on === zones ? mark.i : -1, pin = (i) => setMark({ i, on: zones });  // other areas, other places: the click is let go
  const paint = useMemo(() => colouring || colours(entries, words.alone), [entries, colouring]);
  const on = useMemo(() => new Map(entries.map((e) => [e.i, e])), [entries]);
  const fill = useMemo(() => zones.ids.map((_, i) => on.has(i) ? paint.of(on.get(i)) : null), [zones, paint, on]);
  const scene = () => [over !== pinned && over >= 0 && { kind: "ring", zone: over, colour: "#17171c", width: 2, passing: true }, pinned >= 0 && { kind: "ring", zone: pinned, colour: "#17171c", width: 3 }];
  return html`<div class="cmap-both">
      ${drawn ? html`<div>${keyAbove ? html`<div class="cmap-key"><${Key} paint=${paint} words=${words} /></div>` : null}<div class="cmap-box"><${ZoneMap} zones=${zones} stays=${ground} shade=${(i) => fill[i]} shadeKey=${fill} scene=${scene} pad=${pad}
          zoneSays=${(i) => on.has(i) ? words.tip(on.get(i)) : words.unseen && zones.names[i] ? `${zones.names[i]}\n${words.unseen}` : zones.names[i] || (view.by ? "" : `Zone ${zones.ids[i]}: ${words.nobody}`)}
          onZone=${(i) => pin(i === pinned ? -1 : i)} says=${says}>
          <${Key} paint=${paint} words=${words} /><//></div></div>`
        : html`<p class="mut cmap-none">There is no map here. ${coarse ? `The shapes are of larger zones: show ${larger.said} to see the map` : first(ground.why || "nothing says where the zones are")}. The list says the same.</p>`}
      <${List} key=${`${view.panel} ${view.by} ${view.at}`} entries=${entries} paint=${paint} words=${words} pinned=${pinned} pin=${pin} over=${setOver} on=${on} />
    </div>`;
}

// a number of the key, short from a thousand on, so that two beside each other don't run together: 2.5k, 10k, 1.5M. The breaks have two
// digits, so nothing is lost
function short(x) {
  const [size, letter] = [[1e9, "B"], [1e6, "M"], [1e3, "k"]].find(([size]) => x >= size) || [1, ""];
  return `${Number((x / size).toPrecision(2))}${letter}`;
}

// what the colours say, over the map
export function Key({ paint, words: { alone, number = String, less: least = "Less", more: most = "More", chance: pale = "Could be chance" } }) {
  const { ends, less, more, own, chance } = paint, said = (b, sign) => `${sign}${number(short(b))}`;
  const strip = (scale, sign) => html`<span class="cramp">${scale.map((c, k) => html`<span key=${c}><i style=${{ background: onPage(c) }}></i>${k < scale.length - 1 && ends[k] !== undefined ? html`<b>${said(ends[k], sign)}</b>` : null}</span>`)}</span>`;
  const back = (scale) => html`<span class="cramp">${[...scale].map((c, k) => ({ c, k })).reverse().map(({ c, k }) => html`<span key=${c}><i style=${{ background: onPage(c) }}></i>${k > 0 && ends[k - 1] !== undefined ? html`<b>${said(ends[k - 1], "\u2212")}</b>` : null}</span>`)}</span>`;
  if (alone) return own.length ? html`<div class="ckeys"><div><span>${least}</span>${strip(own, "")}<span>${most}</span></div></div>` : null;
  return html`<div class="ckeys">
    ${less.length || more.length ? html`<div class="csides">${less.length ? html`<span><span>${least}</span>${back(less)}</span>` : null}${more.length ? html`<span>${strip(more, "+")}<span>${most}</span></span>` : null}</div>` : html`<div><span>${chance ? "No clear change" : "No change"}</span></div>`}
    ${chance ? html`<div><span class="cramp"><span><i style=${{ background: onPage(CHANCE.less) }}></i></span><span><i style=${{ background: onPage(CHANCE.more) }}></i></span></span><span>${pale}</span></div>` : null}</div>`;
}

// The same numbers as a list, the largest first and the clear ones before the others
export function List({ entries, paint, words, pinned, pin, over, on }) {
  const [all, setAll] = useState(false);
  const { alone } = words;
  const sorted = useMemo(() => entries.filter((e) => words.all || (alone ? e.x : e.change)).sort((a, b) => b.clear - a.clear || (b.x === null) - (a.x === null) || Math.abs(b.x) - Math.abs(a.x) || Math.abs(b.change) - Math.abs(a.change)), [entries]);
  const clear = sorted.filter((e) => e.clear).length, own = on.get(pinned);
  const shown = sorted.slice(0, all ? MOST : LISTED);
  return html`<div class="cmap-list"><h3>${alone || clear ? words.title : words.none[sorted.length ? 0 : 1]}</h3>
    ${own ? html`<div class="cmap-own" role="status"><p><strong>${own.name}</strong> <button class="link" onClick=${() => pin(-1)} aria-label=${`Let go of ${own.name}`}>Close</button></p>
      <p>${words.own(own)}</p></div>` : null}
    <ol onPointerLeave=${() => over(-1)}>${shown.map((e) => html`<li key=${`${e.i} ${e.name}`}><button class=${e.clear ? "" : "cchance"} aria-pressed=${e.i === pinned && e.i >= 0} disabled=${e.i < 0} title=${words.tip(e)} onPointerEnter=${() => over(e.i)} onClick=${() => pin(e.i === pinned ? -1 : e.i)}>
      <i style=${{ background: onPage(paint.of(e)) }}></i><span>${e.name}</span><b>${words.value(e)}</b>${alone ? null : html`<small>${e.clear ? words.range(e) : words.unclear || "could be chance"}</small>`}</button></li>`)}</ol>
    ${shown.length < sorted.length ? html`<p class="picture-only mut sm">The first ${shown.length} of ${whole(sorted.length)}</p>` : null}
    ${sorted.length > LISTED ? html`<button class="link sm" aria-expanded=${all} onClick=${() => setAll(!all)}>${all ? `Show the first ${LISTED} only` : sorted.length > MOST ? `Show the first ${MOST} of ${whole(sorted.length)}` : `Show all ${sorted.length}`}</button>` : null}
  </div>`;
}
