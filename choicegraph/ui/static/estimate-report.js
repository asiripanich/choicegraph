// What an estimation found (estimate.js): how much better the survey is explained, the shares before and after beside those of the
// survey, each number with how sure it is, and what stayed as it was and why. The numbers come from ui/estimation_setup.py.
import { html, useState } from "./vendor/preact-htm.js";
import { api, first, plural, soft } from "./common.js";
import { Visual } from "./visual.js";

export const MINUS = "\u2212";
export const group = (x, d = 0) => x.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
export const said = (x) => x === null ? "" : String(Number(Math.abs(x) >= 100 ? x.toFixed(1) : x.toPrecision(3))).replace("-", MINUS);
const range = ([low, high]) => low === high ? said(low) : `${said(low)} to ${said(high)}`;
const share = (x) => x === null ? "" : `${(100 * x).toFixed(1)}%`;
export const SURE = 1.96;  // standard errors either side: 95 of 100

export function Found({ it, name, late, start, runs, accepted }) {
  const { fit, rows, shares } = it, told = rows.filter((r) => r.fitted), held = rows.filter((r) => !r.fitted);
  return html`<div class=${`calib es-found${late ? " late" : ""}`}>
    <section class="card wide verdict" aria-label="What it found">
      <p class="vbig"><strong class=${fit.settled ? "vmet" : "voff"}>${told.length} of ${rows.length}</strong> coefficients fitted${fit.settled ? "" : ", but it did not settle"}</p>
      ${fit.fits.map((f) => html`<${Better} f=${f} of=${start ? (start.models.find((m) => m.name === f.models[0]) || {}).choosers : ""} many=${fit.fits.length > 1} />`)}
      ${told.length ? html`<p class="mut sm">Log-likelihood: nearer 0 is better. The bar is empty for a model that gives every alternative the same share, and full for one that knows each choice.</p>` : null}
      ${it.changed ? html`<div class="fit plain">The set-up has changed since this fit. Fit it again to see what that does.</div>` : null}
      <${Standing} it=${it} name=${name} runs=${runs} accepted=${accepted} /></section>
    ${shares.map((s) => html`<${Shares} s=${s} names=${["the model as it was", "the model as fitted"]} />`)}
    ${told.length ? html`<${Numbers} rows=${told} many=${fit.fits.some((f) => f.models.length > 1) || fit.fits.length > 1} />` : null}
    ${held.length ? html`<${Held} rows=${held} />` : null}
    <p class="mut sm">All of it is in <span class="mono">${it.file}</span>, with the data that each model was fitted to beside it.</p></div>`;
}

// ---------------------------------------------------------------------- how much better the survey is explained
function Better({ f, of, many }) {
  const { equal_shares: none, now, fitted } = f.log_likelihood, warned = f.warnings || [];
  if (f.not_fitted) return html`<p>${first(f.models.join(" and "))} was not fitted: ${f.not_fitted}.</p>`;
  // how far each stands from knowing nothing (equal shares) to knowing every choice (0)
  const at = (x) => Math.max(0, Math.min(1, none ? 1 - x / none : 0));
  return html`<div class="es-better">${many ? html`<h3>${first(f.models.join(" and ").replace(/_/g, " "))}</h3>` : null}
    <p>${`${group(f.choosers)} ${of || "choices"} of ${group(f.households)} households. The model explains their choices ${fitted - now > 0.05 ? "better than before" : "as well as before"}.`}</p>
    <dl><dt>As it was</dt><dd><i style=${{ width: `${100 * at(now)}%` }}></i></dd><dd>${group(now, 1).replace("-", MINUS)}</dd><dt>Fitted</dt><dd><i class="now" style=${{ width: `${100 * at(fitted)}%` }}></i></dd><dd><b>${group(fitted, 1).replace("-", MINUS)}</b></dd></dl>
    ${warned.map((w) => html`<p class="vthin">${first(w)}.</p>`)}</div>`;
}

function Standing({ it, name, runs, accepted }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const accept = async () => {
    setBusy(true);
    setError(null);
    try { accepted((await api("estimation", { op: "accept", name })).changes); } catch (e) { setError(String(e.message || e)); }
    setBusy(false);
  };
  if (it.standing === "kept") return html`<div class="fit vnext"><p><b>Your project has not changed.</b> The fitted coefficients wait in the scenario <span class="mono">${it.scenario}</span>. <button class="link" onClick=${() => runs(it.scenario)}>Run it to see what they do</button></p>
    ${error ? html`<p class="cs-why" role="alert">${error}</p>` : null}
    <div class="run-tools"><button class="btn strong" disabled=${busy} onClick=${accept}>${busy ? "Accepting…" : "Accept these coefficients"}</button><span>They become the project's own. The changes list on Models can take them back.</span></div></div>`;
  if (it.standing === "accepted") return html`<div class="fit good vnext"><b>Accepted.</b> The project now has these coefficients. You can still change each of them on Models.</div>`;
  if (it.standing === "dropped") return html`<div class="fit vnext">The project does not have these coefficients: its coefficients changed since, or the scenario <span class="mono">${it.scenario}</span> was taken away. Fit it again to use them.</div>`;
  return html`<div class="fit vnext">${it.fit.settled ? "No coefficient could be fitted" : "The search for the best values did not end"}, so there is nothing to accept.</div>`;
}

// ---------------------------------------------------------------------- the shares
const RARE = 0.0005;  // a share that reads 0.0%
// names: what the two that stand beside the survey are called
export function Shares({ s, names = ["as it was", "fitted"] }) {
  const [all, setAll] = useState(false);
  const rare = s.rows.filter((r) => [r.observed, r.now, r.fitted].every((x) => x < RARE)), shown = all || rare.length < 3 ? s.rows : s.rows.filter((r) => !rare.includes(r));
  const top = Math.max(...s.rows.flatMap((r) => [r.observed, r.now, r.fitted]), 0.01) * 1.04, at = (x) => `${100 * x / top}%`;
  return html`<section class="card wide" data-visual aria-label=${`Shares of ${s.said}`}><${Visual} name=${`shares of ${s.said}`} side /><h2>${first(s.said)}: what people chose</h2>
    <div class="clegend"><span><i class="es-saw"></i>in the survey</span><span><i class="es-was"></i>${soft(names[0])}</span><span><i class="es-is"></i>${soft(names[1])}</span></div>
    <table class="es-shares"><thead><tr><th><span class="sr-only">Alternative</span></th><th></th><th class="r">survey</th><th class="r">${soft(names[0])}</th><th class="r">${soft(names[1])}</th></tr></thead>
      <tbody>${shown.map((r) => html`<tr><th scope="row">${first(r.said)}</th><td class="es-plot" aria-hidden="true"><span><i class="es-saw" style=${{ width: at(r.observed) }}></i><i class="es-was" style=${{ left: at(r.now) }}></i><i class="es-is" style=${{ left: at(r.fitted) }}></i></span></td>
        <td class="r cnum" title=${plural(r.chosen, "choice")}>${share(r.observed)}</td><td class="r cnum mut">${share(r.now)}</td><td class="r cnum"><b>${share(r.fitted)}</b></td></tr>`)}</tbody></table>
    ${shown.length < s.rows.length ? html`<button class="link" onClick=${() => setAll(true)}>Show the ${rare.length} that hardly anybody chose</button>` : null}</section>`;
}

// ---------------------------------------------------------------------- the numbers
const LONG = 14;
function Numbers({ rows, many }) {
  const [all, setAll] = useState(false);
  const shown = all || rows.length <= LONG + 2 ? rows : rows.slice(0, LONG);
  const unsure = (r) => r.error !== null && r.t !== null && Math.abs(r.t) < SURE;
  return html`<section class="card wide" data-visual aria-label="The coefficients"><${Visual} name="the coefficients" side /><h2>The coefficients</h2>
    <p class="mut sm es-band">Each band is where the coefficient could be, 95 times of 100, by the chance of who was asked. The ring is where it was. When the ring is outside its band, the survey asks for the change.</p>
    <div class="es-wide"><table class="es-numbers"><thead><tr><th>coefficient</th><th class="es-band"></th><th class="r">was</th><th class="r">fitted</th><th class="r" title="Two standard errors, about">give or take</th></tr></thead>
      <tbody>${shown.map((r, i) => html`${many && r.model !== (shown[i - 1] || {}).model ? html`<tr class="es-of"><th colspan="5" scope="colgroup">${first(r.model.replace(/_/g, " "))}</th></tr>` : null}<tr><td title=${r.name}>${soft(first(r.said))}${r.cells > 1 ? html` <span class="mut sm">${r.cells} cells</span>` : null}
          ${unsure(r) ? html` <span class="chip" title="Its band holds 0: the survey can't tell whether it does anything">could be 0</span>` : null}${r.why ? html`<small class="mut">${first(r.why)}</small>` : null}</td>
        <td class="es-band" aria-hidden="true"><${Band} r=${r} /></td><td class="r cnum mut">${range(r.before)}</td><td class="r cnum"><b>${said(r.value)}</b></td><td class="r cnum mut">${r.error === null ? "" : `±${said(SURE * r.error)}`}</td></tr>`)}</tbody></table></div>
    ${shown.length < rows.length ? html`<button class="link" onClick=${() => setAll(true)}>Show the other ${rows.length - shown.length}</button>` : null}</section>`;
}

// the band of a number around its fitted value, in the middle, with where it was; each row has a scale of its own
function Band({ r }) {
  if (r.error === null || r.value === null) return null;
  const was = (r.before[0] + r.before[1]) / 2, half = SURE * r.error, reach = 1.15 * Math.max(Math.min(Math.abs(was - r.value), 6 * half), half) || 1;
  const at = 50 + 50 * Math.max(-1, Math.min(1, (was - r.value) / reach));
  return html`<span><i style=${{ left: `${50 - 50 * half / reach}%`, width: `${100 * half / reach}%` }}></i><b></b><u style=${{ left: `${at}%` }}></u></span>`;
}

function Held({ rows }) {
  const why = new Map();
  for (const r of rows) { const [reason] = (r.why || "").split(":"); why.set(reason, [...(why.get(reason) || []), r]); }
  return html`<section class="card wide" aria-label="What stayed as it was"><h2>What stayed as it was</h2>
    ${[...why].map(([reason, those]) => html`<details class="summary"><summary>${first(reason) || "Held"} <span class="mut sm">${plural(those.length, "coefficient")}</span></summary>
      <ul class="es-held">${those.map((r) => html`<li title=${r.name}>${soft(first(r.said))} <span class="mono">${range(r.before)}</span>${(r.why || "").includes(":") ? html` <small class="mut">${r.why.split(":").slice(1).join(":").trim()}</small>` : null}</li>`)}</ul></details>`)}</section>`;
}
