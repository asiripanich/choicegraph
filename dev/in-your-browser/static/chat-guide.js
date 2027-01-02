// Tells the server of the app which page this tab shows, and goes where an AI chat on this computer sends it, or puts a ring around
// what the chat points at, moves the map, presses a button that only shows something else, or shows a note of it, when the person asks the chat to (ui/open_tabs.py).
// It says also the name of what the person clicked or rests the pointer on (chat-this.js). Nothing else leaves the page: what is typed here does not, only whether something is not saved yet.
import { useEffect, useRef } from "./vendor/preact-htm.js";
import { api, OTHERS, writes } from "./common.js";
import { gumbelDoes, showNote } from "./chat-note.js";
import { press } from "./chat-view.js";
import { mapTo } from "./map-places.js";
import { clearRings, pointAt } from "./chat-pointer.js";
import { goBack, moves, visitsBy } from "./chat-moves.js";
import { drawn } from "./page-drawn.js";
import { listen } from "./chat-this.js";

const TAB = Math.random().toString(36).slice(2);
const SHOWN = 1000, HIDDEN = 30000;  // milliseconds between two reports
const BACK = /^(go )?back$/i;  // what the AI asks for when the person says: go back
const DRAWS = 3500;  // milliseconds that a page has to be drawn before the chat hears that it still loads; GOES_IN of open_tabs.py is longer

// at: the screen (placeOf in help.js); visit(address): goes there
export function useGuide(at, visit) {
  const now = useRef({});
  now.current = { at, visit };
  visitsBy(visit);
  const say = useRef(null);
  useEffect(() => {
    if (!OTHERS) return;  // the app in a web page has no chat beside it
    let used = Date.now(), timer = null, over = false, acts = false, last = 0;  // acts: it does what the chat asked, whose number is last: a report meanwhile would be told of it once more
    const points = listen(() => report());
    const front = () => { if (document.hasFocus()) used = Date.now(); };
    const busy = () => writes() || Boolean(document.querySelector("dialog[open]"));
    const state = () => ({ tab: TAB, place: location.hash.slice(1), at: now.current.at, shown: !document.hidden, writes: busy(), away: (Date.now() - used) / 1000, this: points.says() });
    const report = async (more = {}) => {
      if (acts && !("did" in more)) return;
      clearTimeout(timer);
      if (over) return;  // a page that closes may still be told that it is hidden
      front();
      try {
        const { go, asks, does, line } = await api("here", { ...state(), ...more });
        points.heeds(Boolean(asks));
        gumbelDoes(does, line);
        if (go) {
          if (go.number === last) return;
          acts = true;
          last = go.number;
          const moved = moves(), did = go.zoom ? await mapTo(go.zoom) : go.press ? BACK.test(go.press.trim()) ? await goBack() : await press(go.press) : null, rings = go.point ? await pointAt(go.point, go.note) : null;
          const missing = rings && !rings.some((r) => r.name), name = did ? did.name : rings ? JSON.stringify(rings) : "";
          let why = did ? did.why : missing ? "missing" : go.place && busy() ? "writes" : "";
          if (go.place && !why) {
            clearRings();
            now.current.visit(go.place);
            if (!await drawn(DRAWS)) why = "loading";
            moved("opened this page");
          }
          if (did && !did.why && !BACK.test(go.press || "")) { if (go.press) await drawn(DRAWS); moved(go.zoom ? "moved the map" : "changed what this page shows", did.back); }
          if (!go.place && !go.point && !did) showNote(go.question, go.note, go.figure);
          setTimeout(() => { report({ did: go.number, why, name }); acts = false; }, 50);  // once the page has the new address
          return;
        }
      } catch (e) { acts = false; /* the app says so itself (app.js) */ }
      clearTimeout(timer);
      if (!over) timer = setTimeout(report, document.hidden ? HIDDEN : SHOWN);
    };
    say.current = () => report();
    const closed = () => { over = true; clearTimeout(timer); api("here", { tab: TAB, closed: true }, { keepalive: true }).catch(() => {}); };
    const back = () => { over = false; report(); };
    const leaves = () => { used = Date.now(); };
    const heard = [[document, "visibilitychange", say.current], [window, "focus", say.current], [window, "blur", leaves], [window, "pagehide", closed], [window, "pageshow", back]];
    for (const [of, name, on] of heard) of.addEventListener(name, on);
    report();
    return () => { over = true; clearTimeout(timer); points.stop(); for (const [of, name, on] of heard) of.removeEventListener(name, on); };
  }, []);
  useEffect(() => { if (say.current) say.current(); }, [at]);
}
