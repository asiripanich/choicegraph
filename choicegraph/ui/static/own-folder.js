// The button that opens the project's folder in Finder, File Explorer or the file manager of Linux (ui/open_folder.py): a small one beside
// the project's name, and one with its words and the path on the page Settings files. Where the folder can't be opened, the path to copy.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, useAway } from "./common.js";

const TOLD = 2500;  // ms that a button says that the folder is open: its window may be behind this one
const DONE = html`<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 8.6l3.3 3.3L13 5" /></svg>`;
const ICON = html`<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M1.7 12.8V3.4h4.2l1.5 1.8h6.9v7.6z" /></svg>`;

// [why it did not open, "" while nothing is wrong; whether it is being opened; whether it just was; open it; forget why]
function useFolder(folder) {
  const [why, setWhy] = useState(""), [busy, setBusy] = useState(false), [done, setDone] = useState(0);
  useEffect(() => {
    if (!done) return;
    const over = setTimeout(() => setDone(0), TOLD);
    return () => clearTimeout(over);
  }, [done]);
  const open = async () => {
    setWhy(folder.why);
    if (folder.why) return;
    setBusy(true);
    try { await api("folder", {}); setDone(Date.now()); } catch (e) { setWhy(e.message); } finally { setBusy(false); }
  };
  return [why, busy, Boolean(done), open, () => setWhy("")];
}

function CopyPath({ path }) {
  const [done, setDone] = useState("");
  const copy = async () => { try { await navigator.clipboard.writeText(path); setDone("Copied"); } catch (e) { setDone("Select it to copy"); } };
  return html`<button class="btn" onClick=${copy}>${done || "Copy path"}</button>`;
}

export function FolderButton({ folder }) {
  const [why, busy, done, open, forget] = useFolder(folder), box = useRef(null);
  useAway(box, (escaped) => {
    if (escaped && box.current.querySelector(".pop")) box.current.querySelector("button").focus();
    forget();
  });
  return html`<span class="ofolder" ref=${box}>
    <button type="button" class="look-open" aria-label="Open folder" title=${`Open folder\n${folder.shown}`} aria-expanded=${why ? "true" : null} disabled=${busy} onClick=${() => why ? forget() : open()}>${done ? DONE : ICON}</button><span class="sr-only" role="status">${done ? "Opened" : ""}</span>
    ${why ? html`<div class="pop" role="alert"><p>${why}</p><p class="mono">${folder.shown}</p><${CopyPath} path=${folder.path} /></div>` : null}</span>`;
}

export function FolderLine({ folder }) {
  const [why, busy, done, open] = useFolder(folder), no = folder.why || why;
  return html`<div class="pfolder"><dt>Folder</dt><dd><span class="mono" title=${folder.path}>${folder.shown}</span> ${no ? html`<${CopyPath} path=${folder.path} />` : html`<button class="btn" disabled=${busy} onClick=${open}>${done ? "Opened" : "Open folder"}</button>`}
    ${no ? html`<small class="mut" role=${why ? "alert" : null}>${no}</small>` : null}</dd></div>`;
}
