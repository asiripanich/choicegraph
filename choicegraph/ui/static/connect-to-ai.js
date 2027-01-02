// The setup on the page Connect to AI (ui/connect_to_ai.py): which AI assistant, and the three steps of that one alone, each ticked once
// it is done. What the AI may read stands under it, as a setting like any other (project-screen.js).
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api } from "./common.js";

const LOOK = 2500;  // ms between two looks at whether the assistant has come
const TOLD = 2000;  // ms that a button says what it did
const DOCS = "https://cg.amarin.dev/dev/ai-chat.html";

export function Copy({ text, what, strong, off }) {
  const [done, setDone] = useState(""), later = useRef(0);
  useEffect(() => () => clearTimeout(later.current), []);
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); setDone("Copied"); } catch (e) { setDone("Select it to copy"); }
    clearTimeout(later.current);
    later.current = setTimeout(() => setDone(""), TOLD);
  };
  return html`<button class=${`btn${strong ? " strong" : ""}`} aria-label=${done ? null : `Copy ${what}`} disabled=${off} onClick=${copy}>${done || "Copy"}</button>`;
}

const Command = ({ text, what, strong, off }) => html`<div class="ai-cmd"><pre tabindex="0" aria-label=${what}>${text}</pre><${Copy} text=${text} what=${what} strong=${strong} off=${off} /></div>`;

// done: ticked; later: one before it is not done yet
const Step = ({ done, later, children }) => html`<li class=${done ? "done" : later ? "later" : ""}>${done ? html`<span class="sr-only">Done.</span>` : null}${children}</li>`;

function when(seconds) {
  const ago = Math.max(0, Date.now() / 1000 - seconds);
  const [n, unit] = ago < 90 ? [0, ""] : ago < 5400 ? [Math.round(ago / 60), "minute"] : ago < 129600 ? [Math.round(ago / 3600), "hour"] : [Math.round(ago / 86400), "day"];
  return n ? `${n} ${unit}${n === 1 ? "" : "s"} ago` : "just now";
}

const Ask = ({ name, done, later }) => html`<${Step} done=${done} later=${later}><div class="ai-line"><b>Ask it about your project</b></div>
  <${Command} text=${`What can I change in ${name}?`} what="the question" /><//>`;

function Foot({ last, children }) {
  return html`<div class="ai-foot" role="status"><p>${last ? html`<span class="ai-on">✓ Connected.</span> Last question ${when(last)}. ` : "You do this once. "}<span class="mut">${children}</span></p></div>`;
}

function Claude({ page, send, busy, last }) {
  const { claude, name } = page, { state, file } = claude, [open, setOpen] = useState(false), [opened, setOpened] = useState(false);
  const wrote = Boolean(state), ran = state === "started" || state === "asked";
  if (!claude.there) return html`<div class="ai-foot"><p><b>The Claude desktop app is not on this computer, or was never opened.</b></p>
    <p class="mut">Install it from <a class="link" href="https://claude.ai/download" target="_blank" rel="noopener">claude.ai/download ↗</a> and open it once. This page then goes on by itself.</p></div>`;
  return html`<ol class="ai-do">
      <${Step} done=${wrote}><div class="ai-line"><b>${wrote ? ran ? "Claude is connected to choicegraph" : "choicegraph is in Claude’s settings" : "Connect Claude to choicegraph"}</b>
          ${wrote ? html`<button class="link" disabled=${busy} onClick=${() => send("disconnect")}>Disconnect</button>` : html`<button class="btn strong" disabled=${busy || Boolean(page.missing)} onClick=${() => send("connect")}>Connect</button>`}</div>
        <p class="mut sm">${wrote ? "Added" : "Adds"} one entry, <span class="mono">${Object.keys(claude.entry)[0]}</span>, to <button class="link" aria-expanded=${open ? "true" : "false"} onClick=${() => setOpen(!open)}>Claude’s settings file</button>. Your other entries stay${claude.older && !wrote ? html`, and it takes the place of ${claude.older === 1 ? "the one" : `the ${claude.older}`} that connected a single project` : null}.</p>
        ${last === "disconnect" && !wrote ? html`<p role="status">The entry is taken out. Quit Claude and open it again: until then it can still use your open projects.</p>` : null}
        ${claude.gone ? html`<p class="warn">The entry that is there starts a choicegraph that is gone. Press Connect to renew it.</p>` : null}
        ${claude.wrong ? html`<p class="warn" role="alert">${claude.wrong}</p>` : null}
        ${open || claude.wrong ? html`<div class="ai-peek"><div class="ai-line"><span class="mono">${file.shown}</span>
            ${file.why ? html`<${Copy} text=${file.path} what="the path" />` : html`<button class="btn" disabled=${busy} onClick=${async () => { if (await send("open")) { setOpened(true); setTimeout(() => setOpened(false), TOLD); } }}>${opened ? "Opened" : "Open folder"}</button>`}</div>
          <p class="mut sm">${wrote ? "The entry in it, inside mcpServers:" : "What Connect adds, inside mcpServers:"}</p><pre tabindex="0" aria-label="The entry">${JSON.stringify(claude.entry, null, 2).split("\n").slice(1, -1).map((l) => l.slice(2)).join("\n")}</pre>
          <p class="mut sm">Your other entries are not shown here, as they can hold passwords.${file.why ? "" : " Open the folder to see the whole file."}</p></div>` : null}<//>
      <${Step} done=${ran} later=${!wrote}><div class="ai-line"><b>Quit Claude and open it again</b>${wrote && !ran ? html`<span class="mut sm">Closing its window is not enough: Claude reads the entry only as it starts.</span>` : null}</div><//>
      <${Ask} name=${name} done=${state === "asked"} later=${!ran} /></ol>
    <${Foot} last=${claude.last}>${claude.last ? "" : "After that, "}Claude can use every project that is open in choicegraph, as long as it is open. Another project needs no new connection.<//>`;
}

function Other({ page, send, busy, last }) {
  const { other, name } = page, on = Boolean(other.url);
  return html`<ol class="ai-do">
      <${Step} done=${on}><div class="ai-line"><b id="ai-serve">Let assistants on this computer connect</b><button class="switch" role="switch" aria-checked=${on ? "true" : "false"} aria-labelledby="ai-serve" disabled=${busy || Boolean(page.missing)} onClick=${() => send(on ? "stop" : "serve")}><i></i></button><span>${on ? "On" : "Off"}</span></div>
        <p class="mut sm">The same from a terminal: <span class="mono">choicegraph ui --mcp</span></p><//>
      <${Step} done=${on && Boolean(other.last)} later=${!on}><div class="ai-line"><b>Give your assistant this address</b></div>
        ${on ? html`<p>In its settings, add an MCP server by URL (also called HTTP).</p><${Command} text=${other.url} what="the address" strong=${!other.last} />
          <p class="mut sm">It works only for an assistant on this computer, and while choicegraph is open. Keep it to yourself.</p>
          <p class="mut sm" role="status">${last === "new_address" ? "This is a new address. The old one no longer works. " : "Should this one no longer work? "}<button class="link" disabled=${busy} onClick=${() => send("new_address")}>Make a new address</button></p>` : null}<//>
      <${Ask} name=${name} done=${on && Boolean(other.last)} later=${!on} /></ol>
    <${Foot} last=${on && other.last}>The address is the same each time, and reaches every project that is open.<//>
    <details class="ai-more"><summary>If your assistant takes a command, not an address</summary>
      <p>Add a local MCP server (also called stdio) with this command. The assistant then starts it by itself, and nothing has to be turned on here:</p><${Command} text=${other.command} what="the command" />
      <p>Or, if your assistant wants JSON:</p><${Command} text=${JSON.stringify(other.json, null, 2)} what="the JSON" /></details>`;
}

export function ConnectToAI() {
  const [page, setPage] = useState(null), [error, setError] = useState(null), [who, setWho] = useState(null), [busy, setBusy] = useState(false), [last, setLast] = useState("");
  const box = useRef(null), sent = useRef(0);  // an answer from before an order is old
  useEffect(() => {
    let stop = false, later = 0;
    const look = async () => {
      const asked = sent.current;
      try { const p = await api("assistants"); if (!stop && sent.current === asked) setPage(p); } catch (e) { if (!stop && !e.stopped && sent.current === asked) setError(e.message); }
      if (!stop) later = setTimeout(look, LOOK);
    };
    look();
    return () => { stop = true; clearTimeout(later); };
  }, []);
  // a button that was pressed has gone, or could not be pressed for a moment: the keys go on at the step they were at
  const refocus = () => { if (document.activeElement === document.body && box.current) { const next = box.current.querySelector(".ai-do button"); if (next) next.focus({ preventScroll: true }); } };
  const send = async (what) => {
    sent.current++;
    setBusy(true);
    try { setPage(await api("assistants", { do: what })); setError(null); setLast(what); return true; } catch (e) { if (!e.stopped) setError(e.message); return false; } finally { sent.current++; setBusy(false); setTimeout(refocus); }
  };
  if (!page) return error ? html`<div class="notice" role="alert"><span>${error}</span></div>` : html`<p class="loading">Looking for your assistants…</p>`;
  const shown = who || (page.claude.there && !(page.other.last > page.claude.last) ? "claude" : "other");
  const pick = (id, name) => html`<button class=${`seg${shown === id ? " on" : ""}`} aria-pressed=${shown === id ? "true" : "false"} onClick=${() => { setWho(id); setError(null); }}>${name}</button>`;
  return html`<section class="ai" ref=${box}><div class="shead"><h2>Set up your AI assistant</h2></div>
    ${page.missing ? html`<div class="ai-foot" role="alert"><p><b>First, install one more package</b>, then start choicegraph again:</p><${Command} text=${page.missing} what="the command" strong /></div>` : null}
    <div class="ai-who"><span id="ai-who">Which one do you use?</span><div class="segs framed" role="group" aria-labelledby="ai-who">${pick("claude", "Claude desktop app")}${pick("other", page.other.url ? "Another assistant (on)" : "Another assistant")}</div></div>
    ${error ? html`<div class="notice" role="alert"><span>${error}</span></div>` : null}
    ${shown === "claude" ? html`<${Claude} page=${page} send=${send} busy=${busy} last=${last} />` : html`<${Other} page=${page} send=${send} busy=${busy} last=${last} />`}</section>`;
}

// what goes to the AI with every answer, above the switch for more
export const Always = ({ says }) => html`<div class="srow"><div class="sname"><span>Totals and settings</span></div><div class="sctl"><span class="sm">Always</span></div>
  <div class="ssays">${says} <a class="link" href=${`${DOCS}#what-the-ai-sees`} target="_blank" rel="noopener">What it never sees ↗</a></div><div class="sfrom"></div></div>`;
