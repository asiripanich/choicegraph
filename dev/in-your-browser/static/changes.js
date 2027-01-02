// The bar at the bottom: what the project changes in its models and settings, with "Revert this model", or this page of settings, and "Revert all".
// "Show changes" opens a panel over the whole app: each change with its Undo, and a tick to make it a new default (ui/new_defaults.py), and the
// history of the change log, with the way back.
import { html, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { and, api, CTRL, fmt, focusOn, plural, SHIFT, soft } from "./common.js";
import { dayOf, GoBack, LogRows, sides, useGoBack } from "./go-back.js";
import { fileAddress } from "./project-files.js";

const FIRST = { tab: "changes", here: false, q: "", ticks: new Set(), start: false };  // the list as it opens: of the whole project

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

const dated = (base) => dayOf(base.at);
// what the list counts from, in the bar: changed from activitysim/mtc, since 2 January 2027
function fromWhat(base) {
  if (!base) return "since the app started";
  if (base.starter) return `from ${base.starter}`;
  return base.promoted ? `since ${base.name} became the project` : base.mark ? `since your defaults of ${dated(base)}` : `since ${dated(base)}`;
}
const backTo = (base) => !base ? "as it was when the app started" : base.starter ? base.starter : base.mark && !base.promoted ? "your defaults" : `the project of ${dated(base)}`;
const these = (n, some) => some ? n === 1 ? "this one" : `these ${n}` : n === 1 ? "this one" : `all ${n}`;
const names = (some) => and(some.slice(0, 3).map((c) => html`<b>${soft(c.name)}</b>`).concat(some.length > 3 ? [`${some.length - 3} more`] : []));
const LINES = 200;  // entries of the history that are asked for at once

// Two or three buttons of which one is on. each: [value, words, count or null]
const Switch = ({ label, each, on, pick }) => html`<div class="pswitch" role="group" aria-label=${label}>${each.map(([v, words, n]) =>
  html`<button aria-pressed=${on === v ? "true" : "false"} onClick=${() => pick(v)}>${words}${n === null ? null : html` <span>${n}</span>`}</button>`)}</div>`;

// What was changed over the whole app, and its history. box: what is under it, which the bar is part of
function Panel({ changes, its, step, pageWords, view, set, asking, undo, makeDefaults, close, history, began, trying, box }) {
  const { groups, total, base } = changes, { tab, here, q, ticks, start } = view, top = useRef(null);
  const shownIds = new Set(its.map((c) => c.id)), ticked = its.filter((c) => ticks.has(c.id)), picked = ticked.length ? ticked : its;
  const tick = (ids, on) => set({ ticks: new Set(on ? [...ticks, ...ids] : [...ticks].filter((id) => !ids.includes(id))) });
  const narrowed = here || q.trim() !== "", ask = asking && asking.ids;
  const list = groups.map((g) => [g, g.items.filter((c) => shownIds.has(c.id))]).filter(([, some]) => some.length);
  const box_ = (ids, label) => asking ? null : html`<input type="checkbox" aria-label=${label} checked=${ids.every((id) => ticks.has(id))} onChange=${(e) => tick(ids, e.target.checked)} />`;
  const rows = list.map(([g, some]) => html`<div class="chg">${box_(some.map((c) => c.id), `All of ${g.name}`)}<b>${g.name}</b>${asking ? null : html`<button class="link" aria-label=${g.step ? `${revertWords(g.kind)}: ${g.name}` : null} onClick=${() => undo({ step: g.step })}>${revertWords(g.kind)}</button>`}
      <span class="mut mono sm files">${g.files.map((f, k) => html`${k ? ", " : ""}<a href=${`#${fileAddress(f)}`} title="See its lines" onClick=${close}>${f}</a>`)}</span></div>
    ${some.map((c) => html`<div class=${`chl${ask && !ask.has(c.id) ? " off" : ""}`} key=${c.id}>
      <span title=${`${c.name} ${c.at}`}>${box_([c.id], `${c.name} ${c.at}`.trim())}${c.name} <span class="mut">${c.at}</span></span>
      <span class="old">${shown(c, c.was)}</span><span class="new">${gone(c, c.now)}</span>
      ${asking ? html`<span></span>` : html`<button class="link" aria-label=${`Undo ${c.name} ${c.at}`} onClick=${() => undo({ items: [c.id] })}>Undo</button>`}</div>`)}`);
  const from = !base ? "Changed since the app started" : base.mark ? html`<label>Changes since <select value=${start ? "start" : "mark"} disabled=${Boolean(asking)} onChange=${(e) => set({ start: e.target.value === "start" })}>
      <option value="mark">${base.promoted ? `${base.name} became the project, ${dated(base)}` : `your defaults, last set ${dated(base)}${base.name ? `: ${base.name}` : ""}`}</option><option value="start">the start of the log, ${dated({ at: base.began })}</option></select></label>` :
    base.starter ? html`<span>Compared with <b>${base.starter}</b>, which this project started from</span>` : `Changed since ${dated(base)}, when the change log began`;
  const side = asking || !base || !total ? null : start ? html`<span class="mut right">To look at only</span>` : its.length ? html`<span class="right row-gap"><span class="mut">${ticked.length ? "" : "Tick some to take only those"}</span>
      <button class="btn strong" disabled=${trying} onClick=${() => makeDefaults(picked)}>${trying ? "Trying them…" : `Make ${these(picked.length, ticked.length || narrowed)} the new default${picked.length > 1 ? "s" : ""}…`}</button></span>` : null;
  const nothing = q.trim() ? `No change ${here ? `${pageWords[1]} ` : ""}fits that.` : here ? `Nothing has changed ${pageWords[1]}.` : "Nothing has changed since then.";
  const was = began && began.changes.map((c) => html`<div class="chl"><span title=${`${c.of} ${c.name} ${c.at}`}>${c.name} <span class="mut">${[c.at, c.of].filter(Boolean).join(", ")}</span></span>${sides(c)}<span></span></div>`);
  useLayoutEffect(() => { if (!asking) top.current.querySelector(matchMedia("(pointer: coarse)").matches ? "button" : "input").focus(); }, []);
  const escape = (e) => { if (e.key === "Escape" && !asking && !e.defaultPrevented && !document.querySelector(".chpanel .goback")) { e.stopPropagation(); close(); } };
  useEffect(() => {  // after a click on a button in Safari no part of the page has the keyboard
    const nowhere = (e) => { if (e.target === document.body) escape(e); };
    addEventListener("keydown", nowhere);
    return () => removeEventListener("keydown", nowhere);
  });
  return html`<div class="chpanel" role="region" aria-label="Changes" onKeyDown=${escape}>
    <div class="ptop" ref=${top}><${Switch} label="What to show" each=${[["changes", "Changes", null], ...base ? [["history", "History", null]] : []]} on=${tab} pick=${(v) => set({ tab: v })} />
      ${pageWords ? html`<${Switch} label="Where" each=${[[false, "Whole project", tab === "changes" && !start ? total : null], [true, pageWords[0], tab === "changes" && !start ? changes.counts[step] || 0 : null]]} on=${here} pick=${(v) => set({ here: v })} />` : null}
      <input type="search" aria-label="Find a change" placeholder="Find a setting or a model" value=${q} onInput=${(e) => set({ q: e.target.value })} />
      <button class="shut" onClick=${close}>Close</button></div>
    ${tab === "history" ? html`<div class="chlist hist" role="group" aria-label="History">${history}</div>` :
      html`<div class="chlist" role="group" aria-label="What changed"><div class="since">${from}${side}</div>${start ? !began ? html`<p class="mut">Reading the log…</p>` : was.length ? html`${was}${began.more ? html`<p class="mut">and ${began.more} more</p>` : null}` : html`<p class="mut">${nothing}</p>` : rows.length ? rows : html`<p class="mut">${nothing}</p>`}</div>`}
    ${box}</div>`;
}

// turns: what the last edit of the open page can do, {undo, redo, turn(again)}; null where there is no such page.
// says: what the last edit did, on a line of its own over the rest, which stays where it is when more is said
// aside: what stands at its right end, such as what the colours of the table mean; post: sends an edit; reads: changes when the files do
export function ChangeBar({ changes, step, says, saving, idle, undo, post, reads, turns = null, aside = null }) {
  const { groups, counts, total, base } = changes;
  const [show, setShow] = useState(false);
  const [view, setView] = useState(FIRST);
  const [asking, setAsking] = useState(null);  // {all: true}: whether to revert all; {ids, n, also}: whether to make these the new defaults
  const [made, setMade] = useState(null);  // {n, entry, total}: what became defaults just now
  const [error, setError] = useState(null);
  const [trying, setTrying] = useState(false);  // whether the project loads with only these
  const [log, setLog] = useState(null), [began, setBegan] = useState(null), [times, setTimes] = useState(0), [most, setMost] = useState(LINES);
  const asked = useRef(null), name = useRef(null);
  const back = useGoBack(post, () => setTimes((n) => n + 1));
  const set = (more) => { setError(null); setView((v) => ({ ...v, ...more })); if ("q" in more || "here" in more || "tab" in more) setAsking(null); if (more.tab === "changes" && back.asking) back.cancel(); };
  const first = useRef(total);
  useLayoutEffect(() => { if (first.current !== total) { first.current = total; setAsking(null); if (!total && view.tab === "changes" && !view.start) setShow(false); } }, [total]);  // before the page is painted: later, it would close what a click has just asked
  const open = groups.find((g) => g.step === step), kind = open ? open.kind : step && step.startsWith("page:") ? "page" : "model";
  const pageWords = step && !step.startsWith("add") ? kind === "model" || kind === "step" ? [`This ${kind}`, `in this ${kind}`] : ["This page", "on this page"] : null;
  const on = view.here && pageWords ? step : "", query = `q=${encodeURIComponent(view.q)}&on=${encodeURIComponent(on)}`;
  const reading = show && (view.tab === "history" ? "log" : view.start ? "defaults/start" : "");
  useEffect(() => {
    if (!reading) return;
    let stop = false;
    api(`${reading}?${query}&n=${most}`).then((out) => { if (!stop) (reading === "log" ? setLog : setBegan)(out); }, (e) => { if (!stop && !e.stopped) setError(String(e.message || e)); });
    return () => { stop = true; };
  }, [reading, query, most, reads, times]);
  const all = groups.flatMap((g) => g.items.map((c) => ({ ...c, group: g.name })));
  const wanted = view.q.toLowerCase().split(/\s+/);
  const fits = (c) => { const text = `${c.group} ${c.name} ${c.at} ${(c.key || []).join(".")} ${shown(c, c.was)} ${shown(c, c.now)}`.toLowerCase(); return wanted.every((w) => text.includes(w)); };  // every word, also of a name with _
  const its = all.filter((c) => (!on || c.steps.includes(on)) && fits(c));
  const here = step && counts[step] || 0;
  const press = (words) => focusOn(() => [...document.querySelectorAll(".savebar button")].find((b) => b.textContent.startsWith(words)));
  const openPanel = () => { setView(FIRST); setAsking(null); setError(null); setMade(null); setMost(LINES); setBegan(null); setShow(true); };
  const close = () => { if (back.asking) back.cancel(); setShow(false); setAsking(null); setError(null); press("Show"); };
  const keep = () => { const { all: whole } = asking; setAsking(null); setError(null); if (whole) press("Revert all"); else focusOn(() => document.querySelector(".chpanel .since .btn")); };
  const askAll = () => { setView(FIRST); setError(null); setMade(null); setShow(true); setAsking({ all: true }); focusOn(() => asked.current && asked.current.querySelector("button:last-child")); };
  const failed = (e) => setError(String(e.message || e));
  const makeDefaults = async (picked) => {
    setError(null); setTrying(true);
    try {
      const ids = picked.map((c) => c.id), { also } = await api("defaults", { items: ids, dry: true });
      setAsking({ ids: new Set([...ids, ...also]), items: ids, also });
      focusOn(() => name.current);
    } catch (e) { failed(e); }
    setTrying(false);
  };
  const make = async () => {
    const { items, also, ids } = asking, out = await post({ items, also, name: name.current.value }, failed, "defaults");
    if (!out) return;
    setAsking(null); setShow(false); setView(FIRST);
    setMade({ n: ids.size, entry: out.made, total: out.changes.total });
    press("Undo");
  };
  const unmake = async () => { if (await post({ undo: made.entry }, failed, "defaults")) { setMade(null); press("Show"); } };
  const wrong = error ? html`<p class="says error" role="alert">${error}</p>` : null;
  const esc = (e) => { if (e.key === "Escape") { e.stopPropagation(); keep(); } };
  // "saving…" stands after the links, or in their place: before them it would move them when it goes, and a click would miss
  const turned = changes.turned ? html`<${Turned} ...${changes.turned} brief=${step !== null} undo=${undo} />` : null;
  const turning = turns && (turns.undo || turns.redo) ? html`<span class="row-gap turns">
      <button class="link" disabled=${!turns.undo} title=${`Undo the last edit of this page (${CTRL}Z)`} onClick=${() => turns.turn(false)}>Undo</button>
      <button class="link" disabled=${!turns.redo} title=${`Make it again (${CTRL}${SHIFT}Z)`} onClick=${() => turns.turn(true)}>Redo</button></span>` : null;
  const toggle = total || show ? html`<button class="link" aria-expanded=${show ? "true" : "false"} onClick=${show ? close : openPanel}>${show ? "Hide changes" : "Show changes"}</button>` :
    base && base.mark ? html`<button class="link" aria-expanded="false" onClick=${() => { openPanel(); setView({ ...FIRST, tab: "history" }); }}>Show history</button>` : null;
  const done = made && base && base.mark === made.entry && made.total === total ? html`<p class="says" role="status">${made.n === 1 ? "1 value is a default" : `${made.n} values are defaults`} of this project now. <button class="link" onClick=${unmake}>Undo</button></p>` : null;
  const none = base && base.mark && idle ? idle.replace("No changes.", `No changes ${fromWhat(base)}.`) : idle;
  const bar = () => {
    if (asking && asking.all) {
      const files = all.filter((c) => c.kind === "file" && c.was === null).length;
      return html`<div class="savebar dirty" role="alertdialog" aria-label="Revert changes" aria-describedby="revert-asks" ref=${asked} onKeyDown=${esc}>
        <span id="revert-asks"><b>${total === 1 ? "Revert the one change" : `Revert all ${total} changes`} in the whole project?</b> ${total === 1 ? "It goes" : "They go"} back to ${backTo(base)}.${files ? ` ${files === 1 ? "A file that is new is" : `${files} files that are new are`} deleted.` : ""} ${base ? `The change log keeps ${total === 1 ? "it" : "them"}, so you can bring ${total === 1 ? "it" : "them"} back.` : ""}</span>
        <span class="right row-gap"><button class="btn strong" onClick=${() => { setAsking(null); undo({ all: true }); }}>Revert ${total === 1 ? "it" : `all ${total}`}</button>
          <button class="btn" onClick=${keep}>Keep ${total === 1 ? "it" : "them"}</button></span></div>`;
    }
    if (asking) {
      const n = asking.ids.size, left = total - n, also = all.filter((c) => asking.also.includes(c.id));
      return html`<div class="savebar dirty" role="alertdialog" aria-label="New defaults" aria-describedby="defaults-ask" ref=${asked} onKeyDown=${esc}>${wrong}
        ${also.length ? html`<p class="says">${names(also)} ${also.length > 1 ? "go" : "goes"} with ${asking.items.length > 1 ? "them" : "it"}, as the project would not load with only a part.</p>` : null}
        <span id="defaults-ask"><b>Make ${these(n, left)} the new default${n > 1 ? "s" : ""}?</b> ${left ? left === 1 ? "The other one stays in the list." : `The other ${left} stay in the list.` : "The list then starts again from here."} No value changes, and no run.</span>
        <span class="right row-gap"><input class="txt" ref=${name} aria-label="A name for them, if you like" placeholder="A name, if you like" maxlength="200" onKeyDown=${(e) => { if (e.key === "Enter") make(); }} />
          <button class="btn strong" disabled=${saving} onClick=${make}>Make default</button><button class="btn" onClick=${keep}>Cancel</button></span></div>`;
    }
    if (!total && (turned || done || wrong || says && !changes.back)) return html`<div class="savebar dirty">${wrong}${turned || done || (says ? html`<p class="says" role="status">${says}</p>` : null)}${done && !turned ? html`<span class="mut">${none}</span>` : null}${done || show ? toggle : null}${turning}${aside}</div>`;
    if (!total) return html`<div class="savebar"><span class="mut">${saving ? "Saving…" : changes.back ? "Everything is back as it was." : none}</span>${turning}
      ${changes.back && !saving ? html`<button class="link" onClick=${() => undo({ bring_back: true })}>Bring my changes back</button>` : null}${toggle}${aside}</div>`;
    return html`<div class="savebar dirty">${wrong}${turned || done || (says ? html`<p class="says" role="status">${says}</p>` : null)}<b>${plural(total, wordFor(all))} changed</b><span class="mut">${fromWhat(base)}, ${placesOf(groups)}</span>
      ${toggle}${turning}
      ${changes.can_bring_back ? html`<button class="link" onClick=${() => undo({ bring_back: true })}>Undo the last revert</button>` : null}
      <span class="mut saves">${saving ? "saving…" : "all saved"}</span>
      ${aside}<span class="right row-gap">${here ? html`<button class="btn" onClick=${() => undo({ step })}>${revertWords(kind)}</button>` : null}
        <button class="btn" onClick=${askAll}>Revert all…</button></span></div>`;
  };
  if (!show) return bar();
  const history = !log ? html`<p class="mut">Reading the log…</p>` : log.rows.length ? html`<${LogRows} rows=${log.rows} ask=${back.ask} unmake=${back.unmake} on=${back.asking && back.asking.entry.id} />
    ${log.older ? html`<p><button class="link" onClick=${() => setMost(most + LINES)}>Show older changes</button></p>` : null}` : html`<p class="mut">No change ${on ? `${pageWords[1]} ` : ""}fits that.</p>`;
  const under = view.tab === "history" ? html`<${GoBack} back=${back} idle="Going back is one more line in the history." />` : bar();
  return html`<${Panel} changes=${changes} its=${its} step=${step} pageWords=${pageWords} view=${view} set=${set} asking=${asking} undo=${undo} makeDefaults=${makeDefaults} close=${close}
    history=${history} began=${began} trying=${trying} box=${html`${view.tab === "history" ? wrong : null}${under}`} />`;
}
