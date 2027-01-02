// What can be written at the caret of a formula: the parts {title, items} of the list that opens under it, the best first. An
// item is {kind, insert, label, code, says, look, entry}: what is put in, how it is called, how it is written, and what it is.
// Beside that, what is wrong with a formula and what would mend it, and a name for a new coefficient.
import { keyed } from "./caret.js";
import { first, plural } from "./common.js";
import { callAround, comparedWith, unread } from "./syntax.js";
import { bare, COEF } from "./formula-names.js";

const VALUE = new Set(["name", "coef", "num", "fixed", "str"]);
const SIGNS = [["*", "times"], ["+", "plus"], ["-", "minus"], ["/", "divided by"]];
const TESTS = [["==", "is"], [">", "is more than"], ["<", "is less than"]];
const BOTH = [["and", "both hold"], ["or", "either holds"]];

// How well what is typed fits a text: {score, at: the letters that fit}, or null. The start of a word counts most, then the
// starts of several words (shops car), a part in the middle, and the first letters of the words (nw for num_workers)
export function match(typed, text) {
  const t = text.toLowerCase(), s = typed.toLowerCase(), run = (i, n = s.length) => Array.from({ length: n }, (_, k) => i + k);
  if (!s) return { score: 1, at: [] };
  if (t.startsWith(s)) return { score: t === s ? 120 : 100 - Math.min(20, t.length - s.length) / 4, at: run(0) };
  const starts = [...t.matchAll(/(^|[\s_./,(-])(\w)/g)].map((m) => m.index + m[1].length), word = starts.find((i) => t.startsWith(s, i));
  if (word !== undefined) return { score: 80 - word / 10, at: run(word) };
  const words = s.split(/[\s_]+/).filter(Boolean);
  if (words.length > 1) {
    const at = words.map((w) => starts.find((i) => t.startsWith(w, i)));
    if (!at.includes(undefined)) return { score: 70, at: at.flatMap((i, k) => run(i, words[k].length)) };
  }
  const inside = t.indexOf(s);
  if (inside >= 0 && s.length > 1) return { score: 50 - inside / 10, at: run(inside) };
  if (s.length < 2 || words.length > 1) return null;
  const at = [];
  for (const c of s) { const i = starts.find((x) => x > (at.at(-1) ?? -1) && t[x] === c); if (i === undefined) return null; at.push(i); }
  return { score: 40, at };
}
// the items that fit, the best first. by: [which text of an item, how much more a fit there counts]
const rank = (items, typed, by) => items.map((x) => {
  const best = by.map(([k, more]) => ({ k, more, m: match(typed, x[k] || "") })).filter((b) => b.m).sort((a, b) => b.m.score + b.more - a.m.score - a.more)[0];
  return best && { ...x, hit: { [best.k]: best.m.at }, score: best.m.score + best.more + (x.lift || 0) };
}).filter(Boolean).sort((a, b) => b.score - a.score);

const named = (names, x) => ({ kind: "name", insert: x.name, label: x.word, code: names.short(x.name), says: x.says, look: x.look, entry: x, lift: x.used ? 9 : 0 });
const sign = ([insert, says], more) => ({ kind: "sign", insert, label: insert, says, ...more });

// left, draft, right: the state of the caret (caret.js). term: which term is written, null for a new one or none
export function suggest(names, { left, draft, right, fresh }, { term = null } = {}) {
  const typed = fresh ? "" : draft.trim(), before = left.at(-1), out = [];
  const add = (title, items, more) => { if (items.length) out.push({ title, items, ...more }); return out; };
  const [, head, tail] = /^((?:\w+\.)*\w+(?:\[\s*alt\s*\])?)\.(\w*)$/.exec(typed) || [null, null, typed];
  const terms = names.section === "terms";

  const about = comparedWith(left, left.length), of = about >= 0 && left[about].k === "name" ? names.piece(left, about) : null;
  if (of && !head) {
    const items = values(names, of, before.t === "-", ["<", "<=", ">", ">="].includes(left[about + 1].t)), found = typed ? rank(items, typed, [["label", 0], ["code", 5]]) : items;
    const text = /^\w+$/.test(typed) && (of.holds === "text" || Object.keys(of.codes)[0]?.[0] === "'") && !items.some((x) => x.insert === `'${typed}'`);  // typed without its quotes
    add(of.word, [...found, ...(text ? [{ kind: "value", insert: `'${typed}'`, label: typed, code: `'${typed}'`, says: "this text" }] : [])], { of });
    if (out.length && (typed || !fresh)) return out;
  }
  if (/^[-\d.'"]/.test(typed)) return out;  // a number or a text of the person's own
  if (fresh && fresh.k === "num") return out;
  if (fresh && fresh.k === "coef") return terms ? numbers(names, "", [...left, ...right], term, add, fresh.name) : out;
  if (head === "p" || head === "c" && names.constants.size) return head === "p" ? numbers(names, tail, [...left, ...right], term, add) : add("Constants of the project", rank(constants(names), tail, [["label", 0], ["code", 0]]));
  if (head) {
    const leg = /^(\w+)\[/.exec(head), place = leg ? null : names.place(head);
    const some = leg ? [...names.each.keys()].map((x) => names.at(`${leg[1]}[alt].${x}`)).filter(Boolean) : place ? names.of(place) : [];
    return add(place ? `${place.typed[0] || place.name}. ${place.says}` : "What each alternative reads", rank(some.map((x) => ({ ...named(names, x), code: x.name.slice(x.name.lastIndexOf(".") + 1) })), tail, [["code", 4], ["label", 2], ["says", -10]]), { place });
  }

  const call = callAround([...left, { k: "name", t: "" }], left.length), rows = names.counted([...left, { k: "name", t: "" }], left.length);
  if (names.prepare && call && !call.arg && ["count", "sum", "mean", "any"].includes(call.name)) {  // whose rows are counted
    return add("The rows that belong to it", rank([...names.rows.values()].map((r) => ({ kind: "name", insert: r.name, label: r.name, code: r.name, says: r.says, look: names.whose[r.table] })), typed, [["label", 0], ["says", -10]]));
  }
  if (rows) {  // a column of theirs
    const some = [...(names.columns.get(rows.table) || new Map()).keys()].map((c) => names.piece([...left, { k: "name", t: c }], left.length)).filter((x) => x && !x.late.length);
    if (typed || !VALUE.has(before.k)) add(first(rows.says), rank(some.map((x) => named(names, x)), typed, [["code", 4], ["label", 2], ["says", -10]]), { small: false });
    if (typed) return out;
  }

  if (!typed && before && (VALUE.has(before.k) || before.t === ")" || before.t === "]")) return fresh ? out : after(names, left, right, add);

  const starts = beginnings(names), some = functions(names);
  if (right[0]?.t === "(") {  // the function of a bracket
    add("Work it out", typed ? rank(some, typed, [["label", 6]]) : fresh ? some.sort((a, b) => (b.insert === fresh.t) - (a.insert === fresh.t)) : []);
    if (out.length) return out;
  }
  const given = [...names.given.keys()].map((name) => named(names, names.at(name)));
  add(names.section === "period" ? "One time of day for all" : "The alternatives", typed ? rank(given, typed, [["label", 0], ["code", 0]]) : given);
  if (!typed) {
    const x = fresh ? names.at(names.canonical(draft) || "") : null;  // a name was opened: the others of its place
    if (x && !names.given.has(x.name)) {
      const place = names.places.find((p) => names.of(p).some((y) => y.name === x.name)), mine = place ? names.of(place) : names.every.filter((y) => y.whose === x.whose);
      return add(place ? `${place.typed[0] || place.name}. ${place.says}` : "Others like it", mine.map((y) => named(names, y)).sort((a, b) => (b.insert === x.name) - (a.insert === x.name) || b.lift - a.lift), { of: x, place });
    }
    if (!left.length && !right.length) add("Begin with", starts, { small: true });
    add(terms ? "This model reads" : "Read here already", names.every.filter((y) => y.used).slice(0, 30).map((y) => named(names, y)));
    return rows ? out : add("Work it out", some.slice(0, 6));
  }
  add("Whose", rank(starts, typed, [["label", 20], ["code", 10]]).filter((x) => x.score > 75), { small: true });
  add("Names", rank(names.every.map((x) => named(names, x)), typed, [["code", 4], ["label", 3], ["says", -12]]).slice(0, 40));
  add("Work it out", rank(some, typed, [["label", 6]]));
  return add("Words", rank([...BOTH, ["not", "the opposite"], ["in", "is one of a list"]].map((x) => sign(x)), typed, [["label", 0]]).filter((x) => x.score > 90), { small: true });
}

const functions = (names) => [...names.functions.values()].map((f) => ({ kind: "function", insert: f.name, label: f.name, code: f.sign, says: f.says }));
const constants = (names) => [...names.constants.values()].map((c) => ({ kind: "constant", insert: `c.${c.name}`, label: c.word, code: `c.${c.name}`, says: c.says, look: names.whose.constants, entry: names.at(`c.${c.name}`) }));
function beginnings(names) {
  const places = names.places.filter((p) => p.near && p.typed.length && p.name).map((p) => ({ kind: "place", insert: `${p.typed[0]}.`, label: `${p.typed[0]}.`, code: p.typed.join(" "), says: p.says, look: names.whose[p.table] || {}, count: names.of(p).length }));
  if (names.section === "terms") places.unshift({ kind: "place", insert: "p.", label: "p.", code: "p coefficient number", says: "a coefficient of the model", look: COEF, count: names.coefs.size });
  if (names.constants.size) places.push({ kind: "place", insert: "c.", label: "c.", code: "c constant", says: "a constant of the project", look: names.whose.constants, count: names.constants.size });
  return places;
}

// p.: the coefficients of the model, and a new one, by the keys that the model reads its coefficients by. It is called what was typed,
// letter by letter, as that is what Save writes. now: the one that is opened
function numbers(names, said, others, term, add, now = null) {
  const labels = (names.model.sheet || {}).labels || [], typed = said.replace(/^coef(ficient)?_/, "");
  const items = [...names.coefs.values()].map((c) => ({ kind: "number", piece: keyed(names, c.name), insert: `p.${c.name}`, label: bare(c.name), code: c.name, coef: c, look: COEF, lift: c.name === now ? 99 : c.terms.length ? 0 : 8,
    says: c.terms.length ? [...new Set(c.terms.map((i) => labels[i]).filter(Boolean))].join("; ") : "no term reads it" }));
  const found = rank(items, typed, [["label", 6], ["code", 4], ["says", -6]]);
  const name = typed ? names.coef(said) : nameFor(names, others);
  const keys = [names.keyFor(others), names.usualKey, ...[...names.coefs.values()].map((c) => c.key)].filter((k, i, all) => all.findIndex((x) => x.join() === k.join()) === i).slice(0, 4);
  const made = names.has(name) || names.coefs.has(name) ? [] : keys.map((key, i) => ({ kind: "number", fresh: true, piece: keyed(names, name, key), insert: `p.${name}`, label: bare(name), code: name, look: COEF, coef: { name, key, terms: [], rows: [] },
    says: `${i ? "" : "new, "}${key.length ? `one for each ${key.map((k) => k === "alt" ? "alternative" : k.replace(/_/g, " ")).join(" and ")}` : "one coefficient"}` }));
  const have = others.some((p) => p.k === "name"), mine = () => add("In this model", found);
  if (typed ? !found.length : have && term === null) { add("A new coefficient", made); return mine(); }  // what the term reads is there: it wants a number of its own
  mine();
  return add("A new coefficient", typed ? made : made.slice(0, 1));
}

// the values that a name can be compared with. size: which is the larger is asked, so a code is its number
function values(names, x, minus, size) {
  const at = (insert, label, says) => ({ kind: "value", insert, label, code: insert, says }), codes = Object.entries(x.codes);
  if (codes.length) return codes.map(([k, says]) => size ? at(k, k, says) : at(k, says));
  if (x.holds === "yes") return [at("True", "yes"), at("False", "no")];
  const seen = [...names.values(x)].filter(([v]) => (v[0] === "-") === minus).map(([v, where]) => at(v.replace("-", ""), v.replace("-", ""), `as in ${where}`));
  const small = x.holds === "count" ? ["0", "1", "2", "3", "4"].filter((v) => !seen.some((s) => s.insert === v)).map((v) => at(v, v, "")) : [];
  return [...seen, ...small].sort((a, b) => a.insert - b.insert);
}

// after a whole value: what usually comes next
function after(names, left, right, add) {
  const i = left.length - 1, x = left[i].k === "name" ? names.piece(left, i) : null, test = comparedWith(left, i) >= 0, next = right[0];
  const shut = !next || [")", ",", "]"].includes(next.t);
  if (names.section === "period" || names.section === "end") {  // one value: nothing is worked out from it
    const others = names.section === "period" && left.length === 1 && !right.length ? [...names.given.keys()].filter((n) => n !== left[0].t) : [];
    return add("Or instead", others.map((n) => ({ ...named(names, names.at(n)), whole: true })));
  }
  if (!shut) return add("Go on with", []);
  const inList = next?.t === "]" && test;
  if (inList) return add("Go on with", [sign([",", "one more"])], { small: true });
  if (x && !test) add(`${x.word}: only when it …`, conditions(names, x), { of: x });
  const loose = x && !test && !Object.keys(x.codes).length && ["number", "count"].includes(x.holds) ? TESTS.slice(1) : [];
  const both = test || x && x.holds === "yes" ? BOTH : [];
  return add("Go on with", [...both.map((s) => sign(s)), ...loose.map((s) => sign(s)), ...(both.length ? SIGNS.slice(0, 1) : SIGNS).map((s) => sign(s, { out: test }))], { small: true });
}
function conditions(names, x) {
  const say = (insert, label) => ({ kind: "test", insert, label, code: insert, look: x.look }), codes = Object.entries(x.codes);
  if (codes.length) return codes.map(([k, says]) => say(`== ${k}`, `is ${says}`));
  if (x.holds === "yes") return [say("== False", "is not so")];
  if (x.holds === "count") return [say("> 0", "is 1 or more"), ...["0", "1", "2", "3"].map((n) => say(`== ${n}`, `is ${n}`)), say(">= 4", "is 4 or more")];
  return [...names.values(x).keys()].filter((v) => v[0] !== "-").sort((a, b) => a - b).slice(0, 5).flatMap((v) => [say(`>= ${v}`, `is ${v} or more`), say(`< ${v}`, `is less than ${v}`)]);
}

// ------------------------------------------------------------------ what is wrong, and what would mend it
function apart(a, b) {  // how many letters differ
  let row = Array.from({ length: b.length + 1 }, (_, j) => j);
  for (let i = 1; i <= a.length; i++) row = row.reduce((now, up, j) => [...now, j ? Math.min(up + 1, now[j - 1] + 1, row[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1)) : i], []);
  return row[b.length];
}
export function near(word, list) {
  const w = word.toLowerCase(), best = list.map((x) => [apart(w, x.toLowerCase()), x]).sort((a, b) => a[0] - b[0])[0];
  return best && best[0] <= Math.max(1, Math.floor(word.length / 3)) ? best[1] : null;
}
// [{at: the piece, says, to: what would mend it, label: that in words; stops: nothing can be read past it}], the first first. A name
// that nothing has is told once the list is there
export function faults(names, ps) {
  const out = [], tell = (at, says, to, label = to) => out.push({ at, says, ...(to && { to, label }) }), last = (n) => n.slice(n.lastIndexOf(".") + 1);
  ps.forEach((p, i) => {
    if (p.k === "coef" && names.section !== "terms") tell(i, "Only a term reads a coefficient");
    if (p.k !== "name" || !names.whole) return;
    if (ps[i + 1]?.t === "(") {
      if (names.functions.has(p.t)) return;
      const other = near(p.t, [...names.functions.keys()]), later = names.got.functions.some((f) => f.name === p.t);
      tell(i, later ? `${p.t}(…) works in a prepared column only` : `There is no function ${p.t}`, later ? null : other);
      return;
    }
    const x = names.piece(ps, i);
    if (x) { if (x.late.length && !x.used) tell(i, `${x.word} is still empty here: ${x.late[0]} fills it, a later step`); return; }
    if (names.got.keys.includes(p.t) && ps[i - 1]?.t === "[" || names.section === "period" && !names.given.size && /^\w+$/.test(p.t)) return;  // no skims here to tell the period by
    const head = p.t.slice(0, Math.max(0, p.t.lastIndexOf("."))), place = head && names.place(head), tail = last(p.t);
    if (p.t === "alt") { tell(i, "alt stands in the brackets of a coefficient only"); return; }
    if (head === "c") { const c = near(tail, [...names.constants.keys()]); tell(i, `There is no constant ${p.t}`, c && `c.${c}`); return; }
    const pool = place ? names.of(place) : names.every, close = near(tail, pool.map((y) => last(y.name)));
    const mend = close && pool.find((y) => last(y.name) === close);
    tell(i, !head || place ? `There is no ${names.short(p.t)}` : `${head}. leads nowhere here`, mend && mend.name, mend && mend.word);
  });
  const reads = unread(ps);
  if (reads) out.push({ ...reads, stops: true });
  return out.sort((a, b) => a.at - b.at);
}
// the coefficients that get a number with the term, each with one that may be meant: a letter or two differ, and no digit
export function fresh(names, ps) {
  const some = [...new Set(ps.filter((p) => p.k === "coef" && !names.has(p.name)).map((p) => p.name))], digits = (n) => n.replace(/\D/g, "");
  return some.map((name) => {
    const like = near(name, [...names.coefs.keys()].filter((n) => n !== name && names.has(n) && digits(n) === digits(name)));
    return { name, like: like && apart(like, name) < 3 ? like : null };
  });
}

// ------------------------------------------------------------------ a name for a new coefficient
const word = (s) => String(s).toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
// what half of the model's names or more begin with, if that says nothing of what they are for: coef_ does not, and dist_ and size_ do
function beginning(names) {
  const all = [...names.coefs.keys()];
  return ["coef_", "coefficient_", "beta_", "b_"].find((x) => all.length && all.filter((name) => name.startsWith(x)).length * 2 >= all.length) || "";
}
// from what the rest of its term reads: p.x * (hh.num_drivers == 2) is coef_drivers_2, where the others are called coef_ too
export function nameFor(names, ps) {
  const bits = [], SAYS = { ">": "above", "<": "below", "!=": "not", "<=": "up_to" };
  ps.forEach((p, i) => {
    if (p.k === "name" && ps[i + 1]?.t !== "(" && p.t !== "alt") bits.push(word(p.t.slice(p.t.lastIndexOf(".") + 1).replace(/^num_|_id$|_index$/g, "")));
    const of = VALUE.has(p.k) && p.k !== "name" && p.k !== "coef" ? comparedWith(ps, i) : -1;
    if (of < 0) return;
    const x = ps[of].k === "name" ? names.piece(ps, of) : null, compare = ps[i - 1].t;
    if (p.t === "True" || p.t === "False") { if (p.t === "False") bits.push("not"); return; }
    bits.push(SAYS[compare], word((x && x.codes[p.t]) || p.t.replace(".", "_")), compare === ">=" ? "up" : "");
  });
  const says = bits.filter(Boolean).join("_").slice(0, 40).replace(/_+$/, "") || "new", start = beginning(names), name = says.startsWith(start) ? says : `${start}${says}`;
  let free = name;
  for (let i = 2; names.has(free) || names.coefs.has(free); i++) free = `${name}_${i}`;
  return free;
}
export const readBy = (coef, term) => {
  const others = coef.terms.filter((i) => i !== term).map((i) => i + 1);
  if (!others.length) return coef.terms.length ? "Only this term reads it." : "No term reads it yet.";
  return `${plural(others.length, "other term")} read${others.length === 1 ? "s" : ""} it: ${others.slice(0, 5).join(", ")}${others.length > 5 ? ", …" : ""}. A change of its coefficients holds for ${others.length === 1 ? "both" : "all of them"}.`;
};
