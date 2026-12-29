// What lies under a map of zones, for somebody who wants to see where they are: a quiet map of choicegraph's own, light or dark (quiet.js),
// the map of OpenStreetMap, or one from an address of the reader's own. zone-map.js draws it for any screen whose zones say where on the
// earth they are:
//
//     globe   {lon, lat, east, north}    of the point 0, 0 of the map, and how many of its units a degree has to the east and to the north
//
// Nothing is asked of anybody until somebody picks a map here, and the page's own server is the only one that the quiet one needs.
//
// A ground is {id, dark, land (the colour of a dark one's land), credit: {text, href}, deepest, make(z, x, y, done)}: make(...) calls done(picture) with one square of the world, as the
// maps of web pages are cut, or done(null). OpenStreetMap's rules (operations.osmfoundation.org/policies/tiles) hold for any address: the
// credit is always in sight, a request says which site it comes from, only what is in sight is asked for, and the browser keeps what it has.
import { useState } from "./vendor/preact-htm.js";

const SIDE = 256;  // pixels of a square on the page, when the map has just its size
const KEPT = 300, KEPT_LARGE = 90;  // squares; large ones are those of four times the pixels, which the quiet map has
const AGAIN = 10_000;  // milliseconds after which one that did not come is asked for again
const PALE = 0.5, GREY = 0.75;  // how much white lies over a picture, and how much of its colour is gone

// ---------------------------------------------------------------------- the choice, one for all maps, remembered by the browser
const NAME = "choicegraph.ground";
export const NONE = "none", QUIET = "quiet", DARK = "dark", STREETS = "streets", OWN = "own";
const FIRST = { kind: NONE, address: "", credit: "", pale: true };
function remembered() {
  try {
    return { ...FIRST, ...JSON.parse(localStorage.getItem(NAME) || "{}") };
  } catch {
    return FIRST;  // a page that may not remember
  }
}

// [{kind, address, credit, pale}, choose({what changes})]. The address may hold a key that somebody pays for: it stays in this browser
export function useGround() {
  const [choice, set] = useState(remembered);
  const choose = (change) => {
    const next = { ...choice, ...change };
    try {
      localStorage.setItem(NAME, JSON.stringify(next));
    } catch { /* it holds until the page is closed */ }
    set(next);
  };
  return [choice, choose];
}

// what is wrong with an address, or ""
export function wrong(address) {
  if (!/^https?:\/\/[^/\s]+\/\S*$/i.test(address)) return "An address begins with https://";
  const lacks = ["{z}", "{x}", "{y}"].filter((part) => !address.includes(part));
  return lacks.length ? `The address has no ${lacks.join(", ")}: the zoom and the place of each square` : "";
}

// ---------------------------------------------------------------------- the maps that come as pictures
export const STREET_MAP = {
  id: STREETS, dark: false, deepest: 19, credit: { text: "© OpenStreetMap contributors", href: "https://www.openstreetmap.org/copyright" },
  make: pictures("https://tile.openstreetmap.org/{z}/{x}/{y}.png", true),
};

export const ownMap = ({ address, credit, pale }) => ({ id: `${pale} ${address}`, dark: false, deepest: 22, credit: { text: credit }, make: pictures(address, pale) });

function pictures(address, pale) {
  return (z, x, y, done) => {
    const image = new Image();
    image.referrerPolicy = "strict-origin-when-cross-origin";  // the app sends none elsewhere; this has no more than http://127.0.0.1:PORT
    image.onload = () => done(pale ? paler(image) : image);
    image.onerror = () => done(null);
    image.src = address.replaceAll("{z}", z).replaceAll("{x}", x).replaceAll("{y}", y);
  };
}

// drawn once in pale colours, as Safari has no filter for a canvas
function paler(image) {
  const canvas = document.createElement("canvas"), c = canvas.getContext("2d");
  [canvas.width, canvas.height] = [image.width, image.height];
  c.drawImage(image, 0, 0);
  for (const [how, colour, alpha] of [["saturation", "#808080", GREY], ["source-over", "#ffffff", PALE]]) {
    c.globalCompositeOperation = how;
    c.globalAlpha = alpha;
    c.fillStyle = colour;
    c.fillRect(0, 0, canvas.width, canvas.height);
  }
  return canvas;
}

// ---------------------------------------------------------------------- the squares
const squares = new Map();  // "id z/x/y" to {picture, failed: when}; the one that was used last is the last

function square(id, z, x, y) {
  const key = `${id} ${z}/${x}/${y}`, found = squares.get(key);
  if (found) {
    squares.delete(key);
    squares.set(key, found);
  }
  return found && found.picture;
}

// Ask for these squares of a ground. then(came) is called for each one, came: whether it is there
export function fetchSquares(ground, list, then) {
  const wanted = ({ z, x, y }) => {
    const found = squares.get(`${ground.id} ${z}/${x}/${y}`);
    return !found || (!!found.failed && performance.now() - found.failed > AGAIN);
  };
  for (const { z, x, y } of list.filter(wanted)) {
    const entry = { picture: null, failed: 0 };
    squares.set(`${ground.id} ${z}/${x}/${y}`, entry);
    ground.make(z, x, y, (picture) => {
      [entry.picture, entry.failed] = [picture, picture ? 0 : performance.now()];
      then(!!picture);
    });
  }
  for (const key of squares.keys()) {
    if (squares.size <= (ground.large ? KEPT_LARGE : KEPT)) break;
    squares.delete(key);
  }
}

// Safari may end the process that holds what canvases show, above all on a phone while the page is out of sight, and says nothing of it: they
// are empty then. This one is there to tell: with it went the squares that were painted here, and they are painted again
const witness = document.createElement("canvas").getContext("2d", { alpha: false });
const holds = () => witness.getImageData(9, 9, 1, 1).data[0] === 255;
const mark = () => { witness.fillStyle = "#fff"; witness.fillRect(0, 0, 300, 150); };
mark();
export function forgetLost() {
  if (holds()) return;
  mark();
  for (const [key, { picture }] of squares) if (picture instanceof HTMLCanvasElement) squares.delete(key);
}

// ---------------------------------------------------------------------- the drawing
export const across = (lon) => (lon + 180) / 360;  // from the west of the world to its east, 0 to 1
export const down = (lat) => (1 - Math.asinh(Math.tan(lat * Math.PI / 180)) / Math.PI) / 2;
const lonAt = (share) => share * 360 - 180;
const latAt = (share) => Math.atan(Math.sinh(Math.PI * (1 - 2 * share))) * 180 / Math.PI;

// Lay the ground over what a canvas has, as if both were printed on one sheet: white shows the ground, a colour stays under it. A dark one is laid
// as if both were lamps: black shows the ground, and a colour shines through it.
// how: another way to lay it. v: the view {x, y, k, w, h} of zone-map.js; r: pixels of the screen in one of the page.
// It answers {some, missing}: whether there was any square, and those that are not here yet
export function drawGround(c, v, r, { lon, lat, east, north }, ground, how = ground.dark ? "screen" : "multiply") {
  const world = 360 * east * v.k;  // pixels
  const z = Math.max(0, Math.min(ground.deepest, Math.round(Math.log2(world / SIDE) + (r > 1 && !ground.large ? 0.4 : 0)))), n = 2 ** z;
  const left = across(lon + (v.x - v.w / 2 / v.k) / east) * n, right = across(lon + (v.x + v.w / 2 / v.k) / east) * n;
  const top = down(lat + (v.y + v.h / 2 / v.k) / north) * n, bottom = down(lat + (v.y - v.h / 2 / v.k) / north) * n;
  const sx = (x) => Math.round((((lonAt(x / n) - lon) * east - v.x) * v.k + v.w / 2) * r);  // whole pixels, so that no line shows between two
  const sy = (y) => Math.round(((v.y - (latAt(y / n) - lat) * north) * v.k + v.h / 2) * r);
  const missing = [], inside = (i) => Math.max(0, Math.min(n - 1, Math.floor(i)));
  let some = false;
  c.save();
  c.setTransform(1, 0, 0, 1, 0, 0);
  c.globalCompositeOperation = how;
  for (let y = inside(top); y <= inside(bottom); y++) {
    for (let x = inside(left); x <= inside(right); x++) {
      const box = [sx(x), sy(y), sx(x + 1) - sx(x), sy(y + 1) - sy(y)], picture = square(ground.id, z, x, y);
      if (picture) c.drawImage(picture, ...box);
      else missing.push({ z, x, y });
      some = (picture ? true : drawLarger(c, ground.id, z, x, y, box)) || some;
    }
  }
  c.restore();
  return { some, missing };
}

// until a square is here, its part of one that shows more of the world
function drawLarger(c, id, z, x, y, box) {
  for (let up = 1; up <= Math.min(z, 5); up++) {
    const part = 2 ** up, picture = square(id, z - up, Math.floor(x / part), Math.floor(y / part));
    if (!picture) continue;
    const side = picture.width / part;
    c.drawImage(picture, (x % part) * side, (y % part) * side, side, side, ...box);
    return true;
  }
  return false;
}

// ---------------------------------------------------------------------- the colours on a dark ground
// The colours of a result are made for white: the strongest is the darkest. On a dark ground each is turned from light to dark and back to about
// its own hue, so that the strongest shines. The same as `filter: invert(1) hue-rotate(180deg) saturate(1.25)`, which zone-map.css gives the
// colours of a key; a canvas has to work it out, as Safari has no filter for one.
const ROUND = [[-0.574, 1.43, 0.144], [0.426, 0.43, 0.144], [0.426, 1.43, -0.856]];  // half round the circle of hues
const STRONGER = [[1.19675, -0.17875, -0.018], [-0.05325, 1.07125, -0.018], [-0.05325, -0.17875, 1.232]];  // a quarter more colour
const turnedColours = new Map();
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
