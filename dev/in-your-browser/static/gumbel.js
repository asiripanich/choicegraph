// Gumbel, the mascot: a tile with two eyes, a Gumbel distribution and a logit curve. It acts out what the AI or choicegraph does now
// (ui/ai_at_work.py), slowly, and is a still picture for people who ask for less motion. The hill is a real Gumbel distribution: it slides
// with its location mu, and grows wider and lower, or narrower and taller, with its scale b; the curve has the same scale.
import { html, useEffect, useRef } from "./vendor/preact-htm.js";

const MU = 18.1, B = 7.9, LID = 13.9;
const FRAME = 1000 / 30, TURNS = .7;  // ms of a picture, and seconds from one movement to the next
export const SAYS = { rest: "rests", reads: "reads your project", thinks: "thinks", points: "looks where your AI assistant points", runs: "watches a run", done: "is glad: the run is done", clear: "sees a clear change", chance: "sees what could be chance", failed: "is sad: a run failed", waits: "waits for your Save" };

// a value that goes smoothly through its stops: [second, value], ...
function key(t, ...stops) {
  if (t <= stops[0][0]) return stops[0][1];
  for (let i = 1; i < stops.length; i++) if (t < stops[i][0]) { const [a, x] = stops[i - 1], [b, y] = stops[i], u = (t - a) / (b - a); return x + (y - x) * u * u * u * (u * (u * 6 - 15) + 10); }
  return stops.at(-1)[1];
}
const wave = (t, of, size, from = 0) => size * Math.sin(2 * Math.PI * (t / of + from));
const blink = (t, ...at) => at.reduce((s, a) => s + Math.exp(-(((t - a) / .07) ** 2)), 0);

// mu, b, high: of the hill; two: a second hill, at mu2; ex, ey: where the eyes look; shut, glad, lid, big: the eyes; lean, up, squash: the
// whole; drawn: how much of the curve; wave, sag: its end; falls: the draws
const REST = { mu: MU, b: B, high: 1, two: 0, mu2: MU, ex: .6, ey: .3, shut: 0, glad: 0, lid: 0, big: 0, lean: 0, up: 0, squash: 0, drawn: 1, wave: 0, sag: 0, falls: 0 };

// of each: the seconds of one round, whether it goes round, the second of its still picture, and what it gives at a second
const MOVES = {
  rest: [8, true, 0, (t) => ({ b: B + wave(t, 8, .5), ex: key(t, [1.5, .6], [2.3, -1.4], [4, -1.4], [5, 1.6], [6.6, 1.6], [7.6, .6]), ey: key(t, [1.5, .3], [2.3, -.3], [4, -.3], [5, .6], [6.6, .6], [7.6, .3]), shut: blink(t, 1.6, 4.4, 6.9) })],
  reads: [6, true, 1, (t) => { const line = Math.floor(t / 2), u = t % 2; return { ex: key(u, [0, -2.4], [1.45, 1.2], [1.95, -2.4]), ey: -1.4 + 1.1 * (line + key(u, [1.5, 0], [1.95, line === 2 ? -2 : 1])), lean: -3, shut: blink(t, 5.75) }; }],
  thinks: [6, true, 2.2, (t) => ({ mu: 27 + wave(t, 6, 9, -.25), ex: wave(t, 6, 1.9, -.28), ey: -1.9, lean: wave(t, 6, 3.5, -.25), shut: blink(t, 1.5, 4.5) })],
  points: [5, true, 0, (t, to) => ({ ex: 2.4 * to[0], ey: 2.4 * to[1], lean: 7 * to[0], mu: MU + 5 * to[0], b: B + wave(t, 5, .3), shut: blink(t, 2.4) })],
  runs: [8, true, 4, (t) => { const a = key(t, [0, 0], [.5, 1], [6.2, 1], [7, 0]); return { high: key(t, [0, .06], [6.4, 1], [7.1, 1], [7.95, .06]), falls: 1, drawn: key(t, [0, 0], [6.4, 1], [7.1, 1], [7.95, 0]), ex: .6 + a * (.6 + 1.1 * Math.sin(t * 1.7)), ey: .3 + a * (.9 + 1.1 * Math.sin(t * 2.6)), shut: blink(t, 7.5) }; }],
  done: [6, false, 2.5, (t) => ({ up: key(t, [.5, 0], [.9, 8], [1.35, 0]), squash: key(t, [.2, 0], [.5, .09], [.85, -.05], [1.35, .07], [1.8, 0]), glad: key(t, [.5, 0], [.9, 1], [4, 1], [4.5, 0]), b: key(t, [.3, B], [1.4, 5.7], [4.4, 5.7], [5.8, B]), ey: .2 })],
  clear: [7, false, 4, (t) => { const d = key(t, [.6, 0], [2.8, 1], [5.3, 1], [6.7, 0]); return { b: B - 2.2 * d, mu: MU - 4 * d, two: d, mu2: MU + 23 * d, ex: key(t, [.6, .6], [2.4, 2.2], [5.3, 2.2], [6.5, .6]), ey: .4, big: .12 * d, shut: blink(t, .6, 5.7) }; }],
  chance: [7, false, 4, (t) => { const d = key(t, [.5, 0], [2.3, 1], [5.2, 1], [6.7, 0]); return { b: B + 7.5 * d, mu: MU + 6 * d, ex: key(t, [.8, .6], [1.6, -2], [2.6, -2], [3.4, 2], [4.4, 2], [5.4, .6]), ey: .2, lean: key(t, [.8, 0], [1.8, -5], [2.8, -5], [3.8, 5], [4.8, 5], [6, 0]), shut: blink(t, 2.1, 6.2) + .28 * d }; }],
  failed: [7, false, 4, (t) => { const d = key(t, [.4, 0], [2.2, 1], [5.2, 1], [6.6, 0]); return { high: 1 - .8 * d, ex: .5 - .8 * d, ey: .3 + 1.7 * d, lid: .42 * d, lean: 5 * d, up: -1.5 * d, sag: d, shut: blink(t, 3.2, 4.6) }; }],
  waits: [6, true, 1.9, (t) => { const d = key(t, [.3, 0], [1, 1], [4.6, 1], [5.6, 0]); return { wave: d * (3.5 + wave(t, 1.5, 3.5)), big: .14 * d, lean: 3 * d, shut: blink(t, 2.6, 5.2) }; }],
};

const n = (x) => x.toFixed(2);
function hill(mu, b, high) {
  let d = "M2,62";
  for (let x = 2; x <= 62; x++) { const z = (x - mu) / b; d += `L${x},${n(62 - high * 300 / b * Math.exp(1 - z - Math.exp(-z)))}`; }
  return `${d}L62,62Z`;
}
function curve({ b, wave: hand, sag }) {
  let d = "";
  for (let x = 4; x <= 60; x += 1.4) { const end = Math.max(0, (x - 42) / 18) ** 2; d += `${d ? "L" : "M"}${n(x)},${n(12 + 40 / (1 + Math.exp((x - 32) * B / (5.5 * b))) + (9 * sag - hand) * end)}`; }
  return d;
}
// draws of a Gumbel distribution, one each quarter of a second, always the same ones
let seed = 7;
const DRAWS = Array.from({ length: 24 }, (_, i) => { seed = seed * 16807 % 2147483647; return { at: .1 + i * .25, x: Math.min(58, MU - B * Math.log(-Math.log(seed / 2147483647))) }; });

// where the ring of the AI is, seen from here: a direction of length one, or null where there is none (chat-pointer.js)
function ring(svg) {
  const at = document.querySelector(".chat-points");
  if (!at) return null;
  const a = at.getBoundingClientRect(), b = svg.getBoundingClientRect(), x = a.left + a.width / 2 - b.left - b.width / 2, y = a.top + a.height / 2 - b.top - b.height / 2, far = Math.hypot(x, y) || 1;
  return [x / far, y / far];
}

function draw(svg, m, t) {
  const all = (name) => svg.querySelectorAll(name), set = (e, its) => { for (const [k, v] of Object.entries(its)) e.setAttribute(k, v); }, one = (name, its) => set(svg.querySelector(name), its);
  one(".gu-hill", { d: hill(m.mu, m.b, m.high) });
  one(".gu-two", { d: hill(m.mu2, m.b, 1), opacity: n(.5 * m.two) });
  one(".gu-curve", { d: curve(m), "stroke-dasharray": `${n(Math.max(.01, m.drawn))} 2`, opacity: m.drawn < .01 ? 0 : 1 });
  one(".gu-all", { transform: `translate(32,${n(62 - m.up)}) rotate(${n(m.lean)}) scale(${n(1 + m.squash)},${n(1 - m.squash)}) translate(-32,-62)` });
  all(".gu-draws circle").forEach((c, i) => { const u = (t - DRAWS[i].at) / .85, falls = m.falls && u > 0 && u < 1; set(c, { cy: falls ? n(4 + 54 * u * u) : 0, opacity: falls ? n(m.falls * Math.min(1, 4 * (1 - u))) : 0 }); });
  const far = Math.hypot(m.ex, m.ey), near = far > 2.4 ? 2.4 / far : 1, open = Math.max(.04, (1 - Math.min(1, m.shut)) * (1 - m.glad));
  all(".gu-eye").forEach((e, i) => {
    const x = 15 + 13 * i;
    set(e, { transform: `translate(${x},19) scale(${n(1 + m.big)},${n((1 + m.big) * open)}) translate(${-x},-19)`, opacity: m.glad > .8 ? 0 : 1 });
    set(e.querySelector(".gu-pupil"), { cx: n(x + m.ex * near), cy: n(19 + m.ey * near) });
  });
  all(".gu-lid").forEach((l) => set(l, { y: n(LID + 10 * m.lid) }));
  all(".gu-glad").forEach((a) => set(a, { opacity: n(Math.max(0, Math.min(1, (m.glad - .6) * 4))) }));
}

// acts: told of each movement as it begins
export function Gumbel({ does, acts = () => {} }) {
  const svg = useRef(null), now = useRef(REST), moved = useRef(does), said = useRef(acts);
  said.current = acts;
  moved.current = does in MOVES ? does : "rest";
  useEffect(() => {
    const still = matchMedia("(prefers-reduced-motion: reduce)");
    let asked = 0, last = 0, word = "", began = 0, from = now.current, to = null, looked = 0, acted = "";
    const step = (ms) => {
      asked = requestAnimationFrame(step);
      if (ms - last < FRAME - 2) return;
      last = ms;
      if (ms - looked > 250) { looked = ms; to = ring(svg.current); }
      let next = to ? "points" : moved.current;
      const over = !MOVES[next][1] && word === `${next}, over`;  // it is acted out once, until there is another word
      if (!over && next === word && !MOVES[next][1] && (ms - began) / 1000 > MOVES[next][0]) { word = `${next}, over`; began = ms; from = now.current; } else if (!over && next !== word) { word = next; began = ms; from = now.current; }
      if (word.endsWith("over")) next = "rest";
      if (next !== acted) { acted = next; said.current(next); }
      const [round, , pose, gives] = MOVES[next], t = still.matches ? pose : (ms - began) / 1000 % round, m = { ...REST, ...gives(t, to || [-.8, -.6]) };
      const u = still.matches ? 1 : Math.min(1, (ms - began) / 1000 / TURNS), part = u * u * (3 - 2 * u);
      now.current = Object.fromEntries(Object.entries(m).map(([k, v]) => [k, from[k] + (v - from[k]) * part]));
      draw(svg.current, now.current, t);
    };
    asked = requestAnimationFrame(step);
    return () => cancelAnimationFrame(asked);
  }, []);
  return FACE(svg);
}

const FACE = (svg) => html`<svg ref=${svg} viewBox="0 0 64 64" aria-hidden="true"><defs>
  <linearGradient id="gu-sunset" x1="0" y1="1" x2="1" y2="0"><stop offset="0" style="stop-color: var(--cn-violet)"/><stop offset=".55" style="stop-color: var(--cn-pink)"/><stop offset="1" style="stop-color: var(--cn-sun)"/></linearGradient>
  <clipPath id="gu-tile"><rect x="2" y="2" width="60" height="60" rx="14"/></clipPath>${[0, 1].map((i) => html`<clipPath id=${`gu-eye-${i}`}><rect class="gu-lid" x=${8 + 13 * i} y=${LID} width="14" height="14"/></clipPath>`)}</defs>
  <g class="gu-all"><rect x="2" y="2" width="60" height="60" rx="14" fill="url(#gu-sunset)"/>
    <g clip-path="url(#gu-tile)"><path class="gu-two" d=${hill(MU, B, 1)} fill="white" opacity="0"/><path class="gu-hill" d=${hill(MU, B, 1)} fill="white" fill-opacity=".28"/>
      <path class="gu-curve" pathLength="1" d=${curve(REST)} fill="none" stroke="white" stroke-width="6" stroke-linecap="round"/><g class="gu-draws" fill="white">${DRAWS.map((d) => html`<circle cx=${n(d.x)} cy="0" r="2" opacity="0"/>`)}</g></g>
    ${[15, 28].map((x, i) => html`<g class="gu-eye"><g clip-path=${`url(#gu-eye-${i})`}><circle cx=${x} cy="19" r="5" fill="white"/><circle class="gu-pupil" cx=${x + .6} cy="19.3" r="2.5" fill="var(--cn-pupil)"/></g></g>
      <path class="gu-glad" d=${`M${x - 4.4},20.6 Q${x},13.6 ${x + 4.4},20.6`} fill="none" stroke="white" stroke-width="2.8" stroke-linecap="round" opacity="0"/>`)}</g></svg>`;
