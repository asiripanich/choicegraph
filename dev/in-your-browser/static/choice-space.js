// What one choice was made from (/api/choice), as the page reads it: the lists of its options, how dark each of them is shaded, two of
// them beside each other, and the words for all of that. Nothing is drawn here: household-choice.js does that.
import { first } from "./common.js";
import { chanceSays, hm } from "./day-timeline.js";

export const count = (n) => n.toLocaleString("en");
const sum = (list) => list.reduce((all, x) => all + (x || 0), 0);

// ---------------------------------------------------------------------- the options
// A list of options, the likeliest first, is {keys, says, share, took, parts, at(key), ...}. An option's key is its zone, so that a list of
// all zones and one of those that the run looked at know it by the same one, or else its place in the only list there is.
//
// {looked: what the run chose from; every: all the zones, where the run looked at some of them only; all: every, or looked where that is all;
// near: where the neighbours went; taken: the key of the option taken; nouns: what an option is, [one, many]; zoned: whether it is a zone;
// and what else the answer has}
export function spaceOf(answer, nameOf) {
  if (!answer.options) return { ...answer, looked: null };
  const looked = listOf(answer.options), every = answer.every && listOf(answer.every), all = every || looked, taken = looked.keys[looked.took];
  const { hours, zone } = answer.options, says = (key) => all.at(key) < 0 ? nameOf(key) : all.says[all.at(key)];
  const nouns = zone ? ["zone", "zones"] : !hours ? ["option", "options"] : hours[0].length > 1 ? ["pair of hours", "pairs of hours"] : ["hour", "hours"];
  return { ...answer, looked, every, all, taken, nouns, zoned: !!zone, near: zone ? nearOf(answer.neighbours, taken, says) : null };
}

// where a key stands in a list, or -1
function placing(keys) {
  const places = new Map(keys.map((key, i) => [key, i]));
  return (key) => places.get(key) ?? -1;
}

function listOf(its) {
  const keys = its.zone || its.says.map((_, i) => i);
  return { ...its, keys, share: its.chance, parts: named(its.parts, !!its.zone), at: placing(keys) };
}

// What the others chose who live in the same zone. The server counts this choice with them, which is no neighbour's
function nearOf(near, taken, says) {
  const counts = near ? near.took.map(([zone, n]) => [zone, zone === taken ? n - 1 : n]).filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1]) : [];
  const of = sum(counts.map(([, n]) => n)), keys = counts.map(([zone]) => zone), at = placing(keys);
  return of ? { keys, says: keys.map(says), share: counts.map(([, n]) => n / of), counts: counts.map(([, n]) => n), of, took: at(taken), at } : null;
}

// A part without a label of its own comes as the name of its column or coefficient, or as its code when it is worked out from several:
// "Coef_age_2", "Log(1 + p.size[...". The code of a zone is how much there is in it
const isCode = (says) => /\w[[(]|\bp\./.test(says);
function partName(says, zoned) {
  if (isCode(says)) return zoned ? "Size of the zone" : "A calculated term";
  return /\s/.test(says) ? says : first(says.replace(/^coef_/i, "").replaceAll("_", " ").trim());
}

// the parts of the utility by their names, [{name, code, adds}]; two of one name count as one
function named(parts, zoned) {
  const out = new Map();
  for (const { says, adds } of parts) {
    const name = partName(says, zoned), code = isCode(says) ? says : "", part = out.get(name);
    if (!part) out.set(name, { name, code, adds });
    else out.set(name, { name, code: [part.code, code].filter(Boolean).join(", "), adds: adds.map((v, i) => (v || 0) + (part.adds[i] || 0)) });
  }
  return [...out.values()];
}

// how many of the likeliest it takes to hold half of the whole, and so many of a list in words
export function half(shares) {
  const least = sum(shares) / 2;
  let held = 0, n = 0;
  while (n < shares.length && held < least) held += shares[n++];
  return n;
}
export function halfSays({ share, keys }, [, many]) {
  const n = half(share), of = `of ${count(keys.length)} ${many}`;
  return n === 1 ? `One ${of} holds half of the probability.` : `${count(n)} ${of} hold half of the probability.`;
}

// ---------------------------------------------------------------------- how dark
const UPTO = [0.25, 0.5, 0.8, 0.95];
// The class of each amount, 4 to 0: the largest that hold a quarter of the whole get 4, those up to a half of it 3, and so on; the last
// twentieth gets 0. So a few large ones and a long tail are told apart. Equal amounts have one class, that of the middle one
export function classesOf(amounts) {
  const order = amounts.map((_, i) => i).sort((a, b) => (amounts[b] || 0) - (amounts[a] || 0)), all = sum(amounts), out = new Array(amounts.length).fill(0);
  let held = 0;  // by those that are larger
  for (let at = 0; at < order.length;) {
    const amount = amounts[order[at]] || 0, same = [];
    while (at < order.length && (amounts[order[at]] || 0) === amount) same.push(order[at++]);
    const k = UPTO.findIndex((upto) => (held + amount * (same.length - 1) / 2) / all < upto);
    if (amount > 0 && k >= 0) for (const i of same) out[i] = 4 - k;
    held += amount * same.length;
  }
  return out;
}

// Each value from 0, the least, to 1, the most, but for the few at both ends, which would leave no difference between the others.
// among: whether the value at a place counts for the scale; there are always enough that do
export function levelsOf(values, among = () => true) {
  const there = (some) => values.filter((v, i) => v !== null && v !== undefined && some(i)).sort((a, b) => a - b);
  let known = there(among);
  if (known.length < 12) known = there(() => true);
  if (!known.length) return values.map(() => null);
  const low = known[Math.floor(0.03 * (known.length - 1))], high = known[Math.ceil(0.97 * (known.length - 1))];
  return values.map((v) => v === null || v === undefined ? null : high > low ? Math.max(0, Math.min(1, (v - low) / (high - low))) : v > low ? 1 : 0);
}

// ---------------------------------------------------------------------- two options beside each other
const SMALL = 0.03, MANY = 8;  // a part is shown by itself when it is at least this much of the largest, and one of so many
export const REST = "Other parts";  // the name of the others together

// The option taken beside another: {looked, a, b: {key, says, chance}, rows: [{name, code, by}], draw, parts, ahead}. by: what a part
// adds to the one taken less what it adds to the other; draw: the same of the random draws, null when there are none; parts: all parts
// together; ahead: those and the draw. An option that the run looked at is compared as the run saw it, another as it would have been
export function beside(space, key) {
  const looked = space.looked.at(key) >= 0, list = looked ? space.looked : space.every, a = list.took, b = list.at(key);
  const one = (i) => ({ key: list.keys[i], says: list.says[i], chance: list.chance[i] });
  const all = list.parts.map(({ name, code, adds }) => ({ name, code, by: (adds[a] || 0) - (adds[b] || 0) })).sort((x, y) => Math.abs(y.by) - Math.abs(x.by));
  const draw = list.draw ? list.draw[a] - list.draw[b] : null, least = SMALL * Math.max(Math.abs(draw || 0), all.length ? Math.abs(all[0].by) : 0);
  const rows = all.filter((part, i) => i < MANY && Math.abs(part.by) >= Math.max(least, 0.005)), others = all.slice(rows.length).filter((part) => part.by);
  const rest = sum(others.map((part) => part.by));
  if (Math.abs(rest) >= 0.005) rows.push(others.length === 1 ? others[0] : { name: REST, code: others.map((part) => part.name).join(", "), by: rest });
  const parts = sum(all.map((part) => part.by));
  return { looked, a: one(a), b: one(b), rows, draw, parts, ahead: parts + (draw || 0) };
}

// the key of the option that the one taken is beside at first: the likeliest other that the run looked at
export const rivalOf = ({ looked }) => looked && looked.keys.length > 1 ? looked.keys[looked.took ? 0 : 1] : null;

// {moved: [{name, times, key, says}], still: [name]}: the parts that alone change the choice, each by its nearest change, and those that never do
export function turnsOf({ turns, looked, zoned }) {
  const moved = new Map();
  for (const { part, times, then } of turns ? turns.moved : []) {
    const name = partName(part, zoned);
    if (!moved.has(name)) moved.set(name, { name, times, key: looked.keys[then], says: looked.says[then] });
  }
  const still = new Set((turns ? turns.still : []).map((part) => partName(part, zoned)));
  return { moved: [...moved.values()], still: [...still].filter((name) => !moved.has(name)) };
}

// ---------------------------------------------------------------------- the words
export function nth(n) {
  const end = n % 100 > 10 && n % 100 < 14 ? "th" : { 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th";
  return `${count(n)}${end}`;
}
export const placeSays = (i) => i ? nth(i + 1) : "the likeliest";
// "0.32% chance, 70th of 2,118 zones"
export const oddsSay = (chance, i, list, [, many]) => `${chanceSays(chance)} probability, ${placeSays(i)} of ${count(list.keys.length)} ${many}`;
// a zone, told from another of the same name
export const zoneSays = (says, zone) => says === `zone ${zone}` ? says : `${says}, zone ${zone}`;

// how much a part counts: "counting 16% less"
export function countsSays(times) {
  const by = Math.abs(times - 1) * 100, about = by < 1 ? "a little" : `${Math.round(by)}%`;
  if (times < 0.005) return "not counting at all";
  if (times < 1) return `counting ${about} less`;
  if (times < 1.95) return `counting ${about} more`;
  return `counting ${times < 2.05 ? "twice" : times > 2.95 ? "three times" : `${times.toFixed(1)} times`} as much`;
}

export const hourSays = (hour) => hm(60 * hour);

// a number of a zone as short as it says something: "6.5", "123"
export function shortly(text) {
  const v = Number(String(text).replaceAll(",", ""));
  if (text === null || text === "" || Number.isNaN(v)) return text;
  return Math.abs(v) >= 100 ? count(Math.round(v)) : String(Number(v.toPrecision(Math.abs(v) >= 10 ? 3 : 2)));
}

// how a zone stands among the others: "more than in 98% of zones". values: one for each zone; own: that of the zone
export function amongSays(values, own) {
  const known = values.filter((v) => v !== null && v !== undefined);
  if (own === null || own === undefined || !known.length) return "";
  const less = known.filter((v) => v < own).length, more = known.filter((v) => v > own).length, alone = less + more === known.length - 1;
  const share = (n) => { const of = 100 * n / known.length; return of > 99 ? "over 99%" : `${Math.round(of)}%`; };
  if (!less && !more) return "as in every zone";
  if (alone && !(less && more)) return more ? "the least of all zones" : "the most of all zones";
  return less >= more ? `more than in ${share(less)} of zones` : `less than in ${share(more)} of zones`;
}
