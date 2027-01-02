// The number keys of a phone, under the table while a number has the keyboard. A phone's own keys for numbers have no minus, and no
// way to the number beside or below. They write in the number as its own keys would, so everything else of it stays the same.
import { html, useEffect, useLayoutEffect, useState } from "./vendor/preact-htm.js";
import { fmt, plural } from "./common.js";
import { timesIn } from "./select-cells.js";

export const onPhone = matchMedia("(pointer: coarse) and (max-width: 760px)");
const DIGITS = "789⌫456±123×0.".split("");
const SAYS = { "⌫": "Delete", "±": "Change the sign", "×": "Multiply by", ".": "Point" };
const press = (key, more) => document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true, ...more }));

// turns: takes back the last edit of the page: {undo: whether there is one, turn}
export function Pad({ range, turns }) {
  const [, draw] = useState(0);
  useEffect(() => { range.pads = () => draw((n) => n + 1); return () => { range.pads = () => {}; }; }, []);
  const box = onPhone.matches && !range.locked ? range.box && range.own : null;  // the number that has the keyboard
  // the rest of the page makes room for the keys: the number stays where the finger has just touched it, or as near as can be
  useLayoutEffect(() => {
    if (!box) return;
    const { top, bottom } = range.sight, now = box.getBoundingClientRect();
    range.root.scrollTop += now.top - Math.max(top + 4, Math.min(range.touched, bottom - now.height - 4));
  }, [Boolean(box)]);
  if (!box) return null;
  const { on, typed, told } = range, cells = on ? [...range.cells().values()].map((c) => c.cell) : [];
  const some = cells.filter((c) => c.value !== null).map((c) => c.value), low = fmt(Math.min(...some)), high = fmt(Math.max(...some));
  const [name, ...where] = (box.getAttribute("aria-label") || "").split(", ");
  const write = (text, from = box.selectionStart, to = box.selectionEnd) => { box.setRangeText(text, from, to, "end"); box.dispatchEvent(new Event("input", { bubbles: true })); };
  const key = (k) => {
    const { value, selectionStart: from, selectionEnd: to } = box;
    if (k === "⌫") { if (on && typed === null) press("Delete"); else write("", from === to ? Math.max(0, from - 1) : from, to); }
    else if (k === "×") write("×", 0, typed === null ? value.length : /^×/.test(value) ? 1 : 0);
    else if (k === "±") { const at = /^×/.test(value) ? 1 : 0, minus = value[at] === "-"; write(minus ? "" : "-", at, at + minus); box.setSelectionRange(box.value.length, box.value.length); }
    else write(k);
  };
  const beside = () => { const all = [...range.root.querySelectorAll(".num")], to = all[all.indexOf(box) + 1]; if (to) { to.focus(); to.scrollIntoView({ block: "nearest", inline: "nearest" }); } };
  // the finger must not take the keyboard from the number
  return html`<div class="npad" role="group" aria-label="Number keys" onMouseDown=${(e) => e.preventDefault()}>
    <div class="nhead"><span class="nname">${told ? html`<span class=${told.bad ? "warn" : ""} role=${told.bad ? "alert" : "status"}>${told.text}</span>` : on ? html`<b>${plural(cells.length, "number")}</b> <span class="mut">${some.length ? low === high ? low : `${low} to ${high}` : "blank"}</span>` : html`<b>${name}</b> <span class="mut">${where.filter((w) => !/^(was|sets) /.test(w)).join(", ")}</span>`}</span>
      ${typed !== null ? html`<button class="link" onClick=${() => press("Escape")}>Cancel</button>` : turns && turns.undo ? html`<button class="link" onClick=${() => turns.turn(false)}>Undo</button>` : null}
      <button class="link" onClick=${() => { range.alone(); box.blur(); }}>Done</button></div>
    ${DIGITS.map((k) => html`<button class=${SAYS[k] && k !== "." ? "nk" : ""} aria-label=${SAYS[k] || k} onClick=${() => key(k)}>${k}</button>`)}
    ${on ? html`<button class="go all" disabled=${typed === null} onClick=${() => press("Enter", { ctrlKey: true })}>All ${timesIn(typed) ? some.length : cells.length}</button>` :
      html`<button class="go" aria-label="Next number" onClick=${beside}>→</button><button class="go" aria-label="Number below" onClick=${() => press("Enter")}>↓</button>`}</div>`;
}
