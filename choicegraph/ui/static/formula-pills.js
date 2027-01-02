// A formula as it is read: each name is a pill that says what it is in a word or two, coloured by whose data it is. The same
// pieces stand in the box that a formula is written in (formula-box.js). The person picks how the names show (Views): in words, as
// the file names them, or the text of the file as it is.
import { html, useContext, useMemo } from "./vendor/preact-htm.js";
import { usePhone } from "./common.js";
import { comparedWith, pieces } from "./syntax.js";
import { bare, COEF, Names, Spec } from "./formula-names.js";

const PATHS = {
  house: "M2.5 7.6 8 3l5.5 4.6M4 6.6V13h8V6.6",
  person: "M8 7.6a2.6 2.6 0 1 0 0-5.2 2.6 2.6 0 0 0 0 5.2ZM3 14c.3-3 2.3-4.5 5-4.5s4.7 1.5 5 4.5",
  route: "M4.5 12.5h5a2.5 2.5 0 0 0 0-5h-3a2.5 2.5 0 0 1 0-5h5M3 12.5a1.5 1.5 0 1 0 1.5-1.5",
  arrow: "M2.5 8h11M9.5 4l4 4-4 4",
  car: "M2.5 11.5V8.3L4.3 4.5h7.4l1.8 3.8v3.2h-11ZM2.5 8.3h11M5 11.5V13M11 11.5V13",
  pin: "M8 14.5S3.2 10 3.2 6.4a4.8 4.8 0 0 1 9.6 0C12.8 10 8 14.5 8 14.5ZM8 8a1.7 1.7 0 1 0 0-3.4A1.7 1.7 0 0 0 8 8Z",
  pins: "M4.7 14.4S.9 10.9.9 8a3.8 3.8 0 0 1 7.6 0c0 2.9-3.8 6.4-3.8 6.4ZM15.9 8.6S13 5.9 13 3.7a2.9 2.9 0 0 1 5.8 0c0 2.2-2.9 4.9-2.9 4.9ZM8 14.7h1.1M11.6 14.5l1.1-.3M15 12.9c.4-.4.7-.9.8-1.5",
  clock: "M8 14A6 6 0 1 0 8 2a6 6 0 0 0 0 12ZM8 4.8V8l2.3 1.5",
  lock: "M4 7.5h8V13H4V7.5ZM5.5 7.5V5.3a2.5 2.5 0 0 1 5 0v2.2",
  spark: "M8 2.2 9.5 6.5 13.8 8 9.5 9.5 8 13.8 6.5 9.5 2.2 8l4.3-1.5L8 2.2Z",
  table: "M2.5 3.5h11v9h-11v-9ZM2.5 7h11M6.5 7v5.5",
};
const WIDE = "pins";  // from one zone to another: two pins and the way between them need more room
export const Icon = ({ is }) => is === "beta" ? html`<span class="beta" aria-hidden="true">β</span>` :
  html`<svg class=${is === WIDE ? "pic wide" : "pic"} viewBox=${is === WIDE ? "0 1.15 20 13.7" : "0 0 16 16"} aria-hidden="true"><path d=${PATHS[is] || PATHS.table} /></svg>`;
export const Pill = ({ look, children, more = "", ...rest }) => html`<span class=${`pill w-${look.tint} ${more}`} ...${rest}><${Icon} is=${look.icon} />${children && html`<span>${children}</span>`}</span>`;

export const GLYPH = { "*": "×", "==": "=", "!=": "≠", ">=": "≥", "<=": "≤", "-": "−" };
const words = (key) => key === "alt" ? "alternative" : key.replace(/_/g, " ");

// How the piece at i shows: {as: its kind on the page, text, title, look: whose it is, by: the key that a coefficient is read
// by}. mean(i): what the name there is (formula-names.js), or null. view: words or names
export function shown(names, ps, i, view, mean) {
  const { k, t, key, name } = ps[i], file = view === "names";
  if (k === "coef") {
    const by = key.join() === names.usualKey.join() ? "" : key.length ? `by ${key.map(words).join(", ")}` : "one coefficient";
    return { as: "pill", look: COEF, text: file ? name : bare(name), title: t, by };
  }
  if (k === "name") {
    if (ps[i + 1]?.t === "(") return { as: "fn", text: t };
    const x = mean(i);
    return x ? { as: "pill", look: x.look, text: file ? t.replace(/^chooser\./, "") : x.word, title: `${t}${x.says ? `: ${x.says}` : ""}` } : { as: "loose", text: t };
  }
  if (k === "num" || k === "str" || k === "fixed") {
    const of = comparedWith(ps, i), x = of >= 0 && ps[of].k === "name" ? mean(of) : null, code = x && x.codes[t];
    if (code && ["==", "!=", "in", "not"].includes(ps[of + 1].t)) return { as: "code", look: x.look, text: file ? t : code, title: `${t}: ${code}` };
    return { as: "num", text: file || k === "num" ? t : { True: "yes", False: "no", None: "nothing" }[t] || t.slice(1, -1), title: code ? `${t}: ${code}` : k === "num" ? undefined : t };
  }
  return { as: k === "word" ? "word" : k === "bad" ? "bad" : "()[]".includes(t) ? "shut" : t === "," ? "comma" : "op", text: GLYPH[t] || t };
}

// one piece on the page. at: its place, for a click; more: other classes; tiny: its picture alone, where there is no room
export function piece(x, at, more = "", tiny = false) {
  const { as, text, title, look, by, made } = x;
  if (as === "pill") return html`<${Pill} look=${look} more=${more} data-at=${at} data-made=${made} title=${title}>${tiny ? null : text}${by && !tiny ? html`<i>${by}</i>` : null}<//>`;
  return html`<span class=${`k-${as}${look ? ` w-${look.tint}` : ""} ${more}`} data-at=${at} title=${title}>${text}</span>`;
}

// ------------------------------------------------------------------ the formulas of a model that is open
const readers = new WeakMap(), cuts = new WeakMap(), drawn = new WeakMap();
export const readerOf = (model) => readers.get(model) || readers.set(model, new Names(model)).get(model);

// a term or a part of the spec, cut up: its pieces, and what the server says that each name of it means
function cut(names, one) {
  if (!cuts.has(one)) {
    const ps = pieces(one.text), refs = new Map(), said = names.model.names;
    let at = 0;
    for (const t of one.tokens) { if (t.ref) refs.set(at, t.ref); at += t.text.length; }
    const means = ps.map((p) => p.k === "name" && said[refs.get(p.a)] ? { ...names.entry(p.t, said[refs.get(p.a)]), ref: refs.get(p.a) } : null);
    cuts.set(one, { ps, means });
  }
  return cuts.get(one);
}

// a formula that the page has only in tokens, as one that is cut up
const joined = new WeakMap();
export const ofTokens = (it) => joined.get(it) || joined.set(it, { text: it.formula.map((t) => t.text).join(""), tokens: it.formula }).get(it);

// what stays together when the line is full: a name and what it is compared with, and a bracket with what stands in it next
function groups(ps) {
  const out = [], compare = (t) => ["==", "!=", "<", "<=", ">", ">=", "in"].includes(t.t);
  ps.forEach((t, i) => {
    const before = ps[i - 1];
    const tied = i && ([")", "]", ","].includes(t.t) || ["(", "["].includes(before.t) || t.t === "(" && before.k === "name" || compare(t) || compare(before));
    if (tied) out.at(-1).push(i); else out.push([i]);
  });
  return out;
}

// The formula of a term or of a part, to be read. A click on a piece says which one it is by data-at. narrow: there is little room,
// so the coefficient in front, whose number stands beside it, is its sign alone. ask(ref): what a name is is asked instead, and
// on is the one that is told. made: the names in it that show their formula when they are pointed at (names.js), by what they are
export function Formula({ model, one, ask, on }) {
  const { view } = useContext(Spec);
  return useMemo(() => formulaOf(model, one, view, { ask, on }), [model, one, view, ask && on]);
}
// hide: the pieces that are left out; said: a piece -> {text, title} of the number that stands in its place
export function formulaOf(model, one, view = "words", { narrow = false, ask = null, on = null, made = null, hide = null, said = null } = {}) {
  const plain = !ask && !hide && !said;
  const have = plain && drawn.get(one), how = `${view}${narrow}${!!made}`;
  if (have && have.how === how) return have.it;
  if (view === "text") return html`<code class="raw">${made && made.size ? one.tokens.map((t) => t.ref && made.has(t.ref) ? html`<span class="made" data-made=${t.ref}>${t.text}</span>` : t.text) : one.text}</code>`;
  const names = readerOf(model), { ps, means } = cut(names, one), missing = one.missing || [];
  const draw = (i) => {
    const x = said && said.has(i) ? { as: "num", ...said.get(i) } : shown(names, ps, i, view, (j) => means[j]), its = made && means[i] && made.has(means[i].ref) ? means[i].ref : null;
    if (its) Object.assign(x, { title: undefined, made: its });  // the box says it
    const it = piece(x, i, `${its ? "made " : ""}${view === "names" ? "mono" : ""}${ps[i].k === "coef" ? missing.includes(ps[i].name) ? " gone" : "" : means[i] && means[i].nowhere ? " gone" : ""}${ask && means[i] && means[i].ref === on ? " on" : ""}`, narrow && !i && x.look === COEF && view === "words");
    return ask && means[i] ? html`<button class="asks" aria-expanded=${means[i].ref === on ? "true" : "false"} aria-label=${`${ps[i].t}: show what it is`} onClick=${() => ask(means[i].ref)}>${it}</button>` : it;
  };
  const kept = groups(ps).map((g) => hide ? g.filter((i) => !hide.has(i)) : g).filter((g) => g.length);
  const it = html`<span class="fx">${kept.map((g) => g.length > 1 ? html`<span class="tied">${g.map(draw)}</span>` : draw(g[0]))}</span>`;
  if (plain) drawn.set(one, { how, it });
  return it;
}

export const VIEWS = [["words", "Labels", "What each name is, in a word or two"], ["names", "Names", "The names as the file has them"], ["text", "YAML", "The YAML of the file, as it is"]];
// the switch between them: beside the head of the table of the formulas, or over formulas that stand in no table
export function Views() {
  const { view, pick } = useContext(Spec), small = usePhone();
  if (small) return html`<select class="views" aria-label="How the names show" data-writes value=${view} onChange=${(e) => pick(e.target.value)}>${VIEWS.map(([id, name]) => html`<option value=${id}>${name}</option>`)}</select>`;
  return html`<span class="views" role="group" aria-label="How the names show" data-writes>${VIEWS.map(([id, name, says]) =>
    html`<button class=${view === id ? "on" : ""} aria-pressed=${view === id ? "true" : "false"} title=${says} onClick=${() => pick(id)}>${name}</button>`)}</span>`;
}
