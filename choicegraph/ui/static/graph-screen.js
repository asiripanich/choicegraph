// The Graph screen: the steps in the order they run and what each reads and writes. The drawing itself is graph.js, which
// the page of `choicegraph graph -o page.html` has too.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api } from "./common.js";
import { drawGraph } from "./graph/graph.js";

// picked: the step of the address, or a table by the name that graph.js knows it by; pick(name): another was picked;
// open(step): to edit it; reads: grows when the project was read again
export function GraphScreen({ picked, pick, open, reads }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const box = useRef(null);
  const drawn = useRef(null);
  const now = useRef(null);  // what the drawing calls back with, as it is now
  const steps = data ? data.ids : {};  // what graph.js calls a step -> its id in the app
  const at = picked ? Object.keys(steps).find((node) => steps[node] === picked) || picked : null;
  now.current = { pick: (node) => pick(node ? steps[node] || node : ""), open: (node) => open(steps[node]) };
  useEffect(() => {
    let stop = false;
    api("graph").then((d) => { if (!stop) { setError(d.error); if (!d.error) setData(d); } },
      (e) => { if (!stop && !e.stopped) setError(String(e.message || e)); });
    return () => { stop = true; };
  }, [reads]);
  useEffect(() => {
    if (!data) return;
    if (drawn.current) drawn.current.update(data.graph, data.marks);
    else drawn.current = drawGraph(box.current, data.graph, { picked: at, marks: data.marks, onPick: (id) => now.current.pick(id), open: (id) => now.current.open(id) });
  }, [data]);
  useEffect(() => { if (drawn.current) drawn.current.pick(at); });  // the address has the last word: Back and Forward
  useEffect(() => () => { if (drawn.current) drawn.current.stop(); }, []);
  return html`<main class="page graphpage">
    ${error ? html`<div class="notice" role="alert"><span><b>The project could not be read.</b> ${error}<br />${data ? "The graph below is as it was before. " : ""}The page follows once the file reads again.</span></div>` : null}
    ${data || error ? null : html`<p class="loading">Reading the project…</p>`}
    <div class="graphbox" ref=${box}></div></main>`;
}
