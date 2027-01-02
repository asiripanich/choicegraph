// The edit of a model that an AI assistant proposes, over the table of its terms, until the person decides (ui/proposed_edits.py): each term
// as it is and as it would be, what was found when it was checked, and the three things to do with it. Nothing is saved before a press here.
// The formulas are drawn from the file's own names. Only what was asked for, and what a term is called, are the AI's words, shown as text.
import { html, useContext, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, first, leave, plural } from "./common.js";
import { piece, shown } from "./formula-pills.js";
import { Spec, useNames } from "./formula-names.js";
import { pieces } from "./syntax.js";

const TITLES = { change: (n) => `Change term ${n}`, add: () => "Add a term", switch_off: (n) => `Switch off term ${n}`, switch_on: () => "Switch on a term" };

// which pieces of each of two formulas the other does not have, by the longest run of pieces that both have
function differs(a, b) {
  const long = a.map(() => b.map(() => 0)).concat([b.map(() => 0)]).map((row) => [...row, 0]);
  for (let i = a.length - 1; i >= 0; i--) for (let j = b.length - 1; j >= 0; j--) long[i][j] = a[i].t === b[j].t ? long[i + 1][j + 1] + 1 : Math.max(long[i + 1][j], long[i][j + 1]);
  const gone = new Set(a.keys()), come = new Set(b.keys());
  for (let i = 0, j = 0; i < a.length && j < b.length;) {
    if (a[i].t === b[j].t) { gone.delete(i++); come.delete(j++); } else if (long[i + 1][j] >= long[i][j + 1]) i++; else j++;
  }
  return [gone, come];
}

function Term({ names, text, marked, how }) {
  const { view } = useContext(Spec);
  if (view === "text") return html`<code class="raw">${text}</code>`;
  const ps = pieces(text), more = (i) => `${view === "names" ? "mono" : ""}${marked.has(i) ? ` ${how}` : ""}`;
  return html`<span class="fx">${ps.map((p, i) => piece(shown(names, ps, i, view, (j) => names.piece(ps, j)), i, more(i)))}</span>`;
}

function Edit({ edit, names, model, typed, type, locked }) {
  const { do: what, term, was, now, label, starts, alike } = edit;
  const old = pieces(was), made = pieces(now), [gone, come] = what === "change" ? differs(old, made) : [new Set(), new Set()];
  const called = (code) => (model.options.find((o) => String(o.code) === code) || { name: code }).name;
  const others = starts.length && starts[0].alternative && starts.length < model.options.length;
  return html`<li class="pe-edit"><div class="pe-what"><b>${TITLES[what](term)}</b>${label ? html`<span class="mut">${label}</span>` : null}</div>
    <dl>${was && what !== "switch_on" ? html`<dt>${what === "change" ? "Now" : "Goes"}</dt><dd><${Term} names=${names} text=${was} marked=${gone} how="pe-gone" /></dd>` : null}
      ${now ? html`<dt>New</dt><dd><${Term} names=${names} text=${now} marked=${come} how="pe-new" /></dd>` : null}
      ${starts.length ? html`<dt>Starts at</dt><dd class="pe-starts">${starts.map((s, k) => html`<label>${s.alternative ? called(s.alternative) : null}
        <input type="text" inputmode="text" aria-label=${`${s.alternative ? `${called(s.alternative)}: ` : ""}starts at`} disabled=${locked} value=${typed[k] ?? s.value} onInput=${(e) => type(k, e.target.value)} /></label>`)}
        <span class="mut">${others ? "Every other alternative 0. " : ""}Proposed by the AI, not estimated.</span></dd>` : null}</dl>
    ${alike ? html`<p class="pe-warn">This term is the same for every alternative, so it changes no choice.</p>` : null}</li>`;
}

// turn: changes when there is something new to ask for; post(body, refused, to): an edit of the project, as the app sends it
export function ProposedEdit({ step, file, model, turn, post }) {
  const [it, setIt] = useState(null), [done, setDone] = useState(null), [typed, setTyped] = useState({});
  const [naming, setNaming] = useState(null), [busy, setBusy] = useState(false), [wrong, setWrong] = useState("");
  const names = useNames(model, "terms"), box = useRef(null);
  useEffect(() => {
    let here = true;
    api("proposal").then((p) => { if (here) setIt(p.number && p.state === "open" && p.step === step && (!file || p.file === file) ? p : null); }, () => {});
    return () => { here = false; };
  }, [turn, step, file, model]);
  const number = it && it.number;
  useEffect(() => { if (number) { setDone(null); setTyped({}); setNaming(null); setWrong(""); if (box.current && box.current.getBoundingClientRect().bottom > innerHeight) box.current.scrollIntoView({ block: "start" }); } }, [number]);
  const decide = async (act) => {
    if (busy || act !== "discard" && !leave()) return;
    setBusy(true);
    setWrong("");
    const out = await post({ number: it.number, turn: it.turn, act, name: naming, starts: typed }, (e) => setWrong(String(e.message || e)), "proposal");
    setBusy(false);
    if (!out) { api("proposal").then((p) => p.number === it.number && p.state === "open" && setIt(p), () => {}); return; }
    setIt(null);
    setDone(act === "discard" ? null : out);
  };
  if (done) return html`<section class="pe-done" role="status"><p>${done.state === "saved" ? html`<b>Saved to the project.</b> Undo takes back all of it.` :
    html`<b>Kept in the scenario ${done.scenario}.</b> The project is as it was. <a class="link" href="#scenarios">Open Scenarios</a>`}</p><button class="link" onClick=${() => setDone(null)}>Close</button></section>`;
  if (!it) return null;
  const many = it.edits.length;
  return html`<section class="pe-card" aria-label="A change that your AI assistant proposes" ref=${box}>
    <header role="status"><h2>Your AI assistant proposes ${plural(many, "change")}</h2><span class="mut">Nothing is saved yet</span>${it.why ? html`<p class="mut">The AI says you asked: “${it.why}”</p>` : null}</header>
    <ol class="pe-edits">${it.edits.map((e, i) => html`<${Edit} key=${`${e.do}${e.term}${e.now}`} edit=${e} names=${names} model=${model} locked=${busy}
      typed=${Object.fromEntries(e.starts.map((_, k) => [k, typed[`${i}/${k}`]]))} type=${(k, v) => setTyped({ ...typed, [`${i}/${k}`]: v })} />`)}</ol>
    <p class="pe-check">${it.stale ? html`<span class="pe-warn">${first(it.stale)}.</span>` : html`<span class="good">✓ Every name is found and the project loads.</span>`}
      ${it.shared.length ? html`<span class="mut"> Also changes ${it.shared.join(", ")}, which ${it.shared.length > 1 ? "use" : "uses"} the same terms.</span>` : null}</p>
    <footer>${wrong ? html`<p class="pe-warn" role="alert">${wrong}</p>` : null}
      ${naming === null ? html`${it.stale ? null : html`<button class="btn strong" disabled=${busy} onClick=${() => decide("save")}>Save to the project</button>
        <button class="btn" disabled=${busy} onClick=${() => setNaming(it.name)}>Try in a new scenario</button>`}<button class="btn pe-drop" disabled=${busy} onClick=${() => decide("discard")}>Discard</button>` :
        html`<form onSubmit=${(e) => { e.preventDefault(); decide("try"); }}><label>Name of the scenario <input type="text" autofocus value=${naming} disabled=${busy} onInput=${(e) => setNaming(e.target.value)} /></label>
          <button class="btn strong" disabled=${busy || !naming.trim()}>Make the scenario</button><button type="button" class="btn" disabled=${busy} onClick=${() => setNaming(null)}>Back</button></form>`}</footer></section>`;
}
