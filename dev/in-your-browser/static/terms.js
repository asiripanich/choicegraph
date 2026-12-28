// Writing a term: a box for its expression, the names that fit the word at the caret, and what is wrong with it so far.
import { html, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { useDraft, useTall } from "./common.js";

// the names a term can use: coefficients, the data and names the spec uses, then every column it could read
function vocabulary(model) {
  const words = new Set();
  for (const r of model.rows) words.add(`p.${r.name}`);
  for (const p of model.parts) {
    if (p.section === "attributes") words.add(p.name);
    if (p.section === "prepare" && !p.name.endsWith(":")) words.add(`chooser.${p.name}`);
  }
  for (const t of model.terms) for (const k of t.tokens) {
    if (k.kind === "coefficient" || k.kind === "data" || k.kind === "constant" || k.kind === "name") words.add(k.text);
  }
  return [...new Set([...[...words].sort(), ...model.offered])];
}

// The names that a formula beside the terms can use. Prepared columns are worked out for the choosers, before any option
// is in sight: they read the choosers' own columns by their bare names. No formula reads a coefficient.
export function formulaWords(model, section) {
  const { skims, zones, constants, functions } = model.reads;
  const prepared = model.parts.filter((p) => p.section === "prepare" && !p.name.endsWith(":")).map((p) => p.name);
  const own = [...functions, ...constants.map((c) => `c.${c}`)];
  if (section === "prepare") return [...new Set([...prepared, ...own, ...model.offered.map((w) => w.replace(/^chooser\./, ""))])];
  const said = vocabulary(model).filter((w) => !w.startsWith("p."));
  const travel = ["od", "do"].flatMap((leg) => skims.map((n) => `${leg}.${n}`));
  return [...new Set([...said, ...own, ...["orig", "dest"].flatMap((z) => zones.map((n) => `${z}.${n}`)), ...travel])];
}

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

// the term in what is typed, without the comment that names it: a # at the start of a line or after a space, outside quotes
export function expression(text) {
  return text.replace(/'[^']*'|"[^"]*"|(^|\s)#.*/gm, (all, before) => before === undefined ? all : before);
}

// the term as the server gives it back (one_line): one space where it has several, or starts a new line; text in quotes keeps its own
export function oneLine(text) {
  return expression(text).replace(/('(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")|\s+/gs, (all, quoted) => quoted ? quoted.replace(/\s*\n\s*/g, " ") : " ").trim();
}

function brackets(text) {
  let depth = 0;
  for (const ch of text.replace(/'[^']*'|"[^"]*"/g, "")) {  // a bracket inside quoted text is text
    if (ch === "(" || ch === "[") depth++;
    else if (ch === ")" || ch === "]") depth--;
    if (depth < 0) return "A bracket closes before it opens.";
  }
  return depth ? `${depth} bracket${depth === 1 ? " is" : "s are"} still open.` : null;
}

// held: {text: the term as it was opened, null for a new one; typed: what is written so far; adding: the coefficients
// without a number that Save gives their rows}. The table keeps it, so the text outlives the row it is written in.
// words: the names of a formula that is no term; it has no coefficients. children: what else is asked for, above the
// box; ready: whether that is answered. remove: takes the entry out.
export function TermEditor({ model, held, title, label, save, close, words, children, ready = true, remove, placeholder = "p.coef_name[alt] * chooser.column", what = "term" }) {
  const [text, setTyped] = useState(held.typed);
  const [adding, setAdding] = useState(held.adding);
  const [caret, setCaret] = useState(text.length);
  const [saving, setSaving] = useState(false);
  const all = useRef(null);
  const box = useRef(null);
  const setText = (v) => { held.typed = v; setTyped(v); };
  const add = (name, on) => { held.adding = on ? [...adding, name] : adding.filter((n) => n !== name); setAdding(held.adding); };
  useLayoutEffect(() => { if (box.current && !children) { box.current.focus(); box.current.setSelectionRange(text.length, text.length); } }, []);
  useTall(box, text);
  useDraft(text.trim() && text !== held.text ? text : null, what);
  const term = expression(text);
  const naming = expression(text.slice(0, caret)) !== text.slice(0, caret);  // the caret is in the comment
  const word = naming ? "" : (text.slice(0, caret).match(/[\w.]+$/) || [""])[0];
  const fits = word.length >= 2 ? (words || vocabulary(model)).filter((w) => w !== word && w.toLowerCase().includes(word.toLowerCase())) : [];
  const starts = (w) => w.toLowerCase().split(".").some((p, i, parts) => parts.slice(i).join(".").startsWith(word.toLowerCase()));
  const hints = [...fits.filter(starts), ...fits.filter((w) => !starts(w))].slice(0, 8);
  const use = (w) => {
    setText(text.slice(0, caret - word.length) + w + text.slice(caret));
    const at = caret - word.length + w.length;
    setCaret(at);
    requestAnimationFrame(() => { if (box.current) { box.current.focus(); box.current.setSelectionRange(at, at); } });
  };
  // the name at the caret is not asked about while others still fit what is typed of it
  const missing = words ? [] : [...new Set([...term.matchAll(/\bp\.(\w+)/g)].map((m) => m[1]))].filter((n) => !model.rows.some((r) => r.name === n) && (adding.includes(n) || word !== `p.${n}` || !hints.length));
  const problem = brackets(term);
  useEffect(() => { if (all.current) all.current.scrollIntoView({ block: "nearest" }); }, [hints.length > 0, problem, missing.length]);
  const submit = async () => {
    if (problem || !term.trim() || saving || !ready) return;
    setSaving(true);
    const done = await save(text, missing.filter((n) => adding.includes(n)).flatMap((n) => newRows(model, n, term)));
    setSaving(false);
    if (done) close();
  };
  const key = (e) => {
    if (e.key === "Escape") close();
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); submit(); }
  };
  return html`<div class="editor" ref=${all}>${children}
    <label class="sm"><b>${title}</b>
      <textarea ref=${box} class="txt area" rows="2" placeholder=${placeholder} value=${text} readonly=${saving}
        onInput=${(e) => { setText(e.target.value); setCaret(e.target.selectionStart); }}
        onKeyUp=${(e) => setCaret(e.target.selectionStart)} onClick=${(e) => setCaret(e.target.selectionStart)} onKeyDown=${key} /></label>
    ${hints.length ? html`<div class="opts"><span class="sm mut">Names that fit</span>${hints.map((h) => html`<button class="opt" onClick=${() => use(h)}>${h}</button>`)}</div>` : null}
    ${problem ? html`<p class="warn">${problem}</p>` : null}
    ${missing.map((n) => adding.includes(n) ? html`<p class="sm">Save adds <span class="mono">p.${n}</span> with the term, at 0. <button class="link sm" onClick=${() => add(n, false)}>Leave it out</button></p>` :
      html`<p class="sm"><span class="warn">p.${n} has no number yet.</span> <button class="link sm" onClick=${() => add(n, true)}>Add it</button></p>`)}
    <div class="row-gap"><button class="btn strong" disabled=${!!problem || !term.trim() || saving || !ready} onClick=${submit}>${saving ? "Saving…" : label || "Save"}</button>
      <button class="btn" disabled=${saving} onClick=${close}>Cancel</button><span class="mut sm keys">Ctrl+Enter saves, Esc cancels</span>
      ${remove ? html`<button class="link right" disabled=${saving} onClick=${remove}>Delete</button>` : null}</div>
  </div>`;
}
