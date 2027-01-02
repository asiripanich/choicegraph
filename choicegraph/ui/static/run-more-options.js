// The choices of the Run form that few runs need, under one fold: what scenarios start from, shares in place of single choices, and
// other values for the project's own options. What each stands for in a command: ui/commands.py.
import { html } from "./vendor/preact-htm.js";
import { plural } from "./common.js";

export const COLD = ":cold";
export const CHECKPOINTS = { auto: "automatic", set: "as the project says", "": "none" };  // what an empty box means, by holds.checkpoint
const filled = (options) => Object.entries(options).filter(([, v]) => v.trim());
export const given = (options) => Object.fromEntries(filled(options).map(([k, v]) => [k, v.trim()]));

// form, put(more): what is typed; holds: what a run has where a box is empty; runs: the saved ones; scenarios: those that are
// ticked; models: whether anything but a study is; choose: the steps that need one choice for each person; calibrates: for a calibration, which has cores here too
export function Rare({ form, put, holds, runs = [], scenarios = [], models, choose = [], calibrates }) {
  const own = Object.entries(holds.options || {}), shares = form.mode === "fractional" && !choose.length;
  if (!calibrates && !models && !own.length) return null;
  const bases = runs.filter((r) => r.outcome === "finished" && r.times && !r.scenario && !r.calibration && r.name !== holds.base && !r.name.includes("/"));
  const set = filled(form.options).length + (calibrates ? (form.cores.trim() ? 1 : 0) : (scenarios.length && form.start ? 1 : 0) + (models && shares ? 1 : 0));
  return html`<button type="button" class="r-fold" aria-expanded=${form.rare ? "true" : "false"} onClick=${() => put({ rare: !form.rare })}><i aria-hidden="true">${form.rare ? "▾" : "▸"}</i> More settings${set ? ` (${set} set)` : ""}</button>
    ${form.rare ? html`<div class="r-rare">
      ${calibrates ? html`<label class="r-field"><span>Processor cores</span><input class="mono" inputmode="numeric" value=${form.cores} placeholder=${holds.cores} onInput=${(e) => put({ cores: e.target.value })} /></label>` : null}
      ${scenarios.length ? html`<label class="r-field"><span>Scenarios start from<small>${form.start === COLD ? "every step runs, and the road times and shadow prices are worked out from the start" : form.start ? "a run of the same households, seed and options" : "the steps before a change are taken from it, and its last road times and shadow prices"}</small></span>
        <select value=${form.start} onChange=${(e) => put({ start: e.target.value })}><option value="">${holds.base}${scenarios.some((t) => t.below) ? ", or the scenario that it starts from" : ""}</option>${bases.map((r) => html`<option value=${r.name}>${r.name}</option>`)}<option value=${COLD}>nothing: from the start</option></select></label>` : null}
      ${models ? html`<label class="r-field"><span>Result<small>${choose.length ? `no probabilities here: ${choose[0]}${choose.length > 1 ? ` and ${plural(choose.length - 1, "more step")} need` : " needs"} simulated choices` : "one simulated choice each, or the probability of every alternative"}</small></span>
        <select value=${shares ? "fractional" : ""} disabled=${choose.length > 0} onChange=${(e) => put({ mode: e.target.value })}><option value="">simulated choices</option><option value="fractional">probabilities</option></select></label>
        ${shares ? html`<p class="r-hint">In such a run nobody makes one choice, so Explain and Results' Alternatives tab can't open it.</p>` : null}` : null}
      ${own.length ? html`<h4>The project's options <small>Empty: as the project says</small></h4>${own.map(([name, value]) => html`<label class="r-field" key=${name}><span class="mono">${name}</span>
        <input class="mono" value=${form.options[name] || ""} placeholder=${value || "its default"} onInput=${(e) => put({ options: { ...form.options, [name]: e.target.value } })} /></label>`)}` : null}</div>` : null}`;
}
