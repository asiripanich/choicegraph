// The steps in the order they run. A step is dragged to another place; a badge counts what the project changes in it.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { Fold, soft, stageName } from "./common.js";

const DOTS = { model: "model", "own code": "own", code: "code" };

// The head of a loop: its name and its limits in a line. It opens the loop's page (loop.js).
function LoopHead({ loop, current, changed, open }) {
  const id = `loop:${loop.name}`;
  const limits = `at most ${loop.max_iterations} passes${loop.demand_change ? `, or under ${loop.demand_change}%` : ""}`;
  return html`<button class="loop-head" aria-current=${current === id ? "true" : "false"} title="Open the loop" onClick=${() => open(id)}>
    <span class="sl">Loop <b>${soft(loop.name)}</b><span class="limits">${limits}</span></span>
    ${changed ? html`<span class="nc" title=${`${changed} changed here`}>${changed}</span>` : null}
  </button>`;
}

export function RunOrder({ order, current, open, stepEdit, counts }) {
  const arranged = counts["run:"];
  const [drag, setDrag] = useState(null);  // the step being dragged
  const [over, setOver] = useState(null);
  const [shown, setShown] = useState(false);  // on a phone the steps are folded away until they are asked for (app.css)
  const list = useRef(null);
  const pick = (id) => { setShown(false); open(id); };
  useEffect(() => {  // keep the open step in sight
    const row = list.current && list.current.querySelector('[aria-current="true"]');
    if (row) row.scrollIntoView({ block: "nearest" });
  }, [current, order.steps.findIndex((s) => s.id === current), shown]);  // also when it was moved
  // where a step can be dropped: anywhere in its package (a line of steps: in project.yaml), or in its stage
  // (a package.yaml the project owns, edited in place)
  const group = (s) => s.scope === "package" ? s.package : `${s.package}|${s.stage}`;
  const several = new Set(order.steps.map((s) => s.package)).size > 1;
  const items = [];
  let stage = null;
  let loop = null;
  let inLoop = [];
  const flush = () => {
    if (loop) items.push(html`<div class="loop" key=${`loop ${loop.name}`}><${LoopHead} loop=${loop} current=${current} changed=${counts[`loop:${loop.name}`]} open=${pick} />${inLoop}</div>`);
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
        data-kind=${DOTS[s.kind] || "matrices"} aria-current=${s.id === current ? "true" : "false"} onClick=${() => pick(s.id)}
        title=${`${s.label}: ${s.kind}. Drag it to another place in its ${s.scope}.`} draggable="true"
        onDragStart=${(e) => { setDrag(s); e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", s.id); }}
        onDragEnd=${() => { setDrag(null); setOver(null); }}
        onDragOver=${(e) => { if (fits) { e.preventDefault(); setOver(s.id); } }}
        onDragLeave=${() => setOver(null)}
        onDrop=${(e) => { e.preventDefault(); const d = drag; setDrag(null); setOver(null);
          if (d && fits) stepEdit(d.id, "move_step", { index: d.index, to: s.index }); }}>
      <span class="sn">${s.number}</span><span class="sl">${soft(s.label)}</span>
      ${s.problems ? html`<span class="bang" title="It has a problem: open it to see what">!</span>` : null}
      ${n ? html`<span class="nc" title=${`${n} changed here`}>${n}</span>` : null}
    </button>`);
  }
  flush();
  const out = order.taken_out || [];
  const at = order.steps.find((s) => s.id === current);
  return html`<aside class=${`rail folds${shown ? " shown" : ""}`} aria-label="Run order">
    <${Fold} name="Steps" at=${at ? `${at.number} of ${order.steps.length}` : ""} shown=${shown} show=${setShown} />
    <h2>Run order</h2>
    <p class="hint" role="status">${!drag ? "Click to open, drag to move." : drag.scope === "stage" ? `${drag.label} can move only inside ${stageName(drag.stage)}.` :
      several ? `${drag.label} can move only among the steps of ${drag.package}.` : "The line shows where it lands."}</p>
    <div class="rbtns"><button class="btn" aria-current=${current === "run:" ? "true" : "false"} title="Move stages, loops and packages" onClick=${() => pick("run:")}>Arrange${arranged ? html` <span class="nc" title="The order was changed here">${arranged}</span>` : null}</button>
      <button class="btn" aria-current=${current === "add:" ? "true" : "false"} title="A ready one, one of another starter, or a new one" onClick=${() => pick("add:")}>Add a step</button></div>
    <div class="list" ref=${list}>${order.error ? html`<p class="error">${order.error}</p>` : items}</div>
    ${out.length ? html`<div class="taken-out" aria-label="Taken out of the run">
      <div class="stage">Taken out of the run</div>
      ${out.map((t) => html`<div class="taken-row"><span class="sl">${several ? `${t.package}.` : ""}${soft(t.label)}</span>
        <button class="link" onClick=${() => stepEdit(t.id, "put_back_step", {})}>Put back</button></div>`)}
    </div>` : null}
  </aside>`;
}
