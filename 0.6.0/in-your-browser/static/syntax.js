// A formula in pieces: cut up, put together again as the files write it, and checked for what cannot be read yet.
// A piece is {k, t}: its kind (num, fixed, str, name, coef, word, op, bad) and its text. A coefficient goes with its key, so
// p.asc[purpose, alt] is one piece, {name: "asc", key: ["purpose", "alt"]}, and so is od[alt].TIME. A comment is none.

const PIECE = /\s*(?:(\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+)|([A-Za-z_]\w*\[\s*alt\s*\]\.\w*|[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*\.?)|('(?:[^'\\]|\\.)*'?|"(?:[^"\\]|\\.)*"?)|(==|!=|<=|>=|\*\*|\/\/|[-+*/%()[\],<>=]))/y;
const NOTE = /'[^']*'|"[^"]*"|#([^\n]*)/g;
const WORDS = new Set(["and", "or", "not", "in"]);
const FIXED = new Set(["True", "False", "None"]);
export const COMPARE = new Set(["==", "!=", "<", "<=", ">", ">=", "in"]);
const BETWEEN = new Set([...COMPARE, "and", "or", "+", "-", "*", "/", "//", "%", "**"]);
const BEFORE = ["-", "+", "not"];

function cut(text) {
  const out = [];
  let at = 0;
  while (at < text.length) {
    PIECE.lastIndex = at;
    const m = PIECE.exec(text);
    if (!m) {
      const skip = text.slice(at).search(/\S/);
      if (skip < 0) break;
      if (text[at + skip] === "#") { at = (text.indexOf("\n", at + skip) + 1) || text.length; continue; }
      out.push({ k: "bad", t: text[at + skip], a: at + skip });
      at += skip + 1;
      continue;
    }
    const [, num, name, str, op] = m, t = num ?? name ?? str ?? op;
    at = PIECE.lastIndex;
    out.push({ k: num !== undefined ? "num" : str !== undefined ? "str" : op !== undefined ? "op" : WORDS.has(t) ? "word" : FIXED.has(t) ? "fixed" : "name", t, a: at - t.length });
  }
  return out;
}

export function pieces(text) {
  const all = cut(text), out = [];
  for (let i = 0; i < all.length; i++) {
    const x = all[i];
    if (x.k !== "name" || !/^p\.\w/.test(x.t)) { out.push(x); continue; }
    let end = i, key = [];
    if (all[i + 1]?.t === "[") {
      const shut = all.findIndex((y, j) => j > i && y.t === "]");
      if (shut > 0) { key = all.slice(i + 2, shut).filter((y) => y.t !== ",").map((y) => y.t); end = shut; }
    }
    out.push({ ...x, k: "coef", t: text.slice(x.a, all[end].a + all[end].t.length), name: x.t.slice(2), key });
    i = end;
  }
  return out;
}

// what a comment in the text says: after a # outside quotes, to the end of its line
export const noteIn = (text) => [...text.matchAll(NOTE)].map((m) => (m[1] || "").trim()).filter(Boolean).join(" ");

const isOp = (t) => t.k === "op" || t.k === "word";
const shuts = (t) => t.t === ")" || t.t === "]";

// the text of some pieces, with the spaces that the shipped models have: around an operator, none inside brackets
export function join(ps) {
  let out = "", last = null, before = null;
  for (const t of ps) {
    const sign = last && (last.t === "-" || last.t === "+") && (!before || isOp(before) && !shuts(before));
    const tight = !last || shuts(t) || t.t === "," || last.t === "(" || last.t === "[" || sign || (t.t === "(" || t.t === "[") && last.k === "name";
    out += (tight ? "" : " ") + t.t;
    before = last;
    last = t;
  }
  return out;
}

// whether two texts are one formula: they differ by their spaces at most
export const same = (a, b) => a === b || join(pieces(a)) === join(pieces(b));

// the bracket that closes the one at `from`, or -1
export function closing(ps, from) {
  let deep = 0;
  for (let i = from; i < ps.length; i++) {
    if (ps[i].t === "(" || ps[i].t === "[") deep++;
    if (shuts(ps[i]) && --deep === 0) return i;
  }
  return -1;
}

// Which call the piece at i stands in: {name: the function, from: the place of its bracket, arg: which of its places}, or null
export function callAround(ps, i) {
  let deep = 0, arg = 0;
  for (let j = i - 1; j >= 0; j--) {
    const { t } = ps[j];
    if (shuts(ps[j])) deep++;
    else if (t === "(" || t === "[") {
      if (deep) { deep--; continue; }
      if (t === "(" && ps[j - 1]?.k === "name") return { name: ps[j - 1].t, from: j, arg };
      arg = 0;  // brackets of its own, inside a place of a call
    } else if (t === "," && !deep) arg++;
  }
  return null;
}

// The place of the name that the piece at i is compared with: of the 2 in `x == 2`, and of the 1 in `x in [1, 2]`; -1 for none
export function comparedWith(ps, i) {
  let j = i - 1;
  if (ps[j]?.t === "-") j--;
  if (ps[j]?.t === "," || ps[j]?.t === "[") {  // in a list: only values stand there
    while (j > 0 && !["[", "]", "(", ")"].includes(ps[j].t)) j--;
    if (ps[j].t !== "[") return -1;
    j--;
  }
  if (!ps[j] || !COMPARE.has(ps[j].t)) return -1;
  return ps[j].t === "in" && ps[j - 1]?.t === "not" ? j - 2 : j - 1;
}

const LEFT = { ")": "This bracket was never opened", "]": "This bracket was never opened", "=": "Write == to compare" };

// What keeps the formula from being read: {says, at: the piece, or the number of pieces for its end}, or null. How its
// operators bind is for the server to check.
export function unread(ps) {
  let i = 0;
  const is = (...t) => ps[i] && ps[i].k !== "str" && t.includes(ps[i].t);
  const stop = (says, at = i) => { throw { says, at }; };
  const missing = () => ps[i].k === "bad" ? `${ps[i].t} does not belong in a formula` : LEFT[ps[i].t] || `An operator is missing before ${ps[i].t}, such as ×`;
  const close = (end) => { if (!is(end)) stop(ps[i] ? missing() : "A bracket is still open"); i++; };
  const list = (end) => { while (!is(end)) { all(); if (!is(",")) break; i++; } close(end); };
  const one = () => {
    while (is(...BEFORE)) i++;
    const x = ps[i++];
    if (!x) stop(ps.length ? "Something is missing at the end" : "Nothing is written yet", ps.length);
    if (x.k === "str") return x.t.length > 1 && x.t.at(-1) === x.t[0] ? null : stop("The quote is still open", i - 1);
    if (x.k === "bad") stop(`${x.t} does not belong in a formula`, i - 1);
    if (x.k === "name" && is("(", "[")) {
      const end = ps[i++].t === "(" ? ")" : "]";
      return is(end) ? stop(`Something is missing in the brackets of ${x.t}`) : list(end);
    }
    if (!isOp(x)) return null;
    if (x.t === "(") { all(); return close(")"); }
    return x.t === "[" ? list("]") : stop(LEFT[x.t] && !shuts(x) ? LEFT[x.t] : `Something is missing before ${x.t}`, i - 1);
  };
  const all = () => {
    one();
    for (;;) {
      if (is("not") && ps[i + 1]?.t === "in") i++;
      else if (!ps[i] || ps[i].k === "str" || !BETWEEN.has(ps[i].t)) return;
      i++;
      one();
    }
  };
  try {
    all();
    if (i < ps.length) stop(missing());
    return null;
  } catch (e) {
    if (e instanceof Error) throw e;
    return e;
  }
}
