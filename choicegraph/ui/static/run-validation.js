// The comparison of the base run with its observed data, as a job of the app: `choicegraph validate` (run_validation.py).
// A page that starts one, or finds one going, asks until it has ended.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api } from "./common.js";

const EVERY = 700;  // ms between two questions while it goes

// done(): it has ended. Gives {going, failed: what it printed where it failed, start, stop}
export function useValidating(done) {
  const [going, setGoing] = useState(false);
  const [failed, setFailed] = useState("");
  const timer = useRef(0), alive = useRef(true), ended = useRef(done);
  ended.current = done;
  const told = (job) => {
    if (!alive.current) return;
    const runs = job.status === "running";
    setGoing(runs);
    if (runs) timer.current = setTimeout(ask, EVERY);
    else {
      setFailed(job.status === "failed" ? job.lines.join("\n") : "");
      ended.current();
    }
  };
  const ask = () => api("validation/going").then(told, (e) => { setGoing(false); setFailed(String(e.message || e)); });
  useEffect(() => {
    alive.current = true;
    api("validation/going").then((job) => { if (job.status === "running") told(job); }, () => {});
    return () => { alive.current = false; clearTimeout(timer.current); };
  }, []);
  const send = async (body) => {
    setFailed("");
    try { told(await api("validate", body)); } catch (e) { setFailed(String(e.message || e)); }
  };
  return { going, failed, start: () => { setGoing(true); return send({}).catch(() => setGoing(false)); }, stop: () => send({ stop: true }) };
}

// what stands under a button that started one
export const Comparing = ({ job }) => html`${job.going ? html`<p class="mut" role="status">Comparing…
  <button class="link" onClick=${job.stop}>Stop</button></p>` : null}
  ${job.failed ? html`<div class="fit bad why" role="alert">${job.failed}</div>` : null}`;
