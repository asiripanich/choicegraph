// The Change log page of the Project screen: who changed which setting, when, and going back (ui/change_log_page.py, go-back.js).
import { html, useEffect, useState } from "./vendor/preact-htm.js";
import { api } from "./common.js";
import { GoBack, LogRows, useGoBack } from "./go-back.js";

const STEP = 200;  // entries that are asked for at once

export function ChangeLog({ finds = "", reads, post }) {
  const [page, setPage] = useState(null);
  const [error, setError] = useState(null);
  const [q, setQ] = useState(finds);
  const [who, setWho] = useState("");
  const [most, setMost] = useState(STEP);
  const [times, setTimes] = useState(0);
  const back = useGoBack(post, () => { setTimes((n) => n + 1); document.querySelector(".page .head").scrollIntoView({ block: "nearest" }); document.querySelector(".logp").scrollTop = 0; });
  useEffect(() => {
    let stop = false;
    api(`log?q=${encodeURIComponent(q)}&who=${encodeURIComponent(who)}&n=${most}`).then((p) => { if (!stop) { setPage(p); setError(null); } },
      (e) => { if (!stop && !e.stopped) setError(String(e.message || e)); });
    return () => { stop = true; };
  }, [q, who, most, reads, times]);
  const wrong = error ? html`<div class="notice" role="alert"><span>${error}</span></div>` : null;
  if (!page) return wrong || html`<p class="loading">Reading the log…</p>`;
  return html`${wrong}<div class="head"><h1>Change log</h1><p class="mut say">Who changed which setting, when, and from what.</p></div>
    <div class="sheet settings logp">
      <div class="logfind"><input type="search" aria-label="Find a setting" placeholder="Find a setting or a model" value=${q} onInput=${(e) => setQ(e.target.value)} />
        ${page.people.length > 1 ? html`<select aria-label="Who" value=${who} onChange=${(e) => setWho(e.target.value)}><option value="">Everyone</option>${page.people.map((p) => html`<option value=${p}>${p}</option>`)}</select>` : null}</div>
      ${page.rows.length ? html`<${LogRows} rows=${page.rows} ask=${back.ask} unmake=${back.unmake} on=${back.asking && back.asking.entry.id} />` : html`<p class="mut lnone">${page.total ? "No change fits that." : "Nothing is in the log yet."}</p>`}
      ${page.older ? html`<p class="lnone"><button class="link" onClick=${() => setMost(most + STEP)}>Show older changes</button></p>` : null}
    </div>
    <${GoBack} back=${back} idle="Everything is saved, and going back is one more line in the log. What is for this computer only is not in it." />`;
}
