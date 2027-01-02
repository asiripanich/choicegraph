// The model system on one page: a card for each stage in the order it runs, read down the columns like a newspaper, with
// every step by name. The square before a step has the colour of the table it writes. Pick a step and the steps that feed
// it and that it feeds are lit, with a wire from each; pick a table and the steps that write and read it are.
//
// The page of `choicegraph graph -o page.html` and the Run screen of `choicegraph ui` both draw with this file.
//   const graph = drawGraph(root, data, { picked, onPick, open, opens, marks, parts });
//     data    draw_graph.as_dict() of a SystemGraph: its nodes, edges, depends and loops
//     picked  the id of the step or table that is picked, or null; onPick(id) is told when that changes
//     open    open(id) opens a step to edit it (the panel has no button for it without this)
//     opens   opens(id): whether this step has that button; every one has without it
//     marks   {step id: words}: steps with something wrong
//     parts   the page's own elements in the drawing: bar (above it), end (of the line with the search box), under (the line about the loop), home (the panel while
//             nothing is picked), says (in the panel of a step), foot (below it)
//   graph.pick(id), graph.update(data, marks), graph.stop()
//   graph.run(times)  what a run says of its steps, each on its row: Map of step id -> {is, text, share, title}; is: wait,
//             now, part (some of its blocks are done), done, old (of the pass before), failed, stopped, never, again (a pass
//             runs it again); share: how long the bar behind the name is, of 1
//   graph.see(id)     bring a step into view

const COLOURS = 7;  // tables with a colour of their own; the others share a grey one
const INTO = new Set(["chooser", "alternatives", "uses", "reads", "skims"]);  // table to step
const OUT = new Set(["writes", "publishes"]);  // step to table

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const words = (name) => name.replace(/_/g, " ");
const nice = (name) => { const t = words(name); return t[0].toUpperCase() + t.slice(1); };
const some = (list, most) => list.slice(0, most).join(", ") + (list.length > most ? ` and ${list.length - most} more` : "");
// "tours rows" is what a step that makes tours writes
const said = (column) => column.replace(/^(\S+) rows$/, "new $1").replace(/^[^.\s]+\./, "");

function el(tag, props = {}, ...inside) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k in e && k !== "list") e[k] = v;
    else e.setAttribute(k, v);
  }
  e.append(...inside);
  return e;
}
function wire(props) {
  const e = document.createElementNS("http://www.w3.org/2000/svg", "path");
  for (const [k, v] of Object.entries(props)) e.setAttribute(k, v);
  return e;
}

/** What the drawing needs of the data: the steps in run order, their stages, and the tables with a colour. */
export function read(data) {
  const nodes = new Map(data.nodes.map((n) => [n.id, n]));
  const steps = data.nodes.filter((n) => n.order).sort((a, b) => a.position - b.position);
  const row = new Map(steps.map((s, i) => [s.id, i]));
  const stages = [];
  steps.forEach((s, i) => {
    const last = stages[stages.length - 1];
    const run = i < data.planned, name = s.stage || s.package;
    if (last && last.name === name && last.package === s.package && last.run === run) last.steps.push(s);
    else stages.push({ name, package: s.package, run, steps: [s] });
  });
  // what each step reads and writes: table id -> true when it writes it
  const touches = new Map(steps.map((s) => [s.id, new Map()]));
  const touch = (step, table, writes) => touches.get(step).set(table, writes || touches.get(step).get(table) || false);
  const named = new Map(data.nodes.filter((n) => !n.order).map((n) => [n.label, n.id]));
  const chooses = new Set();
  for (const e of data.edges) {
    if (!INTO.has(e.kind) && !OUT.has(e.kind)) continue;
    const [step, table] = row.has(e.src) ? [e.src, e.dst] : [e.dst, e.src];
    if (!row.has(step) || row.has(table)) continue;
    touch(step, table, OUT.has(e.kind));
    if (e.kind === "chooser") chooses.add(table);
  }
  for (const s of steps) for (const w of s.writes) {  // columns that no edge draws
    const table = named.get(w.split(/[. ]/)[0]);
    if (table) touch(s.id, table, true);
  }
  const count = new Map();
  const live = new Set(chooses);  // the tables that the run changes or that choose; the others are only looked up
  for (const t of touches.values()) for (const [table, writes] of t) {
    count.set(table, (count.get(table) || 0) + 1);
    if (writes) live.add(table);
  }
  const known = (t) => chooses.has(t) || nodes.get(t).kind === "skims";  // before the tables that steps only pass to each other
  const own = new Set([...live].sort((a, b) => known(b) - known(a) || count.get(b) - count.get(a)).slice(0, COLOURS));
  const tables = data.nodes.filter((n) => own.has(n.id)).sort((a, b) => (b.kind === "skims") - (a.kind === "skims")).map((n) => n.id);
  // a step has the colour of the last of these that it writes: tours for one that writes persons too
  const main = new Map(steps.map((s) => [s.id, tables.filter((t) => touches.get(s.id).get(t)).pop()]));
  const from = new Map(steps.map((s) => [s.id, []])), to = new Map(steps.map((s) => [s.id, []]));
  for (const d of data.depends) if (row.has(d.src) && row.has(d.dst)) { from.get(d.dst).push(d); to.get(d.src).push(d); }
  const inOrder = (key) => (a, b) => row.get(a[key]) - row.get(b[key]);
  for (const l of from.values()) l.sort(inOrder("src"));
  for (const l of to.values()) l.sort(inOrder("dst"));
  return { data, nodes, steps, row, stages, touches, tables, main, from, to };
}

/** Every step that `id` is linked to through others within one pass: what it needs (from), or what it reaches (to). */
function reach(m, links, end, id) {
  const seen = new Set([id]), next = [id];
  while (next.length) for (const d of links.get(next.pop())) if (!d.feedback && !seen.has(d[end])) { seen.add(d[end]); next.push(d[end]); }
  seen.delete(id);
  return seen;
}

/** How each step stands to what is picked: "picked", "in" (feeds it), "out" (it feeds), "far-in" and "far-out" (through
 *  other steps, when far), "off", or "" when nothing is picked. */
function standing(m, picked, far) {
  const stands = new Map(m.steps.map((s) => [s.id, picked ? "off" : ""]));
  if (!picked) return stands;
  if (!m.row.has(picked)) {
    for (const [id, tables] of m.touches) if (tables.has(picked)) stands.set(id, tables.get(picked) ? "in" : "out");
    return stands;
  }
  if (far) {
    for (const id of reach(m, m.to, "dst", picked)) stands.set(id, "far-out");
    for (const id of reach(m, m.from, "src", picked)) stands.set(id, "far-in");
  }
  for (const d of m.to.get(picked)) stands.set(d.dst, "out");
  for (const d of m.from.get(picked)) stands.set(d.src, "in");
  return stands.set(picked, "picked");
}

export function drawGraph(root, data, { picked = null, onPick = () => {}, open = null, opens = () => true, marks = {}, parts = {} } = {}) {
  let m = read(data), drawn = JSON.stringify([data, marks]);
  let far = false, full = false;
  const names = el("datalist", { id: "g-names" });
  const find = el("input", { type: "search", className: "g-find", placeholder: "Find a step or table", ariaLabel: "Find a step or table", list: "g-names", spellcheck: false });
  const none = el("span", { className: "g-none", role: "status" });
  const reaches = [["Direct", false], ["All the way", true]].map(([name, on]) => el("button", { ariaPressed: on === far, onclick: () => { far = on; for (const b of reaches) b.ariaPressed = b.textContent === name; light(); } }, name));
  const key = el("div", { className: "g-key", role: "group", ariaLabel: "Tables" });
  const draw = el("div", { className: "g-draw" });
  const wide = el("div");  // as wide as there is room for the cards, and of no height
  const panel = el("div", { className: "g-panel", role: "region", ariaLabel: "What is picked" });
  root.classList.add("graph");
  root.replaceChildren(
    ...(parts.bar ? [parts.bar] : []),
    el("div", { className: "g-bar" }, find, names, none, el("div", { className: "g-far", role: "group", ariaLabel: "How far to follow" }, ...reaches), key, ...(parts.end ? [parts.end] : [])),
    el("div", { className: "g-body" }, draw, panel),
    ...(parts.foot ? [parts.foot] : []));
  let ran = null;  // what the run that is shown says of each step

  // ---------------------------------------------------------------- the drawing
  const colour = (table) => table ? `var(--g-table-${m.tables.indexOf(table) + 1})` : "var(--g-others)";
  const square = (table) => { const i = el("i"); i.style.background = colour(table); return i; };
  let page = null, rows = new Map(), narrow = false;

  /** Where a stage stands to the loops of the run. */
  function when(stage) {
    if (!stage.run) return ["not in the run"];
    const loops = m.data.loops, i = m.row.get(stage.steps[0].id);
    const loop = loops.find((l) => l.first <= i && i <= l.last);
    if (loop) return ["↻", `Runs again in each pass of the loop ${words(loop.name)}`];
    if (loops.length && loops.every((l) => i < l.first)) return ["once, first"];
    return loops.length && loops.every((l) => i > l.last) ? ["after the loop"] : [""];
  }
  /** What a loop repeats, and what its next pass reads from the one before. */
  function about(loop) {
    const inside = m.steps.slice(loop.first, loop.last + 1), ids = new Set(inside.map((s) => s.id));
    const carried = new Set(m.data.depends.filter((d) => d.feedback && ids.has(d.src) && ids.has(d.dst)).flatMap((d) => d.columns.map((c) => words(c.split(/[. ]/)[0]))));
    const passes = loop.max_iterations === 1 ? "1 pass" : `${loop.max_iterations} passes`;
    return el("p", { className: "g-loop" }, `↻ Loop ${words(loop.name)}: ${words(inside[0].label)} to ${words(inside[inside.length - 1].label)}, at most ${passes}.`
      + (carried.size ? ` The next pass reads ${some([...carried], 4)} from this one.` : ""));
  }
  /** On a phone, and beside the times of a run, the name of the stage isn't said again: "frequency" under "Joint tours". But
   *  a name that another step has is said in full: "transit assign" beside "assign". */
  function called(step, stage) {
    const name = words(step.label), first = `${words(stage.name).replace(/s$/, "")} `, short = name.slice(first.length);
    if (!(narrow || ran) || !name.startsWith(first) || name === `${first}choice`) return name;
    return m.steps.some((s) => s !== step && words(s.label) === short) ? name : short;
  }

  /** The cards, for new data or another width; light() does the rest. */
  function build() {
    const focused = draw.contains(document.activeElement) && document.activeElement.dataset.id;
    rows = new Map();
    page = el("div", { className: "g-cards" }, ...m.stages.map((stage) => {
      const [at, why = ""] = when(stage);
      return el("section", { className: `g-card${stage.steps.length > 14 ? " g-long" : ""}` }, el("h3", {}, nice(stage.name), el("span", { title: why }, at)), ...stage.steps.map((s) => {
        const wrong = marks[s.id];
        const row = el("button", { className: "g-row", title: s.detail[0] || s.label, ariaLabel: [words(s.label), s.detail[0], wrong && "does not fit"].filter(Boolean).join(", ") }, square(m.main.get(s.id)), el("span", {}, called(s, stage)));
        if (wrong) row.append(el("b", { className: "g-wrong", title: wrong }, "!"));
        if (ran) row.append(el("span", { className: "g-time" }));
        row.dataset.id = s.id;
        rows.set(s.id, row);
        return row;
      }));
    }));
    key.replaceChildren(...m.tables.map((t) => {
      const on = el("button", {}, square(t), words(m.nodes.get(t).label));
      on.dataset.id = t;
      return on;
    }), ...(m.steps.some((s) => !m.main.get(s.id)) ? [el("span", {}, square(), "other")] : []));
    draw.replaceChildren(wide, ...m.data.loops.map(about), ...(parts.under ? [parts.under] : []), page);
    if (ran) tell();
    light();
    if (focused) rows.get(focused)?.focus({ preventScroll: true });
  }

  /** What the run says of each step: at the end of its row, and as a bar behind its name. */
  function tell() {
    for (const [id, row] of rows) {
      const { is = "", text = "", share = 0, title = "" } = ran.get(id) || {}, time = row.lastChild;
      if ((row.dataset.run || "") !== is) row.dataset.run = is;
      if (time.textContent !== text) time.textContent = text;
      row.ariaDescription = title;
      time.title = title;
      row.style.setProperty("--g-share", `${share > 0.03 ? Math.round(1000 * Math.min(share, 1)) / 10 : 0}%`);
    }
  }

  /** Show what is picked: how each step stands to it, and the wires of a step. */
  function light() {
    const first = rows.has(picked) ? picked : m.steps[0]?.id;  // the one that Tab goes to; the arrow keys go on from there
    for (const [id, stand] of standing(m, picked, far)) {
      const row = rows.get(id);
      row.className = `g-row${stand && ` g-${stand}`}`;
      row.ariaPressed = id === picked;
      row.tabIndex = id === first ? 0 : -1;
    }
    for (const on of key.querySelectorAll("button")) on.ariaPressed = on.dataset.id === picked;
    lay();
  }

  /** The columns, as many as there is room for, and the wires between them. */
  function lay() {
    page.querySelector("svg")?.remove();
    const width = draw.clientWidth;
    if (!width) return;
    const columns = Math.min(Math.max(m.stages.length, Math.ceil(m.steps.length / 12)), width > 1400 ? 5 : width > 960 ? 4 : width > 640 ? 3 : 2);
    page.style.columnCount = columns;
    page.style.maxWidth = `${columns * 400}px`;
    if (!m.row.has(picked)) return;
    const at = page.getBoundingClientRect(), room = narrow ? 9 : 24;
    const box = (e) => { const r = e.getBoundingClientRect(); return { left: r.left - at.left, right: r.right - at.left, y: r.top + r.height / 2 - at.top }; };
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("aria-hidden", "true");
    const link = (d, cls) => {
      const a = box(rows.get(d.src)), b = box(rows.get(d.dst));
      let path;
      if (Math.abs(a.left - b.left) < 9) {  // in one column: around its side, left for what feeds and right for what is fed
        const feeds = d.dst === picked, x = feeds ? a.left - 6 : a.right + 6;
        const out = x + (feeds ? -1 : 1) * Math.min(room, 8 + Math.abs(a.y - b.y) / 7) * 1.25;
        path = `M${x},${a.y}C${out},${a.y} ${out},${b.y} ${x},${b.y}`;
      } else {
        const [from, to] = a.left > b.right ? [a.left - 6, b.right + 6] : [a.right + 6, b.left - 6], half = (from + to) / 2;
        path = `M${from},${a.y}C${half},${a.y} ${half},${b.y} ${to},${b.y}`;
      }
      svg.append(wire({ d: path, class: `g-wire g-${cls}${d.feedback ? " g-back" : ""}`, "stroke-width": 1.3 + Math.min(3, d.columns.length / 4) }));
    };
    for (const d of m.from.get(picked)) link(d, "in");
    for (const d of m.to.get(picked)) link(d, "out");
    // a wire shows between the columns and under a short one, not in the gaps between the cards that it passes behind
    const ends = new Map();  // where each column's last card ends
    for (const card of page.querySelectorAll(".g-card")) for (const r of card.getClientRects()) {
      const left = Math.round(r.left - at.left), end = ends.get(left);
      ends.set(left, { left, right: r.right - at.left, y: Math.max(end?.y ?? 0, r.bottom - at.top) });
    }
    for (const c of ends.values()) svg.append(wire({ d: `M${c.left},0H${c.right}V${c.y}H${c.left}Z`, class: "g-behind" }));
    page.prepend(svg);
  }

  // ---------------------------------------------------------------- the panel
  const link = (id, name) => el("button", { className: "g-link", onclick: () => pick(id, true) }, name);
  function list(title, cls, rows) {
    const items = rows.map(([id, note]) => el("li", {}, link(id, words(m.nodes.get(id).label)), el("span", {}, note)));
    return [el("h4", { className: cls }, `${title} (${rows.length})`), items.length ? el("ul", {}, ...items) : el("p", {}, "Nothing")];
  }
  const facts = (title, lines) => lines.length ? [el("h4", {}, title), ...lines.map((d) => el("p", {}, d))] : [];
  function show() {
    const n = picked && m.nodes.get(picked);
    const close = el("button", { className: "g-close", ariaLabel: "Close", onclick: () => pick(null) }, "×");
    panel.classList.toggle("g-empty", !n);
    panel.classList.toggle("g-full", full);
    const more = el("button", { className: "g-more", ariaExpanded: full, onclick: () => { full = !full; show(); } }, full ? "Less" : "Details");  // on a phone
    if (!n) {
      if (parts.home) {  // one that is there stays in the page: put back, it would lose the keyboard, and a click that is on its way
        if (panel.firstChild !== parts.home) panel.replaceChildren(parts.home);
        return;
      }
      const feet = [`${plural(m.steps.length, "step")} in ${plural(m.stages.length, "stage")}.`, "Read down the columns: that is the order the steps run in. The colour before a step is the table that it writes.", "Pick a step to see what feeds it and what it feeds, or a table above to see who writes and reads it."];
      panel.replaceChildren(el("h3", {}, "The model"), ...feet.map((t) => el("p", {}, t)));
      return;
    }
    if (!m.row.has(picked)) {
      const by = (writes) => m.steps.filter((s) => m.touches.get(s.id).get(picked) === writes).map((s) => [s.id, some(s.writes.filter((w) => writes && w.split(/[. ]/)[0] === n.label).map(said), 6)]);
      const wrote = by(true), read = by(false);
      const counts = el("p", {}, el("b", { className: "g-in" }, `${plural(wrote.length, "step")} write${wrote.length === 1 ? "s" : ""} it`), ", ", el("b", { className: "g-out" }, `${read.length} only read${read.length === 1 ? "s" : ""} it`), ".");
      panel.replaceChildren(close, el("h3", {}, n.label), counts, more, el("div", { className: "g-rest" }, ...list("Written by", "g-in", wrote), ...list("Only read by", "g-out", read), ...facts("Columns", n.detail)));
      return;
    }
    const note = (d) => some(d.columns.map(said), 6) + (d.feedback ? " (from the pass before)" : "");
    const tables = [...m.touches.get(picked).keys()].map((t) => m.nodes.get(t));
    const feeds = m.from.get(picked), fed = m.to.get(picked), later = reach(m, m.to, "dst", picked).size;
    const again = m.data.loops.some((l) => l.first <= m.row.get(picked) && m.row.get(picked) <= l.last);
    panel.replaceChildren(
      close, el("h3", {}, n.label),
      el("p", {}, el("b", { className: "g-in" }, `${feeds.length} feed${feeds.length === 1 ? "s" : ""} it`), ", ", el("b", { className: "g-out" }, `it feeds ${fed.length}`), `. A change here reaches ${plural(later, "later step")}${again ? ", then the next pass" : ""}.`),
      ...(open && opens(picked) ? [el("button", { className: "g-open", onclick: () => open(picked) }, "Open the step")] : []),
      ...(marks[picked] ? [el("p", { className: "g-bad" }, marks[picked])] : []),
      ...(parts.says ? [parts.says] : []),
      more,
      el("div", { className: "g-rest" },
        ...n.detail.slice(0, 1).map((d) => el("p", {}, d)),
        el("h4", {}, "Writes"), el("p", {}, n.writes.join(", ") || "Only the choice log"),
        ...list("Feeds it", "g-in", feeds.map((d) => [d.src, note(d)])),
        ...list("It feeds", "g-out", fed.map((d) => [d.dst, note(d)])),
        ...(tables.length ? [el("h4", {}, "Tables"), el("p", {}, ...tables.flatMap((t, i) => [i ? ", " : "", link(t.id, t.label)]))] : []),
        ...facts("More", n.detail.slice(1))),
    );
    panel.scrollTop = 0;
  }

  // ---------------------------------------------------------------- what the reader does
  /** seen: bring the step into view, for a pick that was made elsewhere. */
  function pick(id, seen = false, tell = true) {
    picked = id && m.nodes.has(id) ? id : null;
    full = false;
    show();  // first, because on a phone it takes room from the drawing
    light();
    if (seen && picked) {  // the drawing scrolls, not the page around it
      const row = rows.get(picked);
      draw.scrollTop = row ? draw.scrollTop + row.getBoundingClientRect().top - draw.getBoundingClientRect().top - draw.clientHeight / 2 : 0;
    }
    if (tell) onPick(picked);
  }
  for (const part of [draw, key]) part.addEventListener("click", (e) => {
    const on = e.target.closest("[data-id]");
    if (on) pick(on.dataset.id === picked ? null : on.dataset.id);
  });
  draw.addEventListener("keydown", (e) => {
    const on = e.target.closest(".g-row"), next = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (!on || !next) return;
    e.preventDefault();
    const s = m.steps[m.row.get(on.dataset.id) + next];
    if (s) { rows.get(s.id).focus({ preventScroll: true }); rows.get(s.id).scrollIntoView({ block: "nearest" }); }
  });
  root.addEventListener("keydown", (e) => { if (e.key === "Escape" && picked && e.target !== find) pick(null); });
  let sought = false;  // whether the text in the box was looked for
  function search() {
    sought = true;
    const asked = find.value.trim().toLowerCase().replace(/ /g, "_");
    none.textContent = "";
    if (!asked) return;
    const all = [...m.steps, ...m.data.nodes.filter((n) => !n.order)];
    const found = all.find((n) => n.label.toLowerCase() === asked) || all.find((n) => n.label.toLowerCase().includes(asked));
    if (found) pick(found.id, true);
    else none.textContent = "No step or table has that name";
  }
  // Enter searches, also for the same name again, and so does a suggestion that is picked. In Safari the list of suggestions
  // takes Enter, and the change comes only as the box is left: searching then would redraw the panel under the click that left it.
  find.addEventListener("input", () => { sought = false; });
  find.addEventListener("change", () => { if (!sought) search(); });
  find.addEventListener("keydown", (e) => { if (e.key === "Enter") setTimeout(search); });  // after the key, which may pick a suggestion

  function fill() {
    names.replaceChildren(...[...new Set(m.data.nodes.map((n) => n.label))].map((label) => el("option", { value: label })));
  }
  /** The width decides the columns, and whether the names are the short ones. */
  function size() {
    const now = draw.clientWidth <= 640;
    if (now !== narrow || !page) { narrow = now; build(); }
    else lay();
  }
  // In the next frame: drawing here can change the size again, which browsers report as an error. They do so too when a height changes twice
  // in a frame, so only the width is watched.
  const sized = new ResizeObserver(() => requestAnimationFrame(() => { if (draw.isConnected) size(); }));
  fill();
  size();
  pick(picked, true, false);
  sized.observe(wide);
  document.fonts?.ready.then(lay);  // the page's own font moves the steps
  return {
    find: (text) => { find.value = text; search(); },
    pick: (id) => { if (id !== picked) pick(id, true, false); },
    run: (times) => { const begins = !ran; ran = times; if (begins) build(); else tell(); },
    see: (id) => {
      const row = rows.get(id);
      if (!row) return;
      const at = row.getBoundingClientRect(), room = draw.getBoundingClientRect();
      if (at.top < room.top + 60 || at.bottom > room.bottom - 30) draw.scrollBy({ top: at.top - room.top - room.height / 2, behavior: "smooth" });
    },
    update: (fresh, wrong = {}) => {
      const now = JSON.stringify([fresh, wrong]);
      if (now === drawn) return;  // most edits change nothing here, and what is drawn again loses a click that is on its way
      drawn = now; m = read(fresh); marks = wrong; fill(); build(); pick(picked, false, false);
    },
    stop: () => sized.disconnect(),
  };
}
