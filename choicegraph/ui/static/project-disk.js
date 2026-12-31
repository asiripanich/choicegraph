// The Disk space page of the Project screen: what the runs take, a box for each thing that can go, and one button that says what it
// frees (ui/disk_page.py). Nothing goes before the question over the page is answered.
import { html, useEffect, useState } from "./vendor/preact-htm.js";
import { api } from "./common.js";
import { Ask } from "./scenarios-forms.js";

const id = (pick) => pick.join(":");
const SHOWN = 8;  // the runs of one kind that the question names
const named = (runs) => runs.length > SHOWN ? `${runs.slice(0, SHOWN).join(", ")} and ${runs.length - SHOWN} more` : runs.join(", ");

export function DiskSpace({ reads }) {
  const [page, setPage] = useState(null);
  const [error, setError] = useState(null);
  const [ticked, setTicked] = useState({});  // id -> pick
  const [would, setWould] = useState(null);  // what the ticked ones would free
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(null);
  const fail = (e) => { if (!e.stopped) setError(String(e.message || e)); };
  useEffect(() => {
    let stop = false;
    api("disk").then((p) => { if (!stop) { setPage(p); setError(null); } }, (e) => { if (!stop) fail(e); });
    return () => { stop = true; };
  }, [reads]);
  const picks = Object.values(ticked), asked = Object.keys(ticked).join(" ");
  useEffect(() => {
    let stop = false;
    setWould(null);
    if (picks.length) api("disk", { picks, dry: true }).then((w) => { if (!stop) { setWould(w); setError(null); } }, (e) => { if (!stop) fail(e); });
    return () => { stop = true; };
  }, [asked, page]);
  const tick = (pick) => {
    setDone(null);
    const next = { ...ticked };
    if (next[id(pick)]) delete next[id(pick)]; else next[id(pick)] = pick;
    setTicked(next);
  };
  const go = () => {
    setBusy(true);
    api("disk", { picks }).then((p) => { setPage(p); setDone(p); setTicked({}); setError(null); }, fail).then(() => { setBusy(false); setAsking(false); });
  };
  const box = (pick, what, says, size, off) => html`<label class=${`disk-row${off ? " off" : ""}`} key=${pick ? id(pick) : what}>
    <input type="checkbox" disabled=${off || !pick || busy} checked=${Boolean(pick && ticked[id(pick)])} onChange=${() => tick(pick)} />
    <b>${what}</b><span class="disk-says">${says}</span><span class="disk-size">${size}</span></label>`;
  if (!page) return error ? html`<div class="notice" role="alert"><span>${error}</span></div>` : html`<p class="loading">Measuring the runs…</p>`;
  return html`${error ? html`<div class="notice" role="alert"><span>${error}</span></div>` : null}
    <div class="head"><h1>Disk space</h1><p class="mut say">${page.runs.length ? html`The runs take <b>${page.total}</b> in <span class="mono">${page.folder}</span>. Tick what can go. Inputs and settings are never touched.` : "No run yet, so there is nothing to free."}</p></div>
    <div class="sheet settings">
      ${done ? html`<p class="disk-done" role="status"><b>Freed ${done.freed}.</b> ${done.notes.join(" ")}</p>` : null}
      ${page.offers.length ? html`<section><div class="shead"><h2>By kind</h2><span class="mut sm">Finished results stay</span></div>
        ${page.offers.map((o) => box(o.pick, o.what, o.lost, o.size))}</section>` : null}
      ${page.runs.length ? html`<section><div class="shead"><h2>Whole runs</h2><span class="mut sm">Results and all</span></div>
        ${page.runs.map((r) => box(r.pick, r.name, html`${r.status}${r.started ? `, ${r.started}` : ""}${r.starts.length ? html`<br />${r.starts.join(", ")} would run every step` : null}${r.busy ? html`<br />Left alone: ${r.busy}` : null}`, r.size, Boolean(r.busy)))}</section>` : null}
      ${page.runs.length ? html`<div class="disk-go"><button class="btn strong" disabled=${!would || !would.takes.length || busy} onClick=${() => setAsking(true)}>${would && would.takes.length ? `Free ${would.size}` : "Free space"}</button>
        <span class="mut sm">${!picks.length ? "Nothing is ticked." : !would ? "Measuring…" : would.takes.length ? "You are asked once more before anything goes." : "What is ticked holds nothing to delete."}</span></div>` : null}
    </div>
    ${asking && would ? html`<${Ask} label="Delete for good?" close=${() => { if (!busy) setAsking(false); }}>
      <h2>Delete for good, and free ${would.size}?</h2>
      <ul class="disk-list">${would.takes.map((t) => html`<li><b>${t.what}:</b> <span class="mono">${named(t.runs)}</span><br /><span class="mut">${t.lost}</span></li>`)}</ul>
      ${would.scenarios.length ? html`<p>Running ${would.scenarios.join(", ")} would then compute every step again.</p>` : null}
      <div class="ask-go"><button class="btn strong" disabled=${busy} onClick=${go}>${busy ? "Deleting…" : "Delete"}</button><button class="btn" disabled=${busy} onClick=${() => setAsking(false)}>Keep them</button></div>
    <//>` : null}`;
}
