// The list of the scenarios, at the left of their sheet or over a phone's page: the tree that they make, which folds, with the studies
// after it. The sheet has a column for each one that is ticked. It is there by itself once there are more than FEW, and while
// one has no column; before that every scenario has one, and a button opens the list.
import { html, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { kept, plural, soft, useKept, usePhone } from "./common.js";
import { isStudy } from "./scenarios-study.js";

export const FEW = 6;  // as many have a column each with nothing picked
const YEAR = 365 * 24 * 60 * 60, MOST = 2000;  // the letters that a cookie may have: a longer choice is forgotten as the app is closed

// What somebody ticked is kept for the project in a cookie, as light or dark is (light-dark.js says why)
const cookieOf = (folder) => `choicegraph-scenarios-${[...folder].reduce((n, x) => (n * 31 + x.codePointAt(0)) >>> 0, 7).toString(36)}`;
function recall(folder) {
  const had = document.cookie.split("; ").find((x) => x.startsWith(`${cookieOf(folder)}=`));
  return had ? had.slice(had.indexOf("=") + 1).split(",").filter(Boolean) : null;
}
function remember(folder, ids) {
  const text = ids.join(",");
  document.cookie = `${cookieOf(folder)}=${text.length > MOST ? "" : text}; path=/; max-age=${text.length > MOST ? 0 : YEAR}; SameSite=Lax`;
}

// The ids that have a column while nobody has picked: all of a few, else the first that start from the project
export function usual(columns) {
  if (columns.length <= FEW) return columns.map((c) => c.id);
  const first = columns.filter((c) => !isStudy(c) && c.depth === 1);
  return (first.length ? first : columns).slice(0, FEW).map((c) => c.id);
}

// Which columns show, and show(ids), which picks them. A scenario that came since the last pick shows too, such as one that a calibration kept
export function useShown(folder, columns) {
  const key = `scenarios shown ${folder}`, [, draw] = useState(0);
  if (!kept.has(key) && columns.length) {
    const ids = recall(folder);
    kept.set(key, ids && { ids, known: columns.map((c) => c.id) });
  }
  const picked = kept.get(key), all = columns.map((c) => c.id);
  const fresh = picked ? all.filter((id) => !picked.known.includes(id)) : [];
  const ids = new Set(picked ? [...picked.ids, ...(fresh.length <= FEW ? fresh : [])] : usual(columns));
  const show = (next) => {
    kept.set(key, { ids: next, known: [...all, ...next] });
    remember(folder, next);  // one that was just made is not in `all` yet
    draw((n) => n + 1);
  };
  return { shown: columns.filter((c) => ids.has(c.id)), show, picked: Boolean(picked) };
}

// The scenarios that one starts from, the nearest first
export function startsFrom(columns, c) {
  const out = [];
  for (let at = c; at; out.push(at)) {
    at = columns.find((x) => !isStudy(x) && x.name === at.extends);
    if (!at || out.includes(at) || at === c) break;
  }
  return out;
}

// How deep each scenario of the sheet stands below the others that have a column
export const depthsOf = (columns, shown) => shown.filter((c) => !isStudy(c)).map((c) => 1 + startsFrom(columns, c).filter((x) => shown.includes(x)).length);

// What the button says that opens it
export const shownOf = (columns, shown) => shown.length < columns.length ? `${shown.length} of ${columns.length} shown` : "Choose scenarios";

// columns: all of them; shown: those with a column; show(ids); asked: somebody opened it, so the keyboard goes there; close: puts the list away
export function ScenarioList({ columns, shown, show, asked, close }) {
  const phone = usePhone(), over = useRef(null), begins = useRef(null), [find, setFind] = useState("");
  const under = (c) => columns.filter((x) => !isStudy(x) && startsFrom(columns, x).includes(c));
  const on = new Set(shown.map((c) => c.id));
  // a branch that has nothing in the sheet is folded at first
  const [folded, setFolded] = useKept("scenarios folded", null);
  const shut = folded || columns.filter((c) => !isStudy(c) && under(c).length && ![c, ...under(c)].some((x) => on.has(x.id))).map((c) => c.id);
  useEffect(() => { if (!folded) setFolded(shut); }, []);
  useLayoutEffect(() => { if (phone && over.current) over.current.showModal(); }, [phone]);
  useEffect(() => { if (asked) begins.current.focus(); }, []);
  const words = find.trim().toLowerCase(), hit = (c) => `${c.name} ${c.says}`.toLowerCase().includes(words);
  const hits = words ? columns.filter((c) => !c.draft && hit(c)) : [];
  const allOn = hits.every((c) => on.has(c.id));
  const seen = columns.filter((c) => words ? hit(c) || !isStudy(c) && under(c).some(hit) : isStudy(c) || !startsFrom(columns, c).some((x) => shut.includes(x.id)));
  const tick = (c) => show(on.has(c.id) ? [...on].filter((id) => id !== c.id) : [...on, c.id]);
  const fold = (c) => setFolded(shut.includes(c.id) ? shut.filter((id) => id !== c.id) : [...shut, c.id]);
  const line = (c) => {
    const its = isStudy(c) ? [] : under(c), isShut = !words && shut.includes(c.id), n = its.filter((x) => on.has(x.id)).length;
    return html`<li key=${c.id} class=${`${on.has(c.id) ? "on" : ""}${words && !hit(c) ? " way" : ""}`} style=${`--d:${isStudy(c) ? 1 : c.depth}`}>
      ${its.length && !words ? html`<button class="scn-twist" aria-expanded=${isShut ? "false" : "true"} aria-label=${`What starts from ${c.name}`} onClick=${() => fold(c)}></button>` : html`<i></i>`}
      <label title=${c.draft ? "It has a column until it has its first range" : c.says || null}><input type="checkbox" aria-label=${`Show ${c.name}`} checked=${on.has(c.id)} disabled=${Boolean(c.draft)} onChange=${() => tick(c)} /><span>${soft(c.name)}</span></label>
      ${isShut ? html`<button class="scn-in-it" aria-hidden="true" tabindex="-1" onClick=${() => fold(c)}>${its.length} in it${n ? `, ${n} shown` : ""}</button>` : null}</li>`;
  };
  const scenarios = seen.filter((c) => !isStudy(c)), studies = seen.filter(isStudy);
  const all = html`<div class="scn-list-top"><div><b tabindex="-1" autofocus ref=${begins}>${shown.length} of ${columns.length} shown</b>
      ${words ? hits.length ? html`<button class="link sm" onClick=${() => show(allOn ? [...on].filter((id) => !hits.some((c) => c.id === id)) : [...new Set([...on, ...hits.map((c) => c.id)])])}>${allOn ? "Hide" : "Add"} ${hits.length > 1 ? `these ${hits.length}` : "it"}</button>` : null :
        shown.length ? html`<button class="link sm" onClick=${() => show([])}>Show none</button>` : null}
      <button class="link sm" onClick=${() => phone ? over.current.close() : close()}>Close</button></div>
      <input type="search" class="sbox left" aria-label="Find a scenario" placeholder="Find a scenario" value=${find} onInput=${(e) => setFind(e.target.value)} /></div>
    <div class="scn-list-its">${scenarios.length ? html`<ul aria-label="Scenarios to show">${scenarios.map(line)}</ul>` : null}
      ${studies.length ? html`<h2>Uncertainty studies</h2><ul aria-label="Studies to show">${studies.map(line)}</ul>` : null}
      ${seen.length ? null : html`<p class="mut">None has “${find.trim()}” in its name or in what it says it is.</p>`}</div>`;
  if (!phone) return html`<aside class="scn-list" aria-label="Choose scenarios">${all}</aside>`;
  return html`<dialog class="scn-list" ref=${over} aria-label="Choose scenarios" onClose=${close}>${all}
    <div class="scn-list-go"><button class="btn strong" onClick=${() => over.current.close()}>${shown.length ? `Show ${plural(shown.length, "column")}` : "Done"}</button></div></dialog>`;
}
