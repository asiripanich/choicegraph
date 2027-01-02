// The page that sets up what the base run is compared with: a card for each measure, with what was observed and how close
// the model has to be, and one more of shares, traffic counts or a survey. Each edit is written to
// validation/validation.yaml (ui/validation_edit.py). No value that the model gives is shown here, and none is sent.
import { html, useRef, useState } from "./vendor/preact-htm.js";
import { useAsked, useReadOnce } from "./calibrate-setup.js";
import { boxed, filed, numberIn, PickTarget } from "./calibrate-targets.js";
import { api, Box, first, Pick, plural, soft } from "./common.js";
import { ValidateNext } from "./validate.js";
import { Comparing, useValidating } from "./run-validation.js";

const LONG = 30;  // rows, or areas, that a card shows
const NOTE = "The model's own shares are not shown here, so that the limit is not set to fit them.";
const neat = (x) => String(Number(Number(x).toPrecision(10)));
const idOf = (key) => JSON.stringify(key);
const unused = (name, taken) => { const base = name.replace(/[^\w.-]+/g, "_").replace(/^[-.]+/, "") || "measure"; let out = base, k = 2; while (taken.includes(out)) out = `${base}_${k++}`; return out; };

// signature: changes with the project's files; saved(changes): an edit was written; run(): the form that runs the model;
// results(run): what was compared; toZones(): the page of the zones; toSummaries(): where a summary of the project is made
export function ValidationPage({ signature, saved, run, results, toZones, toSummaries }) {
  const [read, again] = useReadOnce(signature), left = useRef(null);
  const [error, setError] = useState(null);
  const [open, setOpen] = useState(null);  // the measure whose card is open
  const [adding, setAdding] = useState("");  // "shares", "counts" or "survey"
  const got = useAsked(read, () => api("validation/setup"));
  const job = useValidating(() => again(null));
  const it = got.said;
  if (!it) return html`<main class="page csetup"><p class="loading">${got.error || "Reading the observed data…"}</p></main>`;
  const write = async (body) => {
    setError(null);
    try {
      const out = await api("validation", body);
      left.current = out.signature;
      saved(out.changes);
      again(left.current);
      await got.next();
      return true;
    } catch (e) { setError(String(e.message || e)); return false; }
  };
  const names = it.cards.map((c) => c.name);
  const add = async (body) => { const done = await write({ op: "add", ...body }); if (done) { setAdding(""); setOpen(body.measure); } return done; };
  const shown = open === null && it.cards.length === 1 ? it.cards[0].name : open;
  return html`<main class="page csetup"><div class="cs-in va-setup">
    <div class="cs-head"><h1>Validation</h1><span class="mut">of the saved run <span class="mono">${it.run}</span></span></div>
    <${ValidateNext} state=${it} job=${job} runBase=${run} results=${results} />
    <div class="va-job"><${Comparing} job=${job} /></div>
    ${error ? html`<div class="fit bad cs-refused" role="alert"><b>Not written.</b> ${error} <button class="slink" onClick=${() => setError(null)}>Close</button></div>` : null}
    <section class="cs-part" aria-label="Observed data"><h2>Observed data</h2>
      ${it.cards.map((c) => shown === c.name ? html`<${Card} key=${c.name} c=${c} write=${write} close=${() => setOpen("")} toZones=${toZones} />` :
        html`<${Shut} key=${c.name} c=${c} open=${() => { setError(null); setOpen(c.name); }} />`)}
      ${!it.has_run && adding !== "counts" ? html`<p class="mut">Shares and totals can be added once the base has run: its rows are what they are typed beside.</p>` : null}
      ${adding === "counts" ? html`<${NewCounts} names=${names} add=${add} close=${() => setAdding("")} />` :
        adding ? html`<${NewSummary} run=${it.run_used} names=${names} surveys=${adding === "survey" ? it.surveys : null} add=${add} close=${() => setAdding("")} toZones=${toZones} toSummaries=${toSummaries} />` :
        html`<div class="cs-pick"><div class="cs-pick-head"><b>Add observed data</b></div><div class="va-kinds">
          <button disabled=${!it.has_run} onClick=${() => { setError(null); setAdding("shares"); }}><b>Shares or totals</b><span>Type or paste them, such as cars from a census</span></button>
          ${it.roads ? html`<button onClick=${() => { setError(null); setAdding("counts"); }}><b>Traffic counts</b><span>A CSV file with link, period and count</span></button>` : null}
          ${it.surveys.length ? html`<button disabled=${!it.has_run} onClick=${() => { setError(null); setAdding("survey"); }}><b>A survey project</b><span>Worked out from its homes, tours and trips. Some homes can be kept aside</span></button>` : null}
        </div></div>`}
    </section>
    ${it.aside.length ? html`<section class="cs-part" aria-label="Homes kept aside"><h2>Homes kept aside</h2>
      <div class="cs-card"><div class="va-for va-aside">${it.aside.map((s) => html`<label key=${s.path}><span>Homes of <b>${s.said}</b> that only this check sees</span>
        <select aria-label=${`Homes of ${s.said} that only this check sees`} value=${s.value || ""} onChange=${(e) => write({ op: "aside", survey: s.path, value: e.target.value })}>
          ${[["", "None"], ["1/4", "A quarter"], ["1/3", "A third"], ["1/2", "Half"], ...(s.value && !["1/4", "1/3", "1/2"].includes(s.value) ? [[s.value, s.value]] : [])].map(([v, said]) => html`<option key=${v} value=${v} selected=${v === (s.value || "")}>${said}</option>`)}</select></label>`)}</div>
      <p class="mut sm">Estimate and Calibrate leave these homes out. Run them again after a change.</p></div></section>` : null}
    <p class="mut sm">${it.file ? html`Written in <span class="mono">${soft(it.file)}</span>, each edit at once.` : html`The first one makes <span class="mono">validation/validation.yaml</span>.`}</p>
  </div></main>`;
}

const Chip = ({ c }) => c.chip ? html`<span class="chip">${c.chip}: shown, not counted</span>` : null;

const Shut = ({ c, open }) => html`<div class="cs-card va-shut" role="group" aria-label=${c.said}>
  <h3>${c.said}</h3><span class="mut sm">${c.what}<br />${c.limit}</span><${Chip} c=${c} />
  ${c.error ? html`<span class="va-bad sm">${c.error}</span>` : null}
  <button class="link" onClick=${open}>Change</button></div>`;

// ---------------------------------------------------------------------- one of the file's
function Card({ c, write, close, toZones }) {
  const [typed, setTyped] = useState(new Map());  // idOf(key) -> a value as the file has it, not saved yet
  const [turned, setTurned] = useState(null);  // the rows told apart another way, not saved yet
  const [going, setGoing] = useState(false);
  const [busy, setBusy] = useState(false);
  const counts = c.kind === "counts", share = c.kind === "shares";
  const view = turned || c;
  const value = (r) => { const at = idOf(r.key); return typed.has(at) ? typed.get(at) : turned ? "" : r.observed || ""; };
  const put = (cells) => setTyped((old) => new Map([...old, ...cells]));
  const forget = () => { setTyped(new Map()); setTurned(null); };
  const save = async () => {
    setBusy(true);
    const rows = view.rows.filter((r) => turned || typed.has(idOf(r.key))).map((r) => ({ key: r.key, cells: { target: value(r) } }));
    const done = await write(turned ? { op: "area", measure: c.name, summary: turned.summary, columns: turned.columns, rows } : { op: "rows", measure: c.name, columns: c.columns, rows });
    if (done) forget();
    setBusy(false);
  };
  const plain = !counts && !c.surveyed && !c.error;
  const filled = view.rows.filter((r) => value(r)).length;
  return html`<div class="cs-card" role="group" aria-label=${c.said}>
    <div class="cs-card-head"><h3>${c.said}</h3><span class="mut sm">${c.what}</span><${Chip} c=${c} />
      <span class="right row-gap">${going ? null : html`<button class="link" onClick=${() => setGoing(true)}>Take out</button>`}<button class="link" onClick=${close}>Close</button></span></div>
    ${going ? html`<div class="notice" role="alert"><span><b>${c.said}</b> and its numbers leave the file.</span>
      <button class="btn" onClick=${() => write({ op: "take_out", measure: c.name })}>Take it out</button><button class="btn" onClick=${() => setGoing(false)}>Keep it</button></div>` : null}
    ${c.error ? html`<div class="fit bad" role="alert">${c.error}</div>` : null}
    ${c.surveyed ? html`<p class="mut">Worked out from the survey <span class="mono">${soft(c.survey || "")}</span> when it is compared.</p>` : null}
    ${counts && c.counts ? html`<${Matched} n=${c.counts.n} unmatched=${c.counts.unmatched} />` : null}
    ${plain && share && c.summary && c.summary.share_of !== undefined ? html`<${SharesFor} table=${c.table} summary=${turned ? turned.summary : c.summary} now=${view.area} toZones=${toZones}
      turn=${(got) => { setTyped(new Map()); setTurned(got); }} was=${c.area} /> ` : null}
    ${turned ? html`<p class="mut sm">Type the new numbers, then save. They replace those that are in the file.</p>` : null}
    ${plain ? html`<${Observed} m=${view} share=${share} value=${value} put=${put} />` : null}
    ${view.more ? html`<p class="mut sm">and ${view.more.toLocaleString()} more, in the file</p>` : null}
    ${typed.size || turned ? html`<div class="cs-save"><button class="btn strong" disabled=${busy || !filled} onClick=${save}>${busy ? "Saving…" : "Save the numbers"}</button><button class="btn" onClick=${forget}>Forget them</button></div>` : null}
    <div class="cs-rows">
      <${Limit} kind=${c.kind} one=${c.counts && c.counts.one_by_one} limits=${c.limits} save=${(values) => write({ op: "set", measure: c.name, values })} />
      <label><span>Where the numbers come from</span><${Box} class="cbox wide" aria-label="Where the numbers come from" placeholder="census 2021" value=${c.source} save=${(v) => write({ op: "set", measure: c.name, values: { source: v } })} /></label>
    </div>
    ${counts ? null : html`<p class="mut sm">${NOTE}</p>`}
  </div>`;
}

const Matched = ({ n, unmatched }) => unmatched === null || unmatched === undefined ? null : html`<p class="mut">${unmatched ?
  html`${(n - unmatched).toLocaleString()} of ${n.toLocaleString()} counts are on a road of the run. <span class="va-bad">${plural(unmatched, "count")} ${unmatched === 1 ? "is" : "are"} not.</span>` :
  `All ${n.toLocaleString()} counts are on a road of the run.`}</p>`;

// ---------------------------------------------------------------------- the whole region, or each area
// was: the column the measure is told apart by now; turn(m): the rows told apart another way, null for as it is
function SharesFor({ table, summary, now, was, turn, toZones }) {
  const [error, setError] = useState(null);
  const of = summary.share_of || "";
  const got = useAsked(`${table} ${of}`, () => api(`validation/areas?${new URLSearchParams({ table, of })}`));
  const areas = got.said ? got.said.areas : [];
  const column = now ? now.column : "";
  if (!now && (summary.within || []).length) return null;  // told apart in a way of its own
  const pick = async (to) => {
    setError(null);
    if (to === (was ? was.column : "")) { turn(null); return; }
    const within = [...(summary.within || []).filter((g) => g !== column), ...(to ? [to] : [])];
    const { within: _, ...rest } = summary;
    try { turn(await api(`validation/target?${new URLSearchParams({ summary: JSON.stringify(within.length ? { ...rest, within } : rest) })}`)); }
    catch (e) { setError(String(e.message || e)); }
  };
  const label = (a) => a.zone ? `each area (${a.said})` : `each ${a.said.toLowerCase()}`;
  return html`<div class="va-for"><label><span>Shares for</span><select aria-label="Shares for" value=${column} onChange=${(e) => pick(e.target.value)}>
      <option value="">the whole region</option>
      ${column && !areas.some((a) => a.column === column) ? html`<option value=${column}>${label(now)}</option>` : null}
      ${areas.map((a) => html`<option value=${a.column}>${label(a)}</option>`)}</select></label>
    <p class="mut sm">Is your area missing? Name its column in the <button class="link" onClick=${toZones}>zones table</button>, then run the base again.</p>
    ${error ? html`<div class="fit bad" role="alert">${error}</div>` : null}</div>`;
}

// ---------------------------------------------------------------------- what was observed
// m: {rows, columns, area, table}; value(row): as the file has it; put(Map of idOf(key) -> value)
function Observed({ m, share, value, put, live }) {
  if (!m.rows.length) return html`<p class="mut">No rows yet.</p>`;
  return m.area ? html`<${ByArea} m=${m} share=${share} value=${value} put=${put} live=${live} />` : html`<${ByRow} m=${m} share=${share} value=${value} put=${put} live=${live} />`;
}

const linesOf = (e) => e.clipboardData.getData("text").replace(/\s+$/, "").split(/\r?\n/).map((l) => l.split("\t"));
// shares pasted as fractions stay so; as percent, with or without the sign, they are divided
const asFiled = (texts, share) => {
  const fractions = share && !texts.some((t) => String(t).includes("%")) && texts.every((t) => (numberIn(t) ?? 0) <= 1);
  return (t) => t === undefined || String(t).trim() === "" ? "" : filed(String(t), share && !fractions);
};
// only: nothing where the sum is as it should be, as a phone shows it under the row
const Sum = ({ values, only }) => {
  const given = values.map(numberIn).filter((v) => v !== null);
  if (!given.length) return null;
  const sum = given.reduce((a, b) => a + b, 0), off = sum > 1.000001 || given.length === values.length && sum < 0.9995;
  if (only) return off ? html`<small class="va-under va-bad">adds up to ${neat((100 * sum).toFixed(2))}%</small>` : null;
  return html`<span class=${off ? "mono va-bad" : "mono mut"}>${neat((100 * sum).toFixed(2))}%</span>`;
};

// A box of a measure not written yet: what is typed counts at once, so the words beside "Add it" are never behind it
function Live({ value, write, onPaste, ...more }) {
  const [text, setText] = useState(null);
  const paste = onPaste && ((e) => { onPaste(e); if (e.defaultPrevented) setText(null); });
  return html`<input ...${more} value=${text !== null ? text : value} onPaste=${paste} onInput=${(e) => { setText(e.target.value); write(e.target.value); }} onBlur=${() => setText(null)} />`;
}

// live: of a measure not written yet
const Cell = ({ text, share, save, label, paste, live }) => live ?
  html`<${Live} class="cbox" inputmode="decimal" aria-label=${label} value=${boxed(text, share)} write=${(v) => save(filed(v, share))} onPaste=${paste} />` :
  html`<${Box} class="cbox" inputmode="decimal" aria-label=${label} value=${boxed(text, share)} save=${async (v) => save(filed(v, share))} onPaste=${paste} />`;

function ByRow({ m, share, value, put, live }) {
  const [wide, setWide] = useState(false);  // a block of several columns was pasted
  const rows = m.rows.slice(0, LONG), more = m.rows.length - rows.length;
  const parts = [];  // rows of several columns stand under the first ones
  for (const r of rows) {
    const head = r.said.slice(0, -1).join(", "), last = parts[parts.length - 1];
    if (last && last.head === head) last.rows.push(r); else parts.push({ head, rows: [r] });
  }
  const paste = (r) => (e) => {  // a column copied from a spreadsheet fills the rows down from here
    const lines = linesOf(e), several = lines.some((l) => l.length > 2) || lines.length === 1 && lines[0].length > 1;
    setWide(several);
    if (several) { e.preventDefault(); return; }
    if (lines.length < 2) return;
    e.preventDefault();
    const at = m.rows.indexOf(r), texts = lines.map((l) => l[l.length - 1]), file = asFiled(texts, share);
    put(new Map(texts.slice(0, m.rows.length - at).map((t, k) => [idOf(m.rows[at + k].key), file(t)])));
  };
  return html`<div class="cs-table va-typed"><table>
    <thead><tr><th>${m.columns.slice(-2).join() === "lo,hi" ? "Range" : first(m.columns[m.columns.length - 1] || "Row").replace(/_/g, " ")}</th><th class="r">Observed${share ? ", %" : ""}</th></tr></thead>
    ${parts.map((p) => html`<tbody>${p.head ? html`<tr class="cs-group"><th colspan="2">${p.head}</th></tr>` : null}
      ${p.rows.map((r) => { const name = r.said.join(", "); return html`<tr key=${idOf(r.key)}><td>${first(r.said[r.said.length - 1] || "All")}</td>
        <td class="cs-cell"><${Cell} text=${value(r)} share=${share} label=${`Observed, ${name}`} save=${(v) => put(new Map([[idOf(r.key), v]]))} paste=${paste(r)} live=${live} /></td></tr>`; })}
      ${share && p.rows.length > 1 ? html`<tr class="cs-total"><td>Adds up to</td><td class="r"><${Sum} values=${m.rows.filter((r) => r.said.slice(0, -1).join(", ") === p.head).map(value)} /></td></tr>` : null}
    </tbody>`)}</table></div>
    ${wide ? html`<p class="va-bad sm" role="alert">What was pasted has several columns, so nothing was filled. ${share ? "For shares by area, first choose each area under Shares for." : "Paste one column."}</p>` : null}
    ${more ? html`<p class="mut sm">and ${plural(more, "row")} more, in the file</p>` : null}`;
}

// areas down, values across
function ByArea({ m, share, value, put, live }) {
  const [lost, setLost] = useState([]);  // the names of a pasted block that no row or column has
  const values = [], areas = new Map();
  for (const r of m.rows) {
    const [area, across] = r.key;
    if (!values.some((v) => v.key === across)) values.push({ key: across, said: r.said[1] });
    const its = areas.get(area) || { key: area, said: r.said[0], cells: new Map() };
    its.cells.set(across, r);
    areas.set(area, its);
  }
  const all = [...areas.values()], shown = all.slice(0, LONG);
  const empty = all.filter((a) => ![...a.cells.values()].some((r) => value(r))).length;
  const same = (text, its) => [its.said, its.key].some((s) => String(s).trim().toLowerCase() === String(text).trim().toLowerCase());
  // a block copied from a spreadsheet, with or without its headers: by name where it has them, else from the box it is put in
  const paste = (from, across) => (e) => {
    const lines = linesOf(e);
    if (lines.length < 2 && lines[0].length < 2) return;
    e.preventDefault();
    const headed = lines[0].slice(1).some((c) => values.some((v) => same(c, v))) && lines.slice(1).length > 0;
    const named = lines.slice(headed ? 1 : 0).every((l) => l.length > 1 && (numberIn(l[0]) === null || all.some((a) => same(l[0], a))));
    const body = lines.slice(headed ? 1 : 0).map((l) => named ? l.slice(1) : l), file = asFiled(body.flat(), share);
    const missed = [];
    const columns = headed ? lines[0].slice(named ? 1 : 0).map((c) => { const at = values.find((v) => same(c, v)); if (!at) missed.push(c); return at; })
      : values.slice(values.findIndex((v) => v.key === across));
    const cells = new Map();
    body.forEach((line, i) => {
      const area = named ? all.find((a) => same(lines[(headed ? 1 : 0) + i][0], a)) : all[all.findIndex((a) => a.key === from) + i];
      if (!area) { if (named) missed.push(lines[(headed ? 1 : 0) + i][0]); return; }
      line.forEach((text, k) => { const r = columns[k] && area.cells.get(columns[k].key); if (r) cells.set(idOf(r.key), file(text)); });
    });
    setLost([...new Set(missed.filter((x) => String(x).trim()))]);
    put(cells);
  };
  return html`<div class="cs-table va-typed"><table class="va-areas">
    <thead><tr><th rowspan="2">${first(m.area.said)}</th><th class="va-across" colspan=${values.length}>Observed${share ? ", %" : ""}, by ${String(m.columns[m.columns.length - 1]).replace(/_/g, " ")}</th>${share ? html`<th class="r va-adds" rowspan="2">Adds up to</th>` : null}</tr>
      <tr>${values.map((v) => html`<th class="r">${first(v.said)}</th>`)}</tr></thead>
    <tbody>${shown.map((a) => {
      const texts = values.map((v) => a.cells.get(v.key)).filter(Boolean).map(value);
      return html`<tr key=${a.key}><td>${a.said}${share ? html`<${Sum} values=${texts} only />` : null}</td>${values.map((v) => {
        const r = a.cells.get(v.key);
        return r ? html`<td class="cs-cell"><${Cell} text=${value(r)} share=${share} label=${`Observed, ${a.said}, ${v.said}`} save=${(x) => put(new Map([[idOf(r.key), x]]))} paste=${paste(a.key, v.key)} live=${live} /></td>` : html`<td></td>`;
      })}${share ? html`<td class="r va-adds"><${Sum} values=${texts} /></td>` : null}</tr>`;
    })}</tbody></table></div>
    <p class="mut sm">A table copied from a spreadsheet can be pasted into the first box.${empty ? ` ${plural(empty, "area")} with no numbers ${empty === 1 ? "is" : "are"} not compared.` : ""}</p>
    ${lost.length ? html`<p class="va-bad sm" role="alert">Not found, and left out: ${lost.join(", ")}. The areas here are ${shown.map((a) => a.said).join(", ")}${all.length > shown.length ? " and more" : ""}.</p>` : null}
    ${all.length > shown.length ? html`<p class="mut sm">and ${plural(all.length - shown.length, "area")} more, in the file</p>` : null}`;
}

// ---------------------------------------------------------------------- how close the model has to be
const pct = (text) => { const v = numberIn(text); return v === null ? null : `${neat(v)}%`; };

// kind: shares, totals or counts; one: of counts, each on its own; limits: as the file has them; save(values of the file);
// draft: of a measure not written yet
function Limit({ kind, one, limits, save, draft }) {
  const { tolerance, geh, rmse, at_least } = limits;
  const way = geh !== null && geh !== undefined ? "geh" : rmse !== null && rmse !== undefined ? "rmse" : "within";
  const relative = String(tolerance ?? "").includes("%") || kind !== "shares" && (tolerance === null || tolerance === undefined);
  const [chosen, setChosen] = useState(null);  // {way, relative, some} picked and not yet written
  const at = { way, relative, some: at_least !== null && at_least !== undefined, ...chosen };
  const within = at.way !== way || tolerance === null || tolerance === undefined ? "" :
    String(tolerance).includes("%") ? String(tolerance).replace("%", "") : boxed(String(tolerance), kind === "shares");
  const share = at_least === null || at_least === undefined ? "" : neat(100 * at_least);
  const written = (text, rel) => { const v = numberIn(text); return v === null ? null : rel ? `${neat(v)}%` : Number(kind === "shares" ? neat(v / 100) : neat(v)); };
  const put = async (values) => { if (await save(values) && !draft) setChosen(null); };
  const rest = (more) => ({ tolerance: null, rmse: null, at_least: at.some && share ? `${share}%` : null, ...more });
  const thing = kind === "shares" ? "share" : kind === "totals" ? "total" : one ? "count" : "sum";
  const number = (label, value, write) => draft ? html`<${Live} class="cbox va-num" inputmode="decimal" aria-label=${label} value=${value} write=${write} />` :
    html`<${Box} class="cbox va-num" inputmode="decimal" aria-label=${label} value=${value} save=${async (v) => { if (v.trim()) await write(v); }} />`;
  const most = html`<select aria-label="How many" value=${at.some ? "some" : "every"} onChange=${(e) => {
      const some = e.target.value === "some";
      setChosen({ ...chosen, some });
      if (!some && (at_least !== null && at_least !== undefined)) put({ at_least: null });
    }}><option value="every">every ${thing}</option><option value="some">at least</option></select>
    ${at.some ? html`${number("Percent of them", share, (v) => put({ at_least: pct(v) }))}<span>% of the ${thing}s</span>` : null}`;
  const how = kind === "counts" ? html`<select aria-label="How the counts are judged" value=${at.way} onChange=${(e) => setChosen({ way: e.target.value })}>
    <option value="within">each ${thing} within %</option><option value="rmse">RMSE at most</option><option value="geh">GEH at most</option></select>` : null;
  const body = at.way === "rmse" ? html`${how}${number("RMSE, percent of the mean count", way === "rmse" ? neat(100 * rmse) : "", (v) => put(rest({ rmse: pct(v), at_least: null })))}<span>% of the mean count</span>` :
    at.way === "geh" ? html`${how}${number("GEH", way === "geh" ? neat(geh) : "", (v) => put(rest({ tolerance: numberIn(v) === null ? null : `geh ${neat(numberIn(v))}`, at_least: share ? `${share}%` : null })))}
      <span>for</span>${number("Percent of the counts", share, (v) => put({ at_least: pct(v) }))}<span>% of the counts</span>` :
    kind === "counts" ? html`${how}${number(`Each ${thing} within, percent`, within, (v) => put(rest({ tolerance: pct(v) })))}<span>%</span>` :
    html`${most}<span>is within</span>${number("Within", within, (v) => put(rest({ tolerance: written(v, at.relative) })))}
      <select aria-label="Of what" value=${at.relative ? "rel" : "abs"} onChange=${(e) => {
        const rel = e.target.value === "rel";
        setChosen({ ...chosen, relative: rel });
        if (within) put(rest({ tolerance: written(within, rel) }));
      }}><option value="abs">${kind === "shares" ? "percentage points" : "in its own unit"}</option><option value="rel">% of the observed</option></select>`;
  return html`<div class="va-limit"><span>Inside when</span><span class="va-limit-of">${body}</span>
    ${at.way === "geh" ? html`<small class="mut">GEH is of vehicles an hour: a count of a period is divided by the period's hours.</small>` : null}</div>`;
}

// ---------------------------------------------------------------------- one more: shares, totals or a survey
const EMPTY = { tolerance: null, geh: null, rmse: null, at_least: null };
// limits as the page holds them for a measure not written yet, from what `save` is given
const held = (old, values) => {
  const next = { ...old };
  if ("tolerance" in values) {
    const t = values.tolerance, g = typeof t === "string" && t.startsWith("geh");
    next.tolerance = g ? null : t;
    next.geh = g ? Number(t.slice(3)) : null;
  }
  if ("rmse" in values) next.rmse = values.rmse === null ? null : numberIn(values.rmse) / 100;
  if ("at_least" in values) next.at_least = values.at_least === null ? null : numberIn(values.at_least) / 100;
  return next;
};
const toWrite = ({ tolerance, geh, rmse, at_least }) => Object.fromEntries(Object.entries({
  tolerance: geh !== null ? `geh ${geh}` : tolerance, rmse: rmse === null ? null : `${neat(100 * rmse)}%`, at_least: at_least === null ? null : `${neat(100 * at_least)}%`,
}).filter(([, v]) => v !== null));
const limited = (l) => l.tolerance !== null || l.geh !== null || l.rmse !== null;

// run: the saved run that says which rows there are; surveys: the projects to work from, null where the numbers are typed
function NewSummary({ run, names, surveys, add, close, toZones, toSummaries }) {
  const [m, setM] = useState(null);  // what target gives, and the measure's name
  const [typed, setTyped] = useState(new Map());
  const [limits, setLimits] = useState(EMPTY);
  const [source, setSource] = useState("");
  const [survey, setSurvey] = useState(surveys ? surveys[0].path : "");
  const [busy, setBusy] = useState(false);
  const got = useAsked(run, () => api(`calibration/start?${new URLSearchParams({ run })}`));
  const offers = got.said ? got.said.offers.map((o) => ({ ...o, given: false, moved_by: [""] })) : [];
  const read = (offer, more) => api(`validation/target?${new URLSearchParams({ summary: JSON.stringify({ ...offer.summary, ...more }) })}`);
  // one that is in the file can be added again, such as by area beside the whole region: it gets a name of its own
  if (!m) return got.said ? html`<${PickTarget} offers=${offers} taken=${[]} read=${read} add=${(t) => { const { written: _, ...rest } = t; setM({ ...rest, measure: unused(t.name, names), base: t.name }); }}
    close=${close} title="What are the numbers of?" named="Add observed data" />
    <p class="mut sm">Not in the list? Make it with <button class="link" onClick=${toSummaries}>New summary</button> in Results, and it shows here.</p>` : html`<p class="mut">${got.error || "Reading the base run…"}</p>`;
  const value = (r) => typed.get(idOf(r.key)) || "";
  const rows = surveys ? [] : m.rows.filter((r) => value(r)).map((r) => ({ key: r.key, cells: { target: value(r) } }));
  const sums = new Map();  // the shares of the rows that add up together
  if (m.share && !surveys) for (const r of m.rows) { const group = idOf(m.area ? r.key[0] : r.said.slice(0, -1)); sums.set(group, (sums.get(group) || 0) + (numberIn(value(r)) || 0)); }
  const lacks = !surveys && !rows.length ? "Type what was observed." : [...sums.values()].some((s) => s > 1.000001) ? "Some shares add up to more than 100%." : !limited(limits) ? "Set how close the model has to be." : !source.trim() ? "Say where the numbers come from." : !m.measure.trim() ? "Give it a name." : "";
  const plain = m.own && m.measure === m.base;  // a summary of the project, under its own name
  const make = async () => {
    setBusy(true);
    await add({ measure: m.measure.trim(), ...(plain ? {} : { summary: m.summary }), ...(surveys ? { survey } : { columns: m.columns, rows }), ...toWrite(limits), source: source.trim() });
    setBusy(false);
  };
  const turn = (got_) => {
    setTyped(new Map());
    if (!got_) return;
    const by = got_.area ? `${m.base}_by_${got_.area.column.split(".").pop()}` : m.base;
    setM({ ...m, ...got_, own: false, measure: unused(by, names) });
  };
  return html`<div class="cs-card" role="group" aria-label="New observed data">
    <div class="cs-card-head"><h3>${first(m.said || m.base)}</h3><span class="mut sm">${m.what}</span><button class="link right" onClick=${close}>Leave it out</button></div>
    ${surveys ? html`<div class="va-for"><label><span>Survey project</span><select aria-label="Survey project" value=${survey} onChange=${(e) => setSurvey(e.target.value)}>${surveys.map((s) => html`<option value=${s.path}>${s.said}</option>`)}</select></label></div>` : null}
    ${m.share && m.summary.share_of !== undefined ? html`<${SharesFor} table=${m.table} summary=${m.summary} now=${m.area} was=${null} toZones=${toZones}
      turn=${(got_) => { if (got_) turn(got_); else read({ summary: Object.fromEntries(Object.entries(m.summary).filter(([k]) => k !== "within")) }, {}).then((whole) => { setTyped(new Map()); setM({ ...m, ...whole, measure: unused(m.base, names) }); }); }} />` : null}
    ${surveys ? null : html`<${Observed} m=${m} share=${m.share} value=${value} put=${(cells) => setTyped((old) => new Map([...old, ...cells]))} live />`}
    ${m.more ? html`<p class="mut sm">and ${m.more.toLocaleString()} more rows, which are typed in the file</p>` : null}
    <div class="cs-rows">
      <${Limit} draft kind=${m.share ? "shares" : "totals"} one=${false} limits=${limits} save=${async (v) => { setLimits((old) => held(old, v)); return true; }} />
      <label><span>Where the numbers come from</span><input class="cbox wide" aria-label="Where the numbers come from" placeholder="census 2021" value=${source} onInput=${(e) => setSource(e.target.value)} /></label>
      <label><span>Name<small>Short, as the file has it.</small></span><input class="cbox wide mono" aria-label="Name" value=${m.measure} onInput=${(e) => setM({ ...m, measure: e.target.value })} /></label>
    </div>
    <p class="mut sm">${NOTE}</p>
    <div class="cs-save"><button class="btn strong" disabled=${busy || Boolean(lacks)} onClick=${make}>${busy ? "Adding…" : "Add it"}</button>${lacks ? html`<span class="mut sm">${lacks}</span>` : null}</div>
  </div>`;
}

// ---------------------------------------------------------------------- one more: traffic counts
function NewCounts({ names, add, close }) {
  const [file, setFile] = useState(null);  // {name, text, n, periods, columns, unmatched}
  const [by, setBy] = useState("");  // "": one by one
  const [limits, setLimits] = useState(EMPTY);
  const [source, setSource] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const choose = async (e) => {
    const picked = e.target.files[0];
    if (!picked) return;
    setError(null);
    try {
      const text = await picked.text(), found = await api("validation", { op: "counts", text });
      setFile({ name: picked.name, text, ...found });
      setBy("");
      setName((old) => old || unused(picked.name.replace(/\.[^.]*$/, ""), names));
    } catch (err) { setFile(null); setError(String(err.message || err)); }
  };
  const groups = file ? [...file.columns, ...(file.periods.length ? ["period"] : [])] : [];
  const columns = !by ? null : by === "period" || !file.periods.length ? [by] : [by, "period"];
  const lacks = !file ? "Choose the file." : !limited(limits) ? "Set how close the model has to be." : !source.trim() ? "Say where the numbers come from." : !name.trim() ? "Give it a name." : "";
  const make = async () => {
    setBusy(true);
    await add({ measure: name.trim(), text: file.text, ...(columns ? { by: columns } : {}), ...toWrite(limits), source: source.trim() });
    setBusy(false);
  };
  return html`<div class="cs-card" role="group" aria-label="New traffic counts">
    <div class="cs-card-head"><h3>Traffic counts</h3><button class="link right" onClick=${close}>Leave it out</button></div>
    <p><label class="va-file">A CSV file with the columns <span class="mono">link_id</span>, <span class="mono">period</span> and <span class="mono">count</span> <input type="file" accept=".csv,text/csv" onChange=${choose} /></label></p>
    ${error ? html`<div class="fit bad why" role="alert">${error}</div>` : null}
    ${file ? html`<${Matched} n=${file.n} unmatched=${file.unmatched} />
      <div class="cs-rows">
        <label><span>Compared</span><select aria-label="Compared" value=${by} onChange=${(e) => setBy(e.target.value)}><option value="">one by one</option>
          ${groups.map((g) => html`<option value=${g}>added up by ${g.replace(/_/g, " ")}${g !== "period" && file.periods.length ? " and period" : ""}</option>`)}</select></label>
        <${Limit} draft key=${by ? "sums" : "counts"} kind="counts" one=${!by} limits=${limits} save=${async (v) => { setLimits((old) => held(old, v)); return true; }} />
        <label><span>Where the numbers come from</span><input class="cbox wide" aria-label="Where the numbers come from" placeholder="traffic counts, 2023" value=${source} onInput=${(e) => setSource(e.target.value)} /></label>
        <label><span>Name<small>Short, as the file has it.</small></span><input class="cbox wide mono" aria-label="Name" value=${name} onInput=${(e) => setName(e.target.value)} /></label>
      </div>` : null}
    <div class="cs-save"><button class="btn strong" disabled=${busy || Boolean(lacks)} onClick=${make}>${busy ? "Adding…" : "Add it"}</button>${lacks ? html`<span class="mut sm">${lacks}</span>` : null}</div>
  </div>`;
}
