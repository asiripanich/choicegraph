// A Python of the tab: the app, or one run (tab.py). page.js makes the worker, tells it which of the two it is, and gives it work.
let python, project, app, tab;

const say = (stage) => postMessage({ stage });
const bytes = async (address) => {
  const answer = await fetch(address);
  if (!answer.ok) throw new Error(`${address}: ${answer.status}`);
  return answer.arrayBuffer();
};

// what Python hands over: {name: value}; the bytes of files go without a copy
function post(more) {
  const said = more.toJs({ dict_converter: Object.fromEntries, create_pyproxies: false });
  postMessage(said, Object.values(said.files || {}).map(([body]) => body.buffer));
}

async function begin({ pyodide, ...first }) {
  project = first.project;
  say("Fetching Python");
  const { loadPyodide } = await import(`${pyodide}pyodide.mjs`);
  const [code, stored] = [bytes(first.code), bytes(first.stored)];
  python = await loadPyodide({ indexURL: pyodide, stdout: () => {}, stderr: (line) => console.warn(line) });
  say("Fetching Polars and NumPy");
  await python.loadPackage(["numpy", "polars", "h5py", "pyyaml", "rich"], { messageCallback: () => {} });
  say("Reading the project");
  python.unpackArchive(await code, "zip");
  python.globals.set("stored", python.toPy(await stored));
  python.globals.set("project", project);
  python.globals.set("post", python.runPython("lambda js: lambda **more: js(more)")(post));
  tab = python.runPython(`
import io, tarfile, lacks
with tarfile.open(fileobj=io.BytesIO(stored), mode="r:gz") as whole:  # which keeps when each file was written
    whole.extractall(project, filter="data")
del stored
lacks.install()
import tab
tab`);
}

const work = {
  app() {
    app = tab.App(project, python.globals.get("post"));
  },
  ask({ id, route, query, body }) {
    const answer = app.answer(route, python.toPy(query), body);
    const [status, text] = answer.toJs();
    answer.destroy();
    postMessage({ id, status, text });
  },
  heard({ run, ...said }) {
    app.runner.heard(run, python.toPy(said));
  },
  run({ argv, files, gone }) {
    tab.run(project, python.toPy(argv), python.toPy(files), python.toPy(gone), python.globals.get("post"));
  },
};

// one thing after the other: what comes while Python begins waits for it
let before = Promise.resolve();
onmessage = ({ data: { begin: first, ...todo } }) => {
  before = before.then(async () => {
    try {
      if (first) await begin(first);
      for (const [what, given] of Object.entries(todo)) await work[what](given);
      if (first) postMessage({ ready: true });
    } catch (error) {
      postMessage({ broken: String(error.message || error) });
    }
  });
};
