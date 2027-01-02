// "Change something else" on the Scenarios screen: what no row of the sheet has yet, one kind at a time.
import { html, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, soft, useKept } from "./common.js";

const MOST = 60;  // of a long list; the search finds the others
const row = (part, name, more = {}) => ({ id: `${part}/${more.model ? `${more.model}/` : ""}${name}`, part, model: "", name, says: "", base: "", unit: "", control: { kind: "number" }, there: true, cells: {}, ...more });

// offers: what the server says a row can be of; there: the ids of the rows that are in the sheet; add(row): put one there;
// hidden: the rows that are not shown, as no scenario with a column changes them; ranges: every column is a study, which can't vary a file
export function SomethingElse({ offers, ranges, there, hidden, add, close }) {
  const kinds = [["constants", "A constant", offers.constants.length], ["coefficients", "A coefficient", offers.coefficients.length], ["skims", "A skim", offers.scales],
    ["inputs", "A table", offers.inputs.length], ["skim files", "The skim files", offers["skim files"].length], ["steps", "Shadow pricing", offers.steps.length], ["options", "An option", offers.options.length]].filter(([k, , some]) => (some || hidden.some((r) => r.part === k)) && !(ranges && (k === "inputs" || k === "skim files" || k === "steps")));
  const [picked, setKind] = useKept("scenarios kind", kinds.length ? kinds[0][0] : "");
  const kind = kinds.some(([k]) => k === picked) ? picked : kinds.length ? kinds[0][0] : "";
  const [model, setModel] = useKept("scenarios model", "");
  const [numbers, setNumbers] = useState(null);
  const [find, setFind] = useState("");
  const [error, setError] = useState(null);
  const box = useRef(null);
  const models = offers.coefficients;
  const of = models.some((m) => m.model === model) ? model : models.length ? models[0].model : "";
  useLayoutEffect(() => { box.current.scrollIntoView({ block: "nearest" }); const at = box.current.querySelector("input"); if (at) at.focus({ preventScroll: true }); }, [kind]);
  useEffect(() => {
    if (kind !== "coefficients" || !of) return;
    let stop = false;
    setNumbers(null);
    setError(null);
    api(`scenarios/numbers?model=${encodeURIComponent(of)}`).then((n) => { if (!stop) setNumbers(n); }, (e) => { if (!stop) setError(String(e.message || e)); });
    return () => { stop = true; };
  }, [kind, of]);
  const step = (models.find((m) => m.model === of) || {}).step;
  const coefficient = (n) => row("coefficients", n.name, { model: of, step, path: ["coefficients", of, n.name], base: n.base, unit: n.n > 1 ? `${n.n} numbers` : "" });
  const skim = (n) => row("skims", n, { path: ["skims", "times", n], base: "1", unit: "times", whose: true });
  const words = find.trim().toLowerCase();
  const fits = (...texts) => texts.some((t) => (t || "").toLowerCase().includes(words));
  let all;
  if (kind === "coefficients") all = (numbers ? numbers.coefficients : []).filter((c) => fits(c.name)).map((c) => c.rows.length === 1 ? { r: coefficient(c.rows[0]) } : { c });
  else if (kind === "skims") all = offers.skims.filter((n) => fits(n)).map((n) => ({ r: skim(n) }));
  else all = (offers[kind] || []).filter((o) => fits(o.name, o.says)).map((o) => ({ r: { ...o, cells: {} } }));
  all = [...hidden.filter((r) => r.part === kind && (kind !== "coefficients" || r.model === of) && fits(r.name, r.says)).map((r) => ({ r })), ...all];
  const whole = (c) => `coefficients/${of}/${c.name}`;
  const left = all.filter(({ r, c }) => !there.includes(r ? r.id : whole(c)));
  const several = (c) => api(`scenarios/row?id=${encodeURIComponent(whole(c))}`).then((r) => add({ ...r, cells: {}, below: {} }), (e) => setError(String(e.message || e)));
  const typed = kind === "skims" && find.trim() && !offers.skims.includes(find.trim()) ? find.trim() : "";
  return html`<section class="scn-else" aria-label="Change something else" ref=${box} onKeyDown=${(e) => { if (e.key === "Escape") close(); }}>
    <div class="scn-kinds"><div class="segs framed" role="group" aria-label="What to change">${kinds.map(([k, word]) => html`<button class=${`seg${k === kind ? " on" : ""}`} aria-pressed=${k === kind ? "true" : "false"} onClick=${() => { setKind(k); setFind(""); }}>${word}</button>`)}</div>
      <button class="link" onClick=${close}>Close</button></div>
    <div class="scn-find">${kind === "coefficients" ? html`<label>of <select aria-label="The model" value=${of} onChange=${(e) => setModel(e.target.value)}>${models.map((m) => html`<option value=${m.model}>${m.model}</option>`)}</select></label>` : null}
      <input class="sbox left wide" type="search" aria-label="Find" placeholder=${kind === "skims" ? "a name, or *_WAIT for all that end so" : "find by name"} value=${find} onInput=${(e) => setFind(e.target.value)}
        onKeyDown=${(e) => { if (e.key === "Enter" && typed) add(skim(typed)); }} /></div>
    ${error ? html`<p class="warn">${error}</p>` : null}
    <div class="scn-offers">
      ${typed ? html`<button class="scn-offer" onClick=${() => add(skim(typed))}><span class="mono">${soft(typed)}</span><small>every skim of this name, multiplied by a number</small></button>` : null}
      ${left.slice(0, MOST).map(({ r, c }) => c ? html`<button class="scn-offer" key=${c.name} onClick=${() => several(c)}><span class="mono">${soft(c.name)}</span><small>${c.rows[0].n > 1 ? `${c.rows[0].base}, ` : ""}${c.rows[0].n > 1 ? c.rows[0].n : c.rows.length} numbers</small></button>` :
        html`<button class="scn-offer" key=${r.id} onClick=${() => add(r)}><span class="mono">${soft(r.name)}</span><small>${[r.unit === "times" ? "" : r.base, r.unit === "times" ? "" : r.unit, r.part === "steps" ? "" : r.says].filter(Boolean).join(", ")}</small></button>`)}
      ${left.length > MOST ? html`<p class="mut sm">and ${left.length - MOST} more: type a part of the name</p>` : null}
      ${kind === "coefficients" && !numbers && !error ? html`<p class="mut sm">Reading the coefficients…</p>` : !left.length && !typed ? html`<p class="mut sm">${kind === "skims" && !find ? "The skims are not made here yet, so type the name of one." : words ? "Nothing has this in its name." : "Each of them has a row already."}</p>` : null}</div></section>`;
}
