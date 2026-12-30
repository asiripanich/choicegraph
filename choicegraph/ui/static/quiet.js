// choicegraph's own quiet map, light and dark: land, water, woods and parks, roads and the names of places in a few pale colours, so that those
// of a result stay what their key says. The project keeps what there is to draw (core/diary/quiet.py), and the page paints it here, a square at a
// time, as a ground of ground.js. The names are not in the squares: zone-map.js puts them over the result, where there is room.
//
//     useQuiet(kind, box)     box: "west,south,east,north" of the zones; kind: LIGHT or DARK, or that of another map. It answers
//         {ground, credit, here, going, failed, can, get, stop}     ground: once it is here, else null; the rest as quiet_map.py says it
import { api } from "./common.js";
import { across, down, DARK, LIGHT } from "./ground.js";
import { useEffect, useMemo, useState } from "./vendor/preact-htm.js";

export const DARK_LAND = "#1b1d24";
const LOOKS = {
  [LIGHT]: { land: "#fafafb", green: "#eef3ec", water: "#dbe6ee", roads: ["#c9cbd4", "#d3d5dd", "#dfe0e6", "#e8e9ee"] },
  [DARK]: { land: DARK_LAND, green: "#1e2526", water: "#11161f", roads: ["#555a6a", "#474b59", "#383c48", "#2b2e38"] },
};
// of each class of roads, as core/diary/quiet.py has them: how wide beside the widest, and from which zoom on it is drawn
const WIDE = [1, 0.75, 0.5, 0.28], FROM = [0, 0, 10, 12], STREAMS_FROM = 12;
const WIDEST = [[7, 0.8], [9, 1.1], [11, 2], [13, 4.2], [14, 5], [16, 9], [18, 22]];  // zoom and pixels
const SIDE = 256, SHARP = 2, DEEPEST = 18;
const FINE = 100_000;  // parts of a degree in what the project keeps
const FADE = 0.12;  // of the region's shorter side
const CELLS = 48;  // the map is looked up by the cells of a grid, as many across as down
const SLICE = 12;  // milliseconds of painting, before the page has its turn
const ASK = 1000;  // milliseconds from one look at how it goes to the next

const CREDIT = "https://www.openstreetmap.org/copyright";

// ---------------------------------------------------------------------- what the project keeps
let kept = { made: "", map: null };  // the one that was read last

async function read(made, box) {
  if (kept.made !== made) kept = { made, map: opened(await api(`quiet/map?box=${box}`)) };
  return kept.map;
}

function opened({ box: [west, south, east, north], layers }) {
  const frame = [across(west), down(north), across(east), down(south)];  // left, top, right, bottom, of the world
  const at = (x, y) => [across(west + x / FINE), down(south + y / FINE)];
  const flat = (lines) => lines.map((line) => [line]);
  return {
    green: layer(layers.green, at, frame), water: layer(layers.water, at, frame), streams: layer(flat(layers.streams), at, frame),
    roads: layers.roads.map((lines) => layer(flat(lines), at, frame)),
    frame, names: layers.names.map(([name, rank, x, y]) => ({ name, rank, lon: west + x / FINE, lat: south + y / FINE })),
  };
}

// One layer: things that each have lines, [[x, y, step, step, ...], ...]. It answers those that are in a part of the world.
// {points, first (of each line), lines (of each thing, its first), box (four numbers of each thing), cells, frame}
function layer(things, at, frame) {
  const count = things.reduce((n, lines) => n + lines.reduce((m, line) => m + line.length, 0), 0);
  const points = new Float64Array(count), first = [0], lines = [0], box = new Float64Array(4 * things.length);
  const cells = Array.from({ length: CELLS * CELLS }, () => []);
  let p = 0;
  things.forEach((its, i) => {
    let [left, top, right, bottom] = [Infinity, Infinity, -Infinity, -Infinity];
    for (const line of its) {
      for (let j = 0, x = 0, y = 0; j < line.length; j += 2) {
        x += line[j];
        y += line[j + 1];
        const [wx, wy] = at(x, y);
        points[p++] = wx;
        points[p++] = wy;
        if (wx < left) left = wx;
        if (wx > right) right = wx;
        if (wy < top) top = wy;
        if (wy > bottom) bottom = wy;
      }
      first.push(p);
    }
    lines.push(first.length - 1);
    box.set([left, top, right, bottom], 4 * i);
    for (const cell of cellsOf(frame, left, top, right, bottom)) cells[cell].push(i);
  });
  return { points, first, lines, box, cells, frame };
}

function cellsOf([left, top, right, bottom], x0, y0, x1, y1) {
  const on = (at, from, to) => Math.max(0, Math.min(CELLS - 1, Math.floor((at - from) / (to - from) * CELLS))), out = [];
  for (let y = on(y0, top, bottom); y <= on(y1, top, bottom); y++) for (let x = on(x0, left, right); x <= on(x1, left, right); x++) out.push(y * CELLS + x);
  return out;
}

// the things of a layer in a part of the world, that are not smaller than `least`, in their order
function inside({ box, cells, frame }, [x0, y0, x1, y1], least) {
  const found = new Set();
  for (const cell of cellsOf(frame, x0, y0, x1, y1)) {
    for (const i of cells[cell]) {
      const [left, top, right, bottom] = box.subarray(4 * i, 4 * i + 4);
      if (left < x1 && right > x0 && top < y1 && bottom > y0 && Math.max(right - left, bottom - top) >= least) found.add(i);
    }
  }
  return [...found].sort((a, b) => a - b);
}

// ---------------------------------------------------------------------- the painting
function widest(z) {
  const at = WIDEST.findIndex(([from]) => from >= z);
  if (at < 1) return WIDEST[at < 0 ? WIDEST.length - 1 : 0][1];
  const [[z0, w0], [z1, w1]] = [WIDEST[at - 1], WIDEST[at]];
  return w0 * (w1 / w0) ** ((z - z0) / (z1 - z0));
}

function painted(map, look, z, x, y) {
  const canvas = document.createElement("canvas"), c = canvas.getContext("2d", { alpha: false }), n = 2 ** z, full = SIDE * SHARP;
  canvas.width = canvas.height = full;
  const edge = 12 / SIDE, part = [(x - edge) / n, (y - edge) / n, (x + 1 + edge) / n, (y + 1 + edge) / n], pixel = 1 / n / SIDE;
  const trace = ({ points, first, lines }, i, close) => {
    for (let line = lines[i]; line < lines[i + 1]; line++) {
      for (let p = first[line]; p < first[line + 1]; p += 2) {
        const px = (points[p] * n - x) * full, py = (points[p + 1] * n - y) * full;
        if (p === first[line]) c.moveTo(px, py);
        else c.lineTo(px, py);
      }
      if (close) c.closePath();
    }
  };
  c.fillStyle = look.land;
  c.fillRect(0, 0, full, full);
  for (const [layer, colour] of [[map.green, look.green], [map.water, look.water]]) {
    c.fillStyle = colour;
    for (const i of inside(layer, part, 1.5 * pixel)) {  // one by one, as a wood may lie in a park
      c.beginPath();
      trace(layer, i, true);
      c.fill("evenodd");
    }
  }
  c.lineJoin = c.lineCap = "round";
  const stroke = (layer, colour, wide) => {
    c.beginPath();
    for (const i of inside(layer, part, 0.5 * pixel)) trace(layer, i);
    c.strokeStyle = colour;
    c.lineWidth = wide * SHARP;
    c.stroke();
  };
  if (z >= STREAMS_FROM) stroke(map.streams, look.water, 0.18 * widest(z));
  for (let k = 3; k >= 0; k--) if (z >= FROM[k]) stroke(map.roads[k], look.roads[k], WIDE[k] * widest(z));
  fade(c, map.frame, look.land, (at) => (at * n - x) * full, (at) => (at * n - y) * full, full);
  return canvas;
}

// Towards the edges of the region all of it goes over into land, so that no sea ends at a straight line
function fade(c, [left, top, right, bottom], land, px, py, full) {
  const deep = FADE * Math.min(right - left, bottom - top), clear = `${land}00`;
  for (const [x0, y0, x1, y1] of [[left, 0, left + deep, 0], [right, 0, right - deep, 0], [0, top, 0, top + deep], [0, bottom, 0, bottom - deep]]) {
    const upright = y0 === y1, ends = upright ? [px(x0), 0, px(x1), 0] : [0, py(y0), 0, py(y1)], [from, to] = upright ? [ends[0], ends[2]] : [ends[1], ends[3]];
    if (from < to ? to <= 0 : to >= full) continue;  // all of this square is further in
    const over = c.createLinearGradient(...ends);
    over.addColorStop(0, land);
    over.addColorStop(1, clear);
    c.fillStyle = over;
    c.fillRect(0, 0, full, full);
  }
}

// what is still to paint, in the order it was asked for
const queue = [];
function work() {
  const until = performance.now() + SLICE;
  while (queue.length && performance.now() < until) queue.shift()();
  if (queue.length) setTimeout(work);
}

function groundOf(map, kind, made, credit) {
  const make = (z, x, y, done) => {
    queue.push(() => done(painted(map, LOOKS[kind], z, x, y)));
    if (queue.length === 1) setTimeout(work);
  };
  return { id: `${kind} ${made}`, dark: kind === DARK, land: LOOKS[kind].land, deepest: DEEPEST, large: true, credit: { text: credit, href: CREDIT }, names: map.names, make };
}

// ---------------------------------------------------------------------- the one of the region that is in sight
export function useQuiet(kind, box) {
  const wanted = !!box && (kind === LIGHT || kind === DARK);
  const [state, setState] = useState(null), [map, setMap] = useState(null);  // map: {made, map}
  const [asked, again] = useState(0);
  useEffect(() => {
    if (!wanted) return;
    let over = false, timer = 0;
    const look = async () => {
      try {
        const is = await api(`quiet?box=${box}`);
        if (over) return;
        if (is.here) {
          const its = { made: is.here.made, map: await read(is.here.made, box) };
          if (over) return;
          setMap(its);
        } else setMap(null);
        setState(is);
        if (is.going) timer = setTimeout(look, ASK);
      } catch (e) {
        if (!over) setState({ here: null, going: null, failed: e.message, can: true });
      }
    };
    look();
    return () => { over = true; clearTimeout(timer); };
  }, [wanted, box, asked]);
  const send = async (more) => {
    try {
      setState(await api("quiet", { box, ...more }));
    } catch (e) {
      setState((is) => ({ ...is, going: null, failed: e.message }));
      return;
    }
    again((n) => n + 1);
  };
  const ground = useMemo(() => wanted && map && state && state.here ? groundOf(map.map, kind, map.made, state.here.credit) : null, [wanted, kind, map, state && state.here && state.here.credit]);
  return { ...(wanted && state ? state : { here: null, going: null, failed: "", can: true }), asking: wanted && !state, ground, get: () => send({}), stop: () => send({ stop: true }) };
}
