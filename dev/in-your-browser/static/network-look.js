// How the roads and the transit lines look for what they carry: their colours, their widths and the key that says what these mean. The part
// Roads and transit of the Results screen (compare-roads.js) and the map in an AI chat (chat/map.html) share it, so that a colour means the same
// in both. It asks for nothing and knows no server.
import { html } from "./vendor/preact-htm.js";
import { onPage } from "./look.js";
import { signed, whole } from "./numbers.js";

const FULL = ["#c3c5d0", "#c4aef8", "#9a6cf0", "#4c1d95"], FULL_ENDS = [70, 90, 100];  // percent of the capacity: from which on the next colour holds
export const MORE = ["#a6c5f0", "#5a90dc", "#1b54ad"], LESS = ["#f8c290", "#e2812f", "#a34505"];
const CHANGE_ENDS = [2, 10, 25];  // percent, as on the map of zones
const SAME = "#c3c5d0", KINDS = ["#6420d8", "#12a07c", "#e08a00"];  // the three types of line with the most riders on them
export const OTHER = "#8d8f9d";  // the other types

export const change = (was, now) => was ? 100 * (now - was) / was : now ? Infinity : 0;  // percent
export const step = (ends, x) => ends.filter((end) => x >= end).length;
export const percent = (x) => x === Infinity ? "new" : `${signed(x, Math.abs(x) >= 20 ? 0 : 1)}%`;

// the size that nearly all are under, so that one giant does not make the others thin
export function topOf(values) {
  const sorted = Float64Array.from(values, Math.abs).filter((v) => v > 0).sort();
  return sorted.length ? sorted[Math.min(sorted.length - 1, Math.floor(0.995 * sorted.length))] : 1;
}

// the types of line in the order of how far they carry how many, with their colours: [[type, name, colour]]
// types: a type to its name; type: that of each piece; load, long: how many each carries, and how far
export function kindsOf(types, type, load, long) {
  const far = new Map(Object.keys(types).map((t) => [t, 0]));
  type.forEach((t, i) => far.set(t, far.get(t) + load[i] * long[i]));
  return coloured([...far].sort((a, b) => b[1] - a[1]).map(([t]) => [t, types[t]]));
}
// types that are in their order already: [[type, name]]
export const coloured = (types) => types.map(([t, name], k) => [t, name, KINDS[k] || OTHER]);

// The look of each road or piece (`look` of network-map.js) and how much the widest carries. now, was: what each carries, was: null where
// nothing is compared; full: percent; kinds, type: of transit
export function looks({ now, was, full, kinds, type, usual }) {
  const top = topOf(usual || now), moved = was ? now.map((v, i) => v - was[i]) : null, most = moved ? Math.max(topOf(moved), top / 20) : top;
  if (moved) {
    const look = (i) => {
      const by = change(was[i], now[i]), k = step(CHANGE_ENDS, Math.abs(by));
      return k ? { size: Math.abs(moved[i]) / most, colour: (by > 0 ? MORE : LESS)[k - 1], over: k } : { size: 0, colour: SAME, over: 0 };
    };
    return { look, most, moved };
  }
  if (full) return { look: (i) => { const k = step(FULL_ENDS, full[i]); return { size: now[i] / most, colour: FULL[k], over: k }; }, most, moved };
  const often = new Map();  // how many pieces a type has: the rare ones lie on top
  for (const t of type) often.set(t, (often.get(t) || 0) + 1);
  const colours = new Map(kinds.map(([t, , colour]) => [t, { colour, over: -often.get(t) }]));
  return { look: (i) => now[i] ? { size: now[i] / most, ...colours.get(type[i]) } : null, most, moved };
}

// What the colours and the widest line mean. compared, onLines: what the map shows; things: vehicles or riders; kinds: of transit;
// own: the colours of a map that has others, in place of these
export const strip = (colours, ends) => html`<span class="cramp">${colours.map((c, k) => html`<span key=${c}><i style=${{ background: onPage(c) }}></i>${ends[k] === undefined ? null : html`<b>${ends[k]}</b>`}</span>`)}</span>`;
export function Key({ words: { compared, onLines, things }, kinds, most, own }) {
  const said = Number(most.toPrecision(2));
  const colours = own || (compared ? html`<div><span>Less</span>${strip([...LESS].reverse().concat(SAME, MORE), [-25, -10, -2, 2, 10, 25].map((e) => `${signed(e, 0)}%`))}<span>More</span></div>`
    : !onLines ? html`<div><span>Volume / capacity</span>${strip(FULL, FULL_ENDS.map((e) => `${e}%`))}</div>`
    : html`<div class="cnet-kinds">${kinds.filter(([, , c]) => c !== OTHER).map(([type, name, c]) => html`<span key=${type}><i style=${{ background: onPage(c) }}></i>${name}</span>`)}${kinds.length > KINDS.length ? html`<span title=${kinds.slice(KINDS.length).map((k) => k[1]).join(", ")}><i style=${{ background: onPage(OTHER) }}></i>Others</span>` : null}</div>`);
  return html`<div class="ckeys">${colours}<div class="cnet-wide"><svg width="42" height="12" viewBox="0 0 42 12" aria-hidden="true"><path d="M0 5.5 42 1V11Z" /></svg><span>${compared ? `Up to ${whole(said)} ${things} more or fewer` : own ? `Up to ${whole(said)} of these ${things}` : `Up to ${whole(said)} ${things}`}</span></div></div>`;
}
