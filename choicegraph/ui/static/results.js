// The Results screen: what saved runs gave. One run that is ticked shows its own results, and several stand beside a base, for everyone or
// for one part of the population. On the left are the runs (results-runs.js) and the decisions; on the right what they chose
// (compare.js, under the filters of compare-filters.js), what they could choose (compare-could.js), where it changes (compare-map.js),
// what each part of a scenario did (compare-parts.js),
// who gains by it (compare-gains.js), what the roads and the transit lines carry (compare-roads.js),
// how the runs went (results-how.js) or the report of a calibration (calibration.js). What is asked stands in the address
// (compare-state.js), so a reload and the back button show the same.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { Calibration } from "./calibration.js";
import { and, api, coded, focusNow, Fold, named, sentence } from "./common.js";
import { Working } from "./compare-asked.js";
import { Beside, Decisions, NoBase, NoRuns, Numbers, Waiting, Wrong } from "./compare.js";
import { Could, couldDecide, useCould } from "./compare-could.js";
import { Who } from "./compare-filters.js";
import { Gains, useGains } from "./compare-gains.js";
import { mapDecide, OnMap, useWhere } from "./compare-map.js";
import { both, rankOf, sameFilters } from "./compare-numbers.js";
import { partsDecide, partsOpen, useParts, WhatDidWhat } from "./compare-parts.js";
import { Tip } from "./compare-panels.js";
import { OnRoads, useRoads } from "./compare-roads.js";
import { alone, bases, beside, called, calledShort, eachItsOwn, groupsOf, LOOKS, ownBases, put, readHash, start, take, tick, toTick, withSlots, writeHash } from "./compare-state.js";
import { fmtSeconds } from "./runs.js";
import { Facts, HowItRan, Since, useRunViews, Written } from "./results-how.js";
import { boxOf, Runs, useSavedRuns } from "./results-runs.js";

const PAGE = Math.random().toString(36).slice(2);  // this page, so that the server can drop its older questions
let asked = 0;  // the questions so far, which goes on when the screen is left and opened again

// summary(name): the page of a summary, "" for a new one.
// visit(address, replace): opens an address of the page; replace: in place of the one that is open. openStep(id): a step on the Models
// screen; calibrate(name): the Run screen with that calibration; accepted(changes): the numbers of one are the project's own; toRun(): the Run screen; seeTimes(run): the times of a run there; carryOn(run): the form there, to run only what changed since a run;
// against(): the page that holds the project against an ActivitySim run, null where there is none
// edits: {post}, for the settings that are changed here
export function ResultsScreen({ hash, visit, signature, summary, openStep, calibrate, accepted, toRun, seeTimes, carryOn, against, edits }) {
  const state = readHash(hash);
  const shown = useRef([]);  // the runs that are asked for
  const { runs, saved, active, error: unlisted, look: readAgain } = useSavedRuns(shown);
  const [answer, setAnswer] = useState(null);  // {key, view}: the last answer, and the question it is to
  const [error, setError] = useState(null);  // {key, text}
  const [again, setAgain] = useState(0);  // a question asked again, after a segment was saved
  const [renamed, setRenamed] = useState(0);  // how often the parts of a scenario got other names here
  const [saving, setSaving] = useState(false);
  const [listed, setListed] = useState(false);  // on a phone the runs and the decisions are folded away until they are asked for
  const charts = useRef(null);  // where the charts start, above the bar that stays in view
  const was = useRef(null);  // the decision that was open before; null until the first answer is drawn
  const go = (what) => visit(writeHash({ ...state, ...what }));

  const run = (name) => (runs || []).find((r) => r.name === name);
  const folder = (name) => saved.find((r) => r.name === name);
  const isStudy = (name) => (run(name) || {}).kind === "study";
  useEffect(() => {  // no run in the address yet, or a study, which has no numbers of its own to be the base
    if (!runs || state.none || !(state.base ? isStudy(state.base) : bases(runs).length)) return;
    const to = state.base ? alone(runs, state.base) : start(runs);
    if (to.base) visit(writeHash({ ...state, ...to }), true);
  }, [runs, hash]);

  // the runs that have numbers; one seed of a run of several is not in their list, and has its own
  const whole = (name) => !!run(name) || name.includes("/") && !!run(name.split("/")[0]) && (folder(name) || {}).outcome === "finished";
  const picked = state.places.filter((r) => r && r !== state.base);
  const here = picked.filter(whole);
  const gone = runs ? [state.base, ...picked].filter((r) => r && !whole(r) && !folder(r)) : [];
  const there = !!runs && !!state.base && !gone.includes(state.base);  // its folder is there, if not all of it
  const ready = there && whole(state.base) && !isStudy(state.base);
  shown.current = [state.base, ...picked];
  // when each was made: one made again under its name has other numbers
  const stamp = (name) => { const r = run(name), f = folder(name); return `${name} ${r ? `${r.ended} ${r.about}` : f ? f.started : ""}`; };
  const made = shown.current.filter(whole).map(stamp).join("|");
  const ticked = there ? [state.base, ...here] : here;
  const views = useRunViews(ticked.filter((n) => !isStudy(n)), (n) => `${stamp(n)} ${(folder(n) || {}).status}`, signature);
  const calibrated = ticked.filter((n) => (folder(n) || {}).calibration);
  const single = there && ticked.length === 1 ? state.base : "";
  // the runs that stand beside another than the base: that of the scenario that they start from
  const own = there ? ownBases(runs, state) : {}, baseOf = (name) => own[name] || state.base;

  // the runs of scenarios that change several things, which can be taken apart
  const scenarios = here.filter((n) => (run(n) || {}).scenario && run(n).apart && run(n).kind === "run" && !run(n).study);

  // of a run that did not finish there is only how far it got
  const { network, benefits } = run(state.base) || {};
  const possible = (id) => ({ calibration: calibrated.length > 0, how: true, roads: !!network, gains: ready && !!benefits, parts: ready && scenarios.length > 0 })[id] ?? ready;
  const look = there && !ready ? "how" : state.look && possible(state.look) ? state.look : single && calibrated.length ? "calibration" : "chose";
  const could = look === "could", map = look === "map", gains = look === "gains", parts = look === "parts";
  const counts = could || map || gains || parts || look === "chose";  // it shows numbers that the filters reach

  const key = JSON.stringify([state.base, here, own, made, state.filters, state.anyway]);
  useEffect(() => {  // the last click wins: an answer to an older question is dropped here, or not worked out at all
    if (!ready || !counts) return;
    const n = ++asked;
    const q = new URLSearchParams({ base: state.base, runs: here.join(","), bases: JSON.stringify(own), filters: JSON.stringify(state.filters), anyway: state.anyway.join(","), page: PAGE, asked: n });
    api(`dashboard?${q}`).then((view) => {
      if (n !== asked || view.superseded) return;
      setAnswer({ key, view });
      setError(null);
    }, (e) => {
      if (n !== asked) return;
      setError({ key, text: String(e.message || e) });
      readAgain();  // a run may be gone since
    });
  }, [ready, counts, key, again, signature]);

  // what they could choose, or where it changes, of one run: once the filters are known to be right
  const right = ready && !!answer && answer.key === key && !Object.keys(answer.view.wrong).length;
  const lookedAt = here.includes(state.of) ? state.of : state.base;
  const decision = !!answer && answer.view.panels.some((p) => p.name === state.open && p.step === null) ? "" : state.open;  // a summary has no choosers
  const found = useCould({ on: could && right, page: PAGE, run: lookedAt, made, panel: decision, filters: state.filters, by: state.by, likely: state.likely });
  const mapped = answer ? answer.view.columns.filter((c) => c.kind !== "study").map((c) => c.name) : here;  // the runs of a study keep no tables
  const onMap = mapped.includes(state.of) ? state.of : mapped[0] || "";
  const where = useWhere({ on: map && right, page: PAGE, base: state.base, own, runs: here, run: onMap, made, panel: state.open, filters: state.filters, anyway: state.anyway, asks: state });

  // what each part of a scenario did. Its runs are made here on asking, and it is asked again as they come
  const apartRun = scenarios.includes(state.of) ? state.of : scenarios[0] || "", apart = (run(apartRun) || {}).scenario;
  const row = (active && active.asked || []).find((r) => r.of === `split/${apart}`), going = row && ["waiting", "running"].includes(row.state) ? row : null;
  const did = useParts({ on: parts && right, base: state.base, run: apartRun, made, filters: state.filters, again: renamed, status: row ? `${row.state} ${row.done || 0}` : "" });

  // who gains by one of the runs: at first by one that has the people of what it stands beside, whom it can ask
  const others = mapped.filter((n) => n !== state.base), strangers = answer ? answer.view.other_households.runs : [];
  const worth = others.includes(state.of) ? state.of : others.find((n) => !strangers.includes(n)) || others[0] || "";
  const gained = useGains({ on: gains && right, page: PAGE, base: state.base, own, runs: here, run: worth, made, filters: state.filters, anyway: state.anyway, asks: state });

  // what the roads and lines carry, which no filter reaches
  const networked = here.filter((n) => run(n).network), onRoads = networked.includes(state.of) ? state.of : networked.find((n) => !own[n]) || networked[0] || "";
  const roads = useRoads({ on: look === "roads", base: baseOf(onRoads), run: onRoads, made, anyway: state.anyway.includes(onRoads) });

  const drawn = !!answer;
  useEffect(() => {  // a decision that opens is shown from its top; closing it goes back to where it stands among the others
    if (!charts.current) return;  // an address that names one: when the first answer is there
    const before = was.current;
    was.current = state.open;
    if ((before || "") === state.open) return;
    const closed = document.getElementById(`panel-${before}`);
    const to = state.open ? charts.current : closed || charts.current;
    const main = charts.current.closest(".main");
    const bar = charts.current.nextElementSibling;
    main.scrollTop += to.getBoundingClientRect().top - main.getBoundingClientRect().top - (state.open ? 0 : bar.offsetHeight + 12);
    // the button that was pressed is not there any more
    if (before !== null && document.activeElement === document.body) focusNow(state.open ? bar.querySelector(".cevery") : closed && closed.querySelector(".cpanel-head button"));
  }, [state.open, drawn]);

  if (!runs) return html`<div class="cols compare"><main class="main" aria-busy="true"><p class="mut">Looking for saved runs…</p></main></div>`;
  const besideActivitysim = against ? html`<p class="ag-way"><button class="link" onClick=${against}>Against ActivitySim</button><span class="mut sm">Whether each model chooses what a finished ActivitySim run chose. It needs no run here.</span></p>` : null;
  const noRuns = html`<${NoRuns} error=${unlisted} some=${saved.length > 0} toRun=${toRun} />${besideActivitysim}`;
  if (!runs.length && !saved.length) return html`<div class="cols compare"><main class="main">${noRuns}</main></div>`;

  const names = runs.map((r) => r.name);
  const fresh = !!answer && answer.key === key;
  const failed = error && error.key === key ? error.text : null;
  const view = answer && answer.view;
  const shortBase = calledShort(run(state.base)) || state.base;
  const groups = view ? groupsOf(withSlots(view.columns, state.places), view.base, shortBase, state.places) : [];
  const columns = groups.flatMap((g) => g.columns);  // those beside the base first
  const columnNames = [...names, ...columns.map((c) => c.name)];  // also the scenarios of a study
  const taken = new Set(columns.filter((c) => c.name !== c.run && state.places.includes(c.run)).map((c) => c.slot));  // by a study's scenarios
  const rank = rankOf(columns);
  const some = Object.keys(state.filters).length > 0;
  const wrong = fresh ? Object.entries(view.wrong) : [];
  const wait = !fresh && !failed && ready;
  // Above the filters the last answer stays, dimmed, until the next one is there: if its rows went away and came back, the page
  // would jump twice, and a click made at that moment would be lost.
  const told = fresh || wait ? view : null;
  const segment = !told || !some ? null : fresh ? view.segment : (view.segments.find((s) => sameFilters(s.filters, state.filters)) || {}).name;

  // another run is looked at in the same way, where it can be
  const only = (name) => { setListed(false); go({ ...alone(runs, name), all: false, none: false, look: counts || look === "how" || look === "roads" ? state.look : "", row: "" }); };
  const toggle = (name) => { const to = tick(runs, state, name, taken); go({ none: false, look: look === "calibration" ? "" : state.look, all: state.all && to.base === state.base, ...to }); };
  // name: the base that is picked for all of them; "": each beside the one that it starts from. all: it is not the one that they would have
  const rebase = (name) => {
    const usual = bases(runs.filter((r) => ticked.includes(r.name)))[0].name, to = name || usual;
    if (to === state.base) { go({ all: !!name }); return; }
    const places = take(state.places, to);  // the base goes where the new one was picked, so that the two change places
    const back = whole(state.base) && !(run(state.base) || {}).study;  // the own run of a study is among the study's
    const moved = { base: to, places: back ? put(places, state.base, taken) : places };
    go({ ...moved, all: !!name && (to !== usual || Object.keys(ownBases(runs, moved)).length > 0) });
  };
  // another decision is of other people, who may have no such groups
  const open = (name) => { setListed(false); go({ open: name, row: "", ...(could ? { by: "" } : map ? { pick: "", at: "" } : parts ? { pick: "" } : {}) }); };
  const clear = () => { focusNow(document.querySelector(".cwho-head select")); go({ filters: {} }); };
  const mend = (table) => { const { [table]: _, ...filters } = state.filters; go({ filters }); };
  const report = () => { const pair = beside(runs, calibrated[0]); go({ ...pair, look: "chose" }); };

  const took = (name) => { const s = (folder(name) || {}).seconds; return s ? fmtSeconds(s) : ""; };
  const split = async (all) => { await api("run", { split: { run: apartRun, base: state.base, again: all } }); readAgain(); };
  const nameParts = async (scenario, named) => { if (await edits.post({ op: "name_parts", column: `scenario/${scenario}`, parts: named })) setRenamed((n) => n + 1); };

  const decisions = view && counts && !gains && ready && view.panels.length && !wrong.length ? could ? couldDecide(view.panels, found.view) : map ? mapDecide(view.panels, where.view) : parts ? partsDecide(view.panels, did.view) : view.panels : null;
  const current = could ? decision || (found.view ? found.view.panel : "") : map ? state.open || (where.view ? where.view.panel : "") : parts ? partsOpen(did.view, state) : state.open;
  const warned = counts && told ? Object.entries(told.warned).filter(([name]) => fresh || ticked.includes(name)) : [];
  const numbers = view && counts && ready && !failed && !wrong.length;
  const changed = {};  // a segment -> the runs that change something for these people alone
  for (const name of ticked) for (const group of (run(name) || {}).groups || []) (changed[group] = changed[group] || []).push(name);
  return html`<div class="cols compare">
    <aside class=${`rail folds${listed ? " shown" : ""}`} aria-label="Runs and choice models">
      <${Fold} name="Runs and choice models" at=${ticked.join(", ")} shown=${listed} show=${setListed} />
      <${Runs} runs=${runs} saved=${saved} ticked=${ticked} state=${state} view=${fresh ? view : null} columns=${columns} gone=${gone} toggle=${toggle} only=${only} rebase=${rebase} each=${Object.keys(own).length > 0}
        anyway=${(name) => go({ anyway: [...state.anyway, name] })} />
      ${decisions ? html`<${Decisions} panels=${decisions} columns=${could || map || parts ? [] : columns} rank=${rank} order=${state.order} current=${current} open=${open} faded=${!fresh} summary=${could || map || parts ? null : summary} />` : null}
      ${besideActivitysim}
    </aside>
    <main class="main" aria-busy=${wait}>
      ${there ? html`<div class="rtop">
          <${Title} state=${state} on=${(look === "chose" || gains && !state.on) && (fresh || wait)} more=${gains ? ` --benefits${state.by && !state.on ? ` --by ${state.by}` : ""}` : ""} view=${told} fresh=${fresh} segment=${counts ? segment : null} columns=${columns} here=${here} own=${own} runs=${runs} some=${some} question=${key} base=${run(state.base)} wrong=${wrong.length > 0} askSave=${() => setSaving(true)}>
            ${single && calibrated.length ? html`<button class="btn" onClick=${() => calibrate(((views[single] || {}).calibration || {}).name || single)}>Calibrate again</button>` : null}<//>
          ${single ? html`<${Facts} row=${folder(single)} />` : null}
          ${Object.entries(toTick(runs, state)).map(([name, its]) => html`<p class="rsince" key=${name}>${and(its.map((n) => html`<span class="mono">${n}</span>`))} ${its.length === 1 ? "starts" : "start"} from <span class="mono">${name}</span>. <button class="link" onClick=${() => { focusNow(boxOf(name)); toggle(name); }}>Tick it too</button> to see what ${its.length === 1 ? "this one changes" : "they change"} there.</p>`)}
          ${look === "how" ? null : html`<${Since} names=${ticked} views=${views} see=${() => go({ look: "how" })} />`}</div>
        <${Looks} look=${look} possible=${possible} go=${(to) => go({ look: to, row: "" })} />` : null}
      ${state.none ? html`<section class="ccard cstate"><h2>No run is ticked</h2><p class="mut">Tick a run in the list to see its results, or several to compare them.</p></section>`
        : gone.includes(state.base) ? html`<section class="ccard cstate"><h2>${state.base} is gone</h2><p class="mut">There is no saved run of this name any more. Pick another in the list.</p></section>`
        : ready || there ? null : runs.length ? html`<${NoBase} />` : noRuns}
      ${look === "how" && there ? html`<${HowItRan} names=${ticked} studies=${ticked.filter(isStudy)} views=${views} size=${(n) => (folder(n) || {}).mb} slot=${(n) => n === state.base ? -1 : state.places.indexOf(n)} open=${openStep} toRun=${toRun} seeTimes=${seeTimes} carryOn=${(n) => (folder(n) || {}).places ? () => carryOn(n) : null} />` : null}
      ${look === "roads" ? html`<${OnRoads} base=${baseOf(onRoads)} first=${state.base} others=${networked} run=${onRoads} asks=${state} found=${roads} go=${go} slot=${(n) => state.places.indexOf(n)} anyway=${state.anyway.includes(onRoads)} />` : null}
      ${look === "calibration" ? html`<${Report} names=${calibrated} views=${views} open=${openStep} accepted=${accepted} compare=${single && beside(runs, single) ? report : null} />` : null}
      ${warned.length ? html`<div class=${fresh ? "cwarned" : "cwarned cdim"} inert=${!fresh} role="note">${warned.map(([name, why]) => html`<p key=${name}><span class="mono">${name}</span>${state.anyway.includes(name) ? " is shown all the same. " : ": "}${coded(sentence(why, names))}
        ${name === state.base ? null : html` <button class="link" onClick=${() => { focusNow(boxOf(name)); go({ places: take(state.places, name) }); }} aria-label=${`Leave ${name} out`}>Leave it out</button>`}</p>`)}</div>` : null}
      ${view && counts && ready ? html`<${Who} run=${state.base} made=${(run(state.base) || {}).ended} levels=${view.levels} columns=${columns} filters=${state.filters} segments=${view.segments} changed=${changed} fresh=${fresh} wrong=${fresh ? view.wrong : {}}
        setFilters=${(filters) => { setSaving(false); go({ filters }); }} saving=${saving} setSaving=${setSaving} onSaved=${() => { setSaving(false); setAgain((n) => n + 1); }} short=${map || gains || parts} />` : null}
      ${numbers && !gains && !could && view.other_households.says ? html`<p class=${`mut chomes${fresh ? "" : " cdim"}`}>${named(sentence(view.other_households.says, columnNames), columnNames)}</p>` : null}
      ${failed && counts ? html`<section class="ccard cstate" role="alert"><h2>This can't be worked out</h2><p class="error">${sentence(failed, names)}</p>
        <div class="row-gap">${some ? html`<button class="btn" onClick=${clear}>Clear filters</button>` : null}<button class="btn" onClick=${() => { setError(null); setAgain((n) => n + 1); }}>Try again</button></div></section>` : null}
      ${!wait || !counts ? null : !view ? html`<${Waiting} />` : could || map || gains || parts ? null : html`<${Working}>Working out the new numbers…<//>`}
      ${counts && wrong.length ? html`<${Wrong} wrong=${wrong} levels=${view.levels} filters=${state.filters} drop=${mend} />` : null}
      ${!numbers ? null : could ? html`<${Could} runs=${[state.base, ...here]} run=${lookedAt} asks=${state} found=${found} go=${go} some=${some} clear=${clear} />`
        : map ? html`<${OnMap} base=${baseOf(onMap)} runs=${mapped} run=${onMap} asks=${state} found=${where} panels=${view.panels} go=${go} some=${some} clear=${clear} />`
        : gains ? html`<${Gains} base=${baseOf(worth)} runs=${others} run=${worth} asks=${state} found=${gained} go=${go} some=${some} clear=${clear} />`
        : parts ? html`<${WhatDidWhat} base=${state.base} runs=${scenarios} run=${apartRun} asks=${state} found=${did} going=${going} ended=${row && !going ? row : null} took=${took(apartRun)} go=${go} some=${some} clear=${clear} toRun=${toRun} askSave=${some && !view.segment ? () => setSaving(true) : null}
            start=${split} name=${nameParts} />` : html`<div class=${fresh ? "cresult" : "cresult cdim"} inert=${!fresh}>
        <${Numbers} view=${view} ask=${{ base: state.base, own, runs: here, filters: state.filters, anyway: state.anyway, made }} groups=${groups} columns=${columns} rank=${rank} base=${shortBase} state=${state} go=${go} open=${open} charts=${charts} runs=${runs} clear=${clear} summary=${summary} />
        ${columns.length ? html`<${Beside} key=${state.base} baseOf=${baseOf} made=${made} columns=${columns} anyway=${state.anyway} filtered=${some} />` : null}
        <${Written} names=${ticked.filter((n) => !isStudy(n))} views=${views} filtered=${some} /></div>`}
    </main>
    <${Tip} />
  </div>`;
}

// what is beside what, and the command that prints it. on: the numbers that it prints are shown, or are on their way; view: the last
// answer; more: what the command says after that of the view; fresh: it is the answer to this question; segment: the name of the filters
function Title({ state, on, more, view, fresh, segment, columns, here, own, runs, some, question, base, wrong, askSave, children }) {
  const [copied, setCopied] = useState(false);
  const [saved, setSaved] = useState(null);
  const now = useRef(null);
  now.current = question;
  const names = on && fresh && !wrong ? [...new Set(columns.map((c) => c.run))] : here;
  useEffect(() => { setSaved(null); setCopied(false); }, [question]);  // it stays while the same tables are shown
  const copy = async () => {
    try { await navigator.clipboard.writeText(printed); setCopied(true); } catch (e) { setCopied(false); }
  };
  const save = async () => {
    const say = (what) => { if (now.current === question) setSaved(what); };  // other tables may be shown by the time it is done
    setSaved({ text: "Saving…" });
    try {
      const out = await api("dashboard/save", { base: state.base, bases: own, runs: [...new Set(columns.map((c) => c.run))], segment: view.segment, anyway: state.anyway });
      say({ text: `Saved to ${out.saved.join(", ")}` });
    } catch (e) { say({ text: String(e.message || e), bad: true }); }
  };
  const unnamed = on && view && some && !segment && !wrong;
  // its row is there from the start: with "…" where no command was before, and not at all where no run could be put beside the base
  const hoped = here.some((n) => !view || !(view.refused[n] || view.cannot[n]));
  const printed = view && view.command && (more ? view.command.split("\n").map((line) => line.replace(" --models", "") + more).join("\n") : view.command);
  const command = !on || !here.length ? "" : fresh ? printed : hoped ? columns.length && printed || "…" : "";
  const whose = !names.length ? called(base) || state.base : base && base.study && names.join() === base.study ? base.study : "";  // a study with no other
  const pairs = Object.fromEntries(names.map((n) => [n, own[n] || state.base])), each = Object.keys(own).length > 0;  // some have a base of their own
  const those = each ? both([...new Set(Object.values(pairs))]) : called(base) || state.base;
  return html`<header class="ctitle">
    <div><h1>${whose ? whose : html`${names.length < 3 ? names.join(" and ") : `${names.length} runs`}${each && eachItsOwn(runs, pairs) ? html`<span>, each beside the one it starts from</span>` : html` <span>beside</span> ${those}`}`}${segment ? html` <span>for</span> ${segment}` : null}</h1>
      ${unnamed ? html`<p class="sm cwarn">These filters have no name yet. <button class="link" onClick=${askSave}>Save these filters as a segment</button> to use them on the command line.</p>`
        : command ? html`<p class=${`mut sm ccommand${fresh ? "" : " cdim"}`} inert=${!fresh}><span>The same numbers on the command line: <span class="mono">${command.split("\n").map((line, i) => html`${i ? html`<br />` : null}${line.split(" ").map((w) => w.startsWith("--") ? html`<span class="cflag">${w}</span> ` : `${w} `)}`)}</span></span>
          <button class="link sm" onClick=${copy}>${copied ? "Copied" : "Copy"}</button></p>` : null}
      ${saved ? html`<p class=${`sm ${saved.bad ? "error" : "csaved"}`} role="status">${saved.text}</p>` : null}</div>
    ${children}
    ${on && !more && here.length ? html`<button class="btn" disabled=${!fresh || !columns.length || unnamed || wrong} title=${unnamed ? "Save the filters as a segment first" : null} onClick=${save}>Save these tables</button>` : null}
  </header>`;
}

function Looks({ look, possible, go }) {
  return html`<nav class="vtabs rlooks" aria-label="What to see of these runs">${Object.entries(LOOKS).filter(([id]) => !["calibration", "gains", "parts", "roads"].includes(id) || possible(id)).map(([id, name]) =>
    html`<button class="sht" key=${id} aria-current=${look === id ? "true" : "false"} disabled=${!possible(id)} onClick=${() => { if (look !== id) go(id); }}>${name}</button>`)}</nav>`;
}

// names: the calibrations among the runs that are ticked
function Report({ names, views, open, compare, accepted }) {
  const [pick, setPick] = useState("");
  const name = names.includes(pick) ? pick : names[0];
  const v = views[name];
  return html`${names.length > 1 ? html`<div class="cviews" role="group" aria-label="Which run">${names.map((n) => html`<button class="mono" aria-pressed=${n === name} onClick=${() => setPick(n)}>${n}</button>`)}</div>` : null}
    ${!v ? html`<p class="mut">Reading the report…</p>` : v.failed ? html`<p class="error">${v.failed}</p>` : v.calibration ? html`<${Calibration} key=${name} c=${v.calibration} open=${open} compare=${compare} accepted=${accepted} />` : null}`;
}
