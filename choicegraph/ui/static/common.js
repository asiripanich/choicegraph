// What every screen uses: the calls to the server, the text that is being written, a box to write in, what the page
// remembers of a step, and how a number shows.
import { createContext, html, useContext, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";

const ASKED = new URLSearchParams(location.search), TOKEN = ASKED.get("token") || "", PROJECT = ASKED.get("project");
// the first page, which opens and makes projects; none where the app has no server
export const OTHERS = TOKEN ? `/?token=${encodeURIComponent(TOKEN)}&start=1` : "";

// whether the server has gone: nothing can be saved, so the cells are read only
export const Stopped = createContext(false);
export const GONE = "The app has stopped, so nothing can be saved from this page. Start choicegraph ui again and open the address it prints. What you saved before is in the project's files.";
const gone = () => Object.assign(new Error(GONE), { stopped: true });

// An answer that comes while a button is held down waits until it is let go: it may move what is under the pointer, and a click that ends
// on something else than it began on is none. Not for longer than a second: a drag goes on for as long as it likes.
let held = null;
addEventListener("pointerdown", () => {
  let go;
  const mine = held = Object.assign(new Promise((ready) => { go = ready; }), { end: () => { go(); if (held === mine) held = null; } });
  setTimeout(mine.end, 1000);
}, true);
for (const up of ["pointerup", "pointercancel"]) addEventListener(up, () => { if (held) setTimeout(held.end); }, true);  // after the click that it makes

// more: for fetch itself, such as keepalive
export async function api(path, body, more = {}) {
  const init = { ...more, headers: { "X-Token": TOKEN } };
  if (PROJECT) init.headers["X-Project"] = encodeURIComponent(PROJECT);
  if (body !== undefined) {
    init.method = "POST";
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  const res = await fetch(`/api/${path}`, init).catch(() => { throw gone(); });
  if (res.status === 403) throw gone();  // started again at the same address: that one wants its own token
  const out = await res.json();
  await held;
  if (!res.ok) throw new Error(out.error || res.statusText);
  return out;
}

// what is being written and not saved yet: leaving it asks first, unless it can be saved on the way
const draft = { text: null, what: "", save: null };
// a cell saves as it is left, so a number that is half typed would be saved too: field is the one with the keyboard, was: what it held then
let field = null, was = "";
const FIELDS = "textarea, input:not([type=search], [type=checkbox], [type=radio], [type=range], [type=button], [type=file])";
addEventListener("focusin", ({ target }) => { field = target.matches(FIELDS) ? target : null; was = field ? field.value : ""; });
addEventListener("change", ({ target }) => { if (target === field) was = field.value; });
export const writes = () => draft.text !== null || field !== null && field === document.activeElement && field.value !== was;
export function leave() {
  if (draft.text !== null && !(draft.save && draft.save()) && !confirm(`The ${draft.what} you are writing is not saved. Leave it?`)) return false;
  draft.text = null;
  return true;
}
addEventListener("beforeunload", (e) => { if (draft.text !== null) e.preventDefault(); });
// text: what is written, or null when it is nothing yet or as it was. save(): sends it, and says whether it is fit for that.
// Gives sent(edit), for a form that stays until its edit is answered: what is on its way to the file can be left, unless the answer is no
export function useDraft(text, what = "term", save = null) {
  const [sent, setSent] = useState(null);
  const open = text === sent ? null : text;
  useLayoutEffect(() => { Object.assign(draft, { text: open, what }); }, [open]);  // before the next click, however late the page is painted
  useLayoutEffect(() => { draft.save = save; });
  useLayoutEffect(() => () => { draft.text = draft.save = null; }, []);
  return async (edit) => { setSent(text); try { return await edit; } finally { setSent(null); } };
}

// What a control shows while its edit is on the way: [what is sent, or else `value`; send it]. save(v): resolves once the
// page has read the edit, or was told no
// how: what saves this one, where a part of the page has several ways to change the value
export function useSent(value, save) {
  const [sent, setSent] = useState(null);  // {v}; null: nothing is on its way
  const saves = useRef(0);
  const put = async (v, how = save) => {
    const mine = ++saves.current;
    setSent({ v });
    const out = await how(v);
    if (saves.current === mine) setSent(null);
    return out;
  };
  return [sent ? sent.v : value, put];
}

// A list to pick from, and a box to tick
export const Pick = ({ value, save, children, ...more }) => { const [now, put] = useSent(value, save); return html`<select value=${now} onChange=${(e) => put(e.target.value)} ...${more}>${children}</select>`; };
export const Tick = ({ value, save, ...more }) => { const [now, put] = useSent(value, save); return html`<input type="checkbox" checked=${now} onChange=${(e) => put(e.target.checked)} ...${more} />`; };

// A box of text: Enter, or leaving it, saves what is typed, and Escape drops it. As a number of the sheet (Num): what is typed
// stays there when an answer or another's edit of the file comes in. begins: told when the typing starts. number: how
// a number shows while the keyboard is elsewhere. A click on it takes the whole number, so that what is typed replaces it, and the next one
// puts the caret in it
export function Box({ value, save, begins, number, tag = "input", ...more }) {
  const [text, setText] = useState(null);  // what is typed and not confirmed yet; null when nothing is
  const [now, send] = useSent(value, save);
  const own = useRef(null);
  const locked = useContext(Stopped);
  const [inside, setInside] = useState(false);
  const press = (e) => {
    if (locked || document.activeElement === e.target) return;
    e.preventDefault();
    e.target.focus();
  };
  const enter = (e) => { if (locked) return; e.target.value = text === null ? now : text; setInside(true); e.target.select(); };
  const type = (e) => { if (text === null && begins) begins(); setText(e.target.value); };
  const put = () => {
    setText(null);
    setInside(false);
    if (text !== null && text.trim() !== now) send(text.trim());
  };
  return html`<${tag} ref=${own} readonly=${locked} value=${text !== null ? text : number && !inside ? number(now) : now} onInput=${type} onBlur=${put}
    onMouseDown=${number ? press : null} onFocus=${number ? enter : null}
    onKeyDown=${(e) => { if (e.key === "Enter") e.target.blur(); if (e.key === "Escape") { setText(null); requestAnimationFrame(() => own.current && own.current.blur()); } }} ...${more} />`;
}

// a box of several lines is as tall as its text, which a phone shows larger while it is typed in
export function useTall(box, text) {
  const fit = ({ target }) => {
    target.style.height = "auto";
    target.style.height = `${target.scrollHeight + target.offsetHeight - target.clientHeight}px`;
  };
  useLayoutEffect(() => { fit({ target: box.current }); }, [text]);
  useEffect(() => { for (const what of ["focus", "blur"]) box.current.addEventListener(what, fit); }, []);
}

// state that is still there when the page of the step is opened again: its tab, the row that is open, ...
export const kept = new Map();
export function useKept(key, start) {
  const [value, set] = useState(kept.has(key) ? kept.get(key) : start);
  return [value, (v) => { kept.set(key, v); set(v); }];
}

const phone = matchMedia("(max-width: 760px)");
export function usePhone() {
  const [is, set] = useState(phone.matches);
  useEffect(() => {
    const on = () => set(phone.matches);
    on();  // the window may have changed since this was drawn
    phone.addEventListener("change", on);
    return () => phone.removeEventListener("change", on);
  }, []);
  return is;
}

// closes a menu when Escape is pressed or something outside it is clicked: close(whether it was Escape)
export function useAway(box, close) {
  useEffect(() => {
    const away = (e) => { if (e.type === "keydown" ? e.key === "Escape" : box.current && !box.current.contains(e.target)) close(e.type === "keydown"); };
    addEventListener("pointerdown", away);
    addEventListener("keydown", away);
    return () => { removeEventListener("pointerdown", away); removeEventListener("keydown", away); };
  }, []);
}

// the bar that a list at the left is folded into on a phone (.folds in app.css): a tap opens the list in place of the page
export const Fold = ({ name, at, shown, show }) => html`<button class="fold" aria-expanded=${shown ? "true" : "false"} onClick=${() => show(!shown)}>
  <b>${shown ? "Close" : name}</b><span>${shown ? "" : at}</span></button>`;

// puts the keyboard on what find() gives, at once. Not when somebody is in a box by then, as after an answer that took a while: what
// is typed next would be lost
export const giveKeyboard = (find) => {
  if (document.activeElement && document.activeElement.matches("input:not([type=checkbox]):not([type=radio]), textarea")) return;
  const to = find();
  if (to) to.focus();
};
let taken = 0;  // how often somebody took the keyboard elsewhere. A press says so in every browser: in Safari a button that is pressed has no keyboard
addEventListener("pointerdown", () => { taken += 1; }, true);
addEventListener("keydown", (e) => { if (e.key === "Tab") taken += 1; }, true);
// the same once the page shows the last change, for what is not there yet. Not when somebody went elsewhere since: the form that a
// button is in may close as the keyboard leaves it, and the click is lost
export const focusOn = (find) => {
  const was = taken;
  requestAnimationFrame(() => { if (taken === was) giveKeyboard(find); });
};

// the box that has the keyboard when a form opens: ref=${useFirst()}
export function useFirst() {
  const box = useRef(null);
  useEffect(() => { if (box.current) box.current.focus(); }, []);
  return box;
}

// a number as the table shows it: three decimals, or two digits of a small one
export function fmt(v, digits = 3) {
  if (v === null || v === undefined || Number.isNaN(v)) return "";
  let d = digits;
  if (d === 3 && v && Math.abs(v) < 0.01) d = Math.min(8, 1 - Math.floor(Math.log10(Math.abs(v))));
  const said = String(Number(v.toFixed(d)) || 0);
  return said.length > 7 && digits === 3 ? short(v) : said;
}

// a number too long for its cell: fewer decimals, or a power of ten when it is tiny
const short = (v) => Math.abs(v) >= 1 ? String(Number(v.toFixed(Math.abs(v) >= 1000 ? 0 : 1))) : Math.abs(v) < 0.001 ? v.toExponential(1).replace(".0e", "e") : String(Number(v.toPrecision(2)));

export const percent = (v) => v ? `${(v * 100).toFixed(v < 0.0995 ? 1 : 0)}%` : "";

// the two colours of a table of numbers, a: how strong. A dark page needs them lighter
export const blue = (a) => `light-dark(rgba(30,99,214,${a}), rgba(90,150,255,${a * 1.25}))`;
const orange = (a) => `light-dark(rgba(226,98,20,${a}), rgba(240,130,50,${a * 1.25}))`;

// blue for a number that makes a choice more likely, orange for less; scale: the number that gets the full colour
export function tint(v, scale) {
  if (!v || Number.isNaN(v)) return "transparent";
  const a = (Math.sqrt(Math.min(Math.abs(v) / scale, 1)) * 0.42).toFixed(3);
  return v > 0 ? blue(a) : orange(a);
}

// The colour of a number as its term uses it (ui/coefficient_effect.py): turned round where the term takes it away, none where
// more or less likely has no meaning, and a pale one that says only which way when it multiplies an amount
export function shade(v, how, scale) {
  if (!v || !how.sign) return "transparent";
  return how.amounts.length ? v * how.sign > 0 ? blue(0.12) : orange(0.13) : tint(v * how.sign, scale);
}

// one cell over several columns of one width, each with its own colour
export const bands = (colours) => `linear-gradient(90deg, ${colours.map((c, i) => `${c} ${(100 * i / colours.length).toFixed(3)}% ${(100 * (i + 1) / colours.length).toFixed(3)}%`).join(", ")})`;

export function hourName(h) {
  const at = h % 24, minutes = Math.round(at % 1 * 60);
  if (minutes) return `${Math.floor(at) % 12 || 12}:${String(minutes).padStart(2, "0")}`;
  if (at === 12) return "noon";
  if (at === 0) return "midnight";
  return at < 12 ? `${at}${at === 5 ? " am" : ""}` : `${at - 12}${at === 13 ? " pm" : ""}`;
}

export const stageName = (s) => { const t = (s || "steps").replace(/_/g, " "); return t[0].toUpperCase() + t.slice(1); };
// an example of a name, in capitals where the model's own options are
export const inCase = (model, name) => model.options.length && model.options[0].code === model.options[0].code.toUpperCase() ? name.toUpperCase() : name;
export const labelOf = (id) => id.slice(id.indexOf(".") + 1);
const APPLE = /Mac|iPhone|iPad/.test(navigator.platform || "");  // how a key is written there
export const CTRL = APPLE ? "⌘" : "Ctrl+", SHIFT = APPLE ? "⇧" : "Shift+", ALT = APPLE ? "⌥" : "Alt+";
// the key that was pressed: "Enter", or what it writes, in small letters. With Ctrl or ⌘ it is the key of a Latin keyboard: Ctrl and
// the Z of a Thai one write ผ
export const keyOf = ({ key, code, ctrlKey, metaKey }) => key.length > 1 ? key : !(ctrlKey || metaKey) || key < "\u007f" ? key.toLowerCase() :
  /^Key[A-Z]$/.test(code) ? code[3].toLowerCase() : code === "Slash" ? "/" : key;
export const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
// words or pieces of the page as a sentence lists them: a, b and c
export const and = (its) => its.flatMap((x, k) => k ? [k === its.length - 1 ? " and " : ", ", x] : [x]);
// a long name may break after an underscore, a dot or a slash
export const soft = (s) => String(s).replace(/([_./])/g, "$1\u200b");
export const first = (s) => s ? s[0].toUpperCase() + s.slice(1) : s;

// what the server says, as a sentence; a name of a run or of a file at its start stays as it is
export const sentence = (text, names = []) => {
  const t = text.trim();
  const named = /^\S+[/._]\w/.test(t) || names.some((n) => t.startsWith(n) && !/\w/.test(t[n.length] || " "));
  return (named ? t : first(t)) + (/[.!?]$/.test(t) ? "" : ".");
};
// a sentence with its `commands` set as such
export const coded = (text) => text.split("`").map((part, i) => i % 2 ? html`<span class="mono">${part}</span>` : part);
// a text with these names in it set as such; `study: scenario` is one name too
const NAMES = /((?:[\w-]+(?:\.[\w-]+)*: )?[\w-]+(?:\.[\w-]+)*)/;
export const named = (text, names) => text.split(NAMES).map((part, i) => i % 2 && names.includes(part) ? html`<span class="mono">${part}</span>` : part);
// puts the keyboard on this, where the button that was pressed goes away
export const focusNow = (what) => { if (what) what.focus({ preventScroll: true }); };

// A button that saves the page of the tables (ui/saved_page.py) as a file, where the browser saves its downloads.
// says: what it is good for; said(text): shows what went wrong
export function SavePage({ says, said }) {
  const [state, setState] = useState("");  // "", busy, or done for a moment
  const save = async () => {
    setState("busy");
    try {
      const { name, text } = await api("page/tables");
      const link = Object.assign(document.createElement("a"), { href: URL.createObjectURL(new Blob([text], { type: "text/html" })), download: name });
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 60_000);  // Safari asks the person first, and reads it after that
      setState("done");
      setTimeout(() => setState(""), 3000);
    } catch (e) { setState(""); said(String(e.message || e)); }
  };
  return html`<button class="btn savepage" title=${says} disabled=${state === "busy"} onClick=${save}>${{ busy: "Saving…", done: "Saved" }[state] || "Save as a page"}</button>`;
}
