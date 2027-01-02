// What the names of a formula are: each in a few words, all there is to say of the one that is clicked, and the parts of a spec
// that hold a formula, one to a row.
import { html, useContext, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { labelOf } from "./common.js";
import { Formula, ofTokens, Pill, readerOf } from "./formula-pills.js";
import { Spec } from "./formula-names.js";

// where in a formula a click was: on which of its pieces; and whether the click only ended the marking of some text
export const pieceAt = (e) => { const it = e.target.closest("[data-at]"); return it ? Number(it.dataset.at) : null; };
export const marked = () => !getSelection().isCollapsed;

// a name of the model as a pill; in the view of names it is as the file has it
function NamePill({ model, name, on }) {
  const { view } = useContext(Spec), n = readerOf(model).entry(name, model.names[name]), words = view === "words";
  return html`<${Pill} look=${n.look} more=${`${on ? "on" : ""}${words ? "" : " mono"}`} title=${n.label}>${words ? n.word : n.label.replace(/^chooser\./, "")}<//>`;
}
// What a formula reads that the spec works out itself, attributes and prepared columns: a map from the name to its formulas, each once,
// more than one where they differ by option. One that is another name with the same words, people = people, says nothing and is left out
const found = new WeakMap();
export function madeIn(model, one) {
  if (!found.has(one)) {
    const all = [...new Set(one.tokens.map((t) => t.ref).filter(Boolean))].map((ref) => [ref, madeAs(model, ref)]);
    found.set(one, new Map(all.filter(([ref, its]) => its.length && !echoes(model, ref, its))));
  }
  return found.get(one);
}
const echoes = (model, ref, [one, more]) => !more && one.tokens.length === 1 && one.tokens[0].ref && model.names[one.tokens[0].ref].word === model.names[ref].word;
function madeAs(model, ref) {
  const m = model.names[ref], parts = m ? m.parts.map((i) => model.parts[i]).filter((p) => ["attributes", "prepare"].includes(p.section) && p.tokens.length) : [];
  if (parts.length) return parts.filter((p, i) => parts.findIndex((q) => q.text === p.text) === i);
  return m && m.kind === "column made for this step" && m.formula.length ? [ofTokens(m)] : [];  // the step's own spec makes it for this one
}

// ------------------------------------------------------------------ a name's formula, where the name stands in a term
// Such a name is dotted (formula-pills.js). Its formula shows in a box beside it while the mouse is on it, or once it is tapped; a second tap
// goes on to what a click there does. It stands in the sheet, whose names it is about.
const WAIT = 120, LINES = 6;  // ms, so that a mouse on its way opens nothing; and so many options in the box, each on its line
export function Pointed({ model }) {
  const own = useRef(null), again = useRef(null), [at, setAt] = useState(null), { view } = useContext(Spec);
  useLayoutEffect(() => {
    const sheet = own.current.closest(".sheet"), named = (e) => e.target.closest && e.target.closest("[data-made]");
    let on = null, shown = null, wait = 0, touch = false, finger = -1e9;
    const touched = () => { finger = performance.now(); };
    const isMouse = (e) => e.pointerType === "mouse" && performance.now() - finger > 700;  // some browsers send those of a mouse after a tap
    const show = (it) => { if (!it.isConnected) return; on = it; setAt(shown = { name: it.dataset.made, box: it.getClientRects()[0] }); };
    const hide = () => { clearTimeout(wait); if (on) { on = null; setAt(null); } };
    // a scroll that moved the name closes the box; when the step is read again the box follows its name, as long as that is there.
    // Neither stops one that is about to open: a mouse at rest does not ask twice
    const scrolled = () => {
      const now = on && on.getClientRects()[0];
      if (on && !(now && Math.abs(now.top - shown.box.top) <= 1 && Math.abs(now.left - shown.box.left) <= 1)) hide();
    };
    again.current = () => { if (on && on.isConnected && on.dataset.made) show(on); else if (on) hide(); };
    const over = (e) => {
      if (!isMouse(e) || e.buttons) return;
      const it = named(e);
      if (it === on) return;
      hide();
      if (it) wait = setTimeout(show, WAIT, it);
    };
    const away = (e) => { if (e.target === sheet && isMouse(e)) hide(); };  // not from one thing in it to the next, nor when a finger is lifted
    const down = (e) => { touch = !isMouse(e); if (!touch || named(e) !== on) hide(); };
    const click = (e) => {
      const it = touch && e.detail && named(e);  // detail: 0 for a key
      if (it && it !== on) { e.preventDefault(); e.stopPropagation(); show(it); } else hide();
    };
    const key = (e) => { if (on && e.key === "Escape") e.stopPropagation(); hide(); };
    const all = [[sheet, "pointerover", over], [sheet, "pointerleave", away], [sheet, "click", click], [window, "touchstart", touched], [window, "pointerdown", down], [window, "keydown", key], [window, "scroll", scrolled], [window, "hashchange", hide]];
    all.forEach(([where, what, does]) => where.addEventListener(what, does, true));
    return () => { clearTimeout(wait); all.forEach(([where, what, does]) => where.removeEventListener(what, does, true)); };
  }, []);
  useEffect(() => again.current(), [model, view]);
  return html`<span ref=${own} hidden></span>${at && model.names[at.name] ? html`<${MadeBox} model=${model} ...${at} />` : null}`;
}
function MadeBox({ model, name, box }) {
  const { view } = useContext(Spec), own = useRef(null), m = model.names[name], its = madeAs(model, name), [spot, setSpot] = useState(null);
  useLayoutEffect(() => {
    const { width, height } = own.current.getBoundingClientRect(), under = box.bottom + 6;
    setSpot({ left: `${Math.max(8, Math.min(box.left, innerWidth - width - 8))}px`, top: `${under + height > innerHeight - 8 && box.top > height + 14 ? box.top - height - 6 : under}px` });
  }, [name, box]);
  const heads = (model.sheet && model.sheet.columns) || [], called = (id) => (heads.find((c) => c.id === id) || { name: id }).name;
  const who = (one) => m.parts.map((i) => model.parts[i]).filter((p) => p.text === one.text).flatMap((p) => p.alternatives).map(called).join(", ");
  return html`<div class="madebox" role="tooltip" ref=${own} style=${spot || { visibility: "hidden" }}>
    <div class="madehead"><strong>${view === "words" ? readerOf(model).entry(name, m).word : m.label}</strong>${view === "words" ? html` <span class="mono mut">${m.label}</span>` : null}</div>
    ${its.length === 1 ? html`<${Plain} model=${model} one=${its[0]} />` : its.slice(0, LINES).map((one) => html`<div class="madeby" key=${one.index}><span class="mut">${who(one)}</span><${Plain} model=${model} one=${one} /></div>`)}
    ${its.length > LINES ? html`<div class="mut">and ${its.length - LINES} more</div>` : null}</div>`;
}
// a formula in grey, with no pills: it is read beside one that has them
const Plain = ({ model, one }) => html`<span class="plainly"><${Formula} model=${model} one=${one} /></span>`;

// a name in a few words, and the formula of one that the spec works out
function Brief({ model, name }) {
  const its = madeAs(model, name), made = its.length && !echoes(model, name, its) ? its : [], says = model.brief[name];
  if (made.length > 3) return html`<span class="k-op">: </span><span class="mut">a formula for each alternative</span>`;
  if (made.length > 1) return html`<span class="k-op">: </span>${made.map((one, i) => html`${i ? html`<span class="mut"> or </span>` : null}<${Plain} model=${model} one=${one} />`)}<span class="mut">, by alternative</span>`;
  const [one] = made;
  return html`${one && (says === one.text || model.names[name].parts.length > 1) ? null : html`<span class="mut">${says}</span>`}${one ? html`<span class="k-op">: </span><${Plain} model=${model} one=${one} />` : null}`;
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
