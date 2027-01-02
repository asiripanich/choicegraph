// The words of a note of the AI chat (chat-note.js): paragraphs, and lines with | between their cells as a table, as AIs write them with
// or without the line of dashes of Markdown. It is always drawn as text: nothing that the AI writes becomes HTML.
import { html } from "./vendor/preact-htm.js";

const DASHES = /^[\s|:-]*-[\s|:-]*$/, NUMBER = /^[+\-−–]?[$€£]?\d[\d.,]*\s*(%|points?)?$/;

const cellsOf = (line) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());

// [{text}, or {head, rows}] in the order of the lines. A table is two lines or more; where no dashes say so, its first line is the
// heading if it has no number, and a line with another number of cells starts a new table.
export function blocksOf(text) {
  const out = [];
  let run = [];
  const end = () => {
    const at = run.findIndex((l) => DASHES.test(l));
    if (at >= 1) {
      table([run[at - 1], ...run.slice(at + 1)].filter((l) => !DASHES.test(l)).map(cellsOf), true, run.slice(0, at - 1));
    } else {
      let part = [];
      for (const cells of run.filter((l) => !DASHES.test(l)).map(cellsOf)) {
        if (part.length && part[0].length !== cells.length) { table(part, false); part = []; }
        part.push(cells);
      }
      if (part.length) table(part, false);
    }
    run = [];
  };
  const table = (rows, headed, before = []) => {
    for (const line of before) out.push({ text: line });
    if (rows.length < 2 && !headed) { out.push({ text: rows[0].join(" | ") }); return; }
    const wide = Math.max(...rows.map((r) => r.length)), full = rows.map((r) => [...r, ...Array(wide - r.length).fill("")]);
    const head = headed || !full[0].some((c) => /\d/.test(c)) ? full.shift() : null;
    out.push({ head, rows: full });
  };
  for (const line of text.split("\n")) {
    if (line.includes("|") && cellsOf(line).length > 1) { run.push(line); continue; }
    if (run.length) end();
    if (line.trim()) out.push({ text: line.trim() });
  }
  if (run.length) end();
  return out;
}

// **bold** and `code`, which AIs write whatever they are told
const words = (text) => text.split(/(\*\*[^*]+\*\*|`[^`]+`)/).map((t) => t.length > 4 && t.startsWith("**") && t.endsWith("**") ? html`<b>${t.slice(2, -2)}</b>` : t.length > 2 && t.startsWith("`") && t.endsWith("`") ? html`<code>${t.slice(1, -1)}</code>` : t);

const Table = ({ head, rows }) => {
  const numbers = rows[0] ? rows[0].map((_, k) => rows.some((r) => r[k]) && rows.every((r) => !r[k] || NUMBER.test(r[k]))) : [];
  const as = (k) => numbers[k] ? "cn-num" : null;
  return html`<div class="cn-wide" tabindex="0" role="group" aria-label="Table of the note"><table>${head ? html`<thead><tr>${head.map((c, k) => html`<th class=${as(k)} scope="col">${words(c)}</th>`)}</tr></thead>` : null}
    <tbody>${rows.map((r) => html`<tr>${r.map((c, k) => html`<td class=${as(k)}>${words(c)}</td>`)}</tr>`)}</tbody></table></div>`;
};

export const NoteText = ({ text }) => blocksOf(text).map((b) => b.rows ? html`<${Table} ...${b} />`
  : /^#{1,6}\s/.test(b.text) ? html`<p><b>${b.text.replace(/^#+\s+/, "")}</b></p>` : html`<p>${words(b.text.replace(/^[-*]\s+/, "• "))}</p>`);
