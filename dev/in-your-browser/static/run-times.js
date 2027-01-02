// What a run says of its steps, for the Run screen: the time on each row of the graph, the passes of a loop, and the panel's
// tables. A run is what the server says of it (ui/run_queue.py): its progress has a row for each step and pass, with the blocks.
import { html } from "./vendor/preact-htm.js";
import { labelOf, plural } from "./common.js";

const two = (n) => String(n).padStart(2, "0");
const minutes = (s) => s < 3600 ? `${Math.floor(s / 60)}:${two(s % 60)}` : `${Math.floor(s / 3600)}:${two(Math.floor(s % 3600 / 60))}:${two(s % 60)}`;
export const clock = (t) => minutes(Math.floor(t));
export const secs = (t) => t < 0.05 ? "<0.1 s" : t < 9.95 ? `${t.toFixed(1)} s` : t < 59.5 ? `${Math.round(t)} s` : minutes(Math.round(t));
const count = (n) => n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e4 ? `${Math.round(n / 1e3)}k` : n.toLocaleString("en");
export const passes = (n) => `${n} pass${n === 1 ? "" : "es"}`;
const words = (name) => name.replace(/_/g, " ");
export const said = (id) => words(labelOf(id));  // as the graph names a step

const idOf = (s) => `${s.package}.${s.name}`;
const done = (s) => s.parts.filter((p) => p.status === "done").length;

/** What the screen shows of a run. order: the run order of its flow. */
export function read(run, order) {
  const all = run.progress.steps, part = all.length ? all[all.length - 1].part : null;  // of a calibration: the pass it is in
  const mine = all.filter((s) => s.part === part);
  const ran = new Map(order.steps.map((s) => [s.id, []]));
  for (const s of mine) if (ran.has(idOf(s))) ran.get(idOf(s)).push(s);
  const ended = new Map((run.progress.passes || []).filter((p) => p.part === part).map((p) => [`${p.loop}|${p.iteration}`, p]));
  const from = run.carried_on, at = from ? order.steps.findIndex((s) => s.id === from.after) : -1;  // the steps that it took from another run
  const kept = new Set(order.steps.slice(0, at + 1).map((s) => s.id).filter((id) => !ran.get(id).length));
  const loops = order.loops.map((l) => ({ ...l, passes: Math.max(0, ...mine.filter((s) => s.loop === l.name).map((s) => s.iteration || 0)) })).filter((l) => l.passes);
  const status = run.running ? "running" : run.status || "stopped";
  return { run, part, ran, kept, ended, loops, status, goes: run.running, broke: !run.running && status !== "finished" && status !== "checkpoint", began: mine.length > 0 };
}

export const sum = (cells) => cells.reduce((t, s) => t + s.seconds, 0);
export const longest = (it) => Math.max(0, ...[...it.ran.values()].flat().map((s) => s.seconds));

/** Each step's row of the graph. view: "now" (the pass that goes, or the last), "all" (the passes added up), or a pass
 *  ("LOOP|2"); rows: the rows that a step chose for in place of its time; most: the longest step of a run before this one, or 0. */
export function rowsOf(it, steps, view, rows, most) {
  const out = new Map(), at = new Map(it.loops.map((l) => [l.name, l.passes]));
  const [loop, pass] = view.includes("|") ? [view.slice(0, view.lastIndexOf("|")), Number(view.slice(view.lastIndexOf("|") + 1))] : [null, 0];
  for (const { id } of steps) {
    const cells = it.ran.get(id), last = cells[cells.length - 1];
    let s = last, seconds = last ? last.seconds : 0, is = null;
    if (last && last.loop) {
      if (loop === last.loop) s = cells.find((c) => c.iteration === pass);
      else if (view === "now" && last.iteration < at.get(last.loop)) {
        if (it.goes) is = "old";
        else s = undefined;
      }
      if (view === "all" || loop && loop !== last.loop) seconds = sum(cells);
      else if (s) seconds = s.seconds;
    }
    if (it.kept.has(id)) {
      out.set(id, { is: "never", title: `Taken from ${it.run.carried_on.run}` });
      continue;
    }
    if (!s) {
      out.set(id, { is: it.goes ? "wait" : it.broke ? "never" : "", title: it.goes ? "It has not run yet" : it.part ? "The last pass had no need to run it" : "It did not run" });
      continue;
    }
    const pieces = s.blocks > 1 && done(s) < s.blocks && (s.status === "running" || s.status === "done" && it.goes);
    is = is || (s.status === "running" ? "now" : pieces ? "part" : s.status);
    const text = pieces ? `${done(s)}/${s.blocks}` : is === "failed" || is === "stopped" ? is : !rows ? secs(seconds) : is === "now" || !s.rows ? "" : count(s.rows);
    const title = is === "old" ? "From the pass before" : pieces ? `${done(s)} of ${s.blocks} blocks done` : `${secs(seconds)}${s.rows ? `, ${s.rows.toLocaleString("en")} rows` : ""}`;
    out.set(id, { is, text, title, value: rows ? s.rows : is === "now" && !most ? 0 : seconds, share: pieces ? done(s) / s.blocks : null });
  }
  const top = Math.max(rows ? 0 : most, ...[...out.values()].map((r) => r.value || 0));
  for (const r of out.values()) if (r.share == null) r.share = top && r.value ? r.value / top : 0;
  return out;
}

// ---------------------------------------------------------------------- the passes of the loops
export function Passes({ it, view, setView }) {
  if (!it.loops.length) return null;
  const chip = (to, name, note, title) => html`<button key=${to} aria-pressed=${view === to ? "true" : "false"} title=${title} onClick=${() => setView(to)}><b>${name}</b><span>${note}</span></button>`;
  return html`<div class="r-passes" role="group" aria-label="Passes of the loop">
    ${it.goes ? chip("now", "Now", "the pass that runs") : it.broke ? chip("now", "At the end", "how far it came") : null}
    ${!it.goes || it.loops.some((l) => l.passes > 1) ? chip("all", "All passes", "added up") : null}
    ${it.loops.map((l) => Array.from({ length: l.passes }, (_, i) => {
      const p = it.ended.get(`${l.name}|${i + 1}`), moved = p && p.demand_change;
      return chip(`${l.name}|${i + 1}`, `${it.loops.length > 1 ? `${words(l.name)}, pass` : "Pass"} ${i + 1}`,
        !p ? it.goes ? "running" : "not ended" : `${secs(p.seconds)}${moved == null ? "" : `, ${(100 * moved).toFixed(2)}% moved${p.converged ? " ✓" : ""}`}`,
        moved == null ? "" : `How much of the demand moved since the pass before.${l.demand_change ? ` The loop ends under ${l.demand_change}%.` : ""}`);
    }))}</div>`;
}

// ---------------------------------------------------------------------- the panel of a step
// view: as rowsOf has it
export function StepTimes({ it, step, view }) {
  const cells = it.ran.get(step);
  if (!cells) return null;
  const top = Math.max(0.001, ...cells.map((s) => s.seconds));
  const held = (s) => s.held_gb == null ? "" : `${s.held_gb.toFixed(1)} GB`;
  const shown = cells.find((s) => view === `${s.loop}|${s.iteration}`) || cells[cells.length - 1];
  return html`<section class="r-times" aria-label="Its times"><h4>In ${it.run.shown || it.run.name}</h4>
    ${!cells.length ? html`<p>It ${it.kept.has(step) ? `was taken from ${it.run.carried_on.run}` : it.goes ? "has not run yet" : "did not run"}.</p>` : html`<table><thead><tr><th></th><th>time</th><th></th><th>rows</th><th title="The most memory that a process held as the step ended">memory</th></tr></thead><tbody>
      ${cells.map((s) => html`<tr class=${`r-${s.status}`}><td>${s.iteration ? `Pass ${s.iteration}` : "Once"}</td><td class="r">${s.status === "failed" || s.status === "stopped" ? s.status : secs(s.seconds)}</td>
        <td class="r-bar"><i style=${{ width: `${100 * s.seconds / top}%` }}></i></td><td class="r">${s.rows ? s.rows.toLocaleString("en") : ""}</td><td class="r">${held(s)}</td></tr>`)}
      ${cells.length > 1 ? html`<tr class="r-sum"><td>All</td><td class="r">${secs(sum(cells))}</td><td></td><td></td><td></td></tr>` : null}</tbody></table>`}
    ${shown && shown.blocks > 1 ? html`<h4>Blocks of households${shown.iteration ? `, pass ${shown.iteration}` : ""}</h4><ul class="r-blocks">${Array.from({ length: shown.blocks }, (_, i) => {
      const p = shown.parts.find((b) => b.block === i + 1);
      return html`<li class=${p ? `r-${p.status}` : ""}><b>${i + 1}</b> ${!p ? it.goes ? "waits" : "did not run" : p.status === "done" ? secs(p.seconds) : p.status}</li>`;
    })}</ul>` : null}</section>`;
}

/** Where the time of a run went: its longest steps, each over all its passes. */
export function Longest({ it, pick }) {
  const cost = [...it.ran].map(([id, cells]) => ({ id, seconds: sum(cells), n: cells.length })).filter((c) => c.seconds > 0.05).sort((a, b) => b.seconds - a.seconds).slice(0, 6);
  return cost.length ? html`<h4>${it.goes ? "Longest so far" : "Where the time went"}</h4><ul class="r-cost">${cost.map((c) => html`<li key=${c.id}><button class="g-link" onClick=${() => pick(c.id)}>${said(c.id)}</button>
    <em>${secs(c.seconds)}${c.n > 1 ? ` in ${passes(c.n)}` : ""}</em><i style=${{ width: `${100 * c.seconds / cost[0].seconds}%` }}></i></li>`)}</ul>` : null;
}

/** What a run that failed says, its first line in plain words: the step and the kind of error stand elsewhere. */
export function reason(message) {
  const [head] = (message || "").split("\n");
  const plain = head.replace(/^\S+ \([^)]*\): (\w+: )?/, "").replace(/, e\.g\. .*$/, "");
  return plain || "It did not say why.";
}
export const Why = ({ message }) => html`<div class="fit bad" role="alert"><b>${reason(message)}</b>
  ${message && reason(message) !== message.trim() ? html`<details><summary>The whole message</summary><span class="why">${message}</span></details>` : null}</div>`;

export const nowIn = (it) => [...it.ran].filter(([, cells]) => cells.some((s) => s.status === "running")).map(([id]) => id);
export const failedIn = (it) => ([...it.ran].find(([, cells]) => cells.some((s) => s.status === "failed")) || [null])[0];
export const never = (it) => plural([...it.ran].filter(([id, cells]) => !cells.length && !it.kept.has(id)).length, "step");
