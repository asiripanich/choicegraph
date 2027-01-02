// The numbers of the Results screen: the headline figures, and a panel for each decision and summary as changes, values or
// a table. A panel is always a table to a screen reader: the dots and bars are drawn beside numbers it reads as text.
import { html, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { soft } from "./common.js";
import {
  axis, BASE, both, colorOf, delta, drawnWords, empty, isShare, Mark, measure, moved, most, oneOfRows, rowName, rowsOf, shown, signed, size, whole, words,
} from "./compare-numbers.js";

import { EveryRun, hasRuns } from "./compare-spread.js";
import { rowId } from "./compare-state.js";
import { Visual } from "./visual.js";

const LONG = 12;  // a panel with more rows than this shows those that changed most
const FIRST = 8;
const MORE = 20;  // the rows that "Show more" adds
const NAMED = 12;  // the empty rows that are named

// ---------------------------------------------------------------------- the headline figures
// how many of n figures stand in a row of up to `most`, so that none is left alone in the last
const inRow = (n, most) => n <= most ? n : Math.min(most, Math.ceil(n / 2));

const few = (faded) => `Fewer than 500 rows${faded ? ", so the changes are faded" : ""}: a few of them can make a change.`;

// groups: the runs that others stand beside, with their columns (compare-state.js): the number of each, and under it the changes from it
export function Heads({ heads, groups, levels, summary }) {
  if (!heads.length) return null;
  const columns = groups.flatMap((g) => g.columns);
  const value = (h, of = "") => shown(h.alternatives[0].values[of], h);
  const still = (h) => columns.length > 0 && groups.every((g) => value(h, g.name) === value(h)) && columns.every((c) => { const d = delta(h, h.alternatives[0], c.name); return d && d.x === 0 && (!d.ranged || d.still); });
  const same = heads.filter(still);
  const rest = heads.filter((h) => !same.includes(h));
  return html`<section aria-label="Headline figures">
    ${rest.length ? html`<div class="cheads" style=${{ "--wide": inRow(rest.length, 6), "--narrow": inRow(rest.length, 4) }}>${rest.map((h) => html`<div class=${`ccard chead${h.few ? " few" : ""}`} key=${h.name}>
      <h2 class="mut sm" title=${h.says ? `${h.name}: ${h.says}` : h.name}><button class="chead-of" aria-label=${`Change ${h.name}`} onClick=${() => summary(h.name)}>${h.said}</button></h2>
      ${groups.map((g) => html`<p class="cbig"><strong>${value(h, g.name)}</strong> ${g.name ? html`<${Mark} slot=${g.slot} /> ` : null}<span class="mono mut">${soft(g.label)}</span></p>
      ${g.columns.map((c) => {
        const d = delta(h, h.alternatives[0], c.name);
        const w = words(d, c);
        return html`<p class=${`cheadrow${d && d.clear ? " clear" : ""}`} title=${`${c.label}: ${value(h, c.name)}, ${w.note || w.range}${d && d.by ? `, moved most by ${d.by}` : ""}`}>
          <${Mark} slot=${c.slot} hollow=${!(d && d.clear)} /><span class="sr-only">${c.label}</span><span class="cnum">${w.text}</span><span class="crange">${w.range}</span></p>`;
      })}`)}
      ${h.few && columns.length ? html`<p class="cwarn csmall">${few(true)}</p>` : null}
      ${divided(h, levels) || h.not_narrowed_by.length ? html`<p class="mut csmall">${divided(h, levels) || notNarrowed(h)}</p>` : null}
    </div>`)}</div>` : null}
    ${same.length ? html`<p class="mut sm csame">The same in every run: ${same.map((h, i) => html`${i ? ", " : ""}${h.said.toLowerCase()} <span class="cnum">${value(h)}</span>`)}.</p>` : null}
  </section>`;
}

function notNarrowed(panel) {
  const on = panel.not_narrowed_by.map(rowsOf);
  return `Not narrowed by the ${on.length === 1 ? "filter" : "filters"} on ${both(on)}.`;
}

// what a ratio is of when a filter reaches what it divides, and not what it divides that by: the trips of these people, for
// each household of everyone
function divided(head, levels) {
  if (!head.divided_by || !head.divided_by.not_narrowed_by.length) return "";
  const { table, not_narrowed_by: on } = head.divided_by;
  const under = levels.find((l) => l.table === table);
  const what = rowsOf(head.table);
  const over = on.filter((t) => t !== head.table).map(rowsOf);
  const kept = under && (under.filter || under.narrowed_by.length);
  return `Only ${over.length ? `the ${what} of these ${both(over)}` : `these ${what}`}, per ${oneOfRows(table)} ${kept ? "kept above" : "of everyone"}.`;
}

// ---------------------------------------------------------------------- the tooltip
// It is drawn on its own, so that moving over the rows does not draw the panels again.
let tell = () => {};

export function Tip() {
  const [tip, setTip] = useState(null), its = useRef(null);
  useEffect(() => {
    tell = setTip;
    const hide = () => setTip(null);
    addEventListener("scroll", hide, true);
    addEventListener("hashchange", hide);
    return () => { tell = () => {}; removeEventListener("scroll", hide, true); removeEventListener("hashchange", hide); };
  }, []);
  // over a panel that is open large too (visual.js), which lies over the whole page
  useLayoutEffect(() => { if (tip) { its.current.hidePopover(); its.current.showPopover(); } }, [tip]);
  if (!tip) return null;
  const { box, panel, row, columns, groups } = tip;
  const width = 320;
  const above = box.top > 60 + 46 * columns.length + 24 * groups.length + 36;
  const left = Math.max(8, Math.min(innerWidth - width - 8, box.left + box.width * 0.4));
  return html`<div class="ctip" ref=${its} popover="manual" role="tooltip" style=${{ left: `${left}px`, top: `${above ? box.top - 6 : box.bottom + 6}px`, width: `${width}px`, transform: above ? "translateY(-100%)" : "none" }}>
    <strong>${rowName(panel, row)}${panel.bins ? ` ${measure(panel)}` : ""}</strong>
    ${groups.map((g) => html`<p class="mut">${shown(row.values[g.name], panel)} in ${g.label}</p>
    ${g.columns.filter((c) => columns.includes(c)).map((c) => {
      const d = delta(panel, row, c.name);
      const w = words(d, c);
      return html`<div class="ctiprow"><${Mark} slot=${c.slot} hollow=${!(d && d.clear)} /><span class="mono">${soft(c.label)}</span><strong>${w.text}</strong>
        <span class="mut">${[...new Set([shown(row.values[c.name], panel), w.range, w.note])].filter(Boolean).join(", ")}</span>
        ${d && d.by ? html`<span class="mut">The input that moves it most: <span class="mono">${d.by}</span></span>` : null}</div>`;
    })}`)}
  </div>`;
}

// ---------------------------------------------------------------------- a panel
// rows of a panel as it shows them: a nested logit's nests first, a long list only what changed most
function useRows(panel, open) {
  const [all, setAll] = useState(false);  // the alternatives under their nests
  const [n, setN] = useState(FIRST);
  const there = panel.alternatives.filter((r) => !empty(r));
  const gone = panel.alternatives.filter(empty);
  const groups = panel.groups.filter((g) => !empty(g));
  const nested = groups.length > 1 && groups.length < there.length;
  if (nested) {
    const inside = (g) => there.filter((r) => r.group === g.key[g.key.length - 1]);
    const loose = there.filter((r) => !groups.some((g) => g.key[g.key.length - 1] === r.group));
    const lone = (g) => inside(g).length < 2;  // a nest of one says it all
    const rows = all || open
      ? [...groups.flatMap((g) => [{ row: g, group: true, nest: !lone(g) }, ...(lone(g) ? [] : inside(g).map((r) => ({ row: r, under: true })))]), ...loose.map((row) => ({ row }))]
      : [...groups, ...loose].map((row) => ({ row }));
    const more = open || there.length === rows.length && !all ? null : html`<button class="link" aria-expanded=${all} onClick=${() => setAll(!all)}>${all ? "Show the nests only" : `Show all ${there.length} alternatives`}</button>`;
    return { rows, gone, more };
  }
  const long = !open && there.length > LONG;
  const picked = long ? most(panel, there, n) : there;
  const left = there.length - picked.length;
  const total = whole(there.length + (panel.more || 0));
  const which = there.some(size) ? `The ${picked.length} that changed most, of ${total}.` : there.some((r) => Object.keys(r.changes).length) ? `None of the ${total} changed.` : `The ${picked.length} largest, of ${total}.`;
  const more = html`${long && (left || n > FIRST) ? html`<span class="mut">${left ? which : ""} </span>
      ${left ? html`<button class="link" onClick=${() => setN(n + MORE)}>Show ${Math.min(MORE, left)} more</button> ` : null}
      ${n > FIRST ? html`<button class="link" onClick=${() => setN(FIRST)}>Show fewer</button>` : null}` : null}
    ${panel.more && !left ? html`<span class="mut">These ${there.length} changed most. The other ${whole(panel.more)} are in the tables that Save these tables writes.</span>` : null}`;
  return { rows: picked.map((row) => ({ row })), gone, more };
}

// row, onRow: the row that shows every run behind it, by its name in the address, and what opens another; ask: the question that
// the panel is an answer to; over: what it has above it where it stands alone, large or in a picture: the runs and the key
export function Panel({ panel, groups, columns: all, base, view, open, onOpen, ask, row, onRow, summary, over }) {
  const { rows, gone, more } = useRows(panel, open);
  const columns = all.filter((c) => [...panel.alternatives, ...panel.groups].some((r) => c.name in r.changes || c.name in r.values));
  const without = [...new Set(all.filter((c) => !columns.includes(c)).map((c) => c.run))];
  const step = panel.step !== null;
  const far = panel.bins && (panel.bins.unit ? `, in ${panel.bins.unit}` : ` (${panel.bins.of})`);
  const says = [panel.said && (step && panel.kind === "bins" ? panel.said.replace(/\.$/, `, shown by how far away it is${far}.`) : panel.said),
    panel.rows === null ? "" : panel.rows === 0 ? "" : `${whole(panel.rows)} ${rowsOf(panel.table)} in ${base}.`].filter(Boolean).join(" ");
  const none = panel.rows === 0 || !rows.length;
  const each = open && hasRuns(columns) ? { ask, row, onRow } : null;
  const Body = view === "change" ? Changes : view === "values" ? Values : Numbers;
  return html`<article id=${`panel-${panel.name}`} class=${`ccard cpanel${open ? " open" : ""}`} data-visual aria-label=${panel.name}>
    <div class="cpanel-head"><div>
      <h2 class="mono">${soft(panel.name)}</h2>
      <p class="mut sm">${says}</p></div>
      ${step ? null : html`<button class="link sm" onClick=${() => summary(panel.name)} data-no-picture aria-label=${`Change ${panel.name}`}>Change</button>`}
      ${open ? null : html`<button class="btn" onClick=${onOpen} data-no-picture aria-label=${`Open ${panel.name}`}>Open</button>`}
      ${none ? null : html`<${Visual} name=${panel.name}>${over}<//>`}</div>
    ${panel.few && !none ? html`<p class="sm cwarn">${few(view === "change" && columns.length)}</p>` : null}
    ${panel.not_narrowed_by.length ? html`<p class="sm mut">${notNarrowed(panel)}</p>` : null}
    ${without.length && !none ? html`<p class="sm mut">Without <span class="mono">${without.join(", ")}</span>, which ${without.length === 1 ? "has" : "have"} no such table.</p>` : null}
    ${none ? html`<p class="mut cnone">No rows of this kind pass the filters.</p>` : html`<${Body} panel=${panel} rows=${rows} groups=${groups} columns=${columns} base=${base} open=${open} each=${each} />`}
    ${!none && more ? html`<p class="sm cmore">${more}</p>` : null}
    ${!none && gone.length ? html`<p class="mut csmall">Not shown, as no run has any: ${gone.slice(0, NAMED).map((r) => rowName(panel, r)).join(", ")}${gone.length > NAMED ? ` and ${whole(gone.length - NAMED)} more` : ""}.</p>` : null}
  </article>`;
}

// what the names are the values of, where the panel's own name does not say it: columns, or the unit of the bins
const head = (panel) => soft([...panel.by.filter((c) => !c.startsWith(panel.name) && !panel.name.startsWith(c)), measure(panel)].filter(Boolean).join(", "));
// a column for the names as wide as they need, up to a point
function nameWidth(panel, rows, open) {
  const longest = Math.max(...rows.map(({ row, under }) => rowName(panel, row).length + (under ? 2 : 0)));
  const px = Math.max(84, Math.min(open ? 260 : 190, Math.round(longest * 6.9 + 6)));
  return `${px}px`;
}

// each: where a click on the row shows every run behind it
function Name({ panel, item, open, each }) {
  const raw = item.row.key.map(String).join(", ");
  const name = rowName(panel, item.row);
  return html`<span class=${`cname${item.nest ? " cnest" : item.under ? " cunder" : ""}`} role="rowheader" title=${raw && raw !== name ? raw : null}>${each ? html`<button class="cruns-of" aria-expanded=${each.row === rowId(item.row, item.group)}>${name}</button>` : name}${open && raw && raw !== name && panel.kind !== "bins" ? html`<br /><span class="mono craw">${soft(raw)}</span>` : null}</span>`;
}

// ---------------------------------------------------------------------- changes: a dot for each run, with its range, on a zero line
// An open one has the numbers of each run beside the plot, and under it where the page is too narrow for them.
const NUMBERS = { name: 100, base: 52, plot: 120, run: 96, gap: 10 };  // the least width of each, in pixels

// what makes a row a button for its runs, and the runs under the one that is open
const onRow = (each, item) => each ? { onClick: () => { const id = rowId(item.row, item.group); each.onRow(each.row === id ? "" : id); } } : {};
const Runs = ({ each, item, ...what }) => each && each.row === rowId(item.row, item.group)
  ? html`<div class="crow cruns-under" role="row"><div role="cell"><${EveryRun} ask=${each.ask} row=${item.row} nest=${item.group} ...${what} /></div></div>` : null;

function Changes({ panel, rows, groups, columns, base, open, each }) {
  const body = useRef(null);
  const [width, setWidth] = useState(Infinity);
  useLayoutEffect(() => {
    if (!open) return;
    // in the next frame: a chart drawn anew here can change the width again, which browsers report as an error. A page behind the list of
    // a phone (Fold) has no width, and keeps its charts
    const seen = new ResizeObserver(() => requestAnimationFrame(() => { if (body.current && body.current.clientWidth) setWidth(body.current.clientWidth); }));
    setWidth(body.current.clientWidth);
    seen.observe(body.current);
    return () => seen.disconnect();
  }, [open]);
  const { name, base: own, plot, run, gap } = NUMBERS;
  const beside = open && width >= name + own + plot + 2 * gap + columns.length * (run + gap);
  const under = open && !beside;
  const ds = rows.map(({ row }) => columns.map((c) => delta(panel, row, c.name)));
  const ends = ds.flat().filter((d) => d && d.x !== null).flatMap((d) => d.lo === null ? [d.x] : [d.x, d.lo, d.hi]);
  const narrow = beside && width - 290 - columns.length * (run + gap) < 220;
  const ax = axis(Math.min(0, ...ends), Math.max(0, ...ends), narrow ? 2 : 4);
  const at = (x) => 100 * (x - ax.a) / (ax.b - ax.a);
  const height = Math.max(26, columns.length * 12 + 10);
  const cols = `minmax(${open ? name : 0}px, ${nameWidth(panel, rows, open)}) minmax(${own}px, max-content) minmax(${open ? plot : 0}px, 1fr)${beside ? ` repeat(${columns.length}, ${run}px)` : ""}`;
  const tip = open ? () => ({}) : (row) => {
    const on = (e) => tell({ box: e.currentTarget.getBoundingClientRect(), panel, row, columns, groups });
    return { onMouseEnter: on, onFocus: on, onMouseLeave: () => tell(null), onBlur: () => tell(null) };
  };
  const [stop, setStop] = useState(0);  // the row that Tab goes to; the arrow keys move on from it
  const move = (e) => {
    const by = e.key === "ArrowDown" ? 1 : e.key === "ArrowUp" ? -1 : 0;
    if (e.key === "Escape") tell(null);
    if (!by || open) return;
    e.preventDefault();
    const to = Math.max(0, Math.min(rows.length - 1, stop + by));
    setStop(to);
    body.current.querySelectorAll(".crow.data")[to].focus();
  };
  const what = isShare(panel) ? "Change in share, percentage points" : "Change, percent";
  return html`<div class=${`cchart${panel.few ? " few" : ""}`} style=${{ gridTemplateColumns: cols }} role="table" aria-label=${`${panel.name}: ${what}`} ref=${body} onKeyDown=${move}>
    <div class="crow first" role="row"><span class="mut mono chead-by" role="columnheader">${head(panel)}</span><span class="mono mut cnum cellip" role="columnheader" title=${base}>${base}</span><span class="mut" role="columnheader">${what}</span>
      ${beside ? columns.map((c) => html`<span class="cnum ccol" role="columnheader"><${Mark} slot=${c.slot} /> <span class="mono">${soft(c.label)}</span>${groups.length > 1 ? html`<small>beside ${soft(c.beside)}</small>` : null}</span>`) : null}</div>
    ${rows.map((item, i) => html`<div class=${`crow data${each ? " copens" : ""}`} role="row" key=${item.row.key.join("|") + (item.nest ? "n" : "")} tabIndex=${open ? null : i === Math.min(stop, rows.length - 1) ? 0 : -1} ...${tip(item.row)} ...${onRow(each, item)}>
      <${Name} panel=${panel} item=${item} open=${open} each=${each} /><span class="cnum" role="cell">${shown(item.row.values[""], panel)}</span>
      <span class="cplot" role="cell" style=${{ height: `${height}px` }}>
        ${ax.ticks.map((t) => html`<i class=${t === 0 ? "zero" : ""} style=${{ left: `${at(t)}%` }}></i>`)}
        ${ds[i].map((d, k) => d && d.x !== null ? html`<${Dot} d=${d} slot=${columns[k].slot} at=${at} top=${(height - columns.length * 12) / 2 + k * 12} />` : null)}
        ${open ? null : html`<span class="sr-only">${ds[i].map((d, k) => { const w = words(d, columns[k]); return `${[`${columns[k].label} ${w.text}`, w.range, w.note].filter(Boolean).join(", ")}. `; })}</span>`}
      </span>
      ${beside ? ds[i].map((d, k) => html`<span role="cell"><${Change} d=${d} column=${columns[k]} /></span>`) : null}
      ${under ? html`<span class="cunderneath" role="cell">${ds[i].map((d, k) => html`<span><${Mark} slot=${columns[k].slot} hollow=${!(d && d.clear)} /><span class="sr-only">${columns[k].label}</span><${Change} d=${d} column=${columns[k]} /></span>`)}</span>` : null}</div>
      <${Runs} each=${each} item=${item} panel=${panel} columns=${columns} base=${base} view="change" />`)}
    <div class="crow last" aria-hidden="true"><span></span><span></span><span class="caxis">${ax.ticks.map((t) => html`<span style=${{ left: `${at(t)}%` }}>${t === 0 ? "0" : signed(t, ax.digits)}</span>`)}</span>${beside ? columns.map(() => html`<span></span>`) : null}</div>
  </div>`;
}

function Dot({ d, slot, at, top }) {
  return html`<span class="cdot" style=${{ top: `${top}px` }}>
    ${d.lo === null ? null : html`<b style=${{ left: `${at(d.lo)}%`, width: `${at(d.hi) - at(d.lo)}%`, background: colorOf(slot), opacity: d.clear ? 1 : 0.45 }}></b>`}
    <span style=${{ left: `${at(d.x)}%` }}><${Mark} slot=${slot} hollow=${!d.clear} /></span></span>`;
}

// a change as a cell of numbers: bold when it is clear
function Change({ d, column }) {
  const w = words(d, column);
  return html`<span class=${`cchange${d && d.clear ? " clear" : ""}`} title=${w.note || null}><span>${column.own && d ? w.text.replace(d.unit, "") : w.text}</span>${!w.range || d && d.lo === null && d.x !== null ? null : html`<br /><span class="crange">${w.range}</span>`}${d && d.by ? html`<br /><span class="crange">by <span class="mono">${soft(d.by)}</span></span>` : null}</span>`;
}

// ---------------------------------------------------------------------- values: a bar for the base and one for each run
// the range of a value, as text and as places on the bars' scale
const ends = (row, name) => row.spans && row.spans[name] && row.spans[name][0] !== row.spans[name][1] ? row.spans[name] : null;

function Values({ panel, rows, columns, base, each }) {
  const sides = [{ name: "", slot: -1 }, ...columns];
  const number = (row, name) => typeof row.values[name] === "number" ? row.values[name] : 0;
  const top = Math.max(...rows.flatMap(({ row }) => sides.flatMap((s) => [number(row, s.name), ...(ends(row, s.name) || [])])), 1e-9);
  const wide = rows.some(({ row }) => sides.some((s) => ends(row, s.name))) ? 50 : 76;  // what a range's words leave of the row
  const at = (x) => Math.max(0, wide * x / top);
  const said = (item, s) => { const span = ends(item.row, s.name); return span ? `${shown(span[0], panel).replace("%", "")} to ${shown(span[1], panel)}` : ""; };
  // the number stands after the bar, and after the end of its range
  const past = (item, s) => { const span = ends(item.row, s.name); return span ? `${Math.max(0, at(span[1]) - at(number(item.row, s.name)))}%` : null; };
  return html`<div class="cvalues" style=${{ gridTemplateColumns: `${nameWidth(panel, rows)} minmax(0, 1fr)` }} role="table" aria-label=${`${panel.name}: values`}>
    ${rows.map((item) => html`<div class=${`crow${each ? " data copens" : ""}`} role="row" key=${item.row.key.join("|") + (item.nest ? "n" : "")} ...${onRow(each, item)}><${Name} panel=${panel} item=${item} each=${each} />
      <span class="cbarset" role="cell">${sides.map((s) => html`<span class="cbar">
        <i class=${s.slot < 0 ? "cstriped" : ""} style=${{ width: `${at(number(item.row, s.name))}%`, background: s.slot < 0 ? null : colorOf(s.slot) }}></i>${s.slot >= 4 ? html`<${Mark} slot=${s.slot} size=${9} />` : null}
        <span class="sr-only">${s.label || base} </span>${ends(item.row, s.name) ? html`<b class="cwhisker" style=${{ left: `${at(ends(item.row, s.name)[0])}%`, width: `${at(ends(item.row, s.name)[1]) - at(ends(item.row, s.name)[0])}%` }}></b>` : null}
        <span class="cnum" style=${{ marginLeft: past(item, s) }}>${shown(item.row.values[s.name], panel)}</span>${said(item, s) ? html`<span class="crange">${said(item, s)}</span>` : null}</span>`)}</span></div>
      <${Runs} each=${each} item=${item} panel=${panel} columns=${columns} base=${base} view="values" />`)}
  </div>`;
}

// ---------------------------------------------------------------------- a table of the base's values and the changes
function Numbers({ panel, rows, groups, columns }) {
  const those = groups.map((g) => ({ ...g, columns: g.columns.filter((c) => columns.includes(c)) })).filter((g, i) => !i || g.columns.length);
  const next = (i) => i ? "cnext" : "";
  return html`<div class="ctable"><table>
    <thead><tr><th scope="col" class="mono">${head(panel)}</th>${those.map((g, i) => html`<th scope="col" class=${`mono ${next(i)}`}>${i ? html`<${Mark} slot=${g.slot} />\u00a0` : null}${soft(g.label)}</th>${g.columns.map((c) => html`<th scope="col" class="mono"><${Mark} slot=${c.slot} />\u00a0${soft(c.label)}</th>`)}`)}</tr></thead>
    <tbody>${rows.map((item) => html`<tr key=${item.row.key.join("|") + (item.nest ? "n" : "")}><th scope="row" class=${item.nest ? "cnest" : item.under ? "cunder" : ""}>${rowName(panel, item.row)}</th>
      ${those.map((g, i) => html`<td class=${next(i)}>${shown(item.row.values[g.name], panel)}</td>${g.columns.map((c) => html`<td><${Change} d=${delta(panel, item.row, c.name)} column=${c} /></td>`)}`)}</tr>`)}</tbody></table></div>`;
}

// ---------------------------------------------------------------------- all of them
export const byChange = (panels, rank) => panels.map((p, i) => ({ p, i, m: moved(p, rank) })).sort((a, b) => b.m - a.m || a.i - b.i).map((x) => x.p);

const DOT = html`<svg width="28" height="10" aria-hidden="true"><path d="M1 5h26" stroke=${BASE} stroke-width="2" stroke-opacity=".6" /><circle cx="14" cy="5" r="4" fill=${BASE} /></svg>`;
const RING = html`<svg width="12" height="12" aria-hidden="true"><circle cx="6" cy="6" r="4" fill="var(--page)" stroke=${BASE} stroke-width="2" /></svg>`;

// what the marks mean, said once for all panels
// own: whether the base has ranges of its own; short: the marks alone, for a chart that is open large and its picture
export function Legend({ groups, columns, base, view, open, own, short }) {
  const studies = columns.filter((c) => c.kind === "study" && c.range);
  const runs = columns.filter((c) => c.kind !== "study" && c.range);
  const alone = columns.some((c) => !c.range);
  const both = runs.length > 0 && studies.length > 0;
  const chance = runs.length || own ? "the average of many runs, with other random numbers and other households like these, lies there 95 times in 100" : "";
  const held = [...new Map(studies.map((c) => [c.run, `${c.range.replace(/^9 in 10 of its/, "9 in 10 of the")}${studies.some((x) => x.run !== c.run) ? ` of ${c.run}` : ""}`])).values()];
  return html`<div class="clegend">
    <span><${Mark} slot=${-1} /><span class="mono">${base}</span></span>${columns.map((c) => html`<span key=${c.name}><${Mark} slot=${c.slot} /><span class="mono">${c.label}</span>${groups.length > 1 && view !== "values" ? html`<span class="mut">beside ${c.beside}</span>` : null}</span>`)}
    ${view === "change" && columns.length ? html`
      ${runs.length ? html`<span class="mut">${DOT}${both ? "runs: " : ""}a clear change, with its range of chance</span>` : null}
      ${studies.length ? html`<span class="mut">${DOT}${both ? "a study: " : ""}${drawnWords(studies[0]).same}</span><span class="mut">${RING}${drawnWords(studies[0]).both}</span>` : null}
      ${runs.length || alone ? html`<span class="mut">${RING}${both ? "runs: " : ""}${alone && !runs.length ? "a change without a range, which could be chance" : "could be chance"}</span>` : null}
      ${short ? null : html`<span class="mut cnote">${runs.length ? html`The line of a run is chance alone: ${chance}. About 1 change in 20 looks clear all the same. How sure the coefficients and the inputs are is not in it: <a class="link" href="#scenarios">a study</a> makes that range. ` : null}
        ${studies.length ? html`The line ${both ? "of a study " : ""}holds ${held.join(", and ")}. Every draw has the same households and random numbers, so it shows how far the inputs move a number, and nothing of chance.${open ? " Under its numbers stands the input that moves a row most." : ""} ` : null}
        ${runs.length || studies.length ? "" : html`Run the base and the others with <span class="mono">--seeds 4</span> to see which changes are clear.`}</span>`}` : null}
    ${!short && view === "values" && (runs.length || studies.length || own) ? html`<span class="mut cnote">The thin line at the end of a bar ${studies.length ? `holds ${held.join(", and ")}` : ""}${both ? "; of a run it " : ""}${runs.length || own && !studies.length ? `is chance alone: ${chance}` : ""}.</span>` : null}
  </div>`;
}
