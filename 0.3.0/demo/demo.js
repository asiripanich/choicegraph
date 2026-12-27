// The demo's stand-in for the server of `choicegraph ui`. The app's own pages run here unchanged: this file takes their
// questions to /api/... and answers from what record.py wrote down. It computes no model.
//
// What a visitor changes is kept in `state`, for as long as the page is open:
//   edits  numbers of the coefficients, which a recorded answer is shown with (`page`, `changes`)
//   runs   the saved runs, each a recorded one, under the name that the visitor gave it
//   film   a run that goes: the frames that were recorded of it, shown at the pace it had
// Anything else that would change the project is refused, and the page says why.

const realFetch = window.fetch.bind(window);
const index = realFetch(new URL("index.json", document.baseURI)).then((r) => r.json());
const files = new Map();
const load = async (file) => {
  if (!files.has(file)) files.set(file, realFetch(new URL(file, document.baseURI)).then((r) => { if (!r.ok) throw new Error(); return r.text(); })
    .catch(() => { files.delete(file); throw new Error("the demo could not read an answer: look at your connection and try again"); }));
  return JSON.parse(await files.get(file));  // a copy of its own each time
};
const state = { edits: new Map(), reverted: null, runs: null, film: null };  // edits: "csv file|name|index|column" -> {csv, cell, now}
class Refused extends Error {}
const HERE = "This is a demo with recorded answers, so ";
const APP = " Install choicegraph to do it with your own project.";

// a question as record.py names its answer: the keys in order
const named = (route, query = {}) => {
  const keys = Object.keys(query).filter((k) => query[k]).sort();
  return route + (keys.length ? `?${keys.map((k) => `${k}=${encodeURIComponent(query[k]).replace(/[!'()*]/g, (c) => `%${c.charCodeAt(0).toString(16).toUpperCase()}`)}`).join("&")}` : "");
};
const recorded = async (question) => {
  const file = (await index).questions[question];
  if (!file) throw new Refused(`${HERE}it does not have this one.${APP}`);
  return load(file);
};

// ---------------------------------------------------------------------- the numbers that are changed
const placeOf = (cell) => cell.join("|");

async function changes() {
  const groups = [], counts = {};
  for (const file of new Set([...state.edits.values()].map((e) => e.csv))) {
    const { group, item, items } = await load(file);
    const mine = Object.keys(items).filter((place) => state.edits.has(`${file}|${place}`)).map((place) => {
      const { cell, now } = state.edits.get(`${file}|${place}`);
      const [id, at, was] = items[place];
      return { ...item, id, name: cell[0], at, was, now, cell };
    });
    groups.push({ ...group, items: mine });
    for (const item of mine) for (const step of item.steps) counts[step] = (counts[step] || 0) + 1;
  }
  const order = (await recorded("steps")).steps.map((s) => s.id);
  groups.sort((a, b) => order.indexOf(a.step) - order.indexOf(b.step));
  const total = state.edits.size;
  return { groups, counts, total, back: !!state.reverted && !total, can_bring_back: !!state.reverted };
}

// a step's page, with the numbers that are changed
async function page(id, file) {
  const question = named("step", { id, file });
  const answer = await recorded(question);
  const csv = (await index).csv_of[question];
  const mine = [...state.edits.values()].filter((e) => e.csv === csv);
  if (!csv || !mine.length) return answer;
  for (const [at, value] of (await load(csv)).pages[question]) {
    let inside = answer;
    for (const key of at.slice(0, -1)) inside = inside[key];
    inside[at[at.length - 1]] = value;
  }
  for (const { cell: [name, row, column], now } of mine) answer.model.rows.find((r) => r.name === name && r.index === row).values[column] = now;
  return answer;
}

async function edit({ step, file, op, cells }) {
  if (op !== "set_cells") throw new Refused(`${HERE}you can change the numbers of a table, but not its terms, settings or order.${APP}`);
  const csv = (await index).csv_of[named("step", { id: step, file })] || (await index).csv_of[named("step", { id: step })];
  const { item, items } = await load(csv);
  const rows = (await page(step, file)).model.rows;
  const edits = new Map(state.edits);
  for (const { line, column, value } of cells) {
    const row = rows.find((r) => r.line === line);
    const cell = [row.name, row.index, column];
    const [id, , was] = items[placeOf(cell)] || [];
    if (value.trim() !== "" && !/^[-+]?(\d+\.?\d*|\.\d+)(e[-+]?\d+)?$/i.test(value.trim())) throw new Refused(`'${value}' is not a number; a cell holds a number or is blank`);
    if (!id || value.trim() === "") throw new Refused(`${HERE}a number can become another number, but a blank cell stays blank.${APP}`);
    const place = `${csv}|${placeOf(cell)}`;
    if (Number(value) === Number(was)) edits.delete(place); else edits.set(place, { csv, cell, now: value.trim(), id, steps: item.steps });
  }
  Object.assign(state, { edits, reverted: null });
  progress();
  return { step: await page(step, file), changes: await changes() };
}

async function undo({ items, step, all, bring_back, open }) {
  if (bring_back) {
    Object.assign(state, { edits: state.reverted || state.edits, reverted: null });
  } else {
    const goes = ({ id, steps: of }) => all || (items ? items.includes(id) : of.includes(step));
    state.reverted = state.edits;
    state.edits = new Map([...state.edits].filter(([, e]) => !goes(e)));
  }
  progress();
  return { changes: await changes(), ...(open ? { step: await page(open.step, open.file) } : {}) };
}

// whether two lots of changes are the same numbers. `record.edits` names the step of the suggested change, which has one CSV
const sameEdits = (edits, wanted) => edits.size === wanted.length &&
  wanted.every((w) => [...edits.values()].some((e) => placeOf(e.cell) === placeOf([w.name, w.index, w.column]) && e.steps[0] === w.step && Number(e.now) === Number(w.value)));

// ---------------------------------------------------------------------- the runs
// the saved runs, the oldest first: {name, record}, record: its entry in index.json. One that was started is among them once it is over
const saved = async () => {
  if (!state.runs) state.runs = (await index).runs.filter((r) => r.saved).map((record) => ({ name: record.name, record, edits: new Map() }));
  const { film } = state, now = frame();
  if (film && !film.kept && now.row && !now.active.running) {
    state.runs = [...state.runs.filter((r) => r.name !== film.name), { name: film.name, record: film.record, edits: film.edits, started: film.began }];
    film.kept = true;
    progress();
  }
  return state.runs;
};
const runOf = async (name) => {
  const run = (await saved()).find((r) => r.name === name);
  if (!run) throw new Refused(`there is no saved run '${name}'`);
  return run;
};

// The recorded answer says the names that the runs had then; here it gets those they have now: in the keys that are runs, in
// `name`, `run` and `base`, and in what the run printed
function renamed(value, names) {
  const map = new Map(names.filter(([was, now]) => was !== now));
  if (!map.size) return value;
  const text = (s) => { for (const [was, now] of map) s = s.replaceAll(`runs/${was}`, `runs/${now}`).replaceAll(`--name ${was}`, `--name ${now}`); return s; };
  const walk = (x) => Array.isArray(x) ? x.map(walk) : typeof x === "string" ? text(x) : x === null || typeof x !== "object" ? x :
    Object.fromEntries(Object.entries(x).map(([k, v]) => [map.get(k) || k, ["name", "run", "base", "shown"].includes(k) && map.has(v) ? map.get(v) : walk(v)]));
  return walk(value);
}

function frame() {
  const { film } = state;
  if (!film) return null;
  const at = (film.stopped || Date.now()) - film.began;
  let now = film.frames[0];
  for (const f of film.frames) if (f.at * 1000 <= at) now = f;
  if (!film.stopped || !now.active.running) return now;
  const steps = now.active.progress.steps.map((s) => s.status === "running" ? { ...s, status: "stopped" } : s);
  return { row: null, active: { ...now.active, running: false, status: "stopped", shown: null, progress: { ...now.active.progress, steps }, console: [...now.active.console, "stopped (the demo keeps no run that was stopped)"] } };
}

async function runs() {
  const all = await saved();
  const now = frame();
  const { film } = state;
  const rows = all.filter((r) => !film || film.kept || r.name !== film.name).map((r) => ({ ...r.record.row, name: r.name, ...(r.started ? { started: new Date(r.started).toISOString() } : {}) }));
  if (film && !film.kept && now.row) rows.push({ ...now.row, name: film.name, started: new Date(film.began).toISOString() });
  rows.sort((a, b) => a.name < b.name ? -1 : 1);
  const names = new Set(rows.map((r) => r.name));
  let free = "base";
  for (let n = 2; names.has(free); n++) free = `run-${n}`;
  return { ...(await recorded("runs")), runs: rows, free_name: free, active: film ? renamed(now.active, [[film.record.name, film.name]]) : { started: false } };
}

async function start({ name, scenario, memory, workers }) {
  const { runs: records, try: suggested } = await index;
  if (memory || workers) throw new Refused(`${HERE}memory and workers can't be set: leave both empty.`);
  if (!/^[A-Za-z0-9_][A-Za-z0-9_.-]*$/.test(name)) throw new Refused(`'${name}' is not a run name: letters, digits, _ . and -, not starting with . or -`);
  const wanted = scenario || "";
  const record = records.filter((r) => r.scenario === wanted && sameEdits(state.edits, r.edits)).pop();
  if (!record) {
    throw new Refused(`${HERE}it can't work out what your change does. It has a run of one change: ${suggested.step.split(".")[1]}, ${suggested.row}, ${suggested.option}, ${Number(suggested.was).toFixed(2)} to ${suggested.value}, ` +
      "without a scenario. Make that change alone, or take yours back (Revert all, under Models) and run the project as it is.");
  }
  const twin = (await saved()).find((r) => r.record === record && r.name !== name);
  if (twin) throw new Refused(`${HERE}it has one run of each kind, and this one is saved already as runs/${twin.name}. Open it on the Results or the Compare screen.`);
  state.film = { name, record, frames: await load(record.frames), began: Date.now(), edits: new Map(state.edits) };
  return (await runs()).active;
}

async function stop() {
  if (state.film && !state.film.kept) state.film.stopped = Date.now();
  return (await runs()).active;
}

// a saved run, and which of its steps are out of date since a number was changed
async function run(name) {
  const mine = await runOf(name);
  const view = renamed(await recorded(named("run", { name: mine.record.name })), [[mine.record.name, name]]);
  const told = new Map();
  for (const csv of new Set([...state.edits.values(), ...mine.edits.values()].map((e) => e.csv))) {
    const of = (edits) => [...edits].filter(([, e]) => e.csv === csv).map(([place, e]) => `${place}=${Number(e.now)}`).sort().join();
    if (of(state.edits) === of(mine.edits)) continue;
    for (const s of (await load(csv)).stale) if (!told.has(s.step) || s.own) told.set(s.step, s);
  }
  const order = (await recorded("steps")).steps.map((s) => s.id);
  return { ...view, stale: [...told.values()].sort((a, b) => order.indexOf(a.step) - order.indexOf(b.step)) };
}

// ---------------------------------------------------------------------- the Compare screen
const sameFilters = (a, b) => { const said = (f) => JSON.stringify(Object.entries(f).sort()); return said(a) === said(b); };
const ONLY_SEGMENTS = `${HERE}it counts the saved segments only: pick one beside "Who and what to count". The app itself filters on any column.`;

// the saved segment that has these filters: [name, filters]
async function segmentOf(filters) {
  const segment = Object.entries((await index).segments).find(([, f]) => sameFilters(f, JSON.parse(filters)));
  if (!segment) throw new Refused(ONLY_SEGMENTS);
  return segment;
}

async function compare({ base, runs: beside = "", filters = "{}" }) {
  const segment = await segmentOf(filters);
  const from = await runOf(base);
  const mine = await Promise.all(beside.split(",").filter((n) => n && n !== base).map(runOf));
  const view = await recorded(named("dashboard", { base: from.record.name, segment: segment[0] }));
  const kept = new Set(mine.map((r) => r.record.name));
  const gone = new Set(view.columns.map((c) => c.name).filter((n) => !kept.has(n)));
  const all = view.columns;
  const thin = (x) => Array.isArray(x) ? x.map(thin) : x === null || typeof x !== "object" ? x : Object.fromEntries(Object.entries(x).filter(([k]) => !gone.has(k)).map(([k, v]) => [k, thin(v)]));
  const some = thin(view);
  // a row that only the runs left out had goes; bins stay, as the app shows them without a gap
  const has = (row) => Object.values(row.values).some((v) => v);
  for (const panel of some.panels) if (!panel.by_zone && panel.kind !== "bins") panel.alternatives = panel.alternatives.filter(has);
  some.columns = mine.map((r) => all.find((c) => c.name === r.record.name));
  const said = renamed(some, [from, ...mine].map((r) => [r.record.name, r.name]));
  const more = segment[0] !== "everyone" ? ` --segment ${segment[0]}` : mine.length === 1 ? " --models" : "";  // as core/dashboard/board.py says it
  said.command = mine.length ? `choicegraph compare ${mine.map((r) => r.name).join(",")} --base ${base}${more}` : null;
  progress(mine.concat(from).some((r) => r.record.edits.length));
  return said;
}

async function besideEach({ base, run: other }) {
  const [from, to] = [await runOf(base), await runOf(other)];
  return renamed(await recorded(named("dashboard/beside", { base: from.record.name, run: to.record.name })), [from, to].map((r) => [r.record.name, r.name]));
}

async function comparable() {
  const rows = (await recorded("dashboard/runs")).runs;
  return { runs: (await saved()).map((r) => ({ ...rows.find((x) => x.name === r.record.name), name: r.name })).sort((a, b) => a.name < b.name ? -1 : 1) };
}

async function values({ run: name, table, column }) {
  const { record } = await runOf(name);
  try { return await recorded(named("dashboard/values", { run: record.name, table, column })); } catch (e) { throw new Refused(ONLY_SEGMENTS); }
}

// ---------------------------------------------------------------------- the Households screen
// what is recorded of a run: {of: how many households it has, about: what the app says of it, lists: {sort: [row, ...]}, found: {number: row},
// homes: {number: file}}, with the few of its households that a visitor can look at. They are the same ones in every run
const homesOf = (run) => recorded(named("homes", { run: run.record.name }));
const onlyThese = ({ of, homes }) => new Refused(`${HERE}it has ${Object.keys(homes).length} of the ${of.toLocaleString("en")} households of this run: ${Object.keys(homes).join(", ")}.`);

async function households({ run: name, sort = "rare", page, find = "" }) {
  const newest = [...await saved()].reverse(), run = name ? await runOf(name) : newest[0], few = await homesOf(run), list = few.lists[sort];
  // a search is for the number of one of them: whoever else lives in a place is not here
  const rows = !find.trim() ? list : sort === "rare" ? [few.found[Number(find)]] : list.filter((r) => r.id === Number(find));
  if (!rows[0] || Number(page)) throw onlyThese(few);
  const runs = await Promise.all(newest.map(async (r) => ({ ...(await homesOf(r)).about, name: r.name })));
  return { run: run.name, runs, rows, of: rows.length, page: 0, pages: 1, sort, find };
}

// the file of a household: {household, choices: {id: what the app says of it}, as: the file that has the choices that are not here}
async function homeOf(run, id) {
  const few = await homesOf(run);
  if (!few.homes[id]) throw onlyThese(few);
  return load(few.homes[id]);
}

const household = async ({ run, id }) => ({ run, ...(await homeOf(await runOf(run), id)).household });

async function choice({ run, id, choice: which }) {
  const { household, choices, as } = await homeOf(await runOf(run), id);
  if (!household.choices.some((c) => c.id === which)) throw new Refused(`household ${id} of ${run} made no choice '${which}'`);
  return { run, ...(choices[which] || (await load(as)).choices[which]) };
}

// record.py says what is recorded of it
async function could({ run: name, panel = "", filters = "{}", by = "", likely = "" }) {
  const run = (await runOf(name)).record.name, first = await recorded(named("dashboard/could", { run }));
  const which = panel || first.panel, cannot = first.panels[which];
  if (cannot !== "") throw new Refused(cannot || `there is no decision '${which}' in ${name}`);
  const { same, of } = await recorded(named("dashboard/could", { run, panel: which }));
  const view = { ...same, ...of[(await segmentOf(filters))[0]][likely === "1" ? 1 : 0] };
  const mine = view.by ? `${view.by.table}.${view.by.column}` : "";
  if (by && by !== mine) throw new Refused(`${HERE}it groups this decision by ${mine || "nothing"} only. The app itself groups by any column of its people.`);
  return view;
}

const no = (why) => async () => { throw new Refused(why); };
const answers = {
  step: ({ id, file }) => page(id, file),
  changes: async () => ({ changes: await changes() }),
  edit, undo, runs, stop, run: (q, body) => body ? start(body) : run(q.name),
  dashboard: compare,
  "dashboard/runs": comparable,
  "dashboard/values": values,
  "dashboard/beside": besideEach,
  "dashboard/could": could,
  "dashboard/reading": async () => ({ reading: null }),
  "dashboard/columns": no(ONLY_SEGMENTS),
  "dashboard/rows": no(ONLY_SEGMENTS),
  "dashboard/segment": no(`${HERE}it saves no segment.${APP}`),
  "dashboard/save": no(`${HERE}it writes no tables.${APP}`),
  households, household, choice,
  map: async ({ run }) => recorded(named("map", { run: (await runOf(run)).record.name })),
};

window.fetch = async (what, init) => {
  const url = new URL(typeof what === "string" ? what : what.url, document.baseURI);
  if (!url.pathname.startsWith("/api/")) return realFetch(what, init);
  const route = url.pathname.slice("/api/".length);
  const query = Object.fromEntries(url.searchParams);
  const body = init && init.body ? JSON.parse(init.body) : null;
  try {
    const own = answers[route];
    const said = own ? await (["edit", "undo", "stop"].includes(route) ? own(body || {}) : own(query, body)) : await recorded(named(route, query));
    return new Response(JSON.stringify(said), { status: 200, headers: { "Content-Type": "application/json" } });
  } catch (e) {
    return new Response(JSON.stringify({ error: String(e.message || e) }), { status: e instanceof Refused ? 409 : 500, headers: { "Content-Type": "application/json" } });
  }
};

// ---------------------------------------------------------------------- the bars over the app: that it is a demo, and what to try
const changedRun = () => (state.runs || []).find((r) => r.record.edits.length);
let compared = false;  // whether that run was looked at beside another

const bars = document.createElement("header");
bars.className = "demo";
bars.innerHTML = `<div class="demo-bar"><p><b>Demo</b> The results were computed beforehand: nothing runs here, and a reload forgets what you change.</p>
    <button type="button" class="demo-again">What to try</button><a href="../install.html">Install choicegraph</a><a href="../demo.html">Back to the docs</a></div>
  <div class="demo-try" role="region" aria-label="What to try"><p aria-live="polite"><b></b> <span></span></p><button type="button" class="demo-go"></button>
    <button type="button" class="demo-close" aria-label="Close what to try">×</button></div>`;
document.body.prepend(bars);
const line = bars.querySelector(".demo-try");
const go = bars.querySelector(".demo-go");
bars.querySelector(".demo-close").onclick = () => { line.hidden = true; };
bars.querySelector(".demo-again").onclick = () => { line.hidden = false; };

// puts the keyboard in the number to change, once its table is there
function showNumber({ step, row, option }) {
  location.hash = step;
  let tries = 0;
  const find = setInterval(() => {
    const cell = document.querySelector(`.sheet input.num[aria-label^="${row}, ${option}"]`);
    if (!cell && ++tries < 50) return;
    clearInterval(find);
    if (cell) { cell.scrollIntoView({ block: "center" }); cell.focus(); }
  }, 100);
}

// says the next thing to try, by what was done; on the Households screen, what there is to see. home: a household that the change shows in
async function progress(looked) {
  const { runs: records, try: it, home } = await index;
  const { of, homes } = await homesOf({ record: records[0] });
  compared ||= !!looked;
  const step = it.step.split(".")[1], mine = changedRun();
  const changed = sameEdits(state.edits, records.find((r) => r.edits.length).edits);
  const shows = mine && home && `households/${encodeURIComponent(mine.name)}/${home}`;
  const [title, text, button, act] = shows && location.hash.startsWith(`#${shows}`) ? ["What your change did to one household.", `Somebody here now chooses ${it.option}. Pick ${records[0].name} in the menu at the top right to see the same day without your change.`, "", null]
    : /^#households\b/.test(location.hash) ? ["One household's day.", `Click a person, a trip or a place to see why. The demo has ${Object.keys(homes).length} of the ${of.toLocaleString("en")} households, the same ones in every run.`, "", null]
    : compared ? ["That was a model changed, run and compared.", "Now look around: the whole model under Graph, another scenario under Run, or what your change did to one household.", "See one household's day", () => { location.hash = shows || "households"; }]
    : mine ? ["3 of 3. See what it did.", "Put the new run beside the project as it was.", "Compare the two", () => { location.hash = `compare?base=base&runs=${encodeURIComponent(mine.name)}&open=${step}`; }]
    : changed ? ["2 of 3. Run it.", "Press Start the run. You see a recorded run of this change, at the speed it had.", "Go to Run", () => { location.hash = "run"; }]
    : ["1 of 3. Change a number.", `In ${step}, row "${it.row}", type ${it.value} under ${it.option} and press Enter.`, "Show me the number", () => showNumber(it)];
  for (const [part, says] of [[line.querySelector("b"), title], [line.querySelector("span"), text], [go, button]]) {
    if (part.textContent !== says) part.textContent = says;  // what stays the same is not read out again
  }
  go.hidden = !button;
  go.onclick = act;
}
addEventListener("hashchange", () => progress());
progress();
