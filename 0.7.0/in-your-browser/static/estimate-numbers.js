// The numbers of an estimation's models as tables: a row for each in words, a column for each segment or option, and a tick
// for what is fitted. No tick: it keeps the value it has. What they hold comes from ui/number_table.py, which writes a tick too.
import { html, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { first, plural, useKept, useSent } from "./common.js";
import { MINUS } from "./estimate-report.js";

const FEW = 8;  // the rows that show at first
const MANY = 30;  // from so many there is a box to find one

// two decimals, and two figures of what is smaller
const short = (x) => {
  const size = Math.abs(x), text = size && size < 0.1 ? String(Number(size.toPrecision(2))) : size.toFixed(2);
  return `${x < 0 ? MINUS : ""}${/e/.test(text) ? size.toFixed(6) : text}`;
};

// t: the table; put(cells, on): numbers, as the file writes them, that are fitted from now on, or keep their value; here(): what the
// file beside the model says is copied into this estimation
export function NumberTable({ t, put, here }) {
  const [fit, setFit] = useSent(t.fit);
  const [all, setAll] = useKept(`estimation|numbers|${t.model}`, false);
  const [text, setText] = useState("");
  const wide = t.columns.length, cells = t.rows.flatMap((r) => r.cells);
  const send = (some, on) => setFit(fit.map((was, i) => some.some((c) => c.i === i) ? on : was), () => put(some.map((c) => c.id), on));
  const find = text.trim().toLowerCase();
  const found = find ? t.rows.filter((r) => `${r.name} ${r.said || ""} ${r.of.join(" ")}`.toLowerCase().includes(find)) : t.rows;
  const shown = all || find || found.length <= FEW + 1 ? found : found.slice(0, FEW), left = found.length - shown.length;
  const n = fit.filter(Boolean).length;
  return html`<div class="cs-card en-card" role="group" aria-label=${`Coefficients of ${t.said}`}>
    <div class="cs-card-head"><h3>${first(t.said)}</h3><span class="mut right">${n} of ${plural(fit.length, "coefficient")} fitted</span></div>
    <p class="mut sm">${t.by ? `A column for each ${t.by}.` : ""}${t.also.length ? ` ${t.also.map(first).join(" and ")} ${t.also.length > 1 ? "read" : "reads"} the same coefficients.` : ""}</p>
    ${t.error ? html`<p class="cs-why" role="alert">${t.error}</p>` : null}
    ${t.rows.length > MANY ? html`<input type="search" class="en-find" aria-label=${`Find a coefficient of ${t.said}`} placeholder="Find a coefficient" value=${text} onInput=${(e) => setText(e.target.value)} />` : null}
    <div class="en-wide"><table class="en-table"><thead><tr>
        <th class="en-tick"><${Mixed} label=${`Fit every coefficient of ${t.said}`} on=${n} of=${fit.length} set=${(on) => send(cells, on)} /></th>
        <th class="en-name" scope="col">Coefficient</th>
        ${wide ? t.columns.map((c) => html`<th scope="col" class="r">${c}</th>`) : html`<th scope="col" class="r">Now</th>`}</tr></thead>
      <tbody>${shown.map((r) => html`<${Row} key=${r.name} ...${{ r, t, fit, send }} />`)}</tbody></table></div>
    ${left > 0 || all && !find && found.length > FEW + 1 ? html`<button class="link en-more" onClick=${() => setAll(!all)}>${left > 0 ? `Show ${left} more rows` : "Show fewer"}</button>` : null}
    ${find && !found.length ? html`<p class="mut">No coefficient has that in its name.</p>` : null}
    ${t.file ? html`<p class="mut sm es-by">As <span class="mono">${t.file}</span> says, for every estimation of the model. A coefficient that it holds and you tick is fitted in all of them. <button class="link" onClick=${here}>Change it for this one</button></p>` : null}
  </div>`;
}

function Row({ r, t, fit, send }) {
  const wide = t.columns.length, on = r.cells.filter((c) => fit[c.i]).length;
  const what = [r.said ? first(r.said) : r.name.split("[")[0], ...r.of].join(" · ");
  const groups = new Set(r.cells.map((c) => fit[c.i] ? c.group : null)), tied = [...groups].some((g) => g !== null);
  const at = (k) => r.cells.find((c) => c.at && c.at.includes(k)), across = r.cells.filter((c) => !c.at);
  const every = across.length && r.cells.length === across.length;  // one number, whatever the column
  const number = (c, label) => {
    const says = `${label ? `${what}, ${label}` : what}: ${short(c.value)}`;
    return r.cells.length === 1 ? html`<span class=${`en-num${fit[c.i] ? "" : " off"}`} title=${`${c.id}  ${c.value}`}>${short(c.value)}</span>` :
      html`<button class=${`en-num${fit[c.i] ? "" : " off"}`} aria-pressed=${fit[c.i] ? "true" : "false"} aria-label=${says} title=${`${c.id}  ${c.value}\n${fit[c.i] ? "Fitted. Press to keep it as it is" : "Stays as it is. Press to fit it"}`}
        onClick=${() => send([c], !fit[c.i])}>${short(c.value)}</button>`;
  };
  return html`<tr class=${on ? "" : "off"}>
    <td class="en-tick"><${Mixed} label=${`Fit ${what}`} on=${on} of=${r.cells.length} set=${(v) => send(r.cells, v)} /></td>
    <th scope="row" class="en-name"><span class=${r.said ? "" : "mono"}>${r.said ? first(r.said) : r.name.split("[")[0]}</span>${r.of.length ? html`<span> · ${r.of.join(" · ")}</span>` : null}
      ${r.said ? html` <small class="mono">${r.name}</small>` : null}${on ? null : html` <small class="en-stays">stays as it is</small>`}${tied ? html` <small>${groups.size === 1 && r.cells.length > 1 ? "one coefficient for the row" : "one coefficient with others"}</small>` : null}</th>
    ${!wide ? html`<td class="r">${across.map((c) => number(c, ""))}</td>` : every ? html`<td class="r en-all" colspan=${wide}>${across.map((c) => number(c, ""))} ${t.for_all ? html`<small>for all of them</small>` : null}</td>` :
      t.columns.map((says, k) => { const c = at(k) || across[0]; return html`<td class="r">${c ? number(c, says) : null}</td>`; })}</tr>`;
}

// a box to tick for several numbers: some of them make it neither on nor off, and a click then fits them all
function Mixed({ label, on, of, set }) {
  const box = useRef(null);
  useLayoutEffect(() => { box.current.indeterminate = on > 0 && on < of; });
  return html`<label><input ref=${box} type="checkbox" aria-label=${label} checked=${on === of} onChange=${() => set(on < of)} /></label>`;
}
