// Numbers as people write them, for every screen and for the map in an AI chat, so it imports nothing.
export const MINUS = "\u2212";
export const group = (x, d = 0) => x.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
export const whole = (x) => group(Math.round(x));

export function signed(x, d) {
  const a = Math.abs(x);
  const digits = d !== undefined ? d : a >= 100 ? 0 : a >= 0.05 || a < 0.005 ? 1 : 2;
  const said = group(a, digits);
  return (Number(said.replace(/,/g, "")) === 0 ? "" : x > 0 ? "+" : MINUS) + said;
}
