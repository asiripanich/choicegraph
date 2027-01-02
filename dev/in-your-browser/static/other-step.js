// The page of a step that is not a choice model: what it reads, what it writes, and its settings.
import { html, useState } from "./vendor/preact-htm.js";
import { plural } from "./common.js";
import { Steps } from "./probability-table.js";
import { StepSettings } from "./step-settings.js";

export function Flow({ step, edit, undo, changes, open }) {
  const io = step.io || { reads: [], writes: [] };
  return html`<div class="sheet"><div class="flow">
    <section><h2>Reads</h2>${io.reads.length ? io.reads.map((t) => html`<${Table} key=${t.name} t=${t} open=${open} how="Written by" many=${io.reads.length > 4} />`) : html`<p class="mut">Nothing the project knows of.</p>`}</section>
    <div class="arr" aria-hidden="true"><span></span></div>
    <section><h2>Writes</h2>${io.writes.length ? io.writes.map((t) => html`<${Table} key=${t.name} t=${t} open=${open} how="Read by" many=${io.writes.length > 4} />`) : html`<p class="mut">Nothing another step reads by name.</p>`}</section>
  </div><${StepSettings} step=${step} edit=${edit} undo=${undo} changes=${changes} open=${open} /></div>`;
}

function Table({ t, open, how, many }) {
  const [all, setAll] = useState(false);
  const most = many ? 3 : 6;
  const rows = all || t.rows.length <= most + 1 ? t.rows : t.rows.slice(0, most);
  return html`<div class="fc"><div class="fh"><b>${t.name}</b>${t.rows.length > most ? html`<span class="mut sm">${plural(t.rows.length, t.name === "files" ? "file" : "column")}</span>` : null}</div>
    ${rows.map((c) => html`<div class="fr" key=${c.column}>${c.column ? html`<span class="mono">${c.column}</span>` : null}<span class=${c.column ? "" : "fw"}>${c.says}</span>
      ${c.steps.length ? html`<span class="fb">${how} <${Steps} ids=${c.steps} open=${open} /></span>` : null}
      ${c.note ? html`<span class="fb">${c.note}</span>` : null}</div>`)}
    ${rows.length < t.rows.length ? html`<button class="link sm inrow" onClick=${() => setAll(true)}>Show the other ${t.rows.length - rows.length}</button>` : null}</div>`;
}
