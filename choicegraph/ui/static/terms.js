// Writing a term: a box for its expression, the names that fit the word at the caret, and what is wrong with it so far.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { draft } from "./common.js";

// the names a term can use: coefficients, and the data and names the spec uses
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
  return [...words].sort();
}

// new rows for a coefficient that a term names, whole from the start: of 0, one for each index that the other
// coefficients read by the same index have ("*", every index, when there is none), with blank cells when the term
// reads it by alternative (p.x[..., alt])
export function newRows(model, name, text) {
  const inside = (word, from) => (from.match(new RegExp(`\\bp\\.${word}\\[([^\\]]*)\\]`)) || [])[1];
  const keys = (read) => read === undefined ? [] : read.split(",").map((k) => k.trim()).filter((k) => k !== "alt");
  const read = inside(name, text || "");
  const by = keys(read).join(",");
  const cells = read !== undefined && read.split(",").some((k) => k.trim() === "alt") ? {} : { value: "0" };
  if (!by) return [{ name, ...cells }];
  const like = model.rows.find((r) => r.index && r.name !== name && model.terms.some((t) => keys(inside(r.name, t.text)).join(",") === by));
  const all = like ? model.rows.filter((r) => r.name === like.name).map((r) => r.index) : ["*"];
  return all.map((index) => ({ name, index, ...cells }));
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

export function TermEditor({ model, start, title, save, close, edit }) {
  const [text, setText] = useState(start);
  const [caret, setCaret] = useState(start.length);
  const box = useRef(null);
  useEffect(() => { if (box.current) { box.current.focus(); box.current.setSelectionRange(start.length, start.length); box.current.scrollIntoView({ block: "nearest" }); } }, []);
  useEffect(() => { draft.text = text.trim() && text !== start ? text : null; }, [text]);
  useEffect(() => () => { draft.text = null; }, []);
  const word = (text.slice(0, caret).match(/[\w.]+$/) || [""])[0];
  const hints = word.length >= 2 ? vocabulary(model).filter((w) => w !== word && w.toLowerCase().includes(word.toLowerCase())).slice(0, 8) : [];
  const use = (w) => {
    setText(text.slice(0, caret - word.length) + w + text.slice(caret));
    const at = caret - word.length + w.length;
    setCaret(at);
    requestAnimationFrame(() => { if (box.current) { box.current.focus(); box.current.setSelectionRange(at, at); } });
  };
  const missing = [...new Set([...text.matchAll(/\bp\.(\w+)/g)].map((m) => m[1]))].filter((n) => !model.rows.some((r) => r.name === n));
  const problem = brackets(text);
  const submit = async () => { if (!problem && text.trim() && await save(text)) close(); };
  const key = (e) => {
    if (e.key === "Escape") close();
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); submit(); }
  };
  return html`<div class="editor">
    <label class="sm"><b>${title}</b>
      <textarea ref=${box} class="txt area" rows="2" spellcheck="false" placeholder="p.coef_name[alt] * chooser.column" value=${text}
        onInput=${(e) => { setText(e.target.value); setCaret(e.target.selectionStart); }}
        onKeyUp=${(e) => setCaret(e.target.selectionStart)} onClick=${(e) => setCaret(e.target.selectionStart)} onKeyDown=${key} /></label>
    ${hints.length ? html`<div class="opts"><span class="sm mut">Names that fit</span>${hints.map((h) => html`<button class="opt" onClick=${() => use(h)}>${h}</button>`)}</div>` : null}
    ${problem ? html`<p class="warn">${problem}</p>` : null}
    ${missing.map((n) => html`<p class="sm"><span class="warn">p.${n} has no number yet.</span> <button class="link sm" onClick=${() => edit("add_rows", { rows: newRows(model, n, text) })}>Add it</button></p>`)}
    <div class="row-gap"><button class="btn strong" disabled=${!!problem || !text.trim()} onClick=${submit}>Save</button>
      <button class="btn" onClick=${close}>Cancel</button><span class="mut sm">Ctrl+Enter saves, Esc cancels</span></div>
  </div>`;
}
