// One choice of a household's day: what was taken, how likely that was, and the choices before and after it. It shows what the
// household's own answer has; what else was open, and why this and not that, is worked out by the server and comes here next.
import { html } from "./vendor/preact-htm.js";
import { chanceSays, goesHome, hm, lower, ONLY, RARE, whoseSays } from "./day-timeline.js";

// h: the household (read() of day-timeline.js); choice: one of h.choices; n: the person whose day is open, 0 for everyone;
// open({n} or {choice}): goes there
export function HouseholdChoice({ h, choice: c, n, open }) {
  const list = h.choices.filter((x) => n ? x.who.includes(n) : x.who.length !== 1), at = list.findIndex((x) => x.id === c.id);
  const turn = (to, name) => html`<button class="btn" disabled=${!to} title=${to && to.title} onClick=${() => open({ choice: to.id })}>${name}</button>`;
  const rare = c.below >= RARE, less = `Less likely than ${shareSays(c.below)} of such choices in this run`;
  return html`<header>
      <button class="link" onClick=${() => open({ n })}>‹ ${n ? `The day of ${lower(h.people[n - 1].name)}` : "The household's day"}</button>
      <h2>${c.title}</h2>${c.sentence ? html`<p>${c.sentence}</p>` : null}
      <p class="mut">${whoseSays(h, c)}${aboutSays(h, c)}</p></header>
    <div class="hh-answer"><b>${c.took}</b><span>${c.chance > ONLY ? "There was nothing else to choose" : `${chanceSays(c.chance)} chance`}</span>
      ${c.below >= 0.5 && c.chance < 0.5 ? html`<span class=${rare ? "hh-bad" : "mut"}>${rare ? html`<i class="hh-rare"></i> ` : null}${less}</span>` : null}</div>
    <div class="hh-turn">${turn(list[at - 1], "‹ Earlier")}${turn(list[at + 1], "Next ›")}</div>
    <p class="hh-foot">From the choice log: <span class="mono">${c.model}</span>, key ${c.key}</p>`;
}

// the trip or the tour that it is about
function aboutSays(h, c) {
  const trip = c.trip === null ? null : h.trip(c.trip), tour = c.tour === null ? null : h.tours.find((t) => t.id === c.tour);
  if (!trip) return tour && tour.says ? `: the outing for ${lower(tour.says)}` : "";
  const from = trip.from === h.home ? "home" : h.place(trip.from), to = goesHome(h, trip) ? "home" : `to ${h.place(trip.to)}`;
  return `: the trip from ${from} ${to}${h.timed ? ` at ${hm(trip.leave)}` : ""}`;
}

// never more than it is: 99.96% is 99.9%
function shareSays(below) {
  const digits = below >= RARE ? 10 : 1;
  return `${Math.min(99.9, Math.floor(below * 100 * digits) / digits)}%`;
}
