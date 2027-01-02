// Roads and Transit of the Results screen: what each road and each piece of the transit network carries in a run, how full it is, and
// how that differs from the base. Where a run says who makes the trips, one group of people can be seen on the same map. A click on a road, or
// on a line, opens a card with its numbers by time of day, and who uses it. The filters of the other parts do not reach it.
import { html, useEffect, useMemo, useState } from "./vendor/preact-htm.js";
import { sentence, soft } from "./common.js";
import { useAsked, Working } from "./compare-asked.js";
import { ENOUGH, Homes, HomesAsk, tip, useDrawn, useHomes } from "./compare-homes.js";
import { Key as KeyOfHomes } from "./compare-map.js";
import { BASE, colorOf, signed, whole } from "./compare-numbers.js";
import { onPage } from "./light-dark.js";
import { change, Key, kindsOf, LESS, looks, MORE, OTHER, percent, step, strip, topOf } from "./network-look.js";
import { BAND, drawing, network } from "./network-map.js";
import { ZoneMap } from "./zone-map.js";
import { Visual } from "./visual.js";

const HEAVY = 90;  // percent: a road that is this full is listed
// how a group's share of a road compares with its share of all of them: from which on the next colour holds
const SHARES = ["#aeb4c2", "#d9c9fb", "#b394f5", "#8a4fe8", "#4a12ab"], SHARE_ENDS = [0.6, 0.85, 1.15, 1.6], FEW = "#e4e5ea";
const PAD = { left: 24, top: 24, right: 24, bottom: 24 }, PAD_ONE = { left: 40, top: 100, right: 60, bottom: 40 };  // around it all, and around what is picked, below the key
const LISTED = 10, MOST = 100;
const DAY = "all";  // the address, for the whole day

// ---------------------------------------------------------------------- the questions
// run: the one beside the base, "" for none; anyway: also when it is of other people
export function useRoads({ on, base, run, made, anyway }) {
  const found = useAsked("network", on && base ? JSON.stringify([base, run, made, anyway]) : null, { base, run, anyway: anyway ? "1" : "" });
  const ground = useAsked("map", on && base ? JSON.stringify([base, made]) : null, { run: base });
  return { ...found, ground };
}

// ---------------------------------------------------------------------- the numbers
// Roads or pieces of transit, as they are drawn: {its (network-map.js), ids, at (an id to its place), of(run, measure, time)}. time: the place of a
// period, or -1 for the whole day, in which volumes add up and the fullest period says how full a road is
function layer(view, part) {
  if (!part) return null;
  return { ...part, its: network(view.nodes, part.from, part.to), at: new Map(part.id.map((id, i) => [String(id), i])), of: reader(part.runs, part.id.length) };
}

function reader(runs, n) {
  const known = new Map();
  return (run, measure, time) => {
    const key = JSON.stringify([run, measure, time]);
    if (!known.has(key)) known.set(key, add(runs[run] && runs[run][measure], measure, time, n));
    return known.get(key);
  };
}

function add(rows, measure, time, n) {
  const out = new Float64Array(n);
  for (const row of !rows ? [] : time < 0 ? rows : [rows[time]]) for (let i = 0; i < n; i++) out[i] = measure === "full" ? Math.max(out[i], row[i] || 0) : out[i] + (row[i] || 0);
  return out;
}

// the time that is shown when the address says none: when most of the road is full, else when most is carried
function busiest(view, roads, base) {
  const most = (sizes) => sizes.reduce((best, s, k) => s > sizes[best] ? k : best, 0);
  if (roads) {
    const heavy = view.periods.map((_, p) => roads.of(base, "full", p).reduce((sum, f, i) => f >= HEAVY ? sum + roads.its.long[i] : sum, 0));
    if (heavy.some(Boolean)) return most(heavy);
  }
  return most(view.periods.map((p) => totalOf(view, base, roads ? "vehicle_distance" : "boardings", p.name) || 0));
}
const totalOf = (view, run, measure, period) => ((view.totals[run] || {})[measure] || {})[period];

const rounded = (x) => x >= 100 ? whole(x) : x.toFixed(1);
// a length on the map in words; "" where its unit is not known
const distance = (long, unit) => unit === "metres" ? `${rounded(long / 1000)} km` : unit === "feet" ? `${rounded(long / 5280)} mi` : "";
const part = (x) => `${x > 0 && x < 0.01 ? "<1" : Math.round(100 * x)}%`;

// The range that a share of so many sampled trips lies in 95 times in 100, with other homes like these and other random numbers: Wilson's, which
// holds for few trips and for shares near 0 too. Trips of one home are alike, so three count as two: whole homes drawn again and again out of
// 50,000 of the Bay Area had the share of them all in this range 95 to 99 times in 100, on roads in one period and over the day
const ALIKE = 1.5, SURE = 1.96;
export function likely(share, trips) {
  const n = trips / ALIKE, z = SURE ** 2 / n, middle = (share + z / 2) / (1 + z), half = Math.sqrt(z * (share * (1 - share) + z / 4)) / (1 + z);
  return [Math.max(0, middle - half), Math.min(1, middle + half)];
}
// a period inside a sentence; a code, such as AM, stays as it is
const during = (said) => said === said.toUpperCase() ? `in ${said}` : `in the ${said.toLowerCase()}`;
const minutes = (m) => m < 1 ? `${Math.max(1, Math.round(60 * m))} seconds` : `${m.toFixed(1)} minutes`;

// ---------------------------------------------------------------------- one group of people
// the group that the address names (split:value), else the first of all: {by, value, said, share: {run: {period: its share of it all}}}
function groupOf(splits, asked) {
  const all = splits.flatMap((s) => s.values.map((v) => ({ ...v, by: s.by })));
  return all.find((g) => `${g.by}:${g.value}` === asked) || all[0] || null;
}

// {part (its vehicles or riders), all (everybody's), sampled}: a number for each of these ids, of one run and time. each: period -> what the server says
function using(each, periods, time, at, n) {
  const out = { part: new Float64Array(n), all: new Float64Array(n), sampled: new Float64Array(n) };
  for (const period of time < 0 ? periods : [periods[time]]) {
    const of = (each || {})[period.name];
    if (!of) continue;
    of.id.forEach((id, k) => { const i = at.get(id); if (i !== undefined) for (const m of ["part", "all", "sampled"]) out[m][i] += of[m][k]; });
  }
  return out;
}
const averageOf = (group, view, run, time) => ((group.share || {})[run] || {})[time < 0 ? "all" : view.periods[time].name] || 0;

// ---------------------------------------------------------------------- the screen
// others: the runs that put trips on a network and stand beside another; run: the one of them that is asked for; base: what that one stands beside,
// which may be one of them too; first: the base of all that have none of their own; asks: what the address says
export function OnRoads({ base, first, others, run, asks, found, go, slot, anyway }) {
  const { view, fresh, error, ground } = found;
  const wait = !error && !(fresh && (ground.fresh || ground.error || view.own || view.why));
  return html`
    ${error ? html`<section class="ccard cstate" role="alert"><h2>This can't be shown</h2><p class="error">${error}</p></section>` : null}
    ${wait ? html`<${Working}>Reading what every road and line carries…<//>` : null}
    ${view && !error && (!wait || ground.view) ? html`<div class=${wait ? "cresult cdim" : "cresult"} inert=${wait}>${view.why ? html`<section class="ccard cstate"><h2>There is no map of the roads yet</h2><p>${sentence(view.why)}</p>
        <p class="mut">What the roads and lines carried in all is in the Overview.</p></section>`
      : html`<${Card} key=${view.base} view=${view} ground=${ground.view} base=${view.base} run=${view.run} first=${first} wanted=${run} others=${others} asks=${asks} go=${go} slot=${slot} anyway=${anyway} />`}</div>` : null}`;
}

function Card({ view, ground, base, run, first, wanted, others, asks, go, slot, anyway }) {
  const roads = useMemo(() => layer(view, view.roads), [view]), transit = useMemo(() => layer(view, view.transit), [view]);
  const onLines = !roads || asks.what === "transit" && !!transit, it = onLines ? transit : roads;
  const usual = useMemo(() => busiest(view, roads, base), [view]);
  const asked = view.periods.findIndex((p) => p.name === asks.time), time = asks.time === DAY ? -1 : asked >= 0 ? asked : usual;
  const splits = (view.splits || {})[onLines ? "transit" : "roads"] || [], group = asks.see === "who" ? groupOf(splits, asks.who) : null;
  const [kind, ...rest] = asks.pick.split(":"), id = rest.join(":"), known = kind === "line" ? onLines : kind === (onLines ? "piece" : "link") && it.at.has(id);
  const follows = (r) => !view.own && !(window.inTab && window.inTab.looks) && !!((view.homes || {})[r] || {})[onLines ? "transit" : "roads"], live = !!asks.live && known && follows(run && asks.of === run ? run : base);
  const compared = !!run && asks.see === "change" && !live, shown = run && (compared || asks.of === run) ? run : base;
  const measure = onLines ? "load" : "volume", kinds = useMemo(() => transit ? kindsOf(transit.types, transit.type, transit.of(base, "load", -1), transit.its.long) : [], [transit]);
  const unit = view.own ? view.own.unit : ground.unit;
  const words = { base, run, shown, compared, onLines, unit, when: time < 0 ? "over the whole day" : during(view.periods[time].said), things: onLines ? "riders" : "vehicles" };
  const users = useAsked("network/who", group ? JSON.stringify([base, run, onLines, group.by, group.value, anyway]) : null, { base, run, anyway: anyway ? "1" : "", what: onLines ? "transit" : "roads", by: group ? group.by : "", value: group ? group.value : "" });
  const theirs = useMemo(() => !group || !users.view ? null : { ...group, average: averageOf(group, view, shown, time), ...using((users.view[onLines ? "pieces" : "links"] || {})[shown], view.periods, time, it.at, it.id.length) }, [group && `${group.by}:${group.value}`, users.view, shown, time, it]);
  const zones = useMemo(() => view.own ? { ids: [], names: [], points: { x: [], y: [] }, shapes: null, credit: "", why: "", unplaced: "", ...view.own, box: it.its.box } : ground, [view, ground]);

  const one = useAsked("network/at", known ? JSON.stringify([base, run, kind, id, anyway]) : null, { base, run, anyway: anyway ? "1" : "", what: kind, of: id });
  // the links that the map goes to: those of an address that names one, of a row of a list and of a line; a click on the map leaves it where it is
  const [aim, setAim] = useState(() => known && kind !== "line" ? { key: asks.pick, links: [it.at.get(id)] } : null);
  const ends = (links) => links.flatMap((i) => [[it.its.ax[i], it.its.ay[i]], [it.its.bx[i], it.its.by[i]]]);
  const marked = useMemo(() => !known ? [] : kind !== "line" ? [it.at.get(id)] : one.fresh && one.view.pieces ? one.view.pieces.map((p) => it.at.get(p)).filter((i) => i !== undefined) : [], [it, asks.pick, one.fresh]);
  useEffect(() => { if (marked.length && kind === "line") setAim({ key: asks.pick, links: marked }); }, [marked]);
  // where the people on it live, in the place of the network
  const theirGroup = live && asks.who ? groupOf(splits, asks.who) : null, homes = useHomes({ on: live, run: shown, what: kind, of: id, time: time < 0 ? "all" : view.periods[time].name, area: asks.area });
  const drawn = useDrawn(live && homes.fresh ? homes.view : null, ground, theirGroup), [over, setOver] = useState(-1);
  const sight = live && drawn ? [...drawn.near, ...ends(marked)] : aim ? ends(aim.links) : null;  // what the map goes to
  const pick = (what, links) => { if (links) setAim({ key: what, links }); go({ pick: what, live: "" }); };
  const show = (what, how) => { setAim(null); go({ pick: "", live: "", ...what, ...how }); };

  const picture = useMemo(() => {
    const now = it.of(shown, measure, time), was = it.of(base, measure, time), full = onLines ? null : it.of(shown, "full", time);
    const name = nameOf(it, onLines);
    if (theirs) {
      const top = topOf(was), share = (i) => theirs.part[i] / (theirs.all[i] || 1), enough = (i) => theirs.sampled[i] >= ENOUGH, widest = top * theirs.average || 1;
      const look = (i) => {
        if (!theirs.all[i]) return onLines ? null : { size: 0, colour: FEW, over: -1 };
        const size = theirs.part[i] / widest;
        if (!enough(i)) return { size, colour: FEW, over: -1 };
        const k = step(SHARE_ENDS, share(i) / theirs.average);
        return { size, colour: SHARES[k], over: k };
      };
      const says = (i) => `${name(i)}\n${enough(i) ? `${theirs.said}: ${part(share(i))} of ${onLines ? "riders" : "residents' vehicles"}, about ${whole(theirs.part[i])}` : "Too few sampled trips to tell"}`;
      return { look, says, name, most: widest, now, was, share, enough, none: !theirs.all.some((all, i) => all && enough(i)) };
    }
    const { look, most, moved } = looks({ now, was: compared ? was : null, full, kinds, type: it.type, usual: was });
    const says = (i) => [name(i), compared ? `${signed(moved[i], 0)} ${words.things} (${percent(change(was[i], now[i]))})` : `${whole(now[i])} ${words.things}${full && full[i] ? `, ${Math.round(full[i])}% full` : ""}`,
      compared ? `${base}: ${whole(was[i])}\n${run}: ${whole(now[i])}` : ""].filter(Boolean).join("\n");
    return { look, says, name, most, now, was, moved, full, lines: null };
  }, [it, shown, compared, time, kinds, theirs]);
  // the row of the list that the picked link is a piece of, with others
  const row = useMemo(() => { const i = known && kind === "link" ? it.at.get(id) : -1; return i < 0 ? null : rowsOf({ words, it, picture, theirs }).rows.slice(0, MOST).find((r) => r.links.length > 1 && r.links.includes(i)) || null; }, [picture, asks.pick]);
  const lines = useMemo(() => ({ names: () => onLines ? [] : roadNames(it), ...drawing(it.its, { look: picture.look, marked, around: row ? row.links : [], says: picture.says, go: (i) => pick(`${onLines ? "piece" : "link"}:${it.id[i]}`) }) }), [picture, marked, row]);

  // the road or line alone, dark on the zones
  const alone = useMemo(() => live ? drawing(it.its, { look: (i) => marked.includes(i) ? { size: 0.35, colour: "#17171c", over: 0 } : null, marked, says: picture.says, go: () => go({ live: "" }) }) : null, [live, it, marked, picture]);
  const onHomes = live ? { lines: alone, zones: drawn ? drawn.zones : zones, shade: (i) => drawn && drawn.on.has(i) ? drawn.paint.of(drawn.on.get(i)) : null, shadeKey: drawn, scene: () => [over >= 0 && { kind: "ring", zone: over, colour: "#17171c", width: 2, passing: true }],
    zoneSays: (i) => !drawn ? "" : drawn.on.has(i) ? tip(drawn.on.get(i), words.things) : `${drawn.zones.names[i] || `Zone ${drawn.zones.ids[i]}`}: none` } : {};
  const called = !known ? "" : kind === "line" ? one.view ? one.view.name : id : kind === "piece" ? "these lines" : picture.name(it.at.get(id));
  const card = !known ? null : one.error ? html`<p class="error">${one.error}</p>` : !one.fresh ? html`<${Working}>Reading its numbers…<//>` : null;
  const inside = { view, splits, one: one.view, words, time, slot, go, pick, it, id, picture, theirs, row, homes: follows(shown) ? () => { setAim({ key: asks.pick, links: marked }); go({ live: "1", who: group ? `${group.by}:${group.value}` : "" }); } : null };
  return html`<div class="cask">
      ${roads && transit ? html`<div class="cviews" role="group" aria-label="What to see"><button aria-pressed=${!onLines} onClick=${() => show({ what: "" })}>Roads</button><button aria-pressed=${onLines} onClick=${() => show({ what: "transit" })}>Transit</button></div>` : null}
      ${live ? html`<${HomesAsk} view=${homes.view} splits=${splits} group=${theirGroup} area=${asks.area} go=${go} />` : null}
      ${!live && (run || splits.length) ? html`<div class="cviews" role="group" aria-label="What the map says"><button aria-pressed=${!compared && !group} onClick=${() => go({ see: "" })}>${onLines ? "Riders" : "Volume / capacity"}</button>
        ${splits.length ? html`<button aria-pressed=${!!group} onClick=${() => go({ see: "who" })}>Who uses it</button>` : null}${run ? html`<button aria-pressed=${compared} onClick=${() => go({ see: "change" })}>Change from ${base}</button>` : null}</div>` : null}
      ${group && !live ? html`<label class="cask-one"><span>Group</span><select value=${`${group.by}:${group.value}`} onChange=${(e) => go({ who: e.target.value })}>${splits.map((s) =>
        html`<optgroup key=${s.by} label=${s.said}>${s.values.map((v) => html`<option key=${v.value} value=${`${s.by}:${v.value}`}>${v.said}</option>`)}</optgroup>`)}</select></label>` : null}
      ${run && (!compared || others.length > 1) ? html`<div class="cask-one"><span>${compared ? "In" : "The map shows"}</span><div class="cviews" role="group" aria-label="Which run">${[...(compared ? [] : [first]), ...others].map((r) =>
        html`<button key=${r} class="mono" aria-pressed=${r === shown} onClick=${() => go({ of: r === first ? "" : r })}>${r}</button>`)}</div></div>` : null}
    </div>
    ${compared && view.households ? html`<p class="mut chomes">${sentence(view.households, [base, run])}</p>` : null}
    ${view.refused ? html`<div class="cwarned" role="note"><p>${sentence(view.refused, [base, wanted])} <button class="link" onClick=${() => go({ anyway: [...asks.anyway, wanted] })}>Show ${wanted} all the same</button></p></div>` : null}
    <article class="ccard cmap" data-visual aria-label="Map of the network">
      <div class="cpanel-head"><h2>Loaded network</h2><${Visual} name="loaded network"><p><span class="mono">${shown}</span>${compared ? ` beside ${base}` : ""}, ${time < 0 ? "the whole day" : view.periods[time].said}</p><//></div>
      <div class="cmap-both"><div>
        <div class="cmap-box"><${ZoneMap} zones=${zones} lines=${lines} ...${onHomes} pad=${sight ? PAD_ONE : PAD} frame=${sight} frameKey=${live && drawn ? "homes" : aim ? aim.key : ""}
          says=${live ? `Map of where the people on ${called} live ${words.when}. The list beside it says the same.` : `Map of the ${onLines ? "transit lines" : "roads"}: ${compared ? `how ${run} differs from ${base}` : group ? `where ${group.said} is of the people on them in ${shown}` : `what they carry in ${shown}`} ${words.when}. The list beside it says the same.`}>
          ${live ? drawn && !drawn.few ? html`<${KeyOfHomes} paint=${drawn.paint} words=${{ alone: true, number: (b) => `${b}%`, less: "Few", more: "Many" }} />` : null : html`<${Key} words=${words} kinds=${kinds} most=${picture.most} own=${theirs && html`${picture.none ? null : html`<div><span>Their share</span>${strip(SHARES, SHARE_ENDS.map((e) => part(e * theirs.average)))}</div>`}
            <div class="cnet-kinds"><span><i style=${{ background: onPage(FEW) }}></i>${picture.none ? `Too few sampled trips to tell on any ${onLines ? "line" : "road"}` : "Too few sampled trips to tell"}</span></div>`} />`}<//></div>
        <${Times} view=${view} run=${shown} measure=${onLines ? "boardings" : "vehicle_distance"} time=${time} pick=${(t) => go({ time: t === usual ? "" : t < 0 ? DAY : view.periods[t].name })} /></div>
      <div class="cmap-list cnet-side">${live ? html`<${Homes} asked=${homes} drawn=${drawn} name=${called} words=${words} group=${theirGroup} over=${setOver} back=${() => go({ live: "" })} />`
        : known ? html`<section class="cnet-card" aria-label="What was picked"><button class="link sm cnet-close" onClick=${() => { setAim(null); go({ pick: "" }); }}>Close</button>
          ${card || (kind === "link" ? html`<${Road} ...${inside} />` : kind === "piece" ? html`<${Piece} ...${inside} />` : html`<${Line} ...${inside} />`)}</section>`
        : group ? users.error ? html`<p class="error">${users.error}</p>` : !theirs ? html`<${Working}>Reading who uses each ${onLines ? "line" : "road"}…<//>` : onLines ? html`<${TheirLines} ...${inside} theirs=${theirs} found=${(users.view.lines || {})[shown]} day=${() => go({ time: DAY })} />` : html`<${TheirRoads} ...${inside} theirs=${theirs} found=${(users.view.links || {})[shown]} day=${() => go({ time: DAY })} />`
        : onLines ? html`<${BusyLines} ...${inside} kinds=${kinds} />` : html`<${FullRoads} ...${inside} />`}</div></div>
      ${view.lost ? html`<p class="mut sm">Not on the map: ${view.lost === 1 ? "1 link or piece of a line" : `${whole(view.lost)} links or pieces of lines`} with an end that the file of nodes does not have.</p>` : null}
      ${compared ? html`<p class="mut csmall">Part of a small change is chance, as the trips are those of the sampled households.</p>` : null}
    </article>`;
}

// what a road, or the lines between two stops, are called
const nameOf = (it, onLines) => (i) => onLines ? it.types[it.type[i]] : it.name.length && it.name[i] >= 0 ? it.names[it.name[i]] : `Road ${it.id[i]}`;

// the roads by their names, with the ends of their links: [{name, points}]
function roadNames(it) {
  const out = new Map();
  for (let i = 0; i < it.name.length; i++) {
    if (it.name[i] < 0) continue;
    if (!out.has(it.name[i])) out.set(it.name[i], []);
    out.get(it.name[i]).push([it.its.ax[i], it.its.ay[i]], [it.its.bx[i], it.its.by[i]]);
  }
  return [...out].map(([k, points]) => ({ name: it.names[k], points }));
}

// ---------------------------------------------------------------------- what lies over and under the map
// the periods as bars, as tall as what they carry
function Times({ view, run, measure, time, pick }) {
  const sizes = view.periods.map((p) => totalOf(view, run, measure, p.name) || 0), most = Math.max(...sizes) || 1;
  return html`<div class="cnet-times" role="group" aria-label="Time of day">${view.periods.map((p, k) => html`<button key=${p.name} aria-pressed=${k === time} onClick=${() => pick(k)}>
      <span class="cnet-bar" aria-hidden="true"><i style=${{ height: `${100 * sizes[k] / most}%` }}></i></span>${p.said}</button>`)}
    <button class="cnet-day" aria-pressed=${time < 0} onClick=${() => pick(-1)}>Whole day</button></div>
    <p class="mut csmall">${measure === "boardings" ? "A bar is as tall as the boardings of its time." : "A bar is as tall as the distance driven in its time."}</p>`;
}

// ---------------------------------------------------------------------- the lists
const share = (view, words, measure, time) => {
  const [was, now] = [words.base, words.shown].map((r) => totalOf(view, r, measure, time < 0 ? "all" : view.periods[time].name));
  return { was, now, by: was && now !== undefined ? change(was, now) : null };
};

function Rows({ rows, none }) {
  const [all, setAll] = useState(false);
  if (!rows.length) return html`<p class="mut sm">${none}</p>`;
  return html`<ol>${rows.slice(0, all ? MOST : LISTED).map((r) => html`<li key=${r.id}><button onClick=${r.go}><i style=${{ background: onPage(r.colour) }}></i><span>${r.name}</span><b>${r.much}</b><small>${r.more}</small></button></li>`)}</ol>
    ${rows.length > LISTED ? html`<button class="link sm" aria-expanded=${all} onClick=${() => setAll(!all)}>${all ? `Show the first ${LISTED} only` : `Show ${rows.length > MOST ? `the first ${MOST}` : `all ${rows.length}`}`}</button>` : null}`;
}

// The links that run on from each other under one name, the unnamed each on its own: [[links]]. kind(i): links of two kinds are two stretches
function stretches({ id, name, from, to }, links, kind = () => 0) {
  const over = new Map(), by = new Map();  // over: an end of a stretch to another of its ends, and so on to the one that stands for all
  const end = (key) => { while (over.has(key) && over.get(key) !== key) key = over.get(key); return key; };
  const called = (i) => `${name.length && name[i] >= 0 ? name[i] : `id ${id[i]}`} ${kind(i)}`;
  for (const i of links) {
    const [a, b] = [from[i], to[i]].map((node) => end(`${called(i)} ${node}`));
    over.set(a, b);
    if (!over.has(b)) over.set(b, b);
  }
  for (const i of links) {
    const key = end(`${called(i)} ${from[i]}`);
    if (!by.has(key)) by.set(key, []);
    by.get(key).push(i);
  }
  return [...by.values()];
}

const sum = (links, of) => links.reduce((all, i) => all + of(i), 0);
const lengthOf = (it, links) => sum(links, (i) => it.its.long[i]);

// The rows of the list beside the map: {far (whether they are of a kilometre or more), rows}. A row has its links, and a click goes to the first of them
// by what it is sorted by. together: what all its links have, and alone(i) what one of them has: a card says both
function rowsOf({ words, it, picture, theirs }) {
  const { compared, unit } = words, { full, was, now, moved, share, enough, look, name } = picture, { long } = it.its, length = (links) => lengthOf(it, links);
  const top = (links, of) => links.reduce((a, b) => of(b) > of(a) ? b : a), every = it.id.map((_, i) => i), least = unit === "feet" ? 3281 : 1000;
  const row = (links, more) => { const i = top(links, more.of); return { id: it.id[i], name: name(i), colour: look(i).colour, links, ...more.says(links, i) }; };
  if (theirs) {
    const much = every.filter((i) => enough(i) && share(i) >= SHARE_ENDS[2] * theirs.average);
    const all = stretches(it, much).map((links) => ({ links, far: length(links), share: sum(links, (i) => theirs.part[i] * long[i]) / (sum(links, (i) => theirs.all[i] * long[i]) || 1) }));
    const far = all.filter((s) => s.far >= least), some = (far.length ? far : all).sort((a, b) => b.share - a.share).slice(0, MOST + 1);
    return { far: far.length > 0, rows: some.map(({ links, far, share }) => row(links, { of: (i) => theirs.part[i], says: (_, i) => ({ much: part(share), more: `up to ${whole(theirs.part[i])} vehicles${unit ? ` on ${distance(far, unit)}` : ""}`, together: part(share), alone: (i) => part(picture.share(i)) }) })) };
  }
  if (compared) {
    const all = stretches(it, every.filter((i) => picture.look(i).over > 0), (i) => Math.sign(moved[i])).map((links) => ({ links, much: Math.abs(sum(links, (i) => moved[i] * long[i])) / (length(links) || 1) }));
    const far = all.filter(({ links }) => length(links) >= least), some = (far.length ? far : all).sort((a, b) => b.much - a.much).slice(0, MOST + 1);
    return { far: far.length > 0, rows: some.map(({ links }) => row(links, { of: (i) => Math.abs(moved[i]), says: () => {
      const all = length(links) || 1, before = sum(links, (i) => was[i] * long[i]) / all, more = sum(links, (i) => moved[i] * long[i]) / all, much = percent(change(before, before + more));
      return { much, more: `${signed(more, 0)} vehicles${unit ? ` on ${distance(all, unit)}` : ""}`, together: much, alone: (i) => percent(change(was[i], now[i])) };
    } })) };
  }
  const rows = stretches(it, every.filter((i) => full[i] >= HEAVY)).map((links) => ({ links, much: length(links) })).sort((a, b) => b.much - a.much).slice(0, MOST + 1);
  return { far: false, rows: rows.map(({ links, much }) => row(links, { of: (i) => full[i], says: (_, i) => ({ much: distance(much, unit) || `${Math.round(full[i])}%`, more: `up to ${Math.round(full[i])}% full`, together: `up to ${Math.round(full[i])}%`, alone: (i) => `${Math.round(full[i])}%` }) })) };
}
const going = (rows, pick) => rows.map((r) => ({ ...r, go: () => pick(`link:${r.id}`, r.links) }));

function FullRoads({ view, words, time, it, picture, pick }) {
  const { compared, unit, when, base, run, shown } = words, { full } = picture, length = (links) => lengthOf(it, links);
  const { far, rows: all } = useMemo(() => rowsOf({ words, it, picture }), [picture]), rows = going(all, pick);
  if (compared) {
    const { by } = share(view, words, "vehicle_distance", time);
    return html`<h2 class="cnet-say">${by === null ? `${run} beside ${base}` : `${percent(by)} distance driven ${when}`}</h2><p class="mut sm">${run} beside ${base}</p>
      <h3>${far && unit ? `The largest changes, on ${unit === "feet" ? "0.6 mi" : "1 km"} or more` : "The largest changes"}</h3><${Rows} rows=${rows} none="No road changed by 2% or more." />`;
  }
  const every = it.id.map((_, i) => i), heavy = every.filter((i) => full[i] >= HEAVY), was90 = shown !== base ? it.of(base, "full", time) : null;
  return html`<h2 class="cnet-say">${heavy.length ? `${distance(length(heavy), unit) || whole(heavy.length)} of road ${heavy.length && !unit ? "links " : ""}at least ${HEAVY}% full ${when}` : `No road is ${HEAVY}% full ${when}`}</h2>
    <p class="mut sm">In ${shown}${was90 ? `. In ${base}: ${distance(length(every.filter((i) => was90[i] >= HEAVY)), unit) || whole(every.filter((i) => was90[i] >= HEAVY).length)}` : ""}</p>
    <h3>The longest full stretches</h3><${Rows} rows=${rows} none="Every road has room left." /><p class="mut sm" data-no-picture>Click any road for its numbers.</p>`;
}

const everywhere = (onLines) => onLines ? "all boardings" : "the distance that residents drive";

// In the place of the list where no road or line has enough sampled trips. The whole day adds up those of its periods, which may be enough
function TooFew({ view, words, time, theirs, found, at, day }) {
  const { when, shown, onLines } = words, thing = onLines ? "line" : "road";
  const many = time < 0 ? 0 : using(found, view.periods, -1, at, at.size).sampled.filter((n) => n >= ENOUGH).length;
  return html`<h2 class="cnet-say">${theirs.said}: ${part(theirs.average)} of ${everywhere(onLines)} ${when}</h2><p class="mut sm">In ${shown}</p>
    <h3>Too few sampled trips to tell on which ${thing}s</h3><p class="mut sm">A share needs ${ENOUGH} sampled trips on a ${thing}, and no ${thing} has as many ${when}.</p>
    ${many ? html`<p class="sm"><button class="link" onClick=${day}>Show the whole day</button>, in which ${many === 1 ? `1 ${thing} has` : `${whole(many)} ${thing}s have`} enough.</p>` : html`<p class="mut sm">More sampled households would tell more.</p>`}`;
}

// where a group's share is the highest, on stretches of a kilometre or more
function TheirRoads({ view, words, time, it, picture, pick, theirs, found, day }) {
  const { unit, when, shown } = words;
  if (picture.none) return html`<${TooFew} ...${{ view, words, time, theirs, found, day }} at=${it.at} />`;
  const { far, rows } = rowsOf({ words, it, picture, theirs });
  return html`<h2 class="cnet-say">${theirs.said}: ${part(theirs.average)} of ${everywhere(false)} ${when}</h2><p class="mut sm">In ${shown}. The colour says where their share is higher or lower than that.</p>
    <h3>${far && unit ? `Their share is highest, on ${unit === "feet" ? "0.6 mi" : "1 km"} or more` : "Their share is highest"}</h3><${Rows} rows=${going(rows, pick)} none="Their share is about the same on every road with enough sampled trips to tell." /><p class="mut sm" data-no-picture>Click any road to see who uses it.</p>`;
}

function TheirLines({ view, words, time, it, pick, theirs, found, day }) {
  const { when, shown } = words, { lines } = it;
  const own = useMemo(() => using(found, view.periods, time, new Map(lines.id.map((id, i) => [id, i])), lines.id.length), [found, time, it]), share = (i) => own.part[i] / own.all[i];
  if (!own.sampled.some((n) => n >= ENOUGH)) return html`<${TooFew} ...${{ view, words, time, theirs, found, day }} at=${new Map(lines.id.map((id, i) => [id, i]))} />`;
  const rows = lines.id.map((_, i) => i).filter((i) => own.sampled[i] >= ENOUGH).sort((a, b) => share(b) - share(a)).slice(0, MOST + 1)
    .map((i) => ({ id: lines.id[i], name: lines.name[i], colour: SHARES[step(SHARE_ENDS, share(i) / theirs.average)], much: part(share(i)), more: `${it.types[lines.type[i]]}, ${whole(own.part[i])} of ${whole(own.all[i])} boardings`, go: () => pick(`line:${lines.id[i]}`) }));
  return html`<h2 class="cnet-say">${theirs.said}: ${part(theirs.average)} of ${everywhere(true)} ${when}</h2><p class="mut sm">In ${shown}. The colour says where their share is higher or lower than that.</p>
    <h3>The lines where their share is highest</h3><${Rows} rows=${rows} none="" /><p class="mut sm" data-no-picture>Click any line, or a place on the map, to see who uses it.</p>`;
}

function BusyLines({ view, words, time, it, kinds, pick }) {
  const { compared, when, base, run, shown } = words, { lines } = it, colour = new Map(kinds.map(([type, , c]) => [type, c]));
  const of = useMemo(() => reader(lines.runs, lines.id.length), [it]), was = of(base, "boardings", time), now = of(shown, "boardings", time);
  const { by } = share(view, words, "boardings", time), much = (i) => compared ? Math.abs(now[i] - was[i]) : now[i];
  const rows = lines.id.map((_, i) => i).filter(much).sort((a, b) => much(b) - much(a)).slice(0, MOST + 1).map((i) => ({
    id: lines.id[i], name: lines.name[i], colour: compared ? now[i] > was[i] ? MORE[1] : LESS[1] : colour.get(lines.type[i]), go: () => pick(`line:${lines.id[i]}`),
    much: compared ? signed(now[i] - was[i], 0) : whole(now[i]), more: compared ? `${it.types[lines.type[i]]}, ${percent(change(was[i], now[i]))}` : it.types[lines.type[i]],
  }));
  const all = totalOf(view, shown, "boardings", time < 0 ? "all" : view.periods[time].name) || 0;
  return html`<h2 class="cnet-say">${compared && by !== null ? `${percent(by)} boardings ${when}` : `${whole(all)} boardings ${when}`}</h2><p class="mut sm">${compared ? `${run} beside ${base}` : `In ${shown}`}</p>
    <h3>${compared ? "The lines that changed most" : "The busiest lines"}</h3><${Rows} rows=${rows} none="No line carries anybody." /><p class="mut sm" data-no-picture>Click any line, or a place on the map, for its numbers.</p>`;
}

// ---------------------------------------------------------------------- the cards
// one row for each period and one for the day. get(run, period): the number; more(run, period): what stands under it
function ByTime({ view, words: { base, run }, time, head, get, more = () => "" }) {
  const runs = [base, run].filter(Boolean), day = view.periods.map((p) => p.name);
  const rows = [...view.periods.map((p, k) => ({ key: k, said: p.said, of: [p.name] })), { key: -1, said: "Whole day", of: day }];
  return html`<table class="cnet-table"><thead><tr><th scope="col">${head}</th>${runs.map((r) => html`<th scope="col" key=${r} class="mono">${soft(r)}</th>`)}${run ? html`<th scope="col" class="cnet-by">Change</th>` : null}</tr></thead>
    <tbody>${rows.map(({ key, said, of }) => { const [was, now] = runs.map((r) => of.reduce((sum, p) => sum + (get(r, p) || 0), 0)); return html`<tr key=${key} aria-current=${key === time ? "true" : null}><th scope="row">${said}</th>
      ${runs.map((r, k) => html`<td key=${r}>${whole(k ? now : was)}${more(r, of) ? html`<small>${more(r, of)}</small>` : null}</td>`)}${run ? html`<td>${was || now ? percent(change(was, now)) : ""}</td>` : null}</tr>`; })}</tbody></table>`;
}

// Who uses the road or the line of the card: a bar for each group's share in each run, and a mark at its share of the whole network
function WhoUses({ view, one, words, time, splits, slot }) {
  const { base, run, when, onLines } = words, colour = (r) => ({ background: r === base ? BASE : colorOf(slot(r)) }), runs = [base, run].filter((r) => r && one.who && one.who.amount[r]), now = time < 0 ? view.periods : [view.periods[time]];
  if (!splits.length || !runs.length) return null;
  const sum = (what, r, by, value) => now.reduce((all, p) => all + (((((one.who[what][r] || {})[by] || {})[value]) || {})[p.name] || 0), 0);
  const all = (what, r, s) => s.values.reduce((many, v) => many + sum(what, r, s.by, v.value), 0);
  const least = Math.min(...runs.map((r) => all("sampled", r, splits[0])));
  if (least < ENOUGH) return html`<h3>Who uses it ${when}</h3><p class="mut sm">Only about ${whole(least)} sampled ${least >= 0.5 && least < 1.5 ? "trip uses" : "trips use"} it, too few to say who they are.</p>`;
  return html`<h3>Who uses it ${when}</h3>${splits.map((s) => {
    const rows = s.values.map((v) => ({ ...v, usual: averageOf(v, view, base, time), of: runs.map((r) => sum("amount", r, s.by, v.value) / (all("amount", r, s) || 1)) })).filter((v) => v.of.some((x) => x >= 0.005) || v.usual >= 0.005)
      .map((v) => ({ ...v, range: v.of.map((x, k) => likely(x, all("sampled", runs[k], s) / one.who.seeds[runs[k]])) }));
    const most = Math.max(0.01, ...rows.flatMap((v) => [v.usual, ...v.range.map((r) => r[1])])), wide = (x) => `${100 * x / most}%`, between = ([low, high]) => `${Math.round(100 * low)} to ${Math.round(100 * high)}%`;
    return html`<table key=${s.by} class="cnet-who"><caption>${s.said}</caption><tbody>${rows.map((v) => html`<tr key=${v.value}><th scope="row">${v.said}${runs.length > 1 ? null : html`<small>likely ${between(v.range[0])}</small>`}</th>
      <td class="cnet-share"><span aria-hidden="true">${v.of.map((x, k) => html`<span key=${k}><i style=${{ ...colour(runs[k]), width: wide(x) }}></i><u style=${{ left: wide(v.range[k][0]), width: wide(v.range[k][1] - v.range[k][0]) }}></u></span>`)}<b style=${{ left: wide(v.usual) }}></b></span><small style=${{ left: wide(v.usual), transform: `translateX(-${wide(v.usual)})` }}>all ${onLines ? "lines" : "roads"} ${part(v.usual)}</small></td>
      ${v.of.map((x, k) => html`<td key=${k}>${part(x)}${runs.length > 1 ? html`<small>${between(v.range[k])}</small>` : null}</td>`)}</tr>`)}</tbody></table>`;
  })}<p class="csmall mut cnet-kinds">${runs.length > 1 ? runs.map((r) => html`<span key=${r}><i style=${colour(r)}></i><span class="mono">${r}</span></span>`) : null}<span><b class="cnet-mark"></b>All ${onLines ? "lines" : "roads"}: their share of ${everywhere(onLines)} in ${base}</span></p>
    <p class="csmall mut cnet-kinds"><span><u class="cnet-range"></u>Where the share likely is, by about ${whole(least)} sampled trips</span></p>`;
}

// null: the run does not say which trips use a road
const ShowHomes = ({ go }) => go ? html`<button class="btn cnet-homes" onClick=${go}>Show where they live</button>` : null;

// whether links go more than two ways from a node, as those of streets that only share a name do
function branches({ from, to }, links) {
  const ways = new Map();
  for (const i of links) for (const [a, b] of [[from[i], to[i]], [to[i], from[i]]]) ways.set(a, (ways.get(a) || new Set()).add(b));
  return [...ways.values()].some((others) => others.size > 2);
}

// The picked link and the stretch of the list that it is a piece of: their shape, small, in the colours of their edges on the map, and their numbers
function Within({ row, i, it, unit }) {
  const { ax, ay, bx, by } = it.its, [w, h, edge] = [64, 52, 4];
  const end = (which, from, to) => row.links.reduce((most, l) => which(most, from[l], to[l]), from[row.links[0]]);
  const [left, right, low, high] = [end(Math.min, ax, bx), end(Math.max, ax, bx), end(Math.min, ay, by), end(Math.max, ay, by)];
  const k = Math.min((w - 2 * edge) / (right - left || 1), (h - 2 * edge) / (high - low || 1)), x = (v) => (w / 2 + (v - (left + right) / 2) * k).toFixed(1), y = (v) => (h / 2 - (v - (low + high) / 2) * k).toFixed(1);
  const way = (links) => links.map((l) => `M${x(ax[l])} ${y(ay[l])}L${x(bx[l])} ${y(by[l])}`).join("");
  const line = (kind, name, links, much) => { const far = lengthOf(it, links); return html`<dt class=${kind}>${name}${unit && far >= 50 ? `, ${distance(far, unit)}` : ""}</dt><dd>${much}</dd>`; };
  return html`<div class="cnet-within" style=${{ "--band": onPage(BAND) }}><svg viewBox=${`0 0 ${w} ${h}`} aria-hidden="true"><path d=${way(row.links)} /><path class="piece" d=${way([i])} /></svg>
    <dl>${line("piece", "This piece", [i], row.alone(i))}${line("stretch", branches(it, row.links) ? "Connected roads" : "Whole road", row.links, row.together)}</dl></div>`;
}

function Road({ view, splits, one, words, time, slot, it, id, picture, theirs, row, homes }) {
  const { base, run, when } = words, i = it.at.get(id), get = (measure) => (r, p) => ((one.runs[r] || {})[measure] || {})[p];
  const fullest = (r, of) => Math.max(0, ...of.map((p) => get("volume_to_capacity")(r, p) || 0));
  const takes = (r) => time < 0 ? null : get("time")(r, view.periods[time].name), [was, now] = [base, run].map((r) => r && takes(r));
  return html`<h2 class="cnet-say">${picture.name(i)}</h2><p class="mut sm">Link ${id}${!row && distance(it.its.long[i], words.unit) && it.its.long[i] >= 100 ? `, ${distance(it.its.long[i], words.unit)}` : ""}</p>
    ${row ? html`<${Within} row=${row} i=${i} it=${it} unit=${words.unit} />` : null}
    ${was ? html`<p class="sm">It takes ${minutes(was)} ${when}${now ? now.toFixed(2) === was.toFixed(2) ? " in both runs" : `, and ${minutes(now)} in ${run}` : ""}.</p>` : null}
    <${ShowHomes} go=${homes} />
    <${ByTime} view=${view} words=${words} time=${time} head="Vehicles" get=${get("volume")} more=${(r, of) => fullest(r, of) ? `${Math.round(100 * fullest(r, of))}% full` : ""} />
    <${WhoUses} view=${view} splits=${splits} one=${one} words=${words} time=${time} slot=${slot} />`;
}

function Piece({ view, splits, one, words, time, slot, it, id, picture, pick, homes }) {
  const { base, run, shown, when } = words, { colour } = picture.look(it.at.get(id)) || { colour: OTHER }, now = time < 0 ? view.periods : [view.periods[time]], many = (l, r, of = now) => of.reduce((sum, p) => sum + ((l.riders[r] || {})[p.name] || 0), 0);
  const lines = [...one.lines].filter((l) => many(l, shown)).sort((a, b) => many(b, shown) - many(a, shown));
  return html`<h2 class="cnet-say">${one.type} between two stops</h2><p class="mut sm">In the direction that was clicked</p>
    <${ShowHomes} go=${homes} />
    <${ByTime} view=${view} words=${words} time=${time} head="Riders" get=${(r, p) => one.lines.reduce((sum, l) => sum + ((l.riders[r] || {})[p] || 0), 0)} />
    <h3>Lines here ${when}</h3><${Rows} rows=${lines.map((l) => ({ id: l.line, name: l.name, colour, much: whole(many(l, shown)), more: run ? `${percent(change(many(l, base), many(l, run)))} in ${run}` : "", go: () => pick(`line:${l.line}`) }))} none="No line runs here at this time." />
    <${WhoUses} view=${view} splits=${splits} one=${one} words=${words} time=${time} slot=${slot} />`;
}

function Line({ view, splits, one, words, time, slot, homes }) {
  const { base, run, when } = words, now = time < 0 ? view.periods : [view.periods[time]];
  const load = (r) => one.pieces.map((_, k) => now.reduce((sum, p) => sum + (((one.load[r] || {})[p.name] || [])[k] || 0), 0));
  return html`<h2 class="cnet-say">${one.name}</h2><p class="mut sm">${one.type}, ${one.pieces.length + 1} stops</p>
    <${ShowHomes} go=${homes} />
    <${ByTime} view=${view} words=${words} time=${time} head="Boardings" get=${(r, p) => (one.boardings[r] || {})[p]} />
    <h3>Riders on it ${when}</h3><${Along} each=${[base, run].filter(Boolean).map((r) => ({ name: r, colour: r === base ? BASE : colorOf(slot(r)), load: load(r) }))} />
    <${WhoUses} view=${view} splits=${splits} one=${one} words=${words} time=${time} slot=${slot} />`;
}

// the riders on a line from its first stop to its last, a step for each piece
function Along({ each }) {
  const W = 280, H = 96, most = Math.max(1, ...each.flatMap((e) => e.load)), n = each[0].load.length;
  const path = (load) => load.map((v, k) => `${k ? "L" : "M"}${(W * k / n).toFixed(1)} ${(H - (H - 4) * v / most).toFixed(1)}H${(W * (k + 1) / n).toFixed(1)}`).join("");
  return html`<figure class="cnet-along"><svg viewBox=${`0 0 ${W} ${H + 1}`} role="img" aria-label=${each.map((e) => `${e.name}: at most ${whole(Math.max(...e.load))} riders`).join("; ")}><path class="base" d=${`M0 ${H + 0.5}H${W}`} />${each.map((e) => html`<path key=${e.name} d=${path(e.load)} stroke=${e.colour} />`)}</svg>
    <figcaption class="csmall mut"><span>First stop</span><span>At most ${whole(most)}</span><span>Last stop</span></figcaption>
    ${each.length > 1 ? html`<p class="csmall cnet-kinds">${each.map((e) => html`<span key=${e.name}><i style=${{ background: e.colour }}></i><span class="mono">${e.name}</span></span>`)}</p>` : null}</figure>`;
}
