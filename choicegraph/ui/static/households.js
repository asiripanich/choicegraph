// The Explain screen: one household of a saved run, through its day. The bar picks the household and the person; under it the map
// (zone-map.js) lies over the timeline (day-timeline.js), and the panel beside them says what each person does and leads from every
// trip and place to the choice behind it (household-choice.js). What is picked stands in the address:
//
// #explain/RUN/HOUSEHOLD/N/CHOICE      N: the number of a person, 0 for everyone; CHOICE: the id of a choice, model:key
import { html, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "./vendor/preact-htm.js";
import { api, first, OTHERS, plural, useAway, useKept } from "./common.js";
import { asks, useAnswer } from "./keep-answer.js";
import { count } from "./choice-space.js";
import {
  atHome, chanceSays, colourOf, Disc, ended, goesHome, hm, Icon, iconOf, lower, makeClock, notDrawn, ONLY, RARE, read, sentence, span, startOf, Timeline,
  timeSays, useClock, whereIs, whoseSays,
} from "./day-timeline.js";
import { HouseholdChoice, Legend, useChoice, Views } from "./household-choice.js";
import { Got, ToGet, useGetting } from "./fetch-files.js";
import { Halves } from "./whole-model.js";
import { ZoneMap } from "./zone-map.js";
import { Visual } from "./visual.js";

const SORTS = { rare: "Least likely", trips: "Most trips", id: "Number" };
const people = (n) => n === 1 ? "1 person" : `${n} people`;
const tripsSay = (n) => n ? plural(n, "trip") : "no trips";
const carsSay = (n) => n ? plural(n, "car") : "no car";

// ---------------------------------------------------------------------- the screen
// place: {run, id, n, choice}, as the address has it; visit(place, replace): goes to another; toRun(): the Run screen;
// signature: changes with the project's files
export function ExplainScreen({ place, visit, toRun, signature }) {
  const [finder, setFinder] = useKept("households.finder", { sort: "rare", page: 0, find: "" });
  const [back, setBack] = useState(0), came = useCallback(() => setBack((k) => k + 1), []);
  const [moving, setMoving] = useState(null);  // the run that is gone to
  const [lacks, setLacks] = useState(null);  // {run, id}: the household that was looked for in this run, and is not in it
  const again = `${back}|${signature}`;
  const { run, id } = place;
  const list = useAnswer("list", asks("households", { run, ...finder }), again);
  const home = useAnswer("home", run && id ? asks("household", { run, id }) : null, again);
  const zones = useAnswer("map", run ? asks("map", { run }) : null, again);
  const its = useMemo(() => home.answer && read(home.answer), [home.answer]);
  const shown = useRef(null);  // {h, n, choice, zones}: what is shown stays, its map with it, until the next household is there and the map of its run
  const [onRoads, setOnRoads] = useKept("households.roads", false);  // car trips along the roads; straight until somebody asks
  const ready = !!its && home.fresh && (zones.fresh || !!zones.error || !shown.current || shown.current.h.run === its.run);
  if (ready) {
    const n = its.people[place.n - 1] ? place.n : 0, choice = its.choice(place.choice);
    shown.current = { h: its, n: choice ? dayOf(choice, n) : n, choice, zones };
  }
  const { h, n, choice } = shown.current || {};
  const canRoad = !!h && !!shown.current.zones.answer && shown.current.zones.answer.roads, drives = canRoad && h.trips.some((x) => x.mode && x.mode.look === "car");
  const found = useAnswer("roads", drives && onRoads ? asks("household/roads", { run: h.run, id: h.id }) : null, again);
  const roads = canRoad ? { on: onRoads, set: setOnRoads, drives, trips: drives && onRoads && found.fresh ? found.answer.trips : null, error: drives && onRoads && found.error } : null;
  const clock = useMemo(() => makeClock(h ? startOf(h) : 0), [h]);

  useEffect(() => {  // a run may have ended or gone when the person comes back to the page
    const on = () => { if (!document.hidden) setBack((k) => k + 1); };
    document.addEventListener("visibilitychange", on);
    return () => document.removeEventListener("visibilitychange", on);
  }, []);
  // A run made again under its name has other people and choices: it is asked for again a few seconds after it has finished
  // (till then it is in no list), as the Results screen does
  const made = useRef({});  // {run, ended} of the one that is shown
  const saw = (runs) => {
    const now = runs.find((r) => r.name === run) || runs.find((r) => r.name === run.split("/")[0]);  // base/seed_1 is a part of base
    if (!now) return;
    if (made.current.run === run && made.current.ended !== now.ended) setBack((k) => k + 1);
    made.current = { run, ended: now.ended };
  };
  useEffect(() => {
    if (!run) return;
    let stop = false;
    const look = () => { if (!document.hidden) api("dashboard/runs").then((d) => { if (!stop) saw(d.runs); }, () => {}); };
    look();
    const timer = setInterval(look, 4000);
    return () => { stop = true; clearInterval(timer); };
  }, [run]);
  const all = list.answer;
  useEffect(() => {  // an address that does not say which: the newest run, the first household of its list
    if (!list.fresh || !all.run || run && (id || all.refused)) return;
    if (id || all.refused) visit({ ...place, run: all.run }, true);
    else if (finder.page) setFinder({ ...finder, page: 0 });
    else if (all.rows.length) visit({ run: all.run, id: String(all.rows[0].id) }, true);
    else if (finder.find) setFinder({ ...finder, find: "" });  // this run has nothing of what was looked for in another
  }, [all, list.fresh, run, id]);
  const picked = useRef(null);  // the run that was picked last in the menu, until the address changes or the screen goes
  useEffect(() => () => { picked.current = null; }, [run, id, place.n, place.choice]);
  const picking = useRef(null);  // a random household is being picked, until the address changes or the screen goes
  const [trail, setTrail] = useKept("households.trail", {});  // household -> the place that Random led to it from, for the button ‹
  const from = trail[`${run}/${id}`];
  const retrace = from && (() => { const { [`${run}/${id}`]: _, ...rest } = trail; setTrail(rest); visit(from); });
  const [unpicked, setUnpicked] = useState(null);  // why there is none
  useEffect(() => () => { picking.current = null; setUnpicked(null); }, [run, id, place.n, place.choice]);
  useEffect(() => () => clock.stop(), [clock]);
  useEffect(() => {
    if (!h) return;
    clock.follow(h.trips.filter((x) => h.timed && (!n || x.who.includes(n))));
    if (choice) clock.stop();
  }, [clock, h, n, choice]);

  const lone = (head, body, way) => html`<main class="hh"><div class="hh-lone"><h1>${head}</h1><p>${body} <button class="link" onClick=${toRun}>${way}</button></p></div></main>`;
  if (all && !all.run) return lone("No finished runs yet", "This screen follows a household of a saved run through its day.", "Make the first run on the Run screen");
  const refused = list.fresh && all.refused;  // why the run can't be read
  if (list.fresh && !refused && !all.of && !finder.find && !id) return lone("No households", `The run ${all.run} has no households to look at.`, "Make another on the Run screen");
  const failed = refused || home.error || (!its || !id) && list.error;
  if (!shown.current && !failed) return html`<main class="hh" aria-busy="true"><p class="loading">Reading the run…</p></main>`;

  // goes to a household, a person or a choice of the one that is shown; what stands after it in the address goes
  const open = (to) => {
    const c = to.choice && h.choice(to.choice);
    if (to.id !== undefined) { setLacks(null); setTrail({}); }
    if (to.id !== undefined) visit({ run, id: String(to.id) });
    else visit({ run: h.run, id: String(h.id), n: c ? dayOf(c, n) : to.n, choice: c && c.id });  // of the one that is seen, also while the next is on its way
  };
  // to a random household. A click while one is being picked is the same click, and one that comes too late, after the person went
  // somewhere else, goes nowhere
  const random = async () => {
    if (picking.current || moving) return;
    const mine = picking.current = {};
    setUnpicked(null);
    const its = await api(asks("random", { run, but: id || "" })).catch((e) => ({ wrong: e }));
    if (picking.current !== mine) return;
    picking.current = null;
    if (its.id !== undefined) {
      setLacks(null);
      if (id) setTrail({ ...trail, [`${its.run}/${its.id}`]: place });
      visit({ run: its.run, id: String(its.id) });
    }
    else if (!its.wrong.stopped) setUnpicked(String(its.wrong.message || its.wrong));  // when the app has stopped, the page above says so
  };
  // the same day or choice in another run, or its first household when it does not have this one
  const rerun = async (name) => {
    picked.current = name;
    setMoving(name);
    // after an error, and of a run that can't be read, the page says what is wrong once it is there
    const there = !id || await api(asks("households", { run: name, sort: "id", page: 0, find: id })).then((its) => !!its.refused || its.rows.length > 0, () => true);
    if (picked.current && picked.current !== name) return;  // another run was picked since
    setMoving(null);
    if (!picked.current) return;  // the person went somewhere else
    if (!there) setFinder({ ...finder, page: 0, find: "" });
    setLacks(there ? null : { run: name, id });
    visit(there ? { ...place, run: name } : { run: name });
  };
  // an error about what is shown stands over it; one about another household or run comes with a way out, where there is one
  const gone = failed && !home.fresh, here = list.fresh && !refused, newest = all && all.runs.length ? all.runs[0].name : "";
  const way = !gone || !list.fresh && !list.error ? "" : here ? "Open the first household of this run" : run && run !== newest ? "Open the newest run" : "";
  const out = () => { setFinder({ ...finder, page: 0, find: "" }); visit(here ? { run } : {}); };
  return html`<main class="hh" aria-busy=${!!moving || !ready && !failed}>
    <${Bar} place=${place} visit=${visit} h=${gone ? null : h} n=${n} list=${list} finder=${finder} setFinder=${setFinder} open=${open} rerun=${rerun} random=${random} retrace=${retrace} moving=${moving} />
    <div role="status">${lacks && lacks.run === run && !failed ? html`<p class="hh-note"><span class="mono">${run}</span> has no household ${lacks.id}.${" "}
      This is the first of its list. <button class="link" onClick=${() => setLacks(null)}>Close</button></p>` : null}</div>
    ${unpicked && !failed ? html`<div class="notice" role="alert"><span>${ended(unpicked)}</span></div>` : null}
    ${failed ? html`<div class="notice" role="alert"><span>${ended(failed)}</span>
      ${way ? html`<button class="link" onClick=${out}>${way}</button>` : null}</div>` : null}
    ${gone ? null : html`<${Day} ...${shown.current} roads=${roads} clock=${clock} open=${open} again=${again} came=${came} />`}
  </main>`;
}

// the person in whose day a choice is shown while that of n is open: the one who made it; one of several, or 0, the household, for the others
const dayOf = (c, n) => c.who.length === 1 ? c.who[0] : c.who.includes(n) ? n : 0;

// ---------------------------------------------------------------------- the bar
function Bar({ place, visit, h, n, list, finder, setFinder, open, rerun, random, retrace, moving }) {
  const all = list.answer;
  const chips = useRef(null);
  const over = useRef(0);  // 1 or -1: gone over the end of the page, so the first or last household of the next one is wanted
  const rows = all ? all.rows : [], at = rows.findIndex((r) => String(r.id) === place.id);
  const more = (by) => by < 0 && retrace || all && (at < 0 ? by > 0 && rows.length > 0 : !!rows[at + by] || all.page + by >= 0 && all.page + by < all.pages);
  const step = (by) => {
    if (by < 0 && retrace) { retrace(); return; }
    if (!list.fresh || !more(by)) return;
    if (rows[at + by]) { open({ id: rows[at + by].id }); return; }
    over.current = by;
    setFinder({ ...finder, page: all.page + by });
  };
  useEffect(() => {
    if (!list.fresh && !list.error) return;
    const next = over.current && list.fresh && rows[over.current > 0 ? 0 : rows.length - 1];
    over.current = 0;
    if (next) open({ id: next.id });
  }, [all, list.fresh, list.error]);
  useEffect(() => {  // the pressed chip is in sight in its row; the page itself does not move
    const row = chips.current, on = row && row.querySelector('[aria-pressed="true"]');
    if (!on) return;
    const a = on.offsetLeft - row.offsetLeft - 14, b = a + on.offsetWidth + 28;
    if (a < row.scrollLeft) row.scrollLeft = a; else if (b > row.scrollLeft + row.clientWidth) row.scrollLeft = b - row.clientWidth;
  }, [h, n]);
  // one that leads nowhere is still a place for the keyboard, which may have just pressed it
  const stepper = (by, sign, says) => html`<button aria-label=${says} title=${by < 0 && retrace ? says : at < 0 && by > 0 ? "The first household in the list" : `${says} in the list`} aria-disabled=${!more(by)} onClick=${() => step(by)}>${sign}</button>`;
  const chip = (k, body) => html`<button class="hh-chip" aria-pressed=${n === k} onClick=${() => open({ n: k })}>${body}</button>`;
  const runs = all ? all.runs : [], run = place.run || all && all.run, its = runs.find((r) => r.name === run);
  return html`<div class="hh-bar">
    <${Halves} place=${place} visit=${visit} />
    <div class="hh-step" role="group" aria-label="The list of households">${stepper(-1, "‹", "The household before")}${stepper(1, "›", "The next household")}</div>
    ${h ? html`<${Heading} h=${h} />` : html`<h1>${place.id ? `Household ${place.id}` : "Explain"}</h1>`}
    <div class="hh-chips" role="group" aria-label="Whose day" ref=${chips} onWheel=${(e) => { if (!e.deltaX) e.currentTarget.scrollLeft += e.deltaY; }}>
      ${h && h.people.length ? html`${chip(0, "Everyone")}${h.people.map((p) => chip(p.n, html`<${Disc} n=${p.n} /> ${p.name}`))}` : null}</div>
    <div class="hh-right">
      ${runs.length > 1 ? html`<select class="mono" aria-label="The run" title=${its && its.about} value=${moving || run} onChange=${(e) => rerun(e.target.value)}>
        ${its ? null : html`<option value=${run}>${run} (gone)</option>`}${runs.map((r) => html`<option value=${r.name}>${r.name}</option>`)}</select>` : null}
      ${all && all.refused ? null : html`<button class="btn" aria-label="Random household" title="Open a random household of this run" onClick=${random}><${Icon} is="dice" /><span class="hh-word">Random</span></button>
        <${Finder} place=${place} list=${list} finder=${finder} setFinder=${setFinder} open=${open} />`}</div>
  </div>`;
}

// who lives in the household and where, short: a figure with a number for the adults, a child with a balloon for the children, and the place.
// The whole sentence is what a pointer over it and a screen reader get
function Heading({ h }) {
  const known = h.people.every((p) => p.adult !== null);  // else one figure counts everybody, as the sentence does
  const children = known ? h.people.filter((p) => !p.adult).length : 0, adults = h.people.length - children;
  const some = (is, of) => of ? html`<span class="hh-some"><${Icon} is=${is} />${of}</span>` : null;
  return html`<h1 class="hh-title" title=${h.title}><span class="unseen">${h.title}</span>
    <span class="hh-who" aria-hidden="true">${h.people.length ? html`${some("adult", adults)}${some("child", children)}` : "Nobody"}</span>
    <span class="hh-town" aria-hidden="true">${first(h.place(h.home))}</span></h1>`;
}

// the button that opens the list of the run's households, and the list
function Finder({ place, list, finder, setFinder, open }) {
  const [on, setOn] = useState(false);
  const box = useRef(null);
  const button = useRef(null);
  const close = () => {  // the keyboard goes back to the button, also from something in the box that is not there any more
    const at = document.activeElement;
    if (box.current.querySelector(".hh-pop") && (at === document.body || box.current.contains(at))) button.current.focus();
    setOn(false);
  };
  const left = (e) => { if (e.relatedTarget && !e.currentTarget.contains(e.relatedTarget)) setOn(false); };  // by the Tab key
  useAway(box, close);
  return html`<div ref=${box} onfocusout=${left}>
    <button class="btn" ref=${button} aria-expanded=${on} aria-haspopup="dialog" aria-label="Find a household" onClick=${() => setOn(!on)}>
      <${Icon} is="find" /><span class="hh-word">Find a household</span></button>
    ${on ? html`<${Homes} place=${place} list=${list} finder=${finder} setFinder=${setFinder} pick=${(id) => { close(); if (/^\s*\d+\s*$/.test(finder.find)) setFinder({ ...finder, page: 0, find: "" }); open({ id }); }} />` : null}</div>`;
}

function Homes({ place, list, finder, setFinder, pick }) {
  const [text, setText] = useState(finder.find);
  const [entered, setEntered] = useState(false);  // the first household opens once the list of what was typed is there
  const field = useRef(null);
  useEffect(() => { field.current.focus(); }, []);
  useEffect(() => {  // the list is asked for once the typing rests
    if (text === finder.find) return;
    const later = setTimeout(() => setFinder({ ...finder, page: 0, find: text }), entered ? 0 : 300);
    return () => clearTimeout(later);
  }, [text, finder, entered]);
  const { rows, of, page, pages } = list.answer || { rows: [], of: 0, page: 0, pages: 0 };
  useEffect(() => {
    if (!entered || text !== finder.find || !list.fresh && !list.error) return;
    setEntered(false);
    if (list.fresh && rows.length) pick(rows[0].id);
  }, [entered, text, finder, list.fresh, list.error]);
  const rare = finder.sort === "rare", from = page * 20;
  const turn = (to) => setFinder({ ...finder, page: to });
  const sort = (k) => html`<button class=${finder.sort === k ? "seg on" : "seg"} aria-pressed=${finder.sort === k} onClick=${() => setFinder({ ...finder, page: 0, sort: k })}>${SORTS[k]}</button>`;
  const none = list.error ? html`<p class="error">${ended(list.error)}</p>` : !list.answer ? html`<p class="mut">Reading the run…</p>` :
    !rows.length ? html`<p class="mut">${finder.find ? "No household has this number or lives in a place of this name." : "The run has no households."}</p>` : null;
  return html`<div class="hh-pop" role="dialog" aria-label="Find a household">
    <input class="find" ref=${field} type="search" placeholder="A number, or a place" aria-label="The number of a household, or the place it lives in"
      value=${text} onInput=${(e) => { setText(e.target.value); setEntered(false); }} onKeyDown=${(e) => { if (e.key === "Enter" && !e.isComposing) setEntered(true); }} />
    <div class="hh-sorts"><div class="segs" role="group" aria-label="Which first">${Object.keys(SORTS).map(sort)}</div>${rare ? html`<span class="mut">Of each kind of choice in turn</span>` : null}</div>
    <div class="hh-homes" aria-busy=${!list.fresh && !list.error}>
      ${none || rows.map((r) => html`<button key=${r.id} aria-current=${String(r.id) === place.id ? "true" : null} aria-disabled=${!list.fresh} onClick=${() => { if (list.fresh) pick(r.id); }}>
        <span><b>${people(r.people)}${r.home ? ` in ${r.home}` : ""}</b><br /><span class="mut">${r.rare ? rareSays(r.rare) : `Number ${r.id}`}</span></span>
        <span class="mut hh-of">${tripsSay(r.trips)}${r.cars === null ? null : html`<br />${carsSay(r.cars)}`}</span></button>`)}</div>
    <div class="hh-pages"><button class="btn" disabled=${finder.page < 1} onClick=${() => turn(finder.page - 1)}>‹ Earlier</button>
      <span class="mut">${list.error ? "" : !list.fresh ? "Looking…" : of ? `${count(from + 1)} to ${count(from + rows.length)} of ${count(of)}` : ""}</span>
      <button class="btn" disabled=${finder.page + 1 >= pages} onClick=${() => turn(finder.page + 1)}>Next ›</button></div>
  </div>`;
}

// the choice that a household is listed for: "How to get there: Walk, 0.02%"
const rareSays = ({ title, took, chance }) => `${title}: ${took}, ${chanceSays(chance)}`;

// ---------------------------------------------------------------------- the map, the timeline and the panel
// why there is no map, and the button that brings the shapes when the project knows where they are. came(): once they are there
function NoMap({ why, again, came }) {
  const [files, setFiles] = useState([]), getting = useGetting(again, came);
  useEffect(() => {
    if (!OTHERS) return;  // in a browser tab nothing can bring them
    let stop = false;
    api("settings?page=maps").then((page) => { if (!stop) setFiles(page.for_maps); }, () => {});  // without them the reason stands alone
    return () => { stop = true; };
  }, [again]);
  return html`<div class="hh-nomap"><${Got} getting=${getting} />${files.length
    ? html`<${ToGet} items=${files} head="There is no map yet" says="It needs the shapes of the zones, which are not on this machine." getting=${getting} />`
    : html`<p class="hh-why mut">There is no map. ${sentence(why || "the run does not say where its zones are")}</p>`}</div>`;
}

function Day({ h, n, choice, zones, roads, clock, open, again, came }) {
  const panel = useRef(null), go = useRef(open);
  go.current = open;
  const house = `${h.run}|${h.id}`, key = `${house}|${n}|${choice ? choice.id : ""}`;
  const was = useRef({ house, key, n, choice });
  useLayoutEffect(() => {
    if (was.current.key === key) return;
    const other = was.current.house !== house, back = !choice && was.current.choice && was.current.n === n, box = panel.current, page = box.closest(".hh"), head = box.firstElementChild;
    was.current = { house, key, n, choice };
    box.scrollTop = 0;
    if (document.activeElement === document.body) box.focus({ preventScroll: true });  // what was pressed is not there any more
    if (page.scrollHeight <= page.clientHeight) return;
    // in a small window it is the page that scrolls: to its top for another household, down to the head of the panel only for a choice.
    // Back from one the panel stays before the reader: WebKit goes to the top of the page by itself when the long text of a choice goes
    const past = head.getBoundingClientRect().top < page.getBoundingClientRect().top, still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (other) page.scrollTop = 0;
    else if (back) head.scrollIntoView();
    else if (choice || past) head.scrollIntoView({ block: "nearest", behavior: still ? "auto" : "smooth" });
  }, [key]);
  const person = n ? h.people[n - 1] : null, there = zones.fresh ? zones.answer : null;
  const none = !h.trips.length ? h.timed ? "Nobody left home on this day." : "There are no trips to draw." : person && !person.trips.length ? `${person.name} stayed at home.` : null;
  const routes = roads && roads.trips;  // by the id of a car trip: how the drivers between its two zones were split over several ways
  const ways = routes && choice && choice.trip !== null && routes[choice.trip] || null;
  const drawing = useMemo(() => there && there.points ? drawingOf(h, n, choice, there, routes, ways, (to) => go.current(to)) : null, [h, n, choice, there, routes, ways]);
  // what else was available is asked for once a choice is open
  const got = useAnswer("choice", choice ? asks("choice", { run: h.run, id: h.id, choice: choice.id }) : null, again);
  const seen = useChoice({ h, choice, got, places: there, drawing }), its = { h, n, choice, clock, open, seen, roads, ways };
  const tools = h.trips.length ? html`<${Visual} name=${choice ? `${choice.title}, ${lower(h.title)}` : `day of ${lower(h.title)}`} />` : null;
  const map = () => {
    if (there && !there.points) return html`<${NoMap} why=${there.why} again=${again} came=${came} />${none ? html`<p class="hh-why">${none}</p>` : null}`;
    if (!there && zones.error) return html`<p class="hh-why error">${ended(zones.error)}</p>`;
    return html`<div class="hh-map">${there ? html`<${DayMap} ...${its} drawing=${drawing} zones=${seen.zones} none=${none} tools=${tools} />` : null}</div>`;
  };
  return html`<div class="hh-body">
    <div class="hh-left" data-visual="fill"><div class="visual-more"><h2>${choice ? choice.title : h.title}</h2><p class="mut sm">A simulated household of the run <span class="mono">${h.run}</span></p></div>${there && there.points ? null : tools}${map()}${h.timed && h.trips.length ? html`<${Timeline} key=${house} ...${its} skip=${() => panel.current.focus()} />` : null}</div>
    <aside class=${`hh-panel${choice ? " hh-choice" : ""}`} ref=${panel} tabindex="-1" aria-label=${choice ? "The choice" : n ? "The person" : "The household"}>
      ${choice ? html`<${HouseholdChoice} ...${its} />` : n ? html`<${OnePerson} ...${its} person=${person} />` : html`<${Everyone} ...${its} />`}
    </aside>
  </div>`;
}

// what is seen of a choice (useChoice) lies over the day: its shade, its rings and its labels
function DayMap({ h, n, choice, zones, clock, none, drawing, seen, roads, tools }) {
  const small = matchMedia("(max-width: 560px)").matches, { frame, fills, pointer } = seen;
  const along = !!roads && !!roads.trips && Object.keys(roads.trips).length > 0, drawn = roads && (!none || choice);
  const wrong = drawn && roadsSay(roads, along), over = (choice ? 36 : 0) + (choice && choice.kind === "where" ? 34 : 0) + (wrong ? 40 : 0);  // pixels: what lies over the map, one under the other
  const pad = small ? { left: 40, top: 40 + over, right: 62, bottom: 44 } : { left: 80, top: 48 + over, right: 80, bottom: 46 };
  const what = choice ? `the choice "${choice.title}"` : n ? `the day of ${lower(h.people[n - 1].name)}` : "the day of the household";
  const passing = () => choice && pointer.zone >= 0 && { kind: "ring", zone: pointer.zone, colour: "#6420d8", width: 3.4, passing: true };
  const scene = () => [...drawing.items(clock), ...seen.items, passing()];
  return html`<${ZoneMap} zones=${zones} tools=${tools} layers=${roads ? html`<${OnRoads} roads=${roads} />` : null} frame=${frame.points} frameKey=${frame.key} pad=${pad} scene=${scene} clock=${choice ? pointer : h.timed ? clock : undefined}
    shade=${fills && ((i) => fills[i])} shadeKey=${fills} zoneSays=${seen.says} onZone=${seen.go}
    says=${`Map of ${what}: ${along ? "car trips along the roads, the others" : "trips"} as straight lines between zones. The timeline and the panel lead to the same.`}>
    ${choice ? html`<${Views} seen=${seen} /><${Legend} seen=${seen} />` : none ? html`<div class="hh-card">${none}</div>` : h.timed ? html`<${WholeDay} clock=${clock} />` : null}
    <div role="status">${wrong ? html`<p class=${`hh-card${roads.error ? " error" : ""}`}>${wrong}</p>` : null}</div><//>`;
}

// back from the minute that the timeline was moved to, where the trips are drawn as far as that, to all the trips of the day
function WholeDay({ clock }) {
  return useClock(clock, (c) => c.upto && !c.playing) ? html`<button class="btn hh-whole" onClick=${() => clock.whole()}>Whole day</button>` : null;
}

// the switch: car trips as straight lines, or along the roads. It stays for a household with no car trip, and keeps what was picked for the next one
function OnRoads({ roads: { on, set, drives, trips, error } }) {
  if (!drives) return html`<label class="off"><input type="checkbox" checked=${on} disabled aria-describedby="hh-undriven" />Car trips on roads</label><p id="hh-undriven">This household has no car trips.</p>`;
  return html`<label aria-busy=${on && !trips && !error}><input type="checkbox" checked=${on} onChange=${() => set(!on)} />Car trips on roads</label>
    ${on && !error ? html`<p>They follow the roads most used between their zones. Other trips stay straight.</p>` : null}`;
}
const roadsSay = ({ trips, error }, along) => error ? ended(error) : trips && !along ? "No car trip here leaves its zone, so there are no roads to draw." : "";

// ---------------------------------------------------------------------- what the map draws
const WIDE = 4, APART = 5.5;  // pixels: how wide a trip is drawn, and from the middle of one to the middle of the one beside it
const PALE = 0.2, GREY = "#a9abb8";

// routes: the ways of each car trip by its id, when they go along the roads; ways: those of the trip that the open choice is about.
// {frame, key, items(clock)}. What does not move is worked out here once. There are always as many items, in the same order, so that
// the map looks for the places of its labels only once. The place that an open choice took is not among them: useChoice draws it
function drawingOf(h, n, choice, zones, routes, ways, open) {
  const index = new Map(zones.ids.map((id, i) => [id, i])), { x, y } = zones.points;
  const at = (zone) => { const i = index.get(zone); return i === undefined || x[i] === null || y[i] === null ? null : [x[i], y[i]]; };
  const who = n ? [h.people[n - 1]] : h.people, home = at(h.home);
  const paths = pathsOf(h, n, choice, who, at, routes, open), strong = paths.filter((p) => p.hot);
  const stops = stopsOf(h, n, choice, who, at, new Set(strong.flatMap(({ trip }) => [trip.from, trip.to])), open);
  // the place that was chosen, also when nobody goes there on this day, and the one that a later step put in its stead
  const own = choice ? [choice.zone, choice.now && choice.now.zone].filter((zone) => zone !== null).map(at).filter(Boolean) : [];
  const still = [...stops.marks, home && { kind: "home", at: home }, ...stops.labels].filter(Boolean);
  const discs = choice || !h.timed ? [] : who.map((p) => ({ p, item: { kind: "person", n: p.n, colour: colourOf(p.n),
    says: n ? p.name : `See the day of ${lower(p.name)}`, go: n ? undefined : () => open({ n: p.n }) } }));
  const others = ways ? othersOf(ways, h.trip(choice.trip), at) : { paths: [], labels: [] };
  const items = (clock) => {
    const t = !choice && h.timed && clock.upto ? clock.t : Infinity;  // by when the trips are drawn
    return [...others.paths, ...(others.paths.length ? strong : paths).flatMap((path) => soFar(path, t)), ...still, ...others.labels, ...discs.map(({ p, item }) => ({ ...item, at: spotOf(h, p, clock.t, at), ride: rideOf(h, p, clock.t, routes) })).filter((d) => d.at)];
  };
  // what is about no trip or tour, such as where to work, is seen from home
  const fromHome = !choice || choice.trip === null && choice.tour === null || !strong.length;
  const frame = [...(strong.length || own.length ? strong : paths).flatMap(({ item }) => [item.from, item.to, ...(item.route || [])]), ...own, ...others.paths.flatMap(({ route }) => route), fromHome ? home : null].filter(Boolean);
  return { frame, key: `${h.run}|${JSON.stringify(frame)}`, items };
}

// whether a choice is about a trip: its own, one of its tour, the one to the place it chose, or one of its people's
function isAbout(choice, trip) {
  if (!choice) return true;
  if (choice.trip !== null) return trip.id === choice.trip;
  if (choice.tour !== null) return trip.tour === choice.tour;
  if (choice.kind === "where") return trip.why.where === choice.id;
  return !choice.who.length || trip.who.some((k) => choice.who.includes(k));
}

// The other ways of the drivers between the zones of a trip, thin and grey, and the share of each way, also of the one that is drawn in colour: where it
// is furthest from the others; a grey one that is beside another all along has none
function othersOf({ ways }, trip, at) {
  const ends = [trip.from, trip.to].map(at), of = ({ share }) => share < 0.01 ? "<1%" : `${Math.round(100 * share)}%`;
  const near = 0.03 * Math.hypot(ends[0][0] - ends[1][0], ends[0][1] - ends[1][1]);
  const label = (way) => {
    const rest = [...ends, ...ways.filter((other) => other !== way).flatMap((other) => other.points)];
    const far = ([x, y]) => Math.min(...rest.map((p) => Math.hypot(p[0] - x, p[1] - y)));
    const best = way.points.map((p) => [far(p), p]).reduce((a, b) => b[0] > a[0] ? b : a, [way === ways[0] ? -1 : near, null])[1];
    return best && { kind: "label", text: of(way), gap: 8, main: way === ways[0], at: best };
  };
  return {
    paths: ways.slice(1).map((way, i) => ({ kind: "path", from: ends[0], to: ends[1], route: way.points, trip: `${trip.id} ${i}`, colour: "#777b90", width: WIDE - 1, look: "car",
      says: `${of(way)} of the drivers between these zones` })),
    labels: ways.length > 1 ? ways.map(label).filter(Boolean) : [],
  };
}

// a line for each trip of each person: side by side where several go the same way, and there and back on two sides
function pathsOf(h, n, choice, who, at, routes, open) {
  const legs = who.flatMap((p) => p.trips.map((id) => ({ p, trip: h.trip(id) }))).filter(({ trip }) => at(trip.from) && at(trip.to));
  const way = (a, b) => legs.filter(({ trip }) => trip.from === a && trip.to === b);
  return legs.map((leg) => {
    const { p, trip } = leg, hot = isAbout(choice, trip), same = way(trip.from, trip.to), k = same.indexOf(leg);
    const back = trip.from === trip.to || way(trip.to, trip.from).length > 0;
    const says = `${modeOf(trip)} ${goesHome(h, trip) ? "home" : `to ${h.place(trip.to)}`}${h.timed ? `, ${span(trip.leave, trip.arrive)}` : ""}`;
    const route = routes && routes[trip.id] ? routes[trip.id].ways[0].points : undefined;  // on a road each keeps to its own side, so there and back are apart by themselves
    return { trip, hot, item: { kind: "path", from: at(trip.from), to: at(trip.to), route, trip: trip.id, side: route ? -APART * (k + 0.5) : APART * (back ? k + 0.5 : k - (same.length - 1) / 2),
      colour: colourOf(p.n), width: choice && hot ? WIDE + 1 : WIDE, look: trip.mode ? trip.mode.look : "", n: n || choice && !hot ? undefined : p.n,
      says: n ? first(says) : `${p.name}: ${says}`, go: () => open(trip.why.how ? { choice: trip.why.how } : { n: p.n }) } };
  });
}

// a trip, twice: pale all the way while it is not over, and as far as it got by the minute t
function soFar({ trip, hot, item }, t) {
  const part = t === Infinity ? 1 : Math.min(1, Math.max(0, (t - trip.leave) / (trip.arrive - trip.leave || 1)));
  return [{ ...item, n: undefined, alpha: PALE, upto: part < 1 ? 1 : 0 }, { ...item, alpha: hot ? 1 : PALE, upto: part }];
}

// the trip along the roads that somebody is on, and how far
function rideOf(h, person, t, routes) {
  const { trip, share } = whereIs(h, person, t);
  return trip && routes && routes[trip.id] ? { trip: trip.id, share } : null;
}

function spotOf(h, person, t, at) {
  const { trip, share, stay } = whereIs(h, person, t);
  if (!trip) return at(stay.zone);
  const a = at(trip.from), b = at(trip.to);
  return a && b ? [a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share] : a || b;
}

// where a person stops, with the trip that ends there
const stopsBy = (h, p) => h.timed ? p.stays.filter((s) => s.by !== null && !atHome(h, s)).map((s) => ({ ...s, trip: h.trip(s.by) })) :
  p.trips.map(h.trip).filter((x) => !goesHome(h, x)).map((x) => ({ zone: x.to, says: x.for, trip: x }));

// {marks, labels}: one for each zone where somebody stops, and one for each thing that is done there.
// ends: the zones where the trips that are drawn strong begin and end; the marks of others are grey, without a label
function stopsOf(h, n, choice, who, at, ends, open) {
  const marks = new Map(), labels = new Map();
  const why = (trip) => trip.why.where ? () => open({ choice: trip.why.where }) : undefined;
  for (const p of who) {
    for (const { zone, says, from, to, trip } of stopsBy(h, p)) {
      if (zone === h.home || !at(zone)) continue;
      const mark = marks.get(zone) || { kind: "place", at: at(zone), colours: ends.has(zone) ? [] : [GREY], says: h.place(zone), go: why(trip) };
      marks.set(zone, mark);
      if (!ends.has(zone)) continue;
      mark.colours = [...new Set([...mark.colours, colourOf(p.n)])];
      if (choice && (zone === choice.zone || choice.now && zone === choice.now.zone)) continue;
      const what = `${zone}|${says}`;
      const label = labels.get(what) || { kind: "label", at: at(zone), text: says || "Stop", more: h.place(zone), says: `${says || "Stop"}, ${h.place(zone)}`, go: why(trip), times: [] };
      labels.set(what, label);
      label.times.push(h.timed ? span(from, to) : "");
    }
  }
  const timely = n && !choice && h.timed;  // on one person's day there is room for the times
  return { marks: [...marks.values()], labels: [...labels.values()].map(({ times, ...label }) => timely ? { ...label, more: times.length > 2 ? `${times.length} times` : times.join(", ") } : label) };
}

// ---------------------------------------------------------------------- the panel
const GOING = { car: "in a car", taxi: "in a taxi", transit: "on public transport", bike: "cycling", walk: "walking" };
const modeOf = (trip) => (trip.mode && GOING[trip.mode.look]) || "on the way";

// what a person does at a minute of the day: "At work in Harbour", "In a car to Old Town (school)"
function doing(h, person, t) {
  const { trip, stay } = whereIs(h, person, t);
  if (!trip && atHome(h, stay)) return "At home";
  if (!trip) return `${/^(work|school|university)$/i.test(stay.says) ? `At ${lower(stay.says)}` : stay.says || "Out"} in ${h.place(stay.zone)}`;
  return `${first(modeOf(trip))} ${goesHome(h, trip) ? "home" : `to ${h.place(trip.to)}${trip.for ? ` (${lower(trip.for)})` : ""}`}`;
}
const Now = ({ h, person, clock }) => html`<span>${useClock(clock, (c) => `${hm(c.t)} ${doing(h, person, c.t)}`)}</span>`;

function Everyone({ h, clock, open, roads }) {
  const unlikely = h.choices.filter((c) => c.chance > 0 && c.chance <= 0.5).sort((a, b) => b.below - a.below).slice(0, 4);
  const late = h.trips.filter((x) => x.late).length, notes = [...h.notes];
  if (late) notes.push(`${late === 1 ? "One trip leaves" : `${late} trips leave`} after the hour that was chosen, as the trips before take too long`);
  const person = (p) => html`<button class="hh-per" key=${p.n} title=${`See the day of ${lower(p.name)}`} onClick=${() => open({ n: p.n })}><${Disc} n=${p.n} />${" "}
    <span><b>${p.name}</b> <span class="mut">${lower(p.about)}</span>${h.timed && h.trips.length ? html`<br /><${Now} h=${h} person=${p} clock=${clock} />` : null}</span></button>`;
  return html`<p class="mut">${[people(h.people.length), tripsSay(h.trips.length), h.cars && carsSay(h.cars.owned), `household ${h.id}`].filter(Boolean).join(", ")}</p>
    <div>${h.people.map(person)}</div>
    <${Facts} list=${h.facts} />
    ${notes.length ? html`<div class="hh-notes">${notes.map((text) => html`<p>${sentence(text)}</p>`)}</div>` : null}
    ${h.timed ? null : html`<${Trips} h=${h} trips=${h.trips} open=${open} />`}
    ${unlikely.length ? html`<section><h2>The least likely choices of the day</h2>${unlikely.map((c) => html`<${Choice} key=${c.id} h=${h} c=${c} who=${true} open=${open} />`)}
      ${unlikely[0].below < RARE ? html`<p class="mut">None is in the least likely 1% of its kind in this run.</p>` : null}</section>` : null}
    <${Choices} h=${h} name="Chosen together" says=${true} list=${h.choices.filter((c) => c.who.length !== 1)} open=${open} />
    <p class="hh-foot">These people are simulated.${!h.trips.length ? "" : h.timed ? ` The run knows the zone and the hour of each trip: the minute inside the hour and the ${roads && roads.on ? "ways" : "straight lines"} are drawn here.` :
      " The run knows the zones of each trip: the straight lines are drawn here."}</p>`;
}

function OnePerson({ h, person: p, clock, open }) {
  const mine = h.choices.filter((c) => c.who.includes(p.n)), stages = [...new Set(mine.map((c) => c.stage))];
  return html`<div class="hh-one"><${Disc} n=${p.n} /><div><h2>${p.name}</h2><p class="mut">${p.about}</p>${h.timed && h.trips.length ? html`<p><${Now} h=${h} person=${p} clock=${clock} /></p>` : null}</div></div>
    <${Facts} list=${p.facts} />
    ${h.timed ? null : html`<${Trips} h=${h} trips=${p.trips.map(h.trip)} open=${open} />`}
    <p class="mut">${plural(mine.length, "choice")}, in the order they were made.${mine.some(isSure) ? ` ${GREYED}` : ""}</p>
    ${stages.map((stage) => html`<${Choices} key=${stage} h=${h} name=${stage || "Choices"} list=${mine.filter((c) => c.stage === stage)} open=${open} />`)}
    <p class="hh-foot"><i class="hh-rare"></i> marks a choice in the least likely 1% of its kind in this run. The probabilities come from the choice log.</p>`;
}

// what the run has of a person or a household besides their choices, folded
function Facts({ list }) {
  const fact = (f) => html`<div title=${f.description || null}><dt>${f.says}</dt><dd>${f.value}${f.unit && /^[-\d.,e+]+$/.test(f.value) ? ` ${f.unit}` : ""}</dd></div>`;
  return list.length ? html`<details class="hh-facts"><summary>What the run knows about them</summary><dl>${list.map(fact)}</dl></details>` : null;
}

// a group of choices, each where it was made. One with a chance near 100% is grey, and the list says once what that means
const isSure = (c) => c.chance > ONLY;
const GREYED = "Grey: no real alternative, mostly because of earlier choices.";
function Choices({ h, name, list, says, open }) {
  return list.length ? html`<section><h2>${name}</h2>${says && list.some(isSure) ? html`<p class="hh-greyed mut">${GREYED}</p>` : null}
    ${list.map((c) => html`<${Choice} key=${c.id} h=${h} c=${c} open=${open} />`)}</section>` : null;
}

const KINDS = { where: "where", when: "when", how: "bus" };
const kindIcon = (c) => c.kind === "how" && c.look ? iconOf(c.look) : KINDS[c.kind] || (c.who.length ? "dot" : "home");
const Whose = ({ who }) => html`<span class="hh-whose">${who.slice(0, 3).map((k) => html`<${Disc} n=${k} small=${true} />`)}</span>`;

// one line: what was chosen, the question, and the chance. who: say whose it is, where a list has those of several people
function Choice({ h, c, who, open }) {
  const trip = c.trip === null ? null : h.trip(c.trip), rare = c.below >= RARE && c.chance <= 0.5 && c.chance > 0;
  const when = trip && h.timed && c.kind !== "when" ? `, the trip at ${timeSays(trip.leave)}` : "";
  const chance = c.chance ? `Probability ${chanceSays(c.chance)}${rare ? ", in the least likely 1% of its kind" : ""}` : notDrawn(c);
  const says = `${c.title}: ${c.took}${c.now ? `, which a later step changed to ${c.now.says}` : ""}. ${whoseSays(h, c)}${when}. ${chance}${isSure(c) ? ", no real alternative" : ""}`;
  return html`<button class=${`hh-ch${isSure(c) ? " hh-sure" : ""}`} title=${says} aria-label=${says} onClick=${() => open({ choice: c.id })}><${Icon} is=${kindIcon(c)} />
    <span class="hh-took"><b>${c.took}</b> <span class="mut">${c.now ? `then ${c.now.says}, ` : ""}${lower(c.title)}</span></span>${who && c.who.length ? html`<${Whose} who=${c.who} />` : null}
    ${c.chance ? html`<span class="hh-meter"><i style=${{ width: `${Math.max(2, c.chance * 100)}%` }}></i></span>` : null}
    <span class="hh-chance">${rare ? html`<i class="hh-rare"></i>` : null}${c.chance ? chanceSays(c.chance) : html`<span class="mut">not drawn</span>`}</span></button>`;
}

// the trips as a list, in a run that does not say when they are made
function Trips({ h, trips, open }) {
  if (!trips.length) return null;
  const line = (x) => html`<button class="hh-ch hh-trips" key=${x.id} disabled=${!x.why.how} onClick=${() => open({ choice: x.why.how })}><${Icon} is=${iconOf(x.mode && x.mode.look)} />
    <span class="hh-took"><b>${goesHome(h, x) ? "Home" : h.place(x.to)}</b> <span class="mut">${[goesHome(h, x) ? "" : lower(x.for), x.mode && lower(x.mode.says)].filter(Boolean).join(", ")}</span></span>
    <${Whose} who=${x.who} /></button>`;
  return html`<section><h2>The trips</h2>${trips.map(line)}</section>`;
}
