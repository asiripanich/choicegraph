// The way back from where an AI chat took this page. The moves of one answer are one step: several pages and views, one after the other, are gone back
// at once, to what the person had before. They have it on a button beside Gumbel (chat-note.js) until their next click or key, and the AI for "go back".
import { clearRings } from "./chat-pointer.js";
import { leave, writes } from "./common.js";
import { drawn } from "./page-drawn.js";

const ONE = 25000, DRAWS = 3500;  // milliseconds between two moves of one answer, and that a page may take
const entry = () => history.state ? history.state.n : undefined;  // the number of this entry of the browser (app.js)
const here = () => location.hash.slice(1);
// how far each part of the page is scrolled, by a selector and which of its matches, as a page that is drawn again has other elements
const named = (e) => e === document.scrollingElement ? "html" : [e.localName, ...[...e.classList].map((c) => `.${CSS.escape(c)}`)].join("");
const scrolls = () => [document.scrollingElement, ...document.querySelectorAll("main, main *")].filter((e) => e.scrollTop).map((e) => [named(e), [...document.querySelectorAll(named(e))].indexOf(e), e.scrollTop]);
async function scrollTo(scrolled) {  // its rows may still be on their way
  const until = Date.now() + DRAWS;
  const short = () => scrolled.filter(([selector, k, top]) => { const e = document.querySelectorAll(selector)[k]; if (e) e.scrollTop = top; return !e || Math.abs(e.scrollTop - top) > 1; });
  while (short().length && Date.now() < until) await new Promise((go) => setTimeout(go, 100));
}

let steps = [], tells = () => {}, visit = () => {}, goes = false;  // steps: {from, entry, at, scrolled, moves: [{on, back}], what}, the newest last
export const onMoves = (f) => { tells = f; };
export const visitsBy = (f) => { visit = f; };  // f(address) goes there
export const lastMove = () => steps.length ? steps.at(-1).what : "";

// Called before a move. Gives moved(what, back), to call once it is done: what was done, for the person; back(): undoes what the address does not say, such as where a map was
export function moves() {
  const from = here(), n = entry(), scrolled = scrolls();
  return (what, back = null) => {
    const now = Date.now(), last = steps.at(-1), to = here();
    if (to === from && !back) return;  // nothing moved
    const step = last && now - last.at < ONE ? last : { from, entry: n, scrolled, moves: [], what };
    if (step !== last) steps.push(step);
    if (to !== from) step.what = what;
    step.at = now;
    if (back && to === from) step.moves.push({ on: from, back });
    tells();
  };
}

const gone = () => new Promise((done) => { const late = setTimeout(done, 1000); addEventListener("hashchange", () => { clearTimeout(late); setTimeout(done, 0); }, { once: true }); });

// What the person does next on the page is theirs: what was before it is no more what they want back
const NO_ACT = ["Tab", "Shift", "Control", "Alt", "Meta", "CapsLock", "Fn", "Escape"];  // keys that lead to the button, close something, or that a voice program listens for
const own = (e) => { if (goes || !steps.length || NO_ACT.includes(e.key) || e.target.closest && e.target.closest(".chat-note")) return; steps = []; tells(); };
for (const name of ["pointerdown", "keydown"]) addEventListener(name, own, { capture: true, passive: true });

// {why: ""} once it is done; writes: something is not saved yet; missing: there is nothing to go back to
export async function goBack() {
  const step = steps.at(-1);
  if (writes()) return { why: "writes", name: "" };
  if (!step) {
    if (!(history.state && history.state.n > 0)) return { why: "missing", name: "" };  // what is before it is no page of the app
    history.back();
    await gone();
    await drawn(DRAWS);
    return { why: "", name: "the page before" };
  }
  if (!leave()) return { why: "writes", name: "" };
  goes = true;
  try {
    clearRings();
    const same = here() === step.from;
    if (!same) {
      const back = step.entry - entry();
      if (back < 0) { history.go(back); await gone(); }  // so that the one before it is the next, and the browser's own Forward goes on again
      if (here() !== step.from) visit(step.from);
      await drawn(DRAWS);
    }
    for (const { on, back } of [...step.moves].reverse()) if (on === step.from) await back();
    await scrollTo(step.scrolled);
    steps = steps.slice(0, -1);
  } finally { goes = false; }
  tells();
  return { why: "", name: "what was there before you moved it" };
}
