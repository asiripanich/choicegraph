// What if, at the top of the Scenarios screen: the changes that are ready to pick, a constant or some skims with a change of
// your own, and the box where a question is asked in plain words (ask.js). Each leads to one draft, which says what it would
// change and what file it would write. Nothing is written before Run it or Keep it is pressed (ui/what_if.py).
import { html, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { Answer, AskBox, Asked, Notes } from "./ask.js";
import { api, Box, focusOn, plural, sentence, soft, useKept } from "./common.js";

const MOST = 40;  // of a long list; the search finds the others
const AMOUNTS = [["-50%", "−50%"], ["-20%", "−20%"], ["+20%", "+20%"], ["+50%", "+50%"], ["0", "Zero"]];
const mineOf = ({ name, description, question }) => ({ name, description, question });
export const EMPTY = { name: "", description: "", question: "", changes: [] };

// columns: the scenarios; send: an edit that is written (scenarios-screen.js); run(name): the run form with the scenario;
// show(name): its column in the sheet; results(base, run): the Results screen with both; setUp: the page where a language model
// is named; answer, setAnswer: the scenario whose answer shows; reads: changes with the project's files
export function WhatIf({ columns, send, run, show, results, setUp, answer, setAnswer, reads }) {
  const [offers, setOffers] = useState(null), [status, setStatus] = useState(null);
  const [draft, setDraft] = useKept("what if draft", null);
  const [picking, setPicking] = useState(false);
  const own = useRef(null);
  useEffect(() => {
    let stop = false;
    // both at once, so that the box does not push the rest down later; where the model is takes the server a moment longer
    Promise.all([api("whatif"), api("ask?quick=1")]).then(([o, s]) => {
      if (stop) return null;
      setOffers(o);
      setStatus((had) => (had && had.where && s.on ? had : s));
      return s.on ? api("ask").then((full) => { if (!stop) setStatus(full); }) : null;
    }).catch(() => {});
    return () => { stop = true; };
  }, [reads]);
  const start = (next) => { setPicking(false); setAnswer(null); setDraft({ ...EMPTY, ...next }); focusOn(() => own.current && own.current.querySelector(".wi-draft h3")); };
  const add = (of) => { setPicking(false); setDraft({ ...(draft || EMPTY), changes: [...(draft ? draft.changes : []), { of, by: "" }] }); };
  if (!offers || !offers.things.length) return null;
  const told = columns.find((c) => c.name === answer);
  const on = (r) => draft && !draft.question && JSON.stringify(r.changes) === JSON.stringify(draft.changes);
  return html`<section class=${`wi${draft ? " drafting" : ""}`} aria-label="What if" ref=${own}>
    <h2>What if…</h2>
    ${status && status.on ? html`<${AskBox} status=${status} setUp=${setUp} drafted=${({ draft: d, cannot, assumed, scenario }) => start({ ...d, cannot, assumed, scenario })} />` : null}
    <div class="wi-top"><div class="wi-ready" role="group" aria-label="Changes that are ready">
      ${offers.ready.map((r) => html`<button class=${`wi-pick${on(r) ? " on" : ""}`} key=${r.name} aria-pressed=${on(r) ? "true" : "false"} onClick=${() => on(r) ? setDraft(null) : start({ name: r.name, description: r.says, changes: r.changes })}>${r.says}</button>`)}
      <button class="wi-pick more" aria-expanded=${picking ? "true" : "false"} onClick=${() => setPicking(!picking)}>${offers.ready.length ? "Something else…" : "Pick what changes…"}</button></div></div>
    ${status && !status.on ? html`<${AskBox} status=${status} setUp=${setUp} />` : null}
    ${offers.no_skims ? html`<p class="mut sm">The times, fares and distances of this project come with its first run. Then they can change here too.</p>` : null}
    ${picking && !draft ? html`<${Pick} offers=${offers} pick=${(of) => start({ changes: [{ of, by: "" }] })} close=${() => setPicking(false)} />` : null}
    ${draft ? html`<${Draft} ...${{ draft, setDraft, offers, send, run, show, picking, setPicking, add, reads }} drop=${() => { setPicking(false); setDraft(null); }} />` : null}
    ${told ? html`<${Answer} column=${told} status=${status} results=${results} close=${() => setAnswer(null)} />` : null}
    ${draft || told ? null : html`<${Asked} columns=${columns} run=${run} tell=${setAnswer} />`}</section>`;
}

// One draft: each thing that it changes, by how much and to what; what is wrong with it; and the file that it would write
function Draft({ draft, setDraft, offers, send, run, show, picking, setPicking, add, drop, reads }) {
  const [got, setGot] = useState(null);  // what the server says of it: {of, said}
  const [wrong, setWrong] = useState(null), [busy, setBusy] = useState(false);
  const key = JSON.stringify([draft.name, draft.description, draft.question, draft.changes]);
  const full = draft.changes.filter((c) => c.by !== "");
  useEffect(() => {
    let over = false;
    const timer = setTimeout(() => api("edit", { op: "draft_scenario", dry: true, ...mineOf(draft), changes: full }).then(
      (said) => { if (!over) { setGot({ of: key, said }); setWrong(null); } }, (e) => { if (!over && !e.stopped) setWrong(String(e.message || e)); }), got ? 150 : 0);
    return () => { over = true; clearTimeout(timer); };
  }, [key, reads]);
  const said = got && got.said, sure = got && got.of === key;
  const known = (of) => offers.things.find((t) => t.id === of) || { id: of, name: of.slice(of.indexOf("/") + 1), says: of.slice(of.indexOf("/") + 1), note: "" };
  const about = (c) => (sure && said.changes.find((x) => x.of === c.of && x.by === String(c.by))) || null;
  // what was said of the draft before it changed is no longer so: choicegraph says it again, by its changes
  const edit = (changes) => setDraft({ ...draft, ...(draft.named ? {} : { name: "" }), description: "", assumed: [], changes });
  const change = (i, by) => edit( draft.changes.map((c, k) => k === i ? { ...c, by } : c));
  const ready = sure && full.length > 0 && !said.problems.length && !busy;
  const make = async (after) => {
    if (said.same) return after(said.same);
    setBusy(true);
    const out = await send({ op: "draft_scenario", ...mineOf(draft), changes: full });
    setBusy(false);
    if (!out) return;
    drop();
    after(out.name);
  };
  const others = said ? said.problems.filter((p) => !said.changes.some((c) => c.wrong === p)) : [];
  return html`<div class="wi-draft">
    <h3 tabindex="-1">${draft.question ? `“${draft.question}”` : draft.description || (said && full.length && said.description) || "Your change"}</h3>
    <${Notes} cannot=${draft.cannot} assumed=${draft.assumed} />
    ${draft.scenario ? html`<p>The scenario <span class="mono">${draft.scenario}</span> does this already. <button class="link" onClick=${() => { drop(); run(draft.scenario); }}>Run it</button></p>` : null}
    ${draft.question && !draft.changes.length && !draft.scenario ? html`<p>So there is nothing to run. Ask it another way, or pick what changes yourself.</p>` : null}
    <ul class="wi-changes">${draft.changes.map((c, i) => {
      const its = about(c), thing = (its && its.thing) || known(c.of);
      return html`<li key=${`${i} ${c.of}`}><div class="wi-what"><b>${soft(thing.says)}</b><small>${[thing.note && thing.note !== thing.name ? thing.note : "", thing.skims ? plural(thing.skims, "skim") : ""].filter(Boolean).join(", ")}</small></div>
        <${Amount} label=${thing.says} by=${c.by} put=${(by) => change(i, by)} skims=${c.of.startsWith("skims/")} />
        <div class="wi-becomes">${its && its.wrong ? html`<span class="warn">${sentence(its.wrong)}</span>` : its && its.now ? html`<span><s>${its.was}</s> <b>${its.now}</b></span>` : thing.base ? html`<span class="mut">now ${thing.base}</span>` : null}</div>
        <button class="link" aria-label=${`Take out ${thing.says}`} onClick=${() => draft.changes.length > 1 ? edit(draft.changes.filter((_, k) => k !== i)) : drop()}>Take out</button></li>`; })}</ul>
    <button class="link wi-more" aria-expanded=${picking ? "true" : "false"} onClick=${() => setPicking(!picking)}>${draft.changes.length ? "Change something more" : "Pick what changes"}</button>
    ${picking ? html`<${Pick} offers=${offers} not=${draft.changes.map((c) => c.of)} pick=${add} close=${() => setPicking(false)} />` : null}
    ${others.map((p) => html`<p class="warn">${sentence(p)}</p>`)}${wrong ? html`<p class="warn" role="alert">${sentence(wrong)}</p>` : null}
    ${sure && said.same ? html`<p>The scenario <span class="mono">${said.same}</span> says just this already.</p>` : said && full.length ? html`<div class="wi-names">
      <label>Call it <${Box} class="sbox left mono" aria-label="Name of the scenario" value=${said.name} save=${(name) => setDraft({ ...draft, name, named: true })} /></label>
      ${said.wrong_name ? html`<span class="warn">${sentence(said.wrong_name)}</span>` : null}
      <details><summary>See the file</summary><div class="mono wi-file">${said.file}</div><pre class="mono">${said.text}</pre></details></div>` : null}
    <div class="wi-do">${draft.changes.length ? html`<button class="btn strong" disabled=${!ready || Boolean(said.wrong_name && !said.same)} onClick=${() => make(run)}>Run it</button>
      ${sure && said.same ? null : html`<button class="btn" disabled=${!ready || Boolean(said.wrong_name)} onClick=${() => make(show)}>Keep it for later</button>`}` : null}
      <button class="link" onClick=${drop}>Drop it</button></div></div>`;
}

// how much: a press for the usual ones, and a box for another share, or a number
function Amount({ label, by, put, skims }) {
  const usual = AMOUNTS.some(([v]) => v === String(by));
  return html`<div class="wi-by"><div class="segs framed" role="group" aria-label=${`How much: ${label}`}>${AMOUNTS.map(([v, word]) => html`<button class=${`seg${String(by) === v ? " on" : ""}`} aria-pressed=${String(by) === v ? "true" : "false"} onClick=${() => put(v)}>${word}</button>`)}</div>
    <${Box} class="sbox" aria-label=${`Another change: ${label}`} placeholder=${skims ? "+10%" : "+10% or 25"} value=${usual ? "" : String(by)} save=${(v) => { if (v || !usual) put(v); }} /></div>`;
}

// The constants and the skims that a change can be of, by what they are. A single skim, or a pattern, is found by its name
function Pick({ offers, not = [], pick, close }) {
  const [find, setFind] = useState("");
  const box = useRef(null);
  useLayoutEffect(() => { box.current.scrollIntoView({ block: "nearest" }); box.current.querySelector("input").focus({ preventScroll: true }); }, []);
  const words = find.trim().toLowerCase();
  const things = offers.things.filter((t) => !not.includes(t.id) && [t.says, t.name, t.note].some((x) => x.toLowerCase().includes(words)));
  const named = words ? offers.skims.filter((n) => n.toLowerCase().includes(words) && !not.includes(`skims/${n}`)).map((n) => ({ id: `skims/${n}`, says: n, note: "one skim" })) : [];
  const typed = find.includes("*") ? [{ id: `skims/${find.trim()}`, says: find.trim(), note: "every skim of this name" }] : [];
  const all = [...typed, ...things, ...named];
  return html`<div class="wi-pickers" ref=${box} onKeyDown=${(e) => { if (e.key === "Escape") close(); }}>
    <div class="scn-find"><input class="sbox left wide" type="search" aria-label="What changes" placeholder="a cost, a speed, a time, a name" value=${find} onInput=${(e) => setFind(e.target.value)} /><button class="link" onClick=${close}>Close</button></div>
    <div class="scn-offers">${all.slice(0, MOST).map((t) => html`<button class="scn-offer" key=${t.id} onClick=${() => pick(t.id)}><b>${soft(t.says)}</b><small>${soft([t.base, t.note].filter(Boolean).join(", "))}</small></button>`)}
      ${all.length > MOST ? html`<p class="mut sm">and ${all.length - MOST} more: type a part of the name</p>` : !all.length ? html`<p class="mut sm">No constant and no skim has this in its name. A coefficient or a table changes in the sheet below, under Change something else.</p>` : null}</div></div>`;
}
