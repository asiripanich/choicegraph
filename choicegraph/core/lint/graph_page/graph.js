// The model system as lines: a line for each table, a row for each step in the order it runs, and a stop on the lines
// that the step writes or reads. Pick a step and the steps that feed it and that it feeds are lit.
//
// The page of `choicegraph graph -o page.html` and the Graph screen of `choicegraph ui` both draw with this file.
//   const graph = drawGraph(root, data, { picked, onPick, open, marks });
//     data    render.as_dict() of a SystemGraph: its nodes, edges, depends and loops
//     picked  the id of the step or table that is picked, or null; onPick(id) is told when that changes
//     open    open(id) opens a step to edit it (the panel has no button for it without this)
//     marks   {step id: words}: steps with something wrong
//   graph.pick(id), graph.update(data, marks), graph.stop()

const LINES = 7;  // tables with a line of their own, as many as there are colours; the others share a grey one
const OTHERS = "others";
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
function mark(tag, props, text) {  // an element of the drawing
  const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(props)) e.setAttribute(k, v);
  if (text !== undefined) e.textContent = text;
  return e;
}

/** What the drawing needs of the data: the steps in run order, their stages, and the tables with a line. */
export function read(data) {
  const nodes = new Map(data.nodes.map((n) => [n.id, n]));
  const steps = data.nodes.filter((n) => n.order).sort((a, b) => a.position - b.position);
  const row = new Map(steps.map((s, i) => [s.id, i]));
  const stages = [];
  steps.forEach((s, i) => {
    const last = stages[stages.length - 1];
    const run = i < data.planned;
    if (last && last.name === s.stage && last.package === s.package && last.run === run) last.steps.push(s);
    else stages.push({ name: s.stage || s.package, package: s.package, run, steps: [s] });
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
  const own = new Set([...live].sort((a, b) => count.get(b) - count.get(a)).slice(0, LINES));
  const lines = data.nodes.filter((n) => own.has(n.id)).sort((a, b) => (b.kind === "skims") - (a.kind === "skims")).map((n) => n.id);
  if ([...count.keys()].some((t) => !own.has(t))) lines.push(OTHERS);
  const lineOf = (table) => own.has(table) ? table : OTHERS;
  const from = new Map(steps.map((s) => [s.id, []])), to = new Map(steps.map((s) => [s.id, []]));
  for (const d of data.depends) if (row.has(d.src) && row.has(d.dst)) { from.get(d.dst).push(d); to.get(d.src).push(d); }
  const inOrder = (key) => (a, b) => row.get(a[key]) - row.get(b[key]);
  for (const l of from.values()) l.sort(inOrder("src"));
  for (const l of to.values()) l.sort(inOrder("dst"));
  return { data, nodes, steps, row, stages, touches, lines, lineOf, from, to };
}

/** How a step stands to what is picked: "picked", "in" (feeds it), "out" (it feeds), "off", or "" when nothing is picked. */
export function standing(m, picked, id) {
  if (!picked) return "";
  if (id === picked) return "picked";
  if (!m.row.has(picked)) return m.touches.get(id).has(picked) ? m.touches.get(id).get(picked) ? "in" : "out" : "off";
  if (m.from.get(picked).some((d) => d.src === id)) return "in";
  return m.to.get(picked).some((d) => d.dst === id) ? "out" : "off";
}

export function drawGraph(root, data, { picked = null, onPick = () => {}, open = null, marks = {} } = {}) {
  let m = read(data);
  const names = el("datalist", { id: "g-names" });
  const find = el("input", { type: "search", className: "g-find", placeholder: "Find a step or table", ariaLabel: "Find a step or table", list: "g-names", spellcheck: false });
  const none = el("span", { className: "g-none", role: "status" });
  const key = el("span", { className: "g-key" }, el("i", { className: "g-ring" }), "writes the table ", el("i", { className: "g-dot" }), "reads it");
  const draw = el("div", { className: "g-draw" });
  const panel = el("div", { className: "g-panel", role: "region", ariaLabel: "What is picked" });
  root.classList.add("graph");
  root.replaceChildren(el("div", { className: "g-bar" }, find, names, none, key), el("div", { className: "g-body" }, draw, panel));

  // ---------------------------------------------------------------- the drawing
  const pen = document.createElement("canvas").getContext("2d");
  /** A name cut in its middle to fit, so that names with one beginning stay apart. */
  function fit(text, width, size, bold) {
    pen.font = `${bold ? 600 : 400} ${size}px ${getComputedStyle(root).fontFamily}`;
    if (pen.measureText(text).width <= width) return text;
    for (let n = text.length - 1; n > 4; n--) {
      const t = `${text.slice(0, Math.ceil(n * 0.55)).trim()}…${text.slice(-Math.floor(n * 0.45)).trim()}`;
      if (pen.measureText(t).width <= width) return t;
    }
    return "";
  }

  function paint() {
    const { paddingLeft, paddingRight } = getComputedStyle(draw);
    const width = draw.clientWidth - parseFloat(paddingLeft) - parseFloat(paddingRight);
    if (width <= 0) return;
    const wide = width > 640;
    const gap = wide ? 34 : 21, rowHeight = 28, left = wide ? 58 : 30;
    const x = new Map(m.lines.map((t, k) => [t, left + k * gap]));
    const end = left + (m.lines.length - 1) * gap;
    const text = end + (wide ? 34 : 20);
    const y = new Map(), titles = [];
    let at = 6;
    for (const g of m.stages) {
      titles.push([at + 18, g]);
      at += 28;
      for (const s of g.steps) { y.set(s.id, at + rowHeight / 2); at += rowHeight; }
      at += 8;
    }
    const stands = new Map(m.steps.map((s) => [s.id, standing(m, picked, s.id)]));
    const colour = (t) => t === OTHERS ? "var(--g-others)" : `var(--g-line-${m.lines.indexOf(t) + 1})`;
    const pickedLines = new Set(!picked ? m.lines : m.row.has(picked) ? [...m.touches.get(picked).keys()].map(m.lineOf) : [m.lineOf(picked)]);

    // the names of the tables stay in sight above the rows
    const head = mark("svg", { class: "g-head", width, height: 84, role: "group", "aria-label": "Tables" });
    for (const t of m.lines) {
      const name = t === OTHERS ? "other tables" : words(m.nodes.get(t).label);
      const on = mark("text", { transform: `translate(${x.get(t) + 4},78) rotate(-45)`, class: `g-table${t === picked ? " g-on" : ""}${t === OTHERS ? "" : " g-pick"}` }, fit(name, 104, 13, true));
      if (t !== OTHERS) Object.assign(on.dataset, { id: t });
      on.append(mark("title", {}, name));
      head.append(on);
    }

    const svg = mark("svg", { width, height: at + 4, role: "group", "aria-label": "Steps in the order they run" });
    for (const t of m.lines) {
      const rows = m.steps.filter((s) => [...m.touches.get(s.id).keys()].some((n) => m.lineOf(n) === t)).map((s) => y.get(s.id));
      if (rows[0] > 30) svg.append(mark("path", { d: `M${x.get(t)},0V${rows[0]}`, class: "g-before" }));
      svg.append(mark("path", { d: `M${x.get(t)},${rows[0]}V${rows[rows.length - 1] + 0.01}`, class: "g-line", stroke: colour(t), "stroke-width": wide ? 6 : 5, opacity: pickedLines.has(t) ? 1 : 0.22 }));
    }
    for (const loop of m.data.loops) svg.append(...loopMark(loop, y, left, wide, colour));
    for (const [ty, g] of titles) {
      svg.append(mark("text", { x: text, y: ty, class: "g-stage" }, fit(nice(g.name) + (g.run ? "" : " (not in the run)"), width - text - 8, 13, true)));
    }
    const nameWidth = wide ? 250 : width - text - 8;
    for (const s of m.steps) {
      const stand = stands.get(s.id), sy = y.get(s.id);
      const row = mark("g", { class: `g-row ${stand && `g-${stand}`}`, "data-id": s.id, role: "button", tabindex: s.id === picked || !m.row.has(picked) && s === m.steps[0] ? 0 : -1, "aria-pressed": s.id === picked, "aria-label": [words(s.label), s.detail[0], marks[s.id] && "does not fit"].filter(Boolean).join(", ") });
      row.append(mark("title", {}, s.detail[0] || s.label));
      row.append(mark("rect", { x: 0, y: sy - rowHeight / 2, width, height: rowHeight, class: "g-hit" }), mark("rect", { x: text - 8, y: sy - 12, width: width - text + 4, height: 24, rx: 6, class: "g-back" }));
      const stops = new Map();
      for (const [t, writes] of m.touches.get(s.id)) stops.set(m.lineOf(t), writes || stops.get(m.lineOf(t)) || false);
      if (stops.size) row.append(mark("path", { d: `M${Math.min(...[...stops.keys()].map((t) => x.get(t)))},${sy}H${text - 10}`, class: "g-wire" }));
      for (const [t, writes] of stops) {
        row.append(mark("circle", writes ? { cx: x.get(t), cy: sy, r: wide ? 7.5 : 6.5, class: "g-writes" } : { cx: x.get(t), cy: sy, r: wide ? 3.6 : 3, class: "g-reads", stroke: colour(t) }));
      }
      const wrong = marks[s.id];
      row.append(mark("text", { x: text, y: sy + 4.5, class: "g-name" }, fit(words(s.label), nameWidth - (wrong ? 20 : 0), 14, true)));
      if (wrong) {
        const bang = mark("text", { x: text + nameWidth - 8, y: sy + 4.5, class: "g-wrong" }, "!");
        bang.append(mark("title", {}, wrong));
        row.append(bang);
      }
      if (wide) row.append(mark("text", { x: text + 266, y: sy + 4.5, class: "g-columns" }, fit(s.writes.map(said).join(", "), width - text - 280, 12.5)));
      svg.append(row);
    }
    const focused = draw.contains(document.activeElement) && document.activeElement.dataset.id;
    draw.replaceChildren(head, svg);
    if (focused) rowOf(focused)?.focus({ preventScroll: true });
  }

  /** The way back from the last step of a loop to its first, in the colour of the table it carries when it is one. */
  function loopMark(loop, y, left, wide, colour) {
    const inside = m.steps.slice(loop.first, loop.last + 1);
    const top = y.get(inside[0].id), foot = y.get(inside[inside.length - 1].id);
    const ids = new Set(inside.map((s) => s.id));
    const carried = new Set(m.data.depends.filter((d) => d.feedback && ids.has(d.src) && ids.has(d.dst)).flatMap((d) => d.columns.map((c) => c.split(/[. ]/)[0])));
    const line = carried.size === 1 ? m.lines.find((t) => t !== OTHERS && carried.has(m.nodes.get(t).label)) : null;
    const lx = wide ? 26 : 10, to = left - 10;
    const about = `Loop ${words(loop.name)}, at most ${plural(loop.max_iterations, "pass").replace("passs", "passes")}`;
    const way = mark("path", { d: `M${to},${foot}H${lx + 8}Q${lx},${foot} ${lx},${foot - 8}V${top + 8}Q${lx},${top} ${lx + 8},${top}H${to}M${to - 5},${top - 5}l6,5l-6,5`, class: "g-loop", stroke: line ? colour(line) : "var(--g-quiet)" });
    way.append(mark("title", {}, `${about}. The next pass reads ${some([...carried].map(words), 4) || "nothing"} from this one.`));
    if (foot - top < 200 || !wide) return [way];
    return [way, mark("text", { transform: `translate(${lx - 7},${(top + foot) / 2}) rotate(-90)`, class: "g-said" }, about)];
  }

  // ---------------------------------------------------------------- the panel
  const link = (id, name) => el("button", { className: "g-link", onclick: () => pick(id, true) }, name);
  function list(title, cls, rows) {
    const items = rows.map(([id, note]) => el("li", {}, link(id, words(m.nodes.get(id).label)), el("span", {}, note)));
    return [el("h4", { className: cls }, `${title} (${rows.length})`), items.length ? el("ul", {}, ...items) : el("p", {}, "Nothing")];
  }
  function show() {
    const n = picked && m.nodes.get(picked);
    const close = el("button", { className: "g-close", ariaLabel: "Close", onclick: () => pick(null) }, "×");
    panel.classList.toggle("g-empty", !n);
    if (!n) {
      const feet = [`${plural(m.steps.length, "step")} in ${plural(m.stages.length, "stage")}.`, "Each coloured line is a table. A step sits on the lines of the tables that it writes or reads.", "Pick a step to see what feeds it and what it feeds, or a table's name to see who writes and reads it."];
      panel.replaceChildren(el("h3", {}, "The model"), ...feet.map((t) => el("p", {}, t)));
      return;
    }
    if (!m.row.has(picked)) {
      const by = (writes) => m.steps.filter((s) => m.touches.get(s.id).get(picked) === writes).map((s) => [s.id, some(s.writes.filter((w) => writes && w.split(/[. ]/)[0] === n.label).map(said), 6)]);
      panel.replaceChildren(close, el("h3", {}, n.label), ...n.detail.map((d) => el("p", {}, d)), ...list("Written by", "g-in", by(true)), ...list("Read by", "g-out", by(false)));
      return;
    }
    const note = (d) => some(d.columns.map(said), 6) + (d.feedback ? " (from the pass before)" : "");
    const tables = [...m.touches.get(picked).keys()].map((t) => m.nodes.get(t));
    panel.replaceChildren(
      close, el("h3", {}, n.label),
      ...(open ? [el("button", { className: "g-open", onclick: () => open(picked) }, "Open the step")] : []),
      ...(marks[picked] ? [el("p", { className: "g-bad" }, marks[picked])] : []),
      ...n.detail.map((d) => el("p", {}, d)),
      el("h4", {}, "Writes"), el("p", {}, n.writes.join(", ") || "Only the choice log"),
      ...list("Feeds it", "g-in", m.from.get(picked).map((d) => [d.src, note(d)])),
      ...list("It feeds", "g-out", m.to.get(picked).map((d) => [d.dst, note(d)])),
      ...(tables.length ? [el("h4", {}, "Tables"), el("p", {}, ...tables.flatMap((t, i) => [i ? ", " : "", link(t.id, t.label)]))] : []),
    );
    panel.scrollTop = 0;
  }

  // ---------------------------------------------------------------- what the reader does
  const rowOf = (id) => [...draw.querySelectorAll(".g-row")].find((r) => r.dataset.id === id);
  /** seen: bring the row into view, for a pick that was made elsewhere. */
  function pick(id, seen = false, tell = true) {
    picked = id && m.nodes.has(id) ? id : null;
    paint();
    show();
    if (seen && picked) {  // the drawing scrolls, not the page around it
      const row = rowOf(picked);
      draw.scrollTop = row ? draw.scrollTop + row.getBoundingClientRect().top - draw.getBoundingClientRect().top - draw.clientHeight / 2 : 0;
    }
    if (tell) onPick(picked);
  }
  draw.addEventListener("click", (e) => {
    const on = e.target.closest("[data-id]");
    if (on) pick(on.dataset.id === picked ? null : on.dataset.id);
  });
  draw.addEventListener("keydown", (e) => {
    const on = e.target.closest(".g-row");
    if (!on) return;
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(on.dataset.id === picked ? null : on.dataset.id); }
    const next = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (next) { e.preventDefault(); const s = m.steps[m.row.get(on.dataset.id) + next]; if (s) { const r = rowOf(s.id); r.focus(); r.scrollIntoView({ block: "nearest" }); } }
  });
  root.addEventListener("keydown", (e) => { if (e.key === "Escape" && picked && e.target !== find) pick(null); });
  function search() {
    const asked = find.value.trim().toLowerCase().replace(/ /g, "_");
    none.textContent = "";
    if (!asked) return;
    const all = [...m.steps, ...m.data.nodes.filter((n) => !n.order)];
    const found = all.find((n) => n.label.toLowerCase() === asked) || all.find((n) => n.label.toLowerCase().includes(asked));
    if (found) pick(found.id, true);
    else none.textContent = "No step or table has that name";
  }
  find.addEventListener("change", search);

  function fill() {
    names.replaceChildren(...[...new Set(m.data.nodes.map((n) => n.label))].map((label) => el("option", { value: label })));
  }
  let width = 0;
  const sized = new ResizeObserver(() => { if (draw.clientWidth !== width) { width = draw.clientWidth; paint(); } });
  fill();
  pick(picked, true, false);
  sized.observe(draw);
  document.fonts?.ready.then(paint);  // names are cut to the width they have in the page's own font
  return {
    find: (text) => { find.value = text; search(); },
    pick: (id) => { if (id !== picked) pick(id, true, false); },
    update: (fresh, wrong = {}) => { m = read(fresh); marks = wrong; fill(); pick(picked, false, false); },
    stop: () => sized.disconnect(),
  };
}
