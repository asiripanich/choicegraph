// Which choicegraph this is, beside its name: a release's number, or dev and its commit (choicegraph/built.py). In a tab
// (window.inTab, scripts/ui_tab/page.js) it also opens the same page of another version of the docs site.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { focusOn, useAway } from "./common.js";

const COMMIT = "https://github.com/asiripanich/choicegraph/commit/";

export function Version({ version, commit }) {
  const [others, setOthers] = useState([]), [shown, setShown] = useState(false);
  const box = useRef(null);
  useAway(box, () => setShown(false));
  useEffect(() => { if (window.inTab) window.inTab.versions().then(setOthers, () => {}); }, []);  // no list, no menu
  const link = commit ? html`<a class="mono" href=${COMMIT + commit} target="_blank" rel="noopener">${commit.slice(0, 7)}</a>` : null;
  if (others.length < 2) return html`<span class="ver">${commit ? html`dev ${link}` : version}</span>`;
  return html`<span class="ver" ref=${box} onKeyDown=${(e) => { if (e.key === "Escape" && shown) focusOn(() => box.current && box.current.querySelector("button")); }}>
    <button aria-expanded=${shown ? "true" : "false"} title="Other versions" onClick=${() => setShown(!shown)}>${commit ? html`dev<span class="sha mono"> ${commit.slice(0, 7)}</span>` : version} ▾</button>
    ${shown ? html`<div class="pop" role="region" aria-label="Versions">
      <ul>${others.map((v) => html`<li key=${v.name}>${v.here ? html`<b>✓ ${v.name}</b>` : html`<a href=${v.url} target="_blank" rel="noopener">${v.name} ↗</a>`}<span class="mut">${v.says}</span></li>`)}</ul>
      <p class="mut">${matchMedia("(pointer: coarse)").matches ? "Each opens in a new tab. A phone may reload this one then, which forgets your changes." : "Each opens in a new tab, so your changes stay in this one."}</p>
      ${commit ? html`<p class="mut">This one is commit ${link}</p>` : null}</div>` : null}</span>`;
}
