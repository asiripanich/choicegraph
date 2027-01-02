// The check of the input data (ui/data_check.py), at the top of Input tables and Skims: `choicegraph check --data`, which loads the
// data as a run does and runs no model. Its problems, warnings and notes show here.
import { html, useContext, useEffect, useState } from "./vendor/preact-htm.js";
import { plural, api, Stopped } from "./common.js";
import { useAsked, Why } from "./folders.js";
import { fmtSeconds } from "./runs.js";

// what the report has of each kind: what it is called, and what it means for a run
const KINDS = [
  ["problems", "Problems of the project", "The data is not loaded while the project has these."],
  ["errors", "Problems", "A run would stop, or a model can't use a value."],
  ["warnings", "Warnings", "A run would not tell you about these."],
  ["notes", "Notes", "Nothing checks these values. Say what they may be on Tables and columns."],
];

// what was ticked to run when Run sent somebody here, until this page takes it: it says whose data to check
let ticked = null;
export function CheckFirst({ things }) {
  return html`<p class="sm"><a class="link" href="#project/data" onClick=${() => { ticked = things; }}>Check the input data first</a></p>`;
}
// of what was ticked, the one whose data differs from the rest; null when that is none or several
function ofTicked(things, scenarios) {
  const its = (things || []).map((t) => t.replace(/^scenario\//, "")).filter((s) => scenarios.includes(s));
  const base = (things || []).includes("base");
  return its.length === 1 && !base ? its[0] : base && !its.length ? "" : null;
}

// reads: changes with the files of the project
export function DataCheck({ reads }) {
  const [it, setIt] = useState(null), [error, setError] = useState(""), [times, setTimes] = useState(0);
  const [picked, setPicked] = useState(null);  // whose data the next check is of; null: that of the last
  const [busy, why, ask] = useAsked(), locked = useContext(Stopped);
  const [from] = useState(() => ticked);
  useEffect(() => { ticked = null; }, []);
  useEffect(() => {
    let stop = false, timer = null;
    const look = () => api("data/check").then((got) => {
      if (stop) return;
      setIt(got);
      setError("");
      if (got.going.status === "running") timer = setTimeout(look, 600);
    }, (e) => { if (!stop) setError(e.message); });
    look();
    return () => { stop = true; clearTimeout(timer); };
  }, [reads, times]);
  if (!it) return error ? html`<${Why} text=${error} />` : null;
  const { going, report } = it, goes = going.status === "running";
  const last = it.scenarios.includes(going.name) ? going.name : "";
  const scenario = picked ?? ofTicked(from, it.scenarios) ?? last;
  const send = async (body) => { if (await ask("data/check", body)) setTimes((n) => n + 1); };
  return html`<section class="dcheck" aria-label="Check the data">
    <div class="shead"><h2>Check the data</h2><span class="mut sm">Loads every household and looks at the tables and skims. It runs no model.</span></div>
    <div class="dc-body"><div class="row-gap">
      ${it.scenarios.length ? html`<label class="dc-of"><span>Data of</span><select value=${scenario} disabled=${goes} onChange=${(e) => setPicked(e.target.value)}>
        <option value="">the project as it is</option>${it.scenarios.map((s) => html`<option value=${s}>${s}</option>`)}</select></label>` : null}
      ${goes ? html`<button key="stop" class="btn" disabled=${locked} onClick=${() => send({ stop: true })}>Stop</button><b role="status">Checking the data…</b> <span class="mut">${fmtSeconds(going.seconds)}</span>`
        : html`<button key="go" class="btn strong" disabled=${busy || locked} onClick=${() => send({ scenario })}>${report ? "Check again" : "Check the data"}</button>`}</div>
    <${Why} text=${why || error} />
    ${going.status === "stopped" ? html`<div class="fit plain">You stopped it after ${fmtSeconds(going.seconds)}.</div>` : null}
    ${going.status === "failed" ? html`<div class="fit bad" role="alert"><b>It could not check the data.</b><pre class="dc-why">${going.lines.filter((l) => l.trim()).slice(-8).join("\n")}</pre></div>` : null}
    ${report && scenario === last ? html`<${Report} it=${it} />` : null}
  </div></section>`;
}

function Report({ it: { going, report, at, changed } }) {
  const { problems, errors, warnings, loaded } = report, unread = problems.length > 0;
  const bad = unread || errors.length;
  const lead = unread ? "The data was not checked" : errors.length ? `${plural(errors.length, "problem")} in the data${warnings.length ? ` and ${plural(warnings.length, "warning")}` : ""}`
    : warnings.length ? `No problems, but ${plural(warnings.length, "warning")}` : "No problems in the data";
  const counts = Object.entries(loaded).map(([table, n]) => `${n.toLocaleString("en")} ${table.replace(/_/g, " ")}${report.files[table] ? ` from ${report.files[table]}` : ""}`);
  const about = [going.name ? `Scenario ${going.name}` : "The project as it is", new Date(at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
    counts.length ? `loaded ${counts.join(", ")}` : ""].filter(Boolean).join(" · ");
  return html`<div class="dc-found">
    <div class=${`fit ${bad ? "bad" : warnings.length ? "care" : "good"}`} role="status"><b>${bad ? "" : "✓ "}${lead}</b><div class="dc-about">${about}</div></div>
    ${changed ? html`<div class="fit care">The project's files changed since this check. Check again.</div>` : null}
    ${KINDS.map(([kind, title, says]) => report[kind].length ? html`<div class="dc-kind" key=${kind}><h3>${title} <small class="mut">${says}</small></h3>
      <ul>${report[kind].map((line, k) => html`<li key=${k}>${kind === "notes" ? html`<${Note} line=${line} loaded=${loaded} />` : line}</li>`)}</ul></div>` : null)}
    <div class="r-cmd">The same as this from a shell: <code>${going.command}</code></div></div>`;
}

// a note begins with the name of its table, which leads to that table's columns, where something can be said of them
function Note({ line, loaded }) {
  const table = line.slice(0, line.indexOf(":"));
  if (!(table in loaded)) return line;
  return html`<a class="link" href=${`#project/tables/${table}`}>${table}</a>${line.slice(table.length)}`;
}
