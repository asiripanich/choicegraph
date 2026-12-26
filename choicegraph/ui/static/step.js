// The page of one step: its name and what it does, whether it fits, what it reads, and its tabs.
import { html, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { focusOn, kept, labelOf, leave, plural, useAway, useKept } from "./common.js";
import { Flow, Settings } from "./flow.js";
import { PartRow, useAsked } from "./names.js";
import { badNests, countNests, Nests } from "./nests.js";
import { tableRoles } from "./roles.js";
import { Files, Fixed, Legend, Sheet, Together } from "./sheet.js";
import { Shares, sharesWarning } from "./shares.js";

const PARTS = {
  availability: { title: "Availability", about: "When each option is on offer. One that is not listed always is." },
  prepare: { title: "Prepared columns", about: "Columns made for the choosers before this step runs. They are not kept in the tables." },
  attributes: { title: "Attributes", about: "Values that the utilities and the availability name. One under an option, or a set of them, holds for those only; elsewhere it is 0." },
};

export function StepPage({ step, open, edit, stepEdit, undo, changes, showing, seeGraph }) {
  const model = step.model;
  const here = `${step.id}|${((step.files || []).find((f) => f.open) || {}).file || ""}`;
  const [tab, setTab] = useKept(`${here}|tab`, "table");
  const [find, setFind] = useKept(`${here}|find`, "");
  const [picked, setPicked] = useKept(`${here}|picked`, []);
  const [pop, setPop] = useState(null);  // the open menu: "links", "fits" or "more"
  const menus = useRef(null);
  const top = useRef(null);
  useAway(menus, () => setPop(null));
  const go = (id, file) => { setPop(null); open(id, file); };
  const menu = (name) => setPop(pop === name ? null : name);

  const sheet = model && model.sheet;
  const width = model ? model.columns.length : 1;
  const valueOf = (cell) => Number(model.rows[Math.floor(cell / width)].values[model.columns[cell % width]]);
  const nests = model && model.tree ? badNests(model.tree, valueOf).map((b) => `The scale of nest ${b.code}: ${b.why[0].toLowerCase()}${b.why.slice(1)}.`) : [];
  const warning = sharesWarning(sheet);
  const problems = [...step.problems, ...(step.problems.length ? [] : nests), ...(warning ? [warning] : [])];  // lint says the nests' too
  const reads = step.reads_from.filter((d) => d.step);
  const inputs = step.reads_from.filter((d) => !d.step);

  // ---- tabs: the tables of the step's own specs, then the parts of the open one
  const files = (step.files || []);
  const now = files.find((f) => f.open) || { borrowed: false, role: "" };
  const own = now.borrowed ? [now] : files.filter((f) => !f.borrowed).sort((a, b) => (b.role === "member_model") - (a.role === "member_model"));
  const borrowed = files.filter((f) => f.borrowed && !f.open);
  const count = (section) => model.parts.filter((p) => p.section === section).length;
  const size = sheet && sheet.shape === "shares" ? sheet.rows.length : sheet && sheet.shape === "together" ? sheet.count : sheet && sheet.shape === "fixed" ? sheet.rows.length : model ? model.terms.length : 0;
  const settings = step.settings && step.settings.groups.filter((g) => g.rows.some((r) => !r.fixed));
  const tabs = !model ? [] : [
    ...own.map((f) => [f.open ? "table" : `file:${f.file}`, f.name && !f.borrowed ? f.name : sheet && sheet.shape === "shares" ? "Shares" : "Utility", f.open ? size : f.count, f]),
    ...Object.entries(PARTS).map(([k, p]) => [k, p.title, count(k)]),
    ["nests", "Nests", model.tree ? countNests(model.tree) : 0],
    ["settings", "Settings", settings && !now.borrowed ? settings.reduce((n, g) => n + g.rows.length, 0) : 0],
  ].filter(([k, , n]) => n || k === "table" && (sheet || model.key) || k === tab);
  const at = tabs.some(([k]) => k === tab) ? tab : tabs.length ? tabs[0][0] : "table";
  const show = (k, f) => {
    if (k === at || !leave()) return;
    if (f && !f.open) { kept.set(`${step.id}|${f.file}|tab`, "table"); open(step.id, f.file); } else { setFind(""); setTab(k); }
  };
  useEffect(() => { showing(at); }, [at]);
  useLayoutEffect(() => {  // the tab is scrolled to where it was when it was last open
    const page = top.current.parentElement;
    const spot = `${here}|${at}|spot`;
    const boxes = () => [page, page.querySelector(".sheet")].filter(Boolean);
    const were = kept.get(spot) || [];
    boxes().forEach((b, i) => b.scrollTo(...(were[i] || [0, 0])));
    const keep = () => kept.set(spot, boxes().map((b) => [b.scrollLeft, b.scrollTop]));
    page.addEventListener("scroll", keep, true);  // the sheet's too: a scroll does not bubble
    return () => page.removeEventListener("scroll", keep, true);
  }, [at]);
  useEffect(() => tableRoles(top.current.parentElement), []);
  const table = at === "table" && sheet;
  const list = step.list;
  const finder = html`<input class="find" type="search" aria-label="Find" placeholder=${PARTS[at] ? "Find a name" : sheet && ["shares", "together"].includes(sheet.shape) ? "Find a row" : "Find a term"}
    spellcheck="false" value=${find} onInput=${(e) => setFind(e.target.value)} />`;
  const move = async (to) => {  // the menu stays open, to move the step further
    await stepEdit(step.id, "move_step", { index: list.index, to });
    focusOn(() => document.activeElement === document.body && menus.current && menus.current.querySelector(".pop .btn:not(:disabled)"));
  };
  return html`<div class="head" ref=${top}><h1>${step.label}</h1><p class="mut say">${step.says}</p>
      <div class="menus" ref=${menus}>
        ${!step.checked ? html`<span class="mut sm">Checking…</span>` : problems.length ? html`<button class="nofit" aria-expanded=${pop === "fits" ? "true" : "false"} onClick=${() => menu("fits")}>Does not fit</button>` :
          step.reads_unfit.length ? html`<button class="nofit" aria-expanded=${pop === "fits" ? "true" : "false"} onClick=${() => menu("fits")}>Reads a step that does not fit</button>` : html`<span class="fits" title="Lint finds nothing wrong with this step">✓ Fits</span>`}
        ${model ? null : html`<span class="mut sm">${step.kind === "own code" ? "Your code" : step.kind === "code" ? "Python step" : "Matrix step"} <span class="mono">${step.uses}</span></span>`}
        ${model ? html`<button class="link" aria-expanded=${pop === "links" ? "true" : "false"} onClick=${() => menu("links")}>${reads.length ? `Reads ${plural(reads.length, "step")}` : "Reads the inputs"}, read by ${step.read_by.length}</button>` : null}
        <button class="dots" aria-label="More about this step" aria-expanded=${pop === "more" ? "true" : "false"} onClick=${() => menu("more")}>⋯</button>
        ${pop === "fits" && (problems.length || step.reads_unfit.length) ? html`<div class="pop">${problems.map((p) => html`<p class="bad">${p}</p>`)}
          ${step.reads_unfit.length ? html`<p>This step reads the spec of ${step.reads_unfit.map((s, i) => html`${i ? " and " : ""}<button class="slink" onClick=${() => go(s)}>${labelOf(s)}</button>`)}, which does not fit. Mend it there.</p>` : null}</div>` : null}
        ${pop === "links" ? html`<div class="pop"><h3>Reads what these steps write</h3>
          ${reads.length ? reads.map((d) => html`<p class="sm"><button class="slink" onClick=${() => go(d.step)}>${labelOf(d.step)}</button>${d.next_pass ? " (the pass before)" : ""} <span class="mut">${d.columns.join(", ")}</span></p>`) : html`<p class="mut sm">Only the inputs and skims.</p>`}
          ${inputs.length ? html`<p class="sm">The inputs <span class="mut">${inputs.flatMap((d) => d.columns).join(", ")}</span></p>` : null}
          <h3>Read by</h3>${step.read_by.length ? step.read_by.map((d) => html`<p class="sm"><button class="slink" onClick=${() => go(d.step)}>${labelOf(d.step)}</button>${d.next_pass ? " (the next pass)" : ""} <span class="mut">${d.columns.join(", ")}</span></p>`) : html`<p class="mut sm">No later step.</p>`}</div>` : null}
        ${pop === "more" ? html`<div class="pop"><h3>Its place in the run</h3><p><button class="link" onClick=${seeGraph}>Show in the graph</button></p>
          ${list ? html`<div class="row-gap"><button class="btn" disabled=${list.index <= list.first} onClick=${() => move(list.index - 1)}>Move up</button>
              <button class="btn" disabled=${list.index >= list.last} onClick=${() => move(list.index + 1)}>Move down</button>
              <button class="btn" disabled=${list.first === list.last} title=${list.first === list.last ? `It is the only step of its ${list.scope}` : ""} onClick=${() => { if (!leave()) return; setPop(null); stepEdit(step.id, "take_out_step", { index: list.index }); }}>Take out</button></div>
            <p class="mut sm">${list.owned ? html`Saved in <span class="mono">${list.file}</span>.` : html`Saved as one line of <span class="mono">steps:</span> in project.yaml.`}</p>` : html`<p class="mut sm">It cannot be moved from here.</p>`}
          <h3>Written in</h3><p class="mono sm">${step.declared.file}${step.declared.line ? `, line ${step.declared.line}` : ""}</p>
          ${model && at !== "settings" && !now.borrowed ? html`<h3>Settings</h3><p><button class="link" onClick=${() => { if (!leave()) return; setPop(null); setTab("settings"); }}>Add a setting</button></p>` : null}</div>` : null}
      </div></div>
    ${!model ? html`<${Flow} step=${step} edit=${edit} open=${open} />` : html`
    <nav class="tabbar" aria-label="Parts of the model">
      ${now.borrowed ? html`<button class="link" onClick=${() => show("back", { ...files[0], open: false })}>‹ ${step.label}</button><b class="mono sm">${now.file}</b>` : null}
      ${tabs.map(([k, name, n, f]) => html`<button class="sht" aria-current=${k === at ? "true" : "false"} onClick=${() => show(k, f)}>${name} <span class="mut">${n || ""}</span></button>`)}
      ${borrowed.length && !now.borrowed ? html`<span class="right also">Also reads ${borrowed.map((f, i) => html`${i ? ", " : ""}<button class="slink" title=${f.shown} onClick=${() => show(f.file, f)}>${f.file}</button>`)}</span>` : null}
    </nav>
    ${model.problem ? html`<div class="sheet"><p class="error pad20">${model.problem}</p></div>` : html`
      ${table && !["fixed", "shares"].includes(sheet.shape) || PARTS[at] ? html`<div class="toolbar">${finder}
        ${table ? (sheet.picks || []).map((p, i) => p.options.length < 2 ? null : p.options.length > 12 ? html`<label class="sm">${p.name} <select value=${picked[i] || 0} onChange=${(e) => { const x = [...picked]; x[i] = Number(e.target.value); setPicked(x); }}>${p.options.map((o, k) => html`<option value=${k}>${o.name}</option>`)}</select></label>` :
          html`<div class="segs" role="group" aria-label=${p.name}>${p.options.map((o, k) => html`<button class=${`seg${k === (picked[i] || 0) ? " on" : ""}`} aria-pressed=${k === (picked[i] || 0) ? "true" : "false"} title=${o.id} onClick=${() => { const x = [...picked]; x[i] = k; setPicked(x); }}>${o.name}</button>`)}</div>`) : null}
        ${table ? html`<${Legend} model=${model} />` : null}
        ${PARTS[at] ? html`<span class="mut sm">${PARTS[at].about}</span>` : null}</div>` : null}
      ${at === "nests" ? html`<${Nests} step=${step} edit=${edit} changes=${changes} />` :
        at === "settings" ? html`<div class="sheet"><div class="setpage"><${Settings} step=${step} edit=${edit} /></div></div>` :
        PARTS[at] ? html`<${Parts} key=${at} model=${model} section=${at} find=${find} open=${open} step=${step} />` :
        !sheet ? html`<${Sheet} step=${{ ...step, model: { ...model, sheet: EMPTY } }} edit=${edit} open=${open} find=${find} picked=${picked} changes=${changes} />` :
        sheet.shape === "shares" ? html`<${Shares} step=${step} edit=${edit} undo=${undo} open=${open} find=${find} finder=${finder} changes=${changes} />` :
        sheet.shape === "together" ? html`<${Together} step=${step} edit=${edit} find=${find} changes=${changes} />` :
        sheet.shape === "fixed" ? html`<${Fixed} step=${step} />` :
        html`<${Sheet} step=${step} edit=${edit} open=${open} find=${find} picked=${picked} changes=${changes} />`}`}`}`;
}

// a spec with no terms yet
const EMPTY = { shape: "value", columns: [{ id: "value", name: "Value", short: "Value" }], groups: [], picks: [], refs: [], labels: [], rows: [], blocks: null, unused: [] };

function Parts({ model, section, find, open, step }) {
  const asked = useAsked(model, open, step.id);
  const words = find.trim().toLowerCase();
  const rows = model.parts.filter((p) => p.section === section && (!words || `${p.under} ${p.name} ${p.text}`.toLowerCase().includes(words)));
  let under = null;
  return html`<div class="sheet"><div class="parts">
    ${section === "availability" && model.alternatives_from ? html`<p class="note">Each row of ${model.alternatives_from} is an option.</p>` : null}
    ${rows.map((p) => {
      const title = section === "availability" ? null : p.under && p.under !== under ? html`<h3 class="mono under">${p.under}</h3>` : null;
      under = p.under;
      const at = `p${p.index}`;
      return html`<div key=${p.index}>${title}<${PartRow} part=${p} name=${section === "availability" ? p.under || "every option" : p.name} ask=${asked.ask(at)} on=${asked.on(at)} />${asked.answer(at)}</div>`;
    })}
    ${rows.length ? null : html`<p class="mut none">Nothing matches.</p>`}
    <p class="mut sm help">Click a name to see what it is. To change this part, edit ${model.file}: the page follows.</p>
    <${Files} model=${{ file: model.file, owned: model.owned, overrides: model.overrides }} /></div></div>`;
}
