// An answer of the server that stays while the next one is on its way, for the two halves of the Explain screen (households.js and
// whole-model.js).
import { useEffect, useState } from "./vendor/preact-htm.js";
import { api, useKept } from "./common.js";

// The answer to a question of the server, kept when the screen is left. It stays as it was until the next one is there, and when that is an
// error: fresh says whether it is the answer to this question, error what the server said of this question. Asked again, an answer
// that says the same is the same object, so nothing is drawn again. again: changes when it is to be asked again
export function useAnswer(name, question, again) {
  const [last, setLast] = useKept(`explain.${name}`, null);
  const [wrong, setWrong] = useState(null);
  const [tries, setTries] = useState(0);
  const got = last && last.question === question ? last : recent.get(question) || last;
  useEffect(() => {
    if (!question) return;
    let stop = false, later = 0;
    api(question).then((answer) => {
      if (stop) return;
      const text = JSON.stringify(answer), before = recent.get(question);
      setLast(before && before.text === text ? before : remember({ question, text, answer }));
      setWrong(null);
    }, (e) => {
      if (stop) return;
      if (e.stopped) later = setTimeout(() => setTries((n) => n + 1), 2000);  // it did not get through: the page above says so when that lasts
      else setWrong({ question, text: String(e.message || e) });
    });
    return () => { stop = true; clearTimeout(later); };
  }, [question, again, tries]);
  return { answer: got && got.answer, fresh: !!got && got.question === question, error: wrong && wrong.question === question ? wrong.text : null };
}
const recent = new Map();  // the last answers by their questions: what was shown a moment ago is there at once, while it is asked again
function remember(got) {
  recent.delete(got.question);
  recent.set(got.question, got);
  if (recent.size > 20) recent.delete(recent.keys().next().value);
  return got;
}
export const asks = (route, query) => `${route}?${new URLSearchParams(query)}`;
