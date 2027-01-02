// The pages Input tables, Skims and Map layers of the Project screen (ui/data_page.py): a row for each table with its file, and under it
// which column of the file is which column of the table; what is missing; and the skims. The rows below these are as on the other pages.
import { html, useContext, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { Box, Stopped, plural, soft } from "./common.js";
import { Got, ToGet, useGetting } from "./fetch-files.js";
import { Control, Rows } from "./setting.js";

const FILE = "project.yaml";
const changesAt = (changes, path) => changes.groups.flatMap((g) => g.items).filter((c) =>
  c.key && c.file === FILE && path.every((k, i) => String(c.key[i]) === k));

// what a row says at its right: where its value is from, or what it was and Undo
function From({ from, mine, name, undo, was }) {
  if (!mine.length) return html`<div class="sfrom"><span class=${from === "this project" ? "own" : ""}>${from}</span></div>`;
  const made = mine.some((c) => c.here);
  return html`<div class="sfrom"><span class="was">${was || "changed"}</span>
    <button class="link" aria-label=${`Undo ${name}`} onClick=${() => undo({ items: mine.map((c) => c.id), made_here: made })}>Undo</button></div>`;
}

// page: as the server gives it; reads: changes with the project's files; post: sends an edit; shown(page): the page after one; again: reads it once more
export function DataPage({ page, reads, changes, post, shown, undo, set, open, again }) {
  const send = async (op, args) => {
    const out = await post({ op, page: page.page, ...args });
    if (out && out.page) shown(out.page);
    return Boolean(out);
  };
  const [opened, setOpened] = useState(() => ((page.tables || []).find(unfit) || {}).table || null);  // the first that does not fit
  const [added, setAdded] = useState([]);  // tables that no file fills yet, and one is picked for
  useEffect(() => {  // a file put in the folder meanwhile shows when the window is looked at again
    window.addEventListener("focus", again);
    return () => window.removeEventListener("focus", again);
  }, [again]);
  const getting = useGetting(reads, again);
  const missing = html`<${Got} getting=${getting} />${page.lacks && page.lacks.length ? html`<${ToGet} items=${page.lacks} getting=${getting} />` : null}`;
  if (page.skims) return html`${missing}<${Skims} key=${JSON.stringify(page.skims.raw)} skims=${page.skims} changes=${changes} send=${send} undo=${undo} />`;
  if (page.for_maps) return html`<${Got} getting=${getting} />${page.for_maps.length ? html`<${ToGet} items=${page.for_maps} head="For the maps" says="Only the maps of this app read these. A run goes without them." getting=${getting} />` : null}`;
  const others = page.more.filter(([id]) => !added.includes(id));
  const tables = [...page.tables, ...page.more.filter(([id]) => added.includes(id)).map(([id, name]) => ({
    table: id, name, file: "", from: "", path: "", wrong: "", columns: [], has: [], rows: [], matched: 0 }))];
  return html`${missing}
    <section class="stables"><div class="shead"><h2>Tables</h2><span class="mut sm">Their files are in <span class="mono">${page.folder}</span></span></div>
      ${tables.length ? tables.map((t) => html`<${Table} key=${t.table} t=${t} files=${page.files} changes=${changes} send=${send} undo=${undo} set=${set} go=${open}
        open=${opened === t.table} flip=${(on) => setOpened(on ? t.table : null)} />`) : html`<p class="mut sm sfile">No table is read from a file here.</p>`}
      ${others.length ? html`<div class="sadd"><select aria-label="Add a file for another table" value="" onChange=${(e) => { if (e.target.value) setAdded([...added, e.target.value]); }}>
        <option value="">Add a file for another table…</option>${others.map(([id, name]) => html`<option value=${id}>${name}</option>`)}</select></div>` : null}
    </section>`;
}

// the file of an entry of inputs: "households", or {file: households, rename: {...}}
const fileIn = (was) => { const file = /^\{/.test(was || "") ? (/^\{file: ([^,}]+)/.exec(was) || [])[1] : was; return file ? `was ${file}` : ""; };
const unfit = (t) => t.there && t.matched < t.columns.length;

// ---------------------------------------------------------------------- a table and its file
function Table({ t, files, changes, send, undo, set, go, open, flip }) {
  const mine = changesAt(changes, ["inputs", t.table]), file = mine.find((c) => c.key[2] === "file" || c.key.length === 2);
  const need = t.columns.length, left = need - t.matched;
  const pick = async (name) => {
    if (await send("set_table", { table: t.table, input: name, was: t.file })) flip(Boolean(name));
  };
  const says = t.wrong || (t.out ? "Left out: nothing fills it here." : !t.file ? t.python ? `Made by ${t.python}.` : t.needed ? "The models need it. Pick its file." : "" :
    !t.there ? `${t.path || t.file} is not there yet.` : t.python ? `Read by ${t.python}.` : "");
  const fits = t.there && need > 0;
  return html`<div class=${`srow stable${mine.length ? " ch" : ""}${open ? " open" : ""}`}>
      <div class="sname">${t.name}<small class="mono">${`inputs.${t.table}`}</small></div>
      <div class="sctl"><${Control} control=${{ kind: "file", choices: files, empty: "pick a file" }} value=${t.file} edited=${mine.length > 0} label=${`File of ${t.name}`} save=${pick} /></div>
      <div class="ssays">${fits ? html`<span class=${left ? "warn" : "fitted"}>${left ? `${t.matched} of ${need} columns matched` : `All ${need} columns matched`}</span> ` : null}${says ? html`<span class=${t.wrong || (!t.file && t.needed && !t.python) ? "warn" : ""}>${says}</span> ` : null}
        ${!t.out && (t.has.length || t.rows.length) ? html`<button class="link" aria-expanded=${open ? "true" : "false"} aria-label=${`Columns of ${t.name}`} onClick=${() => flip(!open)}>${open ? "Close" : !t.has.length || !need ? "More" : left ? "Match them" : "Columns"}</button>` : null}</div>
      <${From} from=${t.from} mine=${mine} name=${t.name} undo=${undo} was=${fileIn(file && file.was)} /></div>
    ${open && !t.out ? html`<div class="sopen">
      ${t.has.length && need ? html`<${Columns} t=${t} send=${send} />` : null}
      ${t.rows.length ? html`<${More} t=${t} send=${send} changes=${changes} set=${set} undo=${undo} go=${go} />` : null}</div>` : null}`;
}

// each column that the models need, and the one of the file that fills it
function Columns({ t, send }) {
  const locked = useContext(Stopped);
  const [busy, setBusy] = useState(false);
  const likely = t.columns.filter((c) => c.guess);
  const match = async (columns) => { setBusy(true); await send("set_table", { table: t.table, columns }); setBusy(false); };
  const values = Object.fromEntries(t.has), used = Object.fromEntries(t.columns.filter((c) => c.column).map((c) => [c.column, c.name]));
  return html`<div class="cmatch" role="table" aria-label=${`Columns of ${t.name}`}>
    <div class="cm chd" role="row"><span role="columnheader">The models need</span><span role="columnheader">Column in <span class="mono">${t.path.split("/").pop()}</span></span><span role="columnheader">Some values</span></div>
    ${likely.length ? html`<div class="ctake"><button class="btn strong" disabled=${locked || busy} onClick=${() => match(Object.fromEntries(likely.map((c) => [c.name, c.guess])))}>
      ${likely.length === 1 ? "Use the one that looks right" : `Use the ${likely.length} that look right`}</button><span class="mut sm">Check them below. Each can be changed after.</span></div>` : null}
    ${t.columns.map((c) => html`<div class=${`cm${c.column || c.made ? "" : " lost"}`} role="row" key=${c.name}>
      <div class="cn" role="cell"><b class="mono">${soft(c.name)}</b>${c.says || c.unit ? html`<small>${!c.says ? c.unit : c.unit && !c.says.includes(c.unit) ? `${c.says} (${c.unit})` : c.says}</small>` : null}</div>
      <div class="cc" role="cell"><select aria-label=${`Column for ${c.name}`} class=${c.column || c.made ? "" : "unset"} disabled=${locked || busy} value=${c.column} onChange=${(e) => match({ [c.name]: e.target.value || null })}>
          <option value="">${c.how || "Pick a column"}</option>${t.has.map(([name]) => html`<option value=${name}>${name}${used[name] && used[name] !== c.name ? ` (now ${used[name]})` : ""}</option>`)}</select>
        ${c.guess ? html`<button class="link" disabled=${locked || busy} aria-label=${`Use ${c.guess} for ${c.name}`} onClick=${() => match({ [c.name]: c.guess })}>Use <span class="mono">${c.guess}</span></button>` : null}</div>
      <div class=${`cv mono${c.column ? "" : " mut"}`} role="cell">${values[c.column || c.guess] || ""}</div></div>`)}</div>`;
}

// what few files need: a function that reads them, lines to pass over, numbers for the rows, or no file at all
function More({ t, send, changes, set, undo, go }) {
  const [on, setOn] = useState(t.rows.some((r) => r.written) && !t.columns.length);
  return html`<div class="smore"><button class="link" aria-expanded=${on ? "true" : "false"} onClick=${() => setOn(!on)}>${on ? "Less" : "More about this file"}</button>
    ${on ? html`<${Rows} rows=${t.rows} changes=${changes} set=${set} undo=${undo} open=${go} />
      ${t.needed ? null : html`<div class="sadd"><button class="btn" onClick=${() => send("set_table", { table: t.table, out: true })}>Leave this table out</button></div>`}` : null}</div>`;
}

// ---------------------------------------------------------------------- the commands that bring files
// rows: those of this project's own; a new one is written whole
export function Fetches({ rows, changes, set, undo, open, post, shown }) {
  const [form, setForm] = useState(null);  // {name, files, command}
  const files = form ? form.files.split(/[,\n]/).map((f) => f.trim()).filter(Boolean) : [];
  const ready = form && form.name.trim() && files.length && form.command.trim();
  const save = async () => {
    if (!ready) return;
    const out = await post({ op: "set_key", file: FILE, path: ["fetch", form.name.trim()], value: { files, command: form.command.trim() }, was: null, page: "data" });
    if (out) { setForm(null); shown(out.page); }
  };
  const box = (key, says) => html`<input class="sbox left wide" aria-label=${says} placeholder=${says} value=${form[key]} onInput=${(e) => setForm({ ...form, [key]: e.target.value })} />`;
  return html`<section class="sfetch"><div class="shead"><h2>Commands that bring files</h2><span class="mut sm">Shown to anyone who opens the project without them. Nothing runs one unasked</span></div>
    ${rows.length ? html`<${Rows} rows=${rows} changes=${changes} set=${set} undo=${undo} open=${open} />` : null}
    ${form ? html`<div class="srow adding" onKeyDown=${(e) => { if (e.key === "Enter" && e.target.tagName === "INPUT") save(); if (e.key === "Escape") setForm(null); }}>
      <div class="sname">${box("name", "What it brings")}</div><div class="sctl">${box("files", "Its files, with commas")}${box("command", "The command")}</div>
      <div class="ssays"><span class="mono">{inputs}</span> in the command is the folder of the input files.</div>
      <div class="sfrom row-gap"><button class="btn strong" disabled=${!ready} onClick=${save}>Add</button><button class="link" onClick=${() => setForm(null)}>Cancel</button></div></div>` :
      html`<div class="sadd"><button class="btn" onClick=${() => setForm({ name: "", files: "", command: "" })}>Add a command</button></div>`}</section>`;
}

// ---------------------------------------------------------------------- the skims
function Skims({ skims: s, changes, send, undo }) {
  const locked = useContext(Stopped);
  const [more, setMore] = useState(null);  // a layer to add, or a pattern: {kind, text}
  const mine = changesAt(changes, ["skims"]), many = s.layers.length > 1;
  const times = s.times.map((x) => [x.pattern, x.number]);
  const save = (layers, numbers = times) => { setMore(null); return send("set_skims", { layers, times: layers.length ? numbers : [], was: s.raw }); };
  const layer = (k, change) => save(s.layers.map((l, i) => i === k ? { ...l, ...change } : l).filter((l) => l.files.length));
  const layers = s.layers.length ? s.layers : [{ files: [], small: "" }];
  const put = (k, change) => save(s.layers, times.map((x, i) => i === k ? change(x) : x).filter(([p, n]) => p && n !== ""));
  const files = (l, k) => {
    const store = l.files.length === 1 && !l.files[0].endsWith(".omx"), rest = s.choices.filter((c) => !l.files.includes(c) && (!l.files.length || c.endsWith(".omx")));
    const label = k ? `Skims over them ${k}` : "Files of the skims";
    return html`${l.files.map((f) => html`<span class="sone mono" key=${f}>${f}<button aria-label=${`Take out ${f}`} disabled=${locked} onClick=${() => layer(k, { files: l.files.filter((x) => x !== f) })}>×</button></span>`)}
      ${store ? null : html`<${Control} control=${{ kind: "file", choices: rest, empty: l.files.length ? "add a file" : "pick a file" }} value="" label=${`Add to ${label}`}
        save=${(f) => !f ? true : s.layers.length ? layer(k, { files: [...l.files, f] }) : save([{ files: [f], small: "" }])} />`}`;
  };
  return html`<section class="sskims"><div class="shead"><h2>Files</h2></div><div class="srows">
    ${layers.map((l, k) => html`<div class=${`srow${mine.length ? " ch" : ""}`} key=${k}><div class="sname">${k ? "Laid over them" : "Skim files"}<small class=${k ? "" : "mono"}>${k ? "what is in both is read from here" : "skims"}</small></div>
      <div class="sctl">${files(l, k)}</div>
      <div class="ssays">${k ? "" : s.none ? html`<span class="warn">${s.none}</span>` : `${s.says}${l.files.length > 1 ? " Several files are read as one." : ""}`}</div>
      ${k ? html`<div class="sfrom"></div>` : html`<${From} from=${s.from} mine=${mine} name="the skims" undo=${undo} />`}</div>
      ${k || !l.files.length ? null : html`<div class="srow under"><div class="sname">Small zones</div><div class="sctl"><${Control} control=${{ kind: "file", choices: s.choices.filter((c) => !c.endsWith(".omx") && !l.files.includes(c)), empty: "none" }} value=${l.small} label="Small zones" save=${(f) => layer(0, { small: f || "" })} /></div>
        <div class="ssays">Two levels of zones: the folder of the small ones, with the skims between pairs of them.</div><div class="sfrom"></div></div>`}`)}
    ${s.times.map((x, k) => html`<div class="srow stimes" key=${x.pattern}><div class="sname">Scaled skims</div>
      <div class="sctl"><${Box} class="sbox left mono" aria-label=${`Which skims ${k + 1}`} value=${x.pattern} save=${(p) => put(k, ([, n]) => [p, n])} />
        <span class="mut">×</span><${Box} class="sbox" inputmode="decimal" aria-label=${`Number for ${x.pattern}`} value=${x.number} save=${(n) => put(k, ([p]) => [p, n])} />
        <button class="link" disabled=${locked} aria-label=${`Delete ${x.pattern}`} onClick=${() => save(s.layers, times.filter((_, i) => i !== k))}>Delete</button></div>
      <div class="ssays">${x.warn ? html`<span class="warn">${x.warn}</span>` : `${x.fits === null ? "" : `${plural(x.fits, "skim")}. `}${k ? "" : "* is any text, a|b is either. Every period of them."}`}</div><div class="sfrom"></div></div>`)}
    ${more ? html`<${NewOne} more=${more} choices=${s.choices} taken=${times.map(([p]) => p)} close=${() => setMore(null)}
      add=${(a, n) => more.kind === "layer" ? save([...s.layers, { files: [a], small: "" }]) : save(s.layers, [...times, [a, n]])} />` : s.layers.length ? html`<div class="sadd row-gap">
      <button class="btn" disabled=${locked} onClick=${() => setMore({ kind: "times" })}>Scale some skims</button>
      <button class="btn" disabled=${locked} onClick=${() => setMore({ kind: "layer" })}>Lay ${many ? "more" : "other"} skims over these</button></div>` : null}</div></section>`;
}

function NewOne({ more, choices, taken, add, close }) {
  const [name, setName] = useState(""), [number, setNumber] = useState("");
  const times = more.kind === "times", box = useRef(null);
  useLayoutEffect(() => box.current.focus(), []);
  const wrong = times && taken.includes(name.trim()) ? `There is a number for ${name.trim()} already.` : times && number && !(Number(number) >= 0) ? "Type a number of 0 or more." : "";
  const ready = name.trim() && (!times || number.trim()) && !wrong;
  const save = () => { if (ready) add(name.trim(), number.trim()); };
  return html`<div class="srow adding" onKeyDown=${(e) => { if (e.key === "Enter" && e.target.tagName === "INPUT") save(); if (e.key === "Escape") close(); }}>
    <div class="sname">${times ? "Scaled skims" : "Skims over them"}</div>
    <div class="sctl"><input ref=${box} class=${`sbox left mono${times ? "" : " wide"}`} list=${times ? null : "skims-to-lay-over"} aria-label=${times ? "Which skims" : "File of the skims"} placeholder=${times ? "*_FAR" : "a file"} value=${name} onInput=${(e) => setName(e.target.value)} />
      ${times ? html`<span class="mut">×</span><input class="sbox" inputmode="decimal" aria-label="Number" placeholder="1.2" value=${number} onInput=${(e) => setNumber(e.target.value)} />` : html`<datalist id="skims-to-lay-over">${choices.map((c) => html`<option value=${c}></option>`)}</datalist>`}</div>
    <div class="ssays">${wrong ? html`<span class="warn">${wrong}</span>` : times ? "* is any text, a|b is either. They are multiplied by the number: 1.2 is 20% more. For one scenario, see the Scenarios tab." : "A skim that both have is read from this one."}</div>
    <div class="sfrom row-gap"><button class="btn strong" disabled=${!ready} onClick=${save}>Add</button><button class="link" onClick=${close}>Cancel</button></div></div>`;
}
