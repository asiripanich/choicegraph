// How the share or the probability of each alternative goes up and down with one number of the choosers, were only that to change: for the two
// halves of the Explain screen (whole-model.js and household-choice.js). What comes from the server is an answer of ui/whole_model.py.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { MINUS } from "./numbers.js";
import { tall } from "./visual.js";

const HIGH = 300, LEFT = 38, TOP = 10, UNDER = 24, APART = 15;  // px: APART between two names at the right

export const percent = (x) => `${(100 * x).toFixed(x > 0 && 100 * x < 9.95 ? 1 : 0)}%`;
export const points = (x) => { const v = Math.abs(100 * x).toFixed(1); return v === "0.0" ? "0" : `${x < 0 ? MINUS : "+"}${v}`; };
const lower = (says) => /^[A-Z][a-z]/.test(says) ? says[0].toLowerCase() + says.slice(1) : says;

// $50k, 1.5, 12,000
export function amount(x, sign) {
  const a = Math.abs(x), less = x < 0 ? MINUS : "";
  if (sign && a >= 1e6) return `${less}${sign}${+(a / 1e6).toFixed(1)}M`;
  if (sign && a >= 1e4) return `${less}${sign}${+(a / 1e3).toFixed(0)}k`;
  return `${less}${sign}${a >= 1000 ? Math.round(a).toLocaleString("en-US") : +a.toPrecision(3)}`;
}

function steps(low, high, most) {
  const wide = (high - low) / most || 1, ten = 10 ** Math.floor(Math.log10(wide)), step = [1, 2, 2.5, 5, 10].map((k) => k * ten).find((k) => k >= wide * 0.999);
  const out = [];
  for (let v = Math.ceil(low / step - 1e-9) * step; v <= high + step * 1e-9; v += step) out.push(+v.toPrecision(12));
  return out;
}

// where the names stand: each by its line, none over another
function spread(ys, low, high) {
  const order = ys.map((y, i) => ({ i, y })).sort((a, b) => a.y - b.y);
  order.forEach((o, k) => { if (k) o.y = Math.max(o.y, order[k - 1].y + APART); });
  const over = order.length ? order[order.length - 1].y - high : 0;
  if (over > 0) for (let k = order.length - 1, most = high; k >= 0; k--, most -= APART) order[k].y = Math.min(order[k].y, most);
  const out = [];
  for (const o of order) out[o.i] = Math.max(o.y, low);
  return out;
}

// got: the answer; lines: [{says}]; picked: the line that stands out; pick(i), where a name can be clicked
export function Curve({ got, lines, picked, pick }) {
  const box = useRef(null), [W, setW] = useState(0), [at, setAt] = useState(null), deep = box.current ? tall(box.current, HIGH) : HIGH;  // at: the point that the pointer is nearest to
  useEffect(() => {
    const size = () => { if (box.current && box.current.clientWidth) setW(box.current.clientWidth); };
    const seen = new ResizeObserver(() => requestAnimationFrame(size));  // the next picture: the chart changes the height of its own box
    size();
    seen.observe(box.current);
    return () => seen.disconnect();
  }, []);
  useEffect(() => setAt(null), [got]);
  const { x, shares, groups = [], now } = got, right = Math.min(Math.max(...lines.map((l) => l.says.length)) * 7 + 50, Math.max(96, W * 0.32)), letters = Math.floor((right - 12) / 6.6);
  const low = x[0], high = x[x.length - 1], wide = high - low || 1;
  const rings = groups.map((g) => ({ ...g, x: Math.min(high, Math.max(low, g.at)), y: g.shares[picked] }));
  const most = Math.max(...shares.flat(), ...rings.map((g) => g.y), 0.01), ys = steps(0, most, 4), top = Math.max(most, ys[ys.length - 1]) * 1.02;
  const X = (v) => LEFT + (v - low) / wide * (W - LEFT - right), Y = (v) => TOP + (1 - v / top) * (deep - TOP - UNDER);
  const path = (i) => `M${x.map((v, j) => `${X(v).toFixed(1)},${Y(shares[j][i]).toFixed(1)}`).join("L")}`;
  const here = at === null ? null : shares[at], last = shares[shares.length - 1];
  const names = spread(lines.map((_, i) => Y(last[i])), TOP + 4, deep - UNDER);
  const near = (e) => {
    const r = box.current.getBoundingClientRect(), v = low + (e.clientX - r.left - LEFT) / (W - LEFT - right) * wide;
    setAt(x.reduce((a, b, j) => Math.abs(b - v) < Math.abs(x[a] - v) ? j : a, 0));
  };
  const order = [...lines.keys()].sort((a, b) => (a === picked) - (b === picked));  // the one that stands out is drawn over the others
  const atNow = now === null || now === undefined ? null : x.reduce((a, b, j) => Math.abs(b - now) < Math.abs(x[a] - now) ? j : a, 0);
  const short = (says, n) => says.length > n ? `${says.slice(0, n - 1).trimEnd()}…` : says;
  return html`<div class="wc" ref=${box} onPointerMove=${near} onPointerDown=${near} onPointerLeave=${(e) => e.pointerType === "mouse" && setAt(null)}>${!W ? null : html`<svg width=${W} height=${deep} role="img" aria-label=${`${lines[picked].says}: ${percent(shares[0][picked])} at ${amount(low, got.sign)}, ${percent(last[picked])} at ${amount(high, got.sign)}`}>
    ${ys.map((v) => html`<line key=${v} class="wc-grid" x1=${LEFT} x2=${W - right} y1=${Y(v)} y2=${Y(v)} /><text key=${`t${v}`} x=${LEFT - 6} y=${Y(v) + 4} text-anchor="end">${+(100 * v).toFixed(1)}%</text>`)}
    ${steps(low, high, W < 520 ? 4 : 6).map((v) => html`<text key=${`x${v}`} x=${X(v)} y=${deep - 5} text-anchor="middle">${amount(v, got.sign)}</text>`)}
    ${here ? html`<line class="wc-at" x1=${X(x[at])} x2=${X(x[at])} y1=${TOP} y2=${deep - UNDER} />` : null}
    ${order.map((i) => html`<path key=${i} class=${i === picked ? "on" : ""} d=${path(i)} />`)}
    ${rings.map((g) => html`<circle key=${g.says} class="wc-ring" cx=${X(g.x)} cy=${Y(g.y)} r="5"><title>${g.says}: ${percent(g.y)} chose it</title></circle>`)}
    ${atNow === null ? null : html`<circle class="wc-now" cx=${X(x[atNow])} cy=${Y(shares[atNow][picked])} r="6" />`}
    ${here ? html`<circle class="wc-dot" cx=${X(x[at])} cy=${Y(here[picked])} r="4" />` : null}
    ${lines.map((l, i) => html`<g key=${`n${i}`} class=${pick ? "wc-pick" : ""} onClick=${pick ? () => pick(i) : null}><title>${l.says}</title>
      <rect x=${W - right + 3} y=${names[i] - APART / 2} width=${right - 3} height=${APART} fill="transparent" /><text class=${i === picked ? "on" : ""} x=${W - right + 8} y=${names[i] + 4}>${here ? `${percent(here[i])} ` : ""}${short(l.says, letters - (here ? 6 : 0))}</text></g>`)}
  </svg>`}
    <p class="wc-read" aria-live="polite">${here ? html`<b>${amount(x[at], got.sign)}</b>: ${percent(here[picked])} ${lines[picked].says}` : "\u00a0"}</p></div>`;
}

// What may change: "If only [income] changed"
export const Changed = ({ got, set }) => html`<h2 class="wc-head">If only <select aria-label="What changes" value=${got.by} onChange=${(e) => set(e.target.value)}>
  ${got.columns.map((c) => html`<option key=${c.by} value=${c.by}>${lower(c.says)}</option>`)}</select> changed</h2>`;
export const saidOf = (got) => lower((got.columns.find((c) => c.by === got.by) || { says: "this" }).says);
