// What a run needs and does not find on this machine, each with the command that brings it. A command of the project's own (fetch: of
// project.yaml) can be run from here (ui/fetch_files.py), after one more question; one that installs a Python package is only shown.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, OTHERS, sentence } from "./common.js";
import { useAsked, Why } from "./folders.js";
import { Download } from "./project-files.js";
import { fmtSeconds } from "./runs.js";

const NONE = { status: "none" };

// The command that the app started last, and what starts and stops one: {it, goes, unread, busy, why, ask(body)}; unread: it brought all it was
// after, and the project has not been read since. reads: changes with the project;
// ended(): when one has ended that went while the page was open
export function useGetting(reads, ended) {
  const [it, setIt] = useState(NONE), [times, setTimes] = useState(0), [busy, why, send] = useAsked(), went = useRef(false), got = useRef(null);  // went: one goes, or was started here, and its end is to be told; got: what reads was at that end
  useEffect(() => {
    if (!OTHERS) return;  // in a browser tab there is no shell
    let over = false, timer = null;
    const look = () => api("get").then((now) => {
      if (over) return;
      if (now.status !== "running" && went.current) got.current = now.status === "finished" && !now.lacking.length ? reads : null;
      setIt(now);
      if (now.status === "running") { went.current = true; timer = setTimeout(look, 600); } else if (went.current) { went.current = false; if (ended) ended(); }
    }, () => {});  // the page says itself that the app has gone
    look();
    return () => { over = true; clearTimeout(timer); };
  }, [reads, times]);
  const ask = async (body) => { const out = await send("get", body); if (out) { if (body.name) went.current = true; setIt(out); setTimes((n) => n + 1); } };
  return { it, goes: it.status === "running", unread: it.status === "finished" && got.current === reads, busy, why, ask };
}

// how the one that was started goes, or went
export function Got({ getting }) {
  const { it, busy, ask } = getting, lines = (it.lines || []).filter((l) => l.trim());
  const box = useRef(null);
  useEffect(() => { if (box.current) box.current.scrollIntoView({ block: "nearest" }); }, [it.status, it.name]);  // it may be asked for from further down
  if (it.status === "none") return null;
  const took = it.all ? `in ${fmtSeconds(it.seconds)}` : `: ${[it.size && bytes(it.size), fmtSeconds(it.seconds)].filter(Boolean).join(" in ")}`, close = html`<button class="btn" disabled=${busy} onClick=${() => ask({ close: true })}>Close</button>`;
  const printed = lines.length ? html`<pre class="es-why">${lines.slice(-6).join("\n")}</pre>` : null;
  // Of all of a new project's: no size at the end, since a download may be far larger than what it keeps, and what runs stays folded
  if (it.status === "running") return html`<section ref=${box} class="ccard got" aria-label="Getting files"><div class="got-top"><span><b role="status">Getting ${it.name}</b> <span class="mut">${it.size ? `${bytes(it.size)} so far · ` : ""}${fmtSeconds(it.seconds)}</span></span>
      <button class="btn" disabled=${busy} onClick=${() => ask({ stop: true })}>Stop</button></div><div class="got-goes" aria-hidden="true"><i></i></div>${it.all ? html`<p>A run can start once it is all here.</p>${printed && html`<details><summary>What it is doing</summary>${printed}</details>`}` : printed}</section>`;
  if (it.status === "finished" && !it.lacking.length) return html`<div ref=${box} class="fit good got-top" role="status"><span><b>Got ${it.name}</b>${it.all ? " " : ""}${took}.</span>${close}</div>`;
  return html`<div ref=${box} class="fit bad" role="alert"><b>${it.status === "stopped" ? `You stopped getting ${it.name}.` : it.status === "failed" ? `The command could not get ${it.name}.` : `The command has ended, and ${names(it.lacking)} ${it.lacking.length > 1 ? "are" : "is"} still not there.`}</b>${printed}
    ${it.left.length ? html`<p>It left ${names(it.left)}, which may not be whole.</p>` : null}
    <div class="row-gap">${it.left.length ? html`<button class="btn strong" disabled=${busy} onClick=${() => ask({ close: true, remove: true })}>Remove ${it.left.length > 1 ? "them" : "it"}</button>` : null}${close}</div></div>`;
}
const names = (files) => files.length > 2 ? `${files.slice(0, -1).join(", ")} and ${files[files.length - 1]}` : files.join(" and ");
const bytes = (n) => n < 1e3 ? `${n} bytes` : n < 1e6 ? `${Math.round(n / 1e3)} kB` : n < 1e9 ? `${(n / 1e6).toFixed(n < 1e7 ? 1 : 0)} MB` : `${(n / 1e9).toFixed(1)} GB`;

// items: {text, how, command, get}, get: {name, whose} of one that can be run from here; the page looks again by itself. getting: of useGetting
// head, says: other words than those for what a run needs
export function ToGet({ items, head = "Before a run", says, getting }) {
  const { it, goes, unread, busy, why, ask } = getting, [asks, setAsks] = useState(null);  // the command that waits for a yes
  const left = items.filter((t) => !((goes || unread) && t.get && (it.all || t.get.name === it.name))), one = left.length === 1, commands = left.filter((t) => t.command), can = OTHERS && left.some((t) => t.get);
  if (!left.length) return null;
  if (window.inTab && window.inTab.looks) return html`<div class="fit care toget" role="status"><b>${head}</b><p>This example is too large to run on a phone. Open this page on a computer to run it. Its saved run is under Results.</p></div>`;
  if (window.inTab) return html`<div class="fit care toget" role="status"><b>${head}</b>${left.map((t) => html`<p key=${t.text}>${sentence(t.text)}</p>`)}
    <p>This no-install version can't get ${one ? "it" : "them"}. Take the project home and run it in choicegraph on a computer.</p><${Download} /></div>`;
  const how = !commands.length ? "" : `${can ? "Press Get it, or run" : "Run"} ${commands.length > 1 ? "each command" : "the command"} ${can ? "yourself " : ""}in a terminal, in any folder. `;
  const run = (t) => { setAsks(null); ask({ name: t.get.name, command: t.command }); };
  return html`<div class="fit care toget" role="status"><b>${head}</b>
    <p>${says || `A run needs ${one ? "this, and it is" : "these, and they are"} not on this machine yet.`} ${how}This note goes away once ${one ? "it is" : "they are"} there.</p>
    ${left.map((t) => html`<div key=${t.text}><div>${sentence(t.text)} ${t.command ? `${t.how}:` : ""}</div>
      ${t.command ? html`<${Command} text=${t.command}>${OTHERS && t.get && asks !== t.command ? html`<button class="btn strong" disabled=${busy || goes} onClick=${() => setAsks(t.command)}>Get it</button>` : null}<//>` : null}
      ${asks === t.command && t.get ? html`<${Sure} whose=${t.get.whose} yes=${() => run(t)} no=${() => setAsks(null)} />` : null}</div>`)}
    <${Why} text=${why} /></div>`;
}

function Sure({ whose, yes, no }) {
  const box = useRef(null);
  useEffect(() => { box.current.querySelector("button").focus(); }, []);
  return html`<div class="sure" ref=${box} role="group" aria-label="Run this command?" onKeyDown=${(e) => { if (e.key === "Escape") no(); }}><p><b>Run this command now?</b> It is the project's own, from <span class="mono">${whose}</span>. Run it only if you trust who wrote it.</p>
    <div class="row-gap"><button class="btn strong" onClick=${yes}>Run it</button><button class="btn" onClick=${no}>Cancel</button></div></div>`;
}

function Command({ text, children }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => { try { await navigator.clipboard.writeText(text); setCopied(true); } catch (e) { setCopied(false); } };
  return html`<div class="cmd"><code>${text}</code><div class="row-gap">${children}<button class="btn" onClick=${copy}>${copied ? "Copied" : "Copy"}</button></div></div>`;
}
