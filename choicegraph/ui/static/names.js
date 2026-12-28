// The names in an expression: coloured by what they are, and each one says what it is when it is clicked.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { labelOf } from "./common.js";

// ask(ref) opens the answer to "what is this name"; without it the names are plain text
export function Tokens({ term, ask, on }) {
  const missing = term.missing || [];
  return term.tokens.map((k) => k.ref && ask ?
    html`<button class=${`nm t-${k.kind}${k.ref === on ? " on" : ""}`} aria-expanded=${k.ref === on ? "true" : "false"}
      aria-label=${`${k.text}: show what it is`} onClick=${() => ask(k.ref)}>${k.text}</button>` :
    k.kind === "space" ? " " : html`<span class=${`t-${k.kind}${missing.includes(k.name) ? " gone" : ""}`}>${k.text}</span>`);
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
      <strong class="mono">${m.label}</strong><span class="mut sm">${m.kind}</span>
      <button class="link right" onClick=${close}>Close</button></div>
    ${m.says ? html`<div class="says">${m.says}</div>` : null}
    ${m.value !== null && !table ? html`<div class="mono value">${String(m.value)}</div>` : null}
    ${table ? html`<div class="codes">${table.map(([k, v]) => html`<span><b class="mono">${k}</b> ${String(v)}</span>`)}</div>` : null}
    ${m.formula.length ? html`<p class="expr"><${Tokens} term=${{ tokens: m.formula }} /></p>` : null}
    ${parts.length ? html`<div>${parts.map((p) => html`<${PartRow} key=${p.index} part=${p} name=${p.under || (p.section === "settings" ? p.name : "")} ask=${follow} />`)}</div>` : null}
    ${[["Written by", m.steps], ["Its rows are made by", m.rows]].map(([how, steps]) => steps.length ? html`<div class="says">${how} ${
      steps.map((s, i) => html`${i ? ", " : ""}<button class="slink" onClick=${() => open(s)}>${labelOf(s)}</button>`)}</div>` : null)}
    ${m.file ? html`<div class="says"><button class="slink" onClick=${() => open(step, m.file)}>Open ${m.file}</button></div>` : null}
  </div>`;
}

// one entry of the spec as written: its name, its expression, its line in the file. change: opens it to be edited, as label
export function PartRow({ part, name, says, ask, on, children, change, label }) {
  return html`<div class="kv" data-part=${part.index} data-id=${`${part.section}|${part.under}|${part.name}`}>
    <span class=${typeof name === "string" ? "mono kn" : "kn"}>${name}</span>
    <span class="expr">${part.tokens.length ? html`<${Tokens} term=${part} ask=${ask} on=${on} />` : part.text}
      ${says ? html`<span class="ksay">${says}</span>` : null}${children}</span>
    <span class="kl"><span title="Its line in the file">line ${part.line}</span>${change ? html`<button class="link sm" aria-label=${`Edit: ${label}`} onClick=${change}>Edit</button>` : null}</span>
  </div>`;
}
