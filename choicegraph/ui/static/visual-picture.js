// A part of the page as a PNG file. The browser draws it itself: a copy of the part, with the look of each of its elements written on it, its
// maps as images, goes into an SVG image, which is painted on a canvas. Nothing leaves the computer.
const SHARP = 2, MARGIN = 20;  // pixels of the picture for each of the page's; px around the part
const MOST = 12000;  // px: no browser paints a canvas of more on a side

const BLANK = document.createElement("iframe");  // a page without styles, which says what an element looks like by itself
const plain = new Map();
function usual(name) {
  if (!plain.has(name)) {
    if (!BLANK.isConnected) { BLANK.hidden = false; BLANK.style.cssText = "position:fixed;width:0;height:0;border:0;visibility:hidden"; BLANK.setAttribute("aria-hidden", "true"); BLANK.tabIndex = -1; document.body.append(BLANK); }
    const page = BLANK.contentDocument, one = page.body.appendChild(page.createElement(name)), its = BLANK.contentWindow.getComputedStyle(one), said = {};
    for (const p of its) said[p] = its.getPropertyValue(p);
    one.remove();
    plain.set(name, said);
  }
  return plain.get(name);
}

const NO_PICTURE = "[data-no-picture], button.btn, button.link, a.link, .skip, .sr-only, .zm-credit button, details:not([open])";  // what only a page has a use for
const PASSED_ON = /^(color|font|letter-spacing|line-height|text-align|text-transform|white-space|word|visibility|fill|stroke|list-style|cursor|direction|-webkit-text-fill)/;
const WITH = /^(border|outline|column-rule).*-width$/;  // 0 only as there is no line: it is said with the line
const NOT = /^(transition|animation|cursor|will-change|zoom|view-transition|scroll|overscroll|pointer-events|user-select)/;

// what differs from an element without styles; what an element passes on to those in it is always said
function look(style, name) {
  const by = name ? usual(name) : {};
  let out = "";
  for (const p of style) { const v = style.getPropertyValue(p); if (!NOT.test(p) && (v !== by[p] || PASSED_ON.test(p) || WITH.test(p))) out += `${p}:${v};`; }
  return out;
}

function dataOf(canvas) {
  try { return canvas.toDataURL(); } catch { throw new Error("the site of this base map does not allow it. Pick another one under Base map."); }
}

function copy(from, rules) {
  if (from.nodeType === Node.TEXT_NODE) return from.cloneNode();
  if (from.nodeType !== Node.ELEMENT_NODE || from.matches(NO_PICTURE) || ["SCRIPT", "STYLE"].includes(from.tagName)) return null;
  const style = getComputedStyle(from);
  if (style.display === "none") return null;
  if (from.tagName === "CANVAS") {
    const image = document.createElement("img");
    image.src = from.width && from.height ? dataOf(from) : "data:,";
    image.setAttribute("style", `${look(style, "")}`);
    return image;
  }
  if (from.tagName === "SELECT") {  // what is picked, as a word
    const word = document.createElement("span");
    word.textContent = from.selectedOptions.length ? from.selectedOptions[0].textContent : "";
    word.setAttribute("style", `font:${style.font};color:${style.color};margin:${style.margin}`);
    return word;
  }
  const to = from.cloneNode(false), id = `p${rules.length}`;
  for (const a of ["popover", "data-large", "id", "class", "hidden"]) if (!(a === "id" && from instanceof SVGElement)) to.removeAttribute(a);
  to.setAttribute("style", look(style, from instanceof SVGElement ? "" : from.tagName));
  // no bars to scroll with: what is beyond the side is there, and of a long list what is in its box
  if (/auto|scroll/.test(style.overflowX + style.overflowY)) { to.style.overflowX = "visible"; to.style.overflowY = from.scrollHeight > from.clientHeight + 2 ? "clip" : "visible"; }
  if (from.tagName === "INPUT") { to.setAttribute("value", from.value); return to; }
  for (const side of ["::before", "::after"]) {
    const its = getComputedStyle(from, side);
    if (its.content === "none" || its.content === "normal" || its.display === "none") continue;
    to.setAttribute("class", id);
    rules.push(`.${id}${side}{${look(its, "")}}`);
  }
  for (const child of from.childNodes) { const its = copy(child, rules); if (its) to.append(its); }
  return to;
}

// The part as an SVG image: {svg, width, height}
export function drawn(part) {
  const rules = [], page = getComputedStyle(document.body), whole = document.createElement("div");
  part.setAttribute("data-picture", "");  // what is for the picture alone is there while it is copied
  const beyond = (e) => /auto|scroll/.test(getComputedStyle(e).overflowX) ? e.scrollWidth - e.clientWidth : 0, was = part.style.width, most = part.style.maxWidth;
  const at = part.style.alignSelf;
  let box, its;
  try {
    if (getComputedStyle(part.parentElement).display === "grid") part.style.alignSelf = "start";  // not as tall as the card beside it
    const more = Math.max(...[part, ...part.querySelectorAll("*")].map(beyond));
    if (more > 1) { part.style.width = `${part.offsetWidth + more}px`; part.style.maxWidth = "none"; }  // a wide table, which scrolls on the page
    box = { width: part.offsetWidth, height: Math.max(part.offsetHeight, part.scrollHeight) };
    its = copy(part, rules);
  } finally { part.removeAttribute("data-picture"); part.style.width = was; part.style.maxWidth = most; part.style.alignSelf = at; }
  for (const [p, v] of [["position", "static"], ["inset", "auto"], ["margin", "0"], ["transform", "none"], ["box-sizing", "border-box"], ["width", `${box.width}px`], ["height", "auto"], ["min-height", `${box.height}px`], ["max-width", "none"], ["max-height", "none"], ["overflow", "visible"], ["box-shadow", "none"]]) its.style.setProperty(p, v);
  const width = box.width + 2 * MARGIN, height = box.height + 2 * MARGIN;
  whole.setAttribute("style", `box-sizing:border-box;width:${width}px;height:${height}px;padding:${MARGIN}px;background:${ground()};color:${page.color};font-family:${page.fontFamily.replaceAll('"', "'")}`);
  const sheet = document.createElement("style");
  sheet.textContent = `${rules.join("\n")}`;
  whole.append(sheet, its);
  const said = new XMLSerializer().serializeToString(whole);
  return { width, height, svg: `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}"><foreignObject width="100%" height="100%">${said}</foreignObject></svg>` };
}

// what lies behind the page
const ground = () => [document.body, document.documentElement].map((e) => getComputedStyle(e).backgroundColor).find((c) => c && c !== "transparent" && !/, 0\)$/.test(c)) || "white";

export async function pictureOf(part) {
  const { svg, width, height } = drawn(part), image = new Image();
  image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
  await image.decode();
  const sharp = Math.min(SHARP, MOST / Math.max(width, height)), canvas = document.createElement("canvas"), c = canvas.getContext("2d");
  canvas.width = Math.round(width * sharp);
  canvas.height = Math.round(height * sharp);
  c.scale(sharp, sharp);
  c.drawImage(image, 0, 0, width, height);
  // Safari has the images inside an image ready a moment after it says so
  if (/^((?!chrome|android).)*safari/i.test(navigator.userAgent)) { await new Promise((go) => setTimeout(go, 250)); c.drawImage(image, 0, 0, width, height); }
  return new Promise((done, failed) => canvas.toBlob((blob) => blob ? done(blob) : failed(new Error("the browser made no picture")), "image/png"));
}

export async function savePicture(part, name) {
  const blob = await pictureOf(part), link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = `${name.replace(/[^\p{L}\p{N}_.+-]+/gu, " ").trim() || "chart"}.png`;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);
}
