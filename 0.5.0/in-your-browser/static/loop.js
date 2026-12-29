// The page of a loop of the run order: the two limits that end it, whichever comes first, and what it keeps.
import { html, useRef } from "./vendor/preact-htm.js";
import { Box, labelOf, plural } from "./common.js";

// the loop whose page an address names (loop:<name>), and whether it names one at all
export const isLoop = (id) => !!id && id.startsWith("loop:");

// one of its settings. The next number waits until the one before is saved
export function Limit({ loop, field, label, save, wide }) {
  const last = useRef(null);  // the save before
  const had = useRef(null);  // what the next save replaces: the server refuses it when the file has something else by then
  const put = (text) => last.current = Promise.resolve(last.current).then(async () => {
    if (await save({ loop: loop.name, key: field, value: text, was: had.current })) had.current = text;
  });
  return html`<${Box} data-words=${wide || undefined} class=${wide ? "txt lsays" : "txt lim"} aria-label=${label} inputmode=${wide ? "text" : "decimal"} placeholder=${field === "demand_change" ? "off" : ""}
    value=${loop[field]} begins=${() => { had.current = loop[field]; }} save=${put} />`;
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
      <h3>Skims kept</h3>
      <div><p>The newest <${Limit} loop=${loop} field="keep_versions" label=${`Versions of the skims that loop ${loop.name} keeps`} save=${save} /> versions</p>
        <p class="mut sm">Each pass writes the travel times again, and a run keeps this many: 2 are the last and the one before. Type all to keep every one.</p></div>
      <h3>What it is for</h3>
      <div><p><${Limit} loop=${loop} field="description" label=${`What loop ${loop.name} is for`} save=${save} wide=${true} /></p>
        <p class="mut sm">In a sentence, for those who read the run order.</p></div>
      <p class="mut sm saved-in">${loop.from ? html`This project runs the <span class="mono">run:</span> of ${loop.from}. A change here copies it into your project.yaml.` :
        html`Saved in <span class="mono">run:</span> in project.yaml.`}</p>
    </div></div>`;
}
