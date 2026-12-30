// A model as one specification of an estimation has it (ui/specification_terms.py): the page of a step, whose edits go to the files
// of the specification. The project's own model stays as it is.
import { html, useCallback, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, CTRL, kept, keyOf, labelOf, SHIFT } from "./common.js";
import { StepPage } from "./step.js";

const NONE = { groups: [], counts: {}, total: 0 };  // what the project changes is no matter here

// name, one: the estimation and its specification; id, file: the step, and the spec of it that is open; visit(id, file): another one;
// back: to the estimation; model(id): a step on the Models screen; saved(changes): an edit was written
export function SpecificationTerms({ name, one, id, file, signature, visit, back, model, saved }) {
  const [step, setStep] = useState(null);
  const [error, setError] = useState(null);  // why an edit was refused
  const [saving, setSaving] = useState(0);
  const queue = useRef(Promise.resolve());  // an edit waits for the one before
  useEffect(() => {  // what Done goes back to
    kept.set(`estimation|${name}|tab`, "specifications");
    kept.set(`estimation|${name}|picked`, one);
  }, [name, one]);
  useEffect(() => {
    let stop = false;
    api(`estimation/terms?${new URLSearchParams({ name, specification: one, id, file: file || "" })}`).then((s) => { if (!stop) setStep((old) => s.unread && old && !old.error ? old : s); },
      (e) => { if (!stop) setStep({ id, label: labelOf(id), error: String(e.message || e) }); });
    return () => { stop = true; };
  }, [name, one, id, file, signature]);
  const shown = ((step && step.files || []).find((f) => f.open) || {}).file || null;
  const post = useCallback((body) => {
    const send = async () => {
      setSaving((n) => n + 1);
      try {
        const out = await api("terms", { estimation: name, specification: one, step: id, file: shown, ...body });
        if (out.step) setStep(out.step);
        setError(null);
        saved(out.changes);
        return true;
      } catch (e) { setError(String(e.message || e)); return false; } finally { setSaving((n) => n - 1); }
    };
    return queue.current = queue.current.then(send);
  }, [name, one, id, shown]);
  const turn = useCallback((again) => post({ last: true, again }), [post]);
  const can = Boolean(step && !step.error);
  useEffect(() => {
    if (!can) return;
    const key = (e) => {
      const pressed = keyOf(e), box = e.target.closest("input, textarea, select, [contenteditable]");
      if (!(e.ctrlKey || e.metaKey) || e.altKey || pressed !== "z" && (pressed !== "y" || e.metaKey) || box && !box.matches(".num:not([data-typed])")) return;
      e.preventDefault();
      turn(pressed === "y" || e.shiftKey);
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, [can, turn]);
  return html`<div class="cols"><main class="page">
    <div class="sp-top"><button class="link" onClick=${back}>‹ Specifications of ${name}</button><span>You change <b class="mono">${one}</b>. The project's own model stays as it is.</span></div>
    ${error ? html`<div class="notice" role="alert"><span>${error}</span><button class="link" onClick=${() => setError(null)}>Close</button></div>` : null}
    ${!step ? html`<p class="loading">Reading the model…</p>` : step.error ? html`<div class="stopped"><h1>${step.label || labelOf(id)}</h1><p class="error">${step.error}</p></div>` :
      html`<${StepPage} key=${`${step.id}|${shown || ""}`} step=${step} apart=${true} open=${(to, spec) => to === id ? visit(to, spec) : model(to)} edit=${(op, args) => post({ op, ...args })} undo=${() => turn(false)} turn=${turn} changes=${NONE} showing=${() => {}} />`}
    <div class="savebar"><span class="mut">${saving ? "Saving…" : html`Each edit is written at once in <span class="mono">estimations/${name}/specifications/${one}/</span>.`}</span>
      ${step && (step.undo || step.redo) ? html`<span class="row-gap turns"><button class="link" disabled=${!step.undo} title=${`Undo the last edit of this page (${CTRL}Z)`} onClick=${() => turn(false)}>Undo</button><button class="link" disabled=${!step.redo} title=${`Make it again (${CTRL}${SHIFT}Z)`} onClick=${() => turn(true)}>Redo</button></span>` : null}
      <button class="btn strong right" onClick=${back}>Done</button></div></main></div>`;
}
