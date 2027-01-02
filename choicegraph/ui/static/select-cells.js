// Many numbers of a table at once, as in a spreadsheet: they are chosen with the mouse, with Shift and the arrow keys, or by their
// row or column, and then multiplied, added to, set, filled down or right, copied, or pasted over. The table says while it is drawn what
// each of its lines has (`line`), and a number (Num in model-table.js) asks here first what a key does. Which numbers are chosen is painted on
// the rows without drawing them again: a table has thousands of numbers, and the mouse goes over many of them in a second.
import { createContext, html, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { fillOf, fit, readNumber, rowsOf, textOf } from "./clipboard.js";
import { CTRL, fmt, keyOf, plural } from "./common.js";

export const Chosen = createContext(null);  // the range of the table that a number stands in; null where there is none, as among the nests

// What a box is for: the same while its cell is blank, and wherever an edit puts its row in the file, so that what is typed in it stays
export const boxOf = (cells) => cells.map((c) => `${c.row.key} ${c.column}`).join();

export const touch = matchMedia("(pointer: coarse)");
const EDGE = 26;  // px from the edge of the table where it scrolls under the mouse
const HOW = {  // what the bar does: its words, and what a number becomes
  "×": { says: "Multiply by", like: "0.9", does: (v, x) => v * x },
  "÷": { says: "Divide by", like: "2", does: (v, x) => v / x },
  "+": { says: "Add", like: "0.1", does: (v, x) => v + x },
  "=": { says: "Set all to", like: "0", does: (_, x) => x },
  down: { says: "Fill down" },
  right: { says: "Fill right" },
};
const said = (x) => String(Number(x.toPrecision(12)));  // 0.7 × 1.1 is 0.77, and not 0.7700000000000001
const numbersIn = (model) => model && JSON.stringify(model.rows.map((r) => r.values));

export const timesOf = ([how, x], v) => v === null ? "" : said(HOW[how].does(v, x));
// ×0.9, x0.9, *0.9 or /2 as it is typed in a number: [how, by], or null
export function timesIn(text) {
  const [, sign, by] = /^\s*([×x*÷/])\s*(\S.*)$/i.exec(text || "") || [];
  const x = sign && readNumber(by);
  return x ? ["÷/".includes(sign) ? "÷" : "×", Number(x)] : null;
}

// A row of the file needs a number: where all that it has go, one is 0, which does the same. Returns how many rows did so
function keepOne(to) {
  const rows = new Map();
  for (const one of to.values()) rows.set(one.cell.row, [...(rows.get(one.cell.row) || []), one]);
  const bare = [...rows].filter(([row, its]) => its.every((o) => o.value === "") && Object.keys(row.values).every((c) => row.values[c].trim() === "" || its.some((o) => o.cell.column === c)));
  for (const [, its] of bare) { const zero = its.find((o) => o.cell.value === 0), one = zero || its[0]; one.value = zero ? zero.cell.text.trim() : "0"; }
  return bare.length;
}

class Range {
  lines = [];  // of the table as it is drawn: {names, heads, places, term, keep}, see `line`
  a = null;  // {l, h0, h1}: the place where it begins, a line and its first and last head: of the number that has the keyboard
  b = null;  // the place where it ends; null while one number has the keyboard and no more are chosen
  by = "";  // "rows" or "columns" where whole ones were chosen
  typed = null;  // what is typed in the number that has the keyboard
  #num = null;  // that number while something is typed in it: {cells, box, live, save}, see Num
  #heirs = new WeakMap();  // a box that went away while somebody typed in it -> the one that went on with it
  told = null;  // what the bar says of the last thing that was done: {text, bad}
  busy = 0;
  bars = () => {};  // draws the bar again
  pads = () => {};  // and the number keys of a phone (phone-number-keys.js)
  root = null;  // the element that scrolls: .sheet
  own = null;  // the number that has the keyboard, and where on the screen it was when it got it
  touched = 0;
  then = null;  // what waits until the table is drawn with all of its rows
  #next = [];
  #seen = null;  // the model as it was drawn last
  #turn = Promise.resolve();  // an edit waits until the one before is in the table
  #holds = false;  // the keyboard goes to a number that is chosen already
  #drag = null;
  moved = false;  // the mouse went on with its button down: the click that comes with letting go is none

  hears() { this.bars(); this.pads(); }

  // ---------------------------------------------------------------- what the table has
  begin() { this.#next = []; }
  get count() { return this.#next.length; }

  // A line of the table, and its number for data-l. names: what it is called, and its coefficient. ids: what the files call its heads.
  // places(): for each head {cells}, as useNumbers gives them, or null; the same one for all the heads that one number stands for, with
  // wide: true where these are all of the table. term: lines of one term are chosen together by its number. keep(): the coefficient,
  // where an edit must not join its columns
  line({ names, heads, ids, places, term, keep }) {
    let got = null;
    this.#next.push({ names, heads, ids, term, keep, get places() { return got || (got = places()); } });
    return this.#next.length - 1;
  }

  drawn() {
    const were = this.lines, { then } = this;
    this.lines = this.#next;
    if (this.model !== this.#seen) {  // what was said is of the numbers before. The page also reads a model again that is the same
      if (this.told && numbersIn(this.model) !== numbersIn(this.#seen)) this.told = null;
      this.#seen = this.model;
    }
    if (this.#num && !this.#num.box.isConnected) this.typing(null);  // the number went away with its row
    if (then) { this.then = null; then(); return; }
    if (!this.a) return;
    const same = (l) => were[l] && this.lines[l] && were[l].names.join("\t") === this.lines[l].names.join("\t") && were[l].heads.length === this.lines[l].heads.length;
    for (let l = Math.max(this.a.l, this.b ? this.b.l : 0); l >= 0; l--) if (!same(l)) { this.drop(); return; }  // another table, or other rows of it
    this.paint();
    this.hears();
  }

  // ---------------------------------------------------------------- what is chosen
  get on() { return this.b !== null; }
  get spot() { return { box: this.box, by: this.by }; }
  get box() {  // the lines and the heads that are chosen, or those of the number that has the keyboard
    const { a, b = a } = { a: this.a, b: this.b || this.a };
    return a && { l0: Math.min(a.l, b.l), l1: Math.max(a.l, b.l), h0: Math.min(a.h0, b.h0), h1: Math.max(a.h1, b.h1) };
  }

  // whether a place of a line is chosen: a number that stands for all of the columns is, when the first column is
  #has(p, { box, by }) { return p && (!p.wide || !box.h0 && by !== "columns"); }

  // the cells of the file that are chosen: a cell -> {cell, l}. Several rows can show one
  cells(at = this.spot) {
    const { box } = at, out = new Map();
    if (box) for (let l = box.l0; l <= box.l1; l++) for (let h = box.h0; h <= box.h1; h++) {
      const p = this.lines[l].places[h];
      if (this.#has(p, at)) for (const cell of p.cells) if (!out.has(cell.cell)) out.set(cell.cell, { cell, l });
    }
    return out;
  }

  // the columns of a line that are painted: [first, last], or null
  #across(l, box) {
    const { places } = this.lines[l];
    let [from, to] = [box.h0, box.h1], some = false, any = false;
    for (let h = box.h0; h <= box.h1; h++) {
      if (!places[h]) continue;
      any = true;
      if (!this.#has(places[h], { box, by: this.by })) continue;
      some = true;
      const [a, b] = this.#span(l, h);
      [from, to] = [Math.min(from, a), Math.max(to, b)];
    }
    return some || !any ? [from, to] : null;
  }

  #span(l, h) {  // the heads that one number stands for
    const { places } = this.lines[l], p = places[h];
    let [from, to] = [h, h];
    if (p) { while (places[from - 1] === p) from--; while (places[to + 1] === p) to++; }
    return [from, to];
  }

  #choose(a, b, by = "") {
    Object.assign(this, { a, b, by, told: null });
    this.paint();
    this.hears();
  }

  drop() { if (this.a || this.b) this.#choose(null, null); }
  alone() { if (this.b) this.#choose(this.a, null); }  // only the number that has the keyboard

  // the lines beside one that have the same heads
  #reach(l, to) {
    const { heads } = this.lines[l], step = Math.sign(to - l);
    while (l !== to && this.lines[l + step] && this.lines[l + step].heads === heads) l += step;
    return l;
  }

  #extend(l, h0, h1 = h0, by = this.by) {
    if (!this.a || !this.lines[this.a.l]) return;
    const b = { l: this.#reach(this.a.l, l), h0, h1 }, was = this.b;
    if (was && was.l === b.l && was.h0 === h0 && was.h1 === h1) return;
    this.#choose(this.a, b, by);
    if (!this.root.contains(document.activeElement) || !document.activeElement.matches(".num")) this.keyboard();
  }

  // what was chosen, {a, b, by}, went along with its rows, this many lines down (move-terms.js)
  again({ a, b, by }, down) {
    const at = (x) => x && { ...x, l: x.l + down };
    if (!this.lines[at(a).l] || b && !this.lines[at(b).l]) return;
    this.#choose(at(a), at(b), by);
    this.keyboard();
  }

  first(term) { return this.lines.findIndex((x) => x.term === term); }
  // the lines of a term
  #term(l) {
    const { term } = this.lines[l];
    let [from, to] = [l, l];
    while (this.lines[from - 1] && this.lines[from - 1].term === term) from--;
    while (this.lines[to + 1] && this.lines[to + 1].term === term) to++;
    return [from, to];
  }

  rows(l, until = l) {
    const [[a0, a1], [b0, b1]] = [this.#term(l), this.#term(until)], end = this.lines[l].heads.length - 1, down = until >= l;
    this.#choose({ l: down ? a0 : a1, h0: 0, h1: end }, { l: this.#reach(l, down ? b1 : b0), h0: 0, h1: end }, "rows");
    this.keyboard();
  }

  columns(l, h, until = h) {  // of the table that a line is in
    const h0 = Math.min(h, until), h1 = Math.max(h, until);
    this.#whole(() => {
      this.#choose({ l: this.#reach(l, 0), h0, h1 }, { l: this.#reach(l, this.lines.length - 1), h0, h1 }, "columns");
      this.keyboard();
    });
  }

  all() {
    const { l } = this.a;
    this.#whole(() => {
      const end = this.lines[l].heads.length - 1;
      this.#choose({ l: this.#reach(l, 0), h0: 0, h1: end }, { l: this.#reach(l, this.lines.length - 1), h0: 0, h1: end }, "rows");
      this.keyboard();
    });
  }

  #whole(then) { if (this.showAll) { this.then = then; this.showAll(); } else then(); }  // once the rows show that were left out

  // ---------------------------------------------------------------- the page
  #row(l) { return this.root && this.root.querySelector(`.tr[data-l="${l}"]`); }
  // where each column of a row begins and ends
  #tracks(row) {
    let x = row.getBoundingClientRect().left;
    return getComputedStyle(row).gridTemplateColumns.split(" ").map((w) => [x, x += parseFloat(w)]).slice(2);
  }
  #headAt(row, x) { return Math.max(0, this.#tracks(row).findLastIndex(([from]) => from <= x)); }

  // the place of a number, or of the cell of the table that has this
  placeOf(el) {
    const td = el.closest(".td"), row = td && td.closest(".tr[data-l]");
    if (!row || !this.lines[row.dataset.l]) return null;
    const { left, right } = td.getBoundingClientRect();
    return { l: Number(row.dataset.l), h0: this.#headAt(row, left + 2), h1: this.#headAt(row, right - 2) };
  }

  // the first number that is chosen gets the keyboard, or the nearest thing that can have it
  keyboard() {
    const { a, box } = this, near = this.#row(a.l);
    const first = near && [...near.querySelectorAll(".num")].find((n) => { const p = this.placeOf(n); return p && p.h1 >= a.h0 && p.h0 <= a.h1; });
    const any = first || Array.from({ length: box.l1 - box.l0 + 1 }, (_, i) => this.#row(box.l0 + i)).filter(Boolean)
      .flatMap((row) => [...row.querySelectorAll(".num")]).find((n) => { const p = this.placeOf(n); return p.h1 >= box.h0 && p.h0 <= box.h1; });
    this.#holds = true;
    (any || this.root).focus({ preventScroll: true });
    this.#holds = false;
  }

  paint() {
    if (!this.root) return;
    const box = this.on ? this.box : null;
    for (const row of this.root.querySelectorAll(".tr[data-l]")) {
      const l = Number(row.dataset.l), at = box && l >= box.l0 && l <= box.l1 && this.#across(l, box);
      if (at) {
        row.dataset.in = `${l === box.l0 ? "top " : ""}${l === box.l1 ? "end" : ""}`;
        row.style.setProperty("--a", at[0] + 3);  // after the number of the row, and its name
        row.style.setProperty("--b", at[1] + 4);
      } else if (row.hasAttribute("data-in")) row.removeAttribute("data-in");
    }
    this.#corner();
    for (const head of this.root.querySelectorAll(".th[data-h]")) {
      const mine = box && this.lines[box.l0].heads === (this.lines[head.dataset.h] || {}).heads;
      [...head.querySelectorAll(".hc")].forEach((c, h) => c.classList.toggle("in", Boolean(mine && h >= box.h0 && h <= box.h1)));
    }
  }

  // the round corner that a finger drags to choose more
  #corner() {
    const dot = this.root.querySelector(".rgrip"), { box } = this, row = dot && box && this.#row(box.l1);
    if (!dot) return;
    dot.hidden = !row;
    if (!row) return;
    const at = dot.parentElement.getBoundingClientRect();
    dot.style.transform = `translate(${this.#tracks(row)[box.h1][1] - at.left}px, ${row.getBoundingClientRect().bottom - at.top}px)`;
  }

  // the part of the page where the table is in sight, under its heads
  get sight() {
    const [r, page] = [this.root, this.root.closest(".page") || document.documentElement].map((e) => e.getBoundingClientRect());
    const head = this.root.querySelector(".th"), names = head && head.children[1];
    return { top: Math.max(r.top + this.root.clientTop, page.top) + (head ? head.getBoundingClientRect().height : 0), bottom: Math.min(r.bottom, page.bottom), left: names ? Math.min(names.getBoundingClientRect().right, r.right) : r.left, right: r.left + this.root.clientWidth };
  }

  #show(l, h) {  // scrolls to a place that is out of sight
    const row = this.#row(l);
    if (!row) return;
    const see = this.sight, { top, bottom } = row.getBoundingClientRect(), [left, right] = this.#tracks(row)[h];
    const by = (from, to, low, high) => from < low ? from - low : to > high ? to - high : 0;
    this.root.scrollBy(by(left, right, see.left, see.right), by(top, bottom, see.top, see.bottom));
    if (by(top, bottom, see.top, see.bottom)) row.scrollIntoView({ block: "nearest" });  // where the page scrolls, and not the table
  }

  // ---------------------------------------------------------------- the mouse
  #under(x, y) {  // the place at a point, or the nearest one in sight
    const see = this.sight, at = [Math.min(Math.max(x, see.left + 1), see.right - 2), Math.min(Math.max(y, see.top + 1), see.bottom - 2)];
    const row = document.elementsFromPoint(...at).map((el) => el.closest(".tr[data-l]")).find((r) => r && this.root.contains(r));
    return row ? { l: Number(row.dataset.l), h: this.#headAt(row, at[0]) } : null;
  }

  // Shift and the mouse choose from the number that has the keyboard on: before the number under the mouse hears of it
  pressed(e) {
    if (e.button || !e.shiftKey || !this.a) return;
    const to = this.#asked(e.target);
    if (!to) return;
    e.preventDefault();
    e.stopPropagation();
    if (to.kind === "columns") this.columns(to.l, this.a.h0, to.h);
    else if (to.kind === "rows") this.rows(this.a.l, to.l);
    else this.#extend(to.l, to.h0, to.h1, "");
    this.#choosing(to.kind, to.kind === "columns" ? { l: to.l, h0: this.a.h0 } : this.a);
  }

  down(e) {
    if (e.button || e.shiftKey && this.a) return;
    const at = this.#asked(e.target);
    if (!at) return;
    if (at.kind) {  // a row by its number, a column by its head
      e.preventDefault();
      if (at.kind === "rows") this.rows(at.l); else this.columns(at.l, at.h);
      this.#choosing(at.kind, { l: at.l, h0: at.h });
    } else {
      const own = e.target.closest(".td").querySelector(".num");
      if (!own) this.#choose(at, null);  // a cell without a number: the first one that is chosen gets the keyboard
      else if (own !== e.target) { e.preventDefault(); own.focus(); }  // beside the number, in its cell
      this.#choosing("", at);
    }
  }

  // what the mouse is on: a place, the number of a row, or the head of a column. A nest's name opens it, and other buttons do what they say
  #asked(el) {
    const head = el.closest(".th[data-h] > .hc"), number = el.closest(".row > .rn");
    if (el.closest("button:not(.many), a, select, textarea, .rh")) return null;
    if (head) {
      const l = Number(head.parentElement.dataset.h);
      return this.lines[l] ? { kind: "columns", l, h: [...head.parentElement.querySelectorAll(".hc")].indexOf(head) } : null;
    }
    if (number) {
      const l = this.first(Number(number.parentElement.dataset.term));
      return l < 0 ? null : { kind: "rows", l };
    }
    return this.placeOf(el);
  }

  // chooses on as the mouse goes on
  #choosing(kind, from) {
    let last = "";
    this.moved = false;
    this.follow((x, y) => {
      const to = this.#under(x, y);
      if (!to || last === `${to.l}|${to.h}`) return Boolean(last);
      if (!last && !kind && to.l === from.l && to.h >= from.h0 && to.h <= from.h1) return false;  // still on the number that it began at
      last = `${to.l}|${to.h}`;
      this.moved = true;
      if (kind === "rows") this.rows(from.l, this.#reach(from.l, to.l));
      else if (kind === "columns") this.columns(from.l, from.h0, to.h);
      else this.#extend(to.l, ...this.#span(this.#reach(from.l, to.l), to.h), "");
      return true;
    }, [kind !== "rows", kind !== "columns"]);
  }

  // what scrolls up and down: the table, or the page around one that shows whole
  scroller(sideways = 0) { return this.root.scrollHeight > this.root.clientHeight + 1 || sideways ? this.root : this.root.closest(".page") || this.root; }
  // Calls step(x, y) as the mouse moves with its button down, or a finger. Once that is true it also scrolls at the edges, ways:
  // whether sideways, and whether up and down. done(letGo): at the end, false when the browser broke it off
  follow(step, ways, done = () => {}) {
    this.stop();
    let [x, y, frame, on] = [0, 0, 0, false];
    const scroll = () => {
      const see = this.sight, by = (at, low, high) => at < low + EDGE ? at - low - EDGE : at > high - EDGE ? at - high + EDGE : 0;
      const [dx, dy] = [ways[0] ? by(x, see.left, see.right) : 0, ways[1] ? by(y, see.top, see.bottom) : 0];
      frame = dx || dy ? requestAnimationFrame(scroll) : 0;
      if (!frame) return;
      this.scroller(dx).scrollBy(dx / 3, dy / 3);
      step(x, y);
    };
    const move = (e) => {
      if (!e.buttons) { this.stop(); return; }
      [x, y] = [e.clientX, e.clientY];
      on = step(x, y);
      if (on && !frame) scroll();
    };
    // a finger that taps lifts before the page hears of a mouse, so it is the next touch that ends this: it swipes the table
    const up = (e) => { if (on) step(e.clientX, e.clientY); this.stop(true); };  // an edit's answer may have put another row under it
    const events = [["pointermove", move], ["pointerup", up], ["pointercancel", () => this.stop()], ["pointerdown", () => this.stop()]];
    for (const [name, does] of events) addEventListener(name, does, true);
    this.#drag = (letGo) => { for (const [name, does] of events) removeEventListener(name, does, true); cancelAnimationFrame(frame); done(letGo); };
  }
  stop(letGo = false) {  // whether there was something to end
    const drag = this.#drag;
    this.#drag = null;
    if (drag) drag(letGo);
    return Boolean(drag);
  }
  grip(e) { e.preventDefault(); if (this.a) this.#choosing("", this.a); }  // a finger drags the corner of what is chosen

  // ---------------------------------------------------------------- the keyboard
  focused(el) {
    if (el !== this.own) Object.assign(this, { own: el, touched: el.getBoundingClientRect().top });
    if (this.#holds) return;
    this.typed = null;
    this.#choose(this.placeOf(el), null);
  }
  left(el) { if (el === this.own) { this.own = null; this.pads(); } }
  typing(text, num) {
    this.#num = text === null ? null : num;
    if (text !== this.typed) { this.typed = text; this.hears(); }
  }
  // for a box that was drawn just now: the one before it for the same cells, if that went away while somebody typed in it
  goesOn(cells, box) {
    const was = this.#num;
    if (!was || was.box.isConnected || boxOf(was.cells) !== boxOf(cells)) return null;
    this.#num = { ...was, box };
    this.#heirs.set(was.box, box);
    return was;
  }
  // whether the keyboard is still there, and not where somebody took it since
  stays(at) { return [at, this.#heirs.get(at), document.body].includes(document.activeElement); }
  ends() { if (this.#num) this.#num.save(); }  // the table goes away, as when one goes back to the page before

  // What a key does here; false for one that the number answers itself. num: {typed, whole, drop} of the number that has the keyboard:
  // what is typed in it, whether all of its text is marked, and what takes back the typing; null where the table itself has it
  key(e, num) {
    const { a } = this, mod = e.ctrlKey || e.metaKey, name = keyOf(e);
    if (!a || e.altKey || e.isComposing) return false;
    const yes = (does) => { e.preventDefault(); does(); return true; };
    const typed = num ? num.typed : null;
    if (typed !== null) {
      if (name === "Enter" && this.on && (mod || timesIn(typed))) return yes(() => { num.drop(); this.type(typed); });
      return name === "Escape" && this.on ? yes(num.drop) : false;
    }
    const way = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] }[name];
    if (way && e.shiftKey) return yes(() => this.#further(...way, mod));
    if (way && way[1] && !mod && (!num || num.whole)) return yes(() => this.beside(way[1]));
    if (name === " " && (mod || e.shiftKey)) return yes(() => mod ? this.columns(a.l, a.h0, a.h1) : this.rows(a.l));
    if (mod && !e.shiftKey && name === "a") return yes(() => this.all());
    if (!this.on) return false;
    if (name === "Escape") return yes(() => this.alone());
    if (name === "Delete" || name === "Backspace") return yes(() => this.blank());
    if (mod && !e.shiftKey && (name === "d" || name === "r")) return yes(() => this.fill(name === "d" ? "down" : "right"));
    return false;
  }

  #further(down, right, far) {
    const from = this.b || this.a, end = this.lines[this.a.l].heads.length - 1, whole = down && this.by === "rows";
    let { l, h0, h1 } = from;
    if (down) l = this.#reach(this.a.l, far ? down > 0 ? this.lines.length - 1 : 0 : Math.max(0, (whole ? this.#term(l)[down > 0 ? 1 : 0] : l) + down));
    else {
      const h = far ? right > 0 ? end : 0 : Math.min(end, Math.max(0, right > 0 ? h1 + 1 : h0 - 1));
      if (h >= h0 && h <= h1) return;
      [h0, h1] = this.#span(l, h);
    }
    if (l < 0) return;
    if (l === from.l && h0 === from.h0 && h1 === from.h1) return;
    if (whole) this.rows(this.a.l, l); else this.#extend(l, h0, h1, "");
    this.#show(l, right > 0 ? h1 : h0);
  }

  // the next number of the row gets the keyboard
  beside(step) {
    const now = document.activeElement, row = now && now.closest(".tr");
    if (!row) return;
    const all = [...row.querySelectorAll(".num, .many")], to = all[all.indexOf(now) + step];
    if (to) to.focus();
  }

  // ---------------------------------------------------------------- what is done with them
  // the numbers of the file that change: a cell -> {cell, value}. All of them are one edit, which can be taken back as one
  #write(plan, says = null) {
    const turn = this.#turn.then(async () => {
      const got = plan();
      if (got.no) { this.tell(got.no, true); return false; }
      const zeros = keepOne(got.to), to = new Map([...got.to].filter(([, { cell, value }]) => cell.text.trim() !== value));
      if (!to.size) { this.tell(got.none || "They are like that already.", false); return false; }
      const kept = [...new Set([...to.values()].map(({ l }) => this.lines[l] && this.lines[l].keep()).filter(Boolean))];
      if (kept.length && this.keep) this.keep(kept);
      this.busy++;
      this.hears();
      const within = this.root && this.root.contains(document.activeElement);
      const done = await this.edit("set_cells", { cells: [...to.values()].map(({ cell: c, value }) => ({ line: c.row.line, expect: c.row.key, column: c.column, was: c.text, value })) });
      await new Promise((go) => setTimeout(go));  // the table is drawn with them by then
      this.busy--;
      if (done && got.box && this.lines[got.box.l1]) this.#choose({ l: got.box.l0, h0: got.box.h0, h1: got.box.h0 }, { l: got.box.l1, h0: got.box.h1, h1: got.box.h1 });
      else if (done && says) this.alone();  // they went where their names stand
      if (done && zeros) this.tell(zeros === 1 ? "One is 0 and not blank: its row needs a number." : `${zeros} are 0 and not blank: their rows need a number.`, false);
      else if (done && says) this.tell(says(to.size), false); else this.hears();
      if (within && this.a && document.activeElement === document.body) this.keyboard();  // the box that had it was drawn again
      return Boolean(done);
    });
    this.#turn = turn.catch(() => {});
    return turn;
  }

  tell(text, bad) { this.told = { text, bad }; this.hears(); }

  // what a number becomes: {to} for #write. A blank has nothing to multiply or to add to, and is set as the others are
  plan(how, x, at) {
    const to = new Map();
    for (const [n, { cell, l }] of this.cells(at)) if (how === "=" || cell.value !== null && !Number.isNaN(cell.value)) to.set(n, { cell, l, value: x === "" ? "" : said(HOW[how].does(cell.value, x)) });
    return { to };
  }
  change(how, x) { const at = this.spot; return how === "down" || how === "right" ? this.fill(how) : this.#write(() => this.plan(how, x, at)); }
  blank() { this.change("=", ""); }
  fill(way) { const at = this.spot; return this.#write(() => fillOf(this.lines, at.box, way, (p) => this.#has(p, at))); }

  // what was typed in a number goes to all that are chosen: ×0.9 works on each of them
  type(text) {
    const times = timesIn(text), value = text.trim() && readNumber(text);
    if (times) this.change(...times);
    else if (value === null) this.tell(`“${text.trim()}” is not a number.`, true);
    else this.change("=", value === "" ? "" : Number(value));
  }

  get text() {  // what is copied: whole rows with their names and the heads
    const { box } = this;
    return textOf(this.lines, box, this.by === "rows");
  }
  async copy() {
    const many = this.cells().size;
    try {
      await navigator.clipboard.writeText(this.text);
      this.tell(`${plural(many, "number")} copied${this.by === "rows" ? ", with the names" : ""}.`, false);
    } catch { this.tell(`The browser did not allow it. Press ${CTRL}C.`, true); }
  }
  copied(e, cut) {
    if (!this.on || this.typed !== null) return;
    e.preventDefault();
    e.clipboardData.setData("text/plain", this.text);
    if (cut && !this.locked) this.blank();
    else this.tell(`${plural(this.cells().size, "number")} copied${this.by === "rows" ? ", with the names" : ""}.`, false);
  }
  pasted(e) {
    const text = e.clipboardData.getData("text/plain"), { a } = this;
    if (!a || this.typed !== null || this.locked || !text) return;
    const rows = rowsOf(text), alone = rows.length === 1 && rows[0].length === 1;
    if (alone && !this.on) return;  // it is typed in the number
    e.preventDefault();
    if (alone) { this.type(rows[0][0]); return; }
    const box = this.on ? this.box : { l0: a.l, l1: a.l, h0: a.h0, h1: a.h0 };
    this.#write(() => fit(rows, this.lines, box), (n) => `${plural(n, "number")} changed.`);
  }
}

// The range of a table of a model. edit: sends the numbers. showAll: shows the rows that are left out, null when all of them show.
// keep(names): the rows of these coefficients stay a number for each option, though all may be the same now
export function useRange({ model, edit, showAll = null, keep = null, locked = false }) {
  const range = useState(() => new Range())[0];
  Object.assign(range, { model, edit, showAll, keep, locked });
  range.begin();
  useLayoutEffect(() => range.drawn());
  useLayoutEffect(() => () => range.ends(), []);
  return range;
}

// what the element that scrolls needs, so that its numbers can be chosen
export const ranged = (range) => ({
  ref: (el) => { range.root = el; },
  onMouseDownCapture: (e) => range.pressed(e),
  onMouseDown: (e) => range.down(e),
  onClick: (e) => { if (!range.moved && !e.target.closest(".td, .rn, .hc")) range.alone(); },
  onDragStart: (e) => { if (e.target.closest(".num")) e.preventDefault(); },  // the text of a number is not carried to another one
  onKeyDown: (e) => { if (!e.defaultPrevented && !e.target.closest("input, textarea, select")) range.key(e, null); },
  onCopy: (e) => range.copied(e, false),
  onCut: (e) => range.copied(e, true),
  onPaste: (e) => { if (e.target.closest(".num") || !e.target.closest("input, textarea")) range.pasted(e); },
});

export const Grip = ({ range }) => touch.matches ? html`<span class="rgrip" hidden onPointerDown=${(e) => range.grip(e)}></span>` : null;

// The bar under the table while several numbers are chosen: how many, from what to what, and what can be done with them. rows(): what
// can be done with whole ones
export function RangeBar({ range, rows = null }) {
  const [, draw] = useState(0);
  const [how, setHow] = useState("×");
  const [by, setBy] = useState("");
  const box = useRef(null);
  useEffect(() => { range.bars = () => draw((n) => n + 1); return () => { range.bars = () => {}; }; }, []);
  if (!range.on && !range.told) return null;
  const { told, typed, busy, locked } = range, cells = [...range.cells().values()].map((c) => c.cell);
  const numbers = cells.filter((c) => c.value !== null && !Number.isNaN(c.value)), blanks = cells.length - numbers.length;
  const span = (some) => { const lo = Math.min(...some), hi = Math.max(...some); return fmt(lo) === fmt(hi) ? fmt(lo) : `${fmt(lo)} to ${fmt(hi)}`; };
  const x = by.trim() ? readNumber(by) : null, fills = how === "down" || how === "right";
  const plan = !range.on ? null : fills || x === null || how === "÷" && !Number(x) ? null : range.plan(how, Number(x)), gives = plan && [...plan.to.values()].map((c) => Number(c.value));
  const ready = !busy && (fills || gives && gives.length > 0);
  const count = [numbers.length || !blanks ? plural(numbers.length, "number") : "", blanks ? plural(blanks, "blank") : ""].filter(Boolean).join(" and ");
  const back = () => range.root && (range.root.querySelector(".num:focus") || range.keyboard());
  const go = async () => { if (!ready) return; back(); if (await range.change(how, Number(x))) setBy(""); };  // and Ctrl+Z is theirs again
  return html`<div class="rbar" role="group" aria-label="The numbers that are chosen" onKeyDown=${(e) => { if (e.key === "Escape") { e.preventDefault(); back(); } }}>
    ${range.on ? html`<span><b role="status">${count}</b>${numbers.length ? html`<span class="mut">, ${span(numbers.map((c) => c.value))}</span>` : null}</span>` : null}
    ${told ? html`<span class=${told.bad ? "warn" : "mut"} role=${told.bad ? "alert" : "status"}>${told.text}</span>` : null}
    ${range.on && typed !== null ? html`<span class="mut">${timesIn(typed) ? `Enter changes all ${numbers.length}` : `Enter changes this one, ${CTRL}Enter all ${cells.length}`}</span>` :
      range.on && !locked && cells.length ? html`<span class="rdo"><select aria-label="What to do with them" value=${how} onChange=${(e) => setHow(e.target.value)}>${Object.entries(HOW).map(([k, { says }]) => html`<option value=${k}>${says}</option>`)}</select>
        ${fills ? null : html`<input ref=${box} class="by" inputmode="text" aria-label=${HOW[how].says} placeholder=${HOW[how].like} value=${by} onInput=${(e) => setBy(e.target.value)} onKeyDown=${(e) => { if (e.key === "Enter") { e.preventDefault(); go(); } }} />`}
        ${gives && gives.length && how !== "=" ? html`<span class="mut gives">gives ${span(gives)}</span>` : null}
        <button class="btn strong" disabled=${!ready} onClick=${go}>${busy ? "Saving…" : fills ? HOW[how].says : `Change ${(how === "=" ? cells : numbers).length === 1 ? "it" : `all ${(how === "=" ? cells : numbers).length || ""}`}`}</button></span>` : null}
    <span class="right row-gap">${rows && range.on && range.by === "rows" && typed === null && !locked ? rows() : null}${range.on ? html`<button class="link" title=${`${CTRL}C, then paste in a spreadsheet`} onClick=${() => range.copy()}>Copy</button>` : null}
      <button class="link" aria-label="Choose nothing" title="Escape" onClick=${() => { range.told = null; if (range.on) range.alone(); else range.hears(); }}>Close</button></span></div>`;
}
