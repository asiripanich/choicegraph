// The bands that the distance to the chosen zone is shown in, for a choice model that chooses a zone: the standard ones, or even steps
// up to a maximum that a person picks. They stand in the address, d.NAME=from,maximum,step (compare-state.js), and the server counts again.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { bandsWrong, EVEN } from "./compare-state.js";

const ASKS = [["From", 0], ["Maximum", 1], ["Step", 2]];

// unit: of the distances, "" where nothing says it; now: [from, maximum, step], or null for the standard bands; set(those, or null)
export function Bands({ unit, now, set }) {
  const [typed, setTyped] = useState(null);  // what stands in the boxes while it can't be shown, or is not sent yet
  const said = JSON.stringify(now), last = useRef(EVEN);  // last: the steps to come back to after a look at the standard bands
  if (now) last.current = now;
  // the boxes follow what is shown, but keep what was typed since: the next number may be typed before the last one is counted
  useEffect(() => setTyped((t) => t && JSON.stringify(t.map(Number)) !== said ? t : null), [said]);
  const boxes = typed || (now || []).map(String);
  const read = boxes.map((x) => x.trim() === "" ? NaN : Number(x));
  const wrong = typed ? bandsWrong(read) : "";
  const send = () => { if (typed && !wrong) { if (JSON.stringify(read) === said) setTyped(null); else set(read); } };
  return html`<div class="cask" role="group" aria-label="Distance bands">
    <div class="cask-one"><span>Distance bands${unit ? html` <span class="mut">(${unit})</span>` : null}</span><div class="cviews">
      <button aria-pressed=${!now} onClick=${() => set(null)}>Standard</button>
      <button aria-pressed=${!!now} onClick=${() => now || set(last.current)}>Even steps</button></div></div>
    ${now ? html`<div class="cask-one cband">${ASKS.map(([name, k]) => html`<label key=${name}>${name} <input inputmode="decimal" autocomplete="off" value=${boxes[k]} aria-invalid=${wrong ? "true" : null}
        onInput=${(e) => setTyped(boxes.map((x, i) => i === k ? e.target.value : x))} onBlur=${send} onKeyDown=${(e) => { if (e.key === "Enter") send(); }} /></label>`)}</div>
      ${wrong ? html`<p class="error sm" role="alert">${wrong} The results still have ${now[0]} to ${now[1]} in steps of ${now[2]}.</p>` : html`<p class="mut sm">${now[0] > 0 ? `Everyone nearer than ${now[0]} is in the first band, and everyone` : "Everyone"} beyond ${now[1]} is in the last band, >${now[1]}.</p>`}` : null}</div>`;
}
