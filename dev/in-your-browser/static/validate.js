// Validating, on the Run screen: where the comparison of the base run stands, the one thing to press now, and the measures
// with their limits. `choicegraph validate` compares (run_validation.py), and validation.js sets the data up.
import { html, useEffect, useState } from "./vendor/preact-htm.js";
import { api, coded, plural } from "./common.js";
import { Next, Where } from "./next-steps.js";
import { Comparing, useValidating } from "./run-validation.js";

export const VALIDATE = ["Set up", "Compare", "Read"];

// reads: changes with the files of the project; setUp(): the page of the data; runBase(): the form that runs the model;
// results(run): what was compared, on the Results screen
export function ValidatePanel({ reads, setUp, runBase, results }) {
  const [state, setState] = useState(null);
  const [error, setError] = useState("");
  const [asked, setAsked] = useState(0);
  const job = useValidating(() => setAsked((n) => n + 1));
  useEffect(() => {
    let live = true;
    api("validation/state").then((s) => { if (live) { setState(s); setError(""); } }, (e) => live && setError(String(e.message || e)));
    return () => { live = false; };
  }, [reads, asked]);
  if (error) return html`<div class="fit bad why" role="alert">${error}</div>`;
  if (!state) return html`<p aria-busy="true">Reading…</p>`;
  const measures = state.measures;
  return html`<div class="va-panel"><${ValidateNext} state=${state} job=${job} setUp=${setUp} runBase=${runBase} results=${results} />
    <div class="va-job"><${Comparing} job=${job} /></div>
    ${measures.length ? html`<p>How close is the base run to data that no calibration or estimation used?</p>
      <ul class="va-list">${measures.map((m) => html`<li key=${m.name}><b>${m.said}</b><span class="mut sm">${m.limit}</span>
        ${m.chip ? html`<span class="chip">${m.chip}: shown, not counted</span>` : null}</li>`)}</ul>
      <p><button class="btn" onClick=${setUp}>Change the data</button></p>` : null}
    <p class="mut">${coded("Runs `choicegraph validate`, the same as from a shell.")}${state.file ? html` The data are in <span class="mono">${state.file}</span>.` : null}</p>
  </div>`;
}

// The Next strip of the validation, on the Run screen and on the page of the data, where setUp is not given
// state: as validation/state says; job: useValidating
export function ValidateNext({ state, job, setUp, runBase, results }) {
  const measures = state.measures, its = state.compared;
  const change = (label) => setUp ? html`<button class="btn strong" onClick=${setUp}>${label}</button>` : html`<${Where} at=${state.error ? ".cs-refused, .va-setup .fit.bad" : ".va-setup .va-kinds button, .va-setup .cs-pick"} />`;
  const compare = html`<button class="btn strong" disabled=${job.going} onClick=${job.start}>Compare</button>`;
  const read = its && (its.total ? `"${its.inside} of ${its.total} ${its.total === 1 ? "measure" : "measures"} inside"` : "the model has seen all of these data");
  return state.error ? html`<${Next} way=${VALIDATE} at=${0} says="repair the observed data" more=${state.error}>${change("Change the data")}</${Next}>` :
    !measures.length ? html`<${Next} way=${VALIDATE} at=${0} says="set up the observed data" more="Say what was counted or surveyed, and how close the model has to be.">${change("Set up")}</${Next}>` :
    !state.has_run ? html`<${Next} way=${VALIDATE} at=${1} says="run the base" more=${state.run_problem || "The comparison reads a saved run of the project as it is."}><button class="btn strong" onClick=${runBase}>Run the base</button></${Next}>` :
    job.going ? html`<${Next} way=${VALIDATE} at=${1} says="wait while it compares" more="It reads the saved run. No model runs again."><${Where} at=".va-job .link" /></${Next}>` :
    !its ? html`<${Next} way=${VALIDATE} at=${1} says="compare the base with your data" more="It reads the saved run. No model runs again and no coefficient changes.">${compare}</${Next}>` :
    its.stale ? html`<${Next} way=${VALIDATE} at=${1} says="compare again" more="The observed data or their limits have changed since the last comparison.">${compare}</${Next}>` :
    html`<${Next} way=${VALIDATE} at=${2} says=${`read the result: ${read}`} more=${its.cannot ? `${plural(its.cannot, "measure")} could not be compared.` : "One bar for each measure, and what is outside."}>
      <button class="btn strong" onClick=${() => results(state.run)}>See the result</button></${Next}>`;
}
