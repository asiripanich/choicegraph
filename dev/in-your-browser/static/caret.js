// A formula while it is written: the pieces before the caret (left), the letters of the one that is typed (draft), and the
// pieces after it (right). fresh: the piece that was opened, which the draft shows: the next letter takes its place, and it is
// as it was when none comes. all: everything is chosen. Each function gives the state after one key, one click or one choice
// from the list.
import { closing, COMPARE, pieces } from "./syntax.js";

const op = (t) => ({ k: "op", t });
const START = { draft: "", fresh: null, all: false };
const WHOLE = new Set(["==", "!=", "<=", ">=", "**", "//", "*", "/", "%", "+", "-", "(", ")", ",", "[", "]", "<", ">"]);  // more letters make no other piece
const LONGER = { "<=": "<", ">=": ">", "**": "*", "//": "/" };  // typed as two keys
const sum = (t) => ["+", "-", "and", "or", "not"].includes(t.t) || COMPARE.has(t.t);

export const begin = (text) => ({ ...START, left: pieces(text), right: [] });
// the formula with a number in front of it, which all of it is multiplied by
export const numbered = (names, ps, name, key = names.keyFor(ps)) => { const ed = accept(names, { ...START, left: [], right: ps }, { kind: "number", piece: keyed(names, name, key) }); return [...ed.left, ...ed.right]; };
export const pieceText = (names, t) => t.k === "coef" ? `p.${t.name}` : t.k === "name" ? names.short(t.t) : t.t;  // as it is typed

// what is typed, as the file has it: hh.num_workers is chooser.num_workers there, and a coefficient is read by its key.
// around: what else the formula has
export function settle(names, ps, around = []) {
  return ps.map((t, i) => {
    if (t.k === "coef" && !t.key.length && !t.t.endsWith("]")) return keyed(names, names.coef(t.name), undefined, [...around, ...ps.filter((x) => x !== t)]);
    if (t.k !== "name" || ps[i + 1]?.t === "(" || names.counted(ps, i)) return t;
    const full = names.canonical(t.t);
    return full && full !== t.t ? { ...t, t: full } : full || names.there ? t : { ...t, soon: true };
  });
}
// the names that were typed before the list of them was there (soon), once it is
export function known(names, ed) {
  const all = [...ed.left, ...ed.right], n = ed.left.length;
  if (!names.there || !all.some((t) => t.soon)) return ed;
  const now = settle(names, all).map((t, i) => all[i].soon ? { ...t, soon: false } : all[i]);
  return { ...ed, left: now.slice(0, n), right: now.slice(n) };
}
export function keyed(names, name, key = names.coefs.get(name)?.key, around = []) {
  key ||= names.keyFor(around);
  return { k: "coef", name, key, t: `p.${name}${key.length ? `[${key.join(", ")}]` : ""}` };
}
const typed = (names, ed) => ed.fresh ? [ed.fresh] : ed.draft.trim() ? settle(names, pieces(ed.draft), [...ed.left, ...ed.right]) : [];
export const whole = (names, ed) => [...ed.left, ...typed(names, ed), ...ed.right];

// `p.x * age > 15` compares the product: where a term multiplies its coefficient by a name, a comparison is of the name alone
function bracket(left, right) {
  let from = left.length - 1;
  if (from >= 0 && (left[from].t === ")" || left[from].t === "]")) {
    for (from--; from >= 0 && closing(left, from) !== left.length - 1; from--);
    if (left[from - 1]?.k === "name") from--;
  }
  if (from < 2 || left[from - 1].t !== "*") return null;
  let deep = 0, times = false;
  for (let i = from - 1; i >= 0; i--) {
    if (left[i].t === ")" || left[i].t === "]") deep++;
    else if ((left[i].t === "(" || left[i].t === "[") && --deep < 0) return null;  // in brackets of the person's own all of it is meant
    else if (!deep && left[i].k === "coef") times = true;
  }
  return times ? { left: [...left.slice(0, from), op("("), ...left.slice(from)], right: [op(")"), ...right] } : null;
}

function put(names, ed, ps) {
  let { left, right } = ed;
  for (const t of ps) {
    const before = left.at(-1);
    if (before?.auto && ["*", "/", "+"].includes(t.t)) { left = [...left.slice(0, -1), { ...op(t.t), loose: true }]; continue; }  // the × that came with a coefficient
    if (before && before.loose && LONGER[before.t + t.t] === before.t) { left = [...left.slice(0, -1), op(before.t + t.t)]; continue; }
    if ((t.t === ")" || t.t === "]") && right[0]?.t === t.t) { left = [...left, right[0]]; right = right.slice(1); continue; }  // it stands there already
    const compares = COMPARE.has(t.t) || t.t === "not" && before && (before.k !== "op" && before.k !== "word" || before.t === ")");
    if (compares && before?.t !== "not") ({ left, right } = bracket(left, right) || { left, right });
    left = [...left, t.k === "op" ? { ...op(t.t), loose: true } : t];
    const shut = t.t === "(" ? ")" : t.t === "[" ? "]" : "";
    if (shut && (before?.k === "name" || !right.length || [")", "]", ","].includes(right[0].t))) right = [op(shut), ...right];
  }
  return { ...ed, ...START, left, right };
}

// value: what the box of the draft holds after a key. more(words): whether the list has something for several words
export function type(names, ed, value, more = () => false) {
  const now = { ...(ed.all ? { left: [], right: [] } : ed), fresh: null, all: false };
  if (!value.trim()) return { ...now, draft: "" };
  const v = value.replace(/^\s+/, "").replace(/×/g, "*").replace(/≥/g, ">=").replace(/≤/g, "<=").replace(/≠/g, "!=").replace(/[‘’]/g, "'").replace(/[“”]/g, "\"").replace(/−/g, "-");
  const before = now.left.at(-1), leg = /^(\w+)\[\s*\w*\s*\]?(\.\w*)?$/.exec(v);
  if (/^p\.\w*(\[[^\]]*)?$/.test(v) || leg && names.places.some((p) => p.table === "skims" && p.name === leg[1])) return { ...now, draft: v };  // its key is still written
  if (/^['"][^'"]*$/.test(v) || v === "!" || /^\d+\.$|^[\d.]+[eE][-+]?$/.test(v)) return { ...now, draft: v };  // more of it comes: 1. and 1e-
  if (v[0] === "=") {  // one = is meant as ==, and after < or > it belongs to that
    const rest = v.replace(/^==?/, "");
    const at = before && LONGER[`${before.t}=`] === before.t ? { ...now, left: [...now.left.slice(0, -1), op(`${before.t}=`)], draft: "" } : before?.t === "==" ? now : put(names, now, [op("==")]);
    return rest.trim() ? type(names, at, rest, more) : { ...at, draft: "" };
  }
  const ps = pieces(v), end = ps.at(-1), spaced = /\s$/.test(value);
  if (!ps.length) return { ...now, draft: "" };
  if (/^[A-Za-z][\w-]*\s[\w\s-]*$/.test(v) && ps[0].k === "name" && !names.canonical(ps[0].t) && more(v)) return { ...now, draft: v };  // plain words: "shops by car"
  const done = spaced || WHOLE.has(end.t) || end.k === "coef" && end.t.endsWith("]") || end.k === "str" && end.t.length > 1 && end.t.at(-1) === end.t[0];
  const out = put(names, now, settle(names, done ? ps : ps.slice(0, -1), [...now.left, ...now.right]));
  return done ? out : { ...out, draft: end.t };
}
// a text that is put in as it is, with the short names written out
export function paste(names, ed, text) {
  const ps = pieces(text), long = settle(names, ps);  // a coefficient as it is
  return put(names, ed.all ? { ...ed, left: [], right: [] } : settled(names, ed), ps.map((t, i) => t.k === "coef" ? t : long[i]));
}

// what is chosen from the list takes the place of the draft
export function accept(names, ed, item) {
  const now = { ...(ed.all || item.whole ? { left: [], right: [] } : ed), ...START };  // whole: it takes the place of all that is written
  if (item.kind === "place") return { ...now, draft: item.insert };
  if (item.kind === "function") {  // before a bracket that is there it takes that one
    const has = now.right[0]?.t === "(", { left, right, ...more } = put(names, now, [{ k: "name", t: item.insert }, ...(has ? [] : [op("(")])]);
    return has ? { ...more, left: [...left, right[0]], right: right.slice(1) } : { ...more, left, right };
  }
  const ps = item.kind === "number" ? [item.piece] : pieces(item.insert);
  if (item.kind === "number" && !now.left.length && now.right[0]?.t !== "*") {  // a term begins with its coefficient: what follows is multiplied by it
    let deep = 0;
    const loose = now.right.some((t) => { deep += t.t === "(" || t.t === "[" ? 1 : t.t === ")" || t.t === "]" ? -1 : 0; return !deep && sum(t); });
    return { ...now, left: [...ps, { ...op("*"), auto: true }], right: loose ? [op("("), ...now.right, op(")")] : now.right };
  }
  // a condition that is whole is multiplied, not its value: out of its bracket first
  if (item.out && now.right[0]?.t === ")") return put(names, now, [now.right[0], ...ps]);
  return put(names, now, ps);
}

export const settled = (names, ed) => ed.fresh ? { ...ed, ...START, left: [...ed.left, ed.fresh] } : ed.draft.trim() ? put(names, ed, typed(names, ed)) : { ...ed, draft: "" };
const between = (names, ed, at) => { const s = settled(names, ed), all = [...s.left, ...s.right], i = Math.max(0, Math.min(at(s), all.length)); return { ...START, left: all.slice(0, i), right: all.slice(i) }; };
export const goLeft = (names, ed) => between(names, ed, (s) => ed.draft.trim() ? ed.left.length : s.left.length - 1);
export const goRight = (names, ed) => between(names, ed, (s) => s.left.length + (ed.draft.trim() ? 0 : 1));
export const goEnds = (names, ed, end) => between(names, ed, () => end ? Infinity : 0);
export const goTo = (names, ed, i) => between(names, ed, () => i);
export const chooseAll = (names, ed) => ({ ...settled(names, ed), all: true });

// Backspace with nothing typed: an operator goes, and a name opens to be typed again
export function back(names, ed) {
  if (ed.all) return { ...START, left: [], right: [] };
  const t = ed.left.at(-1), left = ed.left.slice(0, -1);
  if (!t) return ed;
  const pair = { "(": ")", "[": "]" }[t.t];
  if (pair && ed.right[0]?.t === pair) return { ...ed, left: left.at(-1)?.k === "name" ? left.slice(0, -1) : left, right: ed.right.slice(1) };  // an empty pair, with the function before it
  return t.k === "op" || t.k === "word" ? { ...ed, left } : { ...ed, left, draft: pieceText(names, t), fresh: t };
}
export const cutNext = (ed) => ed.all ? { ...START, left: [], right: [] } : { ...ed, right: ed.right.slice(1) };
// a click on a piece opens it
export function openAt(names, ed, i) {
  const s = settled(names, ed), all = [...s.left, ...s.right];
  return { left: all.slice(0, i), draft: pieceText(names, all[i]), right: all.slice(i + 1), fresh: all[i], all: false };
}

// the formula when the person is done: a × that waits for more goes, and the brackets that are open are shut
export function finish(names, ed) {
  let all = whole(names, ed);
  while (all.at(-1)?.t === "*") all = all.slice(0, -1);
  let open = [];
  for (const t of all) { if (t.t === "(" || t.t === "[") open.push(t.t === "(" ? ")" : "]"); else if (t.t === open.at(-1)) open.pop(); }
  return [...all, ...open.reverse().map(op)];
}
