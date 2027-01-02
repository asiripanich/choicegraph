// What the person means by "this" on the page, for an AI chat that is asked about it: what they clicked last, and what the pointer or the
// keyboard has rested on. It goes by the names that a screen reader has too, so the chat can ring the same thing (chat-pointer.js). What is
// typed is never read, only the name of its box. While a chat is asking, what was clicked has a mark, so that the person sees what it knows.
import { called, CONTROLS, ROWS, seen } from "./chat-pointer.js";

const RESTS = 500, KEPT = 10000;  // milliseconds: that the pointer has to stay, and that what it left still counts
const APART = ".chat-points-says, .cn-says, .help, .skip, .cwho";  // what the chat itself wrote, the Help, and the filters, which may name a zone or a person
const HEAD = "[role=rowheader], tbody th, [scope=row]", TOP = "[role=columnheader], thead th";

const LINES = ".srow, .kv", LINE = ".sname, .kn, .kl";  // a setting, and an alternative or an attribute: rows that are no table, and their names
const PICKS = ".step, .g-row, .wm-alt, .wm-by";  // buttons that pick one of a list
const PAGE = "main, dialog, .cols";  // and the lists beside it, not the bar at the top
const PARTS = "section, .ccard, .list, nav, aside, form, dialog, main";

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
// a button or a box by its label: never by what a box holds, or would hold
const labelled = (e) => e.matches("input, select, textarea") ? clean(e.getAttribute("aria-label")) || clean([...(e.labels || [])].map((l) => l.innerText).join(" ").split("\n")[0]) : clean((e.querySelector(":scope > .cstep, :scope > .sl") || {}).innerText) || called(e);

// what a part of the page is a part of: its table, else the heading before it, of the nearest part that has one
function partOf(e) {
  const table = e.closest("table, [role=table]"), named = table && (clean(table.getAttribute("aria-label")) || clean((table.querySelector("caption") || {}).textContent));
  if (named && ![...table.querySelectorAll(TOP)].some((h) => clean(h.innerText).startsWith(named))) return named;  // not the word over its first column
  for (let at = e.closest(PARTS); at; at = at.parentElement && at.parentElement.closest(PARTS)) {
    const own = [...at.querySelectorAll("h1, h2, h3, h4, [role=heading]")].filter((h) => h.closest(PARTS) === at && !h.contains(e) && h.compareDocumentPosition(e) & Node.DOCUMENT_POSITION_FOLLOWING);
    if (own.length) return clean(own.pop().innerText);
  }
  return "";
}

// { name, column, of, mark: the element that shows it, where a click is no more than to pick it }; null where there is nothing with a name
export function meant(e) {
  if (!e.closest(PAGE) || e.closest(APART)) return null;
  const own = e.closest("[data-this]"), row = e.closest(ROWS), control = e.closest(CONTROLS), pill = e.closest(".pill");
  if (own) return { name: own.dataset.this, column: "", of: partOf(own), mark: own };
  const head = row && ([...row.querySelectorAll(HEAD)].find((h) => h.closest(ROWS) === row) || !row.querySelector(TOP) && row.firstElementChild);
  if (head && first(head)) {
    const cell = [...row.children].find((c) => c.contains(e)), top = cell && !cell.contains(head) && topOf(cell, row), of = partOf(row), column = top ? first(top) : "";
    if (pill) return { name: clean(pill.innerText), column: "", of: first(head), mark: row };
    return { name: first(head), column: of.includes(column) ? "" : column, of, mark: column && cell.querySelector("input, select, button") ? cell : row };
  }
  const top = e.closest(TOP);
  if (top) return { name: "", column: first(top), of: partOf(top), mark: null };
  const line = e.closest(LINES), its = line && line.querySelector(LINE);
  if (its) return { name: first(its), column: "", of: partOf(line), mark: line };
  const figure = e.closest(".chead");
  if (figure) return { name: clean(figure.querySelector("h2").innerText), column: "", of: "", mark: figure };
  return control && labelled(control) ? { name: labelled(control), column: "", of: partOf(control), mark: control.matches(PICKS) ? control : null } : null;
}

// listens on the page; news: called as something is clicked, and as the pointer rests while a chat asks. says: what the chat may hear, {clicked, rests}, each with the seconds since;
// heeds: whether a chat asks now, so that a click has its mark
export function listen(news) {
  let clicked = null, rests = null, waits = null, asks = false, typed = false;  // typed: the keyboard was used last, not the pointer
  const marks = (it, on) => { if (it && it.mark) it.mark.toggleAttribute("data-meant", on); };
  const click = (e) => {
    if (!e.isTrusted || !e.target.closest || !e.target.closest(PAGE)) return;  // a click of the chat, and the bar at the top
    const was = clicked, its = meant(e.target), it = its && its.mark ? its : null;  // a button that does something is no more meant once it has
    marks(was, false);
    clicked = it && was && it.mark === was.mark ? null : it && { ...it, at: Date.now(), on: it.mark };  // a second click takes it off
    marks(clicked, asks);
    news();
  };
  const stays = (e) => {
    clearTimeout(waits);
    const at = e.target;
    waits = setTimeout(() => { const it = at.isConnected && at.closest && meant(at); if (!it) return; rests = { ...it, at: Date.now(), on: at, here: true }; if (asks) news(); }, RESTS);
  };
  const focus = (e) => { if (typed && e.target.matches(":focus-visible")) stays(e); };
  const leaves = () => { clearTimeout(waits); if (rests && rests.here) rests = { ...rests, at: Date.now(), here: false }; };
  const key = (e) => { typed = true; if (e.key === "Escape" && clicked) { marks(clicked, false); clicked = null; } };
  const heard = [["click", click], ["pointerover", (e) => { leaves(); stays(e); }], ["focusin", focus], ["keydown", key], ["pointerdown", () => { typed = false; }], ["hashchange", leaves]];
  for (const [name, on] of heard) addEventListener(name, on, true);
  document.documentElement.addEventListener("pointerleave", leaves);
  const told = ({ name, column, of, at }, now) => ({ name, column, of, ago: now ? 0 : (Date.now() - at) / 1000 });
  return {
    says() {
      const gone = (it) => it && !(it.on.isConnected && seen(it.on));  // the page is another one
      if (gone(rests) || rests && !rests.here && Date.now() - rests.at > KEPT) rests = null;
      if (gone(clicked)) clicked = null;
      return { clicked: clicked && told(clicked), rests: rests && { ...told(rests, rests.here), here: rests.here } };
    },
    heeds(now) { if (now !== asks) { asks = now; marks(clicked, asks); } },
    stop() { clearTimeout(waits); marks(clicked, false); for (const [name, on] of heard) removeEventListener(name, on, true); document.documentElement.removeEventListener("pointerleave", leaves); },
  };
}
