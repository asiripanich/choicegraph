// The choicegraph ui page. Everything it shows comes from the server's JSON; it keeps no model of the project.
// Left: every step in the order it runs (rail.js). Right: the open step (step.js), as one table, with the bar of what
// the project changes under it (changes.js). The Run and Results screens are in runs.js, the Compare screen in compare.js.
import { html, render, useCallback, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { ChangeBar } from "./changes.js";
import { api, draft, leave, plural } from "./common.js";
import { CompareScreen } from "./compare.js";
import { RunOrder } from "./rail.js";
import { ResultsScreen, RunScreen } from "./runs.js";
import { StepPage } from "./step.js";

const NO_CHANGES = { groups: [], counts: {}, total: 0, back: false, can_bring_back: false };

// what the address opens: #run, #results, #compare?..., else a step of the Models screen, #package.step|file
const SCREENS = ["run", "results", "compare"];
const screenOf = (hash) => SCREENS.find((s) => hash === `#${s}` || hash.startsWith(`#${s}?`)) || "models";

function stepFromHash() {
  const [id, file] = decodeURIComponent(location.hash.slice(1)).split("|");
  return { id: id || null, file: file || null };
}

function idleWords(step) {
  if (!step || step.error) return "No changes.";
  if (!step.model) return step.settings && step.settings.groups.length ? "No changes. Click any setting to edit it." : "No changes.";
  if (step.model.coefficients_changed) return "No changes made here.";
  return step.model.sheet && step.model.sheet.shape === "shares" ? "No changes. Click a Match by item to change it." : "No changes. Click any number to edit it.";
}

function App() {
  const [project, setProject] = useState(null);
  const [order, setOrder] = useState(null);
  const [hash, setHash] = useState(location.hash);
  const [where, setWhere] = useState(screenOf(location.hash) === "models" ? stepFromHash() : { id: null, file: null });
  const [step, setStep] = useState(null);
  const [changes, setChanges] = useState(NO_CHANGES);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [signature, setSignature] = useState(null);
  const [reads, setReads] = useState(0);  // the times the project was read: the open step is read again with it
  const screen = screenOf(hash);
  const compared = useRef("#compare");  // the Compare screen as it was left
  const [saving, setSaving] = useState(0);  // the edits on their way to the files
  const later = useRef(null);
  const stepHash = () => where.id ? `#${encodeURIComponent(where.file ? `${where.id}|${where.file}` : where.id)}` : "#";
  const setScreen = (s) => { if (s !== screen && leave()) { draft.text = null; location.hash = s === "models" ? stepHash() : s === "compare" ? compared.current : `#${s}`; } };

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
      setError(String(e.message || e));
    }
  }, []);

  useEffect(() => { loadAll(); }, []);
  useEffect(() => {
    const on = () => {
      draft.text = null;
      setHash(location.hash);
      if (screenOf(location.hash) === "models") setWhere(stepFromHash());
      if (screenOf(location.hash) === "compare") compared.current = location.hash;
    };
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  useEffect(() => {  // pick the first model when no step is open
    if (screen === "models" && !where.id && order && order.steps.length) {
      const first = order.steps.find((s) => s.kind === "model") || order.steps[0];
      location.replace(`#${encodeURIComponent(first.id)}`);
    }
  }, [order, where.id, screen]);
  useEffect(() => {
    if (!where.id) return;
    let stop = false;  // a slow answer about the step before must not replace this one
    const q = `step?id=${encodeURIComponent(where.id)}` + (where.file ? `&file=${encodeURIComponent(where.file)}` : "");
    // while a file does not read (it is being edited by hand) the step stays as it was, with any term being written
    api(q).then((s) => { if (!stop) setStep((old) => s.unread && old && !old.error ? old : s); },
      (e) => { if (!stop) setStep({ error: String(e.message || e) }); });
    return () => { stop = true; };
  }, [where.id, where.file, reads]);
  useEffect(() => {  // the files are the truth: when one changes, read again
    const timer = setInterval(async () => {
      try {
        const { signature: now } = await api("signature");
        if (signature && now !== signature && !later.current) loadAll();
      } catch (e) { /* the server stopped: keep what is shown */ }
    }, 2000);
    return () => clearInterval(timer);
  }, [signature]);

  // a change of any step's settings or place, or of the open model's files; the server answers with the step as it now
  // reads. In a starter's package a move or a take out is one line of steps: in project.yaml; in a package.yaml the
  // project owns, that file is edited.
  const stepEdit = useCallback(async (id, op, args) => {
    clearTimeout(later.current);
    later.current = null;
    setSaving((n) => n + 1);
    try {
      const out = await api("edit", { step: id, file: id === where.id ? where.file : null, op, ...args });
      setChanges(out.changes);
      setNotice(null);
      if (out.step && id === where.id) setStep(out.step);
      if (!out.step && id === where.id) {  // taken out: open the step that now has its place
        setStep(null);  // never act on the step that went
        const o = await api("steps");
        const next = o.steps.find((s) => s.package === (step && step.package) && s.index >= (args.index || 0)) || o.steps[0];
        if (next) location.replace(`#${encodeURIComponent(next.id)}`);
      }
      if (out.step && !out.step.checked) later.current = setTimeout(loadAll, 600);  // lint looks again once the typing rests
      else loadAll();  // the run order's marks and the problem count
      return true;
    } catch (e) {
      setNotice(String(e.message || e));
      return false;
    } finally {
      setSaving((n) => n - 1);
    }
  }, [where.id, where.file, step]);
  const edit = useCallback((op, args) => stepEdit(where.id, op, args), [where.id, stepEdit]);
  const undo = useCallback(async (what) => {
    setSaving((n) => n + 1);
    try {
      const out = await api("undo", what);
      setChanges(out.changes);
      setNotice(null);
      await loadAll();
    } catch (e) {
      setNotice(String(e.message || e));
    } finally {
      setSaving((n) => n - 1);
    }
  }, []);

  if (error) return html`<div class="app"><div class="stopped"><h1>Could not read the project</h1><p class="error">${error}</p></div></div>`;
  if (!project || !order) return html`<p class="loading">Reading the project…</p>`;
  const open = (id, file) => {
    const to = encodeURIComponent(file ? `${id}|${file}` : id);
    if (location.hash.slice(1) !== to && leave()) location.hash = to;
  };
  const top = html`<${Top} project=${project} screen=${screen} setScreen=${setScreen} />`;
  if (screen === "compare") return html`<div class="app">${top}<${CompareScreen} hash=${hash} signature=${signature} /></div>`;
  if (screen === "results") return html`<div class="app">${top}<${ResultsScreen} open=${open} /></div>`;
  if (screen === "run") return html`<div class="app">${top}<${RunScreen} project=${project} order=${order} open=${open} /></div>`;
  const unread = project.error;
  return html`<div class="app">${top}
    <div class="cols">
      <${RunOrder} order=${order} current=${where.id} open=${open} stepEdit=${stepEdit} counts=${changes.counts} />
      <main class="page">
        ${notice ? html`<div class="notice" role="alert"><span>${notice}</span><button class="link" onClick=${() => setNotice(null)}>Close</button></div>` : null}
        ${unread ? html`<div class="notice" role="alert"><span><b>The project could not be read.</b> ${unread}<br />${step && !step.error ? "The step below is as it was before. " : ""}The page follows once the file reads again.</span></div>` : null}
        ${step && step.error && unread ? null : !step ? html`<p class="loading">Reading the step…</p>` :
          step.error ? html`<div class="stopped"><h1>${step.id || "Step"}</h1><p class="error">${step.error}</p></div>` :
          html`<${StepPage} key=${`${step.id}|${((step.files || []).find((f) => f.open) || {}).file || ""}`} step=${step} open=${open} edit=${edit} stepEdit=${stepEdit} undo=${undo} changes=${changes} />`}
        <${ChangeBar} changes=${changes} step=${where.id} saving=${saving > 0} idle=${idleWords(step)} undo=${undo} />
      </main>
    </div>
  </div>`;
}

function Top({ project, screen, setScreen }) {
  const n = (project.problems || []).length;
  const tab = (id, name) => html`<button class="tab" aria-current=${screen === id ? "page" : "false"} onClick=${() => setScreen(id)}>${name}</button>`;
  return html`<header class="top">
    <span class="mark" aria-hidden="true"></span><span class="brand">choicegraph</span>
    <span class="proj">${project.name}</span>${project.extends && project.extends.length ? html`<span class="ext">extends ${project.extends.join(", which extends ")}</span>` : null}
    <nav class="tabs" aria-label="Screens">${tab("models", "Models")}${tab("run", "Run")}${tab("results", "Results")}${tab("compare", "Compare")}</nav>
    <span class="right">${project.error ? html`<span class="nofit">A file does not read</span>` :
      n ? html`<span class="nofit" title=${project.problems.join("\n")}>${plural(n, "problem")} found</span>` : html`<span class="fits">✓ Every step fits</span>`}</span>
  </header>`;
}

render(html`<${App} />`, document.getElementById("app"));
