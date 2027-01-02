// What check found: each problem once, with links to the steps to mend it in.
import { html, useRef, useState } from "./vendor/preact-htm.js";
import { focusOn, labelOf, plural, useAway } from "./common.js";

// here: the steps that can be opened, when that is not all of them (another flow of run:)
export function Problems({ problems, open, here }) {
  return html`<ul class="faults">${problems.map((p) => html`<li key=${p.text}>${p.steps.length ? html`In ${p.steps.map((s, i) =>
    html`${i ? " and " : ""}${here && !here.has(s) ? html`<span class="mono">${labelOf(s)}</span>` : html`<button class="slink" onClick=${() => open(s)}>${labelOf(s)}</button>`}`)}: ` : null}${p.text}</li>`)}</ul>`;
}

// the count in the top bar, which opens the list
export function ProblemCount({ problems, open }) {
  const [shown, setShown] = useState(false);
  const box = useRef(null);
  useAway(box, () => setShown(false));
  const go = (id) => { setShown(false); open(id); };
  return html`<span class="menus" ref=${box} onKeyDown=${(e) => { if (e.key === "Escape" && shown) focusOn(() => box.current && box.current.querySelector("button")); }}>
    <button class="nofit" aria-expanded=${shown ? "true" : "false"} onClick=${() => setShown(!shown)}>${plural(problems.length, "problem")}<span class="found"> found</span></button>
    ${shown ? html`<div class="pop" role="region" aria-label="Problems"><${Problems} problems=${problems} open=${go} /></div>` : null}</span>`;
}
