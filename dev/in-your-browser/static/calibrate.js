// Calibrating, on the Run screen: the calibrations to pick from, what the picked one will do, the form that starts it, and
// how near each pass came while it goes. The plan comes from ui/calibration_list.py, the passes from ui/run_queue.py.
import { html, useState } from "./vendor/preact-htm.js";
import { apart, Sample, value } from "./calibration.js";
import { first, labelOf, plural, soft } from "./common.js";
import { CALIBRATE, Next, Where } from "./next-steps.js";
import { given, Rare } from "./run-more-options.js";
import { useStart, useWould } from "./run-preview.js";

const passes = (n) => `${n} ${n === 1 ? "pass" : "passes"}`;

// list: the project's calibrations; name: the picked one; what: its plan, once read; form, setForm: what is typed; runs: the
// saved ones; send(body, form): start it, and what the form holds then; check: the problems of the project itself, already shown; open: opens a step;
// holds: what a run has where a box is empty; reads: changes with the project and its saved runs; setUp(name): the page that changes one, or makes one with no name
export function CalibrateForm({ list, name, pick, what, form, setForm, runs, holds, reads, send, check, open, here, setUp }) {
  const [asking, setAsking] = useState(null);  // the saved run that a second click replaces
  const ask = { calibration: name, name: form.as.trim(), sample: form.sample, passes: form.passes, cores: form.cores, options: given(form.options) };
  const { would, wrong, sure } = useWould(name ? ask : null, reads);
  const last = (n) => runs.find((r) => r.name === n && r.calibration);
  const chosen = list.find((c) => c.name === name);
  const set = (k) => (e) => { setAsking(null); setForm({ ...form, [k]: e.target.value }); };
  const to = form.as.trim() || name;
  const replaces = runs.some((r) => r.name === to);
  const start = async () => {
    if (replaces && asking !== to) { setAsking(to); return; }
    setAsking(null);
    await send({ ...ask, replace: replaces ? to : null }, { ...form, as: "" });
  };
  const trouble = !chosen ? [`This project has no calibration ${name}.`] : chosen.error ? [chosen.error] : what ? what.problems : [];
  const off = check || trouble.length > 0 || !what || !what.plan || Boolean(wrong), press = useStart(ask, sure, off, start);
  const more = html`<button class="btn" onClick=${() => setUp("")}>+ New calibration</button>`;
  if (!list.length) return html`<div><${Next} way=${CALIBRATE} at=${0} says="make your first one" more="Say what the model should give, such as how many go by train."><button class="btn strong" onClick=${() => setUp("")}>+ New calibration</button></${Next}>
    <p class="mut">A calibration moves the coefficients that you pick until the model gives the shares that you ask for, such as those of a survey.</p></div>`;
  const goesOn = cuts(chosen ? [chosen] : []).some((c) => c.stopped.passes && !c.stopped.refused);
  return html`<div>
    ${!chosen ? html`<${Next} way=${CALIBRATE} at=${0} says="pick one below" more="Or make a new one." />` : trouble.length ? html`<${Next} way=${CALIBRATE} at=${1} says="repair the calibration" more="The red box says what is wrong."><button class="btn strong" onClick=${() => setUp(name)}>Change it</button></${Next}>` :
      goesOn && !asking ? html`<${Next} way=${CALIBRATE} at=${2} says="carry on where it stopped" more="Or start it again from the first pass."><button class="link" disabled=${off} onClick=${press}>Start again from pass 1</button><${Where} at=".cgo .btn.strong" /></${Next}>` :
      html`<${Next} way=${CALIBRATE} at=${2} says=${asking && replaces ? "say what goes with the saved result" : "start the calibration"} more=${check ? "The project has problems to repair first: see above." : asking && replaces ? "" : "Your project does not change until you accept the result."}>
        <button class="btn strong" disabled=${off} onClick=${press}>${asking && replaces ? `Replace runs/${to}` : chosen.stopped ? "Start again from pass 1" : "Start the calibration"}</button></${Next}>`}
    ${asking && replaces ? html`<div class="notice" role="alert"><span>The result saved in <span class="mono">runs/${to}</span> is replaced once this one finishes. If you stop it, the saved result comes back.</span>
      <button class="btn" onClick=${() => setAsking(null)}>Keep it</button></div>` : null}
    <ul class="saved cpick" aria-label="Calibrations">${list.map((c) => html`<li class=${c.name === name ? "picked" : ""}>
      <button aria-pressed=${c.name === name ? "true" : "false"} onClick=${() => { setAsking(null); pick(c.name); }}><span class="mono">${c.name}</span>
        ${c.description ? html`<span class="mut sm">${first(c.description)}</span>` : null}
        ${c.stopped && c.stopped.passes ? html`<span class="mut sm">Stopped after pass ${c.stopped.passes}</span>` : null}
        ${last(c.name) ? html`<span class="mut sm">Last time: ${last(c.name).calibration.met} of ${last(c.name).calibration.rows} target rows met</span>` : null}</button></li>`)}</ul>
    <div class="run-tools">${chosen ? html`<button class="btn" onClick=${() => setUp(name)}>Change ${name}</button>` : null}${more}</div>
    ${trouble.length ? html`<div class="fit bad why">${trouble.map((t) => html`<p>${t}</p>`)}</div>` : null}
    ${cuts(chosen ? [chosen] : []).map((c) => html`<${CarryOn} key=${c.run} c=${c} send=${send} check=${check} />`)}
    ${chosen && !trouble.length ? what && what.plan ? html`<${Plan} key=${name} what=${what} limit=${Number(form.passes) || what.passes} open=${open} here=${here} />` :
      check ? null : html`<p class="mut">Reading what it will do…</p>` : null}
    <div class="run-form">
      <label>Name <input class="mono" value=${form.as} placeholder=${name} onInput=${set("as")} /></label>
      <label>Households <input class="mono" value=${form.sample} placeholder="default" onInput=${set("sample")} title="a number (1000) or a share (10%), to try it quickly; all for every one" /></label>
      <label>Passes, at most <input class="mono" value=${form.passes} placeholder=${what ? what.passes : ""} onInput=${set("passes")} title="how many times it runs the model again" /></label>
    </div>
    <${Rare} ...${{ form, put: (more) => { setAsking(null); setForm({ ...form, ...more }); }, holds, calibrates: true }} />
    ${wrong ? html`<div class="fit bad why" role="alert">${wrong}</div>` : null}
    <p class="mut">${would && !wrong ? html`Runs <span class="mono">${would.commands[0]}</span>, the same as from a shell. ` : ""}It saves to <span class="mono">runs/${to}</span>${replaces ? html`, <strong>replacing the result saved there</strong>` : ""}.</p>
  </div>`;
}

// Of a list of calibrations, those that can go on: each in the run of its name, and in runs of other names
export const cuts = (list) => list.flatMap((c) => [...(c.stopped ? [{ name: c.name, run: c.name, stopped: c.stopped }] : []), ...(c.others || []).map((at) => ({ name: c.name, run: at.run, stopped: at }))]);

// c: one of them, with how far it came (ui/calibration_list.py)
export function CarryOn({ c, send, check }) {
  const s = c.stopped;
  const [typed, setTyped] = useState("");
  if (!s.passes || s.refused) return html`<section class="cgo" aria-label="Carry on">${c.run !== c.name ? html`<p class="mut">Saved as <span class="mono">runs/${c.run}</span></p>` : null}<p><b>It stopped${s.passes ? ` after pass ${s.passes}` : ""}, and cannot be carried on.</b></p><p class="why">${s.refused}</p></section>`;
  const least = s.passes + 1;
  const upTo = typed.trim() || (s.used_up || s.passes >= s.limit ? String(Math.max(s.limit, 2 * s.passes)) : "");  // the ones done included
  const wrong = upTo && !(Number(upTo) >= least);
  const over = s.changed.length > 0;
  return html`<section class="cgo" aria-label="Carry on">
    ${c.run !== c.name ? html`<p class="mut">Saved as <span class="mono">runs/${c.run}</span></p>` : null}
    <p><b>${s.used_up ? `It made all its ${passes(s.passes)}, and more may bring it nearer.` : `It stopped after pass ${s.passes}.`}</b>${" "}
      Best so far: pass ${s.best.number}, with <strong>${s.best.met} of ${s.best.rows}</strong> target rows met.</p>
    ${over ? html`<p>Changed since: ${s.changed.join("; ")}. So it starts over, and tries the coefficients of pass ${s.best.number} in its second pass.</p>` : null}
    <div class="run-tools"><label>Passes, at most <input class="mono" value=${typed} placeholder=${upTo || s.limit} onInput=${(e) => setTyped(e.target.value)} title="in all, the ones it has made included" /></label>
      <button class="btn strong" disabled=${check || wrong} onClick=${() => send({ calibration: c.name, name: c.run, resume: true, passes: upTo, replace: c.run })}>${over ? `Start from pass ${s.best.number}'s coefficients` : `Carry on from pass ${s.passes}`}</button></div>
    ${wrong ? html`<p class="why">Give ${least} or more: the passes it has made count too.</p>` : null}
  </section>`;
}

// ---------------------------------------------------------------------- what it will do
function Plan({ what, limit, open, here }) {
  const p = what.plan;
  const aims = p.targets.filter((t) => t.calibrated);
  const rows = aims.reduce((n, t) => n + t.rows.filter((r) => r.used).length, 0);
  const cells = p.shifts.reduce((n, s) => n + s.cells, 0);
  const moved = [...new Set(p.shifts.flatMap((s) => s.steps))];
  const step = (id) => here.has(id) ? html`<button class="link" onClick=${() => open(id)}>${soft(labelOf(id))}</button>` : html`<span class="mono">${soft(labelOf(id))}</span>`;
  const listed = (ids) => ids.map((id, k) => html`${k ? ", " : ""}${step(id)}`);
  return html`<section class="cplan" aria-label="What it will do">
    <ol class="cloop">
      <li><b>Move</b><strong>${plural(cells, "coefficient")}</strong><span>in ${plural(p.shifts.length, "group")}, of ${listed(moved)}</span></li>
      <li><b>Run</b><strong>${p.again.length} of ${p.steps} steps</strong><span>${p.again.length > 1 ? html`from ${step(p.again[0])} to ${step(p.again[p.again.length - 1])}` : listed(p.again)}</span></li>
      <li><b>Compare</b><strong>${plural(rows, "target row")}</strong><span>${aims.map((t, k) => html`${k ? ", " : ""}<span class="mono">${soft(t.name)}</span>`)}</span></li>
    </ol>
    <p class="cback"><span aria-hidden="true">↺</span> Again until every row is met, ${passes(limit)} at most. Then one full run is saved.</p>
    ${p.targets.map((t) => html`<details class="summary"><summary>${t.calibrated ? "Targets of" : "Only reported:"} <span class="mono">${t.name}</span> <span class="mut sm">${plural(t.rows.length, "row")}${t.source ? `, ${t.source}` : ""}</span></summary><${Targets} t=${t} /></details>`)}
    <details class="summary"><summary>Coefficients to adjust <span class="mut sm">${plural(p.shifts.length, "group")}</span></summary>
      <table class="data"><thead><tr><th>coefficients that move together</th><th>of</th><th class="r">coefficients</th><th class="r">may move</th></tr></thead>
        <tbody>${p.shifts.map((s) => html`<tr><td>${first(s.said)}</td><td>${listed(s.steps)}</td><td class="r mono">${s.cells}</td><td class="r mono">${signed(s.lowest)} to ${signed(s.highest)}</td></tr>`)}</tbody></table></details>
    ${p.warnings.length ? html`<details class="summary cfew"><summary>${plural(p.warnings.length, "warning")} <span class="sm">about the targets</span></summary><ul class="vnotes">${p.warnings.map((w) => html`<li>${w}</li>`)}</ul></details>` : null}
    ${p.notes.length ? html`<details class="summary"><summary>How it is worked out <span class="mut sm">${plural(p.notes.length, "note")}</span></summary><ul class="vnotes">${p.notes.map((n) => html`<li>${n}</li>`)}</ul></details>` : null}
    <p class="mut sm">Written in <span class="mono">${what.file}</span>.</p>
  </section>`;
}

const signed = (x) => `${x > 0 ? "+" : x < 0 ? "\u2212" : ""}${Number(Math.abs(x).toFixed(3))}`;

function Targets({ t }) {
  const sampled = t.rows.some((r) => r.sample !== null);
  return html`<div class="table-wrap"><table class="data"><thead><tr><th>${first(t.of) || "row"}</th><th class="r">target</th><th class="r">may be off by</th>${sampled ? html`<th class="r">sample</th>` : null}</tr></thead>
    <tbody>${t.rows.map((r) => html`<tr class=${r.used ? "" : "mut"}><td>${first(r.said.join(", ")) || t.name}${r.used ? "" : " (not used)"}</td><td class="r mono">${value(r.target, t)}</td>
      <td class="r mono">${apart(r.tolerance, t, false)}</td>${sampled ? html`<td class="r mono"><${Sample} r=${r} /></td>` : null}</tr>`)}</tbody></table></div>`;
}

// ---------------------------------------------------------------------- how it goes
// c: the run's calibration (its passes so far, and the most it may make); part: the pass of the step that began last
// ("pass 2", or "pass 2 again" where an earlier pass is the one kept); busy: whether that step still runs
export function Going({ c, running, part, busy, putBack, name }) {
  const now = part ? Number(part.replace(/\D/g, "")) : 0;
  const again = Boolean(part) && part.endsWith(" again");
  const ended = c.passes.length;
  const last = ended ? c.passes[ended - 1] : null;
  const doing = !running ? null :
    again ? ["Last run", busy ? `the whole model with the coefficients of pass ${now}, to save` : "saving the run and its report"] :
    !ended && c.from ? ["Again", busy ? "running the project up to the coefficients that change" : "getting ready to carry on"] :
    now > ended ? [`Pass ${now}`, !busy ? "comparing with the targets" : now === 1 ? "running the project as it is" : "running with the new coefficients"] :
    !ended ? ["Pass 1", "getting ready"] :
    ended === c.from && (now === 0 || (busy && now === ended)) ? [`Pass ${ended}`, "once more, to carry on from it"] :
    busy ? [`Pass ${now}`, "running on to the end of the model"] :
    last.met === last.rows || ended === c.limit ? ["Last run", "saving the run and its report"] : [`Pass ${ended + 1}`, "working out the new coefficients"];
  if (!ended && !running) return null;
  return html`<section class="cgoing" aria-label="Passes">
    <ol>${c.passes.map((p) => html`<li><b>Pass ${p.number}</b><span class=${`cpass${p.met === p.rows ? " all" : ""}`} aria-hidden="true"><i style=${{ width: `${p.rows ? 100 * p.met / p.rows : 0}%` }}></i></span>
        <span><strong class=${p.met === p.rows ? "vmet" : ""}>${p.met} of ${p.rows}</strong> target rows met</span>
        <span class="mut">${p.met === p.rows ? "" : `furthest off: ${times(p.furthest)} its tolerance`}${again && p.number === now ? html` <span class="chip">kept</span>` : null}</span></li>`)}
      ${doing ? html`<li class="on"><b>${doing[0]}</b><span class="cpass now" aria-hidden="true"></span><span class="cdoing">${first(doing[1])}…</span></li>` : null}</ol>
    ${running && c.limit && doing[0] !== "Last run" ? html`<p class="mut sm">It ends when every row is met, when two passes in a row get no nearer, or after ${passes(c.limit)}.</p>` : null}
    ${putBack ? html`<p>The result that <span class="mono">runs/${name}</span> had before is back as it was.</p>` : null}
  </section>`;
}

const times = (x) => `${x >= 9.95 ? Math.round(x) : x.toFixed(1)} \u00d7`;
