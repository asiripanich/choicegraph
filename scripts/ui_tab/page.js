// The page of the app in a tab. The app's own pages run here unchanged: this file takes their questions to /api/... to the
// worker that holds the app, and gives a run a worker of its own (tab.py says who does what).

const fetched = window.fetch.bind(window);
const at = (name) => new URL(name, document.baseURI).href;
// where Python's files are: the first thing that a worker is told
const first = fetched(at("tab.json")).then((r) => r.json()).then(({ pyodide, code, stored, project }) => ({ pyodide: at(pyodide), code: at(code), stored: at(stored), project }));
// A worker that Python begins in. What it is told before Python is there waits for it
function made(todo = {}) {
  const worker = new Worker(at("worker.js"), { type: "module" });
  first.then((begin) => worker.postMessage({ begin, ...todo }), (e) => worker.onerror(e));
  return { worker, tell: (what, moved = []) => first.then(() => worker.postMessage(what, moved)) };
}

// ---------------------------------------------------------------------- the bar over the app
const bar = document.createElement("header");
bar.className = "in-tab";
bar.innerHTML = `<p><b>In this tab</b> <span role="status"></span></p><a href="../install.html">Install choicegraph</a><a href="../in-your-browser.html">Back to the docs</a>`;
document.body.prepend(bar);
const says = (text, wrong) => { bar.querySelector("span").textContent = text; bar.classList.toggle("wrong", !!wrong); };

// ---------------------------------------------------------------------- the app
const { worker: app, tell } = made({ app: true });
const asked = new Map();  // number of a question -> what takes its answer
let count = 0, broken = null;
const failed = (why) => {
  broken = why;
  says(`choicegraph stopped in this browser: ${why.trim().split("\n").pop()}`, true);
  for (const { no } of asked.values()) no(new TypeError(why));
};
app.onerror = (e) => failed(e.message || "the browser ended it");
app.onmessage = ({ data }) => {
  if (data.stage) says(`${data.stage}…`);
  if (data.broken) failed(data.broken);
  if (data.ready) { says("Everything runs in this tab, and nothing is sent anywhere. A reload forgets what you change."); perhapsReady(); }
  if (data.id) { asked.get(data.id).yes(data); asked.delete(data.id); }
  if (data.run) start(data);
  if (data.stop) end();
};

// set before anything is waited for: the app asks its first question as soon as this file has run
window.fetch = async (what, init = {}) => {
  const address = new URL(what.url || what, document.baseURI);
  if (!address.pathname.startsWith("/api/")) return fetched(what, init);
  if (broken) throw new TypeError(broken);
  const id = ++count;
  const { status, text } = await new Promise((yes, no) => {
    asked.set(id, { yes, no });
    tell({ ask: { id, route: address.pathname.slice("/api/".length), query: Object.fromEntries(address.searchParams), body: init.body } });
  });
  return new Response(text, { status, headers: { "Content-Type": "application/json" } });
};

// ---------------------------------------------------------------------- a run
let spare = null;  // what `made` gives, for the next run: ready, or getting ready
let going = null;  // the worker of the run that goes

const makeReady = () => { spare ||= made(); };
// Python takes seconds to begin: on the screen that starts runs, it does before the button is pressed
function perhapsReady() { if (location.hash.startsWith("#run") && !going) makeReady(); }
addEventListener("hashchange", () => { if (!broken) perhapsReady(); });

function start({ run, argv, files, gone }) {
  makeReady();
  const mine = going = spare;
  spare = null;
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
  perhapsReady();
}
