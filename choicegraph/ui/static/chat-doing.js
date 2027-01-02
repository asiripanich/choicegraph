// The line beside Gumbel that says what the AI assistant waits for (ui/work_line.py): a run with how far it is and a button that stops it, its end,
// or what the AI looks up. Its words are choicegraph's own. On the Run page, which shows all of it, there is none of a run.
import { html, useState } from "./vendor/preact-htm.js";
import { api } from "./common.js";

const onRun = () => location.hash.split("?")[0].startsWith("#run");
const results = (run, base) => `#results?${new URLSearchParams(base ? { base, runs: run } : { base: run })}`;
// whether the page shows the results of a run already, where the AI took the person
const onResults = (run) => {
  const [page, asks] = location.hash.split("?"), its = new URLSearchParams(asks || "");
  return page === "#results" && [its.get("base"), ...(its.get("runs") || "").split(",")].includes(run);
};
let seen = "";  // the run whose end was opened
export const shows = (line) => line && !(line.run && (onRun() || line.see && (line.run === seen || onResults(line.run)))) ? line : null;

// what the AI did with the page, with the way back (chat-moves.js)
export const Moved = ({ what, back }) => html`<section class="cn-doing" aria-label="What your AI assistant moved"><span role="status">Your AI assistant ${what}</span>
  <button class="btn" title="To what was there before its last answer" onClick=${back}>Back</button></section>`;

// again(): draws it anew, without the end that was opened
export function Doing({ line, again }) {
  const [stopped, setStopped] = useState(""), [why, setWhy] = useState("");
  const { says, more, run, stop, see, base } = line, stopping = stop && stopped === run;
  if (stop) seen = "";  // it goes again
  const halt = async () => {
    setStopped(run);
    setWhy("");
    try { await api("stop", { name: run }); } catch (e) { setStopped(""); setWhy(String(e.message || e)); }
  };
  return html`<section class="cn-doing" aria-label="What your AI assistant does">
    <span><b role="status">${says}</b>${why || more ? html` <small>${why || more}</small>` : null}</span>
    ${stop ? html`<button class="btn" disabled=${stopping} aria-label=${`Stop ${run}`} onClick=${halt}>${stopping ? "Stopping…" : "Stop"}</button>` : null}
    ${see ? html`<a class="btn" onClick=${() => { seen = run; again(); }} href=${see === "failed" ? `#run?of=${encodeURIComponent(run)}` : results(run, base)}>${see === "failed" ? "See why" : "See the results"}</a>` : null}
  </section>`;
}
