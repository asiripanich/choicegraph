// The choicegraph ui page. Everything it shows comes from the server's JSON; it keeps no model of the project.
// Left: every step in the order it runs (rail.js). Right: the open step (step.js), as one table, or the open loop
// (loop.js), with the bar of what the project changes under it (changes.js). The Graph screen is in graph-screen.js, the Run and Results screens are in
// runs.js, the Compare screen in compare.js, the Households screen in households.js. The address says which screen is open and
// what is picked on it, so that Back, Forward and a reload work.
import { html, render, useCallback, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { ChangeBar } from "./changes.js";
import { api, focusOn, GONE, labelOf, leave, plural, Stopped } from "./common.js";
import { CompareScreen } from "./compare.js";
import { GraphScreen } from "./graph-screen.js";
import { HouseholdsScreen } from "./households.js";
import { isLoop, LoopPage } from "./loop.js";
import { ProblemCount } from "./problems.js";
import { RunOrder } from "./rail.js";
import { ResultsScreen, RunScreen } from "./runs.js";
import { StepPage } from "./step.js";

const NO_CHANGES = { groups: [], counts: {}, total: 0, back: false, can_bring_back: false };

// #graph, #graph/STEP, #run, #run/calibrate/NAME, #results, #results/RUN, #results/RUN/steps (of a calibration: the run itself), #compare?... (compare-state.js),
// #households/RUN/HOUSEHOLD/N/CHOICE (households.js: N is a person's number, 0 for everyone; each part may be left out with those after it),
// or a step: #package.step or #package.step|its file
function placeFromHash() {
  if (/^#compare(\?|$)/.test(location.hash)) return { screen: "compare", hash: location.hash };
  let parts;
  try { parts = location.hash.slice(1).split("/").map(decodeURIComponent); } catch (e) { parts = [""]; }  // cut short
  const [head, run, part, n, choice] = parts;
  if (head === "graph") return { screen: "graph", picked: run || null };
  if (head === "run") return { screen: "run", calibrates: run === "calibrate", picked: part || "" };
  if (head === "results") return { screen: "results", picked: run || "", part: part || "" };
  if (head === "households") return { screen: "households", run: run || "", id: part || "", n: Number(n) || 0, choice: choice || "" };
  const [id, file] = parts.join("/").split("|");
  return { screen: "models", id: id || null, file: file || null };
}
const stepAddress = (id, file) => encodeURIComponent(file ? `${id}|${file}` : id);
const graphAddress = (step) => ["graph", step].filter(Boolean).map(encodeURIComponent).join("/");
const calibrateAddress = (name) => ["run", "calibrate", name].filter(Boolean).map(encodeURIComponent).join("/");
const resultsAddress = (run, part) => ["results", run, part].filter(Boolean).map(encodeURIComponent).join("/");
const householdsAddress = ({ run, id, n, choice }) => ["households", run, id, n || choice && "0", choice].filter(Boolean).map(encodeURIComponent).join("/");

// what the bar says when nothing is changed: what can be edited in the open tab
function idleWords(step, tab, loop) {
  if (loop) return "No changes. Click a number to edit it.";
  const model = step && !step.error && step.model;
  const sheet = model && model.sheet;
  if (!step || step.error) return "No changes.";
  if (!model || tab === "settings") return step.settings && step.settings.groups.length ? "No changes. Click any setting to edit it." : "No changes.";
  if (tab !== "table" && tab !== "nests" || sheet && sheet.shape === "fixed") return `No changes. This part is read only here: it is written in ${model.file}.`;
  if (model.coefficients_changed) return "No changes. These numbers are read only here.";
  if (tab === "nests") return "No changes. Click any scale to edit it.";
  return sheet && sheet.shape === "shares" ? "No changes. Click a Match by item to change it." : "No changes. Click any number to edit it.";
}

function App() {
  const [project, setProject] = useState(null);
  const [order, setOrder] = useState(null);
  const [place, setPlace] = useState(placeFromHash());
  const [where, setWhere] = useState(place.screen === "models" ? place : { id: null, file: null });  // the open step
  const [tab, setTab] = useState("table");  // of the open step
  const [step, setStep] = useState(null);
  const [changes, setChanges] = useState(NO_CHANGES);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [signature, setSignature] = useState(null);
  const [reads, setReads] = useState(0);  // the times the project was read: the open step is read again with it
  const [stopped, setStopped] = useState(false);  // the server no longer answers
  const [form, setForm] = useState({ name: null, flow: "", scenario: "", memory: "", workers: "", as: "", sample: "", passes: "" });  // the Run screen's
  const [saving, setSaving] = useState(0);  // the edits on their way to the files
  const later = useRef(null);
  const now = useRef(null);  // the project as it was last read
  now.current = project;
  const here = useRef(where);  // for an answer that comes when another step may be open
  here.current = where;
  const asked = useRef(new Map());  // the edits on their way: one asked for again before its answer is the same press
  const once = (key, send) => {
    const on = asked.current;
    if (!on.has(key)) on.set(key, send().finally(() => on.delete(key)));
    return on.get(key);
  };

  // ---- the address
  const last = useRef({ models: "", graph: "graph", run: "run", results: "results", compare: "compare", households: "households" });  // where each screen was
  const entry = useRef(history.state ? history.state.n : 0);  // the browser's entries are numbered, so that a Back can be refused
  const arrive = () => {
    const p = placeFromHash();
    last.current[p.screen] = location.hash.slice(1);
    setPlace(p);
    if (p.screen === "models") setWhere((w) => w.id === p.id && w.file === p.file ? w : p);
  };
  const visit = (address, replace) => {
    if (location.hash.slice(1) === address || !leave()) return;
    if (!replace) { location.hash = address; return; }
    history.replaceState({ n: entry.current }, "", `#${address}`);
    arrive();
  };
  const setScreen = (s) => { if (s !== place.screen) visit(last.current[s]); };

  const loadAll = useCallback(async () => {
    later.current = null;
    try {
      const [p, o, c] = await Promise.all([api("project"), api("steps"), api("changes")]);
      setProject(p);
      setOrder(o);
      setChanges(c.changes);
      setSignature(p.signature);
      setReads((n) => n + 1);  // not the signature: an edit soon reverted leaves that as it was
      setError(null);
    } catch (e) {
      if (e.stopped) setStopped(true);
      setError((old) => e.stopped && now.current ? old : String(e.message || e));  // the page stays, read only
    }
  }, []);

  useEffect(() => { loadAll(); }, []);
  useEffect(() => {
    let back = false;
    history.replaceState({ n: entry.current }, "");
    arrive();
    const on = () => {
      if (back) { back = false; return; }
      const to = history.state ? history.state.n : entry.current + 1;
      if (to !== entry.current && !leave()) { back = true; history.go(entry.current - to); return; }
      history.replaceState({ n: to }, "");
      entry.current = to;
      arrive();
    };
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  useEffect(() => {  // pick the first model when no step is open, unless a click has just changed the address
    if ([place, placeFromHash()].every((p) => p.screen === "models" && !p.id) && order && order.steps.length) {
      const first = order.steps.find((s) => s.kind === "model") || order.steps[0];
      visit(stepAddress(first.id), true);
    }
  }, [order, place]);
  useEffect(() => {
    if (!where.id || isLoop(where.id)) return;
    let stop = false;  // a slow answer about the step before must not replace this one
    const q = `step?id=${encodeURIComponent(where.id)}` + (where.file ? `&file=${encodeURIComponent(where.file)}` : "");
    // while a file does not read (it is being edited by hand) the step stays as it was, with any term being written
    api(q).then((s) => { if (!stop) setStep((old) => s.unread && old && !old.error ? old : s); },
      (e) => {
        if (e.stopped) setStopped(true);
        if (!stop) setStep((old) => e.stopped && old && old.id === where.id ? old : { label: labelOf(where.id), error: String(e.message || e) });
      });
    return () => { stop = true; };
  }, [where.id, where.file, reads]);
  useEffect(() => {  // the files are the truth: when one changes, read again
    let missed = 0;
    const timer = setInterval(async () => {
      try {
        const { signature: now } = await api("signature");
        missed = 0;
        setStopped(false);
        if (signature && now !== signature && !later.current) loadAll();
      } catch (e) {
        if (e.stopped && ++missed > 1) setStopped(true);
      }
    }, 2000);
    return () => clearInterval(timer);
  }, [signature]);

  const failed = (e) => { if (e.stopped) setStopped(true); else setNotice(String(e.message || e)); };

  // a change of any step's settings or place, or of the open model's files; the server answers with the step as it now
  // reads. In a starter's package a move or a take out is one line of steps: in project.yaml; in a package.yaml the
  // project owns, that file is edited.
  const stepEdit = useCallback((id, op, args, file = id === here.current.id ? here.current.file : null) => once(JSON.stringify([id, file, op, args]), async () => {
    const from = here.current;
    clearTimeout(later.current);
    later.current = null;
    setSaving((n) => n + 1);
    try {
      const out = await api("edit", { step: id, file, op, ...args });
      setChanges(out.changes);
      setNotice(null);
      const open = here.current === from && id === from.id && (from.file || file) === file;
      if (out.step && open) setStep(out.step);
      if (!out.step && open) {  // taken out: open the step that now has its place
        setStep(null);  // never act on the step that went
        const o = await api("steps");
        const next = o.steps.find((s) => s.package === (step && step.package) && s.index >= (args.index || 0)) || o.steps[0];
        if (next) visit(stepAddress(next.id), true);
      }
      if (out.step && !out.step.checked) later.current = setTimeout(loadAll, 600);  // lint looks again once the typing rests
      else loadAll();  // the run order's marks and the problem count
      return true;
    } catch (e) {
      failed(e);
      return false;
    } finally {
      setSaving((n) => n - 1);
    }
  }), [step]);
  // a limit of a loop of the run order, in project.yaml
  const loopEdit = useCallback((args) => once(JSON.stringify(args), async () => {
    clearTimeout(later.current);
    later.current = null;
    setSaving((n) => n + 1);
    try {
      const out = await api("edit", { op: "set_loop", ...args });
      setChanges(out.changes);
      setNotice(null);
      await loadAll();  // the run order and lint's problems, and the open step again
      return true;
    } catch (e) {
      failed(e);
      return false;
    } finally {
      setSaving((n) => n - 1);
    }
  }), []);
  // of the step that is shown, which is still the one before while the next is read
  const shownFile = ((step && step.files || []).find((f) => f.open) || {}).file || null;
  const edit = useCallback((op, args) => stepEdit(step.id, op, args, shownFile), [step, shownFile]);
  const undo = useCallback((what) => once(JSON.stringify(what), async () => {
    const from = here.current;
    clearTimeout(later.current);
    later.current = null;
    setSaving((n) => n + 1);
    try {
      const out = await api("undo", from.id ? { ...what, open: { step: from.id, file: from.file } } : what);
      setChanges(out.changes);
      if (out.step && !out.step.error && here.current === from) setStep(out.step);  // not only once lint has looked
      setNotice(null);
      await loadAll();
    } catch (e) {
      failed(e);
    } finally {
      setSaving((n) => n - 1);
    }
  }), []);

  if (error) return html`<div class="app"><div class="stopped"><h1>Could not read the project</h1><p class="error">${error}</p></div></div>`;
  if (!project || !order) return html`<p class="loading">Reading the project…</p>`;
  const open = (id, file) => visit(stepAddress(id, file));
  const problems = project.problems || [];
  // what a screen reader is told as it changes
  const status = [saving ? "Saving" : changes.total ? `${plural(changes.total, "change")}` : "", project.error ? "A file does not read" :
    step && step.checked === false ? "Checking" : problems.length ? `${plural(problems.length, "problem")} found` : "Every step fits"].filter(Boolean).join(". ");
  const skip = () => focusOn(() => { const to = document.querySelector(".page .sheet") || document.querySelector("main"); if (to) to.tabIndex = -1; return to; });
  const frame = (body) => html`<${Stopped.Provider} value=${stopped}><div class="app">
    <button class="skip" onClick=${skip}>Skip to the ${place.screen === "models" && !isLoop(where.id) ? "table" : "page"}</button>
    <${Top} project=${project} problems=${problems} screen=${place.screen} setScreen=${setScreen} open=${open} stopped=${stopped} />
    <p class="unseen" role="status">${stopped ? "" : status}</p>
    ${stopped ? html`<div class="notice" role="alert"><span>${GONE}</span></div>` : null}
    ${body}</div><//>`;
  if (place.screen === "graph") return frame(html`<${GraphScreen} picked=${place.picked} pick=${(step) => visit(graphAddress(step))} open=${open} reads=${reads} />`);
  if (place.screen === "results") return frame(html`<${ResultsScreen} signature=${signature} open=${open} picked=${place.picked} part=${place.part}
    setPicked=${(run, part) => visit(resultsAddress(run, part))} compare=${(to) => visit(to.slice(1))} calibrate=${(name) => visit(calibrateAddress(name))} />`);
  if (place.screen === "compare") return frame(html`<${CompareScreen} hash=${place.hash} visit=${(to, replace) => visit(to.slice(1), replace)} signature=${signature} />`);
  if (place.screen === "households") return frame(html`<${HouseholdsScreen} place=${place} visit=${(to, replace) => visit(householdsAddress(to), replace)} toRun=${() => visit("run")} signature=${signature} />`);
  if (place.screen === "run") return frame(html`<${RunScreen} project=${project} order=${order} open=${open} form=${form} setForm=${setForm}
    seeResults=${(run) => visit(resultsAddress(run))} calibrates=${place.calibrates} picked=${place.picked} calibrate=${(name) => visit(name === null ? "run" : calibrateAddress(name))} />`);
  const unread = project.error;
  const loop = isLoop(where.id) ? (order.loops || []).find((l) => `loop:${l.name}` === where.id) : null;
  return frame(html`<div class="cols">
      <${RunOrder} order=${order} current=${where.id} open=${open} stepEdit=${stepEdit} counts=${changes.counts} />
      <main class="page">
        ${notice ? html`<div class="notice" role="alert"><span>${notice}</span><button class="link" onClick=${() => setNotice(null)}>Close</button></div>` : null}
        ${unread ? html`<div class="notice" role="alert"><span><b>The project could not be read.</b> ${unread}<br />${step && !step.error ? "The step below is as it was before. " : ""}The page follows once the file reads again.</span></div>` : null}
        ${isLoop(where.id) ? loop ? html`<${LoopPage} key=${loop.name} loop=${loop} steps=${order.steps} open=${open} save=${loopEdit} />` :
            unread ? null : html`<div class="stopped"><h1>${where.id.slice(5)}</h1><p class="error">The run has no loop of this name.</p></div>` :
          step && step.error && unread ? null : !step ? html`<p class="loading">Reading the step…</p>` :
          step.error ? html`<div class="stopped"><h1>${step.label || step.id || "Step"}</h1><p class="error">${step.error}</p></div>` :
          html`<${StepPage} key=${`${step.id}|${shownFile || ""}`} step=${step} open=${open} edit=${edit} stepEdit=${stepEdit} undo=${undo} changes=${changes} showing=${setTab}
            seeGraph=${() => visit(graphAddress(step.id))} />`}
        <${ChangeBar} changes=${unread ? NO_CHANGES : changes} step=${where.id} saving=${saving > 0} idle=${unread ? "What the project changes shows here once the file reads again." : idleWords(step, tab, isLoop(where.id))} undo=${undo} />
      </main>
    </div>`);
}

function Top({ project, problems, screen, setScreen, open, stopped }) {
  const tab = (id, name) => html`<button class="tab" aria-current=${screen === id ? "page" : "false"} onClick=${() => setScreen(id)}>${name}</button>`;
  return html`<header class="top">
    <span class="mark" aria-hidden="true"></span><span class="brand">choicegraph</span>
    <span class="proj">${project.name}</span>${project.extends && project.extends.length ? html`<span class="ext">extends ${project.extends.join(", which extends ")}</span>` : null}
    <nav class="tabs" aria-label="Screens">${tab("models", "Models")}${tab("graph", "Graph")}${tab("run", "Run")}${tab("results", "Results")}${tab("compare", "Compare")}${tab("households", "Households")}</nav>
    <span class="right">${stopped ? null : project.error ? html`<span class="nofit">A file does not read</span>` :
      problems.length ? html`<${ProblemCount} problems=${problems} open=${open} />` : html`<span class="fits">✓ Every step fits</span>`}</span>
  </header>`;
}

render(html`<${App} />`, document.getElementById("app"));
