// The chart in a note of the AI chat (chat-note.js), from numbers alone: what chat/results.py, chat/who_gains.py and chat/note_figure.py
// made. It looks as chat/chart.html does in the chat: a bar for a number, a dot for a change with a line for the range that chance leaves.
import { html } from "./vendor/preact-htm.js";

const number = (x) => typeof x === "number" && Number.isFinite(x);

// where a number stands between the least and the most, zero among them, in percent
function scaleOf(rows) {
  const ends = [0, ...rows.flatMap((r) => [r.x, r.low, r.high]).filter(number)], low = Math.min(...ends), wide = Math.max(...ends) - low || 1;
  return (x) => 2 + 96 * (x - low) / wide;
}

function Track({ row, at, dot }) {
  const zero = at(0), ends = number(row.low) && number(row.high);
  const from = Math.min(zero, number(row.x) ? at(row.x) : zero), to = Math.max(zero, number(row.x) ? at(row.x) : zero);
  return html`<span class="cf-track" aria-hidden="true"><i class="cf-zero" style=${`left: ${zero}%`}></i>
    ${!number(row.x) ? null : dot ? html`${ends ? html`<i class=${row.clear ? "cf-range" : "cf-range chance"} style=${`left: ${at(row.low)}%; width: ${at(row.high) - at(row.low)}%`}></i>` : null}
      <i class=${row.clear === false ? "cf-dot chance" : "cf-dot"} style=${`left: ${at(row.x)}%`}></i>`
    : html`<i class=${row.x < 0 ? "cf-bar less" : "cf-bar"} style=${`left: ${from}%; width: ${to - from}%`}></i>`}</span>`;
}

function Rows({ part, at }) {
  const dot = part.kind === "changes";
  return html`<ul class="cf-rows">${part.rows.map((r) => html`<li class=${r.apart ? "apart" : null}><span>${r.label}</span><${Track} row=${r} at=${at} dot=${dot} />
    <b class=${r.clear === false ? "chance" : null}>${dot ? r.by : r.now}</b></li>`)}</ul>`;
}

const Tiles = ({ part }) => html`<dl class="cf-tiles">${part.rows.map((r) => html`<div><dt>${r.label}</dt><dd>${r.now}</dd></div>`)}</dl>`;

export function Figure({ figure }) {
  const parts = (figure.parts || []).filter((p) => p.rows && p.rows.length), chance = parts.some((p) => p.kind === "changes" && p.rows.some((r) => r.clear === false));
  const bars = scaleOf(parts.filter((p) => p.kind === "bars").flatMap((p) => p.rows));  // one scale, so that two options can be compared
  const all = figure.together ? scaleOf(parts.flatMap((p) => p.rows)) : null;  // changes of one unit, such as those of several groups
  return html`<figure class="chat-figure">${figure.title ? html`<figcaption><b>${figure.title}</b>${figure.about ? html`<span>${figure.about}</span>` : null}</figcaption>` : null}
    ${parts.map((p) => html`${p.title ? html`<h4>${p.title}</h4>` : null}${p.kind === "tiles" ? html`<${Tiles} part=${p} />` : html`<${Rows} part=${p} at=${p.kind === "bars" ? bars : all || scaleOf(p.rows)} />`}${p.more ? html`<p class="mut">${p.more}</p>` : null}`)}
    ${chance ? html`<p class="mut">A hollow dot could be chance.${parts.some((p) => p.rows.some((r) => number(r.low))) ? " The line is the range." : ""}</p>` : null}${figure.note ? html`<p class="mut">${figure.note}</p>` : null}</figure>`;
}
