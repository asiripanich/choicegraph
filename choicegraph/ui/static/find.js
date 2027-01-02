// "Find a value", a page of the Scenarios screen: one number to change, one result to watch and what that is to be. The model runs
// until it is there (`choicegraph find`). While it does, and afterwards, the page shows each run as a point of a curve, and the
// answer, which can be kept as a scenario. What a search found is in its folder in runs/ (ui/find.py); this page keeps nothing.
import { html, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, plural, soft, useKept } from "./common.js";
import { axis } from "./compare-numbers.js";
import { useStart, useWould } from "./run-preview.js";
import { tall, Visual } from "./visual.js";

const EMPTY = { what: "", table: "", picked: [], value: "", is: "", low: "", high: "", within: "", runs: "", more: false, again: false };
const FIRST = 3;  // runs that go at the same time at the start

// ---------------------------------------------------------------------- numbers in words
const minus = (text) => text.replace(/-(?=[\d.])/g, "\u2212");
const digits = (v, most) => v.toLocaleString("en", { maximumFractionDigits: most });
// a result: a share in percent, a count whole, a mean with four figures
export const shown = (v, value) => value === "share" ? `${digits(100 * v, 2)}%` : value === "count" || Math.abs(v) >= 1000 ? digits(v, 0) : minus(String(Number(v.toPrecision(4))));
const signed = (v, text) => `${v > 0 ? "+" : v < 0 ? "\u2212" : ""}${text}`;
const isPercent = (goal) => /^[+\-\u2212].*%$/.test(goal.trim());
// how far a result is from the base, as the goal says it
const change = (y, it) => isPercent(it.is) && it.base ? signed(y - it.base, `${Math.abs(100 * (y / it.base - 1)).toFixed(2)}%`) :
  it.value === "share" ? signed(y - it.base, `${Math.abs(100 * (y - it.base)).toFixed(2)} points`) : signed(y - it.base, shown(Math.abs(y - it.base), it.value));
const figures = (v) => minus(String(Number(v.toPrecision(4))));
const nameOf = (id) => id.slice(id.indexOf("/") + 1);

// ---------------------------------------------------------------------- the rows of a table, as `--until` names them
// picked: of each part of the rows' names the keys that count, none for all of them
function patternOf(table, picked) {
  const parts = table.parts.map(({ choices }, i) => {
    const mine = picked[i] || [];
    if (!mine.length) return "*";
    const nests = [...new Set(choices.map((c) => c.nest).filter(Boolean))].filter((n) => choices.every((c) => c.nest !== n || mine.includes(c.key)));
    const rest = choices.filter((c) => mine.includes(c.key) && !nests.includes(c.nest)).map((c) => c.key);
    return nests.length === 1 && !rest.length ? nests[0] : mine.join("|");
  });
  if (table.bins) parts.push("*");
  return parts.length ? `${table.name}[${parts.join("/")}]` : table.name;
}
// and back again, for a search that is there
function pickedOf(table, until) {
  const inside = /\[(.*)\]$/.exec(until);
  if (!inside) return [];
  const parts = inside[1].split("/");
  const fits = (text, c) => text.split("|").some((p) => new RegExp(`^${p.trim().split("*").map((x) => x.replace(/[.+?^${}()|[\]\\]/g, "\\$&")).join(".*")}$`).test(c));
  return table.parts.map(({ choices }, i) => {
    const text = parts[i] || "*";
    if (text === "*") return [];
    const mine = choices.filter((c) => fits(text, c.key));
    return (mine.length ? mine : choices.filter((c) => fits(text, c.nest))).map((c) => c.key);
  });
}
const rowsOf = (table, picked) => table.rows.filter((r) => table.parts.every(({ choices }, i) => !(picked[i] || []).length || picked[i].includes(choices[r.at[i]].key)));
const addsUp = (value) => ["count", "share", "sum"].includes(value);
// the result in the base, null where the rows can't be added up
const baseOf = (table, picked, value) => {
  const rows = rowsOf(table, picked);
  return !rows.length || rows.length > 1 && !addsUp(value) ? null : rows.reduce((sum, r) => sum + (r.of[value] || 0), 0);
};
// what a goal is, for a base; null while it can't be read
function goalOf(text, base, value) {
  const found = /^([+\-\u2212]?)\s*([\d,]*\.?\d+)\s*(%?)$/.exec(text.trim());
  if (!found || base === null) return null;
  const n = Number(found[2].replace(/,/g, "")) * (found[1] === "\u2212" || found[1] === "-" ? -1 : 1);
  if (!found[1]) return found[3] ? value === "share" ? n / 100 : null : n;
  return found[3] ? base * (1 + n / 100) : base + n;
}

// ---------------------------------------------------------------------- the page
// name: the search that shows, "" for a new one; reads: changes with the project's files; post(edit): writes one; run(scenario): the
// Run form with it; go(name): to a search, "" to a new one, null to the scenarios
export function FindPage({ name, reads, post, notices, run, go, toRuns }) {
  return html`<main class="page fnd">${notices}<div class="fnd-in">
    <button class="link fnd-back" onClick=${() => go(null)}>‹ Scenarios</button>
    <h1>Goal seek</h1><p class="mut">The model runs with one value changed until a result reaches your goal.</p>
    ${name ? html`<${Search} key=${name} name=${name} reads=${reads} post=${post} run=${run} go=${go} />` : html`<${Ask} reads=${reads} go=${go} toRuns=${toRuns} />`}
  </div></main>`;
}

function Ask({ reads, go, toRuns }) {
  const [start, setStart] = useState(null);
  const [error, setError] = useState(null);
  const [form, setForm] = useKept("find form", EMPTY);
  useEffect(() => {
    let stop = false;
    api("find/start").then((s) => { if (!stop) { setStart(s); setError(null); } }, (e) => { if (!stop && !e.stopped) setError(String(e.message || e)); });
    return () => { stop = true; };
  }, [reads]);
  if (!start) return html`<p class="loading">${error || "Reading the tables of the run…"}</p>`;
  if (start.why) return html`<div class="fit plain"><p>A search starts from a run of the project as it is, and there is none that can be read: ${start.why}</p>
    <div class="run-tools"><button class="btn strong" onClick=${toRuns}>Go to Run</button></div></div>`;
  return html`<div class="fnd-cols"><${Form} start=${start} form=${form} setForm=${setForm} go=${go} reads=${reads} /><${Earlier} searches=${start.searches} go=${go} /></div>`;
}

function Earlier({ searches, go }) {
  return html`<section class="fnd-right">
    ${searches.length ? html`<h2>Searches so far</h2><ul class="fnd-list">${searches.map((s) => html`<li key=${s.name}><button onClick=${() => go(s.name)}>
      <b class="mono">${soft(nameOf(s.knob))}</b><span><span class="mono">${soft(s.until)}</span> ${minus(s.is)}</span>
      <em>${s.end ? s.end.how === "met" ? figures(s.end.best.x) : "no value" : "not ended"}</em></button></li>`)}</ul>` : html`<${Picture} />`}</section>`;
}

// how it goes, before there is a search to show
const Picture = () => html`<h2>How it goes</h2><ol class="fnd-how"><li>Three values run at the same time, spread evenly between your two.</li>
  <li>A curve through the results says which value to try next. It runs, and the curve is drawn again.</li>
  <li>It ends when the result is near enough. The answer is a value that was run, with the range that chance leaves it.</li></ol>`;

function Form({ start, form, setForm, go, reads }) {
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const put = (more) => { setError(null); setForm({ ...form, ...more }); };
  const set = (k) => (e) => put({ [k]: e.target.value });
  const number = start.numbers.find((n) => n.name === form.what || n.id === form.what);
  const skim = !number && start.scales && (start.skims.includes(form.what) || form.what.includes("*"));
  const own = number ? number.base : skim ? String(start.times[form.what] === undefined ? 1 : start.times[form.what]) : "";
  const pick = (what) => {  // with limits on both sides of the project's own value
    const n = start.numbers.find((x) => x.name === what), is = n ? Number(n.base) : start.skims.includes(what) || what.includes("*") ? 1 : NaN;
    put({ what, ...(is > 0 ? { low: String(Number((is / 2).toPrecision(4))), high: String(Number((is * 2).toPrecision(4))) } : { low: "", high: "" }) });
  };
  const table = start.tables.find((t) => t.name === form.table);
  const value = table ? table.values.includes(form.value) ? form.value : table.values[0] : "";
  const base = table ? baseOf(table, form.picked, value) : null, goal = table ? goalOf(form.is, base, value) : null;
  // no row ticked is every row, which says something of a summary only: all the choices of a model are always as many
  const chosen = table && (table.rows.length === 1 || form.picked.some((p) => p && p.length) || !table.model && value !== "share" && addsUp(value));
  const whole = form.what && table && chosen && form.is.trim() && form.low.trim() && form.high.trim();
  const ask = whole ? { find: { what: number ? number.id : form.what.trim(), low: form.low, high: form.high, until: patternOf(table, form.picked), value: value === table.values[0] ? "" : value,
    is: form.is.replace(/\s/g, ""), within: form.within, runs: form.runs, again: form.again } } : null;
  const { would, wrong, sure } = useWould(ask, reads);
  const name = would ? Object.values(would.saves)[0] : "";
  const begin = async () => {
    setBusy(true);
    try { await api("run", ask); go(name); } catch (e) { setError(String(e.message || e)); setBusy(false); }
  };
  const off = busy || !ask || Boolean(wrong), press = useStart(ask, sure, off, begin);
  const nest = (choices, i, n) => { const its = choices.filter((c) => c.nest === n).map((c) => c.key), all = its.every((k) => (form.picked[i] || []).includes(k)); toggle(i, its, !all); };
  const toggle = (i, keys, on) => {
    const picked = table.parts.map((_, k) => form.picked[k] || []);
    picked[i] = on ? [...picked[i].filter((k) => !keys.includes(k)), ...keys] : picked[i].filter((k) => !keys.includes(k));
    put({ picked });
  };
  const chip = (on, press, label, group) => html`<button class=${`fnd-chip${group ? " group" : ""}`} aria-pressed=${on ? "true" : "false"} onClick=${press}>${label}</button>`;
  const group = (label, its) => its.length ? html`<optgroup label=${label}>${its.map((t) => html`<option value=${t.name}>${t.said}</option>`)}</optgroup>` : null;
  return html`<section class="fnd-form" aria-label="What to find">
    <label class="fnd-row"><span>Change</span><span><input class="fnd-box mono" aria-label="Change" list="fnd-numbers" value=${form.what} placeholder="a constant, or skims as *_FAR" onInput=${(e) => pick(e.target.value)} />
      <datalist id="fnd-numbers">${start.numbers.map((n) => html`<option value=${n.name}>${n.says || n.base}</option>`)}${start.skims.map((n) => html`<option value=${n}>a skim, multiplied by the value</option>`)}</datalist>
      ${own ? html`<small>${number ? `${own} now${number.says ? `, ${number.says}` : ""}` : `read times ${own} now`}</small>` : null}</span></label>
    <label class="fnd-row"><span>Until</span><span><select class="fnd-box" aria-label="Until" value=${form.table} onChange=${(e) => put({ table: e.target.value, picked: [], value: "" })}>
      <option value="">a result…</option>${group("Summaries", start.tables.filter((t) => !t.model))}${group("What each model chose", start.tables.filter((t) => t.model))}</select>
      ${table && table.says ? html`<small>${table.says}</small>` : null}</span></label>
    ${table && table.values.length > 1 ? html`<div class="fnd-row"><span></span><div class="segs framed" role="group" aria-label="What to watch">${table.values.map((v) => html`<button class=${`seg${v === value ? " on" : ""}`} aria-pressed=${v === value ? "true" : "false"} onClick=${() => put({ value: v })}>${VALUES[v] || v}</button>`)}</div></div>` : null}
    ${table ? table.parts.map((part, i) => { const nests = [...new Map(part.choices.filter((c) => c.nest).map((c) => [c.nest, c.nest_said]))], mine = form.picked[i] || [];
      return html`<div class="fnd-row" key=${`${table.name} ${i}`}><span>${part.said}</span><div class="fnd-chips" role="group" aria-label=${part.said}>
        ${nests.length > 1 ? html`<p>${nests.map(([n, says]) => chip(part.choices.every((c) => c.nest !== n || mine.includes(c.key)), () => nest(part.choices, i, n), says, true))}</p>` : null}
        <p>${part.choices.map((c) => chip(mine.includes(c.key), () => toggle(i, [c.key], !mine.includes(c.key)), c.said))}</p></div></div>`; }) : null}
    <label class="fnd-row"><span>Is</span><span><input class="fnd-box" aria-label="Is" value=${form.is} placeholder=${value === "share" ? "\u22122%, or 12%" : "\u22125%, or +2,000"} onInput=${set("is")} />
      ${chosen && base !== null ? html`<small>${shown(base, value)} now${goal === null ? "" : `, so ${shown(goal, value)}`}</small>` : html`<small>a change from now, or the value itself</small>`}</span></label>
    <div class="fnd-row"><span>Between</span><span class="fnd-two"><input class="fnd-box mono" aria-label="The lowest value" inputmode="decimal" value=${form.low} onInput=${set("low")} /> and <input class="fnd-box mono" aria-label="The highest value" inputmode="decimal" value=${form.high} onInput=${set("high")} /></span></div>
    <button class="r-fold" aria-expanded=${form.more ? "true" : "false"} onClick=${() => setForm({ ...form, more: !form.more })}><i aria-hidden="true">${form.more ? "▾" : "▸"}</i> How near, and how many runs</button>
    ${form.more ? html`<label class="fnd-row"><span>Near enough</span><span><input class="fnd-box" aria-label="Near enough" value=${form.within} placeholder="a hundredth of the way there" onInput=${set("within")} /><small>0.1%, or a number such as 500</small></span></label>
      <label class="fnd-row"><span>Runs at most</span><span><input class="fnd-box" inputmode="numeric" value=${form.runs} placeholder="10" onInput=${set("runs")} /></span></label>
      <label class="fnd-again"><input type="checkbox" checked=${form.again} onChange=${(e) => put({ again: e.target.checked })} /> Make runs again that are there already</label>` : null}
    ${wrong && ask ? html`<div class="fit bad" role="alert">${minus(wrong)}</div>` : null}${error ? html`<div class="fit bad" role="alert">${error}</div>` : null}
    <div class="run-tools"><button class="btn strong" disabled=${off} onClick=${press}>Start the search</button></div>
    ${would && ask && !wrong ? html`<div class="r-cmd">${plural(FIRST, "run")} at the same time, then one by one, ${would.runs} at most. The same from a shell: ${would.commands.map((c) => html`<code>${c}</code>`)}</div>` : null}</section>`;
}
const VALUES = { count: "How many", share: "Share", sum: "Sum", mean: "Average", min: "Least", max: "Most" };

// ---------------------------------------------------------------------- one search
function Search({ name, reads, post, run, go }) {
  const [it, setIt] = useState(null);
  const [error, setError] = useState(null);
  const [asks, setAsks] = useState(0);  // counts the times it was asked for again here
  const [, setForm] = useKept("find form", EMPTY);
  useEffect(() => {
    let stop = false, timer = null;
    const ask = async () => {
      try {
        const got = await api(`find/search?name=${encodeURIComponent(name)}`);
        if (stop) return;
        setIt(got);
        setError(null);
        if (got.going) timer = setTimeout(ask, 1000);
      } catch (e) { if (!stop && !e.stopped) setError(String(e.message || e)); }
    };
    ask();
    return () => { stop = true; clearTimeout(timer); };
  }, [name, reads, asks]);
  if (!it) return html`<p class=${error ? "error" : "loading"}>${error || "Reading the search…"}</p>`;
  const again = async () => {  // what it was asked, once more: the runs that are there are used
    try {
      await api("run", { find: { what: it.knob, low: String(it.between[0]), high: String(it.between[1]), until: it.until, value: it.value, is: it.is, within: it.within || "" } });
      setAsks(asks + 1);
    } catch (e) { setError(String(e.message || e)); }
  };
  const other = async () => {  // the form, as this one was asked
    try {
      const start = await api("find/start"), table = start.tables.find((t) => t.name === it.until.replace(/\[.*$/, ""));
      setForm({ ...EMPTY, what: nameOf(it.knob), table: table ? table.name : "", picked: table ? pickedOf(table, it.until) : [], value: it.value, is: minus(it.is), low: String(it.between[0]), high: String(it.between[1]), within: it.within || "" });
      go("");
    } catch (e) { setError(String(e.message || e)); }
  };
  if (!it.knob) return html`<div class="fnd-state">${it.going ? html`<p role="status">Reading the project and the run that it starts from…</p>` : html`<div class="fit bad" role="alert">${it.why || "It stopped before its first run."}</div>`}
    <p><button class="btn" onClick=${() => go("")}>${it.going ? "Another search" : "Back to the form"}</button></p></div>`;
  const end = it.going ? null : it.end, made = it.points.filter((p) => !p.own);
  return html`<div class="fnd-cols"><section class="fnd-form">
      <dl class="fnd-asked"><dt>Change</dt><dd class="mono">${soft(nameOf(it.knob))}</dd><dt>Until</dt><dd><span class="mono">${soft(it.until)}</span></dd><dt>Is</dt><dd>${minus(it.is)}${/^[+-]/.test(it.is) ? `, ${shown(it.goal, it.value)}` : ""}</dd><dt>Between</dt><dd>${figures(it.between[0])} and ${figures(it.between[1])}</dd></dl>
      <div aria-live="polite">${it.going ? html`<${Going} it=${it} n=${made.length} />` : end ? html`<${Answer} it=${it} end=${end} n=${made.length} />` :
        html`<div class="fit bad">${it.why ? it.why : "It was stopped."}</div>`}</div>
      ${error ? html`<div class="fit bad" role="alert">${error}</div>` : null}
      <div class="run-tools">${it.going ? html`<button class="btn" onClick=${() => api("stop", { name }).then(() => setAsks(asks + 1), (e) => setError(String(e.message || e)))}>Stop</button>` : html`
        ${end && end.how === "met" ? html`<${Keep} it=${it} post=${post} run=${run} go=${go} done=${() => setAsks(asks + 1)} />` : null}
        ${!end ? html`<button class="btn strong" onClick=${again}>Go on</button>` : null}
        <button class=${end && end.how === "met" ? "link" : "btn"} onClick=${other}>Ask for something else</button>`}</div></section>
    <section class="fnd-right" data-visual="fill"><${Visual} name=${`${nameOf(it.knob)} against ${it.until}`} side /><${Curve} it=${it} end=${end} />${it.points.length > 1 ? html`<${Runs} it=${it} end=${end} />` : null}</section></div>`;
}

const and = (all) => all.length > 1 ? `${all.slice(0, -1).join(", ")} and ${all[all.length - 1]}` : all[0];

function Going({ it, n }) {
  const now = it.next || [];
  return html`<div class="fnd-state"><p role="status"><i class="fnd-dot" aria-hidden="true"></i>${!now.length ? "Choosing the next value…" : now.length > 1 ? `Runs ${and(now.map((_, k) => n + k + 1))} go, at ${and(now.map(figures))}` : `Run ${n + 1} goes, at ${figures(now[0])}`}</p></div>`;
}

// whether chance alone could put the answer almost anywhere between the limits
const isWide = ({ end, between: [low, high] }) => end.low !== null && end.high - end.low > (high - low) / 2;

function Answer({ it, end, n }) {
  const { best } = end, gives = `${shown(best.y, it.value)}, ${change(best.y, it)}`;
  const took = html`<p class="mut">${plural(n, "run")}${it.made < n ? `, ${n - it.made} of them there before` : ""}${it.seconds ? `, ${it.seconds < 100 ? `${Math.round(it.seconds)} seconds` : `${Math.round(it.seconds / 60)} minutes`}` : ""}</p>`;
  if (end.how === "met") return html`<div class="fnd-answer"><strong>${figures(best.x)}</strong>
    <p>${end.low === null ? "" : `between ${figures(end.low)} and ${figures(end.high)}, `}now ${figures(it.own)}</p><p>gives ${gives}</p>${took}
    ${isWide(it) ? html`<p class="fnd-wide">Chance leaves it this wide with so few households. A run of more of them says it closer.</p>` : null}</div>`;
  const why = {
    short: html`<b>No value between ${figures(it.between[0])} and ${figures(it.between[1])} gives it.</b> The nearest is ${figures(best.x)}, which gives ${gives}.`,
    several: html`<b>More than one value gives it:</b> about ${and(end.crossings.map((c) => figures(c[2])))}. Look again on the two sides of the one that you want.`,
    jumps: html`<b>The result jumps over it</b> between ${end.crossings.length ? `${figures(end.crossings[0][0])} and ${figures(end.crossings[0][1])}` : ""}. No value gives it.`,
    tired: html`<b>Not there in ${plural(n, "run")}.</b> It lies between ${end.crossings.length ? `${figures(end.crossings[0][0])} and ${figures(end.crossings[0][1])}` : ""}. Allow more runs, and it goes on from these.`,
  };
  return html`<div class="fnd-answer none"><p>${why[end.how]}</p>${took}</div>`;
}

function Keep({ it, post, run, go, done }) {
  const best = it.end.best.x;
  const [name, setName] = useState(null);  // null: it is not being kept
  const usual = `${nameOf(it.knob).replace(/[^A-Za-z0-9]+/g, "_").replace(/^_|_$/g, "")}_${String(best).replace(/^-/, "minus_").replace(".", "_")}`;
  const box = useRef(null);
  useEffect(() => { if (name !== null && box.current) box.current.select(); }, [name === null]);
  if (it.kept.length) return html`<p class="fnd-kept"><span class="fits">✓</span> Kept as <span class="mono">${soft(it.kept[0])}</span></p><button class="btn strong" onClick=${() => run(it.kept[0])}>Run it</button><button class="btn" onClick=${() => go(null)}>See it in the sheet</button>`;
  if (name === null) return html`<button class="btn strong" onClick=${() => setName(usual)}>Keep it as a scenario</button>`;
  const save = async () => { if (await post({ op: "keep_found", name: it.name, scenario: name.trim() })) done(); };
  return html`<span class="fnd-name"><input ref=${box} class="fnd-box mono" aria-label="Name of the scenario" value=${name} onInput=${(e) => setName(e.target.value)}
      onKeyDown=${(e) => { if (e.key === "Enter") save(); if (e.key === "Escape") setName(null); }} /><button class="btn strong" disabled=${!name.trim()} onClick=${save}>Keep it</button><button class="link" onClick=${() => setName(null)}>Cancel</button></span>`;
}

// ---------------------------------------------------------------------- the runs
function Runs({ it, end }) {
  let k = 0;
  return html`<table class="fnd-runs"><thead><tr><th>Run</th><th class="r mono">${soft(nameOf(it.knob))}</th><th class="r">Result</th><th class="r">Beside now</th></tr></thead><tbody>
    ${it.points.map((p) => { const best = end && end.how === "met" && !p.own && p.x === end.best.x; return html`<tr class=${best ? "best" : ""}><td>${p.own ? "now" : k += 1}</td><td class="r">${figures(p.x)}</td>
      <td class="r">${shown(p.y, it.value)}${p.low === null || p.own ? null : html`<small> ± ${shown((p.high - p.low) / 2, it.value)}</small>`}</td><td class="r">${p.own ? "" : change(p.y, it)}</td></tr>`; })}</tbody></table>`;
}

const HIGH = 280, LEFT = 62, RIGHT = 14, TOP = 26, FOOT = 44;

// The results over the values that were run, the goal as a dashed line, and the range of the answer as a band
function Curve({ it, end }) {
  const box = useRef(null);
  const [width, setWidth] = useState(0), deep = box.current ? tall(box.current, HIGH) : HIGH;
  useLayoutEffect(() => {
    const see = () => { if (box.current) setWidth(box.current.clientWidth); };
    see();
    const eye = new ResizeObserver(() => requestAnimationFrame(see));  // the next picture: the chart changes the height of its own box
    eye.observe(box.current);
    return () => eye.disconnect();
  }, []);
  const percent = isPercent(it.is) && it.base, share = it.value === "share";
  const of = (y) => percent ? 100 * (y / it.base - 1) : share ? 100 * y : y;  // what the axis at the left counts
  const points = [...it.points].sort((a, b) => a.x - b.x), going = it.next || [];
  const ys = [...points.flatMap((p) => p.low === null ? [p.y] : [p.low, p.high]), it.goal, it.base].map(of);
  const xs = [...points.map((p) => p.x), ...it.between];
  const pad = (Math.max(...ys) - Math.min(...ys) || 1) * 0.06;
  const vy = axis(Math.min(...ys) - pad, Math.max(...ys) + pad, 5), vx = axis(Math.min(...xs), Math.max(...xs), Math.max(3, Math.min(7, Math.floor(width / 80))));
  const X = (x) => LEFT + (x - vx.a) / (vx.b - vx.a) * (width - LEFT - RIGHT), Y = (y) => TOP + (vy.b - of(y)) / (vy.b - vy.a) * (deep - TOP - FOOT);
  const flat = (v) => TOP + (vy.b - v) / (vy.b - vy.a) * (deep - TOP - FOOT);
  const made = it.points.filter((p) => !p.own), number = (p) => made.indexOf(p) + 1;
  const inside = (x) => Math.min(width - RIGHT, Math.max(LEFT, x));
  const best = end && end.how === "met" ? end.best : null, isBest = (p) => best && !p.own && p.x === best.x;
  const goalRight = X(vx.b) - 4, crowded = points.some((p) => X(p.x) > goalRight - 60 && Math.abs(Y(p.y) - Y(it.goal)) < 22);
  const says = `${nameOf(it.knob)} against ${it.until}: ${points.map((p) => `${figures(p.x)} gives ${shown(p.y, it.value)}`).join(", ")}. The goal is ${shown(it.goal, it.value)}.`;
  return html`<div class="fnd-curve" ref=${box}>${width ? html`<svg width=${width} height=${deep} role="img" aria-label=${says}>
    <text class="ax" x="0" y="11"><tspan class="mono">${it.until.length > width / 9 ? `${it.until.slice(0, Math.floor(width / 9))}…` : it.until}</tspan>${percent && width > 420 ? ", beside now" : ""}</text>
    ${vy.ticks.map((t) => html`<line class="grid" x1=${LEFT} x2=${width - RIGHT} y1=${flat(t)} y2=${flat(t)} /><text class="ax" x=${LEFT - 8} y=${flat(t) + 4} text-anchor="end">${percent ? `${signed(t, digits(Math.abs(t), vy.digits))}%` : share ? `${digits(t, vy.digits)}%` : digits(t, vy.digits)}</text>`)}
    ${vx.ticks.map((t) => html`<text class="ax" x=${X(t)} y=${deep - FOOT + 20} text-anchor="middle">${digits(t, vx.digits)}</text>`)}
    <text class="ax mono" x=${(LEFT + width - RIGHT) / 2} y=${deep - 6} text-anchor="middle">${nameOf(it.knob)}</text>
    ${end && best && end.low !== null ? html`<rect class="range" x=${inside(X(end.low))} width=${Math.max(2, inside(X(end.high)) - inside(X(end.low)))} y=${TOP} height=${deep - TOP - FOOT} />` : null}
    ${going.map((x) => html`<line class="going" x1=${X(x)} x2=${X(x)} y1=${TOP} y2=${deep - FOOT} />`)}
    <line class="goal" x1=${LEFT} x2=${width - RIGHT} y1=${Y(it.goal)} y2=${Y(it.goal)} /><text class="goal" x=${crowded ? LEFT + 5 : goalRight} y=${Y(it.goal) - 7} text-anchor=${crowded ? "start" : "end"}>the goal</text>
    <polyline class="line" points=${points.map((p) => `${X(p.x)},${Y(p.y)}`).join(" ")} />
    ${[...points].sort((a, b) => Boolean(isBest(a)) - Boolean(isBest(b))).map((p) => html`<g class=${`pt${p.own ? " own" : ""}${isBest(p) ? " best" : ""}`}>${p.low === null || p.own ? null : html`<line x1=${X(p.x)} x2=${X(p.x)} y1=${Y(p.low)} y2=${Y(p.high)} />`}
      <circle cx=${X(p.x)} cy=${Y(p.y)} r=${isBest(p) ? 10 : p.own ? 6 : 9} />${p.own ? html`<text x=${X(p.x) + 10} y=${Y(p.y) - 8}>now</text>` : html`<text class="n" x=${X(p.x)} y=${Y(p.y) + 4} text-anchor="middle">${number(p)}</text>`}</g>`)}
  </svg>` : null}</div>`;
}
