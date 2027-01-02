// What every chart and map of the app has: two small buttons, to open it large and to save it as a picture.
//
//     <article class="ccard" data-visual aria-label="tour_mode_choice">… <${Visual} name="tour_mode_choice" />…</article>
//
// data-visual marks what is shown large and is in the picture; <Visual> stands anywhere in it, once. A chart that measures its own width says
// data-visual="fill": it gets the room in place of larger letters, as a card with a map does. name: the picture's file name, and what the buttons say.
// What <Visual> holds (a title, a key that else stands outside the card) is seen only when it is large and in the picture.
// data-no-picture: a control, which a picture has no use for; class picture-only: what is in the picture alone.
import { html, useEffect, useLayoutEffect, useRef, useState } from "./vendor/preact-htm.js";
import { savePicture } from "./visual-picture.js";

const PHONE = 700, MOST = 2;  // px: a window of less has no room for larger letters; how many times larger its letters get at most
const GROW = "M9.5 2.5h4v4M13.5 2.5 9 7M6.5 13.5h-4v-4M2.5 13.5 7 9", SAVE = "M8 2.5v7.5M4.8 7 8 10.2 11.2 7M2.8 13.5h10.4", SHUT = "M4 4l8 8M12 4l-8 8";
// px: how tall a chart is that draws itself by its width: when it is large, all but what stands above and under it
export const tall = (chart, usual) => chart.closest("[data-large]") ? Math.max(usual, Math.min(innerHeight - 220, 0.75 * chart.clientWidth)) : usual;

const icon = (d) => html`<svg viewBox="0 0 16 16" aria-hidden="true"><path d=${d} /></svg>`;

const stops = (card) => [...card.querySelectorAll("a[href], button, input, select, textarea, summary, [tabindex]")].filter((e) => !e.disabled && e.tabIndex >= 0 && e.getClientRects().length && !(e.type === "radio" && !e.checked && card.querySelector(`input[name="${CSS.escape(e.name)}"]:checked`)));

// How large it gets: as wide as the window, with letters that are larger by as much as its height leaves room for
function size(card) {
  const edge = innerWidth < PHONE ? 8 : 24, wide = innerWidth - 2 * edge, high = innerHeight - 2 * edge, style = card.style;
  style.setProperty("--visual-wide", `${wide}px`);
  style.setProperty("--visual-high", `${high}px`);
  style.setProperty("--visual-zoom", 1);
  const fill = card.dataset.visual === "fill" || !!card.querySelector(".cmap-both");
  card.dataset.large = fill ? "fill" : "";
  if (fill || innerWidth < PHONE) return;
  const cut = () => [...card.querySelectorAll("*")].filter((e) => e.scrollWidth > e.clientWidth + 1 && /auto|scroll/.test(getComputedStyle(e).overflowX)).length;
  const first = cut();  // a wide table scrolls: larger letters are not worth it
  for (let k = Math.max(1, Math.min(MOST, high / card.scrollHeight, wide / 520)); ; k = Math.max(1, k - 0.1)) {
    style.setProperty("--visual-wide", `${wide / k}px`);
    style.setProperty("--visual-high", `${high / k}px`);
    style.setProperty("--visual-zoom", k);
    if (k === 1 || cut() <= first) return;
  }
}

// side: it stands at the right of the heading that comes after it, where that is no row of its own
export function Visual({ name, side, children }) {
  const own = useRef(null), [large, setLarge] = useState(false), [saving, setSaving] = useState(""), card = () => own.current.closest("[data-visual]");
  // large is an entry of the browser's own, so that Back closes it, as it does on a phone; the app keeps its number in the state (app.js)
  const isEntry = () => !!(history.state && history.state.large);
  const open = (e) => {
    e.currentTarget.focus({ preventScroll: true });  // Safari gives a clicked button no keyboard, and it comes back here
    history.pushState({ ...history.state, large: true }, "");
    setLarge(true);
  };
  const shut = () => isEntry() ? history.back() : setLarge(false);
  useLayoutEffect(() => {
    if (!large) return;
    // the card itself goes over the page, as it is: what was picked in it stays, and a map goes on from where it was
    const its = card(), before = document.activeElement, scrolled = [];
    for (let e = its.parentElement; e; e = e.parentElement) if (e.scrollTop) scrolled.push([e, e.scrollTop]);  // the page gets shorter without it
    its.setAttribute("popover", "manual");
    its.setAttribute("data-large", "");
    its.setAttribute("role", "dialog");
    its.setAttribute("aria-modal", "true");
    its.showPopover();
    size(its);
    const keys = (e) => {
      if (e.key === "Escape" && !e.defaultPrevented) { e.preventDefault(); shut(); }
      if (e.key !== "Tab" || e.defaultPrevented) return;
      // each step is taken here: Safari's own Tab may pass over buttons and links, and would leave the card
      const all = stops(its), at = all.indexOf(document.activeElement);
      e.preventDefault();
      all.at(e.shiftKey ? (at < 0 ? -1 : at - 1) : (at + 1) % all.length).focus();
    };
    const beside = (e) => { if (e.isTrusted && !its.contains(e.target)) { e.preventDefault(); e.stopPropagation(); shut(); } };
    const turned = () => size(its);
    addEventListener("keydown", keys);
    addEventListener("click", beside, true);
    addEventListener("resize", turned);
    const back = () => { if (!isEntry()) setLarge(false); };
    addEventListener("popstate", back);
    return () => {
      removeEventListener("keydown", keys);
      removeEventListener("click", beside, true);
      removeEventListener("resize", turned);
      removeEventListener("popstate", back);
      for (const a of ["popover", "data-large", "role", "aria-modal"]) its.removeAttribute(a);
      for (const p of ["--visual-wide", "--visual-high", "--visual-zoom"]) its.style.removeProperty(p);
      for (const [e, top] of scrolled) e.scrollTop = top;
      if (before && before.isConnected) before.focus({ preventScroll: true });
    };
  }, [large]);
  useEffect(() => { if (!saving || saving === "…") return; const later = setTimeout(() => setSaving(""), 6000); return () => clearTimeout(later); }, [saving]);
  const save = async () => {
    setSaving("…");
    try { await savePicture(card(), name); setSaving(""); } catch (e) { setSaving(`The picture can't be saved: ${e.message || e}`); }
  };
  return html`<div class=${side ? "visual-tools visual-side" : "visual-tools"} ref=${own} data-no-picture>
    ${saving && saving !== "…" ? html`<span class="error sm" role="alert">${saving}</span>` : null}
    <button type="button" aria-label=${`${large ? "Close" : "Open large"}: ${name}`} title=${large ? "Close (Esc)" : "Open large"} onClick=${large ? shut : open}>${icon(large ? SHUT : GROW)}</button>
    <button type="button" aria-label=${`Save as a picture: ${name}`} title="Save as a picture" disabled=${saving === "…"} onClick=${save}>${icon(SAVE)}</button></div>
    ${children ? html`<div class="visual-more">${children}</div>` : null}`;
}
