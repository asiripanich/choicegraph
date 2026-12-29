// What is asked before a scenario is made, starts from another one, or goes. The first two are forms under the sheet
// (scenarios-screen.js); a question that a click can't take back stands over the page.
import { html, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { and, api, plural, soft } from "./common.js";
import { isStudy } from "./scenarios-study.js";

export const mono = (name) => html`<span class="mono">${soft(name)}</span>`;
// some names of many, as words of a sentence
export const few = (names, most = 3) => and((names.length > most + 1 ? names.slice(0, most) : names).map(mono).concat(names.length > most + 1 ? [`${names.length - most} more`] : []));

// The menu of a scenario, under its ⋯, or at the bottom of a phone's screen. It lies over the page, as the sheet would cut off
// what reaches over its edge. of: the ref of what holds the ⋯; items: [words, what a press does, why it can't be pressed] or null for a line
export function Menu({ of, items, close }) {
  const own = useRef(null);
  const buttons = () => [...own.current.querySelectorAll("button:not(:disabled)")];
  useLayoutEffect(() => {
    const dots = of.current.querySelector(".scn-dots"), at = dots.getBoundingClientRect(), menu = own.current;
    if (menu.showPopover) menu.showPopover();
    menu.style.setProperty("--x", `${Math.max(8, Math.min(at.left - 8, innerWidth - menu.offsetWidth - 8))}px`);
    menu.style.setProperty("--y", `${Math.max(8, Math.min(at.bottom + 4, innerHeight - menu.offsetHeight - 8))}px`);
    const [first] = buttons();
    if (first) first.focus({ preventScroll: true });
    const moved = () => { const now = dots.getBoundingClientRect(); if (now.left !== at.left || now.top !== at.top) close(); };  // the ⋯ goes away under it
    addEventListener("scroll", moved, true);
    return () => removeEventListener("scroll", moved, true);
  }, []);
  const step = (e) => {
    const by = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (!by) return;
    const its = buttons(), to = its[(its.indexOf(document.activeElement) + by + its.length) % its.length];
    e.preventDefault();
    if (to) to.focus();
  };
  return html`<div class="scn-menu" role="menu" popover="manual" ref=${own} onKeyDown=${step}>${items.map((x) => !x ? html`<hr />` :
    html`<button role="menuitem" disabled=${Boolean(x[2])} title=${x[2] || ""} onClick=${x[1]}>${x[0]}</button>`)}</div>`;
}

// A question over the page: the keyboard stays in it, and Escape or a press beside it takes it back
export function Ask({ label, close, wide, children }) {
  const own = useRef(null);
  useLayoutEffect(() => { own.current.showModal(); }, []);
  return html`<dialog class=${`ask${wide ? " wide" : ""}`} ref=${own} aria-label=${label} onClose=${close} onClick=${(e) => { if (e.target === own.current) own.current.close(); }}><div>${children}</div></dialog>`;
}

// One of a few answers. options: [value, words, what it means]
export const Answers = ({ label, name, value, set, options }) => html`<div class="ask-ways" role="radiogroup" aria-labelledby=${`ask-${name}`}><h3 id=${`ask-${name}`}>${label}</h3>${options.map(([v, words, means]) =>
  html`<label><input type="radio" name=${name} value=${v} checked=${v === value} onChange=${() => set(v)} /><span>${words}</span>${means ? html`<small>${means}</small>` : null}</label>`)}</div>`;

// Delete a scenario, or a study: with what starts from it, or not. go(more): does it
export function DeleteIt({ c, go, close }) {
  const [others, setOthers] = useState("keep");
  const its = c.children || [], many = its.length > 1, runs = isStudy(c) ? c.saved ? 2 : 0 : c.runs.length;
  return html`<${Ask} label=${`Delete ${c.name}`} close=${close}>
    <h2>Delete ${mono(c.name)}?</h2>
    <p class="mut">${and(c.files.map(mono))} ${c.files.length > 1 ? "go" : "goes"}.${runs ? runs === 1 ? " Its saved run stays." : isStudy(c) ? " Its saved runs stay." : ` Its ${runs} saved runs stay.` : ""}</p>
    ${its.length ? html`<${Answers} label=${`${and(its).join("")} ${many ? "start" : "starts"} from it`} name="others" value=${others} set=${setOthers} options=${[
      ["keep", `Keep ${many ? "them" : "it"}, with the same numbers`, `What ${c.name} changes is written into ${many ? "each of them" : "it"}.`],
      ["too", `Delete ${many ? "them" : "it"} too`, "And whatever starts from there."]]} />` : null}
    <div class="ask-go"><button class="btn strong" onClick=${() => go(its.length ? { others } : {})}>Delete ${its.length && others === "too" ? "all of them" : "it"}</button><button class="btn" onClick=${close}>Keep it</button></div><//>`;
}

// what a scenario can start from: the project, or another one but for those left out
const From = ({ value, set, among, ...more }) => html`<select value=${value} onChange=${(e) => set(e.target.value)} ...${more}><option value="">the project</option>${among.map((n) => html`<option value=${n}>${n}</option>`)}</select>`;

export function Name({ value, word, of = "scenario", save, close, children, below }) {
  const [text, setText] = useState(value);
  const typed = useRef(false), own = useRef(null);
  useLayoutEffect(() => { own.current.focus(); own.current.select(); own.current.parentElement.scrollIntoView({ block: "nearest" }); }, []);
  useLayoutEffect(() => { if (!typed.current) setText(value); }, [value]);  // another one is offered with what is picked
  const go = () => { if (text.trim()) text.trim() === value && word === "Rename" ? close() : save(text.trim()); };
  return html`<div class="scn-naming"><input ref=${own} class="sbox left mono" aria-label=${`Name of the ${of}`} value=${text} onInput=${(e) => { typed.current = true; setText(e.target.value); }} onKeyDown=${(e) => { if (e.key === "Enter") go(); if (e.key === "Escape") { e.stopPropagation(); close(); } }} />
    ${children}<button class="btn strong" disabled=${!text.trim()} onClick=${go}>${word}</button><button class="link" onClick=${close}>Cancel</button>${below}</div>`;
}

// Let a scenario start from another one
export function StartFrom({ c, save, close }) {
  const [from, setFrom] = useState(c.extends);
  const box = useRef(null);
  useEffect(() => { box.current.querySelector("select").focus({ preventScroll: true }); box.current.scrollIntoView({ block: "nearest" }); }, []);
  return html`<div class="scn-naming" ref=${box} onKeyDown=${(e) => { if (e.key === "Escape") close(); }}>
    <label class="scn-like">${mono(c.name)} starts from <${From} value=${from} set=${setFrom} among=${c.starts} aria-label=${`What ${c.name} starts from`} /></label>
    <button class="btn strong" onClick=${() => from === c.extends ? close() : save(from)}>Do it</button><button class="link" onClick=${close}>Cancel</button>
    <p class="mut">What ${c.name} says itself stays. The rest comes from the one that it starts from.</p></div>`;
}

// kind: scenario or study. like: the one that it is a copy of; below: the name of the scenario that it starts from.
// begin(name): a study that has no range yet; done(id, words): the column that was made
export function NewScenario({ kind, columns, offers, like, below, send, done, begin, close }) {
  const names = columns.map((c) => c.name), alike = columns.filter((c) => c.kind === kind && !c.draft);  // both have their runs in runs/NAME
  const free = (stem, k = 1) => { let n = k; while (names.includes(n ? `${stem}_${n}` : stem)) n++; return n ? `${stem}_${n}` : stem; };
  const study = kind === "study";
  const [from, setFrom] = useState(study ? like ? like.id : "" : like ? like.extends : below || "");  // the id of a study, the name of a scenario
  const [folder, setFolder] = useState("");
  const [found, setFound] = useState(null);  // what a scenario made from the folder says
  const folders = study || like ? [] : offers.folders;
  useEffect(() => {
    if (!folder) { setFound(null); return; }
    let stop = false;
    api(`scenarios/folder?name=${encodeURIComponent(folder)}&from=${encodeURIComponent(from)}`).then((x) => { if (!stop) setFound(x); }, () => { if (!stop) setFound(null); });
    return () => { stop = true; };
  }, [folder, from]);
  const list = useRef(null);
  useLayoutEffect(() => { if (list.current) list.current.scrollIntoView({ block: "nearest" }); }, [found]);
  const save = async (name) => {
    if (study && !from && /^\w[\w.-]*$/.test(name) && !names.includes(name)) { begin(name); return; }
    const out = await send({ op: "new_scenario", name, ...(study ? from ? { like: from } : {} : { extends: from, ...(like ? { like: like.id } : folder ? { folder } : {}) }) });
    if (out) done(out.name);
  };
  const stem = like ? `${like.name}_copy` : folder ? folder.split("/").pop() : below || kind;
  const word = found && folder ? html`<ul class="scn-found" ref=${list} aria-label=${`What ${offers["inputs in"]}/${folder} has`}>
    ${Object.entries(found.inputs).map(([table, file]) => html`<li>${mono(table)} <span class="mono">${soft(file)}</span></li>`)}
    ${found.skims ? html`<li><span class="mono">skims</span> <span class="mono">${soft(found.skims)}</span></li>` : null}
    ${found.lacks.map((table) => html`<li class="no">${mono(table)} no file of this name: as in ${from || "the project"}</li>`)}</ul>` : null;
  return html`<${Name} value=${free(stem, like || folder ? 0 : 1)} word="Make it" of=${kind} save=${save} close=${close} below=${word}>
    ${study ? alike.length ? html`<label class="scn-like">It starts <select value=${from} onChange=${(e) => setFrom(e.target.value)}><option value="">with a first range</option>${alike.map((c) => html`<option value=${c.id}>as ${c.name}</option>`)}</select></label>` : null :
      html`${like ? html`<span class="scn-like">says what ${mono(like.name)} says</span>` : null}
        ${alike.length ? html`<label class="scn-like">${like ? "and starts" : "It starts"} from <${From} value=${from} set=${setFrom} among=${alike.map((c) => c.name)} /></label>` : null}
        ${folders.length ? html`<label class="scn-like">its data <select value=${folder} onChange=${(e) => setFolder(e.target.value)}><option value="">as ${from || "the project"} has it</option>${folders.map((f) => html`<option value=${f}>the folder ${offers["inputs in"]}/${f}/</option>`)}</select></label>` : null}`}<//>`;
}

// how many of a scenario's saved runs an edit has put out of date. runs: {name: what changed since, "" for nothing, null for nobody can say}
export function Runs({ c, runs }) {
  const old = Object.entries(runs || {}).filter(([n, why]) => why && c.runs.includes(n)), n = c.runs.length;
  if (!n) return html`<span class="mut sm">not run yet</span>`;
  if (!old.length) return html`<span class="mut sm">${plural(n, "saved run")}</span>`;
  const words = n === 1 ? "its run is out of date" : old.length === n ? `its ${n} runs are out of date` : `${n} saved runs, ${old.length} out of date`;
  return html`<span class="sm scn-old" title=${old[0][1]}>${words}</span>`;
}
