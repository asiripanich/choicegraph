// The page of a loop of the run order: the two limits that end it, whichever comes first.
import { html, useContext, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { labelOf, plural, Stopped } from "./common.js";

// the loop whose page an address names (loop:<name>), and whether it names one at all
export const isLoop = (id) => !!id && id.startsWith("loop:");

// one of the limits: saved when the box is left, or with Enter; Escape puts back what the file says
function Limit({ loop, field, label, save }) {
  const value = loop[field];
  const [text, setText] = useState(value);
  const own = useRef(null);
  const locked = useContext(Stopped);
  useEffect(() => { setText(value); }, [value]);
  const put = async (e) => {
    const now = e.target.value;
    if (now.trim() !== value && !await save({ loop: loop.name, key: field, value: now, was: value })) setText(value);
  };
  return html`<input ref=${own} class="txt lim" aria-label=${label} spellcheck="false" inputmode="decimal" readonly=${locked}
    placeholder=${field === "demand_change" ? "off" : ""} value=${text} onInput=${(e) => setText(e.target.value)} onBlur=${put}
    onKeyDown=${(e) => { if (e.key === "Enter") e.target.blur(); if (e.key === "Escape") { setText(value); requestAnimationFrame(() => own.current && own.current.blur()); } }} />`;
}

export function LoopPage({ loop, steps, open, save }) {
  const inside = steps.slice(loop.first, loop.last + 1);
  const end = (s) => html`<button class="slink" onClick=${() => open(s.id)}>${labelOf(s.id)}</button>`;
  return html`<div class="head"><h1>${loop.name}</h1><p class="mut say">A loop: it runs ${plural(inside.length, "step")} again and again, until one of these two limits ends it.</p></div>
    <div class="sheet"><div class="looppage">
      <h3>Most passes</h3>
      <div><p>At most <${Limit} loop=${loop} field="max_iterations" label=${`Most passes of loop ${loop.name}`} save=${save} /> passes</p>
        <p class="mut sm">The loop never runs more passes than this.</p></div>
      <h3>Stop early</h3>
      <div><p>Once demand moves under <${Limit} loop=${loop} field="demand_change" label=${`Stop loop ${loop.name} once demand moves under, in percent`} save=${save} /> %</p>
        <p class="mut sm">The loop ends sooner when a pass moves less than this share of demand. Leave it empty to run every pass.</p></div>
      <h3>Its steps</h3>
      <div><p>${end(inside[0])} to ${end(inside[inside.length - 1])}</p></div>
      <p class="mut sm saved-in">${loop.from ? html`This project runs the <span class="mono">run:</span> of ${loop.from}. A change here copies it into your project.yaml.` :
        html`Saved in <span class="mono">run:</span> in project.yaml.`}</p>
    </div></div>`;
}
