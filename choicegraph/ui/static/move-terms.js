// The terms of a table as lines, as in an editor of code: one is moved with the mouse, by its name, or with Alt and the arrow keys,
// copied with a number of its own, and switched off, which leaves it in the file as a comment and here as a row that is only read.
// A key is for the rows of the numbers that are chosen (select-cells.js), or else for the one that the keyboard is in.
import { html, useState } from "./vendor/preact-htm.js";
import { keyed } from "./caret.js";
import { ALT, CTRL, focusNow, keyOf, plural, SHIFT } from "./common.js";
import { ranged } from "./select-cells.js";
import { closing, COMPARE, comparedWith, join, pieces } from "./syntax.js";

const FAR = 6;  // px that the mouse goes with its button down before it takes a row along
const MARKS = ["drop", "after", "dragging"];
const drawn = () => new Promise((go) => setTimeout(go));  // the table shows by then what was set

// The term that has the text one was held with, wherever it is now: the nearest when several have it, null for none
export function placeOf(terms, held) {
  if (!held || held.text === null) return null;
  const away = (t) => Math.abs(t.index - held.index);
  const same = terms.filter((t) => t.text === held.text).sort((a, b) => away(a) - away(b));
  return same.length ? same[0].index : null;
}

class Lines {
  near = new Map();  // the first term of a row -> {some: its terms, of: the rows it can change places with, up, down: those beside it}
  dragged = false;  // the click that comes with letting a row go is none
  #turn = Promise.resolve();  // an edit waits until the one before is in the table
  #busy = 0;
  #pressed = new Set();  // the buttons whose edits wait or are on their way

  begin() { this.near = new Map(); }
  table(of) { of.forEach((some, k) => this.near.set(some[0], { some, of, up: of[k - 1], down: of[k + 1] })); }
  row(some) { if (!this.near.has(some[0])) this.near.set(some[0], { some }); }  // one that stands where it does, as in a schedule
  moves(some) { const { of } = this.near.get(some[0]) || {}; return Boolean(of && of.length > 1); }

  // ---------------------------------------------------------------- which rows
  get chosen() {  // the first term of each row that has some of the numbers that are chosen
    const { range } = this, { l0, l1 } = range.on && range.by !== "columns" ? range.box : { l0: 0, l1: -1 };
    return [...new Set(range.lines.slice(l0, l1 + 1).map((x) => x.term))];
  }
  // for a key: these, or the one that the keyboard is in. own: the first term of the row that the mouse is on, which takes the others
  // along where whole ones are chosen and it is one of them
  #mine(own = null) {
    const { range, chosen } = this, at = own === null && !range.on ? document.activeElement.closest("[data-own]") : null;
    const some = own !== null && !(range.by === "rows" && chosen.includes(own)) ? [own] : range.on ? chosen : at ? [Number(at.dataset.own)] : [];
    return some.map((x) => this.near.get(x)).filter(Boolean);
  }
  own(i) {  // the row that has a term, on the page
    const r = [...this.near.values()].find(({ some }) => some.includes(i));
    return r ? this.range.root.querySelector(`[data-own="${r.some[0]}"]`) : null;
  }

  // ---------------------------------------------------------------- what is done with them
  // plan(), once it is its turn: {op, args, now: the terms in the order that they have then, null for a new one, then: what gets the
  // keyboard, if it stays() where it was meanwhile}, or null where there is nothing to do any more
  #edit(plan) {
    this.#busy++;
    const turn = this.#turn.then(async () => {
      const it = plan(), { opened, selected } = this, at = document.activeElement;
      if (!it || !await this.edit(it.op, it.args)) return;
      await drawn();
      if (selected !== null && this.opened === opened) this.pick(it.now.includes(selected) ? it.now.indexOf(selected) : null);  // the open row stays open
      await drawn();
      await it.then(() => this.range.stays(at));
    }).finally(() => { this.#busy--; });
    this.#turn = turn.catch(() => {});
    return turn;
  }
  // What the mouse means, of the terms that are on, or off: gives where these are once its turn comes, as the edits before may move them
  #meant(some, of = "terms") {
    const held = some.map((i) => this.model[of][i]);
    return () => [...new Set(held.map((t) => placeOf(this.model[of], t)))].filter((i) => i !== null);
  }
  // A button of these terms. Pressed twice before its edit is done, it is pressed once: there may be another term that reads the same
  #press(op, some, of, plan) {
    const meant = this.#meant(some, of), name = JSON.stringify([op, some, some.map((i) => this.model[of][i].text)]);
    if (this.#pressed.has(name)) return;
    this.#pressed.add(name);
    this.#edit(() => { const at = meant(); return at.length ? plan(at) : null; }).finally(() => this.#pressed.delete(name));
  }
  #said(terms) {
    const at = document.activeElement;
    if (at.hasAttribute("data-typed")) at.blur();  // what is typed in a number is sent before its box goes away
    return terms.map((i) => ({ index: i, expect: this.model.terms[i].text }));
  }

  // The keyboard stays where it is in a row that moves, and what is chosen goes along: gives what does this, once the row that began with
  // the term `was` begins with t. A button stays where it is on the screen as well, so that it can be pressed again
  #back(was) {
    const { range } = this, at = document.activeElement, { a, b, by } = range, { tool } = at.dataset, { top } = at.getBoundingClientRect();
    const mine = at.closest(`[data-own="${was}"]`), l = range.first(was), chosen = this.chosen.includes(was) || mine && at.matches(".num");
    return (t) => {
      const own = this.own(t), same = tool && mine ? own.querySelector(`[data-tool="${tool}"]:not(:disabled)`) : null;
      if (same) range.scroller().scrollBy(0, same.getBoundingClientRect().top - top);
      if (chosen) range.again({ a, b, by }, range.first(t) - l); else focusNow(same || own.querySelector(".tb"));
      own.firstElementChild.scrollIntoView({ block: "nearest" });
    };
  }
  #light(terms) {  // for a moment, where these are now
    const { root } = this.range;
    for (const el of root.querySelectorAll(".landed")) el.classList.remove("landed");
    void root.offsetWidth;  // it begins again on a row that had it before
    for (const t of terms) this.own(t)?.classList.add("landed");
  }

  #put(rows, beside, after) {
    const { range } = this, every = this.model.terms.map((t) => t.index), terms = rows.flatMap((r) => r.some).sort((a, b) => a - b);
    const rest = every.filter((i) => !terms.includes(i)), at = rest.indexOf(beside) + (after ? 1 : 0), now = [...rest.slice(0, at), ...terms, ...rest.slice(at)];
    const [first, last] = [rows[0], rows.at(-1)].map((r) => r.some[0]), back = this.#back(first);
    return { op: "move_terms", args: { terms: this.#said(terms), beside, after }, now, then: async (stays) => {
      if (!this.own(now.indexOf(last)) && range.showAll) { range.showAll(); await drawn(); }  // it went under the last row that shows
      if (stays()) back(now.indexOf(first));
      this.#light(rows.map((r) => now.indexOf(r.some[0])));
    } };
  }
  // rows change places with the one above them (-1) or below them (1). own: the first term of the row whose button is pressed; a key is
  // for the row that the keyboard is in by then
  move(step, own = null) {
    const meant = own === null ? () => [null] : this.#meant([own]);
    this.#edit(() => {
      const rows = meant().flatMap((t) => this.#mine(t)), to = rows.length && rows.every((r) => r.of === rows[0].of) && (step < 0 ? rows[0].up : rows.at(-1).down);
      return to ? this.#put(rows, to[0], step > 0) : null;
    });
  }

  #off(terms) {
    if (!terms.length) return null;
    const some = [...terms].sort((a, b) => a - b), { model, range } = this, k = model.off.filter((x) => x.after < some[0]).length;  // its place among those
    return { op: "switch_off", args: { terms: this.#said(some) }, now: model.terms.map((t) => t.index).filter((i) => !some.includes(i)),
      then: (stays) => { if (stays()) focusNow(range.root.querySelector(`[data-off="${k}"] [data-tool="on"]`)); } };
  }
  // op: "switch_on" or "delete_off", of one that is off
  #on(op, k) {
    const it = this.model.off[k], every = this.model.terms.map((t) => t.index), on = op === "switch_on";
    const then = (stays) => { const own = stays() && this.own(on ? it.after + 1 : Math.max(it.after, 0)); if (own) focusNow(own.querySelector(".tb")); };
    return { op, args: { terms: [{ index: k, expect: it.text }] }, now: on ? [...every.slice(0, it.after + 1), null, ...every.slice(it.after + 1)] : every, then };
  }
  toggle() {  // by a key: what the keyboard is in by then
    this.#edit(() => {
      const at = document.activeElement.closest("[data-off]");
      return at ? this.#on("switch_on", Number(at.dataset.off)) : this.#off(this.#mine().flatMap((r) => r.some));
    });
  }
  off(some) { this.#press("off", some, "terms", (at) => this.#off(at)); }
  on(k) { this.#press("on", [k], "off", ([at]) => this.#on("switch_on", at)); }
  drop(k) { this.#press("drop", [k], "off", ([at]) => this.#on("delete_off", at)); }
  remove(i) {  // the keyboard goes to the row that then has its place
    this.#press("remove", [i], "terms", ([at]) => {
      const now = this.model.terms.map((t) => t.index).filter((x) => x !== at);
      return { op: "delete_term", args: this.#said([at])[0], now, then: (stays) => {
        const names = [...this.range.root.querySelectorAll("[data-own] .tb")], name = names.find((el) => Number(el.closest("[data-own]").dataset.own) >= at) || names.at(-1);
        if (name && stays()) focusNow(name);
      } };
    });
  }

  // ---------------------------------------------------------------- the keyboard and the mouse
  key(e) {
    const name = keyOf(e), mod = e.ctrlKey || e.metaKey, moves = e.altKey && !mod && (name === "ArrowDown" || name === "ArrowUp" && !e.shiftKey);
    if (name === "Escape" && this.dragged && this.range.stop()) { e.preventDefault(); return true; }
    if (this.locked || e.isComposing || !moves && !(mod && !e.altKey && name === "/") || e.target.closest(".wr, select, textarea")) return false;
    e.preventDefault();
    if (e.repeat && this.#busy) return true;
    if (!moves) this.toggle();
    else if (!e.shiftKey) this.move(name === "ArrowUp" ? -1 : 1);
    else this.#edit(() => { const [r] = this.#mine(); if (r) this.copy(r.some[0]); return null; });
    return true;
  }

  // The mouse takes a row by its name, and with it the others that are chosen. It lands before a row on the way up, and after it on the
  // way down
  grab(e) {
    this.dragged = false;
    const own = e.button || this.locked || !e.target.closest(".tb") ? null : e.target.closest("[data-own]"), rows = own ? this.#mine(Number(own.dataset.own)) : [];
    if (!rows.length || rows.some((r) => !r.of || r.of !== rows[0].of)) return;
    const { range } = this, from = [e.clientX, e.clientY], meant = this.#meant(rows.map((r) => r.some[0]));
    let to = null;
    const mark = (el, ...names) => { for (const n of MARKS) el.classList.toggle(n, names.includes(n)); };
    const clear = () => { for (const el of range.root.querySelectorAll(".drop, .dragging")) mark(el); };
    range.follow((x, y) => {
      if (!this.dragged && Math.hypot(x - from[0], y - from[1]) < FAR) return false;
      this.dragged = true;
      clear();
      const mine = meant();
      for (const el of mine.map((t) => this.own(t)).filter(Boolean)) mark(el, "dragging");
      const see = range.sight, el = document.elementsFromPoint(see.left - 4, Math.min(Math.max(y, see.top + 1), see.bottom - 2)).map((at) => at.closest("[data-own]")).find(Boolean);
      const r = el && this.near.get(Number(el.dataset.own)), { of } = this.near.get(mine[0]) || {};
      to = r && of && r.of === of && !mine.includes(r.some[0]) ? { t: r.some[0], after: of.indexOf(r.some) > of.findIndex((some) => some[0] === mine[0]) } : null;
      if (to) mark(el, "drop", to.after && "after");
      return true;
    }, [false, true], (letGo) => {
      clear();
      if (letGo) setTimeout(() => { this.dragged = false; });  // after the click, which is still to come where Escape ended it
      if (!letGo || !to) return;
      const { after } = to, beside = this.#meant([to.t]);
      this.#edit(() => {
        const its = meant().map((t) => this.near.get(t)).filter(Boolean), [t] = beside();
        return its.length && t !== undefined ? this.#put(its, t, after) : null;
      });
    });
  }
}

// The lines of a table that is drawn now. edit: sends an edit. opened: the open row, as it was picked, selected: its term, or null, and
// pick(i) opens one. copy(i): begins to write a copy
export function useLines(given) {
  const lines = useState(() => new Lines())[0];
  Object.assign(lines, given);
  lines.begin();
  return lines;
}

// what the element that scrolls needs, for its numbers (select-cells.js) and for its lines
export function lined(lines) {
  const { onMouseDown, onKeyDown, ...more } = ranged(lines.range);
  return { ...more,
    onMouseDown: (e) => { onMouseDown(e); lines.grab(e); },
    onKeyDown: (e) => { if (e.defaultPrevented || !lines.key(e)) onKeyDown(e); },
    onClickCapture: (e) => { if (lines.dragged && e.detail) { lines.dragged = false; e.preventDefault(); e.stopPropagation(); } } };  // detail: 0 for a key
}

// ------------------------------------------------------------------ what a person sees of it
const Tool = ({ is, children, ...more }) => html`<button class="link sm" data-tool=${is} ...${more}>${children}</button>`;
// what can be done with a term. children: what can be done with the row that it is
export function TermTools({ lines, i, start, children }) {
  return html`<span class="tools"><${Tool} is="edit" aria-label=${`Edit term ${i + 1}`} title="F2" onClick=${() => start(i)}>Edit<//>
    <${Tool} is="copy" aria-label=${`Copy term ${i + 1}`} title=${`${ALT}${SHIFT}↓`} onClick=${() => lines.copy(i)}>Copy<//>${children}
    <${Tool} is="off" aria-label=${`Switch off term ${i + 1}`} title=${`${CTRL}/. It stays in the file, as a comment`} onClick=${() => lines.off([i])}>Switch off<//>
    <${Tool} is="delete" aria-label=${`Delete term ${i + 1}`} onClick=${() => lines.remove(i)}>Delete<//></span>`;
}
export function MoveTools({ lines, some }) {
  const { up, down } = lines.near.get(some[0]) || {}, go = (step) => (e) => { e.currentTarget.focus(); lines.move(step, some[0]); };
  return lines.moves(some) ? html`<${Tool} is="up" title=${`${ALT}↑, or drag its name`} disabled=${!up} onClick=${go(-1)}>Move up<//>
    <${Tool} is="down" title=${`${ALT}↓, or drag its name`} disabled=${!down} onClick=${go(1)}>Move down<//>` : null;
}
// for the bar under the table, while whole rows are chosen
export function OffLink({ lines }) {
  const some = lines.chosen.flatMap((t) => (lines.near.get(t) || { some: [] }).some);
  return some.length ? html`<button class="link" title=${`${CTRL}/`} onClick=${() => lines.off(some)}>Switch off ${plural(some.length, "term")}</button>` : null;
}

// A term that is switched off, k: its place among those. children: its numbers, which are only read here
export function OffRow({ lines, k, label, formula, cols, children }) {
  return html`<div class="tr row offr" style=${`grid-template-columns: ${cols}`} data-off=${k}><span class="rn">–</span>
    <span class="rh"><span class="offh"><span class="tl">${label}<span class="chip" title="A run does without it. The file has it as a comment">Off</span></span>
        <${Tool} is="on" aria-label=${`Switch on: ${label}`} title=${`${CTRL}/`} onClick=${() => lines.on(k)}>Switch on<//>
        <${Tool} is="drop" aria-label=${`Delete: ${label}`} onClick=${() => lines.drop(k)}>Delete<//></span>
      <span class="ft">${formula}</span></span>${children}</div>`;
}

// ------------------------------------------------------------------ a copy
// What the writer opens for a copy of a term (edit-terms.js): {typed: its text, at: the piece of it that is likely to change, which is the last
// value that a name is compared with, own, like}. Where one coefficient stands in front of all the rest, own is that one, {name, key}:
// the copy is written without it, and gets a number that is called by what is written. Else each coefficient has a new name in the text,
// and like says which one it was
export function copyOf(names, text) {
  const ps = pieces(text), [lead, times, ...rest] = ps;
  let deep = 0;
  const loose = rest.some((t) => {  // the number is for a part of it only
    if (t.t === "(" || t.t === "[") deep++;
    if (t.t === ")" || t.t === "]") deep--;
    return !deep && (["+", "-", "and", "or", "not"].includes(t.t) || COMPARE.has(t.t));
  });
  if (lead.k === "coef" && times && times.t === "*" && !loose && !rest.some((p) => p.k === "coef")) {
    const some = rest[0].t === "(" && closing(rest, 0) === rest.length - 1 ? rest.slice(1, -1) : rest;
    const at = some.findLastIndex((p, i) => ["num", "str", "fixed"].includes(p.k) && comparedWith(some, i) >= 0);
    return { typed: join(some), at: at < 0 ? null : at, own: lead, like: {} };
  }
  const like = {}, now = new Map();
  const free = (name) => { for (let k = 2; ; k++) if (!names.has(`${name}_${k}`) && !names.coefs.has(`${name}_${k}`)) return `${name}_${k}`; };
  for (const p of ps) if (p.k === "coef" && !now.has(p.name)) { now.set(p.name, free(p.name)); like[now.get(p.name)] = p; }
  return { typed: join(ps.map((p) => p.k === "coef" ? keyed(names, now.get(p.name), p.key) : p)), at: null, own: null, like };
}

// What a copy is called when all that differs is one number, ps being what is written now: as the first one with that number in its
// name, such as 5 drivers for 3 drivers. Null where that name does not say the number, or says it twice
export function calledAs({ typed, label }, ps) {
  const was = pieces(typed), [i, ...more] = ps.flatMap((p, k) => was[k] && was[k].t === p.t ? [] : [k]);
  if (i === undefined || more.length || ps.length !== was.length || was[i].k !== "num" || ps[i].k !== "num") return null;
  const words = label.split(/(\d+(?:\.\d+)?)/), says = (w) => w === was[i].t;
  return words.filter(says).length === 1 ? words.map((w) => says(w) ? ps[i].t : w).join("") : null;
}
