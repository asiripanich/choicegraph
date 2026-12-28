// The streets under a map of zones: the map of OpenStreetMap, made pale so that what lies over it stands out. zone-map.js draws it for any
// screen whose zones say where on the earth they are:
//
//     globe   {lon, lat, east, north}    of the point 0, 0 of the map, and how many of its units a degree has to the east and to the north
//
// The pictures come from the servers of the OpenStreetMap Foundation, so nothing is asked for until somebody turns the streets on. Its rules
// (operations.osmfoundation.org/policies/tiles): the credit is always in sight, a request says which site it comes from, only what is in
// sight is asked for, and the browser keeps what it has. Another server that follows the same scheme takes a change of ADDRESS and CREDIT.
import { useState } from "./vendor/preact-htm.js";

const ADDRESS = (z, x, y) => `https://tile.openstreetmap.org/${z}/${x}/${y}.png`;
export const CREDIT = { text: "© OpenStreetMap contributors", href: "https://www.openstreetmap.org/copyright" };
const SIDE = 256, DEEPEST = 19;  // pixels of a picture, and how often the world is halved for the smallest
const KEPT = 300;  // pictures
const AGAIN = 10_000;  // milliseconds after which one that did not come is asked for again
const PALE = 0.5, GREY = 0.75;  // how much white lies over a picture, and how much of its colour is gone

// ---------------------------------------------------------------------- the switch, one for all maps, remembered by the browser
const NAME = "choicegraph.streets";
function remembered() {
  try {
    return localStorage.getItem(NAME) === "on";
  } catch {
    return false;  // a page that may not remember
  }
}

export function useStreets() {
  const [on, set] = useState(remembered);
  const turn = () => {
    try {
      localStorage.setItem(NAME, on ? "off" : "on");
    } catch { /* it holds until the page is closed */ }
    set(!on);
  };
  return [on, turn];
}

// ---------------------------------------------------------------------- the pictures
const tiles = new Map();  // "z/x/y" to {picture, failed: when}; the one that was used last is the last

function tile(z, x, y) {
  const key = `${z}/${x}/${y}`, found = tiles.get(key);
  if (found) {
    tiles.delete(key);
    tiles.set(key, found);
  }
  return found && found.picture;
}

const wanted = ({ z, x, y }) => {
  const found = tiles.get(`${z}/${x}/${y}`);
  return !found || (!!found.failed && performance.now() - found.failed > AGAIN);
};

// Ask for these pictures. then(came) is called for each one, came: whether it is there
export function fetchTiles(list, then) {
  for (const { z, x, y } of list.filter(wanted)) {
    const image = new Image(), entry = { picture: null, failed: 0 };
    tiles.set(`${z}/${x}/${y}`, entry);
    image.referrerPolicy = "strict-origin-when-cross-origin";  // the app sends none elsewhere; this has no more than http://127.0.0.1:PORT
    image.onload = () => { entry.picture = quiet(image); then(true); };
    image.onerror = () => { entry.failed = performance.now(); then(false); };
    image.src = ADDRESS(z, x, y);
  }
  for (const key of tiles.keys()) {
    if (tiles.size <= KEPT) break;
    tiles.delete(key);
  }
}

// drawn once in pale colours, as Safari has no filter for a canvas
function quiet(image) {
  const canvas = document.createElement("canvas"), c = canvas.getContext("2d");
  canvas.width = canvas.height = SIDE;
  c.drawImage(image, 0, 0, SIDE, SIDE);
  for (const [how, colour, alpha] of [["saturation", "#808080", GREY], ["source-over", "#ffffff", PALE]]) {
    c.globalCompositeOperation = how;
    c.globalAlpha = alpha;
    c.fillStyle = colour;
    c.fillRect(0, 0, SIDE, SIDE);
  }
  return canvas;
}

// ---------------------------------------------------------------------- the drawing
const across = (lon) => (lon + 180) / 360;  // from the west of the world to its east, 0 to 1
const down = (lat) => (1 - Math.asinh(Math.tan(lat * Math.PI / 180)) / Math.PI) / 2;
const lonAt = (share) => share * 360 - 180;
const latAt = (share) => Math.atan(Math.sinh(Math.PI * (1 - 2 * share))) * 180 / Math.PI;

// Lay the streets over what a canvas has, as if both were printed on one sheet: white shows the streets, a colour stays under them.
// v: the view {x, y, k, w, h} of zone-map.js; r: pixels of the screen in one of the page.
// It answers {some, missing}: whether there was any picture, and those that are not here yet
export function drawStreets(c, v, r, { lon, lat, east, north }) {
  const world = 360 * east * v.k;  // pixels
  const z = Math.max(0, Math.min(DEEPEST, Math.round(Math.log2(world / SIDE) + (r > 1 ? 0.4 : 0)))), n = 2 ** z;
  const left = across(lon + (v.x - v.w / 2 / v.k) / east) * n, right = across(lon + (v.x + v.w / 2 / v.k) / east) * n;
  const top = down(lat + (v.y + v.h / 2 / v.k) / north) * n, bottom = down(lat + (v.y - v.h / 2 / v.k) / north) * n;
  const sx = (x) => Math.round((((lonAt(x / n) - lon) * east - v.x) * v.k + v.w / 2) * r);  // whole pixels, so that no line shows between two
  const sy = (y) => Math.round(((v.y - (latAt(y / n) - lat) * north) * v.k + v.h / 2) * r);
  const missing = [], inside = (i) => Math.max(0, Math.min(n - 1, Math.floor(i)));
  let some = false;
  c.save();
  c.setTransform(1, 0, 0, 1, 0, 0);
  c.globalCompositeOperation = "multiply";
  for (let y = inside(top); y <= inside(bottom); y++) {
    for (let x = inside(left); x <= inside(right); x++) {
      const box = [sx(x), sy(y), sx(x + 1) - sx(x), sy(y + 1) - sy(y)], picture = tile(z, x, y);
      if (picture) c.drawImage(picture, ...box);
      else missing.push({ z, x, y });
      some = (picture ? true : drawLarger(c, z, x, y, box)) || some;
    }
  }
  c.restore();
  return { some, missing };
}

// until a picture is here, its part of one that shows more of the world
function drawLarger(c, z, x, y, box) {
  for (let up = 1; up <= Math.min(z, 5); up++) {
    const part = 2 ** up, picture = tile(z - up, Math.floor(x / part), Math.floor(y / part));
    if (!picture) continue;
    const side = SIDE / part;
    c.drawImage(picture, (x % part) * side, (y % part) * side, side, side, ...box);
    return true;
  }
  return false;
}
