// The choicegraph ui page. Everything it shows comes from the server's JSON; it keeps no model of the project.
// Left: every step in the order it runs (run-order.js). Right: the open step (step.js), as one table, or the open loop
// (loop.js), with the bar of what the project changes under it (changes.js). The Project screen, with the settings of every run,
// is in project-screen.js, the scenarios side by side in scenarios-screen.js, the Run screen, on the graph of the model, in run-screen.js, the Results screen in results.js, the
// Explain screen in households.js. The address says which screen is open and what is picked on it, so that Back, Forward and a
// reload work.
import { html, render, useCallback, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { CalibrationPage } from "./calibrate-setup.js";
import { ChangeBar } from "./changes.js";
import { useGuide } from "./chat-guide.js";
import { api, focusOn, GONE, kept, keyOf, labelOf, OTHERS, leave, plural, Stopped } from "./common.js";
import { readHash, writeHash } from "./compare-state.js";
import { ADD, AddPage, isAdd } from "./add.js";
import { AgainstPage } from "./compare-activitysim.js";
import { ArrangePage, isRun } from "./arrange.js";
import { FindPage } from "./find.js";
import { HelpPanel, placeOf, useHelp } from "./help.js";
import { ExplainScreen } from "./households.js";
import { isLoop, LoopPage } from "./loop.js";
import { ProblemCount } from "./problems.js";
import { FolderButton } from "./own-folder.js";
import { PAGES, ProjectScreen } from "./project-screen.js";
import { touch } from "./select-cells.js";
import { RunOrder } from "./run-order.js";
import { ResultsScreen } from "./results.js";
import { EstimationPage } from "./estimate.js";
import { SpecificationTerms } from "./estimate-terms.js";
import { FORM } from "./run-form.js";
import { RunScreen } from "./run-screen.js";
import { ScenariosScreen } from "./scenarios-screen.js";
import { Legend } from "./model-table.js";
import { StepPage } from "./step.js";
import { SummaryPage } from "./summary-page.js";
import "./no-spellcheck.js";
import { LookButton } from "./light-dark.js";
import { Version } from "./version.js";
import { ValidationPage } from "./validation.js";
import { readWhole, WHOLE, wholeAddress, WholeModel } from "./whole-model.js";

const NO_CHANGES = { groups: [], counts: {}, total: 0, back: false, can_bring_back: false };

// #project/PAGE (project-screen.js), #project/tables/NAME (tables.js), #project/files/FILE, #project/log/WORDS to find; #scenarios (scenarios-screen.js), #scenarios/find/NAME (find.js), a new search with no name; #run, #run/STEP (or a table's name) and #run?of=RUN, whose times it shows; #run/calibrate/NAME/STEP; #run/estimate; #run/validate;
// #validation, which sets up what the base run is compared with;
// #calibration/NAME, #estimation/NAME and #summary/NAME, which set one up, a new one with no name; #estimation/NAME/SPECIFICATION/STEP/FILE, its terms (estimate-terms.js); #results?... (compare-state.js), #against and #against/MODEL (compare-activitysim.js),
// #explain/RUN/HOUSEHOLD/N/CHOICE (households.js: N is a person's number, 0 for everyone; each part may be left out with those after it),
// #explain/RUN/model/MODEL/OPTION (whole-model.js),
// no name at all: the first page, which is Run; #models: the Models screen at its first model;
// or a step: #package.step or #package.step|its file, and with ?tab=nests on that tab of its page
function placeFromHash() {
  if (/^#results(\?|$)/.test(location.hash)) return { screen: "results", hash: location.hash };
  let parts, of = "", tab = "", query = "";
  try {
    let path;
    [path, query] = location.hash.slice(1).split("?");
    parts = path.split("/").map(decodeURIComponent);
    of = new URLSearchParams(query || "").get("of") || "";
    tab = new URLSearchParams(query || "").get("tab") || "";
  } catch (e) { parts = [""]; }  // cut short
  const [head, run, part, n, choice] = parts;
  if (head === "models") return { screen: "models", id: null, file: null, tab: "" };
  if (head === "project") return { screen: "project", page: PAGES.some(([id]) => id === run) ? part && run === "tables" ? `${run}/${part}` : run : PAGES[0][0], file: run === "files" || run === "log" ? parts.slice(2).join("/") : "" };
  if (head === "scenarios") return { screen: "scenarios", finds: run === "find", name: part || "" };
  if (head === "run" && run === "calibrate") return { screen: "run", calibrates: true, calibration: part || "", picked: n || "", of };
  if (head === "run" && run === "estimate") return { screen: "run", calibrates: false, estimates: true, calibration: "", picked: part || "", of };
  if (head === "run" && run === "validate") return { screen: "run", calibrates: false, validates: true, calibration: "", picked: part || "", of };
  if (head === "run" || !head) return { screen: "run", calibrates: false, calibration: "", picked: run || "", of };
  if (head === "validation") return { screen: head };
  if (head === "estimation" && part && n) return { screen: head, name: run, one: part, step: n, file: choice || null };
  if (head === "estimation") return { screen: head, name: run || "", part: tab };
  if (head === "calibration" || head === "summary") return { screen: head, name: run || "" };
  if (head === "against") return { screen: head, model: run || "" };
  if (head === "explain" && part === WHOLE) return readWhole(run, n, choice, query);
  if (head === "explain") return { screen: "explain", run: run || "", id: part || "", n: Number(n) || 0, choice: choice || "" };
  const [id, file] = parts.join("/").split("|");
  return { screen: "models", id: id || null, file: file || null, tab };
}
const stepAddress = (id, file) => encodeURIComponent(file ? `${id}|${file}` : id);
// step: the picked one; of: the saved run whose times show; calibration: null, or the name of one whose form shows
const runAddress = (step = "", of = "", calibration = null) =>
  ["run", ...(calibration === null ? [] : ["calibrate", calibration]), step].filter(Boolean).map(encodeURIComponent).join("/") + (of ? `?of=${encodeURIComponent(of)}` : "");
const setUpAddress = (kind, ...names) => [kind, ...names].filter(Boolean).map(encodeURIComponent).join("/");  // no name: a new one
const findAddress = (name) => ["scenarios", "find", name].filter(Boolean).map(encodeURIComponent).join("/");
const resultsAddress = (run) => `results?base=${encodeURIComponent(run)}`;  // that run alone
const explainAddress = ({ run, id, n, choice, whole, ...more }) => whole ? wholeAddress({ run, ...more }) : ["explain", run, id, n || choice && "0", choice].filter(Boolean).map(encodeURIComponent).join("/");

const isStep = (id) => ![isLoop, isRun, isAdd].some((is) => is(id));  // and not another page of the Models tab

// what the bar says when nothing is changed: what can be edited in the open tab
function idleWords(step, tab, loop, run, add) {
  if (add) return "No changes.";
  if (run) return "No changes. Move a stage by its arrows, or drag it.";
  if (loop) return "No changes. Click a number to edit it.";
  const model = step && !step.error && step.model;
  const sheet = model && model.sheet;
  if (!step || step.error) return "No changes.";
  if (!model || tab === "settings") return step.settings && step.settings.groups.length ? "No changes. Click any setting to edit it." : "No changes.";
  if (tab === "alternatives") return "No changes. Take an alternative out here, or add one.";
  if (tab !== "table" && tab !== "nests") return "No changes. Press Edit beside a formula to change it.";
  if (sheet && sheet.shape === "fixed") return `No changes. This part is read only here: it is written in ${model.file}.`;
  if (tab === "nests") return "No changes. Click a scale to edit it, or a nest to move it.";
  return sheet && sheet.shape === "shares" ? "No changes. Click a Match by item to change it." : `No changes. Click any coefficient or formula to edit it${touch.matches ? "" : ", or drag over several coefficients"}.`;
}

function App() {
  const [project, setProject] = useState(null);
  const [order, setOrder] = useState(null);
  const [place, setPlace] = useState(placeFromHash());
  const [where, setWhere] = useState(place.screen === "models" ? place : { id: null, file: null });  // the open step
  const [tab, setTab] = useState("table");  // of the open step
  const [asks, setAsks] = useState(null);  // {id, tab}: the tab that an address asked for
  const [step, setStep] = useState(null);
  const [changes, setChanges] = useState(NO_CHANGES);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [signature, setSignature] = useState(null);
  const [proposal, setProposal] = useState(0);  // changes when an AI assistant proposes an edit of a model (proposed-edit.js)
  const [reads, setReads] = useState(0);  // the times the project was read: the open step is read again with it
  const [stopped, setStopped] = useState(false);  // the server no longer answers
  const [form, setForm] = useState(FORM);  // the Run screen's
  const [saving, setSaving] = useState(0);  // the edits on their way to the files
  const [helps, setHelps, helpButton] = useHelp();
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
  const last = useRef({ project: "project", models: "models", scenarios: "scenarios", run: "run", results: "results", explain: "explain" });  // where each screen was
  const entry = useRef(history.state ? history.state.n : 0);  // the browser's entries are numbered, so that a Back can be refused
  const arrived = useRef(null);  // the address that is shown: the browser says a little later that there is another
  const arrive = () => {
    if (!location.hash.slice(1)) history.replaceState(history.state, "", "#run");  // the first page
    const p = placeFromHash();
    if (p.tab) {  // the address is of the step alone again, as its tabs are not in it
      setAsks({ id: p.id, tab: p.tab });
      history.replaceState(history.state, "", `#${stepAddress(p.id, p.file)}`);
    }
    last.current[p.screen] = arrived.current = location.hash.slice(1);
    setPlace(p);
    if (p.screen === "models") setWhere((w) => w.id === p.id && w.file === p.file ? w : p);
  };
  const visit = (address, replace) => {
    if (location.hash.slice(1) === address || replace && location.hash.slice(1) !== arrived.current || !leave()) return;
    if (!replace) { location.hash = address; return; }
    history.replaceState({ n: entry.current }, "", `#${address}`);
    arrive();
  };
  const setScreen = (s) => { if (s !== place.screen) visit(last.current[s]); };

  const reading = useRef(0);  // the last time the project was asked for: an answer to one before may be from before an edit
  const answered = useRef(false);  // an edit has answered with the open step since that was asked for
  const edited = (s) => { answered.current = true; setStep(s); };
  const written = (made) => { reading.current += 1; setChanges(made); };  // what an edit answers: the project is read again after it
  const loadAll = useCallback(async () => {
    later.current = null;
    const mine = reading.current += 1;
    try {
      const [p, o, c] = await Promise.all([api("project"), api("steps"), api("changes")]);
      if (mine !== reading.current) return;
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
    if (!where.id || !isStep(where.id)) return;
    let stop = false;  // a slow answer about the step before must not replace this one
    answered.current = false;
    const q = `step?id=${encodeURIComponent(where.id)}` + (where.file ? `&file=${encodeURIComponent(where.file)}` : "");
    const read = async () => {  // while an edit is on its way its answer comes first: what it wrote may be in this one already
      for (;;) {
        const s = await api(q), going = [...asked.current.values()];
        if (stop || !going.length) return s;
        await Promise.allSettled(going);
      }
    };
    // while a file does not read (it is being edited by hand) the step stays as it was, with any term being written
    read().then((s) => { if (!stop && !answered.current) setStep((old) => s.unread && old && !old.error ? old : s); },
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
        const { signature: now, proposal: turn } = await api("signature");
        setProposal(turn || 0);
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
      written(out.changes);
      setNotice(null);
      const open = here.current === from && id === from.id && (from.file || file) === file;
      if (out.step && open) edited(out.step);
      if (!out.step && open) {  // taken out: open the step that now has its place
        setStep(null);  // never act on the step that went
        const o = await api("steps");
        const next = o.steps.find((s) => s.package === (step && step.package) && s.index >= (args.index || 0)) || o.steps[0];
        if (next) visit(stepAddress(next.id), true);
      }
      if (out.step && !out.step.checked) later.current = setTimeout(loadAll, 600);  // check looks again once the typing rests
      else loadAll();  // the run order's marks and the problem count
      return true;
    } catch (e) {
      failed(e);
      return false;
    } finally {
      setSaving((n) => n - 1);
    }
  }), [step]);
  // the order of the run, its loops and flows, in run: of project.yaml
  const runEdit = useCallback((args) => once(JSON.stringify(args), async () => {
    clearTimeout(later.current);
    later.current = null;
    setSaving((n) => n + 1);
    try {
      const out = await api("edit", args);
      written(out.changes);
      setNotice(null);
      await loadAll();  // the run order and check's problems, and the open step again
      return out;
    } catch (e) {
      failed(e);
      return false;
    } finally {
      setSaving((n) => n - 1);
    }
  }), []);
  // an edit of a settings file: what the server answers, or null when it was refused, which `refused` says where another place than the top of the page is meant.
  // to: what the server is asked to do, where it is more than an edit
  const settingEdit = useCallback((body, refused = failed, to = "edit") => once(JSON.stringify([to, body]), async () => {
    clearTimeout(later.current);
    later.current = null;
    setSaving((n) => n + 1);
    try {
      const out = await api(to, body);
      written(out.changes);
      setNotice(null);
      setProject((p) => p && { ...p, looking: true });  // what check found was found before this edit
      later.current = setTimeout(loadAll, 600);  // check looks once the typing rests
      return out;
    } catch (e) {
      (e.stopped ? failed : refused)(e);
      return null;
    } finally {
      setSaving((n) => n - 1);
    }
  }), []);
  // a scenario that is made the project, and back: saved runs have other names then, and no screen goes back to one by the name that it had
  const renamed = () => {
    last.current = { ...last.current, run: "run", results: "results", explain: "explain" };
    for (const key of [...kept.keys()]) if (/^explain\.|\|run$/.test(key)) kept.delete(key);
    setForm((f) => ({ ...FORM, flow: f.flow }));
  };
  const promote = useCallback(async (body, refused) => { const out = await settingEdit(body, refused, "promote"); if (out) renamed(); return out; }, []);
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
      written(out.changes);
      if (what.turned) renamed();
      if (out.step && here.current === from) {
        if (!out.step.error) edited(out.step);  // not only once check has looked
        else if (!out.step.unread && isStep(from.id)) location.hash = ADD;  // a step that was added is out of the run again
      }
      setNotice(null);
      await loadAll();
    } catch (e) {
      failed(e);
    } finally {
      setSaving((n) => n - 1);
    }
  }), []);

  // the last edit of the open step's page is taken back whole, or made again: Ctrl+Z, unless a text is being typed, which has its own
  const turns = useRef(Promise.resolve());  // one waits for the one before
  const turn = useCallback((again) => { turns.current = turns.current.then(() => undo({ last: true, again })); }, []);
  const turning = place.screen === "models" && isStep(where.id) && step && !step.error && !stopped ? { undo: step.undo, redo: step.redo, turn } : null;
  useEffect(() => {
    if (!turning) return;
    const key = (e) => {
      const name = keyOf(e), box = e.target.closest("input, textarea, select, [contenteditable]");
      if (!(e.ctrlKey || e.metaKey) || e.altKey || name !== "z" && (name !== "y" || e.metaKey) || box && !box.matches(".num:not([data-typed])")) return;
      e.preventDefault();
      turn(name === "y" || e.shiftKey);
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, [Boolean(turning)]);
  useEffect(() => { if (project) document.title = `${project.name} · choicegraph`; }, [project && project.name]);

  const helpAt = placeOf(place, { tab, look: place.screen === "results" ? readHash(place.hash).look : "", loop: isLoop(where.id), arrange: isRun(where.id), add: isAdd(where.id) });
  useGuide(helpAt, visit);

  if (error) return html`<div class="app"><div class="stopped"><h1>Could not read the project</h1><p class="error">${error}</p></div></div>`;
  if (!project || !order) return html`<p class="loading">Reading the project…</p>`;
  const open = (id, file) => visit(stepAddress(id, file));
  const problems = project.problems || [];
  // what a screen reader is told as it changes
  const status = [saving ? "Saving" : changes.total ? `${plural(changes.total, "change")}` : "", project.error ? "A file does not read" :
    project.looking || (step && step.checked === false) ? "Checking" : problems.length ? `${plural(problems.length, "problem")} found` : "No problems found"].filter(Boolean).join(". ");
  const skip = () => focusOn(() => { const to = document.querySelector(".page .pe-card, .page .sheet") || document.querySelector("main"); if (to) to.tabIndex = -1; return to; });
  const frame = (body) => html`<${Stopped.Provider} value=${stopped}><div class=${helps ? "app helped" : "app"}>
    <button class="skip" onClick=${skip}>Skip to the ${place.screen === "models" && isStep(where.id) ? "table" : "page"}</button>
    <${Top} project=${project} problems=${problems} screen=${place.screen} setScreen=${setScreen} open=${open} stopped=${stopped} help=${helpButton} />
    ${helps ? html`<${HelpPanel} at=${helpAt} version=${project.version} commit=${project.commit} close=${() => setHelps(false)} />` : null}
    <p class="unseen" role="status">${stopped ? "" : status}</p>
    ${stopped ? html`<div class="notice" role="alert"><span>${GONE}</span></div>` : null}
    ${body}</div><//>`;
  const runThese = (things) => { setForm({ ...form, things, name: "", from: "", asked: true }); visit("run"); };  // the form with these ticked
  if (place.screen === "results") return frame(html`<${ResultsScreen} hash=${place.hash} visit=${(to, replace) => visit(to.slice(1), replace)} signature=${signature} summary=${(name) => visit(setUpAddress("summary", name))}
    validation=${() => visit("validation")} openStep=${open} calibrate=${(name) => visit(runAddress("", "", name))} accepted=${(made) => { setChanges(made); loadAll(); }} toRun=${() => visit("run")} runThese=${runThese} toScenarios=${() => visit("scenarios")} seeTimes=${(run) => visit(runAddress("", run))} carryOn=${(run) => { setForm({ ...form, from: run, name: "", asked: true }); visit("run"); }} against=${OTHERS && order.steps.some((s) => s.package === "activitysim") ? () => visit("against") : null}
    edits=${{ post: settingEdit }} />`);
  if (place.screen === "explain" && place.whole) return frame(html`<${WholeModel} place=${place} visit=${(to, replace) => visit(explainAddress(to), replace)} toRun=${() => visit("run")} signature=${signature} />`);
  if (place.screen === "explain") return frame(html`<${ExplainScreen} place=${place} visit=${(to, replace) => visit(explainAddress(to), replace)} toRun=${() => visit("run")} signature=${signature} />`);
  if (place.screen === "run") return frame(html`<${RunScreen} project=${project} order=${order} reads=${reads} picked=${place.picked} of=${place.of} see=${(...to) => visit(runAddress(...to))}
    calibrates=${place.calibrates} calibration=${place.calibration} form=${form} setForm=${setForm} setUp=${(name) => visit(setUpAddress("calibration", name))} estimates=${place.estimates} estimate=${(name) => visit(name === undefined ? "run/estimate" : setUpAddress("estimation", name))}
    validates=${place.validates} validate=${{ show: () => visit("run/validate"), setUp: () => visit("validation"), results: (run) => visit(`${resultsAddress(run)}&show=validation`) }} seeResults=${(run) => visit(resultsAddress(run))} compare=${(runs) => visit(writeHash(runs).slice(1))} toStudy=${() => visit("scenarios")} search=${(name) => visit(findAddress(name))} open=${open} />`);
  if (place.screen === "calibration") return frame(html`<${CalibrationPage} name=${place.name} signature=${signature} saved=${(made) => { setChanges(made); loadAll(); }}
    go=${(name) => visit(name === null ? runAddress("", "", "") : setUpAddress("calibration", name))} run=${(name) => visit(runAddress("", "", name))} toRuns=${() => visit("run")} />`);
  if (place.screen === "validation") return frame(html`<${ValidationPage} signature=${signature} saved=${(made) => { setChanges(made); loadAll(); }}
    run=${() => visit("run")} results=${(run) => visit(`${resultsAddress(run)}&show=validation`)} toZones=${() => visit("project/tables/zones")} toSummaries=${() => visit("summary")} />`);
  if (place.screen === "estimation" && place.one) return frame(html`<${SpecificationTerms} key=${`${place.name}|${place.one}`} name=${place.name} one=${place.one} id=${place.step} file=${place.file} signature=${signature}
    visit=${(id, file) => visit(setUpAddress("estimation", place.name, place.one, id, file))} back=${() => visit(setUpAddress("estimation", place.name))} model=${open} saved=${written} />`);
  if (place.screen === "estimation") return frame(html`<${EstimationPage} terms=${(one, step) => visit(setUpAddress("estimation", place.name, one, step))} toRun=${() => visit("run")} compare=${(runs) => visit(writeHash(runs).slice(1))} name=${place.name} part=${place.part} show=${(part) => visit(`${setUpAddress("estimation", place.name)}?tab=${part}`, true)} signature=${signature} saved=${(made) => { setChanges(made); loadAll(); }}
    go=${(name) => visit(name === null ? "run/estimate" : setUpAddress("estimation", name))} runs=${(scenario) => runThese([`scenario/${scenario}`])} />`);
  if (place.screen === "summary") return frame(html`<${SummaryPage} name=${place.name} signature=${signature} saved=${(made) => { setChanges(made); loadAll(); }}
    go=${(name) => visit(setUpAddress("summary", name))} see=${(run, name) => visit(`${resultsAddress(run)}${name ? `&open=${name}` : ""}`)} />`);
  if (place.screen === "against") return frame(html`<${AgainstPage} model=${place.model} steps=${order.steps} signature=${signature} open=${open} see=${(name) => visit(setUpAddress("against", name))} back=${() => visit("results")} />`);
  const unread = project.error;
  const notices = html`${notice ? html`<div class="notice" role="alert"><span>${notice}</span><button class="link" onClick=${() => setNotice(null)}>Close</button></div>` : null}`;
  const bar = (group, idle, says, aside) => html`<${ChangeBar} aside=${aside} changes=${unread ? NO_CHANGES : changes} turns=${turning} step=${group} says=${says} saving=${saving > 0} post=${settingEdit} reads=${reads} idle=${unread ? "What the project changes shows here once the file reads again." : idle} undo=${undo} />`;
  if (place.screen === "project") return frame(html`<${ProjectScreen} name=${place.page} file=${place.file} visit=${visit} changes=${changes} post=${settingEdit} undo=${undo} reads=${reads} open=${open}
    notices=${notices} bar=${bar(`page:${place.page.split("/")[0]}`, "No changes. What you change here is saved at once.")} />`);
  const runColumn = (c) => runThese([`${c.kind}/${c.name}`]);  // a scenario or a study
  if (place.screen === "scenarios" && place.finds) return frame(html`<${FindPage} name=${place.name} reads=${reads} post=${settingEdit} notices=${notices} run=${(name) => runColumn({ kind: "scenario", name })}
    go=${(name) => visit(name === null ? "scenarios" : findAddress(name))} toRuns=${() => visit("run")} />`);
  if (place.screen === "scenarios") return frame(html`<${ScenariosScreen} folder=${(project.folder || {}).path || project.name} changes=${changes} post=${settingEdit} promote=${promote} undo=${undo} reads=${reads} open=${open} run=${runColumn}
    find=${(name) => visit(findAddress(name))} report=${(run) => visit(resultsAddress(run))} notices=${notices} bar=${(says) => bar(null, "No changes. Type in a cell to change what a scenario says.", says)} />`);
  const loop = isLoop(where.id) ? (order.loops || []).find((l) => `loop:${l.name}` === where.id) : null;
  const model = !isAdd(where.id) && !isRun(where.id) && !isLoop(where.id) && step && !step.error && step.model;
  const colours = model && model.sheet && !model.problem && tab === "table" ? html`<${Legend} model=${model} />` : null;
  return frame(html`<div class="cols">
      <${RunOrder} order=${order} current=${where.id} open=${open} stepEdit=${stepEdit} counts=${changes.counts} />
      <main class="page">
        ${notices}
        ${unread ? html`<div class="notice" role="alert"><span><b>The project could not be read.</b> ${unread}<br />${step && !step.error ? "The step below is as it was before. " : ""}The page follows once the file reads again.</span></div>` : null}
        ${isAdd(where.id) ? html`<${AddPage} reads=${reads} add=${async (args) => { const out = await runEdit({ op: "add_step", ...args }); if (out) open(out.added); return Boolean(out); }} />` :
          isRun(where.id) ? html`<${ArrangePage} reads=${reads} open=${open} stepEdit=${stepEdit} runEdit=${runEdit} counts=${changes.counts} />` :
          isLoop(where.id) ? loop ? html`<${LoopPage} key=${loop.name} loop=${loop} steps=${order.steps} open=${open} save=${(args) => runEdit({ op: "set_loop", ...args })} />` :
            unread ? null : html`<div class="stopped"><h1>${where.id.slice(5)}</h1><p class="error">The run has no loop of this name.</p></div>` :
          step && step.error && unread ? null : !step ? html`<p class="loading">Reading the step…</p>` :
          step.error ? html`<div class="stopped"><h1>${step.label || step.id || "Step"}</h1><p class="error">${step.error}</p></div>` :
          html`<${StepPage} key=${`${step.id}|${shownFile || ""}`} step=${step} open=${open} edit=${edit} stepEdit=${stepEdit} undo=${undo} turn=${turn} changes=${changes} showing=${setTab} asks=${asks}
            proposal=${proposal} post=${settingEdit} seeGraph=${() => visit(runAddress(step.id))} />`}
        ${bar(where.id, idleWords(step, tab, isLoop(where.id), isRun(where.id), isAdd(where.id)), undefined, colours)}
      </main>
    </div>`);
}

function Top({ project, problems, screen, setScreen, open, stopped, help }) {
  const under = { calibration: "run", estimation: "run", validation: "run", summary: "results", against: "results" }[screen] || screen;  // where its way in is
  const tab = (id, name) => html`<button class="tab" aria-current=${under === id ? "page" : "false"} onClick=${() => setScreen(id)}>${name}</button>`;
  return html`<header class="top">
    <span class="mark" aria-hidden="true"></span><span class="brand">choicegraph</span><${Version} version=${project.version} commit=${project.commit} />
    ${OTHERS ? html`<a class="others" href=${OTHERS} title="Open another project, or make one">Projects</a>` : null}<span class="proj" title=${project.name}>${project.name}</span>${window.inTab ? null : html`<${FolderButton} folder=${project.folder} />`}${project.extends && project.extends.length ? html`<span class="ext">extends ${project.extends.join(", which extends ")}</span>` : null}
    <nav class="tabs" aria-label="Screens">${tab("project", "Project")}${tab("models", "Models")}${tab("scenarios", "Scenarios")}${tab("run", "Run")}${tab("results", "Results")}${tab("explain", "Explain")}</nav>
    <span class="right">${stopped ? null : project.error ? html`<span class="nofit">A file does not read</span>` :
      project.looking ? html`<span class="mut">Checking…</span>` : problems.length ? html`<${ProblemCount} problems=${problems} open=${open} />` : html`<span class="fits">✓ No problems found</span>`}<${LookButton} />${help}</span>
  </header>`;
}

render(html`<${App} />`, document.getElementById("app"));
