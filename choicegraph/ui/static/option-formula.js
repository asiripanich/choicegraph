// The whole utility of one option, in one line: its terms added up, each with its numbers in the place of its coefficients.
// The server says which terms the option has and writes the attributes that differ by option (ui/option_formulas.py); a
// term whose number is 0 is left out here, for the keys that are picked. A long one shows its first terms, and all of them,
// one to a line, when asked.
import { html, useContext, useState } from "./vendor/preact-htm.js";
import { fmt, plural } from "./common.js";
import { formulaOf } from "./formula-pills.js";
import { pieces } from "./syntax.js";
import { Spec } from "./formula-names.js";

const SHOWN = 3;  // so many terms of a long one, and one more is shown rather than counted

// the number that a coefficient of a term has for an option, at the keys that are picked; null where the file gives none
function numberOf(model, term, place, option, picked) {
  const ref = model.sheet.refs[term][place];
  if (!ref) return null;
  const cells = ref.cells[ref.picks.map((i) => picked[i] || 0).join(",")] || [];
  const column = ref.span === "each" ? model.sheet.columns.findIndex((c) => c.id === option) : 0;
  const cell = cells[column], width = model.columns.length;
  if (cell === undefined || cell < 0) return null;
  const text = model.rows[Math.floor(cell / width)].values[model.columns[cell % width]];
  return text.trim() === "" ? null : Number(text);
}

// A term of the option as it is added: {key, minus, formula}, or null where a number that it is multiplied by is 0
function termOf(model, at, option, picked, view) {
  const one = model.formulas.texts[at], ps = pieces(one.text);
  const spots = ps.map((p, i) => p.k === "coef" ? i : -1).filter((i) => i >= 0);
  const numbers = spots.map((_, k) => numberOf(model, one.term, one.refs[k], option, picked));
  const factor = (k) => one.drops.includes(one.refs[k]);
  if (numbers.some((v, k) => factor(k) && !v)) return null;
  const hide = new Set(), said = new Map();
  let minus = false;
  if (ps[0].t === "-") { minus = true; hide.add(0); }
  spots.forEach((i, k) => {
    let v = numbers[k];
    if (v === null) return;  // the name stays
    if ((i === 0 || i === 1 && minus) && factor(k) && v < 0) { minus = !minus; v = -v; }  // two minus signs are a plus
    // a number of 1 says nothing beside what it multiplies
    const by = ps[i + 1]?.t === "*" ? i + 1 : ps[i - 1]?.t === "*" ? i - 1 : -1;
    if (v === 1 && factor(k) && by >= 0) { hide.add(i); hide.add(by); } else said.set(i, { text: fmt(v), title: ps[i].t });
  });
  const formula = formulaOf(model, one, view === "text" ? "names" : view, { hide, said });
  return { key: at, minus, formula };
}

export function OptionFormula({ model, option, name, picked }) {
  const { view } = useContext(Spec);
  const [all, setAll] = useState(false);
  const places = model.formulas && model.sheet && model.formulas.options[option];
  if (!places) return null;
  const terms = places.map((at) => termOf(model, at, option, picked, view)).filter(Boolean);
  const long = terms.length > SHOWN + 1, shown = long && !all ? terms.slice(0, SHOWN) : terms;
  return html`<div class=${`whole${long && all ? " open" : ""}`} role="group" aria-label=${`Utility of ${name}`}>
    <span class="wl">Utility =</span>
    ${shown.map((t, i) => html`<span class="wt" key=${t.key}>${i || t.minus ? html`<span class="k-op">${t.minus ? "−" : "+"}</span>` : null}${t.formula}</span>`)}
    ${terms.length ? null : html`<span class="wt">0</span>`}
    ${long ? html`<button class="link sm" aria-expanded=${all ? "true" : "false"} onClick=${() => setAll(!all)}>${all ? "Show less" : `+ ${plural(terms.length - SHOWN, "more term")}`}</button>` : null}
  </div>`;
}
