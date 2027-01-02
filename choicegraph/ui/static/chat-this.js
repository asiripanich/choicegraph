// What the person means by "this" on the page, for an AI chat that is asked about it: what they clicked last, and what the pointer or the
// keyboard has rested on. It goes by the names that a screen reader has too, so the chat can ring the same thing (chat-pointer.js). What is
// typed is never read, only the name of its box. While a chat is asking, what was clicked has a mark, so that the person sees what it knows.
import { called, CONTROLS, ROWS, seen } from "./chat-pointer.js";

const RESTS = 500, KEPT = 30000;  // milliseconds: that the pointer has to stay, and that what it left still counts
const APART = ".chat-points-says, .cn-says, .help, .skip, .cwho";  // what the chat itself wrote, the Help, and the filters, which may name a zone or a person
const HEAD = "[role=rowheader], tbody th, [scope=row]", TOP = "[role=columnheader], thead th";

const clean = (s) => (s || "").replace(/\u200b/g, "").replace(/\s+/g, " ").trim();

// the cell at the head of a cell's column, where both say how many columns they cover
function topOf(cell, row) {
  const table = row.closest("table, [role=table]"), wide = (e) => Number(e.getAttribute("aria-colspan")) || e.colSpan || 1;
  const heads = table && [...table.querySelectorAll(ROWS)].filter((r) => r !== row && r.querySelector(TOP)).pop();
  if (!heads) return null;
  let from = 0;
  for (const e of row.children) { if (e === cell) break; from += wide(e); }
  for (const e of heads.children) { from -= wide(e); if (from < 0) return e.matches(TOP) ? e : null; }
  return null;
}

// a row by its name alone: some have a box or more words beside it, in the same cell
const first = (e) => { const all = clean(e.innerText), its = e.querySelector("select, small, label, button, [role=menu]") && e.querySelector("b, .mono, .tl, button"); return (its && clean(its.innerText) || clean(e.getAttribute("aria-label")) || all || clean(e.title)).replace(/\s*[▸▾]$/, ""); };

// what a part of the page is a part of: its table, else the part with a heading that it is in
function partOf(e) {
  const table = e.closest("table, [role=table]"), named = table && (clean(table.getAttribute("aria-label")) || clean((table.querySelector("caption") || {}).textContent));
  if (named && ![...table.querySelectorAll(TOP)].some((h) => clean(h.innerText).startsWith(named))) return named;  // not the word over its first column
  for (let at = e.parentElement; at && !at.matches("main, body"); at = at.parentElement) {
    const head = at.querySelector("h1, h2, h3, [role=heading]");
    if (head && !head.contains(e)) return clean(head.innerText);
  }
  return "";
}

// { name, column, of, mark: the element that shows it }; null where there is nothing with a name
export function meant(e) {
  if (!e.closest("main, dialog") || e.closest(APART)) return null;
  const own = e.closest("[data-this]"), row = e.closest(ROWS), control = e.closest(CONTROLS);
  if (own) return { name: own.dataset.this, column: "", of: partOf(own), mark: own };
  const head = row && [...row.querySelectorAll(HEAD)].find((h) => h.closest(ROWS) === row);
  if (head) {
    const cell = [...row.children].find((c) => c.contains(e)), top = cell && !cell.contains(head) && topOf(cell, row), of = partOf(row), column = top ? first(top) : "";
    return { name: first(head), column: of.includes(column) ? "" : column, of, mark: column && cell.querySelector("input, select, button") ? cell : row };
  }
  const top = e.closest(TOP);
  if (top) return { name: "", column: first(top), of: partOf(top), mark: null };
  const figure = e.closest(".chead");
  if (figure) return { name: clean(figure.querySelector("h2").innerText), column: "", of: "", mark: figure };
  return control && called(control) ? { name: called(control), column: "", of: partOf(control), mark: null } : null;
}

// listens on the page; news: called as something is clicked, and as the pointer rests while a chat asks. says: what the chat may hear, {clicked, rests}, each with the seconds since;
// heeds: whether a chat asks now, so that a click has its mark
export function listen(news) {
  let clicked = null, rests = null, waits = null, asks = false;
  const marks = (it, on) => { if (it && it.mark) it.mark.toggleAttribute("data-meant", on); };
  const click = (e) => {
    const was = clicked, it = e.target.closest && meant(e.target);
    if (e.target.closest && !e.target.closest("main, dialog") || it && e.detail === 0 && !it.mark) return;  // the bar at the top, and a click by a script
    marks(was, false);
    clicked = it && was && it.mark && it.mark === was.mark ? null : it && { ...it, at: Date.now(), on: it.mark || e.target };  // a second click takes it off
    marks(clicked, asks);
    news();
  };
  const stays = (e) => {
    clearTimeout(waits);
    const at = e.target;
    waits = setTimeout(() => { const it = at.isConnected && at.closest && meant(at); if (!it) return; rests = { ...it, at: Date.now(), on: at, here: true }; if (asks) news(); }, RESTS);
  };
  const focus = (e) => { if (e.target.matches(":focus-visible")) stays(e); };
  const leaves = () => { clearTimeout(waits); if (rests && rests.here) rests = { ...rests, at: Date.now(), here: false }; };
  const esc = (e) => { if (e.key === "Escape" && clicked) { marks(clicked, false); clicked = null; } };
  const heard = [["click", click], ["pointerover", (e) => { leaves(); stays(e); }], ["focusin", focus], ["keydown", esc], ["hashchange", leaves]];
  for (const [name, on] of heard) addEventListener(name, on, true);
  document.documentElement.addEventListener("pointerleave", leaves);
  const told = ({ name, column, of, at }, now) => ({ name, column, of, ago: now ? 0 : (Date.now() - at) / 1000 });
  return {
    says() {
      const gone = (it) => it && !(it.on.isConnected && seen(it.on));  // the page is another one
      if (gone(rests) || rests && !rests.here && Date.now() - rests.at > KEPT) rests = null;
      if (gone(clicked)) clicked = null;
      return { clicked: clicked && told(clicked), rests: rests && told(rests, rests.here) };
    },
    heeds(now) { if (now !== asks) { asks = now; marks(clicked, asks); } },
    stop() { clearTimeout(waits); marks(clicked, false); for (const [name, on] of heard) removeEventListener(name, on, true); document.documentElement.removeEventListener("pointerleave", leaves); },
  };
}
