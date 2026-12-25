// The numbers of the Compare screen: the headline figures, and a panel for each decision and summary as changes, values or
// a table. A panel is always a table to a screen reader: the dots and bars are drawn beside numbers it reads as text.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { soft } from "./common.js";
import {
  axis, BASE, colorOf, delta, empty, isShare, Mark, moved, most, rowName, rowsOf, shown, signed, size, whole, words,
} from "./compare-numbers.js";

const LONG = 12;  // a panel with more rows than this shows those that changed most
const FIRST = 8;
const MORE = 20;  // the rows that "Show more" adds
const NAMED = 12;  // the empty rows that are named

// ---------------------------------------------------------------------- the headline figures
// how many of n figures stand in a row of up to `most`, so that none is left alone in the last
const inRow = (n, most) => n <= most ? n : Math.min(most, Math.ceil(n / 2));

export function Heads({ heads, columns, base }) {
  if (!heads.length) return null;
  const still = (h) => columns.length > 0 && columns.every((c) => { const d = h.alternatives[0].changes[c.name]; return d && d.change === 0; });
  const same = heads.filter(still);
  const rest = heads.filter((h) => !same.includes(h));
  const value = (h) => shown(h.alternatives[0].values[""], h.value);
  return html`<section aria-label="Headline figures">
    ${rest.length ? html`<div class="cheads" style=${{ "--wide": inRow(rest.length, 6), "--narrow": inRow(rest.length, 4) }}>${rest.map((h) => html`<div class="ccard chead" key=${h.name}>
      <h2 class="mut sm" title=${h.name}>${h.said}</h2>
      <p class="cbig"><strong>${value(h)}</strong> <span class="mono mut">${base}</span></p>
      ${columns.map((c) => {
        const w = words(delta(h, h.alternatives[0], c.name), c);
        return html`<p class=${`cheadrow${w.note === "clear" ? " clear" : ""}`} title=${`${c.name}: ${shown(h.alternatives[0].values[c.name], h.value)}`}>
          <${Mark} slot=${c.slot} /><span class="sr-only">${c.name}</span><span class="cnum">${w.text}</span><span class="crange">${w.range}</span></p>`;
      })}
      ${h.not_narrowed_by.length ? html`<p class="mut csmall">${notNarrowed(h)}</p>` : null}
    </div>`)}</div>` : null}
    ${same.length ? html`<p class="mut sm csame">The same in every run: ${same.map((h, i) => html`${i ? ", " : ""}${h.said.toLowerCase()} <span class="cnum">${value(h)}</span>`)}.</p>` : null}
  </section>`;
}

function notNarrowed(panel) {
  const on = panel.not_narrowed_by.map(rowsOf);
  return `Not narrowed by the ${on.length === 1 ? "filter" : "filters"} on ${[on.slice(0, -1).join(", "), on[on.length - 1]].filter(Boolean).join(" and ")}.`;
}

// ---------------------------------------------------------------------- the tooltip
// It is drawn on its own, so that moving over the rows does not draw the panels again.
let tell = () => {};

export function Tip() {
  const [tip, setTip] = useState(null);
  useEffect(() => {
    tell = setTip;
    const hide = () => setTip(null);
    addEventListener("scroll", hide, true);
    addEventListener("hashchange", hide);
    return () => { tell = () => {}; removeEventListener("scroll", hide, true); removeEventListener("hashchange", hide); };
  }, []);
  if (!tip) return null;
  const { box, panel, row, columns, base } = tip;
  const width = 320;
  const above = box.top > 60 + 46 * columns.length + 60;
  const left = Math.max(8, Math.min(innerWidth - width - 8, box.left + box.width * 0.4));
  return html`<div class="ctip" role="tooltip" style=${{ left: `${left}px`, top: `${above ? box.top - 6 : box.bottom + 6}px`, width: `${width}px`, transform: above ? "translateY(-100%)" : "none" }}>
    <strong>${rowName(panel, row)}</strong>
    <p class="mut">${shown(row.values[""], panel.value)} in ${base}</p>
    ${columns.map((c) => {
      const d = delta(panel, row, c.name);
      const w = words(d, c);
      return html`<div class="ctiprow"><${Mark} slot=${c.slot} hollow=${!(d && d.clear)} /><span><span class="mono">${c.name}</span><br /><span class="mut">${shown(row.values[c.name], panel.value)}</span></span>
        <span class="r"><strong>${w.text}</strong><br /><span class="mut">${w.range}${w.note === w.range ? "" : `, ${w.note}`}</span></span>
        ${d && d.by ? html`<span class="ctipby">Moved most by <span class="mono">${d.by}</span></span>` : null}</div>`;
    })}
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
      ? [...groups.flatMap((g) => [{ row: g, nest: !lone(g) }, ...(lone(g) ? [] : inside(g).map((r) => ({ row: r, under: true })))]), ...loose.map((row) => ({ row }))]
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

export function Panel({ panel, columns: all, base, view, open, onOpen }) {
  const { rows, gone, more } = useRows(panel, open);
  const columns = all.filter((c) => [...panel.alternatives, ...panel.groups].some((r) => c.name in r.changes || c.name in r.values));
  const without = [...new Set(all.filter((c) => !columns.includes(c)).map((c) => c.run))];
  const step = panel.step !== null;
  const says = [panel.said && (step && panel.kind === "bins" ? panel.said.replace(/\.$/, ", shown by how far away it is.") : panel.said),
    panel.rows === null ? "" : panel.rows === 0 ? "" : `${whole(panel.rows)} ${rowsOf(panel.table)} in ${base}.`].filter(Boolean).join(" ");
  const none = panel.rows === 0 || !rows.length;
  const Body = view === "change" ? Changes : view === "values" ? Values : Numbers;
  return html`<article id=${`panel-${panel.name}`} class=${`ccard cpanel${open ? " open" : ""}`} aria-label=${panel.name}>
    <div class="cpanel-head"><div>
      <h2 class="mono">${soft(panel.name)}</h2>
      <p class="mut sm">${says}</p></div>
      ${open ? null : html`<button class="btn" onClick=${onOpen} aria-label=${`Open ${panel.name}`}>Open</button>`}</div>
    ${panel.few && !none ? html`<p class="sm cwarn">Fewer than 500 rows, so the changes are faded. They may be chance.</p>` : null}
    ${panel.not_narrowed_by.length ? html`<p class="sm mut">${notNarrowed(panel)}</p>` : null}
    ${without.length && !none ? html`<p class="sm mut">Without <span class="mono">${without.join(", ")}</span>, which ${without.length === 1 ? "has" : "have"} no such table.</p>` : null}
    ${none ? html`<p class="mut cnone">No rows of this kind pass the filters.</p>` : html`<${Body} panel=${panel} rows=${rows} columns=${columns} base=${base} open=${open} />`}
    ${!none && more ? html`<p class="sm cmore">${more}</p>` : null}
    ${!none && gone.length ? html`<p class="mut csmall">Not shown, as no run has any: ${gone.slice(0, NAMED).map((r) => rowName(panel, r)).join(", ")}${gone.length > NAMED ? ` and ${whole(gone.length - NAMED)} more` : ""}.</p>` : null}
  </article>`;
}

// the columns that the names are the values of, where the panel's own name does not say it
const head = (panel) => panel.by.every((c) => c.startsWith(panel.name) || panel.name.startsWith(c)) ? "" : soft(panel.by.join(", "));
// a column for the names as wide as they need, up to a point
function nameWidth(panel, rows, open) {
  const longest = Math.max(...rows.map(({ row, under }) => rowName(panel, row).length + (under ? 2 : 0)));
  const px = Math.max(84, Math.min(open ? 260 : 190, Math.round(longest * 6.9 + 6)));
  return `${px}px`;
}

function Name({ panel, item, open }) {
  const raw = item.row.key.map(String).join(", ");
  const name = rowName(panel, item.row);
  return html`<span class=${`cname${item.nest ? " cnest" : item.under ? " cunder" : ""}`} role="rowheader" title=${raw && raw !== name ? raw : null}>${name}${open && raw && raw !== name && panel.kind !== "bins" ? html`<br /><span class="mono craw">${soft(raw)}</span>` : null}</span>`;
}

// ---------------------------------------------------------------------- changes: a dot for each run, with its range, on a zero line
function Changes({ panel, rows, columns, base, open }) {
  const body = useRef(null);
  const ds = rows.map(({ row }) => columns.map((c) => delta(panel, row, c.name)));
  const ends = ds.flat().filter((d) => d && d.x !== null).flatMap((d) => d.lo === null ? [d.x] : [d.x, d.lo, d.hi]);
  const ax = axis(Math.min(0, ...ends), Math.max(0, ...ends));
  const at = (x) => 100 * (x - ax.a) / (ax.b - ax.a);
  const height = Math.max(26, columns.length * 12 + 10);
  const cols = `${nameWidth(panel, rows, open)} minmax(52px, max-content) minmax(${open ? 160 : 0}px, 1fr)${open ? ` repeat(${columns.length}, 116px)` : ""}`;
  const tip = open ? () => ({}) : (row) => {
    const on = (e) => tell({ box: e.currentTarget.getBoundingClientRect(), panel, row, columns, base });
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
      ${open ? columns.map((c) => html`<span class="cnum ccol" role="columnheader"><${Mark} slot=${c.slot} /> <span class="mono">${soft(c.name)}</span></span>`) : null}</div>
    ${rows.map((item, i) => html`<div class="crow data" role="row" key=${item.row.key.join("|") + (item.nest ? "n" : "")} tabIndex=${open ? null : i === Math.min(stop, rows.length - 1) ? 0 : -1} ...${tip(item.row)}>
      <${Name} panel=${panel} item=${item} open=${open} /><span class="cnum" role="cell">${shown(item.row.values[""], panel.value)}</span>
      <span class="cplot" role="cell" style=${{ height: `${height}px` }}>
        ${ax.ticks.map((t) => html`<i class=${t === 0 ? "zero" : ""} style=${{ left: `${at(t)}%` }}></i>`)}
        ${ds[i].map((d, k) => d && d.x !== null ? html`<${Dot} d=${d} slot=${columns[k].slot} at=${at} top=${(height - columns.length * 12) / 2 + k * 12} />` : null)}
        ${open ? null : html`<span class="sr-only">${ds[i].map((d, k) => { const w = words(d, columns[k]); return `${columns[k].name} ${w.text}, ${w.range}, ${w.note}. `; })}</span>`}
      </span>
      ${open ? ds[i].map((d, k) => html`<span role="cell"><${Change} d=${d} column=${columns[k]} /></span>`) : null}</div>`)}
    <div class="crow last" aria-hidden="true"><span></span><span></span><span class="caxis">${ax.ticks.map((t) => html`<span style=${{ left: `${at(t)}%` }}>${t === 0 ? "0" : signed(t, ax.digits)}</span>`)}</span>${open ? columns.map(() => html`<span></span>`) : null}</div>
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
  return html`<span class=${`cchange${d && d.clear ? " clear" : ""}`}><span>${w.text}</span>${d && d.lo === null && d.x !== null ? null : html`<br /><span class="crange">${w.range}</span>`}${d && d.by ? html`<br /><span class="crange">by <span class="mono">${soft(d.by)}</span></span>` : null}</span>`;
}

// ---------------------------------------------------------------------- values: a bar for the base and one for each run
function Values({ panel, rows, columns, base }) {
  const sides = [{ name: "", slot: -1 }, ...columns];
  const number = (row, name) => typeof row.values[name] === "number" ? row.values[name] : 0;
  const top = Math.max(...rows.flatMap(({ row }) => sides.map((s) => number(row, s.name))), 1e-9);
  return html`<div class="cvalues" style=${{ gridTemplateColumns: `${nameWidth(panel, rows)} minmax(0, 1fr)` }} role="table" aria-label=${`${panel.name}: values`}>
    ${rows.map((item) => html`<div class="crow" role="row" key=${item.row.key.join("|") + (item.nest ? "n" : "")}><${Name} panel=${panel} item=${item} />
      <span class="cbarset" role="cell">${sides.map((s) => html`<span class="cbar">
        <i style=${{ width: `${Math.max(0, 82 * number(item.row, s.name) / top)}%`, background: colorOf(s.slot) }}></i>${s.slot >= 4 ? html`<${Mark} slot=${s.slot} size=${9} />` : null}
        <span class="sr-only">${s.name || base} </span><span class="cnum">${shown(item.row.values[s.name], panel.value)}</span></span>`)}</span></div>`)}
  </div>`;
}

// ---------------------------------------------------------------------- a table of the base's values and the changes
function Numbers({ panel, rows, columns, base }) {
  return html`<div class="ctable"><table>
    <thead><tr><th scope="col" class="mono">${head(panel)}</th><th scope="col" class="mono">${soft(base)}</th>${columns.map((c) => html`<th scope="col" class="mono"><${Mark} slot=${c.slot} /> ${soft(c.name)}</th>`)}</tr></thead>
    <tbody>${rows.map((item) => html`<tr key=${item.row.key.join("|") + (item.nest ? "n" : "")}><th scope="row" class=${item.nest ? "cnest" : item.under ? "cunder" : ""}>${rowName(panel, item.row)}</th>
      <td>${shown(item.row.values[""], panel.value)}</td>${columns.map((c) => html`<td><${Change} d=${delta(panel, item.row, c.name)} column=${c} /></td>`)}</tr>`)}</tbody></table></div>`;
}

// ---------------------------------------------------------------------- all of them
export const byChange = (panels, columns) => panels.map((p, i) => ({ p, i, m: moved(p, columns) })).sort((a, b) => b.m - a.m || a.i - b.i).map((x) => x.p);

// what the marks mean, said once for all panels
export function Legend({ columns, base, view, open }) {
  const study = columns.some((c) => c.kind === "study");
  const seeds = columns.some((c) => c.kind !== "study" && c.n > 2);
  const ranged = study || seeds;
  const over = study && seeds ? "seeds or the runs of a study" : study ? "the runs of the study" : "seeds";
  return html`<div class="clegend">
    <span><${Mark} slot=${-1} /><span class="mono">${base}</span></span>${columns.map((c) => html`<span key=${c.name}><${Mark} slot=${c.slot} /><span class="mono">${c.name}</span></span>`)}
    ${view === "change" && columns.length ? html`${ranged ? html`<span class="mut"><svg width="28" height="10" aria-hidden="true"><path d="M1 5h26" stroke=${BASE} stroke-width="2" stroke-opacity=".6" /><circle cx="14" cy="5" r="4" fill=${BASE} /></svg>a clear change, with its range over ${over}</span>` : null}
      <span class="mut"><svg width="12" height="12" aria-hidden="true"><circle cx="6" cy="6" r="4" fill="#fff" stroke=${BASE} stroke-width="2" /></svg>${ranged ? "could be chance, or no range to tell" : "a change without a range, which could be chance"}</span>
      <span class="mut cnote">${seeds ? "With a 95% range, about 1 change in 20 looks clear by chance. " : ""}${study ? "The range of a study holds 9 in 10 of its runs. " : ""}${study && open ? "Under it stands the input that moves the row most." : ""}
        ${ranged ? "" : html`Run the base and the others with <span class="mono">--seeds 4</span> to see which changes are clear.`}</span>` : null}
  </div>`;
}
