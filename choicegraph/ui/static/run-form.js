// The form of the Run screen, in the panel of the graph: what to start, `choicegraph run` or `choicegraph calibrate`
// (calibrate.js), with the command that a person would type.
import { html, useState } from "./vendor/preact-htm.js";
import { plural } from "./common.js";
import { CalibrateForm } from "./calibrate.js";
import { Problems, ToGet } from "./problems.js";

// name null: a free one; flow "": the one the app shows; as, sample, passes: a calibration's
export const FORM = { name: null, flow: "", scenario: "", memory: "", workers: "", as: "", sample: "", passes: "" };

// what stops a run before it starts: plan is {problems, to_get, error} of its flow, null while it is read
export const blocked = (plan) => !plan || Boolean(plan.error) || plan.problems.length > 0 || plan.to_get.length > 0;

// data: the saved runs and scenarios; flows, chosen: those of run:, and the one to run; here: the steps that can be opened;
// send(body, form): start it, and what the form holds then; calibrates: null, or {list, name, what} of the calibrations;
// calibrate(name): show one (null: a run); setUp(name): the page to change one, or to make one with no name; close: back to the run that is shown, when there is one
export function RunForm({ data, form, setForm, plan, flows, chosen, open, here, send, calibrates, calibrate, setUp, close }) {
  const [asking, setAsking] = useState(null);  // the saved run that a second click replaces
  const names = data.runs.map((r) => r.name);
  const free = form.scenario && !names.includes(form.scenario) ? form.scenario : data.free_name;
  const name = (form.name || "").trim() || free, flow = chosen && chosen !== flows[0] ? chosen : "";  // the command needs no --flow for the first
  const replaces = names.includes(name), asks = replaces && asking === name;
  const set = (k) => (e) => { setAsking(null); setForm({ ...form, [k]: e.target.value }); };
  const start = async () => {
    if (replaces && !asks) { setAsking(name); return; }
    setAsking(null);
    const { scenario, memory, workers } = form;
    await send({ name, flow, scenario, memory, workers, replace: replaces ? name : null }, { ...form, name: null });  // the next run gets a free name again
  };
  const cmd = ["choicegraph run .", `--name ${name}`, flow && `--flow ${flow}`, form.scenario && `--scenario ${form.scenario}`,
    form.memory.trim() && `--memory ${form.memory.trim()}`, form.workers.trim() && `--workers ${form.workers.trim()}`].filter(Boolean).join(" ");
  const problems = plan && !plan.error ? plan.problems : [], lacks = plan && !plan.error ? plan.to_get : [];
  const before = html`
    ${plan && plan.error ? html`<div class="fit bad">The project does not read, so a run would not start: ${plan.error}</div>` : null}
    ${problems.length ? html`<div class="fit bad">Lint found ${plural(problems.length, "problem")}${flows.length > 1 ? ` in flow ${chosen}` : ""}, so a run would stop before it starts.
      <${Problems} problems=${problems} open=${open} here=${here} /></div>` : null}
    ${lacks.length ? html`<${ToGet} items=${lacks} />` : null}`;
  const tab = (on, to, label) => html`<button class="sht" aria-current=${on ? "true" : "false"} onClick=${() => { if (!on) calibrate(to); }}>${label}</button>`;
  const field = (k, label, hint, value, holder) => html`<label class="r-field"><span>${label}${hint ? html`<small>${hint}</small>` : null}</span>
    <input class="mono" value=${value} placeholder=${holder} onInput=${set(k)} /></label>`;
  return html`${close ? html`<button class="g-close" aria-label="Close" onClick=${close}>×</button>` : null}
    <nav class="vtabs" aria-label="What to start">${tab(!calibrates, null, "Run the model")}${tab(Boolean(calibrates), "", "Calibrate it")}</nav>
    ${calibrates ? calibrates.list ? html`${before}<${CalibrateForm} list=${calibrates.list} name=${calibrates.name} pick=${calibrate} what=${calibrates.what} form=${form} setForm=${setForm} runs=${data.runs}
      send=${send} lint=${blocked(plan)} open=${open} here=${here} setUp=${setUp} />` : html`<p>Reading…</p>` : html`
    ${before}
    ${data.scenarios.length ? html`<label class="r-field"><span>Scenario</span><select value=${form.scenario} onChange=${set("scenario")}>
      <option value="">none: the project as it is</option>${data.scenarios.map((f) => html`<option value=${f}>${f}</option>`)}</select></label>` : null}
    ${flows.length > 1 ? html`<label class="r-field"><span>Flow</span><select value=${chosen} onChange=${set("flow")}>
      ${flows.map((f, k) => html`<option value=${f}>${f}${k ? "" : " (the first)"}</option>`)}</select></label>` : null}
    ${field("name", "Save it as", "", form.name === null ? free : form.name, free)}
    ${field("memory", "Memory", "GB, or a percent of the machine's", form.memory, "default")}
    ${field("workers", "Workers", "a number, or auto", form.workers, "default")}
    ${asks ? html`<div class="fit bad" role="alert">The results saved in <span class="mono">runs/${name}</span> are deleted once the new run finishes. To keep them, give the new run another name, such as <span class="mono">${data.free_name}</span>.
      <button class="slink" onClick=${() => setAsking(null)}>Keep them</button></div>` : null}
    <div class="run-tools"><button class="btn strong" disabled=${blocked(plan)} onClick=${start}>${asks ? `Replace runs/${name}` : "Start the run"}</button></div>
    <p class="r-cmd">The same as this from a shell: <code>${cmd}</code> It saves to <span class="mono">runs/${name}</span>${replaces ? html`, <strong>replacing the run saved there</strong>` : ""}.</p>`}`;
}
