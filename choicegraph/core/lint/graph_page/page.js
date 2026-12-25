// The interactive graph: stages that open into steps, and what feeds what.
// The data is to_json() of a SystemGraph (graph.py); vis-network only draws, at the places worked out here.
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const data = JSON.parse($("data").textContent);
  const SMALL = 15; // a project of this many steps or fewer opens with its steps showing

  // ---------------------------------------------------------------- the model system
  const nodes = new Map(data.nodes.map((n) => [n.id, n]));
  // run order: the position graph.py worked out from the plan, which interleaves packages inside a loop
  const place = (n) => data.packages.indexOf(n.package);
  const steps = data.nodes
    .filter((n) => n.order)
    .sort((a, b) => (a.position ?? 1e9) - (b.position ?? 1e9) || place(a) - place(b) || a.order - b.order);
  const stages = new Map(); // id -> {id, label, package, steps}, in run order
  const stageOf = new Map(); // step id -> stage id
  for (const s of steps) {
    const id = "stage:" + s.package + ":" + s.stage;
    if (!stages.has(id)) stages.set(id, { id, label: s.stage, package: s.package, steps: [] });
    stages.get(id).steps.push(s);
    stageOf.set(s.id, id);
  }
  const INTO = new Set(["chooser", "alternatives", "uses", "reads", "skims"]); // table -> step
  const OUT = new Set(["writes", "publishes"]); // step -> table
  const touches = []; // {step, table, writes}
  for (const e of data.edges) {
    if (!INTO.has(e.kind) && !OUT.has(e.kind)) continue;
    const [step, table] = stageOf.has(e.src) ? [e.src, e.dst] : [e.dst, e.src];
    if (stageOf.has(step)) touches.push({ step, table, writes: OUT.has(e.kind) });
  }

  // ---------------------------------------------------------------- what is on screen
  const open = new Set(steps.length <= SMALL ? stages.keys() : []);
  let selected = null; // a stage, step or table id
  let view; // what build() worked out, for highlighting
  let across; // left to right, or top to bottom
  let network, boxes, arrows;

  const boxOf = (step) => (open.has(stageOf.get(step)) ? step : stageOf.get(step));
  const isStep = (id) => stageOf.has(id);
  const isTable = (id) => nodes.has(id) && !stageOf.has(id);
  const tablesOf = (id) => ($("tables").checked && id && isStep(id) ? touches.filter((t) => t.step === id) : []);

  /** The visible boxes, the arrows between them with their columns, and each box's level. */
  function build() {
    const ids = [...new Set(steps.map((s) => boxOf(s.id)))];
    const drawn = new Set(ids);
    const merged = new Map();
    for (const d of data.depends) {
      const a = boxOf(d.src), b = boxOf(d.dst);
      if (a === b) continue;
      const key = a + ">" + b + ">" + d.feedback;
      if (!merged.has(key)) merged.set(key, { a, b, feedback: d.feedback, columns: new Set() });
      for (const c of d.columns) merged.get(key).columns.add(c);
    }
    const links = [...merged.values()].filter((l) => drawn.has(l.a) && drawn.has(l.b)); // an arrow to a step nobody draws is dropped
    const next = new Map(ids.map((id) => [id, []]));
    for (const l of links) if (!l.feedback) next.get(l.a).push(l.b);
    const after = new Map(); // every box a box leads to; an arrow may point at a box that runs earlier
    const reach = (id) => {
      if (!after.has(id)) {
        const found = new Set();
        after.set(id, found); // set first, so an arrow that loops back cannot recurse for ever
        for (const b of next.get(id)) {
          found.add(b);
          for (const c of reach(b)) found.add(c);
        }
      }
      return after.get(id);
    };
    for (const id of ids) reach(id);
    for (const l of links) l.implied = !l.feedback && next.get(l.a).some((b) => b !== l.b && after.get(b).has(l.b));
    const level = new Map(ids.map((id) => [id, 0])); // the longest path to a box
    for (const id of ids) for (const b of next.get(id)) level.set(b, Math.max(level.get(b), level.get(id) + 1));
    // the selected step's tables: what it reads one level before it, what it writes one after
    for (const t of tablesOf(selected)) {
      const id = (t.writes ? "out:" : "in:") + t.table;
      if (level.has(id)) continue;
      ids.push(id);
      level.set(id, level.get(selected) + (t.writes ? 1 : -1));
      links.push({ a: t.writes ? selected : id, b: t.writes ? id : selected, table: true, columns: new Set() });
    }
    const first = Math.min(...level.values());
    for (const [id, l] of level) level.set(id, l - first);
    return { ids, links, level, after };
  }

  /** Where each box goes: {id: [along the levels, across them]}, and the bends of long arrows. */
  function layout(shown) {
    const { ids, level } = view;
    const rows = Array.from({ length: Math.max(0, ...level.values()) + 1 }, () => []);
    for (const id of ids) rows[level.get(id)].push(id);
    const near = new Map();
    const join = (a, b) => {
      near.set(a, [...(near.get(a) || []), b]);
      near.set(b, [...(near.get(b) || []), a]);
    };
    const at = new Map(level); // boxes and bends
    const pieces = []; // a long arrow goes through a bend at each level it skips, clear of the boxes there
    for (const link of shown) {
      let from = link.a;
      if (!link.feedback && !link.implied) {
        for (let l = at.get(link.a) + 1; l < at.get(link.b); l++) {
          const bend = "bend:" + pieces.length;
          at.set(bend, l);
          rows[l].push(bend);
          join(from, bend);
          pieces.push({ from, to: bend, link });
          from = bend;
        }
        join(from, link.b);
      }
      pieces.push({ from, to: link.b, link, last: true });
    }
    const size = (id) => (id.startsWith("bend:") ? (across ? 24 : 36) : across ? 96 : 172);
    const x = new Map();
    const spread = (row) => {
      let edge = -row.reduce((sum, id) => sum + size(id), 0) / 2;
      for (const id of row) {
        x.set(id, edge + size(id) / 2);
        edge += size(id);
      }
    };
    rows.forEach(spread);
    for (let pass = 0; pass < 12; pass++) { // put each box near the middle of its neighbours, to cross fewer arrows
      const forward = pass % 2 === 0;
      for (const row of forward ? rows : [...rows].reverse()) {
        const pull = new Map(row.map((id) => {
          const side = (near.get(id) || []).filter((o) => (forward ? at.get(o) < at.get(id) : at.get(o) > at.get(id)));
          return [id, side.length ? side.reduce((sum, o) => sum + x.get(o), 0) / side.length : x.get(id)];
        }));
        row.sort((a, b) => pull.get(a) - pull.get(b));
        spread(row);
      }
    }
    const step = across ? 152 : 84;
    const where = new Map([...at].map(([id, l]) => [id, across ? { x: l * step, y: x.get(id) } : { x: x.get(id), y: l * step }]));
    return { where, pieces };
  }

  // ---------------------------------------------------------------- drawing
  const colour = (name) => getComputedStyle(document.documentElement).getPropertyValue("--" + name).trim();
  const words = (name) => name.replace(/_/g, " ");
  const some = (list, most) => list.slice(0, most).join(", ") + (list.length > most ? ` and ${list.length - most} more` : "");
  const count = (n, what) => `${n} ${what}${n === 1 ? "" : "s"}`;

  function describe(id) {
    const stage = stages.get(id);
    if (stage) return { kind: "stage", label: `${stage.label}\n${count(stage.steps.length, "step")}`, title: stage.steps.map((s) => s.label).join("\n") };
    const n = nodes.get(id.replace(/^(in|out):/, ""));
    return { kind: n.kind, label: n.order ? `${n.order}. ${words(n.label)}` : words(n.label), title: n.detail.join("\n") };
  }

  /** Whether a box is the selection, or upstream or downstream of it. */
  function lit(id) {
    if (!selected || id === selected || /^(in|out):/.test(id)) return true;
    if (isTable(selected)) return touches.some((t) => t.table === selected && boxOf(t.step) === id);
    return view.after.get(selected).has(id) || view.after.get(id).has(selected);
  }
  function litArrow(l) {
    if (!selected) return true;
    if (l.a === selected || l.b === selected) return true;
    if (isTable(selected) || l.feedback) return false;
    return view.after.get(selected).has(l.a) || view.after.get(l.b).has(selected);
  }

  function drawBox(id, where) {
    const { kind, label, title } = describe(id);
    const on = lit(id);
    const fill = { background: colour(on ? kind : "page"), border: colour(on ? kind + "-line" : "faint") };
    return {
      id, label, title, ...where,
      borderWidth: id === selected ? 3 : 1,
      color: { ...fill, highlight: fill, hover: fill },
      font: { color: colour(on ? "fg" : "faint-text") },
    };
  }
  function drawArrow(piece, id) {
    const l = piece.link;
    const on = litArrow(l);
    const line = colour(!on ? "faint" : l.feedback ? "feedback" : selected ? "lit" : "arrow");
    const note = l.feedback ? ` (read the next ${l.feedback})` : l.implied ? " (implied by a longer path)" : "";
    return {
      id, from: piece.from, to: piece.to,
      title: l.table ? undefined : some([...l.columns], 8) + note,
      arrows: piece.last ? { to: { enabled: true, scaleFactor: 0.6 } } : "",
      dashes: l.feedback ? [6, 4] : l.implied ? [2, 4] : false,
      width: on && selected ? 1.8 : 1,
      color: { color: line, highlight: line, hover: line },
      smooth: l.feedback || l.implied // these don't bend round the boxes between, so they arc past them
        ? { enabled: true, type: "curvedCW", roundness: 0.3 }
        : { enabled: true, type: "cubicBezier", forceDirection: across ? "horizontal" : "vertical", roundness: 0.5 },
    };
  }

  let placed; // the last layout
  function paint() {
    const { where, pieces } = placed;
    boxes.update(view.ids.map((id) => drawBox(id, where.get(id))));
    arrows.update(pieces.map(drawArrow));
    panel();
  }

  /** Work everything out again; keepInView: the box to stay on (default: show the whole graph). */
  function draw(keepInView) {
    const net = $("net");
    across = net.clientWidth > net.clientHeight;
    view = build();
    const shown = view.links.filter((l) => $("implied").checked || !l.implied);
    placed = layout(shown);
    boxes = new vis.DataSet(
      [...placed.where].filter(([id]) => id.startsWith("bend:")).map(([id, at]) => ({ id, ...at, shape: "dot", size: 0.1, color: "transparent", chosen: false })),
    );
    arrows = new vis.DataSet();
    paint();
    const options = { // left to right has height to spare, so narrower boxes with larger type
      physics: false,
      nodes: { shape: "box", margin: 7, shapeProperties: { borderRadius: 7 }, widthConstraint: across ? { minimum: 104, maximum: 112 } : { minimum: 110, maximum: 140 }, font: { size: across ? 17 : 14, face: "system-ui, sans-serif" } },
      edges: { selectionWidth: 0, hoverWidth: 0 },
      interaction: { hover: true, tooltipDelay: 150, selectConnectedEdges: false, dragNodes: false },
    };
    if (network) {
      network.setOptions(options);
      network.setData({ nodes: boxes, edges: arrows });
    } else {
      network = new vis.Network(net, { nodes: boxes, edges: arrows }, options);
      network.on("click", (p) => {
        const id = p.nodes.find((n) => !n.startsWith("bend:"));
        if (id || !p.edges.length) select(id ? id.replace(/^(in|out):/, "") : null);
      });
      network.on("doubleClick", (p) => stages.has(p.nodes[0]) && toggle(p.nodes[0]));
    }
    network.fit({ maxZoomLevel: 1 });
    if (network.getScale() < 0.5) { // too small to read: go to the box asked for, or the start (Fit shows it all)
      const scale = 0.8;
      const at = placed.where.get(keepInView);
      const half = (across ? net.clientWidth : net.clientHeight) / 2 / scale - 90;
      network.moveTo({ position: at || (across ? { x: half, y: 0 } : { x: 0, y: half }), scale });
    }
    const implied = view.links.filter((l) => l.implied).length;
    $("count").textContent = `${count(view.ids.length, "box").replace("boxs", "boxes")}, ${count(shown.length, "arrow")}` + (implied && !$("implied").checked ? `, ${implied} implied not shown` : "");
  }

  // ---------------------------------------------------------------- what the reader does
  function select(id) {
    const redraw = tablesOf(selected).length || tablesOf(id).length;
    selected = id;
    if (redraw) draw(id);
    else paint();
  }
  /** Open or fold a stage, and stay on it. */
  function toggle(id) {
    const opening = !open.has(id);
    if (opening) open.add(id);
    else open.delete(id);
    selected = opening ? null : id;
    draw(opening ? stages.get(id).steps[0].id : id);
  }
  /** Go to a step, opening its stage, or to a table. */
  function go(id) {
    if (isStep(id)) open.add(stageOf.get(id));
    selected = id;
    draw(isTable(id) ? null : id);
  }

  // ---------------------------------------------------------------- the panel
  function el(tag, text, cls) {
    const e = document.createElement(tag);
    if (text) e.textContent = text;
    if (cls) e.className = cls;
    return e;
  }
  function button(text, act, cls) {
    const b = el("button", text, cls);
    b.onclick = act;
    return b;
  }
  /** A titled list of [node id, what to say under it]. */
  function list(title, rows) {
    const items = rows.map(([id, note]) => {
      const li = el("li");
      li.append(button(nodes.get(id).label, () => go(id), "name"), el("span", note, "columns"));
      return li;
    });
    const ul = el("ul");
    ul.append(...items);
    return [el("h4", title), items.length ? ul : el("p", "Nothing", "muted")];
  }
  function stageRow(stage) {
    const li = el("li");
    const b = button(open.has(stage.id) ? "Fold" : "Open", () => toggle(stage.id));
    b.setAttribute("aria-label", `${b.textContent} ${stage.label}`);
    const name = button(stage.label, () => (open.has(stage.id) ? go(stage.steps[0].id) : select(stage.id)), "name");
    li.append(b, " ", name, el("span", count(stage.steps.length, "step"), "columns"));
    return li;
  }

  function panel() {
    const out = [];
    const stage = stages.get(selected);
    if (!selected) {
      out.push(el("p", "Click a box to see what feeds it and what it feeds. Double-click a stage to open it. Hover over an arrow for its columns."));
      const ul = el("ul");
      ul.append(...[...stages.values()].map(stageRow));
      out.push(el("h4", "Stages, in run order"), ul);
    } else if (stage) {
      out.push(el("h3", stage.label), el("p", `${count(stage.steps.length, "step")} of package ${stage.package}`, "muted"));
      out.push(button("Open", () => toggle(stage.id)));
      out.push(...list("Steps", stage.steps.map((s) => [s.id, s.detail[0]])));
    } else if (isTable(selected)) {
      const n = nodes.get(selected);
      const by = (writes) => [...new Set(touches.filter((t) => t.table === selected && t.writes === writes).map((t) => t.step))].map((id) => [id, stages.get(stageOf.get(id)).label]);
      out.push(el("h3", n.label), ...list("Written by", by(true)), ...list("Read by", by(false)));
      out.push(el("h4", "Detail"), ...n.detail.map((d) => el("p", d)));
    } else {
      const n = nodes.get(selected);
      const home = stages.get(stageOf.get(selected));
      const when = (d) => some(d.columns, 8) + (d.feedback ? ` (from the ${d.feedback} before)` : "");
      out.push(el("h3", `${n.order}. ${n.label}`), el("p", `In ${home.label}, package ${n.package}`, "muted"));
      out.push(button(`Fold ${home.label}`, () => toggle(home.id)), ...n.detail.map((d) => el("p", d)));
      out.push(el("h4", "Writes"), el("p", n.writes.join(", ") || "Only the choice log"));
      out.push(...list("Reads from", data.depends.filter((d) => d.dst === selected).map((d) => [d.src, when(d)])));
      out.push(...list("Used by", data.depends.filter((d) => d.src === selected).map((d) => [d.dst, when(d)])));
      const tables = [...new Set(touches.filter((t) => t.step === selected).map((t) => t.table))];
      out.push(...list("Tables and inputs", tables.map((id) => [id, nodes.get(id).kind === "entity" ? "table" : nodes.get(id).kind])));
    }
    $("panel").replaceChildren(...out);
    $("panel").scrollTop = 0;
  }

  // ---------------------------------------------------------------- the bar
  const named = [...steps, ...data.nodes.filter((n) => isTable(n.id))];
  $("names").append(...[...new Set(named.map((n) => n.label))].map((label) => Object.assign(el("option"), { value: label })));
  $("find").onchange = () => {
    const text = $("find").value.trim().toLowerCase().replace(/ /g, "_");
    if (!text) return;
    const found = named.find((n) => n.label.toLowerCase() === text) || named.find((n) => n.label.toLowerCase().includes(text));
    if (found) go(found.id);
    else $("count").textContent = "No step or table has that name";
  };
  $("open-all").onclick = () => {
    for (const id of stages.keys()) open.add(id);
    selected = null;
    draw();
  };
  $("fold-all").onclick = () => {
    open.clear();
    selected = null;
    draw();
  };
  $("fit").onclick = () => network.fit({ maxZoomLevel: 1 });
  $("tables").onchange = $("implied").onchange = () => draw(selected);
  new ResizeObserver(() => {
    if (across !== $("net").clientWidth > $("net").clientHeight) draw(selected);
    else {
      network.redraw(); // takes the new size
      network.fit({ maxZoomLevel: 1 });
    }
  }).observe($("net"));
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", paint);
  draw();
  // page.html#trace=tours.tour_mode opens on that table (choicegraph trace prints the steps)
  const traced = /^#trace=([\w.]+)/.exec(location.hash);
  if (traced) {
    $("find").value = traced[1].split(".")[0];
    $("find").onchange();
  }
})();
