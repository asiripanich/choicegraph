// Save a scenario as a project of its own: the question that comes first. The server makes the new folder beside this project,
// and nothing changes here (ui/scenario_as_project.py). In a browser tab it leaves as a zip (scripts/ui_tab/page.js).
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { and, api, plural, sentence } from "./common.js";
import { Answers, Ask, few, mono } from "./scenarios-forms.js";

const size = (n) => n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n >= 1e6 ? `${Math.round(n / 1e6)} MB` : `${Math.max(1, Math.round(n / 1e3))} kB`;

// What the question says before anything is written: {as, place, along, reads}; {refused: why it can't be}
export const ownProject = (name) => api(`scenarios/own?${new URLSearchParams({ name })}`).catch((e) => ({ refused: String(e.message || e) }));

// c: the scenario; asked: what `ownProject` said of it; done({as, shown, address}): it is there, at this address of the app
export function OwnProject({ c, asked, done, close }) {
  const inTab = Boolean(window.inTab), its = asked.along;
  const [name, setName] = useState(asked.as);
  const [along, setAlong] = useState(true);
  const [inputs, setInputs] = useState("there");
  const [found, setFound] = useState(null);  // the input files that a copy would have: {files, bytes, elsewhere}
  const [wrong, setWrong] = useState("");
  const [going, setGoing] = useState(false);
  const box = useRef(null), as = name.trim(), copy = asked.reads && (inTab || inputs === "copy");
  useEffect(() => {
    if (!asked.reads) return;
    let stop = false;
    setFound(null);
    api(`scenarios/own/files?${new URLSearchParams({ name: c.name, along: along ? "yes" : "no" })}`).then((x) => { if (!stop) setFound(x); }, () => {});
    return () => { stop = true; };
  }, [along]);
  useEffect(() => { if (matchMedia("(pointer: fine)").matches) { box.current.focus(); box.current.select(); } }, []);  // on a phone the keyboard would cover the question
  const go = async () => {
    if (going) return;
    setWrong(as ? "" : "Give the new project a name.");
    if (!as) { box.current.focus(); return; }
    setGoing(true);
    try {
      const out = await api("own", { name: c.name, as, along, inputs: copy });
      if (inTab) await window.inTab.download(out.folder);
      const { address } = inTab ? {} : await api("start/open", { folder: out.folder }).catch(() => ({}));  // the folder is there all the same
      done({ ...out, address });
    } catch (e) {
      setWrong(String(e.message || e));
      setGoing(false);
    }
  };
  const many = found && (found.files ? `${plural(found.files, "file")}, ${size(found.bytes)}.` : "None is there yet.");
  return html`<${Ask} label=${`Save ${c.name} as a project of its own`} close=${close}>
    <h2 tabindex="-1" autofocus>Save ${mono(c.name)} as a project of its own</h2>
    <p>A new folder with the project as ${mono(c.name)} has it. This project stays as it is, and from then on the two know nothing of each other.</p>
    <label class="ask-keep"><span>Name</span> <input ref=${box} class="sbox left mono" aria-label="What the new project is called" value=${name}
      onInput=${(e) => { setName(e.target.value); setWrong(""); }} onKeyDown=${(e) => { if (e.key === "Enter") go(); }} />${inTab ? null : html`<small class="mut">in ${mono(asked.place)}, beside this one</small>`}</label>
    ${wrong ? html`<p class="ask-wrong" role="alert">${sentence(wrong, [c.name])}</p>` : null}
    ${its.length ? html`<div class="ask-ways"><label><input type="checkbox" checked=${along} onChange=${(e) => setAlong(e.target.checked)} /><span>Take along what starts from it</span><small>${few(its, 5)}</small></label></div>` : null}
    ${!asked.reads ? null : inTab ? html`<p class="mut">You get one zip file, with its input files. ${many}</p>` : html`<${Answers} label="Its input files…" name="inputs" value=${inputs} set=${setInputs} options=${[
      ["there", "stay where they are", "Nothing is copied, and both projects read the same files. For work on this computer."],
      ["copy", "are copied into it", html`${many || "Counting them…"} To give it to somebody else, or for another computer.`]]} />`}
    ${copy && found && found.elsewhere.length ? html`<p class="mut sm">${and(found.elsewhere.map(mono))}: named by a whole path, and not copied.</p>` : null}
    <div class="ask-go"><button class="btn strong" onClick=${go}>${inTab ? "Download it" : "Save it"}</button><button class="btn" onClick=${close}>Cancel</button>${going ? html`<span class="mut" role="status">${copy && found && found.bytes > 1e8 ? `Copying ${size(found.bytes)}…` : "Working…"}</span>` : null}
      <code class="ask-cmd long" title="The same from a shell">choicegraph new ../${as || "…"} --from . --scenario ${c.name}${along || !its.length ? "" : " --alone"}${copy ? " --with-inputs" : ""}</code></div><//>`;
}
