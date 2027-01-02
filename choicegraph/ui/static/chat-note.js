// A note of the AI chat in a corner of the app, beside Gumbel, the mascot, which is the assistant here: it comes in, thinks, hops and
// speaks. The words are the AI's own and are shown as text alone. Closing it leaves the face, which shows it again. The notes before it are
// a button away, until the page is loaded again: nothing is written down. An open note folds into the face when the person scrolls the page, goes to another one, moves the keyboard to what it covers, or the AI points at that.
import { html, render, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { Figure } from "./chat-figure.js";
import { NoteText } from "./chat-note-text.js";
import { Visual } from "./visual.js";

const THINKS = 1500;  // ms that it thinks first, where things may move
const MOST = 30;  // notes that can be read again
const pageOf = () => location.hash.split("?")[0];  // what is picked on a page is after the question mark
const SCROLLED = 60;  // px of the page that fold an open note

const FACE = html`<svg viewBox="0 0 64 64" aria-hidden="true"><defs><linearGradient id="cn-sunset" x1="0" y1="1" x2="1" y2="0"><stop offset="0" style="stop-color: var(--cn-violet)"/><stop offset=".55" style="stop-color: var(--cn-pink)"/><stop offset="1" style="stop-color: var(--cn-sun)"/></linearGradient><clipPath id="cn-tile"><rect x="2" y="2" width="60" height="60" rx="14"/></clipPath></defs><rect x="2" y="2" width="60" height="60" rx="14" fill="url(#cn-sunset)"/>
  <g clip-path="url(#cn-tile)"><path class="cn-hump" d="M2,62 L2.0,61.5 L3.1,61.0 L4.1,60.0 L5.2,58.4 L6.3,56.1 L7.4,53.1 L8.4,49.5 L9.5,45.4 L10.6,41.2 L11.6,37.0 L12.7,33.2 L13.8,29.8 L14.9,27.2 L15.9,25.4 L17.0,24.3 L18.1,24.0 L19.1,24.4 L20.2,25.3 L21.3,26.7 L22.4,28.5 L23.4,30.4 L24.5,32.6 L25.6,34.8 L26.6,37.0 L27.7,39.2 L28.8,41.3 L29.9,43.3 L30.9,45.2 L32.0,46.9 L33.1,48.5 L34.1,50.0 L35.2,51.3 L36.3,52.5 L37.4,53.6 L38.4,54.6 L39.5,55.4 L40.6,56.2 L41.6,56.9 L42.7,57.5 L43.8,58.0 L44.9,58.5 L45.9,58.9 L47.0,59.3 L48.1,59.6 L49.1,59.9 L50.2,60.2 L51.3,60.4 L52.4,60.6 L53.4,60.8 L54.5,60.9 L55.6,61.1 L56.6,61.2 L57.7,61.3 L58.8,61.4 L59.9,61.5 L60.9,61.5 L62.0,61.6 L62,62Z" fill="white" opacity=".28"/>
  <path class="cn-curve" pathLength="1" d="M4.0,51.8 L5.4,51.7 L6.8,51.6 L8.2,51.5 L9.6,51.3 L11.0,51.1 L12.4,50.9 L13.8,50.6 L15.2,50.2 L16.6,49.7 L18.0,49.1 L19.4,48.3 L20.8,47.4 L22.2,46.2 L23.6,44.9 L25.0,43.2 L26.4,41.4 L27.8,39.3 L29.2,37.0 L30.6,34.5 L32.0,32.0 L33.4,29.5 L34.8,27.0 L36.2,24.7 L37.6,22.6 L39.0,20.8 L40.4,19.1 L41.8,17.8 L43.2,16.6 L44.6,15.7 L46.0,14.9 L47.4,14.3 L48.8,13.8 L50.2,13.4 L51.6,13.1 L53.0,12.9 L54.4,12.7 L55.8,12.5 L57.2,12.4 L58.6,12.3 L60.0,12.2" fill="none" stroke="white" stroke-width="6" stroke-linecap="round"/></g>
  <g class="cn-eyes" fill="white"><circle cx="15" cy="19" r="5"/><circle cx="28" cy="19" r="5"/><g class="cn-look" fill="var(--cn-pupil)"><circle cx="16" cy="19.5" r="2.5"/><circle cx="29" cy="19.5" r="2.5"/></g></g></svg>`;

// the arrows between the notes, where there are several
function Turn({ k, of, go }) {
  const arrow = (to, says, sign) => html`<button type="button" aria-label=${says} title=${says} aria-disabled=${to < 0 || to >= of ? "true" : null} onClick=${() => { if (to >= 0 && to < of) go(to); }}>${sign}</button>`;
  return html`<span class="cn-turn" role="group" aria-label="Notes" data-no-picture>${arrow(k - 1, "The note before", "‹")}<span>${k + 1} of ${of}</span>${arrow(k + 1, "The next note", "›")}</span>`;
}

function Note({ notes }) {
  const last = notes.length - 1, newest = notes[last].at, [picked, setPicked] = useState(null);  // picked: {k, newest}, until a new note comes
  const k = picked && picked.newest === newest ? picked.k : last, { question, text, figure, at } = notes[k];
  const [look, setLook] = useState("thinking"), face = useRef(null), all = useRef(null);  // thinking, said or tucked
  useEffect(() => {
    if (all.current.querySelector("[data-large]") || matchMedia("(prefers-reduced-motion: reduce)").matches) { setLook("said"); return; }
    setLook("thinking");
    const later = setTimeout(() => setLook((now) => now === "thinking" ? "said" : now), THINKS);
    return () => clearTimeout(later);
  }, [newest]);
  useEffect(() => {
    if (look !== "said") return;
    let far = 0;
    const on = pageOf(), left = () => { if (pageOf() !== on) fold(); };
    const large = () => all.current.querySelector("[data-large]"), fold = () => { if (!large()) setLook("tucked"); }, mine = (e) => all.current.contains(e.target);
    const covers = (e) => {
      const a = e.getBoundingClientRect(), b = all.current.querySelector(".cn-says").getBoundingClientRect();
      return a.right > b.left && a.left < b.right && a.bottom > b.top && a.top < b.bottom;
    };
    const heard = {
      points: (e) => { if (!mine(e) && covers(e.target)) { e.preventDefault(); fold(); } },
      wheel: (e) => { if (!mine(e) && (far += Math.abs(e.deltaY)) > SCROLLED) fold(); },
      touchmove: (e) => { if (!mine(e)) fold(); },
      focusin: (e) => { if (!mine(e) && e.target.offsetWidth < innerWidth / 2 && covers(e.target)) fold(); },
      keydown: (e) => { if (e.key === "Escape" && !large() && !e.defaultPrevented && !e.target.closest("input, textarea, select, dialog")) { if (mine(e)) tuck(); else fold(); } },
    };
    for (const [name, on] of Object.entries(heard)) document.addEventListener(name, on, { passive: name !== "points" });
    addEventListener("hashchange", left);
    return () => { removeEventListener("hashchange", left); for (const [name, on] of Object.entries(heard)) document.removeEventListener(name, on); };
  }, [look]);
  const tuck = () => { setLook("tucked"); face.current.focus(); };
  return html`<div class=${`chat-note ${look}`} ref=${all}>
    <button class="cn-face" ref=${face} aria-expanded=${look === "said" ? "true" : "false"} title="Gumbel" aria-label="Gumbel: note from your AI assistant" onClick=${() => setLook(look === "said" ? "tucked" : "said")}>${FACE}</button>
    ${look === "thinking" ? html`<div class="cn-dots" aria-hidden="true"><i></i><i></i><i></i></div>` : null}
    <div role="status">${look === "said" ? html`<section class="cn-says" data-visual aria-label="Note from your AI assistant">
      <header><b>Gumbel, from your AI assistant, ${new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</b><${Visual} name="Note from your AI assistant" /><button class="cn-x" data-no-picture aria-label="Close the note" onClick=${tuck}>×</button></header>
      <div class="cn-text" tabindex="0" key=${at}>${question ? html`<p class="mut cn-asked">You asked: ${question}</p>` : null}<${NoteText} text=${text} />${figure ? html`<${Figure} figure=${figure} />` : null}</div>
      <footer><small>${!figure ? /\d/.test(text) ? "The AI wrote this, and gave its numbers." : "The AI wrote this." : figure.by === "ai" ? "The AI wrote this, and gave the numbers of the chart." : `${text ? "The AI wrote the words. " : ""}choicegraph drew the chart from its own numbers.`}</small>${last ? html`<${Turn} k=${k} of=${last + 1} go=${(to) => setPicked({ k: to, newest })} />` : null}</footer></section>` : null}</div></div>`;
}

let box = null, notes = [];  // first in the page, so that one Tab from its top leads here
export function showNote(question, text, figure = null) {
  if (!box) { box = document.createElement("div"); document.body.prepend(box); }
  const at = Math.max(Date.now(), notes.length ? notes.at(-1).at + 1 : 0);  // no two at the same time
  notes = [...notes, { question, text, figure, at }].slice(-MOST);
  render(html`<${Note} notes=${notes} />`, box);
}
