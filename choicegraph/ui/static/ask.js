// Ask in plain words, on the Scenarios screen: the box for a question, and the answer once the scenario has run. The language
// model is the person's own, and what goes to it can be read before it goes (ui/ask.py). Without one the box is a line that says
// how to have it, and an answer is told by choicegraph alone (ui/answer.py).
import { html, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, plural, sentence, useKept, useTall } from "./common.js";

// what would be sent, and to where. what: in words; ask: the question to the server; when it changes, it is read again
function Sent({ status, what, ask }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState(null);
  const key = JSON.stringify(ask);
  useEffect(() => {
    if (!open) return;
    let over = false;
    const timer = setTimeout(() => api("ask", { ...ask, dry: true }).then((x) => { if (!over) setText(x.sent); }, (e) => { if (!over) setText(String(e.message || e)); }), text === null ? 0 : 300);
    return () => { over = true; clearTimeout(timer); };
  }, [open, key]);
  return html`<div class="wi-sent"><p class="mut sm">Goes to <b>${status.model}</b> ${status.here ? "on" : "at"} ${status.where}: ${what}. No households, no people, no zones.${" "}<button class="link sm" aria-expanded=${open ? "true" : "false"} onClick=${() => setOpen(!open)}>${open ? "Close" : "See all of it"}</button></p>
    ${open ? html`<pre class="mono" tabindex="0" aria-label="What is sent">${text === null ? "Reading…" : text}</pre>` : null}</div>`;
}

// The box. status: what the server says of the model (null while it is read); drafted(out): the draft that came back; setUp: the
// page where a model is named
export function AskBox({ status, drafted, setUp }) {
  const [text, setText] = useKept("ask question", "");
  const [busy, setBusy] = useState(false), [wrong, setWrong] = useState(null);
  const box = useRef(null), turn = useRef(0);
  const on = Boolean(status && status.on), ready = on && status.where && !status.lacks;
  if (!status || !status.can) return null;
  if (!on) return html`<p class="mut sm wi-off">Or ask in your own words, with a language model of your own: <button class="link sm" onClick=${setUp}>set one up</button></p>`;
  const go = async () => {
    if (!text.trim() || busy || !ready) return;
    const mine = ++turn.current;
    setBusy(true);
    setWrong(null);
    try {
      const out = await api("ask", { question: text.trim() });
      if (turn.current === mine) { drafted(out); setText(""); }
    } catch (e) { if (turn.current === mine && !e.stopped) setWrong(String(e.message || e)); }
    if (turn.current === mine) setBusy(false);
  };
  const stop = () => { turn.current++; setBusy(false); };
  return html`<div class="wi-ask"><div class="wi-box"><${Question} own=${box} text=${text} setText=${setText} go=${go} busy=${busy} />
      <button class="btn strong" disabled=${!text.trim() || busy || !ready} onClick=${go}>${busy ? "Drafting…" : "Draft it"}</button>
      ${busy ? html`<button class="link" onClick=${stop}>Stop</button>` : null}</div>
    ${status.lacks ? html`<p class="warn sm">${sentence(status.lacks)} <button class="link sm" onClick=${setUp}>Look at its settings</button></p>` : !ready ? html`<p class="mut sm wi-wait">Asks <b>${status.model}</b></p>` :
      html`<${Sent} status=${status} what="your question, with the names and values of the constants, skims, scenarios and summaries" ask=${{ question: text.trim() }} />`}
    ${wrong ? html`<p class="warn" role="alert">${sentence(wrong)}</p>` : null}</div>`;
}

function Question({ own, text, setText, go, busy }) {
  useTall(own, text);
  return html`<textarea ref=${own} rows="1" data-words class="sbox left" aria-label="Your question" placeholder="What if transit were free?" value=${text} readonly=${busy}
    onInput=${(e) => setText(e.target.value)} onKeyDown=${(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); go(); } }}></textarea>`;
}

// what the model could not draft, and what it took for granted, over the changes of the draft
export const Notes = ({ cannot, assumed }) => html`${cannot && cannot.length ? html`<div class="fit bad wi-note"><b>Not in this draft</b>${cannot.map((t) => html`<p>${sentence(t)}</p>`)}</div>` : null}
  ${assumed && assumed.length ? html`<div class="wi-note took"><b>Taken for granted</b>${assumed.map((t) => html`<p>${sentence(t)}</p>`)}</div>` : null}`;

// The questions that were asked: each is a scenario now
export function Asked({ columns, run, tell }) {
  const its = columns.filter((c) => c.question);
  const [all, setAll] = useState(false);
  if (!its.length) return null;
  return html`<ul class="wi-asked" aria-label="Asked before">${(all ? its : its.slice(0, 3)).map((c) => html`<li key=${c.id}><span>“${c.question}”</span>
      ${c.runs.length ? html`<button class="link" onClick=${() => tell(c.name)}>See the answer</button>` : html`<button class="link" onClick=${() => run(c.name)}>Run it</button>`}</li>`)}
    ${its.length > 3 && !all ? html`<li><button class="link" onClick=${() => setAll(true)}>and ${its.length - 3} more</button></li>` : null}</ul>`;
}

// What came out of a scenario: choicegraph's own sentences at once, and the model's when it is asked for them. Each number is the
// run's. results(base, run): the Results screen with both
export function Answer({ column, status, results, close }) {
  const [got, setGot] = useState(null), [wrong, setWrong] = useState(null);
  const [told, setTold] = useState(null), [busy, setBusy] = useState(false);
  const own = useRef(null);
  const name = column.name, on = status && status.where && !status.lacks;
  useLayoutEffect(() => { own.current.focus({ preventScroll: true }); own.current.scrollIntoView({ block: "nearest" }); }, [name]);
  useEffect(() => {
    let stop = false;
    setGot(null); setWrong(null); setTold(null);
    api(`whatif/answer?scenario=${encodeURIComponent(name)}`).then((x) => { if (!stop) setGot(x); }, (e) => { if (!stop && !e.stopped) setWrong(String(e.message || e)); });
    return () => { stop = true; };
  }, [name, column.runs.join(" ")]);
  const ask = async () => {
    setBusy(true); setWrong(null);
    try { setTold(await api("ask", { scenario: name })); } catch (e) { if (!e.stopped) setWrong(String(e.message || e)); }
    setBusy(false);
  };
  const says = told || got;
  return html`<div class="wi-draft wi-answer"><h3 tabindex="-1" ref=${own}>${column.question ? `“${column.question}”` : column.says || name}</h3>
    ${says ? says.sentences.length ? html`<ul>${says.sentences.map((s) => html`<li>${s}</li>`)}</ul>` : html`<p>Nothing changed by more than chance could.</p>` : wrong ? null : html`<p class="mut">Reading the runs…</p>`}
    ${told && told.missing ? html`<p>${sentence(told.missing)}</p>` : null}
    ${wrong ? html`<p class="warn" role="alert">${sentence(wrong)}</p>` : null}
    ${got && got.old ? html`<p class="warn">The scenario says something else now than when it was run.</p>` : null}
    ${got ? html`<p class="mut sm">From the runs <span class="mono">${got.run}</span> and <span class="mono">${got.base}</span>. ${told && !told.own ? `${status.model} chose what to tell. ` : ""}Every number is of the runs.</p>` : null}
    ${got && on && !told ? html`<${Sent} status=${status} what=${`the question, what the scenario changes and ${plural(got.facts.length, "total")} of the two runs`} ask=${{ scenario: name }} />` : null}
    <div class="wi-do">${got ? html`<button class="btn" onClick=${() => results(got.base, got.run)}>See all results</button>` : null}
      ${got && on && !told ? html`<button class="btn" disabled=${busy} onClick=${ask}>${busy ? "Asking…" : `Have ${status.model} answer`}</button>` : null}
      <button class="link" onClick=${close}>Close</button></div></div>`;
}
