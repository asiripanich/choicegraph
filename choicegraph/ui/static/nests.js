// The nests of a model as a tree: all the alternatives on the left, each one on the right, and the scale of each nest.
// What is clicked is picked, to be moved or made a nest of; what is dragged onto a nest goes in it.
import { html, useContext, useState } from "./vendor/preact-htm.js";
import { fmt, inCase, labelOf, Stopped, useDraft } from "./common.js";
import { Files, Num, useNumbers } from "./model-table.js";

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

// a model without nests: every option stands alone
const flat = (model) => ({ name: "Every alternative", code: "", cell: null, children: model.options.map((o) => ({ ...o, cell: null, children: [] })) });
const nestsIn = (node) => node.children.flatMap((c) => c.children.length ? [c, ...nestsIn(c)] : []);

export function Nests({ step, edit, changes }) {
  const model = step.model;
  const tree = model.tree || flat(model);
  const [picked, setPicked] = useState([]);
  const [over, setOver] = useState(null);  // the nest that something is dragged over
  const [dragged, setDragged] = useState(null);
  const locked = useContext(Stopped);
  const codes = new Set([...model.options.map((o) => o.code), ...nestsIn(tree).map((n) => n.code)]);
  const chosen = picked.filter((c) => codes.has(c));  // one that went in the meantime is picked no more
  const flip = (code) => setPicked((now) => now.includes(code) ? now.filter((c) => c !== code) : [...now.filter((c) => codes.has(c)), code]);
  const drop = (members) => setPicked((now) => now.filter((c) => !members.includes(c)));  // what was picked while the edit was on its way stays
  const move = async (members, to) => { if (await edit("move_members", { members, to })) drop(members); };
  const drags = (code) => locked ? {} : { draggable: true, onDragStart: (e) => { e.dataTransfer.setData("text/plain", code); e.dataTransfer.effectAllowed = "move"; setDragged(code); }, onDragEnd: () => { setDragged(null); setOver(null); } };
  const takes = (code) => ({
    onDragOver: (e) => { if (dragged !== null && dragged !== code) { e.preventDefault(); setOver(code); } },
    onDragLeave: () => setOver((o) => o === code ? null : o),
    onDrop: (e) => { e.preventDefault(); const members = chosen.includes(dragged) ? chosen : [dragged]; setOver(null); setDragged(null); if (dragged !== null) move(members, code); },
  });
  const numbers = useNumbers(model, changes);
  const valueOf = (cell) => numbers.at(cell).value;
  const bad = new Map(badNests(tree, valueOf).map((b) => [b.code, b.why]));
  const levels = depthOf(tree);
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
      nodes.push(html`<button class=${`lf${chosen.includes(node.code) ? " on" : ""}`} key=${`o${node.code}`} aria-pressed=${chosen.includes(node.code) ? "true" : "false"} onClick=${() => flip(node.code)} ...${drags(node.code)} style=${`left: ${leaves}px; top: ${at - 12}px`}>${node.name}${node.name === node.code ? null : html` <span class="mono nk">${node.code}</span>`}</button>`);
      return at;
    }
    const ends = node.children.map((c) => [walk(c, d + 1), c.children.length ? x(d + 1) : leaves - 4]);
    const why = bad.get(node.code);
    if (node.children.some((c) => !c.children.length)) y += why ? 26 : 8;  // room for what is wrong under the box
    const at = (ends[0][0] + ends[ends.length - 1][0]) / 2;
    const right = x(d) + w(d);
    lines.push([right, at, 20, 1], [right + 20, ends[0][0], 1, ends[ends.length - 1][0] - ends[0][0] + 1], ...ends.map(([to, end]) => [right + 20, to, end - right - 20, 1]));
    const name = html`<span title=${node.name}>${node.name}</span>${node.code && node.code !== node.name ? html`<span class="mono nk">${node.code}</span>` : null}`;
    const on = chosen.includes(node.code);
    nodes.push(html`<div class=${`nd${why ? " bad" : ""}${on ? " on" : ""}${over === node.code ? " over" : ""}`} key=${`n${node.code}`} data-nest=${node.code} ...${takes(node.code)} style=${`left: ${x(d)}px; top: ${at - 21}px; width: ${w(d)}px`}>
      ${node.code ? html`<button class="nn" aria-pressed=${on ? "true" : "false"} onClick=${() => flip(node.code)} ...${drags(node.code)}>${name}</button>` : html`<span class="nn">${name}</span>`}
      ${node.cell !== null && node.cell !== -1 ? html`<${Num} key=${node.code} cells=${[numbers.at(node.cell)]} label=${`${node.name}, nest scale`} edit=${edit} box />` : null}
      ${why ? html`<span class="nw">${why}</span>` : null}</div>`);
    return at;
  };
  walk(tree, 0);
  return html`<div class="sheet"><div class="about"><p>Alternatives in the same nest are close substitutes: when one gets worse, its choosers mostly move to the others in its nest. The smaller the scale, the closer they are.</p>
      <p class="mut sm">Each scale is above 0 and no larger than its parent's. A nest makes no difference when its scale equals its parent's, or 1 for a nest that is in no other.${model.shared_with.length ? ` ${model.shared_with.map(labelOf).join(" and ")} ${model.shared_with.length === 1 ? "uses" : "use"} the same scales.` : ""}</p></div>
    <${Picked} model=${model} tree=${tree} chosen=${chosen} move=${move} edit=${edit} clear=${() => drop(chosen)} />
    <div class="wide"><div class="tree" style=${`width: ${leaves + 340}px; height: ${y + 20}px`}>${lines.map(([left, top, width, height]) => html`<span class="ln" style=${`left: ${left}px; top: ${top}px; width: ${width}px; height: ${height}px`}></span>`)}${nodes}</div></div>
    <${Files} model=${model} /></div>`;
}

// what can be done with the options and nests that are picked
function Picked({ model, tree, chosen, move, edit, clear }) {
  const [name, setName] = useState("");
  const sent = useDraft(name.trim() || null, "nest");
  const nests = nestsIn(tree);
  if (!chosen.length) return html`<p class="nbar mut sm">Click an alternative or a nest to move it, or drag it onto a nest. Click several to make a nest of them.</p>`;
  const nameOf = (code) => (nests.find((n) => n.code === code) || model.options.find((o) => o.code === code)).name;
  const parentOf = (code) => [tree, ...nests].find((n) => n.children.some((c) => c.code === code)).code;
  const around = new Set(chosen.map(parentOf));
  const inside = new Set(chosen.flatMap((code) => { const n = nests.find((o) => o.code === code); return n ? [code, ...nestsIn(n).map((o) => o.code)] : []; }));
  const places = [...nests.filter((n) => !inside.has(n.code)), { code: "", name: "no nest" }].filter((n) => !(around.size === 1 && around.has(n.code)));
  const make = async () => { if (name.trim() && await sent(edit("add_nest", { name: name.trim(), members: chosen }))) { setName(""); clear(); } };
  const nest = chosen.length === 1 && nests.find((n) => n.code === chosen[0]);
  return html`<div class="nbar row-gap" role="region" aria-label="What is picked"><b>${chosen.map(nameOf).join(", ")}</b>
    ${places.length ? html`<label class="sm">Move to <select value="?" onChange=${(e) => move(chosen, e.target.value)}><option value="?" disabled>choose a nest</option>${places.map((n) => html`<option value=${n.code}>${n.name}${n.code && n.code !== n.name ? ` (${n.code})` : ""}</option>`)}</select></label>` : null}
    ${around.size === 1 ? html`<label class="sm">New nest <input class="txt" value=${name} placeholder=${inCase(model, "active")} onInput=${(e) => setName(e.target.value)} onKeyDown=${(e) => { if (e.key === "Enter") make(); }} /></label><button class="btn" disabled=${!name.trim()} onClick=${make}>Make a nest of ${chosen.length === 1 ? "it" : "them"}</button>` : null}
    ${nest ? html`<button class="btn" onClick=${async () => { if (await edit("delete_nest", { name: nest.code })) clear(); }}>Take out the nest</button>` : null}
    <button class="link" onClick=${() => { setName(""); clear(); }}>Clear</button></div>`;
}
