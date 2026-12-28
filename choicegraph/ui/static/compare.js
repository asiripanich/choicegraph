// The Compare screen: saved runs beside a base, for everyone or for one part of the population. The runs and the decisions
// are on the left; the filters (compare-filters.js), the headline figures and a panel for each decision
// (compare-panels.js) on the right. What is asked stands in the address, so a reload and the back button show the same.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, first, Fold, plural, soft, stageName } from "./common.js";
import { Which } from "./compare-asked.js";
import { Could, couldDecide, useCould } from "./compare-could.js";
import { Who } from "./compare-filters.js";
import { mapDecide, OnMap, useWhere } from "./compare-map.js";
import { drawnWords, largest, Mark, rankOf, whole } from "./compare-numbers.js";
import { Uncertain } from "./compare-spread.js";
import { byChange, Heads, Legend, Panel, Tip } from "./compare-panels.js";
import { bases, called, calledShort, put, readHash, start, take, VIEWS, withSlots, writeHash } from "./compare-state.js";
import { Table } from "./runs.js";

const PAGE = Math.random().toString(36).slice(2);  // this page, so that the server can drop its older questions
let asked = 0;  // the questions so far, which goes on when the screen is left and opened again

// ---------------------------------------------------------------------- the screen
// visit(address, replace): opens an address of the page; replace: in place of the one that is open
export function CompareScreen({ hash, visit, signature }) {
  const state = readHash(hash);
  const [runs, setRuns] = useState(null);
  const [answer, setAnswer] = useState(null);  // {key, view}: the last answer, and the question it is to
  const [error, setError] = useState(null);  // {key, text}
  const [again, setAgain] = useState(0);  // a question asked again, after a segment was saved
  const [saving, setSaving] = useState(false);
  const [listed, setListed] = useState(false);  // on a phone the runs and the decisions are folded away until they are asked for
  const charts = useRef(null);  // where the charts start, above the bar that stays in view
  const was = useRef(null);  // the decision that was open before; null until the first answer is drawn
  const go = (what) => visit(writeHash({ ...state, ...what }));
  const list = () => api("dashboard/runs").then((d) => setRuns(d.runs), (e) => { setRuns((r) => r || []); setError({ key: null, text: String(e.message || e) }); });

  const shown = useRef([]);  // the runs that are asked for
  useEffect(() => {  // the runs, and again when the person comes back to the page
    list();
    const on = () => { if (!document.hidden) list(); };
    // and every 4 seconds, as the Results screen does. A run that is being made again is in no list until it has finished:
    // till then what is shown of it stays
    const later = (runs) => (old) => old && (JSON.stringify(old) === JSON.stringify(runs) || shown.current.some((n) => nameIn(old, n) && !nameIn(runs, n))) ? old : runs;
    const timer = setInterval(() => { if (!document.hidden) api("dashboard/runs").then((d) => setRuns(later(d.runs)), () => {}); }, 4000);
    document.addEventListener("visibilitychange", on);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", on); };
  }, []);
  useEffect(() => {  // the first time there is nothing in the address: show what is most likely wanted
    if (runs && runs.length && !state.base && bases(runs).length) visit(writeHash({ ...state, ...start(runs) }), true);
  }, [runs, hash]);

  const known = new Set((runs || []).map((r) => r.name));
  const picked = state.places.filter((r) => r && r !== state.base);
  const here = picked.filter((r) => known.has(r));
  const gone = runs ? [state.base, ...picked].filter((r) => r && !known.has(r)) : [];
  const ready = runs && known.has(state.base);
  shown.current = [state.base, ...picked];
  // when each was made: one made again under its name has other numbers
  const made = (runs || []).filter((r) => shown.current.includes(r.name)).map((r) => `${r.name} ${r.ended} ${r.about}`).join("|");
  const key = JSON.stringify([state.base, here, made, state.filters, state.anyway]);
  useEffect(() => {  // the last click wins: an answer to an older question is dropped here, or not worked out at all
    if (!ready) return;
    const n = ++asked;
    const q = new URLSearchParams({ base: state.base, runs: here.join(","), filters: JSON.stringify(state.filters), anyway: state.anyway.join(","), page: PAGE, asked: n });
    api(`dashboard?${q}`).then((view) => {
      if (n !== asked || view.superseded) return;
      setAnswer({ key, view });
      setError(null);
    }, (e) => {
      if (n !== asked) return;
      setError({ key, text: String(e.message || e) });
      list();  // a run may be gone since
    });
  }, [ready, key, again, signature]);

  // what they could choose, or where it is, of one run: once the filters are known to be right
  const right = ready && !!answer && answer.key === key && !Object.keys(answer.view.wrong).length;
  const lookedAt = here.includes(state.of) ? state.of : state.base;
  const decision = !!answer && answer.view.panels.some((p) => p.name === state.open && p.step === null) ? "" : state.open;  // a summary has no choosers
  const could = useCould({ on: state.show === "could" && right, page: PAGE, run: lookedAt, made, panel: decision, filters: state.filters, by: state.by, likely: state.likely });
  const mapped = answer ? answer.view.columns.filter((c) => c.kind !== "study").map((c) => c.name) : here;  // the runs of a study keep no tables
  const onMap = mapped.includes(state.of) ? state.of : mapped[0] || "";
  const where = useWhere({ on: state.show === "map" && right, page: PAGE, base: state.base, runs: here, run: onMap, made, panel: state.open, filters: state.filters, anyway: state.anyway, asks: state });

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
    if (before !== null && document.activeElement === document.body) focusOn(state.open ? bar.querySelector(".cevery") : closed && closed.querySelector(".cpanel-head button"));
  }, [state.open, drawn]);

  if (!runs) return html`<div class="cols compare"><main class="main" aria-busy="true"><p class="mut">Looking for saved runs…</p></main></div>`;
  if (!runs.length) return html`<div class="cols compare"><main class="main"><${NoRuns} error=${error} /></main></div>`;

  const fresh = !!answer && answer.key === key;
  const failed = error && (error.key === key || error.key === null) ? error.text : null;
  const view = answer && answer.view;
  const columns = view ? withSlots(view.columns, state.places) : [];
  const taken = new Set(columns.filter((c) => c.name !== c.run && state.places.includes(c.run)).map((c) => c.slot));  // by a study's scenarios
  const rank = rankOf(columns);
  const run = (name) => runs.find((r) => r.name === name);
  const shortBase = calledShort(run(state.base)) || state.base;
  const toggle = (name) => go(state.places.includes(name) ? { places: take(state.places, name) } : { places: put(state.places, name, taken) });
  const rebase = (name) => {  // the base goes where the new one was picked, so that the two change places
    const places = take(state.places, name);
    go({ base: name, places: state.places.includes(name) && known.has(state.base) ? put(places, state.base, taken) : places, open: state.open });
  };
  // another decision is of other people, who may have no such groups
  const open = (name) => { setListed(false); go({ open: name, row: "", ...(state.show ? { by: "", pick: "", at: "" } : {}) }); };
  const decisions = !view ? [] : state.show === "could" ? couldDecide(view.panels, could.view) : state.show === "map" ? mapDecide(view.panels, where.view) : view.panels;
  const its = state.show === "could" ? could.view : state.show === "map" ? where.view : null;  // which names the decision that it shows when nobody picked one
  const some = Object.keys(state.filters).length > 0;
  const wrong = fresh ? Object.entries(view.wrong) : [];
  const clear = () => { focusOn(document.querySelector(".cwho-head select")); go({ filters: {} }); };
  const wait = !fresh && !failed && ready;
  return html`<div class="cols compare">
    <aside class=${`rail folds${listed ? " shown" : ""}`} aria-label="Runs and decisions">
      <${Fold} name="Runs and decisions" at=${[state.base, ...state.places].filter(Boolean).join(", ")} shown=${listed} show=${setListed} />
      <${Runs} runs=${runs} state=${state} view=${fresh ? view : null} columns=${columns} gone=${gone} toggle=${toggle} rebase=${rebase}
        anyway=${(name) => go({ anyway: [...state.anyway, name] })} drop=${(name) => go({ places: take(state.places, name) })} />
      ${view && view.panels.length && !wrong.length ? html`<${Decisions} panels=${decisions} columns=${state.show ? [] : columns} rank=${rank} order=${state.order} current=${state.show ? (state.show === "could" ? decision : state.open) || (its ? its.panel : "") : state.open} open=${open} faded=${!fresh} />` : null}
    </aside>
    <main class="main" aria-busy=${wait}>
      <${Which} show=${state.show} go=${go} />
      ${state.show === "map" ? html`<header class="ctitle"><div><h1>${onMap ? html`Where ${onMap} <span>differs from</span> ${called(run(state.base)) || state.base}` : html`${called(run(state.base)) || state.base} <span>on a map</span>`}${view && fresh && view.segment ? html` <span>for</span> ${view.segment}` : null}</h1></div></header>`
        : state.show === "could" ? html`<header class="ctitle"><div><h1>What people could choose <span>in</span> ${called(run(lookedAt)) || lookedAt}${view && fresh && view.segment ? html` <span>for</span> ${view.segment}` : null}</h1></div></header>` : html`<${Title} state=${state} view=${fresh ? view : null} columns=${columns} here=${here} some=${some} question=${key} base=${run(state.base)} wrong=${wrong.length > 0} askSave=${() => setSaving(true)} />`}
      ${fresh && Object.keys(view.warned).length ? html`<div class="cwarned" role="note">${Object.entries(view.warned).map(([name, why]) => html`<p key=${name}><span class="mono">${name}</span>${state.anyway.includes(name) ? " is shown all the same. " : ": "}${ticked(sentence(why, [...known]))}
        ${name === state.base ? null : html` <button class="link" onClick=${() => { focusOn(boxOf(name)); go({ places: take(state.places, name) }); }} aria-label=${`Leave ${name} out`}>Leave it out</button>`}</p>`)}</div>` : null}
      ${view && ready ? html`<${Who} run=${state.base} made=${(run(state.base) || {}).ended} levels=${view.levels} columns=${columns} filters=${state.filters} segments=${view.segments} fresh=${fresh} wrong=${fresh ? view.wrong : {}}
        setFilters=${(filters) => { setSaving(false); go({ filters }); }} saving=${saving} setSaving=${setSaving} onSaved=${() => { setSaving(false); setAgain((n) => n + 1); }} short=${state.show === "map"} />` : null}
      ${!ready ? !bases(runs).length ? html`<${NoBase} />` : state.base ? html`<section class="ccard cstate"><h2>${state.base} is gone</h2><p class="mut">There is no saved run of this name any more. Pick another base on the left.</p></section>` : null : null}
      ${failed ? html`<section class="ccard cstate" role="alert"><h2>This can't be worked out</h2><p class="error">${sentence(failed, [...known])}</p>
        <div class="row-gap">${some ? html`<button class="btn" onClick=${clear}>Clear filters</button>` : null}<button class="btn" onClick=${() => { setError(null); setAgain((n) => n + 1); }}>Try again</button></div></section>` : null}
      ${wait ? html`<${Waiting} first=${!view} />` : null}
      ${wrong.length ? html`<${Wrong} wrong=${wrong} levels=${view.levels} filters=${state.filters} drop=${(table) => { const next = { ...state.filters }; delete next[table]; go({ filters: next }); }} />` : null}
      ${view && !failed && ready && !wrong.length && state.show === "map" ? html`<${OnMap} base=${state.base} runs=${mapped} run=${onMap} asks=${state} found=${where} panels=${view.panels} go=${go} some=${some} clear=${clear} />`
        : view && !failed && ready && !wrong.length && state.show === "could" ? html`<${Could} runs=${[state.base, ...here]} run=${lookedAt} asks=${state} found=${could} go=${go} some=${some} clear=${clear} />`
        : view && !failed && ready && !wrong.length ? html`<div class=${fresh ? "cresult" : "cresult cdim"} inert=${!fresh}>
        <${Results} view=${view} ask=${{ base: state.base, runs: here, filters: state.filters, anyway: state.anyway, made }} columns=${columns} rank=${rank} base=${shortBase} state=${state} go=${go} open=${open} charts=${charts} runs=${runs} clear=${clear} />
        ${columns.length ? html`<${Beside} key=${state.base} base=${state.base} made=${made} columns=${columns} anyway=${state.anyway} filtered=${some} />` : null}</div>` : null}
    </main>
    <${Tip} />
  </div>`;
}

const nameIn = (runs, name) => runs.some((r) => r.name === name);

// where the keyboard goes on when the button that was pressed goes away
const focusOn = (what) => { if (what) what.focus({ preventScroll: true }); };
const boxOf = (name) => [...document.querySelectorAll(".crun input")].find((x) => x.value === name);

// what the server says, as a sentence; the name of a run or of a file at its start stays as it is
const sentence = (text, names = []) => {
  const t = text.trim();
  const named = /^\S+[/._]\w/.test(t) || names.some((n) => t.startsWith(n) && !/\w/.test(t[n.length] || " "));
  return (named ? t : first(t)) + (/[.!?]$/.test(t) ? "" : ".");
};

// a sentence with its `commands` set as such
const ticked = (text) => text.split("`").map((part, i) => i % 2 ? html`<span class="mono">${part}</span>` : part);

// ---------------------------------------------------------------------- what is beside what, and the command that prints it
function Title({ state, view, columns, here, some, question, base, wrong, askSave }) {
  const [copied, setCopied] = useState(false);
  const [saved, setSaved] = useState(null);
  const now = useRef(null);
  now.current = question;
  const names = view && !wrong ? [...new Set(columns.map((c) => c.run))] : here;
  useEffect(() => { setSaved(null); setCopied(false); }, [question]);  // it stays while the same tables are shown
  const copy = async () => {
    try { await navigator.clipboard.writeText(view.command); setCopied(true); } catch (e) { setCopied(false); }
  };
  const save = async () => {
    const say = (what) => { if (now.current === question) setSaved(what); };  // other tables may be shown by the time it is done
    setSaved({ text: "Saving…" });
    try {
      const out = await api("dashboard/save", { base: state.base, runs: [...new Set(columns.map((c) => c.run))], segment: view.segment, anyway: state.anyway });
      say({ text: `Saved to ${out.saved.join(", ")}` });
    } catch (e) { say({ text: String(e.message || e), bad: true }); }
  };
  const unnamed = view && some && !view.segment && !wrong;
  return html`<header class="ctitle">
    <div><h1>${!names.length ? html`${called(base) || state.base} <span>on its own</span>` : html`${names.length < 3 ? names.join(" and ") : `${names.length} runs`} <span>beside</span> ${called(base) || state.base}`}${view && view.segment ? html` <span>for</span> ${view.segment}` : null}</h1>
      ${unnamed ? html`<p class="sm cwarn">These filters have no name yet. <button class="link" onClick=${askSave}>Save these filters as a segment</button> to use them on the command line.</p>`
        : view && view.command ? html`<p class="mut sm ccommand"><span>The same numbers on the command line: <span class="mono">${view.command.split(" ").map((w) => w.startsWith("--") ? html`<span class="cflag">${w}</span> ` : `${w} `)}</span></span>
          <button class="link sm" onClick=${copy}>${copied ? "Copied" : "Copy"}</button></p>` : null}
      ${saved ? html`<p class=${`sm ${saved.bad ? "error" : "csaved"}`} role="status">${saved.text}</p>` : null}</div>
    <button class="btn" disabled=${!view || !columns.length || unnamed || wrong} title=${unnamed ? "Save the filters as a segment first" : null} onClick=${save}>Save these tables</button>
  </header>`;
}

// ---------------------------------------------------------------------- the runs, on the left
function Runs({ runs, state, view, columns, gone, toggle, rebase, anyway, drop }) {
  const slot = (name) => { const c = columns.find((x) => x.name === name); return state.places.includes(name) ? state.places.indexOf(name) : c ? c.slot : null; };
  const names = runs.map((r) => r.name);
  const why = (of, name) => view && view[of] && view[of][name];
  return html`<section class="cruns" aria-label="Runs">
    <h2>Runs</h2>
    <label class="cbase-pick"><span>Compared with</span><select class="mono" value=${state.base} onChange=${(e) => rebase(e.target.value)}>
      ${gone.includes(state.base) ? html`<option value=${state.base}>${state.base} (gone)</option>` : null}
      ${runs.filter((r) => r.kind !== "study").map((r) => html`<option value=${r.name}>${called(r)}</option>`)}</select></label>
    ${runs.some((r) => r.name !== state.base && !r.study) ? html`<div class="crunlist">${runs.filter((r) => r.name !== state.base && !r.study).map((r) => {
      const on = state.places.includes(r.name);
      const all = on ? columns.filter((c) => c.run === r.name) : [];
      const parts = all.some((c) => !c.own && c.kind === "study") ? all : [];  // of a study: the project as it is, and its scenarios
      return html`<div key=${r.name}><label class="crun"><input type="checkbox" value=${r.name} checked=${on} onChange=${() => toggle(r.name)} />
          ${on && !parts.length ? html`<${Mark} slot=${slot(r.name)} />` : html`<span class="cmark"></span>`}<span><span class="mono">${soft(r.name)}</span><br /><span class="mut csmall">${r.kind === "study" ? "a study: " : ""}${r.about}</span></span></label>
        ${parts.map((c) => html`<p class="cpart"><${Mark} slot=${c.slot} />${c.own ? "the project as it is" : html`<span class="mono">${soft(c.scenario)}</span>`}</p>`)}
        ${on && why("refused", r.name) ? html`<div class="crefused" role="note"><p>${ticked(sentence(why("refused", r.name), names))}</p><button class="btn" onClick=${() => { focusOn(boxOf(r.name)); anyway(r.name); }}>Compare anyway</button></div>` : null}
        ${on && why("cannot", r.name) ? html`<div class="ccannot" role="note"><p>${ticked(sentence(why("cannot", r.name), names))}</p></div>` : null}</div>`;
    })}</div>` : null}
    ${gone.filter((n) => n !== state.base).map((n) => html`<div class="ccannot" role="note"><p><span class="mono">${n}</span> is gone: there is no saved run of this name any more.</p><button class="btn" onClick=${() => { focusOn(document.querySelector(".cbase-pick select")); drop(n); }}>Take it off the list</button></div>`)}
  </section>`;
}

function Decisions({ panels, columns, rank, order, current, open, faded }) {
  const zones = panels.filter((p) => p.by_zone);
  const plain = panels.filter((p) => !p.by_zone);
  const place = new Map(plain.map((p, i) => [p, i + 1]));
  const sorted = order === "moved" && columns.length > 0;
  const stages = sorted ? [{ title: rank.title, items: byChange(plain, rank) }] : [];
  if (!sorted) for (const p of plain) {
    const title = p.step === null ? "Summaries" : stageName(p.stage);
    const last = stages[stages.length - 1];
    if (last && last.title === title) last.items.push(p); else stages.push({ title, items: [p] });
  }
  const says_ = sorted ? "The biggest first" : "In run order";
  const any = columns.length > 0 && panels.some((p) => largest(p, rank));
  // the tables that changed though no change in them is named here: each says why itself, but for a change that is too small to say
  const changed = panels.filter((p) => rank.of.some((c) => (p.biggest[c.name] || {}).change));
  const unnamed = !changed.length ? "None of these changed." : changed.every((p) => p.few) ? "Only tables of fewer than 500 rows changed."
    : changed.every((p) => p.few || p.by_zone) ? "Only tables by zone, or of fewer than 500 rows, changed." : "No change is large enough to name.";
  const study = rank.of.length > 0 && rank.of.every((c) => c.kind === "study");
  const says = !columns.length ? "In run order. A click opens one."
    : rank.own ? `${says_}, each with the farthest that the study's inputs move it.`
    : !rank.ranged ? any ? `${says_}, each with its largest change. A hollow mark could be chance.` : `In run order. ${unnamed}`
    : study ? any ? `${says_}, each with its largest change that goes ${drawnWords(rank.of[0]).same}.` : "In run order. No change goes the same way in every draw."
    : any ? `${says_}, each with its largest clear change.` : "In run order. No change is clear yet.";
  const item = (p) => {
    const big = columns.length ? largest(p, rank) : null;
    return html`<button key=${p.name} class="step" aria-current=${p.name === current ? "true" : "false"} disabled=${!!p.cannot} title=${p.cannot ? `${p.name}: ${p.cannot}` : big ? `${big.column.label}: ${big.label}, ${big.text}` : null} onClick=${() => open(p.name)}>
      <span class="sn">${place.get(p)}</span><span class="cstep">${soft(p.name)}</span>${big ? html`<${Mark} slot=${big.column.slot} size=${9} hollow=${!big.clear} /><span class="cnum">${big.text}</span>` : null}</button>`;
  };
  return html`<nav class=${`cdecisions${faded ? " cdim" : ""}`} aria-label="Decisions">
    <h2>Decisions</h2>
    <p class="mut csmall">${says}</p>
    ${stages.map((s) => html`<div class="stage">${s.title}</div>${s.items.map(item)}`)}
    ${zones.length ? html`<details class="czones" open=${zones.some((p) => p.name === current)}><summary class="stage">Tables by zone (${zones.length})</summary>${zones.map(item)}</details>` : null}
  </nav>`;
}

// ---------------------------------------------------------------------- the numbers
function Results({ view, ask, columns, rank, base, state, go, open, charts, runs, clear }) {
  const alone = !columns.length;
  const top = view.levels.find((l) => !l.parent);
  const nobody = view.levels.length > 0 && view.levels.every((l) => l.kept === 0) || top && top.kept === 0;
  const refused = Object.keys(view.refused).length + Object.keys(view.cannot).length;
  if (nobody) return html`<section class="ccard cstate"><h2>Nobody is left</h2><p class="mut">No row of ${base} passes all these filters. Take one away, or start again.</p>
    <button class="btn strong" onClick=${clear}>Clear filters</button></section>`;
  const shows = alone && state.view === "change" ? "values" : state.view;
  const one = state.open ? view.panels.find((p) => p.name === state.open) : null;
  const plain = view.panels.filter((p) => !p.by_zone);
  const zones = view.panels.filter((p) => p.by_zone);
  const panels = one ? [one] : state.order === "moved" ? byChange(plain, rank) : plain;
  const panel = (p) => html`<${Panel} key=${p.name + (one ? "|open" : "")} panel=${p} columns=${columns} base=${base} view=${shows} open=${!!one} onOpen=${() => open(p.name)} ask=${ask} row=${state.row} onRow=${(row) => go({ row })} />`;
  const left = Object.entries(view.left_out);
  return html`${alone ? html`<section class="ccard cstate"><${Alone} base=${base} runs=${runs} refused=${refused} /></section>` : null}
    <${Uncertain} studies=${view.studies} columns=${columns} />
    <${Heads} heads=${view.heads} columns=${columns} base=${base} levels=${view.levels} />
    <div ref=${charts}></div>
    <div class="cbarrow">
      <div class="cviews" role="group" aria-label="What the charts show">${Object.entries(VIEWS).map(([k, name]) => html`<button aria-pressed=${shows === k} disabled=${alone && k === "change"} onClick=${() => go({ view: k })}>${name}</button>`)}</div>
      ${one ? html`<button class="btn cevery" onClick=${() => go({ open: "" })}>Every decision</button>` : html`<label class="mut sm">Order <select value=${state.order} disabled=${alone} onChange=${(e) => go({ order: e.target.value })}>
        <option value="run">Run order</option><option value="moved">${rank.title}</option></select></label>`}
      <${Legend} columns=${columns} base=${base} view=${shows} open=${!!one} />
    </div>
    <section class=${one ? "cpanels one" : "cpanels"} aria-label="Decisions">${panels.map(panel)}</section>
    ${!one && zones.length ? html`<${ByZone} zones=${zones} panel=${panel} />` : null}
    ${!one && left.length ? html`<p class="mut sm">Without a panel: ${left.map(([name, why], i) => html`${i ? "; " : ""}<span class="mono">${name}</span>, as ${why}`)}.</p>` : null}`;
}

// the tables with a row for each zone: too many rows, or too small, to say what moved
function ByZone({ zones, panel }) {
  const [open, setOpen] = useState(false);
  return html`<details class="ccard cbeside" open=${open} onToggle=${(e) => setOpen(e.currentTarget.open)}>
    <summary><h2>Tables by zone</h2><span class="mut sm">${zones.length} tables with a row for each zone, so they stand outside the order by change.</span></summary></details>
    ${open ? html`<section class="cpanels" aria-label="Tables by zone">${zones.map(panel)}</section>` : null}`;
}

// a filter that can't be read: it is mended at its own box, and one that has no box is taken off here
function Wrong({ wrong, levels, filters, drop }) {
  const lost = wrong.filter(([table]) => !levels.some((l) => l.table === table));
  return html`<section class="ccard cstate" role="alert"><h2>${wrong.length === 1 ? "One filter has a mistake" : `${wrong.length} filters have a mistake`}</h2>
    <p class="mut">${lost.length < wrong.length ? `What is wrong stands beside ${wrong.length === 1 ? "it" : "each"} above. Click a filter to mend it, or take it away with ×. Then the numbers come back.` : "The numbers come back when it is taken off."}</p>
    ${lost.map(([table, why]) => html`<p class="error" key=${table}><span class="mono">${table}: ${filters[table]}</span><br />${sentence(why)} <button class="btn" onClick=${() => drop(table)}>Take it off</button></p>`)}</section>`;
}

function Alone({ base, runs, refused }) {
  const others = runs.filter((r) => !r.study).length > 1;
  const [scenarios, setScenarios] = useState([]);
  useEffect(() => { if (!others) api("runs").then((d) => setScenarios(d.scenarios), () => {}); }, [others]);
  if (others) return html`<h2>${refused ? "No other run is shown" : "Pick a run to compare"}</h2>
    <p class="mut">${refused ? "The list of runs says why." : "Tick one or more in the list of runs. Each keeps its colour on every chart."} Below are ${base}'s own numbers.</p>`;
  return html`<h2>Only ${base} is here</h2>
    <p class="mut">To compare, make another run: ${scenarios.length ? html`the project has ${plural(scenarios.length, "scenario")} to run.` : html`put what changes in <span class="mono">scenarios/dearer.yaml</span> and run it.`}</p>
    <pre class="ccode">choicegraph run . --scenario ${scenarios[0] || "dearer"}</pre>
    <p class="mut">The Run screen does the same. Below are ${base}'s own numbers.</p>`;
}

function NoBase() {
  return html`<section class="ccard cstate"><h2>There is nothing to compare with</h2>
    <p class="mut">No run of the project as it is keeps its tables. Make a base run, here or on the Run screen:</p>
    <pre class="ccode">choicegraph run . --name base</pre></section>`;
}

function NoRuns({ error }) {
  return html`<section class="ccard cstate"><h2>No finished runs yet</h2>
    ${error ? html`<p class="error">${error.text}</p>` : null}
    <p class="mut">This screen puts saved runs beside each other. Make the first one here, or on the Run screen:</p>
    <pre class="ccode">choicegraph run . --name base</pre></section>`;
}

// while an answer is worked out: the first time, which run is being read
function Waiting({ first }) {
  const [now, setNow] = useState(null);
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const later = setTimeout(() => setSlow(true), 250);
    const timer = first && setInterval(() => api("dashboard/reading").then((d) => setNow(d.reading ? d : null), () => {}), 400);
    return () => { clearTimeout(later); clearInterval(timer); };
  }, []);
  if (!slow) return null;
  return html`<section class=${first ? "ccard cstate cwait" : "cwait quick"} role="status">
    <p>${first ? now ? html`Reading <span class="mono">${now.reading}</span>${now.of > 1 && now.at ? `, ${now.at} of ${now.of}` : ""}…` : "Working out the numbers…" : "Working out the new numbers…"}</p>
    ${first ? html`<p class="mut sm">A run is read whole the first time, which can take some seconds. After that a filter is quick.</p>` : null}
    <div class="ctrack" aria-hidden="true"><i class="going"></i></div>
  </section>`;
}

// ---------------------------------------------------------------------- what no filter reaches: roads, transit, trips in the matrices, time and memory
const TABLES = { roads: "Roads", transit: "Transit", trips: "Trips in the matrices", runs: "Time and memory" };

function Beside({ base, made, columns, anyway, filtered }) {
  const runs = [...new Set(columns.filter((c) => c.kind !== "study").map((c) => c.run))];
  const [open, setOpen] = useState(false);
  const [pick, setPick] = useState("");
  const [got, setGot] = useState({});  // run -> its tables, or {error}
  const run = runs.includes(pick) ? pick : runs[0];
  const forced = anyway.includes(run);
  const key = `${run}|${forced}|${made}`;
  useEffect(() => {
    if (!open || !run || got[key]) return;
    api(`dashboard/beside?base=${encodeURIComponent(base)}&run=${encodeURIComponent(run)}${forced ? "&anyway=1" : ""}`).then(
      (d) => setGot((g) => ({ ...g, [key]: d })), (e) => setGot((g) => ({ ...g, [key]: { error: String(e.message || e) } })));
  }, [open, key]);
  if (!runs.length) return null;
  const v = got[key];
  const out = v && v.left_out ? Object.entries(v.left_out).filter(([, n]) => n) : [];
  return html`<details class="ccard cbeside" open=${open} onToggle=${(e) => setOpen(e.currentTarget.open)}>
    <summary><h2>Roads, transit, time and memory</h2><span class="mut sm">For everyone. ${filtered ? "The filters above do not reach these." : "Filters do not reach these."}</span></summary>
    ${runs.length > 1 ? html`<div class="cviews" role="group" aria-label="Which run">${runs.map((r) => html`<button class="mono" aria-pressed=${r === run} onClick=${() => setPick(r)}>${r}</button>`)}</div>` : null}
    ${!open ? null : !v ? html`<p class="mut">Reading ${run} and ${base}. Adding up the trips in the matrices takes some seconds…</p>` : v.error || v.refused ? html`<p class="error">${sentence(v.error || v.refused, [run, base])}</p>` : html`
      ${v.edited ? html`<div class="fit plain">Edited between the two runs: ${v.edited}</div>` : null}
      ${v.told.length ? html`<div class="fit bad">${run} and ${base} were told different things, so not every change is the scenario's:<ul>${v.told.map((t) => html`<li>${t}</li>`)}</ul></div>` : null}
      ${out.length ? html`<div class="fit bad">Households that a run skipped are left out of both: ${out.map(([k, n]) => `${n} by ${k}`).join(", ")}.</div>` : null}
      ${Object.entries(v.tables).map(([k, t]) => html`<h3>${TABLES[k] || k}</h3>${t.total ? html`<${Table} t=${{ columns: Object.keys(t.total), rows: [Object.values(t.total)], height: 1 }} changes=${true} />
        <details class="ceach"><summary>Each of the ${whole(t.height)} matrices, by mode and period</summary><${Table} t=${t} changes=${true} /></details>` : html`<${Table} t=${t} changes=${true} />`}`)}`}
  </details>`;
}
