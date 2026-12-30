// What the names of a formula are: each in a few words, all there is to say of the one that is clicked, and the parts of a spec
// that hold a formula, one to a row.
import { html, useContext, useEffect, useMemo, useRef, useState } from "./vendor/preact-htm.js";
import { labelOf } from "./common.js";
import { Formula, ofTokens, Pill, readerOf } from "./pills.js";
import { Spec } from "./vocab.js";

// where in a formula a click was: on which of its pieces; and whether the click only ended the marking of some text
export const pieceAt = (e) => { const it = e.target.closest("[data-at]"); return it ? Number(it.dataset.at) : null; };
export const marked = () => !getSelection().isCollapsed;

// a name of the model as a pill; in the view of names it is as the file has it
function NamePill({ model, name, on }) {
  const { view } = useContext(Spec), n = readerOf(model).entry(name, model.names[name]), words = view === "words";
  return html`<${Pill} look=${n.look} more=${`${on ? "on" : ""}${words ? "" : " mono"}`} title=${n.label}>${words ? n.word : n.label.replace(/^chooser\./, "")}<//>`;
}
// What a formula reads that the spec works out itself, attributes and prepared columns: [{ref, one: its formula, null where each
// option has its own}]. One that is another name with the same words, people = people, says nothing and is left out
export function madeIn(model, one) {
  const refs = [...new Set(one.tokens.map((t) => t.ref).filter(Boolean))];
  return refs.map((ref) => ({ ref, one: madeAs(model, ref) })).filter((x) => x.one !== undefined && !echoes(model, x));
}
const echoes = (model, { ref, one }) => one && one.tokens.length === 1 && one.tokens[0].ref && model.names[one.tokens[0].ref].word === model.names[ref].word;
function madeAs(model, ref) {
  const m = model.names[ref], parts = m ? m.parts.map((i) => model.parts[i]).filter((p) => ["attributes", "prepare"].includes(p.section) && p.tokens.length) : [];
  if (parts.length) return parts.every((p) => p.text === parts[0].text) ? parts[0] : null;
  return m && m.kind === "column made for this step" && m.formula.length ? ofTokens(m) : undefined;  // the step's own spec makes it for this one
}
const MADE = 3;  // so many under a term; its open row has all of them
// These under a term, so that no row has to be opened to read them: a line for each, cut off where it is long. A term that is such a
// name and nothing else goes on with its formula. open: opens the row
export function Made({ model, one, open }) {
  const { view } = useContext(Spec), all = useMemo(() => madeIn(model, one), [model, one]);
  if (!all.length) return null;
  const alone = one.text.trim() === model.names[all[0].ref].label;
  return html`<span class="made" onClick=${open && (() => { if (!marked()) open(); })}>${all.slice(0, MADE).map(({ ref, one: its }) => html`<span class="mline" key=${ref} title=${its ? `${model.names[ref].label} = ${its.text}` : null}>
      ${alone ? null : view === "text" ? html`<code class="raw">${model.names[ref].label}</code>` : html`<${NamePill} model=${model} name=${ref} />`}<span class="k-op">${alone ? "= " : ": "}</span>${its ? html`<${Formula} model=${model} one=${its} />` : html`<span class="mut">a formula for each option</span>`}</span>`)}
    ${all.length > MADE ? html`<span class="mut">and ${all.length - MADE} more</span>` : null}</span>`;
}

// a name in a few words, and the formula of one that the spec works out
function Brief({ model, name }) {
  const made = madeAs(model, name), one = made && !echoes(model, { ref: name, one: made }) ? made : null, says = model.brief[name];
  return html`${one && (says === one.text || model.names[name].parts.length > 1) ? null : html`<span class="mut">${says}</span>`}${one ? html`<span class="k-op">: </span><${Formula} model=${model} one=${one} />` : null}`;
}
// the names that some formulas read, each with what it is. ask(name): shows all there is to say; on: the one that is told
export function Briefs({ model, refs, ask, on }) {
  const [more, setMore] = useState(false), shown = more || refs.length < 10 ? refs : refs.slice(0, 8);
  return refs.length ? html`<div class="names">${shown.map((r) => html`<span class="sm" key=${r}><button class="asks" aria-expanded=${r === on ? "true" : "false"} aria-label=${`${model.names[r].label}: show what it is`} onClick=${() => ask(r)}><${NamePill} model=${model} name=${r} on=${r === on} /></button> <${Brief} model=${model} name=${r} /></span>`)}
    ${shown.length < refs.length ? html`<button class="link sm" onClick=${() => setMore(true)}>and ${refs.length - shown.length} more</button>` : null}</div>` : null;
}

// which name is asked about, and the names followed from there: {at: the place clicked in, trail: [name, ...]}
export function useAsked(model, open, step) {
  const [asked, setAsked] = useState(null);
  const ask = (at) => (ref) => setAsked((a) => a && a.at === at && a.trail.length === 1 && a.trail[0] === ref ? null : { at, trail: [ref] });
  const on = (at) => asked && asked.at === at ? asked.trail[0] : null;
  const answer = (at) => asked && asked.at === at ? html`<${Answer} model=${model} trail=${asked.trail} open=${open} step=${step}
    follow=${(ref) => setAsked({ at, trail: [...asked.trail, ref] })} back=${(n) => setAsked({ at, trail: asked.trail.slice(0, n) })}
    close=${() => setAsked(null)} />` : null;
  return { ask, on, answer };
}

// What a name is: its definition, value or place in the tables. A name in the definition opens in its place, and the
// trail at the top leads back.
function Answer({ model, trail, open, step, follow, back, close }) {
  const box = useRef(null);
  useEffect(() => { if (box.current) box.current.scrollIntoView({ block: "nearest" }); }, [trail.length]);
  const m = model.names[trail[trail.length - 1]];
  if (!m) return null;
  const parts = m.parts.map((i) => model.parts[i]);
  const table = m.value !== null && typeof m.value === "object" ? Object.entries(m.value) : null;
  return html`<div class="answer" ref=${box} role="region" aria-label=${`What ${m.label} is`}>
    <div class="answer-head">
      ${trail.slice(0, -1).map((ref, i) => html`<button class="slink" onClick=${() => back(i + 1)}>${(model.names[ref] || {}).label || ref}</button><span aria-hidden="true">/</span>`)}
      <${NamePill} model=${model} name=${trail[trail.length - 1]} /><strong class="mono">${m.label}</strong><span class="mut sm">${m.kind}</span>
      <button class="link right" onClick=${close}>Close</button></div>
    ${m.says ? html`<div class="says">${m.says}</div>` : null}
    ${m.value !== null && !table ? html`<div class="mono value">${String(m.value)}</div>` : null}
    ${table ? html`<div class="codes">${table.map(([k, v]) => html`<span><b class="mono">${k}</b> ${String(v)}</span>`)}</div>` : null}
    ${m.formula.length ? html`<p class="says"><${Formula} model=${model} one=${ofTokens(m)} /></p>` : null}
    ${parts.length ? html`<div>${parts.map((p) => html`<${PartRow} key=${p.index} model=${model} part=${p} name=${p.under || (p.section === "settings" ? p.name : "")} ask=${follow} />`)}</div>` : null}
    ${[["Written by", m.steps], ["Its rows are made by", m.rows]].map(([how, steps]) => steps.length ? html`<div class="says">${how} ${
      steps.map((s, i) => html`${i ? ", " : ""}<button class="slink" onClick=${() => open(s)}>${labelOf(s)}</button>`)}</div>` : null)}
    ${m.file ? html`<div class="says"><button class="slink" onClick=${() => open(step, m.file)}>Open ${m.file}</button></div>` : null}
  </div>`;
}

// One entry of the spec: its name, its formula, its line in the file. ask(name): a click on a name in it tells what that is.
// write(at): a click on the formula writes it, from the piece at `at`; label: what it is called then. flip: opens the row, for what
// stands under it (children)
export function PartRow({ model, part, name, says, ask, on, write, label, flip, open, children }) {
  const formula = part.tokens.length ? html`<${Formula} model=${model} one=${part} ask=${ask} on=${on} />` : html`<span class="raw">${part.text}</span>`;
  return html`<div class="kv" data-part=${part.index} data-id=${`${part.section}|${part.under}|${part.name}`}>
    <span class=${typeof name === "string" ? "mono kn" : "kn"}>${flip ? html`<button class="kflip" aria-expanded=${open ? "true" : "false"} onClick=${flip}>${name}</button>` : name}</span>
    <span class=${write ? "ft" : ""} onClick=${write ? (e) => { if (!marked()) write(pieceAt(e)); } : undefined}>${formula}${says ? html`<span class="ksay">${says}</span>` : null}</span>
    <span class="kl"><span title="Its line in the file">line ${part.line}</span>${write ? html`<button class="link sm" aria-label=${`Edit: ${label}`} onClick=${() => write()}>Edit</button>` : null}</span>
    ${children}
  </div>`;
}
