// The button over a map that opens its menu: what the screen can draw on it, and the choice of what lies under it (base-map.js): nothing, the quiet map, as light or dark as the app or the other way,
// OpenStreetMap, or an address of the reader's own. It says who is asked for it.
import { Box, useAway } from "./common.js";
import { DARK, LIGHT, NONE, OWN, paintedAs, QUIET, STREETS, wrong } from "./base-map.js";
import { useDark } from "./light-dark.js";
import { html, useRef, useState } from "./vendor/preact-htm.js";

const kindsIn = (dark) => [[NONE, "None"], [QUIET, "Quiet"], dark ? [LIGHT, "Quiet, light"] : [DARK, "Quiet, dark"], [STREETS, "OpenStreetMap"], [OWN, "Your own address"]];

// layers: the switches of the screen, over the base maps. kinds: which of them there are to pick from, all if it is left out. why: why there is no map now, where the corner of the map does not say it
export function GroundPicker({ layers, choice, choose, globe, kinds, why }) {
  const [open, setOpen] = useState(false), box = useRef(null), dark = useDark();
  const kind = choice.kind === paintedAs(QUIET, dark) ? QUIET : choice.kind;  // one that was picked by its look, which the app has now
  useAway(box, (escaped) => {  // what has the keyboard goes away with the menu. In Safari nothing in it has it after a click
    if (escaped && box.current.querySelector(".zm-grounds")) box.current.querySelector("button").focus();
    setOpen(false);
  });
  return html`<div class="zm-ground-pick" ref=${box}>
    <button type="button" aria-label="Map layers" aria-expanded=${open ? "true" : "false"} title="Map layers" onClick=${() => setOpen(!open)}><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2.2 14 5.4 8 8.6 2 5.4zM2.4 8.3 8 11.3l5.6-3M2.4 11 8 14l5.6-3" /></svg></button>
    ${open ? html`<div class="zm-grounds" role="group" aria-label="Map layers">
      ${layers ? html`<div class="zm-layers">${layers}</div>` : null}
      <b>Base map</b>
      <div role="radiogroup" aria-label="Base map">${kindsIn(dark).filter(([value]) => !kinds || kinds.includes(value)).map(([value, name]) => html`<label key=${value}><input type="radio" name="ground" checked=${kind === value} onChange=${() => choose({ kind: value })} />${name}</label>`)}</div>
      ${!globe ? null : [QUIET, LIGHT, DARK].includes(kind) ? html`<p>Your browser asks openfreemap.org for these streets. With None it asks nobody.</p>` : kind === STREETS ? html`<p>Your browser asks openstreetmap.org for pictures of the place you look at.</p>` : kind === OWN ? html`<${Own} choice=${choice} choose=${choose} />` : null}
      ${why ? html`<p>${why}</p>` : null}
    </div>` : null}
  </div>`;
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
