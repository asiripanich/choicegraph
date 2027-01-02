// Gumbel in the no-install version, where no AI assistant can connect. It greets while Python loads and says what it does in the installed app.
// Then it stands in a corner, and shows a recorded demo to who asks for it: pictures of the app as an AI assistant used it, with the words of
// demo/scenes.json (docs/capture_gumbel_demo.py records them). Nothing here asks the app or changes the project.
import { html, render, useEffect, useLayoutEffect, useRef, useState } from "./static/vendor/preact-htm.js";
import { clearOf } from "./static/chat-note.js";
import { Gumbel } from "./static/gumbel.js";

const DOES = [["Ask “what if”", "It runs beside your model."], ["Look together", "I open pages and point."], ["Change the model", "I propose, you save."]];
const KEY = "choicegraph.gumbel";  // what this browser remembers: "met", so that its note stays folded, or "away"
const SINCE = [0, 9];  // the release that has all of what the demo shows
const ANSWERS = 1500;  // ms from a question to its answer
const WORD = 330, LOOKS = 3000;  // ms to read a word, and to look at a picture
const still = matchMedia("(prefers-reduced-motion: reduce)");
const at = (name) => new URL(name, document.baseURI).href;
const memory = {  // a browser can refuse it: then each visit is the first
  get: () => { try { return localStorage.getItem(KEY) || ""; } catch { return ""; } },
  set: (word) => { try { localStorage.setItem(KEY, word); } catch { /* as above */ } },
};

let scenes = null;
const recorded = () => scenes ||= fetch(at("demo/scenes.json")).then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); }).catch((e) => { scenes = null; throw e; });
// whether a release has it yet, by the versions of the docs site. null where there is no such list
const released = async () => {
  const all = (await window.inTab.versions()).map(({ name }) => name.match(/^(\d+)\.(\d+)/)).filter(Boolean);
  return all.length ? all.some(([, a, b]) => a - SINCE[0] || b - SINCE[1] >= 0) : null;
};

// How far from its corner the note stands, [left, up], so that it covers the fewest things that can be pressed: the nearest such place
const ROOM = { left: 20, up: 58 }, STEP = 40;
function roomFor(note) {
  const { width, height } = note.getBoundingClientRect(), right = innerWidth - 90 - ROOM.left, foot = innerHeight - ROOM.up;  // 90: the face and its gap
  const pressed = [...document.querySelectorAll("#app :is(button, a[href], input, select, textarea, summary)")].map((e) => e.getBoundingClientRect()).filter((b) => b.width > 3);
  let best = [0, 0], least = Infinity;
  for (let up = 0; foot - up - height > innerHeight / 3; up += STEP) for (let left = 0; right - left - width > 8 && left < innerWidth / 2; left += STEP) {
    const x = right - left, y = foot - up, hides = pressed.filter((b) => b.left < x + 90 && b.right > x - width - 8 && b.top < y + 8 && b.bottom > y - height - 8).length * 10_000 + left + up;
    if (hides < least) { least = hides; best = [left, up]; }
  }
  return best;
}

const Shut = ({ says, act }) => html`<button type="button" class="tg-x" aria-label=${says} title=${says} onClick=${act}>×</button>`;
const Place = () => html`<span class="tg-place" aria-hidden="true"></span>`;  // where the face goes on this screen

function Greeting({ stage, step, of }) {
  return html`<section class="tg-greets" aria-label="Gumbel">
    <${Place} />
    <h1>Hi, I'm Gumbel</h1>
    <p>In the installed app, your AI assistant works with you through me. This is what we do there:</p>
    <ul>${DOES.map(([what, says]) => html`<li><b>${what}</b><span>${says}</span></li>`)}</ul>
    <div class="tg-loads"><b>Opening choicegraph: travel demand models, here in your browser</b><progress max=${of} value=${step} aria-label="Starting the app"></progress><span>${stage || "Starting"}…</span></div>
  </section>`;
}

function Note({ open, go, fold, hide }) {
  return html`<div class="tg-corner">${open ? html`<section class="tg-says" aria-label="Gumbel">
      <header><b>The app is ready</b><${Shut} says="Close the note" act=${fold} /></header>
      <p>I'm here if you want to see how your AI assistant and I work on this model, in the installed app.</p>
      <footer><button class="btn strong" onClick=${() => go("demo")}>See a recorded demo</button><button class="btn" onClick=${() => go("try")}>Get it on your computer</button>
        <button class="tg-link" title="It comes back when you open this page with ?gumbel" onClick=${hide}>Hide Gumbel</button></footer></section>` : null}<${Place} /></div>`;
}

// a screen over the app: the keyboard stays in it, and Esc leaves it
function Over({ name, kind, leave, children }) {
  const box = useRef(null);
  useEffect(() => {
    const others = [...document.body.children].filter((e) => !e.contains(box.current) && !e.inert && e.matches("#app, header"));
    for (const e of others) e.inert = true;
    box.current.focus();
    const key = (e) => { if (e.key === "Escape") { e.stopPropagation(); leave(); } };
    document.addEventListener("keydown", key, true);
    return () => { document.removeEventListener("keydown", key, true); for (const e of others) e.inert = false; };
  }, []);
  return html`<div class="tg-over"><section class=${kind} role="dialog" aria-modal="true" aria-label=${name} tabindex="-1" ref=${box}>${children}</section></div>`;
}

// A picture of the app with the ring. Where the window is small it is larger than its frame, and goes slowly along the ring and back, or from `from`
function Picture({ scene, answered, lasts }) {
  const frame = useRef(null), [size, setSize] = useState([0, 0]), [loaded, setLoaded] = useState(false), [x, y, wide, high] = scene.ring, begins = scene.from ?? x;
  useLayoutEffect(() => {
    const measure = () => setSize([frame.current.clientWidth, frame.current.clientHeight]);
    measure();
    const sees = new ResizeObserver(measure);
    sees.observe(frame.current);
    return () => sees.disconnect();
  }, []);
  const [w, h] = size, whole = h * 1440 / 820, width = Math.max(whole, w), along = width > w + 2;
  const keep = (v) => Math.min(0, Math.max(w - width, v)), from = keep(20 - begins * width), to = keep(w - 20 - (x + wide) * width);
  return html`<div class="tg-frame" ref=${frame}>
    <div class="tg-picture" style=${`width: ${width}px; --from: ${along ? from : (w - width) / 2}px; --to: ${along ? to : (w - width) / 2}px; animation-duration: ${lasts}ms; animation-play-state: ${answered ? "running" : "paused"}`}>
      <img src=${at(`demo/${scene.picture}`)} alt="The choicegraph app, as it was then" onLoad=${() => setLoaded(true)} />
      ${answered && loaded ? html`<i class=${`tg-ring ${scene.does === "points" ? "chat-points" : ""}`} style=${`left: ${x * 100}%; top: ${y * 100}%; width: ${wide * 100}%; height: ${high * 100}%`}></i>` : null}
    </div></div>`;
}

function Demo({ act, leave, go }) {
  const [all, setAll] = useState(null), [wrong, setWrong] = useState(false), [k, setK] = useState(0), [plays, setPlays] = useState(!still.matches), [answered, setAnswered] = useState(false);
  useEffect(() => { recorded().then(setAll, () => setWrong(true)); }, []);
  const scene = all && all[k], lasts = scene ? LOOKS + WORD * scene.says.split(" ").length : 0, last = all && k === all.length - 1;
  useEffect(() => {
    if (!scene) return;
    if (all[k + 1]) new Image().src = at(`demo/${all[k + 1].picture}`);
    if (still.matches) { setAnswered(true); return; }
    setAnswered(false);
    const later = setTimeout(() => setAnswered(true), ANSWERS);
    return () => clearTimeout(later);
  }, [all, k]);
  useEffect(() => act(scene && answered ? scene.does : "thinks"), [scene, answered]);
  useEffect(() => {  // it waits at the last one: who reads is not sent on
    if (!plays || !answered || last) return;
    const later = setTimeout(() => setK(k + 1), lasts);
    return () => clearTimeout(later);
  }, [plays, answered, k]);
  const turn = (to) => { setPlays(false); setK(to); };
  useEffect(() => {
    const key = (e) => { const to = k + ({ ArrowLeft: -1, ArrowRight: 1 }[e.key] || 0); if (to !== k && all && all[to]) turn(to); };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [all, k]);
  return html`<${Over} name="Recorded demo of Gumbel in the installed app" kind="tg-demo" leave=${leave}>
    <header><b class="tg-tape">Recorded demo</b><span>Gumbel in the installed app, with an AI assistant</span><${Shut} says="Close the demo" act=${leave} /></header>
    ${scene ? html`<${Picture} key=${k} scene=${scene} answered=${answered} lasts=${lasts} />` : html`<div class="tg-frame"><p role="status">${wrong ? "The demo could not be fetched. Close it and try again." : "Fetching the demo…"}</p></div>`}
    <div class="tg-talk"><${Place} /><div class="tg-words" role="status">${scene ? html`<p class="tg-asked"><span>You ask</span> ${scene.asked}</p>${answered ? html`<p class="tg-answer">${scene.says}</p>` : null}` : null}</div></div>
    <footer>${scene && !last ? html`<button class="btn" onClick=${() => setPlays(!plays)}>${plays ? "Pause" : "Play"}</button>` : html`<span></span>`}
      <span class="tg-dots" aria-label=${all ? `${k + 1} of ${all.length}` : null} role="img">${(all || []).map((_, i) => html`<i class=${i === k ? "on" : ""}></i>`)}</span>
      <span class="tg-turn"><button class="btn" disabled=${!scene || !k} onClick=${() => turn(k - 1)}>Back</button>${last ? html`<button class="btn strong" onClick=${() => go("try")}>Get it on your computer</button>` : html`<button class="btn strong" disabled=${!scene} onClick=${() => turn(k + 1)}>Next</button>`}</span></footer>
  </${Over}>`;
}

function Command({ is }) {
  const [copied, setCopied] = useState(false);
  const copy = () => navigator.clipboard.writeText(is).then(() => { setCopied(true); setTimeout(() => setCopied(false), 2000); }, () => {});
  return html`<div class="tg-command"><code>${is}</code><button class="tg-link" aria-label=${`Copy ${is}`} onClick=${copy}>${copied ? "Copied" : "Copy"}</button></div>`;
}

function Try({ folder, leave, go }) {
  const [out, setOut] = useState(null), [busy, setBusy] = useState(false);
  useEffect(() => { released().then(setOut, () => {}); }, []);
  const get = () => { setBusy(true); window.inTab.download().catch(() => {}).then(() => setBusy(false)); };
  return html`<${Over} name="Work with Gumbel on your computer" kind="tg-try" leave=${leave}>
    <header><${Place} /><h2>Work with me on your computer</h2><${Shut} says="Close" act=${leave} /></header>
    ${out === false ? html`<p class="tg-wait"><b>I come with version ${SINCE.join(".")}, which is not out yet.</b> These are the steps once it is.</p>` : null}
    <ol><li><p>Install choicegraph (<a href="../install.html">it needs Python</a>):</p><${Command} is=${'pip install "choicegraph[mcp]"'} /></li>
      <li><p>Take this project home, and unzip it:</p><button class="btn" disabled=${busy} onClick=${get}>${busy ? "Making the zip…" : "Download this project"}</button></li>
      <li><p>Open it, in the folder where you unzipped it:</p><${Command} is=${`choicegraph ui ${folder} --mcp`} /></li>
      <li><p>Connect your AI assistant: the app's page <b>Connect to AI</b>, on its tab <b>Project</b>, has the steps.</p></li></ol>
    <p class="tg-needs">You need an AI assistant that supports MCP, such as the Claude desktop app. Read <a href="../ai-chat.html#what-the-ai-sees">what the AI sees</a>.</p>
    <footer><button class="btn" onClick=${() => go("demo")}>See the demo</button><button class="btn strong" onClick=${leave}>Done</button></footer>
  </${Over}>`;
}

const STAGES = 5;
function All({ loads, folder }) {
  const [screen, setScreen] = useState("greets"), [does, setDoes] = useState("reads"), face = useRef(null), all = useRef(null);
  const [spot, setSpot] = useState(null), [[left, up], setAway] = useState([0, 0]);  // away: from the corner
  const fold = () => { memory.set("met"); setScreen("folded"); };
  const hide = () => { memory.set("away"); setScreen("gone"); };
  const leave = () => { fold(); setTimeout(() => face.current && face.current.focus()); };
  useEffect(() => {
    if (loads.wrong) { setScreen("gone"); return; }  // the bar says what is wrong
    if (!loads.ready || screen !== "greets") return;
    const until = Date.now() + 10_000;  // Python is there, and the app still draws its first page
    const timer = setInterval(() => {
      if (!document.querySelector(".app") && Date.now() < until) return;
      clearInterval(timer);
      setScreen(memory.get() === "met" ? "folded" : "note");
    }, 100);
    return () => clearInterval(timer);
  }, [loads]);
  useEffect(() => { if (screen !== "demo") setDoes({ greets: "reads", note: "done" }[screen] || "rest"); }, [screen]);
  // the note goes as soon as the person does something in the app
  useEffect(() => {
    if (screen !== "note") return;
    const app = document.getElementById("app"), works = (e) => { if (app.contains(e.target)) fold(); };
    const heard = ["pointerdown", "input", "wheel"];
    for (const name of heard) document.addEventListener(name, works, { passive: true, capture: true });
    return () => { for (const name of heard) document.removeEventListener(name, works, { capture: true }); };
  }, [screen]);
  // the face is one element, which glides to its place on each screen
  useLayoutEffect(() => {
    if (screen === "gone") return;
    const look = () => {
      const bar = document.querySelector(".in-tab");  // it can take two lines
      all.current.style.setProperty("--tg-bar", `${bar ? bar.offsetHeight : 0}px`);
      const place = all.current.querySelector(".tg-place");
      if (!place) return;
      const { left, top, width } = place.getBoundingClientRect();
      setSpot((was) => was && was.left === left && was.top === top && was.width === width ? was : { left, top, width });
    };
    look();
    const timer = setInterval(look, 200);
    addEventListener("resize", look);
    return () => { clearInterval(timer); removeEventListener("resize", look); };
  }, [screen, left, up]);
  // it steps aside from what can be pressed. A layout effect ends as the screen changes: a later look would find no note
  useLayoutEffect(() => {
    if (screen !== "folded" && screen !== "note") return;
    let before = null;
    const where = () => screen === "note" ? roomFor(all.current.querySelector(".tg-says")) : [0, clearOf(face.current) - ROOM.up];
    const look = () => { const now = where(); if (`${now}` === `${before}`) setAway(now); before = now; };  // the same twice: the page stands still
    if (screen === "note") setAway(where());
    const timer = setInterval(look, 400);
    return () => clearInterval(timer);
  }, [screen]);
  if (screen === "gone") return null;
  const corner = screen === "note" || screen === "folded", style = spot && `left: ${spot.left}px; top: ${spot.top}px; width: ${spot.width}px; height: ${spot.width}px`;
  return html`<div class=${`tab-gumbel tg-is-${screen}`} ref=${all} style=${`--tg-left: ${ROOM.left + left}px; --tg-up: ${ROOM.up + up}px`}>
    ${screen === "greets" ? html`<${Greeting} ...${loads} of=${STAGES} />` : corner ? html`<${Note} open=${screen === "note"} go=${setScreen} fold=${leave} hide=${hide} />` :
      screen === "demo" ? html`<${Demo} act=${setDoes} leave=${leave} go=${setScreen} />` : html`<${Try} folder=${folder} leave=${leave} go=${setScreen} />`}
    <button class="tg-face" ref=${face} style=${style || "visibility: hidden"} tabindex=${corner ? 0 : -1} aria-hidden=${corner ? null : "true"} aria-expanded=${corner ? String(screen === "note") : null} aria-label="Gumbel, the mascot: what it does in the installed app" title=${screen === "folded" ? "What Gumbel does in the installed app" : null}
      onClick=${() => { if (screen === "folded") { setScreen("note"); setTimeout(() => all.current.querySelector(".tg-says .strong").focus()); } else if (screen === "note") leave(); }}><${Gumbel} does=${does} /></button>
  </div>`;
}

const asksFor = () => new URLSearchParams(location.search).has("gumbel");  // the address brings it back after Hide Gumbel
const loads = { stage: "", step: 0, ready: false, wrong: false };
let box = null, folder = "myregion";
const draw = () => { if (box) render(html`<${All} loads=${{ ...loads }} folder=${folder} />`, box); };

// its: a stage that begins, ready, or wrong
export function tellGumbel(its) {
  if (its.stage) loads.step += 1;
  Object.assign(loads, its);
  draw();
}
export function greet(example) {
  example.then((id) => { folder = id; draw(); }, () => {});
  if (asksFor()) memory.set("");
  if (memory.get() === "away") return;
  box = document.createElement("div");
  document.querySelector(".in-tab").after(box);  // near the top, where the Tab key comes to it soon
  draw();
}
