// A Python of the tab: the app, or one run (tab.py). page.js makes the worker, tells it which of the two it is, and gives it work.
let python, project, app, tab, packages;

const say = (stage) => postMessage({ stage });
const bytes = async (address, more) => {
  const answer = await fetch(address, more);
  if (!answer.ok) throw new Error(`${address}: ${answer.status}`);
  return answer.arrayBuffer();
};

// what Python hands over: {name: value}; the bytes of files go without a copy
function post(more) {
  const said = more.toJs({ dict_converter: Object.fromEntries, create_pyproxies: false });
  postMessage(said, Object.values(said.files || {}).map(([body]) => body.buffer));
}

// Polars is 110 MB of code. As any other package it would be there three times: as a file, in Python's memory and compiled, and again for
// a run, which is more than a phone gives a page. So it is compiled as it is unpacked, its file has only its beginning (how much room it
// takes), and the Python of a run gets what the app's has compiled.
async function polars(pyodide, made) {
  const { file_name, sha256 } = python.lockfile.packages.polars;
  const digest = btoa(String.fromCharCode(...sha256.match(/../g).map((two) => parseInt(two, 16))));
  const wheel = new Uint8Array(await bytes(`${pyodide}${file_name}`, { integrity: `sha256-${digest}` }));
  python.FS.writeFile("/tmp/polars.whl", wheel);
  const [library, from, size] = python.runPython(`
import os, site, zipfile
folder = site.getsitepackages()[0]
with zipfile.ZipFile("/tmp/polars.whl") as whole:
    library = max(whole.infolist(), key=lambda one: one.file_size)
    whole.extractall(folder, [one for one in whole.infolist() if one is not library])
    whole.fp.seek(library.header_offset + 26)  # the lengths of a name and of what is said of it, which its bytes follow
    lengths = sum(int.from_bytes(whole.fp.read(2), "little") for _ in range(2))
os.remove("/tmp/polars.whl")
os.path.join(folder, library.filename), library.header_offset + 30 + lengths, library.compress_size`).toJs();
  if (!made) {
    const [head, code] = new Blob([wheel.subarray(from, from + size)]).stream().pipeThrough(new DecompressionStream("deflate-raw")).tee();
    const reader = head.getReader();
    const start = reader.read().then(({ value }) => (reader.cancel(), value.slice(0, 4096)));
    made = { code: await WebAssembly.compileStreaming(new Response(code, { headers: { "Content-Type": "application/wasm" } })), start: await start };
  }
  python.FS.writeFile(library, made.start);
  const { Module } = WebAssembly;
  WebAssembly.Module = new Proxy(Module, { construct: (one, [body]) => (body.length === made.start.length ? made.code : new one(body)) });
  try {
    python.runPython("import polars");
  } finally {
    WebAssembly.Module = Module;
  }
  return made;
}

// data that stay the same from one version of this page to the next: the browser keeps them, whatever a server says of their age
async function kept({ url, sha256 }) {
  const store = await globalThis.caches?.open("choicegraph-data").catch(() => null);  // a private window may have none
  const had = await store?.match(url);
  if (had) return had.arrayBuffer();
  const digest = btoa(String.fromCharCode(...sha256.match(/../g).map((two) => parseInt(two, 16))));
  const answer = await fetch(url, { integrity: `sha256-${digest}` });
  if (!answer.ok) throw new Error(`${url}: ${answer.status}`);
  await store?.put(url, answer.clone()).catch(() => {});  // no room for it: the next visit fetches it again
  return answer.arrayBuffer();
}

async function begin({ pyodide, ...first }) {
  project = first.project;
  say("Fetching Python");
  const { loadPyodide } = await import(`${pyodide}pyodide.mjs`);
  const [code, stored, data] = [bytes(first.code), bytes(first.stored), first.data && kept(first.data)];
  data?.catch(() => {});  // it is waited for further down, and what is wrong is said there
  python = await loadPyodide({ indexURL: pyodide, stdout: () => {}, stderr: (line) => console.warn(line) });
  say("Fetching Polars and NumPy");
  await python.loadPackage(["numpy", "h5py", "pyyaml", "rich"], { messageCallback: () => {} });
  const made = await polars(pyodide, first.polars);
  if (!first.polars) postMessage({ polars: made });
  if (data) {
    say(`Fetching the data, ${first.data.mb} MB the first time`);
    await data;
  }
  say("Reading the project");
  python.unpackArchive(await code, "zip");
  if (first.assigns) {
    packages = first.assigns.packages;
    python.unpackArchive(await bytes(first.assigns.zip), "zip", { extractDir: python.runPython("import site; site.getsitepackages()[0]") });
  }
  python.globals.set("post", python.runPython("lambda js: lambda **more: js(more)")(post));
  tab = python.runPython(`
import lacks
lacks.install()
import packed
packed.install()
import tab
tab`);
  tab.in_small_pieces();
  if (data) tab.unpack(python.toPy(await data), project, false);
  tab.unpack(python.toPy(await stored), project, !first.polars);  // a run's Python is the one that gets Polars
}

// AequilibraE is there from the beginning where the example has it, so that the app knows that it can run. What it needs of Pyodide,
// 18 MB, comes when something is assigned
let ready;
const assigns = () => (ready ||= (async () => {
  await python.loadPackage(packages, { messageCallback: () => {} });
  python.runPython("import lacks; lacks.roads()");
})());

const work = {
  app() {
    app = tab.App(project, python.globals.get("post"));
  },
  async ask({ id, route, query, body }) {
    if (packages && route === "network/homes") await assigns();
    const answer = app.answer(route, python.toPy(query), body);
    const [status, text] = answer.toJs();
    answer.destroy();
    postMessage({ id, status, text });
  },
  zip({ id, folder }) {
    const file = app.zip(folder);
    const [name, body] = file.toJs();
    file.destroy();
    postMessage({ id, name, body }, [body.buffer]);
  },
  heard({ run, ...said }) {
    app.runner.heard(run, python.toPy(said));
  },
  runHere({ run, argv }) {
    tab.run_here(app, run, python.toPy(argv), python.globals.get("post"));
  },
  async run({ argv, files, gone }) {
    if (packages) await assigns();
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
