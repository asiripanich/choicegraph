import { useEffect, useState } from "./vendor/preact-htm.js";
import { api } from "./common.js";

// What Start would do with the form as it stands, asked a moment after the last key. would: what the server said last; wrong: why
// it can't; sure: whether that is of the form as it is now. reads: changes with the project and its saved runs
export function useWould(ask, reads) {
  const key = ask && JSON.stringify([ask, reads]);
  const [got, setGot] = useState({ key: null, would: null, wrong: null });
  useEffect(() => {
    if (!key) return;
    let over = false;
    const timer = setTimeout(async () => {
      try { const would = await api("run", { ...ask, dry: true }); if (!over) setGot({ key, would, wrong: null }); }
      catch (e) { if (!over && !e.stopped) setGot((old) => ({ key, would: old.would, wrong: String(e.message || e) })); }
    }, got.key === null ? 0 : 150);
    return () => { over = true; clearTimeout(timer); };
  }, [key]);
  return { ...got, sure: Boolean(key) && got.key === key };
}

// The Start button's click. After a file of the project changed, the server is asked again what the form would do; were the button
// off for that moment, a click then would be lost. So the click waits for the answer, unless the form is changed meanwhile or the
// answer takes long, as when the app was stopped: a run that starts by itself later would surprise.
export function useStart(ask, sure, off, start) {
  const [due, setDue] = useState(null), now = JSON.stringify(ask);
  useEffect(() => {
    if (!due || !sure && due.ask === now) return;
    setDue(null);
    if (due.ask === now && !off && performance.now() - due.at < 10_000) start();
  }, [due, sure, now]);
  return () => { if (sure) start(); else setDue({ ask: now, at: performance.now() }); };
}
