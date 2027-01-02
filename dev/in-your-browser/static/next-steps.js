// The Next strip, on the page of a job that takes several steps: the steps, where you are in them, and the one thing to press now.
// It stays in sight while the page scrolls (next-steps.css). What to say comes from what the page has read already.
import { html } from "./vendor/preact-htm.js";

export const ESTIMATE = ["Choose", "Set up", "Fit", "Read", "Accept"], CALIBRATE = ["Choose", "Set up", "Run", "Read", "Accept"];

// way: the names of the steps; at: which of them is next, from 0, and way.length when all are done; says: what to do, after "Next:"; more: a line on
// what it does; children: the button that does it, and at most one other
export function Next({ way, at, says, more, children }) {
  return html`<section class="next" aria-label="Next step">
    <ol>${way.map((name, i) => html`<li key=${name} class=${i < at ? "done" : i === at ? "now" : ""} aria-current=${i === at ? "step" : null}><i aria-hidden="true">${i < at ? "✓" : i + 1}</i>${name}${i < at ? html`<span class="sr-only">, done</span>` : null}</li>`)}</ol>
    <div class="next-do"><p role="status"><b>Next: ${says}</b><span>${more}</span></p>${children}</div></section>`;
}

// brings what a selector finds into sight, with the keyboard on it, and a frame around it for as long as it takes to see it
export function point(selector) {
  requestAnimationFrame(() => {
    const to = document.querySelector(selector);
    if (!to) return;
    if (to.tabIndex < 0) to.tabIndex = -1;  // a box with words can have the keyboard too
    to.focus({ preventScroll: true });
    to.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    to.classList.add("pointed");
    setTimeout(() => to.classList.remove("pointed"), 4000);
  });
}
// the button for something that the page asks for elsewhere on it
export const Where = ({ at, before }) => html`<button class="btn strong" onClick=${() => { if (before) before(); point(at); }}>Show me where</button>`;
