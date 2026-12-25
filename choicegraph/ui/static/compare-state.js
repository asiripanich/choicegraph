// What the Compare screen shows, as it stands in the address: a link or a reload shows the same, and the back button undoes a
// click.
//
// #compare?base=base&runs=a,,b&f.households=income < 50000&anyway=b&view=values&order=moved&open=tour_mode_choice
// A run's place in runs is its colour, so one that is taken out leaves its place empty.
export const VIEWS = { change: "Change", values: "Values", table: "Table" };

export function readHash(hash) {
  const p = new URLSearchParams(hash.replace(/^#compare\??/, ""));
  const filters = {};
  for (const [k, v] of p) if (k.startsWith("f.") && v.trim()) filters[k.slice(2)] = v;
  const names = (k) => (p.get(k) || "").split(",");
  return {
    base: p.get("base") || "", places: names("runs"), anyway: names("anyway").filter(Boolean), filters,
    view: VIEWS[p.get("view")] ? p.get("view") : "change", order: p.get("order") === "moved" ? "moved" : "run", open: p.get("open") || "",
  };
}

export function writeHash({ base = "", places = [], anyway = [], filters = {}, view = "change", order = "run", open = "" }) {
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
  const said = p.toString().replace(/%2C/g, ",").replace(/%27/g, "'");
  return `#compare${said ? `?${said}` : ""}`;
}

// a run put in the first free place, or taken out of its own
const free = (places, taken) => { let i = 0; while (places[i] || taken.has(i)) i++; return i; };
export const put = (places, name, taken = new Set()) => { const at = free(places, taken); const out = [...places]; while (out.length < at) out.push(""); out[at] = name; return out; };
export const take = (places, name) => places.map((r) => r === name ? "" : r);

// what to show first: the base, and beside it the runs of scenarios on the same households and seeds
export function start(runs) {
  const plain = runs.filter((r) => r.kind !== "study");
  const base = plain.find((r) => r.name === "base") || plain.find((r) => !r.scenario) || plain[0];
  const beside = base ? plain.filter((r) => r !== base && r.scenario && r.kind === base.kind && r.about === base.about).slice(0, 3) : [];
  return { base: base ? base.name : "", places: beside.map((r) => r.name) };
}

// The columns of an answer with their colours: a run has the place it was picked in; the scenarios of a study, which come
// with it, the free places after that, and keep them.
const sticky = new Map();
export function withSlots(columns, places) {
  const taken = new Set(places.map((r, i) => r ? i : -1));
  const out = columns.map((c) => ({ ...c, slot: places.indexOf(c.name) }));
  for (const c of out) if (c.slot < 0 && sticky.has(c.name) && !taken.has(sticky.get(c.name))) { c.slot = sticky.get(c.name); taken.add(c.slot); }
  for (const c of out) if (c.slot < 0) { c.slot = 0; while (taken.has(c.slot)) c.slot++; taken.add(c.slot); sticky.set(c.name, c.slot); }
  return out;
}
