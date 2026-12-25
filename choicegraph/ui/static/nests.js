// The nests of a model as a tree: all the alternatives on the left, each one on the right, and the scale of each nest.
import { html } from "./vendor/preact-htm.js";
import { fmt, labelOf } from "./common.js";
import { Files, Num, useNumbers } from "./sheet.js";

const LEAF = 23;
const COLUMN = 240;

const depthOf = (node) => node.children.length ? 1 + Math.max(...node.children.map(depthOf)) : 0;
export const countNests = (node) => node.children.reduce((n, c) => n + (c.children.length ? 1 + countNests(c) : 0), 0);

// the nests whose scale cannot be: not above 0, or larger than the nest around it
export function badNests(node, valueOf, above = 1) {
  return node.children.flatMap((c) => {
    if (!c.children.length) return [];
    const v = c.cell === null || c.cell < 0 ? above : valueOf(c.cell);
    return [...(v <= 0 || v > above ? [{ code: c.code, why: v <= 0 ? "Must be above 0" : `Above its parent's ${fmt(above)}` }] : []), ...badNests(c, valueOf, v)];
  });
}

export function Nests({ step, edit, changes }) {
  const model = step.model;
  const numbers = useNumbers(model, changes);
  const valueOf = (cell) => numbers.at(cell).value;
  const bad = new Map(badNests(model.tree, valueOf).map((b) => [b.code, b.why]));
  const levels = depthOf(model.tree);
  const x = (d) => d === 0 ? 20 : 220 + (d - 1) * COLUMN;
  const w = (d) => d === 0 ? 130 : 194;
  const leaves = x(levels) + 20;
  const nodes = [];
  const lines = [];
  let y = 22;
  const walk = (node, d) => {
    if (!node.children.length) {
      const at = y;
      y += LEAF;
      nodes.push(html`<div class="lf" style=${`left: ${leaves}px; top: ${at - 12}px`}>${node.name}${node.name === node.code ? null : html` <span class="mono nk">${node.code}</span>`}</div>`);
      return at;
    }
    const ends = node.children.map((c) => [walk(c, d + 1), c.children.length ? x(d + 1) : leaves - 4]);
    const why = bad.get(node.code);
    if (node.children.some((c) => !c.children.length)) y += why ? 26 : 8;  // room for what is wrong under the box
    const at = (ends[0][0] + ends[ends.length - 1][0]) / 2;
    const right = x(d) + w(d);
    lines.push([right, at, 20, 1], [right + 20, ends[0][0], 1, ends[ends.length - 1][0] - ends[0][0] + 1], ...ends.map(([to, end]) => [right + 20, to, end - right - 20, 1]));
    nodes.push(html`<div class=${`nd${why ? " bad" : ""}`} style=${`left: ${x(d)}px; top: ${at - 21}px; width: ${w(d)}px`}>
      <span class="nn"><span title=${node.name}>${node.name}</span>${node.code && node.code !== node.name ? html`<span class="mono nk">${node.code}</span>` : null}</span>
      ${node.cell !== null && node.cell !== -1 ? html`<${Num} key=${node.code} cells=${[numbers.at(node.cell)]} label=${`${node.name}, nest scale`} edit=${edit} locked=${!!model.coefficients_changed} box />` : null}
      ${why ? html`<span class="nw">${why}</span>` : null}</div>`);
    return at;
  };
  walk(model.tree, 0);
  return html`<div class="sheet"><div class="about"><p>Alternatives in the same nest are close substitutes: when one gets worse, its choosers mostly move to the others in its nest. The smaller the scale, the closer they are.</p>
      <p class="mut sm">Each scale is above 0 and no larger than its parent's. A nest makes no difference when its scale equals its parent's, or 1 for a nest that is in no other.${model.shared_with.length ? ` ${model.shared_with.map(labelOf).join(" and ")} ${model.shared_with.length === 1 ? "uses" : "use"} the same scales.` : ""}</p></div>
    <div class="tree" style=${`width: ${leaves + 340}px; height: ${y + 20}px`}>${lines.map(([left, top, width, height]) => html`<span class="ln" style=${`left: ${left}px; top: ${top}px; width: ${width}px; height: ${height}px`}></span>`)}${nodes}</div>
    <${Files} model=${model} /></div>`;
}
