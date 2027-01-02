// The Results screen: what saved runs gave. One run that is ticked shows its own results, and several stand beside a base, for everyone or
// for one part of the population. The left says what is looked at: the runs (results-runs.js), then the whole of them or one choice model or
// summary (compare.js). The right shows it. Of the whole: every number (compare.js, under the filters of compare-filters.js), what the
// roads and the transit lines carry (compare-roads.js), who gains (compare-gains.js), how the runs went (results-how.js) or the report of a
// calibration (calibration.js). Of a choice model, in tabs: what they chose (compare.js), what they could choose (compare-could.js), where
// it changes (compare-map.js), what each part of a scenario did (compare-parts.js) and its shadow prices (compare-shadow.js). What is asked stands in the address (compare-state.js),
// so a reload and the back button show the same.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { Calibration } from "./calibration.js";
import { and, api, coded, focusNow, Fold, named, sentence } from "./common.js";
import { Working } from "./compare-asked.js";
import { Beside, Decisions, NoBase, NoRuns, Numbers, Waiting, WholeRun, Wrong } from "./compare.js";
import { Bands } from "./compare-bands.js";
import { Could, useCould } from "./compare-could.js";
import { Who } from "./compare-filters.js";
import { Gains, useGains } from "./compare-gains.js";
import { OnMap, useWhere } from "./compare-map.js";
import { both, rankOf, sameFilters } from "./compare-numbers.js";
import { canPart, partsOpen, useParts, WhatDidWhat } from "./compare-parts.js";
import { Tip } from "./compare-panels.js";
import { OnRoads, useRoads } from "./compare-roads.js";
import { Shadow, useShadow } from "./compare-shadow.js";
import { alone, bases, beside, called, calledShort, eachItsOwn, groupsOf, ownBases, put, readHash, start, TABS, take, tick, toTick, WHOLE, withSlots, writeHash } from "./compare-state.js";
import { fmtSeconds } from "./runs.js";
import { Facts, Found, HowItRan, Since, useRunViews, Written } from "./results-how.js";
import { boxOf, Runs, useSavedRuns } from "./results-runs.js";
import { useValidation, Validation } from "./validation-results.js";

const PAGE = Math.random().toString(36).slice(2);  // this page, so that the server can drop its older questions
let asked = 0;  // the questions so far, which goes on when the screen is left and opened again

// summary(name): the page of a summary, "" for a new one.
// visit(address, replace): opens an address of the page; replace: in place of the one that is open. openStep(id): a step on the Models
// screen; calibrate(name): the Run screen with that calibration; accepted(changes): the numbers of one are the project's own; toRun(): the Run screen; seeTimes(run): the times of a run there; carryOn(run): the form there, to run only what changed since a run;
// against(): the page that holds the project against an ActivitySim run, null where there is none
// validation(): the page that sets up what the base run is compared with
// edits: {post}, for the settings that are changed here
export function ResultsScreen({ hash, visit, signature, validation, summary, openStep, calibrate, accepted, toRun, seeTimes, carryOn, against, edits }) {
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
  // of a study, its own run of the project as it is says what looks wrong
  const read = [...new Set(ticked.map((n) => isStudy(n) ? `${n}/base_000` : n))];
  const views = useRunViews(read, (n) => { const of = n.split("/")[0]; return `${stamp(n)} ${(folder(n) || {}).status} ${isStudy(of) ? stamp(of) : ""}`; }, signature);
  const calibrated = ticked.filter((n) => (folder(n) || {}).calibration);
  const single = there && ticked.length === 1 ? state.base : "";
  // the runs that stand beside another than the base: that of the scenario that they start from
  const own = there ? ownBases(runs, state) : {}, baseOf = (name) => own[name] || state.base;

  // the runs of scenarios that change several things, which can be taken apart
  const scenarios = here.filter((n) => (run(n) || {}).scenario && run(n).apart && run(n).kind === "run" && !run(n).study);

  // of a run that did not finish there is only how far it got
  const { benefits } = run(state.base) || {};
  const carries = (what) => ready ? ticked.filter((n) => ((run(n) || {}).network || []).includes(what)) : [];  // the runs that put trips on it
  const onNetwork = ["roads", "transit"].filter((what) => carries(what).length > 0);
  const bothCarry = (what, n) => carries(what).includes(n) && carries(what).includes(baseOf(n));  // whether a run and what it stands beside both have it
  const validated = !!single && !!(folder(single) || {}).validated;  // `choicegraph validate` has compared it
  const possible = (id) => ({ validation: validated, calibration: calibrated.length > 0, how: true, roads: onNetwork.length > 0, gains: ready && !!benefits, parts: ready && scenarios.length > 0 })[id] ?? ready;
  const look = there && !ready ? "how" : state.look && possible(state.look) ? state.look : single && calibrated.length ? "calibration" : "chose";
  const could = look === "could", map = look === "map", gains = look === "gains", parts = look === "parts", shadow = look === "shadow";
  const ofOne = !!TABS[look];  // a look at one choice model or summary, or at all of them
  const counts = ofOne && !shadow || gains;  // it shows numbers that the filters reach

  const key = JSON.stringify([state.base, here, own, made, state.filters, state.anyway, state.bands]);
  useEffect(() => {  // the last click wins: an answer to an older question is dropped here, or not worked out at all. The list needs it on every look
    if (!ready) return;
    const n = ++asked;
    const q = new URLSearchParams({ base: state.base, runs: here.join(","), bases: JSON.stringify(own), filters: JSON.stringify(state.filters), anyway: state.anyway.join(","), bands: JSON.stringify(state.bands), page: PAGE, asked: n });
    api(`dashboard?${q}`).then((view) => {
      if (n !== asked || view.superseded) return;
      setAnswer({ key, view });
      setError(null);
    }, (e) => {
      if (n !== asked) return;
      setError({ key, text: String(e.message || e) });
      readAgain();  // a run may be gone since
    });
  }, [ready, key, again, signature]);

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

  // the shadow prices, of everyone: no filter reaches them
  const pricedFirst = answer ? answer.view.panels.find((p) => (answer.view.tabs[p.name] || {}).shadow === "") : null, priced = state.open || (pricedFirst ? pricedFirst.name : "");
  const prices = useShadow({ on: shadow && ready, runs: [state.base, ...here], panel: priced, made, base: state.base });

  // what the roads and lines carry, which no filter reaches
  const networked = here.filter((n) => ((run(n) || {}).network || []).length > 0), onRoads = networked.includes(state.of) ? state.of : networked.find((n) => !own[n]) || networked[0] || "";
  const roads = useRoads({ on: look === "roads", base: baseOf(onRoads), run: onRoads, made, anyway: state.anyway.includes(onRoads) });

  const compared = useValidation({ on: look === "validation", run: single, made, signature });

  const page_ = ofOne ? "" : `${look} ${state.what}`;  // one that has a page of its own starts at its top
  useEffect(() => { const main = document.querySelector(".compare .main"); if (main && page_) main.scrollTop = 0; }, [page_]);

  const drawn = !!answer;
  useEffect(() => {  // a panel that opens is shown with its tabs; closing it goes back to where it stands among the others
    if (!charts.current) return;  // an address that names one: when the first answer is there
    const before = was.current;
    was.current = state.open;
    if ((before || "") === state.open) return;
    const closed = document.getElementById(`panel-${before}`);
    const main = charts.current.closest(".main"), tabs = main.querySelector(".rlooks"), bar = charts.current.nextElementSibling;
    const below = (el) => el.getBoundingClientRect().top - main.getBoundingClientRect().top;  // the top of the page
    if (!state.open) main.scrollTop += below(closed || charts.current) - bar.offsetHeight - 12;
    else if (tabs && below(tabs) < 0) main.scrollTop += below(tabs) - 12;
    // the button that was pressed is not there any more
    if (before !== null && document.activeElement === document.body) focusNow(state.open ? tabs && tabs.querySelector("[aria-current=true]") : closed && closed.querySelector(".cpanel-head button"));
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
  // the tabs of one of the list: the server says which can't show it
  const tabsOf = (name) => {
    const p = view && view.panels.find((q) => q.name === name), can = view && view.tabs[name] || {};
    return !p ? [] : Object.keys(TABS).filter((id) => possible(id) && (id === "chose" || (id === "parts" ? canPart(p) : can[id] === "")));
  };
  // those that a choice model or a summary goes without, each with why, where it is not what every summary goes without
  const withoutTabs = (name) => {
    const p = view && view.panels.find((q) => q.name === name), can = view && view.tabs[name] || {};
    return !p ? [] : [...(p.step === null ? [] : ["could"]), "map"].filter((id) => can[id] && id !== look).map((id) => [TABS[id], can[id]]);
  };
  // another one is of other people, who may have no such groups
  const chose = single && calibrated.length ? "chose" : "";  // the look at what they chose, in the address
  const open = (name) => { setListed(false); go({ open: name, row: "", by: "", pick: "", at: "", look: tabsOf(name).includes(look) ? look === "chose" ? chose : look : chose }); };
  // roads and transit: the run that changes the day's total most, as a row of the list names it
  const changes = {};
  for (const [name, its] of Object.entries(told ? told.network : {})) for (const [what, [before, now]] of Object.entries(its)) {
    const change = Math.abs(now / before - 1), slot = state.places.indexOf(name);
    if (slot >= 0 && Number.isFinite(change) && !(changes[what] && changes[what].change >= change)) changes[what] = { run: name, was: before, now, change, slot };
  }
  const ofAll = !there ? [] : [...(ready ? [["overview", "Overview"]] : []), ...Object.entries(WHOLE).filter(([what]) => what === "validation" ? validated : what === "calibration" ? single && calibrated.length : ["roads", "transit"].includes(what) ? onNetwork.includes(what) : what === "gains" ? possible("gains") && here.length : true)];
  const noneToPart = possible("parts") && view && !view.panels.some(canPart);  // a project with totals alone has no other way to what each change did to them
  if (noneToPart) ofAll.push(["parts", TABS.parts]);
  const onWhole = look === "roads" ? state.what === "transit" || !onNetwork.includes("roads") ? "transit" : "roads" : !ofOne || parts && noneToPart ? look : look === "chose" && !state.open ? "overview" : "";
  const openWhole = (what) => {
    setListed(false);
    const net = ["roads", "transit"].includes(what), change = net && (changes[what] ? changes[what].run : here.find((n) => bothCarry(what, n)));
    // the map opens on what the row says, the change of the whole day; and where none has a change, on a run that has it
    const of = change || (net && !carries(what).includes(state.base) ? carries(what)[0] : "");
    go({ open: "", row: "", by: "", on: "", pick: "", at: "", area: "", live: "", who: "", of, look: net ? "roads" : what === "overview" ? chose : what, what: what === "transit" ? what : "", see: change ? "change" : "", time: net ? "all" : "" });
  };
  const clear = () => { focusNow(document.querySelector(".cwho-head select")); go({ filters: {} }); };
  const mend = (table) => { const { [table]: _, ...filters } = state.filters; go({ filters }); };
  const report = () => { const pair = beside(runs, calibrated[0]); go({ ...pair, look: "" }); };

  const took = (name) => { const s = (folder(name) || {}).seconds; return s ? fmtSeconds(s) : ""; };
  const split = async (all) => { await api("run", { split: { run: apartRun, base: state.base, again: all } }); readAgain(); };
  const nameParts = async (scenario, named) => { if (await edits.post({ op: "name_parts", column: `scenario/${scenario}`, parts: named })) setRenamed((n) => n + 1); };

  const banded = view && state.open ? view.panels.find((p) => p.name === state.open) : null;  // the one that is open, which may be shown by distance
  const setBands = (three) => { const { [state.open]: _, ...bands } = state.bands; go({ bands: three ? { ...bands, [state.open]: three } : bands, row: "" }); };
  const decisions = view && ready && view.panels.length && !wrong.length ? view.panels : null;
  // the one that is open; an address that names none has the first that can be shown so, which the answer says
  const current = !ofOne ? "" : could ? decision || (found.view ? found.view.panel : "") : map ? state.open || (where.view ? where.view.panel : "") : parts ? partsOpen(did.view, state) : shadow ? priced : state.open;
  const tabs = Object.keys(TABS).filter((id) => id === look || tabsOf(current).includes(id));  // the one that is open too, which says why it can't be shown
  const warned = counts && told ? Object.entries(told.warned).filter(([name]) => fresh || ticked.includes(name)) : [];
  const numbers = view && counts && ready && !failed && !wrong.length;
  const changed = {};  // a segment -> the runs that change something for these people alone
  for (const name of ticked) for (const group of (run(name) || {}).groups || []) (changed[group] = changed[group] || []).push(name);
  return html`<div class="cols compare">
    <aside class=${`rail folds${listed ? " shown" : ""}`} aria-label="Runs and choice models">
      <${Fold} name="Runs and choice models" at=${ticked.join(", ")} shown=${listed} show=${setListed} />
      <${Runs} runs=${runs} saved=${saved} ticked=${ticked} state=${state} view=${fresh ? view : null} columns=${columns} gone=${gone} toggle=${toggle} only=${only} rebase=${rebase} each=${Object.keys(own).length > 0}
        anyway=${(name) => go({ anyway: [...state.anyway, name] })} />
      ${ofAll.length ? html`<${WholeRun} rows=${ofAll} current=${onWhole} changes=${changes} compared=${onNetwork.filter((what) => here.some((n) => bothCarry(what, n)))} go=${openWhole} />` : null}
      ${decisions ? html`<${Decisions} panels=${decisions} columns=${columns} rank=${rank} order=${state.order} current=${current} open=${open} faded=${!fresh} summary=${summary} />` : null}
      ${besideActivitysim}
    </aside>
    <main class="main" aria-busy=${wait}>
      ${there ? html`<div class="rtop">
          <${Title} state=${state} names=${(look === "chose" || gains) && fresh && !wrong.length ? [...new Set(columns.map((c) => c.run))] : here} segment=${counts ? segment : null} own=${own} runs=${runs} base=${run(state.base)}>
            ${look === "validation" ? html`<button class="btn" onClick=${validation}>Change the data</button>`
              : single && calibrated.length ? html`<button class="btn" onClick=${() => calibrate(((views[single] || {}).calibration || {}).name || single)}>Calibrate again</button>` : null}<//>
          ${single ? html`<${Facts} row=${folder(single)} more=${look === "validation" && compared.found && compared.found.when ? `compared ${compared.found.when.slice(0, 16).replace("T", " ")}` : ""} />` : null}
          ${Object.entries(toTick(runs, state)).map(([name, its]) => html`<p class="rsince" key=${name}>${and(its.map((n) => html`<span class="mono">${n}</span>`))} ${its.length === 1 ? "starts" : "start"} from <span class="mono">${name}</span>. <button class="link" onClick=${() => { focusNow(boxOf(name)); toggle(name); }}>Tick it too</button> to see what ${its.length === 1 ? "this one changes" : "they change"} there.</p>`)}
          ${shadow ? null : html`<${Found} names=${read} views=${views} open=${openStep} />`}
          ${look === "how" ? null : html`<${Since} names=${ticked} views=${views} see=${() => go({ look: "how" })} />`}</div>` : null}
      ${state.none ? html`<section class="ccard cstate"><h2>No run is ticked</h2><p class="mut">Tick a run in the list to see its results, or several to compare them.</p></section>`
        : gone.includes(state.base) ? html`<section class="ccard cstate"><h2>${state.base} is gone</h2><p class="mut">There is no saved run of this name any more. Pick another in the list.</p></section>`
        : ready || there ? null : runs.length ? html`<${NoBase} />` : noRuns}
      ${look === "how" && there ? html`<${HowItRan} names=${ticked} studies=${ticked.filter(isStudy)} views=${views} size=${(n) => (folder(n) || {}).mb} slot=${(n) => n === state.base ? -1 : state.places.indexOf(n)} open=${openStep} toRun=${toRun} seeTimes=${seeTimes} carryOn=${(n) => (folder(n) || {}).places ? () => carryOn(n) : null} />` : null}
      ${look === "roads" ? html`<${OnRoads} base=${baseOf(onRoads)} first=${state.base} others=${networked} run=${onRoads} asks=${state} found=${roads} go=${go} slot=${(n) => state.places.indexOf(n)} anyway=${state.anyway.includes(onRoads)} />` : null}
      ${look === "validation" ? html`<${Validation} key=${single} found=${compared.found} maps=${state.maps} measure=${state.measure} go=${go} at=${(name) => visit(writeHash({ ...state, measure: name }), true)} again=${() => { compared.again(); readAgain(); }} />` : null}
      ${look === "calibration" ? html`<${Report} names=${calibrated} views=${views} open=${openStep} accepted=${accepted} compare=${single && beside(runs, single) ? report : null} />` : null}
      ${warned.length ? html`<div class=${fresh ? "cwarned" : "cwarned cdim"} inert=${!fresh} role="note">${warned.map(([name, why]) => html`<p key=${name}><span class="mono">${name}</span>${state.anyway.includes(name) ? " is shown all the same. " : ": "}${coded(sentence(why, names))}
        ${name === state.base ? null : html` <button class="link" onClick=${() => { focusNow(boxOf(name)); go({ places: take(state.places, name) }); }} aria-label=${`Leave ${name} out`}>Leave it out</button>`}</p>`)}</div>` : null}
      ${view && counts && ready ? html`<${Who} run=${state.base} made=${(run(state.base) || {}).ended} levels=${view.levels} columns=${columns} filters=${state.filters} segments=${view.segments} changed=${changed} fresh=${fresh} wrong=${fresh ? view.wrong : {}}
        setFilters=${(filters) => { setSaving(false); go({ filters }); }} saving=${saving} setSaving=${setSaving} onSaved=${() => { setSaving(false); setAgain((n) => n + 1); }} short=${onWhole !== "overview"} />` : null}
      ${ofOne && ready && view && !onWhole ? html`<${Tabs} tabs=${tabs} look=${look} without=${withoutTabs(current)} go=${(to) => go({ look: to === "chose" ? chose : to, open: current, row: "" })} />` : null}
      ${shadow && ready && !view && !failed ? html`<${Waiting} />` : shadow && ready && priced ? html`<${Shadow} found=${prices} slot=${(n) => n === state.base ? -1 : state.places.indexOf(n)} some=${some} />`
        : shadow && ready && answer ? html`<section class="ccard cstate"><h2>No shadow prices</h2><p class="mut">None of these runs has a model with shadow pricing.</p></section>` : null}
      ${shadow && there ? html`<${Found} names=${read} views=${views} open=${openStep} />` : null}
      ${look === "chose" && ready && view && (banded && banded.cut || state.bands[state.open]) ? html`<${Bands} key=${state.open} unit=${banded && banded.bins ? banded.bins.unit : ""} now=${state.bands[state.open] || null} set=${setBands} />` : null}
      ${look === "chose" && fresh && !banded && state.bands[state.open] && view.left_out[state.open] ? html`<section class="ccard cstate"><h2 class="mono">${state.open}</h2><p>These bands can't be worked out: ${view.left_out[state.open]}.</p></section>` : null}
      ${(look === "chose" || gains && !state.on) && (fresh || wait) ? html`<${Same} state=${state} more=${gains ? ` --benefits${state.by ? ` --by ${state.by}` : ""}` : ""} view=${told} fresh=${fresh} segment=${segment} columns=${columns} here=${here} own=${own} some=${some} question=${key} wrong=${wrong.length > 0} askSave=${() => setSaving(true)} />` : null}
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
        <${Numbers} view=${view} ask=${{ base: state.base, own, runs: here, filters: state.filters, anyway: state.anyway, bands: state.bands, made }} groups=${groups} columns=${columns} rank=${rank} base=${shortBase} state=${state} go=${go} open=${open} charts=${charts} runs=${runs} clear=${clear} summary=${summary} />
        ${columns.length && !state.open ? html`<${Beside} key=${state.base} baseOf=${baseOf} made=${made} columns=${columns} anyway=${state.anyway} filtered=${some} />` : null}
        ${state.open ? null : html`<${Written} names=${ticked.filter((n) => !isStudy(n))} views=${views} filtered=${some} />`}</div>`}
    </main>
    <${Tip} />
  </div>`;
}

// what is beside what. names: the runs that are; segment: the name of the filters
function Title({ state, names, segment, own, runs, base, children }) {
  const whose = !names.length ? called(base) || state.base : base && base.study && names.join() === base.study ? base.study : "";  // a study with no other
  const pairs = Object.fromEntries(names.map((n) => [n, own[n] || state.base])), each = Object.keys(own).length > 0;  // some have a base of their own
  const those = each ? both([...new Set(Object.values(pairs))]) : called(base) || state.base;
  return html`<header class="ctitle">
    <div><h1>${whose ? whose : html`${names.length < 3 ? names.join(" and ") : `${names.length} runs`}${each && eachItsOwn(runs, pairs) ? html`<span>, each beside the one it starts from</span>` : html` <span>beside</span> ${those}`}`}${segment ? html` <span>for</span> ${segment}` : null}</h1></div>
    ${children}
  </header>`;
}

// The command that prints the numbers below it, and the button that writes them. view: the last answer; more: what the command says after that of the
// view; fresh: it is the answer to this question; segment: the name of the filters
function Same({ state, more, view, fresh, segment, columns, here, own, some, question, wrong, askSave }) {
  const [copied, setCopied] = useState(false);
  const [saved, setSaved] = useState(null);
  const now = useRef(null);
  now.current = question;
  useEffect(() => { setSaved(null); setCopied(false); }, [question]);  // it stays while the same tables are shown
  if (!here.length) return null;
  const unnamed = view && some && !segment && !wrong;
  // its row is there from the start: with "…" where no command was before, and not at all where no run could be put beside the base
  const hoped = here.some((n) => !view || !(view.refused[n] || view.cannot[n]));
  const printed = view && view.command && (more ? view.command.split("\n").map((line) => line.replace(" --models", "") + more).join("\n") : view.command);
  const command = fresh ? printed : hoped ? columns.length && printed || "…" : "";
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
  return html`<div class="ctell">
    <div>${unnamed ? html`<p class="sm cwarn">These filters have no name yet. <button class="link" onClick=${askSave}>Save these filters as a segment</button> to use them on the command line.</p>`
        : command ? html`<p class=${`mut sm ccommand${fresh ? "" : " cdim"}`} inert=${!fresh}><span>The same numbers on the command line: <span class="mono">${command.split("\n").map((line, i) => html`${i ? html`<br />` : null}${line.split(" ").map((w) => w.startsWith("--") ? html`<span class="cflag">${w}</span> ` : `${w} `)}`)}</span></span>
          <button class="link sm" onClick=${copy}>${copied ? "Copied" : "Copy"}</button></p>` : null}
      ${!more && Object.keys(state.bands).length && command ? html`<p class="mut csmall">The command and Save these tables keep the standard distance bands.</p>` : null}
      ${saved ? html`<p class=${`sm ${saved.bad ? "error" : "csaved"}`} role="status">${saved.text}</p>` : null}</div>
    ${more ? null : html`<button class="btn" disabled=${!fresh || !columns.length || unnamed || wrong} title=${unnamed ? "Save the filters as a segment first" : null} onClick=${save}>Save these tables</button>`}
  </div>`;
}

// how the choice model or summary that is picked is looked at; tabs: the looks that can show it; without: [the name of one that can't, why]
function Tabs({ tabs, look, without, go }) {
  return html`<nav class="vtabs rlooks" aria-label="How to look at it">${tabs.map((id) =>
    html`<button class="sht" key=${id} aria-current=${look === id ? "true" : "false"} onClick=${() => { if (look !== id) go(id); }}>${TABS[id]}</button>`)}
    ${without.map(([name, why]) => html`<span class="mut csmall" key=${name}>No ${name}: ${why}.</span>`)}</nav>`;
}

// names: the calibrations among the runs that are ticked
function Report({ names, views, open, compare, accepted }) {
  const [pick, setPick] = useState("");
  const name = names.includes(pick) ? pick : names[0];
  const v = views[name];
  return html`${names.length > 1 ? html`<div class="cviews" role="group" aria-label="Which run">${names.map((n) => html`<button class="mono" aria-pressed=${n === name} onClick=${() => setPick(n)}>${n}</button>`)}</div>` : null}
    ${!v ? html`<p class="mut">Reading the report…</p>` : v.failed ? html`<p class="error">${v.failed}</p>` : v.calibration ? html`<${Calibration} key=${name} c=${v.calibration} open=${open} compare=${compare} accepted=${accepted} />` : null}`;
}
