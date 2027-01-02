// Rings around what an AI chat speaks of on the page, up to four things at once, with one note beside them. They lie over the page
// and take no click, so what is under them is pressed as ever. Any click, or Esc, puts them away.
import { drawn } from "./page-drawn.js";

export const CONTROLS = "button, a[href], summary, input, select, textarea, [role=tab], [role=button]";
const NAMED = `${CONTROLS}, h1, h2, h3, h4, th, label, [role=rowheader], [role=columnheader], [aria-label], [title]`;
export const WAITS = 3500;
const LOOKS = 150;  // milliseconds that a page has to draw it, and between two looks
export const ROWS = "[role=row], tr";
const MOST = 4, NEAR = 3;  // rings at once, and names that are told where the page has none of them

const LONG = 120;  // letters: a text that is longer is no name, but what a part of the page holds
const TEXTS = `${CONTROLS}, h1, h2, h3, h4, th, label, [role=rowheader], [role=columnheader], span[title]`;

const clean = (s) => (s || "").replace(/\u200b/g, "").replace(/\s+/g, " ").trim();
const plain = (s) => clean(s).replace(/[_\s]+/g, " ").toLowerCase();
const text = (e) => { const its = e.matches(TEXTS) && !e.matches("select, textarea") ? clean(e.innerText) : ""; return its.length > LONG ? "" : its; };
const names = (e) => [e.getAttribute("aria-label"), e.matches("button") ? "" : e.title, e.placeholder, text(e)].map(plain).filter(Boolean);
export const called = (e) => (clean(e.getAttribute("aria-label")) || text(e) || clean(e.title) || clean(e.placeholder)).slice(0, LONG);
export const seen = (e) => { const box = e.getBoundingClientRect(); return e.checkVisibility({ visibilityProperty: true }) && box.width > 3 && box.height > 3; };

// the thing that a name means: the one called just that, else the one with the fewest other words beside those that were said
// allowed(element): whether it may be that one; begins: each word that was said begins one of its name, and is not just somewhere in it
export function findNamed(what, root = document, allowed = () => true, begins = false) {
  const want = plain(what), words = want.split(/[\s,]+/).filter(Boolean);
  if (!words.length) return null;
  let best = null;
  for (const e of root.querySelectorAll(NAMED)) {
    if (e.closest(".chat-points-says, .cn-says table, .help, .skip")) continue;
    if (!allowed(e)) continue;
    const fits = names(e).filter((n) => words.every((w) => begins ? ` ${n}`.includes(` ${w}`) : n.includes(w)));
    if (!fits.length || !seen(e)) continue;
    const exact = plain(called(e)) === want ? 0 : fits.includes(want) ? 1 : 2, rest = Math.min(...fits.map((n) => n.length));
    const parts = Math.min(...fits.map((n) => { const its = n.split(/[\s,]+/); return words.filter((w) => !its.includes(w)).length; }));  // words that are only a part of one of its
    const rank = [exact, exact < 2 ? 0 : parts, exact < 2 ? 0 : rest, e.matches("input, select, textarea") ? 0 : e.matches(CONTROLS) ? 1 : 2, e.closest("main") ? 0 : 1];
    const better = best && rank.map((r, i) => r - best.rank[i]).find(Boolean);
    if (!best || better < 0) best = { e, rank };
  }
  if (!best && want.includes(",")) return findNamed(want.slice(0, want.lastIndexOf(",")), root, allowed, begins);  // a cell that the row has not: the row
  return best && best.e;
}

// by its name a row is meant whole, and a figure of the overview: the numbers beside the name are what is spoken of. Another thing beside the name, such as a coefficient, is not
const whole = (e) => { const head = e.closest("[role=rowheader], tbody th"); return head && (e === head || e === head.querySelector(NAMED)) && head.closest(ROWS) || e.closest(".chead") || e; };

// the names on the page that are most like the one that it has not, by the pairs of letters that they share
const pairs = (s) => new Set([...s].slice(1).map((c, i) => s[i] + c));
function near(what) {
  const want = pairs(plain(what)), have = new Map();
  for (const e of document.querySelectorAll(NAMED)) {
    if (e.closest(".chat-points-says, .cn-says table, .help, .skip")) continue;
    const name = called(e), its = pairs(plain(name));
    if (!name || have.has(name) || !seen(e)) continue;
    have.set(name, 2 * [...its].filter((p) => want.has(p)).length / (its.size + want.size));
  }
  return [...have].filter(([, like]) => like > 0.3).sort((a, b) => b[1] - a[1]).slice(0, NEAR).map(([name]) => name);
}

// where the note hides the least: under one of the rings, over it, or beside it. What can be pressed and the
// names of rows count more than a number or a line of text
const HEADS = "[role=rowheader], tbody th, h1, h2, h3, h4", READ = "[role=cell], tbody td, p, strong, dt, dd";
// of a cell: where its words are, not its whole box
const words = (e) => { const range = document.createRange(); range.selectNodeContents(e); return range.getBoundingClientRect(); };
function spot(boxes, rows, wide, high) {
  const inside = (x) => Math.max(8, Math.min(x, innerWidth - wide - 8)), all = [], others = boxes.map((b) => [b, 5]);
  for (const b of boxes) {
    const long = b.right - b.left > 2 * wide, top = Math.max(8, Math.min(b.top, innerHeight - high - 8));  // a row: the note stands also over its middle, where its chart is, or at its end, and not beside it
    for (const x of (long ? [b.left, (b.left + b.right - wide) / 2, b.right - wide] : [b.left]).map(inside)) all.push([x, b.bottom + 9], [x, b.top - high - 9]);
    if (!long) all.push([b.right + 9, top], [b.left - wide - 9, top]);
  }
  const fits = all.filter(([x, y]) => x >= 4 && y >= 4 && x + wide <= innerWidth - 4 && y + high <= innerHeight - 4);
  for (const o of document.querySelectorAll(`${CONTROLS}, ${HEADS}, ${READ}`)) {
    if (!rows.some((e) => o.contains(e) || e.contains(o)) && seen(o)) others.push(o.matches(CONTROLS) ? [o.getBoundingClientRect(), 3] : [words(o), o.matches(HEADS) ? 6 : 1]);
  }
  const hides = ([x, y]) => others.reduce((sum, [o, much]) => sum + (o.left < x + wide && o.right > x && o.top < y + high && o.bottom > y ? much : 0), 0);
  return fits.sort((a, b) => hides(a) - hides(b))[0] || [inside(boxes[0].left), Math.max(8, Math.min(boxes[0].top, innerHeight - high - 8))];  // they fill the screen: the note is inside
}

// around an element, no wider than the part of the page that it is in: a row can be wider than what is seen of it. A row has others close
// to it, so its ring keeps to it; a button has some air
function around(e) {
  const box = e.getBoundingClientRect(), main = e.closest("main"), its = main ? main.getBoundingClientRect() : { left: 0, right: innerWidth };
  const row = e.matches(ROWS), air = row ? 0 : 5;
  return { row, left: Math.max(box.left - 5, its.left, 0), top: box.top - air, right: Math.min(box.right + 5, its.right, innerWidth), bottom: box.bottom + air };
}

// whether it can be seen where it stands: not scrolled away, nor under a part of the page that stays in place
function inSight(e) {
  const b = around(e), high = b.bottom - b.top, in_ = Math.min(high / 4, 12);
  const at = (y) => [0.1, 0.5, 0.9].some((x) => { const hit = document.elementFromPoint(b.left + x * (b.right - b.left), y); return hit && (e.contains(hit) || hit.contains(e)); });
  return high > innerHeight / 2 ? b.bottom > 0 && b.top < innerHeight : at(b.top + in_) && at(b.bottom - in_);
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

// a note of the AI that lies over it folds (chat-note.js): false where one did
const points = (e) => e.dispatchEvent(new CustomEvent("points", { bubbles: true, cancelable: true }));

let away = () => {};
export const clearRings = () => away();

// what: one name, or several with a semicolon between them. Answers, for each: {name: what has the ring, "" where the page has nothing
// of it; out: it has to be scrolled to, as not all of them are near each other; near: names like it, where the page has it not}
export async function pointAt(what, note) {
  away();
  const asked = what.split(";").map((w) => w.trim()).filter(Boolean).slice(0, MOST), find = () => asked.map((w) => findNamed(w));
  let found = find(), over = false;
  if (found.includes(null)) drawn(WAITS).then(() => { over = true; });  // what a page has not once it is drawn, it won't have later
  while (found.includes(null) && !over) {
    await new Promise((go) => setTimeout(go, LOOKS));
    found = find();
  }
  const answer = () => found.map((e, i) => e ? { name: called(e), out: !inSight(whole(e)) } : { name: "", near: near(asked[i]) });
  if (!found.some(Boolean)) return answer();
  const wanted = asked.filter((_, i) => found[i]), once = (all) => all.map(whole).filter((e, i, its) => its.indexOf(e) === i);
  let rows = once(found.filter(Boolean));
  const middle = [...rows].sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top)[rows.length - 1 >> 1];
  const show = (e, block) => e.scrollIntoView({ block, inline: e.matches(ROWS) ? "nearest" : e.closest(ROWS) ? "end" : "center" });  // a cell at the end, away from the names that stay at the left
  for (const e of rows) if (e !== middle) show(e, "nearest");  // it may be in another part of the page, with a scroll bar of its own
  show(middle, "center");
  if (rows.map(points).includes(false)) await new Promise((go) => setTimeout(go, LOOKS));  // what a note lay over can be seen now
  const rings = rows.map(() => { const at = document.createElement("div"); at.className = "chat-points"; return at; });
  const says = document.createElement("p"), from = document.createElement("small");
  says.className = "chat-points-says";
  says.setAttribute("role", "status");
  from.textContent = "Your AI chat points here";
  says.append(from, note);
  document.body.append(...rings, says);
  let beside = null, moved = false;  // where the note is, from the first ring; the page was scrolled since
  const place = () => {
    if (rows.some((e) => !e.isConnected || !seen(e))) {  // the page was drawn again
      const now = wanted.map((w) => findNamed(w));
      if (now.includes(null)) return away();
      rows = once(now);
      if (rows.length > rings.length) return away();
    }
    const boxes = joined(rows.filter(inSight).map(around));
    rings.forEach((at, i) => { at.hidden = i >= boxes.length; });
    says.hidden = !boxes.length;
    if (!boxes.length) { beside = null; return; }
    boxes.forEach((b, i) => { rings[i].classList.toggle("of-row", b.row); for (const [k, v] of [["left", b.left], ["top", b.top], ["width", b.right - b.left], ["height", b.bottom - b.top]]) rings[i].style[k] = `${v}px`; });
    if (!beside) {
      const [x, y] = spot(boxes, rows, says.offsetWidth, says.offsetHeight);
      beside = [x - boxes[0].left, y - boxes[0].top];
    }
    says.style.left = `${boxes[0].left + beside[0]}px`;
    says.style.top = `${boxes[0].top + beside[1]}px`;
  };
  place();
  if (!says.hidden) points(says);
  const again = () => { if (moved) { moved = false; beside = null; } place(); };  // the best place for the note, once the page stands still
  const timer = setInterval(again, LOOKS), key = (k) => { if (k.key === "Escape") away(); };
  const heard = [["scroll", () => { moved = true; place(); }], ["resize", () => { beside = null; place(); }], ["pointerdown", () => away()], ["keydown", key], ["hashchange", () => away()]];
  for (const [name, on] of heard) addEventListener(name, on, true);
  away = () => { away = () => {}; clearInterval(timer); for (const at of [...rings, says]) at.remove(); for (const [name, on] of heard) removeEventListener(name, on, true); };
  return answer();
}
