// A network on a map: the roads, or the lines of transit, each as wide as what it carries. ZoneMap (zone-map.js) draws it on the ground, over
// the zones, and asks it what is at the pointer: its `lines`. This file knows nothing of runs or periods.
//
//     const its = network(nodes, from, to)                      the links once, whatever they carry
//     const lines = drawing(its, {look, marked, around, says, go})   one picture of them
//
// A link goes from one node to another, and is drawn to the right of its middle line, so that the two ways of a street lie side by side.
//
//     look(i)      {size, colour, over}, or null for a link that is not drawn. size: 0 to 1 for nothing to the most, a few may be over it;
//                  over: links with a higher one lie on those with a lower one
//     marked       the links with a dark edge: those that somebody picked. Beside several, as of a line, the others are pale
//     around       the links that a marked one is a piece of: they have an edge of the colour BAND
//     says(i)      what is said at the pointer
//     go(i)        a click

const CASING = "#17171c";
export const BAND = "#2fbfa7";  // like none of the colours of links
const LEAST = 0.4, MOST = 5;  // pixels: how wide a link is that carries nothing, and how much wider one that carries the most, with all in sight
const REACH = 6;  // pixels: how far beside a link the pointer still means it

const clamp = (value, low, high) => Math.max(low, Math.min(high, value));

// {n, ax, ay, bx, by (its ends), long (in the units of the nodes), box: [left, bottom, right, top]}
export function network(nodes, from, to) {
  const n = from.length, [ax, ay, bx, by, long] = [0, 0, 0, 0, 0].map(() => new Float64Array(n));
  const box = [Infinity, Infinity, -Infinity, -Infinity];
  for (let i = 0; i < n; i++) {
    [ax[i], ay[i], bx[i], by[i]] = [nodes.x[from[i]], nodes.y[from[i]], nodes.x[to[i]], nodes.y[to[i]]];
    long[i] = Math.hypot(bx[i] - ax[i], by[i] - ay[i]);
    box[0] = Math.min(box[0], ax[i], bx[i]);
    box[1] = Math.min(box[1], ay[i], by[i]);
    box[2] = Math.max(box[2], ax[i], bx[i]);
    box[3] = Math.max(box[3], ay[i], by[i]);
  }
  return { n, ax, ay, bx, by, long, box };
}

// how much wider the links are than with all of them in sight: they grow with the map, but not as fast
function growth({ box }, v) {
  const all = Math.min(v.w / Math.max(1, box[2] - box[0]), v.h / Math.max(1, box[3] - box[1]));
  return clamp((v.k / all) ** 0.55, 0.7, 3.2);
}

export function drawing(its, { look, marked = [], around = [], says, go }) {
  const wide = new Float64Array(its.n).fill(NaN), sets = new Map();  // sets: the links of one colour and about one width, which are drawn at once
  for (let i = 0; i < its.n; i++) {
    const seen = look(i);
    if (!seen) continue;
    wide[i] = LEAST + MOST * clamp(seen.size, 0, 1.4);
    const key = `${seen.over} ${Math.round(wide[i] * 4)} ${seen.colour}`;
    if (!sets.has(key)) sets.set(key, { over: seen.over, colour: seen.colour, wide: Math.round(wide[i] * 4) / 4 || 0.25, links: [] });
    sets.get(key).links.push(i);
  }
  const inOrder = [...sets.values()].sort((a, b) => a.over - b.over || a.wide - b.wide);
  const line = [0, 0, 0, 0];

  // puts the ends of a link on the screen into `line`; false: it is out of sight
  function place(i, v, w) {
    let x0 = (its.ax[i] - v.x) * v.k + v.w / 2, y0 = (v.y - its.ay[i]) * v.k + v.h / 2, x1 = (its.bx[i] - v.x) * v.k + v.w / 2, y1 = (v.y - its.by[i]) * v.k + v.h / 2;
    if (Math.max(x0, x1) < -20 || Math.min(x0, x1) > v.w + 20 || Math.max(y0, y1) < -20 || Math.min(y0, y1) > v.h + 20) return false;
    const all = Math.hypot(x1 - x0, y1 - y0) || 1, off = w / 2 + 0.25, dx = -(y1 - y0) / all * off, dy = (x1 - x0) / all * off;
    [line[0], line[1], line[2], line[3]] = [x0 + dx, y0 + dy, x1 + dx, y1 + dy];
    return true;
  }

  function stroke(c, v, links, width, colour, more) {
    const grown = growth(its, v);
    c.beginPath();
    for (const i of links) {
      if (!place(i, v, more === undefined ? width : wide[i] * grown)) continue;
      c.moveTo(line[0], line[1]);
      c.lineTo(line[2], line[3]);
    }
    c.lineWidth = width;
    c.strokeStyle = colour;
    c.stroke();
  }

  return {
    // of: what becomes of a colour (#rrggbb) on the ground that lies there; on a dark one light and dark change places
    draw(c, v, r, of = (colour) => colour) {
      const grown = growth(its, v), [shown, within] = [marked, around].map((links) => links.filter((i) => !Number.isNaN(wide[i])));
      c.setTransform(r, 0, 0, r, 0, 0);
      c.lineCap = "round";
      c.globalAlpha = shown.length > 1 ? 0.3 : 1;
      for (const set of inOrder) stroke(c, v, set.links, Math.max(0.5 / r, set.wide * grown), of(set.colour));
      c.globalAlpha = 1;
      for (const i of within) stroke(c, v, [i], wide[i] * grown + 5, of(BAND), 5);
      for (const i of within) stroke(c, v, [i], wide[i] * grown, of(look(i).colour));
      for (const [edge, colour] of [[7, "#ffffff"], [3.4, CASING]]) for (const i of shown) stroke(c, v, [i], wide[i] * grown + edge, of(colour), edge);
      for (const i of shown) stroke(c, v, [i], wide[i] * grown + 0.4, of(look(i).colour));
      c.lineCap = "butt";
    },
    // the nearest link at a pixel. slack: the pixels that a finger may be off
    at(v, x, y, slack) {
      const grown = growth(its, v);
      let best = -1, least = REACH + slack;
      for (let i = 0; i < its.n; i++) {
        if (Number.isNaN(wide[i]) || !place(i, v, wide[i] * grown)) continue;
        const dx = line[2] - line[0], dy = line[3] - line[1], t = clamp(((x - line[0]) * dx + (y - line[1]) * dy) / (dx * dx + dy * dy || 1), 0, 1);
        const d = Math.hypot(line[0] + t * dx - x, line[1] + t * dy - y) - wide[i] * grown / 2;  // under 0 on the link itself
        if (d < least) [best, least] = [i, d];
      }
      return best < 0 ? null : { says: says(best), go: () => go(best) };
    },
  };
}
