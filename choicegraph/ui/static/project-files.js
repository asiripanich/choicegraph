// The Files page of the Project screen: every file of the project, with how many of its lines are not as they were, the open one line
// by line, and its text to change as a whole (ui/files_page.py).
import { html, useContext, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, plural, Stopped, useDraft } from "./common.js";
import { FolderLine } from "./own-folder.js";

const FIRST = 1500;  // the lines of a long file that are drawn before the rest is asked for
export const fileAddress = (file) => ["project", "files", file].filter(Boolean).map(encodeURIComponent).join("/");
const folderOf = (file) => file.slice(0, file.lastIndexOf("/") + 1);

// the page that runs the app in a browser tab gives a way to keep the project (scripts/ui_tab/page.js); an installed app has it in a folder
export function Download() {
  const [busy, setBusy] = useState(false);
  if (!window.inTab) return null;
  const get = () => { setBusy(true); window.inTab.download().catch(() => {}).then(() => setBusy(false)); };
  return html`<p class="say"><button class="btn" disabled=${busy} onClick=${get}>${busy ? "Making the zip…" : "Download this project"}</button> <span class="mut sm">A zip without the runs, for choicegraph ui on your computer</span></p>`;
}

const stands = (f) => f.against ? f.changed ? `${plural(f.changed, "line")} not as in ${f.against}` : `As ${f.against} has it` :
  f.new ? "New, made in the app" : f.changed ? `${plural(f.changed, "line")} changed in the app` : "";

// file: the one in the address, "" for none; visit: goes to another; save(body, refused): sends an edit, null when it was refused
export function ProjectFiles({ file, visit, save, reads }) {
  const [all, setAll] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    let stop = false;
    api("files").then((f) => { if (!stop) { setAll(f); setError(null); } }, (e) => { if (!stop && !e.stopped) setError(String(e.message || e)); });
    return () => { stop = true; };
  }, [reads]);
  if (error) return html`<div class="notice" role="alert"><span>${error}</span></div>`;
  if (!all) return html`<p class="loading">Reading the files…</p>`;
  const first = all.files.find((f) => f.changed) || all.files[0];
  const open = all.files.find((f) => f.file === file) || (file ? null : first);
  const folders = [...new Set(all.files.map((f) => folderOf(f.file)))];
  return html`<div class="head"><h1>Settings files</h1><p class="mut say">What you change in the app is written in these files. A line that is not as it was is marked.</p>
      <dl class="pfacts"><div><dt>Name</dt><dd>${all.name}</dd></div>${all.extends.length ? html`<div><dt>Extends</dt><dd class="mono">${all.extends.join(", ")}</dd></div>` : null}${window.inTab ? null : html`<${FolderLine} folder=${all.folder} />`}</dl><${Download} /></div>
    ${all.error ? html`<div class="notice" role="alert"><span><b>A file does not read.</b> ${all.error}<br />Mend it here: pick it, and press Edit as text.</span></div>` : null}
    <div class=${`sheet pfiles${file ? " picked" : ""}`}>
      <nav class="plist" aria-label="Files of the project">${folders.map((folder) => html`<section key=${folder}>
        ${folder ? html`<h2 class="mono">${folder}</h2>` : null}
        ${all.files.filter((f) => folderOf(f.file) === folder).map((f) => html`<button key=${f.file} class="step pfile" aria-current=${open === f ? "true" : "false"} onClick=${() => visit(f.file)}>
          <span class="sl"><b class="mono">${f.file.slice(folder.length)}</b><small>${f.says}</small></span>
          ${f.changed ? html`<span class="nc" title=${`${plural(f.changed, "line")} changed`}>${f.changed}</span>` : null}</button>`)}</section>`)}</nav>
      ${open ? html`<${OneFile} key=${open.file} about=${open} reads=${reads} save=${save} toAll=${() => visit("")} />` :
        html`<div class="pview"><p class="loading">The project has no file ${file}.</p></div>`}</div>`;
}

function OneFile({ about, reads, save, toAll }) {
  const [f, setF] = useState(null);
  const [error, setError] = useState(null);
  const [opened, setOpened] = useState(null);  // the text as it was when "Edit as text" was pressed; null: it is only shown
  const [text, setText] = useState("");
  const [refused, setRefused] = useState(null);
  const [busy, setBusy] = useState(false);
  const [saves, setSaves] = useState(0);
  const [whole, setWhole] = useState(false);
  const lines = useRef(null);
  const stopped = useContext(Stopped);
  useDraft(opened !== null && text !== opened ? text : null, "text");
  useEffect(() => {
    let stop = false;
    api(`file?name=${encodeURIComponent(about.file)}`).then((got) => { if (!stop) { setF(got); setError(null); } }, (e) => { if (!stop && !e.stopped) setError(String(e.message || e)); });
    return () => { stop = true; };
  }, [about.file, reads, saves]);
  if (error) return html`<div class="pview"><p class="error" role="alert">${error}</p></div>`;
  if (!f) return html`<div class="pview"><p class="loading">Reading ${about.file}…</p></div>`;
  const edit = () => { setOpened(f.text); setText(f.text); setRefused(null); };
  const put = async () => {
    if (text === opened) { setOpened(null); return; }
    setBusy(true);
    setRefused(null);
    const out = await save({ op: "set_text", file: f.file, text, was: opened }, (e) => setRefused(String(e.message || e)));
    setBusy(false);
    if (out) { setOpened(null); setSaves((n) => n + 1); }
  };
  const next = () => {  // to the next changed line below the middle of the page, and from the last to the first
    const marked = [...lines.current.querySelectorAll(".pl.pnew, .pl.pold")].filter((l) => !(l.previousElementSibling && /pnew|pold/.test(l.previousElementSibling.className)));
    const box = lines.current.closest(".pview").getBoundingClientRect();
    const middle = (Math.max(box.top, 0) + Math.min(box.bottom, innerHeight)) / 2;
    const to = marked.find((l) => l.getBoundingClientRect().top > middle + 12) || marked[0];
    if (to) to.scrollIntoView({ block: "center" });
  };
  const rows = f.rows, shown = whole ? rows : rows.slice(0, FIRST);
  return html`<div class="pview" role="region" aria-label=${f.file}>
    <div class="pbar"><button class="link pback" onClick=${toAll}>All files</button><h2 class="mono">${f.file}</h2><span class="mut sm">${stands(f)}</span>
      <span class="right row-gap">${opened !== null ? html`<button class="btn strong" disabled=${busy || stopped} onClick=${put}>${busy ? "Checking…" : "Check and save"}</button><button class="btn" disabled=${busy} onClick=${() => setOpened(null)}>Cancel</button>` :
        html`${f.changed && !f.new ? html`<button class="btn" onClick=${next}>Next change</button>` : null}${f.why ? null : html`<button class="btn" disabled=${stopped} onClick=${edit}>Edit as text</button>`}`}</span></div>
    ${f.why ? html`<p class="mut sm pwhy">${f.why}</p>` : null}
    ${opened !== null ? html`<${TextBox} file=${f.file} text=${text} setText=${setText} refused=${refused} />` :
      html`<div class="plines" ref=${lines}>${shown.map(([n, t, mark], k) => html`<div class=${`pl ${mark && `p${mark}`}`} key=${k}><span class="pn">${n === null ? "was" : n}</span><span class="pt">${t || " "}</span></div>`)}
        ${shown.length < rows.length ? html`<p class="pmore"><button class="btn" onClick=${() => setWhole(true)}>Show the other ${plural(rows.length - shown.length, "line")}</button></p>` : null}</div>`}</div>`;
}

// the line that a refusal names, 0 for none: "line 3 ...", or "scenarios/dearer.yaml:3: ..."
function lineOf(said, file) {
  const at = said.lastIndexOf(`${file}:`), found = at < 0 ? null : said.slice(at + file.length + 1).match(/^(\d+)/);
  return Number((found || said.match(/\bline (\d+)/) || [])[1] || 0);
}

function TextBox({ file, text, setText, refused }) {
  const box = useRef(null), numbers = useRef(null);
  const bad = refused ? lineOf(refused, file) : 0;
  useLayoutEffect(() => { box.current.focus({ preventScroll: true }); box.current.setSelectionRange(0, 0); }, []);
  useEffect(() => {
    if (!bad) return;
    const lines = text.split("\n"), start = lines.slice(0, bad - 1).reduce((n, l) => n + l.length + 1, 0);
    box.current.focus({ preventScroll: true });
    box.current.setSelectionRange(start, start + (lines[bad - 1] || "").length);
    box.current.scrollTop = Math.max(0, (bad - 6) * box.current.scrollHeight / lines.length);
  }, [refused]);
  const count = text.split("\n").length;
  return html`${refused ? html`<p class="pbad" role="alert">${refused}</p>` : null}
    <div class="ptext"><div class="pnos" aria-hidden="true"><div ref=${numbers}>${Array.from({ length: count }, (_, k) => html`<span key=${k} class=${k + 1 === bad ? "bad" : ""}>${k + 1}</span>`)}</div></div>
      <textarea ref=${box} aria-label=${`The text of ${file}`} aria-invalid=${refused ? "true" : null} wrap="off" value=${text} onInput=${(e) => setText(e.target.value)}
        onScroll=${(e) => { numbers.current.style.transform = `translateY(${-e.target.scrollTop}px)`; }}></textarea></div>`;
}
