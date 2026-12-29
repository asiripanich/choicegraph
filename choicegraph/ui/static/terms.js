// Writing a term, or another formula of a spec: its plain name, the box with its names as pills (write.js) or the text of the
// file, a line that says what is wrong with it so far, and Save. Enter saves it, and so does going on to something else once it
// is whole, as with a number of the table; Escape drops it. On a phone it is a page of its own.
import { html, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "./vendor/preact-htm.js";
import * as caret from "./caret.js";
import { giveKeyboard, leave, useDraft, useTall } from "./common.js";
import { calledAs } from "./lines.js";
import { Icon } from "./pills.js";
import { faults, fresh, nameFor, suggest } from "./suggest.js";
import { join, noteIn, pieces, same } from "./syntax.js";
import { bare, COEF, Spec, useNames } from "./vocab.js";
import { FormulaBox } from "./write.js";

// new rows for a coefficient that a term names, whole from the start: of 0, one for each index that the other
// coefficients read by the same index have ("*", every index, when there is none), with a number for each option when
// the term reads it by alternative (p.x[..., alt])
export function newRows(model, name, text) {
  const inside = (word, from) => (from.match(new RegExp(`\\bp\\.${word}\\[([^\\]]*)\\]`)) || [])[1];
  const keys = (read) => read === undefined ? [] : read.split(",").map((k) => k.trim()).filter((k) => k !== "alt");
  const read = inside(name, text || "");
  const by = keys(read).join(",");
  const each = read !== undefined && read.split(",").some((k) => k.trim() === "alt");
  const columns = model.columns.filter((c) => c !== "value");
  const options = !each ? [] : columns.length ? columns : model.alternatives;
  const cells = options.length ? Object.fromEntries(options.map((c) => [c, "0"])) : { value: "0" };
  if (!by) return [{ name, ...cells }];
  const like = model.rows.find((r) => r.index && r.name !== name && model.terms.some((t) => keys(inside(r.name, t.text)).join(",") === by));
  const all = like ? model.rows.filter((r) => r.name === like.name).map((r) => r.index) : ["*"];
  return all.map((index) => ({ name, index, ...cells }));
}

// and those of a coefficient that begins with the numbers of another one, was
const rowsAs = (model, name, was) => model.rows.filter((r) => r.name === was).map((r) => ({ name, ...(r.index && { index: r.index }),
  ...Object.fromEntries(model.columns.filter((c) => r.values[c].trim()).map((c) => [c, r.values[c]])) }));

// the term in what is typed, without the comment that names it: a # at the start of a line or after a space, outside quotes
export function expression(text) {
  return text.replace(/'[^']*'|"[^"]*"|(^|\s)#.*/gm, (all, before) => before === undefined ? all : before);
}

// the term as the server gives it back (one_line): one space where it has several, or starts a new line; text in quotes keeps its own
export function oneLine(text) {
  return expression(text).replace(/('(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")|\s+/gs, (all, quoted) => quoted ? quoted.replace(/\s*\n\s*/g, " ") : " ").trim();
}

// The formula that is written now, of a table or of a list: [held, open(more), shut(held)]. held is {text: the formula as it was
// opened, null for a new one; name: its plain name then; at: the piece that was clicked}, and TermEditor keeps in it what is
// written, so this outlives the row that it is written in. Another one opens once this one is saved, or may be dropped. A new one that
// is a copy has what copyOf says (lines.js) in copy, with called: its name then, and label: that of the first one
export function useWriting() {
  const [held, setHeld] = useState(null), now = useRef(null);
  now.current = held;
  const shut = (it) => setHeld((h) => h === it ? null : h);
  const open = async (more) => {
    const last = now.current;
    if (last && last.leave && !await last.leave() && !leave()) return;
    setHeld({ text: null, name: "", at: null, ed: null, typed: null, here: -1, called: null, naming: false, saving: null, tried: false, ...more });
  };
  return [held, open, shut];
}

const phone = matchMedia("(max-width: 760px)");
function usePhone() {
  const [is, set] = useState(phone.matches);
  useEffect(() => {
    const on = () => set(phone.matches);
    phone.addEventListener("change", on);
    return () => phone.removeEventListener("change", on);
  }, []);
  return is;
}

// What the line under a formula says: {how: "wait" while more is to come, "no" for a fault, "new" for a number that is made, or
// "", says, icon, may: "yes", or "force" when only the person can know better, or "no"; mend: [in words, the pieces it makes]}.
// on: the piece that is typed now; parts: what fits it
function told(names, held, ps, on, parts, hint) {
  const { ed } = held, typed = ed ? ed.fresh ? "" : ed.draft.trim() : ps[on]?.k === "name" ? ps[on].t : "", items = parts.flatMap((p) => p.items);
  if (!ps.length) return { how: "wait", says: hint, may: "no" };
  const f = faults(names, ps)[0], here = f && !(ed && ed.fresh) && (f.at === on || !ed && f.stops && f.at >= ps.length - 1) || typed.endsWith(".");
  if (here && !held.tried && (!typed || !names.whole || items.length)) {
    if (!typed) return { how: "wait", may: "no", says: "What comes next? A name, a number or a bracket." };
    if (!ed) return { how: "wait", may: "force", says: items.length ? `It may be ${items.slice(0, 3).map((x) => x.insert).join(", ")}${items.length > 3 ? ", …" : ""}` : "Type on." };
    return { how: "wait", may: "no", says: typed.endsWith(".") ? "Choose one, or type on to narrow the list." : "Type on, or choose from the list." };
  }
  if (f) return { how: "no", says: `${f.says}.`, may: f.stops ? "no" : "force", mend: f.to && [`Did you mean ${ed ? f.label : f.to}?`, ps.flatMap((p, i) => i === f.at ? pieces(f.to) : [p])] };
  if (names.section !== "terms") return { how: "", may: "yes" };
  const [made, ...others] = fresh(names, ps), had = held.text === null || pieces(held.text).some((p) => p.k === "coef"), { copy } = held;
  if (made) {
    const all = [made, ...others].map((m) => m.name), were = all.map((name) => origin(copy, ps, name)), list = (some) => some.map((name, i) => html`${i ? ", " : ""}<b>${bare(name)}</b>`);
    const one = !others.length && !ps.find((p) => p.k === "coef" && p.name === made.name).key.length;  // one number, not one for each of something
    const start = !were.every(Boolean) ? "at 0" : one ? html`as ${list(were)} is` : all.length > 2 ? "as those that they are copied from" : html`as those of ${list(were)}`;
    return { how: "new", may: "yes", icon: COEF.icon, says: html`${list(all)} ${others.length ? "are" : "is"} new, and ${one ? "starts" : `${others.length ? "their" : "its"} numbers start`} ${start}.`,
      mend: !were[0] && made.like && [`Did you mean ${bare(made.like)}?`, ps.map((p) => p.k === "coef" && p.name === made.name ? caret.keyed(names, made.like) : p)] };
  }
  const weighed = ps[ps[0].t === "-" ? 1 : 0].k === "num" && ps.some((p) => p.t === "*");  // 0.5 * hh.num_workers has its number
  if (!had || held.plain || weighed || ps.some((p) => p.k === "coef")) return { how: "", may: "yes" };
  const name = nameFor(names, ps), own = copy && copy.own, gets = caret.numbered(names, ps, name, own ? own.key : undefined);
  return { how: "new", may: "yes", icon: COEF.icon, gets, says: own ? html`Gets a number of its own, <b>${bare(name)}</b>, that starts as <b>${bare(own.name)}</b> is.` :
    html`Gets a new number ${gets[0].key.includes("alt") ? "for each option" : "in front"}, <b>${bare(name)}</b>, at 0 to start with.` };
}

// the coefficient that a new one of a copy begins as, while it is read by the same key; null for one that begins at 0
function origin(copy, ps, name) {
  const was = copy && (copy.own || copy.like[name]), now = ps.find((p) => p.k === "coef" && p.name === name);
  return was && now.key.join() === was.key.join() ? was.name : null;
}

// held: see useWriting. term: which term it is, null for a new one. save({text, name, rows}): whether it could be saved; name is
// left out when it was not touched, and rows are those of the coefficients that the term adds. close(how, made): "enter", "tab",
// "left" when the person went on to something else, or "cancel"; made: it has a number that is new. children: what else is asked
// for, above the box; ready: whether that is answered. remove: takes the entry out. numbersOf: see write.js
export function TermEditor({ model, section = "terms", held, term = null, what = "term", title, word = "Save", below, save, close, remove, children, ready = true, hint, numbersOf }) {
  const names = useNames(model, section), { view } = useContext(Spec), raw = view === "text", small = usePhone();
  const [, draw] = useState(0);
  const own = useRef(null), area = useRef(null), toName = useRef(held.naming);
  const put = (more) => { Object.assign(held, { tried: false, ...more }); draw((n) => n + 1); };

  const inside = noteIn(held.text || "");  // a formula of several lines has its comment in its text
  if (inside && !held.name) held.name = inside;

  // ---- what is written, as pieces with a caret or as text: the person can change between them
  if (raw && held.typed === null) {
    const now = held.ed && join(caret.finish(names, held.ed));
    held.typed = held.ed && !(held.text !== null && same(now, held.text)) ? now : held.text || "";
    held.ed = null;
  } else if (!raw && !held.ed) {
    const was = held.typed === null ? held.text || "" : held.typed, words = noteIn(was);
    held.ed = caret.begin(was);
    if (words && words !== inside) held.called = words;
    if (held.at !== null && held.at < held.ed.left.length) held.ed = ["op", "word"].includes(held.ed.left[held.at].k) ? caret.goTo(names, held.ed, held.at + 1) : caret.openAt(names, held.ed, held.at);
    held.typed = held.at = null;
  }
  if (held.ed) held.ed = caret.known(names, held.ed);
  const { ed } = held, short = ed && ed.fresh ? caret.pieceText(names, ed.fresh) : null;
  if (short !== null && short !== ed.draft) held.ed = { ...ed, draft: short };  // the list of the names came in
  const ps = raw ? pieces(held.typed) : caret.finish(names, held.ed), now = raw ? oneLine(held.typed) : join(ps);
  const as = held.text !== null && same(now, held.text), said = raw && noteIn(held.typed) !== inside;
  const called = held.copy && held.called === held.copy.called && calledAs(held.copy, ps) || held.called;
  const renamed = called !== null && called.trim() !== held.name;
  const changed = held.changed = held.text === null ? !!now || !!held.called : !as || renamed || said;
  const idle = held.copy && same(now, held.copy.typed) && held.called === held.copy.called;  // a copy as it was opened: nobody meant it yet
  const on = raw ? ps.findIndex((p) => p.a < held.here && held.here <= p.a + p.t.length) : held.ed.left.length;
  const parts = useMemo(() => {
    if (!raw) return suggest(names, held.ed, { term });
    return ps[on]?.k === "name" ? suggest(names, { left: ps.slice(0, on), draft: ps[on].t, right: ps.slice(on + 1) }, { term }) : [];
  }, [names, raw ? held.typed : held.ed, on, term]);
  const near = names.places.find((p) => p.near && p.typed.length && p.name);
  const start = hint || (small ? `Type p.${near ? `, ${near.typed[0]}.` : ""} or a word` : `Type p. for a number${near ? `, ${near.typed[0]}. for ${near.says.replace(/^(\w)/, (c) => c.toLowerCase())}` : ""}, or a word`);
  const say = told(names, held, ps, on, parts, held.text === null ? "" : "It is empty now.");

  const wrong = () => {  // which pieces are, as the box counts them: what is typed now is -1
    const { left, right } = held.ed, here = caret.whole(names, held.ed).length - left.length - right.length;
    return new Set(faults(names, ps).map((f) => f.at < left.length ? f.at : f.at < left.length + here ? -1 : f.at - here));
  };

  // ---- done with it. A name that was typed before the list of them came is told by that, so saving waits for it
  const unsure = !names.there && (raw || ps.some((p) => p.soon));
  useEffect(() => { if (names.there && held.go) { const { go } = held; held.go = null; go(submit); } });
  const submit = async (how, force) => {
    if (held.saving) return held.saving;
    if (!changed || idle && how === "left") { close(how, false); return true; }
    if (unsure && !(raw && force)) {
      put({ saving: new Promise((done) => { held.go = (again) => { held.saving = null; again(how, force).then(done); }; }) });
      return held.saving;
    }
    if (!ready || !(say.may === "yes" || force && say.may === "force")) { put({ tried: true }); return false; }
    const text = as && !said ? held.text : say.gets ? join(say.gets) : raw ? held.typed : now, words = raw ? noteIn(held.typed) : inside;
    const all = say.gets || ps, rows = section !== "terms" ? [] : fresh(names, all).flatMap(({ name }) => {
      const was = origin(held.copy, all, name), its = was ? rowsAs(model, name, was) : [];
      return its.length ? its : newRows(model, name, text);
    });
    const name = renamed ? called.trim() : said && !words ? "" : words && text !== held.text && text !== held.typed ? words : undefined;
    put({ saving: save({ text, name, rows }) });
    const done = await held.saving;
    put({ saving: null });
    if (done) close(how, rows.length > 0);
    else if (how !== "left") giveKeyboard(() => own.current && own.current.querySelector(".fline input, .area"));  // refused: it can be mended, by the first key after the notice
    return done;
  };
  held.leave = async () => submit("left");
  useDraft(changed && !idle && (!held.saving || held.go) ? now || held.called : null, what, () => say.may === "yes" && ready && !unsure && (submit("left"), true));
  useEffect(() => {  // the keyboard or a click went to something else: not to what belongs to the writing, such as how the names show
    const away = ({ target }) => { if (target.isConnected && own.current && !own.current.contains(target) && !(target.closest && target.closest("[data-writes]"))) held.leave(); };
    for (const what of ["click", "focusin"]) document.addEventListener(what, away);
    return () => { for (const what of ["click", "focusin"]) document.removeEventListener(what, away); };
  }, [held]);
  useLayoutEffect(() => { if (raw && !children) { area.current.focus(); area.current.setSelectionRange(now.length, now.length); } }, [raw]);
  useLayoutEffect(() => { if (!small) own.current.scrollIntoView({ block: "nearest" }); }, []);
  useLayoutEffect(() => {  // a # was typed: what follows is the name. Or the row was drawn at another place while it was typed
    if (!toName.current) return;
    const box = own.current.querySelector(".wname");
    toName.current = false;
    box.focus();
    box.setSelectionRange(box.value.length, box.value.length);
  });

  const cancel = () => close("cancel", false);
  const keys = (e) => {
    if (e.key === "Enter" && (e.target !== area.current || e.metaKey || e.ctrlKey)) { e.preventDefault(); submit("enter", e.metaKey || e.ctrlKey); }
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); cancel(); }
  };
  const saves = html`<button class="btn strong" disabled=${!ready || !!held.saving || say.may === "no" && (changed || held.text === null)} onClick=${() => submit("enter", true)}>${held.saving ? "Saving…" : say.may === "force" ? `${word} anyway` : word}</button>`;
  const named = html`<input class="wname" aria-label=${section === "terms" ? "Name of the term" : "What it is"} data-words value=${called === null ? held.name : called} readonly=${!!held.saving}
    placeholder=${section === "terms" ? "Its name in plain words, if you like" : "What it is, in a few words, if you like"} onInput=${(e) => put({ called: e.target.value })} onKeyDown=${keys}
    onFocus=${() => { held.naming = true; }} onBlur=${() => { if (own.current) held.naming = false; }} />`;
  const mend = (to) => put(raw ? { typed: join(to), here: -1 } : { ed: caret.begin(join(to)) });
  const remark = (words, typed) => { toName.current = !!typed; put(words ? { called: words } : {}); };
  const foot = html`<div class="wfoot"><p class=${`wsay ${say.how}`} role="status">${say.icon ? html`<${Icon} is=${say.icon} />` : null}<span>${say.says || (small || say.how ? "" : raw ? "Ctrl+Enter saves, Esc cancels" : "Enter saves, Esc cancels")}</span>
      ${say.mend ? html`<button class="link sm" onClick=${() => mend(say.mend[1])}>${say.mend[0]}</button>` : say.gets ? html`<button class="link sm" onClick=${() => put({ plain: true })}>Without one</button>` : null}</p>
    ${small ? null : html`<span class="wdone">${saves}<button class="btn" disabled=${!!held.saving} onClick=${cancel}>Cancel</button></span>`}
    ${remove ? html`<button class="link sm" disabled=${!!held.saving} onClick=${remove}>Delete</button>` : null}</div>`;
  const all = html`${children}${below ? null : named}
    ${raw ? html`<${Raw} own=${area} value=${held.typed} put=${(typed, here) => put({ typed, here })} keys=${keys} locked=${!!held.saving} hint=${start} />${below ? named : null}${foot}` :
      html`<${FormulaBox} ...${{ names, view, term, parts, numbersOf, cancel, remark }} ed=${held.ed} put=${(next) => { if (!held.saving) put({ ed: next }); }} bad=${say.how === "no" ? wrong() : NONE}
        hint=${start} docked=${small} done=${submit}>${below ? named : null}${foot}<//>`}`;
  return small ? html`<${Page} own=${own} title=${title} cancel=${cancel} action=${saves}>${all}<//>` : html`<div class="wr" ref=${own}>${all}</div>`;
}
const NONE = new Set();

function Raw({ own, value, put, keys, locked, hint }) {
  useTall(own, value);
  return html`<textarea ref=${own} class="txt area" rows="2" aria-label="Formula" placeholder=${hint} value=${value} readonly=${locked} onInput=${(e) => put(e.target.value, e.target.selectionStart)} onKeyDown=${keys} />`;
}

// on a phone a formula is written over the table, in what the keyboard leaves of the screen
function Page({ own, title, cancel, action, children }) {
  useLayoutEffect(() => {
    const page = own.current, seen = window.visualViewport;
    const fit = () => { page.style.height = `${seen.height}px`; page.style.top = `${seen.offsetTop}px`; };
    page.showModal();
    (page.querySelector(".newset input") || page.querySelector(".fline input, .area")).focus();  // it could not have it before it showed
    if (!seen) return undefined;
    fit();
    for (const what of ["resize", "scroll"]) seen.addEventListener(what, fit);
    return () => { for (const what of ["resize", "scroll"]) seen.removeEventListener(what, fit); };
  }, []);
  return html`<dialog class="wr wpage" ref=${own} aria-label=${title} onCancel=${(e) => { e.preventDefault(); cancel(); }}>
    <div class="wtop"><button class="link" onClick=${cancel}>Cancel</button><b>${title}</b>${action}</div>${children}</dialog>`;
}
