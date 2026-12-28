// The page "Arrange the run": a flow as one list from top to bottom, a loop as a box around the stages it repeats. A stage
// goes up or down by its arrows or dragged, over the edge of a loop too; each move is saved at once, in run: of
// project.yaml (arrange.py). Opened, a stage shows its steps, which move within it.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, focusOn, soft, stageName, useFirst } from "./common.js";
import { Limit } from "./loop.js";

export const RUN = "run:";  // the page's address, and what the list of changes files the order under
export const isRun = (id) => id === RUN;

// ---- an arrangement as one row of places: a stage, or the edge of a loop
const START = (name) => ({ start: name });
const END = { end: true };
const places = (run) => run.flatMap((x) => x.loop ? [START(x.loop), ...x.steps, END] : [x]);
const arrangement = (row) => {
  const out = [];
  let loop = null;
  for (const p of row) {
    if (p.start) out.push(loop = { loop: p.start, steps: [] });
    else if (p.end) loop = null;
    else (loop ? loop.steps : out).push(p);
  }
  return out;
};
const flat = (run) => run.flatMap((x) => x.loop ? x.steps : [x]);
const boxOf = (run, stage) => run.find((x) => x.loop && x.steps.includes(stage));

// the run with a stage one place further up (by = -1) or down; null when there is no such place
function moved(run, stage, by) {
  const row = places(run);
  const i = row.indexOf(stage);
  const j = i + by;
  if (j < 0 || j >= row.length) return null;
  const box = boxOf(run, stage);
  if (box && box.steps.length === 1 && typeof row[j] !== "string") return null;  // the loop would hold nothing
  [row[i], row[j]] = [row[j], row[i]];
  return arrangement(row);
}
function loopMoved(run, name, by) {
  const i = run.findIndex((x) => x.loop === name);
  if (i + by < 0 || i + by >= run.length) return null;
  const out = [...run];
  [out[i], out[i + by]] = [out[i + by], out[i]];
  return out;
}
// a stage put where another is: before it when it comes from below, after it when from above
function dropped(run, stage, on) {
  const row = places(run);
  const down = row.indexOf(stage) < row.indexOf(on);
  row.splice(row.indexOf(stage), 1);
  row.splice(row.indexOf(on) + (down ? 1 : 0), 0, stage);
  return arrangement(row);
}
const without = (run, stage) => arrangement(places(run).filter((p) => p !== stage));
const opened = (run, name) => run.flatMap((x) => x.loop === name ? x.steps : [x]);  // the loop taken out, its stages left
const looped = (run, name, first, last) => {
  const [i, j] = [run.indexOf(first), run.indexOf(last)];
  return [...run.slice(0, i), { loop: name, steps: run.slice(i, j + 1) }, ...run.slice(j + 1)];
};

const packageOf = (stage) => stage.split(".")[0];
const nameOf = (stage) => stageName(stage.slice(stage.indexOf(".") + 1));
const freeName = (names, name) => { let n = name, k = 2; while (names.includes(n)) n = `${name}_${k++}`; return n; };

function Arrows({ of, what, up, down, move }) {
  const one = (way, to) => html`<button class="mvb" data-move=${`${way} ${of}`} disabled=${!to} aria-label=${`Move ${what} ${way}`} title=${`Move ${what} ${way}`}
    onClick=${() => move(to, `${way} ${of}`)}><svg viewBox="0 0 12 12" aria-hidden="true"><path d=${way === "up" ? "M2 8l4-4 4 4" : "M2 4l4 4 4-4"} fill="none" stroke="currentColor" stroke-width="1.8" /></svg></button>`;
  return html`<span class="mv">${one("up", up)}${one("down", down)}</span>`;
}

// the steps of an open stage: they move within it, by the same edits as in the run order at the left
function StageSteps({ steps, open, stepEdit }) {
  return html`<div class="asteps">${steps.map((s, k) => html`<div class="as" key=${s.id}>
    <span class="ano">${s.number}</span><button class="slink t" onClick=${() => open(s.id)}>${soft(s.label)}</button>
    <${Arrows} of=${s.id} what=${s.label} up=${steps[k - 1]} down=${steps[k + 1]} move=${async (to, at) => {
      await stepEdit(s.id, "move_step", { index: s.index, to: to.index });
      focusOn(() => document.querySelector(`[data-move="${CSS.escape(at)}"]`));
    }} />
    <button class="link" aria-label=${`Take out ${s.label}`} onClick=${() => stepEdit(s.id, "take_out_step", { index: s.index })}>Take out</button></div>`)}</div>`;
}

function NewLoop({ run, names, put, close }) {
  const own = run.filter((x) => !x.loop);
  const [name, setName] = useState(freeName(names, "demand_supply"));
  const [first, setFirst] = useState(own[0]);
  const from = run.indexOf(first);
  const stop = run.findIndex((x, i) => i > from && x.loop);
  const lasts = run.slice(from, stop < 0 ? undefined : stop);  // a loop holds no other loop
  const [last, setLast] = useState(own[0]);
  const end = lasts.includes(last) ? last : first;
  const box = useFirst();
  const choices = (stages) => stages.map((s) => html`<option value=${s}>${nameOf(s)} (${packageOf(s)})</option>`);
  return html`<form class="card aform" aria-label="New loop" onSubmit=${(e) => { e.preventDefault(); put(name.trim(), first, end); }}>
    <label>Its name<input ref=${box} class="txt" spellcheck="false" value=${name} onInput=${(e) => setName(e.target.value)} /></label>
    <label>From<select class="txt" value=${first} onChange=${(e) => setFirst(e.target.value)}>${choices(own)}</select></label>
    <label>To<select class="txt" value=${end} onChange=${(e) => setLast(e.target.value)}>${choices(lasts)}</select></label>
    <span class="row-gap"><button class="btn strong" disabled=${!name.trim()}>Put them in a loop</button><button type="button" class="btn" onClick=${close}>Cancel</button></span>
    <p class="mut sm">It runs these again and again, at most 10 passes, or until under 1% of demand moves. Both can be changed after.</p></form>`;
}

function NewFlow({ flows, like, put, close }) {
  const [name, setName] = useState("");
  const box = useFirst();
  const taken = flows.includes(name.trim());
  return html`<form class="card aform" aria-label="New flow" onSubmit=${(e) => { e.preventDefault(); put(name.trim()); }}>
    <label>Its name<input ref=${box} class="txt" spellcheck="false" placeholder="demand_only" value=${name} onInput=${(e) => setName(e.target.value)} /></label>
    <span class="row-gap"><button class="btn strong" disabled=${!name.trim() || taken}>Add the flow</button><button type="button" class="btn" onClick=${close}>Cancel</button></span>
    <p class="mut sm">${taken ? "There is a flow of this name already." : `Another way to run this project. It starts as a copy of ${like}, and the Run tab can run either.`}</p></form>`;
}

export function ArrangePage({ reads, open, stepEdit, runEdit, counts }) {
  const [flow, setFlow] = useState("");  // "": the one the app shows
  const picked = useRef(flow);  // it, for an edit that comes back after another flow was picked
  picked.current = flow;
  const [data, setData] = useState(null);
  const [run, setRun] = useState(null);  // as it was arranged here, while it is on its way to the file
  const [shown, setShown] = useState(null);  // the stage whose steps show
  const [form, setForm] = useState(null);  // "loop" or "flow", while one is being added
  const [drag, setDrag] = useState(null);
  const [over, setOver] = useState(null);
  const [error, setError] = useState(null);
  const queue = useRef(Promise.resolve());
  const waiting = useRef(0);
  const read = useRef(0);
  const saved = useRef(null);  // what the file has
  const load = async (name) => {
    const mine = ++read.current;
    try {
      const got = await api(`arrange?flow=${encodeURIComponent(name)}`);
      if (mine !== read.current || waiting.current) return;
      setData((old) => got.error && old ? old : got);
      if (!got.error) saved.current = got.run;
      setRun(null);
      setError(got.error);
    } catch (e) {
      if (mine === read.current) { if (name) setFlow(""); else if (!e.stopped) setError(String(e.message || e)); }
    }
  };
  useEffect(() => { load(flow); }, [flow, reads]);
  if (!data || data.error) return error ? html`<div class="stopped"><h1>Arrange the run</h1><p class="error">${error}</p></div>` : html`<p class="loading">Reading the run…</p>`;

  const now = run || data.run;
  // the page shows the new order at once, and the edits go to the file one after the other
  const put = (next, at) => {
    setRun(next);
    waiting.current += 1;
    queue.current = queue.current.then(async () => {
      const done = await runEdit({ op: "arrange", flow: data.flow, run: next, was: saved.current });
      if (done) saved.current = next;
      waiting.current -= 1;
      if (!waiting.current) await load(picked.current);
    });
    if (at) focusOn(() => document.querySelector(`[data-move="${CSS.escape(at)}"]:not(:disabled)`) || document.querySelector(`[data-stage="${CSS.escape(at.slice(at.indexOf(" ") + 1))}"] .mvb:not(:disabled)`));
    return queue.current;
  };
  const flowEdit = async (op, name, then) => { if (await runEdit({ op, flow: name, like: data.flow })) { setForm(null); setFlow(then); } };
  const stepsOf = (stage) => data.order.steps.filter((s) => `${s.package}.${s.stage}` === stage);
  const loops = data.order.loops;

  const row = (stage) => {
    const steps = stepsOf(stage);
    const nos = steps.map((s) => s.number);
    const isOpen = shown === stage;
    const box = boxOf(now, stage);
    const alone = box && box.steps.length === 1;
    const name = nameOf(stage);
    const fits = drag && drag !== stage && !(boxOf(now, drag) && boxOf(now, drag).steps.length === 1);
    const down = drag && flat(now).indexOf(drag) < flat(now).indexOf(stage);
    const n = steps.reduce((sum, s) => sum + (counts[s.id] || 0), 0);
    return html`<div key=${stage} data-stage=${stage} class=${`ar${drag === stage ? " dragging" : ""}${over === stage && fits ? down ? " drop after" : " drop" : ""}`} draggable="true"
        onDragStart=${(e) => { setDrag(stage); e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", stage); }}
        onDragEnd=${() => { setDrag(null); setOver(null); }} onDragLeave=${() => setOver(null)}
        onDragOver=${(e) => { if (fits) { e.preventDefault(); setOver(stage); } }}
        onDrop=${(e) => { e.preventDefault(); const from = drag; setDrag(null); setOver(null); if (from && fits) put(dropped(now, from, stage)); }}>
      <span class="ano">${nos.length > 1 ? `${nos[0]} to ${nos[nos.length - 1]}` : nos[0] || ""}</span>
      <span class="aname"><b>${soft(name)}</b> <span class="mono mut">${packageOf(stage)}</span>${n ? html` <span class="nc" title=${`${n} changed here`}>${n}</span>` : null}
        <span class="names">${steps.length ? steps.map((s) => s.label).join(", ") : "its tables and models only, no steps"}</span></span>
      <span class="row-gap">${steps.length ? html`<button class="link" aria-expanded=${isOpen ? "true" : "false"} aria-label=${`Steps of ${name}`} onClick=${() => setShown(isOpen ? null : stage)}>${isOpen ? "Close" : "Steps"}</button>` : null}
        <button class="link" aria-label=${`Take ${name} out of the run`} disabled=${alone} title=${alone ? "The loop would hold nothing: take the loop out first" : ""} onClick=${() => put(without(now, stage))}>Take out</button></span>
      <${Arrows} of=${stage} what=${name} up=${moved(now, stage, -1)} down=${moved(now, stage, 1)} move=${put} />
    </div>${isOpen ? html`<${StageSteps} key=${`${stage} steps`} steps=${steps} open=${open} stepEdit=${stepEdit} />` : null}`;
  };
  const box = (x) => {
    const loop = loops.find((l) => l.name === x.loop);
    const save = (args) => runEdit({ op: "set_loop", flow: data.flow, ...args });
    return html`<section class="abox" key=${`loop ${x.loop}`} data-stage=${`loop ${x.loop}`} aria-label=${`Loop ${x.loop}`}>
      <div class="ahead"><span>Loop <b>${soft(x.loop)}</b></span>
        ${loop ? html`<label>at most <${Limit} loop=${loop} field="max_iterations" label=${`Most passes of loop ${x.loop}`} save=${save} /> passes</label>
          <label>or once demand moves under <${Limit} loop=${loop} field="demand_change" label=${`Stop loop ${x.loop} once demand moves under, in percent`} save=${save} /> %</label>` : null}
        <span class="right row-gap"><button class="link" aria-label=${`Take out loop ${x.loop}`} title="Its stages stay in the run, and run once" onClick=${() => put(opened(now, x.loop))}>Take out the loop</button>
          <${Arrows} of=${`loop ${x.loop}`} what=${`loop ${x.loop}`} up=${loopMoved(now, x.loop, -1)} down=${loopMoved(now, x.loop, 1)} move=${put} /></span></div>
      ${x.steps.map(row)}</section>`;
  };
  // the stages between two loops are in one box
  const blocks = [];
  for (const x of now) {
    if (x.loop) blocks.push(x);
    else if (blocks.length && Array.isArray(blocks[blocks.length - 1])) blocks[blocks.length - 1].push(x);
    else blocks.push([x]);
  }
  const several = data.flows.length > 1;
  const out = data.out.filter((s) => !flat(now).includes(s));
  return html`<div class="head"><h1>Arrange the run</h1><p class="mut say">From top to bottom. Move a stage over the edge of a loop to put it in or take it out.</p></div>
    <div class="sheet"><div class="arrange">
      ${several ? html`<div class="vtabs" role="group" aria-label="Flows">${data.flows.map((f) => html`<button class="sht" aria-current=${f === data.flow ? "true" : "false"} onClick=${() => { setForm(null); setFlow(f); }}>${f}</button>`)}</div>` : null}
      ${error ? html`<p class="error">${error}</p>` : null}
      ${blocks.map((b, k) => Array.isArray(b) ? html`<div class="aone" key=${`between ${k}`}>${b.map(row)}</div>` : box(b))}
      ${out.length ? html`<h3>Not in this run</h3><div class="aone">${out.map((s) => html`<div class="ar off" key=${s}><span class="ano"></span>
        <span class="aname">${soft(nameOf(s))} <span class="mono mut">${packageOf(s)}</span></span><span></span>
        <button class="btn" aria-label=${`Put ${nameOf(s)} in the run`} onClick=${() => put([...now, s])}>Put in, last</button></div>`)}</div>` : null}
      ${form === "loop" ? html`<${NewLoop} run=${now} names=${now.filter((x) => x.loop).map((x) => x.loop)} close=${() => setForm(null)}
          put=${(name, first, last) => { setForm(null); put(looped(now, name, first, last)); }} />` :
        form === "flow" ? html`<${NewFlow} flows=${data.flows} like=${data.flow} close=${() => setForm(null)} put=${(name) => flowEdit("add_flow", name, name)} />` :
        html`<div class="row-gap abtns">${now.some((x) => !x.loop) ? html`<button class="btn" onClick=${() => setForm("loop")}>Put stages in a loop</button>` : null}
          <button class="btn" onClick=${() => setForm("flow")}>Add a flow</button>
          ${several ? html`<button class="link" onClick=${() => flowEdit("delete_flow", data.flow, "")}>Take out flow ${data.flow}</button>` : null}</div>`}
      <p class="mut sm">${data.from ? html`This project runs the <span class="mono">run:</span> of ${data.from}. A change here copies it into your project.yaml.` : html`Saved in <span class="mono">run:</span> in project.yaml.`}</p>
    </div></div>`;
}
