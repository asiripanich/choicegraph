// A folder of the computer that the server runs on: typed, or picked among those that it sees (ui/first_page.py). The first page asks for
// one to open a project or to make one, and the page against ActivitySim for the run's output.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, first } from "./common.js";
import { whole } from "./compare-numbers.js";

// Something asked of the server by a button: [busy, why not, do it]. It is done once at a time
export function useAsked() {
  const [busy, setBusy] = useState(false), [why, setWhy] = useState("");
  const ask = async (path, body) => {
    setBusy(true);
    setWhy("");
    try { return await api(path, body); } catch (e) { setWhy(e.message); return null; } finally { setBusy(false); }
  };
  return [busy, why, ask, setWhy];
}
export const Why = ({ text }) => text ? html`<p class="error" role="alert">${first(text)}</p>` : null;

// It may stand inside a form, so none of its buttons sends one. at: where to begin; can(folder): whether it may be picked; act: what the button says; lacks: why a folder can't be
export function Folders({ at, can, act, lacks, pick, busy }) {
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
        ${here.folders.map((f) => html`<li key=${f.path}><button type="button" onClick=${() => go(f.path)}><span class="mono">${f.name}</span>${f.project ? html`<span class="chip good">project</span>` : f.run ? html`<span class="chip">ActivitySim run</span>` : f.configs ? html`<span class="chip">ActivitySim configs</span>` : null}</button></li>`)}
        ${here.folders.length ? null : html`<li class="mut">No folders in it.</li>`}${here.more ? html`<li class="mut">And ${whole(here.more)} more: type the path.</li>` : null}</ul>
      <div class="row-gap"><button type="button" class="btn strong" disabled=${busy || !can(here)} onClick=${() => pick(here.shown)}>${act}</button>${can(here) ? null : html`<span class="mut sm">${lacks}</span>`}</div>` : null}
  </div>`;
}

// A folder that is typed, or picked under it
export function FolderBox({ label, hint, value, set, here, can = () => true, act = "Use this folder", lacks = "" }) {
  const [browsing, setBrowsing] = useState(false);
  return html`<div class="st-field"><label><span>${label}</span><input class="txt" value=${value} placeholder=${hint} onInput=${(e) => set(e.target.value)} /></label>
    <button type="button" class="btn" aria-expanded=${browsing} aria-label=${`Browse: ${label}`} onClick=${() => setBrowsing(!browsing)}>Browse</button>
    ${browsing ? html`<${Folders} at=${value || here} can=${can} act=${act} lacks=${lacks} pick=${(path) => { set(path); setBrowsing(false); }} />` : null}</div>`;
}
