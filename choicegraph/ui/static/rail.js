// The steps in the order they run. A step is dragged to another place; a badge counts what the project changes in it.
import { html, useContext, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { soft, stageName, Stopped } from "./common.js";

const DOTS = { model: "model", "own code": "own", code: "code" };

// One of a loop's limits: saved when the box is left, or with Enter; Escape puts back what the file says.
function Limit({ loop, field, label, hint, save }) {
  const value = loop[field];
  const [text, setText] = useState(value);
  const own = useRef(null);
  const locked = useContext(Stopped);
  useEffect(() => { setText(value); }, [value]);
  const put = async (e) => {
    const now = e.target.value;
    if (now.trim() !== value && !await save({ loop: loop.name, key: field, value: now, was: value })) setText(value);
  };
  return html`<input ref=${own} class=${`txt lim${text === "" ? " off" : ""}`} aria-label=${label} title=${hint} spellcheck="false" inputmode="decimal" readonly=${locked}
    placeholder=${field === "demand_change" ? "off" : ""} value=${text} onInput=${(e) => setText(e.target.value)} onBlur=${put}
    onKeyDown=${(e) => { if (e.key === "Enter") e.target.blur(); if (e.key === "Escape") { setText(value); requestAnimationFrame(() => own.current && own.current.blur()); } }} />`;
}

// The head of a loop: its name, and the two limits that end it, whichever comes first.
function LoopHead({ loop, changed, save }) {
  return html`<div class="loop-head">
    <div>Loop <b>${loop.name}</b>${changed ? html` <span class="nc" title=${`${changed} changed here`}>${changed}</span>` : null}</div>
    <div>at most <${Limit} loop=${loop} field="max_iterations" label=${`Most passes of loop ${loop.name}`} hint="The loop ends after this many passes" save=${save} /> passes</div>
    <div>stop once demand moves under <${Limit} loop=${loop} field="demand_change" label=${`Stop loop ${loop.name} once demand moves under, in percent`}
      hint="The loop ends sooner when a pass moves less than this share of demand. Blank: every pass runs" save=${save} /> %</div>
    ${loop.from ? html`<div class="from">From ${loop.from}. A change copies its run: into your project.yaml.</div>` : null}
  </div>`;
}

export function RunOrder({ order, current, open, stepEdit, loopEdit, counts }) {
  const [drag, setDrag] = useState(null);  // the step being dragged
  const [over, setOver] = useState(null);
  const list = useRef(null);
  useEffect(() => {  // keep the open step in sight
    const row = list.current && list.current.querySelector('[aria-current="true"]');
    if (row) row.scrollIntoView({ block: "nearest" });
  }, [current, order.steps.findIndex((s) => s.id === current)]);  // also when it was moved
  // where a step can be dropped: anywhere in its package (a line of steps: in project.yaml), or in its stage
  // (a package.yaml the project owns, edited in place)
  const group = (s) => s.scope === "package" ? s.package : `${s.package}|${s.stage}`;
  const several = new Set(order.steps.map((s) => s.package)).size > 1;
  const items = [];
  let stage = null;
  let loop = null;
  let inLoop = [];
  const flush = () => {
    if (loop) items.push(html`<div class="loop" key=${`loop ${loop.name}`}><${LoopHead} loop=${loop} changed=${counts[`loop:${loop.name}`]} save=${loopEdit} />${inLoop}</div>`);
    loop = null;
    inLoop = [];
  };
  for (const s of order.steps) {
    const lp = order.loops.find((l) => l.name === s.loop) || null;
    if ((lp && lp.name) !== (loop && loop.name)) { flush(); loop = lp; stage = null; }
    const out = loop ? inLoop : items;
    const head = `${s.package}|${s.stage}`;
    if (head !== stage) { out.push(html`<div class="stage">${stageName(s.stage)}${several ? html`<span class="mono"> ${s.package}</span>` : null}</div>`); stage = head; }
    const fits = drag && drag !== s && group(drag) === group(s);
    const n = counts[s.id];
    // a step dragged down lands after the one it is dropped on, a step dragged up before it
    const mark = over === s.id && fits ? drag.index < s.index ? " drop after" : " drop" : drag === s ? " dragging" : drag && !fits ? " nodrop" : "";
    out.push(html`<button class=${`step${mark}`}
        data-kind=${DOTS[s.kind] || "matrices"} aria-current=${s.id === current ? "true" : "false"} onClick=${() => open(s.id)}
        title=${`${s.label}: ${s.kind}. Drag it to another place in its ${s.scope}.`} draggable="true"
        onDragStart=${(e) => { setDrag(s); e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", s.id); }}
        onDragEnd=${() => { setDrag(null); setOver(null); }}
        onDragOver=${(e) => { if (fits) { e.preventDefault(); setOver(s.id); } }}
        onDragLeave=${() => setOver(null)}
        onDrop=${(e) => { e.preventDefault(); const d = drag; setDrag(null); setOver(null);
          if (d && fits) stepEdit(d.id, "move_step", { index: d.index, to: s.index }); }}>
      <span class="sn">${s.number}</span><span class="sl">${soft(s.label)}</span>
      ${s.problems ? html`<span class="bang" title="It does not fit: open it to see why">!</span>` : null}
      ${n ? html`<span class="nc" title=${`${n} changed here`}>${n}</span>` : null}
    </button>`);
  }
  flush();
  const out = order.taken_out || [];
  return html`<aside class="rail" aria-label="Run order">
    <h2>Run order</h2>
    <p class="hint" role="status">${!drag ? "Click to open, drag to move." : drag.scope === "stage" ? `${drag.label} can move only inside ${stageName(drag.stage)}.` :
      several ? `${drag.label} can move only among the steps of ${drag.package}.` : "The line shows where it lands."}</p>
    <div class="list" ref=${list}>${order.error ? html`<p class="error">${order.error}</p>` : items}</div>
    ${out.length ? html`<div class="taken-out" aria-label="Taken out of the run">
      <div class="stage">Taken out of the run</div>
      ${out.map((t) => html`<div class="taken-row"><span class="sl">${several ? `${t.package}.` : ""}${soft(t.label)}</span>
        <button class="link" onClick=${() => stepEdit(t.id, "put_back_step", {})}>Put back</button></div>`)}
    </div>` : null}
  </aside>`;
}
