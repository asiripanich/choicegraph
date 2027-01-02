// The parts of a model beside its terms: when each option is on offer, the columns made before the step runs, the values
// that the utilities name, and the options themselves. Every formula is written as a term is, in its place.
import { html, useState } from "./vendor/preact-htm.js";
import { focusOn, inCase, leave, plural, useDraft, useFirst } from "./common.js";
import { Briefs, PartRow, useAsked } from "./names.js";
import { OptionFormula } from "./option-formula.js";
import { Files } from "./model-table.js";
import { TermEditor, useWriting } from "./edit-terms.js";

export const PARTS = {
  availability: { title: "Availability", about: "When each alternative is available. One that is not listed always is." },
  prepare: { title: "Prepared columns", about: "Columns made for the choosers before this step runs. They are not kept in the tables." },
  attributes: { title: "Attributes", about: "Values that the utilities and the availability name. One under an alternative, or a group of them, holds for those only; elsewhere it is 0." },
  alternatives: { title: "Alternatives", about: "The alternatives of the choice, in the order of the table, and the groups of them that formulas name." },
};

// the settings of the spec that are a formula each, on the tab they belong to
const LEGS = { orig: "From", dest: "To", period: "Time of day", back_period: "Time of day, on the way back", primary: "The main destination", via: "The stop on the way" };
const own = (p) => {
  const [top, key, more] = p.name.split(".");
  if (top === "filter") return { tab: "availability", under: "Who makes this choice", name: "chosen by", ask: "Who makes this choice" };
  if (top === "available") return { tab: "availability", under: "What can be chosen", name: "available", ask: "What can be chosen" };
  if (top === "od" && key) return { tab: "attributes", under: "Where level of service is read", name: LEGS[key] || key, ask: `Level of service, ${(LEGS[key] || key).toLowerCase()}` };
  if (top === "keys" && key && more !== "values") return { tab: "attributes", under: "What picks a coefficient's row", name: key, ask: `Key ${key}` };
  return null;
};

export const countPart = (model, section) => section === "alternatives" ? model.options.length : model.parts.filter((p) => p.section === section).length;

const HOLDS = /^for\s+\w+\s+in\s+(\w+)$/;
const idOf = (p) => `${p.section}|${p.under}|${p.name}`;

export function Formulas({ model, section, find, open, step, edit, picked }) {
  const asked = useAsked(model, open, step.id);
  const [editing, write, shut] = useWriting();  // the formula that is written (edit-terms.js), and whose it is: id and part
  const [opened, setOpened] = useState(null);  // the row that tells what its names are
  const nameOf = (code) => (model.options.find((o) => o.code === code) || { name: code }).name;
  const words = find.trim().toLowerCase();
  const fits = (p) => !words || `${p.under} ${nameOf(p.under)} ${p.name} ${p.text} ${p.comment}`.toLowerCase().includes(words);
  const settings = model.parts.filter((p) => p.section === "settings" && (own(p) || {}).tab === section && fits(p));
  const rows = model.parts.filter((p) => p.section === section && fits(p));
  const every = section === "availability" && rows.some((p) => !p.under);  // one rule for all options
  const start = (p, at = null) => write(p ? { id: idOf(p), part: p, text: p.text, name: p.comment || "", at } : { id: "new", under: "", called: "" });
  const close = (how) => {
    const { id } = editing;
    shut(editing);
    if (how !== "left") focusOn(() => document.querySelector(id === "new" || id === "filter" ? ".adds .link" : `.kv[data-id="${CSS.escape(id)}"] .kl .link`));
  };
  const send = (op, p, more) => edit(op, { section: p.section, under: p.under, name: p.name, was: p.text, ...more });
  // plain: it can not be taken out
  const writer = (p, title, plain) => html`<${TermEditor} key=${idOf(p)} model=${model} section=${/^od\./.test(p.name) ? /period$/.test(p.name) ? "period" : "end" : section} held=${editing} title=${title} what="formula" below hint=${HINT[section]}
    save=${({ text, name }) => send("set_formula", p, { text, says: name })} close=${close} remove=${plain ? null : async () => { if (await send("delete_formula", p)) shut(editing); }} />`;
  const row = (p, name, title, plain) => {
    const at = `p${p.index}`, fixed = p.name.endsWith(":"), mine = editing && editing.id === idOf(p);
    if (mine) return html`<div class="kv writes" data-id=${idOf(p)}><span class=${typeof name === "string" ? "mono kn" : "kn"}>${name}</span>${writer({ ...p, text: editing.text }, title, plain)}</div>`;
    const refs = [...new Set(p.tokens.map((k) => k.ref))].filter((r) => r && model.brief[r]), open = opened === idOf(p);
    return html`<${PartRow} model=${model} part=${p} name=${name} says=${p.comment} write=${fixed ? null : (to) => start(p, to)} label=${title} open=${open}
      flip=${refs.length ? () => setOpened(open ? null : idOf(p)) : null}>${open ? html`<div class="kopen"><${Briefs} model=${model} refs=${refs} ask=${asked.ask(at)} on=${asked.on(at)} />${asked.answer(at)}</div>` : null}<//>`;
  };
  let under = null;
  const head = (text, code) => { const title = text && text !== under ? html`<h3 class="under">${text}${code && code !== text ? html` <span class="mono nk">${code}</span>` : null}</h3>` : null; under = text; return title; };
  // the head of an option's attributes, and under it the whole utility of the option, which they are a part of
  const heading = (code) => {
    const title = head(underSays(code, nameOf), code);
    return title ? html`${title}<${OptionFormula} model=${model} option=${code} name=${nameOf(code)} picked=${picked} />` : null;
  };
  const shown = [...settings, ...rows];
  const lost = editing && editing.part && !model.parts.some((p) => idOf(p) === editing.id);
  const noFilter = section === "availability" && model.key && !words && !model.parts.some((p) => ["filter", "available"].includes(p.name));
  return html`<div class="sheet"><div class="parts">
    ${section === "availability" && model.alternatives_from ? html`<p class="note">Each row of ${model.alternatives_from} is an alternative.</p>` : null}
    ${editing && editing.id === "new" ? html`<${NewFormula} model=${model} section=${section} held=${editing} edit=${edit} close=${close} nameOf=${nameOf} />` :
      editing && editing.id === "filter" ? html`<div class="det new"><b class="sm">Who makes this choice</b>${writer({ section: "settings", under: "", name: "filter", text: null }, "Who makes this choice", true)}</div>` :
      html`<p class="row-gap adds">${every ? null : html`<button class="link" onClick=${() => start(null)}>${ADD[section]}</button>`}
        ${noFilter ? html`<button class="link" onClick=${() => write({ id: "filter" })}>Limit who makes this choice</button>` : null}</p>`}
    ${lost ? html`<div class="det new"><p class="warn">The file no longer has the formula you are editing.</p>${writer(editing.part, "Your formula")}</div>` : null}
    ${settings.map((p) => { const o = own(p); return html`<div key=${p.index}>${head(o.under)}${row(p, o.name, o.ask, p.name.startsWith("od."))}</div>`; })}
    ${(under = null)}
    ${settings.length && rows.length ? html`<h3 class="under">${PARTS[section].title}</h3>` : null}
    ${rows.map((p) => section === "availability" ?
      html`<div key=${p.index}>${row(p, p.under ? html`<span class="on">${underSays(p.under, nameOf)}</span>${p.under === nameOf(p.under) ? null : html`<span class="mono nk">${p.under}</span>`}` : "every alternative", `When ${p.under ? underSays(p.under, nameOf) : "an alternative"} is available`)}</div>` :
      html`<div key=${p.index}>${p.under ? heading(p.under) : under ? head("Every alternative") : null}${row(p, p.name, `${p.name}${p.under ? `, ${underSays(p.under, nameOf)}` : ""}`)}</div>`)}
    ${shown.length ? null : html`<p class="mut none">${words ? "Nothing matches." : EMPTY[section]}</p>`}
    <${Files} model=${{ file: model.file, owned: model.owned, overrides: model.overrides }} /></div></div>`;
}

const ADD = { availability: "Add a rule", prepare: "Add a column", attributes: "Add an attribute" };
const EMPTY = { availability: "Every alternative is always available.", prepare: "No columns are made before this step runs.", attributes: "The utilities name no attribute." };
const HINT = { availability: "od.DISTWALK < 3", prepare: "household.income / 1000", attributes: "od.TIME + 10" };

function underSays(under, nameOf) {
  const loop = HOLDS.exec(under);
  return loop ? `each of ${loop[1]}` : nameOf(under);
}

// what a new formula is called or what it holds for, above the box it is typed in
function NewFormula({ model, section, held, edit, close, nameOf }) {
  const [name, setName] = useState(held.id_name || "");
  const first = useFirst();
  const has = new Set(model.parts.filter((p) => p.section === "availability").map((p) => p.under));
  const open = model.options.filter((o) => section !== "availability" || !has.has(o.code));
  const table = section === "availability" && !!model.alternatives_from;  // its rows are the options: one rule for all
  const [under, setUnder] = useState(held.under || (section === "availability" && !table && open.length ? open[0].code : ""));
  const loops = [...new Set([...Object.keys(model.sets).map((s) => `for alt in ${s}`), ...model.parts.map((p) => p.under).filter((u) => HOLDS.test(u))])].filter((u) => section !== "availability" || !has.has(u));
  const named = section === "availability" || /^[^\W\d]\w*$/.test(name);
  const mine = { section, under, name: section === "availability" ? "" : name };
  const save = ({ text, name: says }) => edit("set_formula", { ...mine, text, says, was: null });
  const shut = (how) => {
    close(how);
    if (how !== "left" && how !== "cancel") focusOn(() => document.querySelector(`.kv[data-id="${CSS.escape(idOf(mine))}"] .kl .link`));  // it stands with those like it
  };
  return html`<div class="det new"><${TermEditor} model=${model} section=${section} held=${held} title=${ADD[section]} what="formula" below save=${save} close=${shut} ready=${named} hint=${HINT[section]} word="Add">
    <div class="newset">${section === "availability" ? null : html`<label class="sm">Name <input class="txt" ref=${first} value=${name} onInput=${(e) => { held.id_name = e.target.value; setName(e.target.value); }} /></label>`}
      ${section === "prepare" || table ? null : html`<label class="sm">${section === "availability" ? "Alternative" : "Holds for"} <select value=${under} onChange=${(e) => { held.under = e.target.value; setUnder(e.target.value); }}>
        ${section === "attributes" ? html`<option value="">every alternative</option>` : null}
        ${open.map((o) => html`<option value=${o.code}>${o.name}${o.name === o.code ? "" : ` (${o.code})`}</option>`)}
        ${loops.map((u) => html`<option value=${u}>${underSays(u, nameOf)}</option>`)}</select></label>`}</div>
    ${name && !named ? html`<p class="warn">A name has letters, digits and _, and does not start with a digit.</p>` : null}<//></div>`;
}

// ---------------------------------------------------------------------- the options, and the groups of them
export function Options({ model, find, edit, picked }) {
  const [adding, setAdding] = useState(null);  // "option", or a group: {name: null for a new one, members}
  const words = find.trim().toLowerCase();
  const start = (what) => { if (leave()) setAdding(what); };
  const nestOf = (code, node = model.tree) => node ? node.children.reduce((got, c) => got || (c.children.length ? nestOf(code, c) : c.code === code ? node.name : null), null) : null;
  const rules = new Set(model.parts.filter((p) => p.section === "availability").map((p) => p.under));
  const rows = model.options.filter((o) => !words || `${o.name} ${o.code}`.toLowerCase().includes(words));
  const nameOf = (code) => (model.options.find((o) => o.code === code) || { name: code }).name;
  return html`<div class="sheet"><div class="parts">
    ${rows.map((o) => { const nest = nestOf(o.code); return html`<div class="kv" key=${o.code} data-id=${o.code}><span class="kn"><span class="on">${o.name}</span>${o.name === o.code ? null : html`<span class="mono nk">${o.code}</span>`}</span>
      <span class="mut sm">${[nest && nest !== "Every alternative" ? `in the nest ${nest}` : "", rules.has(o.code) ? "available by a rule" : ""].filter(Boolean).join(", ")}</span>
      <button class="link sm" aria-label=${`Take out ${o.name}`} onClick=${() => { if (leave()) edit("delete_option", { name: o.code }); }}>Take out</button>
      <${OptionFormula} model=${model} option=${o.code} name=${o.name} picked=${picked} /></div>`; })}
    ${rows.length ? null : html`<p class="mut none">Nothing matches.</p>`}
    ${adding === "option" ? html`<${NewOption} model=${model} edit=${edit} close=${() => setAdding(null)} />` : html`<p class="adds"><button class="link" onClick=${() => start("option")}>Add an alternative</button></p>`}
    <h3 class="under">Groups</h3>
    ${Object.entries(model.sets).map(([name, members]) => adding && adding.name === name ? html`<${Group} key=${name} model=${model} group=${adding} edit=${edit} close=${() => setAdding(null)} />` :
      html`<div class="kv" key=${name}><span class="mono kn">${name}</span><span class="sm">${members.map(nameOf).join(", ")}</span>
        <button class="link sm" aria-label=${`Edit group ${name}`} onClick=${() => start({ name, members })}>Edit</button></div>`)}
    ${Object.keys(model.sets).length ? null : html`<p class="mut sm">None. A formula can hold for a group: an attribute for each of them, or a nest.</p>`}
    ${adding && adding.name === null ? html`<${Group} model=${model} group=${adding} edit=${edit} close=${() => setAdding(null)} />` : html`<p class="adds"><button class="link" onClick=${() => start({ name: null, members: [] })}>Add a group</button></p>`}
    <${Files} model=${model} /></div></div>`;
}

function NewOption({ model, edit, close }) {
  const [name, setName] = useState("");
  const [like, setLike] = useState("");
  const first = useFirst();
  const sent = useDraft(name.trim() || null, "alternative");
  const add = async () => {
    const code = name.trim();
    if (!code || !await sent(edit("add_option", { name: code, like }))) return;
    close();
    focusOn(() => document.querySelector(`.kv[data-id="${CSS.escape(code)}"] button`));  // it stands beside the one it is like
  };
  return html`<div class="det new" onKeyDown=${(e) => { if (e.key === "Escape") close(); }}><div class="newset"><label class="sm">Name <input class="txt" ref=${first} value=${name} placeholder=${inCase(model, "e_bike")} onInput=${(e) => setName(e.target.value)} onKeyDown=${(e) => { if (e.key === "Enter") add(); }} /></label>
    <label class="sm">Start from <select value=${like} onChange=${(e) => setLike(e.target.value)}><option value="">nothing</option>${model.options.map((o) => html`<option value=${o.code}>${o.name}${o.name === o.code ? "" : ` (${o.code})`}</option>`)}</select></label></div>
    <p class="mut sm">${like ? "It gets the same coefficients, rule, attributes, groups and nest. Change them after." : "It starts with no coefficients: a utility of 0 where no term gives it one."}</p>
    <div class="row-gap"><button class="btn strong" disabled=${!name.trim()} onClick=${add}>Add</button><button class="btn" onClick=${close}>Cancel</button></div></div>`;
}

function Group({ model, group, edit, close }) {
  const [name, setName] = useState(group.name || "");
  const [members, setMembers] = useState(group.members);
  const first = useFirst();
  const changed = name !== (group.name || "") || members.join() !== group.members.join();
  const sent = useDraft(changed ? name + members.join() : null, "group");
  const flip = (code) => setMembers(members.includes(code) ? members.filter((m) => m !== code) : [...members, code]);
  const save = async () => { if (await sent(edit("set_group", { name: name.trim(), members, was: group.name === null ? null : group.members }))) close(); };
  const remove = async () => { if (await sent(edit("delete_group", { name: group.name }))) close(); };
  return html`<div class="det new" onKeyDown=${(e) => { if (e.key === "Escape") close(); }}>
    ${group.name === null ? html`<div class="newset"><label class="sm">Name <input class="txt" ref=${first} value=${name} placeholder=${inCase(model, "active")} onInput=${(e) => setName(e.target.value)} /></label></div>` : html`<b class="mono sm">${group.name}</b>`}
    <div class="ticks" role="group" aria-label="Alternatives of the group">${model.options.map((o) => html`<label class="sm"><input type="checkbox" checked=${members.includes(o.code)} onChange=${() => flip(o.code)} /> ${o.name}</label>`)}</div>
    <div class="row-gap"><button class="btn strong" disabled=${!name.trim() || !members.length || !changed} onClick=${save}>${group.name === null ? "Add" : "Save"}</button><button class="btn" onClick=${close}>Cancel</button>
      <span class="mut sm">${plural(members.length, "alternative")}</span>${group.name === null ? null : html`<button class="link right" onClick=${remove}>Delete</button>`}</div></div>`;
}
