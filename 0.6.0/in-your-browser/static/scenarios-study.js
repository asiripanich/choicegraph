// The studies on the Scenarios screen: a column whose cells are ranges, such as -20% to +50%. Each of its runs draws a value
// from every one of them (ui/study_cells.py). A study begins with its first range, so a new one is only here until it has one.
import { html } from "./vendor/preact-htm.js";
import { Box, plural, soft } from "./common.js";
import { Setting } from "./setting.js";

export const isStudy = (c) => c.kind === "study";
// where the range of a row stands in a study's file, as ui/study_cells.py has it
export const pathIn = (r, c) => isStudy(c) ? ["vary", r.part, ...(r.model ? [r.model] : []), r.name] : r.path;
export const LIKE = { options: "low, high" };  // what an empty cell shows as an example; of any other number a range of percents
export const RANGE = "-20% to +50%";
const EACH = ["-20% to +50%", "15 to 25", "15 to 25, likely 18", "sd 10%", "low, high"];

// The column of a study that has no range yet, and so no file
export const begun = (name) => ({ id: `study/${name}`, kind: "study", name, file: `studies/${name}.yaml`, files: [], owned: true, says: "", from: null, runs: [], saved: null, settings: [], draft: true });

const valueOf = (c, key) => { const row = c.settings.find((s) => s.path[s.path.length - 1] === key); return row ? row.value : null; };

// What stands under the name of a study: how many runs it makes, and of what. set(row, value): of one of its settings;
// more: opens the others, below the sheet
export function StudyHead({ c, set, more, opened }) {
  const runs = c.settings.find((s) => s.path[0] === "runs");
  if (c.draft) return html`<p class="scn-from">Type the range of one number in this column, such as <span class="mono">${RANGE}</span>, and the study is made.</p>`;
  if (!runs) return null;  // a file that does not read
  const also = [...(valueOf(c, "scenarios") || []).map((n) => html`, and of <span class="mono">${soft(n)}</span>`), (valueOf(c, "estimations") || []).length ? ", with the estimated coefficients drawn too" : ""];
  return html`<p class="scn-draws"><${Box} class="sbox" inputmode="numeric" aria-label=${`Runs of ${c.name}`} value=${runs.text} save=${(v) => set(runs, v)} /> runs of the project${also}.${" "}<button class="link sm" aria-expanded=${opened ? "true" : "false"} aria-label=${`What ${c.name} runs`} onClick=${more}>${opened ? "Close" : "Change"}</button></p>`;
}

// What a study says besides its ranges, below the sheet
export function StudySettings({ c, set, changes, undo, close }) {
  return html`<section class="scn-else scn-study" aria-label=${`What ${c.name} runs`} onKeyDown=${(e) => { if (e.key === "Escape") close(); }}>
    <div class="scn-kinds"><h2>What <span class="mono">${soft(c.name)}</span> runs</h2><button class="link" onClick=${close}>Close</button></div>
    <div class="srows">${c.settings.filter((row) => row.path[0] !== "runs").map((row) => html`<${Setting} key=${row.key} row=${row} changes=${changes} set=${set} undo=${undo} />`)}</div></section>`;
}

// How much of a study is there: its runs, and a way to their results
export const Saved = ({ c, report }) => !c.saved ? null : html`<span class="mut sm">${c.saved.done < c.saved.of ? `${c.saved.done} of ${plural(c.saved.of, "run")} made` : plural(c.saved.done, "saved run")}</span>
  ${c.saved.done && c.saved.done >= c.saved.of ? html` <button class="link sm" aria-label=${`See the results of ${c.name}`} onClick=${() => report(c.name)}>See the results</button>` : null}`;

export const Ways = () => html`<p class="mut sm scn-ways">In a study a cell says how far off a number may be, and each run draws a value from it: ${EACH.map((x, k) => html`${k ? (k === EACH.length - 1 ? " or " : ", ") : ""}<span class="mono">${x}</span>`)}. A percent is a change from the project's own value.</p>`;
