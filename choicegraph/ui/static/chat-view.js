// Presses a button for an AI chat (chat-guide.js), of those alone that change what is shown and nothing else: a tab, a view, the time of day, the
// next household, a chart opened large. What writes, starts or deletes something is not among them, and the person presses it.
import { findNamed, seen, WAITS } from "./chat-pointer.js";
import { leave, writes } from "./common.js";
import { drawn } from "./page-drawn.js";

const VIEWS = ["nav button", ".cviews button", ".cnet-times button", ".pswitch button", ".hh-views button", ".views button", ".zm-zoom button", ".hh-step button", ".hh-chip", ".hh-lab", ".hh-mini", ".hh-reach", ".sp-name", ".cn-x",
  "button[aria-label='Random household']", ".visual-tools button:first-of-type", "button[aria-expanded]", "summary"].join(", ");
const OF_PEOPLE = ".hh-chip, .hh-lab, .hh-reach";  // whose names are those of people and places of a household
const LARGE = /\b(large|larger|expand|enlarge|big|bigger|full ?screen|maximi[sz]e)\b/, SHUT = /\b(close|shut|smaller|collapse|minimi[sz]e|shrink|reduce)\b/;
const CARDS = new Set(["open", "it", "the", "a", "this", "map", "chart", "graph", "table", "view", "make", "to"]);  // words beside the name of a card

const TOGGLES = /^(show|hide|fewer|less|close)\b/i;  // names that say what a press does, and not what a press opens
const opened = (e) => e.matches("summary") ? e.parentElement.open : e.getAttribute("aria-expanded") === "true";
const nameOf = (e) => (e.getAttribute("aria-label") || e.innerText).replace(/\s+/g, " ").replace(/^[▸▾]\s*/, "").trim().slice(0, 120);
// the part that is to be closed: "close Cars" is the open one called Cars
const toClose = (what, root) => SHUT.test(what) ? findNamed(what.replace(SHUT, ""), root, (e) => allowed(e) && opened(e), true) : null;
const allowed = (e) => e.matches(VIEWS) && !e.disabled;
const inSight = (e) => { const b = e.getBoundingClientRect(); return b.bottom > 0 && b.top < innerHeight; };

// the button that opens a chart or a map large, or closes the one that is
function sizer(what) {
  const now = document.querySelector("[data-large] .visual-tools button"), said = what.toLowerCase();
  if (SHUT.test(said)) return now;
  if (!LARGE.test(said)) return null;
  const all = [...document.querySelectorAll("[data-visual] .visual-tools button:first-of-type")].filter((e) => e.closest("[data-visual]").checkVisibility());
  const words = said.replace(LARGE, "").split(/[\s_]+/).filter((w) => w && !CARDS.has(w)), called = (e) => e.getAttribute("aria-label").toLowerCase().replace(/_/g, " ");
  const named = words.length ? all.filter((e) => words.every((w) => called(e).includes(w))) : all;
  const maps = /\bmap\b/.test(said) ? named.filter((e) => e.closest("[data-visual]").querySelector(".zm")) : [];
  return (maps.length ? maps : named).sort((a, b) => inSight(b) - inSight(a))[0] || null;
}

// {why: "" once it is pressed, name: what it is called, "" where that is of a household}; why: missing, writes (something is not saved yet),
// back(): takes the view back, where the address does not say it; or edits: there is such a button, and it does more than show something
export async function press(what) {
  const root = () => document.querySelector("[data-large]") || document;
  const find = () => sizer(what) || toClose(what.toLowerCase(), root()) || findNamed(what, root(), allowed, true);
  let e = find(), over = false;
  if (!e) drawn(WAITS).then(() => { over = true; });
  while (!e && !over) {
    await new Promise((go) => setTimeout(go, 150));
    e = find();
  }
  if (!e) return { why: findNamed(what, root(), (b) => b.matches("button, a[href]"), true) ? "edits" : "missing", name: "" };
  if (writes()) return { why: "writes", name: "" };
  const name = e.matches(OF_PEOPLE) ? "" : nameOf(e);
  if (!seen(e)) e.scrollIntoView({ block: "center" });
  const on = ["aria-pressed", "aria-current"].some((a) => ["true", "page"].includes(e.getAttribute(a))) || opened(e) && !SHUT.test(what.toLowerCase()) && !TOGGLES.test(nameOf(e));  // what is open already stays so
  // the one of its group that was pressed; else it opens and shuts, and is pressed again
  const was = e.parentElement && [...e.parentElement.children].find((b) => b !== e && ["aria-pressed", "aria-current"].some((a) => ["true", "page"].includes(b.getAttribute(a))));
  const opens = e.matches("button[aria-expanded], summary, .visual-tools button"), isOpen = () => e.matches(".visual-tools button") ? Boolean(document.querySelector("[data-large]")) : opened(e);
  const before = opens && isOpen();
  const again = was || opens ? () => { const b = was || e; if (b.isConnected && (was || isOpen() !== before)) b.click(); } : null;  // not what they have closed since
  const clicks = !on && leave();
  if (clicks) e.click();
  return { why: on && name ? "already" : "", name, back: clicks ? again : null };
}
