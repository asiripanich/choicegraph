// The tree on the Scenarios sheet. The lines over the heads hang each scenario on the one that it starts from, which stands
// before it. A value is a band of cells: from the scenario that says it to those after it that take it. And what stands under
// a cell while the keyboard is in it: whose value it is, and what typing does.
import { html, useLayoutEffect, useRef } from "./vendor/preact-htm.js";
import { and, soft } from "./common.js";

const nameOf = (id) => id.slice(id.indexOf("/") + 1);

// Whose value a scenario has in a row: its own name, that of one that it starts from, or "" for the project
export const ownerOf = (r, id) => !r ? "" : r.cells[id] ? nameOf(id) : ((r.below || {})[id] || {}).from || "";
// The value that it has there
export const valueOf = (r, id) => wordOf(r, (r.cells[id] || (r.below || {})[id] || { text: r.base }).text);
// A value as the page says it: a shadow pricing method has a name beside what the file holds
export const wordOf = (r, value) => (new Map((r.control || {}).choices && r.control.kind === "method" ? r.control.choices : []).get(value)) || value;
// The scenarios that take a row's value from this one
export const takersOf = (sheet, id, name) => {
  const r = sheet.rows.find((x) => x.id === id);
  return !r ? [] : Object.entries(r.below || {}).filter(([, x]) => x.from === name).map(([c]) => nameOf(c));
};

// The row of the same thing for one group of people, or for everybody ("")
export function forGroup(r, group) {
  const at = r.part === "skims" ? ["skims", "times", r.name] : [r.part, r.name];
  return { ...r, id: `${r.part}/${r.name}${group ? `@${group}` : ""}`, group, path: group ? ["groups", group, ...at] : at, cells: {}, below: {},
    not: { ...r.not, study: group ? "a study varies a number for everybody" : "" } };
}
// Of a row for a group, that for everybody
export const everyone = (rows, r) => r.group ? rows.find((x) => x.part === r.part && x.name === r.name && !x.group) : null;
// The rows with those for a group under that for everybody
export function underTheirs(rows) {
  const thing = (r) => `${r.part}/${r.model}/${r.name}`, first = new Map();
  for (const r of rows) if (!first.has(thing(r))) first.set(thing(r), first.size);
  return rows.map((r) => r).sort((a, b) => first.get(thing(a)) - first.get(thing(b)) || Boolean(a.group) - Boolean(b.group));
}

// How a cell joins its neighbours: join: the band goes on to the right; end: it ends here; after: it goes on here, behind a
// scenario that says something else. columns: all of them, the scenarios first
export function bandOf(r, columns, k) {
  const from = ownerOf(r, columns[k].id), at = (j) => columns[j] && columns[j].kind === "scenario" ? ownerOf(r, columns[j].id) : "";
  if (!from) return "";
  const own = Boolean(r.cells[columns[k].id]), next = columns[k].kind === "scenario" && at(k + 1) === from;
  return `${own ? "own" : "theirs"} ${next ? "join" : "end"}${!own && at(k - 1) !== from ? " after" : ""}`;
}

// The lines over a head. apart: the one that it starts from, when that has no column; depths: how deep each scenario stands, in the order of the sheet
export function Lines({ depths, k, apart }) {
  const d = depths[k];
  const more = (level) => {  // whether another scenario further on hangs on the line of this level
    const next = depths.slice(k + 1).find((x) => x <= level + 1);
    return next === level + 1;
  };
  return html`${Array.from({ length: d }, (_, level) => more(level) ? html`<i class="scn-line" style=${`--l:${level}`}></i>` :
    level === d - 1 ? html`<i class="scn-line last" style=${`--l:${level}`}></i>` : null)}<i class=${`scn-drop${apart ? " apart" : ""}`} title=${apart ? `By way of ${apart}, which is not shown` : null}></i>`;
}

// What the colours of the cells say, beside the title
export const Legend = ({ takes }) => html`<p class="mut scn-legend"><span><i class="own"></i>its own</span>
  ${takes ? html`<span><i class="theirs"></i>from the scenario it starts from</span>` : null}<span><i></i>as the project has it</span></p>`;

// What an edit of a cell did, for the bar at the bottom. before, after: the sheet as it was, and as it is; value: "" for nothing
// said any more. its: the scenarios that have another value now
export function edited(before, after, row, c, value) {
  const was = before.rows.find((x) => x.id === row.id) || row, now = after.rows.find((x) => x.id === row.id) || { ...row, cells: {}, below: {} };
  const said = (r) => `${r.unit === "times" ? "times " : ""}${valueOf(r, c.id) || "nothing"}`, whose = (r) => ownerOf(r, c.id) ? soft(ownerOf(r, c.id)) : "the project";
  const takers = takersOf(value ? after : before, row.id, c.name), what = html`<b>${soft(row.name)}</b>${row.group ? html` for <b>${soft(row.group)}</b>` : ""} in <b>${soft(c.name)}</b>`;
  if (row.group && !ownerOf(value ? was : now, c.id)) {  // before or after, these people are as everybody
    const words = value ? html`${what} has its own value now, ${said(now)}. The others stay as they are.` : html`${what} is as for everybody again.`;
    return { row: row.id, its: [c.name, ...takers], words };
  }
  const words = !value ? html`${what} is as in ${whose(now)} again: ${said(now)}.` : was.cells[c.id] ? html`${what} was ${said(was)}, and is ${said(now)}.` :
    html`${what} has its own value now, ${said(now)}. It was ${said(was)}, as in ${whose(was)}.`;
  return { row: row.id, its: [c.name, ...takers], words: html`${words}${takers.length ? html` ${and(takers.map(soft))} ${takers.length > 1 ? "follow" : "follows"}.` : ""}` };
}

// Under the cell that has the keyboard, or over it where the sheet ends
export function Under({ children }) {
  const own = useRef(null);
  useLayoutEffect(() => {
    if (!own.current) return;
    own.current.classList.remove("over");
    own.current.classList.toggle("over", own.current.getBoundingClientRect().bottom > own.current.closest(".sheet").getBoundingClientRect().bottom);
  });
  return html`<div class="scn-tip" ref=${own} onMouseDown=${(e) => e.preventDefault()}>${children}</div>`;
}

// What is said there of a cell. heal: takes out what the scenario says itself
export function Tip({ r, c, columns, heal }) {
  const from = ownerOf(r, c.id), parent = columns.find((x) => x.kind === "scenario" && x.name === c.extends);
  const its = (names) => names.map((n) => html`<b>${soft(n)}</b>`);
  const pick = r.control.kind === "method" ? "Pick one" : "Type";
  let words;
  if (from === c.name) {
    const takers = takersOf({ rows: [r] }, r.id, c.name), before = parent ? valueOf(r, parent.id) : r.base;
    words = html`<b>${soft(c.name)}</b> says this itself. ${r.group && !(parent && ownerOf(r, parent.id)) ? html`<button class="link" tabindex="-1" onClick=${heal}>Let them be as everybody again</button>` : html`<button class="link" tabindex="-1" onClick=${heal}>Take ${before ? `${r.unit === "times" ? "times " : ""}${before}` : "it"} from ${parent ? parent.name : "the project"} again</button>`}
      ${takers.length ? html`<span>${and(its(takers))} ${takers.length > 1 ? "take" : "takes"} it from here.</span>` : null}`;
  } else if (from) words = html`From <b>${soft(from)}</b>. ${pick} to give ${soft(c.name)} its own; then it no longer follows.`;
  else if (r.group) words = html`As everybody in <b>${soft(c.name)}</b>. Type to change it for <b>${soft(r.group)}</b> alone.`;
  else if ((c.children || []).length) words = html`As the project has it. ${pick} to change it in ${soft(c.name)} and in what starts from it.`;
  return words ? html`<${Under}>${words}<//>` : null;
}
