// The entries of the change log as rows, and the question before the project goes back by one of them (ui/change_log_page.py).
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api, focusOn, plural, soft } from "./common.js";

const two = (n) => String(n).padStart(2, "0");
export const dayOf = (at) => new Date(at).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
export const timeOf = (e) => { const d = new Date(e.at); return `${two(d.getHours())}:${two(d.getMinutes())}${e.exact ? `:${two(d.getSeconds())}` : ""}`; };
const when = (e) => `${e.point ? "" : "before "}${timeOf(e)} on ${dayOf(e.at)}`;

const side = (v, none, of) => v === null ? html`<span class=${`${of} nil`}>${none}</span>` : html`<span class=${of}>${v === "" ? "blank" : v}</span>`;
export const sides = (c) => c.was === "" && c.now === "" ? html`<span></span><span></span>` : html`${side(c.was, c.none[0], "old")}${side(c.now, c.none[1], "new")}`;
const how = (e) => !e.to ? e.how : e.to.one ? `went back on the change of ${timeOf(e.to)}, ${dayOf(e.to.at)}` : `went back to ${when(e.to)}`;

// rows: as the server gives them, the newest first; ask: asks whether to go back by one; on: the id of the one that is asked about
// unmake: takes the new defaults back that the list of changes counts from
export function LogRows({ rows, ask, on, unmake }) {
  let day = "";
  return rows.map((e) => {
    const its = dayOf(e.at), head = its === day ? null : html`<h3 class="lday" key=${its}>${day = its}</h3>`;
    const go = e.back ? html`<button class="link" data-of=${`back ${e.id}`} aria-label=${`Go back to ${when(e)}…`} onClick=${() => ask(e)}>Go back…</button>` : html`<span></span>`;
    const who = html`<span class="mono mut">${timeOf(e)}</span><span class="lby">${e.by}</span>`;
    const said = html`<span class="mut lhow">${how(e)}${e.note ? html`<br />“${e.note}”` : null}</span>`;
    const more = e.more ? html`<div class="lr more"><span></span><span></span><span class="mut">and ${plural(e.more, "more change")}</span></div>` : null;
    const first = e.title ? html`<div class="lr point">${who}<span class="wide"><b>${e.title}</b> ${e.note ? html`“${e.note}” ` : null}<span class="mut">${e.undone ? "taken back since" : e.says}</span>${e.counts ? html` <button class="link" aria-label=${`Undo the new defaults of ${timeOf(e)} on ${dayOf(e.at)}`} onClick=${() => unmake(e)}>Undo</button>` : null}</span><span></span>${go}</div>` : null;
    return html`${head}<div class=${`lentry${on === e.id ? " on" : ""}`} key=${e.id}>${first}
      ${e.changes.map((c, k) => { const top = !first && !k; return html`<div class=${`lr${top ? "" : " more"}`}>${top ? who : html`<span></span><span></span>`}
        <span class="lname">${soft(c.of)} <b>${soft(c.name)}</b> <span class="mut">${c.at}</span></span>${sides(c)}${top ? said : html`<span></span>`}${top ? go : html`<span></span>`}</div>`; })}${more}</div>`;
  });
}

// post: sends an edit; after: what the page does once the project went back. Gives what is asked and said, for GoBack to show
export function useGoBack(post, after) {
  const [asking, setAsking] = useState(null);  // {entry, would}: would is null until the server has said what changes
  const [said, setSaid] = useState(null);  // {text, entry}: what the last one did, and the entry that Undo goes back before
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const turn = useRef(0);
  const fail = (e) => setError(String(e.message || e));
  const ask = (entry) => {
    const mine = ++turn.current;
    setError(null); setSaid(null); setAsking({ entry, would: null });
    api("log/back", { id: entry.id, dry: true }).then((would) => {
      if (turn.current !== mine) return;
      setAsking({ entry, would });
      focusOn(() => document.querySelector(".goback button:last-child"));
    }, (e) => { if (turn.current === mine) { setAsking(null); fail(e); } });
  };
  const cancel = () => {
    const { entry } = asking;
    turn.current++;
    setAsking(null); setError(null);
    focusOn(() => document.querySelector(`[data-of="back ${entry.id}"]`));
  };
  useEffect(() => {
    if (!asking) return;
    const key = (e) => { if (e.key === "Escape" && !busy) cancel(); };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, [asking, busy]);
  const send = async (body, text) => {
    setBusy(true); setError(null);
    const out = await post(body, fail, "log/back");
    setBusy(false);
    if (!out) return;
    setAsking(null);
    setSaid({ text, entry: out.entry });
    after();
  };
  const go = (one) => {
    const { entry, would } = asking, its = would[one ? "one" : "whole"], [c] = its.changes, n = its.changes.length + its.more;
    const text = one ? n === 1 ? `${c.name} is ${c.now === null ? "as it was" : c.now === "" ? "blank again" : `${c.now} again`}.` : `${n} changes went back.` :
      `The project is as it was ${entry.point ? "at " : ""}${when(entry)}${n ? `: ${plural(n, "change")} went back` : ""}.`;
    return send({ id: entry.id, head: would.head, ...(one ? { one: true } : {}) }, text);
  };
  const undo = () => send({ id: said.entry, head: said.entry }, "You are back where you were.");
  const unmake = async (entry) => {
    turn.current++;
    setAsking(null); setSaid(null); setBusy(true); setError(null);
    const out = await post({ undo: entry.id }, fail, "defaults");
    setBusy(false);
    if (out) { setSaid({ text: "They are changes again, and in the list. No value changed.", entry: null }); after(); focusOn(() => document.querySelector('.chpanel .pswitch [aria-pressed="true"], .logp .link')); }
  };
  return { asking, said, error, busy, ask, cancel, go, undo, unmake };
}

// The list of what would change, and the question under it; else `idle`
export function GoBack({ back, idle }) {
  const { asking, said, error, busy } = back;
  const wrong = error ? html`<p class="says error" role="alert">${error}</p>` : null;
  if (!asking) return html`<div class=${`savebar${said || error ? " dirty" : ""}`}>${wrong}${said ? html`<p class="says" role="status">${said.text} ${said.entry ? html`<button class="link" disabled=${busy} onClick=${back.undo}>Undo</button>` : null}</p>` : null}<span class="mut">${idle}</span></div>`;
  const { entry, would } = asking;
  if (!would) return html`<div class="savebar dirty"><span class="mut">Looking at what would change…</span></div>`;
  const { whole, one } = would, n = whole.changes.length + whole.more, [c] = one ? one.changes : [], alone = one ? one.changes.length + one.more : 0;
  const to = c && (c.now === null || c.now === "" || c.now.length > 24 ? ", as it was" : `, to ${c.now}`);
  const which = one || entry.point ? "The whole project, as" : "Everything as";  // nothing was changed since, so it is the same as this change alone
  const head = whole.why ? `The whole project can’t go back there: ${whole.why}` : whole.same ? "The project is as it was then already" :
    `${which} it was ${entry.point ? "at " : ""}${when(entry)}: ${n ? `${plural(n, "change")}` : "only comments or the layout change"}`;
  return html`<div class="chlist then" role="region" aria-label="What goes back"><div class="since"><b>${head}</b></div>
      ${whole.changes.map((x) => html`<div class="chl"><span title=${`${x.of} ${x.name} ${x.at}`}>${x.name} <span class="mut">${[x.at, x.of].filter(Boolean).join(", ")}</span></span>${sides(x)}<span></span></div>`)}
      ${whole.more ? html`<p class="mut">and ${whole.more} more</p>` : null}
      ${whole.stays.length ? html`<p class="mut">${whole.stays.join(", ")} ${whole.stays.length > 1 ? "stay" : "stays"}: over a megabyte, so the log has only said that it changed.</p>` : null}</div>
    <div class="savebar dirty goback" role="alertdialog" aria-label="Go back" aria-describedby="back-asks">
      ${wrong}${one && one.why ? html`<p class="says">This change can’t go back alone: ${one.why}.</p>` : null}
      <span id="back-asks"><b>Go back?</b> The log keeps every line, so you can come back here. Inputs and runs stay.</span>
      <span class="right row-gap">${one && !one.why && !one.same ? html`<button class="btn" disabled=${busy} onClick=${() => back.go(true)}>${alone === 1 ? html`Only ${soft(c.name)}${to}` : `Only these ${alone || ""}`}</button>` : null}
        <button class="btn strong" disabled=${busy || Boolean(whole.why) || whole.same} onClick=${() => back.go(false)}>${one || entry.point ? "The whole project" : "Go back"}</button>
        <button class="btn" disabled=${busy} onClick=${back.cancel}>Cancel</button></span></div>`;
}
