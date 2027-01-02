// Where the people live who use one road, or one transit line: what the map of compare-roads.js shows once "Show where they live" is pressed
// on a card. Each zone, or each larger area, is as dark as the part of these people that lives there, and the road or line stays on the map.
import { html, useMemo, useState } from "./vendor/preact-htm.js";
import { useAsked, Working } from "./compare-asked.js";
import { colours, inOrder } from "./compare-map.js";
import { whole } from "./compare-numbers.js";
import { onPage } from "./light-dark.js";
import { canJoin, drawnOf, joined } from "./zone-areas.js";

const PAGE = Math.random().toString(36).slice(2);  // this page, so that the server can drop its older questions
const ZONES = "zones";  // the address, for the zones as they are
const LISTED = 10, MOST = 200;
const MAINLY = 0.8;  // the map goes to the places where this part of them lives
export const ENOUGH = 30;  // sampled trips: under it nothing is said of who uses a road, or where they live

// what, of: link, piece or line, and which; time: the name of a period, or "all"; area: what the address says
export function useHomes({ on, run, what, of, time, area }) {
  return useAsked("network/homes", on ? JSON.stringify([run, what, of, time, area]) : null, { run, what, of, time, page: PAGE, ...(area === ZONES ? { zones: "1" } : area ? { by: area } : {}) });
}

const part = (x) => x > 0 && x < 0.01 ? "<1%" : `${Math.round(100 * x)}%`;

// The points of the zones in which most of everybody lives, the largest places first, for the map to have in sight
function mainly(view, ground, at) {
  const all = view.groups[0].amount, total = all.reduce((a, b) => a + b, 0), places = new Set();
  let some = 0;
  for (const k of all.map((_, k) => k).sort((a, b) => all[b] - all[a])) if (some < MAINLY * total) { places.add(k); some += all[k]; }
  const zones = view.by ? view.of.zones.filter((_, z) => places.has(view.of.area[z])) : view.ids.filter((_, k) => places.has(k));
  return zones.map((id) => at.get(id)).filter((i) => i !== undefined).map((i) => [ground.points.x[i], ground.points.y[i]]);
}

// What the map and the list draw of an answer: {zones, near (what mainly gives), entries, total, sampled, paint, on}. group: {by, value}, or null for everybody. An entry is
// {name, i (its place on the map), amount, sampled, x (percent of all of them), clear}
export function useDrawn(view, ground, group) {
  const map = useMemo(() => {  // the same for every group, so that the map stays where it is
    if (!view || !ground) return null;
    const at = new Map(ground.ids.map((id, i) => [id, i])), area = view.by && ground.points ? inOrder(view.of, ground.ids) : null;
    const fits = area ? canJoin(ground, area) : !ground.larger;  // else the list alone says it
    return { at, near: mainly(view, ground, at), zones: area && fits ? joined(ground, area, view.names) : drawnOf(ground).zones, fits };
  }, [view, ground]);
  return useMemo(() => {
    if (!map) return null;
    const its = view.groups.find((g) => group ? g.by === group.by && g.value === group.value : !g.by) || { amount: [], sampled: [] };
    const total = its.amount.reduce((a, b) => a + b, 0), sampled = its.sampled.reduce((a, b) => a + b, 0), { at, near, zones, fits } = map;
    const area = view.areas.find((a) => a.column === view.by);
    const entries = view.ids.map((id, k) => {
      const own = at.get(id) ?? -1, i = !fits ? -1 : view.by ? k : own, said = view.by ? view.names[k] : ground.names[own];
      const name = view.by ? /^-?[\d.]+$/.test(said) ? `${area.said} ${said}` : said : said ? `${said}, zone ${id}` : `Zone ${id}`;
      return { name, i, amount: its.amount[k] || 0, sampled: its.sampled[k] || 0, x: 100 * (its.amount[k] || 0) / (total || 1), clear: true };
    }).filter((e) => e.amount);
    return { zones, near, entries, total, sampled, paint: colours(sampled < ENOUGH ? [] : entries, true), on: new Map(entries.map((e) => [e.i, e])), few: sampled < ENOUGH };
  }, [map, group && `${group.by}:${group.value}`]);
}

const trips = (n) => `${whole(Math.max(1, n))} sampled ${Math.round(n) <= 1 ? "trip" : "trips"}`;
export const tip = (e, things) => `${e.name}\n${part(e.x / 100)} of them, about ${whole(e.amount)} ${things}\n${trips(e.sampled)}`;

// Which group, and by which areas
export function HomesAsk({ view, splits, group, area, go }) {
  return html`${splits.length ? html`<label class="cask-one"><span>Of</span><select value=${group ? `${group.by}:${group.value}` : ""} onChange=${(e) => go({ who: e.target.value })}><option value="">everybody</option>${splits.map((s) =>
      html`<optgroup key=${s.by} label=${s.said}>${s.values.map((v) => html`<option key=${v.value} value=${`${s.by}:${v.value}`}>${v.said}</option>`)}</optgroup>`)}</select></label>` : null}
    ${view && view.areas.length ? html`<label class="cask-one"><span>Homes by</span><select value=${area === ZONES ? ZONES : view.by || ZONES} onChange=${(e) => go({ area: e.target.value })}>
      ${view.areas.map((a) => html`<option key=${a.column} value=${a.column}>${a.said} (${a.n})</option>`)}<option value=${ZONES}>Every zone (${whole(view.zones)})</option></select></label>` : null}`;
}

// The list beside the map. name: of the road or line; back: to its card
export function Homes({ asked, drawn, name, words, group, over, back }) {
  const { when, things, shown } = words, [all, setAll] = useState(false), what = things === "riders" ? "ride" : "drive on";
  const rows = drawn ? [...drawn.entries].sort((a, b) => b.amount - a.amount) : [];
  return html`<section class="cnet-card" aria-label="Where they live"><button class="link sm" onClick=${back}>Back to ${name}</button>
    <h2 class="cnet-say">${group ? `${group.said}: where` : "Where"} those who ${what} ${name} live</h2>
    ${asked.error ? html`<p class="error">${asked.error}</p>` : !asked.fresh || !drawn ? html`<${Working}>Finding the trips that use it and the homes of the people. The first time, this can take half a minute, and more for the whole day…<//>`
    : drawn.few ? html`<p class="mut sm">${drawn.total ? `Only about ${trips(drawn.sampled)} of them ${Math.round(drawn.sampled) <= 1 ? "uses" : "use"} it ${when}, too few to say where they live.` : `None of them use it ${when}.`}</p>`
    : html`<p class="mut sm">In ${shown}, ${when}: about ${whole(drawn.total)} ${things === "riders" ? "riders" : "vehicles of residents"}, from ${trips(drawn.sampled)}</p>
      <ol onPointerLeave=${() => over(-1)}>${rows.slice(0, all ? MOST : LISTED).map((e) => html`<li key=${e.name}><button title=${tip(e, things)} onPointerEnter=${() => over(e.i)} onFocus=${() => over(e.i)} onClick=${() => over(e.i)}>
        <i style=${{ background: onPage(drawn.paint.of(e)) }}></i><span>${e.name}</span><b>${part(e.x / 100)}</b><small>about ${whole(e.amount)}, from ${trips(e.sampled)}</small></button></li>`)}</ol>
      ${rows.length > LISTED ? html`<button class="link sm" aria-expanded=${all} onClick=${() => setAll(!all)}>${all ? `Show the first ${LISTED} only` : `Show ${rows.length > MOST ? `the first ${MOST}` : `all ${rows.length}`}`}</button>` : null}
      <p class="mut csmall">A place with few sampled trips says little: with 10 of them its share can be a third more or less.${things === "riders" ? "" : " Traffic from a file, such as trucks, has no home here."}</p>`}</section>`;
}
