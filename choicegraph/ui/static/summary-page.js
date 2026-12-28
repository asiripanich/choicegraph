// A summary: what it counts, how it divides that up, and what it says of a saved run, worked out while it is written. A new one stays on
// the page until it is saved; then it goes to the project's models/summaries.yaml (ui/summary_edit.py), and the Results screen shows it for
// every saved run.
import { html, useState } from "./vendor/preact-htm.js";
import { shownValue } from "./calibrate-targets.js";
import { numeric, useAsked } from "./calibrate-setup.js";
import { api, first, focusOn, kept, soft, useKept } from "./common.js";

const EMPTY = { name: "", description: "", from: "", where: "", kind: "share_of", share_of: "", value: "", steps: "edges", edges: "", open: true, start: "0", width: "", stat: "count", by: [] };
const KINDS = [
  ["share_of", "Shares", "How rows divide over the values of a column, such as tours by mode."],
  ["bins", "Spread", "How a number spreads over ranges, such as people by age."],
  ["stat", "One number", "A count, a total or an average, for all rows or for each group."],
];
const STATS = [["count", "How many rows"], ["sum", "The total"], ["mean", "The average"], ["min", "The smallest"], ["max", "The largest"]];
const listed = (x) => x === undefined || x === null ? [] : Array.isArray(x) ? x : [x];
const isOpen = (x) => /^\+?\.?inf$/i.test(String(x));

// a summary as its file writes it, as the page holds it
function heldOf(s) {
  const kind = KINDS.map(([k]) => k).find((k) => k in s) || "stat";
  const bins = s.bins, equal = bins && !Array.isArray(bins), edges = equal ? [] : listed(bins), open = edges.length > 0 && isOpen(edges[edges.length - 1]);
  return { ...EMPTY, description: s.description || "", from: s.from || "", where: String(s.where ?? ""), kind, share_of: s.share_of || "", value: String(s.value ?? ""), stat: s.stat || "count",
    steps: equal ? "equal" : "edges", edges: (open ? edges.slice(0, -1) : edges).join(", "), open: edges.length ? open : true, start: equal ? String(bins.start) : "0", width: equal ? String(bins.width) : "",
    by: listed(kind === "share_of" ? s.within : s.by) };
}

// and back; `lacks`: what it still needs, in words
export function written(it) {
  const by = it.by.filter(Boolean), of = { description: it.description.trim(), from: it.from, where: it.where.trim() };
  if (it.kind === "share_of") return { said: { ...of, share_of: it.share_of, within: by }, lacks: it.share_of ? "" : "Pick the column whose values are counted." };
  if (it.kind === "stat") return { said: { ...of, value: it.stat === "count" ? "" : it.value.trim(), stat: it.stat, by }, lacks: it.stat === "count" || it.value.trim() ? "" : "Say what number it is of." };
  const equal = it.steps === "equal", edges = it.edges.split(/[,;\s]+/).filter(Boolean).map(numeric);
  const bins = equal ? { start: numeric(it.start), width: numeric(it.width) } : [...edges, ...(it.open ? [".inf"] : [])];
  const lacks = !it.value.trim() ? "Say what number it is of." : equal ? it.width.trim() ? "" : "Say how wide each range is." : edges.length + it.open < 2 ? "Say where the ranges begin and end." : "";
  return { said: { ...of, value: it.value.trim(), bins, by }, lacks };
}

// name: the summary of the address, "" for a new one; signature: changes with the project's files; go(name): to another's page;
// see(run, name): to the Results screen, name: the panel that opens there; saved(changes): an edit was written
export function SummaryPage({ name, signature, go, see, saved }) {
  const [run, setRun] = useKept("summary|run", "");
  const got = useAsked(`${signature} ${run}`, () => api(`summary/start?${new URLSearchParams({ run })}`));
  if (!got.said) return html`<main class="page csetup"><p class="loading">${got.error || "Reading the project…"}</p></main>`;
  const there = got.said.summaries.find((s) => s.name === name);
  if (name && !there) return html`<main class="page csetup"><div class="cs-in"><div class="cs-head"><h1 class="mono">${name}</h1></div><p>The project has no summary of this name.</p>
    <button class="btn" onClick=${() => go("")}>+ New summary</button></div></main>`;
  const its = { start: got.said, setRun, go, see, saved };
  return there && there.kind === "python" ? html`<${Python} it=${there} ...${its} />` : html`<${Form} key=${name} name=${name} there=${there} ...${its} />`;
}

function Form({ name, there, start, setRun, go, see, saved }) {
  const stands = there ? heldOf(there.summary) : EMPTY;
  const [draft, keep] = useKept(`summary|${name}`, null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [going, setGoing] = useState(false);  // whether it is asked to be taken away
  const it = draft || { ...stands, from: stands.from || (start.tables[0] || {}).name || "" };
  const set = (change) => { keep({ ...it, ...change }); setError(null); };
  const { said, lacks } = written(it);
  const same = there && JSON.stringify(written(stands).said) === JSON.stringify(said);
  const shown = useAsked(lacks ? null : `${start.run} ${JSON.stringify(said)}`, () => api(`summary/shown?${new URLSearchParams({ run: start.run, summary: JSON.stringify(said) })}`));
  const send = async (op, more, then) => {
    setBusy(true);
    try {
      const out = await api("summary", { op, name: name || it.name, ...more });
      kept.delete(`summary|${name}`);
      saved(out.changes);
      then(out.name);
    } catch (e) { setError(String(e.message || e)); setBusy(false); }
  };
  const table = start.tables.find((t) => t.name === it.from) || { name: it.from, columns: [] };
  const needs = lacks || (!name && !it.name.trim() ? "Give it a name." : same ? "Nothing is changed yet." : "");
  const columns = html`<datalist id="summary-columns">${table.columns.map((c) => html`<option value=${c.name}>${c.says}</option>`)}</datalist>`;
  const apart = html`<${Groups} by=${it.by} columns=${table.columns.filter((c) => c.name !== (it.kind === "share_of" ? it.share_of : ""))} set=${(by) => set({ by })}
      says=${it.kind === "share_of" ? "Within each" : "For each"} small=${it.kind === "share_of" ? "The shares of each group add up to 100%." : it.kind === "stat" ? "A number for each group. None: one number, among the headline figures." : "The ranges of each group add up to 100%."} />`;
  const number = (label, small, placeholder) => html`<label><span>${label}<small>${small}</small></span><input class="cbox wide mono" list="summary-columns" placeholder=${placeholder} value=${it.value} onInput=${(e) => set({ value: e.target.value })} /></label>`;
  return html`<main class="page csetup"><div class="cs-in">
    <div class="cs-head"><h1 class=${name ? "mono" : ""}>${name || "New summary"}</h1>
      ${name ? html`<span class="right"><button class="btn" onClick=${() => setGoing(!going)}>${there.own && there.theirs ? "Undo this project's change" : "Delete"}</button></span>` : null}</div>
    <p class="mut">${name ? there.own ? html`From <span class="mono">${there.file}</span>.` : html`From a project that this one extends. A change is kept in this project.` : "A summary is a table that every run reports. Runs that are saved show it at once, with nothing run again."}</p>
    ${going ? html`<div class="notice" role="alert"><span>${there.own ? there.theirs ? "The summary is again as the project that this one extends has it." : "New runs no longer report it. Runs that were made with it keep it." : "This project's new runs leave it out. The project that it comes from keeps it."}</span>
      <button class="btn" disabled=${busy} onClick=${() => send("delete", {}, () => see(start.run, ""))}>${there.own && there.theirs ? "Undo the change" : "Delete it"}</button><button class="btn" onClick=${() => setGoing(false)}>Keep it</button></div>` : null}
    ${columns}
    <section class="cs-part" aria-label="What it counts"><h2><i>1</i>What it counts</h2>
      <div class="cs-rows">
        <label><span>The rows of</span><select value=${it.from} onChange=${(e) => set({ from: e.target.value, share_of: "", value: "", where: "", by: [] })}>${start.tables.map((t) => html`<option value=${t.name}>${first(t.name.replace(/_/g, " "))}</option>`)}</select></label>
        <label><span>Only where<small>Some of the rows, as the settings files write it. Empty: all of them.</small></span><input class="cbox wide mono" placeholder="purpose == 'work'" value=${it.where} onInput=${(e) => set({ where: e.target.value })} /></label></div></section>
    <section class="cs-part" aria-label="What it shows"><h2><i>2</i>What it shows</h2>
      <div class="cs-how" role="group" aria-label="Kind">${KINDS.map(([k, title, says]) => html`<button aria-pressed=${it.kind === k ? "true" : "false"} onClick=${() => set({ kind: k })}><b>${title}</b><span>${says}</span></button>`)}</div>
      <div class="cs-rows">${it.kind === "share_of" ? html`
          <label><span>The share of each</span><${Column} columns=${table.columns} value=${it.share_of} set=${(share_of) => set({ share_of, by: it.by.filter((c) => c !== share_of) })} /></label>`
        : it.kind === "bins" ? html`${number("The number", "A column, or a formula with several.", "distance")}
          <div><span>Its ranges</span><span class="cs-chips"><button class="cs-chip" aria-pressed=${it.steps === "edges" ? "true" : "false"} onClick=${() => set({ steps: "edges" })}>Between edges</button><button class="cs-chip" aria-pressed=${it.steps === "equal" ? "true" : "false"} onClick=${() => set({ steps: "equal" })}>All of one width</button></span></div>
          ${it.steps === "edges" ? html`<div><label for="summary-edges">The edges<small>From the lowest up, with commas between.</small></label><span class="cs-pair"><input id="summary-edges" class="cbox sm-edges" placeholder="0, 18, 40, 65" value=${it.edges} onInput=${(e) => set({ edges: e.target.value })} />
              <label><input type="checkbox" checked=${it.open} onChange=${(e) => set({ open: e.target.checked })} /> and more</label></span></div>`
            : html`<div><span>From, and how wide</span><span class="cs-pair"><input class="cbox" aria-label="From" value=${it.start} onInput=${(e) => set({ start: e.target.value })} /> <input class="cbox" aria-label="Width of each range" placeholder="5" value=${it.width} onInput=${(e) => set({ width: e.target.value })} /></span></div>`}`
        : html`<label><span>What</span><select aria-label="What" value=${it.stat} onChange=${(e) => set({ stat: e.target.value })}>${STATS.map(([k, says]) => html`<option value=${k}>${says}</option>`)}</select></label>
          ${it.stat === "count" ? null : number("Of", "A column, or a formula with several.", "distance")}`}
        ${apart}</div></section>
    <section class="cs-part" aria-label="What it says"><h2><i>3</i>What it says</h2>
      ${start.runs.length ? html`<label class="cs-run">Counted in <select value=${start.run} onChange=${(e) => setRun(e.target.value)}>${start.runs.map((r) => html`<option value=${r.name}>${r.name}</option>`)}</select></label>` : html`<p class="mut">Run the model once, and its numbers show here.</p>`}
      ${lacks ? html`<p class="mut">${lacks}</p>` : shown.error ? html`<div class="fit bad" role="status">${first(shown.error.replace(/^(the summary|summary)(?=[:.])[:.]?\s*/, ""))}</div>` : !shown.said ? html`<p class="mut">Counting…</p>` : html`<${Says} it=${shown.said} late=${shown.late} />`}</section>
    ${error ? html`<div class="fit bad" role="alert"><b>Not written.</b> ${error}</div>` : null}
    <div class="cs-foot">
      ${name ? null : html`<label>Name <input class="mono" value=${it.name} placeholder="people_by_age" onInput=${(e) => { const v = e.target.value.replace(/\W+/g, "_"); e.target.value = v; set({ name: v }); }} /></label>`}
      <label class="sm-says">What it is <input data-words value=${it.description} placeholder="a few words, if you like" onInput=${(e) => set({ description: e.target.value })} /></label>
      <button class="btn strong" disabled=${busy || Boolean(needs)} onClick=${() => send("save", { summary: said, new: !name }, (made) => see(start.run, made))}>Save the summary</button>
      ${draft && !same ? html`<button class="link" onClick=${() => { keep(null); setError(null); }}>${name ? "Back to how it was" : "Start over"}</button>` : null}
      <span class="mut sm">${needs || (name ? "Every run shows it the new way." : html`Adds a line to <span class="mono">models/summaries.yaml</span>.`)}</span></div>
  </div></main>`;
}

function Column({ columns, value, set, none = "Pick a column", ...more }) {
  const known = !value || columns.some((c) => c.name === value);
  const option = (c) => html`<option value=${c.name}>${c.name}${c.says ? ` - ${c.says.length > 60 ? `${c.says.slice(0, 58)}…` : c.says}` : ""}</option>`;
  const rest = columns.filter((c) => c.more);
  return html`<select value=${value} onChange=${(e) => set(e.target.value)} ...${more}><option value="">${none}</option>${known ? null : html`<option value=${value}>${value}</option>`}
    ${columns.filter((c) => !c.more).map(option)}${rest.length ? html`<optgroup label="More columns">${rest.map(option)}</optgroup>` : null}</select>`;
}

function Groups({ by, columns, set, says, small }) {
  return html`<div><span>${says}<small>${small}</small></span><span class="cs-chips">
    ${by.map((c) => html`<button class="cs-chip" key=${c} aria-label=${`Without ${c}`} aria-pressed="true" onClick=${(e) => { const box = e.currentTarget.parentNode; set(by.filter((o) => o !== c)); focusOn(() => box.querySelector("select")); }}>${soft(c)} ×</button>`)}
    <${Column} columns=${columns.filter((c) => !by.includes(c.name))} value="" none=${by.length ? "and each…" : "nothing"} aria-label=${says} set=${(c) => c && set([...by, c])} /></span></div>`;
}

// the rows it has in the run
function Says({ it, late }) {
  if (!it.run) return null;
  if (!it.rows.length) return html`<p class="mut">No row of the run passes.</p>`;
  const most = Math.max(...it.rows.map((r) => Math.abs(r.value || 0))) || 1, heads = [...it.groups, ...(it.of ? [it.of] : [])], bar = it.share || it.rows.length > 1;
  const again = (k, i) => k > 0 && i < heads.length - 1 && it.rows[k].said.slice(0, i + 1).join() === it.rows[k - 1].said.slice(0, i + 1).join();  // the group of the row above
  return html`<div class=${`cs-table sm-says-table${late ? " late" : ""}`}><table><thead><tr>${heads.map((h) => html`<th>${first(h)}</th>`)}<th class="r">${it.share ? "Share" : { count: "Rows", sum: "Total", mean: "Average", min: "Smallest", max: "Largest" }[it.value] || first(it.value)}</th>${bar ? html`<th class="cs-bar" aria-hidden="true"></th>` : null}</tr></thead>
    <tbody>${it.rows.map((r, k) => html`<tr>${heads.map((_, i) => html`<td class=${again(k, i) ? "again" : ""}>${first(r.said[i] ?? "")}</td>`)}<td class="r">${shownValue(r.value, it.share)}</td>${bar ? html`<td class="cs-bar" aria-hidden="true"><span><i style=${{ width: `${100 * Math.abs(r.value || 0) / most}%` }}></i></span></td>` : null}</tr>`)}</tbody></table>
    ${it.more ? html`<p class="mut sm">and ${it.more.toLocaleString("en-US")} more rows</p>` : null}</div>`;
}

function Python({ it, start, saved, see }) {
  const [error, setError] = useState(null);
  const drop = async () => { try { saved((await api("summary", { op: "delete", name: it.name })).changes); see(start.run, ""); } catch (e) { setError(String(e.message || e)); } };
  const of = [...listed(it.summary.summaries), ...listed(it.summary.reads)];
  return html`<main class="page csetup"><div class="cs-in">
    <div class="cs-head"><h1 class="mono">${it.name}</h1><span class="right"><button class="btn" onClick=${drop}>Delete</button></span></div>
    ${it.says ? html`<p>${it.says}</p>` : null}
    <p>Python code works it out: <span class="mono">${it.summary.python}</span>, from ${of.map((n, i) => html`${i ? ", " : ""}<span class="mono">${n}</span>`)}. A change to it is a change to that code.</p>
    ${error ? html`<div class="fit bad" role="alert"><b>Not written.</b> ${error}</div>` : null}
  </div></main>`;
}
