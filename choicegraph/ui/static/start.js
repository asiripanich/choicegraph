// The first page: the projects that were opened on this computer, and three ways to a new one: a starter, a project of one's own, or
// ActivitySim's configs. What it asks is in ui/start.py. A project opens in this window, at an address of its own.
import { html, render, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, first, focusOn, plural } from "./common.js";
import { whole } from "./compare-numbers.js";
import "./typed.js";

const MINE = "mine";  // in place of a starter: a project of one's own to start from
const NEXT = "#run";  // where a new project opens: the page says what is missing before a run

// Something asked of the server by a button: [busy, why not, do it]. It is done once at a time
function useAsked() {
  const [busy, setBusy] = useState(false), [why, setWhy] = useState("");
  const ask = async (path, body) => {
    setBusy(true);
    setWhy("");
    try { return await api(path, body); } catch (e) { setWhy(e.message); return null; } finally { setBusy(false); }
  };
  return [busy, why, ask, setWhy];
}
const Why = ({ text }) => text ? html`<p class="error" role="alert">${first(text)}</p>` : null;

function StartPage() {
  const [start, setStart] = useState(null), [error, setError] = useState("");
  useEffect(() => { api("start").then(setStart, (e) => setError(e.message)); }, []);
  if (error) return html`<div class="app"><div class="stopped"><h1>The first page can't be shown</h1><p class="error">${error}</p></div></div>`;
  if (!start) return html`<p class="loading">Looking for your projects…</p>`;
  return html`<div class="app"><header class="top"><span class="mark" aria-hidden="true"></span><span class="brand">choicegraph</span></header>
    <main class="st"><div class="st-cols"><${Open} start=${start} /><section aria-labelledby="st-new"><h1 id="st-new">Make a new one</h1>
      <${New} start=${start} /><${Import} start=${start} /></section></div></main></div>`;
}

// ---------------------------------------------------------------------- a project that is there
function Open({ start }) {
  const [recent, setRecent] = useState(start.recent), [browsing, setBrowsing] = useState(!start.recent.length), [busy, why, ask, setWhy] = useAsked();
  const open = async (folder) => {
    const out = await ask("start/open", { folder });
    if (out) location.assign(out.address);
  };
  const forget = async (folder) => {
    const out = await ask("start/forget", { folder });
    if (out) setRecent(out.recent);
  };
  return html`<section aria-labelledby="st-open"><h1 id="st-open">Open a project</h1>
    ${recent.length ? html`<ul class="st-recent">${recent.map((p) => html`<li key=${p.path}><button class="st-project" disabled=${busy} onClick=${() => open(p.path)}><b>${p.name}</b><span class="mut">${ago(p.when)}</span><small class="mono">${p.shown}</small></button>
      <button class="link st-forget" aria-label=${`Take ${p.name} off this list`} title="Take it off this list. Its folder stays." onClick=${() => forget(p.path)}>×</button></li>`)}</ul>` : html`<p class="mut">Projects that you open are listed here.</p>`}
    <button class="btn" aria-expanded=${browsing} onClick=${() => { setWhy(""); setBrowsing(!browsing); }}>Another folder…</button>
    ${browsing ? html`<${Folders} at=${start.here} busy=${busy} pick=${open} can=${(f) => f.project} act="Open this project" lacks="This folder holds no project. A project has a project.yaml." />` : null}
    <${Why} text=${why} /></section>`;
}

function ago(when) {
  const day = (s) => new Date(s).setHours(0, 0, 0, 0), days = Math.round((day(Date.now()) - day(when * 1000)) / 86400000);
  return days <= 0 ? "today" : days === 1 ? "yesterday" : new Date(when * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "long", ...(days > 300 ? { year: "numeric" } : {}) });
}

// ---------------------------------------------------------------------- the folders that the server sees
// It may stand inside a form, so none of its buttons sends one. at: where to begin; can(folder): whether it may be picked; act: what the button says; lacks: why a folder can't be
function Folders({ at, can, act, lacks, pick, busy }) {
  const [here, setHere] = useState(null), [typed, setTyped] = useState(at), [, why, ask] = useAsked(), list = useRef(null);
  const go = async (path) => {
    const out = await ask(`start/folder?path=${encodeURIComponent(path)}`);
    if (!out) return;
    setHere(out);
    setTyped(out.shown);
    if (list.current) list.current.scrollTop = 0;
  };
  useEffect(() => { go(at); }, []);
  return html`<div class="st-folders">
    <div class="st-typed"><input class="txt" aria-label="Folder" value=${typed} onInput=${(e) => setTyped(e.target.value)} onKeyDown=${(e) => { if (e.key === "Enter") { e.preventDefault(); go(typed); } }} /><button type="button" class="btn" onClick=${() => go(typed)}>Go</button></div>
    <${Why} text=${why} />
    ${here ? html`<ul ref=${list} aria-label=${`Folders in ${here.shown}`}>
        ${here.up ? html`<li><button type="button" onClick=${() => go(here.up)}><span aria-hidden="true">↑</span> The folder above</button></li>` : null}
        ${here.folders.map((f) => html`<li key=${f.path}><button type="button" onClick=${() => go(f.path)}><span class="mono">${f.name}</span>${f.project ? html`<span class="chip good">project</span>` : f.configs ? html`<span class="chip">ActivitySim configs</span>` : null}</button></li>`)}
        ${here.folders.length ? null : html`<li class="mut">No folders in it.</li>`}${here.more ? html`<li class="mut">And ${whole(here.more)} more: type the path.</li>` : null}</ul>
      <div class="row-gap"><button type="button" class="btn strong" disabled=${busy || !can(here)} onClick=${() => pick(here.shown)}>${act}</button>${can(here) ? null : html`<span class="mut sm">${lacks}</span>`}</div>` : null}
  </div>`;
}

// A folder that is typed, or picked under it
function FolderBox({ label, hint, value, set, start, can = () => true, act = "Use this folder", lacks = "" }) {
  const [browsing, setBrowsing] = useState(false);
  return html`<div class="st-field"><label><span>${label}</span><input class="txt" value=${value} placeholder=${hint} onInput=${(e) => set(e.target.value)} /></label>
    <button type="button" class="btn" aria-expanded=${browsing} aria-label=${`Browse: ${label}`} onClick=${() => setBrowsing(!browsing)}>Browse</button>
    ${browsing ? html`<${Folders} at=${value || start.here} can=${can} act=${act} lacks=${lacks} pick=${(path) => { set(path); setBrowsing(false); }} />` : null}</div>`;
}
const Named = ({ value, set, hint }) => html`<div class="st-field"><label><span>Name</span><input class="txt" value=${value} placeholder=${hint} onInput=${(e) => set(e.target.value)} /></label></div>`;

// ---------------------------------------------------------------------- a new project
function New({ start }) {
  const [from, setFrom] = useState(start.starters.length ? start.starters[0].ref : MINE), [mine, setMine] = useState("");
  const [extend, setExtend] = useState(true), [name, setName] = useState(""), [folder, setFolder] = useState(start.here), [busy, why, ask] = useAsked();
  const starter = start.starters.find((s) => s.ref === from), source = starter ? starter.ref : mine;
  const make = async (e) => {
    e.preventDefault();
    const out = await ask("start/new", { name, folder, source, extend });
    if (out) location.assign(out.address + NEXT);
  };
  const way = (on, head, says) => html`<label class="st-way"><input type="radio" name="st-way" checked=${extend === on} onChange=${() => setExtend(on)} /><span><b>${head}</b><small>${says}</small></span></label>`;
  return html`<form class="ccard st-card" aria-labelledby="st-starter" onSubmit=${make}><h2 id="st-starter">From a starter</h2>
    <div class="cviews" role="group" aria-label="Start from">${start.starters.map((s) => html`<button type="button" key=${s.ref} aria-pressed=${from === s.ref} onClick=${() => setFrom(s.ref)}>${s.name.toUpperCase()}</button>`)}
      <button type="button" aria-pressed=${from === MINE} onClick=${() => setFrom(MINE)}>A project of mine</button></div>
    ${starter ? html`<p class="mut">${starter.says}</p>` : html`<${FolderBox} label="Project" hint="its folder" value=${mine} set=${setMine} start=${start} can=${(f) => f.project} lacks="This folder holds no project." />`}
    <${Named} value=${name} set=${setName} hint="my_region" /><${FolderBox} label="In the folder" value=${folder} set=${setFolder} start=${start} />
    <fieldset class="st-ways"><legend class="sr-only">What the new project holds</legend>
      ${way(true, "Only what you change", starter ? "The rest is read from the starter, with its later fixes." : "The rest is read from that project, as it is then.")}${way(false, "A copy of every file", "All of it is yours to change, and nothing changes by itself.")}</fieldset>
    <button class="btn strong" disabled=${busy || !name.trim() || !source.trim()}>${busy ? "Making it…" : "Make it"}</button><${Why} text=${why} /></form>`;
}

// ---------------------------------------------------------------------- from ActivitySim
function Import({ start }) {
  const [configs, setConfigs] = useState([""]), [name, setName] = useState(""), [folder, setFolder] = useState(start.here), [busy, why, ask] = useAsked(), [made, setMade] = useState(null);
  const at = (i, path) => setConfigs(configs.map((c, k) => k === i ? path : c));
  const go = async (e) => {
    e.preventDefault();
    const out = await ask("start/import", { name, folder, configs });
    if (out) setMade(out);
  };
  if (made) return html`<${Imported} made=${made} name=${name} />`;
  return html`<form class="ccard st-card" aria-labelledby="st-asim" onSubmit=${go}><h2 id="st-asim">From ActivitySim</h2>
    <p class="mut">Its configs become a project. ActivitySim itself is not needed.</p>
    ${configs.map((path, i) => html`<${FolderBox} key=${i} label=${i ? "Then look in" : "Configs folder"} hint="the one with settings.yaml" value=${path} set=${(p) => at(i, p)} start=${start} can=${(f) => i > 0 || f.configs} lacks="This folder has no settings.yaml." />`)}
    <button type="button" class="link st-more" onClick=${() => setConfigs([...configs, ""])}>+ Another configs folder</button>
    <${Named} value=${name} set=${setName} hint="our_region" /><${FolderBox} label="In the folder" value=${folder} set=${setFolder} start=${start} />
    <button class="btn strong" disabled=${busy || !name.trim() || !configs[0].trim()}>${busy ? "Importing…" : "Import it"}</button><${Why} text=${why} /></form>`;
}

// What came over, and what is left to write by hand
function Imported({ made, name }) {
  const head = useRef(null);
  useEffect(() => { focusOn(() => head.current); }, []);
  const { left, models, notes } = made, done = !left.length && !models.length;
  return html`<section class="ccard st-card st-done" aria-labelledby="st-made"><h2 id="st-made" ref=${head} tabindex="-1">${name} is made</h2>
    <p>${plural(made.steps, "step")}. ${done ? html`<span class="fits">✓ All ${whole(made.rows)} rows came over.</span>` : `${whole(made.converted)} of ${whole(made.rows)} rows came over.`}</p>
    ${models.length ? html`<h3>${plural(models.length, "model")} did not come over</h3><ul>${models.map((m) => html`<li key=${m.model}><b class="mono">${m.model}</b><small>${m.why}</small></li>`)}</ul>` : null}
    ${left.length ? html`<h3>${plural(left.length, "row")} left to write by hand</h3><ul>${left.map((r, i) => html`<li key=${i}><b class="mono">${r.model}</b> ${r.says}<small class="mono">${r.expression}</small><small>${r.why}</small></li>`)}</ul>` : null}
    ${made.unfinished ? html`<p>The project does not run until these are written. Its Models tab names them.</p>` : null}
    ${notes.length ? html`<details><summary>${plural(notes.length, "note")}</summary><ul>${notes.map((n) => html`<li key=${n}>${n}</li>`)}</ul></details>` : null}
    <p class="mut sm">All of it is in <span class="mono">import_report.md</span>, in the project's folder.</p>
    <a class="btn strong" href=${made.address + NEXT}>Open the project</a></section>`;
}

render(html`<${StartPage} />`, document.getElementById("app"));
