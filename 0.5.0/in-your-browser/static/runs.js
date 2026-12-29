// What the pages about saved runs share: a run's status and time in words, and a table as a file has it.
import { html } from "./vendor/preact-htm.js";

export const chipOf = (outcome) => `chip ${outcome === "finished" ? "good" : outcome === "running" ? "live" : outcome === "checkpoint" ? "" : "bad"}`;

export function fmtSeconds(t) {
  if (t < 9.95) return `${t.toFixed(1)} s`;
  const s = Math.round(t), m = Math.floor(s / 60);
  return s < 60 ? `${s} s` : m < 60 ? `${m} min ${s % 60} s` : `${Math.floor(m / 60)} h ${m % 60} min`;
}

// which pass a step belongs to: of a calibration, and of a loop
export const passOf = (s) => [s.part && (s.iteration ? `calibration ${s.part}` : s.part), s.iteration && `pass ${s.iteration}`].filter(Boolean).join(", ");

export const PEAK = html`<th class="r" title="The most memory of its own the step's process held; in a run in blocks, that of every process added up">peak</th>`;

// ---------------------------------------------------------------------- a table as a file has it
function num(x) {
  if (x === null || x === undefined || x === "") return "";
  if (typeof x !== "number") return String(x);
  if (Number.isInteger(x)) return x.toLocaleString();
  const a = Math.abs(x);
  return a >= 100 ? x.toLocaleString(undefined, { maximumFractionDigits: 1 }) : a >= 1 ? x.toFixed(2) : x.toPrecision(3);
}

function signed(x) {
  if (typeof x !== "number" || x === 0) return num(x);
  return (x > 0 ? "+" : "") + num(x);
}

// changes: the columns change and ..._change are signed and coloured
export function Table({ t, changes }) {
  const cols = t.columns.map((c, i) => {
    const values = t.rows.map((r) => r[i]).filter((v) => v !== null && v !== "");
    return { number: values.length > 0 && typeof values[0] === "number", chg: changes && /(^|_)change$/.test(c), head: c.replace(/_/g, " ") };
  });
  return html`<div class="table-wrap"><table class="data">
    <thead><tr>${cols.map((c) => html`<th class=${c.number ? "r" : ""}>${c.head}</th>`)}</tr></thead>
    <tbody>${t.rows.map((r) => html`<tr>${r.map((v, i) => {
      const { number, chg } = cols[i];
      return html`<td class=${number ? `r mono${chg && v > 0 ? " up" : chg && v < 0 ? " down" : ""}` : ""}>${chg ? signed(v) : num(v)}</td>`;
    })}</tr>`)}</tbody></table>
    ${t.height > t.rows.length ? html`<p class="mut sm">the first ${t.rows.length} of ${t.height.toLocaleString()} rows</p>` : null}</div>`;
}
