// The box that a formula is written in: its names as pills with the caret among them, and by the caret the list of what can come
// next. What a key does to the formula is in caret.js, and what the list has in suggest.js. edit-terms.js puts the rest around it: the
// plain name, the line that says what is wrong, and Save.
import { html, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import * as caret from "./caret.js";
import { fmt, keyOf, plural, tint } from "./common.js";
import { GLYPH, Icon, piece, Pill, shown } from "./formula-pills.js";
import { readBy, suggest } from "./suggest.js";
import { callAround, join, noteIn } from "./syntax.js";
import { COEF } from "./formula-names.js";

const SPACE = 8;  // px that the list keeps from the edges of the window

// ed: the formula and its caret (caret.js), which put(ed) changes. parts: what the list has. bad: which pieces are wrong (-1:
// what is typed now). docked: the list stands under the box, and does not float. done(how, force): "enter" or "tab"; force: whatever is wrong with it.
// remark(words, typed): a comment that was pasted, or that is typed on in the box of the name. numbersOf(name): the numbers of a coefficient, by the heads of the table.
// children: what stands under the formula
export function FormulaBox({ names, ed, put, parts, view, term, bad, hint, docked, done, cancel, remark, numbersOf, children }) {
  const [sel, setSel] = useState(null);  // which of the list the person moved to; null for none
  const [shut, setShut] = useState(false), [here, setHere] = useState(false);
  const box = useRef(null), input = useRef(null), past = useRef([]);
  const items = parts.flatMap((p) => p.items), typed = ed.fresh ? "" : ed.draft.trim();
  const is = (x) => ed.fresh && x.insert === (ed.fresh.k === "coef" ? `p.${ed.fresh.name}` : ed.fresh.t);  // the piece that is opened
  const first = ed.fresh ? items.findIndex(is) : !typed ? -1 : /^[-\d.]/.test(typed) ? items.findIndex((x) => x.insert === typed) : items.length ? 0 : -1;
  const at = sel === null ? first : Math.min(sel, items.length - 1), only = items.length === 1 && items[0].insert === typed;  // there is nothing to choose
  const open = (here || docked) && !shut && items.length > 0 && !only;
  const all = [...ed.left, ...ed.right];

  const go = (next, moves = false) => {
    setSel(null);
    setShut(false);
    if (next === ed) return;
    if (!moves) past.current = [...past.current.slice(-80), ed];
    put(next);
  };
  const back = () => input.current && input.current.focus({ preventScroll: true });
  const take = (x) => { go(caret.accept(names, ed, x)); back(); };
  useLayoutEffect(() => {  // the keyboard stays with the caret; a piece that was opened is chosen whole
    const el = input.current;
    back();
    if (ed.fresh) el.select(); else el.setSelectionRange(el.value.length, el.value.length);
    el.parentNode.scrollIntoView({ block: "nearest" });
  }, [ed.fresh, ed.fresh && ed.draft, ed.left.length, ed.right.length, view]);

  const more = (words) => suggest(names, { ...ed, draft: words, fresh: null }, { term }).some((p) => p.items.length);
  const write = (e) => {
    const { value } = e.target;
    if (e.isComposing) { put({ ...ed, draft: value, fresh: null, all: false }); return; }  // the letters are not final yet
    if (/#/.test(value) && !/^['"]/.test(value)) { go(caret.type(names, ed, value.replace(/#.*/, ""), more)); remark(noteIn(value), true); return; }
    go(caret.type(names, ed, value, more));
  };
  const key = (e) => {
    const el = input.current, start = !el.selectionStart && !el.selectionEnd, end = el.selectionStart === el.value.length, ctrl = e.ctrlKey || e.metaKey;
    const stop = (does) => { e.preventDefault(); e.stopPropagation(); does(); };
    if (e.isComposing) return null;
    if (ctrl && keyOf(e) === "a") return stop(() => go(caret.chooseAll(names, ed), true));
    if (ctrl && keyOf(e) === "z") return stop(() => { const old = past.current.pop(); if (old) go(old, true); });
    if (ctrl && e.code === "Space") return stop(() => { setShut(false); setSel(0); });
    if (ctrl && e.key === "Enter") return stop(() => done("enter", true));
    if (open && e.key === "ArrowDown") return stop(() => setSel((at + 1) % items.length));
    if (open && e.key === "ArrowUp") return stop(() => setSel(at <= 0 ? items.length - 1 : at - 1));
    if (e.key === "Enter" || e.key === "Tab" && !e.shiftKey) {
      const x = open && items[at], same = x && sel === null && (ed.fresh || [typed, names.canonical(typed)].includes(x.insert));  // it stands there already
      if (x && !same) return stop(() => take(x));
      return stop(() => done(e.key === "Tab" ? "tab" : "enter"));
    }
    if (e.key === "Escape") return stop(() => { if (open && !docked && (typed || sel !== null)) { setShut(true); setSel(null); } else cancel(); });
    if (e.key === "Backspace" && (ed.all || start && !ed.draft)) return stop(() => go(caret.back(names, ed)));
    if (e.key === "Delete" && (ed.all || !ed.draft && ed.right.length)) return stop(() => go(caret.cutNext(ed)));
    if (e.key === "Home" || ctrl && e.key === "ArrowLeft") return stop(() => go(caret.goEnds(names, ed, false), true));
    if (e.key === "End" || ctrl && e.key === "ArrowRight") return stop(() => go(caret.goEnds(names, ed, true), true));
    if (e.key === "ArrowLeft" && (start || ed.fresh)) return stop(() => go(caret.goLeft(names, ed), true));
    if (e.key === "ArrowRight" && (end || ed.fresh)) return stop(() => go(caret.goRight(names, ed), true));
    return null;
  };
  const press = (e) => {  // a click on a sign puts the caret beside it, one on a name opens it
    if (e.target === input.current) return;
    e.preventDefault();
    const it = e.target.closest("[data-at]"), i = it && Number(it.dataset.at), moved = i !== null && i >= ed.left.length && ed.draft.trim() ? 1 : 0;
    if (i === null) go(caret.goEnds(names, ed, true), true);
    else if (["op", "word"].includes(all[i].k)) { const r = it.getBoundingClientRect(); go(caret.goTo(names, ed, i + moved + (e.clientX > r.left + r.width / 2 ? 1 : 0)), true); }
    else go(caret.openAt(names, ed, i + moved), true);
    back();
  };
  const text = () => join(caret.whole(names, ed));
  const copy = (e, cut) => {
    if (!ed.all && input.current.selectionStart !== input.current.selectionEnd) return;  // some letters of the draft
    e.preventDefault();
    e.clipboardData.setData("text/plain", text());
    if (cut) go({ ...caret.begin("") });
  };
  const paste = (e) => {
    const raw = e.clipboardData.getData("text/plain"), words = noteIn(raw);
    if (words) remark(words);
    // a line of the file: without its dash, its comment and the quotes around it
    const line = raw.replace(/'[^']*'|"[^"]*"|(?:^|\s)#.*/gm, (x) => /^['"]/.test(x) ? x : "").replace(/^\s*-\s+(>-\s)?/, "").replace(/\s+/g, " ").trim().replace(/^(["'])((?:(?!\1).)*[^\w.](?:(?!\1).)*)\1$/, "$2");
    if (!words && /^[\w.]*$/.test(line)) return;  // a word is typed
    e.preventDefault();
    if (line) go(caret.paste(names, ed, line));
  };

  const draw = (t, i) => {
    const x = shown(names, all, i, view, (j) => names.piece(all, j));
    return piece(x, i, `${view === "names" ? "mono" : ""}${bad.has(i) ? " bad" : ""}${ed.all ? " chosen" : ""}${t.k === "coef" && !names.has(t.name) ? " fresh" : ""}`);
  };
  const look = lookOf(names, ed), placeholder = all.length ? "" : hint;
  const id = (i) => `wopt${i}`;
  return html`<div class="wbox" ref=${box} role="group" aria-label="Formula">
    <div class="fline" onMouseDown=${press}>${ed.left.map(draw)}
      <span class=${`wdraft${ed.draft ? " some" : ""}${bad.has(-1) ? " bad" : ""}${look ? ` w-${look.tint}` : ""}`} data-v=${ed.draft || placeholder}>
        <input ref=${input} value=${ed.draft} placeholder=${placeholder} aria-label="Formula" role="combobox" aria-autocomplete="list" aria-expanded=${open ? "true" : "false"} aria-controls="wopts" aria-activedescendant=${open && at >= 0 ? id(at) : undefined} aria-describedby="wtext"
          enterkeyhint="done" onInput=${write} onCompositionEnd=${(e) => go(caret.type(names, ed, e.target.value, more))} onKeyDown=${key} onFocus=${() => setHere(true)} onBlur=${() => setHere(false)}
          onCopy=${(e) => copy(e)} onCut=${(e) => copy(e, true)} onPaste=${paste} /></span>
      ${ed.right.map((t, i) => draw(t, ed.left.length + i))}</div>
    <span class="unseen" id="wtext">${all.length || ed.fresh ? text() : ""}</span>
    ${children}
    ${docked ? html`<${Keys} names=${names} ed=${ed} go=${go} more=${more} back=${back} />` : null}
    ${open ? html`<${List} ...${{ names, ed, parts, items, at, view, term, docked, take, id, numbersOf, see: setSel, by: input }} />` : null}
  </div>`;
}

// what is typed has the colour of the place that it begins with
function lookOf(names, ed) {
  const typed = ed.draft.trim(), head = typed.includes(".") ? typed.slice(0, typed.indexOf(".")) : "";
  if (head === "p") return names.section === "terms" ? COEF : null;
  if (head === "c") return names.whose.constants || null;
  const place = head && !/^\d/.test(head) && names.place(head), x = ed.fresh && ed.fresh.k === "name" && names.at(ed.fresh.t);
  return place ? names.whose[place.table] || null : x ? x.look : null;
}

// ------------------------------------------------------------------ the list
const Marked = ({ text, at }) => at && at.length ? [...text].map((c, i) => at.includes(i) ? html`<b>${c}</b>` : c) : text;
const DOTS = { function: "ƒ", value: "=" };

function List({ names, ed, parts, items, at, view, term, docked, take, id, numbersOf, see, by }) {
  const own = useRef(null), under = useRef(true), [spot, setSpot] = useState(null);
  useLayoutEffect(() => { if (!docked && own.current.showPopover) own.current.showPopover(); }, []);  // over all else on the page
  useLayoutEffect(() => {  // under the caret, or over the box when there is little room below. It stays on its side
    if (docked) return undefined;
    const find = () => {
      if (!by.current) return;
      const seen = window.visualViewport, foot = seen ? seen.offsetTop + seen.height : innerHeight, wide = innerWidth > 700 ? 640 : 380;
      const { top, bottom } = by.current.closest(".wr").getBoundingClientRect(), { left } = by.current.getBoundingClientRect();
      const below = foot - bottom - 2 * SPACE, above = top - 2 * SPACE;
      under.current = below >= (under.current ? 190 : 320) || below >= above;
      setSpot(`left: ${Math.max(SPACE, Math.min(left - 34, innerWidth - Math.min(wide, innerWidth) - SPACE))}px; ${under.current ? `top: ${bottom + 6}px` : `bottom: ${innerHeight - top + 6}px`}; --tall: ${Math.max(120, Math.min(320, under.current ? below : above))}px`);
    };
    find();
    for (const what of ["scroll", "resize"]) addEventListener(what, find, true);
    if (window.visualViewport) visualViewport.addEventListener("resize", find);
    return () => {
      for (const what of ["scroll", "resize"]) removeEventListener(what, find, true);
      if (window.visualViewport) visualViewport.removeEventListener("resize", find);
    };
  }, [ed, docked]);
  const call = callAround([...ed.left, { k: "name", t: "" }], ed.left.length), fn = call && names.functions.get(call.name);
  const told = items[at] && (items[at].entry || ["number", "function", "place"].includes(items[at].kind)) ? items[at] : null, of = parts.map((p) => p.of).find(Boolean);
  let n = 0;
  return html`<div class=${`wlist${docked ? " docked" : ""}`} ref=${own} popover=${docked ? undefined : "manual"} style=${docked ? "" : spot || "visibility: hidden"} onMouseDown=${(e) => e.preventDefault()}>
    <div class="wopts" id="wopts" role="listbox" aria-label="What can come next">
      ${fn ? html`<p class="wsign" role="presentation"><b>${fn.name}</b>(${argsOf(fn).map((a, i) => html`${i ? ", " : ""}<span class=${i === call.arg ? "now" : ""}>${a}</span>`)})</p>` : null}
      ${parts.map((p) => html`<div class=${`wpart${p.small ? " few" : ""}`} role="group" aria-label=${p.title}><p aria-hidden="true">${p.title}</p>
        <div>${p.items.map((x) => { const i = n++; return html`<${Option} key=${`${x.kind}${x.insert}${x.says || ""}`} ...${{ x, view, numbersOf }} few=${p.small} id=${id(i)} on=${i === at} take=${take} see=${() => { if (i !== at) see(i); }} />`; })}</div></div>`)}</div>
    ${docked || innerWidth <= 700 ? null : told ? html`<${About} x=${told} ...${{ names, term, numbersOf }} />` : of ? html`<${About} x=${{ entry: of }} names=${names} />` : null}
  </div>`;
}
const argsOf = (fn) => fn.sign.replace(/^[^(]*\(|\)$/g, "").split(/,\s*/);

function Option({ x, id, on, take, see, view, few, numbersOf }) {
  const own = useRef(null), hit = x.hit || {};
  useLayoutEffect(() => { if (on) own.current.scrollIntoView({ block: "nearest" }); }, [on]);
  const filed = view === "names" && ["name", "number", "constant"].includes(x.kind);  // its name in the file comes first
  const word = few && x.kind === "sign" ? GLYPH[x.label] || x.label : html`<${Marked} text=${filed ? x.code : x.label} at=${filed ? hit.code : hit.label} />`;
  const then = ["place", "sign"].includes(x.kind) || x.kind === "number" ? x.says : filed ? x.label : x.code !== x.label ? html`<span class="mono"><${Marked} text=${x.code} at=${hit.code} /></span>` : x.says;
  const look = x.look && x.look.icon;
  return html`<div id=${id} ref=${own} class=${`wopt${on ? " on" : ""}`} role="option" aria-selected=${on ? "true" : "false"} title=${few ? x.says : undefined}
    onMouseDown=${(e) => { e.preventDefault(); take(x); }} onMouseMove=${see}>
    ${look ? html`<span class=${`wdot w-${x.look.tint}`}><${Icon} is=${x.look.icon} /></span>` : few ? null : html`<span class="wdot">${DOTS[x.kind] || ""}</span>`}
    <span class=${`wword${filed || x.kind === "place" ? " mono" : ""}`}>${word}</span>
    ${few && x.kind === "sign" ? null : html`<span class="wmore">${then}</span>`}
    ${x.kind === "number" && !x.fresh && numbersOf ? html`<${Cells} of=${numbersOf(x.code)} />` : x.kind === "constant" ? html`<span class="wmore end">${x.entry && x.entry.value}</span>` : null}</div>`;
}

// the numbers of a coefficient in a line of the list: a coloured cell for each head of the table, or what they are when there are too few or too many for that
function Cells({ of }) {
  const { heads, scale } = of, some = heads.filter((h) => h.low !== null);
  if (!some.length) return null;
  const low = Math.min(...some.map((h) => h.low)), high = Math.max(...some.map((h) => h.high));
  if (heads.length < 2 || heads.length > 12) return html`<span class="wmore end">${range(low, high)}</span>`;
  return html`<span class="wcells" title=${heads.map((h) => `${h.name} ${h.low === null ? "none" : range(h.low, h.high)}`).join(", ")}>${heads.map((h) => html`<i style=${`background: ${h.low === null ? "transparent" : tint((h.low + h.high) / 2, scale)}`}></i>`)}</span>`;
}
const range = (low, high) => low === high ? fmt(low) : `${fmt(low, 2)} to ${fmt(high, 2)}`;

// Beside the list: what the chosen one is
function About({ x, names, term, numbersOf }) {
  const e = x.entry;
  if (x.kind === "number") {
    const { heads } = x.fresh ? { heads: [] } : numbersOf(x.code), some = heads.filter((h) => h.low !== null);
    return html`<div class="wabout"><p><${Pill} look=${COEF}>${x.label}<//></p>
      ${x.fresh ? html`<p>${first(x.says.replace(/^new, /, ""))}. ${x.coef.key.length ? "All start at 0, so nothing changes until you give it values" : "It starts at 0, so nothing changes until you give it a value"}.</p>` :
        html`${some.length ? html`<div class="wvals">${some.slice(0, 12).map((h) => html`<span>${h.name || "Its coefficient"}</span><b>${range(h.low, h.high)}</b>`)}</div>` : null}<p class="mut">${readBy(x.coef, term)}</p>`}
      <p class="mono mut">${x.piece.t}</p></div>`;
  }
  if (x.kind === "function") return html`<div class="wabout"><p class="mono">${x.code}</p><p>${sentence(x.says)}</p></div>`;
  if (x.kind === "place") return html`<div class="wabout"><p><${Pill} look=${x.look}>${x.label}<//></p><p>${sentence(x.says)}</p><p class="mut">${plural(x.count, "name")} to choose from.</p></div>`;
  const codes = Object.entries(e.codes);
  return html`<div class="wabout"><p><${Pill} look=${e.look}>${e.word}<//></p>
    ${e.says ? html`<p>${sentence(e.says)}</p>` : null}${e.value !== undefined && e.value !== null ? html`<p>Now ${String(e.value)}.</p>` : null}${e.unit ? html`<p class="mut">In ${e.unit}.</p>` : null}
    ${codes.length ? html`<div class="wcodes">${codes.slice(0, 9).map(([k, says]) => html`<b>${k}</b><span>${says}</span>`)}${codes.length > 9 ? html`<b></b><span class="mut">and ${codes.length - 9} more</span>` : null}</div>` : null}
    ${e.made ? html`<p class="mut">Worked out as <span class="mono">${e.made}</span></p>` : null}<p class="mono mut">${e.name}</p></div>`;
}
const first = (s) => s[0].toUpperCase() + s.slice(1);
const sentence = (s) => `${first(s)}${/[.!?]$/.test(s) ? "" : "."}`;

// on a phone: what is slow to reach on its keyboard
function Keys({ names, ed, go, more, back }) {
  const near = names.places.filter((p) => p.near && p.typed.length && p.name).slice(0, 3).map((p) => [`${p.typed[0]}.`, `${p.typed[0]}.`]);
  // a time of day or an end of the way is one value: there is no sign to type
  const signs = names.section === "period" || names.section === "end" ? [] : [["×", "*"], ["=", "=="], [">", ">"], ["<", "<"], ["(", "("], [")", ")"], ["+", "+"], ["−", "-"], ["and", "and "]];
  const keys = [...(names.section === "terms" ? [["p.", "p."]] : []), ...(names.section === "period" ? [] : near), ...signs];
  const press = (does) => (e) => { e.preventDefault(); does(); back(); };
  const type = (s) => go(caret.type(names, ed, ed.fresh ? s : ed.draft + s, more));
  const erase = () => go(ed.fresh ? { ...ed, draft: "", fresh: null } : ed.draft ? { ...ed, draft: ed.draft.slice(0, -1) } : caret.back(names, ed));
  if (names.section === "period") return null;  // it is chosen from the list
  return html`<div class="wkeys">${keys.map(([l, s]) => html`<button type="button" tabindex="-1" onMouseDown=${press(() => type(s))}>${l}</button>`)}<button type="button" tabindex="-1" aria-label="Delete" onMouseDown=${press(erase)}>⌫</button></div>`;
}
