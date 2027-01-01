// The Run screen: the graph of the model, and on it the run. The drawing itself is graph.js, which the page of
// `choicegraph graph -o page.html` has too; a run puts the time of each step on its row (run-times.js).
//   the bar     whose times are shown, how that run stands, Start and Stop
//   the passes  of a loop: pick one to see its times
//   the panel   the picked step, with its times and what feeds it; else how the run goes, with the others that were asked for
//               (run-asked.js), or the form that starts them (run-form.js)
//   the foot    the last line that the run printed; a click opens them all
import { html, render, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, plural, SavePage } from "./common.js";
import { CarryOn, cuts, Going } from "./calibrate.js";
import { drawGraph } from "./graph/graph.js";
import { Asked, oneOf, pageOf, toCome, toCompare } from "./run-asked.js";
import { blocked, FORM, RunForm } from "./run-form.js";
import { aheadRows, TookFrom, withPlaces } from "./run-from.js";
import { clock, failedIn, Longest, longest, never, nowIn, passes, Passes, read, reason, rowsOf, said, StepTimes, Why } from "./run-times.js";
import { StudyGoes } from "./study-run.js";
import { chipOf, fmtSeconds } from "./runs.js";

const studies = (r) => r.of.startsWith("study/");

// Draws what is inside it in an element of the graph.
function Into({ to, children }) {
  useLayoutEffect(() => { render(html`${children}`, to); });
  useEffect(() => () => render(null, to), []);
  return null;
}

// Asks again: the last answer of an address, and nothing while it is null. wait: ms until the next time, 0 for never
function useAnswer(address, wait, again, said) {
  const [got, setGot] = useState({});
  useEffect(() => {
    if (!address) return;
    let stop = false, timer = 0;
    const ask = async () => {
      try { const now = await api(address); if (!stop) setGot({ address, now }); } catch (e) { if (!stop && !e.stopped) said(String(e.message || e)); }
      if (wait && !stop) timer = setTimeout(ask, wait);
    };
    ask();
    return () => { stop = true; clearTimeout(timer); };
  }, [address, wait, again]);
  return got.address === address ? got.now : null;
}

// picked: the step of the address, or a table by the name that graph.js knows it by; of: the saved run whose times are asked
// for; calibrates, calibration: the form is that of a calibration, and of which; see(step, run, calibration): go to an address
// with these (calibration null: none); form, setForm: what is typed, kept while other screens show (asked: the form opens at once);
// setUp(name): the page that sets a calibration up, a new one with no name; estimates, estimate(name): the same of an estimation;
// validates: the form is the validation of the base run; validate: see run-form.js
// (run-form.js); toStudy: to the studies, on the Scenarios screen;
// seeResults(run): on the Results screen; compare({base, places}): several of them there; search(name): a search for a value; open(step): to edit it; reads: grows when
// the project was read again
export function RunScreen({ project, order, reads, picked, of, see, calibrates, calibration, form: typed, setForm, setUp, estimates, estimate, validates, validate, seeResults, toStudy, compare, search, open }) {
  const form = { ...FORM, ...typed };
  const [error, setError] = useState(null);
  const [asks, setAsks] = useState(typed.asked || null);  // whether the form is asked for, here or where the reader came from; null: nobody said
  useEffect(() => { if (typed.asked) setForm({ ...typed, asked: false }); }, []);
  const [view, setView] = useState(null);  // the pass whose times are shown; null: the one that goes, then all
  const [rows, setRows] = useState(false);  // the rows of each step, in place of its time
  const [printed, setPrinted] = useState(false);
  const [follow, setFollow] = useState(true);  // the graph keeps the step that runs in sight
  const [stopping, setStopping] = useState(null);  // the name of the run that was told to stop, or "all"
  const [sent, setSent] = useState(0);
  const [quick, setQuick] = useState(false);
  const [took, setTook] = useState(null);
  const data = useAnswer("runs", quick ? 1000 : 4000, sent, setError);
  const active = data && data.active.started ? data.active : null, going = Boolean(active && active.going);  // whether any is still to end
  const asked = active ? active.asked : [], left = toCome(asked).length;
  useEffect(() => { setQuick(going); setStopping(null); }, [going, left]);

  // ---- the run whose times are shown
  const saved = (data ? data.runs : []).filter((r) => r.times || r.study).sort((a, b) => String(b.started).localeCompare(String(a.started)));
  const live = saved.filter((r) => r.outcome === "running").map((r) => r.name);
  // of several seeds, the one that started last; a study or a batch is one, with its own status and count
  const own = active && (active.study || active.batch ? active.name : active.shown || active.name);
  if (active && active.running && !live.includes(own)) live.unshift(own);
  const name = of || own || (saved.length ? saved[0].name : "");
  const row = saved.find((r) => r.name === name);
  const itself = active && (name === own || name === active.name);
  const mine = asked.find((r) => r.name === name.split("/")[0]);  // the shown one, among those that were asked for
  const told = useAnswer(data && name && !itself ? `progress?name=${encodeURIComponent(name)}` : null, live.includes(name) || mine && mine.state === "running" ? 1000 : 0, `${row && `${row.started} ${row.status}`} ${mine && mine.state}`, setError);
  // what the form said of a run that carries on from another, until its folder says so itself
  const run = itself ? took && !active.carried_on && active.running && active.name === took.name ? { ...active, carried_on: took } : active : told;
  const last = saved.find((r) => r.outcome === "finished" && r.times && r.whole && r.name !== name && r.seconds != null);
  const before = useAnswer(run && run.running && last ? `progress?name=${encodeURIComponent(last.name)}` : null, 0, 0, setError);
  useEffect(() => { setView(null); setFollow(true); }, [name, run && run.running]);
  useEffect(() => { if (going) setAsks(false); }, [going]);
  useEffect(() => { if (validates && !going) setAsks(true); }, [validates]);  // its address is a way to it: on a phone the panel opens too

  // ---- the form, and what it is about to do
  const failed = active && !going && (!["finished", "checkpoint"].includes(active.status) || asked.some((r) => r.state !== "finished"));
  const home = going ? "" : asks ?? (calibrates || estimates || validates || !(of || failed)) ? "form" : "";
  const cals = useAnswer(calibrates || run && run.calibration ? "calibrations" : null, 0, `${project.signature} ${going}`, setError);
  const list = cals && cals.calibrations;
  const aim = calibrates && list ? calibration || (list[0] || {}).name || "" : "";
  const known = (list || []).find((c) => c.name === aim);
  const what = useAnswer(known && !known.error && !going ? `calibration?name=${encodeURIComponent(aim)}` : null, 0, `${project.signature} ${sent}`, setError);

  const from = data && home && !calibrates && !estimates && !validates && withPlaces(data.runs).some((r) => r.name === form.from) ? form.from : "";
  const stamp = from && (saved.find((r) => r.name === from) || {}).started;
  const ahead = useAnswer(from ? `carry?run=${encodeURIComponent(from)}` : null, 0, `${project.signature} ${stamp}`, setError);

  // ---- the graph and the run order are of the flow that ran, or that is about to
  const flows = project.flows || [];
  const chosen = calibrates && what ? what.flow : ahead && flows.includes(ahead.flow) ? ahead.flow : flows.includes(form.flow) ? form.flow : project.flow;
  const flow = home || !run ? chosen : flows.includes(run.flow) ? run.flow : flows[0] || project.flow;
  const other = useAnswer(flow === project.flow ? null : `flow?name=${encodeURIComponent(flow)}`, 0, project.signature, setError);
  const plan = flow === project.flow ? { order, problems: project.problems || [], to_get: project.to_get || [], choose: project.choose || [], error: project.error } : other;
  const drawing = useAnswer(`graph${flow === project.flow ? "" : `?flow=${encodeURIComponent(flow)}`}`, 0, reads, setError);
  const graph = drawing && !drawing.error ? drawing : null;
  const here = new Set(order.steps.map((s) => s.id));  // the steps the Models screen can open
  const steps = plan && plan.order ? plan.order.steps : [];
  const it = run && plan && plan.order ? read(run, plan.order) : null;
  const listed = !home && (going || mine) && (asked.length > 1 || asked.some((r) => r.whole && !studies(r)));  // the lines of those that were asked for show

  // ---- the drawing
  const box = useRef(null), drawn = useRef(null), now = useRef(null);
  const [parts] = useState(() => Object.fromEntries(["bar", "end", "under", "home", "says", "foot"].map((k) => [k, Object.assign(document.createElement("div"), { className: `r-${k}` })])));
  const node = (id) => graph && Object.keys(graph.ids).find((k) => graph.ids[k] === id) || id || null;
  const pick = (id) => see(id, of, calibrates ? aim : null);
  now.current = { picked: node(picked), pick: (at) => pick(at ? graph.ids[at] || at : ""), open: (at) => open(graph.ids[at]), opens: (at) => here.has(graph.ids[at]), look: () => setFollow(false) };
  // All of it before the page is painted, as the panel is: else the two are of different runs for a moment.
  useLayoutEffect(() => {
    box.current.dataset.form = home && asks ? "open" : "";  // on a phone the panel is over the graph, only when it is asked for
    box.current.dataset.home = home ? calibrates ? "wide" : "form" : it && run.calibration ? "calibration" : listed ? "asked" : "";
    box.current.dataset.state = it ? it.status : "";
  });
  useLayoutEffect(() => {
    if (!graph) return;
    if (drawn.current) { drawn.current.update(graph.graph, graph.marks); return; }
    drawn.current = drawGraph(box.current, graph.graph, { picked: node(picked), marks: graph.marks, parts, onPick: (at) => now.current.pick(at), open: (at) => now.current.open(at), opens: (at) => now.current.opens(at) });
    for (const e of ["wheel", "touchmove"]) box.current.querySelector(".g-draw").addEventListener(e, () => now.current.look(), { passive: true });
  }, [graph]);
  useLayoutEffect(() => { if (drawn.current) drawn.current.pick(node(picked)); }, [picked, graph]);
  useEffect(() => {  // the drawing picks by itself, so a way back that comes before the page has heard of that pick changes nothing here: tell it again
    const back = () => setTimeout(() => { if (drawn.current) drawn.current.pick(now.current.picked); });
    addEventListener("hashchange", back);
    return () => { removeEventListener("hashchange", back); if (drawn.current) drawn.current.stop(); drawn.current = null; };
  }, []);

  const shown = view || (it && (it.goes || it.broke) ? "now" : "all");
  const again = home && calibrates && what && what.plan ? new Set(what.plan.again) : null;
  const times = again ? new Map(steps.map((s) => [s.id, again.has(s.id) ? { is: "again", text: "each pass", title: "Each pass of the calibration runs it again" } : { is: "never", title: "It runs once" }])) :
    from && ahead ? aheadRows(ahead, steps) :
    it ? rowsOf(it, steps, shown, rows, before && plan.order && shown === "now" ? longest(read(before, plan.order)) : 0) : new Map();
  const busy = it ? nowIn(it) : [], broke = it ? failedIn(it) : null;
  useLayoutEffect(() => {
    if (!drawn.current || !graph) return;
    drawn.current.run(new Map(Object.entries(graph.ids).map(([at, id]) => [at, times.get(id)]).filter(([, r]) => r)));
    if (follow && busy.length && it.goes) drawn.current.see(node(busy[0]));
  });
  useLayoutEffect(() => { if (broke && drawn.current) drawn.current.see(node(broke)); }, [broke, name, graph]);

  // ---- what the reader does
  const send = async (body, next) => {
    try {
      setError(null);
      const now = await api("run", body);
      setTook(body.from && ahead ? { run: body.from, after: ahead.after, name: now.name } : null);
      if (next) setForm(next);
      setAsks(false);
      see("", "");
      setSent((n) => n + 1);
    } catch (e) { setError(String(e.message || e)); }
  };
  const halt = async (one) => {  // null: all that were asked for
    setStopping(one || "all");
    try { await api("stop", one ? { name: one } : {}); } catch (e) { setStopping(null); setError(String(e.message || e)); }
  };
  const ask = (on) => { setAsks(on); if (on && picked) pick(""); };
  const batch = pageOf(run && run.batch);
  const tell = { it, name, row, busy, broke, last, pick, see: batch ? () => compare(batch) : run && run.batch && run.batch.kind === "find" ? () => search(run.name.split("/")[0]) : seeResults, open: (id) => open(id), here, ask, mine, listed, others: saved, beside: (base) => compare({ base, places: [name] }), again: (n) => { setForm({ ...form, from: n, name: "" }); ask(true); }, carryOn: (study) => { setForm({ ...form, things: [`study/${study}`], from: "" }); ask(true); } };
  const beside = listed && !going ? toCompare(asked, data.runs) : null;
  const cut = run && run.calibration && !run.running ? cuts(list || []).find((c) => c.run === run.name) : null;  // it can be carried on
  return html`<main class="page graphpage">
    ${error ? html`<div class="notice" role="alert"><span>${error}</span><button class="link" onClick=${() => setError(null)}>Close</button></div>` : null}
    ${drawing && drawing.error ? html`<div class="notice" role="alert"><span><b>The project could not be read.</b> ${drawing.error}<br />The page follows once the file reads again.</span></div>` : null}
    ${graph ? null : drawing ? null : html`<p class="loading">Reading the project…</p>`}
    <div class="graphbox" ref=${box}></div>
    <${Into} to=${parts.bar}><${Bar} ...${tell} live=${live} saved=${saved} show=${(n) => see(picked, n)} home=${home} picked=${picked} rows=${rows} setRows=${setRows} going=${going} left=${left} halt=${halt} stopping=${stopping} follow=${follow} setFollow=${setFollow} loops=${plan && plan.order ? plan.order.loops : []} /><//>
    <${Into} to=${parts.end}>${graph ? html`<${SavePage} of=${`graph${flow === project.flow ? "" : `?flow=${encodeURIComponent(flow)}`}`} says="This graph as one file, to send or to keep: it opens in any browser" said=${setError} />` : null}<//>
    <${Into} to=${parts.under}>${it && !again && !from ? html`<${Passes} it=${it} view=${shown} setView=${setView} />` : null}<//>
    <${Into} to=${parts.says}>${it && picked && it.ran.has(picked) ? html`${broke === picked ? html`<${Why} message=${run.message} />` : null}<${StepTimes} it=${it} step=${picked} view=${shown} />` : null}<//>
    <${Into} to=${parts.home}>${!data ? html`<p>Reading…</p>` : home ? html`<${RunForm} data=${data} what=${ahead} form=${form} setForm=${setForm} plan=${plan} flows=${flows} chosen=${chosen} reads=${project.signature} open=${open} here=${here} send=${send}
        calibrates=${calibrates ? { list, name: aim, what } : null} calibrate=${(n) => see("", of, n)} setUp=${setUp} estimates=${estimates} estimate=${estimate} validates=${validates} validate=${validate} toStudy=${toStudy} close=${asks ? () => ask(false) : null} show=${() => ask(true)} />` :
      html`${listed ? html`<${Asked} asked=${asked} name=${name.split("/")[0]} show=${(n) => see("", n)} halt=${halt} stopping=${stopping} compare=${beside && (() => compare(beside))} />` : null}
        ${it ? html`<${HowItGoes} ...${tell} among=${Boolean(beside)} carry=${cut ? html`<${CarryOn} key=${cut.run} c=${cut} send=${send} check=${blocked(plan)} />` : null} />` : html`<p>Reading the run…</p>`}`}<//>
    <${Into} to=${parts.foot}>${run ? html`<${Printed} lines=${run.console} shown=${printed} show=${setPrinted} />` : null}<//>
  </main>`;
}

// ---------------------------------------------------------------------- the bar over the graph
function Bar({ it, name, row, mine, live, saved, show, home, picked, ask, rows, setRows, going, left, halt, stopping, see, open, here, broke, busy, last, follow, setFollow, loops }) {
  if (!it) return html`<span class="r-more">${saved.length || going ? "Reading the run…" : "No run yet. The times of each step show here once one goes."}</span><span class=${`r-right${home ? " r-phone" : ""}`}><button class="btn strong" onClick=${() => ask(true)}>Start a run</button></span>`;
  const { run, status, goes } = it, others = saved.map((r) => r.name).filter((n) => !live.includes(n));
  const listed = live.length > 1 ? others : [...live, ...others];
  const menu = listed.length > 1 || listed.length && (live.length > 1 || !listed.includes(name));  // also to leave a run that is not in it
  const away = live.length === 1 && live[0] !== name.split("/")[0] && live[0] !== name ? live[0] : "";  // the one that goes, while another shows
  const loop = it.loops[it.loops.length - 1], limit = loop && loops.find((l) => l.name === loop.name).max_iterations;
  const inside = [run.progress.memory_gb != null && `${run.progress.memory_gb.toFixed(1)} GB in use`, run.progress.processes > 1 && `${run.progress.processes} processes`].filter(Boolean).join(", ");
  const peak = run.peak_gb ?? (row && row.peak_gb), report = run.calibration ? "report" : "results", whole = name.split("/")[0];
  // how many of them are done: of those that were asked for, else of a saved study. Not beside one run out of them
  const asked = mine && mine.whole && (name === mine.name || name === run.shown);
  const several = asked ? `${mine.done} of ${plural(mine.whole, oneOf(mine))}` : run.study ? `${run.study.done} of ${plural(run.study.of, "run")}` : "";
  const label = (n) => saved.some((r) => r.name === n && r.study) ? `${n} (study)` : n;
  return html`
    ${live.length > 1 ? html`<span class="r-runs" role="group" aria-label="Whose times">${live.map((n) => html`<button key=${n} aria-pressed=${n === name ? "true" : "false"} onClick=${() => show(n)}><i aria-hidden="true">●</i> ${label(n)}</button>`)}</span>` : null}
    ${menu ? html`<label class="r-who"><span>${live.length > 1 ? "or of" : "Times of"}</span><select value=${listed.includes(name) ? name : ""} onChange=${(e) => show(e.target.value)}>
      ${listed.includes(name) ? null : html`<option value="">${live.includes(name) ? "a saved run" : name}</option>`}${listed.map((n) => html`<option value=${n}>${label(n)}</option>`)}</select></label>` :
      live.length > 1 ? null : html`<b class="mono"><span class="r-of">Times of </span>${label(name)}</b>`}
    <span class=${chipOf(status)} role="status">${status}</span>
    ${goes ? html`<b class="r-clock">${run.seconds != null ? clock(run.seconds) : "starting"}</b><span class="r-more">${several || (loop ? `pass ${loop.passes}, at most ${limit}` : loops.length && it.began ? "before the loop" : "")}</span>
      <span class="r-more r-wide">${inside}</span>${last && !several ? html`<span class="r-more r-wide">${last.name} took ${fmtSeconds(last.seconds)}</span>` : null}` :
      html`<span class="r-more">${[several, run.seconds != null && fmtSeconds(run.seconds)].filter(Boolean).join(" in ")}<span class="r-wide">${peak != null ? `, ${peak.toFixed(1)} GB peak` : ""}</span></span>`}
    ${away ? html`<button class="btn" onClick=${() => show(away)}>${away} is running: show it</button>` : null}
    <span class="r-right">
      ${goes && !follow && busy.length ? html`<button class="btn" title="Keep the step that runs in sight" onClick=${() => setFollow(true)}>Follow</button>` : null}
      <span class="g-far r-metric" role="group" aria-label="What the rows show">${[[false, "Time"], [true, "Rows"]].map(([on, n]) => html`<button aria-pressed=${rows === on ? "true" : "false"} onClick=${() => setRows(on)}>${n}</button>`)}</span>
      ${left > 1 ? html`<button class="btn" disabled=${stopping === "all"} onClick=${() => halt(null)}>${stopping === "all" ? "Stopping…" : `Stop all ${left}`}</button>` :
        goes ? html`<button class="btn" disabled=${Boolean(stopping)} onClick=${() => halt(whole)}>${stopping ? "Stopping…" : `Stop${live.length > 1 ? ` ${whole}` : ""}`}</button>` : null}
      ${broke && here.has(broke) ? html`<button class="btn r-phone" onClick=${() => open(broke)}>Open the step</button>` : null}
      ${status === "finished" ? html`<button class=${`btn${home || picked ? "" : " r-phone"}`} onClick=${() => see(name)}>See the ${report}</button>` : null}
      ${going || home ? null : html`<button class="btn strong" onClick=${() => ask(true)}>Start a run</button>`}
      ${home ? html`<button class="btn strong r-phone" onClick=${() => ask(true)}>Start a run</button>` : null}
    </span>
    ${status === "failed" ? html`<p class="r-why r-phone">${broke ? `${said(broke)}: ` : ""}${reason(run.message)}</p>` : html`<div class="r-took r-phone"><${TookFrom} it=${it} /></div>`}`;
}

// ---------------------------------------------------------------------- the panel, with nothing picked: how the run goes, or went
function HowItGoes({ it, name, mine, among, listed, busy, broke, carry, pick, see, open, here, carryOn, row, others, beside, again }) {
  const { run, status, goes, part } = it, c = run.calibration, study = run.study, who = study ? run.name : name;
  const link = (id) => html`<button class="g-link" onClick=${() => pick(id)}>${said(id)}</button>`;
  const text = (id) => { const s = it.ran.get(id).find((x) => x.status === "running"); return s.blocks > 1 ? `${s.parts.filter((p) => p.status === "done").length} of ${s.blocks} blocks done` : s.where.map((w) => w.replace(/^(calibration )?pass \d+( again)?(, |$)/, "")).filter(Boolean).join(", "); };
  const ends = it.loops.map((l) => it.ended.get(`${l.name}|${l.passes}`)).filter(Boolean);  // the last pass of each loop
  const settled = ends.find((p) => p.converged), cutOff = ends.find((p) => p.converged === false);
  return html`<h3>${goes ? `${who} is running` : status === "finished" ? `${who} finished` : status === "failed" ? `${who} failed` : status === "stopped" ? `${who} was stopped` : `${who}: ${status}`}</h3>
    ${study ? html`<${StudyGoes} s=${study} goes=${goes} shown=${run.shown} short=${listed} carry=${() => carryOn(who)} />` :
      run.batch ? html`<p>A few small test runs. ${run.shown === run.name ? "" : html`These are the times of <span class="mono">${run.shown}</span>, the one that started last.`}</p>` :
      run.shown && run.shown !== run.name ? html`<p>A run of several seeds. These are the times of <span class="mono">${run.shown}</span>, the one that started last.</p>` : null}
    ${run.followed && goes ? html`<p>This page did not start this run: it was started from a shell, or before the app was last started.</p>` : null}
    ${status === "failed" && !(study && study.failures) ? html`${broke ? html`<p>In ${link(broke)}</p>` : null}<${Why} message=${run.message} />` : null}
    ${c ? html`<${Going} c=${c} running=${goes} part=${part} busy=${busy.length > 0} putBack=${run.put_back} name=${run.name} />` : null}
    ${carry}
    ${broke && here.has(broke) ? html`<div class="run-tools"><button class="btn strong" onClick=${() => open(broke)}>Open the step</button><button class="btn" onClick=${() => pick(broke)}>What feeds it</button></div>` : null}
    ${it.broke && row && row.places ? html`<p>It kept what it had done, so it need not start over.</p><div class="run-tools"><button class="btn" onClick=${() => again(name)}>Carry on from there</button></div>` : null}
    ${it.broke && it.began && !c && !study ? html`<p>${never(it)} did not run. Their names are grey.</p>` : null}
    ${goes ? html`<div>${busy.length ? html`<h4>Now</h4><ul>${busy.map((id) => html`<li key=${id}>${link(id)} <em>${text(id)}</em></li>`)}</ul>` : study && it.began ? null : html`<p>${it.began ? "Between two steps…" : run.console.some((l) => l.startsWith("kernels: compiling")) ? "Getting the models ready. The first run does this, which can take a minute or two. Later runs start in seconds." : "Reading the project and the inputs…"}</p>`}</div>` : null}
    ${status === "finished" ? html`<p>${study ? "The graph shows the project as it is, the study's first run. " : settled ? `The loop settled after ${passes(settled.iteration)}. ` : cutOff ? `The loop made all its ${passes(cutOff.iteration)} and had not settled. ` : ""}Pick a step to see its time${it.loops.length ? " in each pass" : ""}.</p>
      <div class="run-tools"><button class=${`btn${among ? "" : " strong"}`} onClick=${() => see(who)}>See the ${c ? "report" : "results"}</button></div>` : null}
    <${TookFrom} it=${it} compare=${status === "finished" && others.some((r) => r.name === run.carried_on?.run && r.outcome === "finished") ? () => beside(run.carried_on.run) : null} />
    <${Longest} it=${it} pick=${pick} />
    ${run.command ? html`<h4>The command</h4><p class="r-cmd"><code>${run.command}</code></p>` : null}`;
}

// ---------------------------------------------------------------------- what the run prints
// It wraps, but not the lines of its table of steps, whose columns stand under each other.
function Printed({ lines, shown, show }) {
  const box = useRef(null), last = [...lines].reverse().find((l) => l.trim()) || "";
  useEffect(() => { if (box.current) box.current.scrollTop = box.current.scrollHeight; }, [lines.length, last, shown]);
  return html`<button class="r-log" aria-expanded=${shown ? "true" : "false"} onClick=${() => show(!shown)}><b>What it prints</b><span>${shown ? "" : last.trim().replace(/\s+/g, " ")}</span><em>${shown ? "Close" : "Open"}</em></button>
    ${shown ? html`<pre class="console" ref=${box} tabindex="0">${lines.map((l) => html`<div class=${/\S {4}/.test(l) ? "" : "wrap"}>${l || " "}</div>`)}</pre>` : null}`;
}
