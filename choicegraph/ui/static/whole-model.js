// The other half of the Explain screen: every choice of one model of a saved run. How many chose each alternative, which groups chose one more
// than others, and on the right why a group did, part by part of the utility; or how the shares would go if only one thing about everybody
// changed (what-if-curve.js). What is picked stands in the address:
//
// #explain/RUN/model/MODEL/OPTION?by=households.income&group=0&f.households=hhsize > 2      OPTION: its number in the choice log, or its name
// #explain/RUN/model/MODEL/OPTION?curve=households.income
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { kept } from "./common.js";
import { asks, useAnswer } from "./keep-answer.js";
import { Working } from "./compare-asked.js";
import { Filters } from "./compare-filters.js";
import { rowsOf, whole } from "./compare-numbers.js";
import { Changed, Curve, percent, points, saidOf } from "./what-if-curve.js";
import { ended } from "./day-timeline.js";
import { Visual } from "./visual.js";

export const WHOLE = "model";  // what stands in the address where a household's number would
const AT = "explain.at";  // where the other half was left, for each: {household, model}

// ---------------------------------------------------------------------- the address
export function readWhole(run, model, option, query) {
  const p = new URLSearchParams(query || ""), filters = {};
  for (const [k, v] of p) if (k.startsWith("f.") && v.trim()) filters[k.slice(2)] = v;
  return { screen: "explain", whole: true, run: run === "-" ? "" : run, model: model || "", option: option || "", filters, by: p.get("by") || "", group: p.get("group") || "", curve: p.get("curve") || "" };
}
export function wholeAddress({ run, model, option = "", filters = {}, by = "", group = "", curve = "" }) {
  const p = new URLSearchParams();
  if (curve) p.set("curve", curve);
  else if (by) { p.set("by", by); p.set("group", group); }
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
// place: as readWhole has it; visit(place, replace); toRun(): the Run screen; signature: changes with the project's files
export function WholeModel({ place, visit, toRun, signature }) {
  const { run, model, option, filters, curve } = place;
  const [back, setBack] = useState(0), again = `${back}|${signature}`;
  useEffect(() => {  // a run may have ended or been made again when the person comes back to the page
    const on = () => { if (!document.hidden) setBack((k) => k + 1); };
    document.addEventListener("visibilitychange", on);
    return () => document.removeEventListener("visibilitychange", on);
  }, []);
  const under = JSON.stringify(filters);
  const top = useAnswer("whole", asks("model", { run, model, option, filters: under }), again);
  const its = top.answer, here = !!its && top.fresh && !its.refused && !!its.model;
  const made = its ? (its.runs.find((r) => r.name === its.run) || {}).ended : "";
  useEffect(() => {  // an address that does not say which: the newest run, and the model that tells most
    if (here && (its.run !== run || its.model !== model)) visit({ ...place, run: its.run, model: its.model }, true);
  }, [its, here]);

  const go = (to, replace) => visit({ ...place, run: its.run, model: its.model, ...to }, replace);
  const lone = (head, body, way) => html`<main class="hh"><div class="hh-lone"><h1>${head}</h1><p>${body} <button class="link" onClick=${toRun}>${way}</button></p></div></main>`;
  if (its && top.fresh && !its.run) return lone("No finished runs yet", "This screen explains the choices of a saved run.", "Make the first run on the Run screen");
  if (!its && !top.error) return html`<main class="hh" aria-busy="true"><p class="loading">Reading the run…</p></main>`;
  const failed = top.error || its && top.fresh && its.refused;
  const runs = its ? its.runs : [], names = runs.map((r) => r.name);
  const models = its && its.models || [], now = models.find((m) => m.name === (model || its.model));
  const elsewhere = (name) => visit({ run: name, whole: true, model, option, filters, curve });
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
        <${Filters} run=${its.run} made=${made} tables=${its.tables} filters=${filters} wrong=${top.fresh ? its.wrong : ""} setFilters=${(to) => go({ filters: to, option: its.lines.length ? its.lines[its.line].key : option })} /></div>
      ${its.wrong ? null : !its.of ? html`<section class="ccard cstate"><h2>Nobody is left</h2><p class="mut">None of the ${many} that make this choice pass these filters.</p>
          <button class="btn strong" onClick=${() => go({ filters: {} })}>Clear filters</button></section>`
        : html`<div class=${top.fresh || top.error ? "" : "cdim"}><${Chosen} key=${its.model} its=${its} place=${place} go=${go} many=${many} query=${{ run: its.run, model: its.model, filters: under, made }} again=${again} /></div>`}
    </div>` : null}
  </main>`;
}

// which group the right side is about: the one that the address says, else the one that chose the alternative most
function groupOf(its, place) {
  const theirs = its.groups.find((g) => g.by === place.by), asked = theirs && theirs.groups[place.group];
  if (asked && asked.of) return [theirs, Number(place.group)];
  const heads = its.groups[0];
  return heads ? [heads, most(heads.groups, its.of)] : [null, 0];
}

// the group that chose it most, past those with a few choosers, whose share says little
const most = (groups, of) => groups.reduce((a, g, i) => g.of > of / 100 && g.share > (groups[a].of > of / 100 ? groups[a].share : -1) ? i : a, 0);

const Line = () => html`<svg viewBox="0 0 16 16" width="15" height="15" aria-hidden="true"><path d="M1.5 14.5h13M2 11l4-4 3 2 5-6" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" /></svg>`;

function Chosen({ its, place, go, many, query, again }) {
  const line = its.lines[its.line], [by, at] = groupOf(its, place), curve = place.curve;
  const most = Math.max(...its.lines.map((l) => l.share)), top = Math.max(line.share, ...its.groups.flatMap((g) => g.groups.map((x) => x.share))) * 1.02 || 1;
  const of = html`<p class="mut">${its.says}, run <span class="mono">${its.run}</span></p>`;
  const pick = (i) => go({ option: its.lines[i].key });
  const side = useRef(null);
  const show = (to) => {  // on a phone the answer is under the groups
    go(to);
    requestAnimationFrame(() => { const r = side.current && side.current.getBoundingClientRect(); if (r && r.top > innerHeight - 200) side.current.scrollIntoView({ behavior: "smooth" }); });
  };
  return html`<div class="wm-alts" role="group" aria-label="Alternative">${its.lines.map((l, i) => html`<button key=${l.key} class="wm-alt" data-this=${l.says} aria-pressed=${i === its.line} title=${l.says} onClick=${() => pick(i)}>
      <span>${l.says}</span><b>${percent(l.share)}</b><small>${whole(l.chosen)}</small><i style=${{ width: `${100 * l.share / most}%` }}></i></button>`)}</div>
    ${!its.groups.length ? html`<section class="ccard wm-card"><h3>Who chose ${line.says}</h3><p class="mut">${line.share > 0.9995 ? `All ${many} chose it.` : line.share ? "No group of them chose it more than another." : `None of the ${many} chose it.`}</p></section>`
    : html`<div class="wm-two"><section class="ccard wm-card" data-visual><${Visual} name=${`who chose ${line.says}`} side>${of}<//><h3>Who chose ${line.says}</h3><div class="wm-groups">${its.groups.map((g) => html`<div key=${g.by}>
        ${g.moves ? html`<button class="wm-by" aria-pressed=${curve === g.by} title=${`If only ${g.says.toLowerCase()} changed`} onClick=${() => show(curve === g.by ? { curve: "" } : { curve: g.by, by: "", group: "" })}>${g.says}<${Line} /></button>` : html`<h4>${g.says}</h4>`}
        ${g.groups.map((x, i) => x.of ? html`<button key=${i} class="wm-g" data-this=${`${g.says}: ${x.says}`} aria-pressed=${!curve && g === by && i === at} title=${`${x.says}: ${whole(x.of)} ${many}`} onClick=${() => show({ by: g.by, group: i, curve: "" })}>
          <span>${x.says}${x.of < 100 ? html` <small class="mut">of ${whole(x.of)}</small>` : null}</span><span class="wm-track"><i style=${{ width: `${100 * x.share / top}%` }}></i><u style=${{ left: `${100 * line.share / top}%` }}></u>${curve === g.by ? html`<em style=${{ left: `${100 * x.share / top}%` }}></em>` : null}</span><span class="cnum">${percent(x.share)}</span></button>` : null)}</div>`)}</div>
        <p class="wm-key mut"><u></u>everyone, ${percent(line.share)}</p></section>
      <div class="wm-side" ref=${side}>${curve ? html`<${Moved} its=${its} line=${its.line} curve=${curve} query=${query} again=${again} go=${go} pick=${pick} />`
      : html`<${Why} key=${`${line.key}|${by.by}|${at}`} its=${its} line=${line} by=${by} at=${at} query=${query} again=${again} />`}</div></div>`}`;
}

// ---------------------------------------------------------------------- why a group chose it more, or less
function Why({ its, line, by, at, query, again }) {
  const got = useAnswer("why", asks("model/why", { ...query, option: line.key, by: by.by, group: at }), again), why = got.fresh ? got.answer : null;
  const [open, setOpen] = useState(-1), group = by.groups[at];
  const card = (body) => html`<section class="ccard wm-card wm-why" data-visual aria-busy=${!why && !got.error}>${why && !why.why ? html`<${Visual} name=${`why ${by.says} ${group.says} chose ${line.says}`} side><p class="mut">${its.says}, run <span class="mono">${its.run}</span></p><p>${by.says}: ${group.says}, ${line.says}</p><//>` : null}<h3>Why ${percent(group.share)}, not ${percent(line.share)}</h3>${body}</section>`;
  if (got.error) return card(html`<p class="error" role="alert">${ended(got.error)}</p>`);
  if (!why) return card(html`<${Working}>Working out what each part of the utility adds…<//>`);
  if (why.why) return card(html`<p>This can't be worked out again. ${ended(why.why)}</p>`);
  const rows = [...why.parts, ...Math.abs(why.rest) >= 0.0005 ? [{ says: "Everything else", adds: why.rest, terms: [] }] : []];
  let sum = why.all;
  const from = rows.map((r) => { const was = sum; sum += r.adds; return was; });
  const ends = [0, why.all, why.share, ...from, ...from.map((f, i) => f + rows[i].adds)], low = Math.min(...ends), wide = (Math.max(...ends) - low) * 1.02 || 1;
  const X = (x) => 100 * (x - low) / wide, bar = (a, b) => html`<span class="wm-bar"><i style=${{ left: `${X(Math.min(a, b))}%`, width: `${Math.max(0.6, 100 * Math.abs(a - b) / wide)}%` }}></i></span>`;
  return card(html`<ol class="wm-steps">
    <li class="wm-end"><div class="wm-step"><span>Everyone</span>${bar(0, why.all)}<span class="cnum">${percent(why.all)}</span></div></li>
    ${rows.map((r, i) => { const cells = html`<span>${r.says}</span>${bar(from[i], from[i] + r.adds)}<span class="cnum">${points(r.adds)}</span>`, side = r.adds < 0 ? " less" : "";
      return html`<li key=${r.says}>${r.terms.length ? html`<button class=${`wm-step${side}`} aria-expanded=${open === i} title="Its coefficients" onClick=${() => setOpen(open === i ? -1 : i)}>${cells}</button>` : html`<div class=${`wm-step${side}`}>${cells}</div>`}
        ${open === i ? html`<${Terms} r=${r} />` : null}</li>`; })}
    <li class="wm-end wm-last"><div class="wm-step"><span>${by.says}: ${group.says}</span>${bar(0, why.share)}<span class="cnum">${percent(why.share)}</span></div></li></ol>`);
}

const more = (n) => n ? html`<span class="mut"> and ${whole(n)} more</span>` : null;
const Terms = ({ r }) => html`<ul class="wm-terms">${r.terms.map((t) => html`<li key=${t.name}><p><span class="mono">${t.name || "no coefficient"}</span>${t.name ? html`<b>${t.value}</b>` : null}</p>
    <p class="mut">times <span class="mono">${t.of}</span>${more(t.others)}</p>
    ${t.in.length ? html`<p class="mut">in the utility of ${t.in.join("; ")}${more(t.in_others)}</p>` : null}</li>`)}
  ${r.more ? html`<li class="mut">And ${whole(r.more)} more.</li>` : null}</ul>`;

// ---------------------------------------------------------------------- if only one thing changed
function Moved({ its, line, curve, query, again, go, pick }) {
  const got = useAnswer("curve", asks("model/curve", { ...query, by: curve }), again), view = got.answer && got.answer.model === its.model ? got.answer : null, wait = !got.fresh && !got.error;
  const card = (body) => html`<section class="ccard wm-card wm-why" data-visual="fill" aria-busy=${wait}>${view && !view.why && !got.error ? html`<${Visual} name=${`if only ${saidOf(view)} changed`} side><p class="mut">${its.says}, run <span class="mono">${its.run}</span>: how many would choose each alternative</p><//>` : null}${body}</section>`;
  if (got.error) return card(html`<p class="error" role="alert">${ended(got.error)}</p>`);
  if (!view || wait && !view.x.length) return card(html`<${Working}>Asking the model again, for one value after another…<//>`);
  const left = its.groups.some((g) => g.by === view.by);
  return card(html`<${Changed} got=${view} set=${(to) => go({ curve: to })} />
    ${view.why ? html`<p>This can't be worked out again. ${ended(view.why)}</p>` : html`<div class=${wait ? "cdim" : ""}><${Curve} got=${view} lines=${its.lines} picked=${line} pick=${pick} />
      <p class="wc-key mut"><span><i></i>only ${saidOf(view)} changed</span><span><b></b>chosen by each group${left ? html`<span data-no-picture>, as on the left</span>` : ""}</span></p></div>`}`);
}
