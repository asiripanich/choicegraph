// Who and what the Results screen counts: a box for each level with the rows that are kept and its filters, the editor
// that writes a filter, and the lines a named segment adds to segments.yaml.
import { html, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { and, api, soft } from "./common.js";
import { between, chips, chipText, delta, joined, levelName, line, Mark, oneOf, rowsOf, sameFilters, whole, words } from "./compare-numbers.js";

const q = encodeURIComponent;
const REACH = {
  households: "Keeps these households, with all their people, tours and trips.",
  persons: "Keeps these people, with their tours and trips. Households stay whole.",
  tours: "Keeps these tours, with their trips. Households and people stay whole.",
  trips: "Keeps these trips only. Households, people and tours stay whole.",
};
const GROUPS = { inputs: "From the inputs", areas: "Areas", models: "Made by a model" };

// what the values of a column mean and the unit of its numbers, {says, unit}, by run, when it was made and column, for the chips
const meanings = new Map();

function useMeaning(run, made, table, column) {
  const key = `${run}|${made}|${table}|${column}`;
  const [, seen] = useState(0);
  useEffect(() => {
    if (!run || !column || meanings.has(key)) return;
    meanings.set(key, null);  // asked once
    api(`dashboard/values?run=${q(run)}&table=${q(table)}&column=${q(column)}`).then(
      (v) => { learn(key, v); seen((n) => n + 1); }, () => {});
  }, [key]);
  return meanings.get(key);
}
function learn(key, v) {
  meanings.set(key, {
    unit: v.unit || "", says: new Map((v.values || []).filter((x) => x.said !== String(x.value)).map((x) => [x.value, x.said])),
  });
}

// ---------------------------------------------------------------------- the segment and its levels
// run: the base, and made: when it was made, which tells one from the run that had its name before
// short: the levels stay folded until they are asked for, and the filters are said in one line
// changed: {a segment: the runs shown that change something for these people alone}, whom to look at first
export function Who({ run, made, levels, columns, filters, segments, changed = {}, fresh, wrong, setFilters, saving, setSaving, onSaved, short }) {
  const [unfolded, unfold] = useState(false);
  const [edit, setEdit] = useState(null);  // {table, at}: the filter being written; at -1 for a new one
  const [more, setMore] = useState(false);
  const back = useRef(null);  // where the focus goes when the editor closes
  const some = Object.keys(filters).length > 0;
  const named = some ? segments.find((s) => sameFilters(s.filters, filters)) : null;
  const theirs = segments.filter((s) => changed[s.name]);
  const from = useRef(null);  // the segment that was picked: filters that are changed after it may take its place
  if (!some) from.current = null; else if (named) from.current = named;
  const change = (next) => { setEdit(null); setSaving(false); setFilters(next); };
  const set = (table, list) => {
    const next = { ...filters };
    if (list.length) next[table] = joined(list); else delete next[table];
    change(next);
  };
  const start = (table, at) => (e) => {
    back.current = e.currentTarget;
    setSaving(false);
    setEdit(edit && edit.table === table && edit.at === at ? null : { table, at });
  };
  const close = () => { setEdit(null); if (back.current && back.current.isConnected) back.current.focus(); };
  const written = (table, list) => { const level = back.current && back.current.closest(".clevel"); if (level) addButton(level).focus(); set(table, list); };
  // Before the page is painted: later, they would close an editor that a click has just opened.
  useLayoutEffect(() => { if (edit && !levels.some((l) => l.table === edit.table)) setEdit(null); }, [levels]);
  useLayoutEffect(() => { if (saving) setEdit(null); }, [saving]);
  useLayoutEffect(() => setEdit(null), [JSON.stringify(filters)]);  // the back button too: the filter that is written was one of the old ones
  const folded = short && !unfolded && !Object.keys(wrong).length;
  const { main, others } = line(levels);
  const hidden = others.filter((l) => !filters[l.table]);
  const rest = more ? others : others.filter((l) => filters[l.table]);
  const longest = Math.max(...main.map((l) => levelName(l.table).length + 2 * whole(l.rows).length + 4));  // a head's letters
  const box = (l, i) => html`<${Level} key=${l.table} level=${l} columns=${columns} run=${run} made=${made} filters=${filters} arrow=${i > 0} fresh=${fresh} wrong=${wrong[l.table]}
    open=${edit && edit.table === l.table ? edit : null} start=${start} drop=${(at) => set(l.table, chips(filters[l.table]).filter((_, k) => k !== at))} />`;
  return html`<section class="ccard cwho" aria-label="Who and what to count">
    <div class="cwho-head">
      <h2>Who and what to count</h2>
      <label><span class="sr-only">Saved segment</span><select class="mono" value=${!some ? "" : named ? named.name : "?"} title=${named && named.description || null}
        onChange=${(e) => { const s = segments.find((x) => x.name === e.target.value); change(s ? s.filters : {}); }}>
        <option value="">everyone</option>${some && !named ? html`<option value="?">unsaved filters</option>` : null}
        ${theirs.length ? html`<optgroup label="Changed for them alone">${theirs.map((s) => html`<option value=${s.name}>${s.name}</option>`)}</optgroup>` : null}
        ${segments.filter((s) => !theirs.includes(s)).map((s) => html`<option value=${s.name}>${s.name}</option>`)}</select></label>
      ${some && !named ? html`<button class="btn strong" aria-expanded=${saving} onClick=${() => setSaving(!saving)}>Save as segment</button>` : null}
      ${named && named.own ? html`<button class="link" aria-expanded=${saving} aria-label=${`Change the segment ${named.name}`} onClick=${() => setSaving(!saving)}>Change</button>` : null}
      ${some ? html`<button class="link" onClick=${(e) => { e.currentTarget.closest(".cwho-head").querySelector("select").focus(); change({}); }}>Clear filters</button>` : null}
      ${short ? html`<button class="btn" aria-expanded=${!folded} onClick=${() => { setEdit(null); unfold(folded); }}>${folded ? "Change the filters" : "Fold the filters"}</button>` : null}
      ${folded ? null : html`<span class="mut sm right">A filter narrows its own level and the ones after it.</span>`}
    </div>
    ${!some && theirs.length ? html`<p class="sm cwho-theirs">${and([...new Set(theirs.flatMap((s) => changed[s.name]))].map((n) => html`<span class="mono">${soft(n)}</span>`))}${" "}
      ${new Set(theirs.flatMap((s) => changed[s.name])).size > 1 ? "change" : "changes"} something for ${theirs.length > 1 ? "some people" : html`<b>${soft(theirs[0].name)}</b>`} alone.
      ${theirs.map((s) => html` <button class="link" key=${s.name} onClick=${() => change(s.filters)}>See ${theirs.length > 1 ? soft(s.name) : "these people"}</button>`)}</p>` : null}
    ${folded ? some ? html`<p class="sm mono">${Object.entries(filters).map(([table, text]) => html`<span key=${table}>${table}: ${soft(text)}</span>`)}</p>` : null : html`<div class=${`clevels${longest > 24 ? " long" : ""}`} style=${{ "--n": main.length }}>${main.map(box)}</div>`}
    ${folded ? null : rest.length ? html`<div class="clevels small" aria-label="More tables">${rest.map((l) => box(l, 0))}</div>` : null}
    ${folded ? null : hidden.length ? html`<button class="link sm cmoretables" aria-expanded=${more} onClick=${() => setMore(!more)}>${more ? "Fewer tables" : `More tables: ${hidden.map((l) => rowsOf(l.table)).join(", ")}`}</button>` : null}
    ${edit ? html`<${Editor} key=${`${edit.table}|${edit.at}`} run=${run} made=${made} table=${edit.table} at=${edit.at} filters=${filters} wrong=${wrong} set=${written} close=${close} />` : null}
    ${saving && some ? html`<${SaveSegment} key=${named ? named.name : ""} filters=${filters} from=${from.current} named=${Boolean(named)} close=${() => setSaving(false)} onSaved=${(name) => { setSaving(false); onSaved(name); }} />` : null}
  </section>`;
}

// The same filters in a line, for a screen that counts one table only (whole-model.js). tables: that one, then those it belongs to, whose
// filters narrow it too; wrong: what is wrong with one of them
export function Filters({ run, made, tables, filters, wrong, setFilters }) {
  const [edit, setEdit] = useState(null);  // {table, at}: the filter being written; at -1 for a new one
  const add = useRef(null);
  useLayoutEffect(() => setEdit(null), [JSON.stringify(filters), run, tables.join()]);
  const close = () => { setEdit(null); if (add.current) add.current.focus(); };
  const set = (table, list) => {
    const next = { ...filters };
    if (list.length) next[table] = joined(list); else delete next[table];
    if (add.current) add.current.focus();  // the button that was pressed goes away
    setFilters(next);
  };
  const bad = wrong ? { [edit ? edit.table : ""]: wrong } : {};
  return html`<div class="cline"><div class="cline-chips">
      ${Object.keys(filters).flatMap((table) => chips(filters[table]).map((c, i, all) => html`<${Chip} key=${`${table} ${c.text}`} chip=${c} run=${wrong ? null : run} made=${made} table=${table}
        open=${!!edit && edit.table === table && edit.at === i} edit=${() => setEdit({ table, at: i })} drop=${() => set(table, all.filter((_, k) => k !== i))} />`))}
      <button class="btn small" ref=${add} aria-expanded=${!!edit && edit.at < 0} onClick=${() => setEdit(edit && edit.at < 0 ? null : { table: tables[0], at: -1 })}>+ Filter</button></div>
    ${wrong ? html`<p class="error sm" role="alert">${wrong}</p>` : null}
    ${edit && edit.at < 0 && tables.length > 1 ? html`<div class="cviews" role="group" aria-label="What the filter is on">${tables.map((t) => html`<button key=${t} aria-pressed=${edit.table === t} onClick=${() => setEdit({ table: t, at: -1 })}>${levelName(t)}</button>`)}</div>` : null}
    ${edit ? html`<${Editor} key=${`${edit.table}|${edit.at}`} run=${run} made=${made} table=${edit.table} at=${edit.at} filters=${filters} wrong=${bad} set=${set} close=${close} />` : null}</div>`;
}

// the button of a level that is always there, where the keyboard goes on
const addButton = (level) => level.querySelector(".btn.small");

function Level({ level, columns, run, made, filters, arrow, fresh, wrong, open, start, drop }) {
  const { table, kept, rows } = level;
  const own = chips(filters[table]);
  const above = fresh && level.narrowed_by.length > 0;
  const name = levelName(table);
  // the runs that keep another number of rows than the base: a model made them, or the column of the filter
  const differ = columns.filter((c) => level.changes[c.name] && level.changes[c.name].change).map((c) => { const d = delta({ whole: true }, level, c.name); return { c, d, w: words(d, c) }; });
  const without = (at) => (e) => { addButton(e.currentTarget.closest(".clevel")).focus(); drop(at); };  // this button goes away
  const reach = wrong ? "Counted without this filter" : own.length && above ? "Filtered here and before" : own.length ? "Filtered here" : above ? "Narrowed by the filters before"
    : fresh && kept < rows ? "Without what a run left out" : `All ${name.toLowerCase()} kept`;
  return html`<div class=${`clevel${open ? " open" : ""}${wrong ? " wrong" : ""}`} role="group" aria-label=${name}>
    ${arrow ? html`<svg class=${`carrow${above ? " lit" : ""}`} viewBox="0 0 21 12" aria-hidden="true"><path d="M2 6h14M12 2l5 4-5 4" /></svg>` : null}
    <div class="clevel-head"><h3>${name}</h3><span class="cnum"><strong>${whole(kept)}</strong> <span class="mut">of ${whole(rows)}</span></span></div>
    <div class="ctrack" aria-hidden="true"><i style=${{ width: `${kept ? Math.max(0.5, 100 * kept / rows) : 0}%` }}></i></div>
    ${own.map((c, i) => html`<${Chip} key=${c.text} chip=${c} run=${wrong ? null : run} made=${made} table=${table} edit=${start(table, i)} drop=${without(i)} open=${open && open.at === i} />`)}
    ${wrong ? html`<p class="error sm" role="alert">${wrong.replace(`${table}: `, "")}</p>` : null}
    <p class="mut csmall">${reach}</p>
    ${differ.length ? html`<p class=${`clevel-runs${fresh ? "" : " cdim"}`}>${differ.map(({ c, d, w }) => html`<span key=${c.name} class=${d.clear ? "clear" : ""} title=${`${c.label}: ${whole(level.values[c.name])} ${name.toLowerCase()} kept, ${w.text}, ${w.note}`}><${Mark} slot=${c.slot} hollow=${!d.clear} /><span class="sr-only">${c.label} </span>${w.text}</span>`)}</p>` : null}
    <button class="btn small" aria-expanded=${!!open && open.at < 0} aria-label=${`Add a filter on ${name.toLowerCase()}`} onClick=${start(table, -1)}>+ Filter</button>
  </div>`;
}

function Chip({ chip, run, made, table, edit, drop, open }) {
  const { says, unit } = useMeaning(run, made, table, chip.column) || {};
  const text = chipText(chip, says, unit);
  return html`<div class="cchip"><button class="cchip-text" aria-expanded=${open} aria-label=${`Change the filter ${chip.text}`} title=${chip.text} onClick=${edit}>
      ${chip.column ? html`<span class="mono mut">${soft(chip.column)}</span><br />${text}` : html`<span class="mono">${soft(chip.text)}</span>`}</button>
    <button class="cx" aria-label=${`Remove the filter ${chip.text}`} onClick=${drop}>×</button></div>`;
}

// ---------------------------------------------------------------------- the editor
// The columns that have all of these words, those that have them in their own name first, then in what is said of them, then
// in the name of the place they are of; and last those of which only the formula or the step that makes them has them.
function matching(columns, wanted) {
  const has = (texts) => wanted.every((w) => texts.join(" ").toLowerCase().includes(w));
  const own = (c) => c.group === "areas" ? c.name.slice(c.name.lastIndexOf(".") + 1) : c.name;
  const say = (c) => [own(c), c.says, ...c.codes.map((x) => x.label)];
  const tiers = [["In the name", (c) => has([own(c)])], ["In what it says", (c) => has(say(c))], ["Of a place of this name", (c) => has([c.name, ...say(c)])],
    ["In the formula, or the step that makes it", (c) => has([c.name, ...say(c), c.formula, ...c.steps])]];
  let left = columns;
  return tiers.map(([title, fits]) => {
    const all = left.filter(fits);
    left = left.filter((c) => !all.includes(c));
    return { title, all };
  });
}

function Editor({ run, made, table, at, filters, wrong, set, close }) {
  const list = chips(filters[table]);
  const was = at >= 0 ? list[at] : null;
  const rest = list.filter((_, i) => i !== at);
  const [columns, setColumns] = useState(null);
  const [find, setFind] = useState("");
  const [opened, setOpened] = useState([]);  // the groups that list all their columns
  const [column, setColumn] = useState(was && was.column || null);
  const [writing, setWriting] = useState(!!was && (!was.column || !!wrong[table]));
  const [text, setText] = useState(was ? was.text : "");  // the expression, as the choices below write it or as it is typed
  const [error, setError] = useState(null);
  const [told, setCount] = useState(null);  // {of, kept} or {of, error}: what the server says of the expression, and the question
  const search = useRef(null);
  const box = useRef(null);
  const cols = useRef(null);
  const typed = useRef(null);
  const others = Object.fromEntries(Object.entries(filters).filter(([t]) => !wrong[t]));  // the others that can be read: the values are counted under these
  if (rest.length) others[table] = joined(rest); else delete others[table];
  const name = rowsOf(table);
  const of = JSON.stringify([run, made, text]);  // the base can change while a filter is written
  const count = told && told.of === of ? told : null;

  useEffect(() => {
    let stop = false;
    api(`dashboard/columns?run=${q(run)}&table=${q(table)}`).then(
      (d) => { if (!stop) { setColumns(d.columns); setError(null); } }, (e) => { if (!stop) setError(String(e.message || e)); });
    return () => { stop = true; };
  }, [run, made]);
  useEffect(() => {
    if (search.current) search.current.focus();
    if (box.current) box.current.scrollIntoView({ block: "nearest" });
  }, []);
  useEffect(() => {  // the column of the filter that is changed, where the list of them starts
    const now = cols.current.querySelector("[aria-pressed=true]");
    if (now) cols.current.scrollTop = now.offsetTop - cols.current.offsetTop - 30;
  }, [columns]);
  useEffect(() => {  // how many rows the expression keeps, once the typing rests
    if (!text.trim()) { setCount(null); return; }
    let stop = false;
    const under = JSON.stringify({ ...others, [table]: joined([...rest, { text }]) });
    const timer = setTimeout(() => api(`dashboard/rows?run=${q(run)}&table=${q(table)}&filters=${q(under)}`).then(
      (d) => { if (!stop) setCount({ of, ...d }); }, (e) => { if (!stop) setCount({ of, error: String(e.message || e) }); }), 250);
    return () => { stop = true; clearTimeout(timer); };
  }, [of]);

  const wanted = find.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const found = wanted.length ? matching(columns || [], wanted) : Object.entries(GROUPS).map(([g, title]) => ({ title, all: (columns || []).filter((c) => c.group === g), link: g === "areas" }));
  const pick = (c) => {
    if (writing) { setText((t) => `${t}${t && !/[\s([]$/.test(t) ? " " : ""}${c.name}`); return; }
    if (c.name !== column) { setColumn(c.name); setText(was && was.column === c.name ? was.text : ""); }
  };
  const about = (columns || []).find((c) => c.name === column);
  const good = text.trim() && count && !count.error;
  const apply = () => { if (good) { const next = [...list]; next.splice(at >= 0 ? at : list.length, at >= 0 ? 1 : 0, { text: text.trim() }); set(table, next); } };
  return html`<div class="ceditor" ref=${box} role="group" aria-label=${was ? `Change a filter on ${name}` : `Filter ${name}`} onKeyDown=${(e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } }}>
    <div class="ccols">
      <input ref=${search} class="find" type="search" placeholder="Find a column" aria-label=${`Find a column of ${name}`} value=${find} onInput=${(e) => setFind(e.target.value)} />
      <div class="ccols-list" ref=${cols}>
        ${error ? html`<p class="error sm">${error}</p>` : !columns ? html`<p class="mut sm">Reading the columns…</p>` : null}
        ${found.map(({ title, all, link: areas }) => {
          const of = wanted.length || opened.includes(title) ? all : all.filter((c) => !c.more || c.name === column);  // the others mean little to most
          let link = null;
          return all.length ? html`<div role="group" aria-label=${title}><h4>${title}</h4>${of.map((c) => {
            const under = areas ? c.name.slice(0, c.name.lastIndexOf(".")) : null;
            const top = under !== link ? html`<p class="clink">of the <span class="mono">${soft(under)}</span></p>` : null;
            link = under;
            return html`${top}<button class="ccol-pick" aria-pressed=${!writing && c.name === column} disabled=${!!c.cannot} title=${c.cannot ? `${c.name}: ${c.cannot}` : c.steps.length ? `${c.name}, from ${among(c.steps)}` : c.name} onClick=${() => pick(c)}>
              <span class="mono">${soft(under ? c.name.slice(under.length + 1) : c.name)}</span>${c.says ? html`<span class="csays">${c.says}</span>` : c.formula ? html`<span class="csays mono">${c.formula}</span>` : null}</button>`;
          })}${of.length < all.length ? html`<button class="link sm" onClick=${() => setOpened([...opened, title])}>Show ${all.length - of.length} more</button>` : null}</div>` : null;
        })}
        ${columns && !found.some((g) => g.all.length) ? html`<p class="mut sm">No column has these words.</p>` : null}
      </div>
    </div>
    <div class="cchoose">
      <div class="cchoose-head"><div><h3>${writing ? "Your own expression" : column ? html`<span class="mono">${soft(column)}</span>` : `Which ${name}?`}</h3>
        <p class="mut sm">${!writing && about && about.says ? `${about.says[0].toUpperCase()}${about.says.slice(1)}. ` : ""}${!writing && about && about.formula ? html`Worked out as <span class="mono">${about.formula}</span>. ` : null}${REACH[table] || `Keeps these ${name} only.`}</p></div>
        <button class="link sm" onClick=${() => { setWriting(!writing); requestAnimationFrame(() => typed.current && typed.current.focus()); }}>${writing ? "Pick a column" : "Write it yourself"}</button></div>
      ${!writing && about && (about.group === "models" || about.steps.length) ? html`<p class="cown sm">A model makes this${about.steps.length ? html` (<span class="mono">${among(about.steps)}</span>)` : null}, so each run uses its own. The rows kept can differ between runs.</p>` : null}
      ${writing ? html`<label class="cwrite"><span class="mut sm">Written like the <span class="mono">where:</span> of a summary. A column on the left adds its name.</span>
          <textarea ref=${typed} class="txt" rows="3" value=${text} placeholder="income < 50000 or hhsize > 4" onInput=${(e) => setText(e.target.value)}></textarea></label>`
        : column ? html`<${Choices} key=${column} run=${run} made=${made} table=${table} column=${column} unit=${about ? about.unit : ""} others=${others} was=${was && was.column === column ? was : null} write=${setText} />`
        : html`<p class="mut">Pick a column on the left to see what it holds.</p>`}
      ${text.trim() && count && count.error ? html`<p class="error sm" role="alert">${count.error}</p>` : null}
      ${text.trim() && count ? (count.notes || []).map((n) => html`<p class="sm cwarn" role="status">${n}</p>`) : null}
      <div class="cfoot"><span class="mono cexpr">${text}</span>
        <span class="mut sm" role="status">${!text.trim() ? "" : count ? count.error ? "" : `Keeps ${whole(count.kept)} ${name}` : "Counting…"}</span>
        <button class="btn" onClick=${close}>Cancel</button><button class="btn strong" disabled=${!good} onClick=${apply}>Apply filter</button></div>
    </div>
  </div>`;
}

// the values of a column with their rows, or from and to for a number with many
function Choices({ run, made, table, column, unit, others, was, write }) {
  const [got, setGot] = useState(null);  // {of, data} or {of, error}, and the run it is of
  const [on, setOn] = useState(was && was.values || []);
  const [none, setNone] = useState(!!(was && was.empty));  // only the rows without a value
  const [ends, setEnds] = useState({ from: was && was.from ? String(was.from.value) : "", to: was && was.to ? String(was.to.value) : "" });
  const [find, setFind] = useState("");
  const of = `${run}|${made}|${table}|${column}`;
  useEffect(() => {
    let stop = false;
    api(`dashboard/values?run=${q(run)}&table=${q(table)}&column=${q(column)}&filters=${q(JSON.stringify(others))}`).then(
      (data) => { if (!stop) { learn(of, data); setGot({ of, data }); } }, (e) => { if (!stop) setGot({ of, error: String(e.message || e) }); });
    return () => { stop = true; };
  }, [of]);
  const { data, error } = got && got.of === of ? got : {};
  if (error) return html`<p class="error sm" role="alert">${error}</p>`;
  if (!data) return html`<p class="mut sm">Reading its values…</p>`;
  // rows that no filter on a value keeps
  const empty = data.empty ? html`<label class="cempty"><input type="checkbox" checked=${none} onChange=${() => { setNone(!none); setOn([]); setEnds({ from: "", to: "" }); write(none ? "" : `isnull(${column})`); }} />
    <span>Only those without a value here</span><span class="cnum mut sm">${whole(data.empty)}</span></label>` : null;
  if (!data.values) {
    const set = (k) => (e) => {
      const next = { ...ends, [k]: e.target.value };
      setNone(false);
      setEnds(next);
      const [from, to] = [next.from, next.to].map((v) => v.trim() === "" ? null : Number(v.replace(/,/g, "")));
      write(Number.isNaN(from) || Number.isNaN(to) || from !== null && to !== null && from > to ? "" : between(column, from, to, was));
    };
    const [from, to] = [ends.from, ends.to].map((v) => Number(v.replace(/,/g, "")));
    const wrong = Number.isNaN(from) || Number.isNaN(to) || ends.from.trim() && ends.to.trim() && from > to;
    return html`<div><div class="crange-in"><label>From <input class="txt" inputmode="decimal" value=${ends.from} placeholder=${data.low} onInput=${set("from")} /></label>
      <label>to <input class="txt" inputmode="decimal" value=${ends.to} placeholder=${data.high} onInput=${set("to")} /></label>
      <span class="mut sm">It runs from ${number(data.low)} to ${number(data.high)}${unit ? ` ${unit}` : ""}. Leave one empty for no limit.</span></div>
      ${wrong ? html`<p class="sm cwarn" role="alert">Type numbers, the smaller one first.</p>` : null}${empty}</div>`;
  }
  const flip = (v) => {
    const next = on.includes(v) ? on.filter((x) => x !== v) : [...on, v];
    setOn(next);
    setNone(false);
    write(next.length ? oneOf(column, data.values.map((x) => x.value).filter((x) => next.includes(x)).concat(next.filter((x) => !data.values.some((y) => y.value === x))).sort((a, b) => typeof a === "number" && typeof b === "number" ? a - b : 0)) : "");
  };
  const words = find.trim().toLowerCase();
  const missing = on.filter((v) => !data.values.some((x) => x.value === v)).map((v) => ({ value: v, said: String(v), rows: 0 }));
  const all = [...data.values, ...missing];
  const seen = all.filter((v) => !words || `${v.value} ${v.said}`.toLowerCase().includes(words));
  return html`<div class="cvals">
    ${all.length > 16 ? html`<input class="find" type="search" placeholder="Find a value" aria-label="Find a value" value=${find} onInput=${(e) => setFind(e.target.value)} />` : null}
    ${all.length ? null : html`<p class="mut sm">No row that the other filters keep has a value here.</p>`}
    <div class="cvals-list">${seen.map((v) => html`<label key=${String(v.value)}><input type="checkbox" checked=${on.includes(v.value)} onChange=${() => flip(v.value)} />
      <span>${v.said}${v.said !== String(v.value) && typeof v.value !== "boolean" ? html` <span class="mono mut csmall">${v.value}</span>` : null}</span><span class="cnum mut sm">${whole(v.rows)}</span></label>`)}</div>
    ${empty}
    ${data.more ? html`<p class="mut sm">${whole(data.more)} rarer values are not listed. Write the expression yourself to use one.</p>` : null}
  </div>`;
}
const among = (steps) => steps.length > 3 ? `${steps.slice(0, 2).join(", ")} and ${steps.length - 2} more` : steps.join(", ");
const number = (v) => typeof v === "number" ? v.toLocaleString("en-US", { maximumFractionDigits: Math.abs(v) >= 100 ? 0 : 3 }).replace("-", "\u2212") : String(v);

// ---------------------------------------------------------------------- a name for the filters, in segments.yaml
// from: the segment it began as, whose place it may take; named: these are its filters, so it is that one that changes
function SaveSegment({ filters, from, named, close, onSaved }) {
  const own = from && from.own;
  const [name, setName] = useState(own ? from.name : "");
  const [about, setAbout] = useState(own ? from.description : "");
  const [plan, setPlan] = useState(null);  // the lines, as the server would write them now
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const input = useRef(null);
  const what = { name, description: about.trim(), filters, ...(named && own && name !== from.name ? { was: from.name } : {}) };
  useEffect(() => { if (input.current) { input.current.focus(); input.current.scrollIntoView({ block: "nearest" }); } }, []);
  useEffect(() => {
    if (!name) { setPlan(null); setError(null); return; }
    let stop = false;
    const timer = setTimeout(() => api("dashboard/segment", { ...what, dry: true }).then(
      (d) => { if (!stop) { setPlan({ ...d, of: JSON.stringify(what) }); setError(null); } }, (e) => { if (!stop) { setPlan(null); setError(String(e.message || e)); } }), 200);
    return () => { stop = true; clearTimeout(timer); };
  }, [name, about, JSON.stringify(filters)]);
  const ready = plan && plan.of === JSON.stringify(what) && plan.lines.length > 0 && !busy;
  const save = async () => {
    setBusy(true);
    try {
      await api("dashboard/segment", { ...what, seen: plan.seen, replace: plan.taken });
      onSaved(name);
    } catch (e) {
      setError(String(e.message || e));
      setPlan(null);
      setBusy(false);
      try { setPlan({ ...await api("dashboard/segment", { ...what, dry: true }), of: JSON.stringify(what) }); } catch (_) { /* the error above says why */ }
    }
  };
  const drop = async () => {  // the filters stay, with no name
    setBusy(true);
    try {
      const { seen } = await api("dashboard/segment", { was: from.name, dry: true });
      await api("dashboard/segment", { was: from.name, seen });
      onSaved("");
    } catch (e) { setError(String(e.message || e)); setBusy(false); }
  };
  const same = plan && !plan.lines.length;
  return html`<div class="csave" role="group" aria-label=${named ? "Change the segment" : "Save as segment"} onKeyDown=${(e) => { if (e.key === "Escape") close(); }}>
    <div class="csave-form">
      <label>Segment name <input ref=${input} class="txt" value=${name} placeholder="low_income" onInput=${(e) => { const v = e.target.value.replace(/[^A-Za-z0-9_-]+/g, "_"); e.target.value = v; setName(v); }} /></label>
      <label class="wide">What it is <input class="txt cplain" data-words value=${about} placeholder="a few words, if you like" onInput=${(e) => setAbout(e.target.value)} /></label>
      ${named ? html`<button class="btn" disabled=${busy} onClick=${drop}>Delete the segment</button>` : null}
      <button class="btn" onClick=${close}>Cancel</button>
      <button class="btn strong" disabled=${!ready} onClick=${save}>${named ? "Save the change" : plan && plan.taken ? "Replace the segment" : "Save segment"}</button>
    </div>
    ${error ? html`<p class="error sm" role="alert">${error}</p>` : null}
    ${same ? html`<p class="mut sm" role="status">To change who is in it, change the filters above, then save them under the same name.</p>`
      : plan ? html`<div><p class="mut sm" role="status">${named ? html`These lines of <span class="mono">${plan.file}</span> change:` : plan.taken ? html`<span class="mono">${plan.file}</span> has a segment of this name. These lines change:` : html`Adds to <span class="mono">${plan.file}</span>:`}</p>
      <pre class="clines">${plan.lines.map((l) => html`<span class=${l[0] === "-" ? "lost" : ""}>${l}${"\n"}</span>`)}</pre></div>` : html`<p class="mut sm">Give it a name to see the lines it adds to <span class="mono">segments.yaml</span>.</p>`}
  </div>`;
}
