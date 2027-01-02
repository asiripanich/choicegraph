// One choice of a household's day: what was taken and how likely that was, what else was available, and why this and not that. What the household's own answer has stands there at once; the rest is /api/choice's, which choice-space.js reads.
// What is picked here is seen on the map as well: useChoice() holds it for both, and says what the map draws and shades.
import { html, useEffect, useMemo, useRef, useState } from "./vendor/preact-htm.js";
import { first } from "./common.js";
import {
  amongSays, beside, classesOf, count, gapSays, half, halfSays, hourSays, levelsOf, nth, oddsSay, placeSays, REST, rivalOf, scaleOf, shortly, signed, spaceOf, zoneSays,
} from "./choice-space.js";
import { chanceSays, ended, goesHome, Icon, iconOf, lower, notDrawn, RARE, timeSays, whoseSays } from "./day-timeline.js";
import { asks, useAnswer } from "./keep-answer.js";
import { Working } from "./compare-asked.js";
import { amount, Changed, Curve, saidOf } from "./what-if-curve.js";
import { onPage } from "./light-dark.js";
import { wholeAddress } from "./whole-model.js";
import { drawnOf } from "./zone-areas.js";
import { MiniMap, VIOLET } from "./zone-map.js";
import { Visual } from "./visual.js";

const FEW = 6, SHORT = 10;  // options that are shown at first, and as many as are shown all
const INK = "#17171c", QUIET = "#5d5f6b", ACCENT = "#6420d8";
const SHADES = rampOf(["#f7f4fe", "#e4dafc", "#c9b5f8", "#a985f2", "#8a55ec", "#6d28e8", "#3f0f9b"], 32);  // from the least to the most

// colours in between these
function rampOf(colours, steps) {
  const parts = colours.map((c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16)));
  return Array.from({ length: steps }, (_, i) => {
    const at = i / (steps - 1) * (parts.length - 1), k = Math.min(parts.length - 2, Math.floor(at));
    return `#${parts[k].map((v, j) => Math.round(v + (parts[k + 1][j] - v) * (at - k)).toString(16).padStart(2, "0")).join("")}`;
  });
}

// ---------------------------------------------------------------------- what is picked, for the panel and the map
// choice: the one that is open, or null; got: the server's answer about it (useAnswer of households.js); places: the answer of /api/map, or null;
// drawing: what the map draws of the day (households.js), null when there is no map. It answers {space, wait, error, views, view, setView,
// layers, layer, setLayer, rival, pick, all, setAll, point, ...}, and for the map {fills, frame, items, pointer, says, go}
export function useChoice({ h, choice, got, places, drawing }) {
  const [picked, setPicked] = useState({});  // {view, layer, rival, far, all} of each choice by its id: it is as it was left when one comes back
  const now = choice && picked[choice.id] || {}, set = (to) => setPicked((was) => ({ ...was, [choice.id]: { ...was[choice.id], ...to } }));
  const pointer = useMemo(makePointer, []), shown = useRef(null);
  const [sort, setSort] = useState("total");  // of a list with totals: "total", or "chance". It stays from one choice to the next
  const drawn = useMemo(() => places && drawing ? drawnOf(places) : null, [places, !drawing]), zones = drawn && drawn.zones, of = drawn && drawn.of;
  const answer = choice && got.fresh ? got.answer : null, zoned = !!choice && choice.kind === "where";
  const row = useMemo(() => new Map(places ? places.ids.map((id, i) => [id, i]) : []), [places]);  // of a zone in `places`
  const index = drawn ? drawn.at : row;  // its place on the map, which zones have in common that lie in one larger zone (`of`)
  const space = useMemo(() => answer && spaceOf(answer, (zone) => (places && places.names[row.get(zone)]) || h.place(zone)), [answer, places]);
  const known = space && space.looked ? space : null, wait = !!choice && !space && !got.error;

  const views = useMemo(() => known && known.zoned ? viewsOf(known, choice) : [], [known]);
  // It opens on the sampled zones where they have totals: the others have none, as the run drew nothing for them
  const view = views.find((v) => v.key === now.view) || views.find((v) => v.key === "looked" && known.looked.total) || views[0] || null;
  const middle = useMemo(() => {  // what is to be in sight besides the trips
    if (!zones || !known) return [];
    return known.zoned ? middleOf(known.all, h.home, zones, index) : [...new Set(known.reach.map((r) => r.zone))].flatMap((zone) => aroundOf(zone, zones, index));
  }, [known, zones]);
  const base = drawing ? [...drawing.frame, ...middle] : [];
  const layers = useMemo(() => zones && known ? layersOf(known, zones, index, inside(base, zones), of && places.larger.of) : [], [known, zones, drawing]);
  const layer = layers.find((l) => l.key === (now.layer === undefined && !zoned ? "reach 0" : now.layer)) || null;
  const fills = useMemo(() => layer ? layer.fills : view && zones ? fillsOf(view, zones, index, of) : null, [layer, view, zones]);
  const rival = !known ? null : now.rival !== undefined && known.all.at(now.rival) >= 0 ? now.rival : rivalOf(known);
  const pick = (key, far) => set(key === known.taken || key === rival ? { rival: undefined, far } : { rival: key, far });
  const at = (zone) => pointOf(zones, index.get(zone));

  // While the answer about a zone is awaited the map stays where it is, so that it moves once. It moves too for an option that is picked in the list
  if (drawing && !(wait && zoned && shown.current)) {
    const far = now.far && at(rival) && !within(boxOf(base), at(rival)) ? [at(rival)] : [], points = [...base, ...far];
    shown.current = { points, key: `${drawing.key}|${JSON.stringify(points.slice(drawing.frame.length))}` };
  }
  const items = useMemo(() => zones && zoned ? markedOf({ choice, known, view: layer ? null : view, rival, pick, index, at, of }) : [],
    [choice, known, view, layer, rival, zones]);
  const open = (zone) => !!known && known.zoned && known.all.at(zone) >= 0;
  const next = (i) => of[i] && known.all.keys.find((zone) => index.get(zone) === i && zone !== known.taken && zone !== rival);  // the likeliest to compare
  const saysAll = (i) => {
    const zone = known && known.zoned ? next(i) : undefined, n = of[i] ? of[i].length : 0;
    return [zones.names[i], layer ? layer.says(i) && `${layer.says(i)} on average` : view && `${sumSays(view, i, index)}, in all its ${n === 1 ? "one zone" : `${n} zones`}`,
      zone !== undefined && `Click to compare ${zoneSays(h.place(zone), zone)}, the likeliest here`].filter(Boolean).join("\n");
  };
  const says = (i) => {
    const zone = zones.ids[i], name = zoneSays(zones.names[i] || h.place(zone), zone), compare = open(zone) && zone !== known.taken && zone !== rival;
    return [name, layer ? layer.says(i) : view && view.says(zone), compare && "Click to compare"].filter(Boolean).join("\n");
  };
  return {
    space, known, wait, error: choice && got.error, zones, index, row, of, views, view, layers, layer, rival, pick,
    setView: (key) => set({ view: key, layer: null }), setLayer: (key) => set({ layer: layer && layer.key === key ? null : key }),
    all: !!now.all, setAll: (all) => set({ all }), sort, setSort, point: (zone) => pointer.at(index.get(zone) ?? -1),
    fills, frame: shown.current, base, items, pointer, says: view || layer ? of ? saysAll : says : undefined,
    go: known && known.zoned ? of ? (i) => { const zone = next(i); if (zone !== undefined) pick(zone); } : (i) => { if (open(zones.ids[i])) pick(zones.ids[i]); } : undefined,
  };
}

// The zone that the pointer is at in the panel, by its place on the map. The map hears of it as of a clock, and rings it without a render
function makePointer() {
  const heard = new Set();
  const pointer = {
    zone: -1,
    on(fn) { heard.add(fn); return () => heard.delete(fn); },
    at(zone) { if (zone === pointer.zone) return; pointer.zone = zone; for (const fn of [...heard]) fn(); },
  };
  return pointer;
}

// what the map can be shaded by, [{key, name, short, list, says(zone), line}]; short: the name on a phone, line: a sentence over the list
function viewsOf({ all, every, looked, near, nouns, taken }, c) {
  const n = looked.keys.length;
  const odds = (list, none) => (zone) => { const at = list.at(zone); return at < 0 ? none : oddsSay(list.chance[at], at, list, nouns); };
  const views = [{
    key: "all", name: "Every zone", short: "Every zone", list: all, says: odds(all, "Not available for this choice"), line: halfSays(all, nouns),
    tip: "The probability of each zone when the choice is among all that are available.",
  }];
  if (every) views.push({
    key: "looked", name: `The ${n === 1 ? "one" : n} sampled`, short: "Sampled", list: looked, says: odds(looked, "Not sampled"),
    tip: `${n === 1 ? "The only zone" : `The ${n} zones`} that the run drew for this choice. It chose ${n === 1 ? "it" : "among these"}.`,
    line: `The run draws some zones for each choice, and ${n === 1 ? "here it drew only this one" : `chooses from these ${n}`}.`,
  });
  if (near) views.push(neighboursOf(near, c));
  return views;
}
// what the others chose who live in the same zone: one for each person, tour or trip
function neighboursOf(near, c) {
  const of = count(near.of), many = (at) => at < 0 ? "None" : count(near.counts[at]), each = c.trip !== null ? "trip" : c.tour !== null ? "tour" : "";
  const its = { key: "near", name: each ? "What neighbours chose" : `What ${of} neighbours chose`, short: "Neighbours", list: near };
  const tip = (who) => each ? `Where ${who} went.` : `What ${who} chose.`;
  if (near.of === 1) {
    const who = each ? `the only other ${each} of people who live in the same zone` : "the only other one who lives in the same zone";
    return { ...its, tip: tip(who), name: each ? its.name : "What one neighbour chose", says: (zone) => `${near.at(zone) < 0 ? "Not chosen" : "Chosen"} by ${who}`,
      line: `${first(who)} chose ${near.took < 0 ? near.says[0] : "the zone chosen here too"}.` };
  }
  const who = each ? `other ${each}s of people who live in the same zone` : "others who live in the same zone", n = half(near.share);
  return {
    ...its, tip: tip(who), says: (zone) => `${many(near.at(zone))} of the ${of} ${who}`,
    line: `${n === 1 ? `At least half of the ${of} ${who} chose the same zone` : `Half of the ${of} ${who} chose one of ${count(n)} zones`}. ${many(near.took)} of them chose the zone chosen here.`,
  };
}

// what the zones of a larger zone have together: a part of the chance, or of the neighbours
function sumSays({ list }, i, index) {
  const its = list.keys.map((_, k) => k).filter((k) => index.get(list.keys[k]) === i), sum = (values) => its.reduce((all, k) => all + values[k], 0);
  return list.counts ? `${count(sum(list.counts))} of the ${count(list.of)} neighbours` : `${its.length ? chanceSays(sum(list.share)) : "no"} probability`;
}

// the colours of the zones by the class of their share, in the order of the map's zones. In a list of some zones the last ones are seen as well.
// of: there where the map has larger zones, whose shares are those of their zones together
function fillsOf({ key, list }, zones, index, of) {
  const fills = new Array(zones.ids.length).fill(null), least = key === "all" ? 0 : 1;
  if (of) {
    const sums = new Array(fills.length).fill(0);
    list.keys.forEach((zone, k) => { if (index.has(zone)) sums[index.get(zone)] += list.share[k]; });
    classesOf(sums).forEach((k, i) => { const shade = sums[i] > 0 ? Math.max(k, least) : 0; if (shade) fills[i] = VIOLET[shade]; });
    return fills;
  }
  classesOf(list.share).forEach((k, at) => {
    const i = index.get(list.keys[at]), shade = Math.max(k, least);
    if (i !== undefined && shade) fills[i] = VIOLET[shade];
  });
  return fills;
}

// The parts of the utility and what the model knows of a zone, each over the zones: [{key, name, kind, fills, says(i)}]. A part that is the
// same everywhere is no map. larger: for each zone the place of the larger one that the map has in its stead, which gets their mean
function layersOf(space, zones, index, among, larger) {
  const mean = (pairs) => {
    const sums = zones.ids.map(() => [0, 0]);
    for (const [i, v] of pairs) if (i >= 0 && v !== null && v !== undefined) { sums[i][0] += v; sums[i][1] += 1; }
    return sums.map(([sum, n]) => n ? sum / n : null);
  };
  const layer = (key, name, kind, values, words, own) => {
    const some = values.filter((v) => v !== null);
    if (some.every((v) => v === some[0])) return null;
    const fills = levelsOf(values, among).map((x) => x === null ? null : SHADES[Math.round(x * (SHADES.length - 1))]);
    return { key, name, kind, own, fills, says: (i) => values[i] === null ? "" : `${name} ${words(values[i])}` };
  };
  if (!space.zoned) return space.reach.map((r, at) => layer(`reach ${at}`, r.says, "reach", larger ? mean(r.values.map((v, k) => [larger[k], v])) : r.values, shortly, index.get(r.zone))).filter(Boolean);
  const places = space.all.keys.map((zone) => index.get(zone));
  return space.all.parts.map(({ name, adds }, at) => {
    const values = larger ? mean(adds.map((v, k) => [places[k] ?? -1, v])) : new Array(zones.ids.length).fill(null);
    if (!larger) adds.forEach((v, k) => { if (places[k] !== undefined) values[places[k]] = v; });
    return layer(`part ${at}`, name, "part", values, (v) => `${v > 0 ? "+" : ""}${v.toFixed(2)}`);
  }).filter(Boolean);
}

// where most of the chance is: the points of the zones that hold half of it together, but for the few furthest from home
function middleOf(list, home, zones, index) {
  const own = pointOf(zones, index.get(home)), points = list.keys.slice(0, half(list.share)).map((zone) => pointOf(zones, index.get(zone))).filter(Boolean);
  return own ? nearest(points, own, Math.ceil(0.92 * points.length)) : points;
}
// the points of the zones around one, so that one sees how it stands among them
function aroundOf(zone, zones, index) {
  const own = pointOf(zones, index.get(zone));
  return own ? nearest(zones.ids.map((_, i) => pointOf(zones, i)).filter(Boolean), own, Math.max(12, Math.ceil(0.03 * zones.ids.length))) : [];
}
function nearest(points, [x, y], n) {
  const far = (point) => Math.hypot(point[0] - x, point[1] - y);
  return points.sort((a, b) => far(a) - far(b)).slice(0, n);
}
// the point of a zone by its place on the map, null where the map does not have it
const pointOf = ({ points: { x, y } }, i) => i === undefined || x[i] === null || y[i] === null ? null : [x[i], y[i]];
function boxOf(points) {
  const x = points.map((p) => p[0]), y = points.map((p) => p[1]);
  return [Math.min(...x), Math.min(...y), Math.max(...x), Math.max(...y)];
}
const within = ([x0, y0, x1, y1], [x, y]) => x >= x0 && x <= x1 && y >= y0 && y <= y1;
// whether a zone, by its place, is in sight of a map of these points, or nearly
function inside(points, { points: { x, y } }) {
  if (!points.length) return () => true;
  const [x0, y0, x1, y1] = boxOf(points), more = 0.2 * Math.max(x1 - x0, y1 - y0);
  return (i) => within([x0 - more, y0 - more, x1 + more, y1 + more], [x[i], y[i]]);
}

// what the map draws of a choice of a zone: rings round the one taken and the one it is beside, and their names with those of the likeliest
function markedOf({ choice, known, view, rival, pick, index, at, of }) {
  const then = choice.now && choice.now.zone !== null && choice.now.zone !== rival && at(choice.now.zone);
  const own = at(choice.zone), other = known && rival !== null && at(rival), its = other && known.all.says[known.all.at(rival)];
  const list = view && view.list, most = matchMedia("(max-width: 560px)").matches ? 2 : 4;
  const share = (zone) => list && list.at(zone) >= 0 ? chanceSays(list.share[list.at(zone)]) : "";
  const label = (zone, says, more) => ({ kind: "label", at: at(zone), text: says, more: share(zone), gap: 14, ...more });
  const names = new Set([choice.took, its, then && choice.now.says]), some = [];  // a name is written once
  const full = new Set(of ? [choice.zone, other && rival].map((zone) => index.get(zone)) : []);  // a larger zone has the label of one of its zones
  for (let i = 0; list && i < Math.min(40, list.keys.length) && some.length < most; i++) {
    const zone = list.keys[i], says = list.says[i];
    if (names.has(says) || !at(zone) || zone === rival || full.has(index.get(zone))) continue;
    names.add(says);
    if (of) full.add(index.get(zone));
    some.push(label(zone, says, { says: `${zoneSays(says, zone)}\n${view.says(zone)}`, go: known.all.at(zone) < 0 ? undefined : () => pick(zone) }));
  }
  return [
    other && { kind: "ring", zone: index.get(rival), colour: QUIET },
    own && { kind: "ring", zone: index.get(choice.zone), colour: INK },
    own && label(choice.zone, choice.took, { main: true, must: true, edge: ACCENT, gap: 16 }),
    then && { ...label(choice.now.zone, choice.now.says, { must: true, gap: 16 }), more: "in the end" },
    other && label(rival, its, { must: true }),
    ...some,
  ].filter(Boolean);
}

// ---------------------------------------------------------------------- over the map
// which chance is shown: over the map, or in the panel where there is no map
export function Views({ seen, narrow }) {
  if (seen.views.length < 2) return null;
  const button = (v) => html`<button key=${v.key} aria-pressed=${!seen.layer && seen.view === v} aria-label=${v.name} aria-describedby=${`hh-tip-${v.key}`}
      onClick=${() => seen.setView(v.key)}><span class="hh-long">${v.name}</span><span class="hh-short">${v.short}</span></button>
    <span key=${`tip-${v.key}`} id=${`hh-tip-${v.key}`} class="hh-tip" role="tooltip">${v.tip}</span>`;
  return html`<div class=${`hh-views${narrow ? " hh-narrow" : ""}`} role="group" aria-label="What is shown of the zones">${seen.views.map(button)}</div>`;
}

const Swatches = ({ colours }) => html`<span class="hh-swatches" aria-hidden="true">${colours.map((c) => html`<i style=${{ background: onPage(c) }}></i>`)}</span>`;
const LEGENDS = {
  all: "Less to more likely. The two strongest shades hold half of the probability.",
  looked: "Less to more likely, of the sampled zones.",
  near: "Fewer to more of the neighbours.",
};
// what the shade of the zones says
export function Legend({ seen: { layer, view, setLayer, setView, fills } }) {
  if (!fills) return null;
  if (!layer) return html`<div class="hh-legend"><${Swatches} colours=${VIOLET.slice(1)} /><span>${LEGENDS[view.key]}</span></div>`;
  const says = layer.kind === "part" ? ["stronger favours the zone more", "Show the probability"] : ["stronger is more", "Take it off"];
  return html`<div class="hh-legend"><${Swatches} colours=${[2, 11, 20, 31].map((i) => SHADES[i])} />
    <span><b>${layer.name}</b>: ${says[0]}. <button class="link" onClick=${() => layer.kind === "part" ? setView("all") : setLayer(layer.key)}>${says[1]}</button></span></div>`;
}

// ---------------------------------------------------------------------- the panel
// h: the household (read() of day-timeline.js); choice: one of h.choices; n: the person whose day is open, 0 for everyone;
// open({n} or {choice}): goes there; seen: of useChoice
export function HouseholdChoice({ h, choice: c, n, open, seen, ways }) {
  const { known, space } = seen, its = { h, c, seen };
  const list = h.choices.filter((x) => n ? x.who.includes(n) : x.who.length !== 1), at = list.findIndex((x) => x.id === c.id);
  const turn = (to, name) => html`<button class="btn" disabled=${!to} title=${to && to.title} onClick=${() => open({ choice: to.id })}>${name}</button>`;
  return html`<header>
      <button class="link" onClick=${() => open({ n })}>‹ ${n ? `The day of ${lower(h.people[n - 1].name)}` : "The household's day"}</button>
      <h2>${c.title}</h2>${c.sentence ? html`<p>${c.sentence}</p>` : null}
      <p class="mut">${whoseSays(h, c)}${aboutSays(h, c)}</p></header>
    <${Taken} ...${its} />
    ${ways ? html`<p class="mut">${waysSay(ways)}</p>` : null}
    ${seen.wait ? html`<p class="mut hh-slow" role="status">Working out what else was available…</p>` : null}
    ${seen.error ? html`<p class="error">${ended(`What else was available can't be shown: ${seen.error}`)}</p>` : null}
    ${space && space.why ? html`<div class="hh-notes"><p>What else was available can't be worked out again. ${ended(space.why)}</p></div>` : null}
    ${c.now && known && known.all.keys.length > 1 ? html`<p class="mut">The rest is about the first choice, <b>${c.took}</b>.</p>` : null}
    ${known && known.all.keys.length > 1 ? html`<${Options} key=${c.id} ...${its} />
      <${Beside} ...${its} /><${Parts} ...${its} />` : null}
    ${known && known.all.keys.length > 1 ? html`<${Moved} key=${`moved ${c.id}`} h=${h} c=${c} />` : null}
    ${known ? html`<${Known} ...${its} />` : null}
    ${known && known.notes.length ? html`<div class="hh-notes">${known.notes.map((text) => html`<p>${ended(text)}</p>`)}</div>` : null}
    <p><a class="link" href=${`#${wholeAddress({ run: h.run, model: c.model, option: c.zone === null ? c.option : "" })}`}>${c.zone === null ? `Who else ${c.now ? `chose ${c.took}` : "chose this"}, and why` : "What everybody chose, and why"}</a></p>
    <p class=${`hh-foot${seen.wait ? " hh-unseen" : ""}`}>From the choice log: <span class="mono">${c.model}</span>, key ${c.key}</p>
    <div class="hh-turn">${turn(list[at - 1], "‹ Earlier")}${turn(list[at + 1], "Next ›")}</div>`;
}

// how the drivers between the two zones of a trip were split: the map draws the ways (households.js)
function waysSay({ ways, rest }) {
  if (ways.length < 2) return "On the map: the roads that all drivers between the two zones took at this time of the day.";
  const more = rest >= 0.005 ? ` ${Math.round(100 * rest)}% took ways that are not drawn.` : "";
  return `On the map: ${Math.round(100 * ways[0].share)}% of the drivers between the two zones took the way in colour, and ${rest < 0.005 && ways.length === 2 ? "the others the grey one" : "others the grey ones"}.${more} The run does not say which way this trip went.`;
}

// the trip or the tour that it is about
function aboutSays(h, c) {
  const trip = c.trip === null ? null : h.trip(c.trip), tour = c.tour === null ? null : h.tours.find((t) => t.id === c.tour);
  if (!trip) return tour && tour.says ? `: the tour for ${lower(tour.says)}` : "";
  const from = trip.from === h.home ? "home" : h.place(trip.from), to = goesHome(h, trip) ? "home" : `to ${h.place(trip.to)}`;
  return `: the trip from ${from} ${to}${h.timed ? ` at ${timeSays(trip.leave)}` : ""}`;
}

// never more than it is: 99.96% is 99.9%
function shareSays(below) {
  const digits = below >= RARE ? 10 : 1;
  return `${Math.min(99.9, Math.floor(below * 100 * digits) / digits)}%`;
}

// Whether a model of a run looks at some of the zones only: the card is then as high before the answer as after it
const SAMPLED = new Map();

// What was taken, its chance and its place. Where a later step changed it, what the run ended with comes first, and why
function Taken({ h, c, seen: { known, wait } }) {
  const model = `${h.run}|${c.model}`, zoned = c.kind === "where", drawn = known ? known.looked.keys.length : 0;
  if (known && zoned) SAMPLED.set(model, !!known.every);
  const some = known ? known.every : wait && zoned && SAMPLED.get(model) !== false;
  const odds = () => {
    if (known && known.all.keys.length === 1) return "There was nothing else to choose";
    if (!c.chance) return notDrawn(c);
    if (!known) return `${chanceSays(c.chance)} probability`;
    return oddsSay(known.every ? known.every.chance[known.every.took] : c.chance, known.all.took, known.all, known.nouns);
  };
  const seldom = c.below >= 0.5 && c.chance < 0.5 && c.chance > 0 && drawn !== 1, rare = c.below >= RARE;
  const answer = html`<b>${first(c.took)}</b>
    ${wait && some ? html`<span class="hh-slow hh-ghost" aria-hidden="true">\u00a0</span>` : html`<span>${odds()}</span>`}
    ${some ? html`<span class="mut">${chanceSays(c.chance)} among the ${drawn === 1 ? "one sampled zone" : drawn ? `${drawn} sampled zones` : "sampled zones"}</span>` : null}
    ${seldom ? html`<span class=${rare ? "hh-bad" : "mut"}>${rare ? html`<i class="hh-rare"></i> ` : null}Less likely than ${shareSays(c.below)}
      ${" "}of such choices in this run</span>` : null}`;
  if (!c.now) return html`<div class="hh-answer">${answer}</div>`;
  return html`<div class="hh-answer"><b>${first(c.now.says)}</b><span>${c.now.why}</span>
    <div class="hh-first"><span>${c.now.first}</span>${answer}</div></div>`;
}

// ---------------------------------------------------------------------- what was available
function Options({ c, seen }) {
  const { known, view, zones } = seen, { hours } = known.looked, list = view ? view.list : known.looked;
  const line = list.total ? "" : view ? view.line : list.keys.length > SHORT ? halfSays(list, known.nouns) : "";
  return html`<section data-visual><${Visual} name=${`${c.title}, what was available`} side><h2>${c.title}</h2><//><h2>What was available</h2>
    ${zones ? null : html`<${Views} seen=${seen} narrow=${true} />`}
    ${line ? html`<p class="mut">${line}</p>` : null}
    ${hours && hours[0].length > 1 ? html`<${Hours} seen=${seen} />` : html`<${List} c=${c} seen=${seen} list=${list} />`}</section>`;
}

// The options, a few of them with the one taken and the one it is beside, or all of them in a box that scrolls. With random draws that
// can be made again, a bar is the utility and its draw, and the highest is first; else it is the probability beside the likeliest.
// One stop of the Tab key; the arrows go from one to the next
function List({ c, seen, list }) {
  const { known, rival, pick, all, setAll, sort, point } = seen, box = useRef(null), { total } = list;
  const [upto, setUpto] = useState(60);  // rows that are there: more come as the box is scrolled
  const [find, setFind] = useState("");
  const many = list.keys.length, own = list.at(known.taken), other = rival === null ? -1 : list.at(rival);
  const short = !list.hours && many > SHORT, open = all || !short, looks = open && many > 40;  // looks: there is a field to find one
  const nameOf = (i) => known.zoned ? zoneSays(list.says[i], list.keys[i]) : list.says[i];
  const byTotal = !!total && sort === "total" && !list.hours;
  const scale = useMemo(() => {
    if (!total) return null;
    const places = total.map((_, i) => i), top = [...places].sort((a, b) => total[b] - total[a]).slice(0, FEW);
    return scaleOf(list, list.hours ? places : [...new Set([...top, ...places.slice(0, FEW), own])].filter((i) => i >= 0));
  }, [list]);
  const order = useMemo(() => {
    const places = list.keys.map((_, i) => i), word = looks ? find.trim().toLowerCase() : "";
    if (list.hours) places.sort((a, b) => list.hours[a][0] - list.hours[b][0]);  // hours stand in their own order
    else if (byTotal) places.sort((a, b) => total[b] - total[a]);
    return word ? places.filter((i) => nameOf(i).toLowerCase().includes(word)) : places;
  }, [list, looks, find, byTotal]);
  const rows = useMemo(() => {
    const some = order.slice(0, open ? upto : FEW), pinned = new Set(open ? [own] : [own, other]);
    return [...some, ...[...pinned].filter((i) => i >= 0 && !some.includes(i)).sort((a, b) => order.indexOf(a) - order.indexOf(b))];
  }, [order, open, upto, own, other]);
  useEffect(() => { setUpto(60); if (box.current) box.current.scrollTop = 0; }, [order, all]);
  const more = ({ currentTarget: at }) => { if (upto < order.length && at.scrollTop + at.clientHeight > at.scrollHeight - 300) setUpto(upto + 120); };
  const zone = (e) => { const row = e.target.closest("[data-at]"); if (known.zoned) point(row ? list.keys[row.dataset.at] : -1); };
  const became = (i) => !!c.now && (c.now.zone === null ? list.says[i] === c.now.says : list.keys[i] === c.now.zone);
  const stop = rows.includes(other) ? other : rows[0], most = Math.max(...list.share) || 1;
  const below = (i) => i === own ? "highest" : gapSays(total[own] - total[i]);
  const row = (i, at) => {
    const key = list.keys[i], taken = i === own, can = known.all.at(key) >= 0, chance = chanceSays(list.share[i]);
    const nthSays = !total && short && i >= FEW && (taken || !all) ? nth(i + 1) : "";  // of a list in the order of the probability
    const sub = [nameOf(i) === list.says[i] ? "" : `zone ${key}`, nthSays, became(i) ? "in the end" : ""].filter(Boolean).join(", ");
    const says = `${nameOf(i)}: ${list.counts ? `${count(list.counts[i])} of ${count(list.of)}` : `${chance} probability`}${total ? utilitySays(list, i, own) : ""}`;
    return html`<button key=${key} role="option" data-at=${i} class=${`hh-op${taken ? " hh-taken" : ""}${short && !all && at === FEW ? " hh-apart" : ""}`}
        title=${says} aria-label=${`${says}${taken ? ", the one chosen" : ""}${became(i) ? ", what it was in the end" : ""}`} aria-selected=${i === other} aria-disabled=${!can}
        aria-setsize=${many} aria-posinset=${i + 1} tabindex=${i === stop ? 0 : -1} onClick=${can ? () => pick(key, true) : null}>
      ${list.look ? html`<${Icon} is=${iconOf(list.look[i])} />` : null}
      <span class="hh-took"><span>${list.says[i]}</span>${sub ? html` <span class="mut">${sub}</span>` : null}</span>
      ${total ? html`<${Stack} list=${list} i=${i} scale=${scale} /><span class="hh-gap">${below(i)}</span>`
    : html`<span class="hh-meter"><i style=${{ width: `${Math.max(1.5, 100 * list.share[i] / most)}%` }}></i></span>`}<span class="hh-chance">${chance}</span></button>`;
  };
  return html`${looks ? html`<input class="find" type="search" aria-label="Find in what was available" value=${find} onInput=${(e) => setFind(e.target.value)}
      placeholder=${known.zoned ? "A place, or the number of a zone" : "A word of an alternative"} />` : null}
    ${total ? html`<${Head} list=${list} seen=${seen} boxed=${open && many > 14} cut=${rows.some(scale.cut)} />` : null}
    <div class=${`hh-ops${open && many > 14 ? " hh-box" : ""}${list.look ? " hh-looks" : ""}${total ? " hh-totals" : ""}`} ref=${box} role="listbox"
      aria-label="What was available. Choose one to compare it" onScroll=${open ? more : null} onKeyDown=${walk}
      onPointerOver=${zone} onPointerLeave=${() => point(-1)} onfocusin=${zone} onfocusout=${() => point(-1)}>${rows.map(row)}</div>
    ${short ? html`<button class="link" aria-expanded=${all} onClick=${() => { setAll(!all); setFind(""); }}>
      ${all ? "Show fewer" : `Show all ${count(many)}`}</button>` : null}`;
}

// the utility and the draw of an option, and how it stands to the one chosen, for the pointer and a screen reader
function utilitySays({ utility, draw, total }, i, own) {
  const to = i === own ? "the highest total" : `total ${gapSays(total[own] - total[i]).replace("−", "")} below the one chosen`;
  return `, utility ${utility[i].toFixed(2).replace("-", "−")}, random draw ${signed(draw[i])}, ${to}`;
}
// the same under the table of hours, where there is no bar: the total alone
const gridSays = (total, i, own) => i === own ? ", the highest total utility" : `, total utility ${gapSays(total[own] - total[i]).replace("−", "")} below the chosen`;

// what the colours of the bars are, and the names of the columns. Two of them sort the list
function Head({ list, seen: { sort, setSort }, boxed, cut }) {
  const by = (key, name, says) => list.hours ? html`<span class=${`hh-${key}`}>${name}</span>`
    : html`<button class=${`hh-${key === "total" ? "gap" : "chance"}`} aria-pressed=${sort === key} title=${says} onClick=${() => setSort(key)}>
      ${name}${sort === key ? "\u00a0▾" : ""}</button>`;
  return html`<p class="hh-keys"><span><i class="hh-det"></i>Deterministic</span><span><i class="hh-plus"></i>Random draw</span>
      <span><i class="hh-minus"></i>Negative draw</span><span><b class="hh-end"></b>Total</span>${cut ? html`<span>‹ Below the scale</span>` : null}</p>
    <div class=${`hh-head${list.look ? " hh-looks" : ""}${boxed ? " hh-boxed" : ""}`}><span>Total utility</span>
      ${by("total", "vs chosen", "Sort by total utility")}${by("chance", "prob.", "Sort by probability")}</div>`;
}

// The bar of one option: its deterministic utility, then its random draw, which takes away where it is negative. The mark is the total
function Stack({ list: { utility, draw, total }, i, scale }) {
  const from = scale.at(utility[i]), to = scale.at(total[i]);
  return html`<span class="hh-sum" aria-hidden="true"><i class="hh-det" style=${{ width: `${from}%` }}></i>
    <i class=${draw[i] < 0 ? "hh-minus" : "hh-plus"} style=${{ left: `${Math.min(from, to)}%`, width: `${Math.abs(to - from)}%` }}></i>
    ${scale.cut(i) ? html`<b class="hh-cut">‹</b>` : null}${to > 0 ? html`<i class="hh-end" style=${{ left: `${to}%` }}></i>` : null}</span>`;
}

// the arrows go through the options of a list
const STEPS = { ArrowDown: 1, ArrowUp: -1, PageDown: 10, PageUp: -10, Home: -Infinity, End: Infinity };
function walk(e) {
  const by = STEPS[e.key], all = [...e.currentTarget.querySelectorAll('[role="option"]')], at = all.indexOf(document.activeElement);
  if (!by || at < 0) return;
  e.preventDefault();
  all[Math.max(0, Math.min(all.length - 1, at + by))].focus();
}

// Pairs of hours as a grid: when to leave down, when to come back across, dark where it is likely. An hour that was not available has no cell
function Hours({ seen: { known, rival, pick } }) {
  const { hours, says, share, keys, took, total } = known.looked;
  const [over, setOver] = useState(-1);  // the cell at the pointer or the keyboard
  const { leave, back, at } = useMemo(() => {
    const each = (k) => [...new Set(hours.map((pair) => pair[k]))].sort((a, b) => a - b);
    return { leave: each(0), back: each(1), at: new Map(hours.map((pair, i) => [pair.join(), i])) };
  }, [hours]);
  const classes = useMemo(() => classesOf(share), [share]), other = keys.indexOf(rival), shown = over >= 0 ? over : other;
  const go = (e) => {
    const step = { ArrowLeft: [0, -1], ArrowRight: [0, 1], ArrowUp: [-1, 0], ArrowDown: [1, 0] }[e.key], from = Number(e.target.dataset.at);
    if (!step || Number.isNaN(from)) return;
    e.preventDefault();
    let r = leave.indexOf(hours[from][0]), k = back.indexOf(hours[from][1]), to;
    do {  // over the hours that were not available
      r += step[0];
      k += step[1];
      to = at.get(`${leave[r]},${back[k]}`);
    } while (to === undefined && leave[r] !== undefined && back[k] !== undefined);
    if (to !== undefined) e.currentTarget.querySelector(`[data-at="${to}"]`).focus();
  };
  const tick = (hour, i, all) => i % Math.ceil(all.length / 8) ? "" : hourSays(hour);
  const cell = (a, b) => {
    const i = at.get(`${a},${b}`), own = i === took;
    if (i === undefined) return html`<td key=${b} role="presentation"></td>`;
    return html`<td key=${b} role="presentation"><button role="gridcell" data-at=${i} class=${own ? "hh-taken" : ""} aria-selected=${i === other}
      tabindex=${i === (other >= 0 ? other : took) ? 0 : -1} aria-label=${`${says[i]}: ${chanceSays(share[i])} probability${own ? ", the one chosen" : ""}`}
      style=${{ background: classes[i] ? onPage(VIOLET[classes[i]]) : null }} onClick=${() => pick(keys[i])}></button></td>`;
  };
  const word = (e) => { const on = e.target.closest("[data-at]"); setOver(on ? Number(on.dataset.at) : -1); };
  return html`<table class="hh-grid2" role="grid" aria-label="When to leave, down, and when to come back, across. Choose a cell to compare it"
      onKeyDown=${go} onPointerOver=${word} onPointerLeave=${() => setOver(-1)} onfocusin=${word} onfocusout=${() => setOver(-1)}>
      <thead aria-hidden="true"><tr><td></td><td colspan=${back.length}>Come back at</td></tr>
        <tr><td>Leave</td>${back.map((b, i, all) => html`<td key=${b}>${tick(b, i, all)}</td>`)}</tr></thead>
      <tbody>${leave.map((a, i, all) => html`<tr key=${a} role="row"><td aria-hidden="true">${tick(a, i, all)}</td>${back.map((b) => cell(a, b))}</tr>`)}</tbody></table>
    <p>${shown < 0 ? "" : html`<b>${says[shown]}</b>: ${chanceSays(share[shown])} probability, ${placeSays(shown)}${total ? gridSays(total, shown, took) : ""}`}</p>
    <p class="mut hh-key"><${Swatches} colours=${VIOLET.slice(1)} /> Less to more likely <i class="hh-ringed"></i> Chosen <i class="hh-dashed"></i> Compared</p>`;
}

// ---------------------------------------------------------------------- why this and not that
function Beside({ c, seen: { known, rival } }) {
  const its = useMemo(() => rival === null ? null : beside(known, rival), [known, rival]);
  if (!its) return null;
  const { a, b, rows, draw } = its, most = Math.max(0.01, Math.abs(draw || 0), ...rows.map((row) => Math.abs(row.by)));
  const same = known.zoned && a.says === b.says, taken = same ? `zone ${a.key}` : a.says, other = otherSays(known, b.key, b.says);
  const bar = ({ name: part, code, by }, own) => {
    const side = by > 0 ? "right" : "left", much = Math.abs(by).toFixed(2);  // the bar begins in the middle: what speaks for the one taken goes to the left
    return html`<li key=${part} data-this=${part} class=${own || (by > 0 ? "hh-for" : "hh-against")} title=${code || null}>
      <span class="unseen">${part} ${part === REST ? "favour" : "favours"} ${by > 0 ? taken : other} by ${much}.</span><span aria-hidden="true">${part}</span>
      <span class="hh-two" aria-hidden="true"><i style=${{ [side]: "50%", width: `${50 * Math.abs(by) / most}%` }}></i></span><span aria-hidden="true">${much}</span></li>`;
  };
  return html`<section data-visual><${Visual} name=${`${c.title}, why`} side><h2>${c.title}</h2><//><h2 aria-live="polite">Why ${c.now ? taken : "this"} and not ${known.zoned && !same && zoneSays(b.says, b.key) !== b.says ? `${b.says} (zone ${b.key})` : other}</h2>
    <div class="hh-sides" aria-hidden="true"><span>◂ favours ${taken}</span><span>favours ${other}\u00a0▸</span></div>
    <ul class="hh-parts">${rows.map((row) => bar(row))}${draw === null ? null : bar({ name: "Random draw", by: draw }, "hh-draw")}</ul>
    <${Sum} known=${known} its=${its} taken=${taken} other=${other} /></section>`;
}

// the name of an option beside the one taken, which may have the same
function otherSays({ zoned, all, taken }, key, says) {
  return says !== all.says[all.at(taken)] ? says : zoned ? `zone ${key}` : `another ${lower(says)}`;
}

const timesSay = (times) => times > 1.05 ? `${times.toFixed(times > 10 ? 0 : 1)} times as likely as` : "about as likely as";
// what the bars come to
function Sum({ known, its: { looked, a, b, draw, parts }, taken, other }) {
  const bold = (says) => html`<b>${says}</b>`, [one, two, more, less] = a.chance >= b.chance ? [taken, other, a, b] : [other, taken, b, a];
  const odds = html`${timesSay(more.chance / less.chance)} ${bold(two)} (${chanceSays(more.chance)} against ${chanceSays(less.chance)})`;
  const drawn = known.looked.keys.length;
  if (!looked) return html`<p>The run did not sample ${bold(zoneSays(b.says, b.key))}: only ${drawn} of the ${count(known.every.keys.length)} zones ${drawn === 1 ? "was" : "were"} drawn for this choice.${" "}
    Among all of them, ${bold(one)} would have been ${odds}.</p>`;
  if (draw === null) return html`<p>${known.every ? html`Among the ${drawn} sampled zones, ${bold(one)}` : bold(first(one))} was ${odds}.${" "}
    ${known.looked.lost ? "" : `This model draws one random number for each choice, not one for each alternative, and ${more === a ? "it fell on the likelier of the two" : "it fell on the less likely of the two"}.`}</p>`;
  return html`<p>${parts > 0 ? html`${bold(first(taken))} would be higher without the random draw too.` : html`Without the random draw ${bold(other)} would be higher.`}</p>`;
}

// ---------------------------------------------------------------------- the small maps
// the parts of the utility over the zones, which add up to the chance
function Parts({ c, seen }) {
  const { zones, index, layers, layer, setLayer, setView, views, view, base } = seen, parts = layers.filter((l) => l.kind === "part");
  const chance = useMemo(() => zones && views.length ? fillsOf(views[0], zones, index, seen.of) : null, [zones, views]);
  if (!zones || !parts.length) return null;
  const map = (sign, name, fills, on, act) => html`<button key=${name} class="hh-mini" aria-pressed=${on} aria-label=${`${name}, on the large map`} onClick=${act}>
    <${Small} zones=${zones} fills=${fills} frame=${base} ring=${index.get(c.zone)} /><span>${sign}${name}</span></button>`;
  return html`<section data-visual><${Visual} name=${`${c.title}, what the probability is made of`} side><h2>${c.title}</h2><//><h2>What the probability is made of</h2><p class="mut">Stronger favours the zone more. <span data-no-picture>Click one to see it on the large map.</span></p>
    <div class="hh-minis">${parts.map((l, i) => map(i ? "+ " : "", l.name, l.fills, layer === l, () => setLayer(l.key)))}
      ${map("= ", "Probability", chance, !layer && view === views[0], () => setView("all"))}</div></section>`;
}

// a small map that is drawn again only when it shows something else
const Small = ({ zones, fills, frame, ring }) => useMemo(() => html`<${MiniMap} zones=${zones} shade=${(i) => fills[i]} frame=${frame} ring=${ring}
  width=${104} height=${68} />`, [zones, fills, ring, JSON.stringify(frame)]);

// how the probabilities would go if one thing about the person or the household were another
function Moved({ h, c }) {
  const [by, setBy] = useState("");
  const got = useAnswer("moved", asks("choice/curve", { run: h.run, id: h.id, choice: c.id, by })), view = got.fresh ? got.answer : null;
  if (got.error) return html`<section><p class="error">${ended(got.error)}</p></section>`;
  if (!view) return html`<section class="wc-wait" aria-busy="true"><${Working}>Asking the model again, for one value after another…<//></section>`;
  if (!view.columns.length || view.why) return null;  // the section above says why it can't be worked out again
  return html`<section data-visual="fill"><${Visual} name=${`${c.title}, if only ${saidOf(view)} changed`} side><h2>${c.title}</h2><//><${Changed} got=${view} set=${setBy} /><${Curve} got=${view} lines=${view.lines} picked=${Math.max(0, view.line)} />
    <p class="wc-key mut"><span><i></i>only ${saidOf(view)} changed</span>${view.now === null ? null : html`<span><b class="wc-here"></b>as it is, ${amount(view.now, view.sign)}</span>`}</p></section>`;
}

// what the model knows of the zone that the person lives in, or works in, beside all the others
function Known({ h, seen: { known, zones, row, layers, layer, setLayer, base } }) {
  if (known.zoned || !known.reach.length) return null;
  const one = (r, k) => {
    const l = layers.find((x) => x.key === `reach ${k}`), own = r.values[row.get(r.zone)] ?? null, on = !!l && layer === l;
    const words = html`<span><b>${r.says}</b> ${r.value === null ? "not known" : `${shortly(r.value)}${r.unit ? ` ${r.unit}` : ""}`}
      ${r.value === null || own === null ? null : html`<span class="mut">, ${amongSays(r.values, own)}</span>`}
      ${r.description ? html`<br /><span class="mut hh-tiny">${r.description}</span>` : null}</span>`;
    if (!l) return html`<p key=${r.name}>${words}</p>`;
    return html`<button key=${r.name} class="hh-reach" aria-pressed=${on} title=${on ? "On the large map. Click to take it off" : "Show it on the large map"}
      onClick=${() => setLayer(l.key)}><${Small} zones=${zones} fills=${l.fills} frame=${base} ring=${l.own} />${words}</button>`;
  };
  return [...new Set(known.reach.map((r) => r.zone))].map((zone) => html`<section key=${zone}>
    <h2>What the model knows of ${zone === h.home ? "home" : h.place(zone)}</h2>${known.reach.map((r, k) => r.zone === zone ? one(r, k) : null)}</section>`);
}
