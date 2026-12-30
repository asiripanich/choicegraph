// The button over a map that opens the choice of what lies under it (ground.js): nothing, choicegraph's own quiet map, as light or dark as the app or the other way,
// OpenStreetMap, or an address of the reader's own. The quiet one has to be fetched once for each region, and only a press does that.
import { Box, useAway } from "./common.js";
import { DARK, LIGHT, NONE, OWN, paintedAs, QUIET, STREETS, wrong } from "./ground.js";
import { useDark } from "./look.js";
import { html, useRef, useState } from "./vendor/preact-htm.js";

const kindsIn = (dark) => [[NONE, "None"], [QUIET, "Quiet"], dark ? [LIGHT, "Quiet, light"] : [DARK, "Quiet, dark"], [STREETS, "OpenStreetMap"], [OWN, "Your own address"]];

// kinds: which of them there are to pick from, all if it is left out
export function GroundPicker({ choice, choose, quiet, globe, kinds }) {
  const [open, setOpen] = useState(false), box = useRef(null), dark = useDark();
  const kind = choice.kind === paintedAs(QUIET, dark) ? QUIET : choice.kind;  // one that was picked by its look, which the app has now
  useAway(box, (escaped) => {  // what has the keyboard goes away with the menu. In Safari nothing in it has it after a click
    if (escaped && box.current.querySelector(".zm-grounds")) box.current.querySelector("button").focus();
    setOpen(false);
  });
  return html`<div class="zm-ground-pick" ref=${box}>
    <button type="button" class=${kind === NONE ? "" : "on"} aria-expanded=${open ? "true" : "false"} title="A map under the zones" onClick=${() => setOpen(!open)}>Base map</button>
    ${open ? html`<div class="zm-grounds" role="group" aria-label="Base map">
      <div role="radiogroup" aria-label="What lies under the zones">${kindsIn(dark).filter(([value]) => !kinds || kinds.includes(value)).map(([value, name]) => html`<label key=${value}><input type="radio" name="ground" checked=${kind === value} onChange=${() => choose({ kind: value })} />${name}</label>`)}</div>
      ${!globe ? null : [QUIET, LIGHT, DARK].includes(kind) ? html`<${Getting} quiet=${quiet} />` : kind === STREETS ? html`<p>Your browser asks openstreetmap.org for pictures of the place you look at.</p>` : kind === OWN ? html`<${Own} choice=${choice} choose=${choose} />` : null}
    </div>` : null}
  </div>`;
}

function Getting({ quiet: { here, going, failed, can, asking, get, stop } }) {
  if (asking) return null;
  if (here) return html`<p>Kept with the project, and works without the internet.</p>`;
  if (going) return html`<div role="status"><p>Getting the map of this region… ${going.seconds} s</p>
    <progress max=${going.of || 1} value=${going.here} aria-label="Parts of the map that are here"></progress><button type="button" class="btn" onClick=${stop}>Stop</button></div>`;
  if (!can) return html`<p>A browser tab can't fetch this map. The app on your computer can.</p>`;
  return html`<div>${failed ? html`<p class="error">${failed}</p>` : null}
    <p>Not here yet. It is cut out of the open files of Overture Maps, once: about a minute and some hundred megabytes to read, of which a few are kept with the project. Only the region is asked for, and nothing of your model is sent.</p>
    <button type="button" class="btn strong" onClick=${get}>${failed ? "Try again" : "Get the map"}</button></div>`;
}

function Own({ choice, choose }) {
  const no = choice.address ? wrong(choice.address) : "";
  return html`<div>
    <label class="zm-field">Address<${Box} class="txt" value=${choice.address} placeholder="https://…/{z}/{x}/{y}.png" save=${(address) => choose({ address: address.trim() })} /></label>
    ${no ? html`<p class="error">${no}.</p>` : null}
    <label class="zm-field">Whose map it is<${Box} class="txt" data-words value=${choice.credit} placeholder="© …" save=${(credit) => choose({ credit: credit.trim() })} /></label>
    <label><input type="checkbox" checked=${choice.pale} onChange=${(e) => choose({ pale: e.target.checked })} />Make it pale, so that the colours stand out</label>
    <p>It stays in this browser, with any key in it. Follow the rules of its owner.</p></div>`;
}
