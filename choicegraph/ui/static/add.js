// The page "Add a step": a step that a starter has ready, one of another starter, or a new one of a kind (add_step.py).
// Each opens a form with the place in the run; the server says first what of a ready one would not fit.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, soft, useFirst } from "./common.js";

export const ADD = "add:";  // the page's address
export const isAdd = (id) => id === ADD;

const ABOUT = {  // what each kind of new step is for
  yes_or_no: "For each person, household, tour or trip.",
  one_of_a_list: "Such as a kind of car, or a number of tours.",
  one_of_the_zones: "Such as where someone works or shops.",
  shares: "Drawn from a table, such as the purpose of a trip.",
  python: "A calculation that no kind of model does.",
};

// where the step runs: after one that the run has, by stage
function After({ places, value, set, only }) {
  const stages = [];
  for (const p of places.filter((x) => !only || x.package === only)) {
    const name = `${p.package}.${p.stage}`;
    if (!stages.length || stages[stages.length - 1].name !== name) stages.push({ name, loop: p.loop, steps: [] });
    stages[stages.length - 1].steps.push(p);
  }
  return html`<label>Runs after<select class="txt" value=${value} onChange=${(e) => set(e.target.value)}>
    ${value === null ? html`<option value="" disabled selected>pick a step</option>` : null}
    ${stages.map((s) => html`<optgroup label=${s.loop ? `${s.name}, in loop ${s.loop}` : s.name}>${s.steps.map((p) => html`<option value=${p.id} selected=${p.id === value}>${p.number} ${p.label}</option>`)}</optgroup>`)}
    ${!only || places[0].package === only ? html`<option value="" selected=${value === ""}>nothing: it runs first</option>` : null}</select></label>`;
}

// a form that opens under its row, brought into view once it is drawn, and again as it grows
function useInView(...grows) {
  const form = useRef(null);
  useEffect(() => { if (form.current) form.current.scrollIntoView({ block: "nearest" }); }, grows);
  return form;
}

// a step that is ready: its place, and what would not fit
function Ready({ row, from, places, add, close }) {
  const [after, setAfter] = useState(row.after);
  const [found, setFound] = useState(null);  // null while the server looks
  const [busy, setBusy] = useState(false);
  const form = useInView(found);
  const args = { from, name: row.name, package: row.package, after };
  useEffect(() => {
    let stop = false;
    setFound(null);
    api(`add?${new URLSearchParams(args)}`).then((r) => { if (!stop) setFound(r.problems); }, (e) => { if (!stop) setFound([String(e.message || e)]); });
    return () => { stop = true; };
  }, [after]);
  return html`<form ref=${form} class="card aform" aria-label=${`Add ${row.name}`} onSubmit=${async (e) => { e.preventDefault(); setBusy(true); if (!await add(args)) setBusy(false); }}>
    <${After} places=${places} value=${after} set=${setAfter} only=${row.package} />
    <span class="row-gap"><button class="btn strong" disabled=${busy}>${busy ? "Adding…" : "Add it"}</button><button type="button" class="btn" onClick=${close}>Cancel</button></span>
    <p class="mut sm" role="status">${from === "own" ? "" : "Its files are copied into your project. "}${found === null ? "Looking whether it would fit…" :
      found.length ? `It would not fit yet. Put ${found.length === 1 ? "this" : "these"} right, now or once it is in the run:` : "It fits here."}</p>
    ${found && found.length ? html`<ul>${found.map((t) => html`<li>${t}</li>`)}</ul>` : null}</form>`;
}

// a new step: a name, what it is about, and what its kind asks for
function Blank({ kind, tables, places, add, close }) {
  const own = tables.filter((t) => !/_alts$|_bundles$/.test(t.name));
  const zones = tables.filter((t) => t.numbers.length);
  const [f, setF] = useState({ name: "", says: "", options: "", who: own.some((t) => t.name === "persons") ? "persons" : own[0].name,
    where: zones.some((t) => t.name === "zones") ? "zones" : (zones[0] || { name: "" }).name, size: "", by: "", after: null });  // no place by itself: the last step of a run writes its tables
  const [busy, setBusy] = useState(false);
  const box = useFirst();
  const form = useInView();
  const put = (key) => (e) => { const v = e.target.value; setF((old) => ({ ...old, [key]: v })); };
  const pick = (key, label, names, none) => html`<label>${label}<select class="txt" value=${f[key]} onChange=${put(key)}>${none ? html`<option value="">${none}</option>` : null}${names.map((n) => html`<option value=${n} selected=${n === f[key]}>${n}</option>`)}</select></label>`;
  const listed = kind === "one_of_a_list" || kind === "shares";
  const table = tables.find((t) => t.name === f.who) || { codes: {} };
  const sizes = (tables.find((t) => t.name === f.where) || { numbers: [] }).numbers;
  const ready = f.name.trim() && f.after !== null && (!listed || f.options.split(",").filter((x) => x.trim()).length > 1) && (kind !== "one_of_the_zones" || f.size);
  return html`<form ref=${form} class="card aform" aria-label="New step" onSubmit=${async (e) => { e.preventDefault(); setBusy(true); if (!await add({ from: "blank", kind, ...f, name: f.name.trim() })) setBusy(false); }}>
    <label>Its name<input ref=${box} class="txt" spellcheck="false" placeholder="owns_ebike" value=${f.name} onInput=${put("name")} /></label>
    <label class="long">What it decides<input class="txt" placeholder="Each person owns an e-bike, or not." value=${f.says} onInput=${put("says")} /></label>
    ${pick("who", kind === "python" ? "A column for each of the" : "Who chooses", own.map((t) => t.name))}
    ${listed ? html`<label>The options, with a comma between<input class="txt" spellcheck="false" placeholder="none, one, two_or_more" value=${f.options} onInput=${put("options")} /></label>` : null}
    ${kind === "shares" ? pick("by", "Other shares for each", Object.keys(table.codes), "the same for all") : null}
    ${kind === "one_of_the_zones" ? html`${pick("where", "One of the", zones.map((t) => t.name))}${pick("size", "What draws people there", sizes, "pick a column")}` : null}
    <${After} places=${places} value=${f.after} set=${(v) => setF((old) => ({ ...old, after: v }))} />
    <span class="row-gap"><button class="btn strong" disabled=${!ready || busy}>${busy ? "Adding…" : "Add it"}</button><button type="button" class="btn" onClick=${close}>Cancel</button></span>
    <p class="mut sm">${kind === "python" ? "The app writes a small Python file to fill in, and the names of what it reads and writes." :
      "It starts with one term or an even share, and its page opens for you to fill in."}</p></form>`;
}

export function AddPage({ reads, add }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [shown, setShown] = useState(null);  // the row whose form is open
  useEffect(() => {
    let stop = false;
    api("add").then((d) => { if (!stop) { setData((old) => d.error && old ? old : d); setError(d.error); } }, (e) => { if (!stop && !e.stopped) setError(String(e.message || e)); });
    return () => { stop = true; };
  }, [reads]);
  const head = html`<div class="head"><h1>Add a step</h1><p class="mut say">A model or a calculation that this run does not have yet.</p></div>`;
  if (!data || data.error) return html`${head}<div class="sheet"><div class="addstep">${error ? html`<p class="error">${error}</p>` : html`<p class="mut">Looking at what there is…</p>`}</div></div>`;
  const line = (id, name, says, mono, form) => html`<div class="addrow" key=${id}><span class=${`nm${mono ? " mono" : ""}`}>${soft(name)}</span><span class="says mut">${says}</span>
    <button class="btn" aria-expanded=${shown === id ? "true" : "false"} aria-label=${`Add: ${name}`} onClick=${() => setShown(shown === id ? null : id)}>Add…</button></div>${shown === id ? form : null}`;
  const close = () => setShown(null);
  const rows = (from, list) => html`<div class="aone">${list.map((r) => line(`${from} ${r.package}.${r.name}`, r.name, r.says, true,
    html`<${Ready} key=${`${from} ${r.name} form`} row=${r} from=${from} places=${data.places} add=${add} close=${close} />`))}</div>`;
  return html`${head}<div class="sheet"><div class="addstep">
    <h3>A new one</h3>
    <div class="aone">${Object.entries(data.kinds).map(([kind, name]) => line(kind, name, ABOUT[kind], false,
      html`<${Blank} key=${`${kind} form`} kind=${kind} tables=${data.tables} places=${data.places} add=${add} close=${close} />`))}</div>
    ${data.own.length ? html`<h3>Ready, and not in the run</h3>${rows("own", data.own)}` : null}
    ${data.others.map((g) => html`<h3>From the starter ${g.starter}</h3>${rows(g.starter, g.rows)}`)}
  </div></div>`;
}
