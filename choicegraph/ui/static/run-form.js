// The form of the Run screen, in the panel of the graph: what to start. The project as it is, its scenarios and its studies are
// ticked together, and a ticked study shows what it draws (study-run.js). The server says which commands that makes, how many runs, and which saved runs make way (ui/commands.py):
// it shows before anything starts. A calibration is started by itself (calibrate.js), and so are an estimation (estimate.js)
// and the validation of the base run (validate.js).
import { html, useEffect, useState } from "./vendor/preact-htm.js";
import { first, plural } from "./common.js";
import { CalibrateForm } from "./calibrate.js";
import { EstimateForm } from "./estimate.js";
import { ValidatePanel } from "./validate.js";
import { Got, ToGet, useGetting } from "./fetch-files.js";
import { CheckFirst } from "./data-check.js";
import { Problems } from "./problems.js";
import { CHECKPOINTS, COLD, given, Rare } from "./run-more-options.js";
import { OnlyChanged, StartAt, withPlaces } from "./run-from.js";
import { useStart, useWould } from "./run-preview.js";
import { StudyDraws } from "./study-run.js";

// what the form holds: the things that are ticked, and what its boxes say; an empty one is as the project says. as, passes: a
// calibration's. from: the saved run to carry on from, for only what changed (run-from.js). more: whether the machine's part is open
export const FORM = { things: ["base"], name: "", flow: "", sample: "", seed: "", seeds: "", memory: "", workers: "", at_once: "", cores: "", checkpoint: "", again: false, from: "", more: false, as: "", passes: "", start: "", mode: "", options: {}, rare: false };

// what stops a run before it starts: plan is {problems, to_get, error} of its flow, null while it is read
export const blocked = (plan) => !plan || Boolean(plan.error) || plan.problems.length > 0 || plan.to_get.length > 0;

// data: the saved runs, and the things that can be ticked; flows, chosen: those of run:, and the one to run; reads: changes with the
// files of the project; what: what carrying on from form.from would do; here: the steps that can be opened; send(body, form): start it, and what the form holds then;
// calibrates: null, or {list, name, what} of the calibrations; calibrate(name): show one (null: a run); setUp(name): the page to change one, or to make one with no name; estimates: whether the
// estimations show; estimate(name): the page of one, to make one with no name, and here with none said; validates: whether the
// validation shows; validate: {show(), setUp(), results(run)}; toStudy: to the studies; close: back to the run
// that is shown, when there is one; show: open this panel
export function RunForm({ data, form, what, setForm, plan, flows, chosen, reads, open, here, send, calibrates, calibrate, setUp, estimates, estimate, validates, validate, toStudy, close, show }) {
  const problems = plan && !plan.error ? plan.problems : [], lacks = plan && !plan.error ? plan.to_get : [];
  const getting = useGetting(reads), stopped = blocked(plan) || getting.goes, brings = getting.goes && getting.it.all;
  useEffect(() => { if (brings) show(); }, [brings]);  // a new project gets its data: on a phone the panel that says so is closed until asked for
  const before = html`
    ${plan && plan.error ? html`<div class="fit bad">The project does not read, so a run would not start: ${plan.error}</div>` : null}
    ${problems.length && !brings ? html`<div class="fit bad">Check found ${plural(problems.length, "problem")}${flows.length > 1 ? ` in flow ${chosen}` : ""}, so a run would stop before it starts.
      <${Problems} problems=${problems} open=${open} here=${here} /></div>` : null}
    <${Got} getting=${getting} />
    ${lacks.length ? html`<${ToGet} items=${lacks} getting=${getting} />` : null}`;
  const places = withPlaces(data.runs), from = places.some((r) => r.name === form.from) ? form.from : "";
  const saved = `${reads} ${data.runs.map((r) => `${r.name} ${r.status} ${r.started}`)}`;
  const tab = (on, go, label) => html`<button class="sht" aria-current=${on ? "true" : "false"} onClick=${() => { if (!on) go(); }}>${label}</button>`;
  return html`${close ? html`<button class="g-close" aria-label="Close" onClick=${close}>×</button>` : null}
    <nav class="vtabs" aria-label="What to start">${tab(!calibrates && !estimates && !validates, () => calibrate(null), "Run the model")}${tab(Boolean(estimates), () => estimate(), "Estimate it")}${tab(Boolean(calibrates), () => calibrate(""), "Calibrate it")}${tab(Boolean(validates), validate.show, "Validate it")}</nav>
    ${validates ? html`<${ValidatePanel} reads=${reads} setUp=${validate.setUp} runBase=${() => calibrate(null)} results=${validate.results} />` :
      estimates ? html`<${EstimateForm} signature=${reads} show=${estimate} />` : before}
    ${estimates || validates ? null : !calibrates ? html`
      ${data.several && data.runs.some((r) => r.times) ? html`<${StartAt} runs=${places} from=${from} pick=${(name) => setForm({ ...form, from: name, name: "" })} keep=${() => setForm({ ...form, checkpoint: "all", more: true })} kept=${form.checkpoint === "all" || data.holds.checkpoint === "set"} />` : null}
      ${from ? html`<${OnlyChanged} ...${{ runs: places, what, form, setForm, holds: data.holds, reads: saved, send, stopped }} />` :
        html`<${Runs} ...${{ data, form, setForm, flows, chosen, choose: plan && plan.choose || [], reads: saved, send, toStudy, stopped }} />`}` :
      calibrates.list ? html`<${CalibrateForm} list=${calibrates.list} name=${calibrates.name} pick=${calibrate} what=${calibrates.what} form=${form} setForm=${setForm} runs=${data.runs} holds=${data.holds} reads=${saved}
        send=${send} check=${stopped} open=${open} here=${here} setUp=${setUp} />` : html`<p>Reading…</p>`}`;
}

// in a tab, whose runs go one after the other and stay in its memory: how long they take, and how much room
// A phone ends a page much sooner than a computer, and Safari takes more than other browsers: a run of the Bay Area leaves 5 MB.
// Measured while 12 runs went in Safari's engine: 2.4 GB the way a phone runs them, and 3.4 GB the way a computer does
const phone = () => matchMedia("(pointer: coarse)").matches;
const muchMb = () => phone() ? 25 : navigator.vendor.startsWith("Apple") ? 50 : 250;
function Expected({ seconds, at_most, mb, runs }) {
  const time = seconds < 90 ? plural(Math.max(5, Math.round(seconds / 5) * 5), "second") :
    seconds < 5400 ? plural(Math.round(seconds / 60), "minute") : `${(seconds / 3600).toFixed(1)} hours`;
  return html`<p class="r-hint" role="status">${at_most ? "Less than about" : "About"} ${time}${runs > 1 ? ", one run after another" : ""}. Keep this tab open.</p>
    ${mb >= muchMb() ? html`<div class="fit bad">The saved runs take about ${mb < 1000 ? `${mb} MB` : `${(mb / 1000).toFixed(1)} GB`} of this tab's memory, and more while they go. ${phone() ? "A phone ends a page that takes too much" : "A browser may end a page that takes too much"}: fewer seeds take less.</div>` : null}`;
}

const BOXES = ["sample", "seed", "seeds", "memory", "workers", "at_once", "cores", "checkpoint"];

function Runs({ data, form, setForm, flows, chosen, choose, reads, send, toStudy, stopped }) {
  const [asking, setAsking] = useState(null);  // the saved runs that a second click replaces
  const things = data.things.filter((t) => form.things.includes(t.id) && !t.wrong);
  const studies = things.filter((t) => t.draws !== null), models = things.filter((t) => t.draws === null);
  const alone = things.length === 1 && models.length === 1, many = models.length > 1 || studies.length > 0 || Number(form.seeds) > 1;
  const scenarios = models.filter((t) => t.name);
  // what does not show does not count: runs at once of one run
  const counts = { at_once: many, workers: models.length, checkpoint: models.length, seed: models.length, seeds: models.length };
  const ask = things.length ? { things: things.map((t) => t.id), name: alone ? form.name.trim() : "", flow: chosen && chosen !== flows[0] ? chosen : "", again: form.again, options: given(form.options),
    start: scenarios.length ? form.start : "", mode: models.length && !choose.length ? form.mode : "",
    ...Object.fromEntries(BOXES.map((k) => [k, counts[k] === undefined || counts[k] ? form[k].trim() : ""])) } : null;
  const { would, wrong, sure } = useWould(ask, reads);
  const put = (more) => { setAsking(null); setForm({ ...form, ...more }); };
  const set = (k) => (e) => put({ [k]: e.target.value });
  const way = would && sure && !wrong ? would.way : [], asks = way.length > 0 && asking === way.join(" ");
  const lone = would && Object.keys(would.lone)[0];  // the run of a scenario whose own start has none
  const stale = would && ask ? studies.filter((t) => (would.studies[t.name] || {}).changed) : [];
  const start = async () => {
    if (way.length && !asks) { setAsking(way.join(" ")); return; }
    setAsking(null);
    await send({ ...ask, replace: way }, { ...form, name: "", again: false });  // the next run gets a free name again
  };
  const off = stopped || !ask || !would || Boolean(wrong) || !would.runs || stale.length > 0 && !form.again, press = useStart(ask, sure, off, start);
  const tick = (t) => {
    const on = things.includes(t), study = on && would && would.studies[t.name], saved = on && !alone && would && would.saves[t.id];
    const much = study ? study.kept === study.runs ? `its ${plural(study.runs, "run")} are there already` : `${plural(study.runs, "run")}${study.kept ? `, ${study.kept} of them there already` : ""}` : plural(t.draws || 0, "draw");
    const says = t.wrong || (t.draws !== null ? `study, ${much}${t.says ? `: ${first(t.says)}` : ""}` : first(t.says));
    return html`<li key=${t.id}><label><input type="checkbox" checked=${on} disabled=${Boolean(t.wrong)} onChange=${() => put({ things: data.things.filter((x) => x === t ? !on : things.includes(x)).map((x) => x.id) })} />
      <span><b class=${t.name ? "mono" : ""}>${t.name || "The project as it is"}</b>
        ${says ? html`<small class=${t.wrong ? "warn" : ""}>${says}</small>` : null}${saved && saved !== t.name ? html`<small>saved as <span class="mono">${saved}</span></small>` : null}</span></label></li>`;
  };
  const field = (k, label, hint, holder, more = {}) => html`<label class="r-field"><span>${label}${hint ? html`<small>${hint}</small>` : null}</span>
    <input class="mono" value=${form[k]} placeholder=${holder} onInput=${set(k)} ...${more} /></label>`;
  const holds = data.holds, both = studies.length > 0 && models.length > 0;
  const run = (n) => `runs/${n}`, listed = way.map((n, i) => html`${i ? i === way.length - 1 ? " and " : ", " : ""}<span class="mono">${run(n)}</span>`);
  return html`
    ${data.things.length > 1 ? html`<h4>What to run</h4><ul class="r-ticks">${data.things.map(tick)}</ul>` : null}
    ${!would || !ask ? null : lone ? html`<p class="r-hint"><span class="mono">${would.lone[lone]}</span> has no run yet. Tick it too: it goes first, and Results says what <span class="mono">${lone}</span> changes there.</p>`
      : would.no_base ? html`<p class="r-hint">There is no run of the project as it is yet to compare with. Tick it too: it goes first, and the scenarios take from it the steps before their change.</p>`
      : scenarios.length && form.start !== COLD ? html`<p class="r-hint">A scenario runs the steps from its change on, and takes the ones before it from the run that it starts from.</p>` : null}
    ${studies.map((t) => html`<${StudyDraws} key=${`${t.id} draws`} name=${t.name} alone=${things.length === 1} reads=${reads} change=${toStudy} />`)}
    ${stale.map((t) => html`<div class="fit bad" key=${t.id}>The runs saved in <span class="mono">${run(would.saves[t.id])}</span> are not what this study would make now: ${would.studies[t.name].changed}.
      <label class="r-again"><input type="checkbox" checked=${form.again} onChange=${(e) => put({ again: e.target.checked })} /> Make all its runs again</label></div>`)}
    ${flows.length > 1 ? html`<label class="r-field"><span>Flow</span><select value=${chosen} onChange=${set("flow")}>
      ${flows.map((f, k) => html`<option value=${f}>${f}${k ? "" : " (the first)"}</option>`)}</select></label>` : null}
    ${alone ? field("name", "Save it as", "", would && ask ? would.saves[things[0].id] || "" : "") : null}
    <h4>Households and seeds <small>Empty: as the project says</small></h4>
    ${field("sample", "Households", "a number, or a share such as 10%", holds.sample)}
    ${models.length ? field("seed", "Random seed", both ? "a study keeps the project's" : "", holds.seed, { inputmode: "numeric" }) : null}
    ${models.length ? field("seeds", "Runs with other seeds", "how many runs of each", "1", { inputmode: "numeric" }) : null}
    ${data.several ? html`<button class="r-fold" aria-expanded=${form.more ? "true" : "false"} onClick=${() => setForm({ ...form, more: !form.more })}><i aria-hidden="true">${form.more ? "▾" : "▸"}</i> Memory, cores, checkpoints</button>
      ${form.more ? html`${field("memory", "Memory", "GB, or a share such as 80%", holds.memory)}
        ${!models.length ? null : field("workers", "Blocks at once", "in one run", "automatic")}
        ${many ? field("at_once", "Runs at once", "", "as many as fit", { inputmode: "numeric" }) : null}
        ${field("cores", "Processor cores", "", holds.cores, { inputmode: "numeric" })}
        ${models.length ? html`<label class="r-field"><span>Checkpoints</span>
          <select value=${form.checkpoint} onChange=${set("checkpoint")}><option value="">${CHECKPOINTS[holds.checkpoint]}</option><option value="all">after every step</option></select></label>` : null}` : null}` : null}
    <${Rare} ...${{ form, put, holds, runs: data.runs, scenarios, models: models.length > 0, choose }} />
    ${wrong && ask ? html`<div class="fit bad why" role="alert">${wrong}</div>` : null}
    ${asks ? html`<div class="fit bad" role="alert">The results saved in ${listed} are deleted once the new ${way.length > 1 ? "runs finish" : "run finishes"}.
      ${alone ? html` To keep them, give the new run another name, such as <span class="mono">${would.free}</span>.` : " To keep one of them, run that one by itself, under another name."}${" "}
      <button class="slink" onClick=${() => setAsking(null)}>Keep ${way.length > 1 ? "them all" : "them"}</button></div>` : null}
    <${CheckFirst} things=${form.things} />
    <div class="run-tools"><button class="btn strong" disabled=${off} onClick=${press}>${
      !ask ? "Tick what to run" : asks ? way.length > 1 ? `Replace these ${way.length} runs` : `Replace ${run(way[0])}` : !would || would.runs === 1 ? "Start the run" : would.runs ? `Start ${would.runs.toLocaleString("en")} runs` : "All its runs are there"}</button></div>
    ${would && would.expected && ask && !wrong ? html`<${Expected} ...${would.expected} runs=${would.runs} />` : null}
    ${would && ask && !wrong ? html`<div class="r-cmd">The same as this from a shell: ${would.commands.map((c) => html`<code>${c}</code>`)}
      ${would.commands.length > 1 ? "They go one after the other, while the app is open." : alone ? html`It saves to <span class="mono">${run(would.saves[things[0].id])}</span>${way.length ? html`, <strong>replacing the run saved there</strong>` : ""}.` : null}</div>` : null}`;
}
