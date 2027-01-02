// Make a scenario the project: the question that comes first, with the tree as it is and as it is then, and what becomes of the
// saved runs. The server works that out, again for each other answer, and writes nothing before the press (ui/promote_in_app.py).
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { and, api, first, sentence } from "./common.js";
import { calledNow } from "./changes.js";
import { Answers, Ask, few, mono } from "./scenarios-forms.js";
import { isStudy } from "./scenarios-study.js";

const UNNAMED = "…";  // what the project was, as the server calls it until it has a name that can be

// What it would do, as the server says it with these answers: {keep, others}; {refused: why it can't be}
export const promotion = (name, answers = {}) => api(`scenarios/promotion?${new URLSearchParams({ name, ...answers })}`)
  .catch((e) => ({ refused: String(e.message || e) }));

// The scenarios under the project, each on a line from the one that it starts from. is: what the project is; its: [{name, depth, me: it
// stands out, says}], in the order of the sheet
function Tree({ title, is, its }) {
  const goesOn = (k, depth) => { const next = its.slice(k + 1).find((x) => x.depth <= depth); return Boolean(next) && next.depth === depth; };
  return html`<div class="ask-tree"><h3>${title}</h3><ul><li class="root" style="--d:0"><b>Project</b>${is ? html` <small>${is}</small>` : null}</li>
    ${its.map((x, k) => html`<li key=${k} class=${x.me ? "me" : ""} style=${`--d:${x.depth}`}>
      ${Array.from({ length: x.depth }, (_, l) => goesOn(k, l + 1) ? html`<i style=${`--l:${l}`}></i>` : null)}${mono(x.name)}${x.says ? html` <small>${x.says}</small>` : null}</li>`)}</ul></div>`;
}

// c: the scenario; sheet: as it is now; asked: what `promotion` said of it; post(body, refused): makes it the project
export function MakeProject({ c, sheet, asked, post, done, close }) {
  const heard = (x, of) => ({ ...x, of, as: x.unfit || !of ? UNNAMED : of });
  const [it, setIt] = useState(heard(asked, asked.keep));  // what the server said last, of which name, and what it called the project
  const [keep, setKeep] = useState(asked.keep);
  const [others, setOthers] = useState("keep");
  const [wrong, setWrong] = useState("");  // why the press did nothing
  const [nameless, setNameless] = useState(false);  // it was pressed without a name
  const [going, setGoing] = useState(false);
  const name = keep.trim(), begun = useRef(false), box = useRef(null);
  useEffect(() => {
    if (!begun.current) { begun.current = true; return; }
    let stop = false;
    promotion(c.name, { keep: name, others }).then((x) => { if (stop) return; setWrong(x.refused || ""); if (!x.refused) setIt(heard(x, name)); });
    return () => { stop = true; };
  }, [name, others]);
  useEffect(() => { if (matchMedia("(pointer: fine)").matches) { box.current.focus(); box.current.select(); } }, []);  // on a phone the keyboard would cover the question
  const unfit = it.unfit && it.of === name ? it.unfit : nameless && !name ? "Say what the project as it is now is called from then on, such as today." : "";
  const go = async () => {
    if (going) return;
    setNameless(!name);
    if (!name || unfit) { box.current.focus(); return; }
    setGoing(true);
    setWrong("");
    const out = await post({ name: c.name, keep: name, others }, (e) => setWrong(String(e.message || e)));
    if (out) done(out); else setGoing(false);
  };
  const called = (n) => n === it.as ? name || UNNAMED : n;  // what is typed shows at once
  const why = (text) => sentence(text, sheet.columns.map((x) => x.name));
  const now = sheet.columns.filter((x) => !isStudy(x)).map((x) => ({ name: x.name, depth: x.depth, me: x === c }));
  const then = it.tree.map((x) => x.was ? { ...x, name: called(x.name), me: true, says: "the project until now" } : x);
  const { along, names, old, studies } = it.runs, its = it.others, many = its.length > 1, again = it.again, observed = it.observed;
  return html`<${Ask} wide label=${`Make ${c.name} the project`} close=${close}>
    <h2 tabindex="-1" autofocus>Make ${mono(c.name)} the project?</h2>
    <div class="ask-trees"><${Tree} title="Now" is=${sheet.says} its=${now} /><b aria-hidden="true">→</b><${Tree} title="Then" is=${c.says || c.name} its=${then} /></div>
    <label class="ask-keep"><span>The project as it is now stays, as the scenario</span> <input ref=${box} class="sbox left mono" aria-label="What the project as it is now is called" value=${keep}
      onInput=${(e) => setKeep(e.target.value)} onKeyDown=${(e) => { if (e.key === "Enter") go(); }} /></label>
    ${unfit ? html`<p class="ask-wrong" role="alert">${why(unfit)}</p>` : null}
    ${its.length ? html`<${Answers} label=${html`${few(its)} ${many ? "start" : "starts"} from the project. After this ${many ? "they" : "it"}…`} name="others" value=${others} set=${setOthers} options=${[
      ["keep", `${many ? "keep their" : "keeps its"} numbers`, html`${many ? "They start" : "It starts"} from ${name ? mono(name) : "what the project was"}.`],
      ["follow", `${many ? "follow" : "follows"} the new project`, html`${many ? "Their" : "Its"} changes go on top of ${mono(c.name)}, for example when that is a better calibration.`]]} />` : null}
    ${again.length ? html`<p class="ask-promise care"><span>${few(again)} ${again.length > 1 ? "get" : "gets"} other numbers${old.length ? `, and ${again.length > 1 ? "need" : "needs"} a new run` : ""}. Everything else keeps its numbers.</span></p>` :
      html`<p class="ask-promise"><span>Every scenario keeps its numbers.${along ? ` ${along === 1 ? "The saved run stays" : `The ${along} saved runs stay`} good, so nothing has to run again.` : ""}</span></p>`}
    ${Object.keys(names).length ? html`<p class="mut sm">Then the run ${calledNow(names, (n) => mono(called(n)))}.</p>` : null}
    ${studies.length ? html`<p class="mut sm">The runs of the study ${few(studies)} are of the project as it is now, so it runs all of them again.</p>` : null}
    ${observed.length ? html`<p class="mut sm">${first(and(observed).join(""))} ${observed.length > 1 ? "compare" : "compares"} the project with what was observed. From then on ${observed.length > 1 ? "they" : "it"} would compare ${mono(c.name)} with that.</p>` : null}
    ${wrong ? html`<p class="ask-wrong" role="alert">${why(wrong)}</p>` : null}
    <div class="ask-go"><button class="btn strong" onClick=${go}>Make it the project</button><button class="btn" onClick=${close}>Cancel</button>${going ? html`<span class="mut" role="status">Working…</span>` : null}
      <code class="ask-cmd" title="The same from a shell">choicegraph promote ${c.name} --keep-as ${name || UNNAMED}${others === "follow" && its.length ? " --others follow" : ""}</code></div><//>`;
}

// Where it can't be: why. what: made the project, or the like
export const NotNow = ({ c, what = "made the project", why, close }) => html`<${Ask} label=${`${c.name} can't be ${what}`} close=${close}>
  <h2>${mono(c.name)} can't be ${what}</h2><p>${sentence(why, [c.name])}</p><div class="ask-go"><button class="btn strong" onClick=${close}>Close</button></div><//>`;
