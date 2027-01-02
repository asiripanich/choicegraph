// The page of the app in a tab. The app's own pages run here unchanged: this file takes their questions to /api/... to the
// worker that holds the app, and gives a run a worker of its own (app_in_tab.py says who does what).

import { greet, tellGumbel } from "./gumbel-in-tab.js";

const fetched = window.fetch.bind(window);
const at = (name) => new URL(name, document.baseURI).href;
// where Python's files are: the first thing that a worker is told
const about = fetched(at("tab.json")).then((r) => r.json());
// a phone ends a page whose memory grows past a part of its own, so there the app's Python does the run too
const ONE_PYTHON = matchMedia("(pointer: coarse)").matches;
// the example that the address asks for (?example=brisbane), or the first. One that is too large for a phone names another for it
const EXAMPLE = new URLSearchParams(location.search).get("example");
const asks = ({ examples }) => examples.find(({ id }) => id === EXAMPLE) || examples[0];
const chosen = (said) => (ONE_PYTHON && said.examples.find(({ id }) => id === asks(said).phone)) || asks(said);
// Assigning cars to roads takes more than a phone gives: there the example's saved run is to look at
const looks = (example) => ONE_PYTHON && !!example.assigns;
const first = about.then((said) => {
  const { stored, project, assigns, data } = chosen(said);
  return { pyodide: at(said.pyodide), code: at(said.code), stored: at(stored), project, data: data && { ...data, url: at(data.url) }, assigns: !looks(chosen(said)) && assigns && { ...assigns, zip: at(assigns.zip) } };
});
let polars;  // as the app's Python compiled it, for that of a run
// A worker that Python begins in. What it is told before Python is there waits for it
function made(todo = {}) {
  const worker = new Worker(at("worker.js"), { type: "module" });
  first.then((begin) => worker.postMessage({ begin: { ...begin, polars }, ...todo }), (e) => worker.onerror(e));
  return { worker, tell: (what, moved = []) => first.then(() => worker.postMessage(what, moved)) };
}

// ---------------------------------------------------------------------- the bar over the app
const GET = "Download this project";
const bar = document.createElement("header");
bar.className = "in-tab";
bar.innerHTML = `<p><b>In this tab</b> <span role="status"></span></p><label class="examples" hidden>Example <select></select></label><button type="button" class="get">${GET}</button><a href="../install.html">Install choicegraph</a><a href="../in-your-browser.html">Docs</a><button type="button" class="shut" aria-label="Close this bar" title="Close this bar">×</button>`;
document.body.prepend(bar);
let ready = "Everything runs in this tab, and your model stays in it. A reload forgets what you change.";
let closed = false;
bar.querySelector(".shut").onclick = () => { closed = bar.hidden = true; };
// a bar that was closed comes back only for what is wrong
const says = (text, wrong) => {
  bar.querySelector("span").textContent = text;
  bar.classList.toggle("wrong", !!wrong);
  bar.hidden = closed && !wrong;
};

// The other examples, each a page of its own: what was done in this one is gone then, as after any reload. A page fetches the data of
// its own example alone
let did = false;  // whether the person changed or ran anything
about.then((said) => {
  window.inTab.looks = looks(chosen(said));
  if (window.inTab.looks) ready = "On a phone you can look at the saved run, under Results. To run it, open this page on a computer. Your model stays in this tab.";
  if (chosen(said) !== asks(said)) ready = `${asks(said).name} needs a computer. ${ready}`;
  if (chosen(said).says) ready = `${chosen(said).says} ${ready}`;
  if (said.examples.length < 2) return;
  const list = bar.querySelector(".examples"), select = list.querySelector("select"), now = chosen(said).id;
  const groups = new Map([["", select]]);
  for (const { id, name, group = "", phone, data } of said.examples) {
    if (ONE_PYTHON && phone) continue;
    if (!groups.has(group)) {
      groups.set(group, Object.assign(document.createElement("optgroup"), { label: group }));
      select.append(groups.get(group));
    }
    groups.get(group).append(new Option(data ? `${name} (${data.mb} MB)` : name, id, false, id === now));
  }
  select.onchange = () => {
    if (did && !confirm("Another example starts afresh. What you changed and ran here is forgotten, unless you downloaded this project. Go on?")) {
      select.value = now;
      return;
    }
    location.href = `${location.pathname}?example=${select.value}`;
  };
  list.hidden = false;
}, () => {});  // the worker says what is wrong

// ---------------------------------------------------------------------- the app
const { worker: app, tell } = made({ app: true });
const asked = new Map();  // number of a question -> what takes its answer
let count = 0, broken = null;
const failed = (why) => {
  if (broken) return;  // what fails after the first fails because of it, and says nothing of why
  broken = why;
  tellGumbel({ wrong: true });
  says(`choicegraph stopped in this browser: ${why.trim().split("\n").pop()}`, true);
  for (const { no } of asked.values()) no(new TypeError(why));
};
app.onerror = (e) => failed(e.message || "the browser ended it");
app.onmessage = ({ data }) => {
  if (data.stage) { says(`${data.stage}…`); tellGumbel({ stage: data.stage }); }
  if (data.polars) polars = data.polars;
  if (data.broken) failed(data.broken);
  if (data.ready) { says(ready); tellGumbel({ ready: true }); }
  if (data.id) { asked.get(data.id).yes(data); asked.delete(data.id); }
  if (data.run && ONE_PYTHON) { wait(true); tell({ runHere: { run: data.run, argv: data.argv } }); }
  else if (data.run) start(data);
  if (data.stop) end();
  if (data.doing !== undefined) wait(data.doing);
};

const ask = (what, given) => new Promise((yes, no) => {
  if (broken) throw new TypeError(broken);
  const id = ++count;
  asked.set(id, { yes, no });
  tell({ [what]: { id, ...given } });
});

// ---------------------------------------------------------------------- the project as a file
// The Files page of the app has a button for it too, where it finds this: a bar that was closed has none
window.inTab = {
  looks: false,  // whether the example is only to look at here
  // the same page of the other versions of the docs site, which publish_docs.py lists in versions.json beside their folders.
  // A page that is nowhere on such a site has none
  async versions() {
    const listed = await fetched(at("../../versions.json"));
    if (!listed.ok) return [];
    const all = (await listed.json()).filter((v) => v.app && v.name !== "stable");  // stable is a copy of the latest release
    const latest = all.find((v) => v.name !== "dev")?.name;  // the releases stand newest first
    const folder = new URL("..", document.baseURI).pathname.split("/").filter(Boolean).pop();
    const here = folder === "stable" ? latest : folder;
    if (!all.some((v) => v.name === here)) return [];
    return all.map(({ name }) => ({
      name,
      here: name === here,
      says: name === "dev" ? "not yet released" : name === latest ? "latest release" : "",
      url: at(`../../${name}/in-your-browser/${location.search}`),
    }));
  },
  // folder: that of a project that the app made here from a scenario, which goes with this; without it, the project of the page
  async download(folder) {
    const { name, body } = await ask("zip", { folder });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([body], { type: "application/zip" }));
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60_000);  // Safari asks the person first, and reads it after that
    says(`${name} has ${folder ? "the new project" : "the project as it is now"}. Unzip it on a computer with choicegraph, then: choicegraph ui ${name.replace(/\.zip$/, "")}`);
  },
};
greet(about.then((said) => chosen(said).id));
const get = bar.querySelector(".get");
get.onclick = async () => {
  get.disabled = true;
  get.textContent = "Making the zip…";
  await window.inTab.download().catch(() => {});  // the bar says what is wrong
  get.disabled = false;
  get.textContent = GET;
};

// set before anything is waited for: the app asks its first question as soon as this file has run
window.fetch = async (what, init = {}) => {
  const address = new URL(what.url || what, document.baseURI);
  if (!address.pathname.startsWith("/api/")) return fetched(what, init);
  if (broken) throw new TypeError(broken);
  // a second press of Start would otherwise wait its turn, and start another run
  if (waits && init.body) return new Response(JSON.stringify({ error: "The app waits until the run has ended. Try again then." }), { status: 409 });
  did ||= !!init.body;
  const { status, text } = await ask("ask", { route: address.pathname.slice("/api/".length), query: Object.fromEntries(address.searchParams), body: init.body });
  return new Response(text, { status, headers: { "Content-Type": "application/json" } });
};

// ---------------------------------------------------------------------- a run
let going = null;  // the worker of the run that goes. Python begins in it when the run is started: one that waits for a run takes memory
let waits = false;  // while it does
function wait(doing) {  // the step that it is at, or true before the first
  waits = !!doing;
  says(waits ? `Running${doing === true ? "" : ` ${doing}`}. On a phone the app waits until the run has ended…` : ready);
}

function start({ run, argv, files, gone }) {
  const mine = going = made();
  const pass = (said) => {
    if (going !== mine) return;  // one that was stopped
    tell({ heard: { run, ...said } }, moved(said));
    if (said.code !== undefined) end();
  };
  mine.worker.onerror = (e) => pass({ text: `FAILED: ${e.message || "the browser ended the run; it may have no memory left"}\n`, code: 1 });
  mine.worker.onmessage = ({ data }) => {
    if (data.broken) pass({ text: `FAILED: ${data.broken.trim().split("\n").pop()}\n`, code: 1 });
    else if (data.files || data.text) pass(data);
  };
  mine.tell({ run: { argv, files, gone } }, moved({ files }));
}
const moved = ({ files = {} }) => Object.values(files).map(([body]) => body.buffer);

function end() {
  if (going) going.worker.terminate();
  going = null;
}
