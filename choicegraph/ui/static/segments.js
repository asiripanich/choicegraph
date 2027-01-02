// The buttons that pick which segment a table shows: a purpose, a kind of person, a kind of day. What they pick stands in
// front of them, and the chosen one is violet, so that they don't read as the switch of how names show (Views in formula-pills.js).
import { html, useLayoutEffect, useRef } from "./vendor/preact-htm.js";

const MOST = 12;  // more than this many are a list

// options: [{id, name, says}], on: the id of the chosen one
export function Segments({ name, options, on, pick, inner = false }) {
  const row = useRef(null);
  useLayoutEffect(() => {  // on a phone the buttons are one row that scrolls: the chosen one is in sight
    const box = row.current, chosen = box && box.querySelector(".on");
    if (!chosen || box.scrollWidth <= box.clientWidth) return;
    const from = chosen.offsetLeft - box.scrollLeft;
    if (from < 0 || from + chosen.offsetWidth > box.clientWidth) box.scrollLeft = chosen.offsetLeft - (box.clientWidth - chosen.offsetWidth) / 2;
  }, [on]);
  if (options.length > MOST) return html`<label class="pickby"><span class="pname">${name}</span>
    <select value=${on} onChange=${(e) => pick(options[e.target.selectedIndex].id)}>${options.map((o) => html`<option value=${o.id}>${o.name}</option>`)}</select></label>`;
  return html`<div class=${`pickby${inner ? " inner" : ""}`}><span class="pname" aria-hidden="true">${name}</span>
    <div class="segs" role="group" aria-label=${name} ref=${row}>${options.map((o) => html`<button class=${`seg${o.id === on ? " on" : ""}`} aria-pressed=${o.id === on ? "true" : "false"} title=${o.says} onClick=${() => pick(o.id)}>${o.name}</button>`)}</div></div>`;
}
