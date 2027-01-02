// Shadow pricing, on the Results screen: whether the prices of a model that chooses a zone settled in each run that is ticked, and how near each
// zone came to its target. A card for each run, one chart of their rounds, and the zones that are furthest off. The numbers are the
// server's (core.compare_results.shadow_pricing). No filter reaches them: a zone has one price for everyone of its segment.
import { html, useEffect, useMemo, useRef, useState } from "./vendor/preact-htm.js";
import { first, plural, soft } from "./common.js";
import { useAsked, Working } from "./compare-asked.js";
import { axis, BASE, colorOf, Mark, signed, whole } from "./compare-numbers.js";
import { tall, Visual } from "./visual.js";

const METHODS = { expected: "Expected demand", simulation: "Simulation", ctramp: "CTRAMP", daysim: "DaySim" };
const HIGH = 270, LEFT = 46, RIGHT = 14, TOP = 10, UNDER = 36;  // px
const LAYERS = 8;  // the dots are drawn in so many layers, so that many on one place look darker than one

// runs: the base and those beside it; made: when they were
export function useShadow({ on, runs, panel, made, base }) {
  const found = useAsked("dashboard/shadow", on && panel ? JSON.stringify([runs, panel, made]) : null, { runs: runs.join(","), panel });
  const ground = useAsked("map", on && panel ? JSON.stringify([base, made]) : null, { run: base });  // the names of the zones
  return { ...found, ground };
}

// slot(name): the colour of a run; some: whether there are filters
export function Shadow({ found, slot, some }) {
  const { view, fresh, error, ground } = found, wait = !fresh && !error;
  return html`${error ? html`<section class="ccard cstate" role="alert"><h2>Shadow pricing can't be shown</h2><p class="error">${first(error)}</p></section>` : null}
    ${wait ? html`<${Working}>Reading the shadow prices…<//>` : null}
    ${view && !error ? html`<div class=${wait ? "cresult cdim" : "cresult"} inert=${wait}><${All} key=${view.panel} view=${view} ground=${ground.view} slot=${slot} some=${some} /></div>` : null}`;
}

const one = (among) => among.replace(/_/g, " ").replace(/s$/, "");
const count = (x) => x === null ? "0" : x > 0 && x < 9.95 && x !== Math.round(x) ? x.toFixed(1) : whole(x);

function price(run, k) {
  const low = run.low[k], high = run.high[k];
  if (low === null) return "closed";
  if (run.method === "simulation") return "open";  // it closes zones, and else leaves them as they are
  const said = (x) => run.method === "ctramp" ? `×${x.toFixed(2)}` : signed(x, 2);
  return said(low) === said(high) ? said(low) : `${said(low)} to ${said(high)}`;
}

function All({ view, ground, slot, some }) {
  const [over, setOver] = useState(-1);  // the zone that the pointer is nearest to, in all the charts
  const runs = Object.entries(view.runs).map(([name, run]) => ({ name, ...run })), place = one(view.among);
  const names = useMemo(() => new Map(ground && ground.ids && view.among === "zones" ? ground.ids.map((id, i) => [id, ground.names[i]]) : []), [ground, view]);
  const of = (k) => view.segments.length ? view.segments[view.of[k]].map((s) => s.said).join(", ") : "";
  const called = (k) => { const id = view.at[k], name = names.get(id); return name && name !== String(id) ? `${name} (${id})` : String(id); };
  const most = Math.max(1, ...runs.flatMap((r) => [...r.target, ...r.chose]));
  const caps = runs.filter((r) => r.balance === "ceiling").length, each = view.segments.length ? `, once for each ${view.by.toLowerCase()}` : "";
  const says = caps === runs.length ? `Above the line, more chose it than it can take.` : `On the line, as many chose it as its target. Above it, too many.`;
  const without = Object.entries(view.without);
  return html`
    <div class="cshadow-runs">${runs.map((r) => html`<${One} key=${r.name} run=${r} slot=${slot(r.name)} most=${most} place=${place} over=${over} setOver=${setOver} panel=${view.panel} seeded=${view.seeded.includes(r.name)}
      reads=${over < 0 ? null : html`<b>${first(place)} ${called(over)}</b>${of(over) ? `, ${of(over)}` : ""}: ${count(r.chose[over])} chose it, target ${count(r.target[over])}, ${/^[co]/.test(price(r, over)) ? "" : "price "}${price(r, over)}`} />`)}</div>
    <p class="mut csmall cshadow-says">A dot is a ${place}${each}. ${says}${runs.some((r) => r.method === "expected") ? " Expected demand sets the prices from probabilities, so what is left around the line is chance." : ""}</p>
    ${some ? html`<p class="mut csmall cshadow-says">This is of everyone: no filter reaches the shadow prices.</p>` : null}
    ${without.map(([name, why]) => html`<p class="mut csmall cshadow-says" key=${name}><span class="mono">${name}</span> is not here: ${why}.</p>`)}
    <div class="cshadow-two">
      ${runs.some((r) => r.off.length) ? html`<${Rounds} runs=${runs} slot=${slot} place=${place} panel=${view.panel} each=${each} />` : null}
      ${view.furthest.length ? html`<${Furthest} view=${view} runs=${runs} slot=${slot} place=${place} called=${called} of=${of} setOver=${setOver} />` : null}</div>`;
}

const ended = (r) => r.kept ? "Took the prices of another run" : r.settled ? `Settled after ${plural(r.rounds, "round")}` : `Did not settle in ${plural(r.rounds, "round")}`;
function left(r, place) {
  if (!r.off.length) return "";
  const off = r.off.at(-1);
  return off ? ` ${whole(off)} of ${whole(r.off_of)} ${place}s off.` : ` No ${place}s off.`;
}

// the width of a chart, as it changes
function useWide() {
  const box = useRef(null), [wide, setWide] = useState(0);
  useEffect(() => {
    const size = () => { if (box.current && box.current.clientWidth) setWide(box.current.clientWidth); };
    const seen = new ResizeObserver(() => requestAnimationFrame(size));
    size();
    seen.observe(box.current);
    return () => seen.disconnect();
  }, []);
  return [box, wide, box.current ? Math.max(HIGH, tall(box.current, HIGH) - 30) : HIGH];  // under it is a line of words
}

// Where a number stands: as its logarithm from 1 on, and under 1 straight down to 0, which has no logarithm
const along = (x) => x < 1 ? 0.4 * Math.max(0, x) : 0.4 + Math.log10(x);

function One({ run, slot, most, place, over, setOver, panel, seeded, reads }) {
  const [box, W, H] = useWide(), end = along(most) * 1.02, color = colorOf(slot), cap = run.balance === "ceiling";
  const X = (x) => LEFT + along(x) / end * (W - LEFT - RIGHT), Y = (x) => H - UNDER - along(x) / end * (H - TOP - UNDER);
  const there = (k) => run.target[k] > 0 || run.chose[k] > 0;
  const layers = useMemo(() => {
    const out = Array.from({ length: LAYERS }, () => "");
    if (W) run.target.forEach((t, k) => { if (there(k)) out[k % LAYERS] += `M${X(t).toFixed(1)} ${Y(run.chose[k]).toFixed(1)}h0`; });
    return out;
  }, [run.target, run.chose, W, H, most]);
  const ticks = [0, 1, 10, 100, 1e3, 1e4, 1e5, 1e6].filter((t) => t <= most);
  const near = (e) => {
    const r = box.current.getBoundingClientRect(), zoom = r.width / W || 1, x = (e.clientX - r.left) / zoom, y = (e.clientY - r.top) / zoom;
    let best = -1, far = 24 ** 2;
    run.target.forEach((t, k) => { if (!there(k)) return; const d = (X(t) - x) ** 2 + (Y(run.chose[k]) - y) ** 2; if (d < far) { far = d; best = k; } });
    setOver(best);
  };
  const says = `${run.name}: ${ended(run)}.${left(run, place)} The table of the ${place}s furthest from their target has numbers.`;
  return html`<article class="ccard cshadow" data-visual="fill" aria-label=${`Shadow pricing of ${run.name}`}>
    <div class="cpanel-head"><div><p class="cshadow-of"><${Mark} slot=${slot} /> <span class="mono">${soft(run.name)}</span></p>
      <h2>${ended(run)}</h2><p class="mut sm">${METHODS[run.method] || first(run.method)}.${left(run, place)}${seeded ? " Of its first seed." : ""}</p></div>
      <${Visual} name=${`${panel} shadow pricing ${run.name}`}><p class="mono">${panel}</p><//></div>
    <div class="cdrawn-chart" ref=${box} onPointerMove=${near} onPointerDown=${near} onPointerLeave=${(e) => e.pointerType === "mouse" && setOver(-1)}>${!W ? null : html`<svg width=${W} height=${H} role="img" aria-label=${says}>
      ${ticks.map((t) => html`<g key=${t}><line class="grid" x1=${X(t)} x2=${X(t)} y1=${TOP} y2=${H - UNDER} /><line class="grid" x1=${LEFT} x2=${W - RIGHT} y1=${Y(t)} y2=${Y(t)} />
        ${t === 1 && W < 420 ? null : html`<text x=${X(t)} y=${H - UNDER + 15} text-anchor="middle">${whole(t)}</text>`}<text x=${LEFT - 6} y=${Y(t) + 4} text-anchor="end">${whole(t)}</text></g>`)}
      <text x=${(LEFT + W - RIGHT) / 2} y=${H - 4} text-anchor="middle">${cap ? "The most it can take" : "Target"}</text>
      <text transform=${`translate(10 ${(TOP + H - UNDER) / 2}) rotate(-90)`} text-anchor="middle">Chose it</text>
      ${layers.map((d, i) => html`<path key=${i} class="dots" d=${d} stroke=${color} />`)}
      <line class="even" x1=${LEFT} y1=${H - UNDER} x2=${W - RIGHT} y2=${TOP} />
      ${over >= 0 && there(over) ? html`<circle class="ring" cx=${X(run.target[over])} cy=${Y(run.chose[over])} r="6" />` : null}</svg>`}</div>
    <p class="csmall cshadow-reads">${reads || html`<span class="mut" data-no-picture>Point at a dot, or tap it, to see its ${place}.</span>`}</p>
  </article>`;
}

function Rounds({ runs, slot, place, panel, each }) {
  const [box, W, H] = useWide(), those = runs.filter((r) => r.off.length);
  const last = Math.max(2, ...those.map((r) => r.off.length)), ticks = axis(0, last, 5).ticks.filter((t) => t >= 1 && t <= last && t === Math.round(t));
  const X = (i) => LEFT + (i - 1) / (last - 1) * (W - LEFT - RIGHT), Y = (v) => H - UNDER - v * (H - TOP - UNDER);
  const share = (r, v) => r.off_of ? Math.min(1, v / r.off_of) : 0;
  const ends = those.map((r) => `${r.name}: ${Math.round(100 * share(r, r.off.at(-1)))}% after ${plural(r.off.length, "round")}`).join(", ");
  return html`<article class="ccard cshadow" data-visual="fill" aria-label="Rounds of shadow pricing">
    <div class="cpanel-head"><div><h2>Share of ${place}s still off, after each round</h2>
      <p class="clegend">${those.map((r) => html`<span key=${r.name}><${Mark} slot=${slot(r.name)} /><span class="mono">${r.name}</span></span>`)}</p></div>
      <${Visual} name=${`${panel} shadow pricing rounds`}><p class="mono">${panel}</p><//></div>
    <div class="cdrawn-chart" ref=${box}>${!W ? null : html`<svg width=${W} height=${H} role="img" aria-label=${ends}>
      ${[0, 0.25, 0.5, 0.75, 1].map((v) => html`<g key=${v}><line class="grid" x1=${LEFT} x2=${W - RIGHT} y1=${Y(v)} y2=${Y(v)} /><text x=${LEFT - 6} y=${Y(v) + 4} text-anchor="end">${100 * v}%</text></g>`)}
      ${[1, ...ticks.filter((t) => (t - 1) / (last - 1) > 0.05)].map((t) => html`<text key=${t} x=${X(t)} y=${H - UNDER + 15} text-anchor="middle">${t}</text>`)}
      <text x=${(LEFT + W - RIGHT) / 2} y=${H - 4} text-anchor="middle">Round</text>
      ${those.map((r) => { const color = slot(r.name) < 0 ? BASE : colorOf(slot(r.name)), n = r.off.length;
        return html`<g key=${r.name}><title>${r.name}: ${Math.round(100 * share(r, r.off[n - 1]))}% off after ${plural(n, "round")}</title><path class="line" stroke=${color} stroke-dasharray=${slot(r.name) >= 4 ? "6 4" : null} d=${`M${r.off.map((v, i) => `${X(i + 1).toFixed(1)} ${Y(share(r, v)).toFixed(1)}`).join("L")}`} />
          <circle cx=${X(n)} cy=${Y(share(r, r.off[n - 1]))} r="4.5" fill=${color} /></g>`; })}</svg>`}</div>
    <p class="mut csmall">Each method has its own test for when a ${place} is off.${those.some((r) => r.method === "expected") ? ` Expected demand settles once none is.` : ""}${each ? ` All but Simulation count a ${place}${each.slice(1)}.` : ""}</p>
  </article>`;
}

function Furthest({ view, runs, slot, place, called, of, setOver }) {
  const same = view.furthest.every((k) => runs.every((r) => count(r.target[k]) === count(runs[0].target[k])));  // runs of other households have other targets
  const factor = runs.some((r) => r.method === "ctramp"), added = runs.some((r) => r.method !== "ctramp" && r.method !== "simulation"), closes = runs.some((r) => r.low.some((x, k) => x === null && r.target[k] > 0));
  const note = [added ? `Under each number is the ${place}'s price, which is added to its utility: below 0 turns people away.` : factor ? "" : `Under each number is how the ${place} ended.`,
    factor ? `CTRAMP multiplies the ${place}'s size instead.` : "", closes && runs.some((r) => r.method === "simulation") ? `Simulation closes a ${place} once it is full. Those who are moved last all go to the few still open, which can then get far too many.` : closes ? `A closed ${place} takes nobody more.` : ""].filter(Boolean).join(" ");
  return html`<article class="ccard cshadow" data-visual aria-label=${`${first(place)}s furthest from their target`}>
    <div class="cpanel-head"><div><h2>${first(place)}s furthest from their target</h2></div><${Visual} name=${`${view.panel} furthest from target`}><p class="mono">${view.panel}</p><//></div>
    <div class="ctable"><table onPointerLeave=${() => setOver(-1)}>
      <thead><tr><th scope="col">${first(place)}</th>${same ? html`<th scope="col">Target</th>` : null}${runs.map((r) => html`<th scope="col" key=${r.name}><${Mark} slot=${slot(r.name)} /> <span class="mono">${soft(r.name)}</span></th>`)}</tr></thead>
      <tbody>${view.furthest.map((k) => html`<tr key=${k} onPointerEnter=${() => setOver(k)}><th scope="row">${called(k)}${of(k) ? html`<small class="mut">${of(k)}</small>` : null}</th>
        ${same ? html`<td>${count(runs[0].target[k])}</td>` : null}
        ${runs.map((r) => html`<td key=${r.name}><strong>${count(r.chose[k])}</strong>${same ? null : html` <span class="mut">of ${count(r.target[k])}</span>`}<small class="mut">${price(r, k)}</small></td>`)}</tr>`)}</tbody></table></div>
    <p class="mut csmall">${note}</p></article>`;
}
