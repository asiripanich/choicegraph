// Takes the map that is on the page to a place by its name, for an AI chat (chat-guide.js). The names are those that the map has: of its zones,
// of the ground under them as far as it was seen (quiet-base-map.js), and of the roads on it. Nothing is asked of anybody.
import { mapsHere } from "./zone-map.js";

const WAITS = 3500, LOOKS = 150;  // milliseconds that a page has to draw its map, and between two looks
const MOST = 6;  // names that are said where several fit
const AROUND = [6000, 3000, 1500, 900];  // metres to each side of a city, a town, a suburb and a quarter, which are points on the ground
const CENTRE = /\b(cbd|central business district|(?:city|town) cent(?:re|er)|downtown)\b/;
const CENTRES = ["cbd", "city", "central", "downtown", "city centre", "city center", "town centre", "centre", "center"];

export const plain = (s) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
const pairs = (s) => new Set(Array.from(s.slice(1), (c, i) => s[i] + c));
function alike(a, b) {
  const [x, y] = [pairs(a), pairs(b)];
  return 2 * [...x].filter((p) => y.has(p)).length / (x.size + y.size || 1);
}

// lists: of [{name, ...}], those to look in first before the others; ids: the numbers of the zones.
// {found}, {several: names} or {close: names}, which may be none
export function called(what, lists, ids = []) {
  const want = plain(what).replace(/^the /, ""), words = want.split(" "), all = lists.map((list) => list.map((one) => ({ one, is: plain(one.name) })));
  const just = (name) => { for (const list of all) { const its = list.find(({ is }) => is === name); if (its) return its.one; } return null; };
  const some = (fits) => [...new Set(fits.map(({ one }) => one.name))].slice(0, MOST);
  if (!want) return { close: [] };
  const exact = just(want);
  if (exact) return { found: exact };
  const number = want.match(/^(?:zone )?(\d+)$/), at = number ? ids.indexOf(Number(number[1])) : -1;
  if (at >= 0) return { found: { name: `zone ${number[1]}`, zones: [at] } };
  for (const list of all) {
    const fits = list.filter(({ is }) => { const has = is.split(" "); return words.every((w) => has.includes(w)); });
    if (some(fits).length > 1 && fits.every(({ one, is }) => one.zones && is.startsWith(`${want} `))) {  // Surfers Paradise - North and - South
      return { found: { name: some(fits).join(" and "), zones: fits.flatMap(({ one }) => one.zones) } };
    }
    if (fits.length) return some(fits).length === 1 ? { found: fits[0].one } : { several: some(fits) };
  }
  const of = plain(want.replace(CENTRE, "")).replace(/^of /, "");  // the centre of it, which goes by many names
  if (of && of !== want) {
    for (const word of CENTRES) for (const name of [`${of} ${word}`, `${word} ${of}`]) { const its = just(name); if (its) return { found: its }; }
    const city = lists.flat().find((one) => one.around && plain(one.name) === of);
    if (city) return { found: { ...city, name: `the middle of ${city.name}`, around: Math.min(city.around, AROUND[2]) } };
  }
  const likes = all.flat().map((its) => ({ ...its, near: Math.max(alike(its.is, want), ...(of ? of.split(" ").map((w) => w.length > 3 && its.is.split(" ").includes(w) ? 0.9 : 0) : [])) }));
  return { close: some(likes.filter(({ near }) => near >= 0.5).sort((a, b) => b.near - a.near)) };
}

// the names of a map, as `called` looks in them
function listsOf({ g, zones, lines, ground }) {
  const own = new Map();
  zones.names.forEach((name, i) => { if (name && Number.isFinite(g.x[i])) own.set(name, [...(own.get(name) || []), i]); });
  const spots = (zones.places || []).filter((p) => p.name).map(({ name, x, y }) => ({ name, x, y, around: AROUND[2] }));
  const under = ground.map(({ name, x, y, rank }) => ({ name, x, y, around: AROUND[Math.min(3, Math.floor(rank / 100))] }));
  return [[...own].map(([name, its]) => ({ name, zones: its })), spots, under, lines && lines.names ? lines.names() : []];
}

function pointsOf(one, { g, zones }) {
  if (one.points) return one.points;
  if (one.zones) return one.zones.flatMap((i) => { const box = g.areas && g.areas[i] && g.areas[i].box; return box ? [[box[0], box[1]], [box[2], box[3]]] : [[g.x[i], g.y[i]]]; });
  const r = one.around * (zones.globe ? zones.globe.north / 111320 : zones.unit === "feet" ? 3.28084 : 1);
  return [[one.x - r, one.y - r], [one.x + r, one.y + r]];
}

// the map that is seen: the largest of the page, or of what lies over the page
function mapSeen() {
  const over = [...document.querySelectorAll("dialog[open], [data-large]")].at(-1), size = ({ box }) => { const b = box.getBoundingClientRect(); return b.width * b.height; };
  return [...mapsHere].filter((m) => m.box.checkVisibility() && size(m) && (!over || over.contains(m.box))).sort((a, b) => size(b) - size(a))[0];
}

// what: a place, or all, in or out. {why: "" where the map goes there, name: the place as the map has it, back(): takes it to where it was}; why, and then name: no map: there is none;
// several or missing: the names that fit, or that are like it
export async function mapTo(what) {
  const until = Date.now() + WAITS;
  let map = mapSeen(), land = map && map.its.names();
  while (!land && Date.now() < until) {
    await new Promise((go) => setTimeout(go, LOOKS));
    map = mapSeen();
    land = map && map.its.names();
  }
  if (!land) return { why: "no map", name: "" };
  map.box.scrollIntoView({ block: "nearest" });
  const back = map.its.stay();
  const by = { in: 2, out: 0.5 }[what];
  if (by || what === "all") { if (by) map.its.zoom(by); else map.its.all(); return { why: "", name: what, back }; }
  const { found, several, close } = called(what, listsOf(land), land.zones.ids);
  if (!found) return { why: several ? "several" : "missing", name: (several || close).join("; ") };
  map.its.to(pointsOf(found, land));
  return { why: "", name: found.zones && found.zones.length > 1 ? `${found.name}, ${found.zones.length} zones` : found.name, back };
}
