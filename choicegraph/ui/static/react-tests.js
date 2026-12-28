// The tests of reactions.yaml, set in the app (ui/reactions.py): what each one changes, what it looks at and the range from real life
// beside it. Every key is a row as on the Project screen (setting.js); a new test and a new result have a small form.
import { html, useEffect, useState } from "./vendor/preact-htm.js";
import { api, Box, sentence, useDraft, useFirst } from "./common.js";
import { Rows, useSet } from "./setting.js";

const FILE = "reactions.yaml";
const nameOf = (text) => text.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 40).replace(/_+$/, "");
const other = (name, taken) => { let n = 2, out = name; while (taken.includes(out)) out = `${name}_${n++}`; return out; };

// open: the test whose settings show, "" for none; panels: the tables of the base run; saved(): the answer is asked for again
export function Tests({ open, setOpen, panels, edits, saved, signature }) {
  const [page, setPage] = useState(null);
  const [error, setError] = useState(null);
  const [adds, setAdds] = useState(null);  // "test", or the test that gets one more result
  const read = () => api("reactions/settings").then((p) => { setPage(p); setError(null); }, (e) => { if (!e.stopped) setError(String(e.message || e)); });
  useEffect(() => { read(); }, [signature]);
  const post = async (body) => {
    const out = await edits.post(body, (e) => setError(String(e.message || e)));
    if (out) { await read(); saved(); }
    return out;
  };
  const set = useSet(post, undefined, () => {});
  if (!page) return error ? html`<p class="error">${error}</p>` : null;
  const rows = (list) => html`<${Rows} rows=${list} changes=${edits.changes} set=${set} undo=${async (what) => { await edits.undo(what); await read(); saved(); }} open=${edits.open} />`;
  const drop = (path) => post({ op: "drop_reaction", path });
  return html`<div class="rx-tests settings">
    ${error ? html`<div class="notice" role="alert"><span>${sentence(error)}</span><button class="link" onClick=${() => setError(null)}>Close</button></div>` : null}
    ${page.tests.map((t) => { const shown = open === t.name, says = t.rows.find((r) => r.path[1] === "description").value || t.name; return html`<section key=${t.name} class=${shown ? "on" : ""}>
      <button class="rx-test" aria-expanded=${shown ? "true" : "false"} onClick=${() => { setAdds(null); setOpen(shown ? "" : t.name); }}><b>${says}</b><small class="mono">${t.name}</small></button>
      ${shown ? html`${rows(t.rows)}
        ${t.reacts.map((r) => html`<div class="rx-result" key=${r.name}><div class="shead"><h3>What reacts: ${r.name.replace(/_/g, " ")}</h3>${t.reacts.length > 1 ? html`<button class="link sm" aria-label=${`Take out ${r.name}`} onClick=${() => drop([t.name, "reacts", r.name])}>Take it out</button>` : null}</div>${rows(r.rows)}</div>`)}
        ${adds === t.name ? html`<${NewResult} panels=${panels} close=${() => setAdds(null)} add=${async (name, says) => { if (await post({ op: "new_result", test: t.name, name: other(name, t.reacts.map((r) => r.name)), says })) setAdds(null); }} />` :
          html`<div class="row-gap rx-do"><button class="btn" onClick=${() => setAdds(t.name)}>Look at one more result</button><button class="link" onClick=${() => { drop([t.name]); setOpen(""); }}>Take out this test</button></div>`}` : null}</section>`; })}
    ${page.out.length ? html`<p class="mut sm rx-left">Left out: ${page.out.map((path, i) => html`${i ? ", " : ""}<span class="mono">${path.filter((x) => x !== "reacts").join(" ")}</span> <button class="link sm" aria-label=${`Bring back ${path.at(-1)}`} onClick=${() => post({ op: "set_key", file: FILE, path, value: null })}>Bring back</button>`)}</p>` : null}
    ${adds === "test" ? html`<${NewTest} page=${page} panels=${panels} close=${() => setAdds(null)} add=${async (name, says) => { if (await post({ op: "new_reaction", name: other(name, page.taken), says })) { setAdds(null); setOpen(""); } }} />` :
      html`<div class="row-gap rx-do"><button class="btn" onClick=${() => { setOpen(""); setAdds("test"); }}>Add a test</button><span class="mut sm">Saved in <span class="mono">${page.file}</span></span></div>`}</div>`;
}

// the table that is looked at, which of its rows, and the range: {summary, rows, range}, null while it is not all there
const tableOf = (panels, name) => panels.find((p) => p.name === name);
const says = (p) => p.said && p.said.length < 60 ? p.said.replace(/\.$/, "") : p.name.replace(/_/g, " ");
const rowsOf = (p) => !p || !p.by.length ? [] : [...new Map([...p.groups, ...p.alternatives].filter((r) => r.key.at(-1) !== null).map((r) => [String(r.key.at(-1)), { value: r.key.at(-1), said: p.by.length === 1 && r.said ? r.said : String(r.key.at(-1)) }])).values()];
function Looks({ panels, form, setForm }) {
  const at = tableOf(panels, form.summary), left = rowsOf(at).filter((r) => !form.rows.includes(r.value));
  const field = (k, label) => html`<input class="sbox" inputmode="decimal" aria-label=${label} placeholder=${k === "low" ? "−0.9" : "−0.2"} value=${form[k]} onInput=${(e) => setForm({ ...form, [k]: e.target.value })} />`;
  return html`<label><span>Look at</span><select value=${form.summary} onChange=${(e) => setForm({ ...form, summary: e.target.value, rows: [] })}><option value="">Pick a table…</option>${panels.map((p) => html`<option value=${p.name}>${says(p)}</option>`)}</select></label>
    ${at && at.by.length ? html`<div class="rx-field"><span>Which rows</span><div class="row-gap">${form.rows.map((v) => html`<span class="sone mono">${v}<button aria-label=${`Take out ${v}`} onClick=${() => setForm({ ...form, rows: form.rows.filter((x) => x !== v) })}>×</button></span>`)}
      <select aria-label="Add a row" value="" onChange=${(e) => { const r = left[Number(e.target.value)]; if (r) setForm({ ...form, rows: [...form.rows, r.value] }); }}><option value="">${form.rows.length ? "Add…" : "All of them, or pick…"}</option>${left.map((r, i) => html`<option value=${i}>${r.said}</option>`)}</select></div></div>` : null}
    <div class="rx-field"><span>Range from real life</span><div class="row-gap">${field("low", "From")} to ${field("high", "to")} <span class="mut sm">if you know one</span></div></div>
    ${form.low || form.high ? html`<label><span>Who says so</span><input class="sbox left wide" value=${form.source} placeholder="the study, and its table" onInput=${(e) => setForm({ ...form, source: e.target.value })} /></label>` : null}`;
}
const LOOKS = { summary: "", rows: [], low: "", high: "", source: "" };
const number = (text) => Number(text.replace("−", "-").replace(",", ".").trim() || NaN);
function read(form, panels) {
  const range = [number(form.low), number(form.high)], none = !form.low.trim() && !form.high.trim();
  if (!form.summary || !none && !(range[0] < range[1])) return null;
  const some = tableOf(panels, form.summary).by.length && form.rows.length;
  const it = some ? String(rowsOf(tableOf(panels, form.summary)).find((r) => r.value === form.rows[0]).said) : says(tableOf(panels, form.summary));
  return { name: nameOf(it) || "result", says: { summary: form.summary, ...(some ? { rows: form.rows } : {}), ...(none ? {} : { range, ...(form.source.trim() ? { source: form.source.trim() } : {}) }) } };
}
const wrong = (form) => form.low.trim() && form.high.trim() && !(number(form.low) < number(form.high)) ? "The lower number comes first, and −0.9 is lower than −0.2." : "";

function NewResult({ panels, add, close }) {
  const [form, setForm] = useState(LOOKS);
  useDraft(form.summary || null, "result");
  const it = read(form, panels);
  return html`<div class="rx-new" onKeyDown=${(e) => { if (e.key === "Escape") close(); }}><h3>One more result</h3><${Looks} panels=${panels} form=${form} setForm=${setForm} />
    ${wrong(form) ? html`<p class="warn">${wrong(form)}</p>` : null}
    <div class="row-gap rx-do"><button class="btn strong" disabled=${!it} onClick=${() => add(it.name, it.says)}>Add</button><button class="link" onClick=${close}>Cancel</button></div></div>`;
}

function NewTest({ page, panels, add, close }) {
  const [form, setForm] = useState({ ...LOOKS, title: "", what: "", skims: "", more: "10" });
  useDraft(form.title.trim() || null, "test");
  const it = read(form, panels), by = 1 + number(form.more.replace("%", "")) / 100;
  const changes = form.what === "skims" ? form.skims.trim() && { skims: form.skims.split(",").map((s) => s.trim()).filter(Boolean) } : form.what && { constants: [form.what.slice(2)] };
  const ready = it && changes && nameOf(form.title) && by > 0 && by !== 1;
  const text = (k, more) => html`<input class="sbox left wide" value=${form[k]} onInput=${(e) => setForm({ ...form, [k]: e.target.value })} ...${more} />`;
  return html`<div class="rx-new" onKeyDown=${(e) => { if (e.key === "Escape") close(); }}><h3>A new test</h3>
    <label><span>In a few words</span>${text("title", { ref: useFirst(), placeholder: "Parking costs 10% more" })}</label>
    <label><span>What changes</span><select value=${form.what} onChange=${(e) => setForm({ ...form, what: e.target.value })}><option value="">Pick one…</option><option value="skims">skims: times, fares, distances</option><optgroup label="A constant">${page.constants.map(([n, v]) => html`<option value=${`c.${n}`}>${n}${v === null ? "" : `, now ${v}`}</option>`)}</optgroup></select></label>
    ${form.what === "skims" ? html`<label><span>Which skims</span>${text("skims", { class: "sbox left wide mono", placeholder: "*_FAR" })}<small class="mut">names without the period; * for any text</small></label>` : null}
    <label><span>By how much</span><span class="row-gap"><input class="sbox" inputmode="decimal" value=${form.more} onInput=${(e) => setForm({ ...form, more: e.target.value })} /> % more</span></label>
    <${Looks} panels=${panels} form=${form} setForm=${setForm} />
    ${wrong(form) ? html`<p class="warn">${wrong(form)}</p>` : null}
    <div class="row-gap rx-do"><button class="btn strong" disabled=${!ready} onClick=${() => add(nameOf(form.title), { description: form.title.trim(), by: Number(by.toPrecision(8)), ...changes, reacts: { [it.name]: it.says } })}>Add the test</button><button class="link" onClick=${close}>Cancel</button></div></div>`;
}
