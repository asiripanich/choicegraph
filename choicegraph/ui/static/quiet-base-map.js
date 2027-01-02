// The quiet map, light and dark: land, water, woods and parks, roads and the names of places in a few pale colours, so that those of a result
// stay what their key says. What there is to draw comes from OpenFreeMap (openfreemap.org), which gives the whole of OpenStreetMap away in tiles,
// without a key: shapes, not pictures, so the page paints them here in colours of its own, a square at a time, as grounds of base-map.js. The
// names are not in the squares: zone-map.js puts them over the result, where there is room.
//
// A tile is a "Mapbox Vector Tile" (github.com/mapbox/vector-tile-spec), and its layers are those of openmaptiles.org/schema.
import { DARK, LIGHT } from "./base-map.js";

const TILES = "https://tiles.openfreemap.org/planet/latest/{z}/{x}/{y}.pbf", FINEST = 14;  // the last zoom that has tiles: they hold all there is
const SUBURBS = 11;  // the first zoom whose tiles have the names of suburbs
export const DARK_LAND = "#1b1d24";
const LOOKS = {
  [LIGHT]: { land: "#fafafb", green: "#eef3ec", water: "#dbe6ee", roads: ["#c9cbd4", "#d3d5dd", "#dfe0e6", "#e8e9ee"] },
  [DARK]: { land: DARK_LAND, green: "#1e2526", water: "#11161f", roads: ["#555a6a", "#474b59", "#383c48", "#2b2e38"] },
};
const ROADS = { motorway: 0, trunk: 0, primary: 1, secondary: 2, tertiary: 2, minor: 3 };  // and its place in `roads` of a look
const PLACES = { city: 0, town: 1, suburb: 2, village: 2, quarter: 3 };  // the lower, the sooner its name is written
const OPEN = new Set(["park", "golf_course", "recreation_ground", "garden", "village_green"]);  // of the grass; the rest is meadows and verges

// of each class of roads: how wide beside the widest, and from which zoom on it is drawn
const WIDE = [1, 0.75, 0.5, 0.28], FROM = [0, 0, 10, 12], STREAMS_FROM = 12;
const WIDEST = [[7, 0.8], [9, 1.1], [11, 2], [13, 4.2], [14, 5], [16, 9], [18, 22]];  // zoom and pixels
const SIDE = 256, SHARP = 2, DEEPEST = 18;
const KEPT = 80;  // tiles
const PATIENCE = 20_000;  // milliseconds for one to come
const SLICE = 12;  // milliseconds of painting, before the page has its turn

// ---------------------------------------------------------------------- reading a tile
// The numbers and stretches of a part of it. field(number, value): value is a number, or the stretch [from, to] of what is inside
function each(bytes, [at, to], field) {
  const number = () => {
    let sum = 0, by = 1, byte;
    do {
      byte = bytes[at++];
      sum += (byte & 127) * by;
      by *= 128;
    } while (byte > 127);
    return sum;
  };
  while (at < to) {
    const key = number(), kind = key & 7;
    if (kind === 0) field(key >> 3, number());
    else if (kind === 2) {
      const long = number();
      field(key >> 3, [at, at += long]);
    } else at += kind === 1 ? 8 : 4;  // a fraction, which nothing here needs
  }
}

function numbers(bytes, [from, to]) {
  const out = [];
  for (let at = from, sum = 0, by = 0; at < to; at++) {
    sum |= (bytes[at] & 127) << by;
    by += 7;
    if (bytes[at] < 128) {
      out.push(sum >>> 0);
      sum = by = 0;
    }
  }
  return out;
}

const text = new TextDecoder(), said = (bytes, [from, to]) => text.decode(bytes.subarray(from, to));
const signed = (n) => (n >>> 1) ^ -(n & 1);

// Its layers that have a name in `wanted`: wanted[name](what it is, {key: value}; its lines, [[x, y, x, y, ...], ...], in shares of the tile)
function read(bytes, wanted) {
  each(bytes, [0, bytes.length], (_, layer) => {
    let name = "", extent = 4096;
    const things = [], keys = [], values = [];
    each(bytes, layer, (field, value) => {
      if (field === 1) name = said(bytes, value);
      else if (field === 2) things.push(value);
      else if (field === 3) keys.push(said(bytes, value));
      else if (field === 4) {
        let own = null;
        each(bytes, value, (kind, v) => { own = kind === 1 ? said(bytes, v) : kind === 6 ? signed(v) : v; });
        values.push(own);
      } else if (field === 5) extent = value;
    });
    if (!wanted[name]) return;
    for (const thing of things) {
      const is = {};
      let shape = [];
      each(bytes, thing, (field, value) => {
        if (field === 2) numbers(bytes, value).forEach((n, i, all) => { if (i % 2) is[keys[all[i - 1]]] = values[n]; });
        else if (field === 4) shape = value;
      });
      if (shape.length) wanted[name](is, () => linesOf(numbers(bytes, shape), extent));
    }
  });
}

function linesOf(told, extent) {
  const lines = [];
  for (let i = 0, x = 0, y = 0; i < told.length;) {
    const what = told[i] & 7, times = told[i++] >> 3;
    if (what === 7) continue;  // an area ends where it began: its path is closed when it is drawn
    for (let n = 0; n < times; n++) {
      x += signed(told[i++]);
      y += signed(told[i++]);
      if (what === 1) lines.push([]);
      lines.at(-1).push(x / extent, y / extent);
    }
  }
  return lines;
}

// ---------------------------------------------------------------------- the tiles
const tiles = new Map();  // "z/x/y" to the promise of {green, water, streams, roads}, paths in shares of the tile; the one used last is the last

function tile(z, x, y) {
  const key = `${z}/${x}/${y}`, found = tiles.get(key) || fetched(z, x, y);
  tiles.delete(key);
  tiles.set(key, found);
  found.catch(() => { if (tiles.get(key) === found) tiles.delete(key); });  // it is asked for again
  for (const old of tiles.keys()) {
    if (tiles.size <= KEPT) break;
    tiles.delete(old);
  }
  return found;
}

async function fetched(z, x, y) {
  const answer = await fetch(TILES.replace("{z}", z).replace("{x}", x).replace("{y}", y), { signal: AbortSignal.timeout(PATIENCE) });
  if (!answer.ok) throw new Error(`${answer.status}`);
  return drawn(new Uint8Array(await answer.arrayBuffer()), z, x, y);
}

function drawn(bytes, z, x, y) {
  const its = { green: new Path2D(), water: new Path2D(), streams: new Path2D(), roads: WIDE.map(() => new Path2D()) }, places = [];
  const add = (path, lines, close) => {
    for (const line of lines) {
      path.moveTo(line[0], line[1]);
      for (let i = 2; i < line.length; i += 2) path.lineTo(line[i], line[i + 1]);
      if (close) path.closePath();
    }
  };
  read(bytes, {
    park: (_, lines) => add(its.green, lines(), true),
    landcover: (is, lines) => { if (is.class === "wood" || (is.class === "grass" && OPEN.has(is.subclass))) add(its.green, lines(), true); },
    water: (is, lines) => { if (is.class !== "swimming_pool") add(its.water, lines(), true); },
    waterway: (is, lines) => { if (is.brunnel !== "tunnel") add(its.streams, lines()); },
    transportation: (is, lines) => { if (is.class in ROADS) add(its.roads[is.ramp ? Math.max(2, ROADS[is.class]) : ROADS[is.class]], lines()); },
    place: (is, lines) => {
      if (!(is.class in PLACES) || !is.name) return;
      const [[px, py]] = lines(), n = 2 ** z;
      places.push({ name: is.name, rank: PLACES[is.class] * 100 + (is.rank ?? 99), across: (x + px) / n, down: (y + py) / n });
    },
  });
  learn(places);
  return its;
}

// ---------------------------------------------------------------------- the names
const known = new Map();  // name to its places, of all tiles that came; a tile beside it or of another zoom has the same ones again
const NEAR = 1 / 3600;  // of the world: two places of one name within a tenth of a degree are one
let names = [];  // the same, the most prominent first: another list whenever there is a new one

function learn(places) {
  const fresh = places.filter((place) => {
    const same = known.get(place.name) || [];
    if (same.some((p) => Math.abs(p.across - place.across) < NEAR && Math.abs(p.down - place.down) < NEAR)) return false;
    known.set(place.name, [...same, place]);
    return true;
  });
  if (fresh.length) names = [...names, ...fresh].sort((a, b) => a.rank - b.rank);
}

// ---------------------------------------------------------------------- the painting
function widest(z) {
  const at = WIDEST.findIndex(([from]) => from >= z);
  if (at < 1) return WIDEST[at < 0 ? WIDEST.length - 1 : 0][1];
  const [[z0, w0], [z1, w1]] = [WIDEST[at - 1], WIDEST[at]];
  return w0 * (w1 / w0) ** ((z - z0) / (z1 - z0));
}

// One square: mostly a quarter of a tile of the zoom before, as tiles are made for squares twice as wide, or a smaller part of one of the finest.
// its: the tile; left, top: where the square begins, and part: how many of it are side by side in the tile
function painted(its, look, z, left, top, part) {
  const canvas = document.createElement("canvas"), c = canvas.getContext("2d", { alpha: false }), full = SIDE * SHARP, scale = full * part;
  canvas.width = canvas.height = full;
  c.fillStyle = look.land;
  c.fillRect(0, 0, full, full);
  c.setTransform(scale, 0, 0, scale, -left * full, -top * full);
  for (const [path, colour] of [[its.green, look.green], [its.water, look.water]]) {
    c.fillStyle = colour;
    c.fill(path);
  }
  c.lineJoin = c.lineCap = "round";
  const stroke = (path, colour, wide) => {
    c.strokeStyle = colour;
    c.lineWidth = wide * SHARP / scale;
    c.stroke(path);
  };
  if (z >= STREAMS_FROM) stroke(its.streams, look.water, 0.18 * widest(z));
  for (let k = 3; k >= 0; k--) if (z >= FROM[k]) stroke(its.roads[k], look.roads[k], WIDE[k] * widest(z));
  return canvas;
}

// what is still to paint, in the order it was asked for
const queue = [];
function work() {
  const until = performance.now() + SLICE;
  while (queue.length && performance.now() < until) queue.shift()();
  if (queue.length) setTimeout(work);
}

const CREDITS = [
  { text: "OpenFreeMap", href: "https://openfreemap.org", thanks: true },  // thanks: they thank for it and do not ask for it, so it may be behind the button of the credits
  { text: "© OpenMapTiles", href: "https://www.openmaptiles.org/" },
  { text: "© OpenStreetMap", href: "https://www.openstreetmap.org/copyright" },
];

function groundOf(kind) {
  const look = LOOKS[kind];
  const make = (z, x, y, done) => {
    const from = z === SUBURBS ? z : Math.min(FINEST, Math.max(0, z - 1)), up = z - from, part = 2 ** up, at = [Math.floor(x / part), Math.floor(y / part)];
    tile(from, ...at).then((its) => {
      queue.push(() => done(painted(its, look, z, x - at[0] * part, y - at[1] * part, part)));
      if (queue.length === 1) setTimeout(work);
    }, () => done(null));
  };
  return { id: `quiet ${kind}`, dark: kind === DARK, land: look.land, deepest: DEEPEST, large: true, credits: CREDITS, names: () => names, make };
}

export const QUIET_MAPS = { [LIGHT]: groundOf(LIGHT), [DARK]: groundOf(DARK) };
