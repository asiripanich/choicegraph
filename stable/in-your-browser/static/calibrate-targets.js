// The targets of a calibration (calibrate-setup.js): the list to pick one from, and the card of one, a row for each value with
// what the model gives now beside the box for what it should give.
import { html, useRef, useState } from "./vendor/preact-htm.js";
import { Box, first, Pick, plural, soft, Tick } from "./common.js";

const neat = (x, digits = 12) => String(Number(Number(x).toPrecision(digits)));
export const numberIn = (text) => { const t = String(text ?? "").replace(/[%,\s]/g, ""); return t === "" || Number.isNaN(Number(t)) ? null : Number(t); };
// a value of the file as the box shows it, and what was typed as the file has it: shares are typed in percent
export const boxed = (text, share) => { const v = numberIn(text); return v === null ? String(text || "") : share ? neat((100 * v).toFixed(2)) : neat(v, 6); };
export const filed = (text, share) => { const v = numberIn(text); return v === null ? text.trim() : share ? neat(v / 100) : neat(v); };
// how far off is allowed: a number in the value's unit, or a share of the target ("5%")
const tolBoxed = (text, share) => String(text || "").includes("%") ? String(text) : boxed(text, share);
const tolFiled = (text, share) => !text.trim() ? "" : text.includes("%") ? `${neat(numberIn(text) ?? 0)}%` : filed(text, share);
export const shownValue = (v, share) => v === null || v === undefined ? "" : share ? `${(100 * v).toFixed(1)}%` : Math.abs(v) >= 1000 ? Math.round(v).toLocaleString("en-US") : neat(v, 4);

// ---------------------------------------------------------------------- one more
// offers: the decisions and summaries of a run; read(offer, more): one of them with its rows; add(target)
export function PickTarget({ offers, taken, read, add, close, title = "What should the model match?", named = "Add a target" }) {
  const [find, setFind] = useState("");
  const [offer, setOffer] = useState(null);
  const [where, setWhere] = useState("");
  const [by, setBy] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const match = (o) => `${o.said} ${o.says} ${o.of}`.toLowerCase().includes(find.trim().toLowerCase());
  const use = async () => {
    setBusy(true);
    const split = by.split(",").map((s) => s.trim()).filter(Boolean), stat = offer.kind === "stat" ? "by" : offer.kind === "share_of" ? "within" : "by";
    const more = { ...(where.trim() ? { where: offer.summary.where ? `(${offer.summary.where}) and (${where.trim()})` : where.trim() } : {}), ...(split.length ? { [stat]: [...(offer.summary[stat] || []), ...split] } : {}) };
    try {
      const got = await read(offer, more);
      const plain = offer.own && !Object.keys(more).length;
      const base = offer.name.replace(/\W+/g, "_"), known = new Set([...taken, ...offers.filter((o) => o.own).map((o) => o.name)]);
      let name = plain ? offer.name : base, k = 2;
      while (!plain && known.has(name)) name = `${base}_${k++}`;
      await add({ written: got.share ? { tolerance: 0.01 } : { tolerance: "5%" }, objective: true, ...got, name, own: plain, given: Boolean(offer.given) && plain, said: first(offer.said),
        rows: got.rows.map((r) => ({ target: "", tolerance: "", n: "", count: "", use: "", note: "", ...r })) });
    } catch (e) { setError(String(e.message || e)); }
    setBusy(false);
  };
  const row = (o) => html`<li><button aria-pressed=${offer === o ? "true" : "false"} disabled=${o.own && taken.includes(o.name)} onClick=${() => { setOffer(o); setError(null); }}><b>${first(o.said)}</b>
    <span>${o.says || [first(o.of), o.groups.length ? `by ${o.groups.join(", ").toLowerCase()}` : ""].filter(Boolean).join(" ")}</span>
    <em>${o.given ? "has its target already" : o.moved_by.length ? plural(o.rows, "row") : "no model moves it"}</em></button></li>`;
  const group = (name, those) => those.length ? html`<h4>${name}</h4><ul>${those.map(row)}</ul>` : null;
  const shown = offers.filter(match);
  return html`<div class="cs-pick" role="group" aria-label=${named}>
    <div class="cs-pick-head"><b>${title}</b>${offers.length > 8 ? html`<input type="search" placeholder="Find" aria-label="Find" value=${find} onInput=${(e) => setFind(e.target.value)} />` : null}${close ? html`<button class="link right" onClick=${close}>Close</button>` : null}</div>
    <div class="cs-list">${group("Choice models", shown.filter((o) => o.step))}${group("Summaries of the project", shown.filter((o) => !o.step))}${shown.length ? null : html`<p class="mut">Nothing of that name.</p>`}</div>
    ${offer ? html`<div class="cs-rows">
      ${offer.given ? html`<p class="mut">Its target is in <span class="mono">models/summaries.yaml</span>, for every calibration.</p>` : html`
      <label><span>Only where<small>Some of the rows, as the settings files write it. Empty: all of them.</small></span><input class="cbox wide mono" placeholder="tour_type == 'work'" value=${where} onInput=${(e) => setWhere(e.target.value)} /></label>
      <label><span>Apart by<small>A column, for targets of each group. Two with a comma between.</small></span><input class="cbox wide mono" placeholder="income_group" value=${by} onInput=${(e) => setBy(e.target.value)} /></label>`}
      ${error ? html`<div class="fit bad" role="alert">${error}</div>` : null}
      <div class="run-tools"><button class="btn strong" disabled=${busy} onClick=${use}>${busy ? "Counting…" : `Use ${first(offer.said)}`}</button></div></div>` : null}
  </div>`;
}

// ---------------------------------------------------------------------- one target
// t: as calibration_setup.py makes it; ops: rows(t, Map of row -> cells), key(t, key, value), drop(t); draft: not written yet, so
// that what is typed counts at once
export function TargetCard({ t, run, ops, draft, only }) {
  const [typed, setTyped] = useState(new Map());  // row -> its cells, not saved yet
  const [wide, setWide] = useState(t.has ? t.has.length > 0 : false);
  const [more, setMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const table = useRef(null);
  const share = t.share, from = t.surveyed, fixed = t.given || t.locked || t.counts || from;
  const cell = (r, k) => { const at = typed.get(r); return at && k in at ? at[k] : r[k] || ""; };
  const put = (cells) => {
    if (draft) { ops.rows(t, cells); return; }
    const next = new Map(typed);
    for (const [r, c] of cells) next.set(r, { ...next.get(r), ...c });
    setTyped(next);
  };
  const save = async () => { setBusy(true); if (await ops.rows(t, typed)) setTyped(new Map()); setBusy(false); };
  const paste = (r) => (e) => {  // a column copied from a spreadsheet fills the rows down from here
    const lines = e.clipboardData.getData("text").trim().split(/\r?\n/);
    if (lines.length < 2) return;
    e.preventDefault();
    const at = t.rows.indexOf(r), fractions = share && !e.clipboardData.getData("text").includes("%") && lines.every((l) => (numberIn(l.split("\t").pop()) ?? 0) <= 1);
    put(new Map(lines.slice(0, t.rows.length - at).map((l, k) => { const last = l.split("\t").pop(); return [t.rows[at + k], { target: fractions ? filed(last, false) : filed(last, share) }]; })));
  };
  const down = (e) => {
    if (e.key !== "Enter" && e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const all = [...table.current.querySelectorAll("input[data-target]")], to = all[all.indexOf(e.target) + (e.key === "ArrowUp" ? -1 : 1)];
    if (!to) return;
    e.preventDefault();
    e.stopPropagation();
    to.focus();
    to.select();
  };
  const values = t.rows.flatMap((r) => [r.model, numberIn(cell(r, "target"))]).filter((v) => v !== null && v !== undefined);
  const top = Math.max(...values.map(Math.abs), 1e-9), at = (v) => `${Math.min(100, 100 * Math.abs(v) / top)}%`;
  const parts = [];  // rows of several keys stand under the first ones
  for (const r of t.rows) {
    const head = r.said.slice(0, -1).join(", "), last = parts[parts.length - 1];
    if (last && last.head === head) last.rows.push(r); else parts.push({ head, rows: [r] });
  }
  const settings = t.given || !t.here && !draft ? t.settings || {} : { ...t.settings, ...t.written };
  const key = (k) => (v) => ops.key(t, k, v);
  const head = html`<tr><th>${first(t.of) || "Row"}</th><th class="r">Model now</th><th class="cs-bar" aria-hidden="true"></th><th class="r">Target${share ? ", %" : ""}</th>${wide ? html`<th class="r" title="How many observations the target rests on">Sample</th><th class="r" title="1 is one ${share ? "percentage point" : "of the value"}; 5% is a share of the target">May be off by</th><th>Use</th><th>Note</th>` : null}</tr>`;
  const line = (r) => {
    const target = numberIn(cell(r, "target")), name = r.said.join(", "), used = !/^(no|false|0)$/i.test(cell(r, "use"));
    const box = (k, label, shown, write, cls) => html`<td class=${`cs-cell${typed.get(r) && k in typed.get(r) ? " new" : ""}`} data-name=${label}>${fixed ? html`<span class="mono">${t.counts && k === "target" ? shownValue(target, share) : shown(cell(r, k), share)}</span>` :
      html`<${Box} class=${`cbox ${cls || ""}`} aria-label=${`${label} of ${name}`} data-target=${k === "target" ? "" : null} inputmode=${k === "note" ? "text" : "decimal"} value=${shown(cell(r, k), share)} save=${async (v) => put(new Map([[r, { [k]: write(v, share) }]]))}
        onPaste=${k === "target" ? paste(r) : null} onKeyDownCapture=${k === "target" ? down : null} />`}</td>`;
    return html`<tr class=${used ? "" : "mut"}><td>${first(r.said[r.said.length - 1] || t.said || t.name)}</td><td class="r mono">${shownValue(r.model, share)}</td>
      <td class="cs-bar" aria-hidden="true"><span>${r.model !== null && r.model !== undefined ? html`<i style=${{ width: at(r.model) }}></i>` : null}${target !== null ? html`<b style=${{ left: at(target) }}></b>` : null}</span></td>
      ${box("target", "Target", boxed, filed)}
      ${wide ? html`${box("n", "Sample", (v) => v, (v) => v.replace(/,/g, ""))}${box("tolerance", "May be off by", tolBoxed, tolFiled)}
        <td class="cs-cell" data-name="Use"><input type="checkbox" aria-label=${`Use the target of ${name}`} checked=${used} disabled=${fixed} onChange=${(e) => put(new Map([[r, { use: e.target.checked ? "" : "no" }]]))} /></td>${box("note", "Note", (v) => v, (v) => v, "note")}` : null}</tr>`;
  };
  const sum = (rows) => { const given = rows.map((r) => numberIn(cell(r, "target"))).filter((v) => v !== null); return given.length > 1 && share ? { all: given.length === rows.length, sum: given.reduce((a, b) => a + b, 0) } : null; };
  const total = (rows) => {
    const s = sum(rows);
    if (!s) return null;
    const off = s.sum > 1.000001 || s.all && s.sum < 0.9995;
    return html`<tr class=${`cs-total${off ? " off" : ""}`}><td colspan="3">${s.all ? "Targets add up to" : "Targets so far add up to"}</td><td class="r mono">${neat((100 * s.sum).toFixed(2))}%</td>${wide ? html`<td colspan="4"></td>` : null}</tr>`;
  };
  const about = [t.summary && t.summary.where && html`only where <span class="mono">${t.summary.where}</span>`, t.groups && t.groups.length && `by ${t.groups.join(", ").toLowerCase()}`].filter(Boolean);
  return html`<div class="cs-card" role="group" aria-label=${`Target ${t.name}`}>
    <div class="cs-card-head"><h3>${first(t.said || t.name)}</h3>${about.length ? html`<span class="mut sm">${about.map((a, i) => html`${i ? ", " : ""}${a}`)}</span>` : null}${t.objective === false || settings.objective === false ? html`<span class="chip">only reported</span>` : null}
      ${only && !draft ? null : html`<button class="link right" onClick=${() => ops.drop(t)}>Take out</button>`}</div>
    ${t.error ? html`<div class="fit bad">${t.error}</div>` : null}
    ${t.no_model ? html`<p class="mut sm">Run ${run} cannot say what the model gives here: ${t.no_model}</p>` : null}
    ${from ? html`<p class="mut">Worked out from the survey when it starts.</p>` : t.rows.length ? html`<div class="cs-table"><table ref=${table} class=${wide ? "wide" : ""}><thead>${head}</thead>
      ${parts.map((p) => html`<tbody>${p.head ? html`<tr class="cs-group"><th colspan=${wide ? 8 : 4}>${p.head}</th></tr>` : null}${p.rows.map(line)}${total(p.rows)}</tbody>`)}</table></div>` : null}
    ${t.more ? html`<p class="mut sm">and ${plural(t.more, "row")} more, in the file</p>` : null}
    ${typed.size ? html`<div class="cs-save"><button class="btn strong" disabled=${busy} onClick=${save}>Save ${plural(typed.size, "row")}</button><button class="btn" onClick=${() => setTyped(new Map())}>Forget them</button></div>` : null}
    ${fixed && t.file ? html`<p class="mut sm">In <span class="mono">${soft(t.file)}</span>, ${t.locked ? "of a project that this one extends" : t.counts ? "with the roads that each was counted on" : "for every calibration"}.</p>` : null}
    <div class="cs-card-foot">${t.given || !draft && !t.here && !from ? html`<span class="mut sm">Close enough within ${tolSaid(settings.tolerance, share)}</span>` :
      html`<${Tolerance} value=${settings.tolerance} share=${share} save=${key("tolerance")} />`}
      ${from || fixed ? null : html`<button class="link" aria-expanded=${wide ? "true" : "false"} onClick=${() => setWide(!wide)}>${wide ? "Fewer columns" : "Samples and notes"}</button>`}
      ${t.given ? null : html`<button class="link" aria-expanded=${more ? "true" : "false"} onClick=${() => setMore(!more)}>${more ? "Fewer settings" : "More settings"}</button>`}</div>
    ${more ? html`<div class="cs-rows">
      <label><span>Where the numbers come from</span><${Box} class="cbox wide" placeholder="household travel survey, 2023" value=${settings.source || ""} save=${key("source")} /></label>
      <label><span>Counts for<small>Its weight beside the other targets.</small></span><${Box} class="cbox" placeholder="1" value=${t.weight === 1 && !(t.written || {}).weight ? "" : String((t.written || {}).weight ?? t.weight ?? "")} save=${(v) => ops.key(t, "weight", numberIn(v))} /></label>
      <label><span>How a gap counts</span><${Pick} value=${settings.loss || t.loss || "squared"} save=${(v) => ops.key(t, "loss", v === "squared" ? null : v)}><option value="squared">squared: large gaps first</option><option value="absolute">as it is</option></${Pick}></label>
      <label><span>Only report it<small>Shown before and after, and not aimed at.</small></span><${Tick} value=${t.objective === false || (t.written || {}).objective === false} save=${(on) => ops.key(t, "objective", on ? false : null)} /></label>
      ${draft || t.here ? html`<label><span>Hold a small sample to its own error<small>A row with a sample is held no tighter than twice its sampling error.</small></span><${Tick} value=${settings.widen !== false} save=${(on) => ops.key(t, "widen", on ? null : false)} /></label>` : null}
    </div>` : null}
  </div>`;
}

const tolSaid = (v, share) => v === undefined || v === null ? "" : String(v).includes("%") ? `${v} of the target` : share ? `${neat(100 * v)} percentage points` : neat(v, 6);

function Tolerance({ value, share, save }) {
  const relative = String(value ?? "").includes("%"), shown = relative ? String(value).replace("%", "") : boxed(value, share);
  const put = (text, rel) => { const v = numberIn(text); return v === null ? null : save(rel ? `${neat(v)}%` : Number(share ? neat(v / 100) : neat(v))); };
  return html`<span class="cs-tol">Close enough within <${Box} class="cbox" inputmode="decimal" aria-label="Close enough within" value=${shown} save=${async (v) => put(v, relative)} />
    <${Pick} aria-label="Of what" value=${relative ? "rel" : "abs"} save=${(v) => put(shown || "5", v === "rel")}><option value="abs">${share ? "percentage points" : "in its own unit"}</option><option value="rel">% of the target</option></${Pick}></span>`;
}
