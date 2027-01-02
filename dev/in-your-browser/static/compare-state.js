// What the Results screen shows, as it stands in the address: a link or a reload shows the same, and the back button undoes a
// click.
//
// #results?base=base&runs=a,,b&f.households=income < 50000&anyway=b&view=values&order=moved&open=tour_mode_choice&row=nest:["TRANSIT"]
// Each run stands beside that of the scenario that it starts from, or the one that it was told to start from (run --base), where that is ticked
// too, and else beside the base (`ownBases`). all=1: all of them beside the base, which a person picked for all.
// #results?base=base&show=could&open=tour_mode_choice&by=households.cars&likely=5&of=a
// what the people of one run (`of`; without it the base) could choose, beside what they chose (compare-could.js).
// #results?base=base&runs=a&show=map&open=trip_mode_choice&pick=nest:["TRANSIT"]&at=households.home_zone_id&area=county&unit=percent
// where a run (`of`; without it the first that is beside the base) differs from the base (compare-map.js). area=zones: every zone.
// #results?base=base&runs=a&show=parts&of=a&open=trip_mode_choice&pick=nest:["TRANSIT"]
// what each part of the scenario of a run (`of`; without it the first of a scenario) did to one number (compare-parts.js).
// #results?base=base&runs=a&show=shadow&open=workplace_location
// whether the shadow prices of a model settled in each run, and how near each zone came to its target (compare-shadow.js).
// #results?base=base&runs=a&show=gains&of=a&by=households.income  (on=map&area=county: by where they live)
// what a run (`of`; without it the first that is beside the base) is worth a day to the people of the base (compare-gains.js).
// #results?base=base&runs=a&show=roads&of=a&what=transit&see=change&time=AM&pick=link:8112  (live=1: where the people on it live, by area=)
// the network with what a run (`of`) carries, or how that differs from the base (compare-roads.js). time=all: the whole day.
// #results?base=base&show=roads&see=who&who=income:1&time=AM
// the same network with where one group of people is: a split of the trips and its value.
// #results?base=base&open=workplace_location&d.workplace_location=0,100,10
// the distances to the chosen zone in even bands: from, maximum and step (compare-bands.js).
// A run's place in runs is its colour, so one that is taken out leaves its place empty.
export const VIEWS = { change: "Change", values: "Values", table: "Table" };

// What the screen shows of the runs that are ticked, by the address's `show`; it names none till one is picked: then it is the report of a
// calibration that is looked at alone, and else `chose`. TABS: how one choice model or summary (`open`) is looked at; without one, `chose` is
// the overview of them all. WHOLE: what is of the whole run
export const LEASTS = [1, 5, 10, 20];  // percent: the lowest probabilities that can be picked (choice_sets.LEASTS)
export const TABS = { chose: "Choices", could: "Alternatives", map: "Map", parts: "Effect of each change", shadow: "Shadow pricing" };
export const WHOLE = { validation: "Validation", calibration: "Calibration", roads: "Roads", transit: "Transit", gains: "Who gains", how: "Run details" };
const LOOKS = [...Object.keys(TABS), "validation", "calibration", "roads", "gains", "how"];

// The bands of distances that a person starts with, and the most of them; what is wrong with three numbers, "" for nothing: the server has
// the same rules (core/result_tables/distance_bands.py)
export const EVEN = [0, 50, 5];
const MOST = 50;
export function bandsWrong(three) {
  const [from, to, step] = three;
  if (three.length !== 3 || !three.every(Number.isFinite)) return "Type a number in each box.";
  return from < 0 ? "From can't be below 0." : to <= from ? "The maximum must be above From." : step <= 0 ? "The step must be above 0."
    : (to - from) / step > MOST + 1e-9 ? `That makes more than ${MOST} bands. Take a larger step or a lower maximum.` : "";
}

export function readHash(hash) {
  const p = new URLSearchParams(hash.replace(/^#results\??/, ""));
  const filters = {};
  for (const [k, v] of p) if (k.startsWith("f.") && v.trim()) filters[k.slice(2)] = v;
  const bands = {};
  for (const [k, v] of p) { const three = v.split(",").map((x) => x.trim() === "" ? NaN : Number(x)); if (k.startsWith("d.") && !bandsWrong(three)) bands[k.slice(2)] = three; }
  const names = (k) => (p.get(k) || "").split(",");
  return {
    base: p.get("base") || "", all: p.get("all") === "1", places: names("runs"), anyway: names("anyway").filter(Boolean), filters, bands,
    view: VIEWS[p.get("view")] ? p.get("view") : "change", order: p.get("order") === "moved" ? "moved" : "run", open: p.get("open") || "", row: p.get("open") && p.get("row") || "",
    look: LOOKS.includes(p.get("show")) ? p.get("show") : "", none: p.get("none") === "1", by: p.get("by") || "", likely: LEASTS.includes(Number(p.get("likely"))) ? Number(p.get("likely")) : 0, of: p.get("of") || "",
    on: p.get("on") === "map" ? "map" : "", pick: p.get("pick") || "", at: p.get("at") || "", area: p.get("area") || "", unit: p.get("unit") === "percent" ? "percent" : "",
    maps: names("maps").filter(Boolean), measure: p.get("measure") || "", what: p.get("what") === "transit" ? "transit" : "", see: ["change", "who"].includes(p.get("see")) ? p.get("see") : "", who: p.get("who") || "", live: p.get("live") === "1" ? "1" : "", time: p.get("time") || "",
  };
}

export function writeHash({ base = "", all = false, places = [], anyway = [], filters = {}, bands = {}, view = "change", order = "run", open = "", row = "", look = "", none = false, by = "", likely = 0, of = "", on = "", pick = "", at = "", area = "", unit = "", what = "", see = "", who = "", time = "", live = "", maps = [], measure = "" }) {
  const p = new URLSearchParams();
  if (base) p.set("base", base);
  const last = places.reduce((n, r, i) => r ? i + 1 : n, 0);
  if (last) p.set("runs", places.slice(0, last).join(","));
  if (last && all) p.set("all", "1");
  const some = anyway.filter((r) => places.includes(r));
  if (some.length) p.set("anyway", some.join(","));
  for (const [t, e] of Object.entries(filters)) p.set(`f.${t}`, e);
  for (const [name, three] of Object.entries(bands)) p.set(`d.${name}`, three.join(","));
  if (view !== "change") p.set("view", view);
  if (order !== "run") p.set("order", order);
  if (open) p.set("open", open);
  if (open && row) p.set("row", row);
  if (none) p.set("none", "1");
  if (look) p.set("show", look);
  const own = { validation: { maps: maps.join(","), measure }, could: { of, by, likely: likely || "" }, map: { of, pick, at, area, unit }, parts: { of, pick }, gains: { of, on, by: on ? "" : by, area: on ? area : "" }, roads: { of, what, see, who: see === "who" || live ? who : "", time, pick, live: pick ? live : "", area: live ? area : "" } }[look] || {};
  for (const [k, v] of Object.entries(own)) if (v) p.set(k, v);
  const said = p.toString().replace(/%2C/g, ",").replace(/%27/g, "'");
  return `#results${said ? `?${said}` : ""}`;
}

// the row of the open panel that shows every run behind it, as the address has it
export const rowId = (row, nest) => `${nest ? "nest:" : ""}${JSON.stringify(row.key)}`;
export const rowOf = (id) => ({ key: id.replace(/^nest:/, ""), nest: id.startsWith("nest:") });

// a run put in the first free place, or taken out of its own
const free = (places, taken) => { let i = 0; while (places[i] || taken.has(i)) i++; return i; };
export const put = (places, name, taken = new Set()) => { const at = free(places, taken); const out = [...places]; while (out.length < at) out.push(""); out[at] = name; return out; };
export const take = (places, name) => places.map((r) => r === name ? "" : r);

// The runs that a base is chosen from, those that say what the project is before the scenarios, and of these a scenario before those that
// start from it: a study can't be one, but its own run of the project as it is can.
export function bases(runs) {
  const rank = (r) => r.name === "base" ? 0 : r.study ? 2 : r.scenario ? 3 + r.extends.length : 1;
  return runs.filter((r) => r.kind !== "study").sort((a, b) => rank(a) - rank(b));
}

// Among these runs the one that a run was told to start from, else that of the nearest scenario that it starts from; of several of that one the
// run of as many households and seeds
function above(run, among) {
  const told = among.find((r) => r !== run && r.name === run.base_run);
  if (told) return told;
  const near = (r) => (r.kind === run.kind && r.about === run.about ? 0 : 2) + (r.name === r.scenario ? 0 : 1);
  return run.extends.map((s) => among.filter((r) => r !== run && r.kind !== "study" && r.scenario === s).sort((a, b) => near(a) - near(b))[0]).find(Boolean);
}
const isTicked = ({ base, places }) => (r) => r.name === base || places.includes(r.name);

// what some of the ticked runs stand beside instead of the base, {run: that one}: the one that they start from, where that is ticked too
export function ownBases(runs, state) {
  const out = {}, ticked = state.all ? [] : runs.filter(isTicked(state));
  for (const run of ticked) {
    const its = run.name === state.base ? null : above(run, ticked);
    if (its && its.name !== state.base) out[run.name] = its.name;
  }
  return out;
}

// the runs that say more once they are ticked too, {that one: the ticked runs that start from it}
export function toTick(runs, state) {
  const out = {}, ticked = state.all ? [] : runs.filter(isTicked(state));
  for (const run of ticked) {
    const its = run.name === state.base ? null : above(run, runs);
    if (its && !isTicked(state)(its) && !above(run, ticked)) (out[its.name] = out[its.name] || []).push(run.name);
  }
  return out;
}

// whether each of these runs, {run: what it stands beside}, does stand beside what it starts from: the project as it is, a scenario, or the run
// that it was told to
export const eachItsOwn = (runs, beside) => Object.entries(beside).every(([name, base]) => {
  const [run, other] = [name, base].map((n) => runs.find((r) => r.name === n));
  return run && other && (run.base_run ? base === run.base_run : (other.scenario || "") === (run.extends[0] || ""));
});

// what most likely stands beside a run: those of scenarios on the same households and seeds, beside a scenario's the project's
// first, and beside a study's own run the study
export function likely(runs, base) {
  const same = runs.filter((r) => r !== base && !r.study && r.kind === base.kind && r.about === base.about);
  return [...runs.filter((r) => r.name === base.study), ...same.filter((r) => !r.scenario && base.scenario), ...same.filter((r) => r.scenario)].slice(0, 3);
}

// what to show first: the project as it is beside one other run, which a click takes away
export function start(runs) {
  const base = bases(runs)[0];
  return { base: base ? base.name : "", places: base ? likely(runs, base).slice(0, 1).map((r) => r.name) : [] };
}

// Whose numbers a click on a name shows: that run's. A study is many runs, so it stands beside its own run of the project as it is.
export function alone(runs, name) {
  const run = runs.find((r) => r.name === name);
  if (!run || run.kind !== "study") return { base: name, places: [] };
  const own = runs.find((r) => r.study === name) || bases(runs)[0];
  return { base: own ? own.name : "", places: [name] };
}

// What stands beside what once the box of a run is clicked. The base is a run that is ticked, or the own run of a study that is:
// the project as it is, if it is among them, whichever was ticked first, or what the others start from; or the one that was picked for all.
export function tick(runs, { base, places, all }, name, taken) {
  const named = (n) => runs.find((r) => r.name === n);
  const now = named(base);
  if (name !== base && !places.includes(name)) {
    if (!now) return alone(runs, name);  // none was ticked, or one that nothing can stand beside
    const before = bases([now, named(name)])[0].name === name;
    if (before && now.study) return { base: name, places };
    return before && !all ? { base: name, places: put(places, base, taken) } : { base, places: put(places, name, taken) };
  }
  const left = take(places, name);
  if (name !== base && !(now && now.study && !left.includes(now.study))) return { base, places: left };
  const rest = runs.filter((r) => left.includes(r.name));
  const next = bases(rest)[0];
  if (next) return { base: next.name, places: take(left, next.name) };
  return rest.length ? { base: alone(runs, rest[0].name).base, places: left } : { base: "", places: [], none: true };
}

// what a calibration's run is compared with: the project as it is, else what most likely stands beside it; null: nothing
export function beside(runs, name) {
  const run = runs.find((r) => r.name === name);
  const others = run ? likely(runs, run) : [];
  const base = bases(others).find((r) => !r.scenario) || others[0];
  return base ? { base: base.name, places: [name] } : null;
}

// what a run is called: that of a study is the project as it is, whatever its folder
const AS_IT_IS = "the project as it is";
export const called = (run) => run && run.study ? `${run.study} (${AS_IT_IS})` : run ? run.name : "";
export const calledShort = (run) => run && run.study ? "the base" : run ? run.name : "";  // where there is little room

// The runs that others stand beside, the base first, each with the columns of these: [{name, label, slot, columns}]. name: what the values of
// a row call it, "" for the base; slot: its colour, -1 for the base. columns: as withSlots has them
export function groupsOf(columns, base, label, places) {
  const names = [base, ...columns.map((c) => c.beside)].filter((n, i, all) => all.indexOf(n) === i);
  const slot = (n) => { const own = columns.find((c) => c.name === n); return own ? own.slot : places.indexOf(n); };
  return names.map((n) => ({ name: n === base ? "" : n, label: n === base ? label : n, slot: n === base ? -1 : slot(n), columns: columns.filter((c) => c.beside === n) }));
}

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
