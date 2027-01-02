// A note of the AI chat in a corner of the app, beside Gumbel, the mascot, which is the assistant here: it comes in, thinks, hops and
// speaks. The words are the AI's own and are shown as text alone. Closing it leaves the face, which shows it again. The notes before it are
// a button away, until the page is loaded again: nothing is written down. Between the notes the face acts out what the AI does (gumbel.js). An open note folds into the face when the person scrolls the page, goes to another one, moves the keyboard to what it covers, or the AI points at that.
import { html, render, useEffect, useRef, useState } from "./vendor/preact-htm.js";
import { Doing, Moved, shows } from "./chat-doing.js";
import { Figure } from "./chat-figure.js";
import { goBack, lastMove, onMoves } from "./chat-moves.js";
import { NoteText } from "./chat-note-text.js";
import { Gumbel, SAYS } from "./gumbel.js";
import { Visual } from "./visual.js";

const THINKS = 1500;  // ms that it thinks first, where things may move
const MOST = 30;  // notes that can be read again
const pageOf = () => location.hash.split("?")[0];  // what is picked on a page is after the question mark
const SCROLLED = 60;  // px of the page that fold an open note

// the arrows between the notes, where there are several
function Turn({ k, of, go }) {
  const arrow = (to, says, sign) => html`<button type="button" aria-label=${says} title=${says} aria-disabled=${to < 0 || to >= of ? "true" : null} onClick=${() => { if (to >= 0 && to < of) go(to); }}>${sign}</button>`;
  return html`<span class="cn-turn" role="group" aria-label="Notes" data-no-picture>${arrow(k - 1, "The note before", "‹")}<span>${k + 1} of ${of}</span>${arrow(k + 1, "The next note", "›")}</span>`;
}

// How far from the foot of the window the face stands, so that it covers as little as can be of what can be pressed: the lowest such place
const LOW = 58, STEP = 30, PRESSED = "button, a[href], input, select, textarea, summary, [role=button], [contenteditable=true]";
export function clearOf(face, most = Infinity) {  // most: px that it goes up
  const all = face.parentElement, { left, width, height } = face.getBoundingClientRect(), at = [-.1, .2, .5, .8, 1].map((u) => left + u * width), from = innerHeight - LOW - height;
  const covers = (x, y) => { const under = document.elementsFromPoint(x, y).find((e) => !all.contains(e)); return !under || !under.closest(PRESSED) ? 0 : under.closest("table, .scn-table") ? .1 : 1; };  // a table can be scrolled from under it
  let best = LOW, least = Infinity;
  for (let up = 0; from - up > innerHeight / 3 && up <= most && least; up += STEP) {
    const hides = [-.1, .2, .5, .8, 1.1].flatMap((v) => at.map((x) => covers(x, from - up + v * height))).reduce((a, b) => a + b);
    if (hides < least) { least = hides; best = LOW + up; }
  }
  return best;
}

const NONE = { question: "", text: "", figure: null, at: 0 };  // the AI has asked for something, and has written no note yet
function Note({ notes, does, line, move }) {
  const last = Math.max(0, notes.length - 1), newest = (notes[last] || NONE).at, [picked, setPicked] = useState(null);  // picked: {k, newest}, until a new note comes
  const k = picked && picked.newest === newest ? picked.k : last, { question, text, figure, at } = notes[k] || NONE;
  const [look, setLook] = useState("tucked"), face = useRef(null), all = useRef(null);  // thinking, said or tucked
  useEffect(() => {
    if (!newest) return;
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
  const [acts, setActs] = useState("rest"), [low, setLow] = useState(LOW);
  useEffect(() => {
    if (look !== "tucked") { if (newest) setLow(LOW); return; }  // a note needs the room above
    let before = null;
    const timer = setInterval(() => { const up = line || move ? clearOf(all.current, 2 * STEP) : clearOf(face.current); if (up === before) setLow(up); before = up; }, 400);  // the same twice: the page stands still
    return () => clearInterval(timer);
  }, [look, newest, Boolean(line || move)]);
  const hide = html`<button class="lnk cn-hide" title="Until the next note" data-no-picture onClick=${goAway}>Hide Gumbel</button>`;
  const tuck = () => { setLook("tucked"); face.current.focus(); };
  return html`<div class=${`chat-note ${look}${line || move ? " busy" : ""}`} ref=${all} style=${`bottom: ${low}px`}>
    <button class="cn-face" ref=${face} aria-expanded=${look === "said" ? "true" : "false"} title=${`Gumbel ${SAYS[acts]}`} aria-label=${newest ? "Gumbel: note from your AI assistant" : "Gumbel, the mascot: what your AI assistant does"} onClick=${() => setLook(look === "said" ? "tucked" : "said")}><${Gumbel} does=${look === "thinking" ? "thinks" : does} acts=${setActs} /></button>
    <div class="cn-beside">${look === "thinking" ? html`<div class="cn-dots" aria-hidden="true"><i></i><i></i><i></i></div>` : null}
    <div role="status">${look === "said" && !newest ? html`<section class="cn-says cn-plain" aria-label="Gumbel">Gumbel ${SAYS[acts]}. Notes from your AI assistant come here. ${hide}</section>` : look === "said" ? html`<section class="cn-says" data-visual aria-label="Note from your AI assistant">
      <header><b>Gumbel, from your AI assistant, ${new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</b><${Visual} name="Note from your AI assistant" /><button class="cn-x" data-no-picture aria-label="Close the note" onClick=${tuck}>×</button></header>
      <div class="cn-text" tabindex="0" key=${at}>${question ? html`<p class="mut cn-asked">You asked: ${question}</p>` : null}<${NoteText} text=${text} />${figure ? html`<${Figure} figure=${figure} />` : null}</div>
      <footer><small>${!figure ? /\d/.test(text) ? "The AI wrote this, and gave its numbers." : "The AI wrote this." : figure.by === "ai" ? "The AI wrote this, and gave the numbers of the chart." : `${text ? "The AI wrote the words. " : ""}choicegraph drew the chart from its own numbers.`}</small>${hide}${last ? html`<${Turn} k=${k} of=${last + 1} go=${(to) => setPicked({ k: to, newest })} />` : null}</footer></section>` : null}</div>
    ${move ? html`<${Moved} what=${move} back=${goBack} />` : null}
    ${line ? html`<${Doing} line=${line} again=${draw} />` : null}</div></div>`;
}

let box = null, notes = [], does = "", line = null, away = false;  // first in the page, so that one Tab from its top leads here
function draw() {
  if (away || !(does || notes.length || lastMove())) { if (box) render(null, box); return; }
  if (!box) { box = document.createElement("div"); document.body.prepend(box); }
  render(html`<${Note} notes=${notes} does=${does} line=${shows(line)} move=${lastMove()} />`, box);
}
onMoves(draw);
function goAway() { away = true; draw(); }
export function showNote(question, text, figure = null) {
  const at = Math.max(Date.now(), notes.length ? notes.at(-1).at + 1 : 0);  // no two at the same time
  notes = [...notes, { question, text, figure, at }].slice(-MOST);
  away = false;
  draw();
}
// a word of ui/ai_at_work.py, "" while no AI is at work: then only its notes keep it here; and the line of ui/work_line.py, or none
export function gumbelDoes(word = "", its = null) {
  if (word === does && JSON.stringify(its) === JSON.stringify(line)) return;
  does = word;
  line = its;
  draw();
}
