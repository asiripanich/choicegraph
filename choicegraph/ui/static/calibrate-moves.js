// One entry of what may move in a calibration (calibrate-setup.js), or of what an estimation fits (estimate.js): which coefficients of a model, which of them move together, and how far.
// The patterns are those of the file, `name[segment/alternative]`; the chips under a pattern write it.
import { html, useEffect, useState } from "./vendor/preact-htm.js";
import { Box, first, Pick, plural, useSent } from "./common.js";
import { numberIn } from "./calibrate-targets.js";

const listed = (x) => x === undefined || x === null ? [] : Array.isArray(x) ? x : [x];
const single = (list) => list.length === 1 ? list[0] : list;
const textOf = (p) => typeof p === "string" ? p : `re: ${p.re}`;
const patternOf = (text) => /^re:/.test(text) ? { re: text.slice(3).trim() } : text;
const endless = (x) => typeof x === "string";  // ".inf": a limit nobody wrote
const signed = (x) => `${x > 0 ? "+" : x < 0 ? "\u2212" : ""}${Number(Math.abs(x).toFixed(3))}`;

// how the numbers move: the value of group:, what it means, and whether the coefficients have what it needs
const TOGETHER = [
  ["alt", "One for each alternative", (n) => n.alts], ["index,alt", "One for each alternative of each segment", (n) => n.alts && n.keys], ["index", "One for each segment", (n) => n.keys],
  ["name", "One for each name", () => true], ["each", "Each coefficient by itself", () => true], ["one", "All of them together", () => true]];
const groupOf = (g) => { const l = listed(g); return !l.length ? "one" : l.length === 3 ? "each" : ["name", "index", "alt"].filter((k) => l.includes(k)).join(",") || l[0]; };

// a pattern in its parts: the name, and for each of its keys the values it picks (null: any); null for one that chips can't write
function parts(text, names) {
  const m = /^([^[\]\s]+)(?:\[(.*)\])?$/.exec(text.trim()), known = m && names.find((n) => n.name === m[1]);
  if (!known) return null;
  const slots = [...known.keys, ...(known.alts.length ? [known.alts] : [])], given = m[2] === undefined ? [] : m[2].split("/");
  if (given.length && given.length !== slots.length) return null;
  const picks = slots.map((s, i) => !given.length || given[i].trim() === "*" ? null : given[i].split("|").map((v) => v.trim()));
  return picks.some((p, i) => p && p.some((v) => !slots[i].some((s) => s.value === v))) ? null : { known, slots, picks };
}
const written = (known, picks) => picks.every((p) => !p || !p.length) ? known.name : `${known.name}[${picks.map((p) => p && p.length ? p.join("|") : "*").join("/")}]`;

// picked: what it picks now, {error, cells, groups}; models: those of the run; read(model): its coefficients; save(entry); targets: those that it may
// follow, for a method that asks for that; free: an estimation's, whose numbers have no limit unless one is given, and may be all of a model's
export function MovesEntry({ entry: given, picked, models, read, save, drop, targets, free }) {
  const [entry, send] = useSent(given, save);
  const [names, setNames] = useState({});
  const [open, setOpen] = useState(null);  // the pattern whose chips show
  const [more, setMore] = useState(false);
  const [list, setList] = useState(false);
  const used = Object.keys(entry.rows || {});
  useEffect(() => { for (const m of used) if (!names[m]) read(m).then((got) => setNames((n) => ({ ...n, [m]: got.names })), () => {}); }, [used.join()]);
  const put = (change) => { const next = { ...entry, ...change }; for (const k of Object.keys(next)) if (next[k] === null || next[k] === undefined) delete next[k]; return send(next); };
  const patterns = (model, of) => put({ rows: { ...entry.rows, [model]: single(of) } });
  const has = { keys: used.some((m) => (names[m] || []).some((n) => n.keys.length)), alts: used.some((m) => (names[m] || []).some((n) => n.alts.length)) };
  const usual = free ? ["-.inf", ".inf"] : [-5, 5], ends = (pair) => (pair || [null, null]).map((x) => endless(x) ? null : x);
  const group = groupOf(entry.group), move = ends(entry.move || usual), bounds = ends(entry.bounds);
  const link = typeof entry.link === "string" ? { target: entry.link } : entry.link || {};
  const pair = (key, now, i) => async (v) => { const next = [...now]; next[i] = numberIn(v); await put({ [key]: next.every((x) => x === null) ? null : key === "move" ? next.map((x, k) => x ?? usual[k]) : next }); };
  const limit = (says) => html`<div><span>${free ? "Change by at most" : "By at most"}<small>${says}</small></span><span class="cs-pair"><${Box} class="cbox" aria-label="Lowest" value=${move[0] === null ? "" : String(move[0])} save=${pair("move", move, 0)} /> to <${Box} class="cbox" aria-label="Highest" value=${move[1] === null ? "" : String(move[1])} save=${pair("move", move, 1)} /></span></div>`;
  return html`<div class="cs-card" role="group" aria-label=${entry.name || `Coefficients of ${used.join(", ")}`}>
    ${used.map((model, m) => html`<div class="cs-card-head"><label class="cs-of">Coefficients of <select value=${model} disabled=${!models.length} onChange=${async (e) => { const to = e.target.value, got = await read(to); const pick = got.names.filter((n) => n.constant); setNames((n) => ({ ...n, [to]: got.names }));
          const { [model]: _, ...rest } = entry.rows; put({ rows: { ...rest, [to]: free ? "*" : single((pick.length ? pick : got.names.slice(0, 1)).map((n) => n.name)) }, name: entry.name === `${model} constant` ? `${to} constant` : entry.name }); }}>
        ${models.some((x) => x.name === model) ? null : html`<option value=${model}>${model}</option>`}${models.map((x) => html`<option value=${x.name}>${x.said}</option>`)}</select></label>
        ${drop && !m ? html`<button class="link right" onClick=${drop}>Take out</button>` : null}</div>
      ${listed(entry.rows[model]).map((p, i, all) => html`<${Pattern} key=${`${model}|${i}`} text=${textOf(p)} names=${names[model] || []} every=${free} open=${open === `${model}|${i}`} show=${(on) => setOpen(on ? `${model}|${i}` : null)}
        save=${(t) => patterns(model, all.map((x, k) => k === i ? patternOf(t) : x))} drop=${all.length > 1 ? () => patterns(model, all.filter((_, k) => k !== i)) : null} />`)}
      <button class="link" disabled=${!names[model]} onClick=${() => { const now = listed(entry.rows[model]).map(textOf), free = names[model].find((n) => !now.some((t) => t.split("[")[0] === n.name)) || names[model][0]; patterns(model, [...listed(entry.rows[model]), free.name]); }}>+ Another coefficient</button>`)}
    <div class="cs-rows">
      <label><span>They ${free ? "are fitted" : "move"}<small>How many separate coefficients the ${free ? "fit" : "search"} has.</small></span><select value=${group} onChange=${(e) => { const g = e.target.value; put({ group: g === "one" ? null : g.includes(",") ? g.split(",") : g }); }}>
        ${TOGETHER.filter(([id, , fits]) => id === group || fits(has)).map(([id, says]) => html`<option value=${id}>${says}</option>`)}${TOGETHER.some(([id]) => id === group) ? null : html`<option value=${group}>${group}</option>`}</select></label>
      ${free ? null : limit("From what each is now.")}
      ${targets ? html`<label><span>Follows the target<small>Each coefficient moves by the log of its own row of it.</small></span><select value=${link.target || ""} onChange=${(e) => put({ link: Object.keys(link).length > 1 ? { ...link, target: e.target.value } : e.target.value })}>
        ${link.target ? null : html`<option value="">pick one</option>`}${targets.map((t) => html`<option value=${t}>${t}</option>`)}</select></label>` : null}
      ${more ? html`${free ? limit("From what each is now. Empty: no limit.") : null}
        <div><span>The value itself stays between<small>Empty: no limit.</small></span><span class="cs-pair"><${Box} class="cbox" aria-label="Least value" value=${bounds[0] === null ? "" : String(bounds[0])} save=${pair("bounds", bounds, 0)} /> and <${Box} class="cbox" aria-label="Greatest value" value=${bounds[1] === null ? "" : String(bounds[1])} save=${pair("bounds", bounds, 1)} /></span></div>
        <label><span>Keep its sign<small>A negative coefficient stays negative.</small></span><input type="checkbox" checked=${Boolean(entry.keep_sign)} onChange=${(e) => put({ keep_sign: e.target.checked ? true : null })} /></label>
        <label><span>Called<small>In the report.</small></span><${Box} class="cbox wide" value=${entry.name || ""} save=${(v) => put({ name: v || null })} /></label>
        ${link.target ? html`<label><span>A higher coefficient means<small>For the rows it follows.</small></span><select value=${link.direction || "up"} onChange=${(e) => { const { direction, ...rest } = link; const next = e.target.value === "down" ? { ...rest, direction: "down" } : rest; put({ link: Object.keys(next).length > 1 ? next : next.target }); }}><option value="up">more of them</option><option value="down">fewer of them</option></select></label>` : null}` : null}
    </div>
    <div class="cs-card-foot">${!picked ? html`<span class="mut sm">Counting…</span>` : picked.error ? html`<span class="cs-why" role="alert">${first(picked.error)}</span>` :
      html`<button class="link" aria-expanded=${list ? "true" : "false"} onClick=${() => setList(!list)}><b>${plural(picked.cells, "coefficient")}</b>${free && picked.groups.length === picked.cells ? "" : ` in ${plural(picked.groups.length, "group")}`}</button>`}
      <button class="link" aria-expanded=${more ? "true" : "false"} onClick=${() => setMore(!more)}>${more ? "Fewer settings" : "More settings"}</button></div>
    ${list && picked && !picked.error ? html`<ul class="cs-groups">${picked.groups.map((g) => html`<li><b>${first(g.said)}</b> ${endless(g.lowest) && endless(g.highest) ? null : html`<span class="mut">${endless(g.lowest) ? "any" : signed(g.lowest)} to ${endless(g.highest) ? "any" : signed(g.highest)}</span>`}
      <span class="sm">${g.cells.slice(0, 12).map((c) => html`<span title=${c.name}>${c.said} <span class="mono">${Number(c.value.toFixed(4))}</span></span>`)}${g.cells.length > 12 ? html`<span class="mut">and ${g.cells.length - 12} more</span>` : null}</span></li>`)}</ul>` : null}
  </div>`;
}

// every: "*", all the coefficients of the model, can be picked too
export function Pattern({ text, names, every, open, show, save, drop }) {
  const at = parts(text, names), all = every && text.trim() === "*";
  const flip = (slot, value) => {
    const now = at.picks[slot] || [], next = now.includes(value) ? now.filter((v) => v !== value) : [...now, value];
    save(written(at.known, at.picks.map((p, k) => k === slot ? next : p)));
  };
  return html`<div class="cs-pattern"><div>
      ${at || all ? html`<${Pick} aria-label="Coefficient" value=${all ? "*" : at.known.name} save=${save}>${every ? html`<option value="*">Every coefficient</option>` : null}${[true, false].map((c) => { const those = names.filter((n) => n.constant === c); return those.length ? html`<optgroup label=${c ? "Constants" : "Other coefficients"}>${those.map((n) => html`<option value=${n.name}>${n.name}</option>`)}</optgroup>` : null; })}</${Pick}>` : null}
      <${Box} class="cbox wide mono" aria-label="The rows, as the file writes them" value=${text} save=${save} />
      ${at && at.slots.length ? html`<button class="link" aria-expanded=${open ? "true" : "false"} onClick=${() => show(!open)}>${open ? "Done" : "Which of them"}</button>` : null}
      ${drop ? html`<button class="link" aria-label=${`Take ${text} out`} onClick=${drop}>Take out</button>` : null}</div>
    ${open && at ? at.slots.map((slot, k) => html`<div class="cs-chips"><span class="mut sm">${k < at.known.keys.length ? "Segment" : "Alternative"}</span>
      <button class="cs-chip" aria-pressed=${at.picks[k] ? "false" : "true"} onClick=${() => save(written(at.known, at.picks.map((p, i) => i === k ? null : p)))}>All</button>
      ${slot.map((v) => html`<button class="cs-chip" title=${v.value} aria-pressed=${at.picks[k] && at.picks[k].includes(v.value) ? "true" : "false"} onClick=${() => flip(k, v.value)}>${v.said || v.value}</button>`)}</div>`) : null}
  </div>`;
}
