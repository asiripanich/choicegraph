// What lint found: each problem once, with links to the steps to mend it in.
import { html, useRef, useState } from "./vendor/preact-htm.js";
import { focusOn, labelOf, plural, useAway } from "./common.js";

// here: the steps that can be opened, when that is not all of them (another flow of run:)
export function Problems({ problems, open, here }) {
  return html`<ul class="faults">${problems.map((p) => html`<li key=${p.text}>${p.steps.length ? html`In ${p.steps.map((s, i) =>
    html`${i ? " and " : ""}${here && !here.has(s) ? html`<span class="mono">${labelOf(s)}</span>` : html`<button class="slink" onClick=${() => open(s)}>${labelOf(s)}</button>`}`)}: ` : null}${p.text}</li>`)}</ul>`;
}

// what a run needs and does not find on this machine, each with the command that brings it; the page looks again by itself
// head, says: other words than those for what a run needs
export function ToGet({ items, head = "Before a run", says }) {
  const one = items.length === 1, commands = items.filter((t) => t.command).length;
  return html`<div class="fit care toget" role="status"><b>${head}</b>
    <p>${says || `A run needs ${one ? "this, and it is" : "these, and they are"} not on this machine yet.`} ${commands ? `Run ${commands > 1 ? "each command" : "the command"} in a terminal, in any folder. ` : ""}This note goes away once ${one ? "it is" : "they are"} there.</p>
    ${items.map((t) => html`<div key=${t.text}><div>${t.text[0].toUpperCase() + t.text.slice(1)}. ${t.command ? `${t.how}:` : ""}</div>
      ${t.command ? html`<${Command} text=${t.command} />` : null}</div>`)}</div>`;
}

function Command({ text }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => { try { await navigator.clipboard.writeText(text); setCopied(true); } catch (e) { setCopied(false); } };
  return html`<div class="cmd"><code>${text}</code><button class="btn" onClick=${copy}>${copied ? "Copied" : "Copy"}</button></div>`;
}

// the count in the top bar, which opens the list
export function ProblemCount({ problems, open }) {
  const [shown, setShown] = useState(false);
  const box = useRef(null);
  useAway(box, () => setShown(false));
  const go = (id) => { setShown(false); open(id); };
  return html`<span class="menus" ref=${box} onKeyDown=${(e) => { if (e.key === "Escape" && shown) focusOn(() => box.current && box.current.querySelector("button")); }}>
    <button class="nofit" aria-expanded=${shown ? "true" : "false"} onClick=${() => setShown(!shown)}>${plural(problems.length, "problem")} found</button>
    ${shown ? html`<div class="pop" role="region" aria-label="Problems"><${Problems} problems=${problems} open=${go} /></div>` : null}</span>`;
}
