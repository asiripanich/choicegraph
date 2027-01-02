// Running only what changed: the Run form when a saved run kept places to carry on from (ui/continue_run.py). It says what an edit made out
// of date, which steps run again and which are taken from the saved run, and the graph beside it shows the same.
import { html, useState } from "./vendor/preact-htm.js";
import { plural } from "./common.js";
import { CHECKPOINTS } from "./run-more-options.js";
import { useStart, useWould } from "./run-preview.js";
import { said } from "./run-times.js";

/** The saved runs that can be carried on, the newest first. */
export const withPlaces = (runs) => (runs || []).filter((r) => r.places).sort((a, b) => String(b.started).localeCompare(String(a.started)));

/** What each step's row of the graph says before it starts. what: the server's answer (api/carry); null while there is none. */
export const aheadRows = (what, steps) => {
  const again = new Set(what.again);
  return new Map(steps.map((s) => [s.id, !what.ok || again.has(s.id) ? { is: "again", text: "again", title: "It runs again" } : { is: "never", title: `Taken from ${what.run}` }]));
};

// Where the next run starts. from: the run to carry on from, or ""; pick(run): another; keep(): have the next run keep places; kept: whether it does
export function StartAt({ runs, from, pick, keep, kept }) {
  const choice = (on, go, name, says, off) => html`<li><label><input type="radio" name="r-from" checked=${on} disabled=${off} onChange=${go} /><span><b>${name}</b><small>${says}</small></span></label></li>`;
  return html`<h4>What to run again</h4><ul class="r-ticks">
    ${choice(!from, () => pick(""), "The runs that you tick", "")}
    ${choice(Boolean(from), () => pick((runs.find((r) => r.outcome === "finished") || runs[0]).name), "Only what changed", runs.length ? "after an edit of the project: the rest is taken from a saved run" : "no saved run kept checkpoints", !runs.length)}</ul>
    ${runs.length || kept ? null : html`<p class="r-hint">Have the next run keep checkpoints, and after an edit only the steps that it changes run again. <button class="g-link" onClick=${keep}>Keep checkpoints in the next run</button></p>`}`;
}

// What was edited since the run, each edit once: a file is often read by many steps
function Changed({ what }) {
  const by = new Map();
  for (const s of what.changed) by.set(s.reason, [...(by.get(s.reason) || []), s.step]);
  return by.size ? html`<h4>Changed since <span class="mono">${what.run}</span> ran</h4><ul class="r-changed">${[...by].map(([reason, steps]) => html`<li key=${reason}>${reason}
    <small title=${steps.map(said).join(", ")}>${steps.length > 2 ? `read by ${plural(steps.length, "step")}, first by ${said(steps[0])}` : `in ${steps.map(said).join(" and ")}`}</small></li>`)}</ul>` : null;
}

// what: what carrying on would do (api/carry), null while it is read; send(body, form): start it
export function OnlyChanged({ runs, what, form, setForm, holds, reads, send, stopped }) {
  const [asking, setAsking] = useState(false);  // whether a second click replaces a saved run
  const { from } = form, ready = Boolean(what && what.ok);
  const ask = ready ? { from, name: form.name.trim(), ...Object.fromEntries(["memory", "workers", "cores"].map((k) => [k, form[k].trim()])), checkpoint: form.checkpoint } : null;
  const { would, wrong, sure } = useWould(ask, reads);
  const put = (more) => { setAsking(false); setForm({ ...form, ...more }); };
  const to = would && ask ? would.saves[`from/${from}`] : "", way = Boolean(would && sure && !wrong && would.way.length);
  const run = (n) => html`<span class="mono">${n}</span>`;
  const start = async () => {
    if (way && !asking) { setAsking(true); return; }
    setAsking(false);
    await send({ ...ask, replace: way ? would.way : [] }, { ...form, name: "" });
  };
  const field = (k, label, hint, holder, more = {}) => html`<label class="r-field"><span>${label}${hint ? html`<small>${hint}</small>` : null}</span>
    <input class="mono" value=${form[k]} placeholder=${holder} onInput=${(e) => put({ [k]: e.target.value })} ...${more} /></label>`;
  const off = stopped || !ask || !would || Boolean(wrong), press = useStart(ask, sure, off, start);
  const over = what && what.status !== "finished";
  return html`
    ${runs.length > 1 ? html`<label class="r-field"><span>Carry on from</span><select value=${from} onChange=${(e) => put({ from: e.target.value })}>${runs.map((r) => html`<option value=${r.name}>${r.name}</option>`)}</select></label>` : null}
    ${!what ? html`<p>Reading what changed…</p>` : html`
      ${ready ? html`<div class="r-carry" role="status">${over ? html`<p>${run(from)} ${what.status === "failed" ? "failed" : "stopped"}${what.stopped ? ` at ${said(what.stopped)}` : ""}. What it had done till then is not lost.</p>` : null}
          <p><b>${plural(what.again.length, "step")} run${what.again.length === 1 ? "s" : ""} again</b>, from ${said(what.again[0])} on.</p>
          <p><b>${plural(what.keeps.length, "step")}</b> ${what.keeps.length === 1 ? "is" : "are"} taken from ${run(from)}, which stays as it is.</p></div>
        <${Changed} what=${what} />
        <p>The households and the random seed are those of ${run(from)}${what.scenario ? html`, and so is its scenario ${run(what.scenario)}` : ""}. The input files and the skims are not checked: run everything when one of them changed.</p>` :
        html`<${Changed} what=${what} /><div class=${`fit ${what.changed.length || what.status !== "finished" ? "bad" : "good"}`}>${what.why}</div>`}
      ${what.unseen ? html`<p class="r-hint">Not checked: ${what.unseen}.</p>` : null}`}
    ${ready ? html`<label class="r-field"><span>Save it as</span><input class="mono" value=${form.name} placeholder=${to} onInput=${(e) => put({ name: e.target.value })} /></label>
      <button class="r-fold" aria-expanded=${form.more ? "true" : "false"} onClick=${() => put({ more: !form.more })}><i aria-hidden="true">${form.more ? "▾" : "▸"}</i> Memory, cores, checkpoints</button>
      ${form.more ? html`${field("memory", "Memory", "GB, or a share such as 80%", holds.memory)}
        ${field("workers", "Blocks at once", "", "automatic")}
        ${field("cores", "Processor cores", "", holds.cores, { inputmode: "numeric" })}
        <label class="r-field"><span>Checkpoints</span><select value=${form.checkpoint} onChange=${(e) => put({ checkpoint: e.target.value })}><option value="">${CHECKPOINTS[holds.checkpoint]}</option><option value="all">after every step</option></select></label>` : null}` : null}
    ${wrong && ask ? html`<div class="fit bad why" role="alert">${wrong}</div>` : null}
    ${asking && way ? html`<div class="fit bad" role="alert">The results saved in ${run(`runs/${to}`)} are deleted once the new run finishes. To keep them, give the new run another name, such as ${run(would.free)}.
      <button class="slink" onClick=${() => setAsking(false)}>Keep them</button></div>` : null}
    <div class="run-tools"><button class="btn strong" disabled=${off} onClick=${press}>${asking && way ? `Replace runs/${to}` : ready ? `Run ${plural(what.again.length, "step")} again` : "Nothing to start"}</button></div>
    ${would && ask && !wrong ? html`<div class="r-cmd">The same as this from a shell: ${would.commands.map((c) => html`<code>${c}</code>`)}
      It saves to ${run(`runs/${to}`)}${way ? html`, <strong>replacing the run saved there</strong>` : ""}.</div>` : null}`;
}

// Under how a run went: that it took steps from another. compare(): the two beside each other in Results; null when the other is gone
export function TookFrom({ it, compare }) {
  const from = it.run.carried_on;
  if (!from) {
    const why = it.run.every_step, every = `Every step ${it.goes ? "runs" : "ran"}`;
    return !why ? null : html`<p>${why.startsWith("--cold") ? `${every}, as you asked: nothing is taken from another run.` : `${every}: ${why}.`}</p>`;
  }
  return html`<p>${it.kept.size ? `${plural(it.kept.size, "step")} ${it.kept.size === 1 ? "was" : "were"}` : "The first steps were"} taken from <span class="mono">${from.run}</span>. ${it.kept.size === 1 ? "Its name is grey." : it.kept.size ? "Their names are grey." : ""}</p>
    ${compare ? html`<div class="run-tools"><button class="btn" onClick=${compare}>Compare with ${from.run}</button></div>` : null}`;
}
