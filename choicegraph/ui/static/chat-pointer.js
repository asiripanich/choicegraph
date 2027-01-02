// A ring around one thing on the page, with a note beside it: where an AI chat shows the person what it means. It lies over the page
// and takes no click, so what it is around is pressed as ever. Any click, or Esc, puts it away.
const CONTROLS = "button, a[href], summary, input, select, textarea, [role=tab], [role=button]";
const NAMED = `${CONTROLS}, h1, h2, h3, h4, th, label, [aria-label], [title]`;
export const WAITS = 3500;
const LOOKS = 150;  // milliseconds that a page has to draw it, and between two looks

const LONG = 120;  // letters: a text that is longer is no name, but what a part of the page holds
const TEXTS = `${CONTROLS}, h1, h2, h3, h4, th, label, span[title]`;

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

// where the note hides the fewest things that can be pressed: under it, over it, or beside it
function spot(e, wide, high) {
  const box = e.getBoundingClientRect(), left = Math.max(8, Math.min(box.left, innerWidth - wide - 8)), top = Math.max(8, Math.min(box.top, innerHeight - high - 8));
  const all = [[left, box.bottom + 14], [left, box.top - high - 14], [box.right + 14, top], [box.left - wide - 14, top]];
  const fits = all.filter(([x, y]) => x >= 4 && y >= 4 && x + wide <= innerWidth - 4 && y + high <= innerHeight - 4);
  const others = [...document.querySelectorAll(CONTROLS)].filter((o) => !o.contains(e) && !e.contains(o) && seen(o)).map((o) => o.getBoundingClientRect());
  const hides = ([x, y]) => others.filter((o) => o.left < x + wide && o.right > x && o.top < y + high && o.bottom > y).length;
  const [x, y] = fits.sort((a, b) => hides(a) - hides(b))[0] || [left, top];  // it fills the screen: the note is inside it
  return [x - box.left, y - box.top];
}

let away = () => {};
// answers the name of what has the ring now, "" where the page has nothing of the name
export async function pointAt(what, note) {
  away();
  const until = Date.now() + WAITS;
  let e = findNamed(what);
  while (!e && Date.now() < until) {
    await new Promise((go) => setTimeout(go, LOOKS));
    e = findNamed(what);
  }
  if (!e) return "";
  e.scrollIntoView({ block: "center", inline: "center" });
  const at = document.createElement("div"), said = document.createElement("p"), from = document.createElement("small");
  at.className = "chat-points";
  at.setAttribute("role", "status");
  from.textContent = "Your AI chat points here";
  said.append(from, note);
  at.append(said);
  document.body.append(at);
  let beside = null;
  const place = () => {
    if (!e.isConnected || !seen(e)) e = findNamed(what);  // the page was drawn again
    if (!e) return away();
    const box = e.getBoundingClientRect();
    beside ||= spot(e, said.offsetWidth, said.offsetHeight);
    for (const [k, v] of [["left", box.left - 5], ["top", box.top - 5], ["width", box.width + 10], ["height", box.height + 10]]) at.style[k] = `${v}px`;
    said.style.left = `${beside[0] + 2}px`;
    said.style.top = `${beside[1] + 2}px`;
  };
  place();
  said.dispatchEvent(new CustomEvent("points", { bubbles: true }));  // a note of the AI that is in the way folds (chat-note.js)
  at.dispatchEvent(new CustomEvent("points", { bubbles: true }));
  const timer = setInterval(place, LOOKS), key = (k) => { if (k.key === "Escape") away(); };
  const heard = [["scroll", place], ["resize", () => { beside = null; place(); }], ["pointerdown", () => away()], ["keydown", key], ["hashchange", () => away()]];
  for (const [name, on] of heard) addEventListener(name, on, true);
  away = () => { away = () => {}; clearInterval(timer); at.remove(); for (const [name, on] of heard) removeEventListener(name, on, true); };
  return called(e);
}
