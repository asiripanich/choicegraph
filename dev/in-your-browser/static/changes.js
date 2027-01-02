// The bar at the bottom: what the project changes in its models and settings, each change with its Undo, "Revert this model",
// or this page of settings, and "Revert all".
import { html, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { and, CTRL, fmt, focusOn, labelOf, plural, SHIFT, soft } from "./common.js";
import { fileAddress } from "./project-files.js";

const its = (c) => ["run", "step", "term"].includes(c.kind) || c.kind === "row" || c.kind === "entry" && /^(attribute|availability|prepared|nest|group) /.test(c.name);  // there, or not
const shown = (c, v) => {
  if (v === null || v === undefined) return c.nothing || (its(c) ? "not there" : "the standard value");
  if (v === "") return "blank";
  const n = c.kind === "number" ? Number(v) : NaN;
  return Number.isNaN(n) ? String(v) : fmt(n, 6);
};
const gone = (c, v) => v !== null ? shown(c, v) : c.kind === "file" ? "deleted" : shown(c, v) === "not there" ? "taken out" : shown(c, v);

const isNumber = (v) => v === null || v.trim() !== "" && !Number.isNaN(Number(v));
function wordFor(items) {
  return items.every((c) => c.kind === "number" || c.kind === "loop" || c.kind === "key" && isNumber(c.was) && isNumber(c.now)) ? "number" : "thing";
}

// what kind of thing a group of changes is of (ui/change_history.py), as its button and the bar call it
const REVERT = { order: "the order", page: "this page" };
const revertWords = (kind) => `Revert ${REVERT[kind] || `this ${kind}`}`;
function placesOf(groups) {
  const of = (kind) => groups.filter((g) => g.kind === kind);
  const models = of("model").length, out = [];
  if (models) out.push(`in ${plural(models, "model")}`);
  else if (of("order").length || of("loop").length) out.push("in the run order");
  if (of("page").length) out.push("on the Project tab");
  if (of("validation").length) out.push("in the validation");
  for (const kind of ["scenario", "study", "calibration", "estimation"]) {
    const some = of(kind);
    if (some.length) out.push(`in ${some.length === 1 ? `${kind} ${some[0].step.split("/").pop()}` : plural(some.length, kind).replace("studys", "studies")}`);
  }
  return out.length > 3 ? `in ${groups.length} places` : out.join(", ").replace(/, ([^,]*)$/, " and $1");
}

// some of the changes are older than the app, or made by hand beside its own; one can be both, changed before and again since
function askingWords({ items, older, made }) {
  const [c] = items;
  if (items.length === 1 && c.held_changed) return `${labelOf(c.steps[0])} had changes from before the app started too.`;
  if (items.length === 1) return made ? `${c.name} was changed before the app started too: it was ${shown(c, c.held)} then.` : "This was changed before the app started, or by hand.";
  return `${older === items.length ? "All" : older} of these ${items.length} ${older === 1 ? "was" : "were"} changed before the app started, or by hand.`;
}

// the two ways back of the first of them: to what it was when the app started, and to what it was before any change
const backTo = (words) => ({ "not there": "Take it out again", "switched off": "Switch it off again" })[words] || (words.startsWith("as ") ? `Leave it ${words}` : `Back to ${words}`);
const back = ([c, ...more]) => more.length ? ["Revert only what changed since", `Revert all ${more.length + 1}`] :
  c.held_changed ? ["Put it back with them", "Put it back without them"] : [backTo(shown(c, c.held)), c.here ? backTo(shown(c, c.was)) : "Revert it"];

// what runs are called once a scenario is the project: the first of them, and how many more. names: {a run: its name then}; as: how a name is written
export function calledNow(names, as, most = 2) {
  const its = Object.entries(names), more = its.length - most;
  return and(its.slice(0, more === 1 ? most + 1 : most).map(([was, now]) => html`${as(was)} is called ${as(now)}`).concat(more > 1 ? [`${more} more have other names`] : []));
}

// A scenario that was made the project (ui/promote_in_app.py), which one press takes back for as long as nothing was changed or run since.
// brief: what became of the rest is said on the Scenarios tab alone
function Turned({ name, keep, others, names, left, brief, undo }) {
  const b = (x) => html`<b>${soft(x)}</b>`, stay = Object.entries(left);
  return html`<p class="says" role="status">${b(name)} is the project now, and what the project was is the scenario ${b(keep)}.
    ${brief ? "" : html`${others.length ? html` ${and(others.map(b))} got other numbers: run ${others.length > 1 ? "them" : "it"} again.` : " Every scenario kept its numbers."}
      ${Object.keys(names).length ? html` The run ${calledNow(names, b)}.` : ""}
      ${stay.length ? html` ${and(stay.map(([run]) => b(run)))} ${stay.length > 1 ? "stay" : "stays"} as ${stay.length > 1 ? "they were" : "it was"}: ${stay[0][1]}.` : ""}`}
    ${" "}<button class="link" onClick=${() => undo({ turned: true })}>Undo</button></p>`;
}

// turns: what the last edit of the open page can do, {undo, redo, turn(again)}; null where there is no such page.
// says: what the last edit did, on a line of its own over the rest, which stays where it is when more is said
// aside: what stands at its right end, such as what the colours of the table mean
export function ChangeBar({ changes, step, says, saving, idle, undo, turns = null, aside = null }) {
  const [show, setShow] = useState(false);
  const [asking, setAsking] = useState(null);  // a revert that would also take back changes the app did not make since it started
  const { groups, counts, total } = changes;
  useLayoutEffect(() => { if (!total) setShow(false); setAsking(null); }, [total]);  // before the page is painted: later, it would close what a click has just asked
  const all = groups.flatMap((g) => g.items);
  const here = step && counts[step] || 0;
  const asked = useRef(null);
  const nameOf = (button) => button.dataset.of || button.textContent;  // the list has many a button that says Undo
  const revert = (what, items) => {
    const older = items.filter((c) => c.older).length;
    if (!older) { undo(what); return; }
    const from = document.activeElement;
    setAsking({ what, items, older, made: items.filter((c) => c.here).length, from: from && nameOf(from) });
    focusOn(() => asked.current && asked.current.querySelector("button:last-child"));
  };
  const keep = () => {  // back to the button that asked, which is drawn again
    const { from } = asking;
    setAsking(null);
    focusOn(() => [...document.querySelectorAll(".savebar button, .chlist button")].find((b) => nameOf(b) === from));
  };
  const go = (more) => { const a = asking; setAsking(null); undo({ ...a.what, ...more }); };
  // "saving…" stands after the links, or in their place: before them it would move them when it goes, and a click would miss
  const turned = changes.turned ? html`<${Turned} ...${changes.turned} brief=${step !== null} undo=${undo} />` : null;
  const turning = turns && (turns.undo || turns.redo) ? html`<span class="row-gap turns">
      <button class="link" disabled=${!turns.undo} title=${`Undo the last edit of this page (${CTRL}Z)`} onClick=${() => turns.turn(false)}>Undo</button>
      <button class="link" disabled=${!turns.redo} title=${`Make it again (${CTRL}${SHIFT}Z)`} onClick=${() => turns.turn(true)}>Redo</button></span>` : null;
  if (!total && (turned || says && !changes.back)) return html`<div class="savebar dirty">${turned || html`<p class="says" role="status">${says}</p>`}${turning}${aside}</div>`;
  if (!total) return html`<div class="savebar"><span class="mut">${saving ? "Saving…" : changes.back ? "Everything is back as it was." : idle}</span>${turning}
    ${changes.back && !saving ? html`<button class="link" onClick=${() => undo({ bring_back: true })}>Bring my changes back</button>` : null}${aside}</div>`;
  const open = groups.find((g) => g.step === step);
  return html`${show ? html`<div class="chlist" role="region" aria-label="Changes">${groups.map((g) => {
      const mine = all.filter((c) => c.steps.includes(g.step));
      return html`<div class="chg"><b>${g.name}</b><button class="link" data-of=${`step ${g.step}`} aria-label=${g.step ? `${revertWords(g.kind)}: ${g.name}` : null} onClick=${() => revert({ step: g.step }, mine)}>${revertWords(g.kind)}</button>
          <span class="mut mono sm files">${g.files.map((f, k) => html`${k ? ", " : ""}<a href=${`#${fileAddress(f)}`} title="See its lines">${f}</a>`)}</span></div>
        ${g.items.map((c) => html`<div class=${`chl${c.kind === "number" ? "" : " t"}`} key=${c.id}>
          <span title=${`${c.name} ${c.at}`}>${c.name} <span class="mut">${c.at}</span></span>
          <span class="old">${shown(c, c.was)}</span><span class="new">${gone(c, c.now)}</span>
          <button class="link" data-of=${c.id} aria-label=${`Undo ${c.name} ${c.at}`} onClick=${() => c.here ? revert({ items: [c.id] }, [c]) : undo({ items: [c.id] })}>Undo</button></div>`)}`;
    })}</div>` : null}
  ${asking ? html`<div class="savebar dirty" role="alertdialog" aria-label="Revert changes" aria-describedby="revert-asks" ref=${asked} onKeyDown=${(e) => { if (e.key === "Escape") keep(); }}>
    <span id="revert-asks"><b>Revert ${asking.items.length === 1 ? "this change" : `all ${asking.items.length} changes`}?</b> ${askingWords(asking)}</span>
    <span class="right row-gap">${asking.made ? html`<button class="btn" onClick=${() => go({ made_here: true })}>${back(asking.items)[0]}</button>` : null}
      <button class="btn strong" onClick=${() => go({})}>${back(asking.items)[1]}</button>
      <button class="btn" onClick=${keep}>${asking.items.length > 1 ? "Keep them" : "Keep it"}</button></span></div>` :
  html`<div class="savebar dirty">${turned || (says ? html`<p class="says" role="status">${says}</p>` : null)}<b>${plural(total, wordFor(all))} changed</b><span class="mut">${placesOf(groups)}</span>
    <button class="link" aria-expanded=${show ? "true" : "false"} onClick=${() => setShow(!show)}>${show ? "Hide changes" : "Show changes"}</button>${turning}
    ${changes.can_bring_back ? html`<button class="link" onClick=${() => undo({ bring_back: true })}>Undo the last revert</button>` : null}
    ${saving ? html`<span class="mut">saving…</span>` : null}
    ${aside}<span class="right row-gap">${here ? html`<button class="btn" onClick=${() => revert({ step }, all.filter((c) => c.steps.includes(step)))}>${revertWords(open ? open.kind : "model")}</button>` : null}
      <button class="btn" onClick=${() => revert({ all: true }, all)}>Revert all</button></span></div>`}`;
}
