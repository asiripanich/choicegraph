// The other half of the Explain screen: every choice of one model of a saved run. One card sets those that took an option beside those that
// could have and did not; the other makes the choices again, with the same random draws, while a part of the utility counts for more or
// less. The slider asks nothing of the server, whose answer has every stop of it. What is picked stands in the address:
//
// #explain/RUN/model/MODEL/OPTION?part=PART&times=2&f.households=income < 50000      OPTION: its number in the choice log, or its name
import { html, useEffect, useState } from "./vendor/preact-htm.js";
import { first, kept } from "./common.js";
import { asks, useAnswer } from "./answer.js";
import { Working } from "./compare-asked.js";
import { Filters } from "./compare-filters.js";
import { rowsOf, whole } from "./compare-numbers.js";
import { ended } from "./day-timeline.js";

export const WHOLE = "model";  // what stands in the address where a household's number would
const AT = "explain.at";  // where the other half was left, for each: {household, model}

// ---------------------------------------------------------------------- the address
export function readWhole(run, model, option, query) {
  const p = new URLSearchParams(query || ""), filters = {};
  for (const [k, v] of p) if (k.startsWith("f.") && v.trim()) filters[k.slice(2)] = v;
  const times = Number(p.get("times"));
  return { screen: "explain", whole: true, run: run === "-" ? "" : run, model: model || "", option: option || "", filters, part: p.get("part") || "", times: p.get("times") && times >= 0 ? times : 2 };
}
export function wholeAddress({ run, model, option = "", filters = {}, part = "", times = 2 }) {
  const p = new URLSearchParams();
  if (part) p.set("part", part);
  if (times !== 2) p.set("times", times);
  for (const [t, e] of Object.entries(filters)) p.set(`f.${t}`, e);
  const said = p.toString();
  return ["explain", run || "-", WHOLE, model, model && String(option)].filter(Boolean).map(encodeURIComponent).join("/") + (said ? `?${said}` : "");
}

// ---------------------------------------------------------------------- one household, or a whole model
// Which half is open. place: of the half that is open; it comes back as it was left, where the run is still the same
export function Halves({ place, visit }) {
  const mine = place.whole ? "model" : "household";
  useEffect(() => { if (place.run) kept.set(AT, { ...kept.get(AT), [mine]: place }); }, [place]);
  const go = (half) => {
    if (half === mine) return;
    const was = (kept.get(AT) || {})[half];
    visit(was && was.run === place.run ? was : { run: place.run, whole: half === "model" });
  };
  return html`<div class="cviews wm-halves" role="group" aria-label="What to explain">
    <button aria-pressed=${mine === "household"} onClick=${() => go("household")}>One household</button>
    <button aria-pressed=${mine === "model"} onClick=${() => go("model")}>A whole model</button></div>`;
}

// ---------------------------------------------------------------------- the screen
// place: as readWhole has it; visit(place, replace); toRun(): the Run screen; toMethod(): where the project says how a choice is made;
// signature: changes with the project's files
export function WholeModel({ place, visit, toRun, toMethod, signature }) {
  const { run, model, option, filters, part, times } = place;
  const [back, setBack] = useState(0), again = `${back}|${signature}`;
  useEffect(() => {  // a run may have ended or been made again when the person comes back to the page
    const on = () => { if (!document.hidden) setBack((k) => k + 1); };
    document.addEventListener("visibilitychange", on);
    return () => document.removeEventListener("visibilitychange", on);
  }, []);
  const under = JSON.stringify(filters);
  const top = useAnswer("whole", asks("model", { run, model, option, filters: under }), again);
  const its = top.answer, here = !!its && top.fresh && !its.refused && !!its.model;
  const own = its && its.models ? its.options.find((o) => String(o.option) === option) || its.options.find((o) => o.says === option) || its.options[0] : null;
  const made = its ? (its.runs.find((r) => r.name === its.run) || {}).ended : "";
  const query = { run: its && its.run, model: its && its.model, filters: under, made };
  const ask = here && !its.wrong && its.of > 0;
  const beside = useAnswer("apart", ask && own ? asks("model/apart", { ...query, option: own.option }) : null, again);
  const moved = useAnswer("what-if", ask && its.draws ? asks("model/what-if", query) : null, again);
  useEffect(() => {  // an address that does not say which: the newest run, the model that tells most, the option taken most
    if (here && (its.run !== run || its.model !== model)) visit({ ...place, run: its.run, model: its.model }, true);
  }, [its, here]);

  const go = (to, replace) => visit({ ...place, run: its.run, model: its.model, ...to }, replace);
  const lone = (head, body, way) => html`<main class="hh"><div class="hh-lone"><h1>${head}</h1><p>${body} <button class="link" onClick=${toRun}>${way}</button></p></div></main>`;
  if (its && top.fresh && !its.run) return lone("No finished runs yet", "This screen explains the choices of a saved run.", "Make the first run on the Run screen");
  if (!its && !top.error) return html`<main class="hh" aria-busy="true"><p class="loading">Reading the run…</p></main>`;
  const failed = top.error || its && top.fresh && its.refused;
  const runs = its ? its.runs : [], names = runs.map((r) => r.name);
  const models = its && its.models || [], now = models.find((m) => m.name === (model || its.model));
  const elsewhere = (name) => visit({ run: name, whole: true, model, filters, part, times });
  const many = its && its.choosers ? rowsOf(its.choosers) : "";
  const some = Object.keys(filters).length > 0;
  return html`<main class="hh wm" aria-busy=${!top.fresh && !top.error}>
    <div class="hh-bar">
      <${Halves} place=${place} visit=${visit} />
      ${models.length ? html`<label class="wm-model"><span class="sr-only">The model</span><select class="mono" value=${model || its.model} onChange=${(e) => visit({ run: its.run, whole: true, model: e.target.value, filters: {} })}>
        ${now ? null : html`<option value=${model}>${model}</option>`}
        ${models.map((m) => html`<option key=${m.name} value=${m.name}>${m.name}</option>`)}</select></label>` : null}
      <div class="hh-right">
        <h1 class="wm-of">${here && !its.wrong ? html`<b>${whole(its.of)}</b> ${many}${some ? " kept" : ""}` : ""}</h1>
        ${names.length > 1 || failed && names.length ? html`<label><span class="sr-only">The run</span><select class="mono" value=${run || its.run} onChange=${(e) => elsewhere(e.target.value)}>
          ${!run || names.includes(run) ? null : html`<option value=${run}>${run} (gone)</option>`}${runs.map((r) => html`<option key=${r.name} value=${r.name}>${r.name}</option>`)}</select></label>` : null}</div>
    </div>
    ${failed ? html`<div class="notice" role="alert"><span>${ended(failed)}</span>${model || option ? html`<button class="link" onClick=${() => visit({ run, whole: true })}>Show another model</button>` : null}</div>` : null}
    ${its && its.model && !failed ? html`<div class="wm-page"><div class="wm-asks"><h2>${now ? now.says : its.says}</h2>
        <${Filters} run=${its.run} made=${made} tables=${its.tables} filters=${filters} wrong=${top.fresh ? its.wrong : ""} setFilters=${(to) => go({ filters: to })} /></div>
      ${its.wrong ? null : !its.of ? html`<section class="ccard cstate"><h2>Nobody is left</h2><p class="mut">None of the ${many} that make this choice pass these filters.</p>
          <button class="btn strong" onClick=${() => go({ filters: {} })}>Clear filters</button></section>`
        : html`<div class="wm-cards"><${Apart} its=${its} own=${own} got=${beside} many=${many} pick=${(to) => go({ option: to })} />
          <${WhatIf} key=${its.model} its=${its} got=${moved} many=${many} part=${part} times=${times} set=${(to) => go(to, true)} toMethod=${toMethod} /></div>`}
    </div>` : null}
  </main>`;
}

const Notes = ({ notes }) => notes && notes.length ? html`<div class="hh-notes">${notes.map((text) => html`<p key=${text}>${first(ended(text))}</p>`)}</div>` : null;
const about = (got) => got.about ? "about " : "";
// an answer about another model says nothing here, also while the next is on its way
const mineOf = (got, its) => got.answer && got.answer.model === its.model ? got.answer : null;

// ---------------------------------------------------------------------- who took an option, and who did not
function Apart({ its, own, got, many, pick }) {
  const view = mineOf(got, its), wait = !got.fresh && !got.error;
  const picker = html`<label class="wm-pick"><span>Alternative</span><select value=${own.option} onChange=${(e) => pick(e.target.value)}>
    ${its.options.map((o) => html`<option key=${o.option} value=${o.option}>${o.says}: ${whole(o.taken)}</option>`)}</select></label>`;
  return html`<section class="ccard wm-card" aria-label="Who chose an alternative, and who did not">
    <div class="wm-head"><h2>Who chose ${own.says}, and who did not</h2>${picker}</div>
    ${its.more ? html`<p class="mut csmall">The ${its.options.length} alternatives that were chosen most are listed.</p>` : null}
    ${got.error ? html`<p class="error" role="alert">${ended(got.error)}</p>` : null}
    ${wait && !view ? html`<${Working}>Working out what each of them had to choose from…<//>` : null}
    ${!view || got.error ? null : html`<div class=${wait ? "cdim" : ""}>${view.why ? html`<p>This can't be worked out again. ${ended(view.why)}</p>` : html`<${Told} view=${view} many=${many} />`}</div>`}
  </section>`;
}

function Told({ view, many }) {
  const { took, others, parts } = view, most = parts.length ? parts[0].by : 1;
  return html`
    <p><b>${whole(took)}</b> ${many} chose <b>${view.says}</b>. The model expected ${about(view)}${whole(view.expected)}.
      ${" "}${others ? html`It was available to another ${about(view)}<b>${whole(others)}</b>, who did not choose it.` : "All who had it available chose it."}</p>
    ${!took || !others ? null : parts.length ? html`<h3>What sets them apart</h3>
      <ol class="wm-parts">${parts.map((p, i) => html`<li key=${p.says} title=${p.side}><span>${p.says}</span><i style=${{ width: `${Math.max(1, 100 * p.by / most)}%` }}></i>
        ${i ? null : html`<small class="mut">${p.side}</small>`}</li>`)}</ol>` : html`<p class="mut">Nothing in the utility stands out between the two.</p>`}
    ${view.chance ? html`<p class="mut">The random draw decided ${view.chance === took ? "all of them" : `${about(view)}${whole(view.chance)} of the ${whole(took)}`}: another alternative had the highest probability for them, mostly ${view.favourite}.</p>` : null}
    <${Notes} notes=${view.notes} />`;
}

// ---------------------------------------------------------------------- what if a part of the utility counted for more
const SAID = { 0: "nothing", 0.25: "a quarter", 0.5: "half", 0.75: "three quarters", 1: "as it does", 1.25: "1¼ times", 1.5: "1½ times", 2: "double", 3: "3 times" };
const says = (times) => SAID[times] || `${times} times`;
const signed = (n) => n > 0 ? `+${whole(n)}` : n < 0 ? `\u2212${whole(-n)}` : "0";

function WhatIf({ its, got, many, part, times, set, toMethod }) {
  const view = mineOf(got, its), wait = !got.fresh && !got.error;
  const [over, setOver] = useState(null);  // where the slider is while it is dragged: the address follows once it is let go
  const card = (body) => html`<section class="ccard wm-card" aria-label="What if"><div class="wm-head"><h2>What if a part of the utility counted for more, or less?</h2></div>${body}</section>`;
  if (!its.draws) return card(html`<p>This run can't answer that. It drew its choices as ActivitySim does, and such random draws can't be made again.</p>
    <p>Choose <b>Explicit error terms</b> under <button class="link" onClick=${toMethod}>How a choice is made</button> on the Project tab, and run again.</p>`);
  if (got.error) return card(html`<p class="error" role="alert">${ended(got.error)}</p>`);
  if (!view) return card(wait ? html`<${Working}>Making the choices again…<//>` : null);
  if (view.why) return card(html`<p>${ended(view.why)}</p>`);
  if (!view.parts.length) return card(html`<p>Nobody would choose another alternative, whichever part counts for more or less.</p><${Notes} notes=${view.notes} />`);
  const now = view.parts.find((p) => p.label === part) || view.parts[0];
  const stops = [...view.stops, 1].sort((a, b) => a - b), asked = over === null ? times : over;
  const near = stops.reduce((a, b) => Math.abs(b - asked) < Math.abs(a - asked) ? b : a), k = view.stops.indexOf(near), at = stops.indexOf(near);
  const moved = k < 0 ? 0 : now.moved[k];
  const most = Math.max(1, ...now.change.map((c) => Math.max(...c.by.map(Math.abs))));  // one scale at every stop, so that the bars grow with the slider
  const save = (e) => { setOver(null); set({ part: now.label, times: stops[e.target.value] }); };
  return card(html`<div class=${wait ? "cdim" : ""}>
    <div class="wm-ask"><label><span class="sr-only">The part of the utility</span><select value=${now.label} onChange=${(e) => set({ part: e.target.value, times: near })}>
        ${view.parts.map((p) => html`<option key=${p.label} value=${p.label}>${p.says}</option>`)}</select></label>
      <label class="wm-slide"><span>counts</span><input type="range" min="0" max=${stops.length - 1} step="1" value=${at} aria-valuetext=${says(near)} aria-label=${`How much ${now.says} counts`}
        onInput=${(e) => setOver(stops[e.target.value])} onChange=${save} /></label>
      <output><b>${says(near)}</b></output></div>
    <p aria-live="polite">${moved ? html`${first(about(view))}<b>${whole(moved)}</b> of the ${whole(view.of)} ${many} would choose another alternative.` : k < 0 ? "This is the run as it is. Move the slider." : "Nobody would choose another alternative."}</p>
    <ul class="wm-change">${now.change.map((c) => {
      const by = k < 0 ? 0 : c.by[k];
      return html`<li key=${c.option} class=${by < 0 ? "less" : ""}><span>${c.says}</span>
        <span class="hh-two" aria-hidden="true"><i style=${{ [by < 0 ? "right" : "left"]: "50%", width: `${50 * Math.abs(by) / most}%`, visibility: by ? null : "hidden" }}></i></span><span class="cnum">${signed(by)}</span></li>`;
    })}</ul>
    <p class="mut csmall">The same random draws, so every difference comes from this part. Only this model is made again, not the steps after it.</p>
    <${Notes} notes=${view.notes} /></div>`);
}
