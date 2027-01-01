// The Scenarios screen: one sheet with a row for each thing that some scenario changes, a column for each scenario, and the
// project's own value first. A cell is what the scenario says: typing writes it to the scenario's file, and emptying it takes it
// out, so that it is as the scenario has it that this one starts from, or as the project has it (ui/scenario_sheet.py). The
// scenarios stand as a tree, and a value as a band over all that have it (scenarios-tree.js). The studies stand after them
// (scenarios-study.js). A row with its cells is in scenarios-row.js, and the row of a coefficient with several numbers in
// scenarios-numbers.js. Which scenarios have a column is picked in a list beside the sheet (scenarios-list.js).
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { and, api, Box, focusOn, kept, plural, sentence, soft, useAway, useKept, usePhone } from "./common.js";
import { SomethingElse } from "./scenarios-add.js";
import { DeleteIt, Menu, Name, NewScenario, Runs, StartFrom } from "./scenarios-forms.js";
import { depthsOf, FEW, ScenarioList, shownOf, useShown } from "./scenarios-list.js";
import { Numbers, saidBy, toldOf, worked } from "./scenarios-numbers.js";
import { OwnProject, ownProject } from "./scenarios-own.js";
import { MakeProject, NotNow, promotion } from "./scenarios-promote.js";
import { Row } from "./scenarios-row.js";
import { begun, isStudy, Saved, StudyHead, StudySettings, Ways } from "./scenarios-study.js";
import { edited, everyone, forGroup, Legend, Lines, ownerOf, underTheirs } from "./scenarios-tree.js";

const MANY = 12;  // the rows of one part, or of one model, that show without being asked for
const REST = 600;  // milliseconds that the typing rests before the saved runs are asked for: each answer takes about a second
const DATA = "People, land use and networks";
const PARTS = { inputs: DATA, "skim files": DATA, skims: "Scaled skims", constants: "Constants", options: "Options", steps: "Shadow pricing", coefficients: "Coefficients" };
const partOf = (row) => `${row.part === "skim files" ? "inputs" : row.part}/${row.model}`;
// the changes of the project, so that what an edit did is said until something else changes
const signOf = (changes) => JSON.stringify(changes.groups.flatMap((g) => g.items.map((c) => [c.id, c.now])));

// folder: the project's, for which it is kept what is shown; post: sends an edit; promote: makes a scenario the project; undo: takes changes back; run(column): the run form with the scenario, or the study; report(run): that run's results;
// bar(says): the bar at the bottom, with what the last edit did; find(name): to the page that finds the value a scenario needs, or to one
// that was
export function ScenariosScreen({ folder, changes, post, promote, undo, reads, open, run, find, report, notices, bar }) {
  const [sheet, setSheet] = useState(null);  // as it was last read
  const [why, setWhy] = useState({});  // a scenario that a run would not read -> the reason
  const [notes, setNotes] = useState({});  // a row for a group of people -> what goes on with everybody's number
  const [error, setError] = useState(null);
  const [more, setMore] = useKept("scenarios rows", []);  // rows that no scenario has a cell in: asked for, or just emptied
  const [draft, setDraft] = useKept("study begun", null);  // the name of a study that has no range yet
  // {kind, like}: a scenario or a study being added; {start}: a scenario that is to start from another; "row"; or {settings}: the study whose settings are open
  const [form, setForm] = useState(null);
  const [gone, setGone] = useState(null);  // the column that is to be deleted, which is asked first
  const [turning, setTurning] = useState(null);  // {c, asked}: the scenario that is to be the project, and what that would do
  const [saving, setSaving] = useState(null);  // {c, asked}: the scenario that is to be a project of its own
  const [said, setSaid] = useState(null);  // what the last edit did: {words, its: the scenarios whose numbers it changed, row, at, sign}
  const [runs, setRuns] = useState({});  // a scenario -> {its: {a saved run: what changed since, "" for nothing}, at: the edits before it was asked}
  const latest = useRef(changes);
  latest.current = changes;
  const edits = useRef(0), going = useRef(new Map()), at = useRef(null), newest = useRef(null);
  const lately = useRef(null);  // the column that was made or typed in last: a new row is for it
  const show = (s) => { newest.current = s; setSheet(s); setError(null); };
  useEffect(() => {
    let stop = false;
    const asked = edits.current;  // an edit meanwhile answers with a newer sheet
    api("scenarios").then((s) => { if (!stop && edits.current === asked) show(s); }, (e) => { if (!stop && !e.stopped) setError(String(e.message || e)); });
    api("scenarios/problems").then((w) => { if (!stop) setWhy(w); }, () => {});
    return () => { stop = true; };
  }, [reads]);
  const grouped = sheet ? sheet.rows.filter((r) => r.group).map((r) => r.id).join() : "";
  useEffect(() => {  // it reads the whole model once for each such scenario, so it waits until a row for a group comes or goes
    if (!grouped) return;
    let stop = false;
    api("scenarios/notes").then((n) => { if (!stop) setNotes(n); }, () => {});
    return () => { stop = true; };
  }, [grouped, reads]);
  useEffect(() => {  // which saved runs are out of date, one scenario after another
    const its = sheet && sheet.tells ? sheet.columns.filter((c) => !isStudy(c) && c.runs.length) : [], now = edits.current;
    if (!its.length) return;
    let stop = false;
    const timer = setTimeout(async () => {
      for (const { name } of its) {
        const found = await api(`scenarios/stale?name=${encodeURIComponent(name)}`).catch(() => null);
        if (stop) return;
        if (found) setRuns((r) => ({ ...r, [name]: { its: found, at: now } }));
      }
    }, REST);
    return () => { stop = true; clearTimeout(timer); };
  }, [sheet]);
  const send = async (body) => {
    const out = await post(body);
    if (out && out.sheet) { edits.current++; show(out.sheet); }
    return out;
  };
  const tell = (out, what) => {
    setSaid({ row: "", its: [], ...what, at: edits.current, sign: signOf(out.changes) });
    const [name] = what.its || [];  // the bar takes a line more, which must not hide the cell
    if (what.row) requestAnimationFrame(() => { const box = cellOf(what.row, `scenario/${name}`); if (box) box.closest(".scn-cell").scrollIntoView({ block: "nearest", inline: "nearest" }); });
  };
  // the next edit of a cell waits for the one before, and says what that left in the file
  const put = async (column, row, value) => {
    const id = `${column.id} ${row.id}`;
    lately.current = column.id;
    const one = async (before) => {
      const was = await before;
      if (!value && !shown.some((c) => c !== column && row.cells[c.id])) keep(row);
      if (column.draft && !value) return was;
      const sheet = newest.current;
      const out = await send({ op: "set_cell", column: column.id, row: row.id, value, was, ...(column.draft ? { new: true } : {}) });
      if (out && out.sheet && !isStudy(column)) tell(out, edited(sheet, out.sheet, row, column, value));
      if (out && column.draft) setDraft(null);
      return out ? value : was;
    };
    const mine = one(going.current.get(id) || (row.cells[column.id] || { text: "" }).text);
    going.current.set(id, mine);
    await mine;
    if (going.current.get(id) === mine) going.current.delete(id);
  };
  // the same of the numbers of a coefficient that has several: asked is {all: a value} or {values: {a number: its value, or ["×", 0.9]}},
  // which is times what the number is once the edit before this one is there, in whichever scenario
  const change = async (column, row, asked) => {
    const id = row.id;
    lately.current = column.id;
    const one = async (before) => {
      await before;
      const sheet = newest.current, now = sheet.rows.find((x) => x.id === row.id) || row, { names } = now.numbers, { own } = saidBy(now, column.id), args = worked(now, column.id, asked);
      const gone = !Object.values(args.values || { all: args.all }).some(Boolean) && !shown.some((c) => c.id !== column.id && now.cells[c.id]);
      if (gone) keep(now);
      const its = args.values ? Object.keys(args.values) : names;
      const out = await send({ op: "set_numbers", column: column.id, row: row.id, ...args, was: Object.fromEntries(its.map((n) => [n, own[names.indexOf(n)] || ""])) });
      if (out && out.sheet) tell(out, toldOf(now, out.sheet.rows.find((x) => x.id === row.id) || { ...now, numbers: { ...now.numbers, said: {} } }, out.sheet.columns, column, args));
    };
    const mine = one(going.current.get(id));
    going.current.set(id, mine);
    await mine;
    if (going.current.get(id) === mine) going.current.delete(id);
  };
  const say = (words) => setSaid({ row: "", its: [], words, at: edits.current, sign: signOf(latest.current) });
  const keep = (row) => setMore([...(kept.get("scenarios rows") || []).filter((r) => r.id !== row.id), { ...row, cells: {}, below: {}, ...(row.numbers ? { numbers: { ...row.numbers, said: {} } } : {}) }]);
  const drop = (row) => setMore(more.filter((r) => r.id !== row.id));
  const cellOf = (row, column) => at.current && [...at.current.querySelectorAll("[data-row]")].find((c) => c.dataset.row === row && c.dataset.column === column);
  const add = (row) => {  // the keyboard goes to an empty cell of it
    if (!visible.some((r) => r.id === row.id)) keep(row);
    setForm(null);
    const id = partOf(row);
    if (parts.has(id) && isFolded(id, parts.get(id))) fold(id);
    const has = (sheet.rows.find((r) => r.id === row.id) || { cells: {} }).cells;
    const fits = shown.filter((c) => !(row.not || {})[c.kind]), free = fits.filter((c) => !has[c.id]);
    const to = free.find((c) => c.id === lately.current) || free[0] || fits[0];
    if (to) requestAnimationFrame(() => focusOn(() => cellOf(row.id, to.id)));
  };
  const addFor = (row, group) => {  // the same thing for a group of people: a row that says nothing yet gives way to it
    if (!Object.keys(row.cells).length) drop(row);
    add(forGroup(row, group));
  };
  const headOf = (id) => at.current && at.current.querySelector(`[data-head="${CSS.escape(id)}"]`);
  const begin = (name) => {  // a study: the keyboard goes to its first cell, or to what it can be of
    setDraft(name);
    reveal(`study/${name}`);
    lately.current = `study/${name}`;
    setForm(rows.length ? null : "row");
    if (rows.length) requestAnimationFrame(() => focusOn(() => (at.current && at.current.querySelector(`input[data-column="${CSS.escape(`study/${name}`)}"]`)) || headOf(`study/${name}`)));
  };
  const made = (id) => {  // what it is stands at the top, under its name
    setForm(null);
    reveal(id);
    lately.current = id;
    focusOn(() => headOf(id));
    requestAnimationFrame(() => { if (at.current) at.current.closest(".sheet").scrollTop = 0; });
  };
  const start = async (c, from) => {
    const out = await send({ op: "start_scenario", column: c.id, extends: from });
    if (!out) return;
    tell(out, { words: html`<b>${soft(c.name)}</b> starts from ${soft(from || "the project")} now.`, its: [c.name, ...under(out.sheet, c.name)] });
    made(c.id);
  };
  const remove = async (c, more) => {
    const out = await send({ op: "delete_scenario", column: c.id, ...more });
    if (!out) return;
    const its = more.others === "too" ? [c.name, ...under(sheet, c.name)] : [c.name], stay = more.others === "keep" ? c.children : [];
    tell(out, { words: html`${and(its.map((n) => html`<b>${soft(n)}</b>`))} ${its.length > 1 ? "are" : "is"} deleted.${stay.length ? html` ${and(stay.map(soft))} kept ${stay.length > 1 ? "their" : "its"} numbers.` : ""}` });
    const at = sheet.columns.findIndex((x) => x.id === c.id), next = out.sheet.columns[Math.min(at, out.sheet.columns.length - 1)];
    if (next) focusOn(() => headOf(next.id));
  };
  const turned = (out) => {  // the runs of a scenario are others now
    edits.current++;
    setTurning(null);
    setSaid(null);
    setRuns({});
    show(out.sheet);
    focusOn(() => headOf("project"));
    requestAnimationFrame(() => { if (at.current) at.current.closest(".sheet").scrollTo(0, 0); });
  };
  const saved = (c, { as, shown, address }) => {
    setSaving((now) => now && now.c === c ? null : now);  // the question may be closed by then, and another one open
    setSaid({ row: "", its: [], at: edits.current, sign: signOf(latest.current), words: html`<b>${soft(as)}</b> is a project of its own now${window.inTab ? `: ${as}.zip has it` : html`, in <span class="mono">${soft(shown)}</span>`}. Nothing changed here.${address ? html` <a class="link" href=${address}>Open it</a>` : ""}` });
    back(c);
  };
  const back = (c) => focusOn(() => at.current && at.current.querySelector(`[data-dots="${CSS.escape(c.id)}"]`));
  const rows = sheet ? underTheirs([...sheet.rows, ...more.filter((r) => !sheet.rows.some((x) => x.id === r.id))]) : [];
  const order = Object.keys(PARTS);
  rows.sort((a, b) => order.indexOf(a.part) - order.indexOf(b.part));
  const [unfolded, setUnfolded] = useKept("scenarios unfolded", []);  // the long parts whose rows show
  const isFolded = (id, its) => its.length > MANY && !unfolded.includes(id);
  const fold = (id) => setUnfolded(unfolded.includes(id) ? unfolded.filter((p) => p !== id) : [...unfolded, id]);
  const [opened, setOpened] = useKept("scenarios numbers", {});  // the coefficients whose numbers show -> the column that their table is of
  const columns = sheet ? [...sheet.columns, ...(draft && !sheet.columns.some((c) => c.id === `study/${draft}`) ? [begun(draft)] : [])] : [];
  const phone = usePhone(), { shown, show: pick, picked } = useShown(folder, columns);
  // one that is made here has a column, and so have those that had one before it was there
  const reveal = (id) => { if (picked || columns.length >= FEW) pick([...new Set([...shown.map((c) => c.id), id])]); };
  const [listed, setListed] = useState(null);  // whether the list is open; null: nobody said
  const many = columns.length > FEW || shown.length < columns.length, isListed = listed === null ? many && !phone : listed;
  const depths = depthsOf(columns, shown), apart = (c) => Boolean(c.extends) && !shown.some((x) => !isStudy(x) && x.name === c.extends);  // what it starts from has no column
  const [every, setEvery] = useKept("scenarios every row", false);  // with the rows that only scenarios with no column change
  // a row that was just asked for, or emptied, stays
  const has = (r) => more.some((x) => x.id === r.id) || !Object.keys(r.cells).length || shown.some((c) => r.cells[c.id] || ownerOf(r, c.id));
  const hidden = rows.filter((r) => !has(r)), visible = every ? rows : rows.filter(has);
  const parts = new Map();
  for (const r of visible) parts.set(partOf(r), [...(parts.get(partOf(r)) || []), r]);
  const bare = columns.length > 0 && !rows.length;  // a first scenario, which changes nothing yet
  const first = shown.find(isStudy);  // where the studies begin
  const setting = (c) => async (row, value) => Boolean(await send({ op: "set_study", column: c.id, path: row.path, value, was: row.written ? row.value : null }));
  const settled = form && form.settings && shown.find((c) => c.id === form.settings);
  const adding = form && form.kind;
  const says = said && said.sign === signOf(changes) ? html`${said.words}${unseen(said.its.slice(1).filter((n) => !shown.some((c) => c.name === n && !isStudy(c))), said.its.length - 1)}${outOfDate(columns.filter((c) => said.its.includes(c.name) && c.runs.length), runs, said.at)}` : null;
  const grid = { gridTemplateColumns: `var(--what) var(--base) repeat(${shown.length}, minmax(var(--cell), var(--most)))` };
  return html`<div class="cols"><main class="page">
    ${notices}
    ${error ? html`<div class="notice" role="alert"><span>${error}</span></div>` : null}
    <div class="head scn-title"><h1>Scenarios</h1>${depths.length ? html`<${Legend} takes=${shown.some((c) => c.extends)} />` : html`<p class="mut say">What each one changes, beside the project.</p>`}${columns.length > 1 && (phone || !isListed) ? html`<button class=${`btn scn-choose${many ? " some" : ""}`} aria-haspopup=${phone ? "dialog" : null} onClick=${() => setListed(true)}>${shownOf(columns, shown)}</button>` : null}${first ? html`<${Ways} />` : null}</div>
    <div class="scn-body">${sheet && isListed && columns.length ? html`<${ScenarioList} columns=${columns} shown=${shown} show=${pick} asked=${listed} close=${() => { setListed(false); focusOn(() => document.querySelector(".scn-choose")); }} />` : null}
    ${sheet ? html`<div class="sheet scn" onScroll=${(e) => e.currentTarget.classList.toggle("scrolled", e.currentTarget.scrollTop > 0)}>
      ${columns.length && !shown.length ? html`<p class="scn-none mut">No scenario is ticked, so there is no column. Tick one in the list.</p>` : columns.length ? html`<div class="scn-table" role="table" aria-label="Scenarios" style=${`--n:${shown.length}`} ref=${at}>
        <div class="scn-row scn-heads" role="row" style=${grid}><span class="scn-what" role="columnheader"><b>What changes</b></span>
          <div class="scn-head base" role="columnheader" style="--d:0"><div class="scn-name"><b class="project" tabindex="-1" data-head="project">Project</b>${depths.length ? html`<i class="scn-line"></i>` : null}</div><small>as it is</small></div>
          ${shown.map((c, k) => html`<${Head} key=${c.id} c=${c} k=${k} depths=${depths} by=${apart(c) ? c.extends : ""} first=${c === first} send=${send} named=${(name) => reveal(`${c.kind}/${name}`)} copy=${() => setForm({ kind: c.kind, like: c })} from=${() => setForm({ kind: c.kind, extends: c.name })} start=${() => setForm({ start: c })} make=${() => promotion(c.name).then((asked) => setTurning({ c, asked }))} apart=${() => ownProject(c.name).then((asked) => setSaving({ c, asked }))} remove=${() => setGone(c)} forget=${() => setDraft(null)} />`)}</div>
        <div class="scn-row scn-abouts" role="row" style=${grid}><span class="scn-what" role="cell"></span><div class="scn-about base" role="cell">
            <${Box} tag="textarea" rows="2" data-words class="scn-says" aria-label="What the project is" placeholder="What is it?" value=${sheet.says} save=${(value) => send({ op: "describe_scenario", column: "project", value })} /></div>
          ${shown.map((c) => html`<${About} key=${c.id} c=${c} apart=${apart(c)} first=${c === first} why=${why[c.id]} runs=${(runs[c.name] || {}).its} send=${send} run=${run} find=${find} report=${report}>
            ${isStudy(c) ? html`<${StudyHead} c=${c} set=${setting(c)} opened=${settled === c} more=${() => setForm(settled === c ? null : { settings: c.id })} />` : null}<//>`)}</div>
        ${[...parts].map(([id, its]) => html`<${Part} key=${id} rows=${its} columns=${shown} grid=${grid} folded=${isFolded(id, its)} fold=${() => fold(id)} step=${its[0].step} open=${open}>
          ${(r) => html`<${r.numbers ? Numbers : Row} key=${r.id} r=${r} ...${r.numbers ? { shown: opened[r.id], show: (column) => setOpened({ ...opened, [r.id]: column }), change: (c, args) => change(c, r, args), tell: say, latest: () => lately.current } : {}} columns=${shown} all=${columns} first=${first} grid=${grid} fresh=${says && said.row === r.id ? said.its : []} changes=${changes} put=${put} undo=${undo} drop=${() => drop(r)} groups=${sheet.offers.groups} addFor=${addFor} every=${everyone(rows, r)} elsewhere=${hidden.includes(r) ? columns.filter((c) => r.cells[c.id]).map((c) => c.name) : null} note=${notes[r.id]} />`}<//>`)}
        ${rows.length && depths.length && sheet.offers.coefficients.length && !rows.some((r) => r.part === "coefficients") ? html`<${Same} grid=${grid} columns=${shown} change=${() => { kept.set("scenarios kind", "coefficients"); setForm(null); setTimeout(() => setForm("row")); }} />` : null}
        ${hidden.length ? html`<div class="scn-rest" role="row"><p role="cell">${every ? null : html`${plural(hidden.length, "more row")}, which only scenarios with no column change. `}<button class="link" onClick=${() => setEvery(!every)}>${every ? "Show only the rows that these scenarios change" : hidden.length > 1 ? "Show them" : "Show it"}</button></p></div>` : null}
        </div>` : html`<div class="scn-none"><p><b>There is no scenario yet.</b> A scenario is a small file of what differs from the project: a price, a skim that is read 20% faster, the people and the roads of another year. Another scenario can start from it, and the project itself stays as it is.</p>
        <p>An uncertainty study says which values nobody knows exactly, and by how much they may be off. It runs the project many times and tells how far the results can move.</p></div>`}
      <div class="scn-more">${adding ? html`<${NewScenario} key=${`${form.kind} ${form.like ? form.like.id : ""} ${form.extends || ""}`} kind=${form.kind} columns=${columns} offers=${sheet.offers} like=${form.like} below=${form.extends} send=${send} done=${(name) => made(`${form.kind}/${name}`)} begin=${begin} close=${() => setForm(null)} />` :
        form && form.start ? html`<${StartFrom} key=${form.start.id} c=${form.start} save=${(from) => start(form.start, from)} close=${() => setForm(null)} />` :
        html`<button class=${`btn${form || bare ? "" : " strong"}`} onClick=${() => setForm({ kind: "scenario" })}>New scenario</button>
          <button class="btn" disabled=${Boolean(draft)} title=${draft ? `Give ${draft} a range first` : ""} onClick=${() => setForm({ kind: "study" })}>New uncertainty study</button>
          ${columns.length ? html`<button class=${`btn${bare && !form ? " strong" : ""}`} aria-expanded=${form === "row" ? "true" : "false"} onClick=${() => setForm(form === "row" ? null : "row")}>Change something${bare ? "" : " else"}</button>` : null}
          ${sheet.finds ? html`<button class="btn" title="Search for the value at which a result reaches your goal" onClick=${() => find()}>Goal seek</button>` : null}`}</div>
      ${settled ? html`<${StudySettings} c=${settled} set=${setting(settled)} changes=${changes} undo=${undo} close=${() => setForm(null)} />` : null}
      ${form === "row" ? html`<${SomethingElse} ranges=${columns.every(isStudy)} offers=${sheet.offers} there=${visible.map((r) => r.id)} hidden=${every ? [] : hidden} add=${add} close=${() => setForm(null)} />` : null}
    </div>` : error ? null : html`<p class="loading">Reading the scenarios…</p>`}</div>
    ${gone ? html`<${DeleteIt} c=${gone} go=${(more) => { setGone(null); remove(gone, more); }} close=${() => { setGone(null); back(gone); }} />` : null}
    ${turning ? html`<${turning.asked.refused ? NotNow : MakeProject} key=${turning.c.id} ...${turning} why=${turning.asked.refused} sheet=${sheet} post=${promote} done=${turned} close=${() => { setTurning(null); back(turning.c); }} />` : null}
    ${saving ? html`<${saving.asked.refused ? NotNow : OwnProject} key=${`${saving.c.id} apart`} ...${saving} what="saved as a project of its own" why=${saving.asked.refused} done=${(out) => saved(saving.c, out)} close=${() => { setSaving(null); back(saving.c); }} />` : null}
    ${bar(says)}
  </main></div>`;
}

// the scenarios that start from one, and those that start from them
const under = (sheet, name) => sheet.columns.filter((c) => c.extends === name).flatMap((c) => [c.name, ...under(sheet, c.name)]);

// of those that follow an edit, the ones with no column
const unseen = (names, all) => !names.length ? "" : names.length === all && all > 1 ? " None of them is shown." : names.length === 1 ? html` <b>${soft(names[0])}</b> is not shown.` : ` ${names.length} of them are not shown.`;

// how many saved runs of these scenarios are out of date: said once each was asked about after the edit of this number
function outOfDate(columns, runs, at) {
  if (columns.some(({ name }) => !runs[name] || runs[name].at < at)) return null;
  const n = columns.flatMap(({ name }) => Object.values(runs[name].its)).filter(Boolean).length;
  return !n ? null : n === 1 ? " One saved run is out of date." : ` ${n} saved runs are out of date.`;
}

// The rows of one part of the files, or of one model, under its name; a long one is folded, and says how many each has
function Part({ rows, columns, grid, folded, fold, step, open, children }) {
  const [{ part, model }] = rows;
  const many = rows.length > MANY;
  return html`<div class=${`scn-row scn-part${folded ? "" : " open"}`} role="row" style=${grid}>
      <span class="scn-what" role="rowheader">${many ? html`<button class="scn-fold" aria-expanded=${folded ? "false" : "true"} onClick=${fold}>${PARTS[part]}${model ? html` of <span class="mono">${soft(model)}</span>` : ""}</button>` :
        html`${PARTS[part]}${model ? html` of ${step ? html`<button class="link mono" title="Open the model" onClick=${() => open(step)}>${soft(model)}</button>` : html`<span class="mono">${soft(model)}</span>`}` : ""}`}</span>
      <span class="scn-base" role="cell"></span>${columns.map((c) => { const n = rows.filter((r) => r.cells[c.id]).length; return html`<span class="scn-n" role="cell">${folded && n ? `${n} changed` : ""}</span>`; })}</div>
    ${folded ? null : rows.map(children[0] || children)}`;
}

// Where no scenario changes a coefficient, which is the rule: a year has other people and roads, and people choose as they do
function Same({ grid, columns, change }) {
  const [open, setOpen] = useKept("scenarios coefficients", false);
  return html`<div class="scn-row scn-part open" role="row" style=${grid}><span class="scn-what" role="rowheader"><button class="scn-fold" aria-expanded=${open ? "true" : "false"} onClick=${() => setOpen(!open)}>Coefficients</button>: as the project has them, in every scenario</span>
      <span role="cell"></span>${columns.map(() => html`<span role="cell"></span>`)}</div>
    ${open ? html`<div class="scn-same" role="row"><p role="cell">No scenario changes one. Calibrate the project again, and every scenario takes the new values. <button class="link" onClick=${change}>Change one in a scenario</button></p></div>` : null}`;
}

const ofAnother = (c) => !c.owned ? "It is of a project that this one extends." : "";

// A scenario over its column, which stays there: its place in the tree, its name, and what can be done with it
function Head({ c, k, depths, by, first, send, named, copy, from, start, make, apart, remove, forget }) {
  const [doing, setDoing] = useState("");  // "", menu or name
  const box = useRef(null), study = isStudy(c);
  useAway(box, () => setDoing((d) => d === "menu" ? "" : d));
  const back = () => { setDoing(""); focusOn(() => box.current && box.current.querySelector(".scn-dots")); };
  const rename = async (name) => { if (await send({ op: "rename_scenario", column: c.id, name })) { named(name); setDoing(""); } };
  const own = ofAnother(c), held = c.from && c.from.kind !== "search" ? "It holds what was found in the project: copy it" : "";
  const then = (act) => () => { setDoing(""); act(); };
  const items = [...(study ? [] : [["New scenario from it", then(from)]]), [study ? "Copy it" : "Copy it, also under another", then(copy)],
    ...(study ? [] : [["Let it start from another", then(start), held || (c.starts.length ? "" : "There is no other")], null, ["Make it the project…", then(make), own || held], ["Save as a project of its own…", then(apart)]]), null,
    ["Rename it", () => setDoing("name"), own || (c.from ? "It is called as what made it" : "")], ["Delete it…", then(remove), own]];
  return html`<div class=${`scn-head${first ? " first" : ""}`} role="columnheader" style=${`--d:${study ? 1 : depths[k]}`} ref=${box} onKeyDown=${(e) => { if (e.key === "Escape" && doing) back(); }}>
    ${study ? html`<em class="scn-kind">Study</em>` : html`<${Lines} depths=${depths} k=${k} apart=${by} />`}
    ${doing === "name" ? html`<${Name} value=${c.name} word="Rename" of=${c.kind} save=${rename} close=${back} />` : html`<div class="scn-name"><b tabindex="-1" data-head=${c.id}>${soft(c.name)}</b>
      ${c.draft ? html`<button class="link sm" aria-label=${`Forget ${c.name}`} onClick=${forget}>Forget it</button>` : html`<button class="scn-dots" data-dots=${c.id} aria-label=${`What to do with ${c.name}`} aria-haspopup="menu" aria-expanded=${doing === "menu" ? "true" : "false"} onClick=${() => setDoing(doing === "menu" ? "" : "menu")}>⋯</button>
        ${doing === "menu" ? html`<${Menu} of=${box} items=${items} close=${() => setDoing("")} />` : null}`}
      ${!study && depths[k + 1] > depths[k] ? html`<i class="scn-line"></i>` : null}</div>`}</div>`;
}

// Under the name: what it is, whether a run would start, and its runs
function About({ c, apart, first, why, runs, send, run, find, report, children }) {
  const study = isStudy(c);
  return html`<div class=${`scn-about${first ? " first" : ""}`} role="cell">
    ${c.extends ? html`<span class=${`scn-up${apart ? " apart" : ""}`}>starts from <span class="mono">${soft(c.extends)}</span></span>` : null}
    ${c.draft ? children : html`
      <${Box} tag="textarea" rows="2" data-words class="scn-says" aria-label=${`What ${c.name} is`} placeholder="What is it?" value=${c.says} save=${(value) => send({ op: "describe_scenario", column: c.id, value })} />
      ${children}
      ${(c.specs || []).some((f) => f.endsWith(".yaml")) ? html`<p class="scn-from">With its own ${and(c.specs.filter((f) => f.endsWith(".yaml")).map((f) => html`<span class="mono">${soft(f.split("/").pop().replace(".yaml", ""))}</span>`))}</p>` : null}
      ${c.from ? html`<p class="scn-from">From the ${c.from.kind} ${soft(c.from.name)}${c.from.run ? html`. <button class="link" onClick=${() => report(c.from.run)}>${c.from.kind === "calibration" ? "See it, and accept" : "See it"}</button>` : c.from.kind === "search" ? html`. <button class="link" onClick=${() => find(c.from.name)}>See it</button>` : ""}</p>` : null}
      ${why ? html`<${Why} text=${why.replace(/^project\.yaml: /, "").replace(`${c.file}: `, "")} />` : null}
      <div class="scn-state"><button class="link sm" aria-label=${`Run ${c.name}`} onClick=${() => run(c)}>${study && c.saved && c.saved.done < c.saved.of ? "Carry on" : "Run it"}</button>
        ${study ? html`<${Saved} c=${c} report=${report} />` : html`<${Runs} c=${c} runs=${runs} />`}
        ${ofAnother(c) ? html`<span class="mut sm" title="It is copied into this project once you change it">of the starter</span>` : null}</div>`}</div>`;
}

// why a run would not read a scenario: a long reason is cut until it is pressed, so that the head stays low
function Why({ text }) {
  const [all, setAll] = useState(false);
  return html`<button class=${`warn scn-why${all ? " all" : ""}`} aria-expanded=${all ? "true" : "false"} onClick=${() => setAll(!all)}><b>A run would not start.</b> ${sentence(text)}</button>`;
}
