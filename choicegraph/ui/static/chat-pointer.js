// A ring around one thing on the page, with a note beside it: where an AI chat shows the person what it means. It lies over the page
// and takes no click, so what it is around is pressed as ever. Any click, or Esc, puts it away.
const CONTROLS = "button, a[href], summary, input, select, textarea, [role=tab], [role=button]";
const NAMED = `${CONTROLS}, h1, h2, h3, h4, th, label, [aria-label], [title]`;
const WAITS = 3500, LOOKS = 150;  // milliseconds that a page has to draw it, and between two looks

const plain = (s) => (s || "").replace(/\u200b/g, "").replace(/[_\s]+/g, " ").trim().toLowerCase();
const names = (e) => [e.getAttribute("aria-label"), e.matches("button") ? "" : e.title, e.placeholder, e.innerText].map(plain).filter(Boolean);
const seen = (e) => e.checkVisibility({ visibilityProperty: true }) && e.getClientRects().length > 0;

// the thing that a name means: the one called just that, else the one with the fewest other words beside those that were said
export function findNamed(what, root = document) {
  const want = plain(what), words = want.split(/[\s,]+/).filter(Boolean);
  if (!words.length) return null;
  let best = null;
  for (const e of root.querySelectorAll(NAMED)) {
    if (e.closest(".chat-points, .help, .skip")) continue;
    const fits = names(e).filter((n) => words.every((w) => n.includes(w)));
    if (!fits.length || !seen(e)) continue;
    const exact = fits.includes(want), rest = Math.min(...fits.map((n) => n.length));
    const rank = [exact ? 0 : 1, exact ? 0 : rest, e.matches(CONTROLS) ? 0 : 1, e.closest("main") ? 0 : 1];
    const better = best && rank.map((r, i) => r - best.rank[i]).find(Boolean);
    if (!best || better < 0) best = { e, rank };
  }
  return best && best.e;
}

let away = () => {};
export async function pointAt(what, note) {
  away();
  const until = Date.now() + WAITS;
  let e = findNamed(what);
  while (!e && Date.now() < until) {
    await new Promise((go) => setTimeout(go, LOOKS));
    e = findNamed(what);
  }
  if (!e) return false;
  e.scrollIntoView({ block: "center", inline: "center" });
  const at = document.createElement("div"), said = document.createElement("p"), from = document.createElement("small");
  at.className = "chat-points";
  at.setAttribute("role", "status");
  from.textContent = "Your AI chat points here";
  said.append(from, note);
  at.append(said);
  document.body.append(at);
  const place = () => {
    if (!e.isConnected || !seen(e)) e = findNamed(what);  // the page was drawn again
    if (!e) return away();
    const box = e.getBoundingClientRect(), wide = said.offsetWidth, high = said.offsetHeight;
    for (const [k, v] of [["left", box.left - 5], ["top", box.top - 5], ["width", box.width + 10], ["height", box.height + 10]]) at.style[k] = `${v}px`;
    const under = box.bottom + high + 24 < innerHeight;  // the note is under it where there is room, and never off the side
    said.style.top = under ? `${box.height + 20}px` : `${-high - 12}px`;
    said.style.left = `${Math.max(8, Math.min(box.left, innerWidth - wide - 8)) - box.left + 5}px`;
  };
  place();
  const timer = setInterval(place, LOOKS), key = (k) => { if (k.key === "Escape") away(); };
  const heard = [["scroll", place], ["resize", place], ["pointerdown", () => away()], ["keydown", key], ["hashchange", () => away()]];
  for (const [name, on] of heard) addEventListener(name, on, true);
  away = () => { away = () => {}; clearInterval(timer); at.remove(); for (const [name, on] of heard) removeEventListener(name, on, true); };
  return true;
}
