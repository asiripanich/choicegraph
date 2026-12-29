// What the looks of the Results screen that ask a question of their own share (compare-could.js, compare-map.js): the question to the server,
// and what is said while it is worked out.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { api } from "./common.js";

let asked = 0;  // the questions so far, which goes on when the screen is left and opened again

// The last answer to a route, and an error. key: the question, with when its runs were made; null while there is nothing to ask.
// fresh: whether the answer is the one to this question
export function useAsked(route, key, query) {
  const [answer, setAnswer] = useState(null);
  const [error, setError] = useState(null);
  // the question of what is drawn, set as it is drawn: an effect runs a moment later, and an answer to the question before that came in
  // between would take the place of the one that is shown, which is not asked for again
  const now = useRef(null);
  now.current = key;
  useEffect(() => {
    const n = ++asked;
    if (!key || answer && answer.key === key) return;
    api(`${route}?${new URLSearchParams({ ...query, asked: n })}`).then((view) => {
      if (key !== now.current || view.superseded) return;
      setAnswer({ key, view });
      setError(null);
    }, (e) => { if (key === now.current) setError({ key, text: String(e.message || e) }); });
  }, [key]);
  return { view: answer && answer.view, fresh: !!key && !!answer && answer.key === key, error: error && error.key === key ? error.text : null };
}

// said only of what takes a while; over old numbers, which are dimmed meanwhile, it takes no room (app.css)
export function Working({ children }) {
  const [slow, setSlow] = useState(false);
  useEffect(() => { const later = setTimeout(() => setSlow(true), 400); return () => clearTimeout(later); }, []);
  return slow ? html`<section class="cwait quick" role="status"><div><p>${children}</p>
    <div class="ctrack" aria-hidden="true"><i class="going"></i></div></div></section>` : null;
}
