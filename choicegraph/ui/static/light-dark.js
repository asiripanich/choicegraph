// Light or dark: the app is as the computer is, until somebody picks one in the header. The style sheets say both colours of a thing at once,
// light-dark(LIGHT, DARK), and `color-scheme` (app.css) says which one holds: a part of the page can have its own, as a map does that stays
// light in a dark app. What a script colours has these ways:
//
//     onPage(colour)     for a style or an attribute of SVG: the colour, and on dark the one that it is turned into
//     turned(colour)     that one alone, for a canvas, which knows no light-dark()
//     useDark()          whether the app is dark now, for a component that draws on a canvas
//
// The choice is a cookie and not in localStorage: `choicegraph ui` takes another port each time, which has a storage of its own, and
// cookies don't ask for the port.
import { html, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { useAway } from "./common.js";

const root = document.documentElement, computer = matchMedia("(prefers-color-scheme: dark)");
const YEAR = 365 * 24 * 60 * 60;
const CHOICES = [["", "As this device"], ["light", "Light"], ["dark", "Dark"]];

const chosen = () => root.dataset.look || "";  // light-dark-first.js has read it; the page of an AI chat (chat/map.html) says light
export const isDark = () => chosen() ? chosen() === "dark" : computer.matches;

const told = new Set();  // what wants to know of a change
computer.addEventListener("change", () => told.forEach((tell) => tell()));

function choose(look) {
  if (look) root.dataset.look = look;
  else delete root.dataset.look;
  document.cookie = `choicegraph-look=${look}; path=/; max-age=${look ? YEAR : 0}; SameSite=Lax`;
  told.forEach((tell) => tell());
}

function useLook(read) {
  const [now, set] = useState(read);
  useEffect(() => {
    const tell = () => set(read());
    told.add(tell);
    tell();  // it may have changed before this listened
    return () => told.delete(tell);
  }, []);
  return now;
}
export const useDark = () => useLook(isDark);

// ---------------------------------------------------------------------- the choice, under a button of the header
// alone in the Help panel of a phone, whose header has no room for the button
export function LookChoice({ alone }) {
  const look = useLook(chosen);
  return html`<div class=${alone ? "looks alone" : "looks"} role="radiogroup" aria-label="Light or dark">${CHOICES.map(([value, name]) => html`<label key=${value}><input type="radio" name=${alone ? "look-alone" : "look"} checked=${look === value} onChange=${() => choose(value)} />${name}</label>`)}</div>`;
}

export function LookButton() {
  const [open, setOpen] = useState(false), box = useRef(null);
  useAway(box, (escaped) => {
    if (escaped && box.current.querySelector(".pop")) box.current.querySelector("button").focus();
    setOpen(false);
  });
  return html`<span class="look" ref=${box}>
    <button type="button" class="look-open" aria-expanded=${open ? "true" : "false"} aria-label="Light or dark" title="Light or dark" onClick=${() => setOpen(!open)}><svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.2" /><path d="M8 1.8a6.2 6.2 0 0 1 0 12.4z" /></svg></button>
    ${open ? html`<div class="pop"><${LookChoice} /></div>` : null}</span>`;
}

// ---------------------------------------------------------------------- the colours on a dark ground
// The colours of a result are made for white: the strongest is the darkest. On a dark ground each is turned from light to dark and back to about
// its own hue, so that the strongest shines: what `filter: invert(1) hue-rotate(180deg) saturate(1.25)` does.
const ROUND = [[-0.574, 1.43, 0.144], [0.426, 0.43, 0.144], [0.426, 1.43, -0.856]];  // half round the circle of hues
const STRONGER = [[1.19675, -0.17875, -0.018], [-0.05325, 1.07125, -0.018], [-0.05325, -0.17875, 1.232]];  // a quarter more colour
const turnedColours = new Map([["#17171c", "#efeff3"], ["#6420d8", "#b592ff"], ["#e4e5ea", "#3f424f"]]);  // these have their own: --ink and --acc of app.css, and what is too faint to say anything, which turned would be as dark as the ground
export function turned(colour) {
  if (!/^#[\da-f]{6}$/i.test(colour || "")) return colour;
  if (!turnedColours.has(colour)) {
    const rgb = [1, 3, 5].map((at) => 255 - parseInt(colour.slice(at, at + 2), 16)), held = (x) => Math.max(0, Math.min(255, x));
    const by = (matrix, from) => matrix.map((row) => held(row.reduce((sum, share, j) => sum + share * from[j], 0)));
    const out = by(STRONGER, by(ROUND, rgb));
    turnedColours.set(colour, `#${out.map((x) => Math.round(x).toString(16).padStart(2, "0")).join("")}`);
  }
  return turnedColours.get(colour);
}
export const onPage = (colour) => colour && `light-dark(${colour}, ${turned(colour)})`;
