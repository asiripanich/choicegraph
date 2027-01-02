// Help, on every screen: a button in the header, or the ? key, opens a panel beside the work with what can be done on the screen that
// is open, a search over all screens, a video that plays large over the page, and the section of the docs. The topics are written in
// docs/_help.yaml. Pictures and videos come from the docs' site and from GitHub, and only once the panel is open.
import { html, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { focusOn } from "./common.js";
import { LookChoice } from "./light-dark.js";
import { TOPICS } from "./help-topics.js";

const SITE = "https://cg.amarin.dev/";
const SCREENS = { start: "First page", project: "Project", models: "Models", scenarios: "Scenarios", run: "Run", calibration: "Run", estimation: "Run", validation: "Run", results: "Results", summary: "Results", against: "Results", explain: "Explain" };

// the screen that the address (placeFromHash in app.js) and the open tab of a step say, as the topics name it: SCREEN or SCREEN/PART.
// look: what Results shows, "" for what they chose
export function placeOf(place, { tab = "", look = "", loop = false, arrange = false, add = false } = {}) {
  const { screen } = place;
  if (screen === "models") return `models/${loop ? "loop" : arrange ? "arrange" : add ? "add" : tab || "table"}`;
  if (screen === "project") return `project/${place.page.split("/")[0]}`;
  if (screen === "scenarios") return place.finds ? "scenarios/find" : screen;
  if (screen === "run") return place.calibrates ? "run/calibrate" : place.estimates ? "run/estimate" : place.validates ? "run/validate" : screen;
  if (screen === "estimation") return place.one ? "estimation/terms" : screen;
  if (screen === "results") return look && look !== "chose" ? `results/${look}` : screen;
  if (screen === "explain") return place.whole ? "explain/model" : screen;
  return screen;
}

// what a screen shows: its own topics, then those of the whole tab it is a part of
export function topicsAt(at) {
  const own = TOPICS.filter((t) => t.at.includes(at)), whole = at.split("/")[0];
  return whole === at ? own : [...own, ...TOPICS.filter((t) => t.at.includes(whole) && !own.includes(t))];
}

const plain = (s) => s.toLowerCase();
// those with every word that is looked for, the ones that have them all in their name first
export function found(looked) {
  const words = plain(looked).split(/\s+/).filter(Boolean), all = (text) => words.every((w) => plain(text).includes(w));
  const some = TOPICS.filter((t) => all(`${t.name} ${t.says.join(" ")} ${SCREENS[t.at[0].split("/")[0]]}`));
  return [...some.filter((t) => all(t.name)), ...some.filter((t) => !all(t.name))];
}

// open and closed, for a page that has the panel: [open, set, the button for its header]
export function useHelp() {
  const [open, setOpen] = useState(false), button = useRef(null);
  const set = (on) => { setOpen(on); if (!on) focusOn(() => button.current); };
  const now = useRef(open);
  now.current = open;
  useEffect(() => {
    const key = (e) => {
      if (e.key !== "?" || e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented || document.querySelector("dialog[open]")) return;
      if (e.target.closest && e.target.closest("input, textarea, select, [contenteditable]")) return;  // it is typed there
      e.preventDefault();
      set(!now.current);
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, []);
  return [open, set, html`<button ref=${button} class="help-open" aria-expanded=${open ? "true" : "false"} aria-label="Help" title="Help (?)" onClick=${() => set(!open)}>?<span> Help</span></button>`];
}

// at: placeOf; version and commit: of the choicegraph that runs, whose docs are the ones to read; close: puts it away
export function HelpPanel({ at, version, commit, close }) {
  const site = `${SITE}${commit ? "dev" : version}/`;
  const [looked, setLooked] = useState(""), [picked, setPicked] = useState({}), [film, setFilm] = useState(null);
  const head = useRef(null), list = useRef(null);
  // before the panel is painted: later, it would take the keyboard from a box that someone types in already, and the word would be lost
  useLayoutEffect(() => { if (head.current) head.current.focus(); }, []);
  const shown = useRef(at);  // on another screen it begins again; not as it opens, when a word may be typed already
  useEffect(() => { if (shown.current === at) return; shown.current = at; setLooked(""); setPicked({}); if (list.current) list.current.scrollTop = 0; }, [at]);
  const finds = Boolean(looked.trim()), topics = finds ? found(looked) : topicsAt(at);
  const open = "name" in picked ? picked.name : topics.length ? topics[0].name : null;  // the first, till one is picked
  const link = (page, words) => html`<a href=${`${site}${page.replace(/(#|$)/, ".html$1")}`} target="_blank" rel="noopener">${words} ↗</a>`;
  return html`<aside class="help" aria-labelledby="help-head" onKeyDown=${(e) => { if (e.key === "Escape" && !film) { e.stopPropagation(); close(); } }}>
    <div class="help-top"><h2 id="help-head" ref=${head} tabindex="-1">Help</h2><button class="link" onClick=${close}>Close</button></div>
    <input class="txt" type="search" data-words aria-label="Find in help" placeholder="Find, such as: undo" value=${looked} onInput=${(e) => { setLooked(e.target.value); setPicked({}); }} />
    <p class="mut sm" role="status">${finds ? topics.length ? `${topics.length} found, on all screens` : "Nothing found. Try another word, or look in the docs." : "On this screen"}</p>
    <div class="help-list" ref=${list}>${topics.map((t) => { const on = t.name === open, where = SCREENS[t.at[0].split("/")[0]]; return html`<section key=${t.name} class=${on ? "on" : ""}>
      <h3><button aria-expanded=${on ? "true" : "false"} onClick=${() => setPicked({ name: on ? null : t.name })}><span aria-hidden="true">${on ? "▾" : "▸"}</span><b>${t.name}</b>${finds ? html`<small>${where}</small>` : t.video ? html`<small>▷ ${t.video.length}</small>` : null}</button></h3>
      ${on ? html`<ul>${t.says.map((s) => html`<li key=${s}>${s}</li>`)}</ul>
        ${t.video ? html`<button class="help-film" onClick=${() => setFilm(t.video)}><img src=${`${site}_static/video/${t.video.name}.jpg`} alt="" onError=${(e) => { e.target.hidden = true; }} /><span>▶ Watch: ${t.video.title}, ${t.video.length}</span></button>` : null}
        <p>${link(t.docs, "Read more in the docs")}</p>` : null}</section>`; })}</div>
    <${LookChoice} alone />
    <p class="help-foot">${link("index", "All docs")} ${link("videos", "All videos")}</p>
    ${film ? html`<${Film} video=${film} close=${() => setFilm(null)} />` : null}</aside>`;
}

// large, as the small words of the app can't be read in the panel. Escape and Close lead back to the button that opened it
function Film({ video, close }) {
  const box = useRef(null), [lost, setLost] = useState(false);
  useEffect(() => { box.current.showModal(); }, []);
  return html`<dialog ref=${box} class="help-large" aria-label=${video.title} onClose=${close} onClick=${(e) => { if (e.target === box.current) box.current.close(); }}>
    <div><p><b>${video.title}</b><button class="link" onClick=${() => box.current.close()}>Close</button></p>
      ${lost ? html`<p role="alert">The video can't be played. It comes from the internet: <a href=${video.src} target="_blank" rel="noopener">open it by itself ↗</a></p>` :
        html`<video src=${video.src} controls autoplay playsinline onError=${() => setLost(true)}></video>`}</div></dialog>`;
}
