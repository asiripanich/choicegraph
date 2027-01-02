// A household's day over its hours: the clock that plays it, and the timeline, a row for each person, or those of one person:
// when, where, and how, which has a line for each mode. The clock is no part of Preact's state: while it plays, the cursor, the
// digits and the map follow it up to 60 times a second and nothing is rendered; words follow it at most five times a second (useClock).
// Here too is what the map, the timeline and the panel say alike: a person's colour, an icon, a time and a chance.
import { html, useEffect, useLayoutEffect, useMemo, useRef, useState } from "./vendor/preact-htm.js";
import { first } from "./common.js";
import { onPage } from "./light-dark.js";
import { lineOf } from "./zone-map.js";

// ---------------------------------------------------------------------- what every part of the screen shows alike
// by the number of a person, which always stands beside it; 0 is the household as one, and what a number without a colour of its own gets
const COLOURS = ["#5d5f6b", "#1f62cc", "#cd3b80", "#0a6b43", "#a86800", "#0080a0"];
const PALE = ["#e9e9ef", "#dfe9fa", "#f9e1ec", "#d9ece3", "#f5e8d0", "#d6ecf2"].map((pale, n) => `light-dark(${pale}, ${["#2f3039", "#1a2f52", "#4a2036", "#143828", "#43300f", "#113a47"][n]})`);
export const colourOf = (n) => COLOURS[n] || COLOURS[0];
export const Disc = ({ n, small }) => html`<span class=${small ? "hh-n hh-small" : "hh-n"} style=${{ background: onPage(colourOf(n)) }}>${n}</span>`;

const LOOKS = { car: "car", taxi: "taxi", transit: "bus", bike: "bike", walk: "walk" };  // how a mode is drawn -> its icon
export const iconOf = (look) => LOOKS[look] || "dot";
export const Icon = ({ is }) => html`<span class=${`hh-i hh-i-${is}`} aria-hidden="true"></span>`;

export function hm(t) {
  const m = Math.floor(t);
  return m === 1440 ? "24:00" : `${Math.floor(m / 60) % 24}:${String(m % 60).padStart(2, "0")}`;
}
// a time in a sentence, and from one to another: "0:36 to 8:29 the next day"
export const timeSays = (t) => Math.floor(t) > 1440 ? `${hm(t)} the next day` : hm(t);
export const span = (a, b) => `${hm(a)} to ${timeSays(b)}`;
export const ONLY = 0.9995;  // a chance above this is no real alternative, whatever else was available
export const RARE = 0.99;  // in the least likely 1% of its kind: the share of the run's choices of that kind that were more likely
export function chanceSays(p) {
  const q = p * 100;
  if (q >= 99.95) return "100%";
  if (q >= 99) return `${q.toFixed(1)}%`;
  return q >= 10 ? `${q.toFixed(0)}%` : q >= 1 ? `${q.toFixed(1)}%` : q >= 0.01 ? `${q.toFixed(2)}%` : q > 0 ? "<0.01%" : "0%";
}
// In place of a chance of 0: the draws found nothing that was available, as for a trip that has no hour left, and the model set what is there
export const notDrawn = (c) => `The draw found no ${{ where: "zone", when: "hour" }[c.kind] || "option"}, so the model set this one`;
// a name or an option inside a sentence; "SUV" stays as it is
export const lower = (s) => !s || /^[A-Z][A-Z\d]/.test(s) ? s : s[0].toLowerCase() + s.slice(1);
export const ended = (text) => text.trim() + (/[.!?]$/.test(text.trim()) ? "" : ".");  // an error of the server; it may begin with a run's name
export const sentence = (text) => first(ended(text)).split("`").map((part, i) => i % 2 ? html`<span class="mono">${part}</span>` : part);

// ---------------------------------------------------------------------- the household, as the screen reads it
// the server's answer, with what is looked up in it all the time
export function read(answer) {
  // what a trip is for is said by the stay after it: a trip of a tour from work itself says no more than that
  const said = new Map(answer.people.flatMap((p) => p.stays.map((s) => [s.by, s.says])));
  const trips = new Map(answer.trips.map((t) => [t.id, { ...t, for: said.get(t.id) || t.for }]));
  const choices = new Map(answer.choices.map((c, i) => [c.id, { ...c, at: i }]));  // at: its place in the order they were made
  const place = (zone) => zone === null ? "" : answer.places[zone] || `zone ${zone}`;
  return { ...answer, trips: [...trips.values()], choices: [...choices.values()], trip: (id) => trips.get(id), choice: (id) => choices.get(id) || null, place };
}
// whom a choice is for: "Man, 47 and boy, 12"
export const whoseSays = (h, c) => c.who.length ? c.who.map((n, i) => i ? lower(h.people[n - 1].name) : h.people[n - 1].name).join(" and ") : "The household";
// in the zone of home, and for nothing else there: who takes somebody to the school next door is not at home
const isHome = (h, zone, what) => zone === h.home && (!what || /^home$/i.test(what));
export const goesHome = (h, trip) => isHome(h, trip.to, trip.for);
export const atHome = (h, stay) => isHome(h, stay.zone, stay.for);

// where a person is at a minute of the day: on a trip, and how far along it, or at a place
export function whereIs(h, person, t) {
  const trip = person.trips.map(h.trip).find((x) => t >= x.leave && t < x.arrive);
  if (trip) return { trip, share: (t - trip.leave) / (trip.arrive - trip.leave) };
  return { stay: person.stays.find((s) => t < s.to) || person.stays[person.stays.length - 1] };
}

// the minute the clock begins with: when most people are out and, of those minutes, when most are on their way
export function startOf(h) {
  const ends = [...new Set(h.trips.flatMap((x) => [x.leave, x.arrive]))].sort((a, b) => a - b);
  let best = { t: 12 * 60, out: 0, moving: 0 };
  ends.slice(1).forEach((end, i) => {
    const t = Math.floor((ends[i] + end) / 2);
    const now = h.people.map((p) => whereIs(h, p, t));
    const moving = now.filter((x) => x.trip).length, out = moving + now.filter((x) => x.stay && !atHome(h, x.stay)).length;
    if (out > best.out || out === best.out && moving > best.moving) best = { t, out, moving };
  });
  return best.t;
}

// ---------------------------------------------------------------------- the clock
const SLOW = 13, FAST = 95;  // minutes of the day in a second: while somebody travels, and while nobody does
const HOP = 900;  // milliseconds from one departure or arrival to the next, for who wants no motion
const BESIDE = 20;  // minutes that are played before the first trip and after the last
const WORDS = 200;  // milliseconds at least from one change of the words to the next

export function makeClock(t) {
  const heard = new Set(), words = new Set();
  let trips = [], from = t, to = t, waits = 0, frame = 0, told = 0, later = 0;
  const say = () => { clearTimeout(later); later = 0; told = performance.now(); for (const fn of [...words]) fn(); };
  const tell = () => {
    for (const fn of [...heard]) fn(clock);
    if (words.size && !later) later = setTimeout(say, Math.max(0, told + WORDS - performance.now()));
  };
  const halt = () => { cancelAnimationFrame(frame); clearTimeout(waits); clock.playing = false; };
  const clock = {
    t,
    playing: false,
    upto: false,  // the map shows the way so far, not the whole day
    on(fn) { heard.add(fn); return () => heard.delete(fn); },
    slowly(fn) { words.add(fn); return () => words.delete(fn); },  // as on, but seldom, and all of them at once: for what is rendered
    follow(list) {  // the trips that are played
      trips = list;
      from = Math.min(...list.map((x) => x.leave)) - BESIDE;
      to = Math.max(...list.map((x) => x.arrive)) + BESIDE;
      if (clock.t >= to) clock.stop();  // these are over by now, or there are none
    },
    set(minute) { halt(); clock.t = minute; clock.upto = true; tell(); },
    whole() { halt(); clock.upto = false; tell(); say(); },
    stop() { if (clock.playing) { halt(); tell(); say(); } },
    play() {
      if (clock.playing || !trips.length) return;
      if (!clock.upto || clock.t < from || clock.t >= to - 1) clock.t = from;  // a day that was stopped half way goes on from there
      clock.playing = clock.upto = true;
      if (matchMedia("(prefers-reduced-motion: reduce)").matches) hop(); else glide(performance.now(), performance.now());
      say();
    },
  };
  const go = (minute) => {
    clock.t = minute;
    if (minute >= to) { halt(); clock.upto = false; }  // all of the day has been drawn
    tell();
    return clock.playing;
  };
  const glide = (now, last) => {
    const seconds = Math.min(0.1, (now - last) / 1000);  // a window that was hidden goes on where it was
    const busy = trips.some((x) => clock.t >= x.leave - 1 && clock.t < x.arrive);
    const next = busy ? to : Math.min(to, ...trips.map((x) => x.leave).filter((leave) => leave > clock.t));  // so that no short trip is jumped over
    if (go(Math.min(next, clock.t + seconds * (busy ? SLOW : FAST)))) frame = requestAnimationFrame((then) => glide(then, now));
  };
  const hop = () => {
    const next = Math.min(to, ...trips.flatMap((x) => [x.leave, x.arrive]).filter((minute) => minute > clock.t));
    if (go(next)) waits = setTimeout(hop, HOP);
  };
  return clock;
}

// what of(clock) gives, for words that follow a clock: rendered again only when it changes, at most five times a second
export function useClock(clock, of) {
  const [, draw] = useState(null);
  const now = useRef(of), says = of(clock), drawn = useRef(says);
  now.current = of;
  drawn.current = says;
  useEffect(() => {
    const hear = () => { if (now.current(clock) !== drawn.current) draw({}); };
    hear();  // the clock may have been set after this was drawn and before it could be heard
    return clock.slowly(hear);
  }, [clock]);
  return says;
}

// ---------------------------------------------------------------------- the timeline
const HOUR = 60;
const SHORT = 5, GAP = 6;  // minutes that a trip is drawn with at least, and pixels between a trip and the name of its mode
const BESIDES = 16, SOME = 34;  // pixels beside the words in a block, and of the least of a second word that is worth its room

let ruler = null;
// how many pixels wide some words are in the timeline
function wideOf(words) {
  if (!ruler) {
    ruler = document.createElement("canvas").getContext("2d");
    ruler.font = `12px ${getComputedStyle(document.body).fontFamily}`;
  }
  return ruler.measureText(words).width;
}

// from 4:00 to midnight, wider when a trip needs it
function hoursOf(h) {
  const times = h.trips.flatMap((x) => [x.leave, x.arrive]);
  return [Math.min(4 * HOUR, Math.floor(Math.min(...times) / HOUR) * HOUR), Math.max(24 * HOUR, Math.ceil(Math.max(...times) / HOUR) * HOUR)];
}

// what there is room for: "Work, Harbour", cut in the second part when need be, or "Work", or nothing
const fit = (px, a, b) => {
  const room = px - BESIDES, least = wideOf(a);
  return b && room >= Math.min(wideOf(`${a}, ${b}`), least + SOME) ? `${a}, ${b}` : room >= least ? a : "";
};

const tripBlock = (h, p, x) => ({ kind: "trip", n: p.n, from: x.leave, to: x.arrive, choice: x.why.how, trip: x.id, tour: x.tour, look: x.mode ? x.mode.look : "", mode: x.mode ? x.mode.says : "",
  says: `${p.name}: ${goesHome(h, x) ? "home" : `to ${h.place(x.to)}${x.for ? ` (${lower(x.for)})` : ""}`}, ${span(x.leave, x.arrive)}${x.mode ? `, ${lower(x.mode.says)}` : ""}` });
const stayBlock = (h, p, s) => {
  const home = atHome(h, s), by = s.by === null ? null : h.trip(s.by), what = home ? "Home" : s.says || "Stop";
  return { kind: home ? "home" : "stay", n: p.n, from: s.from, to: s.to, choice: by && !home ? by.why.where : null, trip: s.by, tour: by && by.tour, text: [what, home ? "" : h.place(s.zone)],
    says: `${p.name}: ${home ? "at home" : `${lower(what)}, ${h.place(s.zone)}`}, ${span(s.from, s.to)}` };
};
// clear: when a tour that is made from this one covers it, so that its words end before that
const tourBlock = (h, p, tour) => {
  const trips = p.trips.map(h.trip), its = trips.filter((x) => x.tour === tour.id), from = Math.min(...its.map((x) => x.leave)), to = Math.max(...its.map((x) => x.arrive));
  const inside = new Set(h.tours.filter((x) => x.parent === tour.id).map((x) => x.id)), clear = Math.min(to, ...trips.filter((x) => inside.has(x.tour)).map((x) => x.leave));
  const when = h.choices.find((c) => c.kind === "when" && c.tour === tour.id && c.trip === null);
  return { kind: tour.parent === null ? "tour" : "tour hh-inner", n: p.n, from, to, clear, choice: when ? when.id : its[0].why.when, trip: null, tour: tour.id, text: [tour.says || "Tour", span(from, to)],
    says: `${p.name}: ${lower(tour.says)}, ${span(from, to)}` };
};
// the lines of How, always in this order. The last is for the modes whose words say nothing that has an icon, such as a ferry
const LANES = [["walk", "Walk"], ["transit", "Transit"], ["car", "Car"], ["taxi", "Taxi"], ["bike", "Bike"], ["", "Other"]];
const inOrder = (blocks) => blocks.filter((b) => b.to > b.from).sort((a, b) => a.from - b.from || a.to - b.to);

function rowsOf(h, n) {
  if (!n) return h.people.map((p) => ({ person: p, line: true, blocks: inOrder([...p.stays.filter((s) => !atHome(h, s)).map((s) => stayBlock(h, p, s)), ...p.trips.map((id) => tripBlock(h, p, h.trip(id)))]) }));
  const p = h.people[n - 1], made = new Set(p.trips.map((id) => h.trip(id).tour));
  const tours = h.tours.filter((x) => made.has(x.id)).sort((a, b) => (a.parent !== null) - (b.parent !== null));  // one from work lies over the tour it is made from
  return [{ name: "When", line: true, blocks: tours.map((x) => tourBlock(h, p, x)) }, { name: "Where", blocks: inOrder(p.stays.map((s) => stayBlock(h, p, s))) },
    ...lanesOf(inOrder(p.trips.map((id) => tripBlock(h, p, h.trip(id)))))];
}

// a line for each mode that these trips take, so that the shortest of them says its mode too
function lanesOf(trips) {
  const lanes = LANES.map(([look, name]) => ({ look, name, blocks: trips.filter((b) => b.look === look) })).filter((lane) => lane.blocks.length);
  if (!lanes.length) return [{ name: "How", line: true, blocks: [] }];
  return lanes.map(({ look, name, blocks }, i) => {
    const says = new Set(blocks.map((b) => b.mode));  // one mode without an icon has its own name, and a run that has no modes has none
    return { name: i ? "" : "How", id: `how ${look}`, line: true, thin: lanes.length > 1, blocks, mode: { look, name: look || says.size > 1 ? name : [...says][0] } };
  });
}

// where the name of a mode stands on its line: in pixels, the first gap between the trips with room for it, or null when none has
function gapFor(name, trips, wide, at) {
  const need = wideOf(name) * 1.08 + 13;  // its own padding, and a little more should the page's letters be wider than the ruler's
  let x = 0;
  for (const b of trips) {
    const left = wide * at(b.from);
    if (left - x >= need + GAP) break;
    x = Math.max(x, left + Math.max(4, wide * (at(Math.max(b.to, b.from + SHORT)) - at(b.from))) + GAP);
  }
  return x + need <= wide ? x : null;
}

// The blocks that the open choice is behind. When none of them opens it (what a stop is for), those of the trip or tour that it is about
function markedBy(choice, rows) {
  const blocks = rows.flatMap((row) => row.blocks), exact = blocks.filter((b) => b.choice === choice.id);
  if (exact.length) return new Set(exact);
  return new Set(blocks.filter((b) => choice.trip !== null ? b.kind === "trip" && b.trip === choice.trip : choice.tour !== null && b.kind.startsWith("tour") && b.tour === choice.tour));
}

// n: the person whose day it is, 0 for everyone; choice: the one that is open, or null; open({n} or {choice}): goes there; skip(): puts the
// keyboard past the timeline, whose blocks are many stops of the Tab key
export function Timeline({ h, n, choice, clock, open, skip }) {
  const track = useRef(null);
  const line = useRef(null);
  const [wide, setWide] = useState(860);  // pixels of the hours
  const [from, to] = useMemo(() => hoursOf(h), [h]);
  const rows = useMemo(() => rowsOf(h, n), [h, n]);
  const marked = useMemo(() => choice ? markedBy(choice, rows) : new Set(), [choice, rows]);
  const share = (t) => (t - from) / (to - from), at = (t) => `${(100 * share(t)).toFixed(3)}%`;
  useLayoutEffect(() => {
    const measure = () => setWide(track.current.clientWidth || 860);
    const seen = new ResizeObserver(measure);
    measure();
    seen.observe(track.current);
    return () => seen.disconnect();
  }, []);
  useLayoutEffect(() => {  // the line of the cursor; its flag is the axis's
    if (choice) return;
    const move = () => { line.current.style.left = at(clock.t); };
    move();
    return clock.on(move);
  }, [clock, from, to, !choice]);

  const marks = [];
  for (let t = Math.ceil(from / 120) * 120; t <= to; t += 120) marks.push(t);
  const grid = marks.map((t) => html`<i class="hh-grid" style=${{ left: at(t) }}></i>`);
  // in the rows of everyone no block stands for a whole tour: a choice about one that no block opens gets a frame round it
  const its = choice && !n && !marked.size && choice.tour !== null ? h.trips.filter((x) => x.tour === choice.tour) : [];
  const frame = (p) => {
    if (!its.some((x) => x.who.includes(p.n))) return null;
    const a = Math.min(...its.map((x) => x.leave)), b = Math.max(...its.map((x) => x.arrive));
    return html`<i class="hh-frame hh-sel" style=${{ left: at(a), width: `calc(${at(b)} - ${at(a)})` }}></i>`;
  };
  const later = (b) => choice && b.choice && !marked.has(b) && (h.choice(b.choice) || choice).at > choice.at;
  const block = (b, laned) => {
    const px = wide * ((b.clear || b.to) - b.from) / (to - from), trip = b.kind === "trip";
    const go = b.choice ? () => open({ choice: b.choice }) : n ? null : () => open({ n: b.n });
    const props = { key: `${b.kind}${b.from}`, title: b.says, class: `hh-b hh-${b.kind}${marked.has(b) ? " hh-sel" : later(b) ? " hh-later" : ""}`,
      style: { left: at(b.from), width: `${(100 * ((trip ? Math.max(b.to, b.from + SHORT) : b.to) - b.from) / (to - from)).toFixed(3)}%`, [trip ? "background" : "--hh-own"]: onPage(colourOf(b.n)), "--hh-pale": PALE[b.n] || PALE[0] } };
    const body = trip ? px > 17 && !laned ? html`<${Icon} is=${iconOf(b.look)} />` : null : fit(px, ...b.text);
    return go ? html`<button ...${props} aria-label=${b.says} aria-current=${marked.has(b) ? "true" : null} onClick=${go}>${body}</button>` : html`<span ...${props}>${body}</span>`;
  };
  const label = ({ person, name, mode }) => {
    if (person) return html`<button class="hh-lab" title=${`See the day of ${lower(person.name)}`} onClick=${() => open({ n: person.n })}><${Disc} n=${person.n} /> <span>${person.name}</span></button>`;
    return html`<span class="hh-lab" title=${mode && mode.name || null}>${name}${mode ? html`<${Icon} is=${iconOf(mode.look)} /><span class="unseen">${mode.name}</span>` : null}</span>`;
  };
  const named = ({ mode, blocks }) => {
    const x = mode && mode.name ? gapFor(mode.name, blocks, wide, share) : null;
    return x === null ? null : html`<span class="hh-mode" aria-hidden="true" style=${{ left: `${x}px` }}>${mode.name}</span>`;
  };
  return html`<section class=${`hh-time${n ? " hh-single" : rows.length > 6 ? " hh-many" : ""}`} aria-label="The day, hour by hour">
    <button class="skip" onClick=${skip}>Skip to the ${choice ? "choice" : "choices"}</button>
    <div class="hh-hours"><div class="hh-lab">${choice ? n ? html`<i class="hh-faded" style=${{ background: onPage(colourOf(n)) }}></i><span class="mut"><span class="unseen">Faded: </span>chosen later</span>` : html`<span class="mut">Faded: chosen later</span>` : n && !h.people[n - 1].trips.length ? null : html`<${Play} clock=${clock} />`}</div>
      <${Axis} clock=${clock} still=${!!choice} from=${from} to=${to} at=${at} marks=${marks} near=${36 * (to - from) / wide} /></div>
    <div class="hh-rows">
      ${rows.map((row) => html`<div class=${row.thin ? "hh-row hh-lane" : "hh-row"} key=${row.person ? row.person.n : row.id || row.name}>${label(row)}
        <div class="hh-track">${grid}${row.mode ? html`<${Way} look=${row.mode.look} />` : row.line ? html`<i class="hh-line"></i>` : null}${named(row)}${row.blocks.map((b) => block(b, !!row.mode))}${row.person ? frame(row.person) : null}</div></div>`)}
      ${!n && h.cars ? html`<${Cars} cars=${h.cars} at=${at} room=${[(t) => wide * (t - from) / (to - from), (t) => wide * (to - t) / (to - from)]} faded=${!!choice}>${grid}<//>` : null}
      <div class="hh-over" ref=${track}>${n || choice ? null : h.tours.filter((x) => x.who.length > 1).map((x) => html`<${Tie} h=${h} tour=${x} at=${at} />`)}
        ${choice ? null : html`<i class="hh-now" ref=${line}></i>`}</div>
    </div>
  </section>`;
}

// the line of a mode's row, as the map draws a trip by it: what the map's lines mean can be read off these
function Way({ look }) {
  const { width, dash, inner } = lineOf(look);
  const stroke = (thick, more) => html`<line x1=${width / 2} y1="50%" x2="100%" y2="50%" stroke-width=${thick} ...${more} />`;
  return html`<svg class="hh-way" aria-hidden="true">${stroke(width, { "stroke-dasharray": dash.join(" ") || null })}${inner ? stroke(inner, { class: "hh-inner-line" }) : null}</svg>`;
}

// the people of a tour made together, tied where it begins
function Tie({ h, tour, at }) {
  const its = h.trips.filter((x) => x.tour === tour.id);
  if (!its.length) return null;
  const left = `calc(${at(Math.min(...its.map((x) => x.leave)))} - 5px)`, y = (n) => `calc(var(--hh-row) * ${n - 0.5})`, [a, b] = [Math.min(...tour.who), Math.max(...tour.who)];
  return html`<i class="hh-tie" style=${{ left, top: y(a), height: `calc(var(--hh-row) * ${b - a})` }}></i>${tour.who.map((n) => html`<i class="hh-knot" style=${{ left, top: y(n) }}></i>`)}`;
}

// The last row: how many cars are out, in orange while there are more than the household owns. cars: {owned, out: [[from, to, how many]]};
// room: the pixels before a time, and after it. The words stand beside the bar or, where there is no room, for the name of the row
function Cars({ cars, at, room: [before, after], faded, children }) {
  const most = Math.max(0, ...cars.out.map(([, , k]) => k)), many = (k) => `${k} ${k === 1 ? "car" : "cars"} out`, says = `${many(most)}, owns ${cars.owned || "none"}`;
  const over = most > cars.owned && !faded, need = wideOf(says) + BESIDES;
  const a = Math.min(...cars.out.map(([x]) => x)), b = Math.max(...cars.out.map(([, y]) => y));
  const beside = !over ? null : after(b) > need ? { left: `calc(${at(b)} + 6px)` } : before(a) > need ? { right: `calc(100% - ${at(a)} + 6px)` } : null;
  const piece = ([x, y, k]) => html`<i class=${`hh-car${k > cars.owned ? " hh-more" : ""}${faded ? " hh-later" : ""}`} title=${`${many(k)}, ${span(x, y)}`} style=${{ left: at(x), width: `calc(${at(y)} - ${at(x)})` }}></i>`;
  return html`<div class="hh-row"><span class=${`hh-lab ${over && !beside ? "hh-bad" : "mut"}`}>${over && !beside ? says : "Cars in use"}</span>
    <div class="hh-track">${children}<i class="hh-line"></i><span class="unseen">${most ? `At most ${says}.` : "None."}</span>
      ${cars.out.map(piece)}${beside ? html`<span class="hh-carsay hh-bad" aria-hidden="true" style=${beside}>${says}</span>` : null}</div></div>`;
}

function Play({ clock }) {
  const on = useClock(clock, (c) => c.playing);
  return html`<button class="hh-play" data-no-picture aria-label=${on ? "Pause" : "Play the day"} title=${on ? "Pause" : "Play the day"} onClick=${() => on ? clock.stop() : clock.play()}><${Icon} is=${on ? "pause" : "play"} /></button><span class="mut" aria-hidden="true" data-no-picture>${on ? "Playing" : "Play the day"}</span>`;
}

const KEYS = { ArrowLeft: -5, ArrowDown: -5, ArrowRight: 5, ArrowUp: 5, PageDown: -HOUR, PageUp: HOUR };

// the hours, and the cursor's flag with the time: drag it, or move it with the keys. still: an open choice has no time of the day;
// near: so many minutes from the flag an hour would stand half under it, and is not shown
function Axis({ clock, still, from, to, at, marks, near }) {
  const box = useRef(null);
  const flag = useRef(null);
  const t = useClock(clock, (c) => Math.floor(c.t));
  useLayoutEffect(() => {
    if (still) return;
    const move = () => { flag.current.style.left = at(clock.t); flag.current.textContent = hm(clock.t); };
    move();
    return clock.on(move);
  }, [clock, from, to, still]);
  const ticks = marks.map((mark) => {
    const under = !still && Math.abs(mark - t) < near;
    return html`<span class="hh-tick" style=${{ left: at(mark), visibility: under ? "hidden" : null }}>${hm(mark)}</span>`;
  });
  if (still) return html`<div class="hh-axis">${ticks}</div>`;
  const put = (minute) => clock.set(Math.max(from, Math.min(to, Math.round(minute))));
  const drag = (e) => { const { left, width } = box.current.getBoundingClientRect(); put(from + (to - from) * (e.clientX - left) / width); };
  const key = (e) => {
    const by = KEYS[e.key], end = { Home: from, End: to }[e.key];
    if (by === undefined && end === undefined) return;
    e.preventDefault();
    put(end === undefined ? clock.t + by : end);
  };
  return html`<div class="hh-axis hh-drag" ref=${box} role="slider" tabindex="0" aria-label="Time of day" aria-valuemin=${from} aria-valuemax=${to} aria-valuenow=${t} aria-valuetext=${timeSays(t)}
    onPointerDown=${(e) => { e.currentTarget.setPointerCapture(e.pointerId); drag(e); }} onPointerMove=${(e) => { if (e.currentTarget.hasPointerCapture(e.pointerId)) drag(e); }} onKeyDown=${key}>
    ${ticks}<b class="hh-flag" ref=${flag} aria-hidden="true"></b></div>`;
}
