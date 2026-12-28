// A step drawn from a table of shares: the strip of keys the table is matched by, where each key's value comes from
// and how to change it, and the table itself.
import { html, useRef, useState } from "./vendor/preact-htm.js";
import { hourName, labelOf, leave, percent, plural, soft, useDraft, useTall } from "./common.js";
import { Files } from "./sheet.js";

const ROWS_SHOWN = 40;

// some step names, and the rest behind "and N more"
export function Steps({ ids, open, most = 3 }) {
  const [all, setAll] = useState(false);
  const shown = all || ids.length <= most + 1 ? ids : ids.slice(0, most);
  return html`${shown.map((s, i) => html`${i ? " " : ""}<span class="nobr"><button class="slink" onClick=${() => open(s)}>${labelOf(s)}</button>${i < shown.length - 1 ? "," : ""}</span>`)}
    ${shown.length < ids.length ? html` <button class="link sm" onClick=${() => setAll(true)}>and ${ids.length - shown.length} more</button>` : null}`;
}

// a formula is long: the strip shows the columns it reads
const brief = (source) => {
  if (source.length < 34 && !source.includes("(")) return source;
  const names = [...new Set(source.match(/\b[a-z_]\w*\.\w+(?:\.\w+)*/gi) || [])];
  return names.length ? names.slice(0, 2).join(" or ") + (names.length > 2 ? " and more" : "") : "a formula";
};

export const sharesWarning = (sheet) => sheet && sheet.shape === "shares" ? sheet.keys.map((k) => k.warn[k.source]).find(Boolean) : null;

export function Shares({ step, edit, undo, open, find, finder, changes }) {
  const sheet = step.model.sheet;
  const keys = sheet.keys;
  const [chosen, setChosen] = useState(null);
  const [only, setOnly] = useState(null);
  const [everything, setEverything] = useState(false);
  const on = keys.findIndex((k) => k.name === chosen);
  const key = keys[on];
  const lead = keys[0] ? keys[0].values.filter(Boolean) : [];
  const pick = sheet.rows.length > ROWS_SHOWN + 5 && lead.length > 1 && lead.length < 16 ? (lead.includes(only) ? only : lead[0]) : null;
  const words = find.trim().toLowerCase();
  let rows = sheet.rows.filter((r) => pick === null || String(r[0]) === pick);
  if (words) rows = rows.filter((r) => r.slice(0, keys.length).join(" ").toLowerCase().includes(words));
  const left = everything || rows.length <= ROWS_SHOWN + 5 ? 0 : rows.length - ROWS_SHOWN;
  if (left) rows = rows.slice(0, ROWS_SHOWN);
  const n = keys.length;
  const wide = sheet.clock ? 43 : 82;
  const widths = keys.map((k) => Math.min(170, Math.max(62, 18 + 7.4 * Math.max(...k.values.map((v) => String(v).length), ...k.name.split("_").map((p) => p.length + 1)))));
  const cols = `20px ${widths.map((w) => `${w}px`).join(" ")} repeat(${sheet.columns.length}, ${wide}px)`;
  const from = widths.map((_, j) => 20 + widths.slice(0, j).reduce((a, b) => a + b, 0));  // the keys stay in sight, each at its place
  const mark = (j) => `${j === on ? "onk " : ""}${j === n - 1 ? "lastk" : ""}`;
  const flip = (name) => leave() && setChosen(chosen === name ? null : name);
  const mine = changes.groups.flatMap((g) => g.items).filter((c) => c.kind === "entry" && c.steps.includes(step.id));
  const changeOf = (k) => mine.find((c) => c.name === `match by ${k.key}`);
  return html`
    <div class="toolbar">${finder}${pick === null ? null : html`<div class="segs" role="group" aria-label=${keys[0].name}>${lead.map((v) => html`<button class=${`seg${v === pick ? " on" : ""}`} aria-pressed=${v === pick ? "true" : "false"} onClick=${() => { setOnly(v); setEverything(false); }}>${keys[0].names[v] || v}</button>`)}</div>`}</div>
    <div class="mstrip"><span class="ml"><b>Match by</b><span class="sm mut">Click one to see or change where its value comes from</span></span>
      ${keys.map((k) => html`<button key=${k.name} class=${`mk${k.name === chosen ? " on" : ""}${changeOf(k) ? " mch" : ""}`} aria-expanded=${k.name === chosen ? "true" : "false"} onClick=${() => flip(k.name)}>
        <span class="mn">${soft(k.name)}</span><span class="mf" title=${k.source}>from <span class="mono">${brief(k.source)}</span></span></button>`)}</div>
    ${key ? html`<${MatchPanel} key=${key.name} item=${key} file=${step.model.file} change=${changeOf(key)} edit=${edit} undo=${undo} open=${open} />` : null}
    <div class=${`sheet${sheet.clock ? " clock" : ""}`}><div style=${`min-width: ${20 + widths.reduce((a, b) => a + b, 0) + sheet.columns.length * wide}px`}>
      <div class="tr th sgh" style=${`grid-template-columns: ${cols}`}><span class="stick" style="left: 0"></span><span class="lastk stick" style=${`grid-column: span ${n}; left: 20px`}><b>Match by</b>, the keys of this table</span>
        <span style=${`grid-column: span ${sheet.columns.length}`}>${sheet.clock ? "Chance of each hour" : "Chance of each option"}</span></div>
      <div class="tr th shh" style=${`grid-template-columns: ${cols}`}><span class="stick" style="left: 0"></span>
        ${keys.map((k, j) => html`<span class=${`stick ${mark(j)}`} style=${`left: ${from[j]}px`}><button class=${`kh${j === on ? " on" : ""}`} onClick=${() => flip(k.name)}>${soft(k.name)}</button></span>`)}
        ${sheet.columns.map((c) => html`<span class="hc" title=${c.id}>${sheet.clock ? hourName(c.hour) : c.name}</span>`)}</div>
      ${rows.map((r, i) => html`<div class="tr" key=${i} style=${`grid-template-columns: ${cols}`}><span class="stick" style="left: 0"></span>
        ${r.slice(0, n).map((v, j) => html`<span class=${`kc stick ${mark(j)}`} style=${`left: ${from[j]}px`} title=${keys[j].names[v] || ""}>${v === "" ? "any" : v}</span>`)}
        ${r.slice(n).map((v) => html`<span class="sc" style=${`background: rgba(30,99,214,${(Math.sqrt(Math.max(v || 0, 0)) * 0.45).toFixed(3)})`}>${percent(v)}</span>`)}</div>`)}
      ${rows.length ? null : html`<p class="mut none">Nothing matches.</p>`}
      ${left ? html`<div class="below"><button class="link" onClick=${() => setEverything(true)}>Show the other ${plural(left, "row")}</button></div>` : null}
      <div class="where"><p><span class="mono">${sheet.file}</span> <span>the shares; edit them there and this page follows</span></p></div>
      <${Files} model=${step.model} />
    </div></div>`;
}

// As a setting (Box in common.js): what is typed stays in the box when an answer or another's edit of the file comes in.
function MatchPanel({ item, file, change, edit, undo, open }) {
  const [draft, setDraft] = useState(null);  // what is typed and not confirmed yet; null when nothing is
  const [sent, setSent] = useState(null);  // what is confirmed and not in the file yet, which gets it on one line
  const box = useRef(null);
  const last = useRef(null);  // the save before, which the next waits for
  const now = sent === null ? item.source : sent;
  const text = draft === null ? now : draft;
  const typed = text.trim() !== now.trim();
  const saved = text.trim() === item.source.trim();
  useTall(box, text);
  useDraft(!saved && text.trim() ? text : null, "formula");
  const put = async (value) => {
    const mine = Promise.resolve(last.current).then(() => edit("set_value", { path: ["prepare", "derived", item.key], value: value.trim() === item.standard ? "" : value.trim(), text: true }));
    last.current = mine;
    setDraft(null);
    setSent(value);
    const ok = await mine;
    if (last.current !== mine) return;
    setSent(null);
    if (!ok) setDraft((d) => d === null ? value : d);  // refused: it stays there to be put right
  };
  const values = item.values.filter((v) => v !== "");
  const said = values.length > 12 ? values.every((v) => /^\d+$/.test(v)) ? `${Math.min(...values)} to ${Math.max(...values)}` : `${values.slice(0, 10).join(", ")} and ${values.length - 10} more` : values.join(", ");
  const warning = item.warn[text.trim()];
  return html`<div class="mpan" role="region" aria-label=${`Where ${item.name} comes from`}>
    <div><h3 class="mono">${item.name}</h3>
      <p>${item.says || (item.end ? `${item.key} has to be this ${item.end === "low" ? "or more" : "or less"}.` : "A row is used when its value here is the same.")}</p>
      <p class="mut sm gap8">Values in the table: <span class="mono">${said}</span>${item.values.includes("") ? ", or any" : ""}</p>
      ${item.steps.length ? html`<p class="mut sm gap4">Written by <${Steps} ids=${item.steps} open=${open} /></p>` : null}
      ${item.inputs.length ? html`<p class="mut sm gap4">Comes from the inputs: <span class="mono">${item.inputs.slice(0, 4).join(", ")}</span>${item.inputs.length > 4 ? ` and ${item.inputs.length - 4} more` : ""}</p>` : null}</div>
    <div><label class="sm"><b>Take the value from</b>
        <textarea ref=${box} class=${`txt area${change ? " edited" : ""}`} rows="2" value=${text} onInput=${(e) => setDraft(e.target.value)} onBlur=${() => { if (!typed) setDraft(null); }}
          onKeyDown=${(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); if (typed && text.trim()) put(text); } if (e.key === "Escape") setDraft(null); }} /></label>
      ${item.options.length > 1 ? html`<div class="opts">${item.options.map((o) => html`<button class=${`opt${text.trim() === o ? " on" : ""}`} onClick=${() => { if (o !== now) put(o); else setDraft(null); }}>${o}</button>`)}</div>` : null}
      ${warning ? html`<p class="warn">${warning}</p>` : null}
      ${typed ? html`<div class="row-gap"><button class="btn strong" disabled=${!text.trim()} onClick=${() => put(text)}>Use this</button><button class="btn" onClick=${() => setDraft(null)}>Cancel</button></div>` : null}
      ${change && saved ? html`<div class="diff"><span class="mut">${file}, prepare: derived:</span>
          ${change.was === null ? null : html`<span class="old">− ${item.key}: ${change.was}</span>`}${change.now === null ? null : html`<span class="new">+ ${item.key}: ${change.now}</span>`}</div>
        <button class="link sm" onClick=${() => undo({ items: [change.id] })}>Undo this</button>` : null}</div>
  </div>`;
}
