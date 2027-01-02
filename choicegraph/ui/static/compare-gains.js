// Who gains, on the Results screen: what a run is worth a day to the people of the base, in money and in minutes, for each group of them or by
// where they live. Orange for those who lose and blue for those who gain, as on the map. The numbers are the server's
// (core.compare_results.who_gains); the filters above them hold here too, those of households and persons.
import { html, useMemo } from "./vendor/preact-htm.js";
import { first } from "./common.js";
import { useAsked, Working } from "./compare-asked.js";
import { Places, placesOf, ZONES } from "./compare-map.js";
import { filtersSaid, levelName, whole } from "./compare-numbers.js";
import { Visual } from "./visual.js";

const MINUS = "\u2212", GUIDE = "https://cg.amarin.dev/dev/who-gains.html";

// ---------------------------------------------------------------------- the question
// own: the runs that stand beside another than the base; asks: what the address says: {by, on ("map"), area}
export function useGains({ on, page, base, own, runs, run, made, filters, anyway, asks }) {
  const { by, area } = asks, map = asks.on === "map", under = own[run] || base;
  const question = on && run ? JSON.stringify([base, own, runs, run, made, filters, anyway, map ? area : by, map]) : null;
  const found = useAsked("dashboard/gains", question, {
    base, bases: JSON.stringify(own), runs: runs.join(","), run, filters: JSON.stringify(filters), anyway: anyway.join(","), page,
    ...(!map ? { by } : area === ZONES ? { map: "1", zones: "1" } : { map: "1", area }),
  });
  const ground = useAsked("map", on && run && map ? JSON.stringify([under, made]) : null, { run: under });
  return { ...found, ground };
}

// ---------------------------------------------------------------------- the numbers in words
const digits = { money: (x) => x >= 100 ? 0 : 2, minutes: (x) => x >= 10 ? 0 : 1 };
function amount(view, measure, x, plus = "") {
  if (x === null || x === undefined) return "";
  const a = Math.abs(x), d = digits[measure](a), said = a.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  const sign = !/[1-9]/.test(said) ? "" : x < 0 ? MINUS : plus;
  return `${sign}${measure === "money" ? view.currency : ""}${said}`;
}
// a sentence that starts with the name of a run or a model keeps the name as it is
const sentence = (s) => /^\w*(_|:)/.test(s) ? s : first(s);
const between = (view, measure, { low, high }) => `${amount(view, measure, low, "+")} and ${amount(view, measure, high, "+")}`;
const ofPeople = (share) => share < 0.0005 ? "none" : share < 0.005 ? "almost none" : share > 0.995 && share < 1 ? "almost all" : share === 1 ? "all" : `${Math.round(100 * share)}%`;
const people = (view) => view.unit === "persons" ? "people" : view.unit;
const ofIncome = (share) => share === null ? "" : `${share < 0 ? MINUS : "+"}${Math.abs(100 * share).toFixed(1)}%`;

// ---------------------------------------------------------------------- the screen
// base: what the run stands beside; runs: those that can be shown so; run: the one that is; command: what prints the same
export function Gains({ base, runs, run, asks, found, go, some, clear }) {
  const { view, fresh, error, ground } = found, map = asks.on === "map";
  if (!run) return html`<section class="ccard cstate"><h2>Nothing to compare</h2><p class="mut">Who gains is told of a change. Tick a scenario in the list, so that it stands beside ${base}.</p></section>`;
  const wrong = error || map && ground.error, wait = !wrong && !(fresh && (!map || ground.fresh));
  const told = view && !view.why && view.run === run;
  return html`
    <div class="cask">
      ${runs.length > 1 ? html`<div class="cviews" role="group" aria-label="Which run">${runs.map((r) => html`<button key=${r} class="mono" aria-pressed=${r === run} onClick=${() => go({ of: r })}>${r}</button>`)}</div>` : null}
      <div class="cviews" role="group" aria-label="How it is told"><button aria-pressed=${!map} onClick=${() => go({ on: "" })}>By group</button><button aria-pressed=${map} onClick=${() => go({ on: "map" })}>On a map</button></div>
      ${told && !map && view.can_by.length ? html`<${GroupBy} view=${view} pick=${(by) => go({ by })} />` : null}
      ${told && map && view.map && view.map.areas.length ? html`<label class="cask-one"><span>Show</span><select value=${view.map.by || ZONES} onChange=${(e) => go({ area: e.target.value })}>
        ${view.map.areas.map((a) => html`<option value=${a.column}>${a.said} (${a.n})</option>`)}<option value=${ZONES}>Every zone (${whole(view.map.zones)})</option></select></label>` : null}
    </div>
    ${wrong ? html`<section class="ccard cstate" role="alert"><h2>This can't be worked out</h2><p class="error">${wrong}</p><div class="row-gap">
      ${some ? html`<button class="btn" onClick=${clear}>Clear filters</button>` : null}${asks.by || asks.area ? html`<button class="btn" onClick=${() => go({ by: "", area: "" })}>Start with the usual groups</button>` : null}</div></section>` : null}
    ${wait ? html`<${Working}>Asking the people of both runs what the other one is worth to them. The first time for two runs, this can take a minute; then it is kept.<//>` : null}
    ${view && !wrong ? html`<div class=${wait ? "cresult cdim" : "cresult"} inert=${wait}>${view.why ? html`<section class="ccard cstate"><h2>Who gains can't be told</h2><p>${sentence(view.why)}${/[.!?]$/.test(view.why) ? "" : "."}</p>
        <p class="mut"><a class="link" href=${GUIDE} target="_blank" rel="noreferrer">What it needs</a></p></section>`
      : map !== !!view.map || map && !ground.view ? null : html`<${Card} view=${view} ground=${ground.view} go=${go} filters=${asks.filters} />`}</div>` : null}`;
}

function GroupBy({ view, pick }) {
  const now = !view.by ? "" : view.by.column ? `${view.by.table}.${view.by.column}` : view.by.table, tables = [...new Set(view.can_by.map((c) => c.table))];
  return html`<label class="cask-one"><span>Group by</span><select value=${now} onChange=${(e) => pick(e.target.value)}>
    ${now ? null : html`<option value="">nothing</option>`}
    ${view.theirs ? html`<option value="groups">whom it changes something for</option>` : null}
    ${tables.map((t) => html`<optgroup label=${levelName(t)}>${view.can_by.filter((c) => c.table === t).map((c) => html`<option value=${`${t}.${c.column}`}>${c.column}${c.says ? `: ${c.says}` : ""}</option>`)}</optgroup>`)}</select></label>`;
}

function Card({ view, ground, go, filters }) {
  const { total } = view, unit = people(view), main = view.in_money ? "money" : "minutes", all = total[main];
  const per = main === "money" ? "" : " minutes";
  const [least, most] = [all.low, all.high].map((x) => html`<span class="cgain-one">${amount(view, main, x, "+")}</span>`);
  const says = !/[1-9]/.test(amount(view, main, all.value)) ? `${first(unit)} neither gain nor lose` : `${first(unit)} ${all.value < 0 ? "lose" : "gain"} ${amount(view, main, Math.abs(all.value))}${per} a day on average`;
  const minutes = main === "money" && total.minutes.value !== null;
  return html`<article class="ccard cgain" data-visual aria-label="Who gains">
    <div class="cpanel-head"><div><h2>${says}</h2>
      <p class="mut sm"><span class="mono">${view.run}</span> beside <span class="mono">${view.base}</span>${view.prices && view.in_money ? `, in ${view.prices}` : ""}.${all.low === null ? "" : all.clear ? html` The average of many runs lies between ${least} and ${most}${per}.` : html` It could be chance: it lies between ${least} and ${most}${per}.`}</p></div>
      ${minutes ? html`<p class="cmap-total"><strong>${amount(view, "minutes", total.minutes.value, "+")}</strong><span class="mut sm">minutes a day</span></p>` : null}<${Visual} name="who gains">${filtersSaid(filters) ? html`<p class="mut sm">${filtersSaid(filters)}</p>` : null}<//></div>
    ${view.uncounted ? html`<p class="cwarn sm">${sentence(view.uncounted)}. <a class="link" href=${`${GUIDE}#what-only-another-choice-reads`} target="_blank" rel="noreferrer">Why</a></p>` : null}
    ${view.map ? html`<${OnGround} view=${view} ground=${ground} main=${main} go=${go} />` : view.groups.length ? html`<${Table} view=${view} main=${main} />` : null}
    <${Note} view=${view} main=${main} per=${per} />
  </article>`;
}

// ---------------------------------------------------------------------- the groups
function Table({ view, main }) {
  const { groups, by } = view, money = main === "money", income = groups.some((g) => g.of_income !== null);
  const ends = groups.flatMap((g) => [g[main].value, g[main].low, g[main].high, 0]).filter((x) => x !== null);
  const low = Math.min(...ends), high = Math.max(...ends), at = (x) => high > low ? 100 * (x - low) / (high - low) : 0;
  return html`<div class="cgain-wide"><table class="cgain-table">
    <thead><tr><th scope="col">${first(by.said)}</th><th scope="col" class="cgain-bar">Change a day</th>${money ? html`<th scope="col">In ${view.currency === "$" ? "dollars" : view.currency}</th>` : null}<th scope="col">In minutes</th>${income ? html`<th scope="col">Of a day's income</th>` : null}</tr></thead>
    <tbody>${groups.map((g) => { const c = g[main], range = c.low === null ? "" : `between ${between(view, main, c)}`;
      return html`<tr key=${g.said} class=${c.clear ? "" : "cgain-pale"} title=${`${g.said}: ${range}${c.clear ? "" : ", which could be chance"}`}>
        <th scope="row">${g.said}<small>${whole(g.rows)} ${people(view)}</small></th>
        <td class="cgain-bar"><span aria-hidden="true"><i class=${c.value < 0 ? "lose" : "gain"} style=${{ left: `${at(Math.min(0, c.value))}%`, width: `${Math.abs(at(c.value) - at(0))}%` }}></i><s style=${{ left: `${at(0)}%` }}></s>
          ${c.low === null ? null : html`<b style=${{ left: `${at(c.low)}%`, width: `${at(c.high) - at(c.low)}%` }}></b>`}</span></td>
        ${money ? html`<td>${amount(view, "money", g.money.value, "+")}</td>` : null}<td>${amount(view, "minutes", g.minutes.value, "+")}</td>${income ? html`<td><strong>${ofIncome(g.of_income)}</strong></td>` : null}</tr>`; })}</tbody>
  </table></div>`;
}

// ---------------------------------------------------------------------- the map
function OnGround({ view, ground, main, go }) {
  const where = view.map;
  const entries = useMemo(() => {
    const places = placesOf(where, where.by ? { ids: [], names: [] } : ground);
    return places.map((p, k) => { const { value, low: lo, high: hi, clear } = where[main][k]; return { ...p, k, rows: where.rows[k], x: value, change: value, lo, hi, clear }; }).filter((e) => e.rows);
  }, [view, ground]);
  const plain = (e) => amount(view, main, e.x, "+"), range = (e) => e.lo === null ? "" : `${amount(view, main, e.lo, "+")} to ${amount(view, main, e.hi, "+")}`;
  const more = (e) => main === "money" ? `${amount(view, "minutes", where.minutes[e.k].value, "+")} minutes` : "";
  const homes = (e) => Math.round(e.rows) === 1 ? `1 ${view.unit.replace(/s$/, "")}` : `${whole(e.rows)} ${people(view)}`;
  const area = where.areas.find((a) => a.column === where.by), larger = where.areas.find((a) => a.n < (where.by ? where.ids.length : where.zones));
  const words = {
    alone: false, value: plain, range, less: "Lose", more: "Gain", number: (b) => `${main === "money" ? view.currency : ""}${b}`,
    tip: (e) => [e.name, `${plain(e)}${range(e) ? ` (${range(e)})` : ""}`, e.clear ? "" : "Could be chance", more(e), homes(e)].filter(Boolean).join("\n"),
    own: (e) => html`${plain(e)}${range(e) ? html` <span class="mut">(${range(e)})</span>` : ""}<br /><span class="mut sm">${[more(e), homes(e)].filter(Boolean).join(", ")}.${e.clear ? "" : " Could be chance."}</span>`,
    title: "The largest clear changes", none: ["No place has a clear change", "No place has a change"], nobody: "nobody of these lives here",
  };
  const unclear = entries.filter((e) => !e.clear).length;
  return html`<${Places} view=${where} ground=${ground} entries=${entries} words=${words} says=${`Map of what a day is worth to ${people(view)}, by where they live. The list beside it says the same.`} />
    ${unclear > entries.length / 2 ? html`<p class="cwarn sm">In ${whole(unclear)} of the ${whole(entries.length)} ${area ? "areas" : "zones"} it could be chance: too few ${people(view)} live there.${larger ? html` Larger areas tell more: <button class="link" onClick=${() => go({ area: larger.column })}>show ${larger.said.toLowerCase()} (${larger.n})</button>.` : ""}</p>` : null}`;
}

// ---------------------------------------------------------------------- what to know of the numbers
function Note({ view, main, per }) {
  const { total, homes, value_of_time: vot } = view, unit = people(view), [asked, there] = homes, all = total[main].value;
  // what they have of the trips that are made in both: the rest is from the trips that they changed
  const way = (m) => /[1-9]/.test(amount(view, m, total[m].value)) ? Math.sign(total[m].value) : 0, does = (m) => way(m) < 0 ? "lose" : "gain";
  const kept = all < 0 ? total.as_now.value : total.as_before.value, same = kept !== null && all && kept / all > 0 && kept / all < 1;
  return html`<div class="cgain-note">
    <p>${first(ofPeople(total.lose))} of the ${whole(total.rows)} ${unit} lose, and ${ofPeople(total.gain)} gain.
      ${same ? ` Of the ${amount(view, main, Math.abs(all))}${per}, ${amount(view, main, Math.abs(kept))} is what ${all < 0 ? "the trips they still make got worse by" : "the trips they made anyway got better by"}. The rest is from trips that they changed.` : ""}</p>
    ${view.in_money ? html`<p class="mut">A dollar is worth less to those who have more of them. A minute counts the same for everybody.${way("money") * way("minutes") < 0 ? ` So all of them together ${does("money")} money here, but ${does("minutes")} time.` : ""}${vot ? ` Here an hour is ${view.currency}${vot.value} for everyone: ${vot.source}.` : ""}</p>` : null}
    ${asked < there ? html`<p class="mut">Worked out for ${whole(asked)} of the ${whole(there)} households, evenly spread.</p>` : null}
    ${view.notes.map((n) => html`<p class="mut" key=${n}>${sentence(n)}</p>`)}
    <p class="mut">Not in here: what the scenario costs to build and run, what tolls, fares and fuel tax bring in, crashes and emissions. <a class="link" href=${GUIDE} target="_blank" rel="noreferrer">How it is worked out</a></p>
  </div>`;
}
