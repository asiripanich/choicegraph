// Rings around what an AI chat speaks of on the page, up to four things at once, with one note beside them. They lie over the page
// and take no click, so what is under them is pressed as ever. Any click, or Esc, puts them away.
import { drawn } from "./page-drawn.js";

const CONTROLS = "button, a[href], summary, input, select, textarea, [role=tab], [role=button]";
const NAMED = `${CONTROLS}, h1, h2, h3, h4, th, label, [role=rowheader], [aria-label], [title]`;
export const WAITS = 3500;
const LOOKS = 150;  // milliseconds that a page has to draw it, and between two looks
const ROWS = "[role=row], tr";
const MOST = 4, NEAR = 3;  // rings at once, and names that are told where the page has none of them

const LONG = 120;  // letters: a text that is longer is no name, but what a part of the page holds
const TEXTS = `${CONTROLS}, h1, h2, h3, h4, th, label, [role=rowheader], span[title]`;

const clean = (s) => (s || "").replace(/\u200b/g, "").replace(/\s+/g, " ").trim();
const plain = (s) => clean(s).replace(/[_\s]+/g, " ").toLowerCase();
const text = (e) => { const its = e.matches(TEXTS) && !e.matches("select, textarea") ? clean(e.innerText) : ""; return its.length > LONG ? "" : its; };
const names = (e) => [e.getAttribute("aria-label"), e.matches("button") ? "" : e.title, e.placeholder, text(e)].map(plain).filter(Boolean);
const called = (e) => (clean(e.getAttribute("aria-label")) || text(e) || clean(e.title) || clean(e.placeholder)).slice(0, LONG);
export const seen = (e) => { const box = e.getBoundingClientRect(); return e.checkVisibility({ visibilityProperty: true }) && box.width > 3 && box.height > 3; };

// the thing that a name means: the one called just that, else the one with the fewest other words beside those that were said
// allowed(element): whether it may be that one; begins: each word that was said begins one of its name, and is not just somewhere in it
export function findNamed(what, root = document, allowed = () => true, begins = false) {
  const want = plain(what), words = want.split(/[\s,]+/).filter(Boolean);
  if (!words.length) return null;
  let best = null;
  for (const e of root.querySelectorAll(NAMED)) {
    if (e.closest(".chat-points, .help, .skip")) continue;
    if (!allowed(e)) continue;
    const fits = names(e).filter((n) => words.every((w) => begins ? ` ${n}`.includes(` ${w}`) : n.includes(w)));
    if (!fits.length || !seen(e)) continue;
    const exact = fits.includes(want), rest = Math.min(...fits.map((n) => n.length));
    const rank = [exact ? 0 : 1, exact ? 0 : rest, e.matches("input, select, textarea") ? 0 : e.matches(CONTROLS) ? 1 : 2, e.closest("main") ? 0 : 1];
    const better = best && rank.map((r, i) => r - best.rank[i]).find(Boolean);
    if (!best || better < 0) best = { e, rank };
  }
  if (!best && want.includes(",")) return findNamed(want.slice(0, want.lastIndexOf(",")), root, allowed, begins);  // a cell that the row has not: the row
  return best && best.e;
}

// by its name a row is meant whole: the numbers beside it are what is spoken of. Another thing beside the name, such as a coefficient, is not
const whole = (e) => { const head = e.closest("[role=rowheader], tbody th"); return head && (e === head || e === head.querySelector(NAMED)) && head.closest(ROWS) || e; };

// the names on the page that are most like the one that it has not, by the pairs of letters that they share
const pairs = (s) => new Set([...s].slice(1).map((c, i) => s[i] + c));
function near(what) {
  const want = pairs(plain(what)), have = new Map();
  for (const e of document.querySelectorAll(NAMED)) {
    if (e.closest(".chat-points, .help, .skip")) continue;
    const name = called(e), its = pairs(plain(name));
    if (!name || have.has(name) || !seen(e)) continue;
    have.set(name, 2 * [...its].filter((p) => want.has(p)).length / (its.size + want.size));
  }
  return [...have].filter(([, like]) => like > 0.3).sort((a, b) => b[1] - a[1]).slice(0, NEAR).map(([name]) => name);
}

// where the note hides the fewest things that can be pressed or read: under what has the rings, over it, or beside it. box: around all of them
function spot(box, rows, wide, high) {
  const left = Math.max(8, Math.min(box.left, innerWidth - wide - 8)), top = Math.max(8, Math.min(box.top, innerHeight - high - 8));
  const long = box.right - box.left > 2 * wide;  // a row: the note stands also over its middle, where its chart is, and not beside it
  const across = long ? [left, (box.left + box.right - wide) / 2] : [left], beside = long ? [] : [[box.right + 14, top], [box.left - wide - 14, top]];
  const all = [...across.map((x) => [x, box.bottom + 14]), ...across.map((x) => [x, box.top - high - 14]), ...beside];
  const fits = all.filter(([x, y]) => x >= 4 && y >= 4 && x + wide <= innerWidth - 4 && y + high <= innerHeight - 4);
  const others = [...document.querySelectorAll(`${CONTROLS}, [role=rowheader], [role=cell], tbody th, tbody td`)].filter((o) => !rows.some((e) => o.contains(e) || e.contains(o)) && seen(o)).map((o) => o.getBoundingClientRect());
  const hides = ([x, y]) => others.filter((o) => o.left < x + wide && o.right > x && o.top < y + high && o.bottom > y).length;
  return fits.sort((a, b) => hides(a) - hides(b))[0] || [left, top];  // they fill the screen: the note is inside
}

// around an element, no wider than the part of the page that it is in: a row can be wider than what is seen of it. A row has others close
// to it, so its ring keeps to it; a button has some air
function around(e) {
  const box = e.getBoundingClientRect(), main = e.closest("main"), its = main ? main.getBoundingClientRect() : { left: 0, right: innerWidth };
  const row = e.matches(ROWS), air = row ? 0 : 5;
  return { row, left: Math.max(box.left - 5, its.left, 0), top: box.top - air, right: Math.min(box.right + 5, its.right, innerWidth), bottom: box.bottom + air };
}

// one ring for rows that stand one under the other
function joined(boxes) {
  const out = [];
  for (const b of [...boxes].sort((a, c) => a.top - c.top)) {
    const over = out[out.length - 1];
    if (over && over.row && b.row && Math.abs(over.left - b.left) < 2 && b.top - over.bottom < 3) over.bottom = Math.max(over.bottom, b.bottom);
    else out.push({ ...b });
  }
  return out;
}

let away = () => {};
// what: one name, or several with a semicolon between them. Answers {names: of what has a ring now, one for each that was asked, "" for
// one that the page has not; near: names like it, where it has none of them}
export async function pointAt(what, note) {
  away();
  const asked = findNamed(what) ? [what] : what.split(";").map((w) => w.trim()).filter(Boolean).slice(0, MOST);
  const find = () => asked.map((w) => findNamed(w));
  let found = find(), over = false;
  if (found.includes(null)) drawn(WAITS).then(() => { over = true; });  // what a page has not once it is drawn, it won't have later
  while (found.includes(null) && !over) {
    await new Promise((go) => setTimeout(go, LOOKS));
    found = find();
  }
  if (!found.some(Boolean)) return { names: found.map(() => ""), near: near(asked[0] || "") };
  const names = found.map((e) => e ? called(e) : "");
  const wanted = asked.filter((_, i) => found[i]);
  let rows = found.filter(Boolean).map(whole);
  rows = rows.filter((e, i) => rows.indexOf(e) === i);
  const middle = [...rows].sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top)[rows.length - 1 >> 1];
  middle.scrollIntoView({ block: "center", inline: rows[0].matches(ROWS) ? "nearest" : "center" });
  const rings = rows.map(() => { const at = document.createElement("div"); at.className = "chat-points"; return at; });
  const said = document.createElement("p"), from = document.createElement("small");
  rings[0].setAttribute("role", "status");
  from.textContent = "Your AI chat points here";
  said.append(from, note);
  rings[0].append(said);
  document.body.append(...rings);
  let beside = null;  // the note, from the first ring
  const place = () => {
    if (rows.some((e) => !e.isConnected || !seen(e))) {  // the page was drawn again
      const now = wanted.map((w) => findNamed(w));
      if (now.includes(null)) return away();
      rows = now.map(whole).filter((e, i, all) => all.indexOf(e) === i);
      if (rows.length !== rings.length) return away();
    }
    const boxes = joined(rows.map(around)), edge = (side, of) => Math[of](...boxes.map((b) => b[side]));
    rings.forEach((at, i) => { at.hidden = i >= boxes.length; });
    boxes.forEach((b, i) => { rings[i].classList.toggle("of-row", b.row); for (const [k, v] of [["left", b.left], ["top", b.top], ["width", b.right - b.left], ["height", b.bottom - b.top]]) rings[i].style[k] = `${v}px`; });
    if (!beside) {
      const [x, y] = spot({ left: edge("left", "min"), top: edge("top", "min"), right: edge("right", "max"), bottom: edge("bottom", "max") }, rows, said.offsetWidth, said.offsetHeight);
      beside = [x - boxes[0].left - 3, y - boxes[0].top - 3];  // inside its border
    }
    said.style.left = `${beside[0]}px`;
    said.style.top = `${beside[1]}px`;
  };
  place();
  const timer = setInterval(place, LOOKS), key = (k) => { if (k.key === "Escape") away(); };
  const heard = [["scroll", place], ["resize", () => { beside = null; place(); }], ["pointerdown", () => away()], ["keydown", key], ["hashchange", () => away()]];
  for (const [name, on] of heard) addEventListener(name, on, true);
  away = () => { away = () => {}; clearInterval(timer); for (const at of rings) at.remove(); for (const [name, on] of heard) removeEventListener(name, on, true); };
  return { names, near: [] };
}
