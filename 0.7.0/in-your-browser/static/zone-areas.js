// Zones put together into larger areas, for the map of zone-map.js: a county is drawn as one shape, or as one dot in its middle.
// Nothing here touches the page or the server.

const near = (x, y) => x * 1e7 + y;  // a point of the shapes, whose numbers are whole, as one number

// The edges of these rings that only one of them has, joined into rings again. A ring is [x, y, x, y, ...], and what two zones share
// is an edge of both, point by point
export function outlineOf(rings) {
  const edges = new Map();
  for (const ring of rings) {
    for (let j = 0; j < ring.length; j += 2) {
      const next = (j + 2) % ring.length, [x, y, toX, toY] = [ring[j], ring[j + 1], ring[next], ring[next + 1]];
      if (x === toX && y === toY) continue;
      const key = near(x + toX, y + toY), same = edges.get(key) || [];
      const at = same.findIndex((e) => e[0] === x && e[1] === y || e[0] === toX && e[1] === toY);
      if (at >= 0) same.splice(at, 1);
      else same.push([x, y, toX, toY]);
      edges.set(key, same);
    }
  }
  const left = new Set([...edges.values()].flat()), from = new Map();
  for (const e of left) for (const key of [near(e[0], e[1]), near(e[2], e[3])]) from.set(key, [...(from.get(key) || []), e]);
  const out = [];
  for (const start of left) {
    const ring = [];
    let [x, y] = start;
    for (let e = start; e; e = from.get(near(x, y)).find((o) => left.has(o))) {
      left.delete(e);
      ring.push(x, y);
      [x, y] = e[0] === x && e[1] === y ? [e[2], e[3]] : [e[0], e[1]];
    }
    out.push(ring);
  }
  return out;
}

// The zones of a map as areas: what zone-map.js takes for its zones, each area at the zone nearest its middle.
// of: for each zone the place of its area, -1 for none, which are put together as one more at the end; names: what each area is called
export function joined(zones, of, names) {
  const { points, shapes } = zones, some = of.includes(-1), all = some ? [...names, ""] : names;
  const its = all.map(() => []);
  of.forEach((area, i) => its[area < 0 ? all.length - 1 : area].push(i));
  const there = (i) => Number.isFinite(points.x[i]) && points.x[i] !== null && Number.isFinite(points.y[i]) && points.y[i] !== null;
  const middle = its.map((list) => {
    const known = list.filter(there), mean = (v) => known.reduce((sum, i) => sum + v[i], 0) / known.length, [x, y] = [mean(points.x), mean(points.y)];
    const far = (i) => Math.hypot(points.x[i] - x, points.y[i] - y);
    return known.length ? known.reduce((a, b) => far(b) < far(a) ? b : a) : -1;
  });
  return {
    ...zones, ids: all.map((_, k) => k), names: all,
    points: { x: middle.map((i) => i < 0 ? null : points.x[i]), y: middle.map((i) => i < 0 ? null : points.y[i]) },
    shapes: shapes && its.map((list) => { const rings = list.flatMap((i) => shapes[i] || []); return rings.length ? outlineOf(rings) : null; }),
  };
}

// The zones as a map can draw them: themselves, or, where the shapes are of larger zones (`larger` of /api/map), those, each called
// "TAZ 12" and with `larger` still there. at: the number of a zone -> its place on that map, of: the other way round, each place's zones
export function drawnOf(places) {
  const { larger, ids } = places;
  if (!larger) return { zones: places, at: new Map(ids.map((id, i) => [id, i])), of: null };
  const at = new Map(ids.map((id, i) => [id, larger.of[i]]).filter(([, k]) => k >= 0)), of = larger.ids.map(() => []);
  for (const [id, k] of at) of[k].push(id);
  return { zones: joined(places, larger.of, larger.ids.map((id) => `${larger.said} ${id}`)), at, of };
}

// whether areas can be drawn from the shapes there are: not when one cuts through a larger zone. area: as `of` of joined()
export function canJoin({ larger }, area) {
  const seen = new Map();
  return !larger || area.every((a, i) => { const k = larger.of[i]; if (k < 0) return true; if (!seen.has(k)) seen.set(k, a); return seen.get(k) === a; });
}
