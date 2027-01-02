// Whether the page is drawn, for an AI chat that speaks of it: nothing on it says that it waits, and nothing was added to it for a moment. Most of it says that
// it waits only after 400 milliseconds (compare-asked.js), so a moment is longer than that.
const BUSY = "[aria-busy=true], .loading, .cwait, .cdim", QUIET = 450, LOOKS = 50;  // milliseconds

const waits = () => [...document.querySelectorAll(BUSY)].some((e) => e.checkVisibility());

// true once it is; false where it still waits after so many milliseconds
export function drawn(within) {
  return new Promise((done) => {
    const until = Date.now() + within;
    let last = Date.now();
    const seen = new MutationObserver(() => { last = Date.now(); });
    seen.observe(document.body, { childList: true, subtree: true });
    const timer = setInterval(() => {
      const now = Date.now(), busy = waits();
      if (busy) last = now;
      if (now - last < QUIET && now < until) return;
      clearInterval(timer);
      seen.disconnect();
      done(!busy);
    }, LOOKS);
  });
}
