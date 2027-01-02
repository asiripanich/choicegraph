// A map of zones, and what a screen draws over them: paths, places, people and labels. It knows a zone by its place i in
// `zones.ids` and nothing of households, so any screen can use it.
//
//     <${ZoneMap} zones layers stays frame frameKey pad shade shadeKey scene clock onZone zoneSays says>what lies over its top left<//>
//     <${MiniMap} zones shade frame ring width height />
//
// `tools`: buttons of its own, under those of the zoom. `layers`: the switches of what else can be drawn, which stand in the menu with the base maps.
// `lines` is a network that lies on the ground, {draw(c, v, r), at(v, x, y, slack)} (network-map.js): it is drawn over the zones, which then
// have no lines between them, and `at` answers what is at a pixel as an item does, {says, go}, or null. Another object is another drawing.
//
// A map that somebody moved goes back to all of it when `zones` changes, unless `stays` is the same as before: then only the areas on it have changed.
//
// Under them all lies a map of the place, the quiet one until somebody picks another or none: base-map.js, by the `globe` of the zones. `grounds`: the kinds there are to pick from,
// all of them if it is left out. On a dark one the zones and the lines
// have their colours turned round (light-dark.js, `turned`), and so has a key that lies over the map or beside it (zone-map.css). With none, it is as the app is.
//
// A zone with a shape is an area. One without is a circle in its colour, or only a dot while it has none. Where no zone has a place,
// `zones.box` is what there is to see: [left, bottom, right, top]. `zones.places`, if it is given, has the names that are written on the ground in
// place of those of the zones: [{name, x, y, n}], n: how many zones it is of, those with the most first.
//
// Two canvases lie on each other: the ground (the zones and the names of places) is drawn when the view or a colour changes, the
// items of scene() also each time the clock ticks, without rendering anything in Preact.
//
// Points are [x, y] in the units of the zones' points, y to the north. An item is one of these, drawn in this order whatever the order
// they come in; `says` is shown at the pointer and `go` is called by a click:
//
//     ring    {zone, colour, width, passing}      the outline of a zone, or a ring round its circle where there are no shapes; passing: it comes and
//                                        goes with the pointer, so no label makes room for it
//     path    {from, to, route, trip, colour, width, side, look, alpha, upto, n, says, go}      side: pixels to the left of the way it goes;
//                                        route: the points between its ends, for one that is not straight; trip: what sets it apart from others
//     place   {at, colours, says, go}    a white dot with a ring for each colour
//     home    {at}                       the round marker with a house
//     person  {at, n, colour, ride, says, go}  a numbered disc, on the way of its own path (the one with its number, or its colour) while it is on it;
//                                        ride: {trip, share}, the path that it is on and how far, for one with a route
//     label   {at, text, more, main, must, edge, gap, says, go}      left out where there is no room, unless it must be there
import { drawGround, fetchSquares, forgetLost, kindOf, latAt, lonAt, NONE, OWN, ownMap, paintedAs, STREET_MAP, STREETS, useGround, wrong } from "./base-map.js";
import { GroundPicker } from "./map-menu.js";
import { turned, useDark } from "./light-dark.js";
import { DARK_LAND, QUIET_MAPS } from "./quiet-base-map.js";
import { html, useEffect, useLayoutEffect, useMemo, useRef, useState } from "./vendor/preact-htm.js";

// the classes of a chance, from none to the most
export const VIOLET = ["#ffffff", "#e6dcfd", "#c4aef8", "#9a6cf0", "#5b21c9"];

// the colours of a map in the light, of which some are those of :root in app.css: a canvas cannot read them by their names
const INK = "#17171c", WHITE = "#ffffff";
// away, land, border: with shapes, what is no zone, a zone, and the line between two; seam: between two of a colour; over: the border over a map
// plain, spot, rim: without shapes, the ground, a zone that has no colour, and the line round a white one
// name, halo: of a place, and on zones with colours
// ink, paper, quiet, edge, strong: what is drawn over it all, its white edges, and a label with its small words, its edge and its line
// of: what becomes of any other colour
const LIGHT = {
  away: "#eef0f3", land: "#fcfcfd", border: "#dcdde5", seam: "rgba(255,255,255,.8)", over: "rgba(93, 95, 107, .45)", plain: "#f9f9fb", spot: "#d3d4dd", rim: "#cfd0d9",
  name: ["#686a77", "#33343f"], halo: ["rgba(255,255,255,.85)", "rgba(255,255,255,.93)"],
  ink: INK, paper: WHITE, quiet: "#5d5f6b", edge: "#cfd0d9", strong: "#8d8f9d", of: (colour) => colour,
};
const NIGHT = {
  away: "#000000", land: "#000000", border: "#2c2e38", seam: "rgba(0,0,0,.6)", over: "rgba(150, 153, 168, .4)", plain: "#000000", spot: "#4a4c58", rim: "#5a5c69",
  name: ["#a9acba", "#e8e9ef"], halo: ["rgba(20,22,28,.85)", "rgba(20,22,28,.9)"],
  ink: "#efeff3", paper: "#16161b", quiet: "#a6a8b5", edge: "#484a56", strong: "#747684", of: turned,
};
const SANS = 'Inter, system-ui, -apple-system, "Segoe UI", sans-serif';
const NAME_FONT = `500 11px ${SANS}`, PLAIN_FONT = `400 12px ${SANS}`, BOLD_FONT = `600 12px ${SANS}`, MAIN_FONT = `600 13px ${SANS}`;
const PAD = { left: 60, top: 60, right: 60, bottom: 60 };
const ROOM = 18000;  // square pixels of the map for each name of a place
const HOME = 13, PERSON = 12, SEAT = 22;  // pixels: the markers from their middle to the end of their white edge, and from person to person
const ROW = 5;  // people side by side; more stand in a second row
const DOT = 2.4, SPECK = 0.8;  // pixels: the radius of a zone that has neither a shape nor a colour, however near the map is; on a small map
const TURN = 2 * Math.PI;

const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
const isPoint = (p) => !!p && Number.isFinite(p[0]) && Number.isFinite(p[1]);
const isNumbered = ({ n }) => n !== undefined && n !== null && n !== "";
const canShow = (i) => !!i && (i.kind === "ring" || (i.kind === "path" ? isPoint(i.from) && isPoint(i.to) : isPoint(i.at)));

// boxes: [left, top, right, bottom]
const nowhere = () => [Infinity, Infinity, -Infinity, -Infinity];
const square = (x, y, r) => [x - r, y - r, x + r, y + r];
const meet = (a, b) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];
const overlap = (a, b) => meet(a, b) ? (Math.min(a[2], b[2]) - Math.max(a[0], b[0])) * (Math.min(a[3], b[3]) - Math.max(a[1], b[1])) : 0;
const outside = (box, x, y) => Math.hypot(clamp(x, box[0], box[2]) - x, clamp(y, box[1], box[3]) - y);  // how far a point is from a box
function grow(box, x, y) {
  box[0] = Math.min(box[0], x);
  box[1] = Math.min(box[1], y);
  box[2] = Math.max(box[2], x);
  box[3] = Math.max(box[3], y);
}

// ---------------------------------------------------------------------- the zones, measured once
const measured = new WeakMap();
function geometry(zones) {
  if (!measured.has(zones)) measured.set(zones, measure(zones));
  return measured.get(zones);
}

function measure({ ids, names, points, shapes, box: given, places: known }) {
  const n = ids.length, x = new Float64Array(n).fill(NaN), y = new Float64Array(n).fill(NaN), here = [], box = nowhere();
  for (let i = 0; i < n; i++) {
    if (!isPoint([points.x[i], points.y[i]])) continue;  // a zone that has no point is not drawn
    x[i] = points.x[i];
    y[i] = points.y[i];
    grow(box, x[i], y[i]);
    here.push(i);
  }
  const near = nearest(here, x, y), gaps = here.map((i) => near[i]).filter(Number.isFinite).sort((a, b) => a - b);
  const gap = gaps[gaps.length >> 1] || 1000;
  for (const i of here) if (near[i] === Infinity) near[i] = gap;
  const areas = shapes && new Array(n).fill(null), edges = new Map();
  for (const i of shapes ? here : []) {
    if (!shapes[i] || !shapes[i].length) continue;
    areas[i] = outline(shapes[i], edges);
    grow(box, areas[i].box[0], areas[i].box[1]);
    grow(box, areas[i].box[2], areas[i].box[3]);
  }
  const land = shapes && landOf(edges), all = here.length ? box : given || [-gap, -gap, gap, gap];
  return { x, y, here, near, gap, areas, land, box: all, places: known || places(here, x, y, names) };
}

// How far each zone is from its nearest neighbour, taken in the order of x, so that only the few beside it are looked at
function nearest(here, x, y) {
  const near = new Float64Array(x.length).fill(Infinity), order = [...here].sort((a, b) => x[a] - x[b]);
  order.forEach((i, at) => {
    for (const step of [-1, 1]) {
      for (let j = at + step; j >= 0 && j < order.length; j += step) {
        const dx = Math.abs(x[order[j]] - x[i]);
        if (dx >= near[i]) break;
        const d = Math.hypot(dx, y[order[j]] - y[i]);
        if (d > 0 && d < near[i]) near[i] = d;  // two zones at one point are not neighbours
      }
    }
  });
  return near;
}

// The area of a zone and its borders. A border between two zones is drawn once, by the first that has it.
// edges: those of all the zones so far, [x0, y0, x1, y1, how many have it], by the sum of their ends, which two share only if they are one
function outline(rings, edges) {
  const area = new Path2D(), borders = new Path2D(), box = nowhere();
  for (const ring of rings) {
    let down = false;  // whether the pen of the borders is at this point
    for (let j = 0; j < ring.length; j += 2) {
      const x = ring[j], y = ring[j + 1], next = (j + 2) % ring.length, toX = ring[next], toY = ring[next + 1];
      const key = pointKey(x + toX, y + toY), known = edges.get(key);
      if (j) area.lineTo(x, y);
      else area.moveTo(x, y);
      grow(box, x, y);
      if (known) known[4]++;
      else {
        edges.set(key, [x, y, toX, toY, 1]);
        if (!down) borders.moveTo(x, y);
        borders.lineTo(toX, toY);
      }
      down = !known;
    }
    area.closePath();
  }
  return { area, borders, box };
}
const pointKey = (x, y) => x * 1e7 + y;

// All the zones as one area: the edges that no two zones share, joined end to end. To fill it is five times as fast as to fill the zones
function landOf(edges) {
  const land = new Path2D(), at = new Map(), left = new Set([...edges.values()].filter((e) => e[4] % 2));
  const ends = (e) => [pointKey(e[0], e[1]), pointKey(e[2], e[3])];
  for (const e of left) for (const key of ends(e)) at.set(key, [...(at.get(key) || []), e]);
  for (const first of left) {
    let [x, y] = first;
    land.moveTo(x, y);
    for (let e = first; e; e = at.get(pointKey(x, y)).find((o) => left.has(o))) {
      left.delete(e);
      [x, y] = e[0] === x && e[1] === y ? [e[2], e[3]] : [e[0], e[1]];
      land.lineTo(x, y);
    }
  }
  return land;
}

// each name once, in the middle of its zones; those with the most zones first
function places(here, x, y, names) {
  const found = new Map();
  for (const i of here) {
    if (!names[i]) continue;
    if (!found.has(names[i])) found.set(names[i], { name: names[i], x: 0, y: 0, n: 0 });
    const place = found.get(names[i]);
    place.x += x[i];
    place.y += y[i];
    place.n++;
  }
  return [...found.values()].map((p) => ({ ...p, x: p.x / p.n, y: p.y / p.n })).sort((a, b) => b.n - a.n || (a.name < b.name ? -1 : 1));
}

// the names of places that a map on the earth has, where the zones are: the most prominent first
const placed = (names, { lon, lat, east, north }) => names.map((p) => ({ name: p.name, x: (lonAt(p.across) - lon) * east, y: (latAt(p.down) - lat) * north }));

// ---------------------------------------------------------------------- the view: {x, y (its middle), k (pixels in a unit), w, h}
const viewOf = (v) => [v.x, v.y, v.k, v.w, v.h].join();  // to tell one from another
const px = (v, x) => (x - v.x) * v.k + v.w / 2;
const py = (v, y) => (v.y - y) * v.k + v.h / 2;
const flat = (c, r) => c.setTransform(r, 0, 0, r, 0, 0);
const inUnits = (c, v, r) => c.setTransform(v.k * r, 0, 0, -v.k * r, (v.w / 2 - v.x * v.k) * r, (v.h / 2 + v.y * v.k) * r);

// The view that has these points in sight. Around points that are close together, or one, it shows the zones that are nearest
// least: how much of the map's unit it shows at the least
function fit(g, frame, v, pad, least) {
  const box = nowhere(), { left, top, right, bottom } = { ...PAD, ...pad };
  for (const p of frame || []) if (isPoint(p)) grow(box, p[0], p[1]);
  const [x0, y0, x1, y1] = box[0] <= box[2] ? box : g.box, x = (x0 + x1) / 2, y = (y0 + y1) / 2;
  least ??= 2 * reach(g, x, y);
  const room = (all, beside) => Math.max(Math.min(60, 0.75 * all), all - beside);
  const wide = room(v.w, left + right) / Math.max(x1 - x0, least), tall = room(v.h, top + bottom) / Math.max(y1 - y0, least);
  const k = Math.min(wide, tall, limits(g, v)[1]);
  return { x: x - (left - right) / 2 / k, y: y + (top - bottom) / 2 / k, k };
}

// how far the eighth nearest zone is
function reach(g, x, y) {
  const far = g.here.map((i) => Math.hypot(g.x[i] - x, g.y[i] - y)).sort((a, b) => a - b);
  return far[Math.min(8, far.length - 1)] || g.gap;
}

// from everything in a part of the window, to a few zones
function limits(g, v) {
  const [x0, y0, x1, y1] = g.box;
  return [0.4 * Math.min(v.w / Math.max(x1 - x0, g.gap), v.h / Math.max(y1 - y0, g.gap)), 500 / g.gap];
}

// a view that somebody asks for by hand, within the limits and never past the last zone
function bounded(g, v, to) {
  const [low, high] = limits(g, v), [x0, y0, x1, y1] = g.box;
  const k = clamp(to.k, Math.min(low, v.k), Math.max(high, v.k)), w = v.w / 2 / k, h = v.h / 2 / k;
  return { k, x: clamp(to.x, x0 - w, x1 + w), y: clamp(to.y, y0 - h, y1 + h) };
}

// the zones that are in sight
function inSight(g, v) {
  const w = v.w / 2 / v.k, h = v.h / 2 / v.k, window = [v.x - w, v.y - h, v.x + w, v.y + h];
  return g.here.filter((i) => meet(isArea(g, i) ? g.areas[i].box : square(g.x[i], g.y[i], size(g, v, i) / v.k), window));
}

const isArea = (g, i) => !!g.areas && !!g.areas[i];
// the circle of a zone without a shape: nearly half the way to its nearest neighbour
const size = (g, v, i) => Math.max(1.6, 0.45 * g.near[i] * v.k);

// the zone at a pixel, or -1: the one whose shape is there, or the nearest point within a few pixels of its circle
function zoneAt(g, v, atX, atY) {
  const x = (atX - v.w / 2) / v.k + v.x, y = v.y - (atY - v.h / 2) / v.k;
  const inside = ({ box, area }) => x >= box[0] && x <= box[2] && y >= box[1] && y <= box[3] && ruler.isPointInPath(area, x, y, "evenodd");
  const there = g.here.find((i) => isArea(g, i) && inside(g.areas[i]));
  if (there !== undefined) return there;
  let best = -1, least = Infinity;
  for (const i of g.here) {
    if (isArea(g, i)) continue;
    const d = Math.hypot(g.x[i] - x, g.y[i] - y) * v.k;
    if (d < least && d < size(g, v, i) + 5) [best, least] = [i, d];
  }
  return best;
}

// ---------------------------------------------------------------------- the ground
// small: the small map, which has room for the colours alone; plain: the land alone, under a network
// look: LIGHT or NIGHT
function drawZones(c, g, v, r, shade, look, small, plain) {
  const seen = inSight(g, v).map((i) => ({ i, fill: (shade && shade(i)) || null }));
  flat(c, r);
  c.fillStyle = g.areas ? look.away : look.plain;
  c.fillRect(0, 0, v.w + 1, v.h + 1);
  if (g.areas) drawAreas(c, g, v, r, seen.filter(({ i }) => isArea(g, i)), look, small, plain);
  if (plain) return;
  drawCircles(c, g, v, r, seen.filter(({ i }) => !isArea(g, i)), look, small);
}

// a dark map with nothing under it: the zones shine on the land of the quiet one, as they do with it
function lit(c, v, r) {
  c.save();
  flat(c, r);
  c.globalCompositeOperation = "screen";
  c.fillStyle = DARK_LAND;
  c.fillRect(0, 0, v.w + 1, v.h + 1);
  c.restore();
}

function drawAreas(c, g, v, r, seen, look, small, plain) {
  const count = new Map();
  for (const { fill } of seen) count.set(fill, (count.get(fill) || 0) + 1);
  const common = [...count].reduce((a, b) => b[1] > a[1] ? b : a, [null, 0])[0];
  inUnits(c, v, r);
  c.lineJoin = "bevel";
  c.lineWidth = 1 / (v.k * r);  // one pixel of the screen, which is drawn many times as fast as a wider line
  c.fillStyle = look.of(common) || look.land;
  c.fill(g.land, "evenodd");
  for (const { i, fill } of seen) {
    if (fill === common) continue;
    c.fillStyle = c.strokeStyle = look.of(fill) || look.land;
    c.fill(g.areas[i].area, "evenodd");
    if (small) c.stroke(g.areas[i].area);  // no line of the land between two zones of one colour
  }
  for (const { i, fill } of small || plain ? [] : seen) {
    c.strokeStyle = !fill || fill === WHITE ? look.border : look.seam;
    c.stroke(g.areas[i].borders);
  }
  flat(c, r);
}

// the lines between the zones once more, over a map that hides the pale ones
function drawBorders(c, g, v, r, look) {
  inUnits(c, v, r);
  c.lineWidth = Math.max(1, r) / (v.k * r);
  c.strokeStyle = look.over;
  for (const i of inSight(g, v)) if (isArea(g, i)) c.stroke(g.areas[i].borders);
  flat(c, r);
}

// The map once more in the zones of a dark colour, where its lines and names would be too dark to read: there they are light. With the
// colours of a zone turned into their opposites and back, what the map darkens in between becomes lighter. On a dark map these zones shine,
// and what its lines add in between makes them dark: there its land is taken off again, so that the zone keeps the colour of the key
function drawGroundOnDark(c, g, v, r, shade, look, globe, ground) {
  const dark = inSight(g, v).filter((i) => isArea(g, i) && isDark(shade(i))), all = new Path2D();
  if (!dark.length) return;
  for (const i of dark) all.addPath(g.areas[i].area);
  const without = (colour) => { flat(c, r); c.globalCompositeOperation = "difference"; c.fillStyle = colour; c.fillRect(0, 0, v.w + 1, v.h + 1); };
  c.save();
  inUnits(c, v, r);
  c.clip(all, "evenodd");
  for (const i of dark) {
    c.fillStyle = look.of(shade(i));
    c.fill(g.areas[i].area, "evenodd");
  }
  without("#fff");
  for (let twice = 0; twice < 2; twice++) {  // as it is pale, for the light zones
    drawGround(c, v, r, globe, ground, ground.dark ? "lighter" : "multiply");
    if (ground.dark) without(ground.land);
  }
  without("#fff");
  c.restore();
  inUnits(c, v, r);
  c.lineWidth = 1 / (v.k * r);
  c.strokeStyle = look.seam;
  for (const i of dark) c.stroke(g.areas[i].borders);
  flat(c, r);
}

// colour: "#rrggbb", or nothing
function isDark(colour) {
  if (!/^#[\da-f]{6}$/i.test(colour || "")) return false;
  const [red, green, blue] = [1, 3, 5].map((at) => (parseInt(colour.slice(at, at + 2), 16) / 255) ** 2.2);
  return 0.21 * red + 0.72 * green + 0.07 * blue < 0.18;
}

function drawCircles(c, g, v, r, seen, look, small) {
  c.lineWidth = 1 / r;
  c.strokeStyle = look.rim;
  for (const { i, fill } of seen) {  // one by one, which is faster than all of a colour at once
    circle(c, px(v, g.x[i]), py(v, g.y[i]), fill ? size(g, v, i) : Math.min(small ? SPECK : DOT, size(g, v, i)), look.of(fill) || look.spot);
    if (fill === WHITE && !small) c.stroke();
  }
}

function drawNames(c, names, shaded, look) {
  c.font = NAME_FONT;
  c.textAlign = "center";
  c.lineJoin = "round";
  c.lineWidth = shaded ? 4 : 3;
  c.strokeStyle = look.halo[+shaded];
  c.fillStyle = look.name[+shaded];
  for (const { name, x, y } of names) c.strokeText(name, x, y);
  for (const { name, x, y } of names) c.fillText(name, x, y);
}

// ---------------------------------------------------------------------- the ways of the paths
// A way is a line of points on the screen, [x0, y0, x1, y1, ...]. It runs `side` pixels beside the straight line, so that the paths
// between two places lie side by side; the bends at its ends are short, so that all the paths of a place meet in its marker
function lane(ax, ay, bx, by, wanted) {
  if (!wanted) return [ax, ay, bx, by];
  const all = Math.hypot(bx - ax, by - ay), dx = (bx - ax) / all, dy = (by - ay) / all;
  const side = clamp(wanted, -all / 6, all / 6), bend = Math.min(all / 2, 7 + 2 * Math.abs(side)), way = [];
  const put = (along, off) => way.push(ax + dx * along + dy * off, ay + dy * along - dx * off);
  for (let i = 0; i <= 6; i++) put(bend * i / 6, side * i / 6 * (2 - i / 6));
  for (let i = 6; i >= 0; i--) put(all - bend * i / 6, side * i / 6 * (2 - i / 6));
  return way;
}

// A way along these points of the screen, `side` pixels to its left but for its ends. Points that are nearly on each other are one
function along(points, side) {
  const far = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]), last = points[points.length - 1], kept = [points[0]];
  for (const p of points.slice(1, -1)) if (far(p, kept[kept.length - 1]) > 4 && far(p, last) > 4) kept.push(p);
  kept.push(last);
  const unit = (a, b) => { const d = far(a, b) || 1; return [(b[0] - a[0]) / d, (b[1] - a[1]) / d]; };
  return kept.flatMap(([x, y], i) => {
    if (!i || i === kept.length - 1) return [x, y];
    const u = unit(kept[i - 1], kept[i]), w = unit(kept[i], kept[i + 1]), dx = u[0] + w[0], dy = u[1] + w[1], all = dx * dx + dy * dy;
    if (all < 0.5) return [x + u[1] * side, y - u[0] * side];  // it nearly turns back: no long tip there
    return [x + 2 * dy / all * side, y - 2 * dx / all * side];
  });
}

// a way that ends where it began: a small loop beside the point
function loop(x, y, angle) {
  const way = [], [ax, ay, bx, by] = [angle - 0.55, angle + 0.55].flatMap((a) => [46 * Math.cos(a), 46 * Math.sin(a)]);
  for (let i = 0; i <= 16; i++) {
    const t = i / 16, a = 3 * t * (1 - t) ** 2, b = 3 * t * t * (1 - t);
    way.push(x + a * ax + b * bx, y + a * ay + b * by);
  }
  return way;
}

// the direction with the most room beside those that are taken, up to the left if it can
function freest(taken) {
  const between = (a, b) => Math.abs(Math.atan2(Math.sin(a - b), Math.cos(a - b)));
  let best = 0, most = -1;
  for (const eighths of [-3, -2, -1, 4, 3, 1, 2, 0]) {
    const angle = eighths * TURN / 8, room = Math.min(1, ...taken.map((t) => between(angle, t)));
    if (room > most + 0.01) [best, most] = [angle, room];
  }
  return best;
}

// The ways of the paths, by the keys of their items. homes: the marks of the homes; at: where a point is on the screen
function waysOf(paths, homes, at) {
  const ways = new Map(), loops = [], ends = [];  // ends: [x, y, the direction in which a way leaves]
  for (const { key, from, to, side, route } of paths) {
    const [ax, ay] = at(from), [bx, by] = at(to);
    if (ways.has(key)) continue;
    ways.set(key, null);
    if (route) {
      const way = along([from, ...route, to].map(at), side || 0), n = way.length;
      ways.set(key, way);
      ends.push([ax, ay, Math.atan2(way[3] - ay, way[2] - ax)], [bx, by, Math.atan2(way[n - 3] - by, way[n - 4] - bx)]);
      continue;
    }
    if (Math.hypot(bx - ax, by - ay) < 1) {
      loops.push([key, ax, ay]);
      continue;
    }
    ways.set(key, lane(ax, ay, bx, by, side || 0));
    ends.push([ax, ay, Math.atan2(by - ay, bx - ax)], [bx, by, Math.atan2(ay - by, ax - bx)]);
  }
  for (const home of homes) ends.push([home.x, home.y, TURN / 4]);  // people stand under a home
  for (const [key, x, y] of loops) {
    const angle = freest([0, ...ends.filter((e) => Math.hypot(e[0] - x, e[1] - y) < 2).map((e) => e[2])]);  // 0: a label likes to stand on the right
    ways.set(key, loop(x, y, angle));
    ends.push([x, y, angle]);
  }
  return ways;
}

function length(way) {
  let all = 0;
  for (let i = 2; i < way.length; i += 2) all += Math.hypot(way[i] - way[i - 2], way[i + 1] - way[i - 1]);
  return all;
}

// the first share of a way; its last two numbers are the point that is reached
function cut(way, share) {
  if (share >= 1) return way;
  let left = Math.max(0, share) * length(way);
  const out = [way[0], way[1]];
  for (let i = 2; i < way.length; i += 2) {
    const d = Math.hypot(way[i] - way[i - 2], way[i + 1] - way[i - 1]);
    if (d >= left) {
      const f = d ? left / d : 0;
      out.push(way[i - 2] + (way[i] - way[i - 2]) * f, way[i - 1] + (way[i + 1] - way[i - 1]) * f);
      break;
    }
    left -= d;
    out.push(way[i], way[i + 1]);
  }
  return out;
}

// how much of a path is behind a point on the screen, 0 to 1; -1 when the point is not on the straight line of the path
function shareOf(x, y, { from, to }, v) {
  const ax = px(v, from[0]), ay = py(v, from[1]), dx = px(v, to[0]) - ax, dy = py(v, to[1]) - ay, all = dx * dx + dy * dy;
  const share = all > 1 ? clamp(((x - ax) * dx + (y - ay) * dy) / all, 0, 1) : 0;
  return Math.hypot(ax + dx * share - x, ay + dy * share - y) > 1.5 ? -1 : share;
}

// how far a point is from a way
function off(way, x, y) {
  let least = Infinity;
  for (let i = 2; i < way.length; i += 2) {
    const ax = way[i - 2], ay = way[i - 1], dx = way[i] - ax, dy = way[i + 1] - ay;
    const t = clamp(((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy || 1), 0, 1);
    least = Math.min(least, Math.hypot(ax + dx * t - x, ay + dy * t - y));
  }
  return least;
}

// how often a line [x0, y0, x1, y1] crosses a way
function crossings([ax, ay, bx, by], way) {
  const across = (x0, y0, x1, y1, x, y) => (x1 - x0) * (y - y0) - (y1 - y0) * (x - x0);  // its sign: on which side of a line a point is
  let count = 0;
  for (let i = 2; i < way.length; i += 2) {
    const [x0, y0, x1, y1] = way.slice(i - 2, i + 2);
    if (across(ax, ay, bx, by, x0, y0) * across(ax, ay, bx, by, x1, y1) < 0 && across(x0, y0, x1, y1, ax, ay) * across(x0, y0, x1, y1, bx, by) < 0) count++;
  }
  return count;
}

// how many pixels of a way lie in a box
function inBox(way, box) {
  let all = 0;
  for (let i = 2; i < way.length; i += 2) {
    const ax = way[i - 2], ay = way[i - 1], dx = way[i] - ax, dy = way[i + 1] - ay;
    let from = 0, to = 1;
    for (let side = 0; side < 2; side++) {
      const d = side ? dy : dx, low = box[side] - (side ? ay : ax), high = box[side + 2] - (side ? ay : ax);
      if (d) {
        from = Math.max(from, Math.min(low / d, high / d));
        to = Math.min(to, Math.max(low / d, high / d));
      } else if (low > 0 || high < 0) to = -1;
    }
    if (to > from) all += (to - from) * Math.hypot(dx, dy);
  }
  return all;
}

// ---------------------------------------------------------------------- where the labels, discs and names go
const ruler = document.createElement("canvas").getContext("2d");
const widths = new Map();  // of the texts so far
function wide(text, font) {
  const key = `${font} ${text}`;
  if (!widths.has(key)) {
    if (widths.size > 5000) widths.clear();
    ruler.font = font;
    widths.set(key, ruler.measureText(text).width);
  }
  return widths.get(key);
}

// a text that is not wider than this
function short(text, font, most) {
  if (wide(text, font) <= most) return text;
  let end = text.length;
  while (end > 1 && wide(`${text.slice(0, end).trimEnd()}…`, font) > most) end--;
  return `${text.slice(0, end).trimEnd()}…`;
}

// The spots beside a point where a label can stand, [left, top, how much worse than the best]. The last ones are further away and get a
// line to the point
function spots(w, h, gap) {
  const out = [[gap, -h / 2, 0], [-gap - w, -h / 2, 1], [-w / 2, -gap - h, 2], [-w / 2, gap, 2]];
  for (const [top, worse] of [[-h / 2 - 7, 0.6], [-h / 2 + 7, 0.6], [-h - gap / 2, 2.5], [gap / 2, 2.5]]) {
    out.push([gap, top, worse], [-gap - w, top, worse + 0.7]);
  }
  for (const far of [1, 2, 3]) {
    const right = gap + 6 * far, left = -right - w, below = gap / 2 + far * (h + 4), above = -below - h, worse = 4 + 3 * far;
    out.push([right, above, worse], [right, below, worse], [left, above, worse + 0.5], [left, below, worse + 0.5]);
    out.push([-w / 2, above - gap / 2, worse], [-w / 2, below + gap / 2, worse]);
  }
  return out;
}

// What a label says and how big it is. between: where `more` begins
function sized(item, v) {
  const bold = item.main ? MAIN_FONT : BOLD_FONT, most = Math.min(300, v.w - 40);
  const text = short(String(item.text ?? ""), bold, item.more ? most * 0.6 : most), first = wide(text, bold);
  const more = item.more ? short(String(item.more), PLAIN_FONT, most - first) : "", between = 7 + first + (text && more ? 6 : 0);
  return { bold, text, more, between, w: Math.ceil(between + wide(more, PLAIN_FONT) + 7), h: item.main ? 25 : 22 };
}

// The labels of a scene that are in sight, each with the spots it can take, the best first.
// last: the spots of before by the names of the labels; stay: how much better another spot has to be
function labelled({ items, marks, paths, ways, v, last, stay }) {
  const lines = [...ways.values()], inside = (b) => b[0] >= 6 && b[1] >= 6 && b[2] <= v.w - 6 && b[3] <= v.h - 6;
  return items.map((item) => {
    const [x, y] = foot(item, paths, ways, v), text = sized(item, v), { w, h } = text, name = `${item.at} ${item.text}`;
    const mark = Math.max(0, ...marks.filter((m) => Math.hypot(m.x - x, m.y - y) < 2).map((m) => m.r));
    const tries = spots(w, h, Math.max(item.gap ?? 12, mark ? mark + 3 : 0)).map(([dx, dy, worse], spot) => {
      const left = Math.round(x + dx), top = Math.round(y + dy), box = [left, top, left + w, top + h];
      if (item.must && !inside(box)) {  // it has to be somewhere: moved into the window
        box[0] = clamp(left, 6, Math.max(6, v.w - 6 - w));
        box[1] = clamp(top, 6, Math.max(6, v.h - 6 - h));
        [box[2], box[3], worse] = [box[0] + w, box[1] + h, worse + 6];
      }
      const line = leader(x, y, mark, box);
      for (const way of lines) worse += 0.1 * inBox(way, box) + (line ? 1.5 * crossings(line, way) : 0);
      return { box, spot, line, worse: last && last.get(name) === spot ? worse - stay : worse };
    }).filter((t) => item.must || inside(t.box)).sort((a, b) => a.worse - b.worse);
    return { item, name, x, y, mark, text, tries, at: null };
  }).filter(({ x, y }) => x >= 0 && y >= 0 && x <= v.w && y <= v.h);
}

// The point of a label on the screen. One that says or does the same as a path that it is on belongs to that path, and stands at its lane
function foot(item, paths, ways, v) {
  const x = px(v, item.at[0]), y = py(v, item.at[1]);
  const own = paths.find((p) => ((p.go && p.go === item.go) || (p.says && p.says === item.says)) && shareOf(x, y, p, v) >= 0);
  return own ? cut(ways.get(own.key), shareOf(x, y, own, v)).slice(-2) : [x, y];
}

// the line from a marker of this size to its label, or null when the label is right beside it
function leader(x, y, mark, box) {
  if (outside(box, x, y) < mark + 14) return null;
  const toX = clamp(x, box[0] + 6, box[2] - 6), toY = clamp(y, box[1] + 6, box[3] - 6), start = mark / Math.hypot(toX - x, toY - y);
  return [x + (toX - x) * start, y + (toY - y) * start, toX, toY];
}

// Each label takes the best spot that is free; then those that found none, or a poor one, try again with the others in their places, and
// one that still has none may ask another to move. No label covers another or the line to it, and no two lines cross.
// taken: the boxes of the markers and of what lies over the map; held: the spots that the labels keep, by their names, but for one that
// is taken now, or null when all are placed anew
function placeLabels(labels, taken, held) {
  const rank = (l) => l.item.must ? 0 : l.item.main ? 1 : 2, order = [...labels].sort((a, b) => rank(a) - rank(b));
  const roomy = ([x0, y0, x1, y1]) => [x0 - 3, y0 - 3, x1 + 3, y1 + 3];
  const cross = (line, b) => !!line && (inBox(line, roomy(b.box)) > 0 || (!!b.line && crossings(line, b.line) > 0));
  const clash = (a, b) => meet(a.box, roomy(b.box)) || cross(a.line, b) || cross(b.line, a);
  for (const l of labels) {  // the spots that no marker is in the way of
    const foreign = taken.filter((b) => !meet(b, square(l.x, l.y, 1)));
    l.open = l.tries.filter((t) => !taken.some((b) => meet(b, roomy(t.box))) && !(t.line && foreign.some((b) => inBox(t.line, b))));
    l.at = held && (l.item.must ? l.tries : l.open).find((t) => t.spot === held.get(l.name)) || null;
    l.stays = !!l.at;
  }
  const inWay = (label, t) => labels.filter((l) => l !== label && l.at && clash(l.at, t));
  for (let round = 0, moved = true; moved && round < 4; round++) {
    moved = false;
    for (const label of order) {
      if (label.stays) continue;
      let at = label.open.find((t) => !inWay(label, t).length) || null;
      if (!at && round) at = makeRoom(label, inWay);
      if (!at && label.item.must) at = hidingLeast(label, [...taken, ...labels.filter((l) => l !== label && l.at).map((l) => l.at.box)]);
      moved = moved || at !== label.at;
      label.at = at;
    }
  }
  return labels.filter((l) => l.at);
}

// where a label that has to be somewhere hides the least of these boxes
function hidingLeast({ tries }, boxes) {
  const hidden = (t) => boxes.reduce((sum, b) => sum + overlap(b, t.box), 0) + 5 * t.worse;
  return tries.reduce((a, b) => hidden(b) < hidden(a) ? b : a);
}

// a spot where only one other label is in the way, which then goes to another spot; null when there is none
function makeRoom(label, inWay) {
  for (const t of label.open) {
    const [other, ...more] = inWay(label, t);
    if (!other || other.stays || more.length) continue;
    const was = other.at;
    label.at = t;
    other.at = other.open.find((o) => !inWay(other, o).length) || null;
    if (other.at) return t;
    [label.at, other.at] = [null, was];
  }
  return null;
}

// The discs with a number on the paths: in the middle, or as near to it as nothing else is. last: how far from it they were before
const STEPS = [0, 17, -17, 34, -34, 51, -51, 68, -68, 85, -85];  // pixels
function placeDiscs(paths, ways, taken, last) {
  const discs = new Map(), kept = (p) => last.has(p.key) ? 0 : 1;
  for (const path of [...paths].sort((a, b) => kept(a) - kept(b))) {  // those that have a spot keep it
    const { key } = path;
    if (!isNumbered(path) || discs.has(key)) continue;
    const way = ways.get(key), all = length(way), steps = STEPS.filter((s) => Math.abs(s) <= all / 2 - 22);
    if (steps.includes(last.get(key))) steps.unshift(last.get(key));
    for (const step of steps) {
      const share = 0.5 + step / all, [x, y] = cut(way, share).slice(-2), box = square(x, y, 8.5);
      if (taken.some((t) => meet(t, box))) continue;
      taken.push(box);
      discs.set(key, { x, y, share, step });
      break;
    }
  }
  return discs;
}

// The names of places, where nothing else is. said: those that a label says already
function placeNames(g, v, taken, ways, said) {
  const out = [], most = Math.ceil(v.w * v.h / ROOM), boxes = [...taken];
  for (const { name, x: atX, y: atY } of g.places) {
    if (said.has(name)) continue;
    const x = Math.round(px(v, atX)), y = Math.round(py(v, atY)), half = wide(name, NAME_FONT) / 2;
    if (x - half < 4 || y < 11 || x + half > v.w - 4 || y > v.h - 11) continue;
    const box = [x - half - 10, y - 12, x + half + 10, y + 12], close = [x - half - 5, y - 10, x + half + 5, y + 10];
    if (boxes.some((b) => meet(b, box)) || ways.some((way) => inBox(way, close))) continue;
    boxes.push(box);
    out.push({ name, x, y: y + 4 });
    if (out.length >= most) break;
  }
  return out;
}

// What stays as it is while a clock ticks: the ways, the discs on them, the labels and the names. It asks neither where people are nor
// how much of a path is drawn, so none of it moves with them.
// kept: the boxes over the map; last: the plan before, or null; flying: whether the view is on its way to the one that was made for.
// In one view the same labels keep their spots, whatever comes to lie over the map
function plan(items, v, g, kept, last, flying) {
  const of = (kind) => items.filter((i) => i.kind === kind && !i.passing), at = (p) => [px(v, p[0]), py(v, p[1])];
  const marksOf = (kind, r) => of(kind).map((i) => ({ kind, x: at(i.at)[0], y: at(i.at)[1], r: r(i) }));
  const homes = marksOf("home", () => HOME), marks = [...homes, ...marksOf("place", (i) => ringed(i) + 1)];
  const taken = [...kept, ...marks.map((m) => square(m.x, m.y, m.r))], people = of("person").length;
  const half = SEAT / 2 * Math.min(people, ROW) + 2, deep = HOME + 2 + SEAT * Math.ceil(people / ROW);
  if (people) for (const { x, y } of homes) taken.push([x - half, y, x + half, y + deep]);  // where people stand
  const paths = of("path"), ways = waysOf(paths, homes, at);
  const rings = of("ring").filter((i) => !isArea(g, i.zone) && isPoint([g.x[i.zone], g.y[i.zone]]))
    .map((i) => ({ x: px(v, g.x[i.zone]), y: py(v, g.y[i.zone]), r: ringSize(g, v, i) + 2 }));
  const view = viewOf(v), still = !!last && last.view === view, all = labelled({
    items: of("label"), marks: [...marks, ...rings.filter((m) => m.r < 26)],  // beside a small ring, but on a big one
    paths, ways, v, last: last && last.spots, stay: still || flying ? 9 : 2.5,
  }), asked = all.map((l) => [l.name, l.x, l.y, l.mark, l.text.w].join()).join("|"), labels = placeLabels(all, taken, still && last.asked === asked ? last.spots : null);
  for (const l of labels) taken.push(l.at.box);
  const discs = placeDiscs(paths, ways, taken, last ? last.steps : new Map()), said = new Set(labels.flatMap(({ item }) => [item.text, item.more]));
  return {
    view, asked, ways, labels, discs, seats: seatsOf(marks, labels),
    names: placeNames(g, v, [...taken, ...rings.map((m) => square(m.x, m.y, m.r))], [...ways.values()], said),
    spots: new Map(labels.map((l) => [l.name, l.at.spot])), steps: new Map([...discs].map(([key, d]) => [key, d.step])),
  };
}

// ---------------------------------------------------------------------- where people stand
// The places where people come together: under a home in rows, at another place over each other when its label is beside it
function seatsOf(marks, labels) {
  const seats = [];
  for (const { kind, x, y } of marks) {
    if (seats.some((s) => Math.hypot(s.x - x, s.y - y) < 1)) continue;  // homes come first
    const beside = labels.some((l) => Math.hypot(l.x - x, l.y - y) < 2 && (l.at.box[0] > x || l.at.box[2] < x));
    seats.push({ x, y, down: kind === "home" ? HOME + PERSON : 0, upright: kind !== "home" && beside });
  }
  return seats;
}

// Where somebody is on the screen: on the way of the path that is theirs, or else of one that is drawn just as far as they are.
// {x, y, path, or null for somebody who stays}
function riding({ at, n, colour, ride }, paths, plan, v) {
  const its = ride && paths.find((p) => p.trip === ride.trip && p.colour === colour);
  if (its) {
    const [wayX, wayY] = cut(plan.ways.get(its.key), ride.share).slice(-2);
    return { x: wayX, y: wayY, path: its };
  }
  const x = px(v, at[0]), y = py(v, at[1]), stays = plan.seats.some((s) => Math.hypot(s.x - x, s.y - y) < 0.5);
  let best = { x, y, path: null }, most = 0;
  for (const path of paths) {
    const upto = path.upto ?? 1, own = isNumbered(path) ? path.n === n : path.colour === colour, share = shareOf(x, y, path, v);
    const round = own && upto < 1 && Math.hypot(px(v, path.to[0]) - px(v, path.from[0]), py(v, path.to[1]) - py(v, path.from[1])) < 1;  // on a loop
    const fits = (own ? 2 : 0) + (round || (upto < 1 && Math.abs(upto - share) < 0.02) ? 1 : 0);
    if (share < 0 || !upto || fits <= most || (stays && fits < 3)) continue;  // who stays may be on another's line, or at the end of their own
    const [wayX, wayY] = cut(plan.ways.get(path.key), round ? upto : share).slice(-2);
    [best, most] = [{ x: wayX, y: wayY, path }, fits];
  }
  return best;
}

// The seat of somebody who stays there, or whose path begins or ends there. {seat, pull}: whoever comes to a place slides to the seat and
// whoever leaves slides out of it, so that nothing jumps, and pull is how much of that has been done, 0 to 1. Who only passes has no seat
function seatFor({ x, y, path }, seats, v) {
  const [a, b] = path ? [path.from, path.to].map((p) => ({ x: px(v, p[0]), y: py(v, p[1]) })) : [{ x, y }, { x, y }];
  const from = (s, p) => Math.hypot(s.x - p.x, s.y - p.y), all = from(a, b), near = all < 1 ? 26 : Math.min(26, all / 2);
  const seat = seats.find((s) => from(s, { x, y }) < near && (from(s, a) < 1 || from(s, b) < 1)), close = seat ? 1 - from(seat, { x, y }) / near : 0;
  return { seat, pull: close * close * (3 - 2 * close) };
}

// People, so that nobody hides behind another
function seated(people, paths, plan, v) {
  const discs = people.map((item) => {
    const at = riding(item, paths, plan, v);
    return { item, x: at.x, y: at.y, ...seatFor(at, plan.seats, v) };
  });
  for (const s of plan.seats) {
    const long = s.upright ? discs.length : ROW;
    let { x, y } = s;
    y += s.down;
    for (let first = 0; first < discs.length; first += long) {  // everyone has a row of their own, whoever else is there
      const row = discs.slice(first, first + long).filter((d) => d.seat === s), full = row.reduce((sum, d) => sum + d.pull, 0);
      let along = -full * SEAT / 2;
      for (const d of row) {
        along += d.pull * SEAT / 2;
        d.x += (x + (s.upright ? 0 : along) - d.x) * d.pull;
        d.y += (y + (s.upright ? along : 0) - d.y) * d.pull;
        along += d.pull * SEAT / 2;
      }
      y += Math.min(1, full) * SEAT;
    }
  }
  for (let round = 0; round < 12; round++) discs.forEach((a, i) => { for (const b of discs.slice(i + 1)) apart(a, b); });
  return discs;
}

// Moves two discs away from each other when one covers the other: all the way when both travel or both stay, not when one passes another
// who stays, nor in the rows of one place, which are in order. Those at one point go left and right, the first on the left
function apart(a, b) {
  const much = a.seat && a.seat === b.seat ? 1 - Math.max(a.pull, b.pull) : 1 - Math.abs(a.pull - b.pull);
  const lack = (SEAT - 1 - Math.hypot(b.x - a.x, b.y - a.y)) * much;
  if (lack <= 0) return;
  const dx = b.x - a.x + 3, dy = b.y - a.y, push = lack / 2 / (Math.hypot(dx, dy) || 1);
  a.x -= dx * push;
  a.y -= dy * push;
  b.x += dx * push;
  b.y += dy * push;
}

// ---------------------------------------------------------------------- drawing the items
function trace(c, way) {
  c.beginPath();
  c.moveTo(way[0], way[1]);
  for (let i = 2; i < way.length; i += 2) c.lineTo(way[i], way[i + 1]);
}

// How the line of a mode is drawn, on the map and on the timeline's line of How, which so says what the map's lines mean: walk is dots,
// bike dashes, transit a double line and anything else a solid one. width: that of a car's line. inner: the white inside a double line
export function lineOf(look, width = 4) {
  if (look === "walk") return { width: width * 0.8, dash: [0.01, width * 1.45], inner: 0 };
  if (look === "bike") return { width: width * 0.8, dash: [width * 1.8, width * 1.5], inner: 0 };
  if (look === "transit") return { width: width + 1.2, dash: [], inner: Math.max(1, width * 0.3) };
  return { width, dash: [], inner: 0 };
}

const thick = ({ look, width }) => lineOf(look, width).width;

function drawPath(c, way, item, tone) {
  const line = lineOf(item.look, item.width);
  trace(c, way);
  c.setLineDash(line.dash);
  c.lineWidth = line.width;
  c.strokeStyle = tone.of(item.colour) || tone.ink;
  c.stroke();
  c.setLineDash([]);
  if (!line.inner) return;
  c.lineWidth = line.inner;
  c.strokeStyle = tone.paper;
  c.stroke();
}

function circle(c, x, y, r, colour) {
  c.beginPath();
  c.arc(x, y, r, 0, TURN);
  c.fillStyle = colour;
  c.fill();
}

function disc(c, x, y, r, tone, colour, n, edge = 2) {
  circle(c, x, y, r + edge, tone.paper);
  circle(c, x, y, r, tone.of(colour) || tone.ink);
  if (n === undefined || n === null) return;
  c.font = `700 ${r * 1.24}px ${SANS}`;
  c.textAlign = "center";
  c.fillStyle = tone.paper;
  c.fillText(n, x, y + r * 0.45);
}

function house(c, x, y, tone) {
  disc(c, x, y, HOME - 2, tone);
  c.beginPath();
  for (const [dx, dy] of [[0, -6.5], [6.8, -0.3], [4.5, -0.3], [4.5, 5.3], [-4.5, 5.3], [-4.5, -0.3], [-6.8, -0.3]]) c.lineTo(x + dx, y + dy);
  c.closePath();
  c.fillStyle = tone.paper;
  c.fill();
}

// the rings of a place: 3.4 pixels from one to the next. Its size to the outside of the last
const ringed = ({ colours }) => 6.8 + 3.4 * (Math.max(1, (colours || []).length) - 1);

function drawPlace(c, x, y, item, tone) {
  const { colours } = item, outside = ringed(item);
  circle(c, x, y, outside + 1, tone.paper);
  c.lineWidth = 2.6;
  (colours && colours.length ? colours : [INK]).forEach((colour, j) => {
    c.beginPath();
    c.arc(x, y, 5.5 + 3.4 * j, 0, TURN);
    c.strokeStyle = tone.of(colour);
    c.stroke();
  });
}

// filled: whether the zone has a colour, and so a circle, or is a dot
const ringSize = (g, v, { zone, filled, width = 2.4 }) => Math.max(6, filled ? size(g, v, zone) + 1 : 0) + width / 2;

function drawRing(c, g, v, r, item, tone) {
  const { zone, colour, width = 2.4 } = item, shape = g.areas && g.areas[zone];
  if (!isPoint([g.x[zone], g.y[zone]])) return;
  if (shape) inUnits(c, v, r);
  for (const [w, stroke] of [[width + 3, tone.paper], [width, tone.of(colour) || tone.ink]]) {
    c.lineWidth = shape ? w / v.k : w;
    c.strokeStyle = stroke;
    if (shape) c.stroke(shape.area);
    else {
      c.beginPath();
      c.arc(px(v, g.x[zone]), py(v, g.y[zone]), ringSize(g, v, item) - width / 2, 0, TURN);
      c.stroke();
    }
  }
  flat(c, r);
}

// the line to a label that stands further away
function drawLeader(c, line, tone) {
  for (const [width, colour] of [[3, `${tone.paper}e6`], [1, tone.strong]]) {
    trace(c, line);
    c.lineWidth = width;
    c.strokeStyle = colour;
    c.stroke();
  }
}

// Firefox before 112 and Safari before 16 draw no round corners
const rounded = (c, x, y, w, h, r) => c.roundRect ? c.roundRect(x, y, w, h, r) : c.rect(x, y, w, h);

function drawLabel(c, { item, text: { bold, text, more, between, w, h }, at: { box: [x, y] } }, tone) {
  const line = item.edge ? 1.5 : 1, base = y + h / 2 + 4.3;
  c.beginPath();
  rounded(c, x + line / 2, y + line / 2, w - line, h - line, 6);
  c.fillStyle = `${tone.paper}f7`;
  c.fill();
  c.lineWidth = line;
  c.strokeStyle = tone.of(item.edge) || tone.edge;
  c.stroke();
  c.textAlign = "left";
  c.font = bold;
  c.fillStyle = tone.ink;
  c.fillText(text, x + 7, base);
  c.font = PLAIN_FONT;
  c.fillStyle = tone.quiet;
  c.fillText(more, x + between, base);
}

// Draws the items in their order. It answers what the pointer can meet: {labels: [{item, box}], people: [{item, x, y}], places: [{item, box}],
// ways: [{item, way}]}, the topmost last
function drawItems(c, items, plan, g, v, r, tone) {
  const of = (kind) => items.filter((i) => i.kind === kind), at = (i) => [px(v, i.at[0]), py(v, i.at[1])];
  flat(c, r);
  c.clearRect(0, 0, v.w + 1, v.h + 1);
  c.lineCap = "round";
  c.lineJoin = "round";
  for (const i of of("ring")) drawRing(c, g, v, r, i, tone);
  const paths = of("path"), ways = drawPaths(c, paths, plan, tone), places = of("place");
  for (const i of places) drawPlace(c, ...at(i), i, tone);
  for (const i of of("home")) house(c, ...at(i), tone);
  const now = new Map(of("label").map((i) => [i.key, i]));  // the plan may be older than what an item says or does
  const labels = plan.labels.map((l) => ({ ...l, item: now.get(l.item.key) || l.item }));
  for (const l of labels) if (l.at.line) drawLeader(c, l.at.line, tone);
  const people = seated(of("person"), paths, plan, v);
  for (const p of people) disc(c, p.x, p.y, PERSON - 2, tone, p.item.colour, p.item.n);
  for (const l of labels) drawLabel(c, l, tone);
  return { people, ways, labels: labels.map((l) => ({ item: l.item, box: l.at.box })), places: places.map((item) => ({ item, box: square(...at(item), ringed(item) + 3) })) };
}

// the paths, as far as each is drawn, and the numbers on them
function drawPaths(c, paths, plan, tone) {
  const ways = paths.filter((item) => (item.upto ?? 1) > 0).map((item) => ({ item, way: cut(plan.ways.get(item.key), item.upto ?? 1) }));
  c.strokeStyle = tone.paper;
  for (const { item, way } of ways) {  // the white edges first, so that paths side by side do not cut each other
    c.globalAlpha = 0.92 * (item.alpha ?? 1);
    c.lineWidth = thick(item) + 3;
    trace(c, way);
    c.stroke();
  }
  for (const { item, way } of ways) {
    c.globalAlpha = item.alpha ?? 1;
    drawPath(c, way, item, tone);
  }
  for (const { item } of ways) {
    const at = plan.discs.get(item.key);
    c.globalAlpha = item.alpha ?? 1;
    if (at && isNumbered(item) && at.share <= (item.upto ?? 1)) disc(c, at.x, at.y, 7, tone, item.colour, item.n, 1.3);
  }
  c.globalAlpha = 1;
  return ways;
}

// The item at a pixel, or null: a label first, then people, places and the nearest path. slack: the pixels that a finger may be off
function itemAt({ labels, people, places, ways }, x, y, slack = 0) {
  const closest = (list, far, reach) => {
    let best = null;
    for (const one of list.filter(({ item }) => item.says || item.go)) {
      const d = far(one);
      if (d <= reach) [best, reach] = [one.item, d];  // of two that are as near, the one on top
    }
    return best;
  };
  const near = ({ box }) => outside(box, x, y);
  return closest(labels, near, 0) || closest(people, (p) => Math.hypot(p.x - x, p.y - y), PERSON + slack)
    || closest([...places, ...labels], near, slack) || closest(ways, ({ way }) => off(way, x, y), 7 + slack);
}

// ---------------------------------------------------------------------- the scale
const MILE = 5280;
const METRES = [20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000, 100000, 200000, 500000];
const FEET = [100, 200, 500, 1000, ...[0.5, 1, 2, 5, 10, 20, 50, 100, 200].map((miles) => miles * MILE)];

// the longest round distance that is not wider than 110 pixels: [units, words]
function scaleOf(unit, k) {
  const feet = unit === "feet", steps = feet ? FEET : METRES, long = steps.findLast((s) => s * k <= 110) ?? steps[0];
  return [long, feet ? long < MILE / 2 ? `${long} ft` : `${long / MILE} mi` : long < 1000 ? `${long} m` : `${long / 1000} km`];
}

// ---------------------------------------------------------------------- the map while it is on the screen
// It answers {show(props), stop(), zoom(by), all()}
function start(box) {
  const [ground, top, tip, scale, over] = ["ground", "items", "tip", "scale", "over"].map((name) => box.querySelector(`.zm-${name}`));
  const gone = new AbortController();  // ends every listener
  const v = { x: 0, y: 0, k: 1, w: 0, h: 0 }, held = new Map();  // held: the pointers that are down, id to {from, at}
  let props = null, g = null, r = 1;  // r: pixels of the screen in one of the page
  let due = 0, whole = false;  // the frame that was asked for, and whether the ground is drawn too
  let flight = null, free = false;  // free: somebody moved the map by hand
  let planned = null, last = null, written = "", kept = null, hits = null;
  let named = null;  // the names of places that the ground brings, in place of those of the zones
  let pointer = null, shown = "", dragged = false, tapped = null, unclock = null;
  let asking = 0;  // the timer that asks for the map under the zones once the view rests

  // whether somebody moved the map, and so needs the button that shows it all
  function freed(is) {
    free = is;
    const button = box.querySelector(".zm-all");
    if (!is && button === document.activeElement) top.focus({ preventScroll: true });  // it goes away
    if (button.hidden === !is) return;
    button.hidden = !is;
    kept = null;
  }

  // ---------------- drawing
  function ask(ground) {
    whole = whole || ground;
    if (!due) due = requestAnimationFrame(draw);
  }

  function draw(now = performance.now()) {
    cancelAnimationFrame(due);
    due = 0;
    if (!g || !(v.w > 0 && v.h > 0)) return;
    const known = (i) => i.kind === "ring" ? { ...i, filled: !!props.shade && !!props.shade(i.zone) } : i;
    const items = ((props.scene && props.scene()) || []).filter(canShow).map((i) => { const item = known(i); return { ...item, key: keyOf(item) }; });
    kept = kept || covered();
    if (flight && !flight.from) {  // the labels go at once to where they will stand
      Object.assign(flight, { from: { ...v }, at: now });
      last = plan(items, { ...v, ...flight.to }, g, kept, flight.fresh ? null : last, false);
    }
    if (flight) step(now);
    const people = items.filter((i) => i.kind === "person").length;
    const key = [viewOf(v), kept.join(), people, ...new Set(items.filter((i) => !i.passing).map((i) => i.key + (i.n ?? "")))].join("|");
    if (!planned || planned.key !== key) {
      planned = { ...plan(items, v, g, kept, last, !!flight), key };
      if (!flight) last = planned;
    }
    const words = planned.names.map((n) => Object.values(n).join()).join("|");
    const night = props.dark ? NIGHT : LIGHT;
    if (whole || words !== written) {
      const c = ground.getContext("2d", { alpha: false });
      drawZones(c, g, v, r, props.shade, night, false, !!props.lines);
      const laid = under(night), named = laid && !props.ground.names;  // a map of pictures has names of its own
      if (props.dark && !laid) lit(c, v, r);
      if (props.lines) props.lines.draw(c, v, r, night.of);
      if (!named) drawNames(c, planned.names, !!props.shade || !!props.lines, night);
      drawScale();
      [whole, written] = [false, words];
    }
    hits = drawItems(top.getContext("2d"), items, planned, g, v, r, night);
    if (pointer) point();
    if (flight) ask(true);
  }

  // lay the map that was picked under the zones; whether there is any of it now
  function under(look) {
    clearTimeout(asking);
    const { ground: its, zones: { globe } } = props;
    if (!its || !globe) return false;
    const c = ground.getContext("2d", { alpha: false }), { some, missing } = drawGround(c, v, r, globe, its);
    if (missing.length) asking = setTimeout(() => fetchSquares(its, missing, (there) => came(its, there)), 120);
    if (some && !props.shade && !props.lines) drawBorders(c, g, v, r, look);
    if (some && props.shade) drawGroundOnDark(c, g, v, r, props.shade, look, globe, its);
    return some;
  }

  function came(its, there) {
    if (!g || props.ground !== its) return;  // the map is gone, or another was picked since
    props.onGround(there);
    if (!there) return;
    name();
    ask(true);
  }

  // the boxes over the map, where no label goes
  function covered() {
    const own = box.getBoundingClientRect(), out = scale.hidden ? [] : [[v.w - 136, v.h - 34, v.w, v.h]];
    for (const el of box.querySelectorAll(".zm-over > *, .zm-side > *, .zm-credit")) {
      const b = el.getBoundingClientRect();
      if (b.width) out.push([b.left - own.left - 4, b.top - own.top - 4, b.right - own.left + 4, b.bottom - own.top + 4].map(Math.round));
    }
    return out;
  }

  function drawScale() {
    if (scale.hidden) return;
    const [long, words] = scaleOf(props.zones.unit, v.k);
    scale.style.width = `${long * v.k}px`;
    scale.textContent = words;
  }

  function resize(entry) {
    const css = entry.contentBoxSize[0], exact = entry.devicePixelContentBoxSize && entry.devicePixelContentBoxSize[0];
    r = window.devicePixelRatio || 1;
    [v.w, v.h] = [css.inlineSize, css.blockSize];
    const known = exact && Math.abs(exact.inlineSize - v.w * r) < 2;  // a browser that plays another screen says the pixels of its own
    for (const canvas of [ground, top]) {
      canvas.width = known ? exact.inlineSize : Math.round(v.w * r);
      canvas.height = known ? exact.blockSize : Math.round(v.h * r);
    }
    if (g && !free) {
      land(goal());
      last = null;
    }
    [kept, whole] = [null, true];
    draw();  // at once: a canvas is empty when its size has changed
  }

  // ---------------- the view
  const goal = () => fit(g, props.frame, v, props.pad);
  const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
  const aim = () => ({ ...v, ...(flight ? flight.to : {}) });  // where the view is, or is going

  function land(to) {
    flight = null;
    Object.assign(v, to);
  }

  function fly(to, ms, fresh = false) {
    if (reduced()) {
      land(to);
      if (fresh) last = null;
    } else flight = { to, ms, fresh, from: null };
    ask(true);
  }

  function step(now) {
    const { from, to, at, ms } = flight, f = clamp((now - at) / ms, 0, 1), e = f < 0.5 ? 4 * f ** 3 : 1 - (2 - 2 * f) ** 3 / 2;
    if (f === 1) return land(to);
    const grown = to.k / from.k, k = from.k * grown ** e;
    const share = Math.abs(grown - 1) < 0.001 ? e : (1 - from.k / k) / (1 - 1 / grown);  // so that each point goes straight to its place
    Object.assign(v, { k, x: from.x + (to.x - from.x) * share, y: from.y + (to.y - from.y) * share });
  }

  // the view of `from` nearer or further by this, with the same point at the pixel
  function nearer(from, by, x = v.w / 2, y = v.h / 2) {
    const k = bounded(g, v, { ...from, k: from.k * by }).k, shift = 1 / from.k - 1 / k;
    return { k, x: from.x + (x - v.w / 2) * shift, y: from.y - (y - v.h / 2) * shift };
  }

  // moved by hand: at once, or in a short glide for a key or a button
  function move(to, ms = 0) {
    if (!g) return;
    freed(true);
    if (ms) return fly(bounded(g, v, to), ms);
    land(bounded(g, v, to));
    ask(true);
  }

  const zoom = (by) => g && move(nearer(aim(), by), 180);
  function all() {
    if (!g) return;
    freed(false);
    fly(goal(), 400, true);
  }

  // ---------------- the pointer
  const spot = (e) => { const b = top.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top]; };

  // the item at a pixel, or what the network has there
  const met = (x, y, slack) => itemAt(hits, x, y, slack) || (props.lines ? props.lines.at(v, x, y, slack) : null);

  // what is said at the pointer, and whether a click does something
  function point() {
    const [x, y] = pointer, item = met(x, y, 0), zone = !item && (props.onZone || props.zoneSays) ? zoneAt(g, v, x, y) : -1;
    const says = (item ? item.says : zone >= 0 && props.zoneSays && props.zoneSays(zone)) || "", state = `${x} ${y} ${says}`;
    top.classList.toggle("zm-hand", !!(item ? item.go : zone >= 0 && props.onZone));
    if (state === shown) return;
    shown = state;
    tip.hidden = !says;
    if (!says) return;
    tip.textContent = says;
    const w = tip.offsetWidth, h = tip.offsetHeight;
    tip.style.left = `${clamp(x + 12, 6, Math.max(6, v.w - w - 6))}px`;
    tip.style.top = `${y + 20 + h > v.h - 4 && y - h - 10 > 0 ? y - h - 10 : y + 20}px`;
  }

  function leave() {
    [pointer, shown] = [null, ""];
    tip.hidden = true;
    top.classList.remove("zm-hand");
  }

  function click(x, y, touch) {
    const item = met(x, y, touch ? 7 : 0), before = tapped;
    tapped = touch && !(item && item.go) ? { x, y, at: performance.now() } : null;
    if (tapped && before && tapped.at - before.at < 350 && Math.hypot(x - before.x, y - before.y) < 30) {  // twice, with one finger: nearer
      tapped = null;
      leave();
      return move(nearer(aim(), 2, x, y), 180);
    }
    if (item && item.go) return item.go();
    const zone = item || !props.onZone ? -1 : zoneAt(g, v, x, y);
    if (zone >= 0) return props.onZone(zone);
    if (!touch) return;
    pointer = [x, y];  // a finger does not hover: a tap says it
    point();
  }

  // one pointer drags the map, two zoom it as well: what is under them stays under them
  function grip() {
    const all = [...held.values()].map((p) => p.at), middle = (i) => all.reduce((sum, p) => sum + p[i], 0) / all.length, x = middle(0), y = middle(1);
    return { x, y, size: all.length > 1 ? Math.max(1, Math.hypot(all[0][0] - x, all[0][1] - y)) : 1 };
  }

  function drag(one, to) {
    if (!dragged && Math.hypot(to[0] - one.from[0], to[1] - one.from[1]) <= 4) return;  // a hand that shakes still clicks
    dragged = true;
    top.classList.add("zm-held");
    const was = grip();
    one.at = to;
    const is = grip(), moved = { ...v, x: v.x - (is.x - was.x) / v.k, y: v.y + (is.y - was.y) / v.k };
    move(nearer(moved, is.size / was.size, is.x, is.y));
  }

  function down(e) {
    if (e.button || !g) return;
    leave();
    dragged = held.size > 0;  // two fingers never click
    held.set(e.pointerId, { from: spot(e), at: spot(e) });
    top.setPointerCapture(e.pointerId);
  }

  function hover(e) {
    if (held.has(e.pointerId) && e.pointerType === "mouse" && !e.buttons) return up(e);  // let go where nobody told us, as in a menu
    if (held.has(e.pointerId)) return drag(held.get(e.pointerId), spot(e));
    pointer = spot(e);
    if (hits) point();
  }

  function up(e) {
    if (!held.delete(e.pointerId) || held.size) return;
    top.classList.remove("zm-held");
    const touch = e.pointerType === "touch";
    if (!touch) pointer = spot(e);
    if (!dragged && e.type === "pointerup" && hits) click(...spot(e), touch);
    ask(false);
  }

  function wheel(e) {
    e.preventDefault();
    const by = e.deltaY * [1, 18, 300][e.deltaMode] * (e.ctrlKey ? 0.01 : 0.0018);  // pixels, lines or pages; with ctrl it is a pinch on a touchpad
    if (g) move(nearer(v, Math.exp(clamp(-by, -0.7, 0.7)), ...spot(e)));
  }

  function key(e) {
    if (!g || e.ctrlKey || e.metaKey || e.altKey || over.contains(e.target)) return;
    const way = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[e.key], from = aim();
    if (way) move({ ...from, x: from.x + way[0] * 80 / from.k, y: from.y + way[1] * 80 / from.k }, 150);
    else if (e.key === "+" || e.key === "=") zoom(1.5);
    else if (e.key === "-" || e.key === "_") zoom(1 / 1.5);
    else if (e.key === "0") all();
    else return;
    e.preventDefault();
  }

  const on = (el, type, fn, options) => el.addEventListener(type, fn, { ...options, signal: gone.signal });
  on(top, "pointerdown", down);
  on(top, "pointermove", hover);
  for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) on(top, type, up);
  on(top, "pointerleave", (e) => { if (e.pointerType !== "touch") leave(); });
  on(top, "wheel", wheel, { passive: false });
  on(box, "keydown", key);
  on(document, "visibilitychange", () => { if (!document.hidden) { forgetLost(); ask(true); } });  // the canvas may be empty now (base-map.js)
  let pinch = 1;  // Safari on a Mac has events of its own for a pinch on the touchpad
  on(top, "gesturestart", (e) => { e.preventDefault(); pinch = 1; });
  on(top, "gesturechange", (e) => {
    e.preventDefault();
    if (g && !held.size) move(nearer(v, e.scale / pinch, ...spot(e)));
    pinch = e.scale;
  });

  // ---------------- its life
  const watch = new ResizeObserver((entries) => {
    const size = entries.find((e) => e.target === top);
    if (size) return resize(size);
    kept = null;  // what lies over the map has another size
    ask(false);
  });
  try {
    watch.observe(top, { box: "device-pixel-content-box" });  // the exact pixels, for sharp text
  } catch {
    watch.observe(top);  // Safari has no such box
  }
  watch.observe(over);

  // the places whose names are written: those of the map under the zones, which has more of them with each square, or else of the zones
  function name() {
    const names = props.ground && props.ground.names && props.zones.globe ? props.ground.names() : null;
    if (g && names === named) return;
    g = names ? { ...geometry(props.zones), places: placed(names, props.zones.globe) } : geometry(props.zones);
    [named, planned] = [names, null];
  }

  function show(next) {
    const was = props || {};
    [props, kept] = [next, null];
    if (was.zones !== props.zones) g = null;
    name();
    if (was.zones !== props.zones) {
      freed(free && !!props.stays && was.stays === props.stays);  // the same ground, its zones put together another way
      [last, planned] = [null, null];
      if (v.w && !free) land(goal());
    } else if (was.frameKey !== props.frameKey) all();
    if (was.clock !== props.clock) {
      if (unclock) unclock();
      unclock = props.clock ? props.clock.on(() => ask(false)) : null;
    }
    ask(was.zones !== props.zones || was.ground !== props.ground || was.dark !== props.dark || was.shadeKey !== props.shadeKey || was.lines !== props.lines || !was.shade !== !props.shade);
  }

  function stop() {
    gone.abort();
    watch.disconnect();
    cancelAnimationFrame(due);
    clearTimeout(asking);
    if (unclock) unclock();
    [g, due] = [null, 1];  // nothing is drawn any more
  }
  // fly to what has these points in sight; false while there is nothing to see
  function to(points) {
    if (!g || !v.w) return false;
    freed(true);
    fly(bounded(g, v, fit(g, points, v, props.pad, 2 * g.gap)), 900, true);
    return true;
  }
  // what the names of this map are of, for who looks a place up (map-places.js); null while there is nothing to see
  const known = () => !g || !v.w ? null : { g, zones: props.zones, lines: props.lines || null, ground: props.zones.globe && props.ground && props.ground.names ? props.ground.names().map((p) => ({ ...p, ...placed([p], props.zones.globe)[0] })) : [] };
  // gives what takes the map back to where it is now
  const stay = () => { const was = aim(), its = free; return () => { if (!g) return; if (!its) { all(); return; } freed(true); fly({ k: was.k, x: was.x, y: was.y }, 400, true); }; };
  return { show, stop, zoom, all, to, names: known, stay };
}

// What an item is to the plan: not where people are, nor how much of a path is drawn. Two paths with one key have one way, as when a
// screen draws a trip pale all the way, and over it as far as it got
function keyOf(i) {
  if (i.kind === "person") return "";
  if (i.kind === "path") return JSON.stringify([i.from, i.to, i.side, i.colour, i.says, i.route && [i.trip, i.route.length]]);
  return JSON.stringify([i.kind, i.at, i.zone, i.filled, i.text, i.more, i.main, i.must, i.gap, (i.colours || []).length]);
}

// ---------------------------------------------------------------------- the components
const ALL = { class: "zm-all", hidden: true };  // start() shows it once the map was moved
const icon = (d) => html`<svg viewBox="0 0 16 16" aria-hidden="true"><path d=${d} /></svg>`;

export const mapsHere = new Set();  // the maps on the page: {box, its: what start() answers}

export function ZoneMap(props) {
  const box = useRef(null), map = useRef(null), { credit, unit, why, globe, unplaced, larger } = props.zones;
  const [chosen, choose] = useGround(), choice = { ...chosen, kind: kindOf(chosen, globe, props.grounds) }, [lost, setLost] = useState(false), [told, tell] = useState(false);  // told: all the credits are shown. lost: the last picture of a map did not come
  const app = useDark(), { kind } = choice;
  const own = useMemo(() => wrong(choice.address) ? null : ownMap(choice), [choice.address, choice.credit, choice.pale]);
  const ground = kind === STREETS ? STREET_MAP : kind === OWN ? own : QUIET_MAPS[paintedAs(kind, app)] || null;
  const dark = ground && globe ? ground.dark : app;  // a map that lies there says it, else the app
  useEffect(() => setLost(false), [ground]);
  const without = kind === NONE ? "" : !globe ? `No map under the zones: ${unplaced || "they do not say where on the earth they are"}` :
    lost ? `No map under the zones: ${kind === STREETS ? "OpenStreetMap" : kind === OWN ? "its address" : "OpenFreeMap"} does not answer. Is there a connection to the internet?` : "";
  // The foot: whose map lies there, in one line, and what is missing. That a map does not come is said here to somebody who picked it, else
  // in the menu. OpenStreetMap and OpenMapTiles ask to be seen on the map; whose shapes the zones are, and who is only thanked, is behind a button
  const said = ground && globe ? ground.credits : [], minor = said.some(({ thanks }) => thanks) || said.length > 0 && !!credit;
  const links = (some) => some.map(({ text, href }, i) => html`${i ? " " : ""}${href ? html`<a href=${href} target="_blank" rel="noreferrer">${text}</a>` : text}`);
  const foot = [said.length ? null : credit, larger && `Shapes and colours are of a whole ${larger.said}, with all its zones at its middle`, why && why[0].toUpperCase() + why.slice(1), chosen.kind && without].filter(Boolean);
  useLayoutEffect(() => {
    const its = map.current = start(box.current), here = { box: box.current, its };
    mapsHere.add(here);
    return () => { mapsHere.delete(here); its.stop(); };
  }, []);
  useLayoutEffect(() => { map.current.show({ ...props, ground, dark, onGround: (came) => setLost(!came) }); });
  const button = (name, d, act, more) => html`<button type="button" ...${more} aria-label=${name} title=${name} onClick=${act}>${icon(d)}</button>`;
  return html`<div class=${dark ? "zm zm-dark" : "zm zm-light"} ref=${box}>
    <canvas class="zm-ground" aria-hidden="true"></canvas>
    <canvas class="zm-items" tabindex="0" role="application" aria-roledescription="map" aria-label=${props.says}></canvas>
    <div class="zm-over">${props.children}</div>
    <div class="zm-side" data-no-picture>
    <${GroundPicker} layers=${props.layers} choice=${choice} choose=${choose} globe=${globe} kinds=${props.grounds} why=${chosen.kind ? "" : without} />
    <div class="zm-zoom" role="group" aria-label="Zoom">
      ${button("Zoom in", "M8 3v10M3 8h10", () => map.current.zoom(1.5), { class: "zm-by" })}
      ${button("Zoom out", "M3 8h10", () => map.current.zoom(1 / 1.5), { class: "zm-by" })}
      ${button("Show it all", "M3 6V3h3M10 3h3v3M13 10v3h-3M6 13H3v-3", () => map.current.all(), ALL)}
    </div>
    ${props.tools}
    </div>
    <div class="zm-foot">
      ${foot.length || said.length ? html`<div class="zm-credit">${foot.map((line) => html`<div>${line}</div>`)}
        ${minor ? html`<div class="zm-thanks" hidden=${!told}>${credit ? html`<div>${credit}</div>` : null}${said.some(({ thanks }) => thanks) ? html`<div>Map: ${links(said.filter(({ thanks }) => thanks))}</div>` : null}</div>` : null}
        ${said.length ? html`<div>${links(said.filter(({ thanks }) => !thanks))}${minor ? html` <button type="button" aria-label="All credits" title="All credits" aria-expanded=${told ? "true" : "false"} onClick=${() => tell(!told)}>${icon("M8 1.8a6.2 6.2 0 1 0 0 12.4A6.2 6.2 0 0 0 8 1.8M8 7.2v4M8 4.5v.7")}</button>` : null}</div>` : null}</div>` : null}
      <span class="zm-scale" aria-hidden="true" hidden=${unit !== "metres" && unit !== "feet"}></span>
    </div>
    <div class="zm-tip" aria-hidden="true" hidden></div>
  </div>`;
}

// A small still map with the same zones and colours, and a ring at one of them
export function MiniMap({ zones, shade, frame, ring, width = 116, height = 74 }) {
  const own = useRef(null), drawn = useRef({}), [, again] = useState(0), dark = useDark(), tone = dark ? NIGHT : LIGHT;
  useEffect(() => {
    const back = () => { if (!document.hidden) { drawn.current = {}; again((n) => n + 1); } };  // the canvas may be empty now (base-map.js)
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, []);
  useLayoutEffect(() => {
    const canvas = own.current, r = window.devicePixelRatio || 1, g = geometry(zones), v = { w: width, h: height };
    Object.assign(v, fit(g, frame, v, { left: 7, top: 7, right: 7, bottom: 7 }));
    const picture = [Object.values(v), r, dark, ring, ...(shade ? zones.ids.map((_, i) => shade(i)) : [])].join();
    if (drawn.current.zones === zones && drawn.current.picture === picture) return;  // nothing has changed
    drawn.current = { zones, picture };
    canvas.width = Math.round(width * r);
    canvas.height = Math.round(height * r);
    const c = canvas.getContext("2d", { alpha: false });
    drawZones(c, g, v, r, shade, tone, true);
    if (dark) lit(c, v, r);
    if (ring === undefined || ring === null || !isPoint([g.x[ring], g.y[ring]])) return;
    for (const [w, stroke] of [[3.4, tone.paper], [1.8, tone.ink]]) {
      c.beginPath();
      c.arc(px(v, g.x[ring]), py(v, g.y[ring]), 4.5, 0, TURN);
      c.lineWidth = w;
      c.strokeStyle = stroke;
      c.stroke();
    }
  });
  return html`<canvas class="zm-mini" ref=${own} style=${{ width: `${width}px`, height: `${height}px` }} aria-hidden="true"></canvas>`;
}
