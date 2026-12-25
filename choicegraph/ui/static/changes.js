// The bar at the bottom: what the project changes, each change with its Undo, "Revert this model" and "Revert all".
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { fmt, focusOn, plural } from "./common.js";

const shown = (c, v) => {
  if (v === null || v === undefined) return c.kind === "term" || c.kind === "row" ? "not there" : "the standard value";
  if (v === "") return "blank";
  const n = c.kind === "number" ? Number(v) : NaN;
  return Number.isNaN(n) ? String(v) : fmt(n, 6);
};
const gone = (c, v) => v === null && (c.kind === "term" || c.kind === "row") ? "taken out" : shown(c, v);

function wordFor(items) {
  return items.every((c) => c.kind === "number") ? "number" : "thing";
}

export function ChangeBar({ changes, step, saving, idle, undo }) {
  const [show, setShow] = useState(false);
  const [asking, setAsking] = useState(null);  // a revert that would also take back changes made before the app started
  const { groups, counts, total } = changes;
  useEffect(() => { if (!total) setShow(false); setAsking(null); }, [total]);
  const all = groups.flatMap((g) => g.items);
  const here = step && counts[step] || 0;
  const asked = useRef(null);
  const revert = (what, items) => {
    const older = items.filter((c) => !c.here).length;
    if (!older) { undo(what); return; }
    const from = document.activeElement;
    setAsking({ what, older, made: items.length - older, from: from && from.textContent });
    focusOn(() => asked.current && asked.current.querySelector("button:last-child"));
  };
  const keep = () => {  // back to the button that asked, which is drawn again
    const { from } = asking;
    setAsking(null);
    focusOn(() => [...document.querySelectorAll(".savebar button, .chlist button")].find((b) => b.textContent === from));
  };
  const go = (more) => { const a = asking; setAsking(null); undo({ ...a.what, ...more }); };
  if (!total) return html`<div class="savebar"><span class="mut">${saving ? "Saving…" : changes.back ? "Everything is back as it was." : idle}</span>
    ${changes.back ? html`<button class="link" onClick=${() => undo({ bring_back: true })}>Bring my changes back</button>` : null}</div>`;
  const models = groups.filter((g) => g.step).length;
  return html`${show ? html`<div class="chlist" role="region" aria-label="Changes">${groups.map((g) => {
      const mine = all.filter((c) => c.steps.includes(g.step));
      return html`<div class="chg"><b>${g.name}</b><button class="link" onClick=${() => revert({ step: g.step }, mine)}>${g.step ? "Revert this model" : "Revert the order"}</button>
          <span class="mut mono sm files">${g.files.join(", ")}</span></div>
        ${g.items.map((c) => html`<div class=${`chl${c.kind === "number" ? "" : " t"}`} key=${c.id}>
          <span title=${`${c.name} ${c.at}`}>${c.name} <span class="mut">${c.at}</span></span>
          <span class="old">${shown(c, c.was)}</span><span class="new">${gone(c, c.now)}</span>
          <button class="link" aria-label=${`Undo ${c.name} ${c.at}`} onClick=${() => undo({ items: [c.id] })}>Undo</button></div>`)}`;
    })}</div>` : null}
  ${asking ? html`<div class="savebar dirty" role="alertdialog" aria-label="Revert changes" aria-describedby="revert-asks" ref=${asked} onKeyDown=${(e) => { if (e.key === "Escape") keep(); }}>
    <b id="revert-asks">${asking.made ? `Revert all ${asking.older + asking.made} changes? ${asking.older} of them ${asking.older === 1 ? "was" : "were"} made before the app started.` :
      `Revert ${plural(asking.older, "change")} made before the app started?`}</b>
    <span class="right row-gap">${asking.made ? html`<button class="btn" onClick=${() => go({ made_here: true })}>Revert only the ${asking.made} newer</button>` : null}
      <button class="btn strong" onClick=${() => go({})}>${asking.made ? `Revert all ${asking.older + asking.made}` : asking.older === 1 ? "Revert it" : `Revert all ${asking.older}`}</button>
      <button class="btn" onClick=${keep}>${asking.made || asking.older > 1 ? "Keep them" : "Keep it"}</button></span></div>` :
  html`<div class="savebar dirty"><b>${plural(total, wordFor(all))} changed</b><span class="mut">${models ? `in ${plural(models, "model")}` : "in the run order"}${saving ? ", saving…" : ""}</span>
    <button class="link" aria-expanded=${show ? "true" : "false"} onClick=${() => setShow(!show)}>${show ? "Hide changes" : "Show changes"}</button>
    ${changes.can_bring_back ? html`<button class="link" onClick=${() => undo({ bring_back: true })}>Undo the last revert</button>` : null}
    <span class="right row-gap">${here ? html`<button class="btn" onClick=${() => revert({ step }, all.filter((c) => c.steps.includes(step)))}>Revert this model</button>` : null}
      <button class="btn" onClick=${() => revert({ all: true }, all)}>Revert all</button></span></div>`}`;
}
