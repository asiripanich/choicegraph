// The Project screen: the settings that hold for every run of the project, one page at a time (ui/settings_pages.py),
// and the files that hold them (project-files.js).
import { html, useCallback, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { ChangeLog } from "./change-log.js";
import { api, Fold } from "./common.js";
import { Always, ConnectToAI } from "./connect-to-ai.js";
import { DataCheck } from "./data-check.js";
import { DataPage, Fetches } from "./project-data.js";
import { DiskSpace } from "./project-disk.js";
import { fileAddress, ProjectFiles } from "./project-files.js";
import { AddRow, Rows, useSet } from "./setting.js";
import { TableList, TablePage } from "./tables.js";

// a group of pages, by what somebody came to do, and its pages
const GROUPS = [["Inputs", [
  ["data", "Input tables", "files, matched columns"],
  ["skims", "Skims", "files, factors, small zones"],
  ["maps", "Map layers", "zone shapes, network"],
]], ["Model", [
  ["constants", "Constants and options", "values read by name"],
  ["tables", "Tables and columns", "types, codes, links, checks"],
  ["simulation", "Choice simulation", "method, seed, no alternative"],
]], ["Runs", [
  ["size", "Run size and speed", "households, memory, cores"],
  ["keep", "Saved outputs", "choices, checkpoints, folder"],
  ["disk", "Disk space", "what runs take, free some"],
]], ["AI assistant", window.inTab ? [] : [  // a tab has no server that an assistant could reach
  ["ai", "Connect to AI", "setup, what it may read"],
]], ["Files", [
  ["files", "Settings files", "the files themselves"],
  ["log", "Change log", "who changed what, go back"],
]]].filter(([, pages]) => pages.length);
export const PAGES = GROUPS.flatMap(([, pages]) => pages);
const OWN = ["files", "disk", "log"];  // the pages that are no rows of settings

// name: the open page; file: of the Files page, the open file; visit: goes to an address; post: sends an edit; reads: the times the project was read; open: a step
export function ProjectScreen({ name, file, visit, changes, post, undo, reads, open, notices, bar }) {
  const [page, setPage] = useState(null);  // as it was last read
  const [error, setError] = useState(null);
  const [folded, setFolded] = useState(true);  // on a phone the list of pages is folded away until it is asked for
  const [asks, setAsks] = useState(0);  // a page that has its files read once more
  const again = useCallback(() => setAsks((n) => n + 1), []);
  const edits = useRef(0);
  const shown = (p) => { edits.current++; setPage(p); };
  useEffect(() => {
    if (OWN.includes(name)) return;
    let stop = false;
    const asked = edits.current;  // an edit meanwhile answers with a newer page
    api(`settings?page=${encodeURIComponent(name)}`).then((p) => { if (!stop && edits.current === asked) { setPage(p); setError(null); } },
      (e) => { if (!stop && !e.stopped) setError(String(e.message || e)); });
    return () => { stop = true; };
  }, [name, reads, asks]);
  const set = useSet(post, name, shown);
  const here = page && page.page === name ? page : null;
  const [top, table] = name.split("/");  // tables/persons
  const files = here ? [...new Set([...here.groups.flatMap((g) => [...g.rows.map((r) => r.file), ...(g.add ? [g.add.file] : [])]), ...(here.tables || here.skims ? ["project.yaml"] : [])])].sort((a, b) => (a === "local.yaml") - (b === "local.yaml")) : [];
  const at = PAGES.findIndex(([id]) => id === top);
  return html`<div class="cols">
    <aside class=${`rail folds${folded ? "" : " shown"}`} aria-label="Project settings">
      <${Fold} name="Project settings" at=${`${at + 1} of ${PAGES.length}`} shown=${!folded} show=${(on) => setFolded(!on)} />
      <h2>Project settings</h2><p class="hint">They hold for every run.</p>
      <div class="list">${GROUPS.map(([group, pages]) => html`<h3 class="rgroup" key=${group}>${group}</h3>${pages.map(([id, title, says]) => html`<button class="step spage" key=${id} aria-current=${id === top ? "true" : "false"} onClick=${() => { setFolded(true); visit(`project/${id}`); }}>
        <span class="sl"><b>${title}</b><small>${says}</small></span>${changes.counts[`page:${id}`] ? html`<span class="nc" title=${`${changes.counts[`page:${id}`]} changed here`}>${changes.counts[`page:${id}`]}</span>` : null}</button>
        ${id === "tables" && top === id && page && page.page.split("/")[0] === id ? html`<${TableList} page=${page} name=${table || page.table} changes=${changes} visit=${(to) => { setFolded(true); visit(`project/${to}`); }} />` : null}`)}`)}</div>
    </aside>
    <main class="page">
      ${notices}
      ${name === "files" ? html`<${ProjectFiles} file=${file} visit=${(to) => visit(fileAddress(to))} save=${post} reads=${reads} />` : name === "disk" ? html`<${DiskSpace} reads=${reads} />` : name === "log" ? html`<${ChangeLog} key=${file} finds=${file} reads=${reads} post=${post} />` : html`${error ? html`<div class="notice" role="alert"><span>${error}</span></div>` : null}
      ${here ? html`<div class="head"><h1>${here.title}</h1><p class="mut say">${here.says}</p></div>
        ${top === "tables" ? html`<${TablePage} key=${here.table} page=${here} changes=${changes} post=${post} shown=${shown} undo=${undo} open=${open} visit=${(to) => visit(`project/${to}`)} said=${setError} />` : html`<div class="sheet settings">
          ${top === "data" || top === "skims" ? html`<${DataCheck} reads=${reads} />` : null}
          ${here.tables || here.skims || here.for_maps ? html`<${DataPage} page=${here} reads=${reads} changes=${changes} post=${post} shown=${shown} undo=${undo} set=${set} open=${open} again=${again} />` : null}
          ${top === "ai" ? html`<${ConnectToAI} />` : null}
          ${here.groups.map((g) => html`<section key=${g.title}>
          ${g.title ? html`<div class="shead"><h2>${g.title}</h2><span class="mut sm">${g.says}</span></div>` : null}
          ${here.always ? html`<${Always} says=${here.always} />` : null}
          <${Rows} rows=${g.rows} changes=${changes} set=${set} undo=${undo} open=${open} />
          ${g.add ? html`<${AddRow} key=${name} add=${g.add} names=${g.rows.map((r) => r.path[g.add.path.length])} page=${name} post=${post} shown=${shown} />` : null}</section>`)}
          ${here.fetches ? html`<${Fetches} rows=${here.fetches} changes=${changes} set=${set} undo=${undo} open=${open} post=${post} shown=${shown} />` : null}
          <p class="mut sm sfile">Saved in ${files.map((f, i) => html`${i ? i === files.length - 1 ? " and " : ", " : ""}<span class="mono">${f}</span>`)}.${top === "ai" ? " Your assistant keeps the setup, on this computer." : ""}</p></div>`}` : error ? null : html`<p class="loading">Reading the settings…</p>`}`}
      ${name === "disk" || name === "log" ? null : bar}
    </main></div>`;
}
