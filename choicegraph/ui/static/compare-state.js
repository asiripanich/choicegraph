// What the Compare screen shows, as it stands in the address: a link or a reload shows the same, and the back button undoes a
// click.
//
// #compare?base=base&runs=a,,b&f.households=income < 50000&anyway=b&view=values&order=moved&open=tour_mode_choice&row=nest:["TRANSIT"]
// #compare?base=base&show=could&open=tour_mode_choice&by=households.cars&likely=1&of=a
// what the people of one run (`of`; without it the base) could choose, beside what they chose (compare-could.js).
// #compare?base=base&runs=a&show=map&open=trip_mode_choice&pick=nest:["TRANSIT"]&at=households.home_zone_id&area=county&unit=percent
// where a run (`of`; without it the first that is beside the base) differs from the base (compare-map.js). area=zones: every zone.
// A run's place in runs is its colour, so one that is taken out leaves its place empty.
export const VIEWS = { change: "Change", values: "Values", table: "Table" };

const SHOWS = ["could", "map"];  // what the screen shows in place of what they chose

export function readHash(hash) {
  const p = new URLSearchParams(hash.replace(/^#compare\??/, ""));
  const filters = {};
  for (const [k, v] of p) if (k.startsWith("f.") && v.trim()) filters[k.slice(2)] = v;
  const names = (k) => (p.get(k) || "").split(",");
  return {
    base: p.get("base") || "", places: names("runs"), anyway: names("anyway").filter(Boolean), filters,
    view: VIEWS[p.get("view")] ? p.get("view") : "change", order: p.get("order") === "moved" ? "moved" : "run", open: p.get("open") || "", row: p.get("open") && p.get("row") || "",
    show: SHOWS.includes(p.get("show")) ? p.get("show") : "", of: p.get("of") || "", by: p.get("by") || "", likely: p.get("likely") === "1",
    pick: p.get("pick") || "", at: p.get("at") || "", area: p.get("area") || "", unit: p.get("unit") === "percent" ? "percent" : "",
  };
}

export function writeHash({ base = "", places = [], anyway = [], filters = {}, view = "change", order = "run", open = "", row = "", show = "", of = "", by = "", likely = false, pick = "", at = "", area = "", unit = "" }) {
  const p = new URLSearchParams();
  if (base) p.set("base", base);
  const last = places.reduce((n, r, i) => r ? i + 1 : n, 0);
  if (last) p.set("runs", places.slice(0, last).join(","));
  const some = anyway.filter((r) => places.includes(r));
  if (some.length) p.set("anyway", some.join(","));
  for (const [t, e] of Object.entries(filters)) p.set(`f.${t}`, e);
  if (view !== "change") p.set("view", view);
  if (order !== "run") p.set("order", order);
  if (open) p.set("open", open);
  if (open && row) p.set("row", row);
  if (show) p.set("show", show);
  if (show && of) p.set("of", of);
  const own = { could: { by, likely: likely ? "1" : "" }, map: { pick, at, area, unit } }[show] || {};
  for (const [k, v] of Object.entries(own)) if (v) p.set(k, v);
  const said = p.toString().replace(/%2C/g, ",").replace(/%27/g, "'");
  return `#compare${said ? `?${said}` : ""}`;
}

// the row of the open panel that shows every run behind it, as the address has it
export const rowId = (row, nest) => `${nest ? "nest:" : ""}${JSON.stringify(row.key)}`;
export const rowOf = (id) => ({ key: id.replace(/^nest:/, ""), nest: id.startsWith("nest:") });

// a run put in the first free place, or taken out of its own
const free = (places, taken) => { let i = 0; while (places[i] || taken.has(i)) i++; return i; };
export const put = (places, name, taken = new Set()) => { const at = free(places, taken); const out = [...places]; while (out.length < at) out.push(""); out[at] = name; return out; };
export const take = (places, name) => places.map((r) => r === name ? "" : r);

// The runs that a base is chosen from, those that say what the project is before the scenarios: a study can't be one, but its
// own run of the project as it is can.
export function bases(runs) {
  const rank = (r) => r.name === "base" ? 0 : r.study ? 2 : r.scenario ? 3 : 1;
  return runs.filter((r) => r.kind !== "study").sort((a, b) => rank(a) - rank(b));
}

// what most likely stands beside a run: those of scenarios on the same households and seeds, beside a scenario's the project's
// first, and beside a study's own run the study
export function likely(runs, base) {
  const same = runs.filter((r) => r !== base && !r.study && r.kind === base.kind && r.about === base.about);
  return [...runs.filter((r) => r.name === base.study), ...same.filter((r) => !r.scenario && base.scenario), ...same.filter((r) => r.scenario)].slice(0, 3);
}

// what to show first
export function start(runs) {
  const base = bases(runs)[0];
  return { base: base ? base.name : "", places: base ? likely(runs, base).map((r) => r.name) : [] };
}

// What stands beside a saved run when it is compared: a scenario beside the project as it is, and any other run as the base
// of those that most likely stand beside it. with: what it is compared with, in words. Seeds are compared as a whole:
// base/seed_1 is a part of base. null: nothing can stand beside it
export function beside(runs, name) {
  const run = runs.find((r) => r.name === name.split("/")[0]);
  const others = run ? likely(runs, run) : [];
  if (!others.length) return null;
  const base = run.scenario && bases(others).find((r) => !r.scenario);
  if (base) return { base: base.name, places: [run.name], with: called(base) };
  return { base: run.name, places: others.map((r) => r.name), with: others.length === 1 ? others[0].name : `${others.length} other runs` };
}

// what a run is called: that of a study is the project as it is, whatever its folder
const AS_IT_IS = "the project as it is";
export const called = (run) => run && run.study ? `${run.study} (${AS_IT_IS})` : run ? run.name : "";
export const calledShort = (run) => run && run.study ? "the base" : run ? run.name : "";  // where there is little room

// The columns of an answer with their colours: a run has the place it was picked in; the scenarios of a study, which come
// with it, the free places after that, and keep them.
const sticky = new Map();
export function withSlots(columns, places) {
  const taken = new Set(places.map((r, i) => r ? i : -1));
  // `own`: the column of a study that is its project as it is, which has a range and mostly no change
  const out = columns.map((c) => ({ ...c, slot: places.indexOf(c.name), own: c.kind === "study" && !c.scenario }))
    .map((c) => ({ ...c, label: c.own ? `${c.name}: ${AS_IT_IS}` : c.name }));
  for (const c of out) if (c.slot < 0 && sticky.has(c.name) && !taken.has(sticky.get(c.name))) { c.slot = sticky.get(c.name); taken.add(c.slot); }
  for (const c of out) if (c.slot < 0) { c.slot = 0; while (taken.has(c.slot)) c.slot++; taken.add(c.slot); sticky.set(c.name, c.slot); }
  return out;
}
