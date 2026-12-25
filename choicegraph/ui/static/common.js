// What every screen uses: the calls to the server, the term that is being written, and how a number shows.
const TOKEN = new URLSearchParams(location.search).get("token") || "";

export async function api(path, body) {
  const init = { headers: { "X-Token": TOKEN } };
  if (body !== undefined) {
    init.method = "POST";
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  const res = await fetch(`/api/${path}`, init);
  const out = await res.json();
  if (!res.ok) throw new Error(out.error || res.statusText);
  return out;
}

// a term being written and not saved yet: leaving the step or the page asks first
export const draft = { text: null };
export const leave = () => draft.text === null || confirm("The term you are writing is not saved. Leave it?");
addEventListener("beforeunload", (e) => { if (draft.text !== null) e.preventDefault(); });

// a number as the table shows it: three decimals, or two digits of a small one
export function fmt(v, digits = 3) {
  if (v === null || v === undefined || Number.isNaN(v)) return "";
  let d = digits;
  if (d === 3 && v && Math.abs(v) < 0.01) d = Math.min(8, 1 - Math.floor(Math.log10(Math.abs(v))));
  const said = String(Number(v.toFixed(d)) || 0);
  return said.length > 7 && digits === 3 ? short(v) : said;
}

// a number too long for its cell: fewer decimals, or a power of ten when it is tiny
const short = (v) => Math.abs(v) >= 1 ? String(Number(v.toFixed(Math.abs(v) >= 1000 ? 0 : 1))) : Math.abs(v) < 0.001 ? v.toExponential(1).replace(".0e", "e") : String(Number(v.toPrecision(2)));

export const percent = (v) => v ? `${(v * 100).toFixed(v < 0.0995 ? 1 : 0)}%` : "";

// blue for a number that makes a choice more likely, orange for less; scale: the number that gets the full colour
export function tint(v, scale) {
  if (!v || Number.isNaN(v)) return "transparent";
  const a = (Math.sqrt(Math.min(Math.abs(v) / scale, 1)) * 0.42).toFixed(3);
  return v > 0 ? `rgba(30,99,214,${a})` : `rgba(226,98,20,${a})`;
}

// The colour of a number as its term uses it (ui/effects.py): turned round where the term takes it away, none where
// more or less likely has no meaning, and a pale one that says only which way when it multiplies an amount
export function shade(v, how, scale) {
  if (!v || !how.sign) return "transparent";
  return how.amounts.length ? v * how.sign > 0 ? "rgba(30,99,214,.12)" : "rgba(226,98,20,.13)" : tint(v * how.sign, scale);
}

// one cell over several columns of one width, each with its own colour
export const bands = (colours) => `linear-gradient(90deg, ${colours.map((c, i) => `${c} ${(100 * i / colours.length).toFixed(3)}% ${(100 * (i + 1) / colours.length).toFixed(3)}%`).join(", ")})`;

export function hourName(h) {
  const at = h % 24;
  if (at === 12) return "noon";
  if (at === 0) return "midnight";
  return at < 12 ? `${at}${at === 5 ? " am" : ""}` : `${at - 12}${at === 13 ? " pm" : ""}`;
}

export const stageName = (s) => { const t = (s || "steps").replace(/_/g, " "); return t[0].toUpperCase() + t.slice(1); };
export const labelOf = (id) => id.slice(id.indexOf(".") + 1);
export const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
// a long name may break after an underscore
export const soft = (s) => String(s).replace(/([_.])/g, "$1\u200b");
export const first = (s) => s ? s[0].toUpperCase() + s.slice(1) : s;
