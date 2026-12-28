// "Does it react like real life" of the Results screen (results.js): how strongly the results of a run react to small changes, such as
// driving 10% dearer, beside what is known from real life (ui/reactions.py). Each test is a small run beside the base, which the queue of
// the Run screen makes; the tests themselves are set in react-tests.js.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, Box, plural, sentence } from "./common.js";
import { useAsked, Working } from "./compare-asked.js";
import { Tests } from "./react-tests.js";
import { clock } from "./run-times.js";

const count = (v) => Math.abs(v) >= 100 ? Math.round(v).toLocaleString("en") : String(Number(v.toPrecision(3)));
export const signed = (v, digits = 2) => { const said = Math.abs(v).toFixed(digits); return Number(said) === 0 ? said : `${v < 0 ? "−" : "+"}${said}`; };
const percent = (v) => `${signed(v, Math.abs(v) < 0.995 ? 2 : 1)}%`;
const NUMBERS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"];
const inWords = (n) => NUMBERS[n] || String(n);
const capital = (s) => s[0].toUpperCase() + s.slice(1);

// How the runs of a batch go (core.batch): {row: {state, done, whole, seconds}, or null when none is made now; ended: how many times one
// ended since the page is open; start(body); stop(); error}. name: its folder in runs/; of: what the queue calls it
function useBatch(name, of) {
  const [row, setRow] = useState(null);
  const [ended, setEnded] = useState(0);
  const [error, setError] = useState(null);
  const [sent, setSent] = useState(0);  // asks at once
  const goes = !!row, was = useRef(false);
  useEffect(() => {
    if (!name) return;
    let stop = false, timer = 0;
    const ask = async () => {
      try {
        const { active, runs } = await api("runs");
        if (stop) return;
        const mine = (active.asked || []).find((r) => r.of === of && ["running", "waiting"].includes(r.state));
        const from = runs.find((r) => r.name === name && r.outcome === "running");  // started from a shell
        const now = mine || (from ? { state: "running", seconds: null, done: null, whole: null, says: from.status } : null);
        if (was.current && !now) {
          setEnded((n) => n + 1);
          const last = (active.asked || []).find((r) => r.of === of);
          if (last && last.state === "failed") setError(active.message || "The test runs failed.");
        }
        was.current = !!now;
        setRow(now);
      } catch (e) { /* the page says it when the app has stopped */ }
      if (!stop) timer = setTimeout(ask, was.current ? 1000 : 4000);
    };
    ask();
    return () => { stop = true; clearTimeout(timer); };
  }, [name, of, sent]);
  const tell = (route, body) => api(route, body).then(() => { setError(null); was.current = was.current || route === "run"; setSent((n) => n + 1); }, (e) => setError(String(e.message || e)));
  return { row, goes, ended, error, start: (body) => tell("run", body), stop: () => tell("stop", { name }) };
}

// base: the name of the run; made: when it was made; panels: the tables of the base, for a test to look at; edits: {changes, post, undo, open}
// for the settings of the tests; signature: of the project's files; seeTimes(run): the Run screen
export function Reacts({ base, made, page, filters, panels, signature, edits, seeTimes, clear, on }) {
  const [settles, setSettles] = useState(0);  // an edit of a test that was just written
  const [folder, setFolder] = useState("");
  const [sets, setSets] = useState(null);  // the test whose settings are open; "": the list of them; null: closed
  const batch = useBatch(on ? folder : "", `react/${base}`);
  const key = on ? JSON.stringify([base, made, filters, signature, batch.ended, settles]) : null;
  const found = useAsked("reactions", key, { base, filters: JSON.stringify(filters), page });
  const said = found.view && found.view.of === base ? found.view : null;  // of the base before it is no answer
  useEffect(() => { if (said) setFolder(said.folder); }, [said && said.folder]);
  if (found.error) return html`<section class="ccard cstate" role="alert"><h2>The tests can't be read</h2><p class="error">${sentence(found.error)}</p></section>`;
  if (!said) return html`<${Working}>Reading the tests and what their runs say…<//>`;

  const { tests } = said, all = tests.flatMap((t) => t.reacts.map((r) => ({ ...r, test: t })));
  const lacks = tests.filter((t) => !t.made), can = said.several && !said.cannot;
  const ranged = all.filter((r) => r.verdict), measured = all.filter((r) => r.elasticity !== null);
  const wide = domain(all);
  const run = (again) => batch.start({ react: { base, again } });
  const saved = () => setSettles((n) => n + 1);
  const row = batch.row, halfway = tests.length > lacks.length && lacks.length > 0;
  return html`<section class="react" aria-busy=${!found.fresh}>
    <header class="rx-head"><div><h2>${title(tests, measured, ranged)}</h2>
        <p class="mut">${!tests.length ? "A test makes one small change, such as driving 10% dearer, and shows how strongly the results react to it." :
          measured.length ? html`${capital(inWords(tests.length - lacks.length))} small test ${tests.length - lacks.length === 1 ? "run" : "runs"} beside <span class="mono">${base}</span>, with the same people and the same luck. Everything is chosen again in ${tests.length - lacks.length === 1 ? "it" : "them"}, so this is how people react in the long run.` :
          html`${capital(inWords(tests.length))} small test ${tests.length === 1 ? "run" : "runs"} beside <span class="mono">${base}</span> will show how strongly its results react, next to what is known from real life.`}</p></div>
      ${row || !tests.length || !can ? null : html`<button class=${`btn${lacks.length ? " strong" : ""}`} onClick=${() => run(!lacks.length || !!said.unsaid)}>${!lacks.length ? "Test again" : halfway ? `Run ${lacks.length} more` : `Run ${plural(tests.length, "test")}`}</button>`}</header>
    ${row ? html`<div class="rx-goes" role="status"><p><b>${row.state === "waiting" ? "The tests wait for the run before them" : row.whole ? `${row.done} of ${plural(row.whole, "test run")} done` : row.says ? sentence(row.says) : "Getting ready"}</b>
        <span class="mut">${row.seconds == null ? "" : clock(row.seconds)}</span></p>
      <div class="ctrack" aria-hidden="true"><i class=${row.whole ? "" : "going"} style=${row.whole ? { width: `${Math.max(3, 100 * row.done / row.whole)}%` } : {}}></i></div>
      <button class="btn" onClick=${batch.stop}>Stop</button><button class="link" onClick=${() => seeTimes(said.folder)}>See how they run</button></div>` : null}
    ${batch.error ? html`<p class="error" role="alert">${sentence(batch.error)}</p>` : null}
    ${said.cannot ? html`<div class="cwarned" role="note"><p>${sentence(said.cannot)}</p></div>` : !said.several ? html`<div class="cwarned" role="note"><p>A browser tab makes one run at a time. choicegraph on your own computer makes these test runs.</p></div>` :
      said.changed && !row ? html`<div class="cwarned" role="note"><p>${sentence(said.changed)} They are made again.</p></div>` : null}
    ${said.unsaid ? html`<div class="cwarned" role="note"><p>These numbers are of everyone. ${said.unsaid} <button class="link" onClick=${clear}>Clear the filters</button></p></div>` : null}
    ${tests.length ? html`<div class="ccard rx-card"><${Table} tests=${tests} wide=${wide} edits=${edits} saved=${saved} goes=${!!row} seeTimes=${() => seeTimes(said.folder)} change=${setSets} />
      <${Legend} all=${all} measured=${measured} /></div>` : null}
    <div class="rx-foot">${tests.length ? html`<p class="mut sm">The same on the command line: <span class="mono">choicegraph react${base === "base" ? "" : ` --base ${base}`}</span></p>` : null}<button class="link" aria-expanded=${sets !== null ? "true" : "false"} onClick=${() => setSets(sets === null ? "" : null)}>${sets !== null ? "Close the settings of the tests" : tests.length ? "Change the tests and the ranges for my region" : "Add a test"}</button></div>
    ${sets === null ? null : html`<${Tests} open=${sets} setOpen=${setSets} panels=${panels} edits=${edits} saved=${saved} signature=${signature} />`}
  </section>`;
}

// never that the model is right or wrong: a range is what was seen in some places and years
function title(tests, measured, ranged) {
  const out = ranged.filter((r) => r.verdict === "outside").length, n = ranged.length;
  if (!tests.length) return "No test of how the results react yet";
  if (!measured.length) return "How strongly do the results react?";
  if (!n) return "How strongly the results react";
  if (!out) return n === 1 ? "The one reaction with a range to compare is inside it" : `${n === 2 ? "Both" : `All ${inWords(n)}`} reactions with a range to compare are inside it`;
  return n === 1 ? "The one reaction with a range to compare is outside it" : `${capital(inWords(out))} of ${inWords(n)} reactions with a range to compare ${out === 1 ? "is" : "are"} outside it`;
}

// the ends of the scale that all the bars share: 0 is on it, and it goes to −1 or to 1, or as far as it has to
function domain(all) {
  const ends = all.flatMap((r) => [r.elasticity, r.low, r.high, ...(r.range || [])]).filter((v) => v !== null);
  const low = Math.min(0, ...ends), high = Math.max(0, ...ends), half = (v) => Math.ceil(Math.abs(v) * 2 - 1e-9) / 2;
  const a = low < 0 ? -Math.max(low < -0.5 || high <= 0 ? 1 : 0.5, half(low)) : 0, b = high > 0 ? Math.max(low < 0 ? 0.5 : 1, half(high)) : a ? 0 : 1;
  return [a, b];
}

function Table({ tests, wide, edits, saved, goes, seeTimes, change }) {
  const [open, setOpen] = useState("");  // the result that says more
  const [a, b] = wide, middle = a < 0 && b > 0 ? 0 : (a + b) / 2;
  const tick = (v) => v === 0 ? "0" : `${v < 0 ? "−" : ""}${Math.abs(v)}`;
  const place = (v) => ({ left: `${100 * (v - a) / (b - a)}%` });
  return html`<table class="rx"><thead><tr><th scope="col">Test</th><th scope="col">What reacts</th><th scope="col" class="r">Elasticity</th>
      <th scope="col" class="rx-scale"><span class="unseen">The range from real life, and this model</span><div aria-hidden="true">${[a, middle, b].map((v) => html`<span style=${place(v)}>${tick(v)}</span>`)}</div></th><th scope="col"><span class="unseen">Inside the range</span></th></tr></thead>
    ${tests.map((t) => html`<tbody key=${t.name}>${t.reacts.map((r, i) => {
      const id = `${t.name}/${r.name}`, more = open === id;
      return html`<tr key=${id} class=${more ? "on" : ""}>
          ${i ? null : html`<th scope="rowgroup" rowspan=${t.reacts.length + (t.reacts.some((x) => open === `${t.name}/${x.name}`) ? 1 : 0)}>${t.title}${t.why && !t.made ? html`<small class="error">${sentence(t.why)}</small>` : null}</th>`}
          <td class="rx-what"><button class="link" aria-expanded=${more ? "true" : "false"} onClick=${() => setOpen(more ? "" : id)}>${r.title}</button></td>
          <td class="r rx-number">${r.elasticity === null ? "" : signed(r.elasticity).replace("+", "")}</td>
          <td class="rx-bar"><${Bar} r=${r} place=${place} a=${a} b=${b} /></td>
          <td class="rx-says"><${Verdict} r=${r} t=${t} goes=${goes} /></td></tr>
        ${more ? html`<tr class="rx-more" key=${`${id} more`}><td colspan="4"><${More} r=${r} t=${t} edits=${edits} saved=${saved} seeTimes=${seeTimes} change=${() => change(t.name)} /></td></tr>` : null}`;
    })}</tbody>`)}</table>`;
}

function Bar({ r, place, a, b }) {
  const part = (low, high) => ({ ...place(Math.max(a, low)), width: `${100 * (Math.min(b, high) - Math.max(a, low)) / (b - a)}%` });
  const says = [r.range && `${r.verdict || !r.range_for ? "real life" : `real life, for ${r.range_for}`} ${ends(r.range)}`, r.elasticity !== null && `this model ${signed(r.elasticity)}`].filter(Boolean).join("; ");
  return html`<div class="rx-line" role="img" aria-label=${says || "nothing to show yet"} title=${says}><i class="rx-zero" style=${place(0)}></i>
    ${r.range ? html`<i class=${`rx-range${r.verdict || r.elasticity === null && !r.range_for ? "" : " other"}`} style=${part(...r.range)}></i>` : null}
    ${r.low !== null ? html`<i class="rx-chance" style=${part(r.low, r.high)}></i>` : null}
    ${r.elasticity !== null ? html`<i class="rx-dot" style=${place(r.elasticity)}></i>` : null}</div>`;
}

const ends = ([low, high]) => `${signed(low).replace("+", "")} to ${signed(high).replace("+", "")}`;

function Verdict({ r, t, goes }) {
  if (r.why) return html`<span class="chip">can't be said</span>`;
  if (r.elasticity === null) return html`<span class="chip">${t.why ? "no run" : goes ? "being made" : "not run yet"}</span>`;
  if (r.verdict) return html`<span class=${`chip ${r.verdict === "inside" ? "ok" : "rx-out"}`}>${r.verdict}</span>`;
  return html`<span class="chip">${r.range ? `range is for ${r.range_for}` : "no range yet"}</span>`;
}

// what is behind one row
function More({ r, t, edits, saved, seeTimes, change }) {
  const asks = r.range && r.range_for && t.constants.length > 0 && t.share === null;
  const put = async (text) => {
    if (!text) return;
    const part = Number(text.replace("%", "").trim()) / 100;
    if (await edits.post({ op: "set_key", file: "reactions.yaml", path: [t.name, "share"], value: Number(part.toPrecision(6)) })) saved();
  };
  return html`${r.why ? html`<p class="error">${sentence(r.why)}</p>` : null}
    ${r.elasticity === null ? null : html`<p><b>${capital(r.title)}</b> ${r.after === r.before ? "stay" : "go"} from ${count(r.before)} to ${count(r.after)}: ${percent(100 * (r.after / r.before - 1))}. ${example(r.elasticity)}</p>
      ${r.low === null ? null : html`<p class="mut">By chance alone the elasticity of a run could be ${ends([r.low, r.high])}.</p>`}`}
    <p class="mut">What the test changes: ${t.of.map(([name, was, now], i) => html`${i ? ", " : ""}<span class="mono">${name}</span> from ${Number(was.toPrecision(4))} to ${Number(now.toPrecision(4))}`)}${t.of.length && t.skims.length ? ", and " : ""}${t.skims.length ? html`the skims <span class="mono">${t.skims.join(", ")}</span> times ${t.by}` : ""}.</p>
    ${r.range ? html`<p>In real life ${ends(r.range)}${r.range_for ? `, for ${r.range_for}` : ""}${r.source ? html`, by ${r.link ? html`<a href=${r.link} target="_blank" rel="noreferrer">${r.source}</a>` : r.source}` : ""}. ${r.note}</p>` : html`<p class="mut">The test names no range to compare it with.${r.note ? ` ${r.note}` : ""}</p>`}
    ${asks ? html`<div class="rx-ask"><p>This range is about ${r.range_for} alone, and <span class="mono">${t.constants.join(", ")}</span> may hold other costs too. Which part of it is ${r.range_for}?</p>
      <label><${Box} class="sbox" aria-label=${`Part that is ${r.range_for}, in percent`} inputmode="decimal" value="" placeholder="60" save=${put} /> %</label>
      <p class="mut sm">Then only that part gets dearer in the test, and the range can be compared.</p></div>` : null}
    <div class="row-gap"><button class="link" onClick=${change}>Change this test</button>${t.made || t.why ? html`<button class="link" onClick=${seeTimes}>See its run</button>` : null}</div>`;
}

const example = (e) => Math.abs(e) < 0.005 ? "It hardly reacts." : `An elasticity of ${signed(e).replace("+", "")}: 10% more makes it about ${Number((100 * Math.abs(1.1 ** e - 1)).toPrecision(2))}% ${e < 0 ? "less" : "more"}.`;

function Legend({ all, measured }) {
  const sources = [...new Map(all.filter((r) => r.range && r.source).map((r) => [r.source, r.link]))];
  return html`<div class="rx-legend"><p>${all.some((r) => r.range) ? html`<span><i class="rx-range"></i>range from real life</span>` : null}
      ${measured.length ? html`<span><i class="rx-dot"></i>this model</span>` : null}${measured.some((r) => r.low !== null) ? html`<span><i class="rx-chance"></i>what chance could make of it</span>` : null}</p>
    ${sources.length ? html`<p class="mut sm">Ranges: ${sources.map(([source, link], i) => html`${i ? "; " : ""}${link ? html`<a href=${link} target="_blank" rel="noreferrer">${source}</a>` : source}`)}. A range is what was seen in some places and years, so a good model of another place can be outside it.</p>` : null}</div>`;
}
